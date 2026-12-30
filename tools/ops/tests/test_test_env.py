"""Z101 · план А (А1–А10): тестовый сайт на pakardev — `infra/test-env/` (compose `remlab-test`, rootless-Docker на диске, ворота личной ссылки, заглушки кадров,
сертификат с двумя IP, автообновление по digest). Диска `/mnt/test-sreda`, rootless-демона и sudo здесь нет — проверяется ВСЁ, что можно без них:
  • «стенд без смонтированного диска не стартует» — `check-mount.sh` (подставной findmnt: не точка / не ext4 / чужая метка / только чтение), юнит (RequiresMountsFor, ConditionPathIsMountPoint,
    проверка до запуска, всё на диске), `stend.sh` (без диска — отказ; Docker pakardev как сокет — отказ; тег вместо digest — отказ);
  • compose: проект, состав, нет draft/mesh-receiver, образ только по digest, сеть internal, порты только на двух адресах и вне запретных, лимиты ≤ 3,5 ГБ, журналы `local`, нет ключей;
  • «чужой клиент отказ», «нет платного трафика»: настоящий Caddy (образ `caddy:2.8-alpine`) с тестовым файлом из `caddy/Caddyfile.rem-lab`: без ссылки 403 на всё, ссылка → кука → адрес без ключа,
    срок, воркер по Bearer, заглушки кадров (нет записи → 404, а не платное), CSP `'self'`, токен не попадает в журнал;
  • сертификат: SAN = оба IP; • обновление: окно 01:10–05:10, монотонность, digest и платформа, три проверки, откат на прежний digest, один запуск за раз, ссылка без печати токена.
Без Docker/образа проверки с Caddy и compose пропускаются (SKIPPED — не «зелёный»; досчитать на pakardev).
Запуск: ~/venvs/ci-ops/bin/python -m pytest tools/ops/tests/test_test_env.py"""
from __future__ import annotations

import fcntl
import hashlib
import http.client
import importlib.util
import json
import os
import re
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parents[3]
TE = ROOT / "infra" / "test-env"
LONDON = ZoneInfo("Europe/London")
TOKEN = "Abcdefghijklmnopqrstuvwxyz012345"  # 32 знака — как выдаёт token_urlsafe(24)
SHA1 = "1" * 40
SHA2 = "2" * 40
SHA3 = "3" * 40
DIG = "sha256:" + "a" * 64


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


U = _load("test_env_update", "infra/test-env/test_env_update.py")
R = _load("test_env_render", "infra/test-env/render_caddyfile.py")
STAND = _load("rem_lab_stand_for_te", "tools/ops/rem_lab_stand.py")


def run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


PREPUSH = bool(os.environ.get("PREPUSH_NODB_LOG"))   # под prepush `docker` подменён стражем — проверку образа не зовём (иначе «проглотил отказ»)
DOCKER = bool(shutil.which("docker")) and not PREPUSH
# проверки состава compose идут ВСЕГДА (без docker); с настоящим Caddy — только где есть docker и образ (SKIPPED — не «зелёный»: досчитать на pakardev)
needs_caddy = pytest.mark.skipif(not DOCKER or STAND.docker_ready() is not None, reason="нет docker или образа caddy:2.8-alpine — досчитать на pakardev")


# ── А5: диск. check-mount.sh с подставным findmnt ─────────────────────────────────────────────────────────────────────────
def fake_findmnt(tmp: Path, line: str | None) -> dict:
    p = tmp / "findmnt"
    if line is None:
        p.write_text("#!/bin/sh\nexit 1\n")
    else:
        p.write_text(f"#!/bin/sh\necho '{line}'\n")
    p.chmod(0o755)
    return {**os.environ, "TEST_SREDA_FINDMNT": str(p)}


def mount_check(tmp_path, line):
    return run(["bash", str(TE / "check-mount.sh"), "/mnt/test-sreda"], env=fake_findmnt(tmp_path, line))


def test_disk_ok(tmp_path):
    r = mount_check(tmp_path, "/dev/sdc1 ext4 rw,noatime,nofail test-sreda")
    assert r.returncode == 0 and "диск стенда на месте" in r.stdout


@pytest.mark.parametrize("line,why", [
    (None, "НЕ СМОНТИРОВАН"),
    ("/dev/sda2 xfs rw,relatime test-sreda", "файловая система xfs"),
    ("/dev/sdb1 ext4 rw,relatime other", "метка «other»"),
    ("/dev/sdc1 ext4 ro,noatime test-sreda", "ТОЛЬКО ДЛЯ ЧТЕНИЯ"),
])
def test_disk_missing_or_wrong_stops(tmp_path, line, why):
    r = mount_check(tmp_path, line)
    assert r.returncode == 1 and why in r.stderr


def test_disk_real_findmnt_not_mounted_here():
    # на pakardev каталога `/mnt/test-sreda` как точки монтирования нет — настоящий findmnt обязан сказать «нет»
    if not shutil.which("findmnt"):
        pytest.skip("нет findmnt")
    if run(["findmnt", "-n", "-M", "/mnt/test-sreda"]).returncode == 0:
        pytest.skip("диск стенда уже смонтирован")
    r = run(["bash", str(TE / "check-mount.sh")])
    assert r.returncode == 1


def unit(name: str) -> dict[str, list[str]]:
    d: dict[str, list[str]] = {}
    for line in (TE / name).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith(("#", "[")) and "=" in line:
            k, v = line.split("=", 1)
            d.setdefault(k.strip(), []).append(v.strip())
    return d


def test_docker_unit_needs_disk_before_start():
    u = unit("remlab-test-docker.service")
    assert u["RequiresMountsFor"] == ["/mnt/test-sreda"]
    assert u["ConditionPathIsMountPoint"] == ["/mnt/test-sreda"]
    pre = u["ExecStartPre"]
    assert pre[0].startswith("+") and "check-mount.sh" in pre[0] and pre[0].endswith("/mnt/test-sreda"), "проверка диска — первой, от root, ДО запуска"
    assert u["User"] == ["remlab-test"]
    assert u["MemoryMax"] == ["3500M"] and u["CPUQuota"] == ["200%"] and u["MemorySwapMax"] == ["0"]
    assert "memory" in u["Delegate"][0]


def test_docker_unit_everything_on_disk_and_not_pakardev_docker():
    text = (TE / "remlab-test-docker.service").read_text(encoding="utf-8")
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    u = unit("remlab-test-docker.service")
    start = u["ExecStart"][0]
    assert "--data-root /mnt/test-sreda/docker" in start and "unix:///mnt/test-sreda/run/docker.sock" in start and "--exec-root /mnt/test-sreda/" in start
    for var in ("HOME", "XDG_RUNTIME_DIR", "TMPDIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        assert re.search(rf"Environment={var}=/mnt/test-sreda/", code), f"{var} не на диске стенда"
    assert "/var/lib/docker" not in code and "/var/run/docker.sock" not in code, "Docker pakardev стенд не трогает"
    assert "ReadWritePaths=/mnt/test-sreda" in code


def test_update_and_stop_units():
    up = unit("remlab-test-update.service")
    assert up["RequiresMountsFor"] == ["/mnt/test-sreda"] and up["User"] == ["remlab-test"] and up["Type"] == ["oneshot"]
    assert "test_env_update.py" in up["ExecStart"][0]
    tm = unit("remlab-test-update.timer")
    assert tm["OnUnitInactiveSec"] == ["5min"], "А7: раз в 5 минут"
    st = unit("remlab-test-stop.timer")
    assert st["OnCalendar"] == ["*-*-* 01:05:00 Europe/London"], "А8: до ночных работ 01:10"
    assert "stend.sh stop" in unit("remlab-test-stop.service")["ExecStart"][0]
    if shutil.which("systemd-analyze"):
        r = run(["systemd-analyze", "calendar", "--iterations=1", st["OnCalendar"][0]])
        assert r.returncode == 0, r.stderr


def test_start_unit_and_timer_after_night_window():
    """25.12: после ночной остановки (stop 01:05) стенд поднимает remlab-test-start.timer — сразу после окна 01:10–05:10 по Лондону.
    Раньше его не поднимал никто: update остановленный стенд не поднимает, а stend.sh zapusk в окне отказывает сам."""
    tm = unit("remlab-test-start.timer")
    m = re.fullmatch(r"\*-\*-\* (\d\d):(\d\d):00 Europe/London", tm["OnCalendar"][0])
    assert m, tm["OnCalendar"]
    h, mi = int(m[1]), int(m[2])
    assert not U.v_okne(lon(h, mi)), "подъём внутри окна ночных работ — zapusk откажет"
    assert (5, 10) <= (h, mi) <= (7, 0), "подъём — сразу после окна, не позже утра владельца"
    st = unit("remlab-test-stop.timer")["OnCalendar"][0]
    assert (h, mi) > (int(st.split()[1].split(":")[0]), int(st.split()[1].split(":")[1])), "подъём позже остановки"
    assert tm["WantedBy"] == ["timers.target"]
    sv, sp = unit("remlab-test-start.service"), unit("remlab-test-stop.service")
    for k in ("Type", "User", "Group", "RequiresMountsFor", "ConditionPathIsMountPoint"):
        assert sv[k] == sp[k], k
    assert set(sp["Environment"]) <= set(sv["Environment"]), "окружение — как у remlab-test-stop.service"
    assert sv["ExecStart"] == [sp["ExecStart"][0].replace("stend.sh stop", "stend.sh zapusk")] and sv["ExecStart"][0].endswith("stend.sh zapusk")
    assert "remlab-test-docker.service" in sv["After"][0], "демон стенда должен быть поднят"
    if shutil.which("systemd-analyze"):
        r = run(["systemd-analyze", "calendar", "--iterations=1", tm["OnCalendar"][0]])
        assert r.returncode == 0, r.stderr
    # Z177 (29.12): мост бота кабинета ходит за стендом — поднимается после подъёма, гасится при остановке; «-» (нет моста — не беда), «+» (от root: юнит системный)
    assert sv["ExecStartPost"] == ["-+/usr/bin/systemctl start remlab-stend-lk-most.service"], sv.get("ExecStartPost")
    assert sp["ExecStartPost"] == ["-+/usr/bin/systemctl stop remlab-stend-lk-most.service"], sp.get("ExecStartPost")
    readme = (TE / "README.md").read_text(encoding="utf-8")
    assert "remlab-test-start.{service,timer}" in readme and "remlab-test-start.timer" in readme.split("## Подготовка", 1)[1], "док установки не знает про подъём"


# ── stend.sh: отказы ──────────────────────────────────────────────────────────────────────────────────────────────────────
def stend(tmp_path, cmd, env_extra=None, line="/dev/sdc1 ext4 rw,noatime test-sreda", sock=True, image=f"ghcr.io/o/remlab-app@{DIG}"):
    sreda = tmp_path / "sreda"
    (sreda / "stend" / "certs").mkdir(parents=True, exist_ok=True)
    (sreda / "run").mkdir(parents=True, exist_ok=True)
    (sreda / "stend" / "certs" / "cert.pem").write_text("x")
    envf = sreda / "stend" / "stend.env"
    envf.write_text(f"REMLAB_IMAGE={image}\nAPP_VERSION={SHA1}\nPOSTGRES_PASSWORD=p\nTEST_ACCESS_TOKEN={TOKEN}\nTEST_ACCESS_EXPIRES=9999999999\n")
    s = None
    if sock:
        s = socket.socket(socket.AF_UNIX)
        # путь сокета ≤ 107 знаков: сокет — в коротком каталоге
        short = Path(tempfile.mkdtemp(prefix="te-"))
        sp = short / "d.sock"
        s.bind(str(sp))
        (sreda / "run" / "docker.sock").symlink_to(sp)
    env = {**fake_findmnt(tmp_path, line), "TEST_SREDA": str(sreda), "TEST_ENV_DIR": str(sreda / "stend"), "TEST_ENV_IGNORE_WINDOW": "1", **(env_extra or {})}
    try:
        return run(["bash", str(TE / "stend.sh"), *cmd.split()], env=env)
    finally:
        if s:
            s.close()


def test_stend_no_disk_refuses(tmp_path):
    r = stend(tmp_path, "zapusk", line=None)
    assert r.returncode == 1 and "диск стенда не смонтирован" in r.stderr


def test_stend_no_daemon_socket_refuses(tmp_path):
    r = stend(tmp_path, "zapusk", sock=False)
    assert r.returncode == 1 and "нет сокета стенда" in r.stderr


def test_stend_pakardev_docker_socket_refused(tmp_path):
    r = stend(tmp_path, "zapusk", env_extra={"TEST_DOCKER_SOCK": "/var/run/docker.sock"})
    assert r.returncode == 1 and ("нет сокета стенда" in r.stderr or "не стенда" in r.stderr)


def test_stend_tag_instead_of_digest_refused(tmp_path):
    r = stend(tmp_path, "zapusk", image="ghcr.io/o/remlab-app:" + SHA1)
    assert r.returncode == 1 and "только по digest" in r.stderr


def test_stend_foreign_image_refused(tmp_path):
    r = stend(tmp_path, "zapusk", image=f"evil.example/x@{DIG}")
    assert r.returncode == 1 and "не образ remlab-app" in r.stderr


def test_stend_obnovit_tag_refused(tmp_path):
    r = stend(tmp_path, "obnovit app", image="ghcr.io/o/remlab-app:latest")
    assert r.returncode == 1 and "только по digest" in r.stderr



def test_stend_obnovit_caddy_force_recreate(tmp_path):
    # Caddyfile смонтирован файлом: без --force-recreate compose не пересоздаёт caddy при смене только его содержимого (Z101 23.12)
    fb = tmp_path / "fakebin"
    fb.mkdir()
    log = tmp_path / "docker.log"
    (fb / "docker").write_text(f'#!/bin/sh\necho "$*" >> {log}\n')
    (fb / "docker").chmod(0o755)
    r = stend(tmp_path, "obnovit app caddy", env_extra={"PATH": f"{fb}:{os.environ['PATH']}"})
    assert r.returncode == 0, r.stderr
    calls = [ln.split(" --env-file ")[1].split(" ", 1)[1] for ln in log.read_text().splitlines()]
    assert calls == ["up -d --no-deps app", "up -d --no-deps --force-recreate caddy"], calls


# ── Z87 (27.12): zapusk поднимает воркеры стенда после health 200, stop гасит, status показывает ───────────────────────────────────────────
# Случай 26.12 21:42: `systemctl stop remlab-test-docker` погасил remlab-stend-worker/-papi (PartOf), `stend.sh zapusk` поднял контейнеры, а воркер остался
# выключенным — очередь /try никто не брал. Подставные docker и systemctl (журнал вызовов в файле), настоящий stend.sh.
def _vorkery_sreda(tmp_path, ustanovleny=("remlab-stend-worker", "remlab-stend-papi"), aktivny=(), prava=True, zdorov_posle=0):
    """zdorov_posle=N: первые N вызовов `exec` (health) падают, дальше 200; 999 — не здоров никогда."""
    fb = tmp_path / "fakebin"
    fb.mkdir()
    log, units, active, schet, prava_f = (tmp_path / "vyzovy.log", tmp_path / "units", tmp_path / "active", tmp_path / "schet", tmp_path / "prava")
    units.write_text("".join(u + "\n" for u in ustanovleny))
    active.write_text("".join(u + "\n" for u in aktivny))
    schet.write_text("0")
    if prava:
        prava_f.write_text("1")
    (fb / "docker").write_text(
        f"""#!/bin/sh
echo "docker $*" >> {log}
case " $* " in *" exec "*) n=$(cat {schet}); echo $((n+1)) > {schet}; [ "$n" -ge {zdorov_posle} ] && exit 0 || exit 1;; esac
exit 0
""")
    (fb / "systemctl").write_text(
        f"""#!/bin/sh
echo "systemctl $*" >> {log}
case "$1" in
  cat) u="${{2%.service}}"; grep -qx "$u" {units};;
  is-active) q=0; [ "$2" = --quiet ] && q=1 && u="$3" || u="$2"
    if grep -qx "$u" {active}; then [ $q = 1 ] || echo active; exit 0; else [ $q = 1 ] || echo inactive; exit 3; fi;;
  --no-ask-password) [ -f {prava_f} ] || exit 1
    if [ "$2" = start ]; then echo "$3" >> {active}; else grep -vx "$3" {active} > {active}.n; mv {active}.n {active}; fi;;
  *) exit 2;;
esac
""")
    for f in ("docker", "systemctl"):
        (fb / f).chmod(0o755)
    return {"PATH": f"{fb}:{os.environ['PATH']}", "STEND_ZDOROVE_PAUZA": "0", "STEND_ZDOROVE_S": "0" if zdorov_posle >= 999 else "50"}, log


def _vyzovy(log):
    return log.read_text().splitlines() if log.exists() else []


def test_stend_zapusk_podnimaet_vorkery_posle_health(tmp_path):
    env, log = _vorkery_sreda(tmp_path)
    r = stend(tmp_path, "zapusk", env_extra=env)
    assert r.returncode == 0, r.stderr
    v = _vyzovy(log)
    up = next(i for i, x in enumerate(v) if "up -d --remove-orphans" in x)
    health = next(i for i, x in enumerate(v) if " exec " in x and "api/health" in x)
    st_w = v.index("systemctl --no-ask-password start remlab-stend-worker")
    st_p = v.index("systemctl --no-ask-password start remlab-stend-papi")
    assert up < health < st_w < st_p, v
    assert "воркер remlab-stend-worker: запущен" in r.stdout and "воркер remlab-stend-papi: запущен" in r.stdout


def test_stend_zapusk_zhdet_health_prezhde_chem_vorkery(tmp_path):
    env, log = _vorkery_sreda(tmp_path, zdorov_posle=3)           # первые 3 проверки — не здоров
    r = stend(tmp_path, "zapusk", env_extra=env)
    v = _vyzovy(log)
    assert r.returncode == 0 and sum(1 for x in v if " exec " in x) == 4, v
    assert max(i for i, x in enumerate(v) if " exec " in x) < v.index("systemctl --no-ask-password start remlab-stend-worker")


def test_stend_zapusk_ne_zdorov_vorkery_ne_podnimaet(tmp_path):
    env, log = _vorkery_sreda(tmp_path, zdorov_posle=999)
    r = stend(tmp_path, "zapusk", env_extra=env)
    assert r.returncode == 0                                       # стенд поднят как раньше, код не меняем
    assert not [x for x in _vyzovy(log) if "start" in x and "systemctl" in x]
    assert "❗ воркеры стенда НЕ подняты" in r.stderr and "sudo systemctl start remlab-stend-worker remlab-stend-papi" in r.stderr


def test_stend_zapusk_yunita_net_propusk_i_uzhe_rabotaet(tmp_path):
    env, log = _vorkery_sreda(tmp_path, ustanovleny=("remlab-stend-worker",), aktivny=("remlab-stend-worker",))
    r = stend(tmp_path, "zapusk", env_extra=env)
    assert r.returncode == 0, r.stderr
    assert "воркер remlab-stend-worker: уже работает" in r.stdout and "воркер remlab-stend-papi: юнита нет — пропуск" in r.stdout
    assert not [x for x in _vyzovy(log) if "systemctl --no-ask-password" in x]


def test_stend_zapusk_bez_prav_pechataet_komandu_root_i_kod_nol(tmp_path):
    env, log = _vorkery_sreda(tmp_path, prava=False)
    r = stend(tmp_path, "zapusk", env_extra=env)
    assert r.returncode == 0
    assert "❗ воркер remlab-stend-worker НЕ запущен" in r.stderr and "sudo systemctl start remlab-stend-worker" in r.stderr
    assert "стенд запущен" in r.stdout


def test_stend_stop_gasit_vorkery_do_kontejnerov(tmp_path):
    env, log = _vorkery_sreda(tmp_path, aktivny=("remlab-stend-worker", "remlab-stend-papi"))
    r = stend(tmp_path, "stop", env_extra=env)
    assert r.returncode == 0, r.stderr
    v = _vyzovy(log)
    assert v.index("systemctl --no-ask-password stop remlab-stend-worker") < v.index("systemctl --no-ask-password stop remlab-stend-papi") < next(i for i, x in enumerate(v) if x.endswith(" stop"))
    assert "воркер remlab-stend-worker: остановлен" in r.stdout


def test_stend_stop_bez_prav_kontejnery_vse_ravno_ostanovleny(tmp_path):
    env, log = _vorkery_sreda(tmp_path, aktivny=("remlab-stend-worker",), prava=False)
    r = stend(tmp_path, "stop", env_extra=env)
    assert r.returncode == 0 and "❗ воркер remlab-stend-worker НЕ остановлен" in r.stderr
    assert any(x.endswith(" stop") and x.startswith("docker compose") for x in _vyzovy(log))


def test_stend_status_pokazyvaet_vorkery_strokoj(tmp_path):
    env, log = _vorkery_sreda(tmp_path, ustanovleny=("remlab-stend-worker",), aktivny=("remlab-stend-worker",))
    r = stend(tmp_path, "status", env_extra=env)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == "воркеры стенда: remlab-stend-worker=active remlab-stend-papi=нет-юнита", r.stdout


# ── А1/А2/А4/А5/А8: compose ───────────────────────────────────────────────────────────────────────────────────────────────
ENV = {"REMLAB_IMAGE": f"ghcr.io/o/remlab-app@{DIG}", "APP_VERSION": SHA1, "POSTGRES_PASSWORD": "x", "TEST_ACCESS_TOKEN": TOKEN, "TEST_ACCESS_EXPIRES": "9999999999", "AI_PROVIDER": "gateway", "EXTRACT_MODEL": "m"}
FORBID_PORTS = [*range(3001, 3011), 8600, 8791, 5433, *range(18700, 18800)]
SECRET_ENV = re.compile(r"(GEMINI|VERCEL|OPENAI|ANTHROPIC|YOOKASSA|LEADS_|MANAGER_TG|TRIAL_OWN_KEY|TRIAL_WORKER_TOKEN$|MESH_REVIEW|INTERNAL_API|PARSE_PROXY|SMTP|BOT_TOKEN|POSTHOG|METRIKA)", re.I)


_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?)([-?])([^}]*))?\}")
_SIZE = {"b": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}


