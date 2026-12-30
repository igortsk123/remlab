"""Z180-n33ф2 ч.2(б) (r14): «ЖДУ <что> · до ЧЧ:ММ» в ХОД — окно ждёт слот/кнопку/влив, выдача кодом до срока ему не делается (obhod_rabochie.zhdu_do + вызов в vydacha_kruga).
Сценарии: формы времени, полночь, регистр, граница имени окна, срок без времени/в прошлом, последняя строка решает, ВЗЯЛ со сроком, СДАЛ снимает, потолок, интеграция с выдачей. Только tmp-база (OCHERED_DB)."""
import datetime as _dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def domashnyaya_papka_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def t(chas, minuta):
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def zh(hod, okno, chas, minuta, **kw):
    return O.zhdu_do(hod, okno, t(chas, minuta), **kw)


# ---- zhdu_do: сам разбор ----

def test_zhdu_do_sroka_derzhit_posle_sroka_net():
    h = '[08:00] a1 №3: ЖДУ слот 3 · до 08:30\n'
    assert zh(h, 'a1', 8, 10) and zh(h, 'a1', 8, 29)
    assert not zh(h, 'a1', 8, 30) and not zh(h, 'a1', 8, 31) and not zh(h, 'a1', 9, 0)


@pytest.mark.parametrize('metka', ['[08:00] a1', '08:00 a1', 'Wed 30.12 08:00 a1', '[30.12 08:00] a1', '30.12 08:00 a1', '[08:00] [a1]', '08:00 ХОД a1 → c2'])
def test_formy_vremeni_i_avtora(metka):
    h = metka + ' ЖДУ кнопку владельца · до 08:30\n'
    assert zh(h, 'a1', 8, 10) and not zh(h, 'a1', 8, 40)


def test_cherez_polnoch():
    h = '[23:50] a1 ЖДУ слот · до 00:30\n'
    assert zh(h, 'a1', 0, 10) and zh(h, 'a1', 23, 55) and not zh(h, 'a1', 0, 30) and not zh(h, 'a1', 0, 45)


@pytest.mark.parametrize('slovo', ['жду', 'Жду', 'ЖДУ', 'жДу'])
def test_registr_slova_zhdu_i_sroka(slovo):
    assert zh(f'[08:00] a1 {slovo} слот · ДО 08:30\n', 'a1', 8, 10)
    assert zh(f'[08:00] a1 {slovo} слот · до 08:30\n', 'a1', 8, 10)


def test_slovo_zhdu_tolko_celym_slovom():
    assert not zh('[08:00] a1 дождусь слота · до 08:30\n', 'a1', 8, 10)      # «дождусь» ≠ «жду»
    assert not zh('[08:00] a1 ждём слот · до 08:30\n', 'a1', 8, 10)


def test_granitsa_imeni_okna_a1_ne_a10_i_zhdu_pro_a1_ne_derzhit_a10():
    h = '[08:00] a10 ЖДУ слот · до 08:30\n'
    assert zh(h, 'a10', 8, 10) and not zh(h, 'a1', 8, 10)                       # a10 держит себя, не a1
    h = '[08:00] a1 ЖДУ слот · до 08:30\n'
    assert zh(h, 'a1', 8, 10) and not zh(h, 'a10', 8, 10) and not zh(h, 'a', 8, 10) and not zh(h, 'c1', 8, 10)
    h = '[08:00] a5 ЖДУ ответа a1 · до 08:30\n'      # ждёт кто-то другой «про a1» — a1 не держим
    assert zh(h, 'a5', 8, 10) and not zh(h, 'a1', 8, 10)
    h = '[08:00] c2 ЖДУ a1 · до 08:30\n'      # «ЖДУ <окно>» — ждёт c2, а не a1
    assert not zh(h, 'a1', 8, 10) and zh(h, 'c2', 8, 10)
    h = '[08:00] a8 → c1, a1, c2 · ЖДУ слот · до 08:30\n'      # адресат стрелки не автор
    assert zh(h, 'a8', 8, 10) and not zh(h, 'a1', 8, 10)
    assert not zh('[08:00] a1-x ЖДУ слот · до 08:30\n', 'a1', 8, 10) and not zh('[08:00] ra1 ЖДУ слот · до 08:30\n', 'a1', 8, 10)


