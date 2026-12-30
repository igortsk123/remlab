"""Z177-q56 · `infra/test-env/stend-sostoyanie-sudo.sh` — включить/откатить STEND_SOSTOYANIE=1 на тест-сайте, на подставном дереве:
корень `SOST_KOREN` вместо `/`, подставные stend.sh и git. Проверяем: proba ничего не меняет; vypolnit без строки в compose или без кода в выпуске отказывает и stend.env не трогает;
vypolnit дописывает/заменяет только своё имя (прочие строки байт в байт, файл без перевода строки не склеивается), делает бэкап, печатает числа, секреты не печатает; повтор безопасен;
otkat делает значение пустым, строку не удаляет, блока в /api/health больше нет; в скрипте нет rm/kill и нет прода.
Запуск: python3 -m pytest tools/ops/tests/test_stend_sostoyanie_sudo.py -q -p no:cacheprovider"""
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

KOREN = Path(__file__).resolve().parents[3]
SKRIPT = KOREN / "infra" / "test-env" / "stend-sostoyanie-sudo.sh"
NEW = "b" * 40
IMYA = "STEND_SOSTOYANIE"
STROKA_COMPOSE = "      - STEND_SOSTOYANIE=${STEND_SOSTOYANIE:-}\n"
ENV0 = "AI_PROVIDER=gateway\nADMIN_PHONES=79001234567\nADMIN_CODES=KOD-ADMINA-1\nTRIAL_DAILY_CAP=50"   # без перевода строки в конце — как бывает у живого файла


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
    (st / "lab").write_text("188")
    (st / "shops").write_text("2")
    stend = k / "mnt/test-sreda/stend"
    (stend / "state").mkdir(parents=True)
    (stend / "state/applied.json").write_text(f'{{"sha": "{NEW}"}}')
    envf = stend / "stend.env"
    envf.write_text(ENV0)
    envf.chmod(0o600)
    (st / "app-env").write_text(ENV0)                      # app уже запущен с этим окружением
    opt = k / "opt/remlab-test/infra/test-env"
    opt.mkdir(parents=True)
    (opt / "compose.yml").write_text("services:\n  app:\n    environment:\n      - LAB_OPEN_FOR_ADMIN=${LAB_OPEN_FOR_ADMIN:-}\n" + STROKA_COMPOSE)
    # app видит только то, с чем его создали: obnovit копирует stend.env; zdorove отдаёт тело /api/health, блок stend — только при STEND_SOSTOYANIE=1 в этом окружении
    _x(opt / "stend.sh", f"""#!/bin/sh
echo "stend.sh $*" >> {log}
case "$1" in
  zdorove)
    [ -f {st}/app-net ] && exit 1
    if grep -q '^STEND_SOSTOYANIE=1$' {st}/app-env 2>/dev/null; then
      echo "{{\\"ok\\":true,\\"stend\\":{{\\"labItems\\":$(cat {st}/lab),\\"shops\\":$(cat {st}/shops)}}}}"
    else
      echo '{{"ok":true}}'
    fi;;
  obnovit) [ -f {st}/obnovit-ne-idet ] && exit 1; cp {envf} {st}/app-env;;
esac
""")
    _x(fb / "git", """#!/bin/sh
[ "$1" = -C ] && shift 2
case "$1" in
  show)
    [ "$2" = "$SOST_SHA:lib/health.ts" ] || exit 128
    case "$SOST_S_SIGNALOM" in
      1) echo 'if (env.STEND_SOSTOYANIE !== "1") return undefined;';;
      0) echo 'export const buildHealth = () => ({ ok: true });';;
      *) exit 128;;
    esac;;
esac
exit 0
""")
    (k / "home/pakar/igor/remlab").mkdir(parents=True)
    return {"k": k, "fb": fb, "log": log, "st": st, "envf": envf, "opt": opt, "compose": opt / "compose.yml",
            "zhurnal": k / "home/pakar/remlab-logs/T-20261230-z177/q56/stend-sostoyanie-sudo.log"}


def run(m, *args, signal="1", sha=NEW):
    env = {**os.environ, "SOST_TEST": "1", "SOST_KOREN": str(m["k"]), "PATH": f"{m['fb']}:{os.environ['PATH']}", "SOST_S_SIGNALOM": signal, "SOST_SHA": sha, "SOST_PAUZA_S": "0"}
    return subprocess.run(["bash", str(SKRIPT), *args], capture_output=True, text=True, env=env, timeout=120)


