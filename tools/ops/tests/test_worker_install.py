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
    "remlab-tour-photos.service": ("remlab-photos", "node/bin/node", "/opt/remlab-worker/current/tools/ops/tour-auto-photos.mjs"),
}


def service_text(unit: str) -> str:
    user, interp, args = SPEC[unit]
    lines = ["[Service]", f"User={user}", *REQ, "CapabilityBoundingSet=", f"ReadWritePaths=/var/lib/{user}",
             f"ExecStart=/opt/remlab-worker/current/{interp} {args}"]
    return "\n".join(lines) + "\n"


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
        "venv/bin/python": ("#!/bin/sh\nexit 0\n", 0o755),
        "node/bin/node": ("#!/bin/sh\nexit 0\n", 0o755),
        "tools/floorplan/worker.py": ("print('w')\n", 0o644),
        "tools/ops/tour-auto-photos.mjs": ("console.log(1)\n", 0o644),
        "systemd/remlab-trial-worker.service": (service_text("remlab-trial-worker.service"), 0o644),
        "systemd/remlab-tour-photos.service": (service_text("remlab-tour-photos.service"), 0o644),
        "systemd/remlab-tour-photos.timer": ("[Timer]\nOnBootSec=1min\n", 0o644),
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
    d = {"User": user, "MainPID": str(pid), "ActiveState": "active" if pid else "inactive", "FragmentPath": f"/etc/systemd/system/{unit}",
         "DropInPaths": "", "NeedDaemonReload": "no",
         "ExecStart": f"{{ path=/opt/remlab-worker/current/{interp} ; argv[]=/opt/remlab-worker/current/{interp} {args} ; ignore_errors=no ; "
                      "start_time=[n/a] ; stop_time=[n/a] ; pid=0 ; code=(null) ; status=0/0 }",
         "SupplementaryGroups": "", "CapabilityBoundingSet": "", "ReadWritePaths": f"/var/lib/{user}"}
    d.update({k: v for k, v in (p.split("=") for p in REQ)})
    d.update(over)
    return "\n".join(f"{k}={v}" for k, v in d.items()) + "\n"


STUB_SYSTEMCTL = """#!/bin/sh
S="$STUB_DIR"
for a; do last="$a"; done
case " $* " in
  *" show "*) cat "$S/show.$last" ;;
  *" is-enabled "*) if [ -e "$S/is-enabled" ]; then cat "$S/is-enabled"; else echo masked; fi; exit 1 ;;
  *" disable "*) if [ -e "$S/fail_disable" ]; then echo boom >&2; exit 1; fi; exit 0 ;;
  *" mask "*) if [ -e "$S/fail_mask" ]; then echo boom >&2; exit 1; fi; exit 0 ;;
  *" is-active "*) if [ -e "$S/active" ]; then exit 0; fi; exit 3 ;;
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
    b = build(tmp_path)
    install_tree(b)
    r = subprocess.run(["bash", str(SCRIPT), "--suho"], capture_output=True, text=True, timeout=60,
                       env=env_for(b["root"], REMLAB_TEST_OWNER_U="nobody"))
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
    _bad(world(tmp_path, pid_w=0), f"FAIL {W}: MainPID=0")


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
