"""Строка экрана тревоги «лимит» (владелец, ❓17, 24.12): узел называет строку, база рабочих хранит её, `zadacha ekran-limita` и `zadacha epizody` показывают."""
import io
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path[:0] = [os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'), os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'ad2')]
import epizody as EP  # noqa: E402
import rabochie as R  # noqa: E402
import rabochie_uzel as U  # noqa: E402

TS = '2026-12-24T19:04:00+00:00'
LIMIT_EKRAN = '● работаю над Z116\n' + '\n'.join(f'строка {i}' for i in range(10)) + "\n  You've hit your session limit · resets 8pm\n❯ \n  5ч 100% · 7д 12%"


def okno(ekran, status='idle', sid='sid1'):
    return dict(panel='%1', okno='рабочий 7', sessiya=sid, status=status, status_ms=None, ekran=ekran,
                zapis=dict(poruch=[], sob=[], vvod_ts=None, vopros_ts=None, otvet_ts=None, otvet_vopros=None, poz=1, propusk=False, golova=False))


def test_uzel_называет_строку_лимита_а_без_лимита_ключа_нет():
    r = U.priznaki_teksta(LIMIT_EKRAN)
    assert r['limit'] is True and r['limit_stroka'] and ('limit' in r['limit_stroka'] or '100' in r['limit_stroka'])
    assert len(r['limit_stroka']) <= 160
    r2 = U.priznaki_teksta('● работаю\n❯ \n  5ч 7% · 7д 12%')
    assert r2['limit'] is False and 'limit_stroka' not in r2
    r3 = U.priznaki_teksta('● работаю\n  Context limit reached\n❯ \n  5ч 7%')
    assert r3['limit'] is False and 'limit_stroka' not in r3                           # контекст полон — не лимит
    assert U.est_limit(LIMIT_EKRAN) is True and U.est_limit('просто текст') is False


def test_строка_лимита_длинная_режется_до_160():
    t = '● a\n● b\n  ' + 'x' * 300 + " You've hit your session limit · resets 8pm"
    s = U.stroka_limita(t)
    assert s is not None and len(s) == 160


def test_база_хранит_строку_и_когда_итог_не_лимит(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    ek = dict(dialog=False, limit=True, limit_stroka='5ч 100 %', pusto=False, esc=True)
    R.zapisat(c, TS, {'common': dict(okna=[okno(ek, status='busy')], zhurnal=None, oshibki=[])})        # работающее окно: итог «в ходе», но строку сохраняем
    assert c.execute('SELECT sostoyanie, stroka FROM ekran_limita').fetchall() == [('zanyat', '5ч 100 %')]
    ek2 = dict(dialog=False, limit=False, pusto=False, esc=False)
    R.zapisat(c, '2026-12-24T19:05:00+00:00', {'common': dict(okna=[okno(ek2)], zhurnal=None, oshibki=[])})
    assert c.execute('SELECT count(*) FROM ekran_limita').fetchone() == (1,)                      # нет лимита — строки нет


def test_старше_7_суток_удаляется(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    c.execute("INSERT INTO ekran_limita VALUES('2026-12-10T10:00:00','common','%1','рабочий 7','limit','старая')")
    ek = dict(dialog=False, limit=True, limit_stroka='новая', pusto=False, esc=False)
    R.zapisat(c, TS, {'common': dict(okna=[okno(ek)], zhurnal=None, oshibki=[])})
    assert [r[0] for r in c.execute('SELECT stroka FROM ekran_limita')] == ['новая']


def ep(**kw):
    e = dict(klyuch='k1', vid='storozh', z=None, por=None, start_n=0, start_ts='2026-12-24T19:00:00', rezhim='vkl', tekst='common · рабочий 7 — лимит',
             okno=None, sessiya=None, sostoyanie='otkryt', pogashen_ts=None)
    e.update(kw)
    return e


def test_ekran_dlya_окно_и_время_слитые_повторы(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    for ts, m, o, s, ln in [('2026-12-24T18:59:00', 'common', 'рабочий 7', 'limit', 'раньше'),
                            ('2026-12-24T19:01:00', 'common', 'рабочий 7', 'limit', 'A'), ('2026-12-24T19:02:00', 'common', 'рабочий 7', 'limit', 'A'),
                            ('2026-12-24T19:03:00', 'common', 'рабочий 7', 'zanyat', 'B'), ('2026-12-24T19:03:00', 'common', 'рабочий 2', 'limit', 'чужое окно')]:
        c.execute('INSERT INTO ekran_limita VALUES(?,?,?,?,?,?)', (ts, m, f'%{o[-1]}', o, s, ln))
    now = datetime(2026, 12, 24, 19, 30, tzinfo=timezone.utc)
    assert [(r[2], r[3]) for r in EP.ekran_dlya(c, ep(), now)] == [('limit', 'A'), ('zanyat', 'B')]
    assert [r[3] for r in EP.ekran_dlya(c, ep(pogashen_ts='2026-12-24T19:01:30'), now)] == ['A']
