"""Z180-ochered-s29 (директор 02:56, r14): готовая/освобождённая/возвращённая Z с ВНЕШНИМ сроком в будущем не выдаётся до срока: ни vzyat, ни vzyat_z, ни пулу (otkrytye), ни кругу выдачи.
Срок — только из причины последнего освобождения/возврата и последней пометки «жду» (стенд…, «до|после ЧЧ:ММ»); поле --srok и «до ЧЧ:ММ» в тексте брифа в блок не входят. Строка окну — «ждёт срок ЧЧ:ММ: Z…».
Настоящая очередь (SQLite во временной папке); живая не трогается."""
import datetime
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

LON = ZoneInfo('Europe/London')
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
HOD_TIHIJ = '[03:05] c2 → директору: готово\n'
A = lambda i: f'work:remlab-a{i}'  # noqa: E731
KARTA = {('algor', 'a1'): dict(rol='rabochij', napr='3'), ('algor', 'a8'): dict(rol='rabochij', napr='3')}


def tt(chas, minuta, dney=0):
    """Время ЧЧ:ММ (Лондон) 30.12.2026 + dney."""
    return int((datetime.datetime(2026, 12, 30, chas, minuta, tzinfo=LON) + datetime.timedelta(days=dney)).timestamp())


T0 = tt(3, 0)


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


def dob(c, z, napr=3, prioritet=3, tekst='бриф', srok=''):
    Q.dobavit(c, z, napr, kto='c2', prioritet=prioritet, tekst=tekst, srok=srok, teper=T0 - 3600)


def osvob(c, z, prichina, t=T0, zhdet='', napr=3, prioritet=3, kto='a8'):
    """Задача взята окном, (опционально) помечена «жду», освобождена с причиной — снова готова."""
    dob(c, z, napr, prioritet)
    assert Q.vzyat_z(c, kto, z, teper=t - 120)['z'] == z
    if zhdet:
        Q.zhdet(c, z, kto, zhdet, teper=t - 60)
    Q.osvobodit(c, z, 'obhod', prichina, teper=t)


def row(c, z):
    return c.execute('SELECT * FROM zadachi WHERE z=?', (z,)).fetchone()


def sost(c):
    return {r['z']: r['sost'] for r in Q.spisok(c)}


# ───── zhdet_srok: разбор ─────
def test_srok_do_chhmm_iz_prichiny_osvobozhdeniya(c):
    osvob(c, 'Z900', 'стенд погашен до 05:15')
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0 + 600) == '05:15'


def test_srok_posle_chhmm(c):
    osvob(c, 'Z900', 'после 05:20: нужен живой стенд')
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0 + 600) == '05:20'


def test_srok_istyok_zadacha_kak_obychno(c):
    osvob(c, 'Z900', 'стенд погашен до 05:15')
    assert Q.zhdet_srok(c, row(c, 'Z900'), tt(5, 14)) == '05:15'
    assert Q.zhdet_srok(c, row(c, 'Z900'), tt(5, 15)) is None      # срок наступил (не позже 05:15 включительно)
    assert Q.zhdet_srok(c, row(c, 'Z900'), tt(6, 0)) is None


def test_srok_cherez_polnoch(c):
    osvob(c, 'Z900', 'стенд до 00:30', t=tt(23, 50))
    assert Q.zhdet_srok(c, row(c, 'Z900'), tt(23, 55)) == '00:30'
    assert Q.zhdet_srok(c, row(c, 'Z900'), tt(0, 29, 1)) == '00:30'
    assert Q.zhdet_srok(c, row(c, 'Z900'), tt(0, 31, 1)) is None


def test_srok_dva_sroka_beryotsya_pozdnij(c):
    osvob(c, 'Z900', 'стенд до 05:15, после 05:40 лист')
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0 + 600) == '05:40'


def test_prichina_bez_vneshnego_priznaka_ne_blokiruet_chhmm_kak_dedlajn(c):
    osvob(c, 'Z900', 'доделай до 05:15 правки по CR')      # обычный дедлайн правки, не ожидание
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0 + 600) is None


def test_prichina_bez_sroka_ne_blokiruet(c):
    osvob(c, 'Z900', 'нужен стенд')
    osvob(c, 'Z901', 'окно упало', kto='a9')
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0 + 600) is None and Q.zhdet_srok(c, row(c, 'Z901'), T0 + 600) is None


@pytest.mark.parametrize('prichina', ['стенд до 25:99', 'стенд после 24:00', 'стенд до 12:75'])
def test_oshibka_razbora_sroka_ne_derzhit_zadachu(c, prichina):
    osvob(c, 'Z900', prichina)
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0 + 600) is None


def test_srok_iz_poslednej_pometki_zhdu_esli_osvobodili_bez_prichiny(c):
    osvob(c, 'Z900', 'окно упало', zhdet='стенд погашен до 05:15')
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0 + 600) == '05:15'


