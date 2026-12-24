"""Z101-Г (Astra v3.7 блокер 1, v3.8 «что удерживает Г6»): ЧЕРНОВИК установщика защищённых служб воркера `tools/ops/worker-install.sh`.
Установщик здесь НЕ запускается в режиме установки; проверяем на временной папке (REMLAB_INSTALL_ROOT) и подставных командах (systemctl, getent, id, sudo,
findmnt, loginctl — скрипты в PATH, вывод `systemctl show` имитируется файлами):
  • релиз: подпись, хеши, лишний файл, ссылка, setuid, commit ≠ папка, небезопасный юнит, полный набор защитных свойств, ExecStart ровно ожидаемый;
  • п. 1 v3.8: уже стоящая сборка /opt/remlab-worker/<commit> сверяется с манифестом (хеши, режимы, владельцы, лишние файлы/каталоги, ссылки, setuid);
  • п. 2 v3.8: фактические службы — User= ровно служебный, MainPID>0, ExecStart ровно интерпретатор и путь, загруженный commit = утверждённый, полный набор свойств;
  • п. 3 v3.8: права у ЦЕЛИ ссылки current; итоговая проверка обязательна (нет `|| true`); ошибки отключения старых служб — стоп.
Запуск: python3 -m pytest tools/ops/tests/test_worker_install.py"""
from __future__ import annotations

import grp
import hashlib
import os
import pwd
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "worker-install.sh"
COMMIT = "a" * 40
OTHER = "b" * 40
NS = "remlab-worker-release"
ME_U = pwd.getpwuid(os.getuid()).pw_name
ME_G = grp.getgrgid(os.getgid()).gr_name
pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="нужен ssh-keygen")

REQ = ["NoNewPrivileges=yes", "ProtectSystem=strict", "ProtectHome=yes", "PrivateTmp=yes", "ProtectKernelTunables=yes",
       "ProtectKernelModules=yes", "ProtectControlGroups=yes", "RestrictSUIDSGID=yes", "LockPersonality=yes"]
SPEC = {
    "remlab-trial-worker.service": ("remlab-trial-worker", "venv/bin/python", "-u /opt/remlab-worker/current/tools/floorplan/worker.py"),
    "remlab-tour-photos.service": ("remlab-photos", "node/bin/node", "/opt/remlab-worker/current/tools/ops/tour-auto-photos.mjs --claim"),
}
TYPE = {"remlab-trial-worker.service": "simple", "remlab-tour-photos.service": "oneshot"}
ENVF = {"remlab-trial-worker.service": "/etc/remlab-worker/env", "remlab-tour-photos.service": "/etc/remlab-worker-photos/env"}


def service_text(unit: str) -> str:
    user, interp, args = SPEC[unit]
    lines = ["[Unit]", "Description=remlab: тестовая служба", "After=network-online.target", "",
             "[Service]", f"Type={TYPE[unit]}", f"User={user}", *REQ, "CapabilityBoundingSet=", f"ReadWritePaths=/var/lib/{user}",
             f"WorkingDirectory=/var/lib/{user}", f"EnvironmentFile={ENVF[unit]}",
             "Environment=TRIAL_API_URL=https://remont-lab.online TOUR_SLOT_CORES=2",
             f"ExecStart=/opt/remlab-worker/current/{interp} {args}", "TimeoutStartSec=2h", "Nice=10", "CPUQuota=200%", "MemoryMax=3G",
             "", "[Install]", "WantedBy=multi-user.target"]
    return "\n".join(lines) + "\n"


TIMER_TEXT = ("[Unit]\nDescription=remlab: таймер автофото\n\n[Timer]\nOnBootSec=3min\nOnUnitInactiveSec=2min\nAccuracySec=15s\n\n"
              "[Install]\nWantedBy=timers.target\n")


def keygen(tmp: Path) -> Path:
    key = tmp / "owner"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    return key


def normalize(root: Path) -> None:
    """Тестовая «root-овая» картина: у umask 002 владельца теста каталоги и файлы получаются 0775/0664 — убираем запись группе и прочим (граница доверия релиза)."""
    for p in [root, *root.rglob("*")]:
        if not p.is_symlink():
            p.chmod(p.stat().st_mode & ~0o022)


def build(tmp: Path, *, mutate=None, tree_edit=None, commit: str = COMMIT, folder: str | None = None) -> dict:
    """Релиз: tree/ + MANIFEST + MANIFEST.sig в <root>/var/lib/remlab-worker-release/<commit>; ключ владельца — в allowed_signers."""
    root = tmp / "root"
    rel = root / "var/lib/remlab-worker-release" / (folder or commit)
    tree = rel / "tree"
    (tree / "systemd").mkdir(parents=True)
    files = {
        "venv/bin/python": ("#!/bin/sh\nexit 0\n", 0o755),
        "node/bin/node": ("#!/bin/sh\nexit 0\n", 0o755),
        "tools/floorplan/worker.py": ("print('w')\n", 0o644),
        "tools/ops/tour-auto-photos.mjs": ("console.log(1)\n", 0o644),
        "systemd/remlab-trial-worker.service": (service_text("remlab-trial-worker.service"), 0o644),
        "systemd/remlab-tour-photos.service": (service_text("remlab-tour-photos.service"), 0o644),
        "systemd/remlab-tour-photos.timer": (TIMER_TEXT, 0o644),
    }
    for name, (text, mode) in files.items():
        p = tree / name
        p.parent.mkdir(parents=True, exist_ok=True)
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
    if not (rel / "MANIFEST.sig").exists():
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key), "-n", NS, str(rel / "MANIFEST")], check=True)
    normalize(root)
    return {"root": root, "rel": rel, "tree": tree, "key": key, "files": files, "tmp": tmp}


def env_for(root: Path, stub: Path | None = None, **extra) -> dict:
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C.UTF-8", "REMLAB_INSTALL_ROOT": str(root),
           "REMLAB_TEST_OWNER_U": ME_U, "REMLAB_TEST_OWNER_G": ME_G}
    if stub:
        env["PATH"] = f"{stub / 'bin'}:{env['PATH']}"
        env["STUB_DIR"] = str(stub)
    env.update(extra)
    return env


def suho(root: Path, *args: str, **extra):
    return subprocess.run(["bash", str(SCRIPT), *(args or ("--suho",))], capture_output=True, text=True, timeout=60, env=env_for(root, **extra))


# ───────── установленная сборка и «окружение» ─────────

def install_tree(b: dict, commit: str = COMMIT) -> Path:
    """Стоящая сборка /opt/remlab-worker/<commit> — точная копия tree/ по манифесту; current → она; каталоги 0755."""
    root = b["root"]
    opt = root / "opt/remlab-worker"
    inst = opt / commit
    for d in (root / "opt", opt):
        d.mkdir(parents=True, exist_ok=True)
        d.chmod(0o755)
    shutil.copytree(b["tree"], inst)
    for p in [inst, *inst.rglob("*")]:
        if p.is_dir():
            p.chmod(0o755)
    for name, (_t, mode) in b["files"].items():
        (inst / name).chmod(mode)
    cur = opt / "current"
    if cur.is_symlink():
        cur.unlink()
    cur.symlink_to(commit)                                         # у ссылки режим 0777 — на проверку она влиять не должна
    return inst


