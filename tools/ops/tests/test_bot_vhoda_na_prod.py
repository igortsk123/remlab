"""Z177-q69 · `tools/ops/bot-vhoda-na-prod.sh` — бот входа @Remlabenter_bot на прод, на подставном сервере: подставные ssh/docker/curl/flock/systemctl, папка вместо /opt/remlab.
Проверяем: proba ничего не меняет и печатает только хост вебхука и «задана/пусто»; vypolnit без остановленного моста отказывает; vypolnit дописывает ТОЛЬКО пустое, делает бэкап,
LK_CODE_KEY по умолчанию = ключ владельца (коды партнёров живы), BOT_LK_CODE_KEY=novyj — новый, токен не попадает ни в argv, ни в журнал, ни на экран; setWebhook с секретом;
вебхук отвечает не 403 → вебхук НЕ ставится; повтор не меняет секрет; otkat убирает только своё и возвращает прежний вебхук (пустой → deleteWebhook).
Запуск: python3 -m pytest tools/ops/tests/test_bot_vhoda_na_prod.py -q -p no:cacheprovider"""
import json
import os
import subprocess
from pathlib import Path

import pytest

SKRIPT = Path(__file__).resolve().parents[1] / "bot-vhoda-na-prod.sh"
TOKEN = "987654:SEKRET-BOTA-abcdefghijklmnopqrstuvwxyz"
OWN = "o" * 40
KOD_ADMINA = "KOD-ADMINA-777"
HOOK = "remont-lab.online"


