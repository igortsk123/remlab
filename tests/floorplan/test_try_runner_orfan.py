"""Осиротевший раннер агента (23.12, тур DnteKcq2NNqJBNTBtMWqGg): потеря аренды убивает процесс задания, а раннер (своя сессия) живёт и пишет в `run/`,
которую повтор уже унёс в сторону → «уже есть table.tsv», «агент не дал ответа». Защита: SIGTERM гасит раннер; повтор останавливает живой раннер прошлой попытки до переноса."""
from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import try_etazhi as te  # noqa: E402


def _ctx(tmp_path):
    return te.Ctx(tmp_path / 'wd', {'dir': str(tmp_path)}, 'AbCdEfGhIjKlMnOp', tmp_path / 'sheet.png', '', lambda _s: None, 10.0, sys.executable, slot=False)


def _child(ctx, ime=te.RUNNER):
    """Настоящий процесс, у которого в командной строке имя раннера и папка выхода, как у боевого. Живёт, пока тест его не погасит (`_konec`): раньше он «сам кончался за 4 с», и на
    медленном раннере CI (пауза теста дольше 4 с) процесс умирал до проверки — у кончившегося, но не прочитанного процесса cmdline пуст, раннер «не жив», `stopped == []` (26.12, прогон 4315)."""
    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)', ime, '--out', str(ctx.run)], start_new_session=True)
    konec = time.monotonic() + 10.0                                          # сразу после Popen /proc/<pid>/cmdline бывает ПУСТОЙ (ядро ещё не записало аргументы) → ждём, как боевой раннер к моменту повтора
    while ime.encode() not in Path(f'/proc/{p.pid}/cmdline').read_bytes():
        assert time.monotonic() < konec, 'у подставного раннера так и не появилась командная строка'
        time.sleep(0.005)
    return p


def _konec(p):
    """Погасить подставной раннер: своя сессия (`start_new_session`) → группа = его pid, чужих не заденем; дальше wait — без зомби."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(p.pid, signal.SIGKILL)
    p.wait()


def test_alive_runner_of_previous_attempt_is_stopped_before_move(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    ctx.run.mkdir(parents=True)
    (ctx.run / 'vetka-a' / 'input').mkdir(parents=True)
    p = _child(ctx)
    try:
        te.zapisat_runner(ctx, p)
        stopped = []
        monkeypatch.setattr(te, 'stop_group_pid', lambda pid, **k: stopped.append((pid, (ctx.run / 'vetka-a' / 'input').is_dir())))
        te.nezakonchennyj_v_storonu(ctx)
        assert stopped == [(p.pid, True)]                                    # остановлен ДО переноса: run/ ещё на месте
        assert (ctx.root / te.RUN_BROSHENO).is_dir()
    finally:
        _konec(p)


def test_dead_foreign_or_other_run_pid_is_left_alone(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    ctx.run.mkdir(parents=True)
    monkeypatch.setattr(te, 'stop_group_pid', lambda *a, **k: pytest.fail('остановлен чужой или мёртвый процесс'))
    ctx.root.mkdir(parents=True, exist_ok=True)
    for pid in (None, 0, 1, True, 999999999, os.getpid()):                   # нет, служебные, мёртвый, наш собственный (в командной строке нет раннера)
        (ctx.root / te.RUNNER_PID).write_text(json.dumps({'pid': pid}), encoding='utf-8')
        assert te.staryj_runner_stop(ctx) is None
    (ctx.root / te.RUNNER_PID).write_text('не json', encoding='utf-8')
    assert te.staryj_runner_stop(ctx) is None
    p = _child(ctx)                                                          # раннер ДРУГОГО задания (другая папка выхода)
    try:
        te.zapisat_runner(ctx, p)
        other = tmp_path / 'drugoe' / 'run'
        monkeypatch.setattr(ctx, 'run', other, raising=False)
        assert te.staryj_runner_stop(ctx) is None
    finally:
        _konec(p)


def test_answer_ready_means_nothing_moved_and_runner_not_touched(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    ctx.opus.mkdir(parents=True)
    (ctx.opus / 'plan-clean.json').write_text('{}', encoding='utf-8')
    (ctx.opus / 'guard.json').write_text('{}', encoding='utf-8')
    monkeypatch.setattr(te, 'staryj_runner_stop', lambda c: pytest.fail('ответ готов — раннер не трогаем'))
    assert te.nezakonchennyj_v_storonu(ctx) is None


def test_sigterm_during_agent_wait_stops_runner_group_and_restores_handler(monkeypatch):
    if threading.current_thread() is not threading.main_thread():
        pytest.skip('сигналы только в главном потоке')
    stopped = []
    fake = object()
    monkeypatch.setattr(te, 'stop_group', lambda p, grace_s=10.0: stopped.append(p))
    monkeypatch.setattr(te, '_AGENTS_LIVE', [fake])
    was = signal.signal(signal.SIGTERM, signal.SIG_DFL)
    try:
        with pytest.raises(SystemExit) as e:
            with te._sigterm_gasit_agenta():
                os.kill(os.getpid(), signal.SIGTERM)
        assert e.value.code == 143 and stopped == [fake]
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL            # прежний обработчик на месте
        mine = lambda s, f: None                                             # noqa: E731  — занятый (как у agent-fon): не перехватываем
        signal.signal(signal.SIGTERM, mine)
        with te._sigterm_gasit_agenta():
            assert signal.getsignal(signal.SIGTERM) is mine
    finally:
        signal.signal(signal.SIGTERM, was)


def test_agent_step_writes_runner_pid_and_unregisters(tmp_path, monkeypatch):
    import try_effort
    ctx = _ctx(tmp_path)
    monkeypatch.setattr(try_effort, 'resolve', lambda c: {'effort': 'high', 'kachestvo': 'x', 'istochnik': 'pravilo'})
    monkeypatch.setattr(te, 'gemini_dlya_opus', lambda c: None)
    monkeypatch.setattr(te, 'flag_ocr_zaranee', lambda c: None)
    monkeypatch.setattr(te, 'wait_agent', lambda *a, **k: 0)
    monkeypatch.setattr(te, '_AGENTS_LIVE', [])

    class FakePopen:
        pid = 424242

        def __init__(self, *a, **k):
            pass
    monkeypatch.setattr(te.subprocess, 'Popen', FakePopen)
    assert te.agent_step(ctx) == 0
    rec = json.loads((ctx.root / te.RUNNER_PID).read_text(encoding='utf-8'))
    assert rec['pid'] == 424242 and rec['run'] == str(ctx.run)
    assert te._AGENTS_LIVE == []
