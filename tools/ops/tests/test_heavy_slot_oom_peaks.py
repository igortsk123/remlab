"""heavy_slot: фоновые расчёты снимает сторож памяти раньше воркера /try; оборванные прогоны не задают порог «по замеру» (урок 1367 п.7).

Только временные папки: настоящая очередь и peaks.tsv не трогаются. Запуск: `python -m pytest tools/ops/tests/test_heavy_slot_oom_peaks.py -q`."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
OPS = HERE.parents[1]
ROOT = HERE.parents[3]
sys.path.insert(0, str(OPS))
import heavy_slot as H  # noqa: E402

ROW = '2026-12-11 17:00:00\tt10-v2-h\tt10-v2-h\t{peak}\t{peak}\t120.0\t6\t6'


def _peaks_file(d: Path, *lines: str) -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / 'peaks.tsv').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def test_old_eight_column_rows_are_counted(tmp_path):
    _peaks_file(tmp_path, ROW.format(peak='4.500'))
    rows = H._peaks(str(tmp_path))
    assert [r['state'] for r in rows] == [''] and rows[0]['peak_gb'] == 4.5
    assert H.eff_threshold(str(tmp_path), 't10-v2-h', 20.0)[0] == 9.0


def test_interrupted_row_is_not_counted_and_does_not_lower_threshold(tmp_path):
    _peaks_file(tmp_path, ROW.format(peak='0.250') + '\t' + H.INTERRUPTED)
    rows = H._peaks(str(tmp_path))
    assert len(rows) == 1 and rows[0]['state'] == H.INTERRUPTED
    assert H._counted(rows, 't10-v2-h') == []
    assert H.eff_threshold(str(tmp_path), 't10-v2-h', 6.0) == (6.0, '')


def test_full_run_after_interrupted_one_sets_threshold_by_the_full_one(tmp_path):
    _peaks_file(tmp_path, ROW.format(peak='0.250') + '\t' + H.INTERRUPTED, ROW.format(peak='4.500'))
    c = H._counted(H._peaks(str(tmp_path)), 't10-v2-h')
    assert [r['peak_gb'] for r in c] == [4.5]
    eff, _ = H.eff_threshold(str(tmp_path), 't10-v2-h', 20.0)
    assert eff == 9.0


def test_record_marks_interrupted_only_when_asked(tmp_path):
    H._record(str(tmp_path), 'x', 'a', 1.0, 1.0, 100.0, 6.0, 6.0)
    H._record(str(tmp_path), 'x', 'b', 0.2, 0.2, 100.0, 6.0, 6.0, interrupted=True)
    rows = H._peaks(str(tmp_path))
    assert [r['state'] for r in rows] == ['', H.INTERRUPTED]


def test_oom_raise_lifts_child_but_never_lowers():
    p = subprocess.Popen(["sh", "-c", "read x"], stdin=subprocess.PIPE)   # держатель живёт до закрытия входа, не по таймеру (как e592b16ec)
    try:
        cur = int((Path(f'/proc/{p.pid}/oom_score_adj')).read_text())
        assert H.oom_raise(p.pid, cur + 100) is True
        assert int(Path(f'/proc/{p.pid}/oom_score_adj').read_text()) == cur + 100
        assert H.oom_raise(p.pid, cur + 50) is False          # ниже — не трогаем
        assert int(Path(f'/proc/{p.pid}/oom_score_adj').read_text()) == cur + 100
        assert H.oom_raise(p.pid, 0) is False                  # 0 — выключено
    finally:
        p.terminate()
        p.wait()
        p.stdin.close()
    assert H.oom_raise(p.pid, 900) is False                    # процесса нет — молча


def test_oom_raise_skips_trial_class_and_above():
    p = subprocess.Popen(["sh", "-c", "read x"], stdin=subprocess.PIPE)   # держатель живёт до закрытия входа, не по таймеру (как e592b16ec)
    try:
        cur = int(Path(f'/proc/{p.pid}/oom_score_adj').read_text())
        for prio in (H.PRIO_TRIAL, H.PRIO_TRIAL + 1, H.PRIO_MAX):
            assert H.oom_raise(p.pid, cur + 300, prio=prio) is False
            assert int(Path(f'/proc/{p.pid}/oom_score_adj').read_text()) == cur
        assert H.oom_raise(p.pid, cur + 300, prio=H.PRIO_TRIAL - 1) is True
        assert int(Path(f'/proc/{p.pid}/oom_score_adj').read_text()) == cur + 300
    finally:
        p.terminate()
        p.wait()
        p.stdin.close()


def test_trial_class_constant_matches_conveyor():
    src = (ROOT / 'tools' / 'floorplan' / 'conveyor.py').read_text(encoding='utf-8')
    assert int(re.search(r'^SLOT_PRIO_TRIAL = (\d+)', src, re.M).group(1)) == H.PRIO_TRIAL


def _run_wrapper(tmp_path, *cmd, extra_env=None, prio=None):
    e = dict(os.environ, HEAVY_SLOT_DIR=str(tmp_path / 'slots'), HOME=str(tmp_path), DISK_GUARD='0', HEAVY_SLOT_MEASURE_MIN_S='0')
    e.pop('HEAVY_SLOT_PRIO', None)
    e.update(extra_env or {})
    pr = [] if prio is None else ['--prio', str(prio)]
    return subprocess.run([sys.executable, str(OPS / 'heavy_slot.py'), 'oom-test', '--min-gb', '0.05', '--timeout', '30', '--short', *pr, '--', *cmd],
                          env=e, capture_output=True, text=True, timeout=90)


ADJ_PROBE = "import time;time.sleep(0.5);open({out!r},'w').write(open('/proc/self/oom_score_adj').read())"


def _base_and_target():
    # От своего oom_score_adj, не от 500: раннер GitHub Actions сам запускает шаги с 500 (CI 2c569465f: «500 < 500»).
    base = int(Path('/proc/self/oom_score_adj').read_text())
    return base, min(1000, max(base + 100, 500))


def test_wrapper_does_not_raise_trial_class_runs(tmp_path):
    base, target = _base_and_target()
    for name, kw in (('prio-flag', {'prio': H.PRIO_TRIAL}), ('prio-env', {'extra_env': {'HEAVY_SLOT_PRIO': str(H.PRIO_TRIAL)}})):
        out = tmp_path / (name + '.adj')
        (tmp_path / name).mkdir()
        kw = dict(kw)
        kw['extra_env'] = {**kw.get('extra_env', {}), 'HEAVY_SLOT_OOM_ADJ': str(target)}
        r = _run_wrapper(tmp_path / name, sys.executable, '-c', ADJ_PROBE.format(out=str(out)), **kw)
        assert r.returncode == 0, r.stderr
        assert int(out.read_text()) == base, name


def test_wrapper_gives_child_oom_adj_500(tmp_path):
    base, target = _base_and_target()
    out = tmp_path / 'adj'
    r = _run_wrapper(tmp_path, sys.executable, '-c', ADJ_PROBE.format(out=str(out)), extra_env={'HEAVY_SLOT_OOM_ADJ': str(target)})
    assert r.returncode == 0, r.stderr
    got = int(out.read_text())
    assert got == target and (base >= 1000 or got > base)


def test_wrapper_marks_killed_command_as_interrupted(tmp_path):
    r = _run_wrapper(tmp_path, sys.executable, '-c', 'import os,signal;os.kill(os.getpid(),signal.SIGKILL)')
    assert r.returncode != 0
    rows = H._peaks(str(tmp_path / 'slots'))
    assert [x['state'] for x in rows] == [H.INTERRUPTED]


def test_wrapper_normal_failure_is_still_counted(tmp_path):
    r = _run_wrapper(tmp_path, sys.executable, '-c', 'import sys;sys.exit(3)')
    assert r.returncode == 3
    rows = H._peaks(str(tmp_path / 'slots'))
    assert [x['state'] for x in rows] == ['']


def test_trial_worker_unit_is_less_killable_than_background_jobs():
    unit = (ROOT / 'tools' / 'floorplan' / 'systemd' / 'remlab-trial-worker.service').read_text(encoding='utf-8')
    worker = int(re.search(r'^OOMScoreAdjust=(\d+)$', unit, re.M).group(1))
    assert worker == 200 and worker < H.oom_adj_target() == 500
