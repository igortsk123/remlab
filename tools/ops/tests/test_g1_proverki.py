"""Z101 Г1 (остаток): `infra/test-env/g1_proverki.py` — env прод↔тест, схема ↔ db/init, браузер; и как их итог влияет на подпись
в `test_env_update.py`. Без docker и сети: поддельный sh. Запуск: `python -m pytest tools/ops/tests/test_g1_proverki.py -q -p no:cacheprovider`."""
import json
import os
import re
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
    def __init__(self, env_test=ENV_TEST, zhivaya=SHEMA, svezhaya=SHEMA, init_rc=0, pw_out="  15 passed (12.0s)\n", pw_rc=0, pw_exc=None):
        self.calls, self.env_test, self.zh, self.sv, self.init_rc, self.pw_out, self.pw_rc, self.pw_exc = [], env_test, zhivaya, svezhaya, init_rc, pw_out, pw_rc, pw_exc

    def __call__(self, args, inp=None, env=None, timeout=600, cwd=None):
        a = [str(x) for x in args]
        self.calls.append((a, env, timeout, cwd))
        ok = lambda out="": subprocess.CompletedProcess(a, 0, out.encode(), b"")     # noqa: E731
        if a[1:] == ["env-app"]:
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
    (env_dir / "state" / "g1" / "prod-env.json").write_text(json.dumps(dict(G.imena(ENV_PROD), at=int(time.time()))))
    (rel / "infra" / "test-env").mkdir(parents=True)
    (rel / "infra" / "test-env" / "g1-isklyucheniya.json").write_text(json.dumps({"tolko_prod": [".*"], "tolko_test": [".*"], "flag_raznye": [".*"]}))
    iskl = tmp_path / "ustanovleno" / "g1-isklyucheniya.json"    # Я1: исключения — установленная копия, не выпуск (в выпуске — подмена «всё можно»)
    iskl.parent.mkdir()
    iskl.write_text(json.dumps(ISKL))
    (rel / "playwright.stend.config.ts").write_text("// конфиг ВЫПУСКА — не исполняется")
    (rel / "e2e" / "stend").mkdir(parents=True)
    (rel / "e2e" / "cookies-seen.json").write_text("{}")             # все файлы FAJLY_BRAUZERA — в распаковке (иначе «не проверено: в выпуске нет …»)
    (rel / "lib").mkdir()
    (rel / "lib" / "metrika.ts").write_text("export {}")
    (rel / "tools").mkdir()
    (rel / "tools" / "apply-db-init.sh").write_text("# установленный")      # Я7: та же версия, что в /opt
    ust = tmp_path / "ust"                                         # Я3: установленная копия (/opt/remlab-test): исполняемое — отсюда
    (ust / "tools").mkdir(parents=True)
    (ust / "tools" / "apply-db-init.sh").write_text("# установленный")
    (ust / "playwright.stend.config.ts").write_text("// установленный конфиг")
    nm = tmp_path / "nm"
    (nm / ".bin").mkdir(parents=True)
    (nm / ".bin" / "playwright").write_text("")
    okr = {"G1_NODE_MODULES": str(nm), "TEST_ACCESS_TOKEN": TOK, "TEST_PUBLIC_URL": "https://192.168.0.44:8443"}
    return {"env_dir": env_dir, "rel": rel, "okr": okr, "nm": nm, "iskl": iskl, "ust": ust}


def P(m, sh, **kw):
    kw.setdefault("iskl", m["iskl"])
    kw.setdefault("ust", m["ust"])
    kw.setdefault("fajly_ust", ("tools/apply-db-init.sh",))
    return G.Proverki(m["env_dir"], m["rel"], sh, m["okr"], stend="/x/stend.sh", **kw)


def test_vse_zelenye(mir):
    sh = Sh()
    r = P(mir, sh).vse()
    assert set(r) == {"g1_ustanovka", "g1_env", "g1_shema", "g1_brauzer"} and all(ok for ok, _ in r.values()), r
    assert set(r) == set(Z.OBYAZATELNYE) - {"health", "versiya", "vitrina"}, "ворота требуют все проверки Г1"


def test_env_net_snimka(mir):
    (mir["env_dir"] / "state" / "g1" / "prod-env.json").unlink()
    ok, t = P(mir, Sh()).sverka_env()
    assert not ok and "нет снимка" in t


def test_env_snimok_staryj(mir):
    p = mir["env_dir"] / "state" / "g1" / "prod-env.json"
    at = json.loads(p.read_text())["at"]
    ok, t = P(mir, Sh(), now=lambda: at + G.SNIMOK_MAKS_S + 1).sverka_env()
    assert not ok and "старше 30 дней" in t
    assert P(mir, Sh(), now=lambda: at + G.SNIMOK_MAKS_S - 60).sverka_env()[0]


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


def test_env_snimok_stenda_upal(mir):
    sh = Sh()
    sh.env_test = None
    orig = sh.__call__

    def upal(args, **kw):
        if list(args)[1:] == ["env-app"]:
            return subprocess.CompletedProcess(args, 1, b"", b"")
        return orig(args, **kw)
    ok, t = P(mir, upal).sverka_env()
    assert not ok and "не прочитан" in t


def test_env_stenda_tem_zhe_sposobom_chto_prod_i_HOME_ne_isklyuchen(mir):
    """HOME — не исключение: стенд снимается как прод (Config.Env, команда `env-app`), а не printenv; HOME на стенде теперь — настоящее расхождение"""
    sh = Sh()
    assert P(mir, sh).sverka_env()[0]
    assert [c[0][1:] for c in sh.calls] == [["env-app"]], "один способ снимка с продом; printenv/exec не зовётся"
    assert "HOME" not in json.loads((TE / "g1-isklyucheniya.json").read_text()).get("tolko_test", [])
    assert "HOME" not in json.loads((TE / "g1-isklyucheniya.json").read_text()).get("prichiny", {})
    ok, t = P(mir, Sh(env_test=ENV_TEST + "\nHOME=/root\n")).sverka_env()
    assert not ok and "HOME" in t


def test_stend_sh_env_app_est_i_bez_printenv():
    s = (TE / "stend.sh").read_text()
    assert "env-app)" in s and "{{range .Config.Env}}" in s and "printenv" not in s


