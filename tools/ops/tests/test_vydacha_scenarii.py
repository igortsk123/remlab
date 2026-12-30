"""Z180-n33ф2 часть 3 (в, c6): СКВОЗНЫЕ тесты выдачи задач кодом (владелец TG 932/938/940).
Обход (`obhod_rabochie.vydacha_kruga` / `main`) + настоящая очередь (`ochered_rabochih`, SQLite во временной папке) вместе, без подмен очереди.
Подставные — только tmux/ssh (`zapusk`), время (`teper`), состояние (`sost`) и текст ХОД. Живое ~/.local и живая очередь не трогаются:
HOME и OCHERED_DB — во временной папке.
Сценарии: 1 двое берут одну · 2 перезапуск обхода · 3 пустая очередь · 4 окно «ЖДУ кнопку» (по спецификации части 2, часть 2 слита) ·
5 сквозной цикл готова→выдана→сдана→принята→следующая / возврат · 6 main: --vydacha-suho и включённый файл · 7 границы условий (10 мин, 15 мин, ведущий, propusk, ХОД, слабый признак, коды ответа)."""
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def vremennoe_zhivoe(tmp_path, monkeypatch):
    """HOME и база очереди — во временной папке: тесты не читают и не пишут живое состояние (vydacha-napr.txt, pinok-propusk.txt, очередь router)."""
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))


