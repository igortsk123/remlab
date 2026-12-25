"""Z120 · `infra/test-env/stend-papi-ustanovka.sh` — второй воркер стенда papi-stend (лист `stend-papi-sudo.md`) на подставном дереве:
корень `PAPI_KOREN` вместо `/`, подставные systemctl/journalctl/git и листы пересборки (`sudo-stend-primenit-g1.sh`, `sudo-stend-worker-kod.sh`).
Проверяем: proverka ничего не меняет; vkl делает шаги 1–5 и пересборку только при старом выпуске; повтор не переделывает и ключи не меняет;
pusk запускает; otkat убирает своё и не трогает первый воркер; ни один секрет (токены, ключ шлюза, TRIAL_OWN_KEY) не попадает в вывод и журнал.
Запуск: python3 -m pytest tools/ops/tests/test_stend_papi_ustanovka.py -q -p no:cacheprovider"""
import hashlib
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

KOREN = Path(__file__).resolve().parents[3]
SKRIPT = KOREN / "infra" / "test-env" / "stend-papi-ustanovka.sh"
TSEL = "7032cec40b85e0e952a3f7a9b244947871747612"
NEW = "a" * 40
OLD = "b" * 40
DEV_TOK = "SEKRET-DEV-TOKEN-0123456789abcdef0123456789"
VERCEL = "SEKRET-VERCEL-KEY-zzzzzzzzzzzzzzzzzzzzzzzz"
DEV_HASH = hashlib.sha256(DEV_TOK.encode()).hexdigest()
UNIT = """[Unit]
Description=remlab-stend-worker: воркер /try стенда
RequiresMountsFor=/mnt/test-sreda

[Service]
User=remlab-stend-worker
EnvironmentFile=/etc/remlab-stend-worker/env
Environment=HOME=/mnt/test-sreda/stend/worker
WorkingDirectory=/mnt/test-sreda/stend/worker
ExecStart=/opt/remlab-stend-worker/venv/bin/python -u /opt/remlab-stend-worker/current/tools/floorplan/worker.py
IPAddressDeny=any
IPAddressAllow=192.168.0.44/32 127.0.0.0/8
"""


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
    # подставные команды: только запись вызова
    _x(fb / "systemctl", f"""#!/bin/sh
echo "systemctl $*" >> {log}
case "$1" in
  is-active) s=$(cat {st}/"$2" 2>/dev/null || echo inactive); echo "$s"; [ "$s" = active ];;
  start) echo active > {st}/"$2";;
  stop) [ -f {st}/stop-ne-idet ] && exit 1; echo inactive > {st}/"$2";;
esac
""")
    # журнал: обычная строка + то, что тест положит в {st}/zhurnal (401, 409, строки с секретами)
    _x(fb / "journalctl", f"#!/bin/sh\necho 'trial-worker/1 старт: https://192.168.0.44:8443'\ncat {st}/zhurnal 2>/dev/null\nexit 0\n")
    _x(fb / "git", """#!/bin/sh
[ "$1" = -C ] && shift 2
case "$1" in
  merge-base) for s in $PAPI_NOVYE; do [ "$s" = "$4" ] && exit 0; done; exit 1;;
  log) echo "25.12 01:01 тест";;
esac
exit 0
""")
    _x(fb / "ps", "#!/bin/sh\nexit 0\n")
    # дерево
    repo = k / "home/pakar/igor/remlab"
    (repo / "tools/ops").mkdir(parents=True)
    _x(repo / "tools/ops/worker-token-new.sh", (KOREN / "tools/ops/worker-token-new.sh").read_text())
    z101 = k / "home/pakar/remlab-logs/T-20261222-z101-stend"
    stend = k / "mnt/test-sreda/stend"
    _x(z101 / "sudo-stend-primenit-g1.sh", f"#!/bin/sh\necho \"PRIMENIT $*\" >> {log}\nprintf '{{\"sha\": \"{NEW}\"}}' > {stend}/state/applied.json\n")
    _x(z101 / "sudo-stend-worker-kod.sh", f"#!/bin/sh\necho \"WKOD $*\" >> {log}\nln -sfn {k}/opt/remlab-stend-worker/$2 {k}/opt/remlab-stend-worker/current\n")
    (stend / "state").mkdir(parents=True)
    (stend / "worker").mkdir()
    (stend / "zapisi").mkdir()
    envf = stend / "stend.env"
    envf.write_text(f"AI_PROVIDER=gateway\nTRIAL_WORKER_TOKENS=dev-stend={DEV_HASH}\nPARTNER_API=\nTRIAL_DAILY_CAP=50\n")
    envf.chmod(0o600)
    _x(k / "opt/remlab-test/infra/test-env/stend.sh", f"""#!/bin/sh
echo "stend.sh $*" >> {log}
case "$1" in
  rabotaet) exit 0;;
  obnovit) if grep -q PARTNER_API {k}/opt/remlab-test/infra/test-env/compose.yml; then cp {envf} {st}/app-env
           else grep -v -E '^(TRIAL_OWN_KEY|PARTNER_API)=' {envf} > {st}/app-env; fi;;
  env-app) cat {st}/app-env;;
esac
""")
    # app живёт с env, с которым его создали: до obnovit — исходный stend.env; obnovit берёт из stend.env только имена из compose в /opt
    (st / "app-env").write_text(envf.read_text())
    # лист Г1 (копия stend-g1-ustanovka.sh): proba — 0 «/opt = выпуск», 3 «есть что ставить»; ustanovit ставит compose и, как при красном
    # Г1 по env прода, отвечает 1; {st}/g1-slomano — не ставит
    compose_new = "services:\n  app:\n    environment:\n      - PARTNER_API=${PARTNER_API:-}\n      - TRIAL_OWN_KEY=${TRIAL_OWN_KEY:-}\n"
    (k / "opt/remlab-test/infra/test-env/compose.yml").write_text(compose_new)
    (stend / "release").mkdir()
    (stend / "release/compose.yml").write_text(compose_new)
    _x(z101 / "sudo-g1-ustanovka.sh", f"""#!/bin/sh
echo "USTG1 $*" >> {log}
o={k}/opt/remlab-test/infra/test-env/compose.yml
case "$1" in
  proba) cmp -s {stend}/release/compose.yml $o && exit 0; echo "В /opt отличаются от выпуска: 1 из 17 — infra/test-env/compose.yml"; exit 3;;
  ustanovit) [ -f {st}/g1-slomano ] || cp {stend}/release/compose.yml $o; exit 1;;
esac
""")
    etc = k / "etc/remlab-stend-worker"
    etc.mkdir(parents=True)
    (etc / "env").write_text("TRIAL_API_URL=https://192.168.0.44:8443\nTRIAL_WORKER_ID=dev-stend\n"
                             f"TRIAL_WORKER_TOKEN={DEV_TOK}\nVERCEL_AI_GATEWAY_KEY={VERCEL}\n"
                             "TRIAL_OPUS_PUT_FILE=/mnt/test-sreda/stend/worker/trial-opus-put\nTRIAL_WORK_DIR=/mnt/test-sreda/stend/worker/trial\n"
                             "TMPDIR=/mnt/test-sreda/stend/worker/tmp\nTRIAL_READER=etazhi\n")
    sd = k / "etc/systemd/system"
    (sd / "remlab-stend-worker.service.d").mkdir(parents=True)
    (sd / "remlab-stend-worker.service").write_text(UNIT)
    (sd / "remlab-stend-worker.service.d/z101-snimok.conf").write_text("[Service]\nProtectHome=tmpfs\nBindReadOnlyPaths=/a:/b\n")
    (sd / "remlab-stend-worker.service.d/z101-nastoyashchee-chtenie.conf").write_text("[Service]\nIPAddressAllow= 64.239.109.0/24\n")
    wopt = k / "opt/remlab-stend-worker"
    (wopt / NEW).mkdir(parents=True)
    (wopt / OLD).mkdir()
    (wopt / "current").symlink_to(wopt / NEW)
    (stend / "state/applied.json").write_text(f'{{"sha": "{NEW}"}}')
    return {"k": k, "fb": fb, "log": log, "st": st, "envf": envf, "etc": etc, "sd": sd, "wopt": wopt, "stend": stend,
            "zhurnal": k / "home/pakar/remlab-logs/T-20261223-partner-api/stend-papi-ustanovka.log"}