def test_shema_vremennaya_baza_sozdana_i_udalena(mir):
    sh = Sh(svezhaya=SHEMA[:2])
    ok, t = P(mir, sh).shema()
    assert not ok and "лишнее на стенде 1" in t
    sql = [c[0][-1] for c in sh.calls if c[0][1:3] == ["exec", "db"] and "-d" in c[0] and c[0][c[0].index("-d") + 1] == "postgres"]
    assert sql[0].startswith("DROP DATABASE IF EXISTS remlab_g1_sverka") and sql[1] == "CREATE DATABASE remlab_g1_sverka" and sql[-1].startswith("DROP DATABASE")
    init = next(c for c in sh.calls if c[0][0] == "bash")
    assert init[0][1] == str(mir["ust"] / "tools" / "apply-db-init.sh"), "Я3: прогонщик db/init — установленный, не из выпуска"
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


@pytest.mark.parametrize("out,rc", [("  15 passed\n", 1), ("", 0), ("  15 passed\n  1 flaky\n", 0),
                                    # Я2: код 0, но прошло мало или что-то пропущено — не зелёный
                                    ("  8 skipped\n", 0), ("  1 passed\n", 0), ("  0 passed, 8 skipped\n", 0), ("  14 passed\n", 0),
                                    ("  15 passed\n  1 skipped\n", 0), ("  15 passed\n  2 did not run\n", 0), ("  15 passed\n  1 interrupted\n", 0)])
def test_brauzer_krasnyj(mir, out, rc):
    assert P(mir, Sh(pw_out=out, pw_rc=rc)).brauzer()[0] is False


def test_brauzer_dolgo(mir):
    ok, t = P(mir, Sh(pw_exc=subprocess.TimeoutExpired("pw", 600))).brauzer()
    assert not ok and "дольше 10 мин" in t


def test_brauzer_net_konfiga_v_ustanovlennoj(mir):
    (mir["ust"] / "playwright.stend.config.ts").unlink()
    sh = Sh()
    assert "нет установленного" in P(mir, sh).brauzer()[1] and sh.calls == []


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
        for s in imp:
            if '"@playwright/test"' in s or '"node:' in s:
                continue
            # локальный импорт — только файла, который сам едет в распаковку выпуска (FAJLY_BRAUZERA), иначе на стенде «Cannot find module»
            m = re.search(r'from "(\.{1,2}/[^"]+)"', s)
            cel = (f.parent / m.group(1)).resolve() if m else None
            vezut = {(root / x).resolve() for x in G.FAJLY_BRAUZERA}
            assert cel and any(cel.with_suffix(".ts") == v or v in cel.parents for v in vezut), f"{f.name}: {s} — этого файла в выпуске нет"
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



# ── приёмка r5 круг 2: Я3–Я6 ──

def test_ya3_konfig_brauzera_ustanovlennyj(mir):
    sh = Sh()
    assert P(mir, sh).brauzer()[0]
    a = sh.calls[0][0]
    cfg = mir["rel"] / G.G1_KONFIG
    assert a[-2:] == ["-c", str(cfg)] and cfg.read_text() == "// установленный конфиг", "Я3: исполняется конфиг установленной копии"


def test_ya3_net_ustanovlennogo_db_init(mir):
    (mir["ust"] / "tools" / "apply-db-init.sh").unlink()
    sh = Sh()
    ok, t = P(mir, sh).shema()
    assert not ok and "нет установленного" in t and not [c for c in sh.calls if c[0][0] == "bash"]
    assert sh.calls[-1][0][-1].startswith("DROP DATABASE"), "временная база убрана и при отказе"


def test_ya3_po_umolchaniyu_koren_ustanovlennoj_kopii():
    p = G.Proverki(Path("/x"), Path("/rel"), None, {})
    assert p.ust == TE.parents[1] and (p.ust / "tools" / "apply-db-init.sh").is_file() and (p.ust / "playwright.stend.config.ts").is_file()


def test_ya3_net_spekov_v_vypuske(mir):
    (mir["rel"] / "e2e" / "stend").rmdir()
    assert "нет e2e/stend" in P(mir, Sh()).brauzer()[1]


def test_ya5_sql_shemy_tipy_i_ogranicheniya():
    for x in ("format_type(a.atttypid, a.atttypmod)", "pg_get_constraintdef(con.oid)", "pg_sequences", "pg_enum", "pg_indexes"):
        assert x in G.SQL_SHEMA, x
    assert "data_type||" not in G.SQL_SHEMA.split("pg_sequences")[0], "тип колонки — не information_schema.data_type (USER-DEFINED)"


def test_ya5_tolko_net_na_stende():
    ok, t = G.raznica_shemy(SHEMA[:2], SHEMA)
    assert not ok and "нет на стенде 1" in t and "лишнее" not in t


def test_ya5_raznyj_tip_vektora_krasnyj():
    zh = ["c|items|emb|vector(768)|YES|"]
    ok, t = G.raznica_shemy(zh, ["c|items|emb|vector(1536)|YES|"])
    assert not ok and "лишнее на стенде 1" in t and "нет на стенде 1" in t


@pytest.mark.parametrize("at", [None, "123", 1.5, True])
def test_ya6a_net_at_ne_provereno(mir, at):
    p = mir["env_dir"] / "state" / "g1" / "prod-env.json"
    d = json.loads(p.read_text())
    d.pop("at")
    if at is not None:
        d["at"] = at
    p.write_text(json.dumps(d))
    ok, t = P(mir, Sh()).sverka_env()
    assert not ok and "нет времени снятия" in t


def test_ya6a_touch_ne_osvezhaet(mir):
    p = mir["env_dir"] / "state" / "g1" / "prod-env.json"
    d = json.loads(p.read_text())
    d["at"] = int(time.time()) - G.SNIMOK_MAKS_S - 100
    p.write_text(json.dumps(d))                                      # mtime свежий, at старый
    ok, t = P(mir, Sh()).sverka_env()
    assert not ok and "старше 30 дней" in t


def test_ya6a_at_v_budushchem(mir):
    p = mir["env_dir"] / "state" / "g1" / "prod-env.json"
    d = json.loads(p.read_text())
    d["at"] = int(time.time()) + 2 * 3600
    p.write_text(json.dumps(d))
    assert "в будущем" in P(mir, Sh()).sverka_env()[1]


