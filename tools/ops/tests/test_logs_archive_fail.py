"""Сбой одной папки ночного переноса не роняет проход (T-20261211-krugovye, директор 11.12): код выхода 0, вторая папка уезжает, одна строка тревоги с причиной.

Причина реальных ночных падений rsync 23: каталог `_klyuch` с режимом 500 (файлы 400) — rsync скопировал, а убрать исходник не может.
Только временные папки. Запуск: `python -m pytest tools/ops/tests/test_logs_archive_fail.py -q`."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import logs_archive as la  # noqa: E402

DAY = 86400
NOW = time.time()
pytestmark = pytest.mark.skipif(shutil.which('rsync') is None or shutil.which('git') is None, reason='нужны rsync и git')


def mk(path: Path, files: dict, age_days: float) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    t = NOW - age_days * DAY
    for name, size in files.items():
        f = path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b'x' * size)
        os.utime(f, (t, t))
    for d in [path] + [p for p in path.rglob('*') if p.is_dir()]:
        os.utime(d, (t, t))
    return path


def lock_klyuch(path: Path) -> None:
    """Как у t171-rezerv74 / router-3: файл 400 в каталоге 500."""
    k = path / 'rep' / '_klyuch'
    mk(path, {'rep/_klyuch/kto.tsv': 10, 'rep/a.bin': 10}, 9)
    os.chmod(k / 'kto.tsv', 0o400)
    os.chmod(k, 0o500)


@pytest.fixture
def world(tmp_path):
    src, dst, repo = tmp_path / 'logs', tmp_path / 'hdd', tmp_path / 'repo'
    src.mkdir()
    repo.mkdir()
    subprocess.run(['git', '-C', str(repo), 'init', '-q'], check=True)
    (repo / 'plan.md').write_text('ничего\n')
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=a@b', '-c', 'user.name=t', 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=a@b', '-c', 'user.name=t', 'commit', '-qm', 'x'], check=True)
    r = {'src': str(src), 'dst': str(dst), 'days': 5, 'min_hdd_free_gb': 0, 'never': [], 'hdd_prune': {'days': 14}}
    yield src, dst, repo, r
    for base in (src, dst):                                           # вернуть права, чтобы tmp_path убрался
        for dp, _dn, _fn in os.walk(base):
            os.chmod(dp, 0o700)


def env(monkeypatch, world, tmp_path):
    src, dst, repo, r = world
    import json
    rules = tmp_path / 'rules.json'
    rules.write_text(json.dumps({'archive': r}))
    monkeypatch.setenv('LOGS_ARCHIVE_RULES', str(rules))
    monkeypatch.setenv('LOGS_ARCHIVE_REPO', str(repo))
    monkeypatch.setenv('LOGS_ARCHIVE_LOCK', str(tmp_path / 'lock'))
    monkeypatch.setenv('HEAVY_SLOT_DIR', str(tmp_path / 'noheavy'))
    monkeypatch.setattr(la, 'busy_by', lambda p, proc_root='/proc': '')
    monkeypatch.setattr(la, 'live_refs', lambda src, proc_root='/proc', heavy_dir=None: {})
    monkeypatch.setattr(la, 'free_gb', lambda p: 100.0)


def test_readonly_dirs_found_and_plain_tree_clean(world):
    src, dst, repo, r = world
    lock_klyuch(src / 'zq-ro')
    mk(src / 'plain', {'a': 1, 'b/c': 1}, 9)
    assert la.readonly_dirs(str(src / 'zq-ro')) == [os.path.join('rep', '_klyuch')]
    assert la.readonly_dirs(str(src / 'plain')) == []


def test_move_one_refuses_readonly_dir_before_copy(world):
    src, dst, repo, r = world
    lock_klyuch(src / 'zq-ro')
    todo, _ = la.candidates(r, str(repo), now=NOW, busy=lambda p: '')
    ok, line = la.move_one(todo[0], r, now=NOW, busy=lambda p: '')
    assert not ok and '❗' in line and '_klyuch' in line and 'chmod' in line
    assert not (dst / 'zq-ro').exists()                               # на HDD ничего не оставлено (раньше — недокопия каждую ночь)
    assert (src / 'zq-ro' / 'rep' / '_klyuch' / 'kto.tsv').exists() and not (src / 'zq-ro').is_symlink()


def test_rsync_cause_names_permission_denied():
    err = 'rsync: [sender] sender failed to remove rep/kto.tsv: Permission denied (13)\nrsync error: some files/attrs were not transferred (code 23)\n'
    assert 'нет прав' in la.rsync_cause(err) and 'kto.tsv' in la.rsync_cause(err)
    assert la.rsync_cause('') == ''


def test_move_one_reports_rsync_stderr_cause(world):
    src, dst, repo, r = world
    mk(src / 'zq-1', {'a.bin': 100}, 9)
    todo, _ = la.candidates(r, str(repo), now=NOW, busy=lambda p: '')
    ok, line = la.move_one(todo[0], r, now=NOW, busy=lambda p: '', rsync=lambda cmd: (23, 'rsync: [receiver] write failed: No space left on device (28)\n'))
    assert not ok and 'вернул 23' in line and 'No space left' in line and (src / 'zq-1' / 'a.bin').exists()


def test_main_apply_one_folder_fails_exit_zero_second_moves_one_alert(world, monkeypatch, tmp_path):
    src, dst, repo, r = world
    env(monkeypatch, world, tmp_path)
    lock_klyuch(src / 'zq-ro')
    mk(src / 'good-1', {'a': 100}, 9)
    alerts = []
    monkeypatch.setattr(la, 'alert', lambda text, tg=True: alerts.append((text, tg)))
    assert la.main(['--apply']) == 0                                  # служба не падает → второй шаг (чистка второго диска) запускается
    assert (src / 'good-1').is_symlink() and (dst / 'good-1' / 'a').exists()     # исправная папка уехала несмотря на сбой соседней
    assert not (src / 'zq-ro').is_symlink()
    assert len(alerts) == 1 and 'zq-ro' in alerts[0][0] and 'не обработано 1' in alerts[0][0] and alerts[0][1] is True


def test_main_apply_repeats_alert_every_night_until_fixed(world, monkeypatch, tmp_path):
    src, dst, repo, r = world
    env(monkeypatch, world, tmp_path)
    lock_klyuch(src / 'zq-ro')
    alerts = []
    monkeypatch.setattr(la, 'alert', lambda text, tg=True: alerts.append(text))
    assert la.main(['--apply']) == 0
    assert la.main(['--apply']) == 0                                  # «ночь 2»: причина не снята → та же строка снова
    assert len(alerts) == 2 and alerts[0] == alerts[1]
    os.chmod(src / 'zq-ro' / 'rep' / '_klyuch', 0o700)               # владелец снял запрет
    assert la.main(['--apply']) == 0
    assert len(alerts) == 2 and (src / 'zq-ro').is_symlink()


def test_main_hourly_alert_goes_to_journal_only(world, monkeypatch, tmp_path):
    src, dst, repo, r = world
    env(monkeypatch, world, tmp_path)
    lock_klyuch(src / 'zq-ro')
    alerts = []
    monkeypatch.setattr(la, 'alert', lambda text, tg=True: alerts.append(tg))
    assert la.main(['--apply', '--if-low']) == 0
    assert alerts in ([], [False])                                    # почасовой запуск в Telegram не пишет (ночной — пишет)


def test_prune_one_readonly_dir_is_refused_without_raising(world):
    src, dst, repo, r = world
    lock_klyuch(dst / 'old-ro')
    ok, line = la.prune_one({'name': 'old-ro', 'path': str(dst / 'old-ro'), 'total': 20}, r, now=NOW + 20 * DAY, live=lambda: {})
    assert not ok and '❗' in line and 'chmod' in line and (dst / 'old-ro' / 'rep' / 'a.bin').exists()


def test_prune_one_rmtree_error_becomes_failure_line(world, monkeypatch):
    src, dst, repo, r = world
    mk(dst / 'old-2', {'a': 1}, 30)

    def boom(p):
        raise PermissionError(13, 'нет прав')
    monkeypatch.setattr(la.shutil, 'rmtree', boom)
    ok, line = la.prune_one({'name': 'old-2', 'path': str(dst / 'old-2'), 'total': 1}, r, now=NOW, live=lambda: {})
    assert not ok and 'удаление прервалось' in line and 'PermissionError' in line
