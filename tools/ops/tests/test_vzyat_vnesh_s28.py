"""Z180-ochered-s28 (r14): предел взятых на окно (s17, VZYATO_PREDEL_OKNA=3) не считает ВНЕШНЕЕ ожидание — «стенд», «до ЧЧ:ММ» (срок ≥ 30 мин), «слово директора|владельца»,
«ждёт сборку», «влив c1». Настоящая очередь (SQLite во временной папке), живая не трогается."""
import datetime
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402

LON = ZoneInfo('Europe/London')
T0 = int(datetime.datetime(2027, 1, 20, 3, 0, tzinfo=LON).timestamp())      # 03:00 по Лондону, зима
MIN = 60


def v(hhmm, dney=0):
    """Время ЧЧ:ММ (Лондон) в день T0 + dney."""
    h, m = map(int, hhmm.split(':'))
    d = datetime.datetime.fromtimestamp(T0, LON).replace(hour=h, minute=m, second=0, microsecond=0) + datetime.timedelta(days=dney)
    return int(d.timestamp())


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


def zhdet_vzyata(c, z, prichina, kto='a8', napr=3, t=T0):
    gotova(c, z, napr)
    assert Q.vzyat_z(c, kto, z, teper=t)['z'] == z
    Q.zhdet(c, z, kto, prichina, teper=t)


def vzyato(c, kto='a8'):
    return [r['z'] for r in c.execute("SELECT z FROM zadachi WHERE sost='vzyata' AND ispolnitel=? ORDER BY id", (kto,))]


# --- разбор причины: vneshnee_zhdet -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('prichina', ['стенд погашен до 05:15', 'жду стенд', 'ждёт СТЕНД', 'жду слово директора', 'ждёт слова владельца', 'слово владельца по ценам',
                                      'ждёт сборку c1', 'ждет сборку', 'жду влив c1', 'ждёт вливания c1', 'жду влив с1'])
def test_vneshnee_po_slovam(prichina):
    assert Q.vneshnee_zhdet(prichina, T0, T0 + MIN) is True


@pytest.mark.parametrize('prichina', ['', None, '   ', 'жду CI', 'фон, прогон 40%', 'жду приёмку', 'до конца недели', 'жду ответ a1'])
def test_ne_vneshnee_obychnoe_zhdu(prichina):
    assert Q.vneshnee_zhdet(prichina, T0, T0 + MIN) is False


def test_do_chhmm_srok_30_min_vnesh():
    assert Q.vneshnee_zhdet('жду до 05:15', T0, T0 + MIN) is True         # 2 ч 14 мин
    assert Q.vneshnee_zhdet('жду до 03:31', T0, T0) is True                # ровно 31 мин
    assert Q.vneshnee_zhdet('жду до 03:30', T0, T0) is True                # ровно 30 мин — граница включительно


def test_do_chhmm_blizhe_30_min_ne_vnesh():
    assert Q.vneshnee_zhdet('жду до 03:29', T0, T0) is False
    assert Q.vneshnee_zhdet('жду до 03:20', T0, T0 + MIN) is False
    assert Q.vneshnee_zhdet('жду до 03:05', T0, T0) is False


def test_do_chhmm_srok_proshyol_ne_vnesh():
    # помечено в 03:00 «до 05:15»; в 06:00 срок прошёл — задача снова в счёте предела (завтрашнее 05:15 не подставляется)
    assert Q.vneshnee_zhdet('жду до 05:15', T0, v('06:00')) is False


def test_do_chhmm_cherez_polnoch():
    t = v('23:00')
    assert Q.vneshnee_zhdet('жду до 01:00', t, t) is True      # ближайшее 01:00 — завтра, через 2 ч


def test_oshibka_razbora_sroka_vnesh():
    assert Q.vneshnee_zhdet('жду до 25:99', T0, T0) is True
    assert Q.vneshnee_zhdet('жду до 24:00', T0, T0) is True
    assert Q.vneshnee_zhdet('жду до 12:75', T0, T0) is True


def test_do_bez_vremeni_ne_vnesh():
    assert Q.vneshnee_zhdet('жду до утра', T0, T0) is False
    assert Q.vneshnee_zhdet('жду CI до 5', T0, T0) is False
    assert Q.vneshnee_zhdet('ждёт до 05.15', T0, T0) is False      # только ЧЧ:ММ


def test_do_chhmm_bez_vremeni_pometki_beryot_teper():
    assert Q.vneshnee_zhdet('жду до 05:15', None, T0) is True


# --- предел с внешним ожиданием ---------------------------------------------------------------------------------------------------------------

def test_a8_tri_stenda_vzyat_daet_zadachu(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z, 'стенд погашен до 05:15')
    gotova(c, 'Z904')
    assert Q.vzyat(c, 'a8', napr=3, teper=T0 + MIN)['z'] == 'Z904'
    assert vzyato(c) == ['Z901', 'Z902', 'Z903', 'Z904']


def test_tri_zhdushchih_bez_vneshnego_otkaz(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z, 'жду CI')
    gotova(c, 'Z904')
    with pytest.raises(Q.PredelVzyatyhError) as e:
        Q.vzyat(c, 'a8', napr=3, teper=T0 + MIN)
    assert 'у окна уже 3 взятых (из них ждут 3), предел 3' in str(e.value) and 'внешнее' not in str(e.value)
    assert c.execute("SELECT sost FROM zadachi WHERE z='Z904'").fetchone()['sost'] == 'gotova'


def test_do_blizhe_30_min_v_predel_vhodit(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z, 'жду до 03:20')
    gotova(c, 'Z904')
    with pytest.raises(Q.PredelVzyatyhError):
        Q.vzyat(c, 'a8', napr=3, teper=T0 + MIN)