def test_srok_bez_vremeni_ili_v_proshlom_ne_zhdet():
    assert not zh('[08:00] a1 ЖДУ слот\n', 'a1', 8, 10)
    assert not zh('[08:00] a1 ЖДУ слот · до обеда\n', 'a1', 8, 10)
    assert not zh('[08:00] a1 ЖДУ слот · до 07:30\n', 'a1', 8, 10)      # срок раньше самой строки — прошлое
    assert not zh('[08:00] a1 ЖДУ слот · до 08:00\n', 'a1', 8, 0)      # срок = время строки — уже вышел
    assert not zh('', 'a1', 8, 10) and not zh(None, 'a1', 8, 10)
    assert not zh('a1 ЖДУ слот · до 08:30 (без метки времени)\n', 'a1', 8, 10)      # строка без времени игнорируется


def test_posledniaya_stroka_zhdu_reshaet():
    h = '[08:00] a1 ЖДУ слот · до 09:00\n[08:05] a1 ЖДУ слот · до 08:10\n'
    assert zh(h, 'a1', 8, 7) and not zh(h, 'a1', 8, 12)      # поздняя строка короче — решает она
    h = '[08:00] a1 ЖДУ слот · до 08:10\n[08:05] a1 ЖДУ слот · до 09:00\n'
    assert zh(h, 'a1', 8, 30)
    h = '[08:00] a1 ЖДУ слот · до 09:00\n[08:05] a1 ЖДУ слот\n'      # поздняя без срока — ожидание снято
    assert not zh(h, 'a1', 8, 10)
    h = '[08:00] a1 ЖДУ слот · до 09:00\n[08:05] a2 ЖДУ что-то · до 08:10\n'      # чужая строка окна не трогает
    assert zh(h, 'a1', 8, 30)


def test_srok_tolko_do_chch_mm_v_konce_stroki():
    assert zh('[08:00] a1 ЖДУ слот 3 · до 08:30\n', 'a1', 8, 10) and not zh('[08:00] a1 ЖДУ слот 3 · до 08:30\n', 'a1', 8, 31)
    assert zh('[08:00] a1 ЖДУ слот 3 до 08:30.\n', 'a1', 8, 10) and zh('[08:00] a1 ЖДУ слот 3 (до 08:30)\n', 'a1', 8, 10)      # точка/скобка в конце — ок
    assert zh('[08:00] a1 ЖДУ слот 3 до 30.12 08:30\n', 'a1', 8, 10)      # с датой
    assert not zh('[08:00] a1 ЖДУ слот 3 · 08:30\n', 'a1', 8, 10)      # без слова «до» — не срок
    assert not zh('[08:00] a1 ЖДУ слот 3 · срок 08:30\n', 'a1', 8, 10)      # «срок» — не форма ЖДУ
    assert not zh('[08:00] a1 ЖДУ слот 3 · до 08:30 и ещё слова\n', 'a1', 8, 10)      # не в конце строки


def test_zhivaya_stroka_a5w2_0830_ne_derzhit():
    h = ('08:30 a5w2 → r12, a5 · ЖДУ: очереди у меня нет, в plan-zadach.md пунктов №7 без ведущего нет (grep пуст). Сданы и ждут приёмки: Z183-sinhr цикл 2 (feb02af2f, a1), '
         'Z183-zamer (bfe5dcabb, a4 смотрит, срок 09:00). v-main на origin/main b519e39cb — смотри выше строку ИТОГО. Следующий пункт не придумываю; дай задачу или слово по ❓ '
         '(шапка svod-14-dyry: 12 вручную или чинить сверку; Z289 --apply; удаление z225/out и a5w2-z362).\n')
    assert not zh(h, 'a5w2', 8, 40) and not zh(h, 'a5w2', 8, 31)


