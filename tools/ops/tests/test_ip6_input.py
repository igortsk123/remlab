"""Z101 · Б4: фильтр IPv6 на входе прода — `infra/server/hardening/firewall/ip6-input.sh` (проверка плана + прогон с подставным ip6tables и systemd-run).
Зачем: скрипт ставит `policy DROP` на живом сервере с единственным входом по ssh; ошибка = потеря входа. Здесь проверено: DROP последней, авто-откат ставится ДО правок,
сбой на любом шаге откатывает всё, откат не трогает чужие правила, открыты ровно нужные порты (80 и 2222 закрыты), сохранение не затирает прежний файл.
Запуск: python3 -m pytest tools/ops/tests/test_ip6_input.py"""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "infra" / "server" / "hardening" / "firewall" / "ip6-input.sh"
_spec = importlib.util.spec_from_file_location("hardening_conf_check", ROOT / "tools" / "ops" / "hardening_conf_check.py")
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)

FAKE_IP6T = r'''#!/usr/bin/env python3
import json, os, sys
st = os.environ["FAKE_STATE"]
d = json.load(open(st))
a = sys.argv[1:]
fail_on = os.environ.get("FAKE_FAIL_ON", "")
def save(): json.dump(d, open(st, "w"))
if a[:2] == ["-S", "INPUT"]:
    print("-P INPUT " + d["policy"])
    for r in d["rules"]: print("-A INPUT " + " ".join(r))
elif a[:2] == ["-C", "INPUT"]:
    sys.exit(0 if a[2:] in d["rules"] else 1)
elif a[:2] == ["-A", "INPUT"]:
    if fail_on and fail_on in " ".join(a): sys.exit(1)
    d["rules"].append(a[2:]); save()
elif a[:2] == ["-D", "INPUT"]:
    n = int(a[2]); del d["rules"][n - 1]; save()
elif a[:1] == ["-P"] and a[1] == "INPUT":
    if a[2] == "DROP" and os.environ.get("FAKE_FAIL_POLICY"): sys.exit(1)
    d["policy"] = a[2]; save()
elif a[:2] == ["-L", "INPUT"]:
    for i, r in enumerate(d["rules"], 1):
        tag = next((r[j + 1] for j, x in enumerate(r) if x == "--comment"), "")
        print(f"{i} ACCEPT all -- ::/0 ::/0 /* {tag} */ " + " ".join(r))
else:
    sys.exit(3)
'''
FAKE_SYSRUN = '''#!/usr/bin/env bash
echo "$@" >> "$FAKE_SYSRUN_LOG"
[ -z "${FAKE_SYSRUN_FAIL:-}" ]
'''


@pytest.fixture
def env(tmp_path):
    (tmp_path / "ip6tables").write_text(FAKE_IP6T)
    (tmp_path / "systemd-run").write_text(FAKE_SYSRUN)
    for n in ("ip6tables", "systemd-run"):
        (tmp_path / n).chmod(0o755)
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"policy": "ACCEPT", "rules": []}))
    e = dict(os.environ)
    e.update(IP6T=str(tmp_path / "ip6tables"), SYSRUN=str(tmp_path / "systemd-run"), FAKE_STATE=str(state), FAKE_SYSRUN_LOG=str(tmp_path / "sysrun.log"),
             B4_NO_ROOT_CHECK="1", RULES_V6=str(tmp_path / "rules.v6"), BAK_V6=str(tmp_path / "rules.v6.bak"))
    for k in ("FAKE_FAIL_ON", "FAKE_FAIL_POLICY", "FAKE_SYSRUN_FAIL"):
        e.pop(k, None)
    return e, state, tmp_path


def run(mode, e, **extra):
    return subprocess.run(["bash", str(SCRIPT), mode], capture_output=True, text=True, env={**e, **extra}, timeout=60)


def st(state):
    return json.loads(state.read_text())


N_RULES = 15


# ── план и его проверка ──

def test_plan_chistyj():
    assert hc.check_ip6() == []


def test_plan_drop_poslednej_i_chislo_pravil():
    out = subprocess.run(["bash", str(SCRIPT), "plan"], capture_output=True, text=True).stdout.strip().splitlines()
    cmds = [l for l in out if not l.startswith("#")]
    assert cmds[-1].endswith("-P INPUT DROP") and len(cmds) == N_RULES + 1
    assert all(" -j ACCEPT" in c and "remlab-z101-b4" in c for c in cmds[:-1])


def mutate(tmp_path, old, new):
    text = SCRIPT.read_text(encoding="utf-8")
    assert old in text, old
    p = tmp_path / "ip6-mut.sh"
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    return hc.check_ip6(p)