def test_pometka_zhdu_proshlogo_vladeniya_ne_dejstvuet(c):
    osvob(c, 'Z900', 'окно упало', zhdet='стенд погашен до 07:00')
    r = row(c, 'Z900')
    assert Q.zhdet_srok(c, r, T0 + 600) == '07:00'
    Q._vzyat_stroku(c, 'a9', r['id'], T0 + 300)      # внутренняя, мимо блока: другое окно взяло (после срока в жизни так бывает)
    Q._log(c, T0 + 300, 'Z900', 3, 'a9', 'vzyata', '')
    Q.osvobodit(c, 'Z900', 'obhod', 'окно упало', teper=T0 + 400)
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0 + 600) is None      # прежняя пометка относилась к прошлому владению


def test_srok_iz_vozvrata_priemshchika(c):
    dob(c, 'Z900')
    Q.vzyat_z(c, 'a8', 'Z900', teper=T0 - 600)
    Q.sdat(c, 'Z900', 'a8', 'SHA abc', teper=T0 - 300)
    Q.vernut(c, 'Z900', 'r13', 'нужен стенд: после 05:20 проверить кадры', teper=T0)
    assert row(c, 'Z900')['sost'] == 'vozvrashchena' and Q.zhdet_srok(c, row(c, 'Z900'), T0 + 60) == '05:20'


def test_vzyatuyu_i_chuzhie_sostoyaniya_ne_smotrim(c):
    dob(c, 'Z900')
    Q.vzyat_z(c, 'a8', 'Z900', teper=T0)
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0 + 60) is None


def test_vzyataya_s_pometkoj_zhdu_ne_schitaetsya_zhdushchej_srok(c):
    dob(c, 'Z900')
    Q.vzyat_z(c, 'a8', 'Z900', teper=T0)
    Q.zhdet(c, 'Z900', 'a8', 'стенд погашен до 05:15', teper=T0 + 30)      # у окна, не готовая: срок для выдачи не нужен
    assert row(c, 'Z900')['sost'] == 'vzyata' and Q.zhdet_srok(c, row(c, 'Z900'), T0 + 60) is None
    assert Q.zadachi_zhdut_srok(c, T0 + 60) == []


def test_pole_srok_i_tekst_do_chhmm_ne_blokiruyut(c):
    dob(c, 'Z900', tekst='стенд нужен; сдать до 05:15', srok='05:15')
    assert Q.zhdet_srok(c, row(c, 'Z900'), T0) is None
    assert Q.vzyat(c, 'a8', napr=3, teper=T0)['z'] == 'Z900'


