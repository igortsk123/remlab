"""Правки по приёмке 62 (советник, 11.12) к ночному архиву логов `tools/ops/logs_archive.py`: удаление с HDD не трогает несохранённую работу в git и недоперенесённые папки,
тревога без Telegram видна в сводке, сбой makedirs/symlink не роняет проход, папку держит путь `remlab-logs/<имя>`, а не голый номер задачи.
Только временные папки; у каждого правила — контроль «чисто → удаляется». Запуск: `python -m pytest tools/ops/tests/test_logs_archive_priemka62.py -q`."""
from __future__ import annotations

import json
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


def _g(repo, *a):
    # maintenance.auto=false: иначе commit оставляет отцеплённый `git maintenance`, он после age() трогает .git/objects —
    # папка «менялась» и держится не по той причине (красный CI 855c8b9df, 13.12)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=a@b', '-c', 'user.name=t',
                    '-c', 'maintenance.auto=false', '-c', 'gc.auto=0', *a], check=True, capture_output=True)


def age(path: Path, days: float) -> None:
    """Всё внутри (и .git тоже) — старше `days`: иначе папка «менялась» и держится не по той причине, которую проверяем."""
    t = NOW - days * DAY
    for dp, dn, fn in os.walk(path):
        for x in dn + fn:
            os.utime(os.path.join(dp, x), (t, t), follow_symlinks=False)
        os.utime(dp, (t, t))


def mk_repo(path: Path, dirty: str = '') -> Path:
    """Рабочая копия git с одним коммитом; dirty: '' чисто, 'untracked' — новый файл, 'modified' — правка отслеживаемого."""
    path.mkdir(parents=True)
    _g(path, 'init', '-q')
    (path / 'a.py').write_text('x = 1\n')
    _g(path, 'add', '.')
    _g(path, 'commit', '-qm', 'c')
    if dirty == 'untracked':
        (path / 'sides_eval.py').write_text('def f_tone_group(): ...\n')
    elif dirty == 'modified':
        (path / 'a.py').write_text('x = 2\n')
    age(path, 30)
    return path


def put_on_hdd(src: Path, dst: Path, name: str, builder, days: float = 20) -> Path:
    """Папка уже лежит на HDD (старая), на основном диске — старая ссылка, как после настоящего переноса."""
    p = builder(dst / name)
    os.symlink(p, src / name)
    t = NOW - days * DAY
    os.utime(src / name, (t, t), follow_symlinks=False)
    return p


@pytest.fixture
def world(tmp_path):
    src, dst, repo = tmp_path / 'logs', tmp_path / 'hdd', tmp_path / 'repo'
    for d in (src, dst, repo):
        d.mkdir()
    _g(repo, 'init', '-q')
    (repo / 'plan.md').write_text('ничего\n')
    _g(repo, 'add', '.')
    _g(repo, 'commit', '-qm', 'x')
    r = {'src': str(src), 'dst': str(dst), 'days': 5, 'min_hdd_free_gb': 0, 'never': [], 'hdd_prune': {'days': 14}}
    return src, dst, repo, r


def lists(world, now=NOW):
    src, dst, repo, r = world
    todo, skipped = la.hdd_candidates(r, str(repo), now=now, live=lambda: {})
    return [c['name'] for c in todo], dict(skipped)


def plain(path: Path) -> Path:
    path.mkdir(parents=True)
    (path / 'a.bin').write_bytes(b'x' * 100)
    age(path, 30)
    return path


