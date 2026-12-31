"""Z180-ochered-s37 (a16; директор 05:50): окно простаивает ≥ 10 мин (s44: было 15) с ВЗЯТОЙ задачей без «жду» → один пинок «сделай / sdat / osvobodit»; 30 мин после пинка без ответа
(sdana / osvobozhdena / vzyata / priemka-verdikt) и без работы → obhod освобождает задачу сам («простой с задачей»), активную проверку приёмки закрывает.
Настоящая очередь (SQLite во временной папке), настоящий prostoj_s_zadachej; панели окон, ХОД и отправка — подставные. Живая очередь и ~/.local не трогаются."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

VED = {'1': ('router', 'рабочие:r13'), '3': ('common', 'common:remlab-c2')}
T0 = 1_800_000_000      # взяли задачу; всё остальное — от него в минутах


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    return tmp_path


def okno_s(imya='a1', vid='prostoj', minuty=20, mashina='algor'):
    return dict(mashina=mashina, okno=f'work:remlab-{imya}', vid=vid, minuty=minuty, last='', z='Z177', napravlenie='1', vedN='1')


def vzyata(c, z='Z500', okno='a1', napr=1, t=T0):
    Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=f'задача {z}')
    return Q.vzyat_z(c, okno, z, teper=t)


class Otpravka:
    def __init__(self, rc=0):
        self.rc, self.vyzovy = rc, []

    def __call__(self, mashina, cmd, vhod):
        self.vyzovy.append((mashina, cmd))
        return self.rc


def krug(c, minuty=20, mi=None, sost=None, zapusk=None, suho=False, ved=VED, propusk=(), stroki=None):
    """mi — сколько минут прошло от T0; minuty — простой окна на экране."""
    sost = {} if sost is None else sost
    zapusk = Otpravka() if zapusk is None else zapusk
    teper = T0 + (minuty if mi is None else mi) * 60
    stroki = [okno_s(minuty=minuty)] if stroki is None else stroki
    rows = O.prostoj_s_zadachej(stroki, ved, teper, Q, c, sost, zapusk=zapusk, suho=suho, propusk=propusk)
    return rows, sost, zapusk


def sostoyanie(c, z):
    return dict(c.execute('SELECT sost, ispolnitel FROM zadachi WHERE z=?', (z,)).fetchone())


def test_10_minut_prostoya_s_vzyatoj_pinok_okny_s_z_i_tremya_vyhodami(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, minuty=10)
    assert [(r['okno'], r['z'], r['itog']) for r in rows] == [('a1', ['Z500'], 'пинок отправлен')]
    assert len(zap.vyzovy) == 1 and zap.vyzovy[0][0] == 'algor'
    cmd = zap.vyzovy[0][1]
    assert 'work:remlab-a1' in cmd and 'Z500' in cmd and 'sdat Z500 --kto a1' in cmd and 'osvobodit Z500 --kto a1' in cmd and 'zhdet Z500 --kto a1' in cmd
    assert sost['psz a1']['t'] == T0 + 10 * 60 and sost['pszt a1'] == T0 + 10 * 60
    assert sostoyanie(c, 'Z500')['sost'] == 'vzyata'


def test_tolko_chto_vydannaya_zadacha_prostoem_ne_schitaetsya(mir):
    c = Q.otkryt()
    vzyata(c, t=T0 + 40 * 60)      # окно стоит 45 мин, но задачу получило 5 мин назад
    rows, sost, zap = krug(c, minuty=45, mi=45)
    assert rows == [] and zap.vyzovy == [] and sost == {}
    rows, sost, zap = krug(c, minuty=55, mi=55)      # 15 мин с задачей — пинок (порог 10)
    assert rows[0]['itog'] == 'пинок отправлен'


def test_shag_zadachi_sdvigaet_otschet_prostoya(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.shag(c, 'Z500', 'a1', 'делаю', teper=T0 + 30 * 60)
    rows, sost, zap = krug(c, minuty=40, mi=38)      # последний шаг 8 мин назад
    assert rows == [] and zap.vyzovy == []
    rows, sost, zap = krug(c, minuty=45, mi=45)      # 15 мин от шага
    assert rows[0]['itog'] == 'пинок отправлен'


def test_9_minut_prostoya_ne_trogaem(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, minuty=9)
    assert rows == [] and zap.vyzovy == [] and sost == {}


def test_zhdu_okno_ne_trogaem_ni_pinka_ni_osvobozhdeniya(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'жду ключ владельца', teper=T0 + 60)
    rows, sost, zap = krug(c, minuty=20)
    assert rows == [] and zap.vyzovy == [] and sost == {}
    rows, sost, zap = krug(c, minuty=90, sost={})
    assert rows == [] and zap.vyzovy == [] and sostoyanie(c, 'Z500')['sost'] == 'vzyata'


def test_okno_bez_vzyatoj_ne_trogaem(mir):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 1, kto='c2', prioritet=5, tekst='x')
    rows, sost, zap = krug(c, minuty=40)
    assert rows == [] and zap.vyzovy == []


@pytest.mark.parametrize('vid', ['zanyat', 'vstavka', 'dialog', 'zakryt', 'zhdet', 'mesto'])
def test_okno_ne_v_prostoe_ne_trogaem(mir, vid):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, stroki=[okno_s(vid=vid, minuty=40)])
    assert rows == [] and zap.vyzovy == []


def test_vedushchemu_i_mashine_iz_propusk_ne_pishem(mir):
    c = Q.otkryt()
    vzyata(c, okno='r13')
    rows, _s, zap = krug(c, stroki=[dict(okno_s(imya='r13', minuty=40), okno='рабочие:r13', mashina='router')])
    assert rows == [] and zap.vyzovy == []
    vzyata(c, z='Z501', okno='a2')
    rows, sost, zap = krug(c, stroki=[okno_s(imya='a2', minuty=40)], propusk=('algor',))
    assert rows == [] and zap.vyzovy == [] and sost == {}


def test_povtornyj_pinok_ne_chashche_pinok_min_i_osvobozhdeniya_do_30_minut_net(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)      # пинок на 10-й минуте
    zap = Otpravka()
    rows, sost, zap = krug(c, minuty=20, mi=20, sost=sost, zapusk=zap)
    assert zap.vyzovy == [] and 'ждём ответа' in rows[0]['itog']
    rows, sost, zap = krug(c, minuty=44, mi=10 + 29, sost=sost, zapusk=zap)      # 29 мин после пинка
    assert zap.vyzovy == [] and not rows[0]['osvobozhdeno'] and sostoyanie(c, 'Z500')['sost'] == 'vzyata'


def test_rovno_30_minut_posle_pinka_bez_otveta_osvobozhdaet_kodom(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    rows, sost, zap = krug(c, minuty=45, mi=10 + 30, sost=sost)
    assert rows[0]['osvobozhdeno'] and zap.vyzovy == []
    assert sostoyanie(c, 'Z500') == {'sost': 'gotova', 'ispolnitel': None}
    ev = [dict(e) for e in c.execute("SELECT kto, dejstvie, tekst FROM sobytiya WHERE z='Z500' AND dejstvie='osvobozhdena'")]
    assert len(ev) == 1 and ev[0]['kto'] == 'obhod' and 'простой с задачей' in ev[0]['tekst'] and 'была у a1' in ev[0]['tekst']
    assert 'psz a1' not in sost and 'psz a1' not in sost and rows[0]['hod'].startswith('❗ окно a1')
    assert 'Z500' in rows[0]['hod'] and 'простой с задачей' in rows[0]['hod']


@pytest.mark.parametrize('dejstvie', ['sdana', 'osvobozhdena', 'vzyata', 'priemka-verdikt'])
def test_otvet_okna_posle_pinka_ne_osvobozhdaem(mir, dejstvie):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    Q._log(c, T0 + 20 * 60, 'Z999', 1, 'remlab-a1' if dejstvie == 'sdana' else 'a1', dejstvie, 'ответ окна')
    c.commit()
    rows, sost, zap = krug(c, minuty=45, mi=10 + 31, sost=sost)
    assert not rows[0]['osvobozhdeno'] and sostoyanie(c, 'Z500')['sost'] == 'vzyata'
    assert 'psz a1' not in sost


def test_otvet_do_pinka_ili_chuzhogo_okna_ne_schitaetsya(mir):
    c = Q.otkryt()
    vzyata(c)
    Q._log(c, T0 + 5 * 60, 'Z998', 1, 'a1', 'sdana', 'до пинка')
    Q._log(c, T0 + 20 * 60, 'Z999', 1, 'a2', 'sdana', 'чужое окно')
    c.commit()
    sost = {}
    krug(c, minuty=10, sost=sost)
    rows, sost, zap = krug(c, minuty=45, mi=10 + 30, sost=sost)
    assert rows[0]['osvobozhdeno'] and sostoyanie(c, 'Z500')['sost'] == 'gotova'


def test_okno_rabotalo_posle_pinka_ne_osvobozhdaem(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    rows, sost, zap = krug(c, minuty=3, mi=10 + 35, sost=sost)      # экран двигался: «done» 3 мин назад
    assert rows == [] and sostoyanie(c, 'Z500')['sost'] == 'vzyata' and 'psz a1' not in sost


def test_okno_rabotalo_posle_pinka_i_snova_vstalo_ne_osvobozhdaem_i_otschet_s_nulya(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)      # пинок на 10-й минуте
    rows, sost, zap = krug(c, minuty=16, mi=10 + 31, sost=sost)      # окно работало после пинка и стоит снова 16 мин — «done» моложе пинка
    assert rows[0]['itog'] == 'окно ответило после пинка' and not rows[0]['osvobozhdeno'] and zap.vyzovy == []
    assert sostoyanie(c, 'Z500')['sost'] == 'vzyata' and 'psz a1' not in sost


def test_pinok_ne_dostavlen_osvobozhdeniya_bez_pinka_net(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    rows, sost, _z = krug(c, minuty=10, sost=sost, zapusk=Otpravka(rc=4))
    assert rows[0]['itog'] == 'не дошло (код 4)' and 'psz a1' not in sost and 'pszt a1' not in sost
    rows, sost, zap = krug(c, minuty=60, mi=60, sost=sost, zapusk=Otpravka(rc=4))
    assert not rows[0]['osvobozhdeno'] and sostoyanie(c, 'Z500')['sost'] == 'vzyata'


def test_posle_osvobozhdeniya_novaya_zadacha_novyj_pinok_ne_chashche_pinok_min(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    krug(c, minuty=45, mi=45, sost=sost)      # освобождена
    vzyata(c, z='Z501', t=T0 + 46 * 60)
    zap = Otpravka()
    rows, sost, zap = krug(c, minuty=50, mi=70, sost=sost, zapusk=zap)      # Z501 у окна 24 мин; с прошлого пинка 60 мин ≥ PINOK_MIN → можно
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 1
    rows, sost2, zap = krug(c, minuty=50, mi=70, sost={'pszt a1': T0 + 60 * 60}, zapusk=Otpravka())      # пинок 10 мин назад → рано
    assert rows[0]['itog'].startswith('пинали меньше') and zap.vyzovy == []


def test_aktivnaya_priemka_okna_tozhe_vzyataya_pinok_i_zakrytie_proverki(mir):
    c = Q.otkryt()
    vzyata(c, z='Z600', okno='a9', t=T0 - 300)
    Q.sdat(c, 'Z600', 'a9', 'сделано', teper=T0 - 60)
    x = Q.vzyat_priemku(c, 'a1', teper=T0)
    assert x and x['z'] == 'Z600' and [p['z'] for p in Q.priemka_aktivnye(c)] == ['Z600']
    sost = {}
    rows, sost, zap = krug(c, minuty=10, sost=sost)
    assert rows[0]['z'] == ['Z600'] and rows[0]['itog'] == 'пинок отправлен'
    rows, sost, zap = krug(c, minuty=45, mi=10 + 30, sost=sost)
    assert rows[0]['osvobozhdeno'] and 'проверка закрыта' in rows[0]['itog']
    assert Q.priemka_aktivnye(c) == []
    assert c.execute("SELECT status FROM priemka_proverka WHERE z='Z600'").fetchone()['status'] == 'perenaznachena'
    assert sostoyanie(c, 'Z600')['sost'] == 'na_priemke'      # сдача автора остаётся на приёмке: версия снова свободна другому окну
    assert c.execute("SELECT 1 FROM sobytiya WHERE z='Z600' AND dejstvie='priemka-perenaznachena' AND tekst LIKE '%простой с задачей%'").fetchone()


def test_vzyata_i_priemka_okna_osvobozhdayutsya_obe(mir):
    c = Q.otkryt()
    vzyata(c, z='Z600', okno='a9', t=T0 - 300)
    Q.sdat(c, 'Z600', 'a9', 'сделано', teper=T0 - 60)
    Q.vzyat_priemku(c, 'a1', teper=T0)
    vzyata(c, z='Z500', okno='a1', t=T0)
    sost = {}
    rows, sost, zap = krug(c, minuty=10, sost=sost)
    assert sorted(rows[0]['z']) == ['Z500', 'Z600'] and len(zap.vyzovy) == 1      # одной строкой на окно
    rows, sost, zap = krug(c, minuty=45, mi=45, sost=sost)
    assert sostoyanie(c, 'Z500')['sost'] == 'gotova' and Q.priemka_aktivnye(c) == []


def test_zhdu_po_odnoj_aktivnaya_ostayotsya_osvobozhdaetsya_tolko_aktivnaya(mir):
    c = Q.otkryt()
    vzyata(c, z='Z500')
    Q.zhdet(c, 'Z500', 'a1', 'жду', teper=T0 + 30)
    vzyata(c, z='Z501', t=T0 + 40)
    sost = {}
    krug(c, minuty=16, sost=sost)
    rows, sost, zap = krug(c, minuty=46, mi=46, sost=sost)
    assert sostoyanie(c, 'Z501')['sost'] == 'gotova' and sostoyanie(c, 'Z500')['sost'] == 'vzyata'


def test_zhdu_posle_pinka_osvobozhdeniya_net(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    Q.zhdet(c, 'Z500', 'a1', 'ответ окна: жду', teper=T0 + 20 * 60)      # окно ответило пометкой «жду» — взятая больше не «взятая»
    rows, sost, zap = krug(c, minuty=45, mi=45, sost=sost)
    assert rows == [] and sostoyanie(c, 'Z500')['sost'] == 'vzyata' and 'psz a1' not in sost


def test_suho_nichego_ne_pishet_ni_okny_ni_v_ochered_ni_v_sostoyanie(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, minuty=10, suho=True)
    assert rows[0]['itog'] == 'сухо: написал бы окну' and zap.vyzovy == [] and sost == {}
    sost = {'psz a1': dict(t=T0 + 10 * 60, z=[['Z500', 'vzyata']]), 'pszt a1': T0 + 10 * 60}
    rows, sost2, zap = krug(c, minuty=45, mi=45, sost=sost, suho=True)
    assert 'сухо: освободил бы' in rows[0]['itog'] and not rows[0]['osvobozhdeno'] and sost2 == sost
    assert sostoyanie(c, 'Z500')['sost'] == 'vzyata'


def test_okno_ushlo_iz_prostoya_sostoyanie_snimaetsya_okno_ne_vidno_sostoyanie_ostayotsya(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    assert 'psz a1' in sost
    _r, sost, _z = krug(c, stroki=[okno_s(imya='a2', minuty=1)], sost=sost)      # a1 нет в опросе (машина не ответила) — не сбрасываем
    assert 'psz a1' in sost
    _r, sost, _z = krug(c, stroki=[okno_s(vid='zanyat', minuty=None)], sost=sost)      # a1 видно и оно работает — снимаем
    assert 'psz a1' not in sost


def test_sdannaya_zadacha_pinka_ne_poluchaet(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.sdat(c, 'Z500', 'a1', 'готово', teper=T0 + 60)
    rows, sost, zap = krug(c, minuty=40)
    assert rows == [] and zap.vyzovy == []


def test_obertka_i_podklyuchenie_v_main(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, osh = O.prostoj_s_zadachej_obhoda([okno_s()], VED, Otpravka(), {}, T0 + 20 * 60)
    assert osh is None and [r['okno'] for r in rows] == ['a1']
    rows, osh = O.prostoj_s_zadachej_obhoda([okno_s()], VED, None, {}, T0 + 20 * 60, suho=True)
    assert osh is None and rows[0]['itog'].startswith('сухо')
    src = open(os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'obhod_rabochie.py'), encoding='utf-8').read()
    assert src.count('prostoj_s_zadachej_obhoda(') >= 4      # определение + живой круг + две пробы (--bez-pinkov, --vydacha-suho)
    assert src.index('prostoj_s_zadachej_obhoda(stroki, ved, zapusk, sost, teper') < src.index('vydacha_obhoda(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk, zapusk_vyvod=zapusk_vyvod)')      # до выдачи круга


def test_s44_zadacha_vzyata_11_minut_nazad_okno_stoit_12_pinok(mir):
    c = Q.otkryt()
    vzyata(c, t=T0)
    rows, _s, zap = krug(c, minuty=12, mi=11)
    assert [(r['okno'], r['itog']) for r in rows] == [('a1', 'пинок отправлен')] and len(zap.vyzovy) == 1


def test_s44_zadacha_vzyata_8_minut_nazad_okno_stoit_12_pinka_net(mir):
    c = Q.otkryt()
    vzyata(c, t=T0)
    rows, sost, zap = krug(c, minuty=12, mi=8)
    assert rows == [] and zap.vyzovy == [] and sost == {}


def test_s44_granica_10_minut_s_obeih_storon(mir):
    c = Q.otkryt()
    vzyata(c, t=T0)
    rows, sost, zap = krug(c, minuty=20, mi=9.9)      # задача у окна 9,9 мин (594 с) — рано
    assert rows == [] and zap.vyzovy == [] and sost == {}
    rows, sost, zap = krug(c, minuty=9, mi=20)      # окно стоит 9 мин (панель «prostoj 9») — рано
    assert rows == [] and zap.vyzovy == [] and sost == {}
    rows, sost, zap = krug(c, minuty=10, mi=10)      # ровно 10 и 10 — пинок
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 1


def test_s44_porog_po_umolchaniyu_10_a_pinok_min_i_otvet_min_ne_tronuty(mir):
    import inspect
    p = inspect.signature(O.prostoj_s_zadachej).parameters
    assert p['porog'].default == O.PROSTOJ_ZADACHA_MIN == 10
    assert p['otvet'].default == O.PROSTOJ_OTVET_MIN == 30 and p['pinok_min'].default == O.PINOK_MIN == 15


def test_s44_zhdu_na_12_minute_ne_trogaem(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'жду ключ владельца', teper=T0 + 30)
    rows, sost, zap = krug(c, minuty=12, mi=12)
    assert rows == [] and zap.vyzovy == [] and sost == {}


def test_s44_povtornyj_pinok_vse_ravno_ne_chashche_pinok_min_15(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)      # пинок на 10-й минуте; «пинали меньше 15 мин» — про повтор после освобождения, PINOK_MIN не менялся
    Q.osvobodit(c, 'Z500', 'a1', 'сам', teper=T0 + 12 * 60)
    vzyata(c, z='Z501', t=T0 + 12 * 60)
    sost.pop('psz a1', None)
    rows, sost, zap = krug(c, minuty=23, mi=23, sost=sost)      # Z501 у окна 11 мин, но с прошлого пинка только 13 < 15
    assert rows[0]['itog'].startswith('пинали меньше 15') and zap.vyzovy == []


def test_konstanty_porogov():
    assert (O.PROSTOJ_ZADACHA_MIN, O.PROSTOJ_OTVET_MIN, O.PINOK_MIN) == (10, 30, 15)