def test_a16_pyat_iz_nih_tri_vneshnih_beryot(c):
    for z, p in (('Z901', 'стенд'), ('Z902', 'жду до 05:15'), ('Z903', 'жду слово директора'), ('Z904', 'жду CI'), ('Z905', 'фон')):
        zhdet_vzyata(c, z, p, kto='a16')
    gotova(c, 'Z906')
    assert Q.vzyat(c, 'a16', napr=3, teper=T0 + MIN)['z'] == 'Z906'


def test_a16_pyat_iz_nih_dva_vneshnih_otkaz_s_dvumya_chislami(c):
    for z, p in (('Z901', 'стенд'), ('Z902', 'жду до 05:15'), ('Z903', 'жду CI'), ('Z904', 'жду CI'), ('Z905', 'фон')):
        zhdet_vzyata(c, z, p, kto='a16')
    gotova(c, 'Z906')
    with pytest.raises(Q.PredelVzyatyhError) as e:
        Q.vzyat(c, 'a16', napr=3, teper=T0 + MIN)
    msg = str(e.value)
    assert 'у окна уже 5 взятых (из них ждут 5' in msg and 'внешнее ожидание 2 в предел не входит' in msg and 'в счёте предела 3' in msg, msg


def test_vzyat_z_tozhe_uchityvaet_vneshnee(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z, 'жду сборку c1' if z != 'Z903' else 'ждёт сборку c1')
    gotova(c, 'Z904')
    assert Q.vzyat_z(c, 'a8', 'Z904', teper=T0 + MIN)['z'] == 'Z904'


def test_vzyat_z_do_chhmm_schitaet_ot_teper_vyzova(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z, 'жду до 05:15', t=T0)
    gotova(c, 'Z904')
    with pytest.raises(Q.PredelVzyatyhError):
        Q.vzyat_z(c, 'a8', 'Z904', teper=v('05:10'))      # срок через 5 мин — в счёте (vzyat_z передаёт своё время, а не часы машины)
    assert Q.vzyat_z(c, 'a8', 'Z904', teper=v('04:00'))['z'] == 'Z904'


def test_vzyat_z_otkaz_bez_vneshnego(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z, 'жду CI')
    gotova(c, 'Z904')
    with pytest.raises(Q.PredelVzyatyhError):
        Q.vzyat_z(c, 'a8', 'Z904', teper=T0 + MIN)


def test_srok_priblizilsya_zadachi_snova_v_predele(c):
    for z in ('Z911', 'Z912', 'Z913'):
        zhdet_vzyata(c, z, 'жду до 05:15', t=T0)
    gotova(c, 'Z914')
    with pytest.raises(Q.PredelVzyatyhError):
        Q.vzyat(c, 'a8', napr=3, teper=v('05:10'))      # до срока 5 мин — снова в счёте предела
    assert Q.vzyat(c, 'a8', napr=3, teper=v('04:00'))['z'] == 'Z914'      # до срока 1 ч 15 мин — внешнее


def test_pometka_snyata_zadacha_ne_vneshnyaya(c):
    for z in ('Z901', 'Z902'):
        zhdet_vzyata(c, z, 'стенд')
    zhdet_vzyata(c, 'Z903', 'жду CI')
    Q.zhdet(c, 'Z903', 'a8', '', teper=T0 + MIN)      # «жду» снято — задача активная
    gotova(c, 'Z904')
    with pytest.raises(Q.UzheVzyataError):      # индекс u_okno_aktivnaya: активная одна
        Q.vzyat(c, 'a8', napr=3, teper=T0 + 2 * MIN)


def test_vremya_pometki_beryotsya_iz_poslednego_zhdet_a_ne_shag(c):
    zhdet_vzyata(c, 'Z901', 'жду до 05:15')
    for z in ('Z902', 'Z903'):
        zhdet_vzyata(c, z, 'жду до 05:15')
    Q.shag(c, 'Z901', 'a8', 'работаю', teper=v('05:20'))      # шаг после срока не должен «перенести» пометку на завтра
    gotova(c, 'Z904')
    with pytest.raises(Q.PredelVzyatyhError):
        Q.vzyat(c, 'a8', napr=3, teper=v('05:30'))


def test_vzyato_okna_prezhnee_ne_izmenilos(c):
    zhdet_vzyata(c, 'Z901', 'стенд')
    zhdet_vzyata(c, 'Z902', 'жду CI')
    assert Q.vzyato_okna(c, 'a8') == [('Z901', True), ('Z902', True)]
    assert Q.vzyato_okna_vnesh(c, 'a8', T0 + MIN) == [('Z901', True, True), ('Z902', True, False)]


def test_priemka_poola_predel_ne_proveryaet_i_v_schet_ne_idet(c):
    for z in ('Z901', 'Z902', 'Z903'):
        zhdet_vzyata(c, z, 'жду CI')
    Q.dobavit(c, 'Z900-priemka', 3, kto=PZ.KTO, prioritet=3, tekst='[приёмка] Z900', teper=T0)
    assert Q.vzyat_z(c, 'a8', 'Z900-priemka', teper=T0 + MIN)['z'] == 'Z900-priemka'
    assert Q.vzyato_okna_vnesh(c, 'a8', T0 + MIN) == [('Z901', True, False), ('Z902', True, False), ('Z903', True, False)]


def test_postoyannye_ne_menyalis():
    assert Q.VZYATO_PREDEL_OKNA == 3 and Q.VNESH_SROK_MIN == 30
