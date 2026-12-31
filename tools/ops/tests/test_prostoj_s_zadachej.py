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
    vzyata(c, t=T0 + 44.5 * 60)      # окно стоит 45 мин, но задачу получило 30 с назад
    rows, sost, zap = krug(c, minuty=45, mi=45)
    assert rows == [] and zap.vyzovy == [] and sost == {}
    rows, sost, zap = krug(c, minuty=55, mi=55)      # 13 мин с задачей — пинок (порог 1)
    assert rows[0]['itog'] == 'пинок отправлен'


def test_shag_zadachi_sdvigaet_otschet_prostoya(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.shag(c, 'Z500', 'a1', 'делаю', teper=T0 + 30 * 60)
    rows, sost, zap = krug(c, minuty=40, mi=30.5)      # последний шаг 30 с назад
    assert rows == [] and zap.vyzovy == []
    rows, sost, zap = krug(c, minuty=45, mi=45)      # 15 мин от шага
    assert rows[0]['itog'] == 'пинок отправлен'


def test_0_minut_prostoya_ne_trogaem(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, minuty=0)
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
    rows, sost, zap = krug(c, minuty=44, mi=10 + 29, sost=sost, zapusk=zap)      # 29 мин после пинка: второй пинок (Z2490, ≥15 мин от первого), освобождения нет
    assert len(zap.vyzovy) == 1 and 'пинок 2' in zap.vyzovy[0][1] and not rows[0]['osvobozhdeno'] and sostoyanie(c, 'Z500')['sost'] == 'vzyata'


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


@pytest.mark.parametrize('dejstvie', ['sdana', 'osvobozhdena', 'zhdet', 'vzyata', 'priemka-verdikt'])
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
    rows, sost, zap = krug(c, minuty=0, mi=10 + 35, sost=sost)      # экран двигался: «done» только что — не простой, не освобождаем
    assert rows == [] and sostoyanie(c, 'Z500')['sost'] == 'vzyata' and 'psz a1' in sost      # s41: состояние пинка держится — действия окна в очереди не было


def test_otvet_tekstom_v_okne_bez_deystviya_v_ocheredi_ne_otvet_osvobozhdaem(mir):
    """Z180-ochered-s41: окно ответило на пинок ТЕКСТОМ (экран двигался, «done» моложе пинка) и снова стоит 16 мин; в очереди ни sdana / osvobozhdena / zhdet / vzyata / verdikt —
    раньше «окно ответило после пинка», состояние снималось и окно пинали по кругу; теперь через 30 мин после пинка задача освобождается."""
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)      # пинок на 10-й минуте
    rows, sost, zap = krug(c, minuty=16, mi=10 + 31, sost=sost)      # экран двигался после пинка (16 мин < 31 мин), действия в очереди нет
    assert rows[0]['osvobozhdeno'] and rows[0]['itog'] != 'окно ответило после пинка' and zap.vyzovy == []
    assert sostoyanie(c, 'Z500') == {'sost': 'gotova', 'ispolnitel': None} and 'psz a1' not in sost


def test_tekst_v_okne_ne_snimaet_sostoyanie_pinka_i_ne_pinaet_snova(mir):
    """Окно ответило текстом и снова встало до конца 30 мин: состояние пинка держится, второго пинка нет, на 30-й минуте — освобождение."""
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    zap = Otpravka()
    rows, sost, zap = krug(c, minuty=16, mi=10 + 20, sost=sost, zapusk=zap)      # ответило текстом, снова стоит; 20 мин после пинка → второй пинок (Z2490), состояние держится
    assert len(zap.vyzovy) == 1 and 'пинок 2' in rows[0]['itog'] and 'psz a1' in sost
    rows, sost, zap = krug(c, minuty=16, mi=10 + 30, sost=sost, zapusk=zap)      # 30-я минута: освобождение; ведущему №1 — одно сообщение
    assert rows[0]['osvobozhdeno'] and len(zap.vyzovy) == 2 and zap.vyzovy[1][0] == 'router'


