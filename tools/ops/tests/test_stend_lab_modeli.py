"""Z177-q10: `tools/ops/stend_lab_modeli.py` — модели /lab на стенд. Подставной мир: прод — словарь, стенд — временная папка, база стенда — запоминающий двойник.
Настоящий Postgres здесь не нужен (SQL проверяется вручную на пустой временной базе, не на стенде)."""
import hashlib
import importlib.util
import json
import re
from pathlib import Path

import pytest

P = Path(__file__).resolve().parents[1] / "stend_lab_modeli.py"
spec = importlib.util.spec_from_file_location("stend_lab_modeli", P)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

TOK = "0123456789abcdef"
FILES = {"sku_1/model.glb": b"glTF-1" * 50, "sku_2/model.glb": b"glTF-2" * 70}


def manifest(files=FILES):
    return {k: {"bytes": len(v), "sha": hashlib.sha256(v).hexdigest()} for k, v in files.items()}


class Mir:
    """Подставная среда: те же методы, что у `Sreda`; всё, что «ушло на прод», запоминается (проверка «только чтение»)."""

    def __init__(self, tmp, files=FILES, skus=("sku:1", "sku:2"), free=13 * 2**30, status="active", bytes_total=None):
        self.stend = str(tmp / "stend")
        Path(self.stend).mkdir()
        self.files, self.free, self.prod_cmds, self.sql, self.rm = files, free, [], [], []
        self.bytes = bytes_total if bytes_total is not None else sum(len(v) for v in files.values())
        self.row = f"3#{TOK}#{status}#{len(files)}#{self.bytes}#" + (json.dumps(list(skus)) if skus is not None else "-")
        self.db = {}                        # token → status
        self.bad_copy = False

    def prod(self, cmd, timeout=0):
        assert M.prod_cmd_ok(cmd), cmd
        self.prod_cmds.append(cmd)
        if cmd.startswith("docker exec"):
            return self.row + "\n"
        if cmd.startswith("du -sb"):
            return f"{self.bytes}\t{M.prod_dir(TOK)}\n"
        if cmd.startswith("find"):
            return "".join(f"{M.prod_dir(TOK)}/{k}\n" for k in self.files)
        if cmd.startswith("cat"):
            return json.dumps(manifest(self.files))
        raise AssertionError(cmd)

    def svobodno(self):
        return self.free

    def est(self, path):
        return Path(path).is_dir()

    def stend_run(self, argv, inp=None, timeout=0):
        if argv[0] == "mkdir":
            Path(argv[-1]).mkdir(parents=True)
        elif argv[0] == "chmod":
            pass
        elif argv[0] == "mv":
            Path(argv[-2]).rename(argv[-1])
        elif argv[0] == "rm":
            import shutil
            assert M.deletable(argv[-1], self.stend), argv
            self.rm.append(argv[-1])
            shutil.rmtree(argv[-1])
        else:
            raise AssertionError(argv)
        return ""

    def kopiya(self, token, staging):
        assert token == TOK
        for k, v in self.files.items():
            f = Path(staging) / k
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(v + (b"X" if self.bad_copy and k.startswith("sku_2") else b""))

    def psql(self, sql):
        self.sql.append(sql)
        if sql.startswith("begin;") and "insert into mesh_audit_batches" in sql:
            t = re.search(r"values \(\d+, '([0-9a-f]{16})'", sql).group(1)
            for k, v in self.db.items():
                if v == "active" and k != t:
                    self.db[k] = "retiring"
            self.db[t] = "active"
            return ""
        if sql.startswith("begin;") and "delete from" in sql:
            self.db.pop(re.search(r"token = '([0-9a-f]{16})'", sql).group(1), None)
            return ""
        return "".join(f"3#{k}#{v}#{len(self.files)}#{self.bytes}#-\n" for k, v in self.db.items())


def dest(m):
    return Path(M.dest_dir(m.stend, TOK))


def test_proba_nichego_ne_pishet(tmp_path):
    m, out = Mir(tmp_path), []
    assert M.proba(m, None, vyvod=out.append) == 0
    assert not dest(m).exists() and not Path(M.dest_dir(m.stend, TOK, staging=True)).exists() and m.db == {} and m.sql == [M.SQL_STEND] and m.rm == []
    t = "\n".join(out)
    assert TOK in t and "PROBA: ничего не записано" in t and "retiring" in t


def test_proba_tolko_prod_ne_trogaet_stend(tmp_path):
    m, out = Mir(tmp_path), []
    assert M.proba(m, None, tolko_prod=True, vyvod=out.append) == 0 and m.sql == []


def test_vypolnit_kopiya_sha_baza_i_tolko_chtenie_prod(tmp_path):
    m, out = Mir(tmp_path), []
    assert M.vypolnit(m, None, vyvod=out.append) == 0
    assert M.proverit_katalog(str(dest(m)), manifest()) == [] and not Path(M.dest_dir(m.stend, TOK, staging=True)).exists()
    assert m.db == {TOK: "active"}
    assert len(m.prod_cmds) == 4 and all(M.prod_cmd_ok(c) for c in m.prod_cmds), "прод — четыре чтения"
    assert not any(re.search(r"\b(rm|mv|insert|update|delete)\b", c) for c in m.prod_cmds)
    ins = [s for s in m.sql if "insert into" in s]
    assert len(ins) == 1 and ins[0].startswith("begin;") and ins[0].rstrip().endswith("commit;"), "запись одной транзакцией"
    assert "ГОТОВО" in "\n".join(out)