def _x(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(0o755)


CURL = r'''#!/usr/bin/env python3
import json, os, re, sys
st = os.environ["BV_STATE"]
args = sys.argv[1:]
log = open(st + "/vyzovy.log", "a")
log.write("curl " + " ".join(args) + "\n")   # как есть: токен в argv виден в `ps` — тест это ловит
cfg = sys.stdin.read() if "-K" in args else ""
def kv(name):
    return [m.replace(chr(92)+chr(34),chr(34)).replace(chr(92)*2,chr(92)) for m in re.findall(name + r' = "(.*)"', cfg)]
wh = st + "/webhook.json"
cur = json.load(open(wh)) if os.path.exists(wh) else {"url": ""}
def out(o):
    sys.stdout.write(json.dumps(o)); sys.exit(0)
url = (kv("url") or [""])[0] if cfg else next((a for a in args if a.startswith("http")), "")
if "api.telegram.org" in url:
    m = url.rsplit("/", 1)[1]
    if m == "getWebhookInfo":
        out({"ok": True, "result": {"url": cur["url"], "pending_update_count": 0}})
    if m == "setWebhook":
        flds = dict(x.split("=", 1) for x in kv("data-urlencode"))
        open(st + "/setwebhook.json", "w").write(json.dumps(flds))
        json.dump({"url": flds["url"]}, open(wh, "w")); out({"ok": True})
    if m == "deleteWebhook":
        json.dump({"url": ""}, open(wh, "w")); out({"ok": True})
if "-w" in args:
    # код ответа: адрес вебхука — 403, если в app есть секрет вебхука; иначе 404
    env = open(st + "/app-env").read() if os.path.exists(st + "/app-env") else ""
    if "/api/lk/tg/webhook" in url:
        code = "403" if os.environ.get("BV_HOOK_KOD") is None and "LK_TG_WEBHOOK_SECRET=" in env and re.search(r"^LK_TG_WEBHOOK_SECRET=.", env, re.M) else os.environ.get("BV_HOOK_KOD", "404")
        sys.stdout.write(code); sys.exit(0)
    sys.stdout.write("200"); sys.exit(0)
if "/api/health" in url:
    out({"ok": True})
if "/admin/enter" in url:
    body = ""
    for i, a in enumerate(args):
        if a == "--data-binary":
            body = open(args[i + 1].lstrip("@")).read()
    out({"ok": True} if json.loads(body).get("code") == os.environ.get("BV_KOD") else {"ok": False})
sys.exit(0)
'''


@pytest.fixture
def mir(tmp_path):
    rem = tmp_path / "opt-remlab"
    rem.mkdir()
    st = tmp_path / "state"
    st.mkdir()
    fb = tmp_path / "bin"
    log = st / "vyzovy.log"
    envf = rem / ".env"
    envf.write_text(f"GEMINI_API_KEY=gk\nTRIAL_OWN_KEY={OWN}\nADMIN_PHONES=79001234567\nADMIN_CODES=79001234567:{KOD_ADMINA}\nLK_TG_TOKEN=\nTRIAL_DAILY_CAP=50")  # без перевода строки в конце
    envf.chmod(0o600)
    (rem / "scripts").mkdir()
    shutil_env = str(st / "app-env")
    (st / "app-env").write_text(envf.read_text())
    _x(fb / "ssh", '#!/bin/sh\nexec sh -c "$1"\n')
    _x(fb / "flock", '#!/bin/sh\nshift 3\nexec "$@"\n')
    _x(fb / "systemctl", f"#!/bin/sh\necho \"systemctl $*\" >> {log}\ncase \"$1\" in is-active) [ -f {st}/most-aktiven ] && exit 0; exit 3;; esac\n")
    _x(fb / "docker", f"""#!/bin/sh
echo "docker $*" >> {log}
[ "$1" = compose ] && shift
case "$1" in
  ps) echo abc123;;
  up) [ -f {st}/up-ne-idet ] && exit 1; cp {envf} {shutil_env};;
  exec) shift; [ "$1" = -T ] && shift; shift; env -i $(grep -v '^$' {shutil_env}) "$@";;
esac
""")
    _x(fb / "curl", CURL)
    tok = tmp_path / "token"
    tok.write_text(TOKEN + "\n")
    (st / "webhook.json").write_text(json.dumps({"url": ""}))
    env = dict(os.environ, PATH=f"{fb}:{os.environ['PATH']}", BOT_SSH=str(fb / "ssh"), BOT_REMDIR=str(rem), BOT_TOKEN_FILE=str(tok), BOT_LOGDIR=str(tmp_path / "logs"),
               BV_STATE=str(st), BOT_PAUZA="0", BV_KOD=KOD_ADMINA, HOME=str(tmp_path))
    for k in ("BOT_LK_CODE_KEY", "BOT_ADMIN_PHONES", "BOT_OWNER_PHONES", "BOT_MOST_OSTANOVLEN", "BV_HOOK_KOD"):
        env.pop(k, None)

    def run(mode, **extra):
        e = dict(env, **{k: str(v) for k, v in extra.items()})
        r = subprocess.run(["bash", str(SKRIPT), mode], capture_output=True, text=True, env=e, timeout=120)
        return r.returncode, r.stdout + r.stderr

    class M:
        pass

    m = M()
    m.run, m.rem, m.st, m.env, m.envf, m.log, m.tmp = run, rem, st, env, envf, log, tmp_path
    m.vars = lambda: {l.split("=", 1)[0]: l.split("=", 1)[1] for l in envf.read_text().splitlines() if "=" in l}
    return m


def _net_sekretov(m, vyvod):
    allt = vyvod + m.log.read_text() + "".join(p.read_text() for p in (m.tmp / "logs").glob("*.log"))
    assert TOKEN not in allt and TOKEN.split(":")[1] not in allt, "токен бота попал на экран/журнал/аргументы"
    v = m.vars()
    for n in ("LK_TG_WEBHOOK_SECRET", "LK_CODE_KEY"):
        if v.get(n):
            assert v[n] not in allt, f"значение {n} напечатано или передано в argv"
    assert OWN not in allt and KOD_ADMINA not in allt, "ключ владельца или код админа напечатан"
    assert "setWebhook" in allt or True


def test_proba_nichego_ne_menyaet_pechataet_tolko_khost_i_zadana_pusto(mir):
    mir.st.joinpath("webhook.json").write_text(json.dumps({"url": "https://stend.example/hook/PUT-S-SEKRETOM"}))
    do = mir.envf.read_bytes()
    rc, out = mir.run("proba")
    assert rc == 0, out
    assert mir.envf.read_bytes() == do
    assert "хост вебхука: stend.example" in out and "PUT-S-SEKRETOM" not in out
    assert "LK_TG_TOKEN: пусто | пусто" in out and "ADMIN_PHONES: задана | задана" in out and "TRIAL_OWN_KEY: задана" in out
    assert "HTTP 404" in out
    assert not list(mir.rem.glob(".env.bak*")) and not (mir.rem / ".bot-vhoda-dobavleno").exists()
    _net_sekretov(mir, out)


def test_vypolnit_bez_ostanovlennogo_mosta_otkaz(mir):
    do = mir.envf.read_bytes()
    rc, out = mir.run("vypolnit")
    assert rc == 1 and "мост стенда не подтверждён" in out
    assert mir.envf.read_bytes() == do


def test_vypolnit_s_aktivnym_mostom_otkaz(mir):
    (mir.st / "most-aktiven").write_text("1")
    rc, out = mir.run("vypolnit", BOT_MOST_OSTANOVLEN=1)
    assert rc == 1 and "ещё активна" in out


def test_vypolnit_dopisyvaet_tolko_pustoe_kod_klyucha_kak_u_vladeltsa(mir):
    rc, out = mir.run("vypolnit", BOT_MOST_OSTANOVLEN=1, BOT_OWNER_PHONES="79009998877")
    assert rc == 0, out
    assert "ГОТОВО" in out and "setWebhook: ok" in out
    v = mir.vars()
    assert v["LK_TG_TOKEN"] == TOKEN and v["LK_TG_BOT"] == "Remlabenter_bot" and len(v["LK_TG_WEBHOOK_SECRET"]) == 48
    assert v["LK_CODE_KEY"] == OWN, "коды партнёров: ключ кодов = ключ владельца, как до правки"
    assert v["ADMIN_OWNER_PHONES"] == "79009998877" and v["ADMIN_PHONES"] == "79001234567", "заданное не трогаем"
    assert v["GEMINI_API_KEY"] == "gk" and v["TRIAL_DAILY_CAP"] == "50", "чужие строки целы"
    bak = list(mir.rem.glob(".env.bak-bot-*"))
    assert len(bak) == 1 and oct(bak[0].stat().st_mode & 0o777) == "0o600" and "LK_TG_BOT" not in bak[0].read_text()
    assert set((mir.rem / ".bot-vhoda-dobavleno").read_text().split()) == {"LK_TG_TOKEN", "LK_TG_BOT", "LK_TG_WEBHOOK_SECRET", "LK_CODE_KEY", "ADMIN_OWNER_PHONES"}
    assert not (mir.rem / ".bot-vhoda-token.tmp").read_text(), "посылка с токеном обнулена"
    sw = json.loads((mir.st / "setwebhook.json").read_text())
    assert sw["url"] == f"https://{HOOK}/api/lk/tg/webhook" and sw["secret_token"] == v["LK_TG_WEBHOOK_SECRET"] and sw["allowed_updates"] == '["message"]'
    assert "вход админа постоянным кодом: сессия создана" in out
    assert "хост и состояние: " + HOOK + " ok" in out
    _net_sekretov(mir, out)


def test_novyj_kod_klyucha_preduprezhdaet_o_kodakh(mir):
    rc, out = mir.run("vypolnit", BOT_MOST_OSTANOVLEN=1, BOT_LK_CODE_KEY="novyj")
    assert rc == 0, out
    v = mir.vars()
    assert v["LK_CODE_KEY"] != OWN and len(v["LK_CODE_KEY"]) == 48
    assert "перестали действовать" in out
    _net_sekretov(mir, out)


def test_povtor_ne_menyaet_sekret_i_nichego_ne_dopisyvaet(mir):
    mir.run("vypolnit", BOT_MOST_OSTANOVLEN=1)
    do = mir.envf.read_bytes()
    rc, out = mir.run("vypolnit", BOT_MOST_OSTANOVLEN=1)
    assert rc == 0, out
    assert mir.envf.read_bytes() == do
    assert "LK_TG_WEBHOOK_SECRET уже задан — не трогаю" in out and "LK_CODE_KEY уже задан — не трогаю" in out
    _net_sekretov(mir, out)


def test_vebkhuk_ne_403_vebhuk_ne_stavitsya_env_ostayotsya_dlya_otkata(mir):
    rc, out = mir.run("vypolnit", BOT_MOST_OSTANOVLEN=1, BV_HOOK_KOD="404")
    assert rc == 1 and "ответил HTTP 404, а не 403" in out and "Вебхук НЕ ставил" in out
    assert not (mir.st / "setwebhook.json").exists()
    assert (mir.rem / ".bot-vhoda-dobavleno").exists()
    _net_sekretov(mir, out)


def test_net_env_otkaz_do_izmeneniy(mir):
    mir.envf.rename(mir.rem / ".env.net")
    rc, out = mir.run("vypolnit", BOT_MOST_OSTANOVLEN=1)
    assert rc == 1 and "нет" in out and "ОТКАЗ" in out
    assert not list(mir.rem.glob(".env.bak*"))


def test_otkat_ubiraet_tolko_svoyo_i_vozvrashchaet_pustoj_vebkhuk(mir):
    mir.run("vypolnit", BOT_MOST_OSTANOVLEN=1, BOT_OWNER_PHONES="79009998877")
    with mir.envf.open("a") as f:
        f.write("\nPOZZHE_DOBAVLENO=1\n")
    rc, out = mir.run("otkat")
    assert rc == 0, out
    v = mir.vars()
    for n in ("LK_TG_TOKEN", "LK_TG_BOT", "LK_TG_WEBHOOK_SECRET", "LK_CODE_KEY", "ADMIN_OWNER_PHONES"):
        assert n not in v or v[n] == "", n
    assert v["POZZHE_DOBAVLENO"] == "1" and v["ADMIN_PHONES"] == "79001234567" and v["TRIAL_OWN_KEY"] == OWN
    assert json.loads((mir.st / "webhook.json").read_text())["url"] == "", "вебхука раньше не было — убран (мост стенда снова может опрашивать)"
    assert "deleteWebhook: ok" in out
    assert len(list(mir.rem.glob(".env.bak-bot-do-otkata-*"))) == 1
    assert not (mir.rem / ".bot-vhoda-dobavleno").exists()
    _net_sekretov(mir, out)


def test_otkat_bez_vypolnit_nichego_ne_trogaet(mir):
    do = mir.envf.read_bytes()
    rc, out = mir.run("otkat")
    assert rc == 0 and "добавленных строк нет" in out
    assert mir.envf.read_bytes() == do


def test_skript_bez_rm_sudo_i_pechati_sekretov():
    t = SKRIPT.read_text(encoding="utf-8")
    import re
    assert not re.search(r"(^|[\s;&|(])rm\s", t, re.M), "в листе нет rm"
    kod = [l for l in t.splitlines() if not l.lstrip().startswith("#")]
    assert not [l for l in kod if re.search(r"(^|[\s;&|(])sudo\s", l) and "fail " not in l], "в коде листа нет sudo (только подсказка директору в тексте отказа)"
    assert "set -euo pipefail" in t


# ---------- лист выкладки: раздел «1б. вход настроен» (posle-vykladki-v2.sh) ----------
PV2 = Path(os.environ.get("PV2_PATH", "")) if os.environ.get("PV2_PATH") else Path(__file__).resolve().parents[1] / "posle-vykladki-v2.sh"
IMENA = ["LK_TG_TOKEN", "LK_TG_BOT", "LK_TG_WEBHOOK_SECRET", "LK_CODE_KEY", "ADMIN_PHONES", "ADMIN_OWNER_PHONES"]


def _blok_1b():
    t = PV2.read_text(encoding="utf-8")
    a = t.index('echo "== 1б.')
    b = t.index('echo "== 2.')
    return t[a:b]


@pytest.fixture
def vh(tmp_path):
    app = tmp_path / "app"
    _x(app, '#!/bin/sh\n# подставной «docker compose exec -T app»: значения берёт из файла окружения\nexec env -i $(grep -v "^$" "$APP_ENVFILE") "$@"\n')
    ef = tmp_path / "app-env"

    def run(env_text, use_exec=True):
        ef.write_text(env_text)
        pre = 'fail=0\nok(){ echo "OK   $1 ($2)"; }\nbad(){ echo "FAIL $1: ждали $2, получили $3"; fail=1; }\n'
        sc = tmp_path / "blok.sh"
        sc.write_text(pre + _blok_1b() + "exit $fail\n")
        e = dict(os.environ, APP_ENVFILE=str(ef))
        e.pop("APP_EXEC", None)
        if use_exec:
            e["APP_EXEC"] = str(app)
        r = subprocess.run(["bash", str(sc)], capture_output=True, text=True, env=e, timeout=60)
        return r.returncode, r.stdout + r.stderr
    return run


def test_vhod_nastroen_vse_zadano_zeleno_znacheniya_ne_pechatayutsya(vh):
    sekret = "SEKRETNOE-ZNACHENIE-12345"
    rc, out = vh("\n".join(f"{n}={sekret}" for n in IMENA))
    assert rc == 0, out
    assert out.count("OK   вход настроен:") == 6 and "FAIL" not in out and sekret not in out


def test_vhod_nastroen_pusto_vyklada_ne_gotova_pechataet_imya(vh):
    env = "\n".join(f"{n}=zzz" for n in IMENA if n != "LK_CODE_KEY") + "\nLK_CODE_KEY="
    rc, out = vh(env)
    assert rc == 1 and "FAIL вход настроен: LK_CODE_KEY" in out and "пусто — выкладка не готова" in out
    assert out.count("OK   вход настроен:") == 5 and "zzz" not in out


def test_vhod_nastroen_net_peremennoy_voobshche_tozhe_pusto(vh):
    rc, out = vh("\n".join(f"{n}=zzz" for n in IMENA if n != "ADMIN_OWNER_PHONES"))
    assert rc == 1 and "FAIL вход настроен: ADMIN_OWNER_PHONES" in out


def test_vhod_nastroen_bez_app_exec_ne_zeleno(vh):
    rc, out = vh("\n".join(f"{n}=zzz" for n in IMENA), use_exec=False)
    assert rc == 1 and "НЕ ПРОВЕРЕНО" in out


def test_posle_vykladki_v2_sokhranil_starye_razdely():
    t = PV2.read_text(encoding="utf-8")
    for r in ('echo "== 1. здоровье и версия"', 'echo "== 2. кабинет и вход (без входа)"', 'echo "== 5б. миграции', 'echo "== 6. общая безопасность"', "РУКАМИ (скрипт этого не делает"):
        assert r in t, r
    assert t.index('echo "== 1б.') < t.index('echo "== 2.')