REMLAB = '/home/pakar/igor/remlab'
BUSY = ['● Правлю тест', '✢ Manifesting… (3m 4s · ↓ 3.6k tokens)', '❯ ', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt']
IDLE = ['● Готово, сдал', '✻ Cooked for 21s · done {t}', '❯ ', '  ⏵⏵ auto mode on (shift+tab to cycle)']
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
A1 = 'work:remlab-a1'
A8 = 'work:remlab-a8'


def okno(s, n, tail, z='', cwd=REMLAB, i='@1', zm='', v=''):
    return f'@@@W|{s}|{n}|{i}|{cwd}\n' + '\n'.join(tail) + f'\n@@@Z\n{z}\n@@@M\n{zm}\n@@@V\n{v}\n'


def vyvod(now, *okna):
    return f'@@@NOW {now}\n' + ''.join(okna)


def prostoj(t):
    return [x.format(t=t) for x in IDLE]


def stroka(mashina='algor', okno_=A1, mins=12, n='3', z='Z177', vid='prostoj'):
    return dict(mashina=mashina, okno=okno_, vid=vid, minuty=mins, last='', z=z, napravlenie=n)


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def _q(tmp_path, imya='q.sqlite'):
    return Q.otkryt(str(tmp_path / imya))


def krug(c, stroki, hod_tekst=HOD_TIHIJ, sost=None, teper=None, vkl=None, rc=0, suho=False, propusk=(), calls=None, silno=True, vse=False):
    """Один круг выдачи на настоящей очереди c. silno=True — направление окна по шапке в панели (источник «sil»), как у настоящих рабочих. → rows."""
    if silno:
        stroki = [dict(s, vedN=s.get('napravlenie')) for s in stroki]
    sost = {} if sost is None else sost
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        if isinstance(rc, BaseException):
            raise rc
        return rc

    rows = O.vydacha_kruga(stroki, VED7, {}, hod_tekst, zapusk, sost, teper or _t(7, 30), propusk=propusk, suho=suho, vkl=vkl, Q=Q, c=c, karta={})
    return rows if vse else [r for r in rows if not r.get('molch')]      # Z180-vydacha-molch: строки «не выдаю: …» — отдельные тесты (test_vydacha_molch.py), старые сценарии их не видят


def sost_zadach(c, napr=None):
    return {r['z']: r['sost'] for r in Q.spisok(c, napr=napr)}


def sobytiya(c, z):
    return [r['dejstvie'] for r in c.execute('SELECT dejstvie FROM sobytiya WHERE z=? ORDER BY id', (z,))]


# ───────────── 1. ДВОЕ БЕРУТ ОДНУ ─────────────
def test_s1_dvoe_berut_odnu_zadachu_ushla_ravno_odnomu_vtoromu_ochered_pusta(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='единственная')
    a1, a8 = stroka(okno_=A1, mins=12), stroka(okno_=A8, mins=14)
    calls = []
    rows = krug(c, [a1, a8], vkl={'3'}, calls=calls)
    vydano = [r for r in rows if r['itog'] == 'выдана']
    ostalnye = [r for r in rows if r['itog'] != 'выдана']
    assert len(rows) == 2 and len(vydano) == 1 and len(ostalnye) == 1
    assert vydano[0]['okno'] == 'algor work:remlab-a1' and vydano[0]['z'] == 'Z500' and vydano[0]['hod'].startswith('ВЫДАЧА a1: Z500')
    assert ostalnye[0]['okno'] == 'algor work:remlab-a8' and ostalnye[0]['pusta'] is True and ostalnye[0]['z'] is None and ostalnye[0]['hod'] is None
    assert ostalnye[0]['itog'] == 'очередь направления 3 пуста'
    assert len(calls) == 1 and 'p=work:remlab-a1;' in calls[0][1] and 'Z500' in calls[0][1]      # одна строка, и именно в окно a1
    z = Q.spisok(c, napr=3)[0]
    assert z['sost'] == 'vzyata' and z['ispolnitel'] == 'a1'


def test_s1_dva_kruga_podryad_povtor_toj_zhe_zadachi_drugomu_oknu_ne_uhodit(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    a1, a8 = stroka(okno_=A1, mins=12), stroka(okno_=A8, mins=14)
    sost, calls = {}, []
    krug(c, [a1, a8], vkl={'3'}, sost=sost, calls=calls, teper=_t(7, 30))
    assert 'vyd algor work:remlab-a1' in sost and 'vyd algor work:remlab-a8' not in sost      # помнит только того, кому ушло
    rows2 = krug(c, [a1, a8], vkl={'3'}, sost=sost, calls=calls, teper=_t(7, 35), vse=True)      # через 5 мин: у a1 своя задача (SQLite) — строка «блокирует Z500», a8 снова спрашивает очередь
    por = {r['okno']: r for r in rows2}
    assert por['algor work:remlab-a1']['itog'].endswith('блокирует Z500') and por['algor work:remlab-a8']['pusta'] and por['algor work:remlab-a8']['z'] is None
    assert len(calls) == 1
    rows3 = krug(c, [a1, a8], vkl={'3'}, sost=sost, calls=calls, teper=_t(7, 50), vse=True)      # a1 вправе по времени, но его задача ещё у него: вторая не берётся
    r1 = [r for r in rows3 if r['okno'].endswith('a1')][0]
    assert r1['itog'].startswith('не выдаю: у окна взята активная задача') and r1['itog'].endswith('блокирует Z500') and r1['z'] is None
    assert len(calls) == 1 and sost_zadach(c) == {'Z500': 'vzyata'} and Q.spisok(c)[0]['ispolnitel'] == 'a1'


# ───────────── Z180-f2-pauza-vzyata: отказ «уже взята Zn» — пауза окну 60 мин, строка один раз ─────────────
KV = 'vzy algor work:remlab-a1'


def _okno_s_vzyatoj(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.dobavit(c, 'Z501', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3, teper=int(_t(7, 0)))      # у a1 взята Z500, и она стоит
    return c


def test_pauza_otkaz_uzhe_vzyata_stroka_odin_raz_potom_okno_molchit_chas(tmp_path):
    """Z180-ochered-s21: окно с активной задачей (SQLite) не молчит — каждый круг строка «блокирует Z500»; отказа «уже взята» и ключа паузы нет, ничего не отправлено."""
    c = _okno_s_vzyatoj(tmp_path)
    sost, calls = {}, []
    for chas, minuta in ((7, 30), (7, 46), (8, 0), (8, 31)):
        r = krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, calls=calls, teper=_t(chas, minuta), vse=True)
        assert len(r) == 1 and r[0]['itog'].startswith('не выдаю: у окна взята активная задача') and r[0]['itog'].endswith('блокирует Z500') and r[0]['molch']
    assert sost == {} and not calls and sost_zadach(c) == {'Z500': 'vzyata', 'Z501': 'gotova'}


def test_pauza_ne_trogaet_drugie_okna_i_drugie_otkazy(tmp_path):
    c = _okno_s_vzyatoj(tmp_path)
    sost = {}
    krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 30))
    rows = krug(c, [stroka(okno_=A1), stroka(okno_=A8)], vkl={'3'}, sost=sost, teper=_t(7, 50))
    assert [r['okno'] for r in rows] == ['algor work:remlab-a8'] and rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z501'      # a8 получает своё
    assert 'vzy algor work:remlab-a8' not in sost      # отказ — только за «уже взята»


def test_pauza_snimaetsya_kogda_okno_sdalo_zadachu(tmp_path):
    c = _okno_s_vzyatoj(tmp_path)
    sost = {}
    krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 30))
    Q.sdat(c, 'Z500', 'a1', 'ok', teper=int(_t(7, 40)))
    rows = krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 50))      # до часа, но задачи у окна нет — пауза снята
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z501' and KV not in sost