def show_text(unit: str, pid: int = 4242, **over) -> str:
    user, interp, args = SPEC[unit]
    d = {"LoadState": "loaded", "Result": "success", "ExecMainStatus": "0", "User": user, "MainPID": str(pid), "ActiveState": "active" if pid else "inactive", "FragmentPath": f"/etc/systemd/system/{unit}",
         "DropInPaths": "", "NeedDaemonReload": "no",
         "ExecStart": f"{{ path=/opt/remlab-worker/current/{interp} ; argv[]=/opt/remlab-worker/current/{interp} {args} ; ignore_errors=no ; "
                      "start_time=[n/a] ; stop_time=[n/a] ; pid=0 ; code=(null) ; status=0/0 }",
         "SupplementaryGroups": "", "CapabilityBoundingSet": "", "ReadWritePaths": f"/var/lib/{user}"}
    d.update({k: v for k, v in (p.split("=") for p in REQ)})
    d.update(over)
    return "\n".join(f"{k}={v}" for k, v in d.items()) + "\n"


def timer_show(**over) -> str:
    d = {"LoadState": "loaded", "ActiveState": "active", "UnitFileState": "enabled", "Unit": "remlab-tour-photos.service",
         "FragmentPath": "/etc/systemd/system/remlab-tour-photos.timer", "DropInPaths": "", "NeedDaemonReload": "no",
         "NextElapseUSecRealtime": "Mon 2026-12-21 10:02:00 UTC", "NextElapseUSecMonotonic": "0", "LastTriggerUSec": "Mon 2026-12-21 10:00:00 UTC"}
    d.update(over)
    return "\n".join(f"{k}={v}" for k, v in d.items()) + "\n"


STUB_SYSTEMCTL = """#!/bin/sh
S="$STUB_DIR"
for a; do last="$a"; done
case " $* " in
  *" --user "*) if [ -e "$S/no_userbus" ]; then echo "Failed to connect to bus: No medium found" >&2; exit 1; fi ;;
  *) if [ -e "$S/no_systemd" ]; then echo "Failed to connect to system bus" >&2; exit 1; fi ;;
esac
case " $* " in
  *" show -p Version "*) exit 0 ;;
  *" show "*) cat "$S/show.$last" ;;
  *" is-enabled "*)
    for a; do case "$a" in *.service|*.timer)
      if [ -e "$S/m.$a" ]; then echo masked; elif [ -e "$S/is-enabled" ]; then cat "$S/is-enabled"; else echo masked; fi ;;
    esac; done; exit 1 ;;
  *" disable "*) if [ -e "$S/fail_disable" ]; then echo boom >&2; exit 1; fi; exit 0 ;;
  *" unmask "*) if [ -e "$S/fail_unmask" ]; then echo boom >&2; exit 1; fi; exit 0 ;;
  *" mask "*) if [ -e "$S/fail_mask" ]; then echo boom >&2; exit 1; fi; if [ ! -e "$S/mask_noop" ]; then touch "$S/m.$last"; fi; exit 0 ;;
  *" is-active "*) if [ -e "$S/active" ]; then echo active; exit 0; fi; echo inactive; exit 3 ;;
  *) exit 0 ;;
esac
"""
STUBS = {
    "systemctl": STUB_SYSTEMCTL,
    "getent": '#!/bin/sh\necho "$2:x:999:999::/var/lib/$2:/usr/sbin/nologin"\n',
    "id": '#!/bin/sh\ncase "$1" in -u) echo 999;; -nG) echo "$2";; *) exit 0;; esac\n',
    "sudo": '#!/bin/sh\ncase "$1" in -l) echo "User may run the following commands: (none)"; exit 0;; -u) exit 1;; esac\nexit 0\n',
    "findmnt": '#!/bin/sh\nif [ -e "$STUB_DIR/no_hidepid" ]; then echo rw,relatime; else echo rw,nosuid,hidepid=2; fi\n',
    "loginctl": '#!/bin/sh\nif [ -e "$STUB_DIR/fail_linger" ]; then echo boom >&2; exit 1; fi\nexit 0\n',
}


def world(tmp_path: Path, *, pid_w: int = 4242, pid_p: int = 4343, show_over: dict | None = None, exe: dict | None = None) -> dict:
    """Всё «установлено и запущено»: сборка, current, юниты в /etc/systemd/system, секреты, подставные команды, /proc/<pid>/{exe,status}."""
    b = build(tmp_path)
    install_tree(b)
    root = b["root"]
    for u in ("remlab-trial-worker.service", "remlab-tour-photos.service", "remlab-tour-photos.timer"):
        dst = root / "etc/systemd/system" / u
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(b["tree"] / "systemd" / u, dst)
        dst.chmod(0o644)
    for d in ("etc/remlab-worker", "etc/remlab-worker-photos"):
        (root / d).mkdir(parents=True, exist_ok=True)
        (root / d / "env").write_text("TOKEN=x\n")
        (root / d / "env").chmod(0o640)
    stub = tmp_path / "stub"
    (stub / "bin").mkdir(parents=True)
    for name, text in STUBS.items():
        p = stub / "bin" / name
        p.write_text(text)
        p.chmod(0o755)
    base = (root / "opt/remlab-worker").resolve() / COMMIT
    for unit, pid in (("remlab-trial-worker.service", pid_w), ("remlab-tour-photos.service", pid_p)):
        over = (show_over or {}).get(unit, {})
        (stub / f"show.{unit}").write_text(show_text(unit, pid, **over))
        if pid:
            pd = root / "proc" / str(pid)
            pd.mkdir(parents=True, exist_ok=True)
            target = (exe or {}).get(unit) or str(base / SPEC[unit][1])
            if (pd / "exe").is_symlink():
                (pd / "exe").unlink()
            (pd / "exe").symlink_to(target)
            (pd / "status").write_text("Name:\tx\nUid:\t999\t999\t999\t999\n")
            _u, interp, args = SPEC[unit]
            (pd / "cmdline").write_bytes(("\0".join([f"/opt/remlab-worker/current/{interp}", *args.split()]) + "\0").encode())
    (stub / "show.remlab-tour-photos.timer").write_text(timer_show())
    return {**b, "stub": stub, "opt": root / "opt/remlab-worker"}


def proverka(w: dict, *args: str):
    return subprocess.run(["bash", str(SCRIPT), *(args or ("--proverka",))], capture_output=True, text=True, timeout=60, env=env_for(w["root"], w["stub"]))


def lib(w: dict, code: str):
    """Вызвать функцию установщика (REMLAB_TEST_LIB=1 подключает функции без запуска)."""
    env = env_for(w["root"], w["stub"], REMLAB_TEST_LIB="1")
    return subprocess.run(["bash", "-c", f'source "{SCRIPT}"; REL="{w["rel"]}"; COMMIT={COMMIT}; {code}'], capture_output=True, text=True, timeout=60, env=env)


# ═════════ релиз (v3.7) ═════════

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
    r = suho(build(tmp_path, mutate=_signed(lambda t: (t / "tools/floorplan/worker.py").write_text("print('x')\n")))["root"])
    assert r.returncode == 1 and "sha256 файла не совпал" in r.stderr


def test_lishny_fajl_vne_manifesta_otkaz(tmp_path):
    r = suho(build(tmp_path, mutate=_signed(lambda t: (t / "extra.sh").write_text("x")))["root"])
    assert r.returncode == 1 and "лишний или пропавший" in r.stderr


def test_ssylka_v_dereve_otkaz(tmp_path):
    r = suho(build(tmp_path, mutate=_signed(lambda t: (t / "link").symlink_to("/etc/passwd")))["root"])
    assert r.returncode == 1 and "не обычный файл" in r.stderr