def test_vypolnit_idempotentno(tmp_path):
    m = Mir(tmp_path)
    M.vypolnit(m, None, vyvod=lambda *_: None)
    out = []
    assert M.vypolnit(m, None, vyvod=out.append) == 0
    assert m.db == {TOK: "active"} and "копирование пропущено" in "\n".join(out) and m.rm == []
    assert len([s for s in m.sql if "insert into" in s]) == 2 and all("on conflict (token) do update" in s for s in m.sql if "insert into" in s)


def test_vypolnit_ploxaya_kopiya_otkat_staging_bazy_net(tmp_path):
    m = Mir(tmp_path)
    m.bad_copy = True
    with pytest.raises(M.Otkaz, match="проверка после копии"):
        M.vypolnit(m, None, vyvod=lambda *_: None)
    assert not dest(m).exists() and not Path(M.dest_dir(m.stend, TOK, staging=True)).exists() and m.db == {} and not any("insert" in s for s in m.sql)


def test_vypolnit_chuzhoj_katalog_ne_sovpadaet_otkaz(tmp_path):
    m = Mir(tmp_path)
    dest(m).mkdir(parents=True)
    (dest(m) / "sku_1").mkdir()
    (dest(m) / "sku_1" / "model.glb").write_bytes(b"inoe")
    with pytest.raises(M.Otkaz, match="не совпадает"):
        M.vypolnit(m, None, vyvod=lambda *_: None)
    assert m.db == {} and m.rm == []


def test_predely_razmera_i_mesta(tmp_path):
    m = Mir(tmp_path, bytes_total=M.LIMIT_BYTES + 1)
    with pytest.raises(M.Otkaz, match="вне предела"):
        M.vypolnit(m, None, vyvod=lambda *_: None)
    m = Mir(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path, free=8 * 2**30, bytes_total=816 * 2**20)
    with pytest.raises(M.Otkaz, match="свободно"):
        M.vypolnit(m, None, vyvod=lambda *_: None)
    assert m.db == {} and not dest(m).exists()


def test_neverny_token_i_netu_partii(tmp_path):
    m = Mir(tmp_path)
    for bad in ("../../etc", "ZZ", "0123456789ABCDEF", "0123"):
        with pytest.raises(M.Otkaz, match="16 hex"):
            M.vypolnit(m, bad, vyvod=lambda *_: None)
        with pytest.raises(M.Otkaz):
            M.otkat(m, bad, vyvod=lambda *_: None)
    with pytest.raises(M.Otkaz, match="нет активной"):
        M.vypolnit(m, "f" * 16, vyvod=lambda *_: None)
    m2 = Mir(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, status="retiring")
    with pytest.raises(M.Otkaz, match="активных партий 0"):
        M.vypolnit(m2, None, vyvod=lambda *_: None)
    assert m.sql == [] and m.rm == []


def test_otkat_snimaet_stroku_i_tolko_svoj_katalog(tmp_path):
    m = Mir(tmp_path)
    M.vypolnit(m, None, vyvod=lambda *_: None)
    chuzhoj = Path(M.dest_root(m.stend)) / ("f" * 16)
    chuzhoj.mkdir()
    (chuzhoj / "x").write_text("чужое")
    assert M.otkat(m, None, vyvod=lambda *_: None) == 0
    assert m.db == {} and not dest(m).exists() and chuzhoj.is_dir() and (chuzhoj / "x").read_text() == "чужое"
    assert m.rm == [M.dest_dir(m.stend, TOK)]
    assert M.otkat(m, TOK, vyvod=lambda *_: None) == 0, "повторный откат безопасен"


def test_udalit_ne_trogaet_nichego_krome_papki_partii(tmp_path):
    m = Mir(tmp_path)
    for bad in (m.stend, M.dest_root(m.stend), M.dest_root(m.stend) + "/..", "/home", M.dest_dir(m.stend, TOK) + "/sku_1"):
        with pytest.raises(M.Otkaz, match="ОТКАЗ"):
            M.udalit(m, bad)
    assert m.rm == []


def test_main_selftest_i_otkaz_vozvrashchaet_1(monkeypatch, capsys):
    assert M.main(["--selftest"]) == 0
    monkeypatch.setattr(M, "Sreda", lambda: (_ for _ in ()).throw(M.Otkaz("нет связи")))
    assert M.main(["--proba"]) == 1 and "ОТКАЗ: нет связи" in capsys.readouterr().out


def test_fayl_bez_sekretov_i_bez_zapisi_na_prod():
    t = P.read_text(encoding="utf-8")
    assert not re.search(r"(?i)(password|secret|BEGIN PRIVATE)", t)
    assert "stend.env" not in t and "'.env'" not in t and '".env"' not in t, "ключи и env стенда не читаются"