@pytest.mark.parametrize("old,new,frag", [
    ('"-p tcp -m multiport --dports 22,22222"', '"-p tcp --dport 22222"', "открытые tcp-порты"),                       # потерян ssh 22
    ('"-p tcp -m multiport --dports 8444,9443"', '"-p tcp --dport 8444"', "открытые tcp-порты"),                       # закрыт VPN
    ('"-p tcp --dport 8443"', '"-p tcp --dport 8443"\n  "-p tcp --dport 80"', "закрываем намеренно"),                   # открыта заглушка
    ('"-p tcp --dport 8443"', '"-p tcp --dport 8443"\n  "-p tcp --dport 2222"', "закрываем намеренно"),                 # открыта панель
    ('"-p tcp --dport 8443"', '"-p tcp --dport 8443"\n  "-p tcp --dport 5432"', "открытые tcp-порты"),                 # лишний порт
    ('"-i lo"', '"-p tcp --dport 443"', "первым правилом должно быть"),
    ('"-m conntrack --ctstate RELATED,ESTABLISHED"', '"-p tcp --dport 443 -m state --state ESTABLISHED"', "RELATED,ESTABLISHED"),
    ('"-p ipv6-icmp --icmpv6-type neighbour-solicitation"', '"-p ipv6-icmp --icmpv6-type echo-reply"', "ICMPv6"),
    ('"-p ipv6-icmp --icmpv6-type router-advertisement"', '"-p ipv6-icmp --icmpv6-type echo-reply"', "ICMPv6"),
    ('  $IP6T -P INPUT DROP || { echo "ОШИБКА: policy DROP не встала', '  $IP6T -F || { echo "ОШИБКА: policy DROP не встала', "разрушающая"),
    ('echo "$IP6T -P INPUT DROP"', 'echo "$IP6T -P INPUT DROP"; echo "$IP6T -A INPUT -p tcp --dport 22 -m comment --comment remlab-z101-b4 -j ACCEPT"', "ПОСЛЕДНЕЙ"),
    ('PORTS_OPEN=" 22 22222 8444 9443 8443 443 "', 'PORTS_OPEN=" 22 22222 "', "PORTS_OPEN"),
    ('PORTS_CLOSED_ON_PURPOSE=" 80 2222 "', 'PORTS_CLOSED_ON_PURPOSE=" 80 "', "PORTS_CLOSED"),
])
def test_proverka_plana_lovit_oshibki(tmp_path, old, new, frag):
    bad = mutate(tmp_path, old, new)
    assert any(frag in b for b in bad), bad


def test_skript_ne_razrushaet():
    code = "\n".join(l.split("#", 1)[0] for l in SCRIPT.read_text(encoding="utf-8").splitlines() if not l.lstrip().startswith("#"))
    for bad in ("ip6tables -F", "$IP6T -F", "$IP6T -X", "$IP6T -Z", "-P FORWARD", "-P OUTPUT", "iptables ", "nft ", "kill", "rm -", "netfilter-persistent save", "netfilter-persistent reload"):
        assert bad not in code, bad
    import re
    # ip6tables-restore в коде — только проверка наличия и `--test` (на живую систему файл не загружается)
    assert all(re.match(r"ip6tables-restore( --test| >/dev/null)", code[m.start():]) for m in re.finditer("ip6tables-restore", code))
    assert "ip6tables-restore --test" in code


def test_bit_ispolneniya_i_sintaksis():
    assert subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True).returncode == 0
    assert os.stat(SCRIPT).st_mode & stat.S_IXUSR, "нет бита исполнения (scp его снимает)"


# ── apply / otkat на подставном ip6tables ──

def test_apply_poryadok_i_taimer(env):
    e, state, tmp = env
    r = run("apply", e)
    assert r.returncode == 0, r.stdout + r.stderr
    d = st(state)
    assert d["policy"] == "DROP" and len(d["rules"]) == N_RULES
    log = (tmp / "sysrun.log").read_text()
    assert "--on-active=5m" in log and "--unit=z101-b4-revert" in log and log.strip().endswith("otkat")
    assert "systemctl stop z101-b4-revert.timer" in r.stdout          # подсказка снять авто-откат только после проверки
    first = d["rules"][0]
    assert first[:2] == ["-i", "lo"]


def test_apply_idempotentno(env):
    e, state, _ = env
    assert run("apply", e).returncode == 0
    r = run("apply", e)
    assert r.returncode == 0, r.stdout
    d = st(state)
    assert len(d["rules"]) == N_RULES and d["policy"] == "DROP"


def test_apply_bez_taimera_nichego_ne_menyaet(env):
    e, state, _ = env
    r = run("apply", e, FAKE_SYSRUN_FAIL="1")
    assert r.returncode == 1 and "правил не добавлял" in r.stdout
    assert st(state) == {"policy": "ACCEPT", "rules": []}


@pytest.mark.parametrize("fail_on", ["22,22222", "8444,9443", "--dport 443"])
def test_apply_sboj_pravila_otkatyvaet_vse(env, fail_on):
    e, state, _ = env
    r = run("apply", e, FAKE_FAIL_ON=fail_on)
    assert r.returncode == 1 and "откатываю" in r.stdout
    assert st(state) == {"policy": "ACCEPT", "rules": []}