def test_pauza_snimaetsya_kogda_okno_pometilo_zhdu(tmp_path):
    c = _okno_s_vzyatoj(tmp_path)
    sost = {}
    krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 30))
    Q.zhdet(c, 'Z500', 'a1', 'жду CI', teper=int(_t(7, 40)))
    assert krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 50))[0]['itog'] == 'выдана'


def test_pauza_suhoj_krug_ne_pishet_klyuch_i_chuzhie_otkazy_pauzy_ne_dayut(tmp_path):
    c = _okno_s_vzyatoj(tmp_path)
    sost = {}
    rows = krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, suho=True, teper=_t(7, 30), vse=True)
    assert rows[0]['itog'].endswith('блокирует Z500') and sost == {}      # сухой круг — состояния нет
    c2 = _q(tmp_path, 'q2.sqlite')
    Q.dobavit(c2, 'Z600', 3, kto='c2')
    sost2 = {}
    assert krug(c2, [stroka(okno_=A1)], vkl={'3'}, sost=sost2, rc=1, teper=_t(7, 30))[0]['itog'].startswith('не дошла')
    assert KV not in sost2 and sost2 == {'par algor work:remlab-a1 Z600': _t(7, 30)}      # не дошла — паузы 60 мин нет, пара окно+Z в запрете на 15 мин


def test_pauza_chtenie_ocheredi_upalo_pauza_derzhitsya(tmp_path, monkeypatch):
    c = _okno_s_vzyatoj(tmp_path)
    sost = {KV: _t(7, 30)}
    monkeypatch.setattr(Q, 'spisok', lambda *a, **k: (_ for _ in ()).throw(OSError('диск')))
    assert krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 50)) == [] and sost[KV] == _t(7, 30)


def test_pauza_chuzhaya_vzyataya_zadacha_ne_derzhit_pauzu_okna(tmp_path):
    c = _okno_s_vzyatoj(tmp_path)
    Q.dobavit(c, 'Z502', 3, kto='c2')
    Q.vzyat(c, 'a8', napr=3, teper=int(_t(7, 5)))      # у a8 тоже взята своя — она к a1 отношения не имеет
    sost = {}
    krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 30))
    Q.sdat(c, 'Z500', 'a1', 'ok', teper=int(_t(7, 40)))
    assert krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 50))[0]['itog'] == 'выдана'


def test_pauza_drugaya_oshibka_ocheredi_pauzy_ne_stavit(tmp_path, monkeypatch):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    monkeypatch.setattr(Q, 'vzyat', lambda *a, **k: (_ for _ in ()).throw(Q.OcheredError('другое нарушение')))
    sost = {}
    rows = krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 30))
    assert rows[0]['itog'] == 'не выдана: другое нарушение' and KV not in sost


def test_pauza_klass_oshibki_uzhe_vzyata_podklass_ocheredi():
    assert issubclass(Q.UzheVzyataError, Q.OcheredError)