def test_zadachi_zhdut_srok_spisok(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    osvob(c, 'Z901', 'окно упало', kto='a9')
    dob(c, 'Z902')
    assert Q.zadachi_zhdut_srok(c, T0 + 60) == [('Z900', 3, '05:15')]
    assert Q.zadachi_zhdut_srok(c, tt(5, 16)) == []


# ───── vzyat / vzyat_z ─────
def test_vzyat_propuskaet_zhdushchuyu_srok_beryot_sleduyushchuyu(c):
    osvob(c, 'Z900', 'стенд до 05:15', prioritet=1)
    dob(c, 'Z901', prioritet=3)
    assert Q.vzyat(c, 'a5', napr=3, teper=T0 + 60)['z'] == 'Z901'
    assert sost(c)['Z900'] == 'gotova'


def test_vzyat_tolko_zhdushchaya_srok_nichego_ne_beryot(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    assert Q.vzyat(c, 'a5', napr=3, teper=T0 + 60) is None
    assert sost(c) == {'Z900': 'gotova'}
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE z='Z900' AND dejstvie='vzyata'").fetchone()[0] == 1      # только прежнее владение a8


def test_vzyat_posle_sroka_kak_obychno(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    assert Q.vzyat(c, 'a5', napr=3, teper=tt(5, 15))['z'] == 'Z900'


def test_vzyat_z_zhdushchaya_srok_ostayotsya_gotovoj(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    n = c.execute("SELECT COUNT(*) FROM sobytiya").fetchone()[0]
    assert Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 60) is None
    assert sost(c) == {'Z900': 'gotova'} and c.execute("SELECT COUNT(*) FROM sobytiya").fetchone()[0] == n and row(c, 'Z900')['ispolnitel'] is None


def test_vzyat_z_posle_sroka_beryot(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    assert Q.vzyat_z(c, 'a5', 'Z900', teper=tt(5, 16))['z'] == 'Z900'


def test_vzyat_z_vernuvshayasya_zhdushchaya_srok(c):
    dob(c, 'Z900')
    Q.vzyat_z(c, 'a8', 'Z900', teper=T0 - 600)
    Q.sdat(c, 'Z900', 'a8', 'SHA abc', teper=T0 - 300)
    Q.vernut(c, 'Z900', 'r13', 'нужен стенд до 05:15', teper=T0)
    assert Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 60) is None and Q.vzyat(c, 'a5', napr=3, teper=T0 + 60) is None
    assert Q.vzyat(c, 'a5', napr=3, teper=tt(5, 16))['z'] == 'Z900'


# ───── пул ─────
def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def krug(c, stroki, teper, vkl=('3',), suho=False):
    calls = []

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return 0

    return VP.vydacha_pula(stroki, VED7, {}, HOD_TIHIJ, zapusk, {}, teper, suho=suho, vkl=set(vkl), Q=Q, c=c, konf=KONF, resursy=RES)


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


def test_pul_otkrytye_ne_vklyuchaet_zhdushchuyu_srok(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    dob(c, 'Z901')
    assert [x['z'] for x in VP.otkrytye(c, teper=T0 + 60)] == ['Z901']
    assert sorted(x['z'] for x in VP.otkrytye(c, teper=tt(5, 16))) == ['Z900', 'Z901']


def test_pul_ne_vydayot_do_sroka_stroka_s_prichinoj(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    rows = krug(c, [okno_s(A(1))], T0 + 600)
    assert vydano(rows) == {} and sost(c) == {'Z900': 'gotova'}
    r1 = [r for r in rows if r['okno'] == 'algor work:remlab-a1']
    assert len(r1) == 1 and r1[0]['molch'] and 'ждёт срок 05:15: Z900' in r1[0]['itog']


def test_pul_drugoe_okno_beryot_obychnuyu_zhdushchaya_ostayotsya(c):
    osvob(c, 'Z900', 'стенд до 05:15', prioritet=1)
    dob(c, 'Z901')
    rows = krug(c, [okno_s(A(1))], T0 + 600)
    assert vydano(rows) == {'algor work:remlab-a1': 'Z901'} and sost(c)['Z900'] == 'gotova'


def test_pul_posle_sroka_vydayot(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    rows = krug(c, [okno_s(A(1))], tt(5, 20))
    assert vydano(rows) == {'algor work:remlab-a1': 'Z900'}


def test_pul_zhdushchaya_ne_sozdayot_prosbu_o_novom_okne(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    plan = R.raspredelit(VP.otkrytye(c, teper=T0 + 60), [], VED7, RES, KONF)
    assert plan['naznacheniya'] == [] and plan['prosba'] == []


def test_hvost_prichiny_pro_srok_tolko_svoego_napravleniya():
    zh = [('Z900', 3, '05:15'), ('Z901', 4, '05:20')]
    assert VP._ozhidayut_srok(Q, okno_s(A(1)), zh) == ' · ждёт срок 05:15: Z900'
    assert VP._ozhidayut_srok(Q, okno_s(A(1), n='5'), zh) == ''
    assert VP._ozhidayut_srok(Q, okno_s(A(1)), []) == ''
    pyat = [(f'Z90{i}', 3, '05:15') for i in range(5)]
    assert VP._ozhidayut_srok(Q, okno_s(A(1)), pyat) == ' · ждёт срок 05:15: Z900; ждёт срок 05:15: Z901; ждёт срок 05:15: Z902; ждёт срок 05:15: Z903 …'


# ───── круг выдачи (без пула) ─────
def kruga(c, stroki, teper, vkl=('3',), suho=False, sost_=None):
    calls = []

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return 0

    return O.vydacha_kruga(stroki, VED7, {}, HOD_TIHIJ, zapusk, {} if sost_ is None else sost_, teper, suho=suho, vkl=set(vkl), Q=Q, c=c, karta=KARTA), calls


def test_krug_ne_vydayot_zhdushchuyu_srok(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    rows, calls = kruga(c, [okno_s(A(1))], T0 + 600)
    assert len(rows) == 1 and rows[0]['z'] is None and rows[0]['itog'] == 'не выдаю: ждёт срок 05:15: Z900' and rows[0]['molch'] and not calls and sost(c) == {'Z900': 'gotova'}
    assert rows[0]['pusta'] is False


def test_krug_suho_ne_vydal_by(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    rows, _ = kruga(c, [okno_s(A(1))], T0 + 600, suho=True)
    assert rows[0]['z'] is None and 'ждёт срок 05:15: Z900' in rows[0]['itog'] and not rows[0]['itog'].startswith('сухо: выдал бы')


def test_krug_beryot_sleduyushchuyu_neozhidayushchuyu(c):
    osvob(c, 'Z900', 'стенд до 05:15', prioritet=1)
    dob(c, 'Z901')
    rows, _ = kruga(c, [okno_s(A(1))], T0 + 600)
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z901'


def test_krug_posle_sroka_vydayot(c):
    osvob(c, 'Z900', 'стенд до 05:15')
    rows, _ = kruga(c, [okno_s(A(1))], tt(5, 20))
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z900'


def test_krug_srok_i_nedostavka_vmeste_prichiny_cherez_tochku(c):
    osvob(c, 'Z900', 'стенд до 05:15', prioritet=1)
    dob(c, 'Z901')
    rows, _ = kruga(c, [okno_s(A(1))], T0 + 600, sost_={'par algor work:remlab-a1 Z901': T0 + 590})
    assert rows[0]['itog'] == 'не выдаю: ждёт срок 05:15: Z900 · все готовые задачи направления в запрете пары окно+Z (недоставка < 15 мин назад)'