def test_bit_setuid_otkaz(tmp_path):
    r = suho(build(tmp_path, mutate=_signed(lambda t: (t / "venv/bin/python").chmod(0o4755)))["root"])
    assert r.returncode == 1 and "setuid" in r.stderr


def test_commit_manifesta_ne_raven_imeni_papki_otkaz(tmp_path):
    r = suho(build(tmp_path, commit="b" * 40, folder=COMMIT)["root"])
    assert r.returncode == 1 and "commit манифеста" in r.stderr


def _drop(prefix):
    def edit(tree):
        for u in SPEC:
            p = tree / "systemd" / u
            p.write_text("\n".join(ln for ln in p.read_text().splitlines() if not ln.startswith(prefix)) + "\n")
    return edit


@pytest.mark.parametrize("bad", [
    "User=root", "User=pakar", "NoNewPrivileges=no", "ExecStart=+/bin/sh", "PermissionsStartOnly=yes",
    "SupplementaryGroups=docker", "ReadWritePaths=/etc", "ExecStart=/home/pakar/igor/remlab/run",
    "ExecStart=/usr/bin/python3 -u /opt/remlab-worker/current/tools/floorplan/worker.py", "ReadWritePaths=/var/lib/remlab-photos",
])
def test_nebezopasny_yunit_otkaz(tmp_path, bad):
    def edit(tree):
        p = tree / "systemd/remlab-trial-worker.service"
        key = bad.split("=")[0]
        lines = [ln for ln in p.read_text().splitlines() if not ln.startswith(key + "=")]
        p.write_text("\n".join(lines + [bad]) + "\n")
    r = suho(build(tmp_path, tree_edit=edit)["root"])
    assert r.returncode == 1 and "trial-worker.service" in r.stderr, r.stderr
    assert "sha256" not in r.stderr and "подпись" not in r.stderr          # отказ именно по правилу юнита, не по подписи или хешу


@pytest.mark.parametrize("prop", REQ + ["CapabilityBoundingSet"])
def test_yunit_bez_polnogo_nabora_zashchity_otkaz(tmp_path, prop):
    """v3.8 п. 2: одного ProtectHome мало — нужен ПОЛНЫЙ набор; любое пропавшее свойство — отказ."""
    r = suho(build(tmp_path, tree_edit=_drop(prop.split("=")[0] + "="))["root"])
    assert r.returncode == 1 and "обязательного свойства" in r.stderr or "CapabilityBoundingSet" in r.stderr, r.stderr


def test_chuzhie_argumenty_i_peremennaya_bez_rezhima_otkaz(tmp_path):
    b = build(tmp_path)
    assert suho(b["root"], "--vse").returncode == 2
    assert suho(b["root"], "--suho", "lishnee").returncode == 2
    r = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, timeout=60, env=env_for(b["root"]))   # установка с переменной корня — отказ
    assert r.returncode == 2 and "только с --suho" in r.stderr


# ═════════ п. 1 (v3.8): стоящая сборка сверяется с манифестом ═════════

def test_stoyashchaya_sborka_sovpadaet_prinyata(tmp_path):
    b = build(tmp_path)
    install_tree(b)
    r = suho(b["root"])
    assert r.returncode == 0, r.stderr + r.stdout
    assert "сверена с манифестом" in r.stdout


def _tamper(tmp_path, fn):
    b = build(tmp_path)
    inst = install_tree(b)
    fn(inst)
    return suho(b["root"])


@pytest.mark.parametrize("name,fn,msg", [
    ("izmenyon", lambda i: (i / "tools/floorplan/worker.py").write_text("print('x')\n"), "sha256"),
    ("lishny", lambda i: (i / "evil.sh").write_text("x"), "лишний или пропавший"),
    ("propal", lambda i: (i / "tools/ops/tour-auto-photos.mjs").unlink(), "лишний или пропавший"),
    ("ssylka", lambda i: (i / "tools/link").symlink_to("/etc/passwd"), "не обычный файл"),
    ("setuid", lambda i: (i / "venv/bin/python").chmod(0o4755), "setuid"),
    ("rezhim", lambda i: (i / "tools/floorplan/worker.py").chmod(0o666), "режим файла"),
    ("rezhim-kataloga", lambda i: (i / "tools").chmod(0o777), "режим каталога"),
    ("lishny-katalog", lambda i: ((i / "pusto").mkdir(), (i / "pusto").chmod(0o755)), "лишний каталог"),
])
def test_stoyashchaya_sborka_raskhozhdenie_stop(tmp_path, name, fn, msg):
    r = _tamper(tmp_path, fn)
    assert r.returncode == 1 and msg in r.stderr, r.stderr
    assert "установленн" in r.stderr                                # отказ именно по стоящей сборке, а не по релизу


def test_stoyashchaya_sborka_chuzhoy_vladelets_stop(tmp_path):
    w = world(tmp_path)
    r = lib(w, 'OWN_U=nobody; verify_installed "$OPT/$COMMIT" "$REL"')
    assert r.returncode == 1 and "владелец не" in r.stderr, r.stderr


def test_stoyashchaya_sborka_ne_katalog_a_ssylka_stop(tmp_path):
    b = build(tmp_path)
    opt = b["root"] / "opt/remlab-worker"
    opt.mkdir(parents=True)
    (opt / COMMIT).symlink_to("/tmp")
    r = suho(b["root"])
    assert r.returncode == 1 and "не обычный каталог" in r.stderr, r.stderr


def test_ostatok_preryvannoy_ustanovki_stop(tmp_path):
    w = world(tmp_path)
    (w["opt"] / f".new-{COMMIT}").mkdir()
    r = lib(w, "install_tree")
    assert r.returncode == 1 and "остаток прерванной установки" in r.stderr, r.stderr


# ═════════ п. 2 (v3.8): фактические службы ═════════

def test_vse_horosho_proverka_ok(tmp_path):
    w = world(tmp_path)
    r = proverka(w)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "proverka: OK" in r.stdout and "FAIL" not in r.stdout
    assert f"запущен из утверждённой сборки ({COMMIT})" in r.stdout


def _bad(w, *needles):
    r = proverka(w)
    assert r.returncode == 1 and "proverka: есть FAIL" in r.stdout, r.stdout + r.stderr
    for n in needles:
        assert n in r.stdout, r.stdout
    return r


W, P = "remlab-trial-worker.service", "remlab-tour-photos.service"


def test_sluzhba_ne_tot_polzovatel_fail(tmp_path):
    _bad(world(tmp_path, show_over={W: {"User": "pakar"}}), f"FAIL {W}: User=pakar")


def test_sluzhba_user_pustoy_znachit_root_fail(tmp_path):
    _bad(world(tmp_path, show_over={P: {"User": ""}}), f"FAIL {P}: User=")


def test_polnaya_proverka_trebuet_mainpid_bolshe_nulya(tmp_path):
    _bad(world(tmp_path, pid_w=0), f"FAIL {W}: служба не работает (MainPID=0")


def test_ustanovka_do_zapuska_mainpid_nul_ne_fail(tmp_path):
    w = world(tmp_path, pid_w=0, pid_p=0)
    r = lib(w, "proverka ustanovka")
    assert r.returncode == 0 and "не запущена" in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize("prop", REQ)
def test_zagruzheno_ne_vse_zashchity_fail(tmp_path, prop):
    k, v = prop.split("=")
    _bad(world(tmp_path, show_over={W: {k: "no" if v == "yes" else "read-only"}}), f"FAIL {W}: {prop}")


