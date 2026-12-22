"""Z117: остановка одноразового раннера так, как её делает systemd (`ci-runner.service`: KillMode=mixed, KillSignal=SIGINT — сигнал
ТОЛЬКО главному процессу), без Azure и GitHub. Настоящие `run.sh` и `run-helper.sh.template` выпуска actions/runner (папка fixtures,
версия = VERSIYA в infra/ci-runner/ustanovka.sh), вместо `bin/Runner.Listener` — подставной скрипт: пишет, с чем запущен и какой сигнал
получил.

Что ловим: по умолчанию run.sh сигнал не перехватывает (ждёт run-helper.sh на переднем плане) — SIGINT от systemd до раннера не доходит,
через 20 с всех убивает SIGKILL и задача теряется молча. `ci-runner.sh zapusk` ставит RUNNER_MANUALLY_TRAP_SIG=1: run.sh пересылает
INT/TERM группе раннера, раннер снимает задачу и выходит сам за секунды."""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PAPKA = ROOT / "infra" / "ci-runner"
VERSIYA = re.search(r"^VERSIYA=(\S+)$", (PAPKA / "ustanovka.sh").read_text(encoding="utf-8"), re.M).group(1)
FIXTURES = Path(__file__).resolve().parent / "fixtures" / f"actions-runner-{VERSIYA}"

PODSTAVNOJ_LISTENER = """#!/bin/bash
# подставной Runner.Listener: аргументы → listener, сигнал → signaly, затем выход 0 (как раннер, снявший задачу)
printf '%s\\n' "$*" > "$OUT/listener"
trap 'echo INT >> "$OUT/signaly"; exit 0' INT
trap 'echo TERM >> "$OUT/signaly"; exit 0' TERM
[ -n "${SAM_VYJTI:-}" ] && exit "$SAM_VYJTI"
touch "$OUT/gotov"
while :; do sleep 0.1; done
"""


def _kak_systemd() -> None:
    """Сигналы в дочернем процессе — как у службы systemd: все по умолчанию и ни один не заблокирован. Без этого тест зависит от того,
    кто его запустил: фоновый запуск из скрипта (`… &`, цепочка пушей, prepush) отдаёт детям SIGINT «игнорировать», а bash ловушку
    на сигнал, игнорированный при входе, не ставит — ни run.sh, ни раннер INT не видят (22.12: prepush bffddea96 — TimeoutExpired [2] и [15])."""
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGQUIT, signal.SIGHUP):
        signal.signal(s, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_SETMASK, [])


def _rannner(tmp_path: Path) -> Path:
    r = tmp_path / "actions-runner"
    (r / "bin").mkdir(parents=True)
    for f in ("run.sh", "run-helper.sh.template"):
        shutil.copy2(FIXTURES / f, r / f)
        (r / f).chmod(0o755)
    lst = r / "bin" / "Runner.Listener"
    lst.write_text(PODSTAVNOJ_LISTENER, encoding="utf-8")
    lst.chmod(0o755)
    return r


def _sreda(tmp_path: Path, **dop: str) -> dict:
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "RUNNER_MANUALLY_TRAP_SIG"}
    env.update(OUT=str(out), **dop)
    return env


def _zhdat(put: Path, sekund: float = 15.0) -> None:
    konec = time.monotonic() + sekund
    while not put.exists():
        assert time.monotonic() < konec, f"не дождался {put.name}"
        time.sleep(0.05)


