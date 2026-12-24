#!/usr/bin/env python3
"""Z101 Г2: исполнитель ворот — служба `remlab-vorota-exec` на Hetzner (свой пользователь; Docker есть только у него, у бота — нет).
Кодом, без модели. Выкладывает сайт ТОЛЬКО по решению, подписанному ключом ворот (бот @remlabpush_bot, `vorota_bot.py`), и только
версию с записью «тест зелёный» стенда (`zelenyj.py`). Сам ничего не решает: нет решения — нет выкладки.

  vorota_exec.py          # таймер раз в минуту: новые решения → «сейчас» выкладывает, «ночью» — откладывает в noch/ozhidaet.json
  vorota_exec.py noch     # 02:00 МСК (OnCalendar=*-*-* 02:00:00 Europe/Moscow): отложенное — ровно тот digest, что согласован
  vorota_exec.py proba    # что сделал бы — без записи и без выкладки

Проверки решения: подпись ключом ворот (пространство remlab-vyklad), ровно поля бота, deystvie=vyklad, chat_id владельца, срок не истёк
и не дальше 36 ч, nonce 32 hex и ещё не встречался (журнал nonce пишется ДО действия, с fsync: сбой не повторит выкладку);
запись «тест зелёный» — подпись стенда, те же байты (sha256), что показал бот, та же версия/digest/образ/db_init;
образ — из разрешённого репозитория и строго по digest; версия не в списке провалившихся; db/init на сервере = подписанному.
Выкладка — `deploy-remote.sh` (тот же путь, что у deploy.sh и CI) под общим замком /opt/remlab/.deploy.lock;
потом три проверки здоровья (/api/health = 200 и version = SHA). Не прошло — версия в провалившиеся, откат на действующий
до неё релиз (если он сам не провалившийся — тогда только ❗ владельцу). Отложенное ночное и действующий релиз — разные записи;
выкладка более новой версии гасит более старое ночное согласие. Итог каждого шага — уведомление владельцу (бот отправит).
Конфиг — один закреплённый файл KONFIG (на запись только владельцу; путей из аргументов не берёт)."""
from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "test-env"))
import vorota_bot as VB  # noqa: E402
import zelenyj as ZL  # noqa: E402

KONFIG = "/etc/remlab-vorota/exec.json"
SROK_MAKS = 36 * 3600
PUTI = ("resheniya", "vhod_zelenyj", "svoe", "vypusk_dlya_bota", "uvedomleniya", "vorota_allowed_signers", "stend_allowed_signers",
        "db_init", "deploy", "zamok")
NONCE_RE = re.compile(r"^[0-9a-f]{32}$")
ZAMOK_S = 900          # ждать общий замок выкладки
DEPLOY_S = 1800        # один deploy-remote.sh; худший проход = замок + deploy + откат (deploy) + здоровье ≈ 77 мин < TimeoutStartSec юнитов (С4)
OKRUZHENIE = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"}


class Sboj(Exception):
    pass


class Otkaz(Exception):
    """решение не исполняется; текст — причина"""


class NeNachato(Exception):
    """deploy-remote.sh не запустился (нет файла, нет прав): прод не тронут — версия не провалившаяся, откат не нужен"""


def konfig_chitat(put: str) -> dict:
    try:
        k = json.loads(VB.fajl_zakryt(put, "конфиг исполнителя", 0o644))
    except VB.Sboj as e:
        raise Sboj(str(e)) from None
    except ValueError:
        raise Sboj("конфиг исполнителя — не JSON") from None
    net = [x for x in PUTI if not isinstance(k.get(x), str) or not os.path.isabs(k[x])]
    if type(k.get("chat_id")) is not int:
        net.append("chat_id (число)")
    if not isinstance(k.get("health_url"), str) or not k["health_url"].startswith("https://"):
        net.append("health_url (https)")
    if not isinstance(k.get("obrazy"), list) or not k["obrazy"] or not all(isinstance(x, str) and re.fullmatch(r"[a-z0-9./_-]+", x) for x in k["obrazy"]):
        net.append("obrazy (разрешённые репозитории образов)")
    if net:
        raise Sboj("в конфиге исполнителя нет: " + ", ".join(net))
    return k