# ───────────── P1: рабочая копия git с несохранённой работой ─────────────
@pytest.mark.parametrize('dirty', ['untracked', 'modified'])
def test_dirty_git_copy_is_kept_in_list_and_in_prune_one_clean_control_is_removed(world, dirty):
    src, dst, repo, r = world
    put_on_hdd(src, dst, 'wt-dirty', lambda p: mk_repo(p, dirty))
    put_on_hdd(src, dst, 'wt-clean', lambda p: mk_repo(p))                       # контроль: чистая копия, всё в коммитах — удаляется
    put_on_hdd(src, dst, 'plain', plain)
    todo, sk = lists(world)
    assert 'wt-dirty' not in todo and 'несохранённых' in sk['wt-dirty'] and 'в корне' in sk['wt-dirty']
    assert todo == ['plain', 'wt-clean']
    ok, line = la.prune_one({'name': 'wt-dirty', 'path': str(dst / 'wt-dirty'), 'total': 1}, r, now=NOW, live=lambda: {})        # даже поданная напрямую
    assert not ok and '❗' in line and 'несохранённых' in line and (dst / 'wt-dirty' / '.git').is_dir() and (dst / 'wt-dirty' / 'sides_eval.py' if dirty == 'untracked' else dst / 'wt-dirty' / 'a.py').is_file()
    ok, line = la.prune_one({'name': 'wt-clean', 'path': str(dst / 'wt-clean'), 'total': 1}, r, now=NOW, live=lambda: {})
    assert ok and not (dst / 'wt-clean').exists()


def test_nested_git_copy_deeper_in_folder_holds_whole_folder(world):
    src, dst, repo, r = world

    def pack(p: Path) -> Path:
        plain(p / 'out')
        mk_repo(p / 'wt' / 'deep' / 'copy', 'modified')
        age(p, 30)
        return p
    put_on_hdd(src, dst, 'pack-1', pack)
    todo, sk = lists(world)
    assert todo == [] and 'wt/deep/copy' in sk['pack-1']
    ok, line = la.prune_one({'name': 'pack-1', 'path': str(dst / 'pack-1'), 'total': 1}, r, now=NOW, live=lambda: {})
    assert not ok and (dst / 'pack-1' / 'out' / 'a.bin').is_file()


def test_git_status_failure_or_silence_keeps_folder(world, monkeypatch):
    src, dst, repo, r = world

    def broken(p: Path) -> Path:                                                 # .git есть, а репозитория за ним нет
        p.mkdir(parents=True)
        (p / '.git').write_text('gitdir: /nonexistent/place\n')
        (p / 'a.bin').write_bytes(b'x')
        age(p, 30)
        return p
    put_on_hdd(src, dst, 'wt-broken', broken)
    put_on_hdd(src, dst, 'wt-slow', lambda p: mk_repo(p))
    todo, sk = lists(world)
    assert 'wt-broken' not in todo and 'упал' in sk['wt-broken'] and 'wt-slow' in todo
    real = subprocess.run

    def slow(cmd, *a, **k):
        if cmd[:2] == ['git', '--no-optional-locks']:
            raise subprocess.TimeoutExpired(cmd, 300)
        return real(cmd, *a, **k)
    monkeypatch.setattr(la.subprocess, 'run', slow)
    todo, sk = lists(world)
    assert 'wt-slow' not in todo and 'не ответил' in sk['wt-slow']
    ok, line = la.prune_one({'name': 'wt-slow', 'path': str(dst / 'wt-slow'), 'total': 1}, r, now=NOW, live=lambda: {})
    assert not ok and 'не ответил' in line and (dst / 'wt-slow').is_dir()


def test_git_check_does_not_touch_the_folder(world):
    """`git status` без блокировок: .git/index не переписывается — иначе сухой список «освежал» бы папку и откладывал удаление ещё на 14 суток."""
    src, dst, repo, r = world
    p = mk_repo(dst / 'wt-clean')
    before = {x: os.lstat(os.path.join(dp, x)).st_mtime_ns for dp, dn, fn in os.walk(p) for x in dn + fn}
    assert la.git_unsaved(str(p)) == ''
    after = {x: os.lstat(os.path.join(dp, x)).st_mtime_ns for dp, dn, fn in os.walk(p) for x in dn + fn}
    assert before == after