class _ComposeError(Exception):
    pass


def _interp(v, env):
    """Подстановка `${VAR}`, `${VAR:-…}`, `${VAR:?…}` (пустое = не задано) и `${VAR-…}`, `${VAR?…}` (пустое — задано) как в compose."""
    if isinstance(v, str):
        def sub(m):
            name, dvoet, op, arg = m.groups()
            val = env.get(name, "")
            if val or (op and not dvoet and name in env):
                return val
            if op == "-":
                return arg
            if op == "?":
                raise _ComposeError(f"required variable {name} is missing a value: {arg}")
            return ""
        return _VAR.sub(sub, v)
    if isinstance(v, list):
        return [_interp(x, env) for x in v]
    if isinstance(v, dict):
        return {k: _interp(x, env) for k, x in v.items()}
    return v


def _normalize(c):
    """Как `docker compose config --format json` для того, что проверяют тесты: порты → словари, env → словарь, лимит памяти → байты, сети → словарь."""
    for s in c["services"].values():
        s["ports"] = [dict(zip(("host_ip", "published", "target"), p.split(":")), mode="ingress") for p in s.get("ports", [])]
        if isinstance(s.get("environment"), list):
            s["environment"] = dict(e.split("=", 1) for e in s["environment"])
        if isinstance(s.get("networks"), list):
            s["networks"] = {n: None for n in s["networks"]}
        ml = str(s.get("mem_limit", "")).lower()
        if ml:
            s["mem_limit"] = str(int(re.fullmatch(r"(\d+)([bkmg])", ml).group(1)) * _SIZE[re.fullmatch(r"(\d+)([bkmg])", ml).group(2)])
        if isinstance(s.get("depends_on"), list):
            s["depends_on"] = {n: {"condition": "service_started"} for n in s["depends_on"]}
    return c


class _Res:
    def __init__(self, returncode, stderr="", data=None):
        self.returncode, self.stderr, self.data = returncode, stderr, data


def compose_config(env=None, expect_ok=True):
    """compose.yml разбирается здесь же (yaml + подстановки), БЕЗ вызова docker: prepush подменяет docker стражем «тест полез в живую базу DEV» (22.12)."""
    import yaml
    e = {k: v for k, v in os.environ.items() if k not in ENV and not k.startswith(("TEST_", "REMLAB_"))}
    e.update(env if env is not None else ENV)
    try:
        c = _normalize(_interp(yaml.safe_load((TE / "compose.yml").read_text(encoding="utf-8")), e))
        r = _Res(0, data=c)
    except _ComposeError as x:
        r = _Res(1, stderr=str(x))
    if expect_ok:
        assert r.returncode == 0, r.stderr
        return r.data
    return r


def test_compose_project_and_services():
    c = compose_config()
    assert c["name"] == "remlab-test"
    assert set(c["services"]) == {"caddy", "app", "db", "imagor", "traces-init"}, "А1: без remlab-draft и mesh-receiver"
    for s in c["services"].values():
        assert "container_name" not in s, "имена контейнеров — проектные: чужие (remlab-app/remlab-db прода) не затрагиваем"
        assert "privileged" not in s and s.get("network_mode") != "host"


def test_compose_image_only_by_digest_and_required_env():
    r = compose_config(env={k: v for k, v in ENV.items() if k != "REMLAB_IMAGE"}, expect_ok=False)
    assert r.returncode != 0 and "digest" in r.stderr
    for miss in ("APP_VERSION", "POSTGRES_PASSWORD", "TEST_ACCESS_TOKEN", "TEST_ACCESS_EXPIRES", "AI_PROVIDER", "EXTRACT_MODEL"):
        assert compose_config(env={k: v for k, v in ENV.items() if k != miss}, expect_ok=False).returncode != 0, miss
    pusto = compose_config(env={**ENV, "AI_PROVIDER": "", "EXTRACT_MODEL": ""})   # пустое значение (как на проде) — можно, нельзя только без имени
    assert pusto["services"]["app"]["environment"]["AI_PROVIDER"] == "" and pusto["services"]["app"]["environment"]["EXTRACT_MODEL"] == ""
    assert "@sha256:" in compose_config()["services"]["app"]["image"]


def test_compose_networks_closed_and_port_only_zerotier_address():
    c = compose_config()
    assert c["networks"]["internal"]["internal"] is True
    assert c["networks"]["front"]["driver_opts"]["com.docker.network.bridge.enable_ip_masquerade"] == "false"
    for n, s in c["services"].items():
        nets = set(s["networks"])
        assert nets <= {"internal", "front"}, n
        if n != "caddy":
            assert nets == {"internal"} and not s.get("ports"), f"{n}: наружу только Caddy"
    ports = c["services"]["caddy"]["ports"]
    assert {(p["host_ip"], int(p["published"])) for p in ports} == {("192.168.0.44", 8443)}  # главный — LAN (владелец TG 4690); второй адрес того же порта в rootless конфликтует
    assert all(int(p["published"]) not in FORBID_PORTS for p in ports)


def test_compose_limits_logging_and_dependencies():
    c = compose_config()
    mem = {"caddy": 130, "app": 1024, "db": 1024, "imagor": 256}
    total = 0
    for n, mb in mem.items():
        got = int(c["services"][n]["mem_limit"])
        assert got <= mb * 1024 * 1024 + 1, f"{n}: лимит памяти {got}"
        total += got
    assert total <= 3500 * 1024 * 1024, "А5: в сумме не больше 3,5 ГБ на среду"
    for n, s in c["services"].items():
        assert s["logging"]["driver"] == "local" and "max-size" in s["logging"]["options"], f"{n}: журнал — local с ротацией, не json-file"
    app = c["services"]["app"]
    assert app["depends_on"]["db"]["condition"] == "service_healthy" and app["depends_on"]["traces-init"]["condition"] == "service_completed_successfully"
    assert "healthcheck" in c["services"]["db"] and "healthcheck" in app
    assert c["services"]["caddy"]["depends_on"]["app"]["condition"] == "service_healthy"
    assert "remlab-app" in app["networks"]["internal"]["aliases"], "тот же Caddyfile: адрес `remlab-app:3000`"


def test_compose_no_keys_no_payments_public_urls_with_port():
    c = compose_config()
    env = c["services"]["app"]["environment"]
    bad = [k for k in env if SECRET_ENV.search(k) and k not in ("TRIAL_WORKER_TOKENS", "TRIAL_OWN_KEY", "INTERNAL_API_TOKEN")]
    assert not bad, f"в окружении стенда не должно быть ключей/платного: {bad}"
    # TRIAL_OWN_KEY (Z120, директор 24.12) — СВОЙ ключ владельца стенда для входа в «Админ» и кабинет: только из stend.env, по умолчанию пусто
    assert compose_config({**ENV, "TRIAL_OWN_KEY": ""})["services"]["app"]["environment"]["TRIAL_OWN_KEY"] == ""
    assert compose_config({**ENV, "TRIAL_OWN_KEY": "s" * 48})["services"]["app"]["environment"]["TRIAL_OWN_KEY"] == "s" * 48
    # INTERNAL_API_TOKEN (Z130) — зовёт доставку сообщений партнёрам на стенде, где нет таймера сигналов: по умолчанию ПУСТО (закрыто, как было), токен кладёт в stend.env лист
    # sudo-z130-vebhuk-stenda.sh на время проверки и убирает откатом
    assert compose_config({**ENV})["services"]["app"]["environment"]["INTERNAL_API_TOKEN"] == ""
    assert compose_config({**ENV, "INTERNAL_API_TOKEN": "t" * 40})["services"]["app"]["environment"]["INTERNAL_API_TOKEN"] == "t" * 40
    # PARTNER_WEBHOOK_INTERNAL_ALLOW и NODE_EXTRA_CA_CERTS (Z130) — по умолчанию пусто: на стенде без листа поведение как на проде
    e = compose_config({**ENV})["services"]["app"]["environment"]
    assert e["PARTNER_WEBHOOK_INTERNAL_ALLOW"] == "" and e["NODE_EXTRA_CA_CERTS"] == ""
    assert env["APP_URL"] == env["TRACE_PUBLIC_BASE_URL"] == "https://192.168.0.44:8443", "А6: публичные адреса — стенд с портом"
    assert env["PAID_DAILY_CAP_PARSE"] == "1" and env["PAID_DAILY_CAP_GEN"] == "1"
    assert env["TRIAL_WORKER_SINGLE"] == "1" and env["TRIAL_READER"] == "etazhi"
    for n, s in c["services"].items():
        assert "env_file" not in s, f"{n}: общий env_file прода сюда не подключаем"
    assert "/opt/remlab" not in json.dumps(c), "боевые каталоги прода в стенде не нужны"


def test_compose_text_has_no_draft_mesh_or_prod_paths():
    code = "\n".join(l for l in (TE / "compose.yml").read_text(encoding="utf-8").splitlines() if not l.lstrip().startswith("#"))
    assert not re.search(r"^\s+(draft|mesh-receiver):", code, re.M)
    assert "json-file" not in code and "/var/lib/docker" not in code and "remlab-net" not in code


