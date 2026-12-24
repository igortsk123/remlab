"""Z117: остановка одноразового раннера так, как её делает systemd (`ci-runner.service`: KillMode=mixed, KillSignal=SIGINT — сигнал
ТОЛЬКО главному процессу), без Azure и GitHub. Настоящие `run.sh` и `run-helper.sh.template` выпуска actions/runner (папка fixtures,
версия = VERSIYA в infra/ci-runner/ustanovka.sh), вместо `bin/Runner.Listener` — подставной скрипт: пишет, с чем запущен и какой сигнал
получил.

Что ловим: по умолчанию run.sh сигнал не перехватывает (ждёт run-helper.sh на переднем плане) — SIGINT от systemd до раннера не доходит,
через 20 с всех убивает SIGKILL и задача теряется молча. `ci-runner.sh zapusk` ставит RUNNER_MANUALLY_TRAP_SIG=1: run.sh пересылает
INT/TERM группе раннера, раннер снимает задачу и выходит сам за секунды."""
from __future__ import annotations

import contextlib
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
# не вечно: если тест убит без «finally» (таймаут prepush, kill pytest), подставной раннер сам уйдёт, а не будет жить сутки (24.12: 328 штук)
for _ in $(seq 1 900); do sleep 0.1; done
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


def _zhivye(tmp_path: Path) -> list[tuple[int, str]]:
    """Живые процессы, чья командная строка называет папку этого теста: run.sh, run-helper.sh, подставной раннер. Нужен именно поиск по папке:
    run.sh с RUNNER_MANUALLY_TRAP_SIG включает `set -m`, и run-helper.sh с раннером уходят в СВОЮ группу процессов — `killpg(главного)` их не достаёт
    (24.12: сбой теста оставлял их живыми, за сутки набралось 328)."""
    metka, svoj, nashli = str(tmp_path), os.getpid(), []
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == svoj:
            continue
        try:
            cmd = Path(f"/proc/{d}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if metka in cmd:
            nashli.append((int(d), cmd.strip()))
    return nashli


def _ubit_vsyo(p: subprocess.Popen, tmp_path: Path) -> None:
    """Для `finally`: главный процесс с его группой и ВСЕХ, кто назвал папку теста (в том числе в других группах). Только процессы этого теста."""
    if p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    konec = time.monotonic() + 5
    while time.monotonic() < konec:
        zhivye = _zhivye(tmp_path)
        if not zhivye:
            break
        for pid, _ in zhivye:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        time.sleep(0.05)
    p.wait()


@contextlib.contextmanager
def _storozh_potomkov(tmp_path: Path):
    """Сторож: после блока от него не остаётся живых процессов. Остались — добиваем (чтобы не копились) и роняем тест: чинить `finally`, а не терпеть."""
    yield
    ostalis = _zhivye(tmp_path)
    for pid, _ in ostalis:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    assert not ostalis, f"тест оставил живые процессы: {ostalis}"


@pytest.fixture(autouse=True)
def net_zhivyh_potomkov(tmp_path):
    with _storozh_potomkov(tmp_path):
        yield


def test_storozh_ronyaet_test_s_zhivym_potomkom(tmp_path):
    """Сам сторож: оставленный живым процесс с папкой теста в командной строке — AssertionError, и процесс добит."""
    with pytest.raises(AssertionError, match="оставил живые процессы"):
        with _storozh_potomkov(tmp_path):
            subprocess.Popen(["bash", "-c", "for _ in $(seq 1 300); do sleep 0.1; done", "--", str(tmp_path)], start_new_session=True)
            time.sleep(0.3)
    time.sleep(0.2)
    assert _zhivye(tmp_path) == []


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
        _ubit_vsyo(p, tmp_path)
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
        _ubit_vsyo(p, tmp_path)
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
        _ubit_vsyo(p, tmp_path)


def test_ubit_vsyo_dobivaet_raner_v_drugoj_gruppe(tmp_path):
    """Корень утечки 24.12: после `killpg(главного)` run-helper.sh и подставной раннер (своя группа из-за `set -m`) остаются живыми.
    Контроль показывает дыру, `_ubit_vsyo` её закрывает — если убрать поиск по папке теста, второй assert красный."""
    p = _zapusk_cherez_nash_skript(tmp_path)
    try:
        _zhdat(tmp_path / "out" / "gotov")
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        ostalis = _zhivye(tmp_path)
        assert any("Runner.Listener" in c for _, c in ostalis), f"killpg главного теперь достаёт раннера — пересмотреть _ubit_vsyo: {ostalis}"
    finally:
        _ubit_vsyo(p, tmp_path)
    assert _zhivye(tmp_path) == []


def test_zapusk_stavit_peremennuyu():
    t = (PAPKA / "ci-runner.sh").read_text(encoding="utf-8")
    assert t.index("export RUNNER_MANUALLY_TRAP_SIG=1") < t.index('exec ./run.sh --jitconfig "$cfg"')