def test_ya6b_otkrytyj_flag_s_sekretnym_imenem():
    assert "ENABLE_TOKEN_AUTH" not in G.imena("ENABLE_TOKEN_AUTH=1\n")["flagi"]
    assert G.imena("ENABLE_TOKEN_AUTH=1\nX_TOKEN=abc\n", ["ENABLE_TOKEN_AUTH", "X_TOKEN"])["flagi"] == {"ENABLE_TOKEN_AUTH": "1"}, \
        "значение — только у флага; не-флаг из списка не раскрывается"
    iskl = dict(ISKL, flag_otkrytye=["ENABLE_TOKEN_AUTH"])
    prod = G.imena(ENV_PROD + "ENABLE_TOKEN_AUTH=1\n", iskl["flag_otkrytye"])
    test = G.imena(ENV_TEST + "ENABLE_TOKEN_AUTH=0\n", iskl["flag_otkrytye"])
    ok, t = G.sverit_env(prod, test, iskl)
    assert not ok and "ENABLE_TOKEN_AUTH 1≠0" in t


def test_ya6b_otkrytye_v_sverke_iz_isklyuchenij(mir):
    mir["iskl"].write_text(json.dumps(dict(ISKL, flag_otkrytye=["ENABLE_TOKEN_AUTH"])))
    p = mir["env_dir"] / "state" / "g1" / "prod-env.json"
    p.write_text(json.dumps(dict(G.imena(ENV_PROD + "ENABLE_TOKEN_AUTH=1\n", ["ENABLE_TOKEN_AUTH"]), at=int(time.time()))))
    ok, t = P(mir, Sh(env_test=ENV_TEST + "ENABLE_TOKEN_AUTH=0\n")).sverka_env()
    assert not ok and "ENABLE_TOKEN_AUTH 1≠0" in t


def test_ya6b_cli_imena_s_otkrytymi(capsys, monkeypatch):
    import io
    monkeypatch.setattr(G, "HERE", Path(__file__).parent / "_net_takoj_papki")
    monkeypatch.setattr(sys, "stdin", io.StringIO("ENABLE_TOKEN_AUTH=1\n"))
    assert G.main(["imena"]) == 0
    assert json.loads(capsys.readouterr().out)["flagi"] == {}, "без списка рядом — значение флага с секретным именем не выходит"


def test_ya6v_chuzhaya_ssylka_zamenyaetsya(mir, tmp_path):
    (mir["rel"] / "node_modules").symlink_to(tmp_path / "chuzhoe")
    assert P(mir, Sh()).brauzer()[0]
    assert os.readlink(mir["rel"] / "node_modules") == str(mir["nm"])


def test_ya6v_papka_node_modules_v_vypuske_otkaz(mir):
    (mir["rel"] / "node_modules").mkdir()
    sh = Sh()
    ok, t = P(mir, sh).brauzer()
    assert not ok and "не ссылка" in t and sh.calls == []


# ── Г1 красный 23.12: браузеры из stend.env, набор под стенд «только /try», исключения по снимку прода ──

def test_brauzer_put_k_brauzeram_iz_stend_env(mir):
    mir["okr"]["PLAYWRIGHT_BROWSERS_PATH"] = "/opt/remlab-test/pw/ms-playwright"
    sh = Sh()
    ok, t = P(mir, sh).brauzer()
    assert ok, t
    assert sh.calls[0][1]["PLAYWRIGHT_BROWSERS_PATH"] == "/opt/remlab-test/pw/ms-playwright", "иначе Playwright ищет браузеры в HOME стенда"


def test_brauzer_put_k_brauzeram_otnositelnyj(mir):
    mir["okr"]["PLAYWRIGHT_BROWSERS_PATH"] = "pw/ms-playwright"
    sh = Sh()
    ok, t = P(mir, sh).brauzer()
    assert not ok and "PLAYWRIGHT_BROWSERS_PATH" in t and sh.calls == []


def test_brauzer_bez_puti_k_brauzeram_ne_peredayot(mir):
    sh = Sh()
    assert P(mir, sh).brauzer()[0]
    assert "PLAYWRIGHT_BROWSERS_PATH" not in sh.calls[0][1]


def test_nabor_brauzera_pod_stend_tolko_try():
    root = TE.parents[1]
    cfg = (root / "playwright.stend.config.ts").read_text()
    pk, d375 = cfg.split('name: "375"')
    assert '"**/e2e/smoke.spec.ts"' not in cfg and "e2e/smoke.spec.ts" not in G.FAJLY_BRAUZERA, \
        "smoke — для старого сайта: на стенде «только /try» 5 из 6 падают на любом выпуске"
    assert '"**/e2e/stend/*.pk.ts"' in pk and "*.pk.ts" not in d375, "закрытый контур — только на ПК"
    s = (root / "e2e" / "stend" / "stranicy.stend.ts").read_text()
    assert 'STRANICY = ["/", "/try", "/demo/", "/privacy"]' in s, "/calc на новом проде нет"
    z = (root / "e2e" / "stend" / "zakryto.pk.ts").read_text()
    testov = z.count("\ntest(") + 2 * z.count('for (const put of ["/calc", "/rooms"])')
    assert testov == 7 and G.BRAUZER_MIN == 4 * 2 + testov, "BRAUZER_MIN = все тесты набора (Я2): 4 страницы × 2 + 7 на ПК"


def test_sverka_dlinnyj_spisok_i_eshchyo_n():
    dop = "".join(f"NOVOE_{i}=x\n" for i in range(11))
    ok, t = G.sverit_env(G.imena(ENV_PROD + dop), G.imena(ENV_TEST), ISKL)
    assert not ok and "NOVOE_6 и ещё 3" in t, "список режется на 8 — сколько ещё, видно"


PROD_2312 = ("AI_PROVIDER=gateway\nCONTACT_RETENTION_DAYS=\nEXTRACT_MODEL=openai/gpt-4o-mini\nLEADS_ADMIN_TG_CHAT_ID=123\n"
             "LEADS_RETENTION_DAYS=\nLEADS_SMTP_PASS=p\nLEADS_SMTP_USER=u\nPARSE_PROXY_URLS=http://u:p@h:1\n"
             "PAID_DAILY_CAP_GEN=200\nPAID_DAILY_CAP_PARSE=500\nTRIAL_WORKER_TOKEN=t\n"
             "TRIAL_FILE_RETENTION_HOURS=24\nTRIAL_RESULT_RETENTION_DAYS=7\nTRIAL_OWN_IPS=1.2.3.4\nTRIAL_OWN_KEY=k\nVERCEL_AI_GATEWAY_KEY=v\n")   # снимок 24.12 (Г1 красный на edb377b5)
TEST_2312 = ("AI_PROVIDER=gateway\nCONTACT_RETENTION_DAYS=\nEXTRACT_MODEL=openai/gpt-4o-mini\nTRIAL_FILE_RETENTION_HOURS=24\nTRIAL_RESULT_RETENTION_DAYS=7\n"
             "APP_URL=https://192.168.0.44:8443\nTRIAL_WORKER_SINGLE=1\nTRIAL_WORKER_TOKENS=dev-stend=ab\n"
             "PAID_DAILY_CAP_GEN=1\nPAID_DAILY_CAP_PARSE=1\n")