# ── А6: сертификат ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_cert_has_both_ips(tmp_path):
    r = run(["bash", str(TE / "gen-cert.sh"), str(tmp_path / "c")])
    assert r.returncode == 0, r.stderr
    san = run(["openssl", "x509", "-in", str(tmp_path / "c" / "cert.pem"), "-noout", "-ext", "subjectAltName"]).stdout
    assert "IP Address:10.129.102.85" in san and "IP Address:192.168.0.44" in san
    key = tmp_path / "c" / "key.pem"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600, "ключ — только владельцу"
    assert "PRIVATE KEY" not in r.stdout + r.stderr, "ключ не печатается"
    end = run(["openssl", "x509", "-in", str(tmp_path / "c" / "cert.pem"), "-noout", "-enddate"]).stdout
    assert "notAfter" in end


def test_cert_rejects_non_ip(tmp_path):
    assert run(["bash", str(TE / "gen-cert.sh"), str(tmp_path / "c"), "evil.example"]).returncode == 2


# ── А11: сертификат стенда — свой УЦ, проба без замены, обновление по сроку (владелец TG 4525) ──────────────────────────────
def _fp(p: Path) -> str:
    return run(["openssl", "x509", "-in", str(p), "-noout", "-fingerprint", "-sha256"]).stdout


def test_cert_signed_by_stand_ca_chain_in_cert(tmp_path):
    c = tmp_path / "c"
    assert run(["bash", str(TE / "gen-cert.sh"), str(c)]).returncode == 0
    assert (c / "ca.pem").exists() and stat.S_IMODE((c / "ca" / "ca.key").stat().st_mode) == 0o600
    assert stat.S_IMODE((c / "ca").stat().st_mode) == 0o700
    assert (c / "cert.pem").read_text().count("BEGIN CERTIFICATE") == 2, "cert.pem = сайт + УЦ: сторож срока видит и срок УЦ"
    v = run(["openssl", "verify", "-CAfile", str(c / "ca.pem"), str(c / "proba" / "leaf.pem")])
    assert v.returncode == 0, v.stdout + v.stderr
    ca1 = _fp(c / "ca.pem")
    assert run(["bash", str(TE / "gen-cert.sh"), str(c)]).returncode == 0
    assert _fp(c / "ca.pem") == ca1, "повторный выпуск — тот же УЦ: владелец доверяет ему один раз"


def test_cert_proba_does_not_replace(tmp_path):
    c = tmp_path / "c"
    assert run(["bash", str(TE / "gen-cert.sh"), str(c)]).returncode == 0
    before = (c / "cert.pem").read_bytes(), (c / "key.pem").read_bytes()
    r = run(["bash", str(TE / "gen-cert.sh"), "--proba", str(c)])
    assert r.returncode == 0 and "рабочий сертификат не менялся" in r.stdout, r.stderr
    assert ((c / "cert.pem").read_bytes(), (c / "key.pem").read_bytes()) == before
    assert "PRIVATE KEY" not in r.stdout + r.stderr


def test_cert_proba_without_ca_refuses(tmp_path):
    r = run(["bash", str(TE / "gen-cert.sh"), "--proba", str(tmp_path / "c")])
    assert r.returncode == 1 and "нет УЦ" in r.stderr


def test_cert_obnovit_only_when_due(tmp_path):
    c = tmp_path / "c"
    assert run(["bash", str(TE / "gen-cert.sh"), str(c)]).returncode == 0
    fp = _fp(c / "cert.pem")
    r = run(["bash", str(TE / "gen-cert.sh"), "--obnovit", str(c)])
    assert r.returncode == 0 and "не нужно" in r.stdout and _fp(c / "cert.pem") == fp, "30 дн. ≥ порога 20 — не трогаем"
    r = run(["bash", str(TE / "gen-cert.sh"), "--obnovit", str(c)], env={**os.environ, "CERT_RENEW_DAYS": "40"})
    assert r.returncode == 0 and "обновлён" in r.stdout, r.stderr
    assert _fp(c / "cert.pem") != fp
    pub_c = run(["openssl", "x509", "-in", str(c / "cert.pem"), "-noout", "-pubkey"]).stdout
    pub_k = run(["openssl", "pkey", "-in", str(c / "key.pem"), "-pubout"]).stdout
    assert pub_c == pub_k, "после замены ключ и сертификат — пара"


def test_cert_obnovit_failed_proba_keeps_working_cert(tmp_path):
    c = tmp_path / "c"
    assert run(["bash", str(TE / "gen-cert.sh"), str(c)]).returncode == 0
    before = (c / "cert.pem").read_bytes()
    # УЦ испорчен (ключ от другого УЦ) — проба падает на сверке цепочки, рабочий сертификат остаётся
    other = tmp_path / "o"
    assert run(["bash", str(TE / "gen-cert.sh"), str(other)]).returncode == 0
    (c / "ca" / "ca.key").write_bytes((other / "ca" / "ca.key").read_bytes())
    r = run(["bash", str(TE / "gen-cert.sh"), "--obnovit", str(c)], env={**os.environ, "CERT_RENEW_DAYS": "40"})
    assert r.returncode == 1 and (c / "cert.pem").read_bytes() == before, r.stdout + r.stderr


def test_cert_ca_expiring_exit_4(tmp_path):
    c = tmp_path / "c"
    assert run(["bash", str(TE / "gen-cert.sh"), str(c)], env={**os.environ, "CA_DAYS": "30"}).returncode == 0
    r = run(["bash", str(TE / "gen-cert.sh"), "--proba", str(c)])
    assert r.returncode == 4 and "УЦ стенда кончается" in r.stderr


def test_cert_unit_and_timer():
    u = unit("remlab-test-cert.service")
    assert u["RequiresMountsFor"] == ["/mnt/test-sreda"] and u["User"] == ["remlab-test"] and u["Type"] == ["oneshot"]
    assert "gen-cert.sh --proba /mnt/test-sreda/stend/certs" in u["ExecStart"][0], "сначала пробный выпуск без замены"
    assert u["ExecStart"][1].endswith("stend.sh sertifikat")
    tm = unit("remlab-test-cert.timer")
    assert tm["OnCalendar"] == ["*-*-* 06:20:00 Europe/London"] and tm["Persistent"] == ["true"]
    if shutil.which("systemd-analyze"):
        r = run(["systemd-analyze", "calendar", "--iterations=1", tm["OnCalendar"][0]])
        assert r.returncode == 0, r.stderr


def test_stend_sertifikat_works_without_daemon(tmp_path):
    sreda = tmp_path / "sreda"
    r = stend(tmp_path, "sertifikat", sock=False)
    assert r.returncode == 1 and "нет УЦ" in r.stderr, "сертификат-заглушка без УЦ: сначала gen-cert.sh <каталог>"
    certs = sreda / "stend" / "certs"
    (certs / "cert.pem").unlink()
    assert run(["bash", str(TE / "gen-cert.sh"), str(certs)]).returncode == 0
    r = stend(tmp_path, "sertifikat", sock=False, env_extra={"CERT_RENEW_DAYS": "40"})
    assert r.returncode == 0 and "обновлён" in r.stdout and "caddy" not in r.stdout, r.stderr


def test_stend_sertifikat_no_disk_refuses(tmp_path):
    r = stend(tmp_path, "sertifikat", line=None)
    assert r.returncode == 1 and "диск стенда не смонтирован" in r.stderr


# ── Caddy: тестовый файл ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_render_is_prod_file_plus_declared_changes():
    text = R.render()
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert "draft:" not in code and "mesh-receiver" not in code, "ни draft, ни mesh-receiver в тестовом файле"
    assert "import draft_stub" in code and "(draft_stub)" in code
    assert "https://192.168.0.44:8443, https://10.129.102.85:8443 {" in code and "tls /certs/cert.pem /certs/key.pem" in code
    assert "acme_ca" not in code and "admin off" in code
    assert "connect-src 'self' blob: data:" in code and "img-src 'self' data: blob:" in code
    assert not re.search(r"(connect|img)-src[^;\"]*https?:", code), "в CSP нет чужих хостов"
    # боевые обработчики основного имени на месте (тот же файл): страницы /try, вебхуков на основном имени нет
    prod = (ROOT / "caddy" / "Caddyfile.rem-lab").read_text(encoding="utf-8")
    block = prod[prod.index("\nrem-lab.online {"):]
    block = block[: block.index("\n}\n")]
    for line in re.findall(r"^\t(?:import (site_\w+)|@(\w+) )", block, re.M):
        name = next(x for x in line if x)
        assert name in code, f"из блока основного имени пропало «{name}»"
    assert "site_webhooks" not in block and "site_webhooks" not in text.split("https://192.168.0.44")[1]


def test_render_secrets_not_inlined():
    assert TOKEN not in R.render() and "{$TEST_ACCESS_TOKEN}" in R.render()


KADRY_ID = 'AbCdEfGhIjKlMnOpQrStUv'


class TlsCaddy:
    """Настоящий Caddy (host-сеть) с тестовым файлом, свой сертификат и подставной app."""

    def __init__(self, tmp: Path, expires: int = 9999999999, token: str = TOKEN, adres: str | None = None, ip: tuple = ("127.0.0.1", "10.129.102.85", "192.168.0.44"), gate: str = "on"):
        self.tmp = tmp
        self.name = f"te-caddy-{uuid.uuid4().hex[:8]}"
        self.port = STAND.free_port()
        self.kport = STAND.free_port()      # Z183: блок статуса тура (8099 на pakardev занят настоящей службой кадров)
        self.app = STAND.service("app")
        (tmp / "kadry").mkdir()
        (tmp / "kadry" / f"{KADRY_ID}.json").write_text('{"total":2,"ready":1,"rooms":[]}')
        (tmp / "kadry" / "sekret.json").write_text("SEKRET-KADRY")
        (tmp / "stubs" / "GET" / "api").mkdir(parents=True)
        (tmp / "stubs" / "POST" / "api" / "render").mkdir(parents=True)
        (tmp / "stubs" / "GET" / "api" / "job.json").write_text('{"status":"done","zapis":true}')
        (tmp / "stubs" / "POST" / "api" / "render" / "frame.json").write_text('{"frame":"zapis"}')
        # папки старого Try (Z183) и чужая папка рядом: стенд отдаёт только две первые
        for papka, metka in (('try-pokaz', 'STARYJ-POKAZ'), ('try-klassifajdy', 'STARYJ-KLASSIFAJDY'), ('drugaya', 'SEKRET-DRUGOJ-PAPKI')):
            (tmp / 'test' / papka).mkdir(parents=True)
            (tmp / 'test' / papka / 'index.html').write_text(f'<html>{metka}</html>')
        (tmp / 'test' / 'try-pokaz' / 'pokaz.json').write_text('{"ok":1}')
        (tmp / 'test' / 'etazhi-sotnya-a6' / 'dimg').mkdir(parents=True)
        (tmp / 'test' / 'etazhi-sotnya-a6' / 'dimg' / 'a.jpg').write_text('DIMG-OK')
        (tmp / 'test' / 'etazhi-sotnya-a6' / 'sekret.json').write_text('SEKRET-A6')
        assert run(["bash", str(TE / "gen-cert.sh"), str(tmp / "certs"), *ip]).returncode == 0
        for p in (tmp / "certs").iterdir():
            # внутри контейнера Caddy читает от другого uid; ТОЛЬКО файлам: каталоги ca/ и proba/ с 0644 теряли `x` — в них не зайти и не удалить (24.12)
            p.chmod(0o644 if p.is_file() else 0o755)
        conf = R.render([f"https://{adres or '127.0.0.1'}:{self.port}"], gate=gate, kadry_port=self.kport)
        conf = conf.replace("remlab-app:3000", f"127.0.0.1:{self.app.server_port}")
        (tmp / "Caddyfile").write_text(conf)
        self.token, self.expires = token, expires
        ctx = ssl.create_default_context(cafile=str(tmp / "certs" / "cert.pem"))
        self.ctx = ctx

    def start(self):
        t = self.tmp
        r = run(["docker", "run", "-d", "--rm", "--name", self.name, "--network", "host", "-e", f"TEST_ACCESS_TOKEN={self.token}", "-e", f"TEST_ACCESS_EXPIRES={self.expires}",
                 "-v", f"{t}/Caddyfile:/etc/caddy/Caddyfile:ro", "-v", f"{t}/certs:/certs:ro", "-v", f"{t}/stubs:/srv/stubs:ro", "-v", f"{t}/test:/srv/test:ro", "-v", f"{t}/kadry:/srv/kadry:ro", STAND.IMAGE,
                 "caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"])
        assert r.returncode == 0, r.stderr
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.3).close()
                return self
            except OSError:
                time.sleep(0.1)
        raise AssertionError("Caddy не поднялся: " + run(["docker", "logs", self.name]).stderr[-800:])

    def stop(self):
        run(["docker", "rm", "-f", self.name])
        self.app.shutdown()

    def ask_kadry(self, method, path):
        c = http.client.HTTPConnection("127.0.0.1", self.kport, timeout=10)
        c.request(method, path)
        r = c.getresponse()
        data = r.read().decode("utf-8", "replace")
        out = (r.status, {k.lower(): v for k, v in r.getheaders()}, data)
        c.close()
        return out

    def logs(self) -> str:
        r = run(["docker", "logs", self.name])
        return r.stdout + r.stderr

    def ask(self, method, path, headers=None, body=None):
        c = http.client.HTTPSConnection("127.0.0.1", self.port, timeout=10, context=self.ctx)
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        data = r.read().decode("utf-8", "replace")
        out = (r.status, {k.lower(): v for k, v in r.getheaders()}, data)
        c.close()
        return out


@pytest.fixture()
def caddy(tmp_path):
    c = TlsCaddy(tmp_path)
    c.start()
    yield c
    c.stop()


COOKIE = {"Cookie": f"rt_k={TOKEN}"}


@pytest.fixture()
def caddy_bez_klyucha(tmp_path):
    c = TlsCaddy(tmp_path, gate="off")
    c.start()
    yield c
    c.stop()


@needs_caddy
def test_stranger_gets_403_everywhere(caddy):
    for method, path in [("GET", "/try"), ("POST", "/api/health"), ("GET", "/api/health/x"), ("GET", "/api/healthz"), ("GET", "/demo/"), ("GET", "/"), ("POST", "/api/trial"), ("GET", "/api/job"),
                         ("POST", "/api/render/frame"), ("GET", "/try/abc/tour"), ("GET", "/api/trial/worker/next")]:
        st, h, body = caddy.ask(method, path, body=b"{}" if method == "POST" else None)
        assert st == 403 and "UP:" not in body and "x-upstream" not in h, (method, path, st)
    # неверный и усечённый ключ — тоже отказ; ключ в чужом регистре — отказ
    for bad in (TOKEN[:-1], TOKEN.upper(), "x" * 32):
        st, _, body = caddy.ask("GET", f"/try?k={bad}")
        assert st == 403 and "UP:" not in body
        st, _, _ = caddy.ask("GET", "/try", headers={"Cookie": f"rt_k={bad}"})
        assert st == 403
    st, _, _ = caddy.ask("GET", "/try", headers={"Cookie": f"rt_k={TOKEN}x"})
    assert st == 403, "кука с лишним хвостом не подходит"
    st, _, _ = caddy.ask("GET", "/try", headers={"Cookie": f"zrt_k={TOKEN}"})
    assert st == 403, "кука с похожим именем не подходит"