def run(m, *args, novye=f"{NEW} {TSEL}"):
    env = {**os.environ, "PAPI_TEST": "1", "PAPI_KOREN": str(m["k"]), "PATH": f"{m['fb']}:{os.environ['PATH']}",
           "PAPI_NOVYE": novye, "PAPI_ZHDAT_S": "0"}
    return subprocess.run(["bash", str(SKRIPT), *args], capture_output=True, text=True, env=env, timeout=120)


def snimok(k: Path) -> dict:
    out = {}
    for p in sorted(k.rglob("*")):
        if "T-20261223-partner-api" in str(p):
            continue
        r = str(p.relative_to(k))
        out[r] = os.readlink(p) if p.is_symlink() else (stat.S_IMODE(p.stat().st_mode), p.read_bytes() if p.is_file() else None)
    return out


ZH_SEKRET = "SEKRET-IZ-ZHURNALA-0123456789"


def systemctl_tolko_papi(m) -> None:
    """Скрипт трогает только второй воркер: каждый вызов systemctl — про remlab-stend-papi или daemon-reload (r6 п. 1)."""
    vyz = [s for s in m["log"].read_text().splitlines() if s.startswith("systemctl ")]
    assert vyz
    for s in vyz:
        assert "remlab-stend-worker" not in s and (s == "systemctl daemon-reload" or s.endswith(" remlab-stend-papi")), s


