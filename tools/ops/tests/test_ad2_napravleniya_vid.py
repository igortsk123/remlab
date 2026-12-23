"""AD2 · вид сводки по направлениям (план советника 23.12, шаг 3): на направление 2–4 строки, предел 45 строк и 3 800 знаков, «по задачам» — в /plan.
Режим `svodka_napravleniya` (resheniya.py): по умолчанию тень — владельцу текст прежний; `vkl` — новый вид. Запуск:
`python -m pytest tools/ops/tests/test_ad2_napravleniya_vid.py -q -p no:cacheprovider`."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use и путь к ad2 — там)
from test_ad2_napravleniya import NOW, razobrat, sostav_dict, zz  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import import_tekushchee as imp  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import napravleniya as ng  # noqa: E402
import resheniya  # noqa: E402
import sostav as sg  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402
import svodka_shablon as shb  # noqa: E402

KEM = {'kem': 'директор', 'kogda': '2026-12-22', 'tg': '5846'}
PROSHEL = {'kogda': '2026-12-23 11:00', 'kem': 'д', 'postavil': '2026-12-22 10:00'}


def gotov(d, prinyatye=None, rows=None):
    rows = rows or zz()
    return sg.gotovnost(d, prinyatye or {}, {r['id'] for r in rows}, rows), rows


def bl(d, uroven=0, prezhde=None, prinyatye=None, rows=None, cikly=()):
    g, rows = gotov(d, prinyatye, rows)
    return ng.bloki(d, g, rows, list(cikly), NOW, prezhde, uroven)


# ── блоки: формат строк ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_blok_chetyre_stroki_format_i_skrytoe_prochee():
    d = sostav_dict()
    d['napravleniya'][0]['orientir'] = dict(PROSHEL)
    L = bl(d, prezhde={'Z2': 60, 'Z4': 0})
    assert L == [
        '1. Покраска — 46% · ориентир сегодня 11:00 · принято 0 из 2',
        'Делаем: что делаем Z1. Цель: модели как фото товара.',
        '❗ ориентир прошёл сегодня 11:00, новый не поставлен',
        'Новое: закончено вторая сотня.',
        '2. Диапазоны — 0% · ориентира нет · принято 0 из 1',
        'Делаем: что делаем Z4. Цель: без журнала нельзя.',
        '3. Админ — задач пока нет',
        'Делаем: план ещё пишется. Цель: вы видите IP.']
    assert not any('Готовое' in x or 'старое' in x for x in L)                                              # «прочее» в коротком виде нет


def test_uroven_1_bez_novogo_i_uroven_2_odna_stroka():
    d = sostav_dict()
    d['napravleniya'][0]['orientir'] = dict(PROSHEL)
    L1 = bl(d, 1, prezhde={'Z2': 60})
    assert not any(x.startswith('Новое') for x in L1) and any(x.startswith('❗') for x in L1) and len(L1) == 7
    L2 = bl(d, 2, prezhde={'Z2': 60})
    assert L2 == ['1. Покраска — 46% · ориентир сегодня 11:00 · принято 0 из 2 · ❗ ориентир прошёл сегодня 11:00, новый не поставлен',
                  '2. Диапазоны — 0% · ориентира нет · принято 0 из 1', '3. Админ — задач пока нет']


def test_po_tempu_preduprezhdenie_v_bloke():
    d = sostav_dict()
    d['napravleniya'][1]['orientir'] = {'kogda': '2026-12-23 14:00', 'kem': 'д', 'postavil': '2026-12-23 10:00'}
    cikly = [(NOW.isoformat(), json.dumps({'reestr': {'Z4': 50}})), ((NOW - timedelta(hours=1)).isoformat(), json.dumps({'reestr': {'Z4': 40}}))]
    L = bl(d, rows=zz(Z4=50), cikly=cikly)
    assert '⚠ по темпу не успеваем к ориентиру' in L and '2. Диапазоны — 50% · ориентир сегодня 14:00 (по темпу 17:05) · принято 0 из 1' in L


def test_vse_prinyato_i_zhdyot_priemki():
    d = sostav_dict()
    assert 'Делаем: ждёт приёмки. Цель: модели как фото товара.' in bl(d, rows=zz(Z1=100, Z4=100))                                    # 100 % в реестре, приёмки нет
    L = bl(d, prinyatye={'Z1': {}, 'Z2': {}, 'Z4': {}}, rows=zz(Z1=100, Z4=100))
    assert '1. Покраска — 100% · ориентира нет · принято 2 из 2' in L and 'Делаем: всё принято. Цель: модели как фото товара.' in L


def test_glavnaya_zadacha_i_text_iz_8_kolonki():
    d = sostav_dict()
    d['napravleniya'][0]['glavnaya'] = 'Z2'
    rows = zz(Z2=40)
    rows[1]['chto'] = 'красим вторую сотню'
    assert 'Делаем: красим вторую сотню. Цель: модели как фото товара.' in bl(d, rows=rows)
    rows[1]['chto'] = ''
    assert 'Делаем: вторая сотня. Цель: модели как фото товара.' in bl(d, rows=rows)                    # нет 8-й колонки — слова из состава


def test_novoe_tolko_zakonchennoe():
    d = sostav_dict()['napravleniya'][0]
    d['bez_vesa'] = ['Z9']
    po_id = {r['id']: r for r in zz() + [dict(id='Z9', pr=100, chto='девятая', kto='', razdel='')]}
    assert ng.novoe(d, po_id, None) == [] and ng.novoe(d, po_id, {}) == []                                 # прошлого выпуска нет — не гадаем
    assert ng.novoe(d, po_id, {'Z2': 60}) == ['вторая сотня']
    assert ng.novoe(d, po_id, {'Z2': 100}) == []                                                          # уже было 100 — повторно не пишем
    assert ng.novoe(d, po_id, {'Z1': 50}) == []                                                           # Z1 не закончена
    assert ng.novoe(d, po_id, {'Z2': 99, 'Z9': 50}) == ['вторая сотня', 'девятая']                         # bez_vesa тоже
    assert ng.novoe(d, po_id, {'Z2': None}) == []                                                         # нет числа — пропуск


def test_novoe_bolshe_dvuh_svorachivaetsya():
    d = sostav_dict()
    d['napravleniya'][0]['etapy'] = [dict(z=f'Z{i}', chto=f'задача {i}', ves=10) for i in range(10, 13)]
    d['napravleniya'][0]['etapy'] += [dict(z='Z1', chto='первая', ves=10), dict(z='Z2', chto='вторая', ves=10)]
    d['napravleniya'][1]['etapy'][0]['ves'] = 20
    rows = zz(Z10=100, Z11=100, Z12=100)
    L = bl(d, rows=rows, prezhde={'Z10': 0, 'Z11': 0, 'Z12': 0})
    assert 'Новое: закончено задача 10; задача 11 … ещё 1.' in L


# ── выбор уровня по пределу ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_uroven_vybiraetsya_po_mestu():
    d = sostav_dict()
    g, rows = gotov(d)
    chistyj = shb.po_napravleniyam(['x'] * 5, g, d, rows, {'Z2': 50}, NOW, None, False)
    assert any(x.startswith('Новое') for x in chistyj)
    bez_novogo = shb.po_napravleniyam(['x'] * (sv.MAKS_STROK_SHABLON - 6), g, d, rows, {'Z2': 50}, NOW, None, False)
    assert not any(x.startswith('Новое') for x in bez_novogo) and any(x.startswith('Делаем') for x in bez_novogo)
    tesno = shb.po_napravleniyam(['x'] * (sv.MAKS_STROK_SHABLON - 3), g, d, rows, {'Z2': 50}, NOW, None, False)
    assert len(tesno) == 3 and not any(x.startswith('Делаем') for x in tesno)                              # одна строка на направление
    dlinnye = shb.po_napravleniyam(['я' * 1200] * 3, g, d, rows, {'Z2': 50}, NOW, None, False)             # места мало не по строкам, а по знакам
    assert len(dlinnye) == 3
    plan = shb.po_napravleniyam(['x'] * 200, g, d, rows, {'Z2': 50}, NOW, None, True)                      # /plan — без предела, полный уровень
    assert any(x.startswith('Новое') for x in plan)


def test_skrytoe_napravlenie_ne_risuetsya_nomera_ne_sdvigayutsya():
    d = sostav_dict()
    g, rows = gotov(d)
    L = ng.bloki(d, g, rows, [], NOW, None, 0, {'a'})                                                       # «Покраска» уже показана как «готово» (pokazano.py)
    assert L[0].startswith('2. Диапазоны') and not any('Покраска' in x or x.startswith('1. ') for x in L)


def test_bez_novogo_kogda_est_gotovoe_odin_raz():
    d = sostav_dict()
    g, rows = gotov(d)
    s_novym = shb.po_napravleniyam(['x'], g, d, rows, {'Z2': 50}, NOW, None, False)
    assert any(x.startswith('Новое') for x in s_novym)
    assert not any(x.startswith('Новое') for x in shb.po_napravleniyam(['x'], g, d, rows, {'Z2': 50}, NOW, None, False, bez_novogo=True))
    assert shb.po_napravleniyam(['x'], g, d, rows, {'Z2': 50}, NOW, None, False, skryt={'a'})[0].startswith('2. Диапазоны')


def test_vne_sostava_v_korotkom_i_ne_dubliruetsya_v_plan():
    d = sostav_dict()
    g, rows = gotov(d, rows=zz() + [dict(id='Z77', pr=10, chto='чужая', kto='', razdel='')])
    assert g['vne_bez_napr'] == ['Z77']
    kor = shb.po_napravleniyam(['x'], g, d, rows, None, NOW, None, False)
    assert kor[-1] == 'Вне состава, направление не назначено: Z77' and kor[-2] == ''
    assert not any(x.startswith('Вне состава') for x in shb.po_napravleniyam(['x'], g, d, rows, None, NOW, None, True))


# ── сквозь базу: режим, предел, /plan ────────────────────────────────────────────────────────────────────────────────────────────
NAPR9 = [('try', '/try надёжность', 'тур не падает', [('Z120', 9), ('Z114', 2), ('Z115', 2), ('Z75', 1)]),
         ('adm', 'Админ /try', 'вы видите IP', []),
         ('api', 'API партнёров', 'партнёры по API', [('Z119', 6)]),
         ('knop', 'Кнопка выкладки', 'на сайт только вашей кнопкой', [('Z101', 6), ('Z85', 1), ('Z102', 1)]),
         ('foto', 'Фото комнат в 3D', 'фото интерьера сами', [('Z87', 6), ('Z47', 3), ('Z82', 1)]),
         ('pokr', 'Покраска к6', 'модели как фото товара', [('Z54', 1), ('Z60', 4), ('Z99', 3), ('Z103', 2), ('Z116', 4)]),
         ('azure', 'Azure', 'дешевле проверки и видео', [('Z113', 5), ('Z117', 3), ('Z122', 2)]),
         ('rf', 'Связь из России', 'сайт в РФ и при отключениях', [('Z121', 3)]),
         ('ai', 'AI-директор', 'меньше ручной работы директора', [('Z76', 4), ('Z96', 1), ('Z104', 1), ('Z90', 1), ('Z94', 1)])]


def sostav9(proshel=False):
    n = [dict(id=i, nazvanie=nz, cel=cel, etapy=[dict(z=z, chto=f'длинная фраза про задачу {z}, чтобы строка была как у людей', ves=v) for z, v in et],
              **({'net_zadach': 'план пишет рабочий'} if not et else {}), **({'orientir': dict(PROSHEL)} if proshel and et else {})) for i, nz, cel, et in NAPR9]
    n.append(dict(id='prochee', nazvanie='Готовое', prochee=True, etapy=[dict(z='Z44', chto='правка плана', ves=100 - sum(v for *_, et in NAPR9 for _, v in et))]))
    return dict(utverzhdeno=dict(KEM), prinyato_po='reestr', napravleniya=n)


def baza(tmp_path, monkeypatch, d, rezhim='vkl', reestr=None, rost=0):
    """rost > 0 — два цикла: час назад все % реестра были на rost меньше (темп rost %/ч)."""
    monkeypatch.setenv('AD2_SOSTAV', str(tmp_path / 'sostav.json'))
    (tmp_path / 'sostav.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    if rezhim:
        (tmp_path / 'rezhimy.json').write_text(json.dumps({'svodka_napravleniya': rezhim}), encoding='utf-8')
    vhod = srez(tmp_path / 'vhod')
    ids = [e['z'] for n in d['napravleniya'] for e in n['etapy']]
    (vhod / 'zadachi-pokazano.txt').write_text('', encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    (vhod / 'zadachi.tsv').write_text(reestr or ''.join(
        f'{z}\tПотом\tсуть {z}\t{20 + (i * 7) % 70}\tр{i % 6}\t100\t-\tчто делаем по {z} простыми словами\n' for i, z in enumerate(ids)), encoding='utf-8')
    imp.import_folder(db, vhod)
    nab.sobrat(db, NOW, koren=str(tmp_path / 'dom'), okna={'algor': [], 'pakardev': []})
    if rost:                                                                    # прошлый цикл час назад: % реестра на rost меньше
        with s.tx(db) as c:
            profil, slot, snap = c.execute('SELECT profile, slot_utc, snapshot FROM cycles ORDER BY slot_utc DESC LIMIT 1').fetchone()
            p = json.loads(snap)
            p['reestr'] = {z: max(0, v - rost) for z, v in p['reestr'].items()}
            c.execute("INSERT INTO cycles(id, profile, slot_utc, state, snapshot) VALUES('c-prezhnij', ?, ?, 'done', ?)",
                      (profil, (NOW - timedelta(hours=1)).isoformat(), json.dumps(p)))
    return db


def tekst(db, shablon=True, md=True):
    with s.tx(db, True) as c:
        return sv.kratkaya_iz_bazy(c, NOW, md=md, shablon=shablon)


@pytest.fixture(autouse=True)
def bez_seti(monkeypatch):
    monkeypatch.setenv('AD2_BEZ_SETI', '1')


def test_rezhim_po_umolchaniyu_ten_tekst_vladeltsu_prezhnij(tmp_path, monkeypatch):
    db = baza(tmp_path, monkeypatch, sostav9(), rezhim=None)
    assert resheniya.rezhimy()['svodka_napravleniya'] == 'ten' and sv.rezhim_po_napravleniyam() is False
    t = tekst(db, md=False)
    assert not any(x.startswith('Делаем:') for x in t) and any(x.startswith('1. /try надёжность | ') for x in t)            # прежний вид «N. Направление | P%»


def test_rezhim_vkl_novyj_vid_9_blokov_v_predele(tmp_path, monkeypatch):
    db = baza(tmp_path, monkeypatch, sostav9(proshel=True))                                                  # худший случай: у восьми направлений ориентир прошёл
    assert sv.rezhim_po_napravleniyam() is True
    t = tekst(db, md=False)
    for k in range(1, 10):
        assert sum(1 for x in t if x.startswith(f'{k}. ')) == 1, k
    assert not any(' | ' in x for x in t if x[:1].isdigit()) and not any(x.startswith('👷') for x in t) and not any('Готовое' in x for x in t)
    assert t.index('Детально:') < t.index(next(x for x in t if x.startswith('1. ')))
    assert sum(1 for x in t if x.startswith('❗ ориентир прошёл') or '❗ ориентир прошёл' in x) == 8
    p = tekst(db)                                                                                           # с экранированием — как уйдёт в Telegram
    assert len(p) <= sv.MAKS_STROK_SHABLON and sum(len(x) + 1 for x in p) <= sv.MAKS_ZNAKOV_SHABLON


def test_9_blokov_polnyj_uroven_kogda_mesta_hvataet(tmp_path, monkeypatch):
    db = baza(tmp_path, monkeypatch, sostav9())
    t = tekst(db, md=False)
    assert sum(1 for x in t if x.startswith('Делаем:')) == 9 and any('Цель: тур не падает.' in x for x in t)
    assert 'Делаем: план пишет рабочий. Цель: вы видите IP.' in t and '2. Админ /try — задач пока нет' in t
    assert 'Общая готовность проекта' in ' '.join(t)                                                         # общая готовность осталась


def test_plan_novye_bloki_i_po_zadacham(tmp_path, monkeypatch):
    db = baza(tmp_path, monkeypatch, sostav9())
    p = tekst(db, shablon='plan', md=False)
    assert 'По задачам:' in p and p.index('Детально:') < p.index('По задачам:')
    assert sum(1 for x in p if x.startswith('Делаем:')) == 9
    assert any(x.startswith('1. /try надёжность | ') for x in p[p.index('По задачам:'):])                      # прежний вид по задачам — в /plan
    assert any(x.startswith('Как считается готовность') for x in p)
    t = tekst(db, md=False)
    assert 'По задачам:' not in t


def test_tempo_iz_ciklov_bazy_v_stroke_napravleniya(tmp_path, monkeypatch):
    d = sostav9()
    d['napravleniya'][6]['orientir'] = {'kogda': '2026-12-24 09:00', 'kem': 'д', 'postavil': '2026-12-23 10:00'}                   # Azure
    db = baza(tmp_path, monkeypatch, d, rost=10)
    t = tekst(db, md=False)
    azure = next(x for x in t if x.startswith('7. Azure'))
    assert 'ориентир завтра 09:00 (по темпу ' in azure
    (tmp_path / 'b').mkdir()
    db2 = baza(tmp_path / 'b', monkeypatch, d)                                                               # цикл один — темпа нет, строка без скобок
    assert '(по темпу' not in next(x for x in tekst(db2, md=False) if x.startswith('7. Azure'))


def reestr_s(d, **pr):
    ids = [e['z'] for n in d['napravleniya'] for e in n['etapy']]
    return ''.join(f'{z}\tПотом\tсуть {z}\t{pr.get(z, 20 + (i * 7) % 70)}\tр{i % 6}\t100\t-\tчто делаем по {z} простыми словами\n' for i, z in enumerate(ids))


def vladeletsu(db, napr, gotovoe, tmp_path):
    (tmp_path / 'rezhimy.json').write_text(json.dumps({'svodka_napravleniya': napr, 'svodka_gotovoe': gotovoe}), encoding='utf-8')
    with s.tx(db, True) as c:
        return sv.kratkaya_iz_bazy(c, NOW, md=False, shablon=True, poluchatel='tg-test/1', gotovoe=gotovoe, pokaz={})


def test_vmeste_s_gotovym_odin_raz_zakrytoe_napravlenie_skryto(tmp_path, monkeypatch):
    d = sostav9()
    db = baza(tmp_path, monkeypatch, d, reestr=reestr_s(d, Z121=100))                                        # «Связь из России» закрыта (режим состава «по реестру»)
    assert any(x.startswith('8. Связь из России — 100%') for x in vladeletsu(db, 'vkl', 'ten', tmp_path))
    t = vladeletsu(db, 'vkl', 'vkl', tmp_path)
    assert not any(x.startswith('8. ') for x in t) and any(x.startswith('7. Azure') for x in t) and any(x.startswith('9. AI-директор') for x in t)   # номера не сдвинулись


def test_vmeste_s_gotovym_odin_raz_novoe_ne_dublirujet_sdelano(tmp_path, monkeypatch):
    d = sostav9()
    db = baza(tmp_path, monkeypatch, d, reestr=reestr_s(d, Z114=100), rost=10)                               # Z114 час назад была 90 %, теперь 100 %
    assert any(x.startswith('Новое: закончено') for x in vladeletsu(db, 'vkl', 'ten', tmp_path))
    assert not any(x.startswith('Новое') for x in vladeletsu(db, 'vkl', 'vkl', tmp_path))


def test_staryj_sostav_bez_novyh_poley_rabotaet_v_vkl(tmp_path, monkeypatch):
    d = sostav_dict()
    d['napravleniya'][2:] = []
    d['napravleniya'][0].pop('cel'), d['napravleniya'][1].pop('cel')
    d['napravleniya'][1]['etapy'][0]['ves'] = 50                                                            # без «Админ» и «Готового» сумма весов всё равно 100
    db = baza(tmp_path, monkeypatch, d)
    t = tekst(db, md=False)
    assert any(x.startswith('1. Покраска — ') for x in t) and any(x.startswith('Делаем: ') and 'Цель' not in x for x in t)


def test_net_sostava_vkl_ne_padaet(tmp_path, monkeypatch):
    db = baza(tmp_path, monkeypatch, sostav9())
    os.remove(tmp_path / 'sostav.json')
    t = tekst(db, md=False)
    assert 'Детально:' in t and not any(x.startswith('Делаем:') for x in t)                                   # состава нет — прежний вид «Детально»