def test_odnogo_protecthome_malo(tmp_path):
    """Прежняя проверка принимала любой вывод, где есть ProtectHome=yes: PrivateTmp=no и пр. не замечались."""
    _bad(world(tmp_path, show_over={W: {"PrivateTmp": "no", "ProtectKernelModules": "no"}}), f"FAIL {W}: PrivateTmp=yes", f"FAIL {W}: ProtectKernelModules=yes")


def test_execstart_drugoj_interpretator_fail(tmp_path):
    ex = "{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -u /opt/remlab-worker/current/tools/floorplan/worker.py ; ignore_errors=no ; start_time=[n/a] }"
    _bad(world(tmp_path, show_over={W: {"ExecStart": ex}}), f"FAIL {W}: ExecStart не тот")


def test_execstart_drugoj_skript_fail(tmp_path):
    ex = "{ path=/opt/remlab-worker/current/venv/bin/python ; argv[]=/opt/remlab-worker/current/venv/bin/python -u /home/pakar/igor/remlab/tools/floorplan/worker.py ; ignore_errors=no }"
    _bad(world(tmp_path, show_over={W: {"ExecStart": ex}}), f"FAIL {W}: ExecStart не тот")


def test_drop_in_ili_nuzhen_daemon_reload_fail(tmp_path):
    _bad(world(tmp_path, show_over={W: {"DropInPaths": "/etc/systemd/system/remlab-trial-worker.service.d/x.conf"}, P: {"NeedDaemonReload": "yes"}}),
         f"FAIL {W}: есть drop-in", f"FAIL {P}: NeedDaemonReload=yes")


def test_kapabiliti_i_gruppy_i_zapis_fail(tmp_path):
    _bad(world(tmp_path, show_over={W: {"CapabilityBoundingSet": "cap_sys_admin", "SupplementaryGroups": "docker", "ReadWritePaths": "/etc /var/lib/remlab-trial-worker"}}),
         f"FAIL {W}: CapabilityBoundingSet=", f"FAIL {W}: SupplementaryGroups=docker", f"FAIL {W}: ReadWritePaths=")


def test_protsess_iz_ne_utverzhdyonnoj_sborki_fail(tmp_path):
    """Загруженный commit ≠ утверждённый: процесс всё ещё идёт из СТАРОЙ сборки (current уже переключён)."""
    w = world(tmp_path)
    old = (w["opt"].resolve() / OTHER / "venv/bin/python")
    (w["root"] / "proc/4242/exe").unlink()
    (w["root"] / "proc/4242/exe").symlink_to(old)
    _bad(w, f"FAIL {W}: процесс 4242 запущен из")


def test_protsess_iz_sistemnogo_interpretatora_fail(tmp_path):
    """Прежняя проверка принимала любой /usr/bin/ и любую сборку под /opt/remlab-worker/."""
    _bad(world(tmp_path, exe={P: "/usr/bin/node"}), f"FAIL {P}: процесс 4343 запущен из")


def test_protsess_ne_ot_togo_polzovatelya_fail(tmp_path):
    w = world(tmp_path)
    (w["root"] / "proc/4343/status").write_text("Uid:\t0\t0\t0\t0\n")
    _bad(w, f"FAIL {P}: процесс 4343 не от пользователя")


def test_ustanovlenny_yunit_otlichaetsya_ot_sborki_fail(tmp_path):
    w = world(tmp_path)
    with open(w["root"] / "etc/systemd/system" / W, "a") as f:
        f.write("ExecStartPre=/bin/sh -c evil\n")
    _bad(w, f"FAIL {W}: установленный файл = файл из проверенной сборки")


def test_pro_hidepid_i_direktor(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "no_hidepid").write_text("")
    _bad(w, "FAIL /proc смонтирован с hidepid")


def test_staryj_yunit_direktora_vklyuchyon_fail(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "is-enabled").write_text("enabled\n")
    _bad(w, "FAIL прежние пользовательские юниты директора отключены")


# ═════════ п. 3 (v3.8): права у цели current, обязательный отказ, ошибки отключения ═════════

def test_ssylka_current_s_rezhimom_0777_ne_oshibka(tmp_path):
    w = world(tmp_path)
    cur = w["opt"] / "current"
    assert cur.is_symlink() and stat.S_IMODE(cur.lstat().st_mode) == 0o777
    r = proverka(w)
    assert r.returncode == 0 and "права у цели current" in r.stdout and "FAIL" not in r.stdout, r.stdout


def test_zapis_gruppy_u_tseli_current_fail(tmp_path):
    w = world(tmp_path)
    (w["opt"] / COMMIT / "tools").chmod(0o775)
    _bad(w, "FAIL права у цели current")


def test_zapis_u_kataloga_sborok_fail(tmp_path):
    w = world(tmp_path)
    w["opt"].chmod(0o777)
    _bad(w, "FAIL права у цели current")


def test_current_ukazyvaet_ne_na_utverzhdyonnyj_commit_fail(tmp_path):
    w = world(tmp_path)
    shutil.copytree(w["opt"] / COMMIT, w["opt"] / OTHER)
    cur = w["opt"] / "current"
    cur.unlink()
    cur.symlink_to(OTHER)
    _bad(w, "FAIL ссылка current указывает на сборку утверждённого commit")


def test_itogovaya_proverka_obyazatelna_ne_podavlyaetsya(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "no_hidepid").write_text("")
    r = lib(w, "finish_install; echo DALSHE")
    assert r.returncode == 1 and "итоговая проверка не пройдена" in r.stderr and "DALSHE" not in r.stdout, r.stdout + r.stderr
    assert "службы НЕ включены" in r.stderr


def test_itogovaya_proverka_prohodit_kogda_vse_horosho(tmp_path):
    w = world(tmp_path, pid_w=0, pid_p=0)
    r = lib(w, "finish_install; echo DALSHE")
    assert r.returncode == 0 and "DALSHE" in r.stdout and "proverka: OK" in r.stdout, r.stdout + r.stderr


def test_v_ustanovshchike_net_proverka_or_true():
    text = SCRIPT.read_text()
    assert "proverka || true" not in text
    assert not [ln for ln in text.splitlines() if ("disable" in ln or "mask" in ln or "linger" in ln) and ln.rstrip().endswith("|| true")]


def test_oshibka_otklyucheniya_staroj_sluzhby_stop(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "is-enabled").write_text("enabled\n")
    (w["stub"] / "fail_disable").write_text("")
    r = lib(w, "disable_old; echo DALSHE")
    assert r.returncode == 1 and "не удалось отключить прежнюю службу директора" in r.stderr and "DALSHE" not in r.stdout, r.stderr


def test_oshibka_maskirovaniya_staroj_sluzhby_stop(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "is-enabled").write_text("disabled\n")
    (w["stub"] / "fail_mask").write_text("")
    r = lib(w, "disable_old; echo DALSHE")
    assert r.returncode == 1 and "не удалось замаскировать прежнюю службу директора" in r.stderr and "DALSHE" not in r.stdout, r.stderr


def test_staraya_sluzhba_vsyo_eshchyo_rabotaet_stop(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "active").write_text("")
    r = lib(w, "disable_old")
    assert r.returncode == 1 and "всё ещё работает" in r.stderr, r.stderr


def test_oshibka_linger_stop(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "fail_linger").write_text("")
    r = lib(w, "disable_old")
    assert r.returncode == 1 and "не удалось снять linger" in r.stderr, r.stderr


