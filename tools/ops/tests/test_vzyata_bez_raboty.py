"""Z180-ochered-s18 (c7): взятая задача без строки окна в ХОД ≥ 60 мин → окну одна служебная строка «пометь ждёт или сдай», повтор раз в 30 мин на пару окно+Z.
Настоящая очередь (SQLite во временной папке), настоящий vzyata_bez_raboty; ХОД, панели окон и отправка — подставные. Живая очередь и живой ~/.local не трогаются."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import vzyata_bez_raboty as VB  # noqa: E402

VED = {'1': ('router', 'рабочие:r13'), '3': ('common', 'common:remlab-c2')}
HOD_PUSTO = '[07:05] c2 → директору: готово\n'


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return int(_dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp())


T0 = _t(7, 30)      # момент, когда окно взяло задачу


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    return tmp_path


def okno_s(imya='a1', vid='prostoj', mashina='algor'):
    return dict(mashina=mashina, okno=f'work:remlab-{imya}', vid=vid, minuty=30, last='', z='Z177', napravlenie='1', vedN='1')


def vzyata(c, z='Z500', okno='a1', napr=1, t=T0, metka=''):
    Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=f'задача {z}')
    return Q.vzyat_z(c, okno, z, teper=t, metka=metka)


class Otpravka:
    def __init__(self, rc=0):
        self.rc, self.vyzovy = rc, []

    def __call__(self, mashina, cmd, vhod):
        self.vyzovy.append((mashina, cmd))
        return self.rc


def krug(c, stroki=None, hod=HOD_PUSTO, teper=T0 + 61 * 60, sost=None, zapusk=None, suho=False, ved=VED, propusk=()):
    sost = {} if sost is None else sost
    zapusk = Otpravka() if zapusk is None else zapusk
    rows = VB.vzyata_bez_raboty(stroki if stroki is not None else [okno_s()], ved, hod, teper, Q, c, sost, zapusk=zapusk, suho=suho, propusk=propusk)
    return rows, sost, zapusk


def test_61_minut_bez_stroki_prostaivayushchemu_oknu_odna_stroka_s_imenem_i_z(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c)
    assert [(r['okno'], r['z'], r['itog']) for r in rows] == [('a1', 'Z500', 'написано окну')]
    assert len(zap.vyzovy) == 1 and zap.vyzovy[0][0] == 'algor'
    assert 'work:remlab-a1' in zap.vyzovy[0][1] and 'Z500' in zap.vyzovy[0][1] and 'zhdet Z500 --kto a1' in zap.vyzovy[0][1]
    assert sost == {'vbr a1 Z500': T0 + 61 * 60}


def test_59_minut_tishina_a_rovno_60_srabatyvaet(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, teper=T0 + 59 * 60 + 59)
    assert rows == [] and zap.vyzovy == [] and sost == {}
    rows, sost, zap = krug(c, teper=T0 + 60 * 60)
    assert [r['itog'] for r in rows] == ['написано окну'] and len(zap.vyzovy) == 1


def test_posle_shaga_otschet_idet_ot_shaga(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.shag(c, 'Z500', 'a1', 'делаю шаг 1', teper=T0 + 30 * 60)
    assert krug(c, teper=T0 + 61 * 60)[0] == []      # с шага прошло 31 мин
    assert [r['z'] for r in krug(c, teper=T0 + 91 * 60)[0]] == ['Z500']


@pytest.mark.parametrize('stroka', [
    '[08:20] a1 → ВЗЯЛ Z500 · срок 09:30\n',
    '[08:20] a1 → шаг Z500: делаю\n',
    '[08:20] a1 → СДАЛ Z500\n',
])
def test_stroka_okna_v_hod_za_60_minut_tishina(mir, stroka):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, hod=stroka)      # сейчас 08:31, строка 11 мин назад
    assert rows == [] and zap.vyzovy == []


def test_stroka_okna_rovno_60_minut_nazad_eshche_derzhit_a_61_net(mir):
    c = Q.otkryt()
    vzyata(c)
    assert krug(c, hod='[07:31] a1 → шаг Z500\n')[0] == []      # сейчас 08:31 → ровно 60 мин
    assert [r['z'] for r in krug(c, hod='[07:30] a1 → шаг Z500\n')[0]] == ['Z500']      # 61 мин


def test_stroka_chuzhogo_okna_ili_chuzhoj_z_ne_schitaetsya(mir):
    c = Q.otkryt()
    vzyata(c)
    hod = '[08:20] a2 → ВЗЯЛ Z500 · срок 09:30\n[08:21] a1 → ВЗЯЛ Z501 · срок 09:30\n[08:22] a10 → шаг Z500\n'
    assert [r['z'] for r in krug(c, hod=hod)[0]] == ['Z500']


def test_zhdet_stoit_tishina_i_otmetka_snyata_posle_zhdet(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c)
    assert len(zap.vyzovy) == 1 and 'vbr a1 Z500' in sost
    Q.zhdet(c, 'Z500', 'a1', 'жду фон', teper=T0 + 62 * 60)
    rows, sost, zap2 = krug(c, sost=sost, teper=T0 + 63 * 60)
    assert rows == [] and zap2.vyzovy == [] and sost == {}      # отметка сброшена


def test_posle_sdachi_i_osvobozhdeniya_tishina_i_otmetka_snyata(mir):
    c = Q.otkryt()
    vzyata(c, 'Z500')
    vzyata(c, 'Z501', okno='a2', t=T0)
    rows, sost, zap = krug(c, stroki=[okno_s('a1'), okno_s('a2')])
    assert sorted(r['z'] for r in rows) == ['Z500', 'Z501'] and set(sost) == {'vbr a1 Z500', 'vbr a2 Z501'}
    Q.sdat(c, 'Z500', 'a1', 'готово', teper=T0 + 62 * 60)
    Q.osvobodit(c, 'Z501', 'a2', 'не моя', teper=T0 + 62 * 60)
    rows, sost, zap2 = krug(c, stroki=[okno_s('a1'), okno_s('a2')], sost=sost, teper=T0 + 63 * 60)
    assert rows == [] and zap2.vyzovy == [] and sost == {}


def test_povtor_ne_chashche_30_minut_a_potom_snova(mir):
    c = Q.otkryt()
    vzyata(c)
    t1 = T0 + 61 * 60
    rows, sost, zap = krug(c, teper=t1)
    assert len(zap.vyzovy) == 1
    rows, sost, zap = krug(c, sost=sost, teper=t1 + 29 * 60 + 59)
    assert zap.vyzovy == [] and rows[0]['itog'].startswith('писали меньше 30')
    rows, sost, zap = krug(c, sost=sost, teper=t1 + 30 * 60)
    assert len(zap.vyzovy) == 1 and sost['vbr a1 Z500'] == t1 + 30 * 60


def test_eshche_bylo_stroka_okna_v_hod_snimaet_otmetku_i_novyj_pinok_srazu(mir):
    c = Q.otkryt()
    vzyata(c)
    t1 = T0 + 61 * 60
    rows, sost, _ = krug(c, teper=t1)
    rows, sost, zap = krug(c, sost=sost, hod='[08:35] a1 → шаг Z500: делаю\n', teper=t1 + 5 * 60)
    assert rows == [] and sost == {}
    rows, sost, zap = krug(c, sost=sost, teper=t1 + 70 * 60)      # снова тишина 60+ мин — строка сразу, не ждём 30 мин с прошлой
    assert len(zap.vyzovy) == 1


def test_suho_nichego_ne_pishet_i_sost_ne_trogaet(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, suho=True, sost={'vbr a9 Z999': 5})
    assert [r['itog'] for r in rows] == ['сухо: написал бы окну'] and zap.vyzovy == [] and sost == {'vbr a9 Z999': 5}


def test_okno_vedushchij_i_zanyatoe_okno_i_okno_ne_na_paneli_tishina_no_v_schetchike(mir):
    c = Q.otkryt()
    vzyata(c, 'Z500', okno='r13', napr=1)
    vzyata(c, 'Z501', okno='a1')
    vzyata(c, 'Z502', okno='a2')
    stroki = [okno_s('r13'), okno_s('a1', vid='rabotaet'), ]      # a2 на панели нет
    rows, sost, zap = krug(c, stroki=stroki)
    assert zap.vyzovy == [] and sost == {}
    assert {r['z']: r['itog'] for r in rows} == {'Z500': 'окно-ведущий — не пишу', 'Z501': 'окно занято — не пишу', 'Z502': 'окна нет на панели — не пишу'}
    assert VB.schetchik(rows).startswith('взятых без работы 60+ мин: 3 (')


def test_mashina_v_propusk_ne_pishem_no_para_v_schetchike(mir):
    c = Q.otkryt()
    vzyata(c, 'Z500', okno='a1')
    vzyata(c, 'Z501', okno='c4')
    stroki = [okno_s('a1', mashina='algor'), okno_s('c4', mashina='common')]
    rows, sost, zap = krug(c, stroki=stroki, propusk={'algor'})
    assert {r['z']: r['itog'] for r in rows} == {'Z500': 'машина в propusk — не пишу', 'Z501': 'написано окну'}
    assert [v[0] for v in zap.vyzovy] == ['common'] and set(sost) == {'vbr c4 Z501'}
    assert VB.schetchik(rows).startswith('взятых без работы 60+ мин: 2 (')


def test_propusk_poka_net_v_propuske_pishem_posle_snyatiya_propuska(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, propusk={'algor'})
    assert zap.vyzovy == [] and sost == {}      # не писали и отметку не ставили
    rows, sost, zap = krug(c, sost=sost, propusk=())
    assert [r['itog'] for r in rows] == ['написано окну']


def test_obertka_peredaet_propusk(mir, monkeypatch):
    c = Q.otkryt()
    vzyata(c)
    c.close()
    monkeypatch.setattr(Q, 'dostupna', lambda: True)
    zap = Otpravka()
    rows, osh = VB.vzyata_obhoda([okno_s()], VED, HOD_PUSTO, zap, {}, T0 + 61 * 60, propusk={'algor'})
    assert osh is None and [r['itog'] for r in rows] == ['машина в propusk — не пишу'] and zap.vyzovy == []


@pytest.mark.parametrize('stroka, ozhidaem', [
    ('[08:20] a5 → шаг Z500: делаю\n', True),      # окна a5w1/a5w2 пишут как «a5»
    ('[08:20] a5w1 → шаг Z500: делаю\n', True),
    ('[08:20] a50 → шаг Z500\n', False),      # другое окно
    ('[08:20] a5w2 → шаг Z500\n', False),      # соседнее окно a5w2 — не a5w1 и не «a5»
])
def test_okno_s_suffiksom_pishet_bez_suffiksa(mir, stroka, ozhidaem):
    c = Q.otkryt()
    vzyata(c, okno='a5w1')
    rows, sost, zap = krug(c, stroki=[okno_s('a5w1')], hod=stroka)
    assert (rows == []) is ozhidaem


def test_zanyatoe_okno_ne_sbrasyvaet_otmetku_pary(mir):
    c = Q.otkryt()
    vzyata(c)
    t1 = T0 + 61 * 60
    rows, sost, _ = krug(c, teper=t1)
    rows, sost, zap = krug(c, stroki=[okno_s(vid='rabotaet')], sost=sost, teper=t1 + 10 * 60)
    assert zap.vyzovy == [] and sost == {'vbr a1 Z500': t1}      # окно на минуту «занято» — повтор не раньше 30 мин от прошлой строки
    rows, sost, zap = krug(c, sost=sost, teper=t1 + 20 * 60)
    assert zap.vyzovy == []


def test_ne_doshlo_otmetka_ne_stavitsya_i_ocheredi_v_baze_ne_menyaet(mir):
    c = Q.otkryt()
    vzyata(c)
    rows, sost, zap = krug(c, zapusk=Otpravka(rc=4))
    assert rows[0]['itog'] == 'не дошло (код 4)' and sost == {}
    rows, sost, zap = krug(c, zapusk=Otpravka(rc=0))
    assert [r['itog'] for r in rows] == ['написано окну']
    assert {r['z']: r['sost'] for r in Q.spisok(c)} == {'Z500': 'vzyata'}      # сама ничего не освобождает


def test_pustoj_hod_tishina(mir):
    c = Q.otkryt()
    vzyata(c)
    assert krug(c, hod='')[0] == []


def test_zadacha_v_sostoyanii_gotova_ili_sdana_ne_schitaetsya(mir):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 1, kto='c2', prioritet=5, tekst='x')
    vzyata(c, 'Z501')
    Q.sdat(c, 'Z501', 'a1', 'готово', teper=T0 + 5 * 60)
    assert krug(c, teper=T0 + 180 * 60)[0] == []      # через 3 часа: готовая и сданная (ждёт приёмки) — не «взятые без работы»


def test_zhdet_dolgo_stoit_tishina_cherez_chasy(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'жду фон', teper=T0 + 60)
    assert krug(c, teper=T0 + 300 * 60)[0] == []      # жду стоит 5 часов — пометка есть, будить не за что


def test_schetchik_bolshe_shesti_obrezaet_spisok_i_pokazyvaet_chislo():
    rows = [dict(okno=f'a{i}', z=f'Z{i}') for i in range(8)]
    s = VB.schetchik(rows)
    assert s.startswith('взятых без работы 60+ мин: 8 (') and 'a5 Z5' in s and 'a6' not in s and s.endswith('…)')


def test_obertka_ochered_nedostupna_i_sboj_ne_roniaet_obhod(mir, monkeypatch):
    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    assert VB.vzyata_obhoda([okno_s()], VED, HOD_PUSTO, None, {}, T0 + 61 * 60) == ([], None)
    monkeypatch.setattr(Q, 'dostupna', lambda: True)

    def sboj(*a, **k):
        raise RuntimeError('база сломана')
    monkeypatch.setattr(Q, 'otkryt_chtenie', sboj)
    rows, osh = VB.vzyata_obhoda([okno_s()], VED, HOD_PUSTO, None, {}, T0 + 61 * 60)
    assert rows == [] and osh.startswith('RuntimeError: база сломана')


def test_obertka_ne_otkryvaet_bazu_na_zapis(mir, monkeypatch):
    c = Q.otkryt()
    vzyata(c)
    c.close()
    monkeypatch.setattr(Q, 'dostupna', lambda: True)
    monkeypatch.setattr(Q, 'otkryt', lambda *a, **k: (_ for _ in ()).throw(AssertionError('запись')))
    rows, osh = VB.vzyata_obhoda([okno_s()], VED, HOD_PUSTO, Otpravka(), {}, T0 + 61 * 60)
    assert osh is None and [r['z'] for r in rows] == ['Z500']


def test_schetchik_pustoj():
    assert VB.schetchik([]) == 'взятых без работы 60+ мин: нет'


def test_tekst_okna_soderzhit_tri_vyhoda_i_ne_ssylaetsya_na_sebya():
    t = VB.tekst_okna('a1', 'Z500', 75)
    assert 'zhdet Z500 --kto a1' in t and 'sdat Z500 --kto a1' in t and 'osvobodit Z500 --kto a1' in t and '75 мин' in t


def test_cherez_polnoch_otschet_po_krugu_sutok(mir):
    c = Q.otkryt()
    vzyata(c, t=_t(23, 30))
    teper = _t(23, 30) + 61 * 60      # 00:31 следующих суток
    assert krug(c, hod='[23:40] a1 → шаг Z500\n', teper=teper)[0] == []      # строка 51 мин назад
    assert [r['z'] for r in krug(c, hod='[23:20] a1 → шаг Z500\n', teper=teper)[0]] == ['Z500']      # 71 мин назад


def test_main_vyzyvaet_modul_v_zhivom_kruge_i_v_suho():
    """Подключение в main: живой круг — с отправкой и состоянием, сухая проба — без отправки, с пустым состоянием; число пар печатается в обоих."""
    import inspect
    src = inspect.getsource(O.main)
    assert src.count('modul_vzyatoj().vzyata_obhoda(') == 2
    assert src.count('modul_vzyatoj().vzyata_obhoda(stroki, ved, hod_tekst, zapusk, sost, teper, propusk=propusk)') == 1
    assert src.count('modul_vzyatoj().vzyata_obhoda(stroki, ved, hod_tekst, None, {}, teper, suho=True, propusk=propuskaemye_mashiny())') == 1
    assert src.count('modul_vzyatoj().schetchik(vb_rows)') == 2
    assert src.count("ОШИБКА {vb_oshibka} — обход продолжается") == 1
    assert src.index('modul_vzyatoj().vzyata_obhoda(stroki, ved, hod_tekst, None') < src.index('modul_vzyatoj().vzyata_obhoda(stroki, ved, hod_tekst, zapusk')
