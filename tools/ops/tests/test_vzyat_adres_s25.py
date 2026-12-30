"""Z180-ochered-s25 (c2 ❗ 23:31, директор): «для aN» в начале текста задачи — её получает только адресат N, пока адрес действует (адресат не освобождал, задача не снята).
Раньше это проверял только `vzyat`; `vzyat_z` (общий пул) и круг выдачи отдавали «для d1» чужим окнам (q85–q92). Теперь один источник правила — `Q.chuzhoj_adres`: vzyat, vzyat_z, `otkrytye` пула
(`tolko_okno` → расчёт даёт задачу только адресату, иначе она остаётся готовой, отказ «для aN, ждёт адресата») и vydacha_kruga (строка окна с причиной). Базы — только временные."""
import datetime as _dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 100000
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def _t(chas, minuta):
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')


def baza(*zadachi, napr=1):
    c = Q.otkryt()
    for i, z in enumerate(zadachi):
        z, _, tekst = z.partition('|')
        Q.dobavit(c, z, napr, kto='a5', prioritet=1, tekst=tekst, teper=T0 + i)
    return c


def sost_z(c):
    return {r['z']: r['sost'] for r in Q.spisok(c)}


# ───── vzyat_z ─────
def test_vzyat_z_chuzhomu_oknu_adresnaya_ne_otdayotsya():
    c = baza('Z301|для d1: пачка')
    assert Q.vzyat_z(c, 'a4', 'Z301', teper=T0 + 10) is None
    assert sost_z(c) == {'Z301': 'gotova'} and Q.spisok(c)[0]['ispolnitel'] is None
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE z='Z301' AND dejstvie='vzyata'").fetchone()[0] == 0      # ни события, ни метки у чужого окна


@pytest.mark.parametrize('tekst', ['для d1: пачка', 'Бриф для D1 — разобрать', '  для remlab-d1 разобрать'])
def test_vzyat_z_adresat_beryot(tekst):
    c = baza(f'Z301|{tekst}')
    r = Q.vzyat_z(c, 'd1', 'Z301', teper=T0 + 10)
    assert r and r['z'] == 'Z301' and r['ispolnitel'] == 'd1' and sost_z(c) == {'Z301': 'vzyata'}


def test_vzyat_z_adresat_zanyat_zadacha_ostayotsya_gotovoj():
    c = baza('Z300|своя работа', 'Z301|для d1: пачка')
    assert Q.vzyat(c, 'd1', napr=1, teper=T0 + 5)['z'] == 'Z300'      # у адресата активная Z300
    assert Q.vzyat_z(c, 'a4', 'Z301', teper=T0 + 10) is None      # чужому — нет
    with pytest.raises(Q.UzheVzyataError):
        Q.vzyat_z(c, 'd1', 'Z301', teper=T0 + 11)      # самому адресату вторую нельзя, как всегда
    assert sost_z(c)['Z301'] == 'gotova'


def test_vzyat_z_adres_snyat_kogda_adresat_osvobodil_chuzhoe_beryot():
    c = baza('Z301|для d1: пачка')
    assert Q.vzyat(c, 'd1', napr=1, teper=T0 + 5)['z'] == 'Z301'
    Q.osvobodit(c, 'Z301', 'd1', 'не моя', teper=T0 + 6)
    r = Q.vzyat_z(c, 'a4', 'Z301', teper=T0 + 20)
    assert r and r['ispolnitel'] == 'a4'


def test_vzyat_z_dlya_v_seredine_adresom_ne_sluzhit():
    c = baza('Z301|разобрать пачку для d1')
    assert Q.vzyat_z(c, 'a4', 'Z301', teper=T0 + 10)['z'] == 'Z301'


def test_vzyat_z_obychnaya_zadacha_chuzhomu_oknu_kak_ranshe():
    c = baza('Z301|пачка')
    assert Q.vzyat_z(c, 'a4', 'Z301', teper=T0 + 10)['ispolnitel'] == 'a4'