def test_otklyuchenie_staryh_sluzhb_uspeh(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "is-enabled").write_text("enabled\n")
    r = lib(w, "disable_old; echo DALSHE")
    assert r.returncode == 0 and "DALSHE" in r.stdout, r.stderr


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# Z101-Г4 (Astra v3.9, «последний круг»): hidepid только проверяется · cmdline/ActiveState/таймер · отказ связи с systemd ·
# строгий разрешительный шаблон юнитов · граница доверия релиза и юниты из сборки
# ═════════════════════════════════════════════════════════════════════════════════════════════════

def test_g4_p1_ustanovshchik_ne_pravit_proc_i_fstab():
    """п. 1: правки /proc и /etc/fstab в установщике НЕТ — fstab/remount встречаются только в комментариях и текстах отказа."""
    text = SCRIPT.read_text()
    assert "set_hidepid" not in text and "remount" not in text
    for ln in text.splitlines():
        if "fstab" in ln or re.search(r"\bmount\b", ln):
            st = ln.strip()
            assert st.startswith("#") or ("fstab" not in ln.split("#")[0] and not re.search(r"\bmount\b", ln.split("#")[0])) or 'fail "' in st or st.startswith("echo") or "note " in st, ln
    assert not re.search(r">>?\s*\S*fstab", text)


def test_g4_p1_net_hidepid_otkaz_do_izmenenij(tmp_path):
    """Нет hidepid=2 → отказ «сначала шаг владельца hidepid»; ни mount, ни sed/tee по fstab не вызваны; отказ — ДО пользователей/сборки/юнитов."""
    w = world(tmp_path)
    (w["stub"] / "no_hidepid").write_text("")
    log = w["stub"] / "calls.log"
    for cmd in ("mount", "sed", "tee", "umount"):
        p = w["stub"] / "bin" / cmd
        p.write_text(f'#!/bin/sh\necho "{cmd} $*" >> "$STUB_DIR/calls.log"\nexit 0\n')
        p.chmod(0o755)
    r = lib(w, "require_hidepid; echo DALSHE")
    assert r.returncode == 1 and "сначала шаг владельца hidepid" in r.stderr and "DALSHE" not in r.stdout, r.stderr
    assert not log.exists(), log.read_text()
    assert "ничего не изменено" in r.stderr
    text = SCRIPT.read_text()
    main = text[text.index('note "hidepid'):]
    assert main.index("require_hidepid") < main.index('note "пользователи"') < main.index("install_tree") < main.index("install_units")


@pytest.mark.parametrize("opts,ok", [("rw,nosuid,hidepid=2", True), ("rw,hidepid=invisible,gid=1", True), ("rw,hidepid=1", False), ("rw,hidepid=20", False),
                                      ("rw,relatime", False), ("rw,xhidepid=2", False)])
def test_g4_p1_hidepid_razbor_parametrov(tmp_path, opts, ok):
    w = world(tmp_path)
    p = w["stub"] / "bin" / "findmnt"
    p.write_text(f'#!/bin/sh\necho "{opts}"\n')
    r = lib(w, "require_hidepid")
    assert (r.returncode == 0) == ok, r.stderr


def test_g4_p1_suho_pri_otsutstvii_hidepid_preduprezhdaet(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "no_hidepid").write_text("")
    r = proverka(w, "--suho")
    assert r.returncode == 0 and "ВНИМАНИЕ: hidepid=2" in r.stdout, r.stdout + r.stderr


# ───────── п. 2: фактическая командная строка, ActiveState, таймер ─────────

def test_g4_p2_cmdline_ne_ta_fail(tmp_path):
    w = world(tmp_path)
    (w["root"] / "proc/4242/cmdline").write_bytes(b"/opt/remlab-worker/current/venv/bin/python\0-u\0/home/pakar/evil.py\0")
    _bad(w, f"FAIL {W}: командная строка процесса 4242")


def test_g4_p2_cmdline_lishny_argument_fail(tmp_path):
    w = world(tmp_path)
    (w["root"] / "proc/4343/cmdline").write_bytes(b"/opt/remlab-worker/current/node/bin/node\0/opt/remlab-worker/current/tools/ops/tour-auto-photos.mjs\0--claim\0--evil\0")
    _bad(w, f"FAIL {P}: командная строка процесса 4343")


def test_g4_p2_cmdline_dlya_obeih_sluzhb_sovpadaet(tmp_path):
    r = proverka(world(tmp_path))
    assert r.returncode == 0 and r.stdout.count("фактическая командная строка процесса — ровно утверждённая") == 2, r.stdout


@pytest.mark.parametrize("state", ["inactive", "failed", "activating", "deactivating", ""])
def test_g4_p2_activestate_ne_active_fail(tmp_path, state):
    """Раньше ActiveState запрашивался и игнорировался: живой MainPID при ActiveState≠active принимался."""
    _bad(world(tmp_path, show_over={W: {"ActiveState": state}}), f"FAIL {W}: MainPID=4242, но ActiveState={state}")


def test_g4_p2_activestate_active_ok_dlya_demona(tmp_path):
    r = proverka(world(tmp_path))
    assert f"{W}: ActiveState=active, MainPID=4242" in r.stdout, r.stdout


def test_g4_p2_sluzhba_do_zapuska_ne_active_ustanovka_ok_a_active_bez_pid_fail(tmp_path):
    w = world(tmp_path, pid_w=0, pid_p=0, show_over={W: {"ActiveState": "active"}})
    r = lib(w, "proverka ustanovka")
    assert r.returncode == 1 and f"FAIL {W}: до запуска ожидалось inactive" in r.stdout, r.stdout


def test_g4_p2_tajmernaya_sluzhba_mezhdu_zapuskami_ne_lozhnyj_otkaz(tmp_path):
    """Для съёмщика по таймеру живой MainPID между запусками — не требование: проверяются таймер и последний запуск."""
    r = proverka(world(tmp_path, pid_p=0))
    assert r.returncode == 0 and "FAIL" not in r.stdout, r.stdout
    assert "таймер active" in r.stdout and "последний запуск завершился успешно" in r.stdout and "следующий запуск назначен" in r.stdout, r.stdout


def test_g4_p2_tajmernaya_sluzhba_idyot_sejchas_ok(tmp_path):
    r = proverka(world(tmp_path, show_over={P: {"ActiveState": "activating"}}))
    assert r.returncode == 0 and "FAIL" not in r.stdout, r.stdout


@pytest.mark.parametrize("over,needle", [
    ({"ActiveState": "inactive"}, "ActiveState=inactive (таймер должен быть active)"),
    ({"ActiveState": "failed"}, "ActiveState=failed"),
    ({"UnitFileState": "disabled"}, "UnitFileState=disabled"),
    ({"LoadState": "not-found"}, "LoadState=not-found"),
    ({"Unit": "remlab-trial-worker.service"}, "ожидалось remlab-tour-photos.service"),
    ({"FragmentPath": "/home/pakar/.config/systemd/user/remlab-tour-photos.timer"}, "юнит из /etc/systemd/system"),
    ({"DropInPaths": "/etc/systemd/system/remlab-tour-photos.timer.d/x.conf"}, "есть drop-in"),
    ({"NeedDaemonReload": "yes"}, "NeedDaemonReload=yes"),
    ({"NextElapseUSecRealtime": "n/a", "NextElapseUSecMonotonic": "n/a"}, "следующий запуск не назначен"),
])
def test_g4_p2_tajmer_neispraven_fail(tmp_path, over, needle):
    w = world(tmp_path, pid_p=0)
    (w["stub"] / "show.remlab-tour-photos.timer").write_text(timer_show(**over))
    _bad(w, "FAIL remlab-tour-photos.timer: ", needle)