def bak_stend_env(m) -> list[Path]:
    return sorted((m["k"] / "opt/remlab-test").glob("bak-papi-*/stend.env"))


def sekrety(m) -> list[str]:
    s = [DEV_TOK, VERCEL, ZH_SEKRET]
    tok = m["etc"] / "token-papi"
    if tok.exists():
        s.append(tok.read_text())
    own = re.search(r"^TRIAL_OWN_KEY=(.+)$", m["envf"].read_text(), re.M)
    if own:
        s.append(own.group(1))
    return s


def bez_sekretov(m, r) -> None:
    tekst = r.stdout + r.stderr + (m["zhurnal"].read_text() if m["zhurnal"].exists() else "")
    for s in sekrety(m):
        assert s not in tekst, "секрет попал в вывод или журнал"


def test_sintaksis_bash_n():
    assert subprocess.run(["bash", "-n", str(SKRIPT)], capture_output=True).returncode == 0


def test_bez_root_otkaz_pervoj_strokoj():
    if os.geteuid() == 0:
        pytest.skip("тест — не от root")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PAPI_")}
    r = subprocess.run(["bash", str(SKRIPT), "vkl"], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and r.stdout.splitlines()[0] == "ОТКАЗ: через sudo"


def test_proverka_nichego_ne_menyaet(mir):
    do = snimok(mir["k"])
    r = run(mir, "proverka")
    assert r.returncode == 0, r.stdout + r.stderr
    assert snimok(mir["k"]) == do
    assert "ничего не менял" in r.stdout and "app стенда" in r.stdout
    assert not mir["log"].exists() or "start" not in mir["log"].read_text()
    bez_sekretov(mir, r)


def test_vkl_shagi_1_5(mir):
    do = mir["envf"].read_bytes()
    r = run(mir, "vkl")
    assert r.returncode == 0, r.stdout + r.stderr
    systemctl_tolko_papi(mir)
    bak = bak_stend_env(mir)
    assert len(bak) == 1 and bak[0].read_bytes() == do, "бэкап stend.env — до правки (r6 п. 4)"
    vyz = mir["log"].read_text()
    assert "PRIMENIT" not in vyz and "WKOD" not in vyz, "выпуск свежий — пересборки нет"
    tok = (mir["etc"] / "token-papi").read_text()
    assert len(tok) >= 40 and oct(stat.S_IMODE((mir["etc"] / "token-papi").stat().st_mode)) == "0o640"
    penv = (mir["etc"] / "env-papi").read_text()
    assert stat.S_IMODE((mir["etc"] / "env-papi").stat().st_mode) == 0o640
    for s in ("TRIAL_WORKER_ID=papi-stend", "TRIAL_WORKER_LANE=partner", f"TRIAL_WORKER_TOKEN={tok}",
              f"VERCEL_AI_GATEWAY_KEY={VERCEL}", "TRIAL_OPUS_PUT_FILE=/mnt/test-sreda/stend/worker/trial-opus-put",
              "TRIAL_WORK_DIR=/mnt/test-sreda/stend/worker/papi/trial", "TRIAL_TREVOGA_FILE=/mnt/test-sreda/stend/worker/papi/trevogi-direktora.log"):
        assert s in penv.splitlines(), s
    assert DEV_TOK not in penv and "dev-stend" not in penv, "токен и имя первого воркера не переносятся"
    imena = [ln.split("=", 1)[0] for ln in penv.splitlines() if ln]
    assert len(imena) == len(set(imena))
    se = mir["envf"].read_text()
    otp = hashlib.sha256(tok.encode()).hexdigest()
    assert f"TRIAL_WORKER_TOKENS=dev-stend={DEV_HASH},papi-stend={otp}" in se.splitlines()
    own = re.search(r"^TRIAL_OWN_KEY=([0-9a-f]+)$", se, re.M)
    assert own and len(own.group(1)) == 48
    assert "PARTNER_API=1" in se.splitlines() and "PARTNER_API=" not in se.splitlines()
    assert stat.S_IMODE(mir["envf"].stat().st_mode) == 0o600
    assert "stend.sh obnovit app" in vyz
    u1 = (mir["sd"] / "remlab-stend-worker.service").read_text().splitlines()
    u2 = (mir["sd"] / "remlab-stend-papi.service").read_text().splitlines()
    assert len(u1) == len(u2) and sum(a != b for a, b in zip(u1, u2)) == 3
    assert "EnvironmentFile=/etc/remlab-stend-worker/env-papi" in u2 and "WorkingDirectory=/mnt/test-sreda/stend/worker/papi" in u2
    assert "Environment=HOME=/mnt/test-sreda/stend/worker" in u2, "HOME общий: рубильник и настройки ~/.config — как у первого"
    for f in ("z101-snimok.conf", "z101-nastoyashchee-chtenie.conf"):
        assert (mir["sd"] / "remlab-stend-papi.service.d" / f).read_text() == (mir["sd"] / "remlab-stend-worker.service.d" / f).read_text()
    assert "systemctl daemon-reload" in vyz and "systemctl start" not in vyz, "vkl воркер не запускает"
    for d in ("papi", "papi/trial", "papi/tmp", "papi/faktura"):
        assert (mir["stend"] / "worker" / d).is_dir()
    assert "ОШИБКА" not in r.stdout
    bez_sekretov(mir, r)


def test_vkl_povtor_ne_perodelyvaet(mir):
    assert run(mir, "vkl").returncode == 0
    se1 = mir["envf"].read_text()
    tok1 = (mir["etc"] / "token-papi").read_text()
    r = run(mir, "vkl")
    assert r.returncode == 0, r.stdout + r.stderr
    assert mir["envf"].read_text() == se1, "ключ владельца и токены не меняются"
    assert (mir["etc"] / "token-papi").read_text() == tok1
    assert mir["envf"].read_text().count("papi-stend=") == 1
    bez_sekretov(mir, r)


def test_vkl_staryj_vypusk_peresborka_temi_zhe_listami(mir):
    (mir["stend"] / "state/applied.json").write_text(f'{{"sha": "{OLD}"}}')
    (mir["wopt"] / "current").unlink()
    (mir["wopt"] / "current").symlink_to(mir["wopt"] / OLD)
    r = run(mir, "vkl")
    assert r.returncode == 0, r.stdout + r.stderr
    vyz = mir["log"].read_text().splitlines()
    assert f"PRIMENIT vypolnit {TSEL}" in vyz
    assert f"WKOD postavit {NEW}" in vyz
    assert vyz.index(f"PRIMENIT vypolnit {TSEL}") < vyz.index(f"WKOD postavit {NEW}")
    assert os.readlink(mir["wopt"] / "current").endswith(NEW)


def test_vkl_peresborka_ne_udalas_dalshe_ne_idet(mir):
    (mir["stend"] / "state/applied.json").write_text(f'{{"sha": "{OLD}"}}')
    _x(mir["k"] / "home/pakar/remlab-logs/T-20261222-z101-stend/sudo-stend-primenit-g1.sh", "#!/bin/sh\nexit 1\n")
    r = run(mir, "vkl")
    assert r.returncode == 1 and "дальше не иду" in r.stdout
    assert not (mir["etc"] / "token-papi").exists() and "papi-stend" not in mir["envf"].read_text()


def test_pusk(mir):
    assert run(mir, "vkl").returncode == 0
    # в журнале службы — строки с секретами: в вывод и журнал скрипта они не попадают (r6 п. 3)
    (mir["st"] / "zhurnal").write_text(f"TRIAL_WORKER_TOKEN={ZH_SEKRET}\nzapros key={ZH_SEKRET}\nAuthorization: Bearer {ZH_SEKRET}\n"
                                      f"gateway api_key {ZH_SEKRET}\nopros: zadaniya net\n")
    r = run(mir, "pusk")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "systemctl start remlab-stend-papi" in mir["log"].read_text()
    assert "opros: zadaniya net" in r.stdout, "обычные строки журнала показываются"
    systemctl_tolko_papi(mir)
    bez_sekretov(mir, r)


@pytest.mark.parametrize("stroka,znak", [("POST /claim -> 401 unauthorized", "401/403"), ("POST /claim -> 403", "401/403"),
                                          ("409 worker_instance_conflict", "409")])
def test_pusk_krasnyj_zhurnal(mir, stroka, znak):
    """Журнал с отказом сервера — pusk красный (r6 п. 2)."""
    assert run(mir, "vkl").returncode == 0
    (mir["st"] / "zhurnal").write_text(stroka + "\n")
    r = run(mir, "pusk")
    assert r.returncode == 1 and "ОШИБКА" in r.stdout and znak in r.stdout


def test_pusk_ne_active_krasnyj(mir):
    assert run(mir, "vkl").returncode == 0
    _x(mir["fb"] / "systemctl", f"#!/bin/sh\necho \"systemctl $*\" >> {mir['log']}\n[ \"$1\" = is-active ] && {{ echo failed; exit 3; }}\nexit 0\n")
    r = run(mir, "pusk")
    assert r.returncode == 1 and "не active" in r.stdout


def test_vkl_korotkij_token_stop_srazu(mir):
    """Красный шаг 1 — дальше не идёт: stend.env не тронут, app не перезапущен, env-papi нет (r6 п. 2, 6)."""
    do = mir["envf"].read_bytes()
    (mir["etc"] / "token-papi").write_text("korotkij")
    r = run(mir, "vkl")
    assert r.returncode == 1 and "короче 40" in r.stdout and "шаг 1 красный" in r.stdout
    assert mir["envf"].read_bytes() == do
    assert "obnovit" not in mir["log"].read_text() and not (mir["etc"] / "env-papi").exists()
    assert not (mir["sd"] / "remlab-stend-papi.service").exists()


def test_vkl_net_dev_stend_stop_do_perezapuska_app(mir):
    """dev-stend нет в TRIAL_WORKER_TOKENS — шаг 4 красный: app не перезапускается, юнит не ставится (r6 п. 2, 6)."""
    mir["envf"].write_text(mir["envf"].read_text().replace("dev-stend=", "drugoj="))
    r = run(mir, "vkl")
    assert r.returncode == 1 and "dev-stend нет" in r.stdout and "шаг 4" in r.stdout
    assert "obnovit" not in mir["log"].read_text()
    assert not (mir["sd"] / "remlab-stend-papi.service").exists()
    assert len(bak_stend_env(mir)) == 1, "бэкап stend.env сделан до правки"


def test_vkl_pri_zhivom_papi_otkaz(mir):
    """Второй воркер уже работает — vkl ничего не меняет (r6 п. 5)."""
    (mir["st"] / "remlab-stend-papi").write_text("active\n")
    do = snimok(mir["k"])
    r = run(mir, "vkl")
    assert r.returncode == 1 and "уже работает" in r.stdout
    assert snimok(mir["k"]) == do


def test_otkat_ubiraet_svoe_pervyj_vorker_ne_trogaet(mir):
    u1 = (mir["sd"] / "remlab-stend-worker.service").read_text()
    wenv = (mir["etc"] / "env").read_text()
    assert run(mir, "vkl").returncode == 0
    assert run(mir, "pusk").returncode == 0
    (mir["stend"] / "worker/papi/trial/zadanie.txt").write_text("x")
    posle_vkl = mir["envf"].read_bytes()
    r = run(mir, "otkat")
    assert r.returncode == 0, r.stdout + r.stderr
    systemctl_tolko_papi(mir)
    bak = bak_stend_env(mir)
    assert len(bak) == 2 and posle_vkl in [b.read_bytes() for b in bak], "otkat делает свой бэкап stend.env до правки (r6 п. 4)"
    pp = list((mir["k"] / "mnt/test-sreda").glob("bak-papi-*/papi/trial/zadanie.txt"))
    assert pp, "папка papi — в бэкап на том же диске /mnt/test-sreda"
    se = mir["envf"].read_text().splitlines()
    assert f"TRIAL_WORKER_TOKENS=dev-stend={DEV_HASH}" in se
    assert not any(s.startswith(("TRIAL_OWN_KEY=", "PARTNER_API=")) for s in se), "строки, добавленные vkl, убраны"
    assert "AI_PROVIDER=gateway" in se and "TRIAL_DAILY_CAP=50" in se
    for p in (mir["sd"] / "remlab-stend-papi.service", mir["sd"] / "remlab-stend-papi.service.d", mir["etc"] / "env-papi",
              mir["etc"] / "token-papi", mir["stend"] / "worker/papi"):
        assert not p.exists(), p
    bak = list((mir["k"] / "opt/remlab-test").glob("bak-papi-*/token-papi"))
    assert bak, "убранное — в бэкапе, не удалено"
    assert (mir["sd"] / "remlab-stend-worker.service").read_text() == u1 and (mir["etc"] / "env").read_text() == wenv
    assert (mir["sd"] / "remlab-stend-worker.service.d/z101-snimok.conf").exists()
    assert "systemctl stop remlab-stend-papi" in mir["log"].read_text()
    bez_sekretov(mir, r)


def test_otkat_ne_trogaet_klyuch_kotoryj_byl_do_vkl(mir):
    prezhnij = "c" * 48
    mir["envf"].write_text(mir["envf"].read_text().replace("PARTNER_API=\n", f"PARTNER_API=1\nTRIAL_OWN_KEY={prezhnij}\n"))
    assert run(mir, "vkl").returncode == 0
    assert f"TRIAL_OWN_KEY={prezhnij}" in mir["envf"].read_text().splitlines()
    assert run(mir, "otkat").returncode == 0
    se = mir["envf"].read_text().splitlines()
    assert f"TRIAL_OWN_KEY={prezhnij}" in se and "PARTNER_API=1" in se, "чужое (заданное до vkl) откат не трогает"
    assert "papi-stend" not in mir["envf"].read_text()


def test_otkat_stop_ne_udalsya_fajly_ne_trogaet(mir):
    assert run(mir, "vkl").returncode == 0
    assert run(mir, "pusk").returncode == 0
    (mir["st"] / "stop-ne-idet").write_text("")
    se = mir["envf"].read_bytes()
    r = run(mir, "otkat")
    assert r.returncode == 1 and "не остановился" in r.stdout
    assert (mir["sd"] / "remlab-stend-papi.service").exists() and (mir["etc"] / "token-papi").exists()
    assert mir["envf"].read_bytes() == se


STARYJ_COMPOSE = "services:\n  app:\n    environment:\n      - TRIAL_DAILY_CAP=${TRIAL_DAILY_CAP:-}\n"


def app_env(m) -> str:
    return (m["st"] / "app-env").read_text()


def test_vkl_staryj_compose_v_opt_g1_do_app(mir):
    """25.12: app свежий, а compose в /opt старый — vkl ставит файлы Г1 листом ДО obnovit app; app получает оба имени."""
    (mir["k"] / "opt/remlab-test/infra/test-env/compose.yml").write_text(STARYJ_COMPOSE)
    r = run(mir, "vkl")
    assert r.returncode == 0, r.stdout + r.stderr
    vyz = mir["log"].read_text().splitlines()
    assert "USTG1 ustanovit" in vyz and "stend.sh obnovit app" in vyz
    assert vyz.index("USTG1 ustanovit") < vyz.index("stend.sh obnovit app")
    assert "PRIMENIT" not in "\n".join(vyz), "выпуск свежий — app не пересобирается"
    a = app_env(mir)
    assert re.search(r"^TRIAL_OWN_KEY=.{32,}$", a, re.M) and "PARTNER_API=1" in a.splitlines()
    assert "лист Г1 rc=1" in r.stdout and "0в. файлы Г1 в /opt = выпуску" in r.stdout, "красный Г1 по env — не помеха, сверены файлы"
    bez_sekretov(mir, r)


@pytest.mark.parametrize("ubrat", [("TRIAL_OWN_KEY=", "PARTNER_API="), ("TRIAL_OWN_KEY=",), ("PARTNER_API=",), ("TRIAL_WORKER_TOKENS=",)])
def test_vkl_povtor_app_bez_imen_peresozdaet(mir, ubrat):
    """Повтор после отказа шага 4: stend.env уже готов (izm=0), а app создан со старым compose (или без любого из трёх имён шага 4) —
    vkl пересоздаёт app и проверяет."""
    assert run(mir, "vkl").returncode == 0
    se = mir["envf"].read_text()
    app = [s for s in se.splitlines() if not s.startswith(ubrat)]
    if ubrat == ("TRIAL_WORKER_TOKENS=",):
        app.append(f"TRIAL_WORKER_TOKENS=dev-stend={DEV_HASH}")
    (mir["st"] / "app-env").write_text("".join(s + "\n" for s in app))
    mir["log"].write_text("")
    r = run(mir, "vkl")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "stend.sh obnovit app" in mir["log"].read_text().splitlines()
    assert "пересоздаю app" in r.stdout
    assert mir["envf"].read_text() == se, "stend.env и ключи не меняются"
    assert "PARTNER_API=1" in app_env(mir).splitlines()
    bez_sekretov(mir, r)


def test_vkl_povtor_app_gotov_ne_trogaet(mir):
    assert run(mir, "vkl").returncode == 0
    mir["log"].write_text("")
    r = run(mir, "vkl")
    assert r.returncode == 0, r.stdout + r.stderr
    vyz = mir["log"].read_text()
    assert "stend.sh obnovit app" not in vyz and "USTG1 ustanovit" not in vyz
    assert "ок: 4. в app PARTNER_API=1" in r.stdout


def test_vkl_g1_ne_postavilsya_app_ne_trogaet(mir):
    (mir["k"] / "opt/remlab-test/infra/test-env/compose.yml").write_text(STARYJ_COMPOSE)
    (mir["st"] / "g1-slomano").write_text("")
    r = run(mir, "vkl")
    assert r.returncode == 1 and "0в." in r.stdout and "дальше не иду" in r.stdout
    assert "stend.sh obnovit app" not in mir["log"].read_text()
    assert not (mir["etc"] / "token-papi").exists() and "papi-stend" not in mir["envf"].read_text()


def test_vkl_obnovit_bez_imen_krasnyj(mir):
    """Лист Г1 говорит «совпало», а app всё равно без имён — шаг 4 красный, не «ок»."""
    _x(mir["k"] / "home/pakar/remlab-logs/T-20261222-z101-stend/sudo-g1-ustanovka.sh", "#!/bin/sh\nexit 0\n")
    (mir["k"] / "opt/remlab-test/infra/test-env/compose.yml").write_text(STARYJ_COMPOSE)
    r = run(mir, "vkl")
    assert r.returncode == 1
    assert "ОШИБКА: 4. в app нет TRIAL_OWN_KEY" in r.stdout and "ОШИБКА: 4. в app нет PARTNER_API=1" in r.stdout
    bez_sekretov(mir, r)


def test_proverka_staryj_compose_skazhet_i_ne_tronet(mir):
    (mir["k"] / "opt/remlab-test/infra/test-env/compose.yml").write_text(STARYJ_COMPOSE)
    do = snimok(mir["k"])
    r = run(mir, "proverka")
    assert r.returncode == 0, r.stdout + r.stderr
    assert snimok(mir["k"]) == do
    assert "файлы Г1 в /opt; " in r.stdout and "USTG1 ustanovit" not in mir["log"].read_text()


def test_net_lista_g1_osnova_krasnaya(mir):
    (mir["k"] / "home/pakar/remlab-logs/T-20261222-z101-stend/sudo-g1-ustanovka.sh").rename(mir["k"] / "g1-ubran.sh")
    r = run(mir, "vkl")
    assert r.returncode == 1 and "1б. нет" in r.stdout
    assert not (mir["etc"] / "token-papi").exists()


def test_net_rm_kill_stdin_v_skripte():
    """Сторож границ (r6 п. 7): вне комментариев нет rm, kill, /dev/stdin и install из трубы."""
    kod = [s for s in SKRIPT.read_text(encoding="utf-8").splitlines() if not s.lstrip().startswith("#")]
    tekst = "\n".join(s.split(" # ")[0] for s in kod)
    for zapret in (r"(^|[\s;&|(])rm\s", r"\bkill\b", r"\bpkill\b", r"/dev/stdin", r"\|\s*(sudo\s+)?install\b", r"<<"):
        assert not re.search(zapret, tekst), zapret


def test_yunit_s_install_ne_propuskaet(mir):
    """Первый юнит с [Install] — копия включилась бы сама после перезагрузки: vkl краснеет."""
    u1 = mir["sd"] / "remlab-stend-worker.service"
    u1.write_text(u1.read_text() + "\n[Install]\nWantedBy=multi-user.target\n")
    r = run(mir, "vkl")
    assert r.returncode == 1 and "[Install]" in r.stdout


def test_list_i_skript_menyayut_odni_stroki():
    """Лист руками (`stend-papi-sudo.md` § 5) и скрипт правят в юните одни и те же строки, HOME — ни тот ни другой."""
    lst = (KOREN / "infra/test-env/stend-papi-sudo.md").read_text(encoding="utf-8")
    sk = SKRIPT.read_text(encoding="utf-8")
    for t in (lst, sk):
        assert re.findall(r"s\|\^(\w+)=", t) == ["Description", "EnvironmentFile", "WorkingDirectory"]
    assert "ровно 3 строки" in lst and "stend-papi-ustanovka.sh" in lst


def test_vkl_povtor_bolshoj_env_app_ne_ronyaet_proverku(mir):
    """Z130 (prepush 25.12, test_vkl_povtor_app_gotov_ne_trogaet краснел случайно): лист идёт под `set -o pipefail`, а проверки имён в env app были
    `printf … | grep -q` — grep -q выходит на первом совпадении, printf ловит SIGPIPE, конвейер «не нашёл». На маленьком env это гонка (под нагрузкой),
    на большом (> 64 КБ, имена в начале) — всегда. Большой env app с именами в начале: повтор vkl app готовым признаёт и не пересоздаёт."""
    assert run(mir, "vkl").returncode == 0
    app = mir["st"] / "app-env"
    app.write_text(app.read_text() + "".join(f"FILLER_{i:05d}={'x' * 60}\n" for i in range(4000)))   # ≈ 270 КБ после нужных имён
    assert len(app.read_text()) > 200_000
    mir["log"].write_text("")
    r = run(mir, "vkl")
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr
    assert "stend.sh obnovit app" not in mir["log"].read_text()
    assert "ок: 4. в app PARTNER_API=1" in r.stdout and "ок: 4. в app есть TRIAL_OWN_KEY" in r.stdout
