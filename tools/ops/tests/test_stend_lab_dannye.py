"""Z177-n88л · тесты `tools/ops/stend_lab_dannye.py`: прод — только чтение по белому списку, запись на стенд — одна транзакция, постеры по списку."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
spec = importlib.util.spec_from_file_location("stend_lab_dannye", OPS / "stend_lab_dannye.py")
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)
M = D.M
TOK = "0123456789abcdef"
SKUS = ["sku_a", "sku_b"]
ROW = f"3{M.SEP}{TOK}{M.SEP}active{M.SEP}2{M.SEP}100{M.SEP}{json.dumps(SKUS)}"


def test_selftest():
    assert D._selftest() == 0


class Fake(D.SredaD):
    """Прод и стенд — словари; каждая команда на прод проходит ту же проверку белого списка, что и боевая."""

    def __init__(self, stend_rows=None, prod_cols=None, stend_cols=None, notes_body="текст"):
        self.stend, self.root, self.kto = "/s", False, None
        self.cmds, self.sql, self.tar = [], [], []
        self.rows = {t: ["1\tsku_a\tx", "2\tsku_b\ty"] for t in D.TABLES}
        self.pc = prod_cols or {t: ["id", "sku", "mark_was_bad"] if t == "mesh_audit_marks" else ["id", "sku", "body"] for t in D.TABLES}
        self.sc = stend_cols or {t: [c for c in self.pc[t] if c != "mark_was_bad"] + (["was_bad"] if t == "mesh_audit_marks" else []) for t in D.TABLES}
        self.stend_rows = stend_rows or {t: 0 for t in D.TABLES}
        self.posters = {"posters": ["/test/mesh-audit/posters/a.webp", "/test/mesh-audit/posters/b.webp", "/test/mesh-audit/posters/../x.webp"], "posters-hd": ["/test/mesh-audit/posters-hd/a.webp"]}
        self.files = {"/s/test/mesh-audit/posters": 0, "/s/test/mesh-audit/posters-hd": 0}

    def prod(self, cmd, timeout=300):
        assert D.prod_cmd_ok(cmd), cmd
        self._ssh(cmd)
        self.cmds.append(cmd)
        if cmd == M.PROD_PSQL:
            return ROW + "\n"
        q = cmd[len(D.PSQL):-1]
        for t in D.TABLES:
            if f"table_name = '{t}'" in q:
                return "\n".join(self.pc[t]) + "\n"
            if q.startswith(f"select count(*) from {t} "):
                return f"{len(self.rows[t])}\n"
            if q.startswith("copy (select") and f" from {t} " in q:
                return "".join(r + "\n" for r in self.rows[t])
        if q.startswith("select poster_hd_url"):
            return "\n".join(self.posters["posters-hd"]) + "\n"
        if q.startswith("select poster_url"):
            return "\n".join(self.posters["posters"]) + "\n"
        if cmd.startswith("du -sb"):
            return "1048576 /x\n"
        raise AssertionError(cmd)

    def psql(self, sql):
        if sql == M.SQL_STEND:
            return ROW + "\n"
        for t in D.TABLES:
            if f"table_name = '{t}'" in sql:
                return "\n".join(self.sc[t]) + "\n"
            if sql == f"select count(*) from {t}":
                return f"{self.stend_rows[t]}\n"
        self.sql.append(sql)
        for t in D.TABLES:
            self.stend_rows[t] = len(self.rows[t]) if "copy " + t in sql else (0 if "delete from" in sql and "copy " not in sql else self.stend_rows[t])
        return ""

    def stend_run(self, argv, inp=None, timeout=600):
        self.cmds.append(("stend", argv))
        return ""

    def kopiya_postery(self, kind, names, dest):
        self.tar.append((kind, names, dest))
        self.files[dest] = len(names)

    def chislo_faylov(self, path):
        return self.files.get(path, 0)

    def svobodno(self):
        return 50 * 2**30

    def est(self, path):
        return True


def run(fn, s, *a, **k):
    out = []
    rc = fn(s, *a, vyvod=out.append, **k)
    return rc, "\n".join(out)


def test_proba_tablic_writes_nothing_and_reports_columns():
    s = Fake()
    rc, out = run(D.proba_tablic, s, None)
    assert rc == 0 and "sku в ней: 2" in out and "только на проде: ['mark_was_bad']" in out and "ничего не записано" in out
    assert s.sql == [], "проба ничего не пишет"


def test_vypolnit_one_transaction_with_setval_and_counts():
    s = Fake()
    rc, out = run(D.vypolnit_tablic, s, None)
    assert rc == 0 and len(s.sql) == 1
    sql = s.sql[0]
    assert sql.startswith("begin;\n") and sql.rstrip().endswith("commit;") and sql.count("begin;") == 1
    for t in D.TABLES:
        assert f"copy {t} (" in sql and f"pg_get_serial_sequence('{t}', 'id')" in sql
    assert "mark_was_bad" not in sql, "колонка есть только на проде"
    assert "delete from" not in sql, "без --zameni ничего не удаляется"
    assert "\\.\n" in sql and "счётчики сверены" in out


def test_vypolnit_refuses_nonempty_stend_without_zameni_and_replaces_with():
    s = Fake(stend_rows={t: (3 if t == "mesh_audit_items" else 0) for t in D.TABLES})
    with pytest.raises(M.Otkaz, match="--zameni"):
        D.vypolnit_tablic(s, None, vyvod=lambda *_: None)
    assert s.sql == []
    s2 = Fake(stend_rows={t: (3 if t == "mesh_audit_items" else 0) for t in D.TABLES})
    rc, _ = run(D.vypolnit_tablic, s2, None, zameni=True)
    assert rc == 0 and s2.sql[0].count("delete from") == 5 and s2.sql[0].index("delete from mesh_audit_cancellations") < s2.sql[0].index("delete from mesh_audit_items")


def test_bez_tekstov_blanks_notes_body_in_prod_query():
    s = Fake()
    run(D.vypolnit_tablic, s, None, bez_tekstov=True)
    prod_copy = [c for c in s.cmds if isinstance(c, str) and "copy (select" in c and "mesh_audit_notes" in c]
    assert prod_copy and "''::text as body" in prod_copy[0] and ", body," not in prod_copy[0]
    s2 = Fake()
    run(D.vypolnit_tablic, s2, None)
    assert "''::text as body" not in "".join(c for c in s2.cmds if isinstance(c, str))


def test_count_mismatch_aborts_before_write():
    s = Fake()
    orig = s.prod

    def prod(cmd, timeout=300):
        r = orig(cmd, timeout)
        return r + "3\tsku_a\tz\n" if "copy (select" in cmd and "mesh_audit_marks" in cmd else r
    s.prod = prod
    with pytest.raises(M.Otkaz, match="данные менялись"):
        D.vypolnit_tablic(s, None, vyvod=lambda *_: None)
    assert s.sql == []


def test_otkat_clears_only_five_tables():
    s = Fake()
    rc, out = run(D.otkat_tablic, s)
    assert rc == 0 and s.sql[0].count("delete from") == 5 and "mesh_audit_batches" not in s.sql[0]


def test_postery_list_only_valid_names_and_copy():
    s = Fake()
    rc, out = run(D.proba_posterov, s, None)
    assert rc == 0 and "постеров 2 (320), 1 (1024)" in out and "не по правилам: 1" in out and s.tar == []
    rc, out = run(D.vypolnit_posterov, s, None)
    assert rc == 0 and s.tar == [("posters", ["a.webp", "b.webp"], "/s/test/mesh-audit/posters"), ("posters-hd", ["a.webp"], "/s/test/mesh-audit/posters-hd")]
    assert "в списке 2, на стенде файлов 2" in out


def test_postery_otkat_removes_only_poster_dirs():
    s = Fake()
    run(D.otkat_posterov, s)
    rm = [c[1] for c in s.cmds if isinstance(c, tuple) and c[1][0] == "rm"]
    assert rm == [["rm", "-rf", "--", "/s/test/mesh-audit/posters"], ["rm", "-rf", "--", "/s/test/mesh-audit/posters-hd"]]


def test_prod_whitelist_rejects_everything_else():
    q = lambda sql: D.prod_cmd_ok(D.prod_psql(sql))  # noqa: E731
    assert q(D.sql_copy("mesh_audit_items", ["id", "sku", "role"], TOK))
    for bad in ("select * from mesh_audit_items", f"select id from mesh_audit_items where {D._filtr(TOK)}", "select id from trial_jobs", "select email from partners",
                D.sql_copy("mesh_audit_items", ["id"], TOK) + "; drop table x", "copy (select id from mesh_audit_items) to stdout"):
        assert not q(bad), bad
    with pytest.raises(ValueError):
        D.sql_copy("mesh_audit_items", ["id", "owner_email"], TOK)
    with pytest.raises(ValueError):
        D.sql_copy("mesh_audit_items", ["id", "x_token"], TOK)
    with pytest.raises(AssertionError):
        D.sql_copy("partners", ["id"], TOK)
    assert not D.prod_cmd_ok("tar -C /opt/remlab -cf - -T -") and not D.prod_cmd_ok("tar -C /opt/remlab/test/mesh-audit/posters -cf - ../x")
    with pytest.raises(ValueError):
        D.sql_copy("mesh_audit_items", ["id"], "../etc")


def test_sql_vstavit_refuses_end_of_copy_marker_in_data():
    with pytest.raises(M.Otkaz):
        D.sql_vstavit([("mesh_audit_notes", ["id", "body"], "1\tx\n\\.\n2\ty\n")], False)


def test_partiya_proba_writes_nothing_and_vypolnit_one_transaction():
    s = Fake()
    state = {"rows": [f"1#3#{TOK}#active#-", "2#1#fedcba9876543210#requested#-"]}
    orig = s.psql

    def psql(sql):
        if sql == D.SQL_PARTII:
            return "\n".join(state["rows"]) + "\n"
        if sql == "select count(*) from mesh_audit_items":
            return "200\n"
        if sql.startswith("begin;") and "failed" in sql:
            state["rows"] = [f"1#1#{TOK}#active#-", "2#1#fedcba9876543210#failed#x"]
            s.sql.append(sql)
            return ""
        return orig(sql)
    s.psql = psql
    rc, out = run(D.proba_partii, s)
    assert rc == 0 and "партия 3 → 1" in out and "failed: 1" in out and s.sql == []
    rc, out = run(D.vypolnit_partii, s)
    assert rc == 0 and len(s.sql) == 1 and s.sql[0].count("begin;") == 1 and "delete" not in s.sql[0] and "номер 3 → 1" in out


def test_sql_vstavit_skips_empty_table():
    sql = D.sql_vstavit([("mesh_audit_items", ["id", "sku"], "1\tx\n"), ("mesh_audit_cancellations", ["id", "sku"], "")], False)
    assert "copy mesh_audit_items (id, sku) from stdin;" in sql and "copy mesh_audit_cancellations" not in sql
    assert "\n\n\\." not in sql and "\\.\n\\." not in sql, "пустого COPY нет"
    assert "pg_get_serial_sequence('mesh_audit_cancellations', 'id')" in sql, "последовательность выровнена и для пустой таблицы"


def test_foto_url_rules_and_magic():
    assert D.url_vnesh("https://cdn.example.com/a/b.jpg?x=1") and not D.url_vnesh("http://cdn.example.com/a.jpg") and not D.url_vnesh("https://u:p@cdn.example.com/a.jpg")
    assert not D.url_vnesh("https://cdn.example.com:8443/a.jpg") and not D.url_vnesh("/photos/a.jpg") and not D.url_vnesh("https://cdn.example.com/a b.jpg")
    assert D.tip_po_bajtam(b"\xff\xd8\xff\xe0xx") == "jpg" and D.tip_po_bajtam(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "webp" and D.tip_po_bajtam(b"<html>") is None
    assert D.FOTO_NAME_RE.match(D.imya_foto("https://x/a.jpg", b"\xff\xd8\xff"))
    with pytest.raises(ValueError):
        D.sql_foto_zapis([(1, "../x.jpg")])
    with pytest.raises(ValueError):
        D.sql_foto_nazad([(1, "http://x/a")])


class FotoSreda(Fake):
    def __init__(self):
        super().__init__()
        self.db = {1: "https://cdn.a/1.jpg", 2: "https://cdn.a/2.jpg", 3: "/photos/3.jpg"}
        self.fs = {}

    def psql(self, sql):
        if sql == D.SQL_FOTO:
            return "".join(f"{i}|{u}\n" for i, u in self.db.items())
        if "like" in sql and sql.startswith("select"):
            return "".join(f"{i}|{u}\n" for i, u in self.db.items() if u.startswith(D.FOTO_PREFIX))
        for ln in sql.splitlines():
            if ln.startswith("update mesh_audit_items set image_url = "):
                new = ln.split("= ", 1)[1].split(" where")[0].strip("\x27").replace("$fz$", "")
                self.db[int(ln.rsplit("id = ", 1)[1].split(" ")[0].rstrip(";"))] = new
        self.sql.append(sql)
        return ""

    def zapisat_foto(self, dest, name, data):
        self.fs[name] = data

    def chitat_karta(self, dest):
        return self.fs.get("_karta.tsv", b"").decode()


def test_foto_vypolnit_and_otkat(monkeypatch):
    s = FotoSreda()
    monkeypatch.setattr(D, "skachat", lambda u: (b"\xff\xd8\xff\xe0" + u.encode(), "") if u.endswith("1.jpg") else (None, "HTTP 403"))
    rc, out = run(D.vypolnit_foto, s)
    assert rc == 0 and "скачано 1 из 2" in out and "HTTP 403 — 1" in out
    assert s.db[1].startswith(D.FOTO_PREFIX) and s.db[2] == "https://cdn.a/2.jpg" and s.db[3] == "/photos/3.jpg"
    assert "_karta.tsv" in s.fs and s.fs["_karta.tsv"].decode().startswith("1\thttps://cdn.a/1.jpg")
    rc, out = run(D.otkat_foto, s)
    assert rc == 0 and s.db[1] == "https://cdn.a/1.jpg" and "возвращены: 1" in out


def test_foto_vypolnit_refuses_when_nothing_downloaded(monkeypatch):
    s = FotoSreda()
    monkeypatch.setattr(D, "skachat", lambda u: (None, "HTTP 403"))
    with pytest.raises(M.Otkaz, match="ни одного"):
        D.vypolnit_foto(s, vyvod=lambda *_: None)
    assert s.sql == []


def test_foto_proba_reports_hosts_and_writes_nothing(monkeypatch):
    s = FotoSreda()
    monkeypatch.setattr(D, "skachat", lambda u: (b"\xff\xd8\xff", ""))
    rc, out = run(D.proba_foto, s)
    assert rc == 0 and "внешних https: 2" in out and "хост cdn.a: 2" in out and "прочих (относительные и др.): 1" in out and s.sql == []


def _foto_sreda(tmp_path):
    s = Fake()
    s.stend = str(tmp_path / "stend")
    dest = D.dest_foto(s.stend)
    Path(dest).mkdir(parents=True)
    return s, dest


def test_zapisat_foto_ne_idet_po_podlozhennoj_ssylke(tmp_path):
    s, dest = _foto_sreda(tmp_path)
    victim = tmp_path / "victim.txt"
    victim.write_text("ВАЖНОЕ")
    name = "a" * 40 + ".jpg"
    (Path(dest) / name).symlink_to(victim)                      # remlab-test подложил ссылку на чужой файл
    s.zapisat_foto(dest, name, b"\xff\xd8\xff\xe0data")
    assert victim.read_text() == "ВАЖНОЕ"                         # цель не тронута
    assert not (Path(dest) / name).is_symlink() and (Path(dest) / name).read_bytes() == b"\xff\xd8\xff\xe0data"


def test_zapisat_foto_ne_idet_po_zhestkoj_ssylke(tmp_path):
    s, dest = _foto_sreda(tmp_path)
    victim = tmp_path / "victim.txt"
    victim.write_text("ВАЖНОЕ")
    name = "b" * 40 + ".png"
    import os
    os.link(victim, Path(dest) / name)
    s.zapisat_foto(dest, name, b"\x89PNG\r\n\x1a\nxx")
    assert victim.read_text() == "ВАЖНОЕ"


def test_zapisat_foto_otkaz_esli_katalog_ssylka_ili_ne_to_imya(tmp_path):
    s = Fake()
    s.stend = str(tmp_path / "stend")
    real = tmp_path / "real"
    real.mkdir()
    dest = D.dest_foto(s.stend)
    Path(dest).parent.mkdir(parents=True)
    Path(dest).symlink_to(real)
    with pytest.raises(D.Otkaz):
        s.zapisat_foto(dest, "c" * 40 + ".jpg", b"x")
    assert list(real.iterdir()) == []
    with pytest.raises(D.Otkaz):
        s.zapisat_foto(dest, "../evil.jpg", b"x")


def test_otkat_foto_ne_snimaet_ssylku(tmp_path):
    s = Fake()
    s.stend = str(tmp_path / "stend")
    real = tmp_path / "real"
    real.mkdir()
    dest = D.dest_foto(s.stend)
    Path(dest).parent.mkdir(parents=True)
    Path(dest).symlink_to(real)
    s.chitat_karta = lambda d: ""
    with pytest.raises(D.Otkaz):
        D.otkat_foto(s, vyvod=lambda *_: None)