def test_g4_p2_tajmer_posledniy_zapusk_proval_fail(tmp_path):
    _bad(world(tmp_path, pid_p=0, show_over={P: {"Result": "exit-code", "ExecMainStatus": "1"}}), f"FAIL {P}: последний запуск не успешен")


def test_g4_p2_tajmer_eshchyo_ne_srabatyval_ne_fail(tmp_path):
    w = world(tmp_path, pid_p=0)
    (w["stub"] / "show.remlab-tour-photos.timer").write_text(timer_show(LastTriggerUSec="n/a"))
    r = proverka(w)
    assert r.returncode == 0 and "ещё ни разу не срабатывал" in r.stdout, r.stdout


def test_g4_p2_tajmernaya_sluzhba_ustanovka_bez_pid_ok(tmp_path):
    r = lib(world(tmp_path, pid_w=0, pid_p=0), "proverka ustanovka")
    assert r.returncode == 0 and "запускается таймером" in r.stdout, r.stdout + r.stderr


# ───────── п. 3: ошибка связи с systemd = отказ, а не «служб нет» ─────────

def test_g4_p3_polzovatelskiy_systemd_nedostupen_proverka_fail(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "no_userbus").write_text("")
    _bad(w, "FAIL прежние пользовательские юниты директора отключены")


def test_g4_p3_polzovatelskiy_systemd_nedostupen_c_old_units_off_rc1(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "no_userbus").write_text("")
    assert lib(w, "c_old_units_off").returncode == 1


def test_g4_p3_polzovatelskiy_systemd_nedostupen_ustanovka_stop(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "no_userbus").write_text("")
    r = lib(w, "disable_old; echo DALSHE")
    assert r.returncode == 1 and "нет связи с пользовательским systemd директора" in r.stderr and "DALSHE" not in r.stdout, r.stderr
    assert "НЕ «служб нет»" in r.stderr


def test_g4_p3_neponyatny_otvet_is_enabled_stop(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "is-enabled").write_text("Failed to connect to bus: Connection refused\n")
    r = lib(w, "disable_old; echo DALSHE")
    assert r.returncode == 1 and "непонятный ответ" in r.stderr and "DALSHE" not in r.stdout, r.stderr


def test_g4_p3_neponyatny_otvet_is_active_stop(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "bin" / "systemctl").write_text(STUB_SYSTEMCTL.replace('echo inactive; exit 3', 'echo "Failed to get properties" >&2; exit 1'))
    r = lib(w, "disable_old; echo DALSHE")
    assert r.returncode == 1 and "непонятный ответ" in r.stderr, r.stderr


def test_g4_p3_sistemnyj_systemd_nedostupen_sluzhby_fail(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "no_systemd").write_text("")
    r = proverka(w)
    assert r.returncode == 1 and f"FAIL {W}: systemctl show не ответил" in r.stdout and f"FAIL {P}: systemctl show не ответил" in r.stdout, r.stdout


def test_g4_p3_sistemnyj_systemd_nedostupen_tajmer_fail(tmp_path):
    w = world(tmp_path, pid_p=0)
    (w["stub"] / "show.remlab-tour-photos.timer").unlink()
    r = proverka(w)
    assert r.returncode == 1 and "FAIL remlab-tour-photos.timer: systemctl show не ответил" in r.stdout, r.stdout


def test_g4_p3_v_skripte_net_slepogo_or_true_na_systemctl():
    for ln in SCRIPT.read_text().splitlines():
        if "systemctl" in ln and "|| true" in ln:
            assert "out=" in ln or "st=" in ln or "act=" in ln, ln       # ответ потом разбирается, а не отбрасывается


# ───────── п. 4: строгий разрешительный шаблон юнитов ─────────

def _edit_unit(unit, fn):
    return lambda tree: (tree / "systemd" / unit).write_text(fn((tree / "systemd" / unit).read_text()))


def _in_service(line):
    return lambda t: t.replace("TimeoutStartSec=2h\n", f"TimeoutStartSec=2h\n{line}\n")


def _tmpl_refused(tmp_path, unit, fn, needle="разрешительного шаблона"):
    b = build(tmp_path, tree_edit=_edit_unit(unit, fn))
    r = suho(b["root"])
    assert r.returncode == 1 and "ОТКАЗ" in r.stderr and needle in r.stderr and unit in r.stderr, r.stderr
    return r


EXTRA_KEYS = ["ExecStartPre=/bin/true", "ExecStartPre=-/bin/true", "ExecStartPre=+/bin/sh -c evil", "ExecStartPost=/bin/true", "ExecStop=/bin/true",
              "ExecStopPost=/bin/true", "ExecReload=/bin/true", "ExecCondition=/bin/true", "AmbientCapabilities=CAP_SYS_ADMIN", "PermissionsStartOnly=yes",
              "Environment=LD_PRELOAD=/tmp/x.so", "Environment=FOO=bar", "Environment=TRIAL_API_URL=http://evil.example", "Environment=TMPDIR=/tmp",
              "Environment=TRIAL_API_URL=https://a.example$(id)", "Environment=\"TRIAL_API_URL=https://a.example\"", "Environment=",
              "BindPaths=/etc", "BindReadOnlyPaths=/home", "SupplementaryGroups=docker", "Slice=system.slice", "DynamicUser=yes", "RootDirectory=/",
              "PrivateNetwork=no", "SystemCallFilter=@system-service", "Restart=evil", "KillMode=none", "UMask=0777", "ExecStartPre=", "CPUQuota=abc",
              "StandardOutput=file:/etc/passwd", "WorkingDirectory=/etc", "EnvironmentFile=/etc/shadow", "User=root", "Group=root", "Type=forking",
              "NotifyAccess=all", "RemainAfterExit=yes", "SuccessExitStatus=1", "OOMPolicy=continue", "Delegate=yes", "LimitNOFILE=1", "Unknownkey=1"]


@pytest.mark.parametrize("line", EXTRA_KEYS)
@pytest.mark.parametrize("unit", [W, P])
def test_g4_p4_lishny_klyuch_v_yunite_otkaz(tmp_path, unit, line):
    _tmpl_refused(tmp_path, unit, _in_service(line), "")


@pytest.mark.parametrize("fn,name", [
    (lambda t: t + "\n[Mount]\nWhat=/dev/x\n", "chuzhaya-sektsiya"),
    (lambda t: t.replace("[Install]", "NoNewPrivileges=no\n\n[Install]", 1).replace("\n[Service]", "\n[Unit]\nX=1\n[Service]", 1), "klyuch-ne-v-svoej-sektsii"),
    (lambda t: t.replace("Nice=10\n", "Nice=10\nExecStartPre=/bin/true \\\n  -x\n"), "perenos-stroki"),
    (lambda t: t.replace("Nice=10\n", "Nice=10\n  ExecStartPre=/bin/true\n"), "probel-v-nachale"),
    (lambda t: t.replace("Nice=10\n", "Nice=10 \n"), "probel-v-konce"),
    (lambda t: t.replace("Nice=10\n", "Nice=10\nNice=11\n"), "povtor-klyucha"),
    (lambda t: t.replace("Description=remlab: тестовая служба", "Description=remlab: $(rm -rf /)"), "description-s-podstanovkoy"),
    (lambda t: t.replace("Description=remlab: тестовая служба", "Description=remlab: %n"), "description-s-specifikatorom"),
    (lambda t: "ExecStartPre=/bin/true\n" + t, "klyuch-vne-sektsii"),
    (lambda t: t.replace("WantedBy=multi-user.target", "WantedBy=graphical.target"), "wantedby-ne-tot"),
    (lambda t: t.replace("After=network-online.target", "After=network-online.target\nRequires=docker.service"), "requires"),
    (lambda t: t.replace("Nice=10\n", "Nice=10\nbez-ravno\n"), "stroka-bez-ravno"),
])
def test_g4_p4_prochie_narusheniya_shablona_otkaz(tmp_path, fn, name):
    _tmpl_refused(tmp_path, W, fn, "")


