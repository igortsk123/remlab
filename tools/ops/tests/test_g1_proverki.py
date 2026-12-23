"""Z101 Г1 (остаток): `infra/test-env/g1_proverki.py` — env прод↔тест, схема ↔ db/init, браузер; и как их итог влияет на подпись
в `test_env_update.py`. Без docker и сети: поддельный sh. Запуск: `python -m pytest tools/ops/tests/test_g1_proverki.py -q -p no:cacheprovider`."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

TE = Path(__file__).resolve().parents[3] / "infra" / "test-env"
sys.path.insert(0, str(TE))
import g1_proverki as G  # noqa: E402
import zelenyj as Z  # noqa: E402

TOK = "tajnyj-klyuch-ssylki-0123456789abcdef"
ENV_TEST = "PATH=/usr/bin\nNODE_ENV=production\nAPP_VERSION=abc\nDATABASE_URL=postgres://remlab:parol@db/remlab\nREMLAB_FAKE_AI=1\nFEATURE_X=on\nTEST_PUBLIC_URL=https://192.168.0.44:8443\n"
ENV_PROD = "PATH=/usr/bin\nNODE_ENV=production\nAPP_VERSION=def\nDATABASE_URL=postgres://remlab:drugoj@db/remlab\nREMLAB_FAKE_AI=0\nFEATURE_X=on\nGEMINI_API_KEY=sekret\n"
SHEMA = ["c|leads|id|integer|NO|nextval('leads_id_seq'::regclass)", "c|leads|phone|text|YES|", "i|leads|leads_pkey|CREATE UNIQUE INDEX leads_pkey ON public.leads USING btree (id)"]
ISKL = json.loads((TE / "g1-isklyucheniya.json").read_text())


# ── imena: секреты не выходят ──

def test_imena_bez_znachenij_sekretov():
    d = G.imena(ENV_PROD + "SESSION_SALT=1\nYOOKASSA_SECRET_KEY=true\nkriv stroka\n=bez imeni\n")
    assert d["imena"] == sorted(["PATH", "NODE_ENV", "APP_VERSION", "DATABASE_URL", "REMLAB_FAKE_AI", "FEATURE_X", "GEMINI_API_KEY", "SESSION_SALT", "YOOKASSA_SECRET_KEY"])
    assert d["flagi"] == {"FEATURE_X": "on", "REMLAB_FAKE_AI": "0"}, "значение — только у флага с несекретным именем"
    t = json.dumps(d)
    assert "sekret" not in t and "drugoj" not in t and "def" not in t


def test_imena_cli_ne_pechataet_znachenij(capsys, monkeypatch):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO(ENV_PROD))
    assert G.main(["imena"]) == 0
    out = capsys.readouterr().out
    assert "sekret" not in out and "drugoj" not in out and json.loads(out)["imena"]


# ── сверка env ──

def test_sverka_sovpalo_s_isklyucheniyami():
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(ENV_TEST), ISKL)
    assert ok, t


@pytest.mark.parametrize("dop_prod,dop_test,chto", [
    ("NEW_FLAG=1\n", "", "только на проде: NEW_FLAG"),
    ("", "STRANNOE=1\n", "только на стенде: STRANNOE"),
])
def test_sverka_lishnee_imya_krasnoe(dop_prod, dop_test, chto):
    ok, t = G.sverit_env(G.imena(ENV_PROD + dop_prod), G.imena(ENV_TEST + dop_test), ISKL)
    assert not ok and chto in t


def test_sverka_flag_raznyj_krasnyj():
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(ENV_TEST.replace("FEATURE_X=on", "FEATURE_X=off")), ISKL)
    assert not ok and "FEATURE_X on≠off" in t


def test_sverka_flag_tolko_s_odnoj_storony():
    ok, t = G.sverit_env(G.imena(ENV_PROD.replace("FEATURE_X=on", "FEATURE_X=zzz")), G.imena(ENV_TEST), ISKL)
    assert not ok and "FEATURE_X —≠on" in t


# ── схема ──

def test_shema_sovpala():
    ok, t = G.raznica_shemy(SHEMA, list(reversed(SHEMA)))
    assert ok and "таблиц 1" in t


def test_shema_lishnee_i_net():
    ok, t = G.raznica_shemy(SHEMA + ["c|tmp_x|a|text|YES|"], SHEMA[1:])
    assert not ok and "лишнее на стенде 2" in t and "c|tmp_x|a" in t and "nextval" not in t


def test_shema_svezhaya_pustaya():
    assert G.raznica_shemy(SHEMA, [])[0] is False
    assert G.raznica_shemy([], [])[0] is False, "обе пустые — не «совпало»"


# ── Proverki с поддельным sh ──

class Sh:
    def __init__(self, env_test=ENV_TEST, zhivaya=SHEMA, svezhaya=SHEMA, init_rc=0, pw_out="  14 passed (12.0s)\n", pw_rc=0, pw_exc=None):
        self.calls, self.env_test, self.zh, self.sv, self.init_rc, self.pw_out, self.pw_rc, self.pw_exc = [], env_test, zhivaya, svezhaya, init_rc, pw_out, pw_rc, pw_exc

    def __call__(self, args, inp=None, env=None, timeout=600, cwd=None):
        a = [str(x) for x in args]
        self.calls.append((a, env, timeout, cwd))
        ok = lambda out="": subprocess.CompletedProcess(a, 0, out.encode(), b"")     # noqa: E731
        if a[1:4] == ["exec", "app", "printenv"]:
            return ok(self.env_test)
        if a[1:3] == ["exec", "db"]:
            baza, sql = a[a.index("-d") + 1], a[-1]
            if sql.startswith("SELECT"):
                return ok("\n".join(self.zh if baza == "remlab" else self.sv))
            return ok()
        if a[0] == "bash":
            return subprocess.CompletedProcess(a, self.init_rc, b"", b"")
        if a[0].endswith("playwright"):
            if self.pw_exc:
                raise self.pw_exc
            return subprocess.CompletedProcess(a, self.pw_rc, self.pw_out.encode(), b"")
        raise AssertionError(a)


@pytest.fixture
def mir(tmp_path):
    env_dir, rel = tmp_path / "stend", tmp_path / "rel"
    (env_dir / "state" / "g1").mkdir(parents=True)
    (env_dir / "state" / "g1" / "prod-env.json").write_text(json.dumps(G.imena(ENV_PROD)))
    (rel / "infra" / "test-env").mkdir(parents=True)
    (rel / "infra" / "test-env" / "g1-isklyucheniya.json").write_text(json.dumps({"tolko_prod": [".*"], "tolko_test": [".*"], "flag_raznye": [".*"]}))
    iskl = tmp_path / "ustanovleno" / "g1-isklyucheniya.json"    # Я1: исключения — установленная копия, не выпуск (в выпуске — подмена «всё можно»)
    iskl.parent.mkdir()
    iskl.write_text(json.dumps(ISKL))
    (rel / "playwright.stend.config.ts").write_text("//")
    nm = tmp_path / "nm"
    (nm / ".bin").mkdir(parents=True)
    (nm / ".bin" / "playwright").write_text("")
    okr = {"G1_NODE_MODULES": str(nm), "TEST_ACCESS_TOKEN": TOK, "TEST_PUBLIC_URL": "https://192.168.0.44:8443"}
    return {"env_dir": env_dir, "rel": rel, "okr": okr, "nm": nm, "iskl": iskl}


def P(m, sh, **kw):
    kw.setdefault("iskl", m["iskl"])
    return G.Proverki(m["env_dir"], m["rel"], sh, m["okr"], stend="/x/stend.sh", **kw)


def test_vse_zelenye(mir):
    sh = Sh()
    r = P(mir, sh).vse()
    assert set(r) == {"g1_env", "g1_shema", "g1_brauzer"} and all(ok for ok, _ in r.values()), r
    assert set(r) == set(Z.OBYAZATELNYE) - {"health", "versiya", "vitrina"}, "ворота требуют все проверки Г1"


def test_env_net_snimka(mir):
    (mir["env_dir"] / "state" / "g1" / "prod-env.json").unlink()
    ok, t = P(mir, Sh()).sverka_env()
    assert not ok and "нет снимка" in t


def test_env_snimok_staryj(mir):
    p = mir["env_dir"] / "state" / "g1" / "prod-env.json"
    ok, t = P(mir, Sh(), now=lambda: p.stat().st_mtime + G.SNIMOK_MAKS_S + 1).sverka_env()
    assert not ok and "старше 30 дней" in t
    assert P(mir, Sh(), now=lambda: p.stat().st_mtime + G.SNIMOK_MAKS_S - 60).sverka_env()[0]


def test_env_net_isklyuchenij(mir):
    mir["iskl"].unlink()
    assert "исключений" in P(mir, Sh()).sverka_env()[1]
    mir["iskl"].write_text("[]")
    assert "исключений" in P(mir, Sh()).sverka_env()[1]


def test_ya1_isklyucheniya_vypuska_ne_chitayutsya(mir):
    """Я1: в выпуске список «всё можно» — расхождение всё равно красное: читается установленная копия"""
    sh = Sh(env_test=ENV_TEST + "\nLISHNEE_IMYA=1\n")
    ok, t = P(mir, sh).sverka_env()
    assert not ok and "LISHNEE_IMYA" in t


def test_ya1_po_umolchaniyu_ryadom_s_g1_proverki():
    p = G.Proverki(Path("/x"), Path("/rel"), None, {})
    assert p.iskl == TE / "g1-isklyucheniya.json" and p.iskl.is_file()


def test_env_printenv_upal(mir):
    sh = Sh()
    sh.env_test = None
    orig = sh.__call__

    def upal(args, **kw):
        if list(args)[1:4] == ["exec", "app", "printenv"]:
            return subprocess.CompletedProcess(args, 1, b"", b"")
        return orig(args, **kw)
    ok, t = P(mir, upal).sverka_env()
    assert not ok and "не прочитан" in t


def test_shema_vremennaya_baza_sozdana_i_udalena(mir):
    sh = Sh(svezhaya=SHEMA[:2])
    ok, t = P(mir, sh).shema()
    assert not ok and "лишнее на стенде 1" in t
    sql = [c[0][-1] for c in sh.calls if c[0][1:3] == ["exec", "db"] and "-d" in c[0] and c[0][c[0].index("-d") + 1] == "postgres"]
    assert sql[0].startswith("DROP DATABASE IF EXISTS remlab_g1_sverka") and sql[1] == "CREATE DATABASE remlab_g1_sverka" and sql[-1].startswith("DROP DATABASE")
    init = next(c for c in sh.calls if c[0][0] == "bash")
    assert init[1]["DB_INIT_DIR"] == str(mir["rel"] / "db/init") and "-d remlab_g1_sverka" in init[1]["PSQL_CMD"], "db/init — во временную базу, не в живую"


def test_shema_db_init_ne_leg_baza_vsyo_ravno_udalena(mir):
    sh = Sh(init_rc=1)
    ok, t = P(mir, sh).shema()
    assert not ok and "не лёг" in t and sh.calls[-1][0][-1].startswith("DROP DATABASE")


def test_brauzer_ne_nastroen(mir):
    mir["okr"].pop("G1_NODE_MODULES")
    sh = Sh()
    ok, t = P(mir, sh).brauzer()
    assert not ok and "не настроен" in t and sh.calls == []


def test_brauzer_kuka_v_okruzhenii_no_ne_v_itoge(mir):
    sh = Sh(pw_out=f"  1) [pk] › stend/stranicy.stend.ts › / ... rt_k={TOK}\n  1 failed\n  4 passed\n", pw_rc=1)
    ok, t = P(mir, sh).brauzer()
    assert not ok and TOK not in t and "1) [pk]" in t
    a, env, timeout, cwd = sh.calls[0]
    assert env["STEND_KUKA"] == TOK and env["STEND_BASE_URL"] == "https://192.168.0.44:8443" and timeout == 600 and cwd == str(mir["rel"])
    assert TOK not in " ".join(a), "кука — не в аргументах (видны в ps)"
    assert os.readlink(mir["rel"] / "node_modules") == str(mir["nm"])


@pytest.mark.parametrize("out,rc", [("  14 passed\n", 1), ("", 0), ("  14 passed\n  1 flaky\n", 0),
                                    # Я2: код 0, но прошло мало или что-то пропущено — не зелёный
                                    ("  8 skipped\n", 0), ("  1 passed\n", 0), ("  0 passed, 8 skipped\n", 0), ("  13 passed\n", 0),
                                    ("  14 passed\n  1 skipped\n", 0), ("  14 passed\n  2 did not run\n", 0), ("  14 passed\n  1 interrupted\n", 0)])
def test_brauzer_krasnyj(mir, out, rc):
    assert P(mir, Sh(pw_out=out, pw_rc=rc)).brauzer()[0] is False


def test_brauzer_dolgo(mir):
    ok, t = P(mir, Sh(pw_exc=subprocess.TimeoutExpired("pw", 600))).brauzer()
    assert not ok and "дольше 10 мин" in t


def test_brauzer_net_konfiga_v_vypuske(mir):
    (mir["rel"] / "playwright.stend.config.ts").unlink()
    assert "нет playwright.stend.config.ts" in P(mir, Sh()).brauzer()[1]


def test_brauzer_net_ssylki(mir):
    mir["okr"]["TEST_ACCESS_TOKEN"] = ""
    assert "личной ссылки" in P(mir, Sh()).brauzer()[1]


# ── файлы браузера в репозитории ──

def test_fajly_brauzera_est_i_bez_chuzhih_importov():
    root = TE.parents[1]
    for f in G.FAJLY_BRAUZERA:
        assert (root / f).exists(), f
    for f in (root / "e2e" / "stend").glob("*.ts"):
        imp = [s for s in f.read_text().splitlines() if s.startswith("import ")]
        assert all('"@playwright/test"' in s or '"node:' in s for s in imp), f"{f.name}: в выпуск попадают только эти файлы — локальных импортов нельзя"
    cfg = (root / "playwright.stend.config.ts").read_text()
    assert "STEND_KUKA" in cfg and "e2e/cookies-seen.json" in cfg and "width: 375, height: 667" in cfg and "workers: 1" in cfg
    assert "e2e/cookies-seen.json" in G.FAJLY_BRAUZERA, "конфиг читает его из корня выпуска"


def test_isklyuchenie_tolko_imya_celikom():
    ok, t = G.sverit_env(G.imena(ENV_PROD + "REMLAB_FAKE_AI_DOP=0\n"), G.imena(ENV_TEST + "REMLAB_FAKE_AI_DOP=1\n"), ISKL)
    assert not ok and "REMLAB_FAKE_AI_DOP 0≠1" in t, "шаблон исключения — на имя целиком, не на начало"


@pytest.mark.parametrize("nm", ["otnositelnyj/nm", "BEZ_PLAYWRIGHT"])
def test_brauzer_nm_kriv(mir, tmp_path, nm):
    mir["okr"]["G1_NODE_MODULES"] = str(tmp_path / "pusto") if nm == "BEZ_PLAYWRIGHT" else nm
    sh = Sh()
    assert "не настроен" in P(mir, sh).brauzer()[1] and sh.calls == []
