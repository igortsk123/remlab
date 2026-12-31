"""Z180-ochered-s27 (a9): автор строки ХОД = окно, а не слово «рабочий»/«ведущий» из брифа. Ложные «❗ ДУБЛЬ НОМЕРА» — строки «[рабочий d1 algor] Z177-q44 …» (q44, q92, q94-priemka — все у d1) читались как окно «рабочий».
Проверяется obhod_rabochie.z_dvazhdy (дубль номера) и общее RE_AVTOR_HOD через okno_pisalo_posle. Только tmp-база (OCHERED_DB), без ssh.
Мутанты: env A9_MUT=1..5 подменяет O.RE_AVTOR_HOD — тест обязан упасть (см. MUTANTY)."""
import datetime as _dt
import os
import re
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

MUTANTY = {
    '1': r'\W*(?:ХОД\s+)?([\w-]+)',                                       # старое: автором становится слово «рабочий»
    '2': r'\W*(?:ХОД\W+)?(?:(?:рабочий)\W+)?([\w-]+)',                    # «ведущий» не пропускается
    '3': r'\W*(?:(?:рабочий|ведущий)\W+)?([\w-]+)',                       # «ХОД» не пропускается перед «[рабочий …]»
    '4': r'(?!\W*рабочий)\W*(?:ХОД\W+)?([\w-]+)',                         # строки «[рабочий …]» вообще не читаются — настоящий дубль пропал бы
    '5': r'\W*(?:\w+\W+)?([\w-]+)',                                       # пропускается любое первое слово
}
if os.environ.get('A9_MUT'):
    O.RE_AVTOR_HOD = re.compile(MUTANTY[os.environ['A9_MUT']], re.I)

VED = {1: ('router', 'рабочие:r13'), 2: ('algor', 'work:remlab-a2'), 3: ('common', 'common:remlab-c2'), 4: ('common', 'common:remlab-c1'), 5: ('router', 'рабочие:r12'),
       6: ('common', 'common:remlab-c3'), 7: ('algor', 'work:remlab-a5')}
HOD = {'a5': '7', 'a4': '5', 'a3': '7', 'a8': '7', 'd1': '7'}


@pytest.fixture(autouse=True)
def okruzhenie(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


@pytest.fixture
def c():
    k = Q.otkryt()
    yield k
    k.close()      # без закрытия соединения копятся и вместе с остальными тестами обхода упираются в «Too many open files»


def t(chas, minuta):
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def _zd(hod_tekst, c, hod=None):
    return O.z_dvazhdy(hod_tekst, VED, HOD if hod is None else hod, t(10, 30), Q, c)


def _vzyata(c, z, napr, kto):
    Q.dobavit(c, z, napr, kto='x', teper=1000)
    Q.vzyat(c, kto, napr=napr, teper=1100)


def test_tri_stroki_d1_ne_dubl(c):
    for z, napr in (('Z177-q44', 7), ('Z177-q92', 7), ('Z177-q94-priemka', 7)):
        Q.dobavit(c, z, napr, kto='x', teper=1000)
        c.execute("UPDATE zadachi SET sost='vzyata', ispolnitel='d1', zhdet_prichina='ждёт' WHERE z=?", (z,))      # у окна d1 три взятых сразу (в очереди ждущие — не «активная»: уникальный индекс не мешает)
    c.commit()
    hod = ('[10:20] [рабочий d1 algor] Z177-q44 · фаза · ВЗЯЛ Z177-q44 · срок 11:00\n'
           '[10:21] [рабочий d1 algor] Z177-q92 · фаза · ВЗЯЛ Z177-q92\n'
           '[10:22] [рабочий d1 algor] Z177-q94-priemka · приёмка · ВЗЯЛ Z177-q94-priemka\n')
    assert _zd(hod, c) == []


def test_xod_pered_brifom_i_vedushchii_tozhe_ne_okno(c):
    _vzyata(c, 'Z177-q44', 7, 'd1')
    _vzyata(c, 'Z419', 5, 'a4')
    assert _zd('[10:20] ХОД [рабочий d1 algor] Z177-q44 · ВЗЯЛ Z177-q44\n', c) == []
    assert _zd('[10:20] [ведущий a5 №7] ВЗЯЛ Z419 в обзор\n', c, hod={'a5': '7'}) == []


def test_nastoyashchij_dubl_dvuh_raznyh_okon_ostalsya(c):
    _vzyata(c, 'Z500', 5, 'a4')
    r = _zd('[10:21] a3 ВЗЯЛ Z500 (чужая) · срок 11:00\n', c)
    assert [k for k, _ in r] == ['z-dvazhdy a3 Z500'] and 'ДУБЛЬ НОМЕРА Z500' in r[0][1]
    r = _zd('[10:22] [рабочий a3 algor] Z500 · фаза · ВЗЯЛ Z500\n', c)                  # тот же дубль в форме брифа: окно a3 (после «рабочий»), а не «рабочий»
    assert [k for k, _ in r] == ['z-dvazhdy a3 Z500'] and 'про окно a3' in r[0][1]
    r = _zd('[10:23] ХОД [рабочий a3 algor] Z500 · ВЗЯЛ Z500\n', c)
    assert [k for k, _ in r] == ['z-dvazhdy a3 Z500']


def test_okno_pisalo_posle_chitaet_bref_kak_svoyu_stroku():
    s = '[10:20] [рабочий a15 №3] Z300 · шаг 2\n'
    assert O.okno_pisalo_posle(s, 'a15', t(10, 30), 15) is True
    assert O.okno_pisalo_posle(s, 'рабочий', t(10, 30), 15) is False                   # слово «рабочий» окном не считается