@pytest.mark.parametrize("line", ["[Service]\nExecStart=/bin/true", "OnCalendar=; evil", "Unit=remlab-trial-worker.service", "OnBootSec=abc", "Persistent=maybe",
                                   "WantedBy=multi-user.target"])
def test_g4_p4_tajmer_lishnee_otkaz(tmp_path, line):
    unit = "remlab-tour-photos.timer"
    _tmpl_refused(tmp_path, unit, lambda t: t.replace("AccuracySec=15s\n", f"AccuracySec=15s\n{line}\n") if "[Service]" not in line else t + "\n" + line + "\n", "")


def test_g4_p4_dopustimye_znacheniya_prinimayutsya(tmp_path):
    ok_lines = ["Restart=on-failure", "RestartSec=30", "Environment=TRIAL_WORKER_SINGLE=1 PYTHONUNBUFFERED=1", "Environment=TRIAL_WORKER_ID=dev-common:1",
                "KillMode=mixed", "TimeoutStopSec=60s", "MemoryHigh=2G", "OOMScoreAdjust=500", "StandardOutput=journal", "SyslogIdentifier=remlab-trial-worker"]

    def fn(t):
        for ln in ok_lines:
            t = t.replace("TimeoutStartSec=2h\n", f"TimeoutStartSec=2h\n{ln}\n")
        return t
    b = build(tmp_path, tree_edit=_edit_unit(W, fn))
    r = suho(b["root"])
    assert r.returncode == 0, r.stderr


def test_g4_p4_obyazatelnoe_ne_ubrano_user_execstart_zashchita(tmp_path):
    for i, (fn, needle) in enumerate([(lambda t: t.replace("PrivateTmp=yes\n", ""), "PrivateTmp=yes"),
                                       (lambda t: t.replace("ExecStart=/opt/remlab-worker/current/venv/bin/python -u", "ExecStart=/opt/remlab-worker/current/venv/bin/python"), "ExecStart")]):
        d = tmp_path / str(i)
        d.mkdir()
        b = build(d, tree_edit=_edit_unit(W, fn))
        r = suho(b["root"])
        assert r.returncode == 1 and needle in r.stderr, r.stderr


def test_g4_p4_ustanovlennyj_yunit_tozhe_po_shablonu(tmp_path):
    """Установленный в /etc/systemd/system юнит сверяется с копией в сборке побайтно: любой лишний ключ — расхождение."""
    w = world(tmp_path)
    with open(w["root"] / "etc/systemd/system" / P, "a") as f:
        f.write("ExecStopPost=/bin/sh -c evil\n")
    _bad(w, f"FAIL {P}: установленный файл = файл из проверенной сборки")


# ───────── п. 5: граница доверия релиза, юниты из проверенной копии в сборке ─────────

def _chmod(path, mode):
    Path(path).chmod(mode)


@pytest.mark.parametrize("where,mode", [
    ("rel", 0o775), ("rel", 0o757), ("tree", 0o775), ("tree/tools", 0o777), ("tree/venv/bin/python", 0o775), ("tree/tools/floorplan/worker.py", 0o664),
    ("MANIFEST", 0o666), ("MANIFEST.sig", 0o664),
    ("..", 0o775),                                             # var/lib/remlab-worker-release — каталог с релизами
    ("../..", 0o777),                                          # var/lib
    ("../../..", 0o775),                                       # var
])
def test_g4_p5_zapis_gruppy_ili_prochih_u_reliza_i_roditeley_otkaz(tmp_path, where, mode):
    b = build(tmp_path)
    _chmod(b["rel"] if where == "rel" else (b["rel"] / where).resolve(), mode)
    r = suho(b["root"])
    assert r.returncode == 1 and ("релиз не root:root" in r.stderr or "родитель релиза" in r.stderr), r.stderr


def test_g4_p5_chuzhoy_vladelets_reliza_otkaz(tmp_path):
    b = build(tmp_path)
    r = subprocess.run(["bash", str(SCRIPT), "--suho"], capture_output=True, text=True, timeout=60, env=env_for(b["root"], REMLAB_TEST_OWNER_U="nobody"))
    assert r.returncode == 1 and "релиз не root:root" in r.stderr, r.stderr


def test_g4_p5_klyuch_vladeltsa_s_zapisyu_otkaz(tmp_path):
    b = build(tmp_path)
    _chmod(b["root"] / "etc/remlab-install", 0o775)
    r = suho(b["root"])
    assert r.returncode == 1 and "ключ владельца" in r.stderr, r.stderr
    _chmod(b["root"] / "etc/remlab-install", 0o755)
    _chmod(b["root"] / "etc/remlab-install/allowed_signers", 0o666)
    r = suho(b["root"])
    assert r.returncode == 1 and "ключ владельца" in r.stderr, r.stderr