def _zapusk_cherez_nash_skript(tmp_path: Path, **dop: str) -> subprocess.Popen:
    r = _rannner(tmp_path)
    jit = tmp_path / "jit"
    jit.write_text("JITCFG123", encoding="utf-8")
    env = _sreda(tmp_path, CI_RUNNER_DIR=str(r), CI_RUNNER_JIT=str(jit), CI_RUNNER_METKI=str(tmp_path / "metki"), **dop)
    # своя группа процессов — как служба systemd; сигнал шлём только главному процессу (KillMode=mixed)
    return subprocess.Popen(["bash", str(PAPKA / "ci-runner.sh"), "zapusk"], env=env, start_new_session=True, preexec_fn=_kak_systemd,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def test_fixtures_toj_zhe_versii_chto_ustanovka():
    assert (FIXTURES / "run.sh").is_file() and (FIXTURES / "run-helper.sh.template").is_file(), \
        f"нет {FIXTURES}: положить run.sh и run-helper.sh.template выпуска {VERSIYA}"
    assert "RUNNER_MANUALLY_TRAP_SIG" in (FIXTURES / "run.sh").read_text(encoding="utf-8")


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_signal_glavnomu_processu_raner_snimaet_zadachu_i_vyhodit(tmp_path, sig):
    _signal_i_vyhod(tmp_path, sig)


def test_zapustivshij_ignoriruet_int_signal_vsyo_ravno_dohodit(tmp_path):
    """Как фоновый запуск (`… &` в скрипте, цепочка пушей): у запустившего SIGINT игнорируется — тест обязан это снять, как systemd."""
    staryj = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        _signal_i_vyhod(tmp_path, signal.SIGINT)
    finally:
        signal.signal(signal.SIGINT, staryj)


def _signal_i_vyhod(tmp_path: Path, sig: int) -> None:
    p = _zapusk_cherez_nash_skript(tmp_path)
    try:
        _zhdat(tmp_path / "out" / "gotov")
        t0 = time.monotonic()
        os.kill(p.pid, sig)
        kod = p.wait(timeout=15)
        za = time.monotonic() - t0
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    out = tmp_path / "out"
    assert (out / "signaly").read_text().split() == ["INT"], "run.sh пересылает группе раннера INT (и на TERM тоже)"
    assert (out / "listener").read_text().strip() == "run --jitconfig JITCFG123"
    assert not (tmp_path / "jit").exists(), "JIT-настройка не остаётся на диске"
    # раннер вышел 0, а run.sh — 128+сигнал (wait прерван ловушкой); служба считает это успехом: SuccessExitStatus=130 143
    assert kod == 128 + sig and za < 10, (kod, za, p.stdout.read().decode(errors="replace"))   # TimeoutStopSec=20 — с запасом
    assert "SuccessExitStatus=130 143" in (PAPKA / "ci-runner.service").read_text(encoding="utf-8").splitlines()


def test_zadacha_konchilas_sama_vyhod_bez_povtora(tmp_path):
    p = _zapusk_cherez_nash_skript(tmp_path, SAM_VYJTI="0")
    try:
        kod = p.wait(timeout=15)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    vyvod = p.stdout.read().decode(errors="replace")
    assert kod == 0 and vyvod.count("Exiting runner") == 1 and "Restarting" not in vyvod, vyvod


def test_bez_peremennoj_signal_do_rannera_ne_dohodit(tmp_path):
    """Почему переменная обязательна: тот же run.sh без неё, сигнал — только главному процессу, как у systemd."""
    r = _rannner(tmp_path)
    p = subprocess.Popen(["bash", str(r / "run.sh"), "--jitconfig", "X"], env=_sreda(tmp_path), cwd=r, start_new_session=True,
                         preexec_fn=_kak_systemd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _zhdat(tmp_path / "out" / "gotov")
        os.kill(p.pid, signal.SIGINT)
        time.sleep(1.5)
        assert p.poll() is None, "run.sh вышел — значит, сигнал теперь ловит сам; пересмотреть RUNNER_MANUALLY_TRAP_SIG"
        assert not (tmp_path / "out" / "signaly").exists()
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()


def test_zapusk_stavit_peremennuyu():
    t = (PAPKA / "ci-runner.sh").read_text(encoding="utf-8")
    assert t.index("export RUNNER_MANUALLY_TRAP_SIG=1") < t.index('exec ./run.sh --jitconfig "$cfg"')