def test_render_has_catch_all_for_foreign_host():
    # Z130 №13: на порту каждого адреса стенда — блок без имени, отвечающий 421 (иначе Caddy отдаёт пустой 200 на чужой Host)
    out = R.render()
    assert 'https://:8443 {\n\ttls /certs/cert.pem /certs/key.pem\n\theader Cache-Control "no-store"\n\trespond "Не тот адрес" 421\n}' in out
    assert out.count("respond \"Не тот адрес\" 421") == 1, "оба адреса стенда на одном порту — блок один"
    two = R.render(["https://127.0.0.1:18443", "https://10.0.0.1:18444"])
    assert "https://:18443 {" in two and "https://:18444 {" in two
    assert out.index("import test_gate") < out.index("Не тот адрес"), "блок «чужой Host» — после основного сайта"


@needs_caddy
def test_foreign_host_gets_421_not_empty_200(caddy):
    # настоящий Host (адрес стенда) работает как раньше; чужое имя — 421 без тела приложения, с кукой ворот и без неё (Z130 №13)
    st, _, _ = caddy.ask("GET", "/try")
    assert st == 403, "свой адрес без ссылки — ворота"
    for path in ("/", "/try", "/api/health", "/api/trial/worker/next"):
        for hdrs in ({"Host": "evil.example"}, {"Host": "evil.example", **COOKIE}, {"Host": "rem-lab.online"}):
            st, h, body = caddy.ask("GET", path, headers=hdrs)
            assert st == 421 and "UP:" not in body and "x-upstream" not in h, (path, hdrs, st)
    st, _, _ = caddy.ask("GET", "/try", headers=COOKIE)
    assert st != 421, "свой адрес с кукой — обычный ответ, не заглушка"


@needs_caddy
def test_health_get_open_for_worker_fuse(caddy):
    # предохранитель воркера (worker.py health_ok) — GET /api/health без токена и ссылки (Z101 23.12: иначе «prod_health» навсегда)
    st, _, body = caddy.ask("GET", "/api/health")
    assert st == 200 and body.startswith("UP:app GET /api/health")
    for method, path in [("POST", "/api/health"), ("GET", "/api/health/x"), ("GET", "/api/health?k=x")]:
        st, _, body = caddy.ask(method, path, body=b"{}" if method == "POST" else None)
        assert (st, "UP:" in body) == ((200, True) if path.startswith("/api/health?") else (403, False)), (method, path, st)


@needs_caddy
def test_link_sets_cookie_and_strips_key_from_url(caddy):
    st, h, _ = caddy.ask("GET", f"/try?k={TOKEN}")
    assert st == 302 and h["location"] == "/try", "ключ из адреса убран"
    assert TOKEN not in h["location"]
    ck = h["set-cookie"]
    assert f"rt_k={TOKEN}" in ck and "Secure" in ck and "HttpOnly" in ck and "Max-Age=2592000" in ck and "SameSite=Lax" in ck
    assert h["referrer-policy"] == "no-referrer" and "no-store" in h["cache-control"]
    st, h, body = caddy.ask("GET", "/try", headers=COOKIE)
    assert st == 200 and body.startswith("UP:app GET /try")
    st, h, _ = caddy.ask("GET", "/", headers=COOKIE)
    assert st == 302 and h["location"] == "/try", "корень со ссылкой ведёт в /try, как на проде"


@needs_caddy
def test_with_cookie_site_works_and_csp_self_only(caddy):
    st, h, body = caddy.ask("GET", "/api/health", headers=COOKIE)
    assert st == 200 and "UP:app" in body
    csp = h["content-security-policy"]
    assert "connect-src 'self'" in csp and "img-src 'self'" in csp and "default-src 'self'" in csp
    assert not re.search(r"https?://", csp), "в CSP нет чужих адресов"
    # закрытое по Д1 остаётся закрытым и за ссылкой (тот же список «разрешено»)
    st, _, _ = caddy.ask("GET", "/calc", headers=COOKIE)   # (/lab с 30.12 12:55 открыт — решает приложение)
    assert st == 404
    st, _, _ = caddy.ask("POST", "/api/leads/x", headers=COOKIE, body=b"{}")
    assert st == 404, "приёмное (заявки, вебхуки) на основном имени закрыто и на стенде"


@needs_caddy
def test_worker_bearer_passes_without_link_but_only_worker_paths(caddy):
    st, h, body = caddy.ask("POST", "/api/trial/worker/claim", headers={"Authorization": "Bearer dev-stend-token"}, body=b"{}")
    assert st == 200 and "UP:app POST /api/trial/worker/claim" in body
    st, _, _ = caddy.ask("POST", "/api/trial/worker/claim", body=b"{}")
    assert st == 403, "без Bearer и без ссылки — отказ"
    st, _, _ = caddy.ask("GET", "/api/trial", headers={"Authorization": "Bearer dev-stend-token"})
    assert st == 403, "Bearer открывает только ручки воркера"
    st, _, _ = caddy.ask("GET", "/try", headers={"Authorization": "Bearer dev-stend-token"})
    assert st == 403


@needs_caddy
def test_frame_handles_are_recorded_stubs_not_paid(caddy):
    st, h, body = caddy.ask("GET", "/api/job", headers=COOKIE)
    assert st == 200 and json.loads(body) == {"status": "done", "zapis": True} and "x-upstream" not in h
    st, h, body = caddy.ask("POST", "/api/render/frame", headers={**COOKIE, "Content-Type": "application/json"}, body=b"{}")
    assert st == 200 and json.loads(body) == {"frame": "zapis"}
    # записи нет — честный отказ, наружу ничего не уходит, приложение не зовётся
    st, h, body = caddy.ask("GET", "/api/draft/paid", headers=COOKIE)
    assert st == 404 and "UP:" not in body and "x-upstream" not in h
    # платное и рассылка на основном имени закрыты по Д1 и здесь (404 от общего «закрыто», не от заглушки)
    for m, p in (("POST", "/api/warm"), ("POST", "/api/render"), ("POST", "/api/share")):
        st, _, body = caddy.ask(m, p, headers=COOKIE, body=b"{}")
        assert st == 404 and "UP:" not in body, (m, p)


@needs_caddy
def test_token_never_in_caddy_log(caddy):
    caddy.ask("GET", f"/try?k={TOKEN}")
    caddy.ask("GET", "/try", headers=COOKIE)
    caddy.ask("GET", f"/try?k={'Z' * 32}")
    caddy.ask("GET", "/api/trial/worker/next", headers={"Authorization": "Bearer secret-bearer-value-123456"})
    time.sleep(0.5)
    log = caddy.logs()
    assert '"request"' in log, "журнал пуст — проверка ничего не доказывает"
    assert TOKEN not in log and "secret-bearer-value" not in log and "Z" * 32 not in log


@needs_caddy
def test_expired_link_is_closed(tmp_path):
    c = TlsCaddy(tmp_path, expires=1)
    try:
        c.start()
        st, _, _ = c.ask("GET", f"/try?k={TOKEN}")
        assert st == 403, "по просроченной ссылке куку не выдаём"
        st, _, _ = c.ask("GET", "/try", headers=COOKIE)
        assert st == 403, "кука с вышедшим сроком не работает"
    finally:
        c.stop()


# ── А7/А2/А8: обновление ──────────────────────────────────────────────────────────────────────────────────────────────────
def lon(h, m, day=(2026, 12, 22)):
    return datetime(*day, h, m, tzinfo=LONDON)


@pytest.mark.parametrize("h,m,inside", [(1, 9, False), (1, 10, True), (3, 0, True), (5, 9, True), (5, 10, False), (12, 0, False), (0, 30, False)])
def test_window_01_10_to_05_10_london(h, m, inside):
    assert U.v_okne(lon(h, m)) is inside


def test_window_is_london_time_not_utc_or_moscow():
    summer = datetime(2026, 7, 1, 0, 30, tzinfo=ZoneInfo("UTC"))      # лето: Лондон = UTC+1 → 01:30 → окно
    assert U.v_okne(summer)
    assert not U.v_okne(datetime(2026, 12, 22, 4, 0, tzinfo=ZoneInfo("Europe/Moscow")))   # 04:00 МСК = 01:00 Лондон зимой → ещё не окно


def run_(sha, created, concl="success", event="push", branch="main"):
    return {"head_sha": sha, "created_at": created, "conclusion": concl, "event": event, "head_branch": branch, "status": "completed"}


def test_pick_only_green_ci_on_main_push():
    ahead = lambda b, h: True  # noqa: E731
    assert U.vybrat_vypusk([run_(SHA1, "2026-12-22T10:00:00Z", concl="failure")], None, ahead) is None
    assert U.vybrat_vypusk([run_(SHA1, "2026-12-22T10:00:00Z", branch="feature")], None, ahead) is None
    assert U.vybrat_vypusk([run_(SHA1, "2026-12-22T10:00:00Z", event="workflow_dispatch")], None, ahead) is None
    assert U.vybrat_vypusk([{**run_(SHA1, "2026-12-22T10:00:00Z"), "status": "in_progress"}], None, ahead) is None
    assert U.vybrat_vypusk([run_("zz", "2026-12-22T10:00:00Z")], None, ahead) is None, "не SHA — отказ"


def test_pick_newest_and_monotonic():
    runs = [run_(SHA1, "2026-12-22T09:00:00Z"), run_(SHA3, "2026-12-22T11:00:00Z"), run_(SHA2, "2026-12-22T10:00:00Z")]
    order = {SHA1: 1, SHA2: 2, SHA3: 3}
    ahead = lambda b, h: order[h] > order[b]  # noqa: E731
    assert U.vybrat_vypusk(runs, None, ahead)["head_sha"] == SHA3
    assert U.vybrat_vypusk(runs, SHA1, ahead)["head_sha"] == SHA3
    assert U.vybrat_vypusk(runs, SHA3, ahead) is None, "самый новый уже стоит"
    # запоздавший зелёный запуск СТАРОГО коммита (завершился позже) не откатывает стенд назад
    late = [run_(SHA2, "2026-12-22T12:00:00Z"), run_(SHA3, "2026-12-22T11:00:00Z")]
    assert U.vybrat_vypusk(late, SHA3, ahead) is None
    # разошедшийся (не впереди) — пропуск, берётся следующий, который впереди
    div = [run_(SHA3, "2026-12-22T12:00:00Z"), run_(SHA2, "2026-12-22T11:00:00Z")]
    only2 = lambda b, h: h == SHA2  # noqa: E731
    assert U.vybrat_vypusk(div, SHA1, only2)["head_sha"] == SHA2


def test_vetka_test_stend_beryot_tolko_svoyu_vetku(monkeypatch):
    """Z172-n5 (шаг 7): push в test обновляет ТОЛЬКО стенд, push в main стенд не трогает (когда он следует за test) — и наоборот. Ветку выбирает TEST_ENV_BRANCH, по умолчанию main."""
    ahead = lambda b, h: True  # noqa: E731
    r_main = run_(SHA1, "2026-12-22T10:00:00Z", branch="main")
    r_test = run_(SHA2, "2026-12-22T09:00:00Z", branch="test")
    assert U.VETKA == "main"
    assert U.vybrat_vypusk([r_main, r_test], None, ahead)["head_sha"] == SHA1, "по умолчанию — main, как было"
    assert U.vybrat_vypusk([r_main], None, ahead, vetka="test") is None, "стенд на test: зелёный main не берётся"
    assert U.vybrat_vypusk([r_main, r_test], None, ahead, vetka="test")["head_sha"] == SHA2
    monkeypatch.setattr(U, "VETKA", "test")
    assert U.vybrat_vypusk([r_main], None, ahead) is None and U.vybrat_vypusk([r_test], None, ahead)["head_sha"] == SHA2
    assert U.vybrat_vypusk([run_(SHA1, "2026-12-22T10:00:00Z", branch="test-x")], None, ahead) is None, "похожее имя ветки не берётся"


def test_vetka_test_zapros_ci_i_zerkalo_idut_po_etoj_vetke(tmp_path, monkeypatch):
    monkeypatch.setattr(U, "VETKA", "test")
    f = Fake(env_dir(tmp_path))
    url = []
    f.http_json = lambda u: url.append(u) or {"workflow_runs": []}
    U.Obnovlenie.spisok_zapuskov(f)
    assert "branch=test&" in url[0] and "branch=main" not in url[0]
    U.Obnovlenie.razlozhit_vypusk(f, SHA2)
    fetch = [c for c in f.calls if " fetch " in c]
    assert fetch and "+refs/heads/test:refs/heads/test" in fetch[0] and "refs/heads/main" not in fetch[0]


@pytest.mark.parametrize("imya", ["x; rm -rf /", "../main", "a b", "", "-v", "a" * 70])
def test_vetka_plohoe_imya_otkaz(imya):
    r = subprocess.run([sys.executable, U.__file__, "--v-okne"], capture_output=True, text=True, env={**os.environ, "TEST_ENV_BRANCH": imya}, timeout=60)
    assert r.returncode != 0 and "TEST_ENV_BRANCH" in r.stderr


def test_vetka_yunit_dokumentiruet_pereklyuchenie():
    s = (ROOT / "infra/test-env/remlab-test-update.service").read_text(encoding="utf-8")
    assert "#Environment=TEST_ENV_BRANCH=test" in s, "переключение — закомментированной строкой, включает владелец"
    assert not re.search(r"^Environment=TEST_ENV_BRANCH", s, re.M), "по умолчанию стенд остаётся на main: ветки test в origin пока нет"


def test_digest_is_sha256_of_manifest_and_platforms():
    raw = json.dumps({"manifests": [{"platform": {"os": "linux", "architecture": "arm64"}}, {"platform": {"os": "linux", "architecture": "amd64"}}]}).encode()
    d, plats = U.digest_i_platformy(raw)
    assert d == "sha256:" + hashlib.sha256(raw).hexdigest() and U.DIGEST_RE.fullmatch(d)
    assert "linux/amd64" in plats and "linux/arm64" in plats
    d2, p2 = U.digest_i_platformy(json.dumps({"manifests": [{"platform": {"os": "linux", "architecture": "arm64"}}]}).encode())
    assert U.NEED_PLATFORM not in p2


def good_health(sha=SHA1, show="ok", ok=True):
    return json.dumps({"ok": ok, "service": "remlab", "version": sha, "checks": {"db": "ok", "showcase": show}})


def test_three_separate_health_checks():
    r = U.razbor_zdorovya(good_health(), SHA1)
    assert all(ok for ok, _ in r.values()) and set(r) == {"health", "versiya", "vitrina"}
    r = U.razbor_zdorovya(good_health(show="fail", ok=True), SHA1)
    assert [k for k, (ok, _) in r.items() if not ok] == ["vitrina"], "неисправная витрина — отдельный красный"
    r = U.razbor_zdorovya(good_health(sha=SHA2), SHA1)
    assert [k for k, (ok, _) in r.items() if not ok] == ["versiya"]
    r = U.razbor_zdorovya(good_health(ok=False), SHA1)
    assert not r["health"][0]
    assert not any(ok for ok, _ in U.razbor_zdorovya("<html>502</html>", SHA1).values())


