"""Правка по приёмке 65 к `tools/ops/logs_archive.py`: УДАЛЕНИЕ с HDD держат (как перенос) процесс с cwd внутри папки, открытый в ней файл, cwd через ссылку с основного диска,
а также юнит systemd пользователя и crontab, называющие папку (сбой чтения — держим всё; файлы env и секреты не читаем). Процессы настоящие (`sh` с нужным cwd/файлом, живут до конца теста).
Запуск: `python -m pytest tools/ops/tests/test_logs_archive_priemka65.py -q`."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import logs_archive as la  # noqa: E402
from test_logs_archive_priemka62 import NOW, put_on_hdd, plain, world  # noqa: E402,F401

LATER = NOW + 15 * 86400


@pytest.fixture(autouse=True)
def no_real_services(monkeypatch, request):
    """Юниты и crontab настоящей машины в тестах не читаем (тесты служб подают свои)."""
    if request.node.name.startswith('test_service_refs'):
        return
    monkeypatch.setattr(la, 'service_refs', lambda names, *a, **k: set(), raising=False)


def hdd_list(world):
    src, dst, repo, r = world
    todo, skipped = la.hdd_candidates(r, str(repo), now=LATER, live=lambda: {})
    return [c['name'] for c in todo], dict(skipped)


def prune(world, name, **kw):
    src, dst, repo, r = world
    return la.prune_one({'name': name, 'path': str(dst / name), 'total': 1}, r, now=LATER, live=lambda: {}, **kw)


class Holder:
    """Настоящий процесс с заданным cwd / открытым файлом; живёт, пока тест не вызвал done() (закрывает его вход — процесс кончается сам, без kill).
    Раньше был `sleep 6`: на занятой машине (полный прогон prepush, нагрузка 100+) проверка не успевала за 6 с, процесс кончался раньше —
    «держатель не виден», папку удаляли (Z76, 23.12: 3 теста красные только под нагрузкой). Теперь время от нагрузки не зависит."""
    def __init__(self, cwd=None, stdin_file=None):
        env = dict(os.environ, HOLDER_FILE=str(stdin_file)) if stdin_file else None      # путь — через env, не в командной строке: проверяется именно «открыт файл»
        self.p = subprocess.Popen(['sh', '-c', 'exec 3<"$HOLDER_FILE"; read x' if stdin_file else 'read x'], cwd=cwd, stdin=subprocess.PIPE, env=env)

    def done(self):
        self.p.stdin.close()
        self.p.wait()


def test_control_free_folder_is_listed_and_deleted(world):
    src, dst, repo, r = world
    p = put_on_hdd(src, dst, 'free-1', plain)
    todo, skipped = hdd_list(world)
    assert 'free-1' in todo, skipped
    ok, line = prune(world, 'free-1')
    assert ok and not p.exists(), line


def test_cwd_inside_holds_listing_and_prune(world):
    src, dst, repo, r = world
    p = put_on_hdd(src, dst, 'busy-cwd', plain)
    put_on_hdd(src, dst, 'idle-1', plain)
    h = Holder(cwd=p)
    try:
        todo, skipped = hdd_list(world)
        assert 'busy-cwd' not in todo and 'занята' in skipped['busy-cwd'] and 'cwd' in skipped['busy-cwd'], skipped
        assert 'idle-1' in todo
        ok, line = prune(world, 'busy-cwd')
        assert not ok and p.exists() and 'занята' in line, line
    finally:
        h.done()


def test_open_file_inside_holds(world):
    src, dst, repo, r = world
    p = put_on_hdd(src, dst, 'busy-fd', plain)
    h = Holder(stdin_file=p / 'a.bin')
    try:
        todo, skipped = hdd_list(world)
        assert 'busy-fd' not in todo and 'открыт файл' in skipped['busy-fd'], skipped
        ok, line = prune(world, 'busy-fd')
        assert not ok and p.exists(), line
    finally:
        h.done()


def test_cwd_through_symlink_from_main_disk_holds(world):
    src, dst, repo, r = world
    p = put_on_hdd(src, dst, 'busy-link', plain)                  # на основном диске src/busy-link — ссылка на HDD
    assert (src / 'busy-link').is_symlink()
    h = Holder(cwd=src / 'busy-link')                              # процесс стоит в папке по пути с основного диска; ядро показывает настоящий путь на HDD
    try:
        todo, skipped = hdd_list(world)
        assert 'busy-link' not in todo and 'занята' in skipped['busy-link'], skipped
        ok, line = prune(world, 'busy-link')
        assert not ok and p.exists(), line
    finally:
        h.done()


def test_prune_checks_busy_right_before_rmtree(world):
    src, dst, repo, r = world
    p = put_on_hdd(src, dst, 'late-1', plain)
    seen = []
    ok, line = prune(world, 'late-1', busy=lambda q: seen.append(q) or 'pid 1: cwd внутри')
    assert seen == [str(p)] and not ok and p.exists(), line


# ───────────── службы вне git ─────────────
def units(tmp_path, files: dict) -> str:
    d = tmp_path / 'units'
    for rel, text in files.items():
        f = d / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    d.mkdir(exist_ok=True)
    return str(d)


def test_service_refs_unit_and_crontab(tmp_path):
    d = units(tmp_path, {'a.service': 'ExecStart=/usr/bin/python /home/u/remlab-logs/keep-unit/run.py\n', 'b.timer': 'OnCalendar=daily\n'})
    assert la.service_refs(['keep-unit', 'other'], d, crontab=lambda: '') == {'keep-unit'}
    assert la.service_refs(['keep-cron', 'other'], d, crontab=lambda: '0 3 * * * /bin/sh /home/u/remlab-logs/keep-cron/go.sh\n') == {'keep-cron'}
    assert la.service_refs(['other'], d, crontab=lambda: '') == set()                      # контроль: не названа — не держится


def test_service_refs_drop_in_conf(tmp_path):
    d = units(tmp_path, {'a.service.d/override.conf': 'WorkingDirectory=/home/u/remlab-logs/keep-dropin\n'})
    assert la.service_refs(['keep-dropin'], d, crontab=lambda: '') == {'keep-dropin'}


def test_service_refs_unreadable_holds_everything(tmp_path):
    d = units(tmp_path, {'a.service': 'ExecStart=/bin/true\n'})
    f = Path(d) / 'a.service'
    f.chmod(0)
    try:
        if os.access(f, os.R_OK):
            pytest.skip('читается даже с правами 000 (root) — проверка неприменима')
        before = list(la.REF_WARNS)
        assert la.service_refs(['x', 'y'], d, crontab=lambda: '') == {'x', 'y'}
        assert len(la.REF_WARNS) > len(before)
    finally:
        f.chmod(0o644)


def test_service_refs_crontab_failure_holds_everything(tmp_path):
    d = units(tmp_path, {})

    def boom():
        raise OSError('crontab: нет доступа')
    assert la.service_refs(['x'], d, crontab=boom) == {'x'}


def test_service_refs_unit_with_token_key_env_in_name_still_holds(tmp_path):
    """Приёмка 66 P2: юнит/drop-in с «token/key/env» в ИМЕНИ — живая служба; называет папку — держит (раньше пропускался молча)."""
    for name in ('x-token.service', 'github-token-remind.service', 'tokeny-vygruzka-a.service', 'my-env.service', 'key-v2.service', 'a.service.d/internal-token.conf', 'a.service.d/key-v2.conf'):
        d = units(tmp_path / name.replace('/', '_'), {name: 'ExecStart=/bin/sh /home/u/remlab-logs/keep-me/run.sh\n'})
        assert la.service_refs(['keep-me', 'other'], d, crontab=lambda: '') == {'keep-me'}, name
    d = units(tmp_path / 'ctl', {'x-token.service': 'ExecStart=/bin/true\n'})
    assert la.service_refs(['keep-me'], d, crontab=lambda: '') == set()                  # контроль: юнит с token в имени, папку не называет — не держит


def test_service_refs_real_env_file_is_not_opened(tmp_path):
    d = units(tmp_path, {'svc.env': 'LOGS=/home/u/remlab-logs/keep-env\n', 'ok.service': 'ExecStart=/bin/true\n'})
    f = Path(d) / 'svc.env'
    f.chmod(0)                                            # откроем — упадёт (кроме root): не падает, значит не открывали
    try:
        before = list(la.REF_WARNS)
        assert la.service_refs(['keep-env'], d, crontab=lambda: '') == set()
        assert list(la.REF_WARNS) == before
    finally:
        f.chmod(0o644)


def test_service_refs_skipped_unit_holds_everything(tmp_path):
    """Пропущенный юнит (в каталоге секретов или цель EnvironmentFile=) = «не смогли проверить» = держим все имена; текст юнита в WARN не попадает."""
    d = units(tmp_path / 's', {'_secrets/a.service': 'ExecStart=/x/SECRET-BODY-123\n', 'ok.service': 'ExecStart=/bin/true\n'})
    before = len(la.REF_WARNS)
    assert la.service_refs(['keep-1', 'keep-2'], d, crontab=lambda: '') == {'keep-1', 'keep-2'}
    assert len(la.REF_WARNS) > before and not any('SECRET-BODY-123' in w for w in la.REF_WARNS)
    d2 = units(tmp_path / 'e', {'a.service': f'EnvironmentFile={tmp_path}/e/b.conf\n', 'b.conf': 'LOGS=/home/u/remlab-logs/keep-3\n'})
    assert la.service_refs(['keep-3'], d2, crontab=lambda: '') == {'keep-3'}            # цель EnvironmentFile= не открыта → держим все



def test_hdd_candidates_and_prune_hold_service_named_folder(world, tmp_path):
    src, dst, repo, r = world
    p = put_on_hdd(src, dst, 'unit-1', plain)
    put_on_hdd(src, dst, 'free-2', plain)
    svc = lambda names: {n for n in names if n == 'unit-1'}
    todo, skipped = la.hdd_candidates(r, str(repo), now=LATER, live=lambda: {}, services=svc)
    names, skipped = [c['name'] for c in todo], dict(skipped)
    assert 'unit-1' not in names and 'службой' in skipped['unit-1'] and 'free-2' in names, (names, skipped)
    ok, line = la.prune_one({'name': 'unit-1', 'path': str(p), 'total': 1}, r, now=LATER, live=lambda: {}, services=svc)
    assert not ok and p.exists() and 'службой' in line, line