# ───────────── P2: недоперенесённая папка ─────────────
def test_real_folder_on_main_disk_under_same_name_keeps_hdd_copy(world):
    src, dst, repo, r = world
    plain(dst / 'half-1')
    (src / 'half-1').mkdir()                                                      # rsync оборвался: на основном диске осталась настоящая папка
    (src / 'half-1' / 'only-here.bin').write_bytes(b'y')
    put_on_hdd(src, dst, 'moved-1', plain)                                        # контроль: нормальная ссылка
    todo, sk = lists(world, now=NOW + 15 * DAY)                                   # ctime только что созданных папок без ссылки — «сегодня»
    assert 'half-1' not in todo and 'перенос не завершён' in sk['half-1'] and todo == ['moved-1']
    ok, line = la.prune_one({'name': 'half-1', 'path': str(dst / 'half-1'), 'total': 1}, r, now=NOW, live=lambda: {})
    assert not ok and 'перенос не завершён' in line and (dst / 'half-1' / 'a.bin').is_file() and (src / 'half-1' / 'only-here.bin').is_file()


# ───────────── P2: тревога не ушла — строка DIGEST:! ─────────────
def _env(monkeypatch, world, tmp_path):
    src, dst, repo, r = world
    rules = tmp_path / 'rules.json'
    rules.write_text(json.dumps({'archive': r}))
    monkeypatch.setenv('LOGS_ARCHIVE_RULES', str(rules))
    monkeypatch.setenv('LOGS_ARCHIVE_REPO', str(repo))
    monkeypatch.setenv('LOGS_ARCHIVE_LOCK', str(tmp_path / 'lock'))
    monkeypatch.setenv('HEAVY_SLOT_DIR', str(tmp_path / 'noheavy'))
    monkeypatch.setattr(la, 'busy_by', lambda p, proc_root='/proc': '')
    monkeypatch.setattr(la, 'live_refs', lambda src, proc_root='/proc', heavy_dir=None: {})
    monkeypatch.setattr(la, 'free_gb', lambda p: 100.0)


def _ro(path: Path) -> Path:
    plain(path / 'rep' / 'x')
    (path / 'rep' / 'k').mkdir()
    (path / 'rep' / 'k' / 'f').write_text('1')
    os.chmod(path / 'rep' / 'k' / 'f', 0o400)
    os.chmod(path / 'rep' / 'k', 0o500)
    age(path, 30)
    return path


@pytest.fixture
def unlock(world):
    yield
    for base in world[:2]:
        for dp, _dn, _fn in os.walk(base):
            os.chmod(dp, 0o700)


@pytest.mark.parametrize('delivered', [False, True])
def test_prune_apply_prints_digest_bang_only_when_alert_not_delivered(world, monkeypatch, tmp_path, capsys, unlock, delivered):
    src, dst, repo, r = world
    _env(monkeypatch, world, tmp_path)
    put_on_hdd(src, dst, 'old-ro', _ro)                                           # удаление не начнётся (каталог 500) → ❗
    sent = []
    monkeypatch.setattr(la, 'alert', lambda text, tg=True: sent.append(text) or delivered)
    assert la.main(['--prune-hdd', '--apply', '--digest']) == 0                   # код 0 при сбое одной папки — как было
    out = capsys.readouterr().out
    assert len(sent) == 1 and 'old-ro' in sent[0]
    assert ('DIGEST:!' in out) is (not delivered)
    if not delivered:
        assert 'old-ro' in out.split('DIGEST:!')[1] and 'НЕ ушла в Telegram' in out


@pytest.mark.parametrize('delivered', [False, True])
def test_move_apply_prints_digest_bang_only_when_alert_not_delivered(world, monkeypatch, tmp_path, capsys, unlock, delivered):
    src, dst, repo, r = world
    _env(monkeypatch, world, tmp_path)
    _ro(src / 'zq-ro')
    sent = []
    monkeypatch.setattr(la, 'alert', lambda text, tg=True: sent.append(text) or delivered)
    assert la.main(['--apply', '--digest']) == 0
    out = capsys.readouterr().out
    assert len(sent) == 1 and ('DIGEST:!' in out) is (not delivered)