def test_vzyat_z_adres_s_suffiksom_okna():
    c = baza('Z301|для a5w1: пачка')
    assert Q.vzyat_z(c, 'a5w2', 'Z301', teper=T0 + 10) is None
    assert Q.vzyat_z(c, 'a5w1', 'Z301', teper=T0 + 11)['ispolnitel'] == 'a5w1'


def test_chuzhoj_adres_razbor():
    c = baza('Z301|для d1: пачка', 'Z302|обычная')
    r1, r2 = (c.execute('SELECT * FROM zadachi WHERE z=?', (z,)).fetchone() for z in ('Z301', 'Z302'))      # sqlite3.Row, как в vzyat
    assert Q.chuzhoj_adres(c, r1, 'a4') == 'd1' and Q.chuzhoj_adres(c, r1, 'd1') is None and Q.chuzhoj_adres(c, r1, 'D1') is None
    assert Q.chuzhoj_adres(c, r2, 'a4') is None
    assert Q.chuzhoj_adres(c, dict(r1), 'a4') == 'd1'      # и словарь


# ───── пул ─────
def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def krug(c, stroki, vkl=('3',), sost=None, teper=None, suho=False, calls=None):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return 0

    return VP.vydacha_pula(stroki, VED7, {}, HOD_TIHIJ, zapusk, {} if sost is None else sost, teper or _t(7, 30), suho=suho, vkl=set(vkl), Q=Q, c=c, konf=KONF, resursy=RES)


def dobavit3(c, *zs):
    for z, _, tekst in (x.partition('|') for x in zs):
        Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=tekst or f'задача {z}')


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


def test_pul_adresnaya_tolko_adresatu_ostalnym_obychnye():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: пачка', 'Z401|обычная')
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))])
    assert vydano(rows) == {'algor work:remlab-a8': 'Z400', 'algor work:remlab-a1': 'Z401'}


def test_pul_adresat_ne_svoboden_chuzhomu_ne_otdayom_stroka_s_prichinoj():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: пачка')
    rows = krug(c, [okno_s(A(1))])      # a8 занят/не простаивает — в списке свободных его нет
    assert vydano(rows) == {} and sost_z(c) == {'Z400': 'gotova'}
    r1 = [r for r in rows if r['okno'] == 'algor work:remlab-a1']
    assert len(r1) == 1 and r1[0]['molch'] and 'для a8, ждёт адресата: Z400' in r1[0]['itog']      # строка на окно остаётся (s21)


def test_pul_adresat_zanyat_aktivnoj_zadachej_zadacha_ostayotsya():
    c = Q.otkryt()
    dobavit3(c, 'Z399|своя', 'Z400|для a8: пачка')
    assert Q.vzyat(c, 'a8', napr=3, teper=int(_t(7, 0)))['z'] == 'Z399'
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))])
    assert vydano(rows) == {} and sost_z(c)['Z400'] == 'gotova'
    assert any('для a8, ждёт адресата: Z400' in r['itog'] for r in rows if r['okno'] == 'algor work:remlab-a1')


def test_pul_adresat_vedushchij_zadacha_ostayotsya_gotovoj():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a2: пачка')      # a2 — ведущий №2
    rows = krug(c, [okno_s(A(1)), okno_s(A(2))])
    assert vydano(rows) == {} and sost_z(c) == {'Z400': 'gotova'}
    assert len([r for r in rows if r['okno'].endswith('a2')]) == 1


def test_pul_chuzhoe_okno_poluchaet_sleduyushchuyu_neadresnuyu_adresnaya_ostayotsya():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: первая', 'Z401|обычная')
    rows = krug(c, [okno_s(A(1))])
    assert vydano(rows) == {'algor work:remlab-a1': 'Z401'} and sost_z(c) == {'Z400': 'gotova', 'Z401': 'vzyata'}