def test_sverka_snimok_23_12_zelenyj_po_isklyucheniyam():
    ok, t = G.sverit_env(G.imena(ENV_PROD + PROD_2312), G.imena(ENV_TEST + TEST_2312), ISKL)
    assert ok, t


@pytest.mark.parametrize("imya", ["VERCEL_AI_GATEWAY_KEY", "TRIAL_OWN_KEY", "TRIAL_OWN_IPS"])
def test_sverka_sekrety_i_adresa_vladeltsa_tolko_na_prode_dopustimy(imya):
    """24.12: три имени, которых на стенде быть не должно, названы в исключениях прямо (шаблон API_KEY их не ловил); нет их на проде — тоже не красный."""
    assert imya in ISKL["tolko_prod"] and ISKL["prichiny"][imya].strip()
    ok, t = G.sverit_env(G.imena(ENV_PROD + PROD_2312), G.imena(ENV_TEST + TEST_2312), ISKL)
    assert ok, t
    bez = "".join(s + "\n" for s in PROD_2312.splitlines() if not s.startswith(imya + "="))
    ok, t = G.sverit_env(G.imena(ENV_PROD + bez), G.imena(ENV_TEST + TEST_2312), ISKL)
    assert ok, "нет имени и на проде — тоже не красный"


@pytest.mark.parametrize("imya", ["AI_PROVIDER", "EXTRACT_MODEL", "CONTACT_RETENTION_DAYS", "TRIAL_FILE_RETENTION_HOURS", "TRIAL_RESULT_RETENTION_DAYS"])
def test_sverka_nastrojki_kak_na_prode_ne_isklyucheny(imya):
    # несекретные настройки стенд берёт как прод (compose), а не прячет исключением: нет на стенде — красный
    test = "".join(s + "\n" for s in TEST_2312.splitlines() if not s.startswith(imya + "="))
    ok, t = G.sverit_env(G.imena(ENV_PROD + PROD_2312), G.imena(ENV_TEST + test), ISKL)
    assert not ok and imya in t


def test_compose_nastrojki_kak_na_prode():
    c = (TE / "compose.yml").read_text()
    for x in ("AI_PROVIDER", "EXTRACT_MODEL"):
        assert f"- {x}=${{{x}?" in c, x                    # нет в stend.env — стенд не встаёт (приёмка r6)
    assert "- CONTACT_RETENTION_DAYS=${CONTACT_RETENTION_DAYS:-}" in c
    assert "- TRIAL_WORKER_LEGACY=${TRIAL_WORKER_LEGACY:-}" in c, "есть в боевом compose с 21.12 — без строки Г1 покраснеет после выкладки (r4)"
    assert not re.search(r"^\s*- TRIAL_WORKER_TOKEN=", c, re.M), "общий токен воркера на стенд не кладём"
    for x in ("TRIAL_FILE_RETENTION_HOURS", "TRIAL_RESULT_RETENTION_DAYS"):   # сроки хранения /try — как на проде (24.12), значение из stend.env
        assert f"- {x}=${{{x}:-}}" in c, x
    for x in ("VERCEL_AI_GATEWAY_KEY", "TRIAL_OWN_IPS"):
        assert not re.search(rf"^\s*- {x}=", c, re.M), f"{x}: на стенде нельзя"
    # ключ владельца (Z120, директор 24.12): только СВОЙ из stend.env, пусто по умолчанию — значения прода в compose не бывает
    assert re.findall(r"^\s*- TRIAL_OWN_KEY=.*$", c, re.M) == ["      - TRIAL_OWN_KEY=${TRIAL_OWN_KEY:-}"]


def test_imena_app_boevogo_compose_protiv_compose_stenda_zelenye_po_isklyucheniyam():
    """24.12 (замечание r4): имя, добавленное в боевой docker-compose.yml (TRIAL_WORKER_LEGACY, 21.12), без строки в compose стенда
    краснило бы Г1 только после выкладки. Статически: имена env сервиса app боевого compose против стенда по исключениям."""
    import yaml

    def imena_app(p):
        env = yaml.safe_load(p.read_text(encoding="utf-8"))["services"]["app"].get("environment", [])
        return sorted({str(x).split("=", 1)[0] for x in (env if isinstance(env, list) else list(env))})

    prod, stend = imena_app(TE.parents[1] / "docker-compose.yml"), imena_app(TE / "compose.yml")
    assert "TRIAL_WORKER_LEGACY" in prod, "проверка потеряла смысл: имя ушло из боевого compose — убрать и из стенда, если не нужно"
    ok, t = G.sverit_env({"imena": prod, "flagi": {}}, {"imena": stend, "flagi": {}}, ISKL)
    assert ok, t


def test_isklyucheniya_s_prichinoj():
    pr = ISKL["prichiny"]
    for k in ("tolko_prod", "tolko_test", "flag_raznye", "flag_otkrytye"):
        for p in ISKL.get(k, []):
            assert str(pr.get(p, "")).strip(), f"{k}: {p} — без причины"


def test_brauzer_itog_bez_upravlyayushchih_simvolov(mir):
    out = f"\x1b[?25l\x1b[1A\x1b[2K  1) [pk] \u203a e2e/stend/zakryto.pk.ts \u203a /calc \x1b[1;31mrt_k={TOK}\x1b[39m\n\x1b[1A\x1b[2K  1 failed\n  14 passed\n"
    ok, t = P(mir, Sh(pw_out=out, pw_rc=1)).brauzer()
    assert not ok and "\x1b" not in t and t.startswith("1) [pk]") and TOK not in t
    ok, t = P(mir, Sh(pw_out="\x1b[1A\x1b[2K  15 passed (1.1m)\n", pw_rc=0)).brauzer()
    assert ok and t == "15 passed (1.1m)", t


def test_brauzer_okruzhenie_tolko_chetyre_imeni_ostalnoe_iz_stend_env_ne_idyot(mir):
    """Приёмка r6: из stend.env в браузер идёт только путь к браузерам; пароли базы, срок ссылки, ключи — нет (мутация «весь stend.env» выживала)."""
    mir["okr"]["PLAYWRIGHT_BROWSERS_PATH"] = "/opt/remlab-test/pw/ms-playwright"
    mir["okr"].update({"POSTGRES_PASSWORD": "CANARY-PG", "GEMINI_API_KEY": "CANARY-KEY", "TEST_ACCESS_EXPIRES": "9999999999", "HOME": "/CANARY-HOME"})
    sh = Sh()
    assert P(mir, sh).brauzer()[0]
    env = sh.calls[0][1]
    assert set(env) == {"STEND_BASE_URL", "STEND_KUKA", "CI", "PLAYWRIGHT_BROWSERS_PATH"}, sorted(env)
    assert "CANARY" not in " ".join(env.values())