def test_dva_sroka_v_stroke_beryotsya_naibolshij():
    h = '[08:00] a1 ЖДУ слот до 08:20, потом кнопку · до 09:00\n'
    assert zh(h, 'a1', 8, 30) and not zh(h, 'a1', 9, 1)


def test_vzyal_so_srokom_ne_ozhidanie_i_ne_snimaet_zhdu():
    assert not zh('[07:56] a5w1 ВЗЯЛ Z400 · срок 08:40 · своё\n', 'a5w1', 8, 10)      # ВЗЯЛ держит только hod_pro_okno (15 мин), срок ВЗЯЛ — не ожидание
    assert not zh('[07:56] [a5w1] ВЗЯЛ Z400 · 08:40\n', 'a5w1', 8, 10)
    h = '[08:00] a1 ЖДУ слот · до 09:00\n[08:20] a1 ВЗЯЛ Z5 · срок 08:50\n'
    assert zh(h, 'a1', 8, 30)      # новая ВЗЯЛ ожидание слота не отменяет (слот всё равно ждём)


def test_sdal_snimaet_tolko_svoya_z_i_svoe_okno():
    h = '[07:56] a1 ЖДУ слот для Z400 · до 08:40\n'
    assert zh(h, 'a1', 8, 10)
    assert not zh(h + '[08:05] a1 СДАЛ Z400 · отчёт\n', 'a1', 8, 10)
    assert zh(h + '[08:05] a1 СДАЛ Z111 · другая\n', 'a1', 8, 10)      # сдана другая Z
    assert zh(h + '[08:05] c1 принял: a1 СДАЛ Z400\n', 'a1', 8, 10)      # чужая строка
    assert zh(h + '[08:05] a1 готово к приёмке, закрыт хвост\n', 'a1', 8, 10)      # маленькие слова не сигнал
    assert not zh('[08:00] a1 ЖДУ слот · до 08:40\n[08:05] a1 ГОТОВО\n', 'a1', 8, 10)      # у ЖДУ без Z снимает любое СДАЛ/ГОТОВО окна
    assert zh(h + '[08:05] a1 СДАЛ Z400 · ЖДУ слот для Z401 · до 09:00\n', 'a1', 8, 10)      # сдал и снова ждёт — новая строка решает


def test_potolok_3_chasa_ot_stroki():
    h = '[02:00] a1 ЖДУ слот · до 10:00\n'      # срок на 8 ч вперёд — держим только 3 ч от строки
    assert zh(h, 'a1', 4, 59) and not zh(h, 'a1', 5, 1)
    assert zh(h, 'a1', 8, 0, potolok=600) and not zh(h, 'a1', 5, 1, potolok=60)
    h = '[20:00] a1 ЖДУ слот · до 06:00\n'      # срок на 10 ч вперёд (в пределах 12 ч — не «вчерашний») и потолок 3 ч от строки
    assert zh(h, 'a1', 22, 59) and not zh(h, 'a1', 23, 1)


# ---- интеграция: vydacha_kruga ----

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}


