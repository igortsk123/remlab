#!/usr/bin/env python3
"""Z101 · план А7 (+ А2, А8, поправка №10 «А7/Г1»): автообновление стенда `remlab-test` после зелёного CI main. Таймер раз в 5 минут, один запуск = не больше одного обновления.

Правила (каждое — в тестах `tools/ops/tests/test_test_env.py`):
  • выпуск берётся ТОЛЬКО из успешно завершённого запуска `ci.yml` на ветке main (событие push), не из «образ уже лежит в реестре»;
  • монотонно: новый выпуск обязан быть СТРОГО впереди применённого по порядку коммитов (GitHub compare → `ahead`); запоздавшие старые и разошедшиеся — пропуск;
  • образ — по digest `@sha256:…` (А2): digest = sha256 манифеста тега SHA; в манифесте должны быть linux/amd64 (стенд на x86-64) — иначе отказ «образ не мультиархитектурный»;
  • не 01:10–05:10 по Лондону (А8, ночные работы копят) и не поднимает остановленный стенд (обновление ждёт утра/запуска вручную);
  • один запуск за раз (flock); `db/init` берётся из ТОГО ЖЕ выпуска и применяется на живой базе (идемпотентно); базу назад не откатываем;
  • три отдельные проверки после перезапуска `app`: `/api/health` → `ok`; версия == SHA выпуска; `checks.showcase` == `ok` (больная витрина → 503 → красный);
  • красный итог → `app` возвращается на прежний digest (база остаётся); итог — одной строкой «Тест зелёный/красный: версия …, что проверено» в журнал и `last_result.json`;
  • Г1: зелёный итог (и только он) — запись «тест зелёный» с подписью ключом стенда в `state/zelenyj/<digest>.json(.sig)` (`zelenyj.py`; ворота принимают
    только digest с такой записью); нет ключа или db/init выпуска — зелёный без подписи, в строке «подпись НЕ поставлена»;
  • боевой сайт не затрагивается никак: кнопка владельца относится только к проду (раздел Г).

  python3 test_env_update.py              # один проход (для таймера)
  python3 test_env_update.py --proba      # ничего не менять: показать, какой выпуск выбран и почему
  python3 test_env_update.py --v-okne     # код 0 — сейчас окно ночных работ (стенд не трогать)
  python3 test_env_update.py --povtor-g1  # Я4: повторить Г1 на применённом выпуске (после настройки снимка env/Playwright), без передеплоя
  python3 test_env_update.py --novaya-ssylka  # новый ключ личной ссылки на 30 дней (меняет stend.env, пересоздаёт caddy)
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import zelenyj as Z  # noqa: E402 — Г1: подпись «тест зелёный» (рядом, в той же папке выпуска)
import g1_proverki as G1  # noqa: E402 — Г1: env прод↔тест, схема, браузер
REPO = os.environ.get("TEST_ENV_REPO", "igortsk123/remlab")
IMAGE_REPO = os.environ.get("TEST_ENV_IMAGE_REPO", f"ghcr.io/{REPO.split('/')[0]}/remlab-app")
WORKFLOW = "ci.yml"
# Z172-n5 (шаг 7 плана Astra): ветка, чьи зелёные выпуски берёт стенд. Сейчас main (по умолчанию); когда в origin появится `test` — TEST_ENV_BRANCH=test в юните: тогда push в main стенд НЕ трогает, а push в test обновляет ТОЛЬКО стенд.
VETKA = os.environ.get("TEST_ENV_BRANCH", "main")
VETKA_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,60}$")
if not VETKA_RE.fullmatch(VETKA) or ".." in VETKA:   # не assert: под `python -O` он бы пропал
    raise SystemExit(f"TEST_ENV_BRANCH={VETKA!r}: недопустимое имя ветки")
LONDON = ZoneInfo("Europe/London")
WINDOW = (dtime(1, 10), dtime(5, 10))  # А7/А8: ночные работы
NEED_PLATFORM = "linux/amd64"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def v_okne(now: datetime | None = None) -> bool:
    """Сейчас окно ночных работ 01:10–05:10 по Лондону (границы: 01:10 — внутри, 05:10 — уже снаружи)."""
    t = (now or datetime.now(tz=LONDON)).astimezone(LONDON).time().replace(second=0, microsecond=0)
    return WINDOW[0] <= t < WINDOW[1]


VETKI = ("main", "test")


def vetka(env_dir: Path | None = None) -> str:
    """Z172-n3 (шаг 7 плана Astra): ветка, из которой стенд берёт выпуски. По умолчанию `main` — как было.
    Переключатель (делает директор отдельно, когда ветка `test` и защита готовы): переменная `TEST_ENV_BRANCH` или файл `<env_dir>/vetka` (одно слово).
    Что-то иное, чем main/test (опечатка, пустой файл), — `main`: сбой переключателя не должен посадить стенд на чужую ветку."""
    v = os.environ.get("TEST_ENV_BRANCH", "").strip()
    if not v and env_dir is not None:
        try:
            v = (Path(env_dir) / "vetka").read_text().strip()
        except OSError:
            v = ""
    v = v or VETKA                                  # нет ни переменной, ни файла — VETKA модуля (она сама читает TEST_ENV_BRANCH при импорте)
    return v if v in VETKI else "main"


def vybrat_vypusk(runs: list[dict], primenen: str | None, vperedi, vetka: str | None = None) -> dict | None:
    """Последний успешный `ci.yml` ветки стенда (по умолчанию VETKA = main; push), строго впереди применённого. None — обновлять нечего.
    `vperedi(base, head)` → True, если head строго впереди base по порядку коммитов (GitHub compare: status == ahead)."""
    ok = [r for r in runs if r.get("conclusion") == "success" and r.get("status", "completed") == "completed"
          and r.get("event") == "push" and r.get("head_branch") == (vetka or VETKA) and SHA_RE.fullmatch(r.get("head_sha", ""))]
    ok.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    for r in ok:
        sha = r["head_sha"]
        if primenen is None:
            return r
        if sha == primenen:
            return None  # самый новый зелёный уже стоит
        if vperedi(primenen, sha):
            return r
        # старый/разошедшийся — пропуск (монотонность)
    return None


def digest_i_platformy(raw: bytes) -> tuple[str, list[str]]:
    """Digest манифеста = sha256 его байтов (так считает реестр); платформы — из списка манифестов."""
    d = "sha256:" + hashlib.sha256(raw).hexdigest()
    m = json.loads(raw)
    plats = [f"{x['platform']['os']}/{x['platform']['architecture']}" for x in m.get("manifests", []) if x.get("platform")]
    if not plats and m.get("config"):
        plats = ["(один манифест, платформа не указана)"]
    return d, plats


def razbor_zdorovya(telo: str, ozhid_sha: str, ravnaya=None) -> dict[str, tuple[bool, str]]:
    """Три отдельные проверки А7: `ok`, точная версия, `checks.showcase`.
    `ravnaya(ver)` → True — версия НЕ равна SHA выпуска, но образ тот же (Z172-n3: выпуск «только доки» получил образ предка без пересборки, APP_VERSION = SHA предка;
    решает `Obnovlenie.versiya_ravna_obrazu` по тому же белому списку, что и CI). Без неё — строго `версия == SHA`, как было."""
    try:
        h = json.loads(telo)
    except Exception:
        return {"health": (False, "ответ /api/health не JSON"), "versiya": (False, "нет версии"), "vitrina": (False, "нет данных")}
    ok = h.get("ok") is True
    ver = str(h.get("version", ""))
    show = (h.get("checks") or {}).get("showcase")
    tochno = ver == ozhid_sha
    predok = (not tochno) and bool(SHA_RE.fullmatch(ver)) and ravnaya is not None and bool(ravnaya(ver))
    return {
        "health": (ok, "ok" if ok else f"ok={h.get('ok')}"),
        "versiya": (tochno or predok, f"версия {ver[:12] or 'нет'}" + ("" if tochno else f" (образ предка: между {ver[:12]} и {ozhid_sha[:12]} только доки)" if predok else f", ждали {ozhid_sha[:12]}")),
        "vitrina": (show == "ok", f"showcase={show}"),
    }


class Obnovlenie:
    """Весь вход-выход — через методы, которые тесты подменяют (сеть, docker, файлы)."""

    def __init__(self, env_dir: Path, sreda: Path = Path("/mnt/test-sreda"), now=None):
        self.env_dir = env_dir
        self.sreda = sreda
        self.state_dir = env_dir / "state"
        self.now = now or (lambda: datetime.now(tz=LONDON))
        self.vetka = vetka(env_dir)
        self.relizy: dict[str, Path] = {}      # sha выпуска → распаковка (для versiya_ravna_obrazu)

    # --- ввод-вывод (подменяется в тестах) ---
    def http_json(self, url: str):
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "remlab-test-update"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)

    def sh(self, args: list[str], inp: bytes | None = None, env: dict | None = None, timeout: int = 600, cwd: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(args, input=inp, capture_output=True, timeout=timeout, env={**os.environ, **(env or {})}, cwd=cwd)

    def spit(self, sec: float):
        time.sleep(sec)

    # --- состояние ---
    def prochitat_sostoyanie(self) -> dict:
        p = self.state_dir / "applied.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def zapisat_sostoyanie(self, data: dict, name: str = "applied.json"):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_dir / (name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        os.replace(tmp, self.state_dir / name)

    # --- шаги ---
    def spisok_zapuskov(self) -> list[dict]:
        j = self.http_json(f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW}/runs?branch={self.vetka}&event=push&status=success&per_page=30")
        return j.get("workflow_runs", [])

    def vperedi(self, base: str, head: str) -> bool:
        j = self.http_json(f"https://api.github.com/repos/{REPO}/compare/{base}...{head}")
        return j.get("status") == "ahead"

    def digest_vypuska(self, sha: str) -> tuple[str, list[str]]:
        r = self.sh(["docker", "buildx", "imagetools", "inspect", "--raw", f"{IMAGE_REPO}:{sha}"], timeout=90)
        if r.returncode != 0:
            raise RuntimeError(f"образа {IMAGE_REPO}:{sha[:12]} нет (выкладка этому коммиту не нужна?): {r.stderr.decode()[-200:]}")
        return digest_i_platformy(r.stdout)

    def stend_zapushen(self) -> bool:
        return self.sh([str(HERE / "stend.sh"), "rabotaet"], timeout=60).returncode == 0

    def prochitat_env(self) -> dict:
        d = {}
        for line in (self.env_dir / "stend.env").read_text().splitlines():
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                d[k] = v
        return d

    def zapisat_env(self, izmeneniya: dict):
        p = self.env_dir / "stend.env"
        lines, seen = [], set()
        for line in p.read_text().splitlines():
            k = line.split("=", 1)[0]
            if k in izmeneniya:
                lines.append(f"{k}={izmeneniya[k]}")
                seen.add(k)
            else:
                lines.append(line)
        lines += [f"{k}={v}" for k, v in izmeneniya.items() if k not in seen]
        tmp = p.with_suffix(".env.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, p)

    def razlozhit_vypusk(self, sha: str) -> Path:
        """Файлы ТОГО ЖЕ выпуска (db/init, apply-db-init.sh, Caddyfile, infra/test-env) — из зеркала репозитория на диске стенда."""
        mirror = self.env_dir / "repo.git"
        dst = self.env_dir / "release" / sha
        if not mirror.exists():
            r = self.sh(["git", "clone", "--bare", "--quiet", f"https://github.com/{REPO}.git", str(mirror)], timeout=300)
            if r.returncode:
                raise RuntimeError("зеркало репозитория не склонировалось")
        self.sh(["git", "--git-dir", str(mirror), "fetch", "--quiet", "origin", f"+refs/heads/{self.vetka}:refs/heads/{self.vetka}"], timeout=300)
        dst.mkdir(parents=True, exist_ok=True)
        a = self.sh(["git", "--git-dir", str(mirror), "archive", sha, "db/init", "tools/apply-db-init.sh", "caddy/Caddyfile.rem-lab", "infra/test-env"])
        if a.returncode:
            raise RuntimeError(f"в зеркале нет выпуска {sha[:12]}")
        t = self.sh(["tar", "-x", "-C", str(dst)], inp=a.stdout)
        if t.returncode:
            raise RuntimeError("выпуск не распаковался")
        # Г1: проверки браузером — в выпусках до них этих файлов нет (тогда g1_brauzer «не проверено», выпуск не ломается)
        b = self.sh(["git", "--git-dir", str(mirror), "archive", sha, *G1.FAJLY_BRAUZERA])
        if b.returncode == 0:
            self.sh(["tar", "-x", "-C", str(dst)], inp=b.stdout)
        # Z172-n3: решение «образ предка» (только доки) — тем же скриптом, что в CI; в старых выпусках его нет (тогда строго версия == SHA)
        n = self.sh(["git", "--git-dir", str(mirror), "archive", sha, "tools/ops/deploy-need.sh"])
        if n.returncode == 0:
            self.sh(["tar", "-x", "-C", str(dst)], inp=n.stdout)
        self.relizy[sha] = dst
        return dst

    def versiya_ravna_obrazu(self, sha: str, ver: str) -> bool:
        """Z172-n3: стенд поднят на образе выпуска `sha`, а /api/health показывает версию `ver` ≠ sha. Это норма, только если от `ver` до `sha` менялись одни доки/память
        (`deploy-need.sh --obraz ver sha` → reuse по белому списку путей, тот же, что у CI, когда он дал выпуску образ предка). Любое сомнение — False (версия красная)."""
        rel = self.relizy.get(sha) or (self.env_dir / "release" / sha)
        skript = rel / "tools/ops/deploy-need.sh"
        mirror = self.env_dir / "repo.git"
        if not (skript.exists() and mirror.exists() and SHA_RE.fullmatch(ver)):
            return False
        r = self.sh(["bash", str(skript), "--obraz", ver, sha], env={"GIT_DIR": str(mirror), "GITHUB_OUTPUT": "", "GITHUB_STEP_SUMMARY": ""}, timeout=120)
        return r.returncode == 0 and r.stdout.decode().strip() == "mode=reuse"

    def primenit_vypusk(self, rel: Path, sha: str, image: str):
        """Caddyfile выпуска → стенд; db-init → каталог начальной схемы и живая база; новый digest → app."""
        env = {"TEST_ENV_DIR": str(self.env_dir)}
        cf = self.sh([sys.executable, str(rel / "infra/test-env/render_caddyfile.py")])
        if cf.returncode:
            raise RuntimeError("Caddyfile выпуска не собирается: " + cf.stderr.decode()[-300:])
        (self.env_dir / "Caddyfile.new").write_bytes(cf.stdout)
        os.replace(self.env_dir / "Caddyfile.new", self.env_dir / "Caddyfile")
        di = self.env_dir / "db-init"
        di.mkdir(parents=True, exist_ok=True)
        for f in (rel / "db/init").glob("[0-9][0-9][0-9]-*.sql"):
            (di / f.name).write_bytes(f.read_bytes())
        self.zapisat_env({"REMLAB_IMAGE": image, "APP_VERSION": sha})
        psql = f"{HERE}/stend.sh psql"
        r = self.sh(["bash", str(rel / "tools/apply-db-init.sh")], env={**env, "PSQL_CMD": psql + " -q -v ON_ERROR_STOP=1", "DB_INIT_DIR": str(rel / "db/init")}, timeout=300)
        if r.returncode:
            raise RuntimeError("db/init не применился: " + r.stdout.decode()[-200:] + r.stderr.decode()[-200:])
        for args in (["app"], ["caddy"]):
            u = self.sh([str(HERE / "stend.sh"), "obnovit", *args], timeout=300)
            if u.returncode:
                raise RuntimeError(f"не перезапустился {args[0]}: " + u.stderr.decode()[-200:])

    def zdorove(self) -> str:
        r = self.sh([str(HERE / "stend.sh"), "zdorove"], timeout=60)
        return r.stdout.decode(errors="replace")

    def proverit(self, sha: str, popytki: int = 30, pauza: float = 6.0) -> dict[str, tuple[bool, str]]:
        res = {}
        for _ in range(popytki):
            res = razbor_zdorovya(self.zdorove(), sha, lambda ver: self.versiya_ravna_obrazu(sha, ver))
            if all(ok for ok, _ in res.values()):
                return res
            self.spit(pauza)
        return res

    def proverki_g1(self, rel: Path) -> dict[str, tuple[bool, str]]:
        """Г1 (остаток): env прод↔тест, схема ↔ db/init, браузер — после зелёных трёх проверок А7, до подписи"""
        try:
            return G1.Proverki(self.env_dir, rel, self.sh, self.prochitat_env()).vse()
        except Exception as e:  # noqa: BLE001 — любой сбой проверки = не проверено = без подписи
            return {"g1": (False, "не проверено: " + str(e)[:200])}

    def podpisat_zelenyj(self, rel: Path, sha: str, image: str, digest: str, itog: dict, n: datetime) -> tuple[str | None, str]:
        """Г1: запись «тест зелёный» с подписью ключом стенда (`zelenyj.py`) → (путь записи | None, текст для строки итога).
        Сбой подписи итог стенда не меняет, но без подписи ворота этот digest не примут — так и пишем."""
        try:
            d = Z.zapis(sha, digest, image, Z.hesh_db_init(rel / "db" / "init"), itog, n.isoformat())
            return str(Z.podpisat(d, self.env_dir / Z.KLYUCH, self.state_dir / "zelenyj")), "подпись стенда поставлена"
        except (Z.Otkaz, OSError, subprocess.SubprocessError) as e:
            return None, f"подпись НЕ поставлена ({str(e)[:200]}) — ворота этот digest не примут"

    # --- главный проход ---
    def projti(self, proba: bool = False) -> str:
        n = self.now()
        if v_okne(n):
            return "окно ночных работ 01:10–05:10 (Лондон) — стенд не трогаю"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        lock = open(self.state_dir / "update.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return "обновление уже идёт (замок) — пропуск"
        try:
            ck = self.sh([str(HERE / "check-mount.sh"), str(self.sreda)], timeout=30)
            if ck.returncode:
                return "диск стенда не смонтирован — ничего не делаю"
            st = self.prochitat_sostoyanie()
            vyp = vybrat_vypusk(self.spisok_zapuskov(), st.get("sha"), self.vperedi, self.vetka)
            if vyp is None:
                return "обновлять нечего: новее применённого зелёного выпуска нет"
            sha = vyp["head_sha"]
            digest, plats = self.digest_vypuska(sha)
            if not DIGEST_RE.fullmatch(digest):
                return f"выпуск {sha[:12]}: digest не получен"
            if NEED_PLATFORM not in plats:
                return f"ОТКАЗ выпуск {sha[:12]}: образ не мультиархитектурный (есть {', '.join(plats) or '—'}, нужен {NEED_PLATFORM}) — А2"
            image = f"{IMAGE_REPO}@{digest}"
            if not self.stend_zapushen():
                return f"выпуск {sha[:12]} готов ({digest[:19]}…), но стенд остановлен — обновление ждёт запуска"
            if proba:
                return f"ПРОБА: обновил бы до {sha[:12]} ({image[-19:]}), платформы {', '.join(plats)}; ничего не менял"
            prev = {k: st.get(k) for k in ("sha", "image")}
            rel = self.razlozhit_vypusk(sha)
            try:
                self.primenit_vypusk(rel, sha, image)
                itog = self.proverit(sha)
            except Exception as e:  # noqa: BLE001 — любой сбой шага = красный итог и возврат app
                itog = {"shag": (False, str(e)[:300])}
            rabotaet = bool(itog) and all(ok for ok, _ in itog.values())
            if rabotaet:
                itog.update(self.proverki_g1(rel))
            zelenyj = rabotaet and all(ok for ok, _ in itog.values())
            chto = ", ".join(f"{k}: {t}" for k, (_, t) in itog.items())
            podpis = None
            if rabotaet:
                self.zapisat_sostoyanie({"sha": sha, "image": image, "at": n.isoformat(), "prev": prev})
            if zelenyj:
                podpis, pod_t = self.podpisat_zelenyj(rel, sha, image, digest, itog, n)
                line = f"Тест зелёный: версия {sha[:12]}, проверено {chto}; {pod_t}"
            elif rabotaet:   # сайт работает (А7), но Г1 красный: стенд остаётся на версии, без подписи — ворота её не примут; без отката, иначе петля раз в 5 мин
                plohie = ", ".join(f"{k}: {t}" for k, (ok, t) in itog.items() if not ok)
                line = f"Тест красный (Г1): версия {sha[:12]}, {plohie}; стенд на этой версии, подпись НЕ поставлена — ворота этот digest не примут"
            else:
                if prev.get("image"):
                    self.zapisat_env({"REMLAB_IMAGE": prev["image"], "APP_VERSION": prev["sha"]})
                    self.sh([str(HERE / "stend.sh"), "obnovit", "app"], timeout=300)
                line = f"Тест красный: версия {sha[:12]}, {chto}; app возвращён на {str(prev.get('sha') or '—')[:12]} (база назад не откатывается)"
            self.zapisat_sostoyanie({"zeleny": zelenyj, "sha": sha, "digest": digest, "podpis": podpis, "line": line, "at": n.isoformat()},
                                    "last_result.json")
            return line
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    def povtor_g1(self) -> str:
        """Я4 (приёмка r5): красный только по Г1 выпуск остаётся «применённым» и сам не перепроверяется — повтор на нём же:
        А7 (здоровье этой версии) + Г1 на той же распаковке, подпись при зелёном; app и база не трогаются."""
        n = self.now()
        if v_okne(n):
            return "окно ночных работ 01:10–05:10 (Лондон) — стенд не трогаю"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        lock = open(self.state_dir / "update.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return "обновление уже идёт (замок) — пропуск"
        try:
            st = self.prochitat_sostoyanie()
            p = self.state_dir / "last_result.json"
            last = json.loads(p.read_text()) if p.exists() else {}
            sha, image, digest = st.get("sha"), str(st.get("image") or ""), str(last.get("digest") or "")
            if not sha or last.get("sha") != sha:
                return "повторять нечего: последний итог не о применённом выпуске"
            if last.get("zeleny"):
                return f"выпуск {sha[:12]} уже зелёный — повтор не нужен"
            if not DIGEST_RE.fullmatch(digest) or not image.endswith("@" + digest):
                return f"ОТКАЗ повтор {sha[:12]}: digest итога ≠ образу применённого выпуска"
            rel = self.env_dir / "release" / sha
            if not rel.is_dir():
                return f"ОТКАЗ повтор {sha[:12]}: нет распаковки выпуска"
            itog = self.proverit(sha, popytki=3)
            rabotaet = bool(itog) and all(ok for ok, _ in itog.values())
            if rabotaet:
                itog.update(self.proverki_g1(rel))
            zelenyj = rabotaet and all(ok for ok, _ in itog.values())
            podpis = None
            if zelenyj:
                podpis, pod_t = self.podpisat_zelenyj(rel, sha, image, digest, itog, n)
                line = f"Тест зелёный (повтор Г1): версия {sha[:12]}, проверено " + ", ".join(f"{k}: {t}" for k, (_, t) in itog.items()) + f"; {pod_t}"
            else:
                plohie = ", ".join(f"{k}: {t}" for k, (ok, t) in itog.items() if not ok)
                line = f"Тест красный (повтор Г1): версия {sha[:12]}, {plohie}; подпись НЕ поставлена"
            self.zapisat_sostoyanie({"zeleny": zelenyj, "sha": sha, "digest": digest, "podpis": podpis, "line": line, "at": n.isoformat(),
                                     "povtor_g1": True}, "last_result.json")
            return line
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    def novaya_ssylka(self) -> str:
        tok = secrets.token_urlsafe(24)  # 32 знака [A-Za-z0-9_-]: журнал Caddy маскирует `?k=` + 22 знака и больше
        exp = int(time.time()) + 30 * 86400
        self.zapisat_env({"TEST_ACCESS_TOKEN": tok, "TEST_ACCESS_EXPIRES": str(exp)})
        r = self.sh([str(HERE / "stend.sh"), "obnovit", "caddy"], timeout=120)
        if r.returncode:
            return "ключ записан, но caddy не пересоздан: " + r.stderr.decode()[-200:]
        return "новая личная ссылка действует 30 дней; показать: stend.sh ssylka (токен здесь не печатаю)"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proba", action="store_true")
    ap.add_argument("--v-okne", action="store_true")
    ap.add_argument("--novaya-ssylka", action="store_true")
    ap.add_argument("--povtor-g1", action="store_true")
    ap.add_argument("--env-dir", default=os.environ.get("TEST_ENV_DIR", "/mnt/test-sreda/stend"))
    a = ap.parse_args(argv)
    if a.v_okne:
        return 0 if v_okne() else 1
    ob = Obnovlenie(Path(a.env_dir))
    if a.novaya_ssylka:
        print(ob.novaya_ssylka())
        return 0
    if a.povtor_g1:
        out = ob.povtor_g1()
        print(out)
        return 0 if out.startswith("Тест зелёный") else 1
    try:
        print(ob.projti(proba=a.proba))
    except Exception as e:  # noqa: BLE001
        print(f"сбой обновления: {str(e)[:300]}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
