"""Тесты сторожа места `tools/ops/disk-keeper.py`: не удалять папку, на которую указывает живая ссылка (T-20261206-26).

06.12 21:46 сторож удалил ~/remlab-scratch/t95 с Python 3.12 внутри — на него вели symlink и 7 окружений, все сломались.
Только временная «домашняя» папка (DISK_KEEPER_HOME) и подставные правила; настоящие данные не трогаются.
Запуск: `python -m pytest tools/ops/tests/test_disk_keeper_links.py -q`.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
OLD = time.time() - 30 * 86400
RULES = {
    'dir_days': 7, 'log_days': 14,
    'roots': [{'path': '~/remlab-scratch', 'containers': ['tmp'], 'keep': [], 'logs': True}],
    'link_roots': {'symlinks': ['~/.local/bin/*', '~/bin/*', '~/venvs/*/bin/*'], 'pyvenv': ['~/venvs/*/pyvenv.cfg'],
                   'units': ['~/.config/systemd/user/*.service']},
}


@pytest.fixture()
def dk(tmp_path, monkeypatch):
    for k in [k for k in os.environ if k.startswith('GIT_')]:
        monkeypatch.delenv(k)
    monkeypatch.setenv('DISK_KEEPER_HOME', str(tmp_path))
    spec = importlib.util.spec_from_file_location('disk_keeper_t', OPS / 'disk-keeper.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def old_dir(home: Path, name: str) -> Path:
    d = home / 'remlab-scratch' / name
    (d / 'py' / 'bin').mkdir(parents=True)
    f = d / 'py' / 'bin' / 'python3.12'
    f.write_text('x' * 5000)
    for p in (f, f.parent, d / 'py', d):
        os.utime(p, (OLD, OLD))
    os.utime(d.parent, (OLD, OLD))
    return d


def run(dk, rules=RULES, apply=False):
    items, kept = dk.plan(rules, {'remlab-scratch': set()})
    got = {os.path.basename(p) for p, _, _, _ in items}
    fails = dk.remove(items, rules)[1] if apply else []
    return got, dict((os.path.basename(p), w) for p, w in kept), fails


def test_bez_ssylki_udalyaetsya(tmp_path, dk):
    old_dir(tmp_path, 't95')
    got, kept, _ = run(dk)
    assert got == {'t95'} and not kept


def test_symlink_v_local_bin_derzhit_papku(tmp_path, dk):
    d = old_dir(tmp_path, 't95')
    (tmp_path / '.local' / 'bin').mkdir(parents=True)
    ln = tmp_path / '.local' / 'bin' / 'python3.12'
    ln.symlink_to(d / 'py' / 'bin' / 'python3.12')
    got, kept, _ = run(dk)
    assert got == set() and str(ln) in kept['t95'] and 'на неё ссылается' in kept['t95']


def test_otnositelnyj_symlink(tmp_path, dk):
    d = old_dir(tmp_path, 't95')
    (tmp_path / 'bin').mkdir()
    (tmp_path / 'bin' / 'py').symlink_to(os.path.relpath(d / 'py' / 'bin' / 'python3.12', tmp_path / 'bin'))
    assert run(dk)[0] == set()


def test_tsepochka_ssylok_cherez_vtoruyu(tmp_path, dk):
    """venv/bin/python → ~/.local/bin/python3.12 → t95/…: ссылка venv ведёт в t95 через промежуточную."""
    d = old_dir(tmp_path, 't95')
    (tmp_path / '.local' / 'bin').mkdir(parents=True)
    mid = tmp_path / '.local' / 'bin' / 'python3.12'
    mid.symlink_to(d / 'py' / 'bin' / 'python3.12')
    (tmp_path / 'venvs' / 'v1' / 'bin').mkdir(parents=True)
    (tmp_path / 'venvs' / 'v1' / 'bin' / 'python').symlink_to(mid)
    refs = dk.live_refs(RULES)
    assert {os.path.basename(s) for s, _ in refs} == {'python3.12', 'python'}
    assert run(dk)[0] == set()


def test_pyvenv_cfg_derzhit_papku(tmp_path, dk):
    d = old_dir(tmp_path, 't95')
    (tmp_path / 'venvs' / 'ci-ops').mkdir(parents=True)
    cfg = tmp_path / 'venvs' / 'ci-ops' / 'pyvenv.cfg'
    cfg.write_text(f'home = {d}/py/bin\ninclude-system-site-packages = false\nversion = 3.12.1\n')
    got, kept, _ = run(dk)
    assert got == set() and str(cfg) in kept['t95']
    cfg.write_text(f'home = /usr/bin\nexecutable = {d}/py/bin/python3.12\n')   # только executable
    assert run(dk)[0] == set()


def test_sluzhba_systemd_derzhit_papku(tmp_path, dk):
    d = old_dir(tmp_path, 't95')
    u = tmp_path / '.config' / 'systemd' / 'user'
    u.mkdir(parents=True)
    (u / 'x.service').write_text(f'[Service]\nExecStart={d}/py/bin/python3.12 -m http.server\n')
    (u / 'y.service').write_text(f'[Service]\nExecStart=/usr/bin/true\nWorkingDirectory=%h/remlab-scratch/t96\n')
    old_dir(tmp_path, 't96')
    got, kept, _ = run(dk)
    assert got == set() and 'x.service' in kept['t95'] and 'y.service' in kept['t96']


def test_ssylka_na_druguyu_papku_ne_meshaet(tmp_path, dk):
    old_dir(tmp_path, 't95')
    other = old_dir(tmp_path, 't96')
    (tmp_path / '.local' / 'bin').mkdir(parents=True)
    (tmp_path / '.local' / 'bin' / 'p').symlink_to(other / 'py' / 'bin' / 'python3.12')
    got, kept, _ = run(dk)
    assert got == {'t95'} and set(kept) == {'t96'}


def test_pohozhee_imya_ne_putaetsya(tmp_path, dk):
    """ссылка в t950 не держит t95 (сравнение по границе пути, не по префиксу строки)."""
    old_dir(tmp_path, 't95')
    other = old_dir(tmp_path, 't950')
    (tmp_path / '.local' / 'bin').mkdir(parents=True)
    (tmp_path / '.local' / 'bin' / 'p').symlink_to(other / 'py' / 'bin' / 'python3.12')
    assert run(dk)[0] == {'t95'}


def test_ssylka_poyavilas_posle_rascheta(tmp_path, dk):
    """между расчётом и удалением поставили ссылку — remove папку не трогает."""
    d = old_dir(tmp_path, 't95')
    items, _ = dk.plan(RULES, {'remlab-scratch': set()})
    assert [os.path.basename(p) for p, _, _, _ in items] == ['t95']
    (tmp_path / '.local' / 'bin').mkdir(parents=True)
    (tmp_path / '.local' / 'bin' / 'python3.12').symlink_to(d / 'py' / 'bin' / 'python3.12')
    freed, fails = dk.remove(items, RULES)
    assert d.is_dir() and freed == 0 and 'на неё ссылается' in fails[0]


def test_bez_klyucha_proverki_net(tmp_path, dk):
    d = old_dir(tmp_path, 't95')
    (tmp_path / '.local' / 'bin').mkdir(parents=True)
    (tmp_path / '.local' / 'bin' / 'python3.12').symlink_to(d / 'py' / 'bin' / 'python3.12')
    r = {k: v for k, v in RULES.items() if k != 'link_roots'}
    assert run(dk, r)[0] == {'t95'}


def test_pravila_repo_imeyut_link_roots():
    rules = json.load(open(OPS.parents[1] / 'tools' / 'scout' / 'rules' / 'dev-disk.json', encoding='utf-8'))
    lr = rules['link_roots']
    assert set(lr) == {'symlinks', 'pyvenv', 'units'}
    assert '~/.local/bin/*' in lr['symlinks'] and '~/venvs/*/pyvenv.cfg' in lr['pyvenv']
