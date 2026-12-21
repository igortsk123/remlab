"""Z101-Г (Astra v3.7, блокер 1): ЧЕРНОВИК установщика защищённых служб воркера `tools/ops/worker-install.sh` — проверка `--suho` на временной папке
(REMLAB_INSTALL_ROOT). Установщик здесь НЕ запускается в режиме установки; проверяем только, что он принимает верный подписанный релиз и отказывает на
каждой порче: подпись, sha256 файла, лишний файл, ссылка в дереве, бит setuid, commit ≠ папка, небезопасный юнит, чужие аргументы.
Запуск: python3 -m pytest tools/ops/tests/test_worker_install.py"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "worker-install.sh"
COMMIT = "a" * 40
NS = "remlab-worker-release"
pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="нужен ssh-keygen")

SERVICE = """[Service]
User={user}
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=/var/lib/{user}
ExecStart=/opt/remlab-worker/current/run
"""


def keygen(tmp: Path) -> Path:
    key = tmp / "owner"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    return key


def build(tmp: Path, *, mutate=None, tree_edit=None, commit: str = COMMIT, folder: str | None = None) -> dict:
    """Релиз: tree/ + MANIFEST + MANIFEST.sig в <root>/var/lib/remlab-worker-release/<commit>; ключ владельца — в allowed_signers."""
    root = tmp / "root"
    rel = root / "var/lib/remlab-worker-release" / (folder or commit)
    tree = rel / "tree"
    (tree / "systemd").mkdir(parents=True)
    files = {
        "run": ("#!/bin/sh\nexit 0\n", 0o755),
        "worker.py": ("print('w')\n", 0o644),
        "systemd/remlab-trial-worker.service": (SERVICE.format(user="remlab-trial-worker"), 0o644),
        "systemd/remlab-tour-photos.service": (SERVICE.format(user="remlab-photos"), 0o644),
        "systemd/remlab-tour-photos.timer": ("[Timer]\nOnBootSec=1min\n", 0o644),
    }
    for name, (text, mode) in files.items():
        p = tree / name
        p.write_text(text)
        p.chmod(mode)
    key = keygen(tmp)
    if tree_edit:                                                  # порча ДО манифеста: манифест честно описывает испорченное дерево
        tree_edit(tree)
    lines = [f"# commit {commit}"]
    for name, (_text, mode) in sorted(files.items()):
        lines.append(f"{hashlib.sha256((tree / name).read_bytes()).hexdigest()} {mode:04o} {name}")
    (rel / "MANIFEST").write_text("\n".join(lines) + "\n")
    signers = root / "etc/remlab-install/allowed_signers"
    signers.parent.mkdir(parents=True)
    signers.write_text("owner " + (tmp / "owner.pub").read_text())
    if mutate:
        mutate(rel, tree, key)
    sig = rel / "MANIFEST.sig"
    if not sig.exists():
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", NS, str(rel / "MANIFEST")], check=True)
    return {"root": root, "rel": rel, "tree": tree, "key": key}


def suho(root: Path, *args: str, env_root: bool = True):
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C.UTF-8"}
    if env_root:
        env["REMLAB_INSTALL_ROOT"] = str(root)
    return subprocess.run(["bash", str(SCRIPT), *(args or ("--suho",))], capture_output=True, text=True, timeout=60, env=env)


def test_verny_podpisanny_reliz_prinyat(tmp_path):
    b = build(tmp_path)
    r = suho(b["root"])
    assert r.returncode == 0, r.stderr + r.stdout
    assert COMMIT in r.stdout and "ничего не изменено" in r.stdout
    assert not (b["root"] / "opt").exists() and not (b["root"] / "etc/systemd").exists()      # --suho ничего не ставит


def test_neverny_podpis_otkaz(tmp_path):
    def mut(rel, tree, key):                                       # подпись чужим ключом
        other = tmp_path / "other"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(other)], check=True)
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(other), "-n", NS, str(rel / "MANIFEST")], check=True)
    r = suho(build(tmp_path, mutate=mut)["root"])
    assert r.returncode == 1 and "подпись манифеста неверна" in r.stderr


def test_pravka_manifesta_posle_podpisi_otkaz(tmp_path):
    def mut(rel, tree, key):
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", NS, str(rel / "MANIFEST")], check=True)
        (rel / "MANIFEST").write_text((rel / "MANIFEST").read_text() + "# правка\n")
    r = suho(build(tmp_path, mutate=mut)["root"])
    assert r.returncode == 1 and "подпись манифеста неверна" in r.stderr


def _signed(mut_tree):
    """Порча дерева ДО подписи манифеста: подпись верна, а дерево с манифестом не сходится."""
    def mut(rel, tree, key):
        mut_tree(tree)
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", NS, str(rel / "MANIFEST")], check=True)
    return mut


def test_izmenyonny_fajl_otkaz(tmp_path):
    r = suho(build(tmp_path, mutate=_signed(lambda t: (t / "worker.py").write_text("print('x')\n")))["root"])
    assert r.returncode == 1 and "sha256 файла не совпал" in r.stderr


def test_lishny_fajl_vne_manifesta_otkaz(tmp_path):
    r = suho(build(tmp_path, mutate=_signed(lambda t: (t / "extra.sh").write_text("x")))["root"])
    assert r.returncode == 1 and "лишний или пропавший" in r.stderr


def test_ssylka_v_dereve_otkaz(tmp_path):
    r = suho(build(tmp_path, mutate=_signed(lambda t: (t / "link").symlink_to("/etc/passwd")))["root"])
    assert r.returncode == 1 and "не обычный файл" in r.stderr


def test_bit_setuid_otkaz(tmp_path):
    r = suho(build(tmp_path, mutate=_signed(lambda t: (t / "run").chmod(0o4755)))["root"])
    assert r.returncode == 1 and "setuid" in r.stderr


def test_commit_manifesta_ne_raven_imeni_papki_otkaz(tmp_path):
    r = suho(build(tmp_path, commit="b" * 40, folder=COMMIT)["root"])
    assert r.returncode == 1 and "commit манифеста" in r.stderr


@pytest.mark.parametrize("bad", [
    "User=root", "User=pakar", "NoNewPrivileges=no", "ExecStart=+/bin/sh", "PermissionsStartOnly=yes",
    "SupplementaryGroups=docker", "ReadWritePaths=/etc", "ExecStart=/home/pakar/igor/remlab/run",
])
def test_nebezopasny_yunit_otkaz(tmp_path, bad):
    def edit(tree):
        p = tree / "systemd/remlab-trial-worker.service"
        txt = p.read_text()
        key = bad.split("=")[0]
        lines = [ln for ln in txt.splitlines() if not ln.startswith(key + "=") or key in ("ReadWritePaths",)]
        if key == "ReadWritePaths":
            lines = [ln for ln in lines if not ln.startswith("ReadWritePaths=")]
        p.write_text("\n".join(lines + [bad]) + "\n")
    r = suho(build(tmp_path, tree_edit=edit)["root"])
    assert r.returncode == 1 and "trial-worker.service: " in r.stderr or "remlab-trial-worker.service" in r.stderr, r.stderr
    assert "sha256" not in r.stderr and "подпись" not in r.stderr          # отказ именно по правилу юнита, не по подписи или хешу


def test_chuzhie_argumenty_i_peremennaya_bez_suho_otkaz(tmp_path):
    b = build(tmp_path)
    assert suho(b["root"], "--vse")  .returncode == 2
    assert suho(b["root"], "--suho", "lishnee").returncode == 2
    r = suho(b["root"], "--proverka")                              # переменная корня без --suho — отказ
    assert r.returncode == 2 and "только с --suho" in r.stderr
