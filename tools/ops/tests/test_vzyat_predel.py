"""Z180-ochered-s17 (c8): предел взятых на окно (VZYATO_PREDEL_OKNA=3, «жду» считается) и «числятся зря» в обходе. Настоящая очередь (SQLite во временной папке), живая не трогается."""
import datetime
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402

T0 = 1_800_000_000
MIN = 60


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def gotova(c, z, napr=3, t=T0 - 3600):
    Q.dobavit(c, z, napr, kto='dir', prioritet=3, tekst='бриф', teper=t)


def zhdet_vzyata(c, z, kto='a15', napr=3, t=T0):
    """Z добавлена, взята окном kto и помечена «жду» — окно снова свободно для индекса u_okno_aktivnaya."""
    gotova(c, z, napr)
    assert Q.vzyat_z(c, kto, z, teper=t)['z'] == z
    Q.zhdet(c, z, kto, 'жду CI', teper=t)


def vzyato(c, kto='a15'):
    return [r['z'] for r in c.execute("SELECT z FROM zadachi WHERE sost='vzyata' AND ispolnitel=? ORDER BY id", (kto,))]


def hod_stroka(teper, avtor, tekst='работаю', skobki=False):
    d = datetime.datetime.fromtimestamp(teper, ZoneInfo('Europe/London'))
    return (f'{d:%H:%M} [рабочий {avtor} №3] {tekst}' if skobki else f'[{d:%H:%M}] {avtor} → c1 №3, {tekst}')


# --- предел в vzyat / vzyat_z -----------------------------------------------------------------------------------------------------------------------

def test_postoyannaya_predela_tri():
    assert Q.VZYATO_PREDEL_OKNA == 3 and issubclass(Q.PredelVzyatyhError, Q.UzheVzyataError)


def test_dve_zhdushchie_okno_beryot_tretyu(c):
    zhdet_vzyata(c, 'Z901')
    zhdet_vzyata(c, 'Z902')
    gotova(c, 'Z903')
    assert Q.vzyat(c, 'a15', napr=3, teper=T0 + MIN)['z'] == 'Z903'
    assert vzyato(c) == ['Z901', 'Z902', 'Z903']