def zdorovye_http(url: str, sha: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            kod, telo = r.status, r.read(4096).decode(errors="replace")
    except Exception as e:  # noqa: BLE001 — любая ошибка сети = «нездоров»
        return False, type(e).__name__
    try:
        ver = json.loads(telo).get("version")
    except (ValueError, AttributeError):
        ver = None
    return (kod == 200 and ver == sha), f"HTTP {kod}, version {str(ver)[:12]}"


class Ispolnitel:
    def __init__(self, k: dict, proba=False, run=subprocess.run, zdorovye=zdorovye_http, now=time.time, pauza=10.0, son=time.sleep):
        self.k, self.proba, self.run, self.zdorovye, self.now, self.pauza, self.son = k, proba, run, zdorovye, now, pauza, son
        self.svoe = Path(k["svoe"])
        self.soobshcheno = []

    # --- записи ---
    def zapisat(self, p: Path, b: bytes):
        if self.proba:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        t = p.with_name(p.name + ".tmp")
        with open(t, "wb") as f:
            f.write(b)
            f.flush()
            os.fsync(f.fileno())
        os.replace(t, p)

    def chitat(self, p: Path):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def nonce_byli(self) -> dict:
        p = self.svoe / "nonce.log"
        out = {}
        for s in p.read_text(encoding="utf-8").splitlines() if p.exists() else []:
            n, _, chto = s.partition(" ")
            out[n] = chto
        return out

    def nonce_zapisat(self, nonce: str, chto: str):
        if self.proba:
            return
        self.svoe.mkdir(parents=True, exist_ok=True)
        with open(self.svoe / "nonce.log", "a", encoding="utf-8") as f:
            f.write(f"{nonce} {chto}\n")
            f.flush()
            os.fsync(f.fileno())

    def provalennye(self) -> set:
        p = self.svoe / "provalennye.txt"
        return set(p.read_text(encoding="utf-8").split()) if p.exists() else set()

    def provalilas(self, sha: str):
        if not self.proba:
            with open(self.svoe / "provalennye.txt", "a", encoding="utf-8") as f:
                f.write(sha + "\n")

    def skazat(self, tekst: str):
        self.soobshcheno.append(tekst)
        print(tekst)
        if not self.proba:
            imya = f"{int(self.now() * 1000)}-exec-{len(self.soobshcheno)}.json"
            self.zapisat(Path(self.k["uvedomleniya"]) / imya, VB.kanon({"tekst": tekst, "ot": "исполнитель ворот"}))

    def dejstvuyushchij(self):
        return self.chitat(self.svoe / "dejstvuyushchij.json")

    def zapomnit_dejstvuyushchij(self, rel: dict):
        b = VB.kanon(rel)
        self.zapisat(self.svoe / "dejstvuyushchij.json", b)
        self.zapisat(Path(self.k["vypusk_dlya_bota"]), b)           # бот предлагает только версии ≠ действующей

    # --- проверка решения ---
    def proverit(self, p: Path) -> dict:
        dannye, sig = p.read_bytes(), Path(str(p) + ".sig").read_bytes()
        try:
            d = ZL.proverit_bajty(dannye, sig, Path(self.k["vorota_allowed_signers"]), VB.NS_SAJT, VB.PODPISANT)
        except ZL.Otkaz as e:
            raise Otkaz(f"подпись ворот: {e}") from None
        if sorted(d) != sorted(VB.POLYA_SAJT):
            raise Otkaz("поля решения не те, что подписывает бот")
        if d["deystvie"] != "vyklad" or d["rezhim"] not in VB.REZHIMY:
            raise Otkaz("действие/режим решения не выкладка сайта")
        if not ZL.SHA_RE.fullmatch(str(d["sha"])) or not ZL.DIGEST_RE.fullmatch(str(d["digest"])):   # З1: версия идёт в окружение deploy-remote.sh
            raise Otkaz("версия решения не 40 hex или digest не sha256:64 hex")
        if type(d["at"]) is not int:
            raise Otkaz("время решения не число")
        if d["chat_id"] != self.k["chat_id"] or type(d["chat_id"]) is not int:
            raise Otkaz("решение не из чата владельца")
        if not NONCE_RE.fullmatch(str(d["nonce"])) or d["nonce"] != p.stem:
            raise Otkaz("nonce решения не тот")
        if type(d["srok"]) is not int or d["srok"] < self.now():
            raise Otkaz("срок решения истёк")
        if d["srok"] > self.now() + SROK_MAKS:
            raise Otkaz("срок решения дальше 36 ч")
        if not any(d["image"] == f"{r}@{d['digest']}" for r in self.k["obrazy"]):
            raise Otkaz("образ не из разрешённого репозитория или не по digest")
        z = Path(self.k["vhod_zelenyj"]) / (str(d["digest"])[7:] + ".json")
        try:
            zb = z.read_bytes()
            zap = ZL.proverit(zb, Path(str(z) + ".sig").read_bytes(), Path(self.k["stend_allowed_signers"]), d["digest"], d["sha"])
        except (ZL.Otkaz, OSError) as e:
            raise Otkaz(f"запись «тест зелёный»: {e}") from None
        if VB.sha256(zb) != d["zapis_sha256"]:
            raise Otkaz("запись «тест зелёный» не та, что показал бот")
        if (zap["image"], zap["db_init_sha256"]) != (d["image"], d["db_init_sha256"]):
            raise Otkaz("образ или db/init решения ≠ записи теста")
        if d["sha"] in self.provalennye():
            raise Otkaz(f"версия {d['sha'][:12]} уже проваливалась на проде — не выкладываю")
        return d

    def proverit_db_init(self, d: dict):
        try:
            h = ZL.hesh_db_init(Path(self.k["db_init"]))
        except ZL.Otkaz as e:
            raise Otkaz(str(e)) from None
        if h != d["db_init_sha256"]:
            raise Otkaz("db/init на сервере ≠ проверенному на стенде (приедет вместе с полным манифестом выпуска)")

    # --- выкладка ---
    def zamok(self):
        f = open(os.devnull if self.proba else self.k["zamok"], "a")
        konec = time.monotonic() + ZAMOK_S
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return f
            except BlockingIOError:
                if time.monotonic() > konec:
                    f.close()
                    raise Otkaz(f"замок выкладки занят дольше {ZAMOK_S // 60} минут (идёт другая выкладка или cleanup) — нажмите снова") from None
                self.son(5)

    def deploy(self, image: str, sha: str) -> tuple[bool, str]:
        if self.proba:
            return True, "проба"
        if not ZL.SHA_RE.fullmatch(sha or ""):
            raise NeNachato(f"версия {sha[:20]!r} не 40 hex — в deploy-remote.sh не отдаю")
        try:
            r = self.run([self.k["deploy"]], env=dict(OKRUZHENIE, HOME=str(self.svoe), REMLAB_IMAGE=image, APP_VERSION=sha),
                         capture_output=True, text=True, timeout=DEPLOY_S, stdin=subprocess.DEVNULL)
        except OSError as e:                                   # С1: файла нет / нет прав — процесс не стартовал, прод не тронут
            raise NeNachato(f"deploy-remote.sh не запускается ({type(e).__name__})") from None
        except subprocess.TimeoutExpired:                      # С1: завис — прод в неизвестном состоянии: как провал, с откатом
            return False, f"deploy-remote.sh завис дольше {DEPLOY_S // 60} мин"
        except subprocess.SubprocessError as e:
            return False, f"deploy-remote.sh: {type(e).__name__}"
        hvost = ((r.stdout or "") + (r.stderr or ""))[-300:].strip().replace("\n", " · ")
        return r.returncode == 0, hvost

    def zdorov(self, sha: str) -> tuple[bool, str]:
        if self.proba:
            return True, "проба"
        poslednee = ""
        for i in range(3):
            if i:
                self.son(self.pauza)
            ok, poslednee = self.zdorovye(self.k["health_url"], sha)
            if not ok:
                return False, f"проверка {i + 1}/3: {poslednee}"
        return True, poslednee

    def vylozhit(self, d: dict) -> bool:
        """под замком: deploy → 3 проверки здоровья → действующий; провал — откат на прежний (не провалившийся)"""
        self.proverit_db_init(d)
        f = self.zamok()
        try:
            prev = self.dejstvuyushchij()
            if prev and prev.get("sha") == d["sha"]:
                self.skazat(f"Сайт {d['sha'][:12]} уже действует — выкладывать нечего.")
                return True
            if prev and type(prev.get("reshenie_at")) is int and d["at"] < prev["reshenie_at"]:       # С2: старое решение не откатывает новое
                raise Otkaz(f"решение старее действующего релиза {str(prev.get('sha'))[:12]} — не выкладываю")
            ok, hvost = self.deploy(d["image"], d["sha"])
            zd = self.zdorov(d["sha"]) if ok else (False, "deploy-remote.sh: " + hvost)
            if zd[0]:
                self.zapomnit_dejstvuyushchij({"sha": d["sha"], "digest": d["digest"], "image": d["image"], "nonce": d["nonce"],
                                               "reshenie_at": d["at"], "at": int(self.now()),
                                               "prev": prev and {x: prev.get(x) for x in ("sha", "digest", "image", "reshenie_at")}})
                self.skazat(f"✅ Сайт выложен: версия {d['sha'][:12]}, digest {d['digest'][7:19]}…; здоровье 3/3.")
                return True
            self.provalilas(d["sha"])
            self.otkatit(prev, f"версия {d['sha'][:12]} не прошла: {zd[1]}")
            return False
        finally:
            f.close()

    def otkatit(self, prev, prichina: str):
        if not prev or not prev.get("image") or not prev.get("sha"):
            self.skazat(f"❗ Выкладка не удалась ({prichina}); прежнего релиза в записи нет — откатывать не на что, нужен человек.")
            return
        if prev["sha"] in self.provalennye():
            self.skazat(f"❗ Выкладка не удалась ({prichina}); прежний {prev['sha'][:12]} тоже проваливался — не откатываю, нужен человек.")
            return
        try:
            ok, hvost = self.deploy(prev["image"], prev["sha"])
        except NeNachato as e:
            self.skazat(f"❗❗ Выкладка не удалась ({prichina}), а откат на {prev['sha'][:12]} не запустился ({e}) — нужен человек.")
            return
        zd = self.zdorov(prev["sha"]) if ok else (False, hvost)
        if zd[0]:
            self.zapomnit_dejstvuyushchij(dict(prev, at=int(self.now()), otkat=True))
            self.skazat(f"❗ Выкладка не удалась ({prichina}); откатил на {prev['sha'][:12]}, здоровье 3/3.")
        else:
            self.provalilas(prev["sha"])
            self.skazat(f"❗❗ Выкладка не удалась ({prichina}), и откат на {prev['sha'][:12]} не поднялся ({zd[1]}) — нужен человек.")

    # --- проходы ---
    def resheniya(self):
        p = Path(self.k["resheniya"])
        return sorted(p.glob("*.json")) if p.is_dir() else []

    def vylozhit_skazat(self, d: dict, chto: str) -> bool:
        """С1: vylozhit без падения прохода — любой сбой → ❗ владельцу (нажатие уже потрачено, он должен знать)"""
        try:
            return self.vylozhit(d)
        except (Otkaz, NeNachato) as e:
            self.skazat(f"❗ {chto} {d['sha'][:12]} не начата: {e}")
        except Exception as e:  # noqa: BLE001 — служба не падает молча посреди решений
            self.skazat(f"❗ {chto} {d['sha'][:12]}: сбой исполнителя ({type(e).__name__}: {str(e)[:200]}) — проверьте прод.")
        return False

    def projti(self) -> int:
        byli = self.nonce_byli()
        novye = []
        for p in self.resheniya():
            if p.stem in byli or not Path(str(p) + ".sig").exists():
                continue
            try:
                novye.append((self.proverit(p), p))
            except (Otkaz, OSError) as e:
                self.nonce_zapisat(p.stem, "otkaz")
                self.skazat(f"❗ Решение выкладки {p.stem[:8]} не принято: {e}")
        novye.sort(key=lambda x: (x[0]["at"], x[0]["nonce"]))      # С2: по времени подписи, не по случайному nonce в имени
        zameneny = set()
        for rezhim in ("nochyu", "seychas"):                         # из нескольких решений одного режима действует последнее
            odnogo = [x for x in novye if x[0]["rezhim"] == rezhim]
            for d, _p in odnogo[:-1]:
                zameneny.add(d["nonce"])
                self.nonce_zapisat(d["nonce"], "zameneno")
                self.skazat(f"Решение на {d['sha'][:12]} ({VB.REZHIMY[rezhim]}) заменено более новым на {odnogo[-1][0]['sha'][:12]}.")
        for d, p in novye:
            if d["nonce"] in zameneny:
                continue
            if d["rezhim"] == "nochyu":
                self.nonce_zapisat(d["nonce"], "noch")
                st = self.chitat(self.svoe / "noch" / "ozhidaet.json")
                if st and st["at"] > d["at"]:
                    self.skazat(f"❗ Ночное решение на {d['sha'][:12]} старее уже отложенного {st['sha'][:12]} — не беру.")
                    continue
                if st:
                    self.skazat(f"Ночное согласие на {st['sha'][:12]} заменено новым ({d['sha'][:12]}).")
                self.zapisat(self.svoe / "noch" / "ozhidaet.json", VB.kanon({"reshenie": p.name, "sha": d["sha"], "at": d["at"]}))
                self.skazat(f"Сайт {d['sha'][:12]} выложу ночью в 02:00 МСК.")
                continue
            self.nonce_zapisat(d["nonce"], "seychas")
            if self.vylozhit_skazat(d, "Выкладка"):
                self.pogasit_nochnoe(d)
        return 0

    def pogasit_nochnoe(self, d: dict):
        st = self.chitat(self.svoe / "noch" / "ozhidaet.json")
        if st and st["at"] <= d["at"]:
            if not self.proba:
                os.replace(self.svoe / "noch" / "ozhidaet.json", self.svoe / "noch" / f"annulirovano-{int(self.now())}.json")
            self.skazat(f"Ночное согласие на {st['sha'][:12]} погашено: выложена более новая {d['sha'][:12]}.")

    def noch(self) -> int:
        st = self.chitat(self.svoe / "noch" / "ozhidaet.json")
        if not st:
            print("ночью выкладывать нечего")
            return 0
        if not self.proba:
            os.replace(self.svoe / "noch" / "ozhidaet.json", self.svoe / "noch" / f"vzyato-{int(self.now())}.json")
        p = Path(self.k["resheniya"]) / str(st.get("reshenie"))
        try:
            d = self.proverit(p)                         # заново: срок, провалившиеся, запись теста — на момент 02:00
            if d["rezhim"] != "nochyu" or d["sha"] != st["sha"]:
                raise Otkaz("отложенное не совпадает с решением")
        except (Otkaz, OSError) as e:
            self.skazat(f"❗ Ночная выкладка {str(st.get('sha'))[:12]} не сделана: {e}")
            return 0
        self.vylozhit_skazat(d, "Ночная выкладка")
        return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        isp = Ispolnitel(konfig_chitat(KONFIG), proba=argv[:1] == ["proba"])
        os.umask(0o027)
        return isp.noch() if argv[:1] == ["noch"] else isp.projti()
    except (Sboj, OSError) as e:
        print(f"СБОЙ · {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