# ───────────── 2. ПЕРЕЗАПУСК ОБХОДА ─────────────
def test_s2_perezapusk_obhoda_vtoraya_vydacha_okny_ne_uhodit_zadacha_ne_teryaetsya_posle_osvobodit_uhodit_drugomu(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая')
    Q.dobavit(c, 'Z501', 3, kto='c2', tekst='вторая')
    calls = []
    rows = krug(c, [stroka(okno_=A1)], vkl={'3'}, sost={}, calls=calls, teper=_t(7, 30))
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z500' and len(calls) == 1
    c.close()
    c2 = _q(tmp_path)      # «перезапуск»: новый процесс — новое соединение с той же базой и пустое состояние обхода (sost={}: «когда выдавали» не помнится)
    rows2 = krug(c2, [stroka(okno_=A1)], vkl={'3'}, sost={}, calls=calls, teper=_t(7, 31), vse=True)
    assert rows2[0]['itog'].startswith('не выдаю: у окна взята активная задача') and rows2[0]['itog'].endswith('блокирует Z500') and rows2[0]['z'] is None
    assert len(calls) == 1 and sost_zadach(c2) == {'Z500': 'vzyata', 'Z501': 'gotova'}      # ничего не потеряно и не раздвоено
    Q.osvobodit(c2, 'Z500', 'c2', 'окно a1 упало', teper=int(_t(7, 40)))
    rows3 = krug(c2, [stroka(okno_=A8)], vkl={'3'}, sost={}, calls=calls, teper=_t(7, 45))
    assert rows3[0]['itog'] == 'выдана' and rows3[0]['z'] == 'Z500'      # освобождённая — тому, кто просит (приоритет и номер те же: первая)
    assert len(calls) == 2 and 'p=work:remlab-a8;' in calls[1][1]
    assert [r['ispolnitel'] for r in Q.spisok(c2) if r['z'] == 'Z500'] == ['a8']
    assert sobytiya(c2, 'Z500') == ['dobavlena', 'vzyata', 'osvobozhdena', 'vzyata']


# ───────────── 3. ПУСТАЯ ОЧЕРЕДЬ ─────────────
def test_s3_pustaya_ochered_pusta_true_okny_nichego_net_v_stroke_direktoru_ochered_pusta_chuzhaya_ne_berutsya(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z400', 4, kto='c1', tekst='чужая очередь (направление 4)')
    Q.dobavit(c, 'Z700', 7, kto='a5', tekst='чужая очередь (направление 7)')
    a1 = stroka(okno_=A1, mins=22, n='3')
    calls = []
    rows = krug(c, [a1], vkl={'3'}, calls=calls)
    assert len(rows) == 1 and rows[0]['napr'] == '3' and rows[0]['pusta'] is True and rows[0]['z'] is None and rows[0]['hod'] is None
    assert rows[0]['itog'] == 'очередь направления 3 пуста' and calls == []
    assert sost_zadach(c) == {'Z400': 'gotova', 'Z700': 'gotova'}      # чужое направление не тронуто
    pustye = {str(r['napr']) for r in rows if r['pusta']}
    k, tx = O.bez_vydachi([a1], '[07:00] x\n', VED7, {'a1': '3'}, _t(7, 30), pustye=pustye)
    assert k == 'dir bez-vydachi' and '№3 (очередь пуста): a1 22 мин' in tx and '\n' not in tx
    assert '(очередь пуста)' not in O.bez_vydachi([a1], '[07:00] x\n', VED7, {'a1': '3'}, _t(7, 30))[1]      # без пометки — не пишем «пуста» зря
    assert '№3 (очередь пуста)' not in O.bez_vydachi([a1], '[07:00] x\n', VED7, {'a1': '3'}, _t(7, 30), pustye={'4'})[1]      # пуста чужая очередь — про №3 не пишем


def test_s3_pustaya_ochered_v_suhom_rezhime_tozhe_pusta_i_nichego_ne_otpravleno(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z400', 4, kto='c1')
    calls = []
    rows = krug(c, [stroka(okno_=A1, n='3')], vkl=None, calls=calls)      # файла «включено» нет — сухо
    assert rows[0]['itog'] == 'сухо: очередь направления 3 пуста' and rows[0]['pusta'] is True and rows[0]['z'] is None
    assert calls == [] and sost_zadach(c) == {'Z400': 'gotova'}


def test_s3_zadacha_chuzhogo_napravleniya_ne_beryotsya_dazhe_pri_vkl_all(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z400', 4, kto='c1', prioritet=1)      # приоритет выше, но направление другое
    Q.dobavit(c, 'Z500', 3, kto='c2', prioritet=9)
    rows = krug(c, [stroka(okno_=A1, n='3')], vkl={'all'})
    assert rows[0]['z'] == 'Z500' and sost_zadach(c) == {'Z400': 'gotova', 'Z500': 'vzyata'}


# ───────────── 4. ОКНО «ЖДЁТ КНОПКУ» (часть 2, r14: строку «ЖДУ … до ЧЧ:ММ» пишет само окно) ─────────────
def test_s4_zhdu_knopku_do_sroka_vydachi_net_posle_sroka_est(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    hod = HOD_TIHIJ + '[07:20] a1 ЖДУ кнопку владельца · до 09:30\n'
    calls = []
    rows = krug(c, [stroka(okno_=A1, mins=30)], hod_tekst=hod, vkl={'3'}, calls=calls, teper=_t(7, 30))      # срок не прошёл
    assert rows == [] and calls == [] and sost_zadach(c) == {'Z500': 'gotova'}
    rows2 = krug(c, [stroka(okno_=A1, mins=30)], hod_tekst=hod, vkl={'3'}, calls=calls, teper=_t(9, 29))      # за минуту до срока — ещё ждёт
    assert rows2 == [] and calls == []
    rows3 = krug(c, [stroka(okno_=A1, mins=30)], hod_tekst=hod, vkl={'3'}, calls=calls, teper=_t(9, 31))      # срок прошёл — выдача как обычно
    assert rows3[0]['itog'] == 'выдана' and rows3[0]['z'] == 'Z500' and len(calls) == 1


def test_s4_zhdu_pro_a1_ne_zaderzhivaet_a10(tmp_path):      # верно и до части 2 (охранник: ожидание одного окна не должно останавливать выдачу другому)
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    hod = HOD_TIHIJ + '[07:20] a1 ЖДУ кнопку владельца · до 09:30\n'
    rows = krug(c, [stroka(okno_='work:remlab-a10', mins=30)], hod_tekst=hod, vkl={'3'}, teper=_t(7, 30))
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z500'


# ───────────── 5. СКВОЗНОЙ ЦИКЛ ─────────────
def test_s5_gotova_vydana_sdana_prinyata_sleduyushchaya_tomu_zhe_oknu_vozvrashchyonnaya_pervoj_prichina_v_tekste(tmp_path):
    c = _q(tmp_path)
    for z in ('Z500', 'Z501', 'Z502'):
        Q.dobavit(c, z, 3, kto='c2', tekst=f'задача {z}')
    sost, calls = {}, []
    a1 = stroka(okno_=A1)
    rows = krug(c, [a1], vkl={'3'}, sost=sost, calls=calls, teper=_t(7, 30))      # готова → выдана
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z500' and sost_zadach(c, 3) == {'Z500': 'vzyata', 'Z501': 'gotova', 'Z502': 'gotova'}
    Q.sdat(c, 'Z500', 'a1', 'сделано, тесты зелёные', teper=int(_t(7, 40)))      # окно сдаёт
    assert sost_zadach(c, 3)['Z500'] == 'na_priemke'
    Q.prinyat(c, 'Z500', 'c2', teper=int(_t(7, 45)))      # приёмка
    assert sost_zadach(c, 3)['Z500'] == 'prinyata'
    rows2 = krug(c, [a1], vkl={'3'}, sost=sost, calls=calls, teper=_t(7, 50))      # то же окно снова стоит — следующая
    assert rows2[0]['itog'] == 'выдана' and rows2[0]['z'] == 'Z501' and 'Z501' in calls[1][1] and 'возвращена' not in calls[1][1]
    assert [r['ispolnitel'] for r in Q.spisok(c) if r['z'] == 'Z501'] == ['a1'] and len(calls) == 2
    Q.sdat(c, 'Z501', 'a1', 'готово', teper=int(_t(8, 0)))
    Q.vernut(c, 'Z501', 'c2', 'нет рисунка у спины', teper=int(_t(8, 5)))      # приёмщик возвращает
    rows3 = krug(c, [a1], vkl={'3'}, sost=sost, calls=calls, teper=_t(8, 10))
    assert rows3[0]['itog'] == 'выдана' and rows3[0]['z'] == 'Z501'      # возвращённая — раньше свежей Z502 того же приоритета
    assert 'возвращена: нет рисунка у спины' in calls[2][1]      # причина видна в тексте окну
    assert 'ВЫДАЧА a1: Z501' in rows3[0]['hod'] and sost_zadach(c, 3) == {'Z500': 'prinyata', 'Z501': 'vzyata', 'Z502': 'gotova'}
    assert sobytiya(c, 'Z501') == ['dobavlena', 'vzyata', 'sdana', 'vozvrashchena', 'vzyata']


def test_s5_okno_s_sdannoj_zadachej_na_priemke_beryot_sleduyushchuyu_ne_zhdyot_priyomki(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.dobavit(c, 'Z501', 3, kto='c2')
    sost = {}
    krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 30))
    Q.sdat(c, 'Z500', 'a1', 'готово', teper=int(_t(7, 35)))      # приёмки ещё нет
    rows = krug(c, [stroka(okno_=A1)], vkl={'3'}, sost=sost, teper=_t(7, 50))
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z501' and sost_zadach(c) == {'Z500': 'na_priemke', 'Z501': 'vzyata'}


# ───────────── 6. main: --vydacha-suho и включённый файл ─────────────
def _main(tmp_path, monkeypatch, capsys, okna, argv=(), sost=None, hod='[18:00] c2 → директору: готово\n'):
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: hod)
    if sost is not None:
        (tmp_path / 'st.json').write_text(json.dumps(sost), encoding='utf-8')
    out = vyvod('18:05', *okna)
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append((m, k))
        if k.startswith('find '):
            return 0, '14\n', ''
        if m == 'algor' and k == 'bash -s':
            return 0, out, ''
        return 0, '', ''

    monkeypatch.setitem(sys.modules, 'napr', types.SimpleNamespace(zapusk=zapusk))
    assert O.main(list(argv)) == 0
    return capsys.readouterr().out, calls


def _vklyuchit(tmp_path, tekst):
    d = tmp_path / 'dom' / '.local' / 'state' / 'remlab'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'vydacha-napr.txt').write_text(tekst, encoding='utf-8')


def _okna_a8():
    return [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от c2] Z286')]


def _otpravki(calls, z):
    return [k for m, k in calls if m == 'algor' and 'send-keys' in k and z in k]


def _v_hod(calls, tekst):
    return [k for m, k in calls if m == 'pakardev' and 'hod_vremya.py' in k and tekst in k]


@pytest.mark.parametrize('fajl', [None, '3\n', 'all\n'])
def test_s6_vydacha_suho_nichego_ne_beryot_ne_shlyot_ne_pishet_dazhe_pri_vklyuchyonnom_fajle(tmp_path, monkeypatch, capsys, fajl):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая по плану')
    do = c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]
    if fajl:
        _vklyuchit(tmp_path, fajl)
    out, calls = _main(tmp_path, monkeypatch, capsys, _okna_a8(), argv=['--vydacha-suho'])
    assert 'выдача (сухо): окон к выдаче 1' in out and 'algor work:remlab-a8 (№3) — сухо: выдал бы Z500' in out
    assert not [k for m, k in calls if 'send-keys' in k or 'hod_vremya' in k or 'hod-zapis' in k]      # ни окну, ни в ХОД
    assert sost_zadach(c, 3) == {'Z500': 'gotova'} and c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0] == do
    assert not (tmp_path / 'st.json').exists()      # состояние обхода не пишется