def test_alert_returns_delivery_status(monkeypatch):
    sys.path.insert(0, la.HERE)
    import disk_guard as DG
    monkeypatch.setattr(DG, '_journal', lambda text: None)
    monkeypatch.setattr(DG, '_send_tg', lambda text: False)
    assert la.alert('x') is False                                                 # канал не ответил
    assert la.alert('x', tg=False) is True                                        # Telegram не требовался (часовой запуск)
    monkeypatch.setattr(DG, '_send_tg', lambda text: True)
    assert la.alert('x') is True

    def boom(text):
        raise RuntimeError('нет сети')
    monkeypatch.setattr(DG, '_send_tg', boom)
    assert la.alert('x') is False


def test_fail_alert_hourly_run_never_asks_telegram_so_no_bang(monkeypatch):
    monkeypatch.setattr(la, 'alert', lambda text, tg=True: not tg or False)       # часовой запуск: tg=False → «доставлено»
    assert la.fail_alert('перенос', ['❗ a: плохо'], ['--apply', '--if-low']) == ''
    assert la.fail_alert('перенос', ['❗ a: плохо'], ['--apply']).startswith('DIGEST:!')
    assert la.fail_alert('перенос', [], ['--apply']) == ''


# ───────────── P3: makedirs и symlink в move_one ─────────────
def test_move_one_makedirs_error_is_a_failure_line_not_a_crash(world, monkeypatch):
    src, dst, repo, r = world
    plain(src / 'zq-1')
    todo, _ = la.candidates(r, str(repo), now=NOW + 10 * DAY, busy=lambda p: '')
    real = os.makedirs

    def boom(p, *a, **k):
        raise PermissionError(13, 'нет прав')
    monkeypatch.setattr(la.os, 'makedirs', boom)
    ok, line = la.move_one(todo[0], r, now=NOW + 10 * DAY, busy=lambda p: '', live=lambda: {})
    monkeypatch.setattr(la.os, 'makedirs', real)
    assert not ok and '❗' in line and 'PermissionError' in line and (src / 'zq-1' / 'a.bin').is_file() and not (src / 'zq-1').is_symlink()


def test_move_one_symlink_error_is_a_failure_line_with_data_location(world, monkeypatch):
    src, dst, repo, r = world
    plain(src / 'zq-1')
    todo, _ = la.candidates(r, str(repo), now=NOW + 10 * DAY, busy=lambda p: '')
    real = os.symlink

    def boom(a, b, *x, **k):
        raise OSError(30, 'файловая система только для чтения')
    monkeypatch.setattr(la.os, 'symlink', boom)
    ok, line = la.move_one(todo[0], r, now=NOW + 10 * DAY, busy=lambda p: '', live=lambda: {})
    monkeypatch.setattr(la.os, 'symlink', real)
    assert not ok and '❗' in line and str(dst / 'zq-1') in line and 'ссылку' in line and (dst / 'zq-1' / 'a.bin').is_file()


# ───────────── repo_refs: держит путь, а не номер задачи ─────────────
def test_bare_task_number_does_not_hold_folder_but_path_does(world):
    src, dst, repo, r = world
    (repo / 'tools').mkdir()
    (repo / 'tools' / 'a.py').write_text('# T-20261211-arhiv: см. ниже\nIN = "~/remlab-logs/pathref-1/in.json"\nA = "/mnt/hdd/remlab-logs-arhiv/arhref-2"\n')
    _g(repo, 'add', '.')
    _g(repo, 'commit', '-qm', 'y')
    for n in ('T-20261211-arhiv', 'pathref-1', 'arhref-2'):
        plain(src / n)
        age(src / n, 9)
    todo, skipped = la.candidates(r, str(repo), now=NOW, busy=lambda p: '', live=lambda: {})
    assert [c['name'] for c in todo] == ['T-20261211-arhiv'] and 'ссылка в репозитории' in dict(skipped)['pathref-1'] and 'arhref-2' in dict(skipped)