# ── временное исключение TAUCLOUD_* (24.12): прод ещё без выкладки Taucloud, стенд (compose) уже отдаёт app 4 пустых имени ──

TAUCLOUD = ["TAUCLOUD_REAL_IP", "TAUCLOUD_NODES", "TAUCLOUD_IP_HEADER", "TAUCLOUD_NODE_FACTOR"]
ENV_TEST_TAU = ENV_TEST + "".join(f"{x}=\n" for x in TAUCLOUD)


def _utc(den: str) -> float:                       # полдень по UTC указанного дня
    import calendar
    import datetime
    d = datetime.date.fromisoformat(den)
    return calendar.timegm(d.timetuple()) + 12 * 3600


def test_vremennoe_taucloud_zelenyj_do_sroka_i_vidno_v_itoge():
    for den, ost in (("2026-12-30", 7), ("2027-01-06", 0)):
        ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(ENV_TEST_TAU), ISKL, now=_utc(den))
        assert ok, (den, t)
        assert f"ВРЕМЕННО допущено до 2027-01-06 (осталось {ost} дн.)" in t and "TAUCLOUD_REAL_IP" in t, t


def test_vremennoe_taucloud_posle_sroka_krasnyj_s_napominaniem():
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(ENV_TEST_TAU), ISKL, now=_utc("2027-01-07"))
    assert not ok
    assert "только на стенде: TAUCLOUD_IP_HEADER, TAUCLOUD_NODES, TAUCLOUD_NODE_FACTOR, TAUCLOUD_REAL_IP" in t, t
    assert "срок временного исключения вышел 2027-01-06" in t and "снять после выкладки на прод" in t


def test_vremennoe_tolko_chetyre_imeni_ostalnye_tauclud_krasnye():
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(ENV_TEST_TAU + "TAUCLOUD_DRUGOE=\n"), ISKL, now=_utc("2026-12-25"))
    assert not ok and "только на стенде: TAUCLOUD_DRUGOE" in t and "TAUCLOUD_REAL_IP" not in t.split("ВРЕМЕННО")[0]


def test_vremennoe_ne_pryachet_tolko_na_prode_i_flagi():
    ok, t = G.sverit_env(G.imena(ENV_PROD + "TAUCLOUD_REAL_IP=\n"), G.imena(ENV_TEST), ISKL, now=_utc("2026-12-25"))
    assert not ok and "только на проде: TAUCLOUD_REAL_IP" in t, "список tolko_test не действует на имя, которого нет на стенде"


def test_vremennoe_posle_vykladki_na_prod_molchit_dazhe_posle_sroka():
    """прод получил имена — исключение не нужно, красного и предупреждения нет (в тестах с настоящим файлом бомбы замедленного действия нет)"""
    for den in ("2026-12-25", "2027-03-01"):
        ok, t = G.sverit_env(G.imena(ENV_PROD + "".join(f"{x}=\n" for x in TAUCLOUD)), G.imena(ENV_TEST_TAU), ISKL, now=_utc(den))
        assert ok and "ВРЕМЕННО" not in t, (den, t)


def _vr(**kw):
    e = {"spisok": "tolko_test", "imena": ["NOVOE_IMYA"], "prichina": "проба", "s": "2026-12-24", "do": "2026-12-28"}
    e.update(kw)
    return dict(ISKL, vremennye=[e])


@pytest.mark.parametrize("kw", [
    {"do": "2027-01-01"},                          # окно 8 дней — длиннее недели
    {"do": "2026-12-23"},                          # конец раньше начала
    {"do": "завтра"}, {"s": None}, {"prichina": " "}, {"spisok": "flag_raznye"}, {"imena": "NOVOE_IMYA"},
], ids=["okno-8-dnej", "konec-ran'she", "data-slovom", "net-nachala", "net-prichiny", "chuzhoj-spisok", "imena-ne-spisok"])
def test_vremennoe_isporchennoe_ne_dejstvuet(kw):
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(ENV_TEST + "NOVOE_IMYA=\n"), _vr(**kw), now=_utc("2026-12-25"))
    assert not ok and "только на стенде: NOVOE_IMYA" in t, t


def test_vremennoe_rabochee_dejstvuet():
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(ENV_TEST + "NOVOE_IMYA=\n"), _vr(), now=_utc("2026-12-25"))
    assert ok and "осталось 3 дн." in t


def test_vremennye_v_faile_s_prichinoj_i_oknom_do_nedeli():
    import datetime
    vr = ISKL.get("vremennye", [])
    assert vr and all(set(e) == {"spisok", "imena", "prichina", "s", "do"} for e in vr), "каждое временное: список, имена, причина, даты"
    for e in vr:
        assert e["spisok"] in ("tolko_prod", "tolko_test") and e["imena"] and all(re_.isidentifier() for re_ in e["imena"]), e
        assert e["prichina"].strip() and "снят" in e["prichina"], "причина — и когда снимать"
        s, do = datetime.date.fromisoformat(e["s"]), datetime.date.fromisoformat(e["do"])
        assert 0 <= (do - s).days <= G.VREMENNOE_MAKS_DNEJ, e


