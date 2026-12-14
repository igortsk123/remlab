"""Шаблон обхода: строка «таймеры архива» (директор 14.12, защита от 13.12 — ночной remlab-logs-archive.timer пропал, перенос логов встал).
Три таймера pakardev: ночной, часовой, чистка. Все включены (next ≠ «-») — «•»; любой пропал/выключен — «❗» с названием."""
import importlib.machinery
import importlib.util
import os

import pytest

SHABLON = os.path.expanduser('~/.local/bin/obhod-shablon')
if not os.path.exists(SHABLON):
    pytest.skip('нет obhod-shablon на этой машине', allow_module_level=True)

_ld = importlib.machinery.SourceFileLoader('obhod_shablon_taimery_t', SHABLON)
OS = importlib.util.module_from_spec(importlib.util.spec_from_loader('obhod_shablon_taimery_t', _ld))
_ld.exec_module(OS)

NOCH, CHAS, CHIST = (u for _, u in OS.TAIMERY_ARHIVA)
OK = {'load': 'loaded', 'active': 'active', 'next': 'Mon 2026-12-14 10:21:14 UTC'}
NET = {'load': 'not-found', 'active': 'failed', 'next': ''}                 # юнит-файла нет (13.12)
VYKL = {'load': 'loaded', 'active': 'inactive', 'next': ''}                  # файл есть, не включён (в list-timers next «-»)


def run(**kw):
    tbl = {NOCH: OK, CHAS: OK, CHIST: OK}
    tbl.update({{'noch': NOCH, 'chas': CHAS, 'chist': CHIST}[k]: v for k, v in kw.items()})
    return [t.replace('\\', '') for t in OS.stroki_taimery_arhiva(lambda unit: tbl[unit])]


def test_vse_tri_vklyucheny_odna_stroka_bez_trevogi():
    t = run()
    assert len(t) == 1 and t[0] == '• таймеры архива: ночной, часовой, чистка — включены (next ≠ -)'


def test_nochnoj_propal_trevoga_s_nazvaniem():
    t = run(noch=NET)
    assert len(t) == 1 and t[0].startswith('❗') and 'ночной (remlab-logs-archive.timer) — пропал' in t[0]
    assert 'включены: часовой, чистка' in t[0] and 'включены (next' not in t[0]


def test_lyuboj_iz_treh_vyklyuchen_trevoga():
    for k, nazv in (('chas', 'часовой'), ('chist', 'чистка')):
        t = run(**{k: VYKL})
        assert t[0].startswith('❗') and f'{nazv} (' in t[0] and 'выключен: next «-»' in t[0]


def test_srazu_neskolko_i_nikto_ne_vklyuchen():
    t = run(noch=NET, chas=VYKL, chist=VYKL)
    assert t[0].startswith('❗') and t[0].count(' — ') >= 3 and 'включённых нет' in t[0]


def test_sbor_systemctl_ne_izmerili_tozhe_trevoga():
    def boom(unit):
        raise OSError('нет systemctl')
    t = [x.replace('\\', '') for x in OS.stroki_taimery_arhiva(boom)]
    assert t[0].startswith('❗') and 'не измерено' in t[0]


def test_pokazat_chitaet_next_iz_realtime_ili_monotonic(monkeypatch):
    class R:
        def __init__(self, out):
            self.stdout = out
    vyvod = {'a': 'LoadState=loaded\nActiveState=active\nNextElapseUSecRealtime=Mon 2026-12-14 10:21:14 UTC\nNextElapseUSecMonotonic=0\n',
             'b': 'LoadState=loaded\nActiveState=inactive\nNextElapseUSecRealtime=\nNextElapseUSecMonotonic=infinity\n',
             'c': 'LoadState=loaded\nActiveState=active\nNextElapseUSecRealtime=\nNextElapseUSecMonotonic=5min\n',
             'd': 'LoadState=not-found\nActiveState=failed\nNextElapseUSecRealtime=\nNextElapseUSecMonotonic=0\n'}
    monkeypatch.setattr(OS.subprocess, 'run', lambda cmd, **kw: R(vyvod[cmd[3]]))
    assert OS._taimer_pokazat('a')['next'] and OS._taimer_pokazat('c')['next']
    assert OS._taimer_pokazat('b')['next'] == '' and OS._taimer_pokazat('d') == {'load': 'not-found', 'active': 'failed', 'next': ''}