def test_apply_sboj_policy_otkatyvaet_vse(env):
    e, state, _ = env
    r = run("apply", e, FAKE_FAIL_POLICY="1")
    assert r.returncode == 1 and "откатываю" in r.stdout
    assert st(state) == {"policy": "ACCEPT", "rules": []}


def test_policy_drop_tolko_posle_vsekh_pravil(env):
    """В журнале вызовов подставного ip6tables `-P INPUT DROP` идёт после всех `-A`."""
    e, state, tmp = env
    log = tmp / "calls.log"
    wrap = tmp / "ip6t-log"
    wrap.write_text(f'#!/usr/bin/env bash\necho "$@" >> "{log}"\nexec "{tmp / "ip6tables"}" "$@"\n')
    wrap.chmod(0o755)
    assert run("apply", e, IP6T=str(wrap)).returncode == 0
    calls = log.read_text().splitlines()
    i_drop = max(i for i, c in enumerate(calls) if c == "-P INPUT DROP")
    assert all(not c.startswith("-A INPUT") for c in calls[i_drop:])
    assert sum(c.startswith("-A INPUT") for c in calls[:i_drop]) == N_RULES
    assert not any(c.startswith(("-F", "-X", "-Z")) for c in calls)


def test_otkat_ubiraet_tolko_svoi(env):
    e, state, _ = env
    foreign = ["-s", "2001:db8::1/128", "-j", "DROP"]
    d = st(state); d["rules"] = [foreign]; state.write_text(json.dumps(d))
    assert run("apply", e).returncode == 0
    assert len(st(state)["rules"]) == N_RULES + 1
    r = run("otkat", e)
    assert r.returncode == 0, r.stdout
    d = st(state)
    assert d["policy"] == "ACCEPT" and d["rules"] == [foreign]


def test_otkat_na_chistom_ne_padaet(env):
    e, state, _ = env
    assert run("otkat", e).returncode == 0
    assert st(state) == {"policy": "ACCEPT", "rules": []}


def test_trebuet_root(env):
    e, state, _ = env
    if os.getuid() == 0:
        pytest.skip("тест запущен от root")
    e = {k: v for k, v in e.items() if k != "B4_NO_ROOT_CHECK"}
    for mode in ("apply", "otkat", "sohranit"):
        r = run(mode, e)
        assert r.returncode == 2 and "нужен root" in r.stdout, mode
    assert st(state) == {"policy": "ACCEPT", "rules": []}


# ── proverka (чтение) ──

def test_proverka_do_i_posle(env):
    e, state, _ = env
    r = run("proverka", e)
    assert r.returncode == 0 and "policy INPUT: ACCEPT" in r.stdout and f"наших правил: 0 из {N_RULES}" in r.stdout
    assert run("apply", e).returncode == 0
    r = run("proverka", e)
    assert r.returncode == 0 and "policy INPUT: DROP" in r.stdout and f"наших правил: {N_RULES} из {N_RULES}" in r.stdout


def test_proverka_krasnaya_pri_drop_bez_pravil(env):
    """policy DROP без правила ssh — именно то, что запирает сервер: проверка обязана быть красной."""
    e, state, _ = env
    assert run("apply", e).returncode == 0
    d = st(state)
    d["rules"] = [r for r in d["rules"] if "22,22222" not in r]
    state.write_text(json.dumps(d))
    r = run("proverka", e)
    assert r.returncode == 1 and "риск потерять вход" in r.stdout


# ── sohranit ──

def test_sohranit(env):
    e, state, tmp = env
    (tmp / "rules.v6").write_text("# старый\n")
    r = run("sohranit", e)
    assert r.returncode == 1 and "сначала apply" in r.stdout and (tmp / "rules.v6").read_text() == "# старый\n"
    assert run("apply", e).returncode == 0
    r = run("sohranit", e)
    assert r.returncode == 0, r.stdout
    assert (tmp / "rules.v6.bak").read_text() == "# старый\n"
    new = (tmp / "rules.v6").read_text()
    lines = new.splitlines()
    assert "*filter" in lines and ":INPUT DROP [0:0]" in lines and lines[-1] == "COMMIT"
    assert sum(l.startswith("-A INPUT ") for l in lines) == N_RULES
    assert "DOCKER" not in new and "-F" not in new
    assert not list(tmp.glob("rules.v6.new.*")), "временный файл остался"
    r = run("sohranit", e)       # второй раз — копия уже есть, прежнее не затирается
    assert r.returncode == 1 and "уже есть" in r.stdout
    assert (tmp / "rules.v6.bak").read_text() == "# старый\n"


def test_sohranit_ne_pishet_pri_krasnoj_proverke(env):
    e, state, tmp = env
    assert run("apply", e).returncode == 0
    d = st(state)
    d["rules"] = d["rules"][:-1]
    state.write_text(json.dumps(d))
    r = run("sohranit", e)
    assert r.returncode == 1 and not (tmp / "rules.v6").exists()


def test_neizvestnyj_rezhim():
    r = subprocess.run(["bash", str(SCRIPT), "x"], capture_output=True, text=True)
    assert r.returncode == 2