def test_vremennoe_zhdet_vykladki_partner_trial_imena_v_oboih_compose_i_dopuskayutsya_po_srok():
    """26.12 (Z134/Z130/Z120): имена API партнёров и журнала загрузок уже в compose прода и стенда, в запущенном app прода их ещё нет — Г1 красный
    «только на стенде». Временная строка: имена точные, в ОБОИХ compose (иначе строка не про них), только в tolko_test, окно ≤ 7 дней, зелёный до срока и красный после."""
    import datetime

    e = next(x for x in ISKL["vremennye"] if "PARTNER_API" in x["imena"])
    ZHDUT = {"PARTNER_API", "PARTNER_LIMIT_COPY_TO", "PARTNER_QUEUE_MAX", "PARTNER_QUEUE_PER_PARTNER", "PARTNER_SECRET_KEY", "PARTNER_SECRET_KEY_PREV",
             "TRIAL_ACCESS_LOG", "TRIAL_ACCESS_LOG_DAYS", "TRIAL_ADMIN_KEY_HASH", "TRIAL_KEY_SECRET", "TRIAL_KEY_SECRET_PREV", "TRIAL_WORKER_LEGACY"}   # снимок Г1 26.12
    assert set(e["imena"]) == ZHDUT and len(e["imena"]) == len(ZHDUT), sorted(set(e["imena"]) ^ ZHDUT)
    assert e["spisok"] == "tolko_test" and "ждёт выкладки на прод" in e["prichina"] and e["s"] == "2026-12-30" and e["do"] == "2027-01-06"
    assert (datetime.date.fromisoformat(e["do"]) - datetime.date.fromisoformat(e["s"])).days <= G.VREMENNOE_MAKS_DNEJ
    for compose in (TE.parents[1] / "docker-compose.yml", TE / "compose.yml"):
        c = compose.read_text(encoding="utf-8")
        for x in e["imena"]:
            assert re.search(rf"^\s*- {x}=", c, re.M), f"{compose.name}: {x} нет — временная строка про имя, которого не отдают"
    import yaml

    def imena_app(p):
        env = yaml.safe_load(p.read_text(encoding="utf-8"))["services"]["app"].get("environment", [])
        return sorted({str(x).split("=", 1)[0] for x in (env if isinstance(env, list) else list(env))})

    # снимок прода «до выкладки» = имена боевого compose без этих; стенд = compose стенда: красный без строки, зелёный со строкой (ни одно имя не лишнее и не пропущено)
    prod_do = {"imena": [x for x in imena_app(TE.parents[1] / "docker-compose.yml") if x not in ZHDUT], "flagi": {}}
    stend_compose = {"imena": imena_app(TE / "compose.yml"), "flagi": {}}
    ok, t = G.sverit_env(prod_do, stend_compose, ISKL, now=_utc("2026-12-30"))
    assert ok and "ВРЕМЕННО допущено до" in t, t
    bez = dict(ISKL, vremennye=[x for x in ISKL["vremennye"] if x is not e])
    ok, t = G.sverit_env(prod_do, stend_compose, bez, now=_utc("2026-12-30"))
    assert not ok and all(x in t or "и ещё" in t for x in e["imena"][:6]), t
    stend = ENV_TEST + "".join(f"{x}=\n" for x in e["imena"])
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(stend), ISKL, now=_utc("2026-12-30"))
    assert ok and "ВРЕМЕННО допущено до 2027-01-06" in t, t
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(stend), ISKL, now=_utc("2027-01-07"))
    assert not ok and "PARTNER_API" in t and "срок временного исключения вышел" in t, t
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(stend + "PARTNER_NOVOE=\n"), ISKL, now=_utc("2026-12-30"))
    assert not ok and "PARTNER_NOVOE" in t, "чужое новое имя временная строка не прячет"


def test_vremennoe_taucloud_cherez_sverku_stenda(mir):
    """полный путь Proverki.sverka_env: исключение читается из УСТАНОВЛЕННОГО файла, дата — из now() проверки"""
    p = mir["env_dir"] / "state" / "g1" / "prod-env.json"
    d = json.loads(p.read_text())
    d["at"] = int(_utc("2026-12-25"))
    p.write_text(json.dumps(d))
    sh = Sh(env_test=ENV_TEST_TAU)
    ok, t = P(mir, sh, now=lambda: _utc("2026-12-26")).sverka_env()
    assert ok and "ВРЕМЕННО допущено до 2027-01-06" in t, t
    ok, t = P(mir, sh, now=lambda: _utc("2027-01-07")).sverka_env()
    assert not ok and "TAUCLOUD_REAL_IP" in t and "срок временного исключения вышел" in t, t


# ── Я7 (директор 24.12): файлы стенда в /opt — той же версии, что выпуск под проверкой ──

def _dve_kopii(tmp_path, fajly):
    ust, rel = tmp_path / "opt", tmp_path / "vypusk"
    for f in fajly:
        for d in (ust, rel):
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text("версия " + f)
    return ust, rel


def test_ustanovka_sovpala(tmp_path):
    ust, rel = _dve_kopii(tmp_path, G.FAJLY_USTANOVKI)
    ok, t = G.sverit_ustanovku(ust, rel)
    assert ok and f"({len(G.FAJLY_USTANOVKI)} по sha256)" in t, t


@pytest.mark.parametrize("f", ["infra/test-env/g1_proverki.py", "infra/test-env/g1-isklyucheniya.json", "infra/test-env/zelenyj.py",
                               "playwright.stend.config.ts", "tools/apply-db-init.sh"])
def test_ustanovka_staryj_fajl_krasnyj(tmp_path, f):
    ust, rel = _dve_kopii(tmp_path, G.FAJLY_USTANOVKI)
    (ust / f).write_text("старая версия")                         # 24.12: в /opt были файлы r6, выпуск — с другими
    ok, t = G.sverit_ustanovku(ust, rel)
    assert not ok and "файлы Г1 в /opt не от этой версии (1 из" in t and f in t, t


def test_ustanovka_net_v_opt_krasnyj_net_v_vypuske_propusk(tmp_path):
    ust, rel = _dve_kopii(tmp_path, G.FAJLY_USTANOVKI)
    (ust / "infra/test-env/stend.sh").unlink()
    ok, t = G.sverit_ustanovku(ust, rel)
    assert not ok and "infra/test-env/stend.sh" in t
    ust, rel = _dve_kopii(tmp_path / "2", G.FAJLY_USTANOVKI)
    (rel / "infra/test-env/try_zelenyj.py").unlink()             # старый выпуск без файла — сравнить не с чем, не красный
    ok, t = G.sverit_ustanovku(ust, rel)
    assert ok and f"({len(G.FAJLY_USTANOVKI) - 1} по sha256)" in t, t
    ok, t = G.sverit_ustanovku(tmp_path / "pusto", tmp_path / "pusto2")
    assert not ok and t.startswith("не проверено"), "нечего сверять — не зелёный"


def test_ustanovka_spisok_vse_fajly_stenda():
    """Новый исполняемый файл в infra/test-env не уходит мимо сверки: всё, кроме юнитов systemd и .md, — в FAJLY_USTANOVKI."""
    koren = TE.parents[1]
    est = {f"infra/test-env/{p.name}" for p in TE.iterdir() if p.is_file() and p.suffix not in (".service", ".timer", ".conf", ".md")}
    assert est <= set(G.FAJLY_USTANOVKI), sorted(est - set(G.FAJLY_USTANOVKI))
    assert all((koren / f).is_file() for f in G.FAJLY_USTANOVKI)


