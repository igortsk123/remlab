#!/usr/bin/env python3
"""Z177-n88л · данные страниц /lab/mesh-* на тест-стенде: ТОЛЬКО карточки АКТИВНОЙ партии (минимум; владелец 13:34) — строки таблиц + постеры.

Зачем. После `stend_lab_modeli.py` на стенде лежат модели партии и её строка в `mesh_audit_batches`, но таблицы `mesh_audit_items` и остальные пусты — страницы /lab пустые.
Здесь переносятся (прод — ТОЛЬКО чтение; запись на стенд — одна транзакция) строки ТОЛЬКО тех карточек, чьи sku стоят в `mesh_audit_batches.skus` активной партии (≈200):
`mesh_audit_items`, `mesh_audit_marks`, `mesh_audit_notes`, `mesh_audit_decisions`, `mesh_audit_cancellations` (по `sku`) + файлы постеров этих карточек (`poster_url`, `poster_hd_url`).

  python3 stend_lab_dannye.py tablicy proba [--tolko-prod] [--bez-tekstov]   # ничего не пишет: колонки, число строк, что будет записано
  python3 stend_lab_dannye.py tablicy vypolnit [--zameni] [--bez-tekstov]    # одна транзакция: copy … from stdin, setval(id), сверка чисел
  python3 stend_lab_dannye.py tablicy otkat                                  # очистить эти 5 таблиц на стенде (одна транзакция)
  python3 stend_lab_dannye.py postery proba|vypolnit|otkat                   # файлы по списку из базы прода → <стенд>/test/mesh-audit/posters[-hd]
  python3 stend_lab_dannye.py --selftest

ПРАВИЛА. Прод: белый список команд (`prod_cmd_ok`): `psql` с `default_transaction_read_only=on` и ТОЛЬКО точными запросами (колонки, счётчики, `copy (select явные колонки … where sku in (sku активной партии))`,
список `poster_url`), `du -sb` каталогов постеров, `tar -cf - -T -` со списком имён из базы. Любой `select *`, любая другая таблица, `;` `&` `|` `>` `<` `$` — отказ до запуска.
Колонки = пересечение «прод ∩ стенд» (на проде нет миграции 105 — её колонки остаются по умолчанию), без колонок с именами секрет/пароль/токен/почта/телефон/ip. Не копируются: данные /try, ключи, партии, кроме активной.
`--bez-tekstov`: тексты владельца (`notes.body`, `items.note`) переносятся пустыми. Стенд непуст — отказ, замена только с `--zameni`. Постеры — только имена из базы по регулярке (без `/`, `..`).
От root (лист sudo): ssh к проду — от `SUDO_USER`, запись на стенд — от `remlab-test` (как в stend_lab_modeli.py).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stend_lab_modeli as M  # noqa: E402  (рядом лежащий модуль q10: Sreda, Otkaz, партия активная)
from stend_lab_modeli import Otkaz  # noqa: E402

TABLES = ("mesh_audit_items", "mesh_audit_marks", "mesh_audit_notes", "mesh_audit_decisions", "mesh_audit_cancellations")
COL_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
DENY_COL = re.compile(r"secret|passw|token|e_?mail|phone|cookie|authorization|(^|_)ip($|_)", re.I)
TEKSTY = {("mesh_audit_notes", "body"): "''::text as body", ("mesh_audit_items", "note"): "null::text as note", ("mesh_audit_decisions", "comment"): "null::text as comment"}
POSTERS = ("posters", "posters-hd")
POSTER_COL = {"posters": "poster_url", "posters-hd": "poster_hd_url"}
POSTER_RE = {k: re.compile(r"^(?:https?://[^/\s]+)?/test/mesh-audit/" + k + r"/([A-Za-z0-9][A-Za-z0-9._-]{0,150}\.(?:png|jpg|jpeg|webp))$") for k in POSTERS}
POSTERS_LIMIT = 1 * 2**30
PSQL = "docker exec -e PGOPTIONS='-c default_transaction_read_only=on' -i " + M.PROD_DB + " psql -U remlab -d remlab -tA -c \""


# ───────────────────────── запросы (строятся только здесь; белый список проверяет их же вид) ─────────────────────────

def _t(token: str) -> str:
    if not M.token_ok(token):
        raise ValueError("токен не из 16 hex")
    return token


def sql_cols(tbl: str) -> str:
    assert tbl in TABLES
    return f"select column_name from information_schema.columns where table_schema = 'public' and table_name = '{tbl}' order by ordinal_position"


def _filtr(token: str) -> str:
    return f"sku in (select jsonb_array_elements_text(skus) from mesh_audit_batches where token = '{_t(token)}')"


def sql_count_prod(tbl: str, token: str) -> str:
    assert tbl in TABLES
    return f"select count(*) from {tbl} where {_filtr(token)}"


def sql_copy(tbl: str, cols: list[str], token: str, bez_tekstov: bool = False) -> str:
    assert tbl in TABLES and cols
    ex = []
    for c in cols:
        if not COL_RE.match(c) or DENY_COL.search(c):
            raise ValueError(f"колонка {c!r} не годится")
        ex.append(TEKSTY[(tbl, c)] if bez_tekstov and (tbl, c) in TEKSTY else c)
    return f"copy (select {', '.join(ex)} from {tbl} where {_filtr(token)} order by id) to stdout"


def sql_poster(kind: str, token: str) -> str:
    c = POSTER_COL[kind]
    return f"select {c} from mesh_audit_items where {c} is not null and {_filtr(token)} order by id"


_T = "(" + "|".join(TABLES) + ")"
_C = r"(?:[a-z][a-z0-9_]{0,40}|''::text as body|null::text as note|null::text as comment)"
_F = r"sku in \(select jsonb_array_elements_text\(skus\) from mesh_audit_batches where token = '[0-9a-f]{16}'\)"
SQL_FORMY = [
    re.compile(r"^select column_name from information_schema\.columns where table_schema = 'public' and table_name = '" + _T + r"' order by ordinal_position$"),
    re.compile(r"^select count\(\*\) from " + _T + " where " + _F + "$"),
    re.compile(r"^copy \(select " + _C + "(?:, " + _C + ")*" + " from " + _T + " where " + _F + r" order by id\) to stdout$"),
    re.compile(r"^select poster(?:_hd)?_url from mesh_audit_items where poster(?:_hd)?_url is not null and " + _F + " order by id$"),
]


def sql_ok(sql: str) -> bool:
    if sql == M.SQL_PROD:
        return True
    if not any(f.match(sql) for f in SQL_FORMY):
        return False
    m = re.match(r"^copy \(select (.*?) from ", sql)
    if m:
        for c in m.group(1).split(", "):
            if c.endswith((" as body", " as note", " as comment")):
                continue
            if DENY_COL.search(c):
                return False
    return True


PROD_DU = re.compile(r"^du -sb /opt/remlab/test/mesh-audit/(?:posters|posters-hd)$")
PROD_TAR = re.compile(r"^tar -C /opt/remlab/test/mesh-audit/(?:posters|posters-hd) -cf - --ignore-failed-read -T -$")


def prod_cmd_ok(cmd: str) -> bool:
    """Команда на прод — только чтение и только из этого списка."""
    if M.PROD_BAD.search(cmd.replace("default_transaction_read_only", "")):
        return False
    if PROD_DU.match(cmd) or PROD_TAR.match(cmd):
        return True
    if cmd.startswith(PSQL) and cmd.endswith('"'):
        return sql_ok(cmd[len(PSQL):-1])
    return False


def prod_psql(sql: str) -> str:
    return PSQL + sql + '"'


def kolonki(prod_cols: list[str], stend_cols: list[str]) -> list[str]:
    """Пересечение «прод ∩ стенд» в порядке прода, без секретных имён; `id` обязателен (отметки ссылаются на `item_id`)."""
    sc = set(stend_cols)
    out = [c for c in prod_cols if c in sc and COL_RE.match(c) and not DENY_COL.search(c)]
    if "id" not in out:
        raise Otkaz("нет общей колонки id")
    return out


def imena_postera(kind: str, urls: list[str]) -> tuple[list[str], int]:
    """Имена файлов из адресов; число нераспознанных. Имя — без `/`, без `..`, только png/jpg/webp."""
    ok, bad = [], 0
    for u in urls:
        m = POSTER_RE[kind].match(u.strip())
        if m and ".." not in m.group(1):
            ok.append(m.group(1))
        elif u.strip():
            bad += 1
    return sorted(set(ok)), bad


def dest_postery(stend: str, kind: str) -> str:
    assert kind in POSTERS
    return f"{stend.rstrip('/')}/test/mesh-audit/{kind}"


def deletable_postery(path: str, stend: str) -> bool:
    return path in (dest_postery(stend, k) for k in POSTERS)


def sql_vstavit(parts: list[tuple[str, list[str], str]], zameni: bool) -> str:
    """Одна транзакция. parts — (таблица, колонки, текст COPY из прода). Строка `\\.` в данных невозможна (COPY экранирует), проверяем всё равно."""
    out = ["begin;"]
    if zameni:
        out += [f"delete from {t};" for t in reversed(TABLES)]
    for t, cols, data in parts:
        if any(ln == "\\." for ln in data.split("\n")):
            raise Otkaz(f"в данных {t} строка «\\.» — отказ")
        if not data.strip():                                    # 0 строк у партии: пустой COPY читается как одна строка из пустых полей → отказ; таблицу пропускаем
            continue
        out.append(f"copy {t} ({', '.join(cols)}) from stdin;")
        out.append(data.rstrip("\n"))
        out.append("\\.")
    for t in TABLES:
        out.append(f"select setval(pg_get_serial_sequence('{t}', 'id'), coalesce((select max(id) from {t}), 1), (select count(*) > 0 from {t}));")
    out.append("commit;")
    return "\n".join(out) + "\n"


def sql_ochistit() -> str:
    return "begin;\n" + "\n".join(f"delete from {t};" for t in reversed(TABLES)) + "\n" + "\n".join(
        f"select setval(pg_get_serial_sequence('{t}', 'id'), 1, false);" for t in TABLES) + "\ncommit;\n"


# ───────────────────────── мир ─────────────────────────

class SredaD(M.Sreda):
    def _ssh(self, cmd: str) -> list[str]:
        if not prod_cmd_ok(cmd):
            raise ValueError(f"ОТКАЗ: команда на прод вне белого списка: {cmd[:90]}")
        a = ["ssh", "-p", M.PROD_PORT, "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", M.PROD, cmd]
        return (["sudo", "-n", "-u", self.kto] + a) if self.kto else a

    def kopiya_postery(self, kind: str, names: list[str], dest: str) -> None:
        src = subprocess.Popen(self._ssh(f"tar -C /opt/remlab/test/mesh-audit/{kind} -cf - --ignore-failed-read -T -"), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        dst = subprocess.Popen(self._stend_argv(["tar", "-x", "-C", dest, "--no-same-owner", "-m", "-f", "-"]), stdin=src.stdout, stderr=subprocess.PIPE)
        src.stdout.close()
        src.stdin.write(("\n".join(names) + "\n").encode())
        src.stdin.close()
        d_err = dst.communicate()[1]
        s_err = src.stderr.read()
        src.wait()
        if dst.returncode != 0 or src.returncode not in (0, 1, 2):          # tar: 1 — «файл изменился», 2 — не нашёл часть имён (--ignore-failed-read)
            raise Otkaz(f"постеры {kind}: прод tar код {src.returncode} ({s_err.decode('utf-8', 'replace').strip()[:100]}), стенд tar код {dst.returncode} ({d_err.decode('utf-8', 'replace').strip()[:100]})")

    def zapisat_foto(self, dest: str, name: str, data: bytes) -> None:
        """Файл в `<стенд>/test/mesh-audit/foto/` (только проверенное имя); от root — владелец remlab-test."""
        if dest != dest_foto(self.stend) or not (FOTO_NAME_RE.match(name) or name == "_karta.tsv"):
            raise Otkaz(f"ОТКАЗ: запись фото вне каталога foto: {dest}/{name}")
        if os.path.islink(dest):
            raise Otkaz(f"ОТКАЗ: {dest} — ссылка, не пишу")
        path = f"{dest}/{name}"
        # Каталог принадлежит remlab-test, имена предсказуемы (sha1 адреса): подложенная ссылка/жёсткая ссылка не должна увести запись от root на чужой файл.
        # Прежнее имя снимаем (unlink убирает только имя, не цель), создаём заново O_EXCL|O_NOFOLLOW; владельца меняем по дескриптору, не по пути.
        if os.path.lexists(path):
            os.unlink(path)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        except OSError as e:
            raise Otkaz(f"ОТКАЗ: не создаю {path}: {e.strerror}")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            if self.root:
                import pwd
                pw = pwd.getpwnam(M.STEND_USER)
                os.fchown(f.fileno(), pw.pw_uid, pw.pw_gid)

    def chitat_karta(self, dest: str) -> str:
        if dest != dest_foto(self.stend):
            raise Otkaz(f"ОТКАЗ: каталог не foto: {dest}")
        try:
            with open(f"{dest}/_karta.tsv", encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def chislo_faylov(self, path: str) -> int:
        try:
            return len(os.listdir(path))
        except OSError:
            return 0


# ───────────────────────── сценарии: таблицы ─────────────────────────

def aktivnaya(s, token: str | None) -> dict:
    row = M.vybor_partii(M.razobrat_stroki(s.prod(M.PROD_PSQL)), token)
    if row["skus"] is None:
        raise Otkaz(f"у партии {row['token']} нет списка sku — минимум по ней не вычислить")
    return row


def _stend_cols(s, t: str) -> list[str]:
    return [x for x in s.psql(sql_cols(t)).split() if x]


def _stend_count(s, t: str) -> int:
    return int(s.psql(f"select count(*) from {t}").strip() or 0)


def plan_tablic(s, token: str | None, tolko_prod: bool, bez_tekstov: bool, vyvod) -> tuple[dict, dict, dict]:
    row = aktivnaya(s, token)
    t = row["token"]
    vyvod(f"партия {row['batch']}, токен {t}, sku в ней: {len(row['skus'])} (берём только их)")
    cols, nprod, nstend = {}, {}, {}
    for tb in TABLES:
        pc = [x for x in s.prod(prod_psql(sql_cols(tb))).split() if x]
        nprod[tb] = int(s.prod(prod_psql(sql_count_prod(tb, t))).strip() or 0)
        if tolko_prod:
            cols[tb] = [c for c in pc if COL_RE.match(c) and not DENY_COL.search(c)]
            vyvod(f"  {tb}: колонок на проде {len(pc)}, строк партии {nprod[tb]}")
            continue
        sc = _stend_cols(s, tb)
        cols[tb] = kolonki(pc, sc)
        nstend[tb] = _stend_count(s, tb)
        only_p, only_s = [c for c in pc if c not in sc], [c for c in sc if c not in pc]
        vyvod(f"  {tb}: строк партии на проде {nprod[tb]}, на стенде сейчас {nstend[tb]}; общих колонок {len(cols[tb])}"
              + (f"; только на проде: {only_p}" if only_p else "") + (f"; только у стенда (по умолчанию): {only_s}" if only_s else ""))
    if bez_tekstov:
        vyvod("  --bez-tekstov: notes.body и items.note будут пустыми")
    return row, cols, {"prod": nprod, "stend": nstend}


def proba_tablic(s, token, tolko_prod=False, bez_tekstov=False, vyvod=print) -> int:
    row, cols, n = plan_tablic(s, token, tolko_prod, bez_tekstov, vyvod)
    vyvod(f"будет записано строк: {sum(n['prod'].values())}")
    if not tolko_prod:
        have = sum(n["stend"].values())
        if have:
            vyvod(f"ВНИМАНИЕ: в этих таблицах стенда уже {have} строк (отметки на стенде): без --zameni не пишу; с --zameni они ИСЧЕЗНУТ")
        act = [r for r in M.razobrat_stroki(s.psql(M.SQL_STEND)) if r["token"] == row["token"] and r["status"] == "active"]
        if not act:
            vyvod(f"ВНИМАНИЕ: в базе стенда нет активной партии {row['token']} — сперва лист моделей (карточки будут без 3D)")
    vyvod("ПРОБА: ничего не записано")
    return 0


def vypolnit_tablic(s, token, zameni=False, bez_tekstov=False, vyvod=print) -> int:
    row, cols, n = plan_tablic(s, token, False, bez_tekstov, vyvod)
    have = sum(n["stend"].values())
    if have and not zameni:
        raise Otkaz(f"в таблицах стенда уже {have} строк — без --zameni не пишу (с ним они исчезнут)")
    t = row["token"]
    parts = []
    for tb in TABLES:
        data = s.prod(prod_psql(sql_copy(tb, cols[tb], t, bez_tekstov)), timeout=600)
        got = len([ln for ln in data.split("\n") if ln != ""])
        if got != n["prod"][tb]:
            raise Otkaz(f"{tb}: на проде в запросе {got} строк, счётчик {n['prod'][tb]} — данные менялись, повторите")
        parts.append((tb, cols[tb], data))
    s.psql(sql_vstavit(parts, zameni))
    for tb in TABLES:
        now = _stend_count(s, tb)
        if now != n["prod"][tb]:
            raise Otkaz(f"{tb}: после записи на стенде {now}, ожидалось {n['prod'][tb]}")
    vyvod("записано: " + ", ".join(f"{tb.removeprefix('mesh_audit_')} {n['prod'][tb]}" for tb in TABLES) + " (счётчики сверены)")
    vyvod("ГОТОВО: таблицы. Дальше — постеры; откат: tablicy otkat")
    return 0


def otkat_tablic(s, vyvod=print) -> int:
    n = {tb: _stend_count(s, tb) for tb in TABLES}
    s.psql(sql_ochistit())
    vyvod("очищено на стенде: " + ", ".join(f"{tb.removeprefix('mesh_audit_')} {n[tb]}" for tb in TABLES))
    vyvod("ОТКАТ ГОТОВ (строка партии mesh_audit_batches не тронута — её снимает лист моделей)")
    return 0


# ───────────────────────── сценарии: постеры ─────────────────────────

def spisok_posterov(s, token: str | None) -> tuple[dict, str, int]:
    row = aktivnaya(s, token)
    t = row["token"]
    res, bad = {}, 0
    for k in POSTERS:
        names, b = imena_postera(k, s.prod(prod_psql(sql_poster(k, t))).splitlines())
        res[k], bad = names, bad + b
    return res, t, bad


def proba_posterov(s, token, tolko_prod=False, vyvod=print) -> int:
    res, t, bad = spisok_posterov(s, token)
    vyvod(f"партия {t}: постеров {len(res['posters'])} (320), {len(res['posters-hd'])} (1024); адресов не по правилам: {bad}")
    for k in POSTERS:
        if res[k]:
            du = int(s.prod(f"du -sb /opt/remlab/test/mesh-audit/{k}").split()[0])
            vyvod(f"  прод {k}: каталог целиком {du / 2**20:.0f} МБ (копируется только список, меньше)")
            if du > 50 * POSTERS_LIMIT:
                raise Otkaz(f"{k}: каталог слишком велик ({du} Б)")
    if not tolko_prod:
        vyvod(f"на диске стенда свободно {s.svobodno() / 2**30:.1f} ГБ")
    vyvod("ПРОБА: ничего не записано")
    return 0


def vypolnit_posterov(s, token, vyvod=print) -> int:
    res, t, bad = spisok_posterov(s, token)
    if bad:
        vyvod(f"ЗАМЕТКА: {bad} адресов не распознаны и пропущены")
    if s.svobodno() < M.MIN_FREE_AFTER + POSTERS_LIMIT:
        raise Otkaz(f"на диске стенда свободно {s.svobodno() / 2**30:.1f} ГБ — меньше {(M.MIN_FREE_AFTER + POSTERS_LIMIT) / 2**30:.0f} ГБ")
    for k in POSTERS:
        names = res[k]
        if not names:
            vyvod(f"{k}: список пуст — пропуск")
            continue
        dest = dest_postery(s.stend, k)
        s.stend_run(["mkdir", "-p", dest])
        s.kopiya_postery(k, names, dest)
        s.stend_run(["chmod", "-R", "a+rX", dest])
        got = s.chislo_faylov(dest)
        vyvod(f"{k}: в списке {len(names)}, на стенде файлов {got}" + ("" if got >= len(names) else f" — НЕ ХВАТАЕТ {len(names) - got} (нет на проде)"))
    vyvod("ГОТОВО: постеры. Откат: postery otkat")
    return 0


def otkat_posterov(s, vyvod=print) -> int:
    for k in POSTERS:
        p = dest_postery(s.stend, k)
        if not deletable_postery(p, s.stend):
            raise Otkaz(f"ОТКАЗ: путь вне каталогов постеров: {p}")
        if s.est(p):
            s.stend_run(["rm", "-rf", "--", p])
            vyvod(f"каталог снят: {p}")
    vyvod("ОТКАТ ГОТОВ")
    return 0


# ───────────────────────── сценарии: фото товара (угол карточки) ─────────────────────────
# `mesh_audit_items.image_url` — адрес фото на ЧУЖОМ хосте (CDN магазина); CSP стенда `img-src 'self'` его режет (А4 г) → «битая картинка». CSP не ослабляем: фото ≈ по одному на карточку
# скачиваем (только https, публичные адреса, без перенаправлений, ≤4 МБ, формат — по первым байтам) в `<стенд>/test/mesh-audit/foto/<sha1 адреса>.<jpg|png|webp|gif>` и в базе СТЕНДА
# переписываем адрес карточки на `/test/mesh-audit/foto/<имя>`. Прежний адрес — в `foto/_karta.tsv` (для отката). Прод не трогаем вовсе: адреса берём из базы стенда.

FOTO_MAX = 4 * 2**20
FOTO_N = 500
FOTO_PREFIX = "/test/mesh-audit/foto/"
FOTO_NAME_RE = re.compile(r"^[0-9a-f]{40}\.(?:jpg|png|webp|gif)$")
SQL_FOTO = "select id || '|' || image_url from mesh_audit_items where image_url is not null and image_url <> '' order by id"


def dest_foto(stend: str) -> str:
    return f"{stend.rstrip('/')}/test/mesh-audit/foto"


def razobrat_foto(text: str) -> list[tuple[int, str]]:
    out = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        a, _, u = ln.partition("|")
        if not a.isdigit() or not u:
            raise Otkaz(f"не разобрал строку фото: {ln[:60]!r}")
        out.append((int(a), u.strip()))
    return out


def url_vnesh(u: str) -> bool:
    """Годится для скачивания: https, обычный порт, без логина, есть хост."""
    from urllib.parse import urlsplit
    try:
        p = urlsplit(u)
        return p.scheme == "https" and bool(p.hostname) and not p.username and not p.password and p.port in (None, 443) and len(u) < 600 and not re.search(r"[\s\"'`<>\\]", u)
    except ValueError:
        return False


def tip_po_bajtam(b: bytes) -> str | None:
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    if b[:4] in (b"GIF8",):
        return "gif"
    return None


def host_publichnyj(host: str) -> bool:
    import ipaddress
    import socket
    try:
        adr = {x[4][0] for x in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError:
        return False
    return bool(adr) and all(ipaddress.ip_address(a).is_global for a in adr)


def skachat(url: str) -> tuple[bytes | None, str]:
    """(байты, причина отказа). Без перенаправлений, без cookie, таймаут 20 с, ≤ 4 МБ."""
    import urllib.error
    import urllib.request
    from urllib.parse import urlsplit
    if not url_vnesh(url):
        return None, "адрес не https"
    if not host_publichnyj(urlsplit(url).hostname or ""):
        return None, "хост не публичный"

    class _Net(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    op = urllib.request.build_opener(_Net)
    try:
        with op.open(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (stend-foto)", "Accept": "image/*"}), timeout=20) as r:
            data = r.read(FOTO_MAX + 1)
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001 — любая сетевая ошибка = «не скачалось», причина в отчёте
        return None, type(e).__name__
    if len(data) > FOTO_MAX:
        return None, "больше 4 МБ"
    if tip_po_bajtam(data) is None:
        return None, "не картинка"
    return data, ""


def imya_foto(url: str, data: bytes) -> str:
    import hashlib
    return hashlib.sha1(url.encode("utf-8")).hexdigest() + "." + (tip_po_bajtam(data) or "jpg")


def sql_foto_zapis(pairs: list[tuple[int, str]]) -> str:
    out = ["begin;"]
    for i, name in pairs:
        if not isinstance(i, int) or not FOTO_NAME_RE.match(name):
            raise ValueError("sql_foto_zapis: id/имя")
        out.append(f"update mesh_audit_items set image_url = '{FOTO_PREFIX}{name}' where id = {i};")
    out.append("commit;")
    return "\n".join(out) + "\n"


def sql_foto_nazad(pairs: list[tuple[int, str]]) -> str:
    out = ["begin;"]
    for i, u in pairs:
        if not isinstance(i, int) or not url_vnesh(u) or "$fz$" in u:
            raise ValueError("sql_foto_nazad: id/адрес")
        out.append(f"update mesh_audit_items set image_url = $fz${u}$fz$ where id = {i} and image_url like '{FOTO_PREFIX}%';")
    out.append("commit;")
    return "\n".join(out) + "\n"


def proba_foto(s, vyvod=print) -> int:
    from collections import Counter
    from urllib.parse import urlsplit
    rows = razobrat_foto(s.psql(SQL_FOTO))
    vnesh = [(i, u) for i, u in rows if url_vnesh(u)]
    uzhe = [1 for _, u in rows if u.startswith(FOTO_PREFIX)]
    prochie = len(rows) - len(vnesh) - len(uzhe)
    hosts = Counter(urlsplit(u).hostname for _, u in vnesh)
    vyvod(f"карточек с адресом фото: {len(rows)}; внешних https: {len(vnesh)}; уже на стенде: {len(uzhe)}; прочих (относительные и др.): {prochie}")
    for h, n in hosts.most_common(6):
        vyvod(f"  хост {h}: {n}")
    if prochie:
        vyvod("  примеры прочих: " + "; ".join(sorted({u[:50] for _, u in rows if not url_vnesh(u) and not u.startswith(FOTO_PREFIX)})[:3]))
    for i, u in vnesh[:3]:
        data, why = skachat(u)
        vyvod(f"  пробное скачивание id {i}: " + (f"ок, {len(data) // 1024} КБ, {tip_po_bajtam(data)}" if data else f"НЕТ — {why}"))
    if len(vnesh) > FOTO_N:
        vyvod(f"ВНИМАНИЕ: адресов {len(vnesh)} > {FOTO_N} — возьму первые {FOTO_N}")
    vyvod("ПРОБА: ничего не записано")
    return 0


def vypolnit_foto(s, vyvod=print) -> int:
    rows = razobrat_foto(s.psql(SQL_FOTO))
    vnesh = [(i, u) for i, u in rows if url_vnesh(u)][:FOTO_N]
    if not vnesh:
        raise Otkaz("нет внешних адресов фото (уже перенесены или их нет)")
    dest = dest_foto(s.stend)
    s.stend_run(["mkdir", "-p", dest])
    pairs, karta, bad = [], [], {}
    for i, u in vnesh:
        data, why = skachat(u)
        if data is None:
            bad[why] = bad.get(why, 0) + 1
            continue
        name = imya_foto(u, data)
        s.zapisat_foto(dest, name, data)
        pairs.append((i, name))
        karta.append((i, u))
    vyvod(f"скачано {len(pairs)} из {len(vnesh)}" + ("; отказы: " + ", ".join(f"{k} — {v}" for k, v in sorted(bad.items())) if bad else ""))
    if not pairs:
        raise Otkaz("ни одного фото не скачано — база не тронута")
    s.zapisat_foto(dest, "_karta.tsv", "".join(f"{i}\t{u}\n" for i, u in karta).encode("utf-8"))
    s.stend_run(["chmod", "-R", "a+rX", dest])
    s.psql(sql_foto_zapis(pairs))
    now = len(razobrat_foto(s.psql(f"select id || '|' || image_url from mesh_audit_items where image_url like '{FOTO_PREFIX}%' order by id")))
    if now != len(pairs):
        raise Otkaz(f"после записи адресов на стенде {now}, ожидалось {len(pairs)}")
    vyvod(f"ГОТОВО: фото. Адреса карточек переписаны на {FOTO_PREFIX}…; нужен Caddy с путём foto (@lab_postery). Откат: foto otkat")
    return 0


def otkat_foto(s, vyvod=print) -> int:
    dest = dest_foto(s.stend)
    karta = s.chitat_karta(dest)
    pairs = []
    for ln in karta.splitlines():
        a, _, u = ln.partition("\t")
        if a.isdigit() and url_vnesh(u):
            pairs.append((int(a), u))
    if pairs:
        s.psql(sql_foto_nazad(pairs))
        vyvod(f"адреса фото возвращены: {len(pairs)}")
    if dest != dest_foto(s.stend) or os.path.islink(dest):
        raise Otkaz(f"ОТКАЗ: снимать нечего или не тот каталог: {dest}")
    if s.est(dest):
        s.stend_run(["rm", "-rf", "--", dest])
        vyvod(f"каталог снят: {dest}")
    vyvod("ОТКАТ ГОТОВ")
    return 0


# ───────────────────────── сценарии: строки партий стенда ─────────────────────────
# Страница /lab/mesh-audit номер партии берёт из НУМЕРАЦИИ карточек реестра (20 на страницу, 200 на партию), а «на сервере» считает по `mesh_audit_batches.batch` активной партии
# (`MeshAuditBatchBar.isServed`). На стенде реестр — только карточки партии 3 (≈200) → это «партия 1 из 1», а активная строка помечена «партия 3» → плашка «3D-моделей этой партии
# на сервере нет» (хотя у карточек модели есть — по sku). Поэтому активной строке стенда ставим номер 1. Висящая `requested` («Партия 1 готовится») — публикатора на стенде нет: гасим (`failed`).

NOMER_STEND = 1
SQL_PARTII = "select concat_ws('#', id, batch, token, status, coalesce(error, '-')) from mesh_audit_batches order by id"


def razobrat_partii(text: str) -> list[dict]:
    out = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        p = ln.split("#", 4)
        if len(p) != 5 or not p[0].isdigit() or not p[1].isdigit() or not M.token_ok(p[2]):
            raise Otkaz(f"не разобрал строку партии стенда: {ln[:80]!r}")
        out.append({"id": int(p[0]), "batch": int(p[1]), "token": p[2], "status": p[3], "error": p[4]})
    return out


def sql_partiya(token: str, nomer: int) -> str:
    if not M.token_ok(token) or not isinstance(nomer, int) or not 1 <= nomer <= 99:
        raise ValueError("sql_partiya: токен/номер")
    return ("begin;\n"
            "update mesh_audit_batches set status = 'failed', error = 'стенд: публикатора нет', updated_at = now() where status in ('requested', 'uploading', 'verifying');\n"
            f"update mesh_audit_batches set batch = {nomer}, updated_at = now() where token = '{token}' and status = 'active';\n"
            "commit;\n")


def sql_partiya_nazad(token: str, nomer: int) -> str:
    if not M.token_ok(token) or not isinstance(nomer, int) or not 1 <= nomer <= 99:
        raise ValueError("sql_partiya_nazad: токен/номер")
    return f"update mesh_audit_batches set batch = {nomer}, updated_at = now() where token = '{token}' and status = 'active';\n"


def _aktivnaya_stenda(s) -> dict:
    rows = razobrat_partii(s.psql(SQL_PARTII))
    act = [r for r in rows if r["status"] == "active"]
    if len(act) != 1:
        raise Otkaz(f"в базе стенда активных партий {len(act)} (нужна ровно одна) — сперва лист моделей")
    return act[0]


def _opisat_partii(rows: list[dict], vyvod) -> None:
    for r in rows:
        vyvod(f"  id {r['id']}: партия {r['batch']}, токен {r['token']}, статус {r['status']}" + ("" if r["error"] == "-" else f", ошибка: {r['error'][:60]}"))


def proba_partii(s, vyvod=print) -> int:
    rows = razobrat_partii(s.psql(SQL_PARTII))
    vyvod(f"партий в базе стенда: {len(rows)}")
    _opisat_partii(rows, vyvod)
    a = _aktivnaya_stenda(s)
    visit = [r for r in rows if r["status"] in ("requested", "uploading", "verifying")]
    n_items = _stend_count(s, "mesh_audit_items")
    vyvod(f"карточек в реестре стенда: {n_items} → страниц {max(1, -(-n_items // 20))}, партий по нумерации {max(1, -(-n_items // 200))}")
    vyvod(f"будет: активная {a['token']} партия {a['batch']} → {NOMER_STEND}; висящих requested/uploading/verifying → failed: {len(visit)}")
    vyvod("ПРОБА: ничего не записано")
    return 0


def vypolnit_partii(s, vyvod=print) -> int:
    a = _aktivnaya_stenda(s)
    s.psql(sql_partiya(a["token"], NOMER_STEND))
    rows = razobrat_partii(s.psql(SQL_PARTII))
    now = [r for r in rows if r["token"] == a["token"]][0]
    if now["batch"] != NOMER_STEND or now["status"] != "active":
        raise Otkaz(f"после записи партия {a['token']}: {now}")
    left = [r for r in rows if r["status"] in ("requested", "uploading", "verifying")]
    if left:
        raise Otkaz(f"после записи остались висящие партии: {left}")
    vyvod(f"партия {a['token']}: номер {a['batch']} → {NOMER_STEND}, висящие погашены")
    _opisat_partii(rows, vyvod)
    vyvod(f"ГОТОВО: партии. Откат: partiya otkat --nomer {a['batch']} (погашенные requested не возвращаются — они мусор)")
    return 0


def otkat_partii(s, nomer: int, vyvod=print) -> int:
    a = _aktivnaya_stenda(s)
    s.psql(sql_partiya_nazad(a["token"], nomer))
    vyvod(f"партия {a['token']}: номер {a['batch']} → {nomer}")
    return 0


# ───────────────────────── самопроверка ─────────────────────────

def _selftest() -> int:
    bad = []

    def chk(c, n):
        if not c:
            bad.append(n)
    T = "0123456789abcdef"
    chk(prod_cmd_ok(prod_psql(sql_cols("mesh_audit_items"))), "колонки")
    chk(prod_cmd_ok(prod_psql(sql_count_prod("mesh_audit_marks", T))), "счётчик")
    chk(prod_cmd_ok(prod_psql(sql_copy("mesh_audit_notes", ["id", "sku", "body"], T, True))), "copy без текстов")
    chk(prod_cmd_ok(prod_psql(sql_poster("posters-hd", T))), "список постеров")
    chk(prod_cmd_ok(prod_psql(M.SQL_PROD)), "партии")
    chk(prod_cmd_ok("du -sb /opt/remlab/test/mesh-audit/posters-hd") and prod_cmd_ok("tar -C /opt/remlab/test/mesh-audit/posters -cf - --ignore-failed-read -T -"), "du/tar")
    for evil in ("select * from mesh_audit_items", "select * from trial_jobs", "copy (select * from mesh_audit_items) to stdout", "select email from partners",
                 "copy (select id from partners where " + _filtr(T) + " order by id) to stdout",
                 "copy (select id, email from mesh_audit_items where " + _filtr(T) + " order by id) to stdout"):
        chk(not prod_cmd_ok(prod_psql(evil)), f"отказ: {evil[:40]}")
    chk(not prod_cmd_ok("tar -C /opt/remlab -cf - x") and not prod_cmd_ok("rm -rf /opt") and not prod_cmd_ok("cat /etc/passwd"), "прочее")
    chk(not prod_cmd_ok(prod_psql(sql_poster("posters", T)).replace("order by id", "order by id; drop table x")), "хвост")
    chk(kolonki(["id", "sku", "mark_was_bad", "x_token", "note"], ["id", "sku", "note"]) == ["id", "sku", "note"], "пересечение")
    chk(imena_postera("posters", ["/test/mesh-audit/posters/a-1.png", "/test/mesh-audit/posters/../x.png", "/test/mesh-audit/posters-hd/a.png", "https://h/test/mesh-audit/posters/b.webp", ""])
        == (["a-1.png", "b.webp"], 2), "имена постеров")
    chk(deletable_postery("/s/test/mesh-audit/posters", "/s") and not deletable_postery("/s/test/mesh-audit", "/s") and not deletable_postery("/s/test/mesh-audit/releases", "/s"), "deletable")
    chk("failed" in sql_partiya(T, 1) and f"token = '{T}'" in sql_partiya(T, 1) and "delete" not in sql_partiya(T, 1), "sql партии")
    chk(razobrat_partii(f"1#3#{T}#active#-\n2#1#fedcba9876543210#requested#-\n")[1]["status"] == "requested", "разбор партий")
    print("selftest: " + ("ОК" if not bad else f"ОШИБКИ: {bad}"))
    return 0 if not bad else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="grupa")
    for nm in ("tablicy", "postery", "partiya", "foto"):
        p = sub.add_parser(nm)
        p.add_argument("rezhim", choices=("proba", "vypolnit", "otkat"))
        p.add_argument("--nomer", type=int, default=3, help="для partiya otkat: прежний номер партии")
        p.add_argument("--token")
        p.add_argument("--tolko-prod", action="store_true")
        p.add_argument("--zameni", action="store_true")
        p.add_argument("--bez-tekstov", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    if not a.grupa:
        ap.error("нужно: tablicy|postery proba|vypolnit|otkat или --selftest")
    try:
        s = SredaD()
        if a.grupa == "foto":
            return proba_foto(s) if a.rezhim == "proba" else vypolnit_foto(s) if a.rezhim == "vypolnit" else otkat_foto(s)
        if a.grupa == "partiya":
            return proba_partii(s) if a.rezhim == "proba" else vypolnit_partii(s) if a.rezhim == "vypolnit" else otkat_partii(s, a.nomer)
        if a.grupa == "tablicy":
            return proba_tablic(s, a.token, a.tolko_prod, a.bez_tekstov) if a.rezhim == "proba" else vypolnit_tablic(s, a.token, a.zameni, a.bez_tekstov) if a.rezhim == "vypolnit" else otkat_tablic(s)
        return proba_posterov(s, a.token, a.tolko_prod) if a.rezhim == "proba" else vypolnit_posterov(s, a.token) if a.rezhim == "vypolnit" else otkat_posterov(s)
    except (Otkaz, ValueError) as e:
        print(f"ОТКАЗ: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