def test_s6_vklyuchyono_odna_zadacha_odna_stroka_oknu_odna_stroka_vydacha_v_hod_klyuch_vyd_ne_dayot_povtor_cherez_5_min(tmp_path, monkeypatch, capsys):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая по плану')
    Q.dobavit(c, 'Z501', 3, kto='c2', tekst='вторая по плану')
    _vklyuchit(tmp_path, '3\n')
    okna = _okna_a8()
    out, calls = _main(tmp_path, monkeypatch, capsys, okna)
    assert 'выдача: algor work:remlab-a8 (№3) — выдана' in out
    assert len(_otpravki(calls, 'Z500')) == 1 and not _otpravki(calls, 'Z501')      # одна задача, одна строка окну
    assert len(_v_hod(calls, 'ВЫДАЧА a8: Z500')) == 1      # одна строка «ВЫДАЧА» в ХОД
    assert sost_zadach(c, 3) == {'Z500': 'vzyata', 'Z501': 'gotova'}
    st = json.loads((tmp_path / 'st.json').read_text(encoding='utf-8'))
    assert 'vyd algor work:remlab-a8' in st      # ключ повтора записан в состояние
    out2, calls2 = _main(tmp_path, monkeypatch, capsys, okna, sost=st)      # следующий обход (через минуту, не через 15)
    assert not _otpravki(calls2, 'Z501') and not _otpravki(calls2, 'Z500') and not _v_hod(calls2, 'ВЫДАЧА a8')
    assert not [ln for ln in out2.splitlines() if ln.startswith('выдача: algor') and 'не выдаю:' not in ln] and sost_zadach(c, 3) == {'Z500': 'vzyata', 'Z501': 'gotova'}


