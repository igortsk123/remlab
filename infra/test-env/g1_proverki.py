#!/usr/bin/env python3
"""Z101 Г1 (остаток): автопроверки стенда после трёх проверок А7 и до подписи «тест зелёный» — их зовёт `test_env_update.py`.

  env       имена переменных окружения app стенда ↔ снимок имён прода (`state/g1/prod-env.json`); значения — только у флагов
            (0/1/true/false/on/off/yes/no) и только у имён, не похожих на секрет; расхождение вне списка `g1-isklyucheniya.json` — красный
  shema     база стенда ↔ свежая временная база из `db/init` того же выпуска (таблицы, колонки, типы, NULL, умолчания, индексы)
  brauzer   Playwright по адресу стенда (`playwright.stend.config.ts`): смок-страницы на ПК и 375×667, «нет запросов на чужие хосты»,
            узкий e2e (`e2e/smoke.spec.ts`), не дольше 10 минут; кука личной ссылки — из stend.env, нигде не печатается

  g1_proverki.py imena < env.txt           # KEY=VAL по строке со stdin → JSON имён и флагов (секретов не печатает); для снимка прода:
      ssh <прод> 'docker inspect -f "{{range .Config.Env}}{{println .}}{{end}}" remlab-app | python3 -I <папка кода>/g1_proverki.py imena'
      → в stend/state/g1/prod-env.json (кладёт директор)
Каждая проверка → (ok, текст одной строкой). Нет настройки или снимка — красный «не проверено»: непроверенное не подписываем (Г1).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEKRET_RE = re.compile(r"KEY|TOKEN|SECRET|PASS|PWD|DSN|_URL$|^DATABASE|COOKIE|SALT|PRIVATE|CRED|WEBHOOK|AUTH|SIGN|SESSION", re.I)
FLAG_RE = re.compile(r"^(0|1|true|false|on|off|yes|no)$", re.I)
IMYA_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SNIMOK_MAKS_S = 30 * 86400
VREMENNOE_MAKS_DNEJ = 7        # временное исключение: не дольше недели; дольше — только новым коммитом с новыми датами
BRAUZER_S = 600
SVERKA_BD = "remlab_g1_sverka"
# управляющие последовательности терминала (line-репортёр Playwright перерисовывает строку: ESC[1A ESC[2K, цвета) —
# в итог и last_result.json не идут (23.12: строка браузера читалась как «\u001b[1A\u001b[2K  13 failed»)
ESC_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# Я2 (приёмка r5): сколько тестов браузера должно ПРОЙТИ — число живёт здесь, в установленной копии, а не в выпуске под проверкой
# (иначе `test.skip` в кандидате дал бы зелёное): 4 страницы `e2e/stend/stranicy.stend.ts` × проекты ПК и 375 (8) + 7 проверок
# `e2e/stend/zakryto.pk.ts` только на ПК. `e2e/smoke.spec.ts` здесь нет: он для старого сайта (лендинг, /calc, /rooms, /lab), а стенд
# отдаёт Caddyfile нового прода «только /try» (Г1 красный 23.12: 5 из 6 smoke и /calc — 404 на любом выпуске).
BRAUZER_MIN = 15
FAJLY_BRAUZERA = ("playwright.stend.config.ts", "e2e/stend", "e2e/cookies-seen.json", "lib/metrika.ts")   # metrika: где Метрика есть по продукту (stranicy.stend.ts)
# Я7 (директор 24.12, Г1 edb377b53): файлы стенда, которые исполняются и читаются из УСТАНОВЛЕННОЙ копии (/opt/remlab-test, root); выпуск app
# их не ставит, ставит директор листом. Сверка sha256 с той же версией в распаковке выпуска: разошлись — красный «файлы Г1 в /opt не от
# этой версии», а не тихий старый код (24.12: в /opt были файлы r6 при выпуске с другими). Юниты systemd и .md — не здесь (не код проверки).
FAJLY_USTANOVKI = tuple(f"infra/test-env/{f}" for f in (
    "g1_proverki.py", "g1-isklyucheniya.json", "zelenyj.py", "try_zelenyj.py", "test_env_update.py", "stend.sh", "compose.yml",
    "render_caddyfile.py", "check-mount.sh", "tomy-vladelec.sh", "egress-check.sh", "gen-cert.sh", "stend-snimok.sh", "stend-tur-proba.sh", "stend-kadry.cjs",
    "stend-papi-ustanovka.sh", "stend-g1-ustanovka.sh", "lk-tg-most.py", "stend-lk-bot-sudo.sh", "stend-sostoyanie-sudo.sh", "stend-papi-zhivaya.sh", "stend-papi-kadry.cjs")) +("playwright.stend.config.ts", "tools/apply-db-init.sh")
BRAUZER_OTCHET = "brauzer.txt"     # полный вывод Playwright последнего прогона (ключ ссылки — ***), рядом со снимком прода: state/g1/
# Я5 (приёмка r5): тип — format_type (vector(1536), enum по имени, а не «USER-DEFINED»); ограничения — pg_get_constraintdef
# (PK, UNIQUE, CHECK, FK); последовательности; значения enum по порядку
SQL_SHEMA = ("SELECT 'c|'||c.relname||'|'||a.attname||'|'||format_type(a.atttypid, a.atttypmod)||'|'||"
             "CASE WHEN a.attnotnull THEN 'NO' ELSE 'YES' END||'|'||coalesce(pg_get_expr(d.adbin, d.adrelid),'') "
             "FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
             "LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
             "WHERE n.nspname='public' AND c.relkind IN ('r','p') AND a.attnum>0 AND NOT a.attisdropped "
             "UNION ALL SELECT 'i|'||tablename||'|'||indexname||'|'||indexdef FROM pg_indexes WHERE schemaname='public' "
             "UNION ALL SELECT 'k|'||c.relname||'|'||con.conname||'|'||pg_get_constraintdef(con.oid) FROM pg_constraint con "
             "JOIN pg_class c ON c.oid=con.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' "
             "UNION ALL SELECT 's|'||sequencename||'|'||data_type::text||'|'||increment_by||'|'||coalesce(max_value::text,'') "
             "FROM pg_sequences WHERE schemaname='public' "
             "UNION ALL SELECT 'e|'||t.typname||'|'||string_agg(e.enumlabel, ',' ORDER BY e.enumsortorder) FROM pg_type t "
             "JOIN pg_enum e ON e.enumtypid=t.oid JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='public' GROUP BY t.typname "
             "ORDER BY 1")
G1_KONFIG = "playwright.g1.config.ts"     # Я3: копия УСТАНОВЛЕННОГО конфига браузера, кладётся в выпуск перед запуском


OSHIBKA_RE = re.compile(r"\w*Error\b|Cannot find|ENOENT|EACCES|doesn't exist|not found|No such file|Permission denied", re.I)


def oshibka_playwright(hvost: str, kod) -> str:
    """Playwright не дошёл до счётчика тестов (спека не загрузилась, нет браузера, нет файла): в итог — код и первая строка с ошибкой
    (ключ ссылки в `hvost` уже заменён на `***`), иначе последняя непустая строка. Полный вывод — в `state/g1/brauzer.txt`."""
    stroki = [s.strip() for s in hvost.splitlines() if s.strip()]
    if not stroki:
        return f" (код {kod}, вывод пуст)"
    return f" (код {kod}): " + next((s for s in stroki if OSHIBKA_RE.search(s)), stroki[-1])[:160]


def imena(tekst: str, otkrytye=()) -> dict:
    """KEY=VAL → {"imena": [...], "flagi": {имя: значение}}; значение берётся только у флага (0/1/true/…) с несекретным именем
    или с именем из белого списка `flag_otkrytye` исключений (Я6б: ENABLE_TOKEN_AUTH=0/1 — флаг, а не секрет)"""
    im, fl = set(), {}
    for s in tekst.splitlines():
        k, est, v = s.partition("=")
        if not est or not IMYA_RE.fullmatch(k):
            continue
        im.add(k)
        if (not SEKRET_RE.search(k) or _pod(otkrytye, k)) and FLAG_RE.fullmatch(v.strip()):
            fl[k] = v.strip().lower()
    return {"imena": sorted(im), "flagi": dict(sorted(fl.items()))}


def _pod(spisok, imya) -> bool:
    return any(re.fullmatch(p, imya) for p in spisok)


def _spisok(xs: list[str], n: int = 8) -> str:
    return ", ".join(xs[:n]) + (f" и ещё {len(xs) - n}" if len(xs) > n else "")


def _data(s) -> datetime.date | None:
    try:
        return datetime.date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def vremennye(iskl: dict, segodnya: datetime.date) -> tuple[dict, dict]:
    """Временные исключения `vremennye` из g1-isklyucheniya.json: {"spisok": tolko_prod|tolko_test, "imena": [точные имена], "prichina", "s", "do"}.
    Действует, пока сегодня ≤ do. Без списка/имён/причины, с неверными датами или окном длиннее недели — не действует.
    → ({(список, имя): (do, дней осталось)} действующие, {(список, имя): почему не действует})"""
    deyst, net = {}, {}
    for e in iskl.get("vremennye", []) if isinstance(iskl.get("vremennye", []), list) else []:
        if not isinstance(e, dict) or e.get("spisok") not in ("tolko_prod", "tolko_test") or not str(e.get("prichina", "")).strip():
            continue
        imena_ = [x for x in e["imena"] if isinstance(x, str)] if isinstance(e.get("imena"), list) else []
        s, do = _data(e.get("s")), _data(e.get("do"))
        for x in imena_:
            k = (e["spisok"], x)
            if s is None or do is None or do < s or (do - s).days > VREMENNOE_MAKS_DNEJ:
                net[k] = f"даты временного исключения неверны или окно длиннее {VREMENNOE_MAKS_DNEJ} дней"
            elif segodnya > do:
                net[k] = f"срок временного исключения вышел {do.isoformat()}: снять после выкладки на прод или продлить новым коммитом"
            else:
                deyst[k] = (do, (do - segodnya).days)
    return deyst, net


def sverit_env(prod: dict, test: dict, iskl: dict, now: float | None = None) -> tuple[bool, str]:
    segodnya = datetime.datetime.fromtimestamp(time.time() if now is None else now, datetime.timezone.utc).date()
    deyst, net = vremennye(iskl, segodnya)
    dop, vyshlo = [], []                       # временно допущенные имена; причины, почему временное не спасло

    def bez_vremennyh(sp: str, spisok: list[str]) -> list[str]:
        ostal = []
        for x in spisok:
            if (sp, x) in deyst:
                dop.append((x, *deyst[(sp, x)]))
            else:
                ostal.append(x)
                if (sp, x) in net and net[(sp, x)] not in vyshlo:
                    vyshlo.append(net[(sp, x)])
        return ostal

    tp, tt = set(prod["imena"]), set(test["imena"])
    tolko_p = bez_vremennyh("tolko_prod", sorted(x for x in tp - tt if not _pod(iskl.get("tolko_prod", []), x)))
    tolko_t = bez_vremennyh("tolko_test", sorted(x for x in tt - tp if not _pod(iskl.get("tolko_test", []), x)))
    fp, ft = prod.get("flagi", {}), test.get("flagi", {})
    flagi = sorted(x for x in tp & tt if (x in fp or x in ft) and fp.get(x) != ft.get(x) and not _pod(iskl.get("flag_raznye", []), x))
    chto = []
    if tolko_p:
        chto.append("только на проде: " + _spisok(tolko_p))
    if tolko_t:
        chto.append("только на стенде: " + _spisok(tolko_t))
    if flagi:
        chto.append("флаги разные: " + _spisok([f"{x} {fp.get(x, '—')}≠{ft.get(x, '—')}" for x in flagi]))
    if chto:
        return False, "; ".join(chto + vyshlo)
    itog = f"имён {len(tt)}, флагов {len(set(fp) | set(ft))} — совпало (исключения по списку)"
    if dop:                                    # зелёный, но временное видно в итоге: прод ещё без этих имён
        do = min(d for _, d, _ in dop)
        itog += f"; ВРЕМЕННО допущено до {do.isoformat()} (осталось {min(n for _, _, n in dop)} дн.): {_spisok(sorted(x for x, _, _ in dop))}"
    return True, itog


def raznica_shemy(zhivaya: list[str], svezhaya: list[str]) -> tuple[bool, str]:
    z, s = set(zhivaya), set(svezhaya)
    if not s:
        return False, "свежая база из db/init пустая — сверять не с чем"
    lishnee, net = sorted(z - s), sorted(s - z)
    if not lishnee and not net:
        tab = len({x.split("|")[1] for x in s if x.startswith("c|")})
        return True, f"таблиц {tab}, строк схемы {len(s)} — совпало с db/init"
    kratko = lambda xs: ", ".join("|".join(x.split("|")[:3]) for x in xs[:5])     # noqa: E731
    return False, (f"лишнее на стенде {len(lishnee)}: {kratko(lishnee)}; " if lishnee else "") + (f"нет на стенде {len(net)}: {kratko(net)}" if net else "")


def sha256_fajla(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sverit_ustanovku(ust: Path, rel: Path, fajly=FAJLY_USTANOVKI) -> tuple[bool, str]:
    raznye, svereno = [], 0
    for f in fajly:
        v, u = Path(rel) / f, Path(ust) / f
        if not v.is_file():
            continue
        svereno += 1
        if not u.is_file() or sha256_fajla(u) != sha256_fajla(v):
            raznye.append(f)
    if raznye:
        imena_ = ", ".join(raznye[:8]) + (f" и ещё {len(raznye) - 8}" if len(raznye) > 8 else "")
        return False, f"файлы Г1 в /opt не от этой версии ({len(raznye)} из {svereno}): {imena_} — поставить из этой версии (лист Г1), потом --povtor-g1"
    if not svereno:
        return False, "не проверено: в выпуске нет файлов стенда для сверки"
    return True, f"файлы стенда в /opt = эта версия ({svereno} по sha256)"


class Proverki:
    def __init__(self, env_dir: Path, rel: Path, sh, okr: dict, now=time.time, stend=None, iskl=None, ust=None, fajly_ust=FAJLY_USTANOVKI):
        self.env_dir, self.rel, self.sh, self.okr, self.now = env_dir, rel, sh, okr, now
        self.fajly_ust = tuple(fajly_ust)
        # Я3 (приёмка r5): код, который исполняется на хосте под пользователем стенда (у него ключ подписи), — из УСТАНОВЛЕННОЙ копии
        # (/opt/remlab-test, root): tools/apply-db-init.sh и playwright.stend.config.ts. Из выпуска — только db/init и спеки e2e.
        self.ust = Path(ust) if ust else HERE.parents[1]
        # Я1 (приёмка r5): исключения env — рядом с этим файлом (установленная копия стенда, root; менять — коммитом и переустановкой),
        # НЕ из выпуска под проверкой: кандидат не может сам себя оправдать (`{"tolko_prod": [".*"]}`)
        self.iskl = Path(iskl) if iskl else HERE / "g1-isklyucheniya.json"
        self.stend = stend or str(HERE / "stend.sh")

    def _out(self, r) -> str:
        return (r.stdout or b"").decode(errors="replace") if isinstance(r.stdout, (bytes, type(None))) else r.stdout

    def env_test(self, otkrytye=()) -> dict:
        # тот же способ, что у снимка прода: Config.Env контейнера (не printenv — он добавляет HOME, HOSTNAME и пр., и исключения прятали бы способ, а не настройку)
        r = self.sh([self.stend, "env-app"], timeout=60)
        if r.returncode:
            raise RuntimeError("env app стенда не прочитан")
        return imena(self._out(r), otkrytye)

    def sverka_env(self_) -> tuple[bool, str]:
        p = self_.env_dir / "state" / "g1" / "prod-env.json"
        try:
            prod = json.loads(p.read_text())
            assert isinstance(prod.get("imena"), list) and isinstance(prod.get("flagi"), dict)
        except (OSError, ValueError, AssertionError):
            return False, "не проверено: нет снимка имён env прода (state/g1/prod-env.json)"
        at = prod.get("at")                                    # Я6а: возраст — по времени снятия в самом снимке, не по mtime (touch не освежает)
        if type(at) is not int:
            return False, "не проверено: в снимке env прода нет времени снятия (at) — снять заново"
        if self_.now() - at > SNIMOK_MAKS_S:
            return False, "не проверено: снимок имён env прода старше 30 дней — снять заново"
        if at > self_.now() + 3600:
            return False, "не проверено: время снятия снимка env прода в будущем — снять заново"
        try:
            iskl = json.loads(self_.iskl.read_text())
            assert isinstance(iskl, dict)
        except (OSError, ValueError, AssertionError):
            return False, f"не проверено: нет списка исключений {self_.iskl.name} рядом с g1_proverki.py (установленная копия)"
        try:
            return sverit_env(prod, self_.env_test(iskl.get("flag_otkrytye", [])), iskl, self_.now())
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            return False, f"не проверено: {str(e)[:150]}"

    def psql(self, baza: str, sql: str, timeout=120):
        return self.sh([self.stend, "exec", "db", "psql", "-U", "remlab", "-d", baza, "-v", "ON_ERROR_STOP=1", "-At", "-c", sql], timeout=timeout)

    def shema(self) -> tuple[bool, str]:
        try:
            drop = f"DROP DATABASE IF EXISTS {SVERKA_BD} WITH (FORCE)"
            if self.psql("postgres", drop).returncode or self.psql("postgres", f"CREATE DATABASE {SVERKA_BD}").returncode:
                return False, "не проверено: временная база не создана"
            try:
                psql = f"{self.stend} exec db psql -U remlab -d {SVERKA_BD} -q -v ON_ERROR_STOP=1"
                init = self.ust / "tools" / "apply-db-init.sh"
                if not init.is_file():
                    return False, f"не проверено: нет установленного {init}"
                r = self.sh(["bash", str(init)],
                            env={"TEST_ENV_DIR": str(self.env_dir), "PSQL_CMD": psql, "DB_INIT_DIR": str(self.rel / "db/init")}, timeout=300)
                if r.returncode:
                    return False, "не проверено: db/init выпуска не лёг на чистую базу"
                z, s = self.psql("remlab", SQL_SHEMA), self.psql(SVERKA_BD, SQL_SHEMA)
                if z.returncode or s.returncode:
                    return False, "не проверено: схема не прочитана"
                return raznica_shemy(self._out(z).splitlines(), self._out(s).splitlines())
            finally:
                self.psql("postgres", drop)
        except (OSError, subprocess.SubprocessError) as e:
            return False, f"не проверено: {type(e).__name__}"

    def ustanovka(self) -> tuple[bool, str]:
        """Я7: файлы стенда в установленной копии = эти же файлы версии под проверкой (sha256). Нет файла в выпуске (старый выпуск) — не сравнимо, пропуск."""
        return sverit_ustanovku(self.ust, self.rel, self.fajly_ust)

    def brauzer(self) -> tuple[bool, str]:
        nm = self.okr.get("G1_NODE_MODULES", "")
        pw = Path(nm) / ".bin" / "playwright"
        if not nm or not os.path.isabs(nm) or not pw.exists():
            return False, "не проверено: Playwright не настроен (G1_NODE_MODULES в stend.env)"
        tok = self.okr.get("TEST_ACCESS_TOKEN", "")
        if not tok:
            return False, "не проверено: нет личной ссылки стенда"
        # браузеры — по PLAYWRIGHT_BROWSERS_PATH из stend.env (README); stend.env не в окружении службы — без проброса Playwright
        # искал их в HOME стенда и падал «Executable doesn't exist» (Г1 красный 23.12)
        bp = self.okr.get("PLAYWRIGHT_BROWSERS_PATH", "")
        if bp and not os.path.isabs(bp):
            return False, "не проверено: PLAYWRIGHT_BROWSERS_PATH в stend.env — не абсолютный путь"
        ust_cfg = self.ust / "playwright.stend.config.ts"
        if not ust_cfg.is_file():
            return False, f"не проверено: нет установленного {ust_cfg}"
        # Г1 красный 24.12: выпуск распаковали списком без lib/metrika.ts, а спека его импортирует — Playwright не загрузил спеку, итога нет.
        # Распаковка делается один раз на версию (повтор Г1 её не обновляет), поэтому перед запуском — все файлы списка на месте.
        net = [f for f in FAJLY_BRAUZERA if not (self.rel / f).exists()]
        if net:
            return False, f"не проверено: в выпуске нет {', '.join(net)} — распакован без них (после новой установки кода нужна распаковка заново)"
        if not (self.rel / "e2e" / "stend").is_dir():
            return False, "не проверено: в выпуске нет e2e/stend"
        cfg = self.rel / G1_KONFIG                             # рядом со спеками: testDir и node_modules — как у конфига выпуска
        t = cfg.with_name(cfg.name + ".tmp")
        t.write_bytes(ust_cfg.read_bytes())
        os.replace(t, cfg)
        link = self.rel / "node_modules"                       # Я6в: ссылка — только на G1_NODE_MODULES; папка в выпуске — отказ
        if link.exists() and not link.is_symlink():
            return False, "не проверено: в выпуске node_modules — не ссылка"
        if not link.is_symlink() or os.readlink(link) != nm:
            t = link.with_name("node_modules.tmp")
            if t.is_symlink():
                t.unlink()
            t.symlink_to(nm)
            os.replace(t, link)
        okr = {"STEND_BASE_URL": self.okr.get("TEST_PUBLIC_URL") or "https://192.168.0.44:8443", "STEND_KUKA": tok, "CI": "1"}
        if bp:
            okr["PLAYWRIGHT_BROWSERS_PATH"] = bp
        try:
            r = self.sh([str(pw), "test", "-c", str(cfg)], env=okr, timeout=BRAUZER_S, cwd=str(self.rel))
        except subprocess.TimeoutExpired:
            return False, f"браузер дольше {BRAUZER_S // 60} мин"
        except OSError as e:
            return False, f"не проверено: {type(e).__name__}"
        hvost = ESC_RE.sub("", self._out(r)).replace(tok, "***")
        try:                                                   # текст ошибки (чей хост, какой код) — в файл: в строку итога влезают лишь имена тестов
            (self.env_dir / "state" / "g1").mkdir(parents=True, exist_ok=True)
            (self.env_dir / "state" / "g1" / BRAUZER_OTCHET).write_text(hvost[-200_000:], encoding="utf-8")
        except OSError:
            pass
        itog = [s.strip() for s in hvost.splitlines() if re.search(r"\b\d+ (passed|failed|flaky|skipped|interrupted|did not run)\b", s)]
        upali = [s.strip() for s in hvost.splitlines() if re.match(r"\s*\d+\) ", s)]
        chislo = {k: sum(int(m) for s in itog for m in re.findall(r"\b(\d+) " + k + r"\b", s))
                  for k in ("passed", "failed", "flaky", "skipped", "interrupted", "did not run")}
        if r.returncode == 0 and chislo["passed"] >= BRAUZER_MIN and not any(v for k, v in chislo.items() if k != "passed"):
            return True, " · ".join(itog)[:200]
        if r.returncode == 0 and not upali and itog:   # Я2: код 0, но прошло меньше нужного или что-то пропущено — не зелёный
            return False, (f"прошло {chislo['passed']} из нужных ≥ {BRAUZER_MIN}, пропущено/не шло "
                           f"{chislo['skipped'] + chislo['did not run'] + chislo['interrupted']}: " + " · ".join(itog))[:300]
        return False, ("; ".join(upali[:4]) or " · ".join(itog) or ("Playwright не дал итога" + oshibka_playwright(hvost, r.returncode)))[:300]

    def vse(self) -> dict[str, tuple[bool, str]]:
        return {"g1_ustanovka": self.ustanovka(), "g1_env": self.sverka_env(), "g1_shema": self.shema(), "g1_brauzer": self.brauzer()}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["imena"]:
        try:                                                     # белый список флагов с «секретным» именем — из исключений рядом
            otkr = json.loads((HERE / "g1-isklyucheniya.json").read_text()).get("flag_otkrytye", [])
        except (OSError, ValueError, AttributeError):
            otkr = []
        d = imena(sys.stdin.read(), otkr)
        d["at"] = int(time.time())
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return 0
    if argv[:1] == ["ustanovka"] and len(argv) in (2, 3):         # лист директора: сверка /opt ↔ распаковка выпуска без sudo, без запуска проверок
        ok, t = sverit_ustanovku(Path(argv[2]) if len(argv) == 3 else HERE.parents[1], Path(argv[1]))
        print(("OK " if ok else "НЕТ ") + t)
        return 0 if ok else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
