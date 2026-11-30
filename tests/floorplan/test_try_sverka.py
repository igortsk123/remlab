"""Сверка таблицы комнат /try с вектором plan.v1 (срез С5 плана try-skvoznoy-02; совет 88; владелец TG 1987): модуль `try_sverka`, только пометки.
Без сети, моделей и данных DEV (идёт в CI): синтетика — сетка 2×2 комнаты на осях стен, таблица рукописная.
  • сторона: расхождение ≥ 0,5 м — пометка (ровно 0,5 — пометка, 0,475 — нет); большая со большей, меньшая с меньшей; контур не прямоугольник — стороны не сверяются;
  • площадь — П7 сторожа как есть: полоса и пороги читаются из etazhi/storozh_rules.json (копий нет); цифра человека (src ruki) против вектора — только пометка, таблица и план не меняются;
  • `calc` не сверяется; балкон и малая комната — вне П7; чужая подпись (вне плана) — «не сверено», не пометка;
  • привязка: наложение по чернилам (fit.json) ПЕРВЫМ, если точное (доля ≥ 0,8); иначе по площадям (ОДИН масштаб на обе оси); нет — наложение
    с порогом надёжности; нет ничего — всё «не сверено» (не «пометок нет»); единицы см = м;
  • ВОСПРОИЗВЕДЕНИЕ сторожа: два реальных ответа сотни 2 (tests/floorplan/data/try_sverka/) — q по комнатам совпадает с `guard.json` сторожа до 2e-3, звонки (комнаты вне полосы) те же;
  • −контроли: сторона 0,475 не метит; без вычета толщины (по осям) граница сместилась бы."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import komnaty_tablica as KT  # noqa: E402
import try_sverka as TS  # noqa: E402

DATA = Path(__file__).resolve().parent / 'data' / 'try_sverka'
SR = TS.storozh_rules()
# 2×2 комнаты на осях: (x0, y0, x1, y1); стены по границам: внешние 0,40, внутренние 0,15 (типовые, как у П4/П7)
GRID = [(0, 0, 4, 3), (4, 0, 9, 3), (0, 3, 4, 6.5), (4, 3, 9, 6.5)]
NAMES = ['Комната', 'Кухня', 'Спальня', 'Гостиная']
# внутренняя площадь/сторона комнаты 0: 4×3 с наружными стенами слева/сверху и внутренними справа/снизу
IN0 = (4 - 0.2 - 0.075, 3 - 0.2 - 0.075)


def plan(rooms=GRID, names=NAMES, units='m', k=1.0, polys=None):
    walls = []
    for i, (x0, y0, x1, y1) in enumerate(rooms):
        for a, b, ext in (((x0, y0), (x1, y0), y0 == 0), ((x1, y0), (x1, y1), x1 == 9), ((x0, y1), (x1, y1), y1 == 6.5), ((x0, y0), (x0, y1), x0 == 0)):
            walls.append({'id': 'w%d' % (len(walls) + 1), 'from': [a[0] * k, a[1] * k], 'to': [b[0] * k, b[1] * k],
                          'kind': 'exterior' if ext else 'interior'})
    rs = []
    for i, (x0, y0, x1, y1) in enumerate(rooms):
        pg = (polys or {}).get(i) or [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        a = Polygon_area(pg)
        rs.append({'id': 'r%d' % (i + 1), 'name': names[i], 'polygon': [[x * k, y * k] for x, y in pg], 'area': a})                  # заявленная площадь — м², как её пишет читатель
    return {'version': 1, 'units': units, 'levels': [{'id': 'L0', 'walls': walls, 'openings': [], 'rooms': rs}]}


def Polygon_area(pg):
    s = 0.0
    for i in range(len(pg)):
        x1, y1 = pg[i]
        x2, y2 = pg[(i + 1) % len(pg)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def cell(v, src='plan'):
    return {'znach': v, 'src': src, 'plan': {'znach': v} if src in ('plan', 'ruki') else None}


def tab(rooms=GRID, areas=None, sides=None, drop=()):
    """Таблица: подпись в центре комнаты (сетка 0–1000 при 100 px на метр, лист 1000×1000)."""
    st = []
    for i, (x0, y0, x1, y1) in enumerate(rooms):
        if i in drop:
            continue
        a = (areas or {}).get(i, Polygon_area([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]))
        dl, sh = (sides or {}).get(i, (max(x1 - x0, y1 - y0), min(x1 - x0, y1 - y0)))
        st.append({'nomer': i, 'nazvanie': NAMES[i], 'pt': [round(50 * (x0 + x1)), round(50 * (y0 + y1))], 'dlina': cell(dl), 'shirina': cell(sh), 'ploshchad': cell(a)})
    return {'stroki': st, 'obshchaya': {'ploshchad': {'znach': None}}}


def run(t, p=None, **kw):
    kw.setdefault('sheet_px', (1000, 1000))
    return TS.sverit(t, p or plan(), **kw)


def row(res, nomer):
    return next(r for r in res['stroki'] if r['nomer'] == nomer)


# ── чистая сетка ─────────────────────────────────────────────────────────────────────────────────────────────

def test_chistaya_tablica_bez_pometok_i_privyazka_po_ploshchadyam():
    res = run(tab())
    assert res['pometki'] == [], res['pometki']
    assert res['privyazka']['kak'] == 'по площадям'
    assert res['itog']['strok_s_komnatoj'] == 4 and res['itog']['storon_sverino'] == 8 and res['itog']['ploshchadej_sverino'] == 4
    k = row(res, 0)['komnata']
    assert k['id'] == 'r1' and abs(k['storony_m'][0] - IN0[0]) < 1e-6 and abs(k['storony_m'][1] - IN0[1]) < 1e-6


def test_polosa_p7_brana_iz_pravil_storozha_bez_kopii():
    res = run(tab())
    assert res['p7']['polosa'] == [SR['p7g']['band']['lo'], SR['p7g']['band']['hi']]
    assert 'band' not in TS.rules() and 'p7g' not in TS.rules() and 'wall_thickness_m' not in TS.rules()


# ── стороны: порог 0,5 м ─────────────────────────────────────────────────────────────────────────────────────

def test_storona_rashoditsya_na_polmetra_metitsya_a_chut_men_she_net():
    d = IN0[0]
    for v, ozhid in ((d + 0.5, True), (d + 0.475, False), (d - 0.5, True), (d + 1.3, True)):
        res = run(tab(sides={0: (v, 3.0)}))
        pm = [p for p in res['pometki'] if p['vid'] == 'storona']
        assert bool(pm) == ozhid, (v, pm)
        if ozhid:
            assert pm[0]['pole'] == 'dlina' and pm[0]['nomer'] == 0 and pm[0]['komnata_plana'] == 'r1' and pm[0]['src'] == 'plan'
            assert 'в таблице' in pm[0]['tekst'] and 'на плане' in pm[0]['tekst']


def test_bolshaya_so_bolshey_a_menshaya_s_menshey():
    res = run(tab(sides={0: (3.0, 4.0)}))                       # таблица «ширина > длина»: сравниваем по размеру
    st = row(res, 0)['storony']
    assert st['dlina']['vektor'] > st['shirina']['vektor']
    assert st['dlina']['raznica_m'] > 0.5 and st['shirina']['raznica_m'] > 0.5            # 3,0 против 3,725 и 4,0 против 2,725


def test_bez_vycheta_tolshchiny_granitsa_byla_by_drugoj():
    """−контроль: печатная 4,0 (по осям) от внутренней 3,725 — на 0,275, не метка; 4,2 — 0,475, не метка; 4,5 — 0,775, метка (граница отсчитана от внутренних граней, не от осей)."""
    assert not [p for p in run(tab(sides={0: (4.0, 3.0)}))['pometki']]
    assert not [p for p in run(tab(sides={0: (4.2, 3.0)}))['pometki'] if p['vid'] == 'storona']
    assert [p for p in run(tab(sides={0: (4.5, 3.0)}))['pometki'] if p['vid'] == 'storona']


def test_kontur_ne_pryamougolnik_storony_ne_sveryayutsya_a_ploshchad_sveryaetsya():
    L = [(0, 0), (4, 0), (4, 1.5), (2, 1.5), (2, 3), (0, 3)]
    p = plan(polys={0: L})
    res = run(tab(areas={0: Polygon_area(L)}, sides={0: (4.0, 3.0)}), p)
    st = row(res, 0)['storony']
    assert st['dlina']['sverino'] is False and 'не прямоугольник' in st['dlina']['prichina']
    assert row(res, 0)['ploshchad']['sverino'] is True
    assert not [x for x in res['pometki'] if x['vid'] == 'storona' and x['nomer'] == 0]


def test_chisla_calc_i_znak_voprosa_ne_sveryayutsya():
    t = tab()
    t['stroki'][0]['dlina'] = {'znach': 9.9, 'src': 'calc', 'plan': None}
    t['stroki'][0]['shirina'] = {'znach': '?', 'src': None, 'plan': None}
    t['stroki'][1]['ploshchad'] = {'znach': 99.0, 'src': 'calc', 'plan': None}
    res = run(t)
    assert res['pometki'] == []
    assert row(res, 0)['storony']['dlina']['sverino'] is False and row(res, 0)['storony']['shirina']['sverino'] is False
    assert row(res, 1)['ploshchad']['sverino'] is False and 'посчитано' in row(res, 1)['ploshchad']['prichina']


# ── площадь: П7 ──────────────────────────────────────────────────────────────────────────────────────────────

def test_cifra_cheloveka_protiv_vektora_tolko_pometka_vhod_ne_menyaetsya():
    t = tab()
    t['stroki'][1]['ploshchad'] = {'znach': 8.0, 'src': 'ruki', 'plan': {'znach': 15.0}}       # человек исправил 15 → 8; лист говорил 15 (привязка идёт по листу)
    t0, p0 = copy.deepcopy(t), plan()
    res = run(t, p0)
    pm = [x for x in res['pometki'] if x['vid'] == 'ploshchad']
    assert len(pm) == 1 and pm[0]['nomer'] == 1 and pm[0]['src'] == 'ruki' and pm[0]['tablica'] == 8.0
    assert t == t0 and p0 == plan()                                                              # вход цел: ни таблицы, ни плана не правили
    assert row(res, 1)['pometki'] == ['ploshchad_p7']


def test_p7_menshe_trekh_cifr_ne_schitaetsya_prichina_stroki():
    res = run(tab(drop=(2, 3)), fit=None)                                                        # две подписи: по площадям привязки нет (нужно ≥ 3 пар)
    assert res['privyazka']['kak'] == 'не привязать'
    assert res['pometki'] == [] and all(r['komnata'] is None and r['ne_sverino'] for r in res['stroki'])
    assert res['itog']['est_sverennoe'] is False                                                 # «не сверено» ≠ «пометок нет»


def test_balkon_po_imeni_i_malaya_komnata_vne_p7():
    nm = ['Комната', 'Кухня', 'Спальня', 'Балкон']
    p = plan(names=nm)
    t = tab(areas={3: 3.5 * 5 * 0.3})                                                             # балкон: цифра у́же рисунка — но он вне П7
    res = run(t, p)
    r3 = row(res, 3)['ploshchad']
    assert r3['sverino'] is False and 'балкон' in r3['prichina']
    assert not [x for x in res['pometki'] if x['nomer'] == 3 and x['vid'] == 'ploshchad']


# ── привязка ─────────────────────────────────────────────────────────────────────────────────────────────────

FIT = {'found': 'fit', 'scale_px_per_unit_cm': 1.0, 'shift_px': [0.0, 0.0], 'inliers_share_le_3px': 0.9, 'flipy': False, 'rot_deg': 0.0, 'sheet_px': [1000, 1000]}


def test_bez_ploshchadej_privyazka_po_chernilam_a_ne_po_nikomu():
    res = run(tab(drop=(2, 3)), fit=FIT)
    assert res['privyazka']['kak'] == 'по чернилам'
    assert res['itog']['strok_s_komnatoj'] == 2
    assert res['p7'] is None and 'не считается' in row(res, 0)['ploshchad']['prichina']
    assert row(res, 0)['storony']['dlina']['sverino'] is True


def test_nenadezhnaya_podgonka_ne_beretsya():
    for bad in ({**FIT, 'inliers_share_le_3px': 0.2}, {**FIT, 'flipy': True}, {**FIT, 'found': 'start'}, {**FIT, 'rot_deg': 3.0}):
        assert run(tab(drop=(2, 3)), fit=bad)['privyazka']['kak'] == 'не привязать', bad


def test_chuzhaya_podpis_vne_plana_ne_sveryaetsya_i_ne_metka():
    t = tab()
    t['stroki'].append({'nomer': 9, 'nazvanie': 'Соседняя', 'pt': [990, 990], 'dlina': cell(5.0), 'shirina': cell(2.0), 'ploshchad': cell(10.0)})
    res = run(t)
    r9 = row(res, 9)
    assert r9['komnata'] is None and 'вне плана' in r9['ne_sverino'][0] and r9['pometki'] == []
    assert res['pometki'] == []


def test_stroka_iz_teksta_bez_podpisi_ne_sverena():
    t = tab()
    t['stroki'].append({'nomer': 7, 'nazvanie': 'Из текста', 'pt': None, 'iz_teksta': True, 'dlina': cell(3.0), 'shirina': cell(2.0), 'ploshchad': cell(6.0)})
    assert 'нет подписи' in row(run(t), 7)['ne_sverino'][0]


def test_edinicy_sm_dayut_tot_zhe_otvet():
    a = run(tab(sides={0: (5.0, 3.0)}))
    b = TS.sverit(tab(sides={0: (5.0, 3.0)}), plan(units='cm', k=100.0), sheet_px=(1000, 1000))
    assert [p['raznica_m'] for p in a['pometki']] == [p['raznica_m'] for p in b['pometki']] and a['pometki']
    assert TS.sverit(tab(), plan(units='furlong'), sheet_px=(1000, 1000))['itog']['est_sverennoe'] is False


# ── CLI ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_cli_pishet_json(tmp_path):
    (tmp_path / 't.json').write_text(json.dumps(tab(sides={0: (5.0, 3.0)})), encoding='utf-8')
    (tmp_path / 'p.json').write_text(json.dumps(plan()), encoding='utf-8')
    (tmp_path / 'f.json').write_text(json.dumps(FIT), encoding='utf-8')
    rc = TS.main(['--tablica', str(tmp_path / 't.json'), '--plan', str(tmp_path / 'p.json'), '--fit', str(tmp_path / 'f.json'), '--out', str(tmp_path / 'o.json')])
    o = json.loads((tmp_path / 'o.json').read_text(encoding='utf-8'))
    assert rc == 0 and o['versiya'] == 1 and o['itog']['pometok'] == 1 and len(o['pravila']) == 12


# ── воспроизведение сторожа на реальных ответах ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize('sid,total', [('ekb-10420768', 29.5), ('krasnodar-14775373', 38.0)])
def test_p7_sovpadaet_s_storozhem_na_realnyh_otvetah(sid, total):
    """q по комнатам = `п7_детали.qmap` из guard.json сторожа (ответы сотни 2, 28.11), звонки — те же комнаты; таблица — настоящий `komnaty_tablica.build` по labels5.
    Сторож привязывал по площадям, сверка — наложением по чернилам (оно точное: доля 0,94 и 0,96 ≥ 0,8 — первым, директор router 30.11): подписи легли
    в те же комнаты, П7 тот же."""
    l5 = json.loads((DATA / (sid + '.labels5.json')).read_text(encoding='utf-8'))
    pl = json.loads((DATA / (sid + '.plan.json')).read_text(encoding='utf-8'))
    fit = json.loads((DATA / (sid + '.fit.json')).read_text(encoding='utf-8'))
    g = json.loads((DATA / (sid + '.guard.json')).read_text(encoding='utf-8'))
    res = TS.sverit(KT.build(l5, None), pl, sheet_px=tuple(fit['sheet_px']), fit=fit, total=total)
    assert g['как'] == 'по площадям' and res['privyazka']['kak'] == 'по чернилам'
    mine = {k: v for k, v in res['p7']['qmap'].items()}
    assert set(mine) == set(g['qmap'])
    for k, v in g['qmap'].items():
        assert abs(mine[k] - v) < 2e-3, (k, mine[k], v)
    assert len([p for p in res['pometki'] if p['vid'] == 'ploshchad']) == len(g['vne'])
    assert sorted(p['tablica'] for p in res['pometki'] if p['vid'] == 'ploshchad') == sorted(x[1] for x in g['vne'])


# ── порядок привязки и один масштаб (директор router 30.11, совет 113 § 3) ─────────────────────────────────────

def test_tochnoe_nalozhenie_pervym_netochnoe_posle_ploshchadej():
    """Наложение по чернилам с долей ≥ fit_pervym_doli_3px — первым, даже когда пары площадей есть; ниже порога — по площадям;
    пар нет — наложение с порогом надёжности (−контроль: доля ниже fit_min_doli_3px — не привязать)."""
    PV = TS.rules()['privyazka']
    assert PV['fit_pervym_doli_3px'] == 0.8 and PV['fit_min_doli_3px'] == 0.5 and len(PV['_why_fit_pervym']) > 80
    assert run(tab(), fit={**FIT, 'inliers_share_le_3px': 0.8})['privyazka']['kak'] == 'по чернилам'
    assert run(tab(), fit={**FIT, 'inliers_share_le_3px': 0.79})['privyazka']['kak'] == 'по площадям'
    assert run(tab(drop=(2, 3)), fit={**FIT, 'inliers_share_le_3px': 0.6})['privyazka']['kak'] == 'по чернилам'
    assert run(tab(drop=(2, 3)), fit={**FIT, 'inliers_share_le_3px': 0.49})['privyazka']['kak'] == 'не привязать'


def test_po_ploshchadyam_odin_masshtab_na_obe_osi():
    """Пары площадей — один масштаб: на точной сетке (100 px на метр) ax = ay = 0,01, все 4 подписи в своих комнатах. Лист, растянутый по Y
    на 25 % (как сдвиг nVWykO), лист НЕ «дотягивает»: масштаб общий, и комната внизу не получает чужую подпись. В правилах нет отношения осей."""
    PV = TS.rules()['privyazka']
    assert 'otnoshenie_osej' not in PV and len(PV['_why_odin_masshtab']) > 80
    pv = TS.privyazka(tab(), plan(), sheet_px=(1000, 1000), fit=None)
    T = pv['T']
    assert T['how'] == 'по площадям' and T['ax'] == T['ay'] and abs(T['ax'] - 0.01) < 1e-9 and T['n'] == 4
    t = tab()
    for r in t['stroki']:
        r['pt'] = [r['pt'][0], round(r['pt'][1] * 1.25)]
    T2 = TS.privyazka(t, plan(), sheet_px=(1000, 1000), fit=None)['T']
    assert T2 is None or T2['ax'] == T2['ay']

