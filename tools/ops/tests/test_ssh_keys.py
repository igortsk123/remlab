"""Z101 · Б3: ключи ssh на прод — `infra/server/hardening/ssh-keys/` (опись путей, шаблон authorized_keys, образец Match, закреплённый ключ хоста) и скрипты pakardev.
Зачем: ключ в репо или «приму любой ключ хоста» — дыры, которые не видны, пока не станет поздно. Проверено: в шаблоне только метки <PUBKEY-…>; туннель ограничен
ровно адресом из юнита; у каждого пути своя строка с `restrict`; опись описывает ВСЕ файлы с адресом прода; в скриптах pakardev нет `StrictHostKeyChecking=no`,
`accept-new`, `ssh-keyscan` (CI — единственное исключение, README § 3); publish_demo.sh и publish_rt.sh закреплены файлом из репо и без него не идут.
Запуск: python3 -m pytest tools/ops/tests/test_ssh_keys.py"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
KEYS = ROOT / "infra" / "server" / "hardening" / "ssh-keys"
_spec = importlib.util.spec_from_file_location("hardening_conf_check", ROOT / "tools" / "ops" / "hardening_conf_check.py")
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)

TEMPLATE = (KEYS / "authorized_keys.template").read_text(encoding="utf-8")
EXAMPLE = (KEYS / "sshd-users.conf.example").read_text(encoding="utf-8")
FAKE_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"


def tpl(tmp_path, text: str) -> list[str]:
    p = tmp_path / "authorized_keys.template"
    p.write_text(text, encoding="utf-8")
    return hc.check_authorized_keys(p)


def sshd_ex(tmp_path, text: str) -> list[str]:
    p = tmp_path / "sshd-users.conf.example"
    p.write_text(text, encoding="utf-8")
    return hc.check_sshd_users(p)


def has(msgs: list[str], needle: str) -> bool:
    return any(needle in m for m in msgs)


def mini_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "repo"
    for rel, txt in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(txt, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    return root


# ── репо как есть ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_repo_is_clean():
    assert hc.check_authorized_keys() == []
    assert hc.check_sshd_users() == []
    assert hc.check_known_hosts() == []
    assert hc.check_puti() == []
    assert hc.check_pinning() == []


def test_template_has_no_key_material_and_every_path():
    assert "AAAA" not in TEMPLATE
    for label in ("remlab-render-tunnel", "remlab-backup-pull", "remlab-publish", "remlab-ci-deploy-2", "remlab-director", "remlab-ops"):
        assert label in TEMPLATE


def test_tunnel_address_comes_from_unit():
    assert hc.tunnel_addr() == "172.18.0.1:8601"
    assert 'permitlisten="172.18.0.1:8601"' in TEMPLATE


# ── шаблон: мутации ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_real_key_in_template_is_caught(tmp_path):
    assert has(tpl(tmp_path, TEMPLATE + f"\nrestrict {FAKE_KEY} x\n"), "настоящий публичный ключ")
    assert has(tpl(tmp_path, TEMPLATE.replace("<PUBKEY-OPS>", FAKE_KEY)), "настоящий публичный ключ")


def test_tunnel_listen_must_match_unit(tmp_path):
    bad = tpl(tmp_path, TEMPLATE.replace('permitlisten="172.18.0.1:8601"', 'permitlisten="0.0.0.0:8601"'))
    assert has(bad, "permitlisten должен быть ровно")


def test_tunnel_without_port_forwarding_or_with_permitopen(tmp_path):
    assert has(tpl(tmp_path, TEMPLATE.replace("restrict,port-forwarding,", "restrict,")), "нет port-forwarding")
    assert has(tpl(tmp_path, TEMPLATE.replace("restrict,port-forwarding,", 'restrict,port-forwarding,permitopen="127.0.0.1:8600",')), "permitopen")
    assert has(tpl(tmp_path, TEMPLATE.replace(',command="/bin/false"', "")), "/bin/false")


def test_forwarding_only_for_tunnel_pty_only_for_director(tmp_path):
    assert has(tpl(tmp_path, TEMPLATE.replace("restrict <PUBKEY-OPS>", "restrict,port-forwarding <PUBKEY-OPS>")), "port-forwarding нужен только туннелю")
    assert has(tpl(tmp_path, TEMPLATE.replace("restrict <PUBKEY-OPS>", "restrict,pty <PUBKEY-OPS>")), "pty нужен только директору")
    assert has(tpl(tmp_path, TEMPLATE.replace("restrict <PUBKEY-OPS>", "restrict,agent-forwarding <PUBKEY-OPS>")), "agent-forwarding")


def test_every_line_restricted_and_labels_present(tmp_path):
    assert has(tpl(tmp_path, TEMPLATE.replace("restrict <PUBKEY-OPS>", "no-pty <PUBKEY-OPS>")), "первой опцией должна быть restrict")
    assert has(tpl(tmp_path, TEMPLATE.replace("remlab-ops", "x")), "нет строки «remlab-ops»")
    assert has(tpl(tmp_path, TEMPLATE + "\nrestrict garbage\n"), "не по форме")


def test_backup_publish_ci_options(tmp_path):
    assert has(tpl(tmp_path, TEMPLATE.replace("rrsync -ro /opt/remlab/backups", "rrsync /opt/remlab/backups")), "только чтение")
    assert has(tpl(tmp_path, TEMPLATE.replace('command="rrsync /opt/remlab/publish-incoming"', 'command="/bin/true"')), "rrsync")
    assert has(tpl(tmp_path, TEMPLATE.replace("restrict <PUBKEY-CI>", 'restrict,command="/x" <PUBKEY-CI>')), "CI-ключу command=")


# ── образец sshd Match ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_sshd_example_mutations(tmp_path):
    assert has(sshd_ex(tmp_path, EXAMPLE.replace("AllowTcpForwarding remote", "AllowTcpForwarding yes")), "allowtcpforwarding")
    assert has(sshd_ex(tmp_path, EXAMPLE.replace("PermitListen 172.18.0.1:8601", "PermitListen 0.0.0.0:8601")), "PermitListen")
    assert has(sshd_ex(tmp_path, EXAMPLE.replace("ForceCommand /bin/false", "ForceCommand /bin/bash")), "forcecommand")
    assert has(sshd_ex(tmp_path, EXAMPLE.replace("    ClientAliveInterval 30\n", "")), "clientaliveinterval")
    assert has(sshd_ex(tmp_path, EXAMPLE.replace("\nMatch all\n", "\n")), "Match all")
    assert has(sshd_ex(tmp_path, EXAMPLE.replace("AllowTcpForwarding no", "AllowTcpForwarding local")), "backup,publish")
    assert has(sshd_ex(tmp_path, "PermitRootLogin no\n" + EXAMPLE), "вне Match")


# ── закреплённый ключ хоста ──────────────────────────────────────────────────────────────────────────────────────────────
def test_known_hosts_lines_and_types():
    lines = [l for l in (KEYS / "known_hosts").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert sorted(l.split()[1] for l in lines) == ["ecdsa-sha2-nistp256", "ssh-ed25519", "ssh-rsa"]
    assert all(l.split()[0] == "89.167.127.0,[89.167.127.0]:22222" for l in lines)


@pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="нужен ssh-keygen")
def test_known_hosts_finds_both_ports_and_fingerprints_match_readme():
    kh = str(KEYS / "known_hosts")
    for host in ("89.167.127.0", "[89.167.127.0]:22222"):
        r = subprocess.run(["ssh-keygen", "-F", host, "-f", kh], capture_output=True, text=True)
        assert r.returncode == 0 and len([l for l in r.stdout.splitlines() if l and not l.startswith("#")]) == 3, host
    r = subprocess.run(["ssh-keygen", "-F", "89.167.127.1", "-f", kh], capture_output=True, text=True)
    assert r.returncode != 0   # чужой адрес файлом не принимается


def test_known_hosts_mutations(tmp_path):
    kh, readme = tmp_path / "known_hosts", tmp_path / "README.md"
    good = (KEYS / "known_hosts").read_text(encoding="utf-8")
    rd = (KEYS / "README.md").read_text(encoding="utf-8")
    readme.write_text(rd, encoding="utf-8")
    kh.write_text("\n".join(good.splitlines()[:2]) + "\n", encoding="utf-8")
    assert has(hc.check_known_hosts(kh, readme), "нет ключа хоста типа")
    kh.write_text(good.replace("89.167.127.0,[89.167.127.0]:22222", "89.167.127.0", 1), encoding="utf-8")
    assert has(hc.check_known_hosts(kh, readme), "не по форме")
    kh.write_text(good, encoding="utf-8")
    readme.write_text(rd.replace("ACnMk3dCWnH89ES6qhdb1s3VQrHfDUQHprVXY5w5Hkw", "x"), encoding="utf-8")
    if shutil.which("ssh-keygen"):
        assert has(hc.check_known_hosts(kh, readme), "нет в таблице README")


# ── опись путей ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_puti_catches_new_script_and_stale_row(tmp_path):
    root = mini_repo(tmp_path, {"tools/a.sh": "ssh root@89.167.127.0 id\n", "tools/b.py": "x = 'root@89.167.127.0'\n", "tools/c.sh": "echo no host\n"})
    puti = tmp_path / "PUTI.md"
    puti.write_text("| `tools/a.sh` | 22 | x |\n| `tools/gone.sh` | 22 | x |\n", encoding="utf-8")
    bad = hc.check_puti(root, puti)
    assert has(bad, "tools/b.py ходит на прод")
    assert has(bad, "tools/gone.sh, а файла нет")
    assert not has(bad, "tools/a.sh ходит")


def test_puti_covers_every_script_in_real_repo():
    files = hc._prod_files()
    assert files and len(files) >= 50
    doc = (KEYS / "PUTI.md").read_text(encoding="utf-8")
    assert all(f"`{f}`" in doc for f in files)


# ── закрепление в скриптах ───────────────────────────────────────────────────────────────────────────────────────────────
GOOD_DEMO = '''KH=${REMLAB_KNOWN_HOSTS:-$X/infra/server/hardening/ssh-keys/known_hosts}
[ -s "$KH" ] || exit 2
HKO=(-o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$KH" -o GlobalKnownHostsFile=/dev/null)
SSH=(ssh -p "$PORT" "${HKO[@]}" "$HOST")
scp -P "$PORT" "${HKO[@]}" a b
'''
GOOD_RT = '''KH=${REMLAB_KNOWN_HOSTS:-$X/infra/server/hardening/ssh-keys/known_hosts}
[ -s "$KH" ] || exit 2
rsync -e "ssh -p 22222 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$KH -o GlobalKnownHostsFile=/dev/null" a root@89.167.127.0:/x
'''


def pin(tmp_path, demo=GOOD_DEMO, rt=GOOD_RT, extra=None):
    files = {"tools/scout/publish_demo.sh": demo + "# 89.167.127.0\n", "tools/assets/publish_rt.sh": rt, **(extra or {})}
    return hc.check_pinning(mini_repo(tmp_path, files))


def test_pinning_good_fixture_is_clean(tmp_path):
    assert pin(tmp_path) == []


def test_pinning_catches_blind_trust(tmp_path):
    assert has(pin(tmp_path, extra={"tools/x.sh": "ssh -o StrictHostKeyChecking=no root@89.167.127.0 id\n"}), "StrictHostKeyChecking=no")


def test_pinning_catches_accept_new_and_keyscan(tmp_path):
    assert has(pin(tmp_path, extra={"tools/x.sh": "ssh -o StrictHostKeyChecking=accept-new root@89.167.127.0 id\n"}), "accept-new")
    assert has(pin(tmp_path, extra={"tools/y.sh": "ssh-keyscan 89.167.127.0 >> ~/.ssh/known_hosts\n"}), "ssh-keyscan")


def test_pinning_ci_is_the_only_keyscan_exception(tmp_path):
    ok = pin(tmp_path, extra={".github/workflows/deploy.yml": 'ssh-keyscan -H "89.167.127.0"\n'})
    assert ok == []


def test_pinning_requires_pin_in_the_two_scripts(tmp_path):
    assert has(pin(tmp_path, demo=GOOD_DEMO.replace("StrictHostKeyChecking=yes", "StrictHostKeyChecking=ask")), "StrictHostKeyChecking=yes")
    assert has(pin(tmp_path, rt=GOOD_RT.replace(" -o GlobalKnownHostsFile=/dev/null", "")), "GlobalKnownHostsFile")
    assert has(pin(tmp_path, rt=GOOD_RT.replace('[ -s "$KH" ] || exit 2\n', "")), "отказа при пустом")
    assert has(pin(tmp_path, demo=GOOD_DEMO + 'scp -P "$PORT" a b\n'), "без ${HKO[@]}")


# ── живые скрипты ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_publish_demo_refuses_without_pinned_file(tmp_path):
    env = {**os.environ, "REMLAB_KNOWN_HOSTS": str(tmp_path / "нет-такого")}
    r = subprocess.run(["bash", str(ROOT / "tools/scout/publish_demo.sh"), "--rollback"], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2
    assert "нет закреплённого ключа хоста" in r.stdout + r.stderr


def test_publish_demo_passes_pinned_options_to_ssh(tmp_path):
    """ssh/scp получают StrictHostKeyChecking=yes + наш known_hosts: подставной ssh записывает свои аргументы (на сервер не ходим).
    Сервер подменён (PUB_ROOT), curl и перевыпуск туров — подставные: 22.12 этот тест без них «откатывал» демо и звал НАСТОЯЩИЙ
    `tour-reissue.sh` — 20 проходов по туру на проде за день из рабочих копий (защита — `test_tury_tolko_glavnaya.py`)."""
    shim = tmp_path / "bin"
    shim.mkdir()
    log = tmp_path / "args.log"
    (shim / "ssh").write_text(f'#!/usr/bin/env bash\necho "$*" >> "{log}"\nexit 0\n', encoding="utf-8")
    (shim / "curl").write_text("#!/usr/bin/env bash\nprintf 200\n", encoding="utf-8")
    (shim / "reissue").write_text(f'#!/usr/bin/env bash\necho "reissue $*" >> "{log}.reissue"\n', encoding="utf-8")
    for f in ("ssh", "curl", "reissue"):
        (shim / f).chmod(0o755)
    kh = tmp_path / "kh"
    kh.write_text((KEYS / "known_hosts").read_text(encoding="utf-8"), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PUB_")}
    env.update(PATH=f"{shim}:{os.environ['PATH']}", REMLAB_KNOWN_HOSTS=str(kh), PUB_ROOT="/proba-ne-prod",
               PUB_REISSUE_CMD=str(shim / "reissue"))
    subprocess.run(["bash", str(ROOT / "tools/scout/publish_demo.sh"), "--rollback"], env=env, capture_output=True, text=True, timeout=60)
    seen = log.read_text(encoding="utf-8") if log.exists() else ""
    assert "StrictHostKeyChecking=yes" in seen and f"UserKnownHostsFile={kh}" in seen and "StrictHostKeyChecking=no" not in seen