def test_ustanovka_v_vorotah_obyazatelna(mir):
    assert "g1_ustanovka" in Z.OBYAZATELNYE, "ворота не примут запись без сверки установки — старый g1_proverki в /opt её не даст"
    (mir["ust"] / "tools" / "apply-db-init.sh").write_text("# старый")
    r = P(mir, Sh()).vse()
    assert r["g1_ustanovka"][0] is False and "tools/apply-db-init.sh" in r["g1_ustanovka"][1]


def test_ustanovka_odin_razmer_raznoe_soderzhimoe_krasnyj(tmp_path, capsys):
    """Приёмка r4 (мутация «размер вместо sha256» выжила): старый и новый файл ОДНОГО размера, содержимое разное — красный, и в функции, и в CLI."""
    ust, rel = _dve_kopii(tmp_path, G.FAJLY_USTANOVKI)
    f = "infra/test-env/stend.sh"
    (rel / f).write_bytes(b"#!/bin/sh\n" + b"x" * 100 + b"A\n")
    (ust / f).write_bytes(b"#!/bin/sh\n" + b"x" * 100 + b"B\n")          # одна буква: размер тот же
    assert (rel / f).stat().st_size == (ust / f).stat().st_size
    ok, t = G.sverit_ustanovku(ust, rel)
    assert not ok and f in t and f"(1 из {len(G.FAJLY_USTANOVKI)})" in t, t
    assert G.main(["ustanovka", str(rel), str(ust)]) == 1 and f in capsys.readouterr().out


def test_ustanovka_cli(tmp_path, capsys):
    ust, rel = _dve_kopii(tmp_path, G.FAJLY_USTANOVKI)
    assert G.main(["ustanovka", str(rel), str(ust)]) == 0 and capsys.readouterr().out.startswith("OK ")
    (ust / "infra/test-env/compose.yml").write_text("x")
    assert G.main(["ustanovka", str(rel), str(ust)]) == 1 and "compose.yml" in capsys.readouterr().out


# ── отчёт браузера: текст ошибки сохраняется (24.12: в итоге были лишь имена тестов), ключ ссылки — *** ──

def test_brauzer_otchet_v_fajl_bez_klyucha(mir):
    out = f"  1) [pk] › e2e/stend/stranicy.stend.ts:10:7 › /privacy\n    Error: запросы на чужие хосты\n    + \"mc.yandex.ru\" rt_k={TOK}\n  1 failed\n"
    ok, _ = P(mir, Sh(pw_out=out, pw_rc=1)).brauzer()
    f = mir["env_dir"] / "state" / "g1" / G.BRAUZER_OTCHET
    assert not ok and "mc.yandex.ru" in f.read_text() and TOK not in f.read_text() and "rt_k=***" in f.read_text()


@pytest.mark.parametrize("fajl", [f for f in G.FAJLY_BRAUZERA if f != "playwright.stend.config.ts"])
def test_brauzer_net_fajla_vypuska_ne_zapuskaet(mir, fajl):
    """Г1 красный 24.12: выпуск распакован без lib/metrika.ts → Playwright «не дал итога». Теперь — «в выпуске нет …» до запуска, имя файла в итоге."""
    p = mir["rel"] / fajl
    (p.unlink() if p.is_file() else p.rmdir())
    sh = Sh()
    ok, t = P(mir, sh).brauzer()
    assert not ok and t.startswith("не проверено: в выпуске нет") and fajl in t and sh.calls == [] and not (mir["rel"] / "node_modules").exists()


def test_brauzer_net_neskolkih_fajlov_vse_v_itoge(mir):
    (mir["rel"] / "lib" / "metrika.ts").unlink()
    (mir["rel"] / "e2e" / "cookies-seen.json").unlink()
    ok, t = P(mir, Sh()).brauzer()
    assert not ok and "lib/metrika.ts" in t and "e2e/cookies-seen.json" in t


def test_brauzer_bez_itoga_v_itoge_pervaya_oshibka(mir):
    out = f"\x1b[31mError: Cannot find module '../../lib/metrika'\x1b[0m\nRequire stack:\n- /x/e2e/stend/stranicy.stend.ts rt_k={TOK}\n    at Module._resolveFilename\n"
    ok, t = P(mir, Sh(pw_out=out, pw_rc=1)).brauzer()
    assert not ok and t.startswith("Playwright не дал итога (код 1): Error: Cannot find module '../../lib/metrika'") and TOK not in t and "\x1b" not in t


def test_brauzer_bez_itoga_bez_oshibki_poslednyaya_stroka(mir):
    ok, t = P(mir, Sh(pw_out="zapusk\nnichego ne ponyatno\n", pw_rc=1)).brauzer()
    assert not ok and t == "Playwright не дал итога (код 1): nichego ne ponyatno"


def test_brauzer_bez_itoga_pustoj_vyvod(mir):
    assert P(mir, Sh(pw_out="", pw_rc=0)).brauzer() == (False, "Playwright не дал итога (код 0, вывод пуст)")


def test_brauzer_oshibka_v_itoge_ne_dlinnee_300(mir):
    ok, t = P(mir, Sh(pw_out="Error: " + "x" * 500 + "\n", pw_rc=1)).brauzer()
    assert not ok and len(t) <= 300 and t.startswith("Playwright не дал итога (код 1): Error: xxx")


def test_brauzer_berjot_metriku_iz_vypuska():
    """stranicy.stend.ts берёт noMetrikaPath из lib/metrika.ts — он едет в распаковку выпуска и сам ничего не импортирует."""
    koren = TE.parents[1]
    assert "lib/metrika.ts" in G.FAJLY_BRAUZERA
    m = (koren / "lib" / "metrika.ts").read_text()
    assert not [s for s in m.splitlines() if s.startswith("import ")], "metrika.ts копируется один — импортов быть не должно"
    sp = (koren / "e2e" / "stend" / "stranicy.stend.ts").read_text()
    assert 'from "../../lib/metrika"' in sp and "dopustimyj(kuda, h)" in sp and "METRIKA_HOST = /^mc\\.yandex\\.(ru|com)$/" in sp



# ── кабинет на стенде (Z144/Z148): имена входа «Админ» по телефону и бота кабинета — постоянные «только на стенде», не «на одну ночь» (29.12: красный Г1 из-за 5 имён) ──

KABINET = ["ADMIN_PHONES", "ADMIN_CODES", "LK_TG_BOT", "LK_TG_TOKEN", "LK_TG_WEBHOOK_SECRET", "LK_API_PROVERKA", "LAB_OPEN_FOR_ADMIN", "STEND_SOSTOYANIE"]