class Fake(U.Obnovlenie):
    """Без сети и docker: журнал вызовов, подставные ответы."""

    def __init__(self, env_dir, **kw):
        super().__init__(env_dir, sreda=env_dir, now=kw.pop("now", lambda: lon(12, 0)))
        self.calls: list[str] = []
        self.runs = [run_(SHA2, "2026-12-22T10:00:00Z")]
        self.plats = ["linux/amd64", "linux/arm64"]
        self.running = True
        self.mounted = True
        self.health = [good_health(SHA2)]
        self.apply_fail = None
        self.g1 = {k: (True, "ok") for k in ("g1_ustanovka", "g1_env", "g1_shema", "g1_brauzer")}
        self.g1_zvan = 0

    def proverki_g1(self, rel):
        self.g1_zvan += 1
        self.calls.append("g1")
        return dict(self.g1)

    def sh(self, args, inp=None, env=None, timeout=600, cwd=None):
        a = " ".join(str(x) for x in args)
        self.calls.append(a)
        rc = 0
        if "check-mount.sh" in a:
            rc = 0 if self.mounted else 1
        elif a.endswith("stend.sh rabotaet"):
            rc = 0 if self.running else 1
        return subprocess.CompletedProcess(args, rc, b"", b"")

    def spisok_zapuskov(self):
        self.calls.append("github:runs")
        return self.runs

    def vperedi(self, base, head):
        return head > base

    def digest_vypuska(self, sha):
        return DIG, self.plats

    def razlozhit_vypusk(self, sha):
        self.calls.append("razlozhit")
        return self.env_dir / "release" / sha

    def primenit_vypusk(self, rel, sha, image):
        self.calls.append(f"primenit {sha[:3]}")
        if self.apply_fail:
            raise RuntimeError(self.apply_fail)
        self.zapisat_env({"REMLAB_IMAGE": image, "APP_VERSION": sha})

    def zdorove(self):
        return self.health.pop(0) if len(self.health) > 1 else self.health[0]

    def spit(self, sec):
        pass


def env_dir(tmp_path, applied=None):
    d = tmp_path / "stend"
    d.mkdir()
    f = d / "stend.env"
    f.write_text(f"REMLAB_IMAGE=ghcr.io/o/remlab-app@sha256:{'b' * 64}\nAPP_VERSION={SHA1}\nPOSTGRES_PASSWORD=pw\nTEST_ACCESS_TOKEN={TOKEN}\nTEST_ACCESS_EXPIRES=9999999999\n")
    f.chmod(0o600)
    if applied:
        (d / "state").mkdir()
        (d / "state" / "applied.json").write_text(json.dumps(applied))
    return d


def test_update_night_window_does_nothing(tmp_path):
    f = Fake(env_dir(tmp_path), now=lambda: lon(2, 0))
    assert "окно ночных работ" in f.projti()
    assert f.calls == []


def test_update_no_disk_nothing(tmp_path):
    f = Fake(env_dir(tmp_path))
    f.mounted = False
    assert "не смонтирован" in f.projti() and not any(c.startswith("primenit") for c in f.calls)


def test_update_nothing_new(tmp_path):
    f = Fake(env_dir(tmp_path, applied={"sha": SHA2, "image": "x"}))
    assert "нечего" in f.projti() and "razlozhit" not in f.calls


def test_update_single_arch_image_refused_a2(tmp_path):
    f = Fake(env_dir(tmp_path))
    f.plats = ["linux/arm64"]
    out = f.projti()
    assert "ОТКАЗ" in out and "мультиархитектурный" in out and "razlozhit" not in f.calls


def test_update_stopped_stand_is_not_started(tmp_path):
    f = Fake(env_dir(tmp_path))
    f.running = False
    out = f.projti()
    assert "стенд остановлен" in out and "razlozhit" not in f.calls
    assert not any("zapusk" in c for c in f.calls), "таймер не поднимает остановленный стенд"


def test_update_proba_changes_nothing(tmp_path):
    d = env_dir(tmp_path)
    before = (d / "stend.env").read_text()
    f = Fake(d)
    assert f.projti(proba=True).startswith("ПРОБА") and (d / "stend.env").read_text() == before and "razlozhit" not in f.calls


def test_update_green_path_records_digest_and_result(tmp_path):
    d = env_dir(tmp_path, applied={"sha": SHA1, "image": f"ghcr.io/o/remlab-app@sha256:{'b' * 64}"})
    f = Fake(d)
    out = f.projti()
    assert out.startswith("Тест зелёный: версия " + SHA2[:12]) and "health" in out and "versiya" in out and "vitrina" in out
    st = json.loads((d / "state" / "applied.json").read_text())
    assert st["sha"] == SHA2 and st["image"].endswith("@" + DIG) and st["prev"]["sha"] == SHA1
    assert json.loads((d / "state" / "last_result.json").read_text())["zeleny"] is True
    env = (d / "stend.env").read_text()
    assert f"REMLAB_IMAGE={U.IMAGE_REPO}@{DIG}" in env and f"APP_VERSION={SHA2}" in env
    assert TOKEN not in out


def test_update_red_showcase_rolls_app_back_keeps_state(tmp_path):
    prev_img = f"ghcr.io/o/remlab-app@sha256:{'b' * 64}"
    d = env_dir(tmp_path, applied={"sha": SHA1, "image": prev_img})
    f = Fake(d)
    f.health = [good_health(SHA2, show="fail")]
    out = f.projti()
    assert out.startswith("Тест красный") and "vitrina" in out and "база назад не откатывается" in out
    assert json.loads((d / "state" / "applied.json").read_text())["sha"] == SHA1, "применённым остаётся прежний"
    env = (d / "stend.env").read_text()
    assert f"REMLAB_IMAGE={prev_img}" in env and f"APP_VERSION={SHA1}" in env
    assert any(c.endswith("stend.sh obnovit app") for c in f.calls), "app возвращён на прежний digest"
    assert json.loads((d / "state" / "last_result.json").read_text())["zeleny"] is False


def test_update_step_failure_is_red_not_exception(tmp_path):
    d = env_dir(tmp_path, applied={"sha": SHA1, "image": f"ghcr.io/o/remlab-app@sha256:{'b' * 64}"})
    f = Fake(d)
    f.apply_fail = "db/init не применился"
    out = f.projti()
    assert out.startswith("Тест красный") and "db/init не применился" in out


def test_update_one_at_a_time(tmp_path):
    d = env_dir(tmp_path)
    (d / "state").mkdir()
    held = open(d / "state" / "update.lock", "w")
    fcntl.flock(held, fcntl.LOCK_EX)
    try:
        f = Fake(d)
        assert "замок" in f.projti() and f.calls == []
    finally:
        held.close()


def test_env_rewrite_keeps_mode_and_other_keys(tmp_path):
    d = env_dir(tmp_path)
    f = Fake(d)
    f.zapisat_env({"APP_VERSION": SHA3, "NEW_KEY": "1"})
    p = d / "stend.env"
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    got = f.prochitat_env()
    assert got["APP_VERSION"] == SHA3 and got["NEW_KEY"] == "1" and got["POSTGRES_PASSWORD"] == "pw" and got["TEST_ACCESS_TOKEN"] == TOKEN


def test_new_link_token_shape_and_not_printed(tmp_path):
    d = env_dir(tmp_path)
    f = Fake(d)
    out = f.novaya_ssylka()
    env = f.prochitat_env()
    tok = env["TEST_ACCESS_TOKEN"]
    assert tok != TOKEN and re.fullmatch(r"[A-Za-z0-9_-]{32}", tok), "≥22 знаков из набора, который журнал маскирует"
    assert tok not in out
    exp = int(env["TEST_ACCESS_EXPIRES"])
    assert abs(exp - (time.time() + 30 * 86400)) < 120
    assert any(c.endswith("stend.sh obnovit caddy") for c in f.calls)


def test_cli_v_okne_exit_codes():
    r = run([sys.executable, str(TE / "test_env_update.py"), "--v-okne"])
    assert r.returncode in (0, 1) and r.stderr == ""


# ── общий порядок: файлы на месте, права, без «/tmp» и секретов ───────────────────────────────────────────────────────────
def test_scripts_are_executable_and_valid_shell():
    for n in ("check-mount.sh", "gen-cert.sh", "stend.sh", "egress-check.sh"):
        p = TE / n
        assert p.exists() and os.access(p, os.X_OK), f"{n}: нет бита исполнения"
        assert run(["bash", "-n", str(p)]).returncode == 0, n


def test_no_secret_values_in_repo_files():
    for p in TE.iterdir():
        if p.is_file():
            t = p.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r"(?i)(?:password|token|secret)\s*=\s*([A-Za-z0-9+/_-]{16,})", t):
                assert re.fullmatch(r"[A-Z_]+", m.group(1)), f"{p.name}: похоже на значение секрета: {m.group(0)[:12]}…"  # ИМЯ_ПЕРЕМЕННОЙ — не значение
            assert "BEGIN PRIVATE KEY" not in t


def test_egress_check_script_covers_all_services_and_expects_failure():
    t = (TE / "egress-check.sh").read_text(encoding="utf-8")
    for svc in ("caddy", "app", "db", "imagor"):
        assert svc in t
    assert "1.1.1.1" in t and "выход наружу ЕСТЬ" in t and "ghcr.io" in t


def test_compose_local_log_one_file_without_compress():
    """Драйвер журнала `local` по умолчанию сжимает; при max-file 1 Docker отказывает запускать контейнер
    («compression cannot be enabled when max file count is 1» — первый запуск стенда 22.12). Каждый такой сервис — compress false."""
    text = (TE / "compose.yml").read_text(encoding="utf-8")
    blocks = re.findall(r"driver:\s*local\s*\n\s*options:\s*\{([^}]*)\}", text)
    assert blocks, "в compose.yml нет журналов local — проверка устарела"
    for opts in blocks:
        if re.search(r'max-file:\s*"?1"?\s*(,|$)', opts):
            assert re.search(r'compress:\s*"false"', opts), opts


def test_docker_unit_user_bus_and_slice_ceiling_same_uid():
    """runc с драйвером systemd создаёт контейнеры через шину менеджера пользователя (первый запуск 22.12: без неё —
    системная шина и отказ), а контейнеры живут в user-<uid>.slice вне юнита — потолок А5 там. Один uid во всех трёх местах."""
    u = unit("remlab-test-docker.service")
    bus = [e for e in u["Environment"] if e.startswith("DBUS_SESSION_BUS_ADDRESS=")]
    assert len(bus) == 1, "нет шины менеджера пользователя для runc"
    uid = re.fullmatch(r"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/(\d+)/bus", bus[0]).group(1)
    assert f"user@{uid}.service" in u["After"][0].split() and f"user@{uid}.service" in u["Wants"][0].split()
    s = (TE / "remlab-test-slice.conf").read_text(encoding="utf-8")
    assert f"user-{uid}.slice.d/" in s and f"user-{uid}.slice.d/10-remlab-test.conf" in (TE / "README.md").read_text(encoding="utf-8")
    kv = dict(l.split("=", 1) for l in s.splitlines() if "=" in l and not l.lstrip().startswith("#"))
    assert kv == {"MemoryMax": "3500M", "MemorySwapMax": "0", "CPUQuota": "200%", "TasksMax": "4096"}
    assert "[Slice]" in s


def test_compose_no_two_publications_of_one_host_port():
    """rootless-Docker внутри своей сети вешает каждую публикацию на 127.0.0.1:<порт хоста> — два адреса с одним портом
    дают «address already in use» (первый запуск стенда 22.12). Каждый порт хоста — один раз; адрес — не 0.0.0.0."""
    text = (TE / "compose.yml").read_text(encoding="utf-8")
    pub = re.findall(r'^\s*-\s*"([^"]+):(\d+):(\d+)"\s*$', text, flags=re.M)
    assert pub, "в compose.yml нет публикаций портов — проверка устарела"
    porty = [p for _, p, _ in pub]
    assert len(porty) == len(set(porty)), pub
    assert all("0.0.0.0" not in a and a.strip() for a, _, _ in pub)


def test_compose_front_services_no_external_dns():
    """Сервис в сети front (не internal) получал внешние имена через встроенный DNS Docker (egress-check 22.12:
    у caddy «ghcr.io разрешается»). У каждого такого сервиса — пустой DNS 127.0.0.1: внешние имена не разрешаются, имена сервисов — да."""
    c = compose_config()
    front = [n for n, s in c["services"].items() if "front" in (s.get("networks") or {})]
    assert front == ["caddy"], front
    for n in front:
        assert c["services"][n].get("dns") == ["127.0.0.1"], n


def test_render_default_sni_main_address():
    g = R.render().split("\n}\n", 1)[0]
    assert "\tdefault_sni 192.168.0.44\n" in g + "\n", "без default_sni вход по IP за пробросом Docker — TLS alert"


def test_render_trusts_nobody_by_default_and_nodes_from_env():
    """Taucloud на стенде: как в боевых Caddyfile — доверие `X-Forwarded-For` только адресам из TAUCLOUD_NODES, по умолчанию 192.0.2.1/32 (никто)."""
    g = R.render().split("\n}\n", 1)[0] + "\n}\n"
    assert "\tservers {\n\t\ttrusted_proxies static {$TAUCLOUD_NODES:192.0.2.1/32}\n\t}\n" in g, g


def test_compose_passes_taucloud_switches_default_off():
    c = compose_config()
    app = c["services"]["app"]["environment"]
    for k in ("TAUCLOUD_REAL_IP", "TAUCLOUD_NODES", "TAUCLOUD_IP_HEADER", "TAUCLOUD_NODE_FACTOR"):
        assert k in app and app[k] in ("", None), (k, app.get(k), "по умолчанию выключено/пусто — стенд ведёт себя как раньше")
    assert c["services"]["caddy"]["environment"]["TAUCLOUD_NODES"] == "192.0.2.1/32"
    c = compose_config(env={**ENV, "TAUCLOUD_REAL_IP": "1", "TAUCLOUD_NODES": "10.0.2.100", "TAUCLOUD_IP_HEADER": "xff"})
    app = c["services"]["app"]["environment"]
    assert (app["TAUCLOUD_REAL_IP"], app["TAUCLOUD_NODES"], app["TAUCLOUD_IP_HEADER"]) == ("1", "10.0.2.100", "xff")
    assert c["services"]["caddy"]["environment"]["TAUCLOUD_NODES"] == "10.0.2.100"  # Caddy и приложение получают один список из stend.env


@needs_caddy
def test_ip_without_sni_behind_docker_gets_certificate(tmp_path):
    """Как у владельца: по IP (браузер не шлёт SNI), а Caddy видит другой локальный адрес (у стенда — адрес контейнера за
    пробросом rootless-Docker). Сайт объявлен на 192.168.0.44 (главный, LAN), соединяемся на 127.0.0.1 без SNI — сертификат должен прийти
    (первый запуск 22.12: «TLS alert internal error»)."""
    c = TlsCaddy(tmp_path, adres="192.168.0.44", ip=("192.168.0.44", "10.129.102.85"))  # сертификат как у стенда: без 127.0.0.1
    c.start()
    try:
        with socket.create_connection(("127.0.0.1", c.port), timeout=10) as s:
            ctx = ssl.create_default_context(cafile=str(tmp_path / "certs" / "cert.pem"))
            ctx.check_hostname = False  # имя не шлём (SNI нет), цепочку УЦ проверяем
            with ctx.wrap_socket(s, server_hostname=None) as tls:  # без SNI, как браузер по IP
                san = [v for k, v in tls.getpeercert()["subjectAltName"] if k == "IP Address"]
        assert "192.168.0.44" in san
    finally:
        c.stop()


# --- Г1: подписанная запись «тест зелёный» (infra/test-env/zelenyj.py) ---------------------------------------------------------------
Z = U.Z
needs_keygen = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="нужен ssh-keygen")


def _stend_s_klyuchom(tmp_path, applied=None):
    """Папка стенда с ключом подписи, выпуск SHA2 с db/init и allowed_signers ворот (обычный файл 0644)."""
    d = env_dir(tmp_path, applied=applied or {"sha": SHA1, "image": f"ghcr.io/o/remlab-app@sha256:{'b' * 64}"})
    line = Z.klyuch_sozdat(d)
    rel = d / "release" / SHA2 / "db" / "init"
    rel.mkdir(parents=True)
    (rel / "001-schema.sql").write_text("create table t(x int);\n")
    (rel / "002-more.sql").write_text("alter table t add y int;\n")
    al = tmp_path / "vorota" / "allowed_signers"
    al.parent.mkdir()
    al.write_text(line + "\n")
    al.chmod(0o644)
    return d, al