def test_granitsa_30_minut_bez_zapasa_v_60_sekund(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    t_pinka = sost['psz a1']['t']
    for sek, ozhid in ((30 * 60 - 1, False), (30 * 60, True)):
        zap = Otpravka()
        s2 = {k: (dict(v) if isinstance(v, dict) else v) for k, v in sost.items()}
        rows = O.prostoj_s_zadachej([okno_s(minuty=16)], VED, t_pinka + sek, Q, c, s2, zapusk=zap)
        assert rows[0]['osvobozhdeno'] is ozhid, sek
        if ozhid:
            assert sostoyanie(c, 'Z500')['sost'] == 'gotova'


def test_obertka_lovit_isklyuchenie_obhod_idyot_dalshe(mir, monkeypatch):
    def upalo(*a, **k):
        raise RuntimeError('сломалось')
    monkeypatch.setattr(O, 'prostoj_s_zadachej', upalo)
    rows, osh = O.prostoj_s_zadachej_obhoda([okno_s()], VED, Otpravka(), {}, T0 + 20 * 60)
    assert rows == [] and osh == 'RuntimeError: сломалось'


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
    _r, sost, _z = krug(c, stroki=[okno_s(vid='zanyat', minuty=None)], sost=sost)      # a1 видно и оно работает (ответило текстом), но в очереди действия нет — s41: состояние пинка держим
    assert 'psz a1' in sost
    Q.sdat(c, 'Z500', 'a1', 'готово', teper=T0 + 17 * 60)      # действие в очереди — снимаем
    _r, sost, _z = krug(c, stroki=[okno_s(vid='zanyat', minuty=None)], sost=sost)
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


def test_s44_zadacha_vzyata_30_sekund_nazad_okno_stoit_12_pinka_net(mir):
    c = Q.otkryt()
    vzyata(c, t=T0)
    rows, sost, zap = krug(c, minuty=12, mi=0.5)
    assert rows == [] and zap.vyzovy == [] and sost == {}


def test_s44_granica_1_minuta_s_obeih_storon(mir):
    c = Q.otkryt()
    vzyata(c, t=T0)
    rows, sost, zap = krug(c, minuty=20, mi=0.98)      # задача у окна 59 с — рано
    assert rows == [] and zap.vyzovy == [] and sost == {}
    rows, sost, zap = krug(c, minuty=0, mi=20)      # окно стоит 0 мин (панель «prostoj 0») — рано
    assert rows == [] and zap.vyzovy == [] and sost == {}
    rows, sost, zap = krug(c, minuty=1, mi=1)      # ровно 1 и 1 — пинок
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 1


def test_s44_porog_po_umolchaniyu_1_a_pinok_min_i_otvet_min_ne_tronuty(mir):
    import inspect
    p = inspect.signature(O.prostoj_s_zadachej).parameters
    assert p['porog'].default == O.PROSTOJ_ZADACHA_MIN == 1
    assert p['otvet'].default == O.PROSTOJ_OTVET_MIN == 30 and p['pinok_min'].default == O.PINOK_MIN == 15


def test_s44_zhdu_na_12_minute_ne_trogaem(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'жду ключ владельца', teper=T0 + 30)
    rows, sost, zap = krug(c, minuty=12, mi=12)      # «жду» — не трогаем
    assert rows == [] and zap.vyzovy == [] and sost == {}


def test_s44_povtornyj_pinok_na_to_zhe_sostoyanie_ne_chashche_pinok_min_15(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)      # пинок на 10-й минуте; состояние пинка потеряно (перезапуск), а в очереди перемен нет — то же состояние
    sost.pop('psz a1', None)
    zap = Otpravka()
    rows, sost, zap = krug(c, minuty=23, mi=23, sost=sost, zapusk=zap)      # с прошлого пинка 13 < 15
    assert rows[0]['itog'].startswith('пинали меньше 15') and zap.vyzovy == []
    rows, sost, zap = krug(c, minuty=26, mi=26, sost=sost, zapusk=zap)      # 16 мин — защитный повтор
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 1


def test_z2490_novoe_vzyatie_drugoj_z_pinok_srazu_ne_zhdyom_15_minut(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)      # пинок по Z500
    Q.osvobodit(c, 'Z500', 'a1', 'сам', teper=T0 + 12 * 60)
    vzyata(c, z='Z501', t=T0 + 12 * 60)
    sost.pop('psz a1', None)
    zap = Otpravka()
    rows, sost, zap = krug(c, minuty=23, mi=23, sost=sost, zapusk=zap)      # Z501 у окна 11 мин, с прошлого пинка 13 мин — состояние новое, пинок сразу
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 1 and 'Z501' in zap.vyzovy[0][1]


def test_konstanty_porogov():
    assert (O.PROSTOJ_ZADACHA_MIN, O.PROSTOJ_OTVET_MIN, O.PINOK_MIN) == (1, 30, 15)


def test_krug_s41_pinok_tekst_maly_prostoj_snova_prostoj_bez_novogo_pinka_i_bez_sbrosa_psz(mir):
    """Z180-ochered-s41, возврат a1: пинок → ответ ТЕКСТОМ (экран двигался, простой < 10 мин) → снова простой ≥ 10 мин → нового пинка нет, состояние не сброшено,
    на 30-й минуте после пинка — освобождение (раньше малый простой стирал psz, и окно получало второй пинок вместо освобождения)."""
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    rows, sost, zap = krug(c, minuty=10, sost=sost)      # пинок на 10-й минуте
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 1
    t_pinka = sost['psz a1']['t']
    rows, sost, zap = krug(c, minuty=0, mi=10 + 5, sost=sost, zapusk=zap)      # ответило текстом: экран двигался, простой 0 мин (< порога)
    assert rows == [] and sost['psz a1']['t'] == t_pinka and len(zap.vyzovy) == 1
    rows, sost, zap = krug(c, minuty=16, mi=10 + 14, sost=sost, zapusk=zap)      # снова простой ≥ 1 мин, с пинка 14 мин (< 15 — второго пинка ещё нет)
    assert 'ждём ответа' in rows[0]['itog'] and len(zap.vyzovy) == 1 and sost['psz a1']['t'] == t_pinka and not rows[0]['osvobozhdeno']
    rows, sost, zap = krug(c, minuty=0, mi=10 + 25, sost=sost, zapusk=zap)      # ещё раз малый простой
    assert rows == [] and sost['psz a1']['t'] == t_pinka
    rows, sost, zap = krug(c, minuty=16, mi=10 + 30, sost=sost, zapusk=zap)
    assert rows[0]['osvobozhdeno'] and len(zap.vyzovy) == 1 and sostoyanie(c, 'Z500') == {'sost': 'gotova', 'ispolnitel': None}


def test_s41_psz_posle_malogo_prostoya_snova_prostoj_posle_30_minut_osvobozhdaet_bez_novogo_pinka(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    krug(c, minuty=0, mi=10 + 10, sost=sost)      # малый простой
    rows, sost, zap = krug(c, minuty=16, mi=10 + 40, sost=sost)      # окно работало и снова стоит; с пинка 40 мин, действий нет
    assert rows[0]['osvobozhdeno'] and zap.vyzovy == []


@pytest.mark.parametrize('dejstvie', ['sdana', 'osvobozhdena', 'zhdet', 'vzyata', 'priemka-verdikt'])
def test_s41_deystvie_okna_v_ocheredi_snimaet_psz_dazhe_pri_malom_prostoe(mir, dejstvie):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    Q._log(c, T0 + 20 * 60, 'Z999', 1, 'remlab-a1' if dejstvie == 'sdana' else 'a1', dejstvie, 'ответ окна')
    c.commit()
    rows, sost, zap = krug(c, minuty=0, mi=10 + 10, sost=sost)
    assert rows == [] and 'psz a1' not in sost


def test_s41_zadacha_sdana_ili_osvobozhdena_psz_snimaetsya_pri_malom_prostoe(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    Q.sdat(c, 'Z500', 'a1', 'готово', teper=T0 + 17 * 60)
    rows, sost, zap = krug(c, minuty=0, mi=10 + 10, sost=sost)
    assert rows == [] and 'psz a1' not in sost


def test_s41_vedushchemu_i_propusku_psz_ne_derzhim(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {'psz a1': dict(t=T0 + 10 * 60, z=[['Z500', 'vzyata']])}
    rows, sost, zap = krug(c, minuty=0, mi=10 + 10, sost=sost, propusk=('algor',))
    assert 'psz a1' not in sost


def test_s41_shag_zadachi_ne_otvet_psz_derzhitsya_i_posle_30_minut_osvobozhdenie(mir):
    """Пинок → окно записало шаг задачи (не ответ из списка): простой с задачей < порога, состояние пинка держим, нового пинка нет; через 30 мин после пинка — освобождение."""
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    t_pinka = sost['psz a1']['t']
    Q._log(c, T0 + 20 * 60, 'Z500', 1, 'a1', 'shag', 'шаг')
    c.commit()
    rows, sost, zap = krug(c, minuty=16, mi=10 + 10, sost=sost)      # Z2490: шаг (shag) — ответ окна: счёт пинков сброшен, состояние снято
    assert rows == [] and 'psz a1' not in sost and zap.vyzovy == []
    rows, sost, zap = krug(c, minuty=16, mi=10 + 31, sost=sost)      # через 21 мин после шага — снова простой: новый пинок (а не освобождение)
    assert rows[0]['itog'] == 'пинок отправлен' and not rows[0]['osvobozhdeno'] and len(zap.vyzovy) == 1


def test_s41_zadacha_osvobozhdena_drugim_psz_snimaetsya_pri_malom_prostoe(mir):
    c = Q.otkryt()
    vzyata(c)
    sost = {}
    krug(c, minuty=10, sost=sost)
    Q.osvobodit(c, 'Z500', 'direktor', 'вернули', teper=T0 + 17 * 60)
    rows, sost, zap = krug(c, minuty=0, mi=10 + 10, sost=sost)
    assert rows == [] and 'psz a1' not in sost


def test_s41_pustoe_sostoyanie_bez_vremeni_pinka_ne_derzhim(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, minuty=0, mi=10 + 10, sost={'psz a1': {}})
    assert rows == [] and 'psz a1' not in sost


def test_s41_vedushchemu_s_ved_psz_ne_derzhim_v_vetke_ne_prostoj(mir):
    """Замечание c8 (M5): список ведущих (ved=) в ветке «не простой» реально отсекает ведущего; рабочее окно с тем же состоянием держится."""
    c = Q.otkryt()
    vzyata(c, z="Z501", okno="c2")
    vzyata(c, z="Z500", okno="a1")
    for imya, mashina in (("c2", "common"), ("a1", "algor")):
        sost = {f"psz {imya}": dict(t=T0 + 10 * 60, z=[["Z501" if imya == "c2" else "Z500", "vzyata"]])}
        rows, sost, zap = krug(c, minuty=0, mi=10 + 10, sost=sost, stroki=[okno_s(imya=imya, minuty=0, mashina=mashina)], ved=VED)
        assert (f"psz {imya}" in sost) is (imya == "a1"), imya      # ведущему состояние не держим, рабочему — держим (действия окна в очереди после пинка нет)


# ---- Z2490 (директор 15:47, доработка 16:28): пинок «У тебя взята Z…» от 1 мин простоя, один на состояние (окно + Z + версия взятия), повтор через 15, после двух — ведущему направления;
# окно в «жду» / ведущий / диалог не пинаются, устаревший пинок отменяется ----
def pr(c, sost, zap, mi, minuty=10, otvet=O.PROSTOJ_OTVET_MIN, hod_tekst=None, stroki=None, propusk=()):
    return O.prostoj_s_zadachej([okno_s(minuty=minuty)] if stroki is None else stroki, VED, T0 + mi * 60, Q, c, sost, zapusk=zap, propusk=propusk, otvet=otvet, hod_tekst=hod_tekst)


def test_z2490_45_sekund_net_pinka_1_minuta_pinok_u_tebya_vzyata_s_pervoj_strokoj(mir):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 1, kto='c2', prioritet=5, tekst='Сделать макет «воздух»: акт\nвторая строка в пинок не идёт')
    Q.vzyat_z(c, 'a1', 'Z500', teper=T0)
    rows, sost, zap = krug(c, minuty=10, mi=0.75)      # окно стоит давно, задача у него 45 с
    assert rows == [] and zap.vyzovy == []
    rows, sost, zap = krug(c, minuty=1, mi=1)
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 1 and zap.vyzovy[0][0] == 'algor'
    cmd = zap.vyzovy[0][1]
    assert 'У тебя взята Z500: Сделать макет «воздух»: акт. Продолжай сейчас' in cmd and 'вторая строка' not in cmd
    assert 'zhdet Z500 --kto a1 "причина"' in cmd and 'sdat Z500 --kto a1 --dalshe' in cmd
    assert sost['psz a1']['n'] == 1


def test_z2490_vtoroj_prohod_ne_dubliruet_pinok(mir):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    for mi in (1, 2, 3, 7, 14):
        rows = pr(c, sost, zap, mi, minuty=10)
    assert len(zap.vyzovy) == 1 and 'ждём ответа' in rows[0]['itog']      # до 15-й минуты от первого пинка — один


def test_z2490_smena_versii_vzyatiya_novyj_pinok_srazu(mir):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    pr(c, sost, zap, 1, minuty=10)
    Q.osvobodit(c, 'Z500', 'direktor', 'вернули', teper=T0 + 2 * 60)
    Q.vzyat_z(c, 'a1', 'Z500', teper=T0 + 3 * 60)      # та же Z, новое взятие (другая версия)
    rows = pr(c, sost, zap, 5, minuty=10)
    assert rows[0]['itog'] == 'окно ответило после пинка' and len(zap.vyzovy) == 1      # новое vzyata — ответ окна: состояние снято
    rows = pr(c, sost, zap, 6, minuty=10)
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 2      # новая версия: пинок через минуту простоя, не через 15 мин
    rows = pr(c, sost, zap, 7, minuty=10)
    assert len(zap.vyzovy) == 2 and 'ждём ответа' in rows[0]['itog']


def test_z2490_chuzhoe_sobytie_po_z_sostoyanie_okna_ne_menyaet(mir):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    pr(c, sost, zap, 1, minuty=10)
    sost.pop('psz a1', None)      # состояние пинка потеряно (перезапуск обхода); запись о пинке (время, подпись) осталась
    Q._log(c, T0 + 90, 'Z500', 1, 'a9', 'priemka-verdikt', 'чужой вердикт по этой Z')
    c.commit()
    rows = pr(c, sost, zap, 3, minuty=10)
    assert rows[0]['itog'].startswith('пинали меньше') and len(zap.vyzovy) == 1      # событие другого окна — не новое состояние этого


def test_z2490_shag_menyaet_sostoyanie_novyj_pinok_posle_minuty_prostoya(mir):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    pr(c, sost, zap, 1, minuty=10)
    Q.shag(c, 'Z500', 'a1', 'делаю', teper=T0 + 3 * 60)
    rows = pr(c, sost, zap, 3.5, minuty=10)      # после шага прошло 30 с
    assert len(zap.vyzovy) == 1
    pr(c, sost, zap, 3.6, minuty=10)
    rows = pr(c, sost, zap, 4, minuty=10)      # минута после шага
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 2


def test_z2490_zhdet_i_vedushchij_ne_pinaem_a_dialog_i_zanyatoe_okno_ne_prostoj(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'жду Azure', teper=T0 + 5)
    sost, zap = {}, Otpravka()
    assert pr(c, sost, zap, 3) == [] and zap.vyzovy == []
    vzyata(c, z='Z501', okno='r13')
    assert pr(c, sost, zap, 3, stroki=[dict(okno_s(imya='r13', minuty=10), okno='рабочие:r13', mashina='router')]) == [] and zap.vyzovy == []
    vzyata(c, z='Z502', okno='a2')
    for vid in ('dialog', 'zanyat', 'vstavka', 'vvod'):      # окно в диалоге / занято / сжимает контекст — vid не «prostoj»
        assert pr(c, sost, zap, 3, stroki=[okno_s(imya='a2', vid=vid, minuty=10)]) == [] and zap.vyzovy == []


def test_z2490_komanda_okna_ne_shlyot_v_dialog_zanyatoe_i_szhatie(mir):
    cmd = O.komanda_pinka('work:remlab-a1', 'текст')
    assert 'exit 3' in cmd and 'exit 5' in cmd and 'Compacting' in cmd and 'exit 6' in cmd      # диалог 3, занято/сжатие 5, набранный ввод 6


@pytest.mark.parametrize('rc', [3, 5, 6])
def test_z2490_okno_zanyato_pinok_ne_zapisan_povtor_na_sleduyushchem_kruge(mir, rc):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka(rc=rc)
    rows = pr(c, sost, zap, 2, minuty=10)
    assert rows[0]['itog'] == f'не дошло (код {rc})' and 'psz a1' not in sost and 'pszs a1' not in sost
    zap.rc = 0
    rows = pr(c, sost, zap, 3, minuty=10)
    assert rows[0]['itog'] == 'пинок отправлен' and len(zap.vyzovy) == 2


def test_z2490_ustarevshij_pinok_otmenyon_okno_dvinulos_za_vremya_sborki(mir, monkeypatch):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    nastoyashchaya = O.komanda_pinka

    def dvinulos(okno, tekst, zanyato_ok=False):
        Q.shag(c, 'Z500', 'a1', 'делаю', teper=T0 + 90)      # пока собирали команду, окно записало шаг
        return nastoyashchaya(okno, tekst, zanyato_ok)
    monkeypatch.setattr(O, 'komanda_pinka', dvinulos)
    rows = pr(c, sost, zap, 2, minuty=10)
    assert rows[0]['itog'] == 'пинок отменён: состояние окна сменилось' and zap.vyzovy == [] and 'psz a1' not in sost and 'pszs a1' not in sost and 'pszt a1' not in sost


def test_z2490_ustarevshij_vtoroj_pinok_i_soobshchenie_vedushchemu_otmenyayutsya(mir, monkeypatch):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    pr(c, sost, zap, 1, otvet=120)
    nastoyashchaya = O.komanda_pinka
    schet = []

    def dvinulos(okno, tekst, zanyato_ok=False):
        schet.append(1)
        Q.zhdet(c, 'Z500', 'a1', 'жду', teper=T0 + 60 * (16 + len(schet)))      # «жду» за время сборки команды
        return nastoyashchaya(okno, tekst, zanyato_ok)
    monkeypatch.setattr(O, 'komanda_pinka', dvinulos)
    rows = pr(c, sost, zap, 16, otvet=120)      # 15 мин от первого — второй пинок
    assert rows[0]['itog'] == 'пинок отменён: состояние окна сменилось' and len(zap.vyzovy) == 1 and sost['psz a1']['n'] == 1


def test_z2490_ved_otmenyon_esli_okno_dvinulos(mir, monkeypatch):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    for mi in (1, 16):
        pr(c, sost, zap, mi, otvet=120)
    assert len(zap.vyzovy) == 2
    nastoyashchaya = O.komanda_pinka

    def dvinulos(okno, tekst, zanyato_ok=False):
        if zanyato_ok:
            Q.shag(c, 'Z500', 'a1', 'делаю', teper=T0 + 31 * 60)
        return nastoyashchaya(okno, tekst, zanyato_ok)
    monkeypatch.setattr(O, 'komanda_pinka', dvinulos)
    rows = pr(c, sost, zap, 31, otvet=120)
    assert 'отменено, состояние окна сменилось' in rows[0]['itog'] and len(zap.vyzovy) == 2 and not sost['psz a1'].get('ved')


def test_z2490_aktivnaya_proverka_s5_tekst_prodolzhi_proverku_a_ne_sdat(mir):
    c = Q.otkryt()
    vzyata(c, z='Z600', okno='a9', t=T0 - 300)
    Q.sdat(c, 'Z600', 'a9', 'сделано', teper=T0 - 60)
    assert Q.vzyat_priemku(c, 'a1', teper=T0)
    rows, sost, zap = krug(c, minuty=2, mi=2)
    assert rows[0]['itog'] == 'пинок отправлен'
    cmd = zap.vyzovy[0][1]
    assert 'идёт проверка сдачи Z600' in cmd and 'priemka-verdikt Z600 --kto a1' in cmd and 'sdat Z600' not in cmd
    rows, sost, zap = krug(c, minuty=3, mi=3, sost=sost, zapusk=zap)
    assert len(zap.vyzovy) == 1      # второй проход не дублирует


def test_z2490_pervaya_stroka_do_200_znakov_i_pustoj_tekst(mir):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 1, kto='c2', prioritet=5, tekst='\n  \n' + 'ж' * 300)
    s = O.pervaya_stroka_zadachi(c, 'Z500')
    assert s == 'ж' * 199 + '…' and len(s) == 200
    assert O.pervaya_stroka_zadachi(c, 'Z999') == ''


def test_z2490_vtoroj_pinok_ne_ranshe_15_minut_i_tretjego_net(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, minuty=5)
    assert len(zap.vyzovy) == 1
    rows, sost, zap = krug(c, minuty=10, mi=5 + 14, sost=sost, zapusk=zap)      # 14 мин от первого — второго нет
    assert len(zap.vyzovy) == 1 and 'ждём ответа' in rows[0]['itog']
    rows, sost, zap = krug(c, minuty=10, mi=5 + 15, sost=sost, zapusk=zap)      # 15 мин — есть
    assert len(zap.vyzovy) == 2 and 'пинок 2' in zap.vyzovy[1][1] and zap.vyzovy[1][0] == 'algor' and sost['psz a1']['n'] == 2
    rows, sost, zap = krug(c, minuty=10, mi=5 + 20, sost=sost, zapusk=zap)      # третьего пинка не бывает
    assert len(zap.vyzovy) == 2


def test_z2490_posle_dvuh_pinkov_odno_soobshchenie_vedushchemu_ne_direktoru(mir):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    for mi in (5, 20):
        rows = pr(c, sost, zap, mi, otvet=120)
    assert len(zap.vyzovy) == 2
    rows = pr(c, sost, zap, 35, otvet=120)      # 15 мин от второго пинка без движения
    assert len(zap.vyzovy) == 3 and 'ведущему №1: отправлено' in rows[0]['itog']
    mashina, cmd = zap.vyzovy[2]
    assert mashina == 'router' and 'рабочие:r13' in cmd and 'Z500' in cmd and 'a1' in cmd and 'pakardev' not in cmd and 'hod-zapis' not in cmd.lower()
    assert sost['psz a1'].get('ved')
    pr(c, sost, zap, 36, otvet=120)
    pr(c, sost, zap, 50, otvet=120)
    assert len(zap.vyzovy) == 3      # одно сообщение на пару


def test_z2490_ved_napravleniya_zadachi_a_ne_okna(mir):
    c = Q.otkryt()
    vzyata(c, z='Z600', napr=3)      # задача направления 3 → ведущий common:remlab-c2
    sost, zap = {}, Otpravka()
    for mi in (5, 20, 35):
        pr(c, sost, zap, mi, otvet=120)
    assert len(zap.vyzovy) == 3 and zap.vyzovy[2][0] == 'common' and 'common:remlab-c2' in zap.vyzovy[2][1] and 'Z600' in zap.vyzovy[2][1]


def test_z2490_shag_okna_sbrasyvaet_schet_ved_ne_pishem(mir):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    for mi in (5, 20):
        pr(c, sost, zap, mi, otvet=120)
    Q.shag(c, 'Z500', 'a1', 'делаю', teper=T0 + 30 * 60)
    rows = pr(c, sost, zap, 35, otvet=120)
    assert len(zap.vyzovy) == 2 and 'психология' not in str(rows) and 'psz a1' not in sost      # шаг — ответ: ведущему ничего, состояние снято, счёт заново


def test_z2490_stroka_okna_v_hod_posle_pinka_ved_ne_pishem(mir):
    import datetime
    from zoneinfo import ZoneInfo
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    for mi in (5, 20):
        pr(c, sost, zap, mi, otvet=120)
    hh = datetime.datetime.fromtimestamp(T0 + 30 * 60, ZoneInfo('Europe/London')).strftime('%H:%M')
    rows = pr(c, sost, zap, 35, otvet=120, hod_tekst=f'{hh} a1 шаг Z500 · делаю')
    assert len(zap.vyzovy) == 2 and 'ведущему' not in rows[0]['itog']


def test_z2490_ved_ne_ushel_povtor_na_sleduyushchem_kruge_nedostavlen_kod(mir):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    for mi in (5, 20):
        pr(c, sost, zap, mi, otvet=120)
    zap.rc = 5
    rows = pr(c, sost, zap, 35, otvet=120)
    assert 'не дошло (код 5)' in rows[0]['itog'] and not sost['psz a1'].get('ved')
    zap.rc = 0
    rows = pr(c, sost, zap, 36, otvet=120)
    assert 'ведущему №1: отправлено' in rows[0]['itog'] and sost['psz a1'].get('ved')


def test_z2490_ved_pered_osvobozhdeniem_na_30_minute_odin_raz(mir):
    c = Q.otkryt()
    vzyata(c)
    sost, zap = {}, Otpravka()
    for mi in (5, 20):
        pr(c, sost, zap, mi)
    rows = pr(c, sost, zap, 35)      # 30 мин от первого пинка: ведущему и освобождение в одном круге
    assert rows[0]['osvobozhdeno'] and 'ведущему №1: отправлено' in rows[0]['itog'] and len(zap.vyzovy) == 3
    assert sostoyanie(c, 'Z500')['sost'] == 'gotova'


def test_z2490_okno_v_zhdu_ved_i_propusk_ne_pinaem(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'жду Azure', teper=T0 + 30)
    sost, zap = {}, Otpravka()
    assert pr(c, sost, zap, 30) == [] and zap.vyzovy == []
    vzyata(c, z='Z501', okno='r13')
    assert pr(c, sost, zap, 60, stroki=[dict(okno_s(imya='r13', minuty=40), okno='рабочие:r13', mashina='router')]) == [] and zap.vyzovy == []
    vzyata(c, z='Z502', okno='a2')
    assert pr(c, sost, zap, 60, stroki=[okno_s(imya='a2', minuty=40)], propusk=('algor',)) == [] and zap.vyzovy == []