def test_imena_kabineta_stenda_postoyannoe_isklyuchenie_bez_sroka():
    test = ENV_TEST + "".join(f"{x}=\n" for x in KABINET)
    for den in ("2026-12-29", "2027-06-01", "2030-01-01"):          # не временное: срока нет, красным не становится
        ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(test), ISKL, now=_utc(den))
        assert ok, (den, t)
    assert "ВРЕМЕННО" not in t, "это постоянное исключение, а не временный допуск"
    assert all(x in ISKL["tolko_test"] and x in ISKL["prichiny"] for x in KABINET)
    assert not any(x in json.dumps(ISKL.get("vremennye", [])) for x in KABINET)


def test_imena_kabineta_ne_otkryvayut_dver_drugim_imenam_stenda():
    test = ENV_TEST + "".join(f"{x}=\n" for x in KABINET) + "ADMIN_DRUGOE=\nLK_TG_DRUGOE=\n"
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(test), ISKL, now=_utc("2026-12-29"))
    assert not ok and "только на стенде: ADMIN_DRUGOE, LK_TG_DRUGOE" in t, t
    assert not any(x in t for x in KABINET)


def test_imena_kabineta_na_prode_tozhe_est_bez_krasnogo():
    both = "".join(f"{x}=\n" for x in KABINET)               # когда кабинет выложат на прод — «только на стенде» не срабатывает
    ok, t = G.sverit_env(G.imena(ENV_PROD + both), G.imena(ENV_TEST + both), ISKL, now=_utc("2026-12-29"))
    assert ok, t


def test_lab_open_for_admin_dojdet_do_prilozheniya_stenda_i_est_list_sudo():
    """Z177-n59ф: из stend.env в контейнер попадает только перечисленное в compose — без строки `LAB_OPEN_FOR_ADMIN=${LAB_OPEN_FOR_ADMIN:-}` флаг до приложения не дойдёт.
    Рядом — лист для директора (строка в stend.env + obnovit app; откат пустым значением, без rm); значения секретов в листе нет."""
    c = (TE / "compose.yml").read_text(encoding="utf-8")
    assert "      - LAB_OPEN_FOR_ADMIN=${LAB_OPEN_FOR_ADMIN:-}\n" in c
    assert c.count("LAB_OPEN_FOR_ADMIN=") == 1
    assert "LAB_OPEN_FOR_ADMIN" not in (TE.parents[1] / "docker-compose.yml").read_text(encoding="utf-8"), "на проде имя не задаётся"
    md = (TE / "stend-lab-open-sudo.md").read_text(encoding="utf-8")
    for nuzhno in ("LAB_OPEN_FOR_ADMIN=1", "stend.sh obnovit app", "stend.env", "## Проверить", "## Включить", "## Откатить", "LAB_OPEN_FOR_ADMIN=/"):
        assert nuzhno in md, nuzhno
    assert " rm " not in md and "rm -" not in md


def test_stend_sostoyanie_dojdet_do_prilozheniya_stenda_i_est_list_proba_vypolnit_otkat():
    """Z177-q56: сторож стенда (q25) видит «пусто» только при `STEND_SOSTOYANIE=1` в окружении app; без строки `STEND_SOSTOYANIE=${STEND_SOSTOYANIE:-}` в compose стенда имя из stend.env
    до приложения не дойдёт, а на проде имя не задаётся. Рядом — лист для директора с режимами proba (по умолчанию, ничего не меняет) / vypolnit / otkat, без rm и без прода."""
    c = (TE / "compose.yml").read_text(encoding="utf-8")
    assert "      - STEND_SOSTOYANIE=${STEND_SOSTOYANIE:-}\n" in c
    assert c.count("STEND_SOSTOYANIE=") == 1
    assert "STEND_SOSTOYANIE" not in (TE.parents[1] / "docker-compose.yml").read_text(encoding="utf-8"), "на проде имя не задаётся"
    sh = TE / "stend-sostoyanie-sudo.sh"
    t = sh.read_text(encoding="utf-8")
    assert os.access(sh, os.X_OK), "бит исполнения как у соседних листов"
    for nuzhno in ('MODE="${1:-proba}"', "proba|vypolnit|otkat", "obnovit app", "STEND_SOSTOYANIE=1", "sudo bash infra/test-env/stend-sostoyanie-sudo.sh"):
        assert nuzhno in t, nuzhno


def test_vremennoe_11_imen_compose_30_12_zeleno_do_sroka_krasno_posle():
    """30.12 (Z177-n87): лист Г1 поставил новый compose стенда; 11 имён уже в compose прода и стенда, в запущенном app прода их нет до выкладки.
    Строка точная (только эти имена), в ОБОИХ compose, окно ≤ недели; до срока зелёно, после — красно; чужое новое имя не прячет."""
    import datetime

    e = next(x for x in ISKL["vremennye"] if "USAGE_TZ" in x["imena"])
    NUZHNY = {"ADMIN_OWNER_PHONES", "LK_CONTACT_EMAIL", "PARTNER_TOUR_DAYS", "PUBLIC_SITE_URL", "RUAPI_HOSTS", "TRIAL_WAIT_CAP_MIN",
              "TRIAL_WORKER_INSTANCE_SEC", "USAGE_BUYER_TRACK", "USAGE_DAILY_DAYS", "USAGE_EVENTS_DAYS", "USAGE_TZ"}
    assert set(e["imena"]) == NUZHNY and len(e["imena"]) == len(NUZHNY) and e["spisok"] == "tolko_test"
    assert (datetime.date.fromisoformat(e["do"]) - datetime.date.fromisoformat(e["s"])).days <= G.VREMENNOE_MAKS_DNEJ
    for compose in (TE.parents[1] / "docker-compose.yml", TE / "compose.yml"):
        c = compose.read_text(encoding="utf-8")
        for x in e["imena"]:
            assert re.search(rf"^\s*- {x}=", c, re.M), f"{compose.name}: {x} нет"
    stend = ENV_TEST + "".join(f"{x}=\n" for x in e["imena"])
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(stend), ISKL, now=_utc(e["s"]))
    assert ok and "ВРЕМЕННО допущено до 2027-01-06" in t, t
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(stend), ISKL, now=_utc("2027-01-07"))
    assert not ok and "срок временного исключения вышел" in t, t
    ok, t = G.sverit_env(G.imena(ENV_PROD), G.imena(stend + "USAGE_NOVOE=\n"), ISKL, now=_utc(e["s"]))
    assert not ok and "USAGE_NOVOE" in t
