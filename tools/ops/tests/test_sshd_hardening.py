"""Z101 · Б2/Б5: правка sshd прода — `infra/server/hardening/sshd/` (drop-in + скрипт `sshd-hardening.sh`) на подставных sshd / systemctl / systemd-run / ss.
Зачем: ошибка в sshd на единственном входе = сервер потерян. Проверено: авто-откат ставится ДО правки и до reload, `sshd -t` стоит перед reload, сбой любого шага откатывает,
нужное применилось, а неизменяемое (root по ключу, порты, проброс -R туннеля) — нет; файл с именем «00-» побеждает соседей (у sshd первое значение главнее).
Запуск: python3 -m pytest tools/ops/tests/test_sshd_hardening.py"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
DIR = ROOT / "infra" / "server" / "hardening" / "sshd"
SCRIPT = DIR / "sshd-hardening.sh"
CONF = DIR / "00-remlab-hardening.conf"
_spec = importlib.util.spec_from_file_location("hardening_conf_check", ROOT / "tools" / "ops" / "hardening_conf_check.py")
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)

FAKE_SSHD = r'''#!/usr/bin/env python3
import glob, json, os, sys
log = os.environ["FAKE_LOG"]
open(log, "a").write("sshd " + " ".join(sys.argv[1:]) + "\n")
dd = os.environ["DROPIN_DIR"]
files = sorted(glob.glob(os.path.join(dd, "*.conf")))
if sys.argv[1] == "-t":
    if os.environ.get("FAKE_T_FAIL"): sys.exit(1)
    for f in files:
        if "INVALIDKEYWORD" in open(f).read(): sys.exit(1)
    sys.exit(0)
if sys.argv[1] == "-T":
    base = json.load(open(os.environ["FAKE_BASE"]))
    out = {}
    for f in files:
        for line in open(f):
            line = line.strip()
            if not line or line.startswith("#"): continue
            k, _, v = line.partition(" ")
            k = k.lower()
            if k == "port": out.setdefault("port", []); v not in out["port"] and out["port"].append(v)
            elif k not in out: out[k] = [v.strip()]
    for k, vs in base.items():
        if k == "port":
            out.setdefault("port", [])
            for v in vs:
                if v not in out["port"]: out["port"].append(v)
        elif k not in out: out[k] = vs
    for k in sorted(out):
        for v in out[k]: print(k, v)
    sys.exit(0)
sys.exit(3)
'''
FAKE_SYSTEMCTL = '''#!/usr/bin/env bash
echo "systemctl $*" >> "$FAKE_LOG"
[ "$1" = "reload" ] && [ -n "${FAKE_RELOAD_FAIL:-}" ] && exit 1
[ "$1" = "is-active" ] && [ -n "${FAKE_INACTIVE:-}" ] && exit 3
exit 0
'''
FAKE_SYSRUN = '''#!/usr/bin/env bash
echo "systemd-run $*" >> "$FAKE_LOG"
[ -z "${FAKE_SYSRUN_FAIL:-}" ]
'''
FAKE_SS = '''#!/usr/bin/env bash
case "$*" in
  *established*) echo "0 0 10.0.0.1:22 1.2.3.4:55555" ;;
  *) for p in ${FAKE_LISTEN:-22 22222}; do echo "LISTEN 0 128 0.0.0.0:$p 0.0.0.0:*"; done ;;
esac
'''
BASE = {
    "port": ["22", "22222"], "permitrootlogin": ["without-password"], "pubkeyauthentication": ["yes"], "passwordauthentication": ["no"],
    "kbdinteractiveauthentication": ["yes"], "maxauthtries": ["6"], "x11forwarding": ["yes"], "allowtcpforwarding": ["yes"], "allowstreamlocalforwarding": ["yes"],
    "gatewayports": ["clientspecified"], "clientaliveinterval": ["30"], "clientalivecountmax": ["3"], "usepam": ["yes"], "permitemptypasswords": ["no"],
    "authorizedkeysfile": [".ssh/authorized_keys .ssh/authorized_keys2"],
}


@pytest.fixture
def env(tmp_path):
    for name, text in (("sshd", FAKE_SSHD), ("systemctl", FAKE_SYSTEMCTL), ("systemd-run", FAKE_SYSRUN), ("ss", FAKE_SS)):
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    dd = tmp_path / "sshd_config.d"
    dd.mkdir()
    (dd / "99-ports.conf").write_text("Port 22\n")
    (dd / "remlab-keepalive.conf").write_text("ClientAliveInterval 30\nClientAliveCountMax 3\n")
    (tmp_path / "sshd_config").write_text("Port 22222\nPasswordAuthentication no\n")
    (tmp_path / "authorized_keys").write_text("# комментарий\nssh-ed25519 AAAAC3Nza-test root@test\n")
    (tmp_path / "base.json").write_text(json.dumps(BASE))
    e = dict(os.environ)
    e.update(SSHD=str(tmp_path / "sshd"), SYSTEMCTL=str(tmp_path / "systemctl"), SYSRUN=str(tmp_path / "systemd-run"), SS=str(tmp_path / "ss"),
             DROPIN_DIR=str(dd), SSHD_CONFIG=str(tmp_path / "sshd_config"), BACKUP_DIR=str(tmp_path / "backup"), ROOT_AK=str(tmp_path / "authorized_keys"),
             FAKE_LOG=str(tmp_path / "calls.log"), FAKE_BASE=str(tmp_path / "base.json"), B5_NO_ROOT_CHECK="1")
    for k in ("FAKE_T_FAIL", "FAKE_RELOAD_FAIL", "FAKE_INACTIVE", "FAKE_SYSRUN_FAIL", "FAKE_LISTEN", "SRC"):
        e.pop(k, None)
    return e, tmp_path, dd


def run(mode, e, **extra):
    return subprocess.run(["bash", str(SCRIPT), mode], capture_output=True, text=True, env={**e, **extra}, timeout=60)


def calls(tmp):
    p = tmp / "calls.log"
    return p.read_text().splitlines() if p.exists() else []


def eff(e):
    out = subprocess.run([e["SSHD"], "-T"], capture_output=True, text=True, env=e).stdout
    d: dict[str, list[str]] = {}
    for l in out.splitlines():
        k, _, v = l.partition(" ")
        d.setdefault(k, []).append(v)
    return d


DROP = "00-remlab-hardening.conf"


# ── файл и проверка в репо ──

def test_fajl_chistyj():
    assert hc.check_sshd() == []


def test_fajl_tolko_chetyre_klyucha():
    keys = [l.split()[0] for l in CONF.read_text().splitlines() if l.strip() and not l.startswith("#")]
    assert sorted(keys) == ["KbdInteractiveAuthentication", "MaxAuthTries", "PasswordAuthentication", "X11Forwarding"]


def mut(tmp_path, text, name="00-remlab-hardening.conf"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return hc.check_sshd(p)


@pytest.mark.parametrize("old,new,frag", [
    ("PasswordAuthentication no", "PasswordAuthentication yes", "passwordauthentication"),
    ("KbdInteractiveAuthentication no", "KbdInteractiveAuthentication yes", "kbdinteractiveauthentication"),
    ("MaxAuthTries 3", "MaxAuthTries 6", "maxauthtries"),
    ("X11Forwarding no", "X11Forwarding yes", "x11forwarding"),
    ("X11Forwarding no", "X11Forwarding no\nX11Forwarding no", "повторён"),
])
def test_fajl_plohoe_znachenie(tmp_path, old, new, frag):
    assert any(frag in b for b in mut(tmp_path, CONF.read_text().replace(old, new)))


@pytest.mark.parametrize("extra", ["Port 2222", "Match User tunnel", "PermitRootLogin no", "AllowTcpForwarding no", "AllowUsers root", "GatewayPorts no", "UsePAM no",
                                   "AuthenticationMethods publickey,password", "ClientAliveInterval 5", "ListenAddress 10.0.0.1", "ForceCommand /bin/false", "Banner /etc/x"])
def test_fajl_zapreshchennye_klyuchi(tmp_path, extra):
    bad = mut(tmp_path, CONF.read_text() + extra + "\n")
    assert bad, extra


def test_imya_fajla(tmp_path):
    assert any("00-" in b for b in mut(tmp_path, CONF.read_text(), "remlab-hardening.conf"))
    assert any("00-" in b for b in mut(tmp_path, CONF.read_text(), "00-remlab-hardening.txt"))


def test_skript_proverka_v_repo_lovit_opasnoe(tmp_path):
    text = SCRIPT.read_text(encoding="utf-8")
    for old, new in (('"$SYSTEMCTL" reload "$SVC" || fail_back', '"$SYSTEMCTL" restart "$SVC" || fail_back'),):
        p = tmp_path / "s.sh"
        p.write_text(text.replace(old, new, 1), encoding="utf-8")
        assert hc.check_sshd(CONF, p), "restart вместо reload должен ловиться"
    # авто-откат после reload
    t1, t2 = '"$SYSRUN" --on-active', '"$SYSTEMCTL" reload "$SVC" || fail_back'
    swapped = text.replace(t1, "@@T@@", 1).replace(t2, t1, 1).replace("@@T@@", t2, 1)
    p.write_text(swapped, encoding="utf-8")
    assert any("ДО перезагрузки" in b for b in hc.check_sshd(CONF, p))


def test_sintaksis_i_bit():
    assert subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True).returncode == 0
    assert os.stat(SCRIPT).st_mode & stat.S_IXUSR, "нет бита исполнения (scp его снимает)"


def test_plan_ne_trebuet_root_i_nichego_ne_delaet(env):
    e, tmp, dd = env
    e = {k: v for k, v in e.items() if k != "B5_NO_ROOT_CHECK"}
    r = run("plan", e)
    assert r.returncode == 0 and "авто-откат" in r.stdout and "PasswordAuthentication no" in r.stdout
    assert not (dd / DROP).exists() and calls(tmp) == [] and not (tmp / "backup").exists()


# ── apply / otkat ──

def test_apply_uspeh(env):
    e, tmp, dd = env
    r = run("apply", e)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (dd / DROP).read_text() == CONF.read_text() and stat.S_IMODE(os.stat(dd / DROP).st_mode) == 0o644
    d = eff(e)
    assert d["passwordauthentication"] == ["no"] and d["kbdinteractiveauthentication"] == ["no"] and d["maxauthtries"] == ["3"] and d["x11forwarding"] == ["no"]
    assert d["allowtcpforwarding"] == ["yes"] and d["gatewayports"] == ["clientspecified"] and d["permitrootlogin"] == ["without-password"]
    assert d["port"] == ["22", "22222"]
    # копия «до»
    assert (tmp / "backup" / "sshd_config").exists() and (tmp / "backup" / "sshd_config.d" / "99-ports.conf").exists() and (tmp / "backup" / "sshd-T-do.txt").exists()
    assert not (tmp / "backup" / "sshd_config.d" / DROP).exists(), "копия должна быть «до» правки"
    assert not list(dd.glob(".*tmp")), "временный файл остался"
    assert "systemctl stop z101-b5-revert.timer" in r.stdout and "НОВАЯ сессия" in r.stdout


def test_apply_poryadok_vyzovov(env):
    e, tmp, dd = env
    assert run("apply", e).returncode == 0
    c = calls(tmp)
    i_run = next(i for i, x in enumerate(c) if x.startswith("systemd-run"))
    i_reload = next(i for i, x in enumerate(c) if x.startswith("systemctl reload"))
    i_t_after = max(i for i, x in enumerate(c) if x == "sshd -t")
    assert "--on-active=5m" in c[i_run] and "--unit=z101-b5-revert" in c[i_run] and c[i_run].endswith("otkat")
    assert i_run < i_reload and i_t_after < i_reload, c           # авто-откат и sshd -t — до reload
    assert sum(x.startswith("systemctl reload") for x in c) == 1
    assert not any(x.startswith(("systemctl restart", "systemctl stop ssh")) for x in c)
    # после reload — служба активна
    assert any(x.startswith("systemctl is-active") for x in c[i_reload:])


def test_apply_bez_taimera_nichego_ne_menyaet(env):
    e, tmp, dd = env
    r = run("apply", e, FAKE_SYSRUN_FAIL="1")
    assert r.returncode == 1 and "ничего не менял" in r.stdout
    assert not (dd / DROP).exists() and not any(x.startswith("systemctl reload") for x in calls(tmp))


def test_apply_bez_klyuchej_root_otkaz(env):
    e, tmp, dd = env
    (tmp / "authorized_keys").write_text("# пусто\n\n")
    r = run("apply", e)
    assert r.returncode == 1 and "нет ключей" in r.stdout
    assert not (dd / DROP).exists() and not any(x.startswith("systemd-run") for x in calls(tmp))


def test_apply_sshd_t_do_pravki_krasnyj(env):
    e, tmp, dd = env
    r = run("apply", e, FAKE_T_FAIL="1")
    assert r.returncode == 1 and "ДО правки" in r.stdout
    assert not (dd / DROP).exists() and not any(x.startswith(("systemd-run", "systemctl")) for x in calls(tmp))


def test_apply_sshd_t_posle_pravki_krasnyj_otkat(env):
    e, tmp, dd = env
    bad_src = tmp / "bad.conf"
    bad_src.write_text(CONF.read_text() + "INVALIDKEYWORD yes\n")
    r = run("apply", e, SRC=str(bad_src))
    assert r.returncode == 1 and "sshd -t не принял" in r.stdout
    assert not (dd / DROP).exists()
    # reload: только откатный (после удаления файла), не «боевой» с плохим файлом
    c = calls(tmp)
    assert sum(x.startswith("systemctl reload") for x in c) == 1


@pytest.mark.parametrize("extra,frag", [
    ("AllowTcpForwarding no", "allowtcpforwarding"),
    ("GatewayPorts no", "gatewayports"),
    ("PermitRootLogin yes", "permitrootlogin"),
    ("ClientAliveInterval 300", "clientaliveinterval"),
])
def test_apply_menyaet_neizmenyaemoe_otkat(env, extra, frag):
    e, tmp, dd = env
    src = tmp / "src.conf"
    src.write_text(CONF.read_text() + extra + "\n")
    r = run("apply", e, SRC=str(src))
    assert r.returncode == 1 and "изменилось, а не должно" in r.stdout and frag in r.stdout
    assert not (dd / DROP).exists()
    assert sum(x.startswith("systemctl reload") for x in calls(tmp)) == 1   # боевого reload не было — только откатный


def test_apply_ne_primenilos_iz_za_poryadka_imen(env):
    """Файл раньше нашего по алфавиту уже задаёт MaxAuthTries 6 — наш не победит: apply обязан это увидеть и откатиться."""
    e, tmp, dd = env
    (dd / "00-aaa.conf").write_text("MaxAuthTries 6\n")
    r = run("apply", e)
    assert r.returncode == 1 and "maxauthtries" in r.stdout and "не так" in r.stdout
    assert not (dd / DROP).exists() and (dd / "00-aaa.conf").exists()


def test_apply_nash_fajl_pobezhdaet_pozdnie(env):
    e, tmp, dd = env
    (dd / "10-cloud.conf").write_text("PasswordAuthentication yes\nMaxAuthTries 10\nX11Forwarding yes\n")
    r = run("apply", e)
    assert r.returncode == 0, r.stdout
    assert eff(e)["maxauthtries"] == ["3"] and eff(e)["passwordauthentication"] == ["no"]


def test_apply_reload_upal_otkat(env):
    e, tmp, dd = env
    r = run("apply", e, FAKE_RELOAD_FAIL="1")
    assert r.returncode == 1 and "reload ssh не прошёл" in r.stdout and not (dd / DROP).exists()


def test_apply_sluzhba_ne_aktivna_posle_reload(env):
    e, tmp, dd = env
    r = run("apply", e, FAKE_INACTIVE="1")
    assert r.returncode == 1 and "не активна" in r.stdout and not (dd / DROP).exists()


def test_apply_povtor_ne_zatiraet_kopiyu(env):
    e, tmp, dd = env
    assert run("apply", e).returncode == 0
    marker = tmp / "backup" / "marker"
    marker.write_text("x")
    (tmp / "backup" / "sshd-T-do.txt").write_text("до-первоe")
    assert run("apply", e).returncode == 0
    assert marker.exists() and (tmp / "backup" / "sshd-T-do.txt").read_text() == "до-первоe"


def test_otkat_ubiraet_tolko_nash_fajl(env):
    e, tmp, dd = env
    assert run("apply", e).returncode == 0
    r = run("otkat", e)
    assert r.returncode == 0, r.stdout
    assert not (dd / DROP).exists() and (dd / "99-ports.conf").exists() and (dd / "remlab-keepalive.conf").exists()
    assert calls(tmp)[-1].startswith("systemctl reload")
    assert eff(e)["maxauthtries"] == ["6"]


def test_otkat_bez_fajla_ne_padaet(env):
    e, tmp, dd = env
    assert run("otkat", e).returncode == 0


def test_otkat_sshd_t_krasnyj_ne_perezagruzhaet(env):
    e, tmp, dd = env
    r = run("otkat", e, FAKE_T_FAIL="1")
    assert r.returncode == 1 and not any(x.startswith("systemctl reload") for x in calls(tmp))


def test_trebuet_root(env):
    e, tmp, dd = env
    if os.getuid() == 0:
        pytest.skip("тест запущен от root")
    e = {k: v for k, v in e.items() if k != "B5_NO_ROOT_CHECK"}
    for mode in ("apply", "otkat"):
        r = run(mode, e)
        assert r.returncode == 2 and "нужен root" in r.stdout, mode
    assert not (dd / DROP).exists() and calls(tmp) == []


# ── proverka (чтение) ──

def test_proverka_do_krasnaya_posle_zelenaya(env):
    e, tmp, dd = env
    r = run("proverka", e)
    assert r.returncode == 1 and "НЕ ПРИМЕНЕНО" in r.stdout
    assert run("apply", e).returncode == 0
    r = run("proverka", e)
    assert r.returncode == 0, r.stdout
    assert "ok: passwordauthentication no" in r.stdout and "ok: порт 22222 слушается" in r.stdout and "ключей у root: 1" in r.stdout


def test_proverka_krasnaya_esli_tunnel_slomam(env):
    e, tmp, dd = env
    assert run("apply", e).returncode == 0
    base = dict(BASE, allowtcpforwarding=["no"])
    (tmp / "base.json").write_text(json.dumps(base))
    r = run("proverka", e)
    assert r.returncode == 1 and "туннель 8601" in r.stdout


def test_proverka_krasnaya_esli_port_ne_slushaetsya(env):
    e, tmp, dd = env
    assert run("apply", e).returncode == 0
    r = run("proverka", e, FAKE_LISTEN="22")
    assert r.returncode == 1 and "порт 22222 не слушается" in r.stdout


def test_proverka_nichego_ne_menyaet(env):
    e, tmp, dd = env
    run("proverka", e)
    assert not (dd / DROP).exists() and not (tmp / "backup").exists()
    assert not any(x.startswith(("systemctl", "systemd-run")) for x in calls(tmp))


def test_neizvestnyj_rezhim():
    assert subprocess.run(["bash", str(SCRIPT), "x"], capture_output=True, text=True).returncode == 2