def test_ssh_na_prod_idet_na_port_22222_ot_uchetki_i_bez_vvoda(monkeypatch):
    monkeypatch.setattr(M.os, "geteuid", lambda: 1000)
    s = M.Sreda()
    a = s._ssh("du -sb " + M.prod_dir(TOK))
    assert a[0] == "ssh" and a[a.index("-p") + 1] == "22222" and "BatchMode=yes" in a and M.PROD in a and a[-1].startswith("du -sb ")
    monkeypatch.setattr(M.os, "geteuid", lambda: 0)
    monkeypatch.setenv("SUDO_USER", "direktor")
    a = M.Sreda()._ssh("du -sb " + M.prod_dir(TOK))
    assert a[:4] == ["sudo", "-n", "-u", "direktor"] and a[4] == "ssh" and a[a.index("-p") + 1] == "22222", "от root — ssh от вызвавшей учётки, порт тот же"
    with pytest.raises(ValueError, match="вне белого списка"):
        s._ssh("rm -rf /")


def test_proba_pokazyvaet_chuzhuyu_aktivnuyu_partiyu_i_chto_otkat_ne_vernet(tmp_path):
    m, out = Mir(tmp_path), []
    m.db = {"f" * 16: "active"}
    assert M.proba(m, None, vyvod=out.append) == 0
    t = "\n".join(out)
    assert "ВНИМАНИЕ" in t and "f" * 16 in t and "НЕ вернёт" in t
    m2, out2 = Mir(tmp_path / "z" if (tmp_path / "z").mkdir() is None else tmp_path), []
    M.proba(m2, None, vyvod=out2.append)
    assert "чужой активной партии нет" in "\n".join(out2)


# ── настоящая Postgres: только ПУСТАЯ база TEST_DATABASE_URL (не стенд, не прод); своя схема, в конце снимается. Идея — из a11/z177-q4 (чужой глаз) ──
import os
import shutil
import subprocess
import uuid

URL = os.environ.get("TEST_DATABASE_URL")
KOREN = Path(__file__).resolve().parents[3]


@pytest.fixture
def basa(monkeypatch):
    if not URL or not shutil.which("psql"):
        pytest.skip("нет TEST_DATABASE_URL или psql")
    shema = "lmt_" + uuid.uuid4().hex[:10]
    ddl = (KOREN / "db" / "init" / "010-mesh-audit.sql").read_text(encoding="utf-8")
    tab = re.search(r"create table if not exists mesh_audit_batches \(.*?\n\);", ddl, re.S).group(0)
    alt = re.search(r"alter table mesh_audit_batches add column if not exists skus jsonb;", ddl).group(0)

    def psql(sql, svoya=True):
        env = dict(os.environ, PGOPTIONS=f"-c search_path={shema}" if svoya else "")
        r = subprocess.run(["psql", URL, "-X", "-q", "-t", "-A", "-v", "ON_ERROR_STOP=1"], input=sql, text=True, capture_output=True, env=env, timeout=60)
        assert r.returncode == 0, r.stderr[:300]
        return r.stdout
    psql(f"create schema {shema};", False)
    psql(tab + "\n" + alt)
    yield psql
    psql(f"drop schema {shema} cascade;", False)


def test_baza_vstavka_povtor_smena_partii_i_snyatie(basa):
    a = {"batch": 3, "token": "a" * 16, "status": "active", "files_total": 2, "bytes_total": 9, "skus": ["x:1", "y'2", 'z"3']}
    b = {**a, "batch": 4, "token": "b" * 16, "skus": None}
    basa(M.sql_vkl(a, 2, 9))
    basa(M.sql_vkl(a, 2, 9))
    assert basa("select count(*) from mesh_audit_batches;").strip() == "1", "повтор — без дублей"
    basa(M.sql_vkl(b, 5, 50))
    q = "select token, status, coalesce(jsonb_array_length(skus), -1) from mesh_audit_batches order by id;"
    assert basa(q).split() == [f"{'a' * 16}|retiring|3", f"{'b' * 16}|active|-1"]
    rows = M.razobrat_stroki(basa(M.SQL_STEND))
    assert [(r["token"], r["status"], r["skus"]) for r in rows] == [("b" * 16, "active", None), ("a" * 16, "retiring", ["x:1", "y'2", 'z"3'])]
    basa(M.sql_snyat("b" * 16))
    assert basa("select token, status from mesh_audit_batches;").split() == [f"{'a' * 16}|retiring"]


def test_baza_oshibka_vnutri_tranzakcii_nichego_ne_zapisyvaet(basa):
    a = {"batch": 3, "token": "a" * 16, "status": "active", "files_total": 1, "bytes_total": 1, "skus": ["x"]}
    with pytest.raises(AssertionError):
        basa(M.sql_vkl(a, 1, 1).replace("commit;", "select 1/0;\ncommit;"))
    assert basa("select count(*) from mesh_audit_batches;").strip() == "0"
