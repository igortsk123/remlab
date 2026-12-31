"""Z180-ochered-s29 (r13: «числятся зря» — внешнее ожидание считать тем же правилом, что предел s28): окно с ≥3 «жду» без своей строки в ХОД попадает в ❗ снять, только если ≥3 из них НЕ внешние
(«стенд», «до ЧЧ:ММ» ≥ 30 мин, «слово директора|владельца», «ждёт сборку», «влив c1»). Настоящая очередь (SQLite во временной папке), живая не трогается."""
import datetime
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

LON = ZoneInfo('Europe/London')
T0 = int(datetime.datetime(2027, 1, 20, 3, 0, tzinfo=LON).timestamp())
MIN = 60


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def zhdet(c, z, prichina, kto='a15', napr=3, t=T0):
    Q.dobavit(c, z, napr, kto='dir', prioritet=3, tekst='бриф', teper=t - 3600)
    assert Q.vzyat_z(c, kto, z, teper=t)['z'] == z
    Q.zhdet(c, z, kto, prichina, teper=t)


def zrya(c, teper=T0 + 5 * MIN):
    return O.zhdut_zrya(c, '', teper, Q)


def test_tri_vneshnih_zhdu_ne_zrya(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet(c, z, 'стенд погашен до 05:15')
    assert zrya(c) == []


def test_tri_obychnyh_zhdu_po_prezhnemu_zrya(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet(c, z, 'жду CI')
    rows = zrya(c)
    assert [(r['okno'], r['zadachi']) for r in rows] == [('a15', ['Z901', 'Z902', 'Z903'])]


def test_pyat_iz_nih_tri_obychnyh_i_dva_vneshnih_zrya_tolko_obychnye(c):
    zhdet(c, 'Z901', 'жду CI')
    zhdet(c, 'Z902', 'стенд до 05:15')
    zhdet(c, 'Z903', 'жду приёмку')
    zhdet(c, 'Z904', 'ждёт слова директора')
    zhdet(c, 'Z905', 'фон 40%')
    rows = zrya(c)
    assert [(r['okno'], r['zadachi']) for r in rows] == [('a15', ['Z901', 'Z903', 'Z905'])]
    assert 'держит 3 задач в «жду»' in rows[0]['hod'] and 'Z902' not in rows[0]['hod'] and 'Z904' not in rows[0]['hod']


def test_dve_obychnyh_i_odna_vneshnyaya_ne_zrya(c):
    zhdet(c, 'Z901', 'жду CI')
    zhdet(c, 'Z902', 'жду приёмку')
    zhdet(c, 'Z903', 'ждёт сборку c1')
    assert zrya(c) == []


def test_do_chhmm_blizhe_30_min_schitaetsya_obychnym(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet(c, z, 'жду до 03:20')      # срок через 15 мин — это не внешнее ожидание
    assert len(zrya(c, T0 + 5 * MIN)) == 1


def test_do_chhmm_daleko_vneshnee(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet(c, z, 'жду до 05:00')
    assert zrya(c, T0 + 5 * MIN) == []
