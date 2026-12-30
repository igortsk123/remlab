"""Z180f2 (r14): bez_vydachi не считает «стоит без ВЫДАЧИ» окно, которому ВЫДАЧА ушла в ЭТОМ ЖЕ круге (находка c6, xfail в test_vydacha_vklyuchenie).
ХОД для bez_vydachi читают ДО выдачи круга — строки «ВЫДАЧА окно: Z» там ещё нет; окна из vyd_rows с готовой строкой ХОД (выдана / ответ не получен) исключаются (параметр vydany)."""
import datetime as _dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def domashnyaya_papka_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD = '[07:05] c2 → директору: готово\n'


def t(chas, minuta):
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def stroka(okno, mins=25, n='3'):
    return dict(mashina='algor', okno=f'work:remlab-{okno}', vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def bv(okna, vydany=None):
    kw = {} if vydany is None else {'vydany': vydany}
    return O.bez_vydachi([stroka(o) for o in okna], HOD, VED7, {'a1': '3', 'a9': '7'}, t(7, 30), **kw)


def test_okno_s_vydachej_v_etom_kruge_ne_v_spiske():
    assert bv(['a9']) is not None      # без параметра (как раньше): окно стоит без ВЫДАЧИ в ХОД
    assert bv(['a9'], vydany={'algor work:remlab-a9'}) is None      # ВЫДАЧА ушла в этом круге — строки директору нет


def test_ostalnye_okna_po_prezhnemu_v_spiske():
    k, tx = bv(['a9', 'a1'], vydany={'algor work:remlab-a9'})
    assert k == 'dir bez-vydachi' and '1 окон' in tx and 'a1 25 мин' in tx and 'a9' not in tx
    k, tx = bv(['a9', 'a1'], vydany=set())
    assert '2 окон' in tx and 'a9 25 мин' in tx and 'a1 25 мин' in tx


def test_vydany_chuzhoj_mashiny_ili_okna_ne_skryvaet_nikogo():
    assert bv(['a9'], vydany={'common work:remlab-a9', 'algor work:remlab-a1', 'algor remlab-a9'}) is not None      # ключ — «машина окно» целиком