def stroka(okno, mins=12, n='3'):
    return dict(mashina='algor', okno=f'work:remlab-{okno}', vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def vyd(tmp_path, okno, hod_tekst, teper, c=None):
    c = c or Q.otkryt(str(tmp_path / 'q.sqlite'))
    calls = []
    sost = {}
    rows = O.vydacha_kruga([stroka(okno)], VED7, {}, hod_tekst, lambda m, k, v='': calls.append((m, k)) or 0, sost, teper, vkl={'3'}, Q=Q, c=c)
    return rows, calls, c


def test_vydacha_ne_idyot_poka_zhdu_do_sroka_i_idyot_posle(tmp_path):
    c = Q.otkryt(str(tmp_path / 'q.sqlite'))
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая')
    h = '[07:00] a1 ЖДУ слот 3 · до 08:00\n'
    rows, calls, _ = vyd(tmp_path, 'a1', h, t(7, 30), c)
    assert [r['itog'] for r in rows if not r.get('molch')] == [] and calls == [] and Q.spisok(c, napr=3)[0]['sost'] == 'gotova'
    assert len(rows) == 1 and rows[0]['itog'].startswith('не выдаю: окно ждёт срока')      # Z180-vydacha-molch: не молчим
    rows, calls, _ = vyd(tmp_path, 'a1', h, t(8, 5), c)      # срок прошёл — как обычно
    assert len(rows) == 1 and rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z500' and len(calls) == 1
    assert Q.spisok(c, napr=3)[0]['sost'] == 'vzyata'


def test_zhdu_pro_a1_ne_zaderzhivaet_a10_v_vydache(tmp_path):
    c = Q.otkryt(str(tmp_path / 'q.sqlite'))
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая')
    rows, calls, _ = vyd(tmp_path, 'a10', '[07:00] a1 ЖДУ слот 3 · до 08:00\n[07:10] a5 ЖДУ ответа a10 · до 08:00\n', t(7, 30), c)
    assert len(rows) == 1 and rows[0]['itog'] == 'выдана' and len(calls) == 1


def test_vzyal_so_srokom_starshe_15_min_ne_derzhit_vydachu_kak_i_ranshe(tmp_path):
    c = Q.otkryt(str(tmp_path / 'q.sqlite'))
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая')
    rows, calls, _ = vyd(tmp_path, 'a1', '[07:00] a1 ВЗЯЛ Z400 · срок 08:40\n', t(7, 30), c)      # 30 мин назад — старое поведение n36 не менялось
    assert len(rows) == 1 and rows[0]['itog'] == 'выдана' and len(calls) == 1


# ---- bez_vydachi: окно, которое ждёт, в «стоят без ВЫДАЧИ» не попадает ----

def bv(okna, hod_tekst, teper=None):
    stroki = [dict(stroka(o, mins=m), mashina='algor') for o, m in okna]
    return O.bez_vydachi(stroki, hod_tekst, VED7, {'a1': '3', 'a10': '3'}, teper or t(7, 30))


def test_bez_vydachi_ne_pishet_okno_kotoroe_zhdyot_a_ostalnyh_pishet():
    h = '[07:05] c2 → директору: готово\n[07:20] a1 №3: ЖДУ слот 3 · до 08:00\n'
    k, tx = bv([('a1', 22), ('a10', 17)], h)
    assert k == 'dir bez-vydachi' and '1 окон' in tx and 'a10 17 мин' in tx and 'a1 22' not in tx      # a1 ждёт, a10 — нет (a1 ≠ a10)
    assert bv([('a1', 22)], h) is None      # ждёт единственное — строки директору нет


def test_bez_vydachi_posle_sroka_zhdu_okno_snova_v_spiske():
    h = '[07:05] c2 → директору: готово\n[07:20] a1 №3: ЖДУ слот 3 · до 08:00\n'
    assert bv([('a1', 60)], h, t(7, 59)) is None
    k, tx = bv([('a1', 60)], h, t(8, 1))
    assert k == 'dir bez-vydachi' and 'a1 60 мин' in tx
    k, tx = bv([('a1', 22)], '[07:05] c2 → директору: готово\n[07:20] a1 ЖДУ слот\n')      # без срока — не ждёт
    assert 'a1 22 мин' in tx


# ---- --vydacha-suho ничего не пишет: zhdet-proverok.json не трогаем; обычный круг — пишет ----

def test_suho_ne_pishet_zhdet_a_obychnyj_krug_pishet(tmp_path, monkeypatch, capsys):
    import types
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    monkeypatch.setattr(O, 'opros', lambda zv, nuzhno, du: ([], []))
    monkeypatch.setattr(O, 'git_config_strazh', lambda zv: None)
    zapisi = []
    monkeypatch.setattr(O, 'zapisat_zhdet', lambda sl: zapisi.append(sl))
    monkeypatch.setitem(sys.modules, 'napr', types.SimpleNamespace(zapusk=lambda *a, **k: (0, '', '')))
    assert O.main(['--vydacha-suho']) == 0 and zapisi == []
    assert O.main(['--json']) == 0 and len(zapisi) == 1