def test_s6_vklyuchyono_a_ochered_pusta_okny_nichego_net_hod_bez_vydachi_a_v_stroke_direktoru_ochered_pusta(tmp_path, monkeypatch, capsys):
    Q.dobavit(_q(tmp_path), 'Z400', 4, kto='c1')      # у направления 3 нет готовых, есть чужая
    _vklyuchit(tmp_path, 'all\n')
    out, calls = _main(tmp_path, monkeypatch, capsys, _okna_a8(), hod='[18:00] x\n')
    assert 'выдача: algor work:remlab-a8 (№3) — очередь направления 3 пуста' in out
    assert not _otpravki(calls, 'выдано обходом из очереди') and not _v_hod(calls, 'ВЫДАЧА a8')      # окну выдачи нет (обычный пинок лестницы — отдельное дело)
    assert len([k for m, k in calls if 'hod_vremya.py' in k and 'без ВЫДАЧИ' in k and '№3 (очередь пуста): a8' in k]) == 1


# ───────────── 7. ГРАНИЦЫ УСЛОВИЙ ВЫДАЧИ ─────────────
def test_s7_porog_10_min_9_ne_vydayom_10_vydayom(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    assert krug(c, [stroka(okno_=A1, mins=9)], vkl={'3'}) == [] and sost_zadach(c) == {'Z500': 'gotova'}
    assert krug(c, [stroka(okno_=A1, mins=None)], vkl={'3'}) == []
    assert krug(c, [stroka(okno_=A1, mins=10)], vkl={'3'})[0]['itog'] == 'выдана'
    assert O.VYDACHA_MIN == 10


def test_s7_okno_ne_prostoj_ne_trogayem(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    assert krug(c, [stroka(okno_=A1, mins=60, vid='zanyat')], vkl={'3'}) == [] and krug(c, [stroka(okno_=A1, mins=60, vid='zhdet')], vkl={'3'}) == []
    assert sost_zadach(c) == {'Z500': 'gotova'}


def test_s7_okna_odnomu_ne_chashche_15_min_14_net_15_da(tmp_path, monkeypatch):
    """Замок «не чаще раза в 15 мин» действует только когда очередь не прочиталась (aktivnye_okna → None); при чистом SQLite окно свободно сразу (Astra: SQLite определяет занятость)."""
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    k = 'vyd algor work:remlab-a1'
    assert O.VYDACHA_OKNU_MIN == 15
    assert krug(c, [stroka(okno_=A1)], vkl={'3'}, sost={k: _t(7, 30) - 14 * 60})[0]['itog'] == 'выдана'
    c2 = _q(tmp_path, 'q2.sqlite')
    Q.dobavit(c2, 'Z500', 3, kto='c2')
    monkeypatch.setattr(O, 'aktivnye_okna', lambda *a: None)
    assert krug(c2, [stroka(okno_=A1)], vkl={'3'}, sost={k: _t(7, 30) - 14 * 60}) == [] and sost_zadach(c2) == {'Z500': 'gotova'}
    rows = krug(c2, [stroka(okno_=A1)], vkl={'3'}, sost={k: _t(7, 30) - 15 * 60})
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z500'


def test_s7_okno_vedushchego_ne_poluchaet_vydachu(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 2, kto='a2')
    calls = []
    assert krug(c, [stroka(okno_='work:remlab-a2', mins=40, n='2')], vkl={'all'}, calls=calls) == [] and calls == [] and sost_zadach(c) == {'Z500': 'gotova'}
    assert krug(c, [stroka('router', 'рабочие:r13', mins=40, n='1')], vkl={'all'}, calls=calls) == [] and calls == []      # окна других ведущих — тоже


def test_s7_pinok_propusk_mashiny_ne_trogayem_drugie_mashiny_da(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    c7 = stroka('common', 'common:remlab-c7', mins=20)
    calls = []
    assert krug(c, [c7], vkl={'3'}, propusk={'common'}, calls=calls) == [] and calls == [] and sost_zadach(c) == {'Z500': 'gotova'}
    assert krug(c, [stroka('algor', A1, mins=20)], vkl={'3'}, propusk={'common'})[0]['itog'] == 'выдана'      # propusk — у машины, не у всех
    Q.dobavit(c, 'Z501', 3, kto='c2')
    assert krug(c, [c7], vkl={'3'}, propusk=())[0]['itog'] == 'выдана'


def test_s7_hod_pro_okno_za_15_min_vzyal_ili_vydacha_ne_vydayom_staroe_i_chuzhoe_ne_meshaet(tmp_path, monkeypatch):
    """15-мин запрет по строкам ХОД — только когда очередь не прочиталась; при чистом SQLite ХОД — журнал и выдачу не держит."""
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    t = _t(7, 30)
    for i, ln in enumerate(('[07:20] a1: ВЗЯЛ Z1 · до 08:30\n', '[07:20] c2 → a1: ВЫДАЧА a1: Z1\n')):      # SQLite чист — выдаём
        c1 = _q(tmp_path, f'q1-{i}.sqlite')
        Q.dobavit(c1, 'Z500', 3, kto='c2')
        assert krug(c1, [stroka(okno_=A1)], hod_tekst=HOD_TIHIJ + ln, vkl={'3'}, teper=t)[0]['itog'] == 'выдана', ln
    monkeypatch.setattr(O, 'aktivnye_okna', lambda *a: None)      # очередь не прочиталась — прежний запрет по ХОД
    for ln in ('[07:20] a1: ВЗЯЛ Z1 · до 08:30\n', '[07:20] c2 → a1: ВЫДАЧА a1: Z1\n', '[07:15] a1: ВЗЯЛ Z1\n'):      # 10 мин назад и ровно 15 мин
        assert krug(c, [stroka(okno_=A1)], hod_tekst=HOD_TIHIJ + ln, vkl={'3'}, teper=t) == [], ln
    assert sost_zadach(c) == {'Z500': 'gotova'}
    for i, ln in enumerate(('[07:14] a1: ВЗЯЛ Z1\n', '[07:20] a10: ВЗЯЛ Z1\n', '[07:20] a1: готово, сдал Z1\n')):      # 16 мин назад / другое окно (a10 ≠ a1) / нет слов ВЗЯЛ и ВЫДАЧА
        c2 = _q(tmp_path, f'q2-{i}.sqlite')
        Q.dobavit(c2, 'Z500', 3, kto='c2')
        assert krug(c2, [stroka(okno_=A1)], hod_tekst=HOD_TIHIJ + ln, vkl={'3'}, teper=t)[0]['itog'] == 'выдана', ln


def test_s7_hod_ne_prochitan_ili_ochered_nedostupna_nichego_ne_delayem(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    assert krug(c, [stroka(okno_=A1)], hod_tekst='', vkl={'3'}) == [] and krug(c, [stroka(okno_=A1)], hod_tekst=None, vkl={'3'}) == []
    assert O.vydacha_kruga([stroka(okno_=A1)], VED7, {}, HOD_TIHIJ, lambda *a: 0, {}, _t(7, 30), vkl={'3'}, Q=None, c=None) == []
    assert sost_zadach(c) == {'Z500': 'gotova'}


def test_s7_slabyj_priznak_napravleniya_ne_vydayot_chuzhuyu_ochered(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z400', 4, kto='c1')
    Q.dobavit(c, 'Z500', 3, kto='c2')
    calls = []
    rows = krug(c, [stroka(okno_='work:remlab-a11', n='4', z='Z163')], vkl={'all'}, silno=False, calls=calls)      # направление — только по реестру Z (слабое), шапки нет
    assert rows[0]['itog'].startswith('не выдаю: направление окна определено слабым признаком') and rows[0]['z'] is None
    assert calls == [] and sost_zadach(c) == {'Z400': 'gotova', 'Z500': 'gotova'}


def test_s7_direktsiya_ne_vklyuchena_dlya_napravleniya_tolko_suho(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.dobavit(c, 'Z400', 4, kto='c1')
    calls = []
    assert krug(c, [stroka(okno_=A1, n='3')], vkl={'4'}, calls=calls)[0]['itog'] == 'сухо: выдал бы Z500' and calls == []      # включено другое направление
    assert krug(c, [stroka(okno_=A1, n='3')], vkl=set(), calls=calls)[0]['itog'] == 'сухо: выдал бы Z500' and calls == []
    assert krug(c, [stroka(okno_=A1, n='3')], vkl={'3'}, suho=True, calls=calls)[0]['itog'] == 'сухо: выдал бы Z500' and calls == []      # включено, но круг сухой
    assert sost_zadach(c) == {'Z400': 'gotova', 'Z500': 'gotova'}


def test_s7_ne_doshlo_zadacha_snova_gotova_para_v_zaprete_15_min_a_taimaut_20_zadacha_ostayotsya_u_okna(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    sost = {}
    rows = krug(c, [stroka(okno_=A1)], vkl={'3'}, rc=5, sost=sost, teper=_t(7, 30))
    assert rows[0]['itog'].startswith('не дошла:') and rows[0]['hod'] is None and sost_zadach(c) == {'Z500': 'gotova'} and Q.spisok(c)[0]['ispolnitel'] is None
    assert sost == {'par algor work:remlab-a1 Z500': _t(7, 30)}      # пара окно+Z в запрете на 15 мин (само окно замком не держится)
    assert krug(c, [stroka(okno_=A1)], vkl={'3'}, rc=0, sost=sost, teper=_t(7, 44)) == []      # единственная Z в запрете
    assert krug(c, [stroka(okno_=A1)], vkl={'3'}, rc=0, sost=sost, teper=_t(7, 45))[0]['itog'] == 'выдана'
    c2 = _q(tmp_path, 'q-taimaut.sqlite')
    Q.dobavit(c2, 'Z500', 3, kto='c2')
    sost2 = {}
    rows2 = krug(c2, [stroka(okno_=A1)], vkl={'3'}, rc=20, sost=sost2, teper=_t(7, 30))
    assert 'ответ не получен' in rows2[0]['itog'] and rows2[0]['hod'].startswith('ВЫДАЧА a1: Z500') and sost_zadach(c2) == {'Z500': 'vzyata'}
    assert sost2['vyd algor work:remlab-a1'] == _t(7, 30)      # полное окно отдыха: строка могла дойти


def test_s7_isklyuchenie_posle_vzyat_zadacha_ne_povisaet_u_okna(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    with pytest.raises(OSError):
        krug(c, [stroka(okno_=A1)], vkl={'3'}, rc=OSError('ssh упал'))
    assert sost_zadach(c) == {'Z500': 'gotova'} and Q.spisok(c)[0]['ispolnitel'] is None
