"""Z172-n18 (в) · реестр портов стендов на cpu1 (tools/azure/cpu/cpu_porty.py): диапазоны окон, замок, занятые сервером, только 127.0.0.1."""
from __future__ import annotations

import os
import shutil
import socket
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'azure', 'cpu'))
import cpu_porty as P  # noqa: E402
import cpu_zadanie as Z  # noqa: E402


@pytest.fixture
def kor(tmp_path, monkeypatch):
    monkeypatch.setattr(Z, 'KOREN', str(tmp_path / 'cpu1'))
    return tmp_path / 'cpu1'


def _svobodnyj() -> int:
    for p in range(44900, 44999):
        s = socket.socket()
        try:
            s.bind(('127.0.0.1', p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    pytest.skip('нет свободного порта 44900–44998')


def test_diapazony_okon():
    assert P.diapazon('a6') == (41000, 41999) and P.diapazon('a6-stend') == (41000, 41999)
    assert P.diapazon('r12') == (42000, 42999) and P.diapazon('d1-webkit') == (43000, 43999)
    assert P.diapazon('a1-n18') == (44000, 44999) and P.diapazon('a66') == (44000, 44999)


def test_vzyat_otdat_i_chuzhoe(kor, monkeypatch):
    p0 = _svobodnyj()
    monkeypatch.setitem(P.DIAPAZONY, 'tt', (p0, p0 + 1))
    tr = Z.Lokalno()
    a = P.vzyat('tt-1', tr)
    b = P.vzyat('tt-2', tr)
    assert {a['port'], b['port']} <= {p0, p0 + 1} and a['port'] != b['port'] and a['slushat'] == '127.0.0.1'
    with pytest.raises(Z.Oshibka, match='свободных портов нет'):
        P.vzyat('tt-3', tr)
    with pytest.raises(Z.Oshibka, match='чужое'):
        P.otdat('tt-2', a['port'], tr)
    assert P.otdat('tt-1', a['port'], tr)['otdan']
    assert P.vzyat('tt-3', tr)['port'] == a['port']
    assert sorted(z['okno'] for z in P.spisok(tr)) == ['tt-2', 'tt-3']
    with pytest.raises(Z.Oshibka):
        P.vzyat('../x', tr)


@pytest.mark.skipif(shutil.which('ss') is None, reason='нужен ss (iproute2): занятые порты реестр видит только через ss (Z447)')
def test_port_zanyat_serverom_ne_vydaetsya(kor, monkeypatch):
    p0 = _svobodnyj()
    monkeypatch.setitem(P.DIAPAZONY, 'tt', (p0, p0 + 1))
    s = socket.socket()
    s.bind(('127.0.0.1', p0))
    s.listen()
    try:
        assert P.vzyat('tt-1', Z.Lokalno())['port'] == p0 + 1
    finally:
        s.close()


def test_zamok_parallelno_raznye_porty(kor, monkeypatch):
    p0 = _svobodnyj()
    monkeypatch.setitem(P.DIAPAZONY, 'tt', (44000, 44999))
    tr = Z.Lokalno()
    with ThreadPoolExecutor(8) as ex:
        porty = list(ex.map(lambda i: P.vzyat(f'tt-{i}', tr)['port'], range(8)))
    assert len(set(porty)) == 8 and len(P.spisok(tr)) == 8
    assert p0


@pytest.mark.skipif(shutil.which('ss') is None, reason='нужен ss (iproute2): занятые порты реестр видит только через ss (Z447)')
def test_proverit_ne_127_i_ubrat_starye(kor, monkeypatch):
    p0 = _svobodnyj()
    monkeypatch.setitem(P.DIAPAZONY, 'tt', (p0, p0 + 1))
    tr = Z.Lokalno()
    P.vzyat('tt-1', tr)
    P.vzyat('tt-2', tr)
    f = kor / 'jobs' / '.porty'
    f.write_text(f'{p0} tt-1 2026-01-01T00:00:00Z\n{p0 + 1} tt-2 2026-01-01T00:00:00Z\n')      # обе старые; tt-2 слушают — остаётся
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(('0.0.0.0', p0 + 1))
    s.listen()
    try:
        pr = P.proverit(tr)
        assert f'0.0.0.0:{p0 + 1}' in pr['ne_127'] and p0 in pr['v_reestre_bez_servera'] and p0 + 1 not in pr['v_reestre_bez_servera']
        assert P.ubrat_starye(tr, 24) == {'ubrano': 1}
        assert [z['port'] for z in P.spisok(tr)] == [p0 + 1]
    finally:
        s.close()


def test_main_json(kor, monkeypatch, capsys):
    p0 = _svobodnyj()
    monkeypatch.setitem(P.DIAPAZONY, 'tt', (p0, p0))
    assert P.main(['vzyat', '--okno', 'tt-1', '--lokalno']) == 0
    assert f'"port": {p0}' in capsys.readouterr().out
    assert P.main(['otdat', '--okno', 'tt-9', '--port', str(p0), '--lokalno']) == 2
