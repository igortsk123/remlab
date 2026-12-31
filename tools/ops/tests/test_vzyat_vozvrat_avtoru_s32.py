"""Z180-ochered-s32 (директор 03:22, дыра d1 Z177-r15): приёмщик вернул задачу (vernut → ispolnitel=NULL, sost=vozvrashchena) — автор (кто её сдал) не мог её ни взять первым, ни сдать повторно.
Теперь: (1) vzyat отдаёт возвращённую сперва автору, раньше прочих готовых; чужое окно её не получает первые VOZVRAT_AVTORU_MIN мин (vzyat, vzyat_z, пул, круг выдачи — один источник
`Q.vozvrat_chuzhomu`); (2) sdat от прежнего исполнителя принимается и при sost=vozvrashchena. Настоящая очередь (SQLite во временной папке)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 1_800_000_000
MIN = 60
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731
KARTA = {('algor', 'a1'): dict(rol='rabochij', napr='3'), ('algor', 'a15'): dict(rol='rabochij', napr='3'), ('algor', 'a8'): dict(rol='rabochij', napr='3')}


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')


@pytest.fixture
def c():
    return Q.otkryt()


def dob(c, z, prioritet=3, napr=3):
    Q.dobavit(c, z, napr, kto='dir', prioritet=prioritet, tekst='бриф', teper=T0 - 3600)


def vernuta(c, z='Z900', avtor='a15', prioritet=5, t=T0):
    """Z взята и сдана окном avtor, приёмщик вернул её в момент t."""
    dob(c, z, prioritet)
    assert Q.vzyat_z(c, avtor, z, teper=t - 600)['z'] == z
    Q.sdat(c, z, avtor, 'SHA abc', teper=t - 300)
    Q.vernut(c, z, 'r13', 'правь', teper=t)


def row(c, z):
    return c.execute('SELECT * FROM zadachi WHERE z=?', (z,)).fetchone()


def sost(c):
    return {r['z']: r['sost'] for r in Q.spisok(c)}


# ───── _byvshij ─────
def test_byvshij_vozvrashchennoj_eto_sdavshij(c):
    vernuta(c)
    assert Q._byvshij(c, 'Z900') == 'a15'


def test_byvshij_osvobozhdennoj_kak_ranshe(c):
    dob(c, 'Z900')
    Q.vzyat_z(c, 'a8', 'Z900', teper=T0)
    Q.osvobodit(c, 'Z900', 'obhod', 'окно упало', teper=T0 + MIN)
    assert Q._byvshij(c, 'Z900') == 'a8'


def test_byvshij_povtornyj_vozvrat_ne_pervyj_avtor_a_poslednij(c):
    vernuta(c, avtor='a15', t=T0)
    Q.vzyat_z(c, 'a8', 'Z900', teper=T0 + 31 * MIN)      # через 30 мин любой
    Q.sdat(c, 'Z900', 'a8', 'SHA def', teper=T0 + 40 * MIN)
    Q.vernut(c, 'Z900', 'r13', 'ещё раз', teper=T0 + 50 * MIN)
    assert Q._byvshij(c, 'Z900') == 'a8'


def test_byvshij_bez_sobytij_none(c):
    dob(c, 'Z900')
    assert Q._byvshij(c, 'Z900') is None


# ───── vzyat ─────
def test_vzyat_avtor_beryot_vozvrashchennuyu_pervoj_dazhe_pri_hudshem_prioritete(c):
    vernuta(c, 'Z900', 'a15', prioritet=5)
    dob(c, 'Z901', prioritet=1)
    z = Q.vzyat(c, 'a15', napr=3, teper=T0 + 5 * MIN)
    assert z['z'] == 'Z900' and row(c, 'Z900')['ispolnitel'] == 'a15' and sost(c)['Z901'] == 'gotova'


def test_vzyat_chuzhoe_okno_ne_poluchaet_vozvrashchennuyu_ranshe_avtora(c):
    vernuta(c, 'Z900', 'a15', prioritet=1)
    dob(c, 'Z901', prioritet=3)
    assert Q.vzyat(c, 'a8', napr=3, teper=T0 + 5 * MIN)['z'] == 'Z901'
    assert sost(c)['Z900'] == 'vozvrashchena' and row(c, 'Z900')['ispolnitel'] is None
    assert Q.vzyat(c, 'a1', napr=3, teper=T0 + 6 * MIN) is None      # больше нечего: возвращённая — автору


def test_vzyat_chuzhoe_okno_posle_sroka_beryot(c):
    vernuta(c, 'Z900', 'a15')
    assert Q.vzyat(c, 'a8', napr=3, teper=T0 + 29 * MIN) is None
    assert Q.vzyat(c, 'a8', napr=3, teper=T0 + 30 * MIN)['z'] == 'Z900'      # 30 мин включительно: срок истёк


def test_vzyat_bez_vozvrata_poryadok_kak_ranshe(c):
    dob(c, 'Z901', prioritet=5)
    dob(c, 'Z902', prioritet=1)
    assert Q.vzyat(c, 'a15', napr=3, teper=T0)['z'] == 'Z902'


def test_vzyat_avtor_vozvrashchennoj_ne_obhodit_predel_i_svoi_proverki(c):
    vernuta(c, 'Z900', 'a15')
    dob(c, 'Z901')
    Q.vzyat_z(c, 'a15', 'Z901', teper=T0 + MIN)      # у автора уже активная — возвращённую взять нельзя
    with pytest.raises(Q.UzheVzyataError):
        Q.vzyat(c, 'a15', napr=3, teper=T0 + 2 * MIN)
    assert sost(c)['Z900'] == 'vozvrashchena'


# ───── vzyat_z ─────
def test_vzyat_z_chuzhomu_okno_none_avtoru_beryot(c):
    vernuta(c, 'Z900', 'a15')
    n = c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]
    assert Q.vzyat_z(c, 'a8', 'Z900', teper=T0 + 5 * MIN) is None
    assert sost(c)['Z900'] == 'vozvrashchena' and c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0] == n
    assert Q.vzyat_z(c, 'a15', 'Z900', teper=T0 + 6 * MIN)['z'] == 'Z900'


def test_vzyat_z_chuzhoe_okno_posle_sroka(c):
    vernuta(c, 'Z900', 'a15')
    assert Q.vzyat_z(c, 'a8', 'Z900', teper=T0 + 31 * MIN)['z'] == 'Z900'


def test_vozvrat_chuzhomu_razbor(c):
    vernuta(c, 'Z900', 'a15')
    dob(c, 'Z901')
    r0, r1 = row(c, 'Z900'), row(c, 'Z901')
    assert Q.vozvrat_chuzhomu(c, r0, 'a8', T0 + MIN) == 'a15' and Q.vozvrat_chuzhomu(c, dict(r0), 'a8', T0 + MIN) == 'a15'
    assert Q.vozvrat_chuzhomu(c, r0, 'a15', T0 + MIN) is None and Q.vozvrat_chuzhomu(c, r0, 'A15', T0 + MIN) is None
    assert Q.vozvrat_chuzhomu(c, r0, 'a8', T0 + 30 * MIN) is None
    assert Q.vozvrat_chuzhomu(c, r1, 'a8', T0 + MIN) is None      # не возвращённая


def test_osvobozhdennaya_posle_vozvrata_ne_derzhitsya_za_avtorom(c):
    vernuta(c, 'Z900', 'a15')
    Q.vzyat_z(c, 'a15', 'Z900', teper=T0 + MIN)
    Q.osvobodit(c, 'Z900', 'obhod', 'окно упало', teper=T0 + 2 * MIN)      # sost=gotova, не vozvrashchena
    assert Q.vozvrat_chuzhomu(c, row(c, 'Z900'), 'a8', T0 + 3 * MIN) is None
    assert Q.vzyat_z(c, 'a8', 'Z900', teper=T0 + 3 * MIN)['z'] == 'Z900'


# ───── sdat ─────
def test_sdat_prezhnim_ispolnitelem_pri_vozvrashchena(c):
    vernuta(c, 'Z900', 'a15')
    Q.sdat(c, 'Z900', 'a15', 'SHA fix', teper=T0 + 5 * MIN)
    r = row(c, 'Z900')
    assert r['sost'] == 'na_priemke' and r['ispolnitel'] == 'a15' and r['rezultat'] == 'SHA fix' and r['vozvrat'] is None


def test_sdat_chuzhim_oknom_pri_vozvrashchena_otkaz(c):
    vernuta(c, 'Z900', 'a15')
    with pytest.raises(Q.OcheredError):
        Q.sdat(c, 'Z900', 'a8', 'SHA fix', teper=T0 + 5 * MIN)
    assert sost(c)['Z900'] == 'vozvrashchena'


def test_sdat_bez_kto_pri_vozvrashchena_otkaz(c):
    vernuta(c, 'Z900', 'a15')
    with pytest.raises(Q.OcheredError):
        Q.sdat(c, 'Z900', '', 'SHA fix', teper=T0 + 5 * MIN)


def test_sdat_posle_osvobozhdeniya_kak_ranshe(c):
    dob(c, 'Z900')
    Q.vzyat_z(c, 'a8', 'Z900', teper=T0)
    Q.osvobodit(c, 'Z900', 'obhod', 'окно упало', teper=T0 + MIN)
    Q.sdat(c, 'Z900', 'a8', 'SHA ok', teper=T0 + 2 * MIN)
    assert row(c, 'Z900')['sost'] == 'na_priemke'


def test_avtor_beryot_i_sdayot_cherez_vzyat(c):
    vernuta(c, 'Z900', 'a15')
    assert Q.vzyat(c, 'a15', napr=3, teper=T0 + MIN)['z'] == 'Z900'
    Q.sdat(c, 'Z900', 'a15', 'SHA fix', teper=T0 + 2 * MIN)
    assert sost(c)['Z900'] == 'na_priemke'


# ───── пул ─────
def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def krug(c, stroki, teper):
    def zapusk(m, k, v=''):
        return 0

    return VP.vydacha_pula(stroki, VED7, {}, HOD_TIHIJ, zapusk, {}, teper, vkl={'3'}, Q=Q, c=c, konf=KONF, resursy=RES)


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


def test_pul_otkrytye_vozvrashchennaya_tolko_avtoru_poka_ne_istyok_srok(c):
    vernuta(c, 'Z900', 'a15')
    assert {x['z']: x['tolko_okno'] for x in VP.otkrytye(c, teper=T0 + MIN)} == {'Z900': 'a15'}
    assert {x['z']: x['tolko_okno'] for x in VP.otkrytye(c, teper=T0 + 30 * MIN)} == {'Z900': None}


def test_pul_chuzhomu_oknu_ne_otdayot_avtoru_otdayot(c):
    vernuta(c, 'Z900', 'a15', prioritet=1)
    rows = krug(c, [okno_s(A(8))], T0 + 5 * MIN)
    assert vydano(rows) == {} and sost(c)['Z900'] == 'vozvrashchena'
    rows = krug(c, [okno_s(A(8)), okno_s(A(15))], T0 + 6 * MIN)
    assert vydano(rows) == {'algor work:remlab-a15': 'Z900'}


def test_pul_posle_sroka_lyuboe_okno(c):
    vernuta(c, 'Z900', 'a15')
    rows = krug(c, [okno_s(A(8))], T0 + 31 * MIN)
    assert vydano(rows) == {'algor work:remlab-a8': 'Z900'}


# ───── круг выдачи ─────
def kruga(c, stroki, teper):
    def zapusk(m, k, v=''):
        return 0

    return O.vydacha_kruga(stroki, VED7, {}, HOD_TIHIJ, zapusk, {}, teper, vkl={'3'}, Q=Q, c=c, karta=KARTA)


def test_krug_chuzhomu_ne_vydayot_avtoru_vydayot(c):
    vernuta(c, 'Z900', 'a15')
    rows = kruga(c, [okno_s(A(8))], T0 + 5 * MIN)
    assert rows[0]['z'] is None and rows[0]['itog'] == 'не выдаю: для a15, ждёт адресата: Z900' and sost(c)['Z900'] == 'vozvrashchena'
    rows = kruga(c, [okno_s(A(15))], T0 + 6 * MIN)
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z900'


def test_krug_posle_sroka_chuzhomu_vydayot(c):
    vernuta(c, 'Z900', 'a15')
    rows = kruga(c, [okno_s(A(8))], T0 + 31 * MIN)
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z900'