def test_pul_adres_snyat_posle_osvobozhdeniya_adresatom_zadacha_idyot_komu_ugodno():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: пачка')
    Q.vzyat(c, 'a8', napr=3, teper=int(_t(7, 0)))
    Q.osvobodit(c, 'Z400', 'a8', 'не моя', teper=int(_t(7, 5)))
    rows = krug(c, [okno_s(A(1))], teper=_t(7, 30))
    assert vydano(rows) == {'algor work:remlab-a1': 'Z400'}


def test_pul_otkrytye_tolko_okno():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: пачка', 'Z401|обычная')
    r = {x['z']: x['tolko_okno'] for x in VP.otkrytye(c)}
    assert r == {'Z400': 'a8', 'Z401': None}


def test_raspredelit_otkaz_dlya_adresata_ostayotsya_gotovoj():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: пачка')
    plan = R.raspredelit(VP.otkrytye(c), [okno_s(A(1))], VED7, RES, KONF)
    assert plan['naznacheniya'] == [] and ('Z400', 'для a8, ждёт адресата') in plan['otkazy']


# ───── круг выдачи (без пула) ─────
KARTA = {('algor', 'a1'): dict(rol='rabochij', napr='3'), ('algor', 'a8'): dict(rol='rabochij', napr='3')}


def kruga(c, stroki, vkl=('3',), suho=False, calls=None, sost=None):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return 0

    return O.vydacha_kruga(stroki, VED7, {}, HOD_TIHIJ, zapusk, {} if sost is None else sost, _t(7, 30), suho=suho, vkl=set(vkl), Q=Q, c=c, karta=KARTA)


def test_krug_adresnaya_chuzhomu_oknu_stroka_s_prichinoj_ne_vydayom():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: пачка')
    calls = []
    rows = kruga(c, [okno_s(A(1))], calls=calls)
    assert len(rows) == 1 and rows[0]['z'] is None and rows[0]['itog'] == 'не выдаю: для a8, ждёт адресата: Z400' and rows[0]['molch'] and not calls and sost_z(c) == {'Z400': 'gotova'}


def test_krug_suho_ne_vydal_by_chuzhomu():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: пачка')
    rows = kruga(c, [okno_s(A(1))], suho=True)
    assert rows[0]['z'] is None and 'ждёт адресата' in rows[0]['itog'] and not rows[0]['itog'].startswith('сухо: выдал бы')
    rows = kruga(c, [okno_s(A(1))], vkl=(), suho=True)      # направление не включено — тоже не обещаем
    assert rows[0]['z'] is None and 'ждёт адресата' in rows[0]['itog']


def test_krug_adresat_beryot_a_chuzhomu_sleduyushchaya_neadresnaya():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: первая', 'Z401|обычная')
    rows = kruga(c, [okno_s(A(1))])
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z401'
    rows = kruga(c, [okno_s(A(8))])      # адресату — его адресная, она первая
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z400'


def test_krug_nedostavka_i_adres_vmeste_prichiny_cherez_tochku():
    c = Q.otkryt()
    dobavit3(c, 'Z400|для a8: первая', 'Z401|обычная')
    sost = {'par algor work:remlab-a1 Z401': _t(7, 29)}      # Z401 в запрете пары, Z400 чужая
    rows = kruga(c, [okno_s(A(1))], sost=sost)
    assert rows[0]['itog'] == 'не выдаю: для a8, ждёт адресата: Z400 · все готовые задачи направления в запрете пары окно+Z (недоставка < 15 мин назад)'


def test_hvost_prichiny_pro_adresnye_ne_pishetsya_samomu_adresatu():
    adr = [("Z400", "a8"), ("Z401", "a9")]
    assert VP._ozhidayut_adresata(Q, okno_s(A(8)), adr) == " · для a9, ждёт адресата: Z401"
    assert VP._ozhidayut_adresata(Q, okno_s(A(1)), adr) == " · для a8, ждёт адресата: Z400; для a9, ждёт адресата: Z401"
    assert VP._ozhidayut_adresata(Q, okno_s(A(1)), []) == ""