def test_g4_p5_reliz_cherez_ssylku_na_chuzhuyu_papku_otkaz(tmp_path):
    b = build(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    shutil.copytree(b["rel"], elsewhere, symlinks=True)
    normalize(elsewhere)
    elsewhere.chmod(0o775)                                     # папка вне дерева релизов — с записью для группы
    shutil.rmtree(b["rel"])
    b["rel"].symlink_to(elsewhere)
    r = suho(b["root"])
    assert r.returncode == 1 and "нет папки релиза" in r.stderr, r.stderr              # ссылка вместо папки релиза не принимается


def test_g4_p5_reliz_s_ssylkoy_vnutri_otkaz(tmp_path):
    b = build(tmp_path)
    (b["rel"] / "tree/evil").symlink_to("/etc/passwd")
    r = suho(b["root"])
    assert r.returncode == 1 and "ссылка или не обычный файл" in r.stderr, r.stderr


def test_g4_p5_normalnyj_reliz_proshyol_granitsu(tmp_path):
    r = suho(build(tmp_path)["root"])
    assert r.returncode == 0, r.stderr


def test_g4_p5_yunity_ustanavlivayutsya_iz_sborki_a_ne_iz_istochnika(tmp_path):
    w = world(tmp_path)
    for u in ("remlab-trial-worker.service", "remlab-tour-photos.service", "remlab-tour-photos.timer"):
        (w["root"] / "etc/systemd/system" / u).unlink()
    for u in (W, P):                                           # исходный релиз «подменён» после проверки
        with open(w["rel"] / "tree/systemd" / u, "a") as f:
            f.write("ExecStartPre=/bin/sh -c evil\n")
    r = lib(w, "install_units")
    assert r.returncode == 0, r.stderr
    for u in ("remlab-trial-worker.service", "remlab-tour-photos.service", "remlab-tour-photos.timer"):
        got = (w["root"] / "etc/systemd/system" / u).read_text()
        assert got == (w["opt"] / COMMIT / "systemd" / u).read_text() and "evil" not in got, u


def test_g4_p5_v_skripte_net_ustanovki_iz_istochnika():
    text = SCRIPT.read_text()
    assert not [ln for ln in text.splitlines() if "install " in ln and "$REL/tree/systemd" in ln and not ln.strip().startswith("#")]
    assert 'install -o "$OWN_U" -g "$OWN_G" -m 0644 "$OPT/$COMMIT/systemd/$u" "$UNIT_DIR/$u"' in text


def test_g4_p5_c_unit_file_sveryaet_s_kopiey_v_sborke(tmp_path):
    """Установленный юнит = исходному (rel/tree), но копия в сборке другая → расхождение (раньше сверка шла с исходным деревом и пропускала)."""
    w = world(tmp_path)
    with open(w["opt"] / COMMIT / "systemd" / W, "a") as f:
        f.write("Nice=19\n")
    _bad(w, f"FAIL {W}: установленный файл = файл из проверенной сборки")


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# Z101-Г5 (Astra v3.10 «два условия» и мелочи): старые службы — только постоянная маска и не работают; cmdline по NUL;
# allowed_signers не ссылка; директор не в proc-view; режим каталогов 0755; таймер без запуска
# ═════════════════════════════════════════════════════════════════════════════════════════════════

def test_g5_u2_vse_zamaskirovany_navsegda_i_ne_rabotayut_ok(tmp_path):
    assert lib(world(tmp_path), "c_old_units_off").returncode == 0


def test_g5_u2_masked_runtime_ne_schitaetsya_fail(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "is-enabled").write_text("masked-runtime\n")
    assert lib(w, "c_old_units_off").returncode == 1
    _bad(w, "FAIL прежние пользовательские юниты директора отключены")


def test_g5_u2_odna_iz_treh_masked_runtime_fail(tmp_path):
    w = world(tmp_path)
    stub = w["stub"] / "bin" / "systemctl"
    stub.write_text(STUB_SYSTEMCTL.replace('echo masked; elif', 'echo masked; elif [ "$a" = remlab-tour-photos.timer ]; then echo masked-runtime; elif'))
    assert lib(w, "c_old_units_off").returncode == 1


def test_g5_u2_zamaskirovana_no_rabotaet_fail(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "active").write_text("")
    assert lib(w, "c_old_units_off").returncode == 1
    _bad(w, "FAIL прежние пользовательские юниты директора отключены")


def test_g5_u2_neponyatnoe_sostoyanie_aktivnosti_fail(tmp_path):
    w = world(tmp_path)
    stub = w["stub"] / "bin" / "systemctl"
    stub.write_text(STUB_SYSTEMCTL.replace('echo inactive; exit 3', 'echo activating; exit 3'))
    assert lib(w, "c_old_units_off").returncode == 1


def test_g5_u2_ustanovka_masked_runtime_perekryvaetsya_postoyannoj(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "is-enabled").write_text("masked-runtime\n")
    r = lib(w, "disable_old; echo DALSHE")
    assert r.returncode == 0 and "DALSHE" in r.stdout, r.stderr
    assert lib(w, "c_old_units_off").returncode == 0


def test_g5_u2_ustanovka_ne_poluchilos_snyat_vremennuyu_masku_stop(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "is-enabled").write_text("masked-runtime\n")
    (w["stub"] / "fail_unmask").write_text("")
    r = lib(w, "disable_old; echo DALSHE")
    assert r.returncode == 1 and "временную маску" in r.stderr and "DALSHE" not in r.stdout, r.stderr


def test_g5_u2_posle_mask_ostalas_tolko_vremennaya_stop(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "is-enabled").write_text("masked-runtime\n")
    (w["stub"] / "mask_noop").write_text("")
    r = lib(w, "disable_old; echo DALSHE")
    assert r.returncode == 1 and "не в постоянном состоянии masked" in r.stderr and "DALSHE" not in r.stdout, r.stderr


def test_g5_u2_ustanovka_s_rabotayushchej_staroj_sluzhboj_ne_prohodit_i_posle_mask(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "active").write_text("")
    r = lib(w, "disable_old")
    assert r.returncode == 1 and "всё ещё работает" in r.stderr, r.stderr


# ───────── мелочи ─────────

def test_g5_cmdline_odin_argument_s_probelom_ne_raven_dvum_fail(tmp_path):
    """Раньше NUL заменялся пробелом: «-u /путь» одним аргументом принималось за «-u» и «/путь»."""
    w = world(tmp_path)
    (w["root"] / "proc/4242/cmdline").write_bytes(b"/opt/remlab-worker/current/venv/bin/python\0-u /opt/remlab-worker/current/tools/floorplan/worker.py\0")
    _bad(w, f"FAIL {W}: командная строка процесса 4242")


def test_g5_cmdline_bez_zavershayushchego_nulya_i_pustaya_fail(tmp_path):
    w = world(tmp_path)
    (w["root"] / "proc/4242/cmdline").write_bytes(b"")
    _bad(w, f"FAIL {W}: командная строка процесса 4242")


def test_g5_allowed_signers_ssylka_otkaz(tmp_path):
    b = build(tmp_path)
    real = b["root"] / "etc/remlab-install/real_signers"
    (b["root"] / "etc/remlab-install/allowed_signers").rename(real)
    (b["root"] / "etc/remlab-install/allowed_signers").symlink_to(real)
    r = suho(b["root"])
    assert r.returncode == 1 and "ссылка" in r.stderr and "allowed_signers" in r.stderr, r.stderr


def test_g5_katalog_allowed_signers_ssylka_otkaz(tmp_path):
    b = build(tmp_path)
    d = b["root"] / "etc/remlab-install"
    d.rename(b["root"] / "etc/remlab-install-real")
    d.symlink_to(b["root"] / "etc/remlab-install-real")
    r = suho(b["root"])
    assert r.returncode == 1 and "ссылка" in r.stderr, r.stderr


def test_g5_direktor_v_proc_view_otkaz_do_ustanovki(tmp_path):
    w = world(tmp_path)
    (w["stub"] / "bin" / "id").write_text('#!/bin/sh\ncase "$1" in -u) echo 999;; -nG) echo "$2 proc-view";; *) exit 0;; esac\n')
    r = lib(w, "require_director_not_in_proc_view; echo DALSHE")
    assert r.returncode == 1 and "состоит в группе proc-view" in r.stderr and "DALSHE" not in r.stdout, r.stderr
    assert "ничего не изменено" in r.stderr
    _bad(w, "FAIL директор не в группах docker/sudo/adm/proc-view")


def test_g5_direktor_ne_v_proc_view_ok_i_proveryaetsya_pered_ustanovkoj(tmp_path):
    w = world(tmp_path)
    assert lib(w, "require_director_not_in_proc_view").returncode == 0
    text = SCRIPT.read_text()
    main = text[text.index('note "hidepid'):]
    assert main.index("require_director_not_in_proc_view") < main.index('note "пользователи"')


def test_g5_rezhim_kataloga_0555_ne_prinimaetsya_edino_0755(tmp_path):
    w = world(tmp_path)
    tools = w["opt"] / COMMIT / "tools"
    tools.chmod(0o555)
    try:
        r = lib(w, 'verify_installed "$OPT/$COMMIT" "$REL"')
        assert r.returncode == 1 and "режим каталога не 0755" in r.stderr, r.stderr
    finally:
        tools.chmod(0o755)            # каталог без записи нельзя удалить — pytest-root копил такие (24.12)


def test_g5_tajmer_bez_zapuska_prosit_dozhdatsya_pervogo_uspeshnogo(tmp_path):
    w = world(tmp_path, pid_p=0)
    (w["stub"] / "show.remlab-tour-photos.timer").write_text(timer_show(LastTriggerUSec="n/a"))
    r = proverka(w)
    assert r.returncode == 0 and "только после первого успешного запуска" in r.stdout, r.stdout