def snimok(m) -> dict:
    out = {}
    for p in sorted(m["k"].rglob("*")):
        if "remlab-logs" in str(p):
            continue
        r = str(p.relative_to(m["k"]))
        out[r] = os.readlink(p) if p.is_symlink() else (stat.S_IMODE(p.stat().st_mode), p.read_bytes() if p.is_file() else None)
    return out


def bez_sekretov(m, r):
    tekst = r.stdout + r.stderr + (m["zhurnal"].read_text() if m["zhurnal"].exists() else "")
    for s in ("KOD-ADMINA-1", "79001234567"):
        assert s not in tekst, "значение из stend.env попало в вывод или журнал"


def vyzovy(m):
    return m["log"].read_text().splitlines() if m["log"].exists() else []


def test_sintaksis_bash_n():
    assert subprocess.run(["bash", "-n", str(SKRIPT)], capture_output=True).returncode == 0


def test_bez_root_otkaz_pervoj_strokoj():
    if os.geteuid() == 0:
        pytest.skip("тест — не от root")
    env = {k: v for k, v in os.environ.items() if not k.startswith("SOST_")}
    r = subprocess.run(["bash", str(SKRIPT), "vypolnit"], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and r.stdout.splitlines()[0] == "ОТКАЗ: через sudo"


def test_neizvestnyj_rezhim_otkaz(mir):
    r = run(mir, "zachem")
    assert r.returncode == 1 and "режим proba | vypolnit | otkat" in r.stdout


def test_proba_nichego_ne_menyaet_i_govorit_chto_sdelaet(mir):
    do = snimok(mir)
    r = run(mir)                                                    # без аргумента — proba
    assert r.returncode == 0, r.stdout + r.stderr
    assert snimok(mir) == do, "proba изменила файлы"
    assert [s for s in vyzovy(mir) if "obnovit" in s] == [], "proba не должна перезапускать app"
    assert f"{IMYA} = нет строки" in r.stdout and "строка STEND_SOSTOYANIE есть" in r.stdout and "код сигнала (lib/health.ts) внутри" in r.stdout
    assert "блока stend нет" in r.stdout and "vypolnit сделает" in r.stdout
    bez_sekretov(mir, r)


def test_proba_govorit_если_строки_в_compose_нет_и_куда_идти(mir):
    mir["compose"].write_text("services:\n  app:\n    environment:\n      - LAB_OPEN_FOR_ADMIN=${LAB_OPEN_FOR_ADMIN:-}\n")
    r = run(mir, "proba")
    assert r.returncode == 0 and "строки STEND_SOSTOYANIE НЕТ" in r.stdout and "sudo-g1-ustanovka.sh" in r.stdout


def test_vypolnit_dopisyvaet_ne_skleivaya_pechataet_chisla_i_delaet_bekap(mir):
    r = run(mir, "vypolnit")
    assert r.returncode == 0, r.stdout + r.stderr
    assert mir["envf"].read_text() == ENV0 + "\nSTEND_SOSTOYANIE=1\n", "прежние строки не тронуты, новая — отдельной строкой, а не склеена с последней"
    assert "/api/health отдаёт блок stend: labItems=188 shops=2" in r.stdout
    assert any(s == "stend.sh obnovit app" for s in vyzovy(mir))
    baks = list((mir["k"] / "opt/remlab-test").glob("bak-stend-sostoyanie-*/stend.env"))
    assert len(baks) == 1 and baks[0].read_text() == ENV0 and stat.S_IMODE(baks[0].parent.stat().st_mode) == 0o700
    bez_sekretov(mir, r)


def test_vypolnit_zamenyaet_pustoe_i_chuzhoe_znachenie_ostalnoe_ne_trogaet(mir):
    for staroe in ("", "0", "yes"):
        mir["envf"].write_text("AI_PROVIDER=gateway\nSTEND_SOSTOYANIE=" + staroe + "\nTRIAL_DAILY_CAP=50\n")
        r = run(mir, "vypolnit")
        assert r.returncode == 0, (staroe, r.stdout)
        assert mir["envf"].read_text() == "AI_PROVIDER=gateway\nSTEND_SOSTOYANIE=1\nTRIAL_DAILY_CAP=50\n", staroe


def test_vypolnit_povtor_bezopasen_odna_stroka(mir):
    assert run(mir, "vypolnit").returncode == 0
    posle = mir["envf"].read_text()
    r = run(mir, "vypolnit")
    assert r.returncode == 0 and mir["envf"].read_text() == posle
    assert mir["envf"].read_text().count("STEND_SOSTOYANIE=") == 1 and "в stend.env: STEND_SOSTOYANIE = 1" in r.stdout


def test_vypolnit_bez_stroki_v_compose_otkaz_i_env_ne_tronut(mir):
    mir["compose"].write_text("services:\n  app:\n    environment:\n      - LAB_OPEN_FOR_ADMIN=${LAB_OPEN_FOR_ADMIN:-}\n")
    do = snimok(mir)
    r = run(mir, "vypolnit")
    assert r.returncode == 1 and "в compose стенда (/opt) нет строки STEND_SOSTOYANIE" in r.stdout and "sudo-g1-ustanovka.sh" in r.stdout
    assert snimok(mir) == do and not [s for s in vyzovy(mir) if "obnovit" in s]


def test_vypolnit_bez_koda_v_vypuske_otkaz_i_env_ne_tronut(mir):
    do = snimok(mir)
    r = run(mir, "vypolnit", signal="0")
    assert r.returncode == 1 and "без кода сигнала" in r.stdout
    assert snimok(mir) == do
    r = run(mir, "vypolnit", signal="x")                           # выпуска нет в git — тоже отказ
    assert r.returncode == 1 and snimok(mir) == do


def test_vypolnit_app_ne_zdorov_otkaz_do_izmenenij(mir):
    (mir["st"] / "app-net").write_text("")
    do = snimok(mir)
    r = run(mir, "vypolnit")
    assert r.returncode == 1 and "не отвечает здоровьем" in r.stdout and snimok(mir) == do


def test_vypolnit_obnovit_ne_proshel_otkaz_s_podskazkoj_otkata_i_bekapom(mir):
    (mir["st"] / "obnovit-ne-idet").write_text("")
    r = run(mir, "vypolnit")
    assert r.returncode == 1 and "obnovit app не прошёл" in r.stdout and "otkat" in r.stdout and "bak-stend-sostoyanie-" in r.stdout


def test_vypolnit_nol_v_dannyh_ne_ostanavlivaet_no_preduprezhdaet(mir):
    (mir["st"] / "lab").write_text("0")
    r = run(mir, "vypolnit")
    assert r.returncode == 0 and "labItems=0 shops=2" in r.stdout and "внимание: ноль или -1" in r.stdout


def test_otkat_pustoe_znachenie_stroka_ostaetsya_bloka_net(mir):
    assert run(mir, "vypolnit").returncode == 0
    r = run(mir, "otkat")
    assert r.returncode == 0, r.stdout + r.stderr
    assert mir["envf"].read_text() == ENV0 + "\nSTEND_SOSTOYANIE=\n", "строку не удаляем, прочее не тронуто"
    assert "блока stend в /api/health нет" in r.stdout
    bez_sekretov(mir, r)


def test_otkat_без_строки_менять_нечего(mir):
    do = snimok(mir)["mnt/test-sreda/stend/stend.env"]
    r = run(mir, "otkat")
    assert r.returncode == 0 and "и не было — менять нечего" in r.stdout
    assert snimok(mir)["mnt/test-sreda/stend/stend.env"] == do
    assert not list((mir["k"] / "opt/remlab-test").glob("bak-stend-sostoyanie-*")), "без изменений бэкап не нужен"


def test_skript_bez_rm_kill_i_ne_trogaet_prod():
    t = SKRIPT.read_text(encoding="utf-8")
    kod = "\n".join(s for s in t.splitlines() if not s.lstrip().startswith("#"))
    assert not re.search(r"(^|[\s;&|(])(rm|kill|pkill|killall|shred|truncate)\s", kod), "в скрипте нет удаления и убийства процессов"
    for chuzhoe in ("docker-compose.yml", ".env.production", "/opt/remlab/", "git push", "docker rm"):
        assert chuzhoe not in kod, chuzhoe
    assert "STEND_SOSTOYANIE=1" in t and "sudo bash infra/test-env/stend-sostoyanie-sudo.sh" in t
