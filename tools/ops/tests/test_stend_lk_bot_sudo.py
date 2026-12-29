"""Z148 · `infra/test-env/stend-lk-bot-sudo.sh` — бот кабинета на закрытом стенде (LK_TG_* в stend.env, токен только у моста) на подставном дереве:
корень `LKBOT_KOREN` вместо `/`, подставные systemctl/journalctl/git/stend.sh. Проверяем: proba ничего не меняет; vypolnit без кода ящика в выпуске отказывает;
vypolnit дописывает только недостающее, делает бэкап, токен бота в контейнер не кладёт; повтор не меняет секрет; otkat убирает только своё; секреты не печатаются.
Запуск: python3 -m pytest tools/ops/tests/test_stend_lk_bot_sudo.py -q -p no:cacheprovider"""
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

KOREN = Path(__file__).resolve().parents[3]
SKRIPT = KOREN / "infra" / "test-env" / "stend-lk-bot-sudo.sh"
TOKEN = "987654:СЕКРЕТ-БОТА-abcdefghijklmnopqrstuvwxyz"
NEW = "a" * 40


def _x(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(0o755)


@pytest.fixture
def mir(tmp_path):
    k = tmp_path / "k"
    fb = tmp_path / "bin"
    log = tmp_path / "vyzovy.log"
    st = tmp_path / "sd"
    st.mkdir()
    stend = k / "mnt/test-sreda/stend"
    (stend / "state").mkdir(parents=True)
    (stend / "state/applied.json").write_text(f'{{"sha": "{NEW}"}}')
    envf = stend / "stend.env"
    envf.write_text("AI_PROVIDER=gateway\nADMIN_PHONES=79001234567\nADMIN_CODES=KOD-ADMINA-1\nTRIAL_DAILY_CAP=50")   # без перевода строки в конце
    envf.chmod(0o600)
    opt = k / "opt/remlab-test/infra/test-env"
    # app видит только то, с чем его создали: obnovit копирует stend.env; exec app запускает команду с этим окружением
    _x(opt / "stend.sh", f"""#!/bin/sh
echo "stend.sh $*" >> {log}
case "$1" in
  zdorove) exit 0;;
  obnovit) [ -f {st}/obnovit-ne-idet ] && exit 1; cp {envf} {st}/app-env;;
  exec) shift 2; env -i $(grep -v '^$' {st}/app-env) "$@";;
esac
""")
    _x(fb / "systemctl", f"""#!/bin/sh
echo "systemctl $*" >> {log}
case "$1" in
  is-active) s=$(cat {st}/"$2" 2>/dev/null || echo inactive); [ "$2" = "--quiet" ] && s=$(cat {st}/"$3" 2>/dev/null || echo inactive); echo "$s"; [ "$s" = active ];;
  start) echo active > {st}/"$2";;
  stop) echo inactive > {st}/"$2";;
  restart) echo active > {st}/"$2";;
esac
""")
    _x(fb / "journalctl", f"#!/bin/sh\n[ -f {st}/net-bota ] || echo '[lk-most] бот: @Remlabenter_bot; живу 240 мин'\nexit 0\n")
    _x(fb / "git", """#!/bin/sh
[ "$1" = -C ] && shift 2
case "$1" in
  show)
    [ "$2" = "$LKBOT_SHA:lib/lk/tg-bot.ts" ] || exit 128
    case "$LKBOT_S_YASHCHIKOM" in
      1) echo 'export const lkTgOutbox = () => process.env.LK_TG_OUTBOX;';;
      0) echo 'export const lkTgToken = () => process.env.LK_TG_TOKEN;';;
      *) exit 128;;
    esac;;
esac
exit 0
""")
    (k / "etc/systemd/system").mkdir(parents=True)
    tok = k / "home/pakar/.config/remlab-kabinet-bot/token"
    tok.parent.mkdir(parents=True)
    tok.write_text(TOKEN + "\n")
    (k / "home/pakar/igor/remlab").mkdir(parents=True)
    return {"k": k, "fb": fb, "log": log, "st": st, "envf": envf, "tok": tok, "opt": opt,
            "zhurnal": k / "home/pakar/remlab-logs/T-20261225-proverka/z148/stend-lk-bot-sudo.log"}


def run(m, *args, yashchik="1", sha=NEW):
    env = {**os.environ, "LKBOT_TEST": "1", "LKBOT_KOREN": str(m["k"]), "PATH": f"{m['fb']}:{os.environ['PATH']}", "LKBOT_S_YASHCHIKOM": yashchik, "LKBOT_SHA": sha, "LKBOT_ZHDAT_S": "0", "LKBOT_PAUZA_S": "0"}
    return subprocess.run(["bash", str(SKRIPT), *args], capture_output=True, text=True, env=env, timeout=120)


def snimok(m) -> dict:
    out = {}
    for p in sorted(m["k"].rglob("*")):
        if "remlab-logs" in str(p):
            continue
        r = str(p.relative_to(m["k"]))
        out[r] = os.readlink(p) if p.is_symlink() else (stat.S_IMODE(p.stat().st_mode), p.read_bytes() if p.is_file() else None)
    return out


def znach(m, imya):
    f = re.search(rf"^{imya}=(.*)$", m["envf"].read_text(), re.M)
    return f.group(1) if f else None


def bez_sekretov(m, r):
    tekst = r.stdout + r.stderr + (m["zhurnal"].read_text() if m["zhurnal"].exists() else "")
    sek = [TOKEN, "KOD-ADMINA-1"]
    if znach(m, "LK_TG_WEBHOOK_SECRET"):
        sek.append(znach(m, "LK_TG_WEBHOOK_SECRET"))
    for s in sek:
        assert s not in tekst, "секрет попал в вывод или журнал"


def systemctl_tolko_most(m):
    vyz = [s for s in m["log"].read_text().splitlines() if s.startswith("systemctl ")]
    for s in vyz:
        assert s == "systemctl daemon-reload" or s.endswith(" remlab-stend-lk-most"), s


def test_sintaksis_bash_n():
    assert subprocess.run(["bash", "-n", str(SKRIPT)], capture_output=True).returncode == 0


def test_bez_root_otkaz_pervoj_strokoj():
    if os.geteuid() == 0:
        pytest.skip("тест — не от root")
    env = {k: v for k, v in os.environ.items() if not k.startswith("LKBOT_")}
    r = subprocess.run(["bash", str(SKRIPT), "vypolnit"], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and r.stdout.splitlines()[0] == "ОТКАЗ: через sudo"


def test_neizvestnyj_rezhim_otkaz(mir):
    r = run(mir, "chto-to")
    assert r.returncode == 1 and "режим proba | vypolnit | avtostart | otkat" in r.stdout


def test_proba_nichego_ne_menyaet_i_govorit_pro_yashchik(mir):
    do = snimok(mir)
    r = run(mir, "proba", yashchik="0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert snimok(mir) == do
    assert "кода ящика" in r.stdout and "НЕТ" in r.stdout and "LK_TG_OUTBOX задан: 0" in r.stdout
    bez_sekretov(mir, r)


def test_vypolnit_bez_koda_yashchika_v_vypuske_otkaz_i_nichego_ne_menyaet(mir):
    do = snimok(mir)
    r = run(mir, "vypolnit", yashchik="0")
    assert r.returncode == 1 and "без кода ящика" in r.stdout
    assert snimok(mir) == do


def test_vypolnit_vypusk_bez_fajla_tg_bot_otkaz_i_nichego_ne_menyaet(mir):
    do = snimok(mir)
    r = run(mir, "vypolnit", yashchik="net-fajla")
    assert r.returncode == 1 and "без кода ящика" in r.stdout
    assert snimok(mir) == do


def test_vypolnit_proverka_po_soderzhimomu_hesh_vypuska_lyuboj(mir):
    novyj = "b" * 40
    (mir["k"] / "mnt/test-sreda/stend/state/applied.json").write_text(f'{{"sha": "{novyj}"}}')
    r = run(mir, "vypolnit", sha=novyj)
    assert r.returncode == 0, r.stdout + r.stderr
    assert znach(mir, "LK_TG_OUTBOX") == "/app/data/trial/lk-tg-outbox.jsonl"


def test_vypolnit_bez_tokena_otkaz_do_pravki_env(mir):
    mir["tok"].write_text("")
    do = mir["envf"].read_bytes()
    r = run(mir, "vypolnit")
    assert r.returncode == 1 and "нет токена бота" in r.stdout
    assert mir["envf"].read_bytes() == do


def test_vypolnit_dopisyvaet_tolko_nedostayushchee_i_ne_kladet_token_v_app(mir):
    do = mir["envf"].read_text()
    r = run(mir, "vypolnit")
    assert r.returncode == 0, r.stdout + r.stderr
    env = mir["envf"].read_text()
    assert env.startswith(do + "\n")                          # прежнее не тронуто; в конце не было перевода строки — склейки нет
    assert znach(mir, "LK_TG_OUTBOX") == "/app/data/trial/lk-tg-outbox.jsonl"
    assert znach(mir, "LK_TG_BOT") == "Remlabenter_bot"
    assert re.fullmatch(r"[0-9a-f]{48}", znach(mir, "LK_TG_WEBHOOK_SECRET") or "")
    assert znach(mir, "LK_TG_TOKEN") is None and TOKEN not in env
    bak = sorted((mir["k"] / "opt/remlab-test").glob("bak-lk-bot-*/stend.env"))
    assert len(bak) == 1 and bak[0].read_text() == do
    assert stat.S_IMODE(mir["envf"].stat().st_mode) == 0o600
    tokf = mir["k"] / "etc/remlab-lk-most/token"
    assert tokf.read_text().strip() == TOKEN and stat.S_IMODE(tokf.stat().st_mode) == 0o640
    assert (mir["opt"] / "lk-tg-most.py").is_file()
    unit = (mir["k"] / "etc/systemd/system/remlab-stend-lk-most.service").read_text()
    assert "lk-tg-most.py --minutes 1200" in unit and TOKEN not in unit and "User=remlab-test" in unit and "LK_MOST_TOKEN_FILE=/etc/remlab-lk-most/token" in unit
    vyz = mir["log"].read_text()
    assert "stend.sh obnovit app" in vyz and "systemctl start remlab-stend-lk-most" in vyz
    assert "enable" not in vyz                                # автозапуска нет
    assert "ГОТОВО" in r.stdout
    systemctl_tolko_most(mir)
    bez_sekretov(mir, r)


def test_vypolnit_ne_perepisyvaet_zadannoe_i_povtor_ne_menyaet_sekret(mir):
    mir["envf"].write_text(mir["envf"].read_text() + "\nLK_TG_BOT=Moj_test_bot\n")
    r = run(mir, "vypolnit")
    assert r.returncode == 0, r.stdout + r.stderr
    assert znach(mir, "LK_TG_BOT") == "Moj_test_bot" and "LK_TG_BOT уже задан" in r.stdout
    sekret = znach(mir, "LK_TG_WEBHOOK_SECRET")
    r2 = run(mir, "vypolnit")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert znach(mir, "LK_TG_WEBHOOK_SECRET") == sekret
    assert mir["envf"].read_text().count("LK_TG_WEBHOOK_SECRET=") == 1
    bez_sekretov(mir, r2)


def test_vypolnit_token_v_app_krasnyj_i_podskazyvaet_otkat(mir):
    mir["envf"].write_text(mir["envf"].read_text() + "\nLK_TG_TOKEN=cherez-kompoz\n")
    # в compose стенда имя LK_TG_TOKEN есть: obnovit отдаёт его в app — проверка обязана это поймать
    r = run(mir, "vypolnit")
    assert r.returncode == 1 and "токен бота попал в app" in r.stdout and "otkat" in r.stdout


def test_vypolnit_most_ne_nazval_bota_krasnyj(mir):
    (mir["st"] / "net-bota").write_text("")
    r = run(mir, "vypolnit")
    assert r.returncode == 1 and "нет «бот: @»" in r.stdout


def test_vypolnit_obnovit_upal_otkaz_s_adresom_bekapa(mir):
    (mir["st"] / "obnovit-ne-idet").write_text("")
    r = run(mir, "vypolnit")
    assert r.returncode == 1 and "obnovit app не прошёл" in r.stdout and "bak-lk-bot-" in r.stdout


def test_otkat_ubiraet_tolko_svoyo(mir):
    mir["envf"].write_text(mir["envf"].read_text() + "\nLK_TG_BOT=Moj_test_bot\n")
    do = mir["envf"].read_text()
    assert run(mir, "vypolnit").returncode == 0
    r = run(mir, "otkat")
    assert r.returncode == 0, r.stdout + r.stderr
    env = mir["envf"].read_text()
    assert znach(mir, "LK_TG_OUTBOX") is None and znach(mir, "LK_TG_WEBHOOK_SECRET") is None
    assert znach(mir, "LK_TG_BOT") == "Moj_test_bot"          # было до нас — остаётся
    assert env.strip() == do.strip()
    assert not (mir["k"] / "etc/systemd/system/remlab-stend-lk-most.service").exists()
    assert not (mir["k"] / "etc/remlab-lk-most").exists()
    assert not (mir["k"] / "opt/remlab-test/lk-bot-dobavleno.txt").exists()
    kuda = sorted((mir["k"] / "opt/remlab-test").glob("bak-lk-bot-*"))
    assert any((d / "remlab-lk-most/token").exists() and (d / "remlab-stend-lk-most.service").exists() for d in kuda)
    assert stat.S_IMODE(mir["envf"].stat().st_mode) == 0o600
    assert "systemctl stop remlab-stend-lk-most" in mir["log"].read_text()
    systemctl_tolko_most(mir)
    bez_sekretov(mir, r)


def test_dobavleno_kopitsya_mezhdu_zapuskami_i_otkat_ubiraet_vse(mir):
    assert run(mir, "vypolnit").returncode == 0
    mir["envf"].write_text("".join(s for s in mir["envf"].read_text().splitlines(True) if not s.startswith("LK_TG_BOT=")))
    assert run(mir, "vypolnit").returncode == 0               # второй запуск добавил только LK_TG_BOT
    assert (mir["k"] / "opt/remlab-test/lk-bot-dobavleno.txt").read_text().split() == ["LK_TG_BOT", "LK_TG_OUTBOX", "LK_TG_WEBHOOK_SECRET"]
    assert run(mir, "otkat").returncode == 0
    assert all(znach(mir, n) is None for n in ("LK_TG_BOT", "LK_TG_OUTBOX", "LK_TG_WEBHOOK_SECRET"))


def test_otkat_bez_vypolnit_nichego_ne_lomaet(mir):
    do = mir["envf"].read_bytes()
    r = run(mir, "otkat")
    assert r.returncode == 0 and "добавленных строк нет" in r.stdout
    assert mir["envf"].read_bytes() == do


def test_compose_stenda_peredayot_v_app_kazhdoe_imya_skripta():
    """Причина провала vypolnit 26.12: имя было в stend.env, а compose его в app не передавал (LK_TG_OUTBOX). Каждое имя IMYA скрипта должно быть в environment app compose стенда."""
    import yaml
    imena = re.search(r"^IMYA=\(([^)]*)\)", SKRIPT.read_text(encoding="utf-8"), re.M).group(1).split()
    assert "LK_TG_OUTBOX" in imena and len(imena) >= 3
    env = yaml.safe_load((KOREN / "infra" / "test-env" / "compose.yml").read_text(encoding="utf-8"))["services"]["app"]["environment"]
    zadano = {(s.split("=", 1)[0] if isinstance(s, str) else s) for s in (env if isinstance(env, list) else [f"{k}=" for k in env])}
    assert not [n for n in imena if n not in zadano], f"compose стенда не передаёт в app: {[n for n in imena if n not in zadano]}"


# ── avtostart: мост живёт 1200 мин и ходит за стендом (директор 29.12) ───────────────────────────────────────────────────────
def test_avtostart_bez_ustanovlennogo_mosta_otkaz_i_nichego_ne_menyaet(mir):
    do = snimok(mir)
    r = run(mir, "avtostart")
    assert r.returncode == 1 and "сперва" in r.stdout and "vypolnit" in r.stdout
    assert snimok(mir) == do


def test_avtostart_stavit_1200_i_yunity_stenda_i_perezapuskaet_most(mir):
    assert run(mir, "vypolnit").returncode == 0
    sysd = mir["k"] / "etc/systemd/system"
    (sysd / "remlab-test-start.service").write_text("STAROE-START\n")
    sreda_do = (mir["envf"].read_bytes(), (mir["k"] / "etc/remlab-lk-most/token").read_bytes())
    mir["log"].write_text("")
    r = run(mir, "avtostart")
    assert r.returncode == 0, r.stdout + r.stderr
    unit = (sysd / "remlab-stend-lk-most.service").read_text()
    assert "lk-tg-most.py --minutes 1200" in unit and "--minutes 240" not in unit and "через 1200 минут" in unit and TOKEN not in unit
    start, stop = (sysd / "remlab-test-start.service").read_text(), (sysd / "remlab-test-stop.service").read_text()
    assert re.search(r"^ExecStartPost=-\+/usr/bin/systemctl start remlab-stend-lk-most\.service$", start, re.M)
    assert re.search(r"^ExecStartPost=-\+/usr/bin/systemctl stop remlab-stend-lk-most\.service$", stop, re.M)
    assert start == (SKRIPT.parent / "remlab-test-start.service").read_text() and stop == (SKRIPT.parent / "remlab-test-stop.service").read_text()
    bak = sorted(p.parent for p in (mir["k"] / "opt/remlab-test").glob("bak-lk-bot-*/remlab-test-start.service"))     # папка этого запуска (у vypolnit — своя, с stend.env)
    assert len(bak) == 1 and (bak[0] / "remlab-test-start.service").read_text() == "STAROE-START\n"       # старое — в бэкап
    assert "lk-tg-most.py" in (bak[0] / "remlab-stend-lk-most.service").read_text()          # прежний юнит моста — тоже в бэкапе
    vyz = mir["log"].read_text()
    assert "systemctl restart remlab-stend-lk-most" in vyz and "daemon-reload" in vyz and "enable" not in vyz
    assert "stend.sh" not in vyz                                     # app не трогаем
    assert (mir["envf"].read_bytes(), (mir["k"] / "etc/remlab-lk-most/token").read_bytes()) == sreda_do      # env и токен как были
    systemctl_tolko_most(mir)
    bez_sekretov(mir, r)


def test_avtostart_most_ne_zapushchen_ne_zapuskaet_ego_sam_i_povtor_bezopasen(mir):
    assert run(mir, "vypolnit").returncode == 0
    (mir["st"] / "remlab-stend-lk-most").write_text("inactive")
    mir["log"].write_text("")
    r = run(mir, "avtostart")
    assert r.returncode == 0 and "сам поднимется в 05:15" in r.stdout
    vyz = mir["log"].read_text()
    assert "systemctl restart" not in vyz and "systemctl start" not in vyz
    r2 = run(mir, "avtostart")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert "--minutes 1200" in (mir["k"] / "etc/systemd/system/remlab-stend-lk-most.service").read_text()