def _zapis_i_podpis(d):
    z = next((d / "state" / "zelenyj").glob("*.json"))
    return z, z.read_bytes(), Path(str(z) + ".sig").read_bytes()


def _podpisat_kak_stend(d, dannye: bytes, ns=Z.NAMESPACE) -> bytes:
    """Подпись ключом стенда в обход проверок записи — так подписал бы тот, у кого ключ."""
    r = subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-n", ns, "-f", str(d / Z.KLYUCH)], input=dannye, capture_output=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


@needs_keygen
def test_g1_green_signed_and_gates_accept(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    out = Fake(d).projti()
    assert out.startswith("Тест зелёный") and "подпись стенда поставлена" in out
    z, dannye, sig = _zapis_i_podpis(d)
    assert z.name == DIG.split(":")[1] + ".json"
    zap = Z.proverit(dannye, sig, al, DIG, SHA2)
    assert zap["sha"] == SHA2 and zap["image"].endswith("@" + DIG) and set(zap["proverki"]) == set(Z.OBYAZATELNYE)
    assert zap["db_init_sha256"] == Z.hesh_db_init(d / "release" / SHA2 / "db" / "init")
    lr = json.loads((d / "state" / "last_result.json").read_text())
    assert lr["zeleny"] is True and lr["podpis"] == str(z) and lr["digest"] == DIG
    assert Z.main(["proverit", "--zapis", str(z), "--allowed-signers", str(al), "--digest", DIG, "--sha", SHA2]) == 0
    assert "PRIVATE" not in out and TOKEN not in out


@needs_keygen
def test_g1_red_is_never_signed(tmp_path):
    d, _ = _stend_s_klyuchom(tmp_path)
    f = Fake(d)
    f.health = [good_health(SHA2, show="fail")]
    assert f.projti().startswith("Тест красный")
    assert not (d / "state" / "zelenyj").exists(), "красный итог не подписывается"
    assert json.loads((d / "state" / "last_result.json").read_text())["podpis"] is None


def test_g1_green_without_key_is_unsigned_and_says_so(tmp_path):
    d = env_dir(tmp_path, applied={"sha": SHA1, "image": f"ghcr.io/o/remlab-app@sha256:{'b' * 64}"})
    out = Fake(d).projti()
    assert out.startswith("Тест зелёный") and "подпись НЕ поставлена" in out and "ворота этот digest не примут" in out
    assert not (d / "state" / "zelenyj").exists()
    assert json.loads((d / "state" / "last_result.json").read_text())["podpis"] is None


@needs_keygen
def test_g1_gates_refuse_everything_else(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    Fake(d).projti()
    _, dannye, sig = _zapis_i_podpis(d)
    zap = json.loads(dannye)

    def otkaz(dn, sg, digest=DIG, sha=SHA2, allowed=al):
        with pytest.raises(Z.Otkaz) as e:
            Z.proverit(dn, sg, allowed, digest, sha)
        return str(e.value)

    assert "подпись не принята" in otkaz(dannye.replace(b'"ok":true', b'"ok":false', 1), sig), "изменённая запись"
    assert "digest записи" in otkaz(dannye, sig, digest="sha256:" + "c" * 64), "другой digest"
    assert "версия записи" in otkaz(dannye, sig, sha=SHA1), "другая версия"
    assert "подпись не принята" in otkaz(dannye, _podpisat_kak_stend(d, dannye, ns="file")), "другое пространство имён"
    chuzhoj = tmp_path / "chuzhoj"
    chuzhoj.mkdir()
    al2 = tmp_path / "vorota" / "allowed_chuzhoj"
    al2.write_text(Z.klyuch_sozdat(chuzhoj) + "\n")
    al2.chmod(0o644)
    assert "подпись не принята" in otkaz(dannye, sig, allowed=al2), "ключ не стенда"
    for izm, why in (({"zelenyj": False}, "не «зелёный»"), ({"vid": "drugoj/1"}, "вид записи"),
                     ({"proverki": {k: v for k, v in zap["proverki"].items() if k != "vitrina"}}, "vitrina"),
                     ({"proverki": {**zap["proverki"], "lishnyaya": {"ok": False}}}, "lishnyaya"), ({"db_init_sha256": None}, "db/init")):
        dn = Z.kanon({**zap, **izm})
        assert why in otkaz(dn, _podpisat_kak_stend(d, dn)), why
    ssylka = tmp_path / "vorota" / "allowed_ssylka"
    ssylka.symlink_to(al)
    assert "не обычный файл" in otkaz(dannye, sig, allowed=ssylka)
    al.chmod(0o666)
    assert "на запись" in otkaz(dannye, sig)
    al.chmod(0o644)
    assert Z.main(["proverit", "--zapis", str(next((d / "state" / "zelenyj").glob("*.json"))), "--allowed-signers", str(al),
                   "--digest", "sha256:" + "c" * 64]) == 1


@needs_keygen
def test_g1_key_must_be_private_regular_file(tmp_path):
    d, _ = _stend_s_klyuchom(tmp_path)
    k = d / Z.KLYUCH
    assert stat.S_IMODE(os.stat(k).st_mode) == 0o600 and stat.S_IMODE(os.stat(k.parent).st_mode) == 0o700
    zap = Z.zapis(SHA2, DIG, f"x@{DIG}", "f" * 64, {k_: (True, "ok") for k_ in Z.OBYAZATELNYE}, "2026-12-23T12:00:00+00:00")
    k.chmod(0o640)
    with pytest.raises(Z.Otkaz, match="права"):
        Z.podpisat(zap, k, tmp_path / "out")
    k.chmod(0o600)
    s = tmp_path / "ssylka_klyuch"
    s.symlink_to(k)
    with pytest.raises(Z.Otkaz, match="не обычный файл"):
        Z.podpisat(zap, s, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    assert Z.klyuch_sozdat(d) == Z.klyuch_sozdat(d), "существующий ключ не перезаписывается"


def test_g1_zapis_refuses_red_missing_or_foreign_image():
    ok = {k: (True, "ok") for k in Z.OBYAZATELNYE}
    with pytest.raises(Z.Otkaz, match="красные"):
        Z.zapis(SHA2, DIG, f"x@{DIG}", "f" * 64, {**ok, "vitrina": (False, "showcase=fail")}, "t")
    with pytest.raises(Z.Otkaz, match="нет обязательных"):
        Z.zapis(SHA2, DIG, f"x@{DIG}", "f" * 64, {"health": (True, "ok")}, "t")
    with pytest.raises(Z.Otkaz, match="не по этому digest"):
        Z.zapis(SHA2, DIG, "x@sha256:" + "c" * 64, "f" * 64, ok, "t")
    with pytest.raises(Z.Otkaz, match="нет db/init"):
        Z.hesh_db_init(Path("/nonexistent-z101"))


# --- Г2/Г5: запись «тест /try зелёный» (тот же ключ стенда, своё пространство имён) ---
SNIMOK_SHA = "d" * 64


@needs_keygen
def test_try_zelenyj_podpis_i_otkazy(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    assert f'namespaces="{Z.NAMESPACE},{Z.NAMESPACE_TRY}"' in al.read_text()
    zap = Z.zapis_try(SNIMOK_SHA, "/mnt/x/versii/20261223-0100", SHA2, ["b.py", "a.py"], None, {"zapisannye": (True, "12/12")}, "t")
    p = Z.podpisat_try(zap, d / Z.KLYUCH, tmp_path / "try")
    dannye, sig = p.read_bytes(), Path(str(p) + ".sig").read_bytes()
    t = Z.proverit_try(dannye, sig, al, SNIMOK_SHA, SHA2)
    assert t["menyayu"] == ["a.py", "b.py"] and t["snap"] == "/mnt/x/versii/20261223-0100"
    with pytest.raises(Z.Otkaz, match="запись о снимке"):
        Z.proverit_try(dannye, sig, al, "e" * 64)
    with pytest.raises(Z.Otkaz, match="запись о воркере"):
        Z.proverit_try(dannye, sig, al, SNIMOK_SHA, SHA1)
    with pytest.raises(Z.Otkaz, match="подпись не принята"):          # запись «тест зелёный» сайта не годится как /try и наоборот
        Z.proverit_try(dannye, _podpisat_kak_stend(d, dannye), al, SNIMOK_SHA)
    with pytest.raises(Z.Otkaz, match="подпись не принята"):
        Z.proverit(dannye, sig, al, DIG)
    dn = Z.kanon({**t, "proverki": {"zapisannye": {"ok": False}}})
    with pytest.raises(Z.Otkaz, match="не зелёные"):
        Z.proverit_try(dn, Z.podpis_bajtov(dn, d / Z.KLYUCH, Z.NAMESPACE_TRY), al, SNIMOK_SHA)


def test_try_zelenyj_zapis_otkazy():
    ok = {"zapisannye": (True, "12/12")}
    for args, why in (((SNIMOK_SHA, "otnositelnyj/put", SHA2, [], None, ok), "не абсолютный"),
                      ((SNIMOK_SHA, "/a/../b", SHA2, [], None, ok), "не абсолютный"),
                      (("abc", "/a", SHA2, [], None, ok), "не 64 hex"),
                      ((SNIMOK_SHA, "/a", "abc", [], None, ok), "не 40 hex"),
                      ((SNIMOK_SHA, "/a", SHA2, [], None, {"zapisannye": (False, "3/12")}), "не зелёный"),
                      ((SNIMOK_SHA, "/a", SHA2, [], None, {}), "не зелёный")):
        with pytest.raises(Z.Otkaz, match=why):
            Z.zapis_try(*args, "t")


# ── Г1 (остаток): env, схема, браузер — после трёх проверок А7, до подписи (`g1_proverki.py`) ──

@needs_keygen
def test_g1_krasnyj_bez_podpisi_i_bez_otkata(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    f = Fake(d)
    f.g1["g1_brauzer"] = (False, "не проверено: Playwright не настроен")
    out = f.projti()
    assert out.startswith("Тест красный (Г1): версия " + SHA2[:12]) and "g1_brauzer: не проверено" in out and "подпись НЕ поставлена" in out
    assert not list((d / "state").glob("zelenyj/*.json"))
    assert json.loads((d / "state" / "applied.json").read_text())["sha"] == SHA2, "стенд остаётся на версии: без петли «применить-откатить» раз в 5 мин"
    assert not [c for c in f.calls if c.endswith("obnovit app")], "сайт работает (А7) — app не возвращаем"
    lr = json.loads((d / "state" / "last_result.json").read_text())
    assert lr["zeleny"] is False and lr["podpis"] is None
    assert f.projti().startswith("обновлять нечего"), "тот же выпуск второй раз не применяется"


def test_g1_ne_zovyotsya_pri_krasnom_a7(tmp_path):
    f = Fake(env_dir(tmp_path, applied={"sha": SHA1, "image": "img@old"}))
    f.health = [good_health(SHA2, show="fail")]
    out = f.projti()
    assert out.startswith("Тест красный: версия") and f.g1_zvan == 0


def test_g1_sboj_proverok_ne_podpisyvaet(tmp_path, monkeypatch):
    f = Fake(env_dir(tmp_path))
    monkeypatch.setattr(U.G1, "Proverki", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = U.Obnovlenie.proverki_g1(f, tmp_path)
    assert r == {"g1": (False, "не проверено: boom")}
    assert not all(ok for ok, _ in r.values())


def test_g1_fajly_brauzera_v_vypuske(tmp_path):
    calls = []

    class F2(Fake):
        def sh(self, args, inp=None, env=None, timeout=600, cwd=None):
            calls.append([str(x) for x in args])
            return subprocess.CompletedProcess(args, 0, b"", b"")
    f = F2(env_dir(tmp_path))
    (f.env_dir / "repo.git").mkdir(parents=True, exist_ok=True)
    U.Obnovlenie.razlozhit_vypusk(f, SHA2)
    arh = [c for c in calls if "archive" in c]
    assert len(arh) == 3 and arh[1][-len(U.G1.FAJLY_BRAUZERA):] == list(U.G1.FAJLY_BRAUZERA) and "infra/test-env" in arh[0]
    assert arh[2][-1] == "tools/ops/deploy-need.sh", "Z172-n3: решение «образ предка» — тем же скриптом, что в CI (отдельным архивом: в старых выпусках его нет)"
    assert len([c for c in calls if c[0] == "tar"]) == 3, "файлы выпуска, браузера и deploy-need.sh распакованы в выпуск"



# ── Я4 (приёмка r5): повтор Г1 того же выпуска без передеплоя ──

@needs_keygen
def test_ya4_povtor_g1_posle_nastrojki(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    f = Fake(d)
    f.g1["g1_brauzer"] = (False, "не проверено: Playwright не настроен")
    assert f.projti().startswith("Тест красный (Г1)")
    f.g1["g1_brauzer"] = (True, "14 passed")                         # настроили Playwright
    n_prim = len([c for c in f.calls if c.startswith("primenit")])
    out = f.povtor_g1()
    assert out.startswith("Тест зелёный (повтор Г1): версия " + SHA2[:12]) and "подпись стенда поставлена" in out
    assert len([c for c in f.calls if c.startswith("primenit")]) == n_prim and "razlozhit" not in f.calls[-3:], "без передеплоя"
    z, dannye, sig = _zapis_i_podpis(d)
    assert Z.proverit(dannye, sig, al, DIG, SHA2)["sha"] == SHA2
    lr = json.loads((d / "state" / "last_result.json").read_text())
    assert lr["zeleny"] is True and lr["povtor_g1"] is True
    assert f.povtor_g1().startswith("выпуск " + SHA2[:12] + " уже зелёный")


@needs_keygen
def test_ya4_povtor_krasnyj_bez_podpisi(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    f = Fake(d)
    f.g1["g1_env"] = (False, "не проверено: нет снимка")
    f.projti()
    out = f.povtor_g1()
    assert out.startswith("Тест красный (повтор Г1)") and "g1_env" in out and not list((d / "state").glob("zelenyj/*.json"))


def test_ya4_povtor_nechego(tmp_path):
    f = Fake(env_dir(tmp_path))
    assert f.povtor_g1().startswith("повторять нечего")


@needs_keygen
def test_ya4_povtor_a7_krasnyj_g1_ne_zovyotsya(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    f = Fake(d)
    f.g1["g1_brauzer"] = (False, "x")
    f.projti()
    f.g1["g1_brauzer"] = (True, "ok")
    f.health = [good_health(SHA2, show="fail")]
    zvan = f.g1_zvan
    assert f.povtor_g1().startswith("Тест красный (повтор Г1)") and f.g1_zvan == zvan


@needs_keygen
def test_ya4_povtor_chuzhoj_digest_otkaz(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    f = Fake(d)
    f.g1["g1_brauzer"] = (False, "x")
    f.projti()
    p = d / "state" / "last_result.json"
    lr = json.loads(p.read_text())
    lr["digest"] = "sha256:" + "9" * 64
    p.write_text(json.dumps(lr))
    assert f.povtor_g1().startswith("ОТКАЗ повтор")


def test_ya4_povtor_v_okne_i_pod_zamkom(tmp_path):
    f = Fake(env_dir(tmp_path), now=lambda: lon(2, 0))
    assert f.povtor_g1().startswith("окно ночных работ")
    (tmp_path / "b").mkdir()
    f = Fake(env_dir(tmp_path / "b"))
    (f.state_dir).mkdir(parents=True, exist_ok=True)
    g = open(f.state_dir / "update.lock", "w")
    import fcntl
    fcntl.flock(g, fcntl.LOCK_EX)
    try:
        assert f.povtor_g1().startswith("обновление уже идёт")
    finally:
        g.close()



def test_ya4_povtor_itog_o_drugom_vypuske(tmp_path):
    f = Fake(env_dir(tmp_path, applied={"sha": SHA1, "image": U.IMAGE_REPO + "@" + DIG}))
    (f.state_dir / "last_result.json").write_text(json.dumps({"sha": SHA2, "digest": DIG, "zeleny": False}))
    assert f.povtor_g1().startswith("повторять нечего") and f.g1_zvan == 0


# ── перевод строки в конце — отказ: `$` в ^…$ пропускал «…\n», проверки — fullmatch (директор 24.12) ──
NL = "\n"


def test_nl_zapis_sha_i_digest():
    ok = {k: (True, "ok") for k in Z.OBYAZATELNYE}
    with pytest.raises(Z.Otkaz, match="версия не 40 hex"):
        Z.zapis(SHA2 + NL, DIG, f"x@{DIG}", "f" * 64, ok, "t")
    with pytest.raises(Z.Otkaz, match="digest не sha256"):
        Z.zapis(SHA2, DIG + NL, f"x@{DIG}{NL}", "f" * 64, ok, "t")


@needs_keygen
def test_nl_proverit_digest_i_db_init(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    Fake(d).projti()
    _, dannye, sig = _zapis_i_podpis(d)
    with pytest.raises(Z.Otkaz, match="digest релиза не sha256"):
        Z.proverit(dannye, sig, al, DIG + NL, SHA2)
    zap = json.loads(dannye)
    dn = Z.kanon({**zap, "db_init_sha256": zap["db_init_sha256"] + NL})
    with pytest.raises(Z.Otkaz, match="нет хеша db/init"):
        Z.proverit(dn, _podpisat_kak_stend(d, dn), al, DIG, SHA2)


@pytest.mark.parametrize("n,why", [(0, "sha снимка не 64 hex"), (2, "SHA воркера не 40 hex"), (4, "prompt_sha не 64 hex")])
def test_nl_zapis_try(n, why):
    a = [SNIMOK_SHA, "/mnt/x/versii/1", SHA2, [], "e" * 64]
    a[n] += NL
    with pytest.raises(Z.Otkaz, match=why):
        Z.zapis_try(*a, {"zapisannye": (True, "1/1")}, "t")


@needs_keygen
def test_nl_proverit_try_prompt_sha(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    zap = Z.zapis_try(SNIMOK_SHA, "/mnt/x/versii/1", SHA2, [], "e" * 64, {"zapisannye": (True, "1/1")}, "t")
    dn = Z.kanon({**zap, "prompt_sha": "e" * 64 + NL})
    with pytest.raises(Z.Otkaz, match="prompt_sha не 64 hex"):
        Z.proverit_try(dn, Z.podpis_bajtov(dn, d / Z.KLYUCH, Z.NAMESPACE_TRY), al, SNIMOK_SHA, SHA2)


def test_nl_vybrat_vypusk():
    assert U.vybrat_vypusk([run_(SHA1 + NL, "2026-12-22T10:00:00Z")], None, lambda b, h: True) is None
    assert U.vybrat_vypusk([run_(SHA1, "2026-12-22T10:00:00Z")], None, lambda b, h: True)["head_sha"] == SHA1


def test_nl_digest_vypuska(tmp_path):
    f = Fake(env_dir(tmp_path))
    f.digest_vypuska = lambda sha: (DIG + NL, f.plats)
    assert "digest не получен" in f.projti() and "razlozhit" not in f.calls


@needs_keygen
def test_nl_povtor_digest_itoga(tmp_path):
    d, al = _stend_s_klyuchom(tmp_path)
    f = Fake(d)
    f.g1["g1_brauzer"] = (False, "x")
    f.projti()
    for imya, pole in (("last_result.json", "digest"), ("applied.json", "image")):
        p = d / "state" / imya
        j = json.loads(p.read_text())
        j[pole] += NL
        p.write_text(json.dumps(j))
    assert "digest итога ≠ образу" in f.povtor_g1()


# ── Z183 (цели №5): старый Try — две папки /test на стенде ────────────────────────────────────────────────────────────────
def test_render_old_try_pages_two_folders_behind_gate():
    code = "\n".join(l for l in R.render().splitlines() if not l.lstrip().startswith("#"))
    for papka in ("try-pokaz", "try-klassifajdy", "etazhi-sotnya-a6/dimg"):
        assert f"handle_path /test/{papka}/* {{" in code and f"root * /srv/test/{papka}\n" in code, papka
        assert code.index("import test_gate") < code.index(f"/test/{papka}/*"), "обработчик старого Try — только после ворот"
    assert "browse" not in code and "root * /srv/test\n" not in code, "ни списка папки, ни всего /test/ целиком"
    assert code.count("handle_path /test/") == 3 and "X-Robots-Tag" in code
    assert "/srv/test/etazhi-sotnya-a6\n" not in code, "из etazhi-sotnya-a6 — только dimg"


@needs_caddy
def test_old_try_pages_gate_two_folders_only(caddy):
    for p in ("/test/try-pokaz/", "/test/try-klassifajdy/index.html", "/test/try-pokaz"):
        assert caddy.ask("GET", p)[0] == 403, p                                   # без ссылки и куки — закрыто, как всё на стенде
    st, h, body = caddy.ask("GET", "/test/try-pokaz/", headers=COOKIE)
    assert st == 200 and "STARYJ-POKAZ" in body and h.get("x-robots-tag") == "noindex, nofollow"
    st, _, body = caddy.ask("GET", "/test/try-klassifajdy/", headers=COOKIE)
    assert st == 200 and "STARYJ-KLASSIFAJDY" in body
    assert caddy.ask("GET", "/test/try-pokaz/pokaz.json", headers=COOKIE)[0] == 200
    assert caddy.ask("GET", "/test/etazhi-sotnya-a6/dimg/a.jpg", headers=COOKIE)[2] == "DIMG-OK"
    assert caddy.ask("GET", "/test/etazhi-sotnya-a6/dimg/a.jpg")[0] == 403
    assert "SEKRET-A6" not in caddy.ask("GET", "/test/etazhi-sotnya-a6/sekret.json", headers=COOKIE)[2]
    st, h, _ = caddy.ask("GET", "/test/try-klassifajdy?ru=&lang=ru", headers=COOKIE)
    assert st == 308 and h["location"].startswith("/test/try-klassifajdy/"), (st, h.get("location"))
    for p in ("/test/drugaya/index.html", "/test/drugaya/", "/test/try-pokaz/../drugaya/index.html", "/test/"):
        st, _, body = caddy.ask("GET", p, headers=COOKIE)
        assert "SEKRET-DRUGOJ-PAPKI" not in body and st != 200, (p, st)           # соседняя папка и корень /test/ не отдаются


# ── Z177-n88 (владелец TG 999/1000): стенд без ключа — переключатель TEST_GATE ──

def test_gate_on_po_umolchaniyu_i_off_bez_vorot():
    on, off = R.render(), R.render(gate="off")
    assert R.render(gate="on") == on and "rt_k=" in on and "Нет доступа" in on and "X-Test-Gate" not in on, "on — как было, без новых заголовков"
    for nuzhno in ("Content-Security-Policy", "Referrer-Policy", 'respond "Не тот адрес" 421', "import test_gate"):
        assert nuzhno in off, f"в режиме off пропало: {nuzhno}"
    for lishnee in ("rt_k=", "Нет доступа", "@gate_link", "@gate_closed", "Set-Cookie", "{$TEST_ACCESS_TOKEN}", "{$TEST_ACCESS_EXPIRES}"):
        assert lishnee not in off, f"в режиме off остались ворота: {lishnee}"
    assert 'X-Test-Gate "off"' in off
    # off не открывает ничего сверх ворот: тот же сайт, те же обработчики, чужой Host по-прежнему 421, заглушки кадров на месте
    assert off.count("respond \"Не тот адрес\" 421") == on.count("respond \"Не тот адрес\" 421") and "draft_stub" in off
    with pytest.raises(AssertionError):
        R.render(gate="vkl")


@pytest.mark.parametrize("znach,ozhid", [("off", "off"), (" OFF ", "off"), ('"off"', "off"), ("on", "on"), ("", "on"), ("0", "on"), ("false", "on"), ("offf", "on"), ("no", "on")])
def test_rezhim_vorot_tolko_tochnoe_off_otkryvaet(znach, ozhid):
    assert R.rezhim_vorot(env={"TEST_GATE": znach}) == ozhid


def test_rezhim_vorot_istochniki_i_otkaz_v_zakrytoe(tmp_path):
    assert R.rezhim_vorot(env={}, env_dir=str(tmp_path)) == "on", "нет stend.env — закрыто"
    (tmp_path / "stend.env").write_text("A=1\nTEST_GATE=on\nSECRET=zzz\nTEST_GATE=off\n")
    assert R.rezhim_vorot(env={}, env_dir=str(tmp_path)) == "off", "последняя запись главнее (как у shell `. файл`)"
    assert R.rezhim_vorot(env={"TEST_ENV_DIR": str(tmp_path)}) == "off"
    assert R.rezhim_vorot("on", env={"TEST_GATE": "off"}, env_dir=str(tmp_path)) == "on", "аргумент главнее env и файла"
    assert R.rezhim_vorot(env={"TEST_GATE": "on"}, env_dir=str(tmp_path)) == "on", "env главнее файла"
    (tmp_path / "stend.env").write_text("A=1\n# TEST_GATE=off\n  TEST_GATE=off\n")
    assert R.rezhim_vorot(env={}, env_dir=str(tmp_path)) == "on", "закомментированное и с отступом — не считается"
    (tmp_path / "stend.env").chmod(0)
    if os.geteuid() != 0:
        assert R.rezhim_vorot(env={}, env_dir=str(tmp_path)) == "on", "файл не читается — закрыто"


def test_render_main_gate_off_i_chitaet_stend_env(tmp_path, capsys):
    (tmp_path / "stend.env").write_text("TEST_ACCESS_TOKEN=" + TOKEN + "\nTEST_GATE=off\n")
    os.environ["TEST_ENV_DIR"] = str(tmp_path)
    try:
        os.environ.pop("TEST_GATE", None)
        assert R.main([]) == 0
        out = capsys.readouterr().out
        assert 'X-Test-Gate "off"' in out and "rt_k=" not in out and TOKEN not in out, "ключ из stend.env в Caddyfile не попадает"
        assert R.main(["--gate", "on"]) == 0
        assert "rt_k=" in capsys.readouterr().out
    finally:
        os.environ.pop("TEST_ENV_DIR", None)


def test_stend_sh_ssylka_bez_klyucha_pri_gate_off(tmp_path):
    r = stend(tmp_path, "ssylka", env_extra={"TEST_GATE": "off", "TEST_PUBLIC_URL": "https://192.168.0.44:8443"})
    assert r.returncode == 0 and "?k=" not in r.stdout and TOKEN not in r.stdout and "https://192.168.0.44:8443/" in r.stdout, (r.stdout, r.stderr)
    r = stend(tmp_path / "b", "ssylka", env_extra={"TEST_PUBLIC_URL": "https://192.168.0.44:8443"}) if (tmp_path / "b").mkdir() is None else None
    assert r.returncode == 0 and f"/?k={TOKEN}" in r.stdout, "без TEST_GATE — ссылка с ключом, как было"
    r = stend(tmp_path / "c", "ssylka", env_extra={"TEST_GATE": "vkl"}) if (tmp_path / "c").mkdir() is None else None
    assert r.returncode == 0 and f"/?k={TOKEN}" in r.stdout, "не точное off — ссылка с ключом"


@needs_caddy
def test_gate_off_nastoyashchij_caddy_bez_klyucha(caddy_bez_klyucha):
    """Z177-n88: TEST_GATE=off — страницы и API доходят до приложения без ключа и куки (ответ приложения, не 403); /api/health открыт; чужой Host по-прежнему 421; куку ворот не ставит."""
    c = caddy_bez_klyucha
    for method, path in [("GET", "/try"), ("GET", "/"), ("GET", "/lk/vhod"), ("GET", "/api/health"), ("GET", "/demo/"), ("GET", "/try?k=lyuboe")]:
        st, h, body = c.ask(method, path)
        assert st != 403 and "Нет доступа" not in body and "set-cookie" not in h, (method, path, st)
        if not path.startswith("/demo"):      # статику /demo отдаёт file_server — его ответы идут мимо заголовков обработчиков сайта
            assert h.get("x-test-gate") == "off" and "content-security-policy" in h, (path, h)
    st, h, body = c.ask("GET", "/api/health")
    assert st == 200
    for hdrs in ({"Host": "evil.example"}, {"Host": "rem-lab.online"}):
        st, h, body = c.ask("GET", "/try", headers=hdrs)
        assert st == 421 and "UP:" not in body, ("чужой Host при off", hdrs, st)


@needs_caddy
def test_gate_on_po_umolchaniyu_nastoyashchij_caddy_ne_pomenyalsya(caddy):
    st, h, _ = caddy.ask("GET", "/try")
    assert st == 403 and "x-test-gate" not in h


# ── Z177-n54щ: страницы проверки конвейера (/lab/*) на стенде идут к приложению; в боевом файле их нет ──────────────────────────────────────────────────
LAB_OTKRYTO = ["/lab/mesh-audit", "/lab/mesh-check", "/lab/cutout-check", "/lab/z44-nekorrektnye", "/lab/mesh-audit/x",
               "/api/lab/mesh-audit/marks", "/api/lab/cutout-check/marks", "/api/lab/mesh-review/tasks", "/api/lab/z44-nekorrektnye/1",
               # директор 12:55: открыты ВСЕ /lab* и /api/lab/* (страницы зовут /api/lab/count; решает приложение)
               "/lab", "/lab/", "/lab/mesh-review", "/lab/mesh-auditX", "/api/lab/count", "/api/lab/review", "/api/lab/demo-modeli/marks", "/api/lab/mesh-auditX/x"]
LAB_ZAKRYTO = ["/api/lab", "/labX", "/lab-x", "/api/labX/count", "/calc", "/calc/remont", "/calc?x=1"]


def test_render_lab_proverka_only_in_stand_file_before_catch_all():
    prod = (ROOT / "caddy" / "Caddyfile.rem-lab").read_text(encoding="utf-8")
    assert "lab_proverka" not in prod and "/lab/mesh-audit" not in "\n".join(l for l in prod.splitlines() if not l.lstrip().startswith("#")), "боевой файл не тронут"
    out = R.render()
    assert out.count("\n\t@lab_proverka {\n") == 1 and "handle @lab_proverka {" in out
    assert R.LAB_STEND + R.KONEC_BLOKA in out and out.rindex(R.KONEC_BLOKA) > out.index("handle @lab_proverka"), "сразу перед последним «всё остальное — закрыто»"
    assert out.index("import test_gate") < out.index("@lab_proverka"), "после ворот (ворота — сниппет сайта)"
    m = re.search(r"@lab_proverka \{\n\t\tpath ([^\n]+)\n\t\tnot header Next-Action \*\n\t\}", out)
    assert m, "матчер: пути и запрет серверных действий"
    assert m.group(1).split() == ["/lab", "/lab/*", "/api/lab/*"], m.group(1)


def test_render_without_lab_block_if_prod_catch_all_changes(monkeypatch):
    # если боевой файл поменяет последний обработчик, рендер падает с понятным текстом, а не молча теряет «закрыто»
    monkeypatch.setattr(R, "KONEC_BLOKA", "\thandle {\n\t\trespond \"нет такого\" 404\n\t}\n")
    with pytest.raises(AssertionError, match="последнего"):
        R.render()


@needs_caddy
def test_lab_proverka_reaches_app_behind_gate_only(caddy):
    for p in LAB_OTKRYTO:
        st, _, body = caddy.ask("GET", p)
        assert st == 403 and "UP:" not in body, f"без ссылки закрыто: {p}"
        st, _, body = caddy.ask("GET", p, headers=COOKIE)
        assert st == 200 and body.startswith(f"UP:app GET {p}"), f"со ссылкой доходит до приложения: {p} ({st})"
    st, _, body = caddy.ask("POST", "/api/lab/mesh-audit/decisions", headers=COOKIE, body=b"{}")
    assert st == 200 and body.startswith("UP:app POST /api/lab/mesh-audit/decisions")
    for p in LAB_ZAKRYTO:
        st, _, body = caddy.ask("GET", p, headers=COOKIE)
        assert st == 404 and "UP:" not in body, f"остаётся закрытым: {p} ({st})"
    st, _, body = caddy.ask("POST", "/lab/mesh-audit", headers={**COOKIE, "Next-Action": "a" * 40}, body=b"{}")
    assert st == 404 and "UP:" not in body, "серверные действия не пускаем"


@needs_caddy
def test_lab_proverka_gate_off_reaches_app_without_key_closed_stays_closed(caddy_bez_klyucha):
    # режим TEST_GATE=off (a10, Z177-n88) × пропуск /lab* (Z177-n54щ): работают вместе, независимо
    c = caddy_bez_klyucha
    for p in LAB_OTKRYTO:
        st, _, body = c.ask("GET", p)
        assert st == 200 and body.startswith(f"UP:app GET {p}"), f"без ключа доходит до приложения: {p} ({st})"
    for p in LAB_ZAKRYTO:
        st, _, body = c.ask("GET", p)
        assert st == 404 and "UP:" not in body, f"остаётся закрытым и при gate=off: {p} ({st})"
    st, _, body = c.ask("POST", "/lab/mesh-audit", headers={"Next-Action": "a" * 40}, body=b"{}")
    assert st == 404 and "UP:" not in body, "серверные действия не пускаем и при gate=off"


# ── Z177-q10: модели страниц /lab/* на стенде ────────────────────────────────────────────────────────────────────────────
TOK_M = "0123456789abcdef"


def test_render_lab_modeli_only_in_stand_file_before_catch_all():
    prod = (ROOT / "caddy" / "Caddyfile.rem-lab").read_text(encoding="utf-8")
    assert "lab_modeli" not in prod and "mesh-audit/releases" not in "\n".join(l for l in prod.splitlines() if not l.lstrip().startswith("#")), "в боевом файле моделей /lab нет"
    out = R.render()
    assert out.count("\n\t@lab_modeli {\n") == 1 and "handle @lab_modeli {" in out
    assert R.LAB_MODELI + R.LAB_POSTERY + R.LAB_STEND + R.KONEC_BLOKA in out, "модели — перед страницами /lab, оба перед последним «всё остальное — закрыто»"
    assert out.index("import test_gate") < out.index("@lab_modeli"), "после ворот"
    assert "{16}" not in R.LAB_MODELI, "`{16}` Caddy прочёл бы как подстановку"
    assert R.render(gate="off").count("handle @lab_modeli {") == 1


@needs_caddy
def test_lab_modeli_glb_behind_gate_only(caddy):
    d = caddy.tmp / "test" / "mesh-audit" / "releases" / TOK_M
    (d / "sku_1").mkdir(parents=True)
    (d / "sku_1" / "model.glb").write_bytes(b"glTF-OK")
    (d / "sku_1" / "model.json").write_text("SEKRET-JSON")
    (d / "manifest.json").write_text("SEKRET-MANIFEST")
    p = f"/test/mesh-audit/releases/{TOK_M}/sku_1/model.glb"
    st, _, body = caddy.ask("GET", p)
    assert st == 403 and "glTF" not in body, "без ссылки закрыто"
    st, h, body = caddy.ask("GET", p, headers=COOKIE)
    assert st == 200 and body == "glTF-OK" and "noindex" in h.get("x-robots-tag", "")
    assert caddy.ask("HEAD", p, headers=COOKIE)[0] == 200
    for bad in (f"/test/mesh-audit/releases/{TOK_M}/manifest.json", f"/test/mesh-audit/releases/{TOK_M}/sku_1/model.json", f"/test/mesh-audit/releases/{TOK_M}/sku_1/",
                f"/test/mesh-audit/releases/{TOK_M}/", "/test/mesh-audit/releases/", f"/test/mesh-audit/releases/{TOK_M[:-1]}/sku_1/model.glb",
                f"/test/mesh-audit/releases/{TOK_M.upper()}/sku_1/model.glb", f"/test/mesh-audit/releases/{TOK_M}/../x/model.glb",
                f"/test/mesh-audit/releases/{TOK_M}/.hid/model.glb", f"/test/mesh-audit/releases/{TOK_M}/a/b/model.glb", "/test/mesh-audit/posters/x.png"):
        st, _, body = caddy.ask("GET", bad, headers=COOKIE)
        assert st in (400, 404) and "SEKRET" not in body and "glTF" not in body, (bad, st)
    st, _, _ = caddy.ask("POST", p, headers=COOKIE, body=b"{}")
    assert st == 404, "только GET/HEAD"


@needs_caddy
def test_lab_modeli_gate_off_without_key(caddy_bez_klyucha):
    d = caddy_bez_klyucha.tmp / "test" / "mesh-audit" / "releases" / TOK_M / "sku_1"
    d.mkdir(parents=True)
    (d / "model.glb").write_bytes(b"glTF-OK")
    st, _, body = caddy_bez_klyucha.ask("GET", f"/test/mesh-audit/releases/{TOK_M}/sku_1/model.glb")
    assert st == 200 and body == "glTF-OK"


@needs_caddy
def test_lab_viewer_js_reaches_app_behind_gate_only(caddy):
    p = "/vendor/model-viewer.min.js"
    st, _, body = caddy.ask("GET", p)
    assert st == 403 and "UP:" not in body, "без ссылки закрыто"
    st, _, body = caddy.ask("GET", p, headers=COOKIE)
    assert st == 200 and body.startswith("UP:app GET " + p), f"со ссылкой доходит до приложения ({st})"
    assert caddy.ask("HEAD", p, headers=COOKIE)[0] == 200
    for bad in ("/vendor/other.js", "/vendor/model-viewer.min.js.map", "/vendor/"):
        st, _, body = caddy.ask("GET", bad, headers=COOKIE)
        assert "UP:app" not in body, f"чужой файл /vendor не через этот обработчик: {bad} ({st})"
    assert caddy.ask("POST", p, headers=COOKIE, body=b"{}")[0] == 404, "только GET/HEAD"


@needs_caddy
def test_lab_viewer_js_gate_off_without_key(caddy_bez_klyucha):
    st, _, body = caddy_bez_klyucha.ask("GET", "/vendor/model-viewer.min.js")
    assert st == 200 and body.startswith("UP:app GET /vendor/model-viewer.min.js")


def test_render_lab_viewer_only_in_stand_file():
    prod = (ROOT / "caddy" / "Caddyfile.rem-lab").read_text(encoding="utf-8")
    assert "lab_viewer" not in prod, "боевой файл не трогаем"
    out = R.render()
    assert out.count("\n\t@lab_viewer {\n") == 1 and out.index("import test_gate") < out.index("@lab_viewer")


@needs_caddy
def test_lab_rsc_prefetch_of_calc_reaches_app_behind_gate_only(caddy):
    # подсказки меню Next: `?_rsc=…` к /calc (директор 12:55) — к приложению, но только они: сама страница /calc на стенде закрыта
    p = "/calc?_rsc=abc12"
    assert caddy.ask("GET", p)[0] == 403, "без ссылки закрыто"
    st, _, body = caddy.ask("GET", p, headers=COOKIE)
    assert st == 200 and body.startswith("UP:app GET /calc?_rsc=abc12"), (st, body[:40])
    assert caddy.ask("GET", "/lab?_rsc=abc12", headers=COOKIE)[1:][1].startswith("UP:app GET /lab?_rsc=abc12")
    for bad in ("/calc", "/calc/remont", "/calc?x=1", "/calcX?_rsc=1", "/estimates?_rsc=1"):
        st, _, body = caddy.ask("GET", bad, headers=COOKIE)
        assert st == 404 and "UP:" not in body, (bad, st)
    assert caddy.ask("POST", p, headers=COOKIE, body=b"{}")[0] == 404, "только GET/HEAD"


@needs_caddy
def test_lab_rsc_gate_off_without_key(caddy_bez_klyucha):
    st, _, body = caddy_bez_klyucha.ask("GET", "/calc?_rsc=abc12")
    assert st == 200 and body.startswith("UP:app GET /calc?_rsc=abc12")




# ── Z183: «готово N из M» на стенде — Caddy отдаёт готовые файлы моста (только чтение), псевдоним `draft` ──────────────────────
def test_compose_draft_alias_and_kadry_volume_readonly():
    c = compose_config()
    caddy = c["services"]["caddy"]
    assert caddy["networks"]["internal"]["aliases"] == ["draft"], "приложение спрашивает http://draft:8099 (адрес по умолчанию в коде)"
    assert "draft" not in c["services"], "службы кадров на стенде по-прежнему нет — имя только у Caddy"
    vols = [v for v in caddy["volumes"] if "/srv/kadry" in v]
    assert len(vols) == 1 and vols[0].endswith("/kadry-status:/srv/kadry:ro"), vols
    assert all(int(p["published"]) != 8099 for p in caddy["ports"]), "порт статуса наружу не публикуется"
    assert "kadry" not in json.dumps({n: s.get("volumes") for n, s in c["services"].items() if n != "caddy"}), "папку статуса видит только Caddy"


def test_caddyfile_kadry_block_one_handle_only():
    txt = R.render(kadry_port=18099)
    i = txt.index("http://:18099 {")
    blok = txt[i:]
    assert blok.count("file_server") == 1 and "reverse_proxy" not in blok and "root * /srv/kadry" in blok
    assert "path /render/cycles/tour-status" in blok and "method GET" in blok and "[A-Za-z0-9_-]{22}" in blok
    assert 'respond "Нет записи" 404' in blok
    assert "http://:8099 {" in R.render(), "по умолчанию — 8099"
    assert "{$TEST_ACCESS_TOKEN}" not in blok, "секретов в блоке статуса нет"


@needs_caddy
def test_kadry_answers_only_one_handle_by_id(caddy):
    s, h, body = caddy.ask_kadry("GET", f"/render/cycles/tour-status?trial={KADRY_ID}")
    assert s == 200 and json.loads(body) == {"total": 2, "ready": 1, "rooms": []}
    assert h["content-type"].startswith("application/json") and h["cache-control"] == "no-store"
    other = "ZyXwVuTsRqPoNmLkJiHgFe"
    for method, path in [
        ("GET", f"/render/cycles/tour-status?trial={other}"),                     # номер правильный, файла нет
        ("GET", "/render/cycles/tour-status?trial=sekret"),                       # чужой файл папки по имени — нет (не 22 знака)
        ("GET", "/render/cycles/tour-status?trial=../../etc/passwd"),
        ("GET", "/render/cycles/tour-status?trial=..%2F..%2Fsekret"),
        ("GET", "/render/cycles/tour-status?trial=" + KADRY_ID[:21]),
        ("GET", "/render/cycles/tour-status?trial=" + KADRY_ID + "x"),
        ("GET", f"/render/cycles/tour-status?trial={KADRY_ID}&x=1"),              # лишний параметр
        ("GET", f"/render/cycles/tour-status?x=1&trial={KADRY_ID}"),
        ("GET", f"/render/cycles/tour-status?trial={KADRY_ID}&trial={other}"),
        ("GET", f"/render/cycles/tour-status/?trial={KADRY_ID}"),
        ("GET", f"/render/cycles/tour-status/x?trial={KADRY_ID}"),
        ("GET", f"/{KADRY_ID}.json"),                                              # файл напрямую по пути — нет
        ("GET", "/sekret.json"),
        ("GET", "/"),
        ("POST", f"/render/cycles/tour-status?trial={KADRY_ID}"),
        ("PUT", f"/render/cycles/tour-status?trial={KADRY_ID}"),
        ("GET", "/render/cycles"),
    ]:
        s, h, body = caddy.ask_kadry(method, path)
        assert s == 404 and "SEKRET" not in body and "passwd" not in body, (method, path, s)


# ── Z426 (слияние моста кадров Z183 с TEST_GATE Z177-n88): оба блока в одном Caddyfile ───────────────────────────────

def test_gate_off_i_blok_kadry_rabotayut_vmeste():
    """Режим ворот (on|off) не трогает блок статуса кадров, а блок кадров — ворота: в обоих режимах он один, в конце и одинаковый."""
    off, on = R.render(gate="off", kadry_port=18099), R.render(gate="on", kadry_port=18099)
    assert "X-Test-Gate" in off and "rt_k=" not in off and "Нет доступа" not in off, "off: ворота сняты, как у a10"
    assert "rt_k=" in on and "Нет доступа" in on and "X-Test-Gate" not in on, "on: ворота как были"
    for txt in (on, off):
        assert txt.count("http://:18099 {") == 1, "блок статуса кадров ровно один"
    assert off[off.index("http://:18099 {"):] == on[on.index("http://:18099 {"):], "блок кадров от режима ворот не зависит"
    assert R.render(gate="off") == R.render(gate="off", kadry_port=R.KADRY_PORT), "порт по умолчанию — 8099"


# ── Z177-n88л: постеры карточек /lab/mesh-* на стенде ────────────────────────────────────────────────────────────────────
def test_render_lab_postery_only_in_stand_file():
    prod = (ROOT / "caddy" / "Caddyfile.rem-lab").read_text(encoding="utf-8")
    assert "lab_postery" not in prod
    out = R.render()
    assert out.count("\n\t@lab_postery {\n") == 1 and "handle @lab_postery {" in out
    assert out.index("import test_gate") < out.index("@lab_postery"), "после ворот"
    assert "{16}" not in R.LAB_POSTERY and R.render(gate="off").count("handle @lab_postery {") == 1


@needs_caddy
def test_lab_postery_behind_gate_only(caddy):
    for kind in ("posters", "posters-hd", "foto", "vyrezki"):
        d = caddy.tmp / "test" / "mesh-audit" / kind
        d.mkdir(parents=True)
        (d / "a_1.webp").write_bytes(b"IMG-" + kind.encode())
        (d / "secret.txt").write_text("SEKRET-TXT")
    for kind in ("posters", "posters-hd", "foto", "vyrezki"):
        p = f"/test/mesh-audit/{kind}/a_1.webp"
        st, _, body = caddy.ask("GET", p)
        assert st == 403 and "IMG" not in body, "без ссылки закрыто"
        st, h, body = caddy.ask("GET", p, headers=COOKIE)
        assert st == 200 and body == "IMG-" + kind and "noindex" in h.get("x-robots-tag", "")
        assert caddy.ask("HEAD", p, headers=COOKIE)[0] == 200
        for bad in (f"/test/mesh-audit/{kind}/secret.txt", f"/test/mesh-audit/{kind}/", f"/test/mesh-audit/{kind}/../releases/x.webp", f"/test/mesh-audit/{kind}/sub/a_1.webp",
                    f"/test/mesh-audit/{kind}/.hid.webp", f"/test/mesh-audit/{kind}X/a_1.webp"):
            st, _, body = caddy.ask("GET", bad, headers=COOKIE)
            assert st in (400, 404) and "SEKRET" not in body and "IMG" not in body, (bad, st)
    st, _, _ = caddy.ask("POST", "/test/mesh-audit/posters/a_1.webp", headers=COOKIE, body=b"{}")
    assert st == 404, "только GET/HEAD"
