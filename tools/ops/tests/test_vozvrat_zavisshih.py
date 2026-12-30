"""Z180-f3-vozvrat-zavisshih (r14): обход сам возвращает задачу, которую взял выдачей и не довёл до окна (жёсткая гибель между закреплением и строкой окну).
Настоящая очередь (SQLite во временной папке), настоящий vozvrat_zavisshih; ХОД и панели окон — подставные. Живая очередь и живой ~/.local не трогаются."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vozvrat_zavisshih as VZ  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731
VSE = {'all'}


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return int(_dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp())


T0 = _t(7, 30)      # момент выдачи


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('3\n', encoding='utf-8')
    return tmp_path


def okno_s(okno_, vid='prostoj', mins=30, mashina='algor', n='3'):
    return dict(mashina=mashina, okno=okno_, vid=vid, minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def vzyata_obhodom(c, z='Z500', okno='a1', napr=3, t=T0):
    Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=f'задача {z}')
    return Q.vzyat_z(c, okno, z, teper=t, metka=Q.METKA_VYDACHA)


def vozvrat(c, stroki=None, hod='[07:05] c2 → директору: готово\n', teper=T0 + 25 * 60, **kw):
    return VZ.vozvrat_zavisshih(stroki if stroki is not None else [okno_s(A(1))], hod, teper, Q, c, vkl=kw.pop('vkl', VSE), **kw)


def sost(c):
    return {r['z']: r['sost'] for r in Q.spisok(c)}


def test_zavisshaya_vozvrashchaetsya_v_gotovye_srok_20_minut_tochno(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    assert vozvrat(c, teper=T0 + 19 * 60 + 59) == [] and sost(c) == {'Z500': 'vzyata'}
    rows = vozvrat(c, teper=T0 + 20 * 60)
    assert [(r['okno'], r['z'], r['itog']) for r in rows] == [('a1', 'Z500', 'возвращена в готовые')] and sost(c) == {'Z500': 'gotova'}
    assert rows[0]['hod'].startswith('ВОЗВРАТ a1: Z500')
    ev = c.execute("SELECT kto, dejstvie FROM sobytiya WHERE z='Z500' ORDER BY id DESC LIMIT 1").fetchone()
    assert (ev['kto'], ev['dejstvie']) == ('obhod', 'osvobozhdena')
    assert vozvrat(c) == []      # повторный круг — тишина, ничего второй раз


def test_hod_ne_soderzhit_slov_zapreshchennyh_dlya_stroki_direktoru(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    h = vozvrat(c)[0]['hod']
    assert not any(w in h.upper() for w in ('ВЗЯЛ', 'ВЫДАЧА', 'СДАЛ', 'ЖДУ'))      # такая строка не держит окно в hod_pro_okno и не читается как сдача
    assert not O.hod_pro_okno('[07:55] ' + h + '\n', 'a1', T0 + 25 * 60)


def test_okno_vzyalo_samo_bez_metki_ne_trogaem(mir):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, kto='c2', prioritet=5, tekst='x')
    Q.vzyat(c, 'a1', 3, teper=T0)
    assert sost(c) == {'Z500': 'vzyata'} and vozvrat(c) == [] and sost(c) == {'Z500': 'vzyata'}


@pytest.mark.parametrize('deistvie', ['shag', 'zhdet'])
def test_posle_vydachi_bylo_dejstvie_okna_ne_trogaem(mir, deistvie):
    c = Q.otkryt()
    vzyata_obhodom(c)
    if deistvie == 'shag':
        Q.shag(c, 'Z500', 'a1', 'делаю шаг 1', teper=T0 + 5 * 60)
    else:
        Q.zhdet(c, 'Z500', 'a1', 'жду фон', teper=T0 + 5 * 60)
    assert vozvrat(c) == [] and sost(c) == {'Z500': 'vzyata'}


def test_posledne_sobytie_ne_vzyata_dazhe_s_tekstom_metki_ne_trogaem(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    Q.shag(c, 'Z500', 'a1', Q.METKA_VYDACHA, teper=T0 + 5 * 60)
    assert vozvrat(c) == [] and sost(c) == {'Z500': 'vzyata'}


def test_pomechena_zhdet_v_tablice_ne_trogaem(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    c.execute("UPDATE zadachi SET zhdet_prichina='ждёт фон' WHERE z='Z500'")
    assert vozvrat(c) == [] and sost(c) == {'Z500': 'vzyata'}


def test_obertka_suho_otkryvaet_tolko_na_chtenie(mir, monkeypatch):
    c = Q.otkryt()
    vzyata_obhodom(c)
    c.close()
    monkeypatch.setattr(Q, 'otkryt', lambda *a, **k: (_ for _ in ()).throw(AssertionError('suho открыл очередь на запись')))
    rows, osh = VZ.vozvrat_obhoda([okno_s(A(1))], '[07:05] c2 → директору: готово\n', T0 + 25 * 60, suho=True)
    assert osh is None and rows and rows[0]['itog'].startswith('сухо')


def test_chuzhoj_avtor_posledneg_sobytiya_ne_trogaem(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    c.execute("UPDATE sobytiya SET kto='a9' WHERE z='Z500'")
    assert vozvrat(c) == []


@pytest.mark.parametrize('hod, vozvrashayut', [
    ('[07:35] router: ВЫДАЧА a1: Z500 (из пула окон, направление 3, обход) — х\n', False),      # обход успел отправить и записал строку: окно в курсе
    ('[07:40] a1: ВЗЯЛ Z500 · срок 09:00\n', False),
    ('[07:40] c2 → директору: по Z500 всё идёт\n', False),      # про задачу — тоже не тишина
    ('[07:41] a1 сообщает: готов\n', False),                      # про окно
    ('[07:00] a1: ВЗЯЛ Z400 · срок 08:00\n', True),                # строка ДО выдачи — не в счёт
    ('[07:40] a10: ВЗЯЛ Z501\n[07:41] c1: что-то про Z5000\n', True),      # a10 ≠ a1, Z5000 ≠ Z500 (целые слова)
    ('[07:40] c2 → директору: готово\n', True),
])
def test_tishina_v_hod_tolko_celye_slova_i_tolko_posle_vydachi(mir, hod, vozvrashayut):
    c = Q.otkryt()
    vzyata_obhodom(c)
    assert bool(vozvrat(c, hod=hod)) is vozvrashayut and sost(c) == {'Z500': 'gotova' if vozvrashayut else 'vzyata'}


def test_okno_ne_naideno_ili_rabotaet_ili_panel_drugogo_okna_ne_trogaem(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    assert vozvrat(c, stroki=[]) == [] and vozvrat(c, stroki=[okno_s(A(8))]) == []
    assert vozvrat(c, stroki=[okno_s(A(1), vid='rabotaet')]) == [] and sost(c) == {'Z500': 'vzyata'}
    assert vozvrat(c, stroki=[okno_s(A(8)), okno_s(A(1))]) and sost(c) == {'Z500': 'gotova'}


def test_hod_ne_prochitan_nichego_ne_delaem(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    assert vozvrat(c, hod='') == [] and vozvrat(c, hod=None) == [] and sost(c) == {'Z500': 'vzyata'}


def test_napravlenie_ne_vklyucheno_ili_suho_tolko_stroka_i_ocheredi_ne_pishem(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    rows = vozvrat(c, vkl={'5'})
    assert rows and rows[0]['itog'].startswith('сухо: вернул бы Z500') and rows[0]['hod'] is None and sost(c) == {'Z500': 'vzyata'}
    assert 'направление 3 не включено' in vozvrat(c, vkl={'5'})[0]['itog']
    O.VYDACHA_VKL = str(mir / 'net-takogo-faila.txt')      # файла нет — fail-closed: только строка
    rows = vozvrat(c, vkl=None)
    assert rows[0]['itog'].startswith('сухо: вернул бы') and 'vydacha-napr' in rows[0]['itog'] and sost(c) == {'Z500': 'vzyata'}
    mir_vkl = {'3'}
    assert vozvrat(c, suho=True, vkl=mir_vkl)[0]['itog'].startswith('сухо') and sost(c) == {'Z500': 'vzyata'}
    assert vozvrat(c, vkl=mir_vkl)[0]['itog'] == 'возвращена в готовые' and sost(c) == {'Z500': 'gotova'}


def test_obertka_suho_ne_pishet_v_boevuyu_bazu_ni_baita(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    c.close()
    baza = str(mir / 'q.sqlite')
    do = open(baza, 'rb').read()
    rows, osh = VZ.vozvrat_obhoda([okno_s(A(1))], '[07:05] c2 → директору: готово\n', T0 + 25 * 60, suho=True)
    assert osh is None and rows and rows[0]['itog'].startswith('сухо') and open(baza, 'rb').read() == do


def test_obertka_pishet_i_slovlivaet_sboi(mir, monkeypatch):
    c = Q.otkryt()
    vzyata_obhodom(c)
    c.close()
    (mir / 'napr.txt').write_text('3\n', encoding='utf-8')
    rows, osh = VZ.vozvrat_obhoda([okno_s(A(1))], '[07:05] c2 → директору: готово\n', T0 + 25 * 60)
    assert osh is None and rows[0]['itog'] == 'возвращена в готовые'
    monkeypatch.setattr(Q, 'otkryt', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('база недоступна')))
    rows, osh = VZ.vozvrat_obhoda([okno_s(A(1))], 'x', T0)
    assert rows == [] and 'RuntimeError' in osh


def test_obertka_ne_na_router_molchit(mir, monkeypatch):
    monkeypatch.delenv('OCHERED_DB')
    monkeypatch.setattr(Q, 'HOST', 'drugaya-mashina')
    assert VZ.vozvrat_obhoda([okno_s(A(1))], 'x', T0) == ([], None)      # не на router — очереди нет, молча


def test_dve_zavisshie_i_zdorovaya_vozvrashchaetsya_tolko_zavisshaya(mir):
    c = Q.otkryt()
    vzyata_obhodom(c, 'Z500', 'a1')
    vzyata_obhodom(c, 'Z501', 'a8')
    vzyata_obhodom(c, 'Z502', 'a9')
    Q.shag(c, 'Z502', 'a9', 'шаг', teper=T0 + 3 * 60)
    st = [okno_s(A(1)), okno_s(A(8)), okno_s(A(9))]
    rows = vozvrat(c, stroki=st, hod='[07:40] a8: ВЗЯЛ Z501\n')
    assert [r['z'] for r in rows] == ['Z500'] and sost(c) == {'Z500': 'gotova', 'Z501': 'vzyata', 'Z502': 'vzyata'}


def test_gibel_obhoda_celikom_zavisshaya_vozvrashchaetsya_i_vydayotsya_ravno_odin_raz(mir):
    """Сквозной сценарий: закрепление без строки окну → через 25 мин возврат → следующий круг выдачи отдаёт ровно одному окну, строк ровно одна."""
    c = Q.otkryt()
    vzyata_obhodom(c)      # закрепила — и «умерла»
    st = [okno_s(A(1)), okno_s(A(8))]
    pk = []
    rows = VP.vydacha_pula(st, VED7, {}, '[07:05] c2 → директору: готово\n', lambda m, k, v='': pk.append(k) or 0, {}, T0 + 25 * 60, vkl={'3'}, Q=Q, c=c, konf=KONF, resursy=R.razobrat_limity(LIMITY))
    assert pk == [] and sost(c) == {'Z500': 'vzyata'}      # без возврата: ни выдать, ни дать другому окну
    assert vozvrat(c, stroki=st)
    rows = VP.vydacha_pula(st, VED7, {}, '[07:05] c2 → директору: готово\n', lambda m, k, v='': pk.append(k) or 0, {}, T0 + 25 * 60, vkl={'3'}, Q=Q, c=c, konf=KONF, resursy=R.razobrat_limity(LIMITY))
    assert [r['itog'] for r in rows if r['z']] == ['выдана'] and len(pk) == 1 and sost(c) == {'Z500': 'vzyata'}
    n = {z: d for z, d in c.execute("SELECT z, COUNT(*) FROM sobytiya WHERE dejstvie='vzyata' GROUP BY z")}
    assert n == {'Z500': 2}      # взята, освобождена, взята ещё раз — вторая взятая уже с настоящей строкой окну
    assert vozvrat(c, stroki=st, teper=T0 + 25 * 60 + 60) == []      # свежая выдача (метка есть, но прошла минута) не возвращается


def test_podklyuchenie_v_obhod_do_vydachi_i_v_probu_suho(mir):
    src = open(O.__file__, encoding='utf-8').read()
    kr = src.index('vz_rows, vz_oshibka = modul_vozvrata().vozvrat_obhoda(stroki, hod_tekst, teper)')
    assert src.index('sd_rows, sd_oshibka = avtosdat_obhoda(hod_tekst, teper)      ') < kr < src.index('vyd_rows, vyd_oshibka = vydacha_obhoda(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk, zapusk_vyvod=zapusk_vyvod)')
    assert 'modul_vozvrata().vozvrat_obhoda(stroki, hod_tekst, teper, suho=True)' in src


def test_stroka_vozvrat_realno_uhodit_v_hod_cherez_pisat_direktoru(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    rows = vozvrat(c)
    zapisi = []
    sost_ = {}
    itogi = O.pisat_vozvrat(rows, lambda m, k, v='': zapisi.append((m, k)) or 0, sost_, T0 + 25 * 60)
    assert itogi == [(rows[0]['hod'], 'записано в ХОД')]
    assert len(zapisi) == 1 and zapisi[0][0] == 'pakardev' and 'ВОЗВРАТ a1: Z500' in zapisi[0][1] and 'hod_vremya.py' in zapisi[0][1]
    assert sost_.get('vozvrat-hod a1 Z500') == T0 + 25 * 60      # запись удалась — отмечена
    bad = O.pisat_vozvrat(rows, lambda m, k, v='': 7, {}, T0 + 25 * 60)
    assert bad == [(rows[0]['hod'], 'не записано (код 7)')]


def test_stroka_vozvrat_suho_i_bez_vozvrata_v_hod_ne_uhodit(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    zapisi = []
    zp = lambda m, k, v='': zapisi.append(k) or 0  # noqa: E731
    assert O.pisat_vozvrat(vozvrat(c, suho=True), zp, {}, T0 + 25 * 60) == [] and O.pisat_vozvrat([], zp, {}, T0) == [] and zapisi == []


def test_main_obhoda_pishet_vozvrat_cherez_pisat_vozvrat(mir):
    src = open(O.__file__, encoding='utf-8').read()
    assert 'dir_itogi += pisat_vozvrat(vz_rows, zapusk, sost, teper)' in src


def test_dokstring_govorit_pro_otsutstvie_pauzy_i_hvost_hod(mir):
    d = VZ.__doc__
    assert 'Паузы «60 мин» после возврата НЕТ' in d and '1500 строк' in d


def test_stroka_vozvrat_povtornyj_vozvrat_togo_zhe_okna_i_zadachi_tozhe_pishetsya(mir):
    c = Q.otkryt()
    vzyata_obhodom(c)
    rows = vozvrat(c)
    zapisi = []
    zp = lambda m, k, v='': zapisi.append(k) or 0  # noqa: E731
    sost_ = {}
    O.pisat_vozvrat(rows, zp, sost_, T0 + 25 * 60)
    assert O.pisat_vozvrat(rows, zp, sost_, T0 + 26 * 60)[0][1] == 'записано в ХОД' and len(zapisi) == 2      # без «не чаще раза в N мин»: каждый возврат виден директору
