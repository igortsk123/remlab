#!/usr/bin/env python3
"""Z177-q10 · модели страниц /lab/* на тест-стенде: копия ОДНОЙ партии с прода (только чтение) + строка `mesh_audit_batches` в базе СТЕНДА.

Зачем. /lab/mesh-audit и /lab/mesh-check показывают «крутить 3D» только когда в БАЗЕ есть активная партия (`mesh_audit_batches`: token, batch, status=active, skus)
и файлы лежат в `/test/mesh-audit/releases/<токен 16 hex>/<папка товара>/model.glb` (`lib/mesh-audit/repo-batches.ts: servedSkus`, `app/lab/mesh-audit/page.tsx`).
У стенда своя база и нет файлов — карточки без 3D. Caddy стенда отдаёт этот путь (`render_caddyfile.py`, LAB_MODELI), здесь — файлы и строка.

  python3 stend_lab_modeli.py --proba      # ничего не пишет: какая партия, сколько весит, куда ляжет, что будет записано в базу
  python3 stend_lab_modeli.py --vypolnit   # копия → проверка sha256 по manifest.json → одна транзакция в базу стенда
  python3 stend_lab_modeli.py --otkat      # снять строку партии в базе стенда и каталог ИМЕННО этой партии
  python3 stend_lab_modeli.py --selftest   # чистые правила

ПРАВИЛА.
  * Прод — ТОЛЬКО чтение: `ssh` с фиксированным набором команд (`docker exec … psql` с `default_transaction_read_only=on`, `du`, `find`, `cat`, `tar -cf -`); любая другая
    команда или `;` `&` `|` `>` `<` `$` `rm` `mv` в ней — отказ до запуска. Партия переносится потоком `tar` (ключа прода у владельца стенда нет и не нужно).
  * Удаляется только `<корень стенда>/test/mesh-audit/releases/<16 hex>` и `….staging` (как `deletable` в `tools/scout/mesh_audit_publish.py`); путь собирается из проверенного токена.
  * Отказ, если партия > 5 ГБ или после копии на диске стенда останется < 8 ГБ.
  * Запись в базу — ОДНА транзакция, идемпотентно (`on conflict (token)`); прежняя активная строка стенда становится `retiring`, как при публикации. Секреты и соединение с базой не читаются
    и не печатаются: база — через `stend.sh psql` (у стенда своя), от пользователя remlab-test.
  * От root (лист sudo): ssh к проду — от `SUDO_USER`, запись на стенд — от `remlab-test`. Без root — всё от текущего пользователя (разработка и тесты).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

PROD = "root@89.167.127.0"
PROD_PORT = "22222"                # ssh прода слушает 22222 (deployment.md; mesh_audit_publish.py, publish_rt.sh) — не полагаемся на ~/.ssh/config учётки
PROD_ROOT = "/opt/remlab/test/mesh-audit/releases"
PROD_DB = "remlab-db"
STEND_USER = "remlab-test"
STEND_DEFAULT = "/mnt/test-sreda/stend"
STEND_SH_DEFAULT = "/opt/remlab-test/infra/test-env/stend.sh"
TOKEN_RE = re.compile(r"^[0-9a-f]{16}$")
LIMIT_BYTES = 5 * 2**30            # размер партии не больше
MIN_FREE_AFTER = 8 * 2**30         # после копии на диске стенда остаётся не меньше
SEP = "#"                          # разделитель в строке партии (concat_ws): `|` в ssh-команду нельзя; skus — последний, внутри него разделитель не делит


class Otkaz(Exception):
    """Понятный отказ: ничего не записано или записанное уже возвращено."""


# ───────────────────────── чистые правила ─────────────────────────

def token_ok(token: str) -> bool:
    return bool(TOKEN_RE.match(token or ""))


def prod_dir(token: str) -> str:
    if not token_ok(token):
        raise ValueError(f"плохой токен партии: {token!r}")
    return f"{PROD_ROOT}/{token}"


def dest_root(stend: str) -> str:
    return stend.rstrip("/") + "/test/mesh-audit/releases"


def dest_dir(stend: str, token: str, staging: bool = False) -> str:
    if not token_ok(token):
        raise ValueError(f"плохой токен партии: {token!r}")
    return f"{dest_root(stend)}/{token}" + (".staging" if staging else "")


def deletable(path: str, stend: str) -> bool:
    """Удалять можно только `<корень>/<hex16>` и `<корень>/<hex16>.staging` — ничего выше и рядом."""
    root = dest_root(stend) + "/"
    return path.startswith(root) and bool(re.match(r"^[0-9a-f]{16}(\.staging)?$", path[len(root):]))


def razmer_ok(nbytes: int) -> bool:
    return 0 < nbytes <= LIMIT_BYTES


def mesto_ok(free: int, nbytes: int) -> bool:
    return free - nbytes >= MIN_FREE_AFTER


PROD_OK = re.compile(r"^(docker exec -e PGOPTIONS='-c default_transaction_read_only=on' -i " + PROD_DB + r" psql -U remlab -d remlab -tA -c \"[^\"]+\"|du -sb /opt/remlab/test/mesh-audit/releases/[0-9a-f]{16}"
                     r"|find /opt/remlab/test/mesh-audit/releases/[0-9a-f]{16} -type f -name model\.glb|cat /opt/remlab/test/mesh-audit/releases/[0-9a-f]{16}/manifest\.json"
                     r"|tar -C /opt/remlab/test/mesh-audit/releases -cf - [0-9a-f]{16})$")
PROD_BAD = re.compile(r"[;&|<>`$\n]|\brm\b|\bmv\b|\bdd\b|\bchmod\b|\bchown\b|\btee\b|\binsert\b|\bupdate\b|\bdelete\b|\bdrop\b|\balter\b|\btruncate\b", re.I)


def prod_cmd_ok(cmd: str) -> bool:
    """Команда на прод — только из белого списка (чтение) и без опасных знаков/слов."""
    return bool(PROD_OK.match(cmd)) and not PROD_BAD.search(cmd.replace("default_transaction_read_only", ""))


SQL_PROD = ("select concat_ws('" + SEP + "', batch, token, status, coalesce(files_total,0), coalesce(bytes_total,0), coalesce(skus::text,'-')) "
            "from mesh_audit_batches where status in ('active','retiring') order by id desc")
PROD_PSQL = "docker exec -e PGOPTIONS='-c default_transaction_read_only=on' -i " + PROD_DB + " psql -U remlab -d remlab -tA -c \"" + SQL_PROD + "\""


def razobrat_stroki(text: str) -> list[dict]:
    """Строки `batch#token#status#files#bytes#skus` (skus — JSON-список или «-» = без списка)."""
    rows = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        p = ln.split(SEP, 5)
        if len(p) != 6 or not p[0].isdigit() or not token_ok(p[1]) or not p[3].isdigit() or not p[4].isdigit():
            raise Otkaz(f"не разобрал строку партии: {ln[:80]!r}")
        skus = None
        if p[5] != "-":
            try:
                skus = json.loads(p[5])
            except ValueError as e:
                raise Otkaz(f"skus не JSON ({p[1]}): {e}") from e
            if not isinstance(skus, list) or not all(isinstance(x, str) and x for x in skus):
                raise Otkaz(f"skus партии {p[1]} — не список строк")
        rows.append({"batch": int(p[0]), "token": p[1], "status": p[2], "files_total": int(p[3]), "bytes_total": int(p[4]), "skus": skus})
    return rows


def vybor_partii(rows: list[dict], token: str | None = None) -> dict:
    """Одна партия: заданная токеном, иначе единственная активная. Ничего подходящего или несколько активных — отказ."""
    if token is not None:
        if not token_ok(token):
            raise Otkaz(f"токен {token!r} не из 16 hex")
        hit = [r for r in rows if r["token"] == token]
        if not hit:
            raise Otkaz(f"на проде нет активной/уходящей партии с токеном {token}")
        return hit[0]
    act = [r for r in rows if r["status"] == "active"]
    if len(act) != 1:
        raise Otkaz(f"на проде активных партий {len(act)}, нужна ровно одна (или укажите --token)")
    return act[0]


def put_ok(rel: str) -> bool:
    """Путь из manifest.json: относительный, без `..`, без пустых и скрытых частей."""
    parts = rel.split("/")
    return bool(rel) and not rel.startswith("/") and all(p and not p.startswith(".") for p in parts)


def proverit_katalog(path: str, manifest: dict) -> list[str]:
    """Расхождения каталога с manifest.json (размер и sha256 каждого файла); пусто — всё совпало."""
    bad = []
    for rel, meta in manifest.items():
        if not put_ok(rel):
            bad.append(f"плохой путь в manifest: {rel!r}")
            continue
        f = os.path.join(path, rel)
        if not os.path.isfile(f):
            bad.append(f"нет файла {rel}")
            continue
        if os.path.getsize(f) != meta.get("bytes"):
            bad.append(f"{rel}: размер")
            continue
        h = hashlib.sha256()
        with open(f, "rb") as fh:
            for ch in iter(lambda: fh.read(1 << 20), b""):
                h.update(ch)
        if h.hexdigest() != meta.get("sha"):
            bad.append(f"{rel}: sha256")
    return bad


def sql_vkl(row: dict, n_files: int, nbytes: int) -> str:
    """Одна транзакция: прежняя активная строка → retiring, партия → active (идемпотентно по token)."""
    t, b = row["token"], row["batch"]
    if not token_ok(t) or not isinstance(b, int) or not isinstance(n_files, int) or not isinstance(nbytes, int):
        raise ValueError("sql_vkl: токен/числа")
    if row["skus"] is None:
        skus = "null"
    else:
        js = json.dumps(row["skus"], ensure_ascii=False)
        if "$sk$" in js:
            raise ValueError("sql_vkl: «$sk$» в skus")
        skus = f"$sk${js}$sk$::jsonb"
    return (
        "begin;\n"
        f"update mesh_audit_batches set status = 'retiring', updated_at = now() where status = 'active' and token <> '{t}';\n"
        "insert into mesh_audit_batches (batch, token, status, files_total, files_done, bytes_total, skus, requested_at, activated_at, updated_at)\n"
        f"values ({b}, '{t}', 'active', {n_files}, {n_files}, {nbytes}, {skus}, now(), now(), now())\n"
        "on conflict (token) do update set batch = excluded.batch, status = 'active', files_total = excluded.files_total, files_done = excluded.files_done,\n"
        "  bytes_total = excluded.bytes_total, skus = excluded.skus, error = null, removed_at = null, activated_at = coalesce(mesh_audit_batches.activated_at, now()), updated_at = now();\n"
        "commit;\n"
    )


def sql_snyat(token: str) -> str:
    if not token_ok(token):
        raise ValueError("sql_snyat: токен")
    return f"begin;\ndelete from mesh_audit_batches where token = '{token}';\ncommit;\n"


SQL_STEND = SQL_PROD + ";\n"


# ───────────────────────── мир: ssh, диск стенда, база стенда ─────────────────────────

class Sreda:
    """Всё, что трогает внешний мир. В тестах подменяется целиком."""

    def __init__(self):
        self.stend = os.environ.get("TEST_ENV_DIR") or STEND_DEFAULT
        self.stend_sh = os.environ.get("STEND_SH") or STEND_SH_DEFAULT
        self.root = os.geteuid() == 0
        self.kto = os.environ.get("SUDO_USER") if self.root else None
        if self.root and (not self.kto or self.kto == "root"):
            raise Otkaz("от root нужен SUDO_USER (sudo bash <лист> <режим> из своей учётки)")

    # прод: только чтение
    def _ssh(self, cmd: str) -> list[str]:
        if not prod_cmd_ok(cmd):
            raise ValueError(f"ОТКАЗ: команда на прод вне белого списка: {cmd[:80]}")
        a = ["ssh", "-p", PROD_PORT, "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", PROD, cmd]
        return (["sudo", "-n", "-u", self.kto] + a) if self.kto else a

    def prod(self, cmd: str, timeout: int = 300) -> str:
        r = subprocess.run(self._ssh(cmd), capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise Otkaz(f"прод: {cmd.split()[0]} → код {r.returncode}: {r.stderr.strip()[:160]}")
        return r.stdout

    def _stend_argv(self, argv: list[str]) -> list[str]:
        if not self.root:
            return argv
        return ["sudo", "-n", "-u", STEND_USER, "env", "-i", "HOME=/mnt/test-sreda/home", "TMPDIR=/mnt/test-sreda/tmp", f"TEST_ENV_DIR={self.stend}",
                "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"] + argv

    def stend_run(self, argv: list[str], inp: str | None = None, timeout: int = 600) -> str:
        r = subprocess.run(self._stend_argv(argv), input=inp, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "TEST_ENV_DIR": self.stend})
        if r.returncode != 0:
            raise Otkaz(f"стенд: {argv[0] if argv[0] != self.stend_sh else 'stend.sh ' + argv[1]} → код {r.returncode}: {(r.stderr or r.stdout).strip()[:200]}")
        return r.stdout

    def psql(self, sql: str) -> str:
        return self.stend_run([self.stend_sh, "psql", "-tA", "-v", "ON_ERROR_STOP=1"], inp=sql)

    def kopiya(self, token: str, staging: str) -> None:
        """Поток tar с прода → распаковка на стенде (от remlab-test), без промежуточных файлов и без ключа прода у стенда."""
        src = subprocess.Popen(self._ssh(f"tar -C {PROD_ROOT} -cf - {token}"), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        dst = subprocess.Popen(self._stend_argv(["tar", "-x", "-C", staging, "--strip-components=1", "--no-same-owner", "-m", "-f", "-"]),
                               stdin=src.stdout, stderr=subprocess.PIPE)
        src.stdout.close()
        d_err = dst.communicate()[1]
        s_err = src.stderr.read()
        src.wait()
        if src.returncode != 0 or dst.returncode != 0:
            raise Otkaz(f"копия: прод tar код {src.returncode} ({s_err.decode('utf-8', 'replace').strip()[:120]}), стенд tar код {dst.returncode} ({d_err.decode('utf-8', 'replace').strip()[:120]})")

    def svobodno(self) -> int:
        return shutil.disk_usage(self.stend).free

    def est(self, path: str) -> bool:
        return os.path.isdir(path)


# ───────────────────────── сценарии ─────────────────────────

def chitat_partiyu(s, token: str | None) -> dict:
    rows = razobrat_stroki(s.prod(PROD_PSQL))
    row = vybor_partii(rows, token)
    t = row["token"]
    nbytes = int(s.prod(f"du -sb {prod_dir(t)}").split()[0])
    nglb = len([x for x in s.prod(f"find {prod_dir(t)} -type f -name model.glb").splitlines() if x.strip()])
    try:
        manifest = json.loads(s.prod(f"cat {prod_dir(t)}/manifest.json"))
    except ValueError as e:
        raise Otkaz(f"manifest.json партии {t} не JSON: {e}") from e
    if not isinstance(manifest, dict) or not manifest or not all(isinstance(v, dict) and "bytes" in v and "sha" in v for v in manifest.values()):
        raise Otkaz(f"manifest.json партии {t} пуст или не той формы")
    plokhie = [k for k in manifest if not put_ok(k)]
    if plokhie:
        raise Otkaz(f"в manifest.json плохие пути: {plokhie[:3]}")
    return {"row": row, "bytes": nbytes, "glb": nglb, "manifest": manifest}


def proveri_predely(s, p: dict, dest_exists: bool) -> list[str]:
    zam = []
    if not razmer_ok(p["bytes"]):
        raise Otkaz(f"партия {p['bytes'] / 2**30:.2f} ГБ — вне предела 0…{LIMIT_BYTES / 2**30:.0f} ГБ")
    if not dest_exists and not mesto_ok(s.svobodno(), p["bytes"]):
        raise Otkaz(f"на диске стенда свободно {s.svobodno() / 2**30:.1f} ГБ, партия {p['bytes'] / 2**30:.2f} ГБ — после копии останется меньше {MIN_FREE_AFTER / 2**30:.0f} ГБ")
    if p["glb"] != len(p["manifest"]):
        zam.append(f"ЗАМЕТКА: на проде model.glb {p['glb']}, в manifest.json {len(p['manifest'])}")
    if p["row"]["skus"] is not None and len(p["row"]["skus"]) != len(p["manifest"]):
        zam.append(f"ЗАМЕТКА: sku в строке партии {len(p['row']['skus'])}, моделей в manifest.json {len(p['manifest'])}")
    return zam


def opisat(p: dict) -> str:
    r = p["row"]
    return f"партия {r['batch']}, токен {r['token']}, статус на проде {r['status']}, файлов {len(p['manifest'])}, {p['bytes'] / 2**20:.0f} МБ, sku в строке: {'нет списка' if r['skus'] is None else len(r['skus'])}"


def proba(s, token: str | None, tolko_prod: bool = False, vyvod=print) -> int:
    p = chitat_partiyu(s, token)
    t = p["row"]["token"]
    dest = dest_dir(s.stend, t)
    vyvod(f"прод (только чтение): {opisat(p)}")
    vyvod(f"копия: {PROD}:{prod_dir(t)} → {dest} (поток tar; сперва {dest}.staging, проверка sha256 по manifest.json, потом переименование)")
    if tolko_prod:
        vyvod("стенд не проверялся (--tolko-prod): место на диске и строки базы не смотрел")
        for z in proveri_predely(s, p, True):
            vyvod(z)
        return 0
    exists = s.est(dest)
    for z in proveri_predely(s, p, exists):
        vyvod(z)
    vyvod(f"диск стенда: свободно {s.svobodno() / 2**30:.1f} ГБ, после копии останется {(s.svobodno() - (0 if exists else p['bytes'])) / 2**30:.1f} ГБ (порог {MIN_FREE_AFTER / 2**30:.0f} ГБ)")
    if exists:
        bad = proverit_katalog(dest, p["manifest"])
        vyvod("каталог партии на стенде уже есть: " + ("совпадает с manifest.json — копировать не будем" if not bad else f"НЕ совпадает ({len(bad)}: {bad[0]}) — выполнение откажет, сперва --otkat"))
    cur = razobrat_stroki(s.psql(SQL_STEND))
    vyvod("в базе стенда сейчас: " + (", ".join(f"{r['token']}={r['status']}" for r in cur) or "партий нет"))
    act = [r for r in cur if r["status"] == "active" and r["token"] != t]
    if act:
        vyvod(f"ВНИМАНИЕ: в базе стенда сейчас активная партия {act[0]['token']}: --vypolnit сделает её retiring, а --otkat её НЕ вернёт (вручную: update mesh_audit_batches set status='active' where token='{act[0]['token']}')")
    else:
        vyvod("в базе стенда чужой активной партии нет — откат ничего не теряет")
    vyvod("в базу стенда будет записано (одна транзакция): прежняя активная → retiring; " + f"insert/upsert партия {p['row']['batch']} токен {t} active, files {len(p['manifest'])}, bytes {p['bytes']}, skus {'null' if p['row']['skus'] is None else str(len(p['row']['skus'])) + ' шт.'}")
    vyvod("PROBA: ничего не записано")
    return 0


def udalit(s, path: str) -> None:
    if not deletable(path, s.stend):
        raise Otkaz(f"ОТКАЗ: путь вне корня партий стенда — {path}")
    if s.est(path):
        s.stend_run(["rm", "-rf", "--", path])


def vypolnit(s, token: str | None, vyvod=print) -> int:
    p = chitat_partiyu(s, token)
    t = p["row"]["token"]
    dest, stg = dest_dir(s.stend, t), dest_dir(s.stend, t, staging=True)
    vyvod(f"прод (только чтение): {opisat(p)}")
    exists = s.est(dest)
    for z in proveri_predely(s, p, exists):
        vyvod(z)
    if exists:
        bad = proverit_katalog(dest, p["manifest"])
        if bad:
            raise Otkaz(f"каталог {dest} уже есть, но не совпадает с manifest.json ({len(bad)}: {bad[0]}) — сначала --otkat")
        vyvod(f"файлы уже на месте и совпадают с manifest.json ({len(p['manifest'])}) — копирование пропущено")
    else:
        udalit(s, stg)                                         # брошенная прежняя попытка
        s.stend_run(["mkdir", "-p", stg])
        vyvod(f"копирую {p['bytes'] / 2**20:.0f} МБ с прода …")
        try:
            s.kopiya(t, stg)
            s.stend_run(["chmod", "-R", "a+rX", stg])
            bad = proverit_katalog(stg, p["manifest"])
            if bad:
                raise Otkaz(f"проверка после копии не прошла ({len(bad)}: {'; '.join(bad[:3])})")
        except Exception:
            udalit(s, stg)
            raise
        s.stend_run(["mv", "-T", stg, dest])
        vyvod(f"скопировано и проверено по sha256: {len(p['manifest'])} файлов → {dest}")
    s.psql(sql_vkl(p["row"], len(p["manifest"]), p["bytes"]))
    cur = razobrat_stroki(s.psql(SQL_STEND))
    mine = [r for r in cur if r["token"] == t and r["status"] == "active"]
    if len(mine) != 1:
        raise Otkaz(f"после записи в базе стенда нет ровно одной активной строки {t}: {cur}")
    vyvod(f"в базе стенда: партия {mine[0]['batch']} токен {t} active, файлов {mine[0]['files_total']}, sku {'—' if mine[0]['skus'] is None else len(mine[0]['skus'])}")
    vyvod("ГОТОВО: модели на стенде. Проверка снаружи — лист: curl модели → 200; откат: --otkat")
    return 0


def otkat(s, token: str | None, vyvod=print) -> int:
    if token is None:
        cur = razobrat_stroki(s.psql(SQL_STEND))
        act = [r for r in cur if r["status"] == "active"]
        if len(act) != 1:
            raise Otkaz(f"в базе стенда активных партий {len(act)} — укажите --token")
        token = act[0]["token"]
    if not token_ok(token):
        raise Otkaz(f"токен {token!r} не из 16 hex")
    s.psql(sql_snyat(token))
    vyvod(f"строка партии {token} в базе стенда снята")
    for path in (dest_dir(s.stend, token), dest_dir(s.stend, token, staging=True)):
        if s.est(path):
            udalit(s, path)
            vyvod(f"каталог снят: {path}")
    vyvod("ОТКАТ ГОТОВ (прежняя партия стенда, если была, остаётся retiring — вернуть вручную не нужно: на стенде партий до этого не было)")
    return 0


# ───────────────────────── самопроверка ─────────────────────────

def _selftest() -> int:
    bad = 0

    def chk(cond, name):
        nonlocal bad
        if not cond:
            bad += 1
            print("  FAIL", name)

    st = "/mnt/test-sreda/stend"
    chk(token_ok("0123456789abcdef") and not token_ok("0123456789ABCDEF") and not token_ok("../etc") and not token_ok("") and not token_ok("0123456789abcde"), "token_ok")
    for p, want in ((f"{st}/test/mesh-audit/releases/0123456789abcdef", True), (f"{st}/test/mesh-audit/releases/0123456789abcdef.staging", True), (st, False),
                    (f"{st}/test/mesh-audit/releases", False), (f"{st}/test/mesh-audit/releases/", False), (f"{st}/test/mesh-audit/releases/../x", False),
                    (f"{st}/test/mesh-audit/releases/0123456789abcdef/x", False), (f"{st}/test/mesh-audit/posters", False), ("/home/pakar", False)):
        chk(deletable(p, st) is want, f"deletable {p}")
    chk(razmer_ok(816 * 2**20) and not razmer_ok(0) and not razmer_ok(LIMIT_BYTES + 1) and razmer_ok(LIMIT_BYTES), "razmer_ok")
    chk(mesto_ok(13 * 2**30, 816 * 2**20) and not mesto_ok(8 * 2**30, 1) and mesto_ok(9 * 2**30, 2**30), "mesto_ok")
    chk(prod_cmd_ok(PROD_PSQL) and prod_cmd_ok("du -sb " + prod_dir("0123456789abcdef")) and prod_cmd_ok(f"tar -C {PROD_ROOT} -cf - 0123456789abcdef"), "прод: нужные команды разрешены")
    for c in ("rm -rf /opt/remlab", "du -sb /opt/remlab/test/mesh-audit/releases/0123456789abcdef; rm -rf /", "cat /etc/shadow", f"tar -C {PROD_ROOT} -cf - ../..",
              PROD_PSQL.replace("select concat_ws", "delete from mesh_audit_batches; select concat_ws"), PROD_PSQL.replace("-tA -c ", "-tA -c 'update x set y=1' -c ")):
        chk(not prod_cmd_ok(c), f"прод: запрещено {c[:50]}")
    chk(razobrat_stroki(f"3{SEP}0123456789abcdef{SEP}active{SEP}2{SEP}9{SEP}" + '["a:1","b#2"]')[0]["skus"] == ["a:1", "b#2"], "skus с разделителем внутри")
    chk(razobrat_stroki(f"3{SEP}0123456789abcdef{SEP}active{SEP}2{SEP}9{SEP}-")[0]["skus"] is None, "skus без списка")
    for badrow in ("x", f"3{SEP}zz{SEP}active{SEP}1{SEP}1{SEP}-", f"3{SEP}0123456789abcdef{SEP}active{SEP}1{SEP}1{SEP}[1]"):
        try:
            razobrat_stroki(badrow)
            chk(False, f"разбор принял {badrow[:30]}")
        except Otkaz:
            pass
    a = {"batch": 1, "token": "a" * 16, "status": "active", "files_total": 1, "bytes_total": 1, "skus": None}
    b = {**a, "token": "b" * 16, "status": "retiring"}
    chk(vybor_partii([a, b])["token"] == a["token"] and vybor_partii([a, b], b["token"])["status"] == "retiring", "выбор партии")
    for rows, tk in (([], None), ([a, {**a, "token": "c" * 16}], None), ([a], "d" * 16), ([a], "XX")):
        try:
            vybor_partii(rows, tk)
            chk(False, "выбор принял плохой случай")
        except Otkaz:
            pass
    sql = sql_vkl({**a, "skus": ["x:1", "y'2"]}, 2, 10)
    chk(sql.startswith("begin;") and sql.rstrip().endswith("commit;") and "on conflict (token) do update" in sql and "$sk$[\"x:1\", \"y'2\"]$sk$::jsonb" in sql, "sql_vkl")
    chk(sql_vkl(a, 1, 1).count("null") >= 1, "sql_vkl без skus")
    for kw in ({"token": "x'; drop table t; --"}, {"skus": ["$sk$"]}):
        try:
            sql_vkl({**a, **kw}, 1, 1)
            chk(False, f"sql_vkl принял {kw}")
        except ValueError:
            pass
    chk(not put_ok("../x/model.glb") and not put_ok("/x") and not put_ok("a//b") and not put_ok(".h/model.glb") and put_ok("sku_1/model.glb"), "put_ok")
    print(f"stend_lab_modeli selftest: ошибок {bad}")
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--proba", action="store_true")
    g.add_argument("--vypolnit", action="store_true")
    g.add_argument("--otkat", action="store_true")
    g.add_argument("--selftest", action="store_true")
    ap.add_argument("--token", help="партия по токену (16 hex); по умолчанию — единственная активная на проде (для --otkat — активная в базе стенда)")
    ap.add_argument("--tolko-prod", action="store_true", help="только для --proba: смотреть прод, стенд не трогать (без sudo)")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    try:
        s = Sreda()
        if a.proba:
            return proba(s, a.token, a.tolko_prod)
        if a.vypolnit:
            return vypolnit(s, a.token)
        return otkat(s, a.token)
    except Otkaz as e:
        print(f"ОТКАЗ: {e}")
        return 1
    except ValueError as e:
        print(f"ОТКАЗ: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