def test_tri_vzyatyh_chetvertuyu_vzyat_otkaz(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    gotova(c, 'Z904')
    with pytest.raises(Q.PredelVzyatyhError) as e:
        Q.vzyat(c, 'a15', napr=3, teper=T0 + MIN)
    assert 'у окна уже 3 взятых (из них ждут 3)' in str(e.value) and 'Z904' not in vzyato(c)
    assert c.execute("SELECT sost FROM zadachi WHERE z='Z904'").fetchone()['sost'] == 'gotova'      # отказ ничего не записал


def test_tri_vzyatyh_vzyat_z_tozhe_otkaz(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    gotova(c, 'Z904')
    with pytest.raises(Q.PredelVzyatyhError):
        Q.vzyat_z(c, 'a15', 'Z904', teper=T0 + MIN)
    assert vzyato(c) == ['Z901', 'Z902', 'Z903']


def test_otkaz_pri_predele_est_uzhe_vzyata_error_dlya_pauzy_obhoda_i_pula(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    gotova(c, 'Z904')
    with pytest.raises(Q.UzheVzyataError):      # вызывающие (vydacha_kruga, vydacha_pula) ловят именно его: окну пауза и одна строка отказа
        Q.vzyat(c, 'a15', napr=3, teper=T0 + MIN)


def test_vtoraya_aktivnaya_po_indeksu_otkaz_kak_i_ranshe(c):
    gotova(c, 'Z901')
    gotova(c, 'Z902')
    Q.vzyat_z(c, 'a15', 'Z901', teper=T0)
    with pytest.raises(Q.UzheVzyataError) as e:
        Q.vzyat(c, 'a15', napr=3, teper=T0 + MIN)
    assert not isinstance(e.value, Q.PredelVzyatyhError)      # причина прежняя: «уже взята Z901» — предел не подменяет её


def test_posle_osvobodit_okno_snova_beryot(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    gotova(c, 'Z904')
    Q.osvobodit(c, 'Z902', 'dir', 'числилась зря', teper=T0 + MIN)
    assert vzyato(c) == ['Z901', 'Z903']
    got = Q.vzyat(c, 'a15', napr=3, teper=T0 + 2 * MIN)
    assert got['z'] in ('Z902', 'Z904')      # освобождённая тоже готова — берётся первой по приоритету и номеру записи


def test_sdacha_umenshaet_chislo_vzyatyh(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    gotova(c, 'Z904')
    Q.sdat(c, 'Z903', 'a15', 'SHA abc', teper=T0 + MIN)
    assert Q.vzyat(c, 'a15', napr=3, teper=T0 + 2 * MIN)['z'] == 'Z904'


def test_chuzhoe_okno_predelom_ne_zatronuto(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z, kto='a15')
    gotova(c, 'Z904')
    assert Q.vzyat(c, 'a16', napr=3, teper=T0 + MIN)['z'] == 'Z904'


def test_priemka_poola_predel_ne_proveryaet(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    Q.dobavit(c, 'Z900-priemka', 3, kto=PZ.KTO, prioritet=3, tekst='[приёмка] Z900', teper=T0)
    assert Q.vzyat_z(c, 'a15', 'Z900-priemka', teper=T0 + MIN)['z'] == 'Z900-priemka'      # приёмка на пул — мимо предела


def test_vzyatye_priemki_v_predel_ne_vhodyat(c):
    zhdet_vzyata(c, 'Z901')
    zhdet_vzyata(c, 'Z902')
    Q.dobavit(c, 'Z900-priemka', 3, kto=PZ.KTO, prioritet=3, tekst='[приёмка] Z900', teper=T0)
    Q.vzyat_z(c, 'a15', 'Z900-priemka', teper=T0 + MIN)
    Q.zhdet(c, 'Z900-priemka', 'a15', 'жду CI', teper=T0 + MIN)
    gotova(c, 'Z903')
    assert Q.vzyato_okna(c, 'a15') == [('Z901', True), ('Z902', True)]      # приёмка в счёт не идёт
    assert Q.vzyat(c, 'a15', napr=3, teper=T0 + 2 * MIN)['z'] == 'Z903'      # две обычные + приёмка — не три


def test_vozvrat_vernut_ne_lomaetsya(c):
    gotova(c, 'Z901')
    Q.vzyat_z(c, 'a15', 'Z901', teper=T0)
    Q.sdat(c, 'Z901', 'a15', 'SHA abc', teper=T0 + MIN)
    Q.vernut(c, 'Z901', 'r13', 'правь', teper=T0 + 2 * MIN)
    assert Q.vzyat(c, 'a15', napr=3, teper=T0 + 3 * MIN)['z'] == 'Z901'      # возвращённая берётся как обычно


# --- «числятся зря» в обходе --------------------------------------------------------------------------------------------------------------------------

def zrya(c, hod_tekst='', teper=T0 + 5 * MIN):
    return O.zhdut_zrya(c, hod_tekst, teper, Q)


def test_tri_zhdushchih_bez_stroki_okna_chislyatsya_zrya(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    rows = zrya(c)
    assert [(r['okno'], r['zadachi']) for r in rows] == [('a15', ['Z901', 'Z902', 'Z903'])]
    assert rows[0]['hod'].startswith('❗ снять: окно a15 держит 3 задач в «жду»') and 'osvobodit' in rows[0]['hod']


def test_dve_zhdushchie_ne_zrya(c):
    zhdet_vzyata(c, 'Z901')
    zhdet_vzyata(c, 'Z902')
    assert zrya(c) == []


def test_svoya_stroka_okna_za_60_min_snimaet(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    for sk in (False, True):
        assert zrya(c, hod_stroka(T0 + 5 * MIN - 59 * MIN, 'a15', skobki=sk)) == []


def test_stroka_starshe_60_min_ne_spasaet(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    assert len(zrya(c, hod_stroka(T0 + 5 * MIN - 61 * MIN, 'a15'))) == 1


def test_chuzhaya_stroka_s_imenem_okna_ne_spasaet(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    chuzhaya = hod_stroka(T0 + 5 * MIN - 5 * MIN, 'r13', 'a15 держит 9 задач') + '\n' + hod_stroka(T0, 'a150', 'работаю') + '\n' + hod_stroka(T0, 'x-a15', 'работаю')
    assert len(zrya(c, chuzhaya)) == 1


def test_priemki_v_zrya_ne_schitayutsya(c):
    zhdet_vzyata(c, 'Z901')
    zhdet_vzyata(c, 'Z902')
    Q.dobavit(c, 'Z900-priemka', 3, kto=PZ.KTO, prioritet=3, tekst='[приёмка] Z900', teper=T0)
    Q.vzyat_z(c, 'a15', 'Z900-priemka', teper=T0 + MIN)
    Q.zhdet(c, 'Z900-priemka', 'a15', 'жду CI', teper=T0 + MIN)
    assert zrya(c) == []


def test_dve_zhdushchie_i_odna_aktivnaya_ne_zrya(c):
    """Три взятых у окна, но «жду» только две — активная задача окна не числится зря (порог считается по ждущим, не по всем взятым)."""
    zhdet_vzyata(c, 'Z901')
    zhdet_vzyata(c, 'Z902')
    gotova(c, 'Z903')
    Q.vzyat_z(c, 'a15', 'Z903', teper=T0 + MIN)
    assert len(vzyato(c)) == 3 and zrya(c) == []


def test_aktivnaya_zadacha_okna_v_zrya_ne_idyot(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    gotova(c, 'Z904')
    Q.vzyat_z(c, 'a16', 'Z904', teper=T0)      # чужое окно с одной активной — не «ждущее»
    assert [r['okno'] for r in zrya(c)] == ['a15']


def test_porjadok_po_chislu_zadach_i_dva_okna(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z, kto='a4')
    for z in ('Z911', 'Z912', 'Z913'):
        zhdet_vzyata(c, z, kto='a11')
    gotova(c, 'Z914')      # четвёртая «жду» у a11 — наследие до предела (перекос 19:46: у a15 было 9), через код её уже не взять: пишем в базу напрямую
    c.execute("UPDATE zadachi SET sost='vzyata', ispolnitel='a11', zhdet_prichina='жду CI' WHERE z='Z914'")
    assert [(r['okno'], len(r['zadachi'])) for r in zrya(c)] == [('a11', 4), ('a4', 3)]


def test_zrya_nichego_ne_pishet_v_ochered(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    do = ([tuple(r) for r in c.execute('SELECT * FROM zadachi')], c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0])
    assert len(zrya(c)) == 1
    assert ([tuple(r) for r in c.execute('SELECT * FROM zadachi')], c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]) == do


def test_obertka_obhoda_chitaet_ochered_i_ne_padaet(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    rows, osh = O.zhdut_zrya_obhoda('', T0 + 5 * MIN)
    assert osh is None and [r['okno'] for r in rows] == ['a15']


def test_obertka_obhoda_pri_sboe_vozvrashchaet_oshibku(c, monkeypatch):
    monkeypatch.setattr(O, 'zhdut_zrya', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('сбой')))
    rows, osh = O.zhdut_zrya_obhoda('', T0)
    assert rows == [] and 'RuntimeError' in osh


def test_stroka_hod_okno_pisalo_formy_zapisi():
    t = T0
    assert O.okno_pisalo_v_hod(hod_stroka(t - 10 * MIN, 'a15'), 'a15', t)
    assert O.okno_pisalo_v_hod(hod_stroka(t - 10 * MIN, 'a15', skobki=True), 'a15', t)
    assert not O.okno_pisalo_v_hod(hod_stroka(t - 10 * MIN, 'a15'), 'a1', t)
    assert not O.okno_pisalo_v_hod('', 'a15', t)


def hod_xod(teper, avtor, s_datoj=False):
    d = datetime.datetime.fromtimestamp(teper, ZoneInfo('Europe/London'))
    return (f'Wed {d:%d.%m %H:%M} ХОД {avtor} → c2 · ВЗЯЛ Z1 · срок 10 мин' if s_datoj else f'[{d:%H:%M}] ХОД {avtor} → c2 · ВЗЯЛ Z1')


def test_stroka_hod_s_slovom_hod_pered_oknom_priznana():
    t = T0
    assert O.okno_pisalo_v_hod(hod_xod(t - 10 * MIN, 'a14'), 'a14', t)
    assert O.okno_pisalo_v_hod(hod_xod(t - 10 * MIN, 'd1', s_datoj=True), 'd1', t)
    assert not O.okno_pisalo_v_hod(hod_xod(t - 10 * MIN, 'a14'), 'a1', t)      # чужое окно с общим началом имени
    assert not O.okno_pisalo_v_hod(hod_xod(t - 90 * MIN, 'a14'), 'a14', t)      # старше часа
    assert not O.okno_pisalo_v_hod('[%s] ХОД a5 → a14 · дал задачу' % datetime.datetime.fromtimestamp(t, ZoneInfo('Europe/London')).strftime('%H:%M'), 'a14', t)      # «a14» упомянуто, но пишет a5


def test_okno_s_hod_strokoj_ne_chislitsya_zrya(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    assert [r['okno'] for r in zrya(c)] == ['a15']
    assert zrya(c, hod_xod(T0, 'a15')) == []      # пишет «ХОД a15 → …» — не зря


def test_vedushchee_okno_ne_chislitsya_zrya(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    assert [r['okno'] for r in O.zhdut_zrya(c, '', T0 + 5 * MIN, Q, vedushchie_okna={'a15'})] == []
    assert [r['okno'] for r in O.zhdut_zrya(c, '', T0 + 5 * MIN, Q, vedushchie_okna={'a2'})] == ['a15']      # другая ведущая — a15 по-прежнему рабочий


def test_obertka_obhoda_ne_zrya_dlya_vedushchej(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z)
    rows, osh = O.zhdut_zrya_obhoda('', T0 + 5 * MIN, {'2': ('algor', 'work:remlab-a15')})
    assert osh is None and rows == []
    rows, osh = O.zhdut_zrya_obhoda('', T0 + 5 * MIN, {'2': ('algor', 'work:remlab-a2')})
    assert [r['okno'] for r in rows] == ['a15']


def test_main_peredayot_vedushchih_v_zrya_v_obeih_vetkah():
    import inspect
    tx = inspect.getsource(O.main)
    assert tx.count('zhdut_zrya_obhoda(hod_tekst, teper, ved)') == 2      # сухая проба и основной круг: без ved ведущие снова попали бы в ❗
