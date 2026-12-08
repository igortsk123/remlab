"""Цифры человека из таблицы комнат /try → в вектор плана (T-plan-ruki; владелец TG 2364, ответ советника 99): `etazhi/plan_ruki.py`
шаг А (общий k) и шаг Б (сдвиг одной внутренней стены) с проверкой и откатом; сверка С5 после правок (совет 100); врезка в задание /try
(`try_etazhi.build_result` с подменой агента). Без сети и моделей."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest
from shapely.geometry import Polygon

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_pravila as PP  # noqa: E402
import plan_ruki as PR  # noqa: E402
import test_try_etazhi as T  # noqa: E402  — заглушка снимка, подмена агента, аргументы задания
import try_etazhi as te  # noqa: E402

R = PR.rules()
sheet = T.sheet                                                     # фикстура листа


# ── синтетика ───────────────────────────────────────────────────────────────────────────────────────────────

def sq(x, y, w, d):
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]


def W(i, kind, a, b):
    return {'id': i, 'kind': kind, 'from': list(a), 'to': list(b)}


def room(name, poly):
    return {'id': name, 'name': name, 'polygon': poly, 'area': round(Polygon(poly).area, 4)}


def dva():
    """A 5×4 (дл. по x) и B 3×4 рядом; общая внутренняя стена x=5, наружные — по краю (разбиты в x=5)."""
    return {'units': 'm', 'levels': [{'id': 'L1', 'rooms': [room('A', sq(0, 0, 5, 4)), room('B', sq(5, 0, 3, 4))], 'walls': [
        W('e1', 'exterior', (0, 0), (5, 0)), W('e2', 'exterior', (5, 0), (8, 0)), W('e3', 'exterior', (8, 0), (8, 4)),
        W('e4', 'exterior', (8, 4), (5, 4)), W('e5', 'exterior', (5, 4), (0, 4)), W('e6', 'exterior', (0, 4), (0, 0)),
        W('i1', 'interior', (5, 0), (5, 4))], 'openings': []}]}


def tri():
    """Ряд из трёх: R1 5×4, R2 3,5×4, R3 5,5×4; внутренние x=5 и x=8,5."""
    return {'units': 'm', 'levels': [{'id': 'L1', 'rooms': [room('R1', sq(0, 0, 5, 4)), room('R2', sq(5, 0, 3.5, 4)), room('R3', sq(8.5, 0, 5.5, 4))],
                                      'walls': [W('e1', 'exterior', (0, 0), (5, 0)), W('e2', 'exterior', (5, 0), (8.5, 0)), W('e3', 'exterior', (8.5, 0), (14, 0)),
                                                W('e4', 'exterior', (14, 0), (14, 4)), W('e5', 'exterior', (14, 4), (8.5, 4)), W('e6', 'exterior', (8.5, 4), (5, 4)),
                                                W('e7', 'exterior', (5, 4), (0, 4)), W('e8', 'exterior', (0, 4), (0, 0)),
                                                W('i1', 'interior', (5, 0), (5, 4)), W('i2', 'interior', (8.5, 0), (8.5, 4))], 'openings': []}]}


def stopka():
    """R1 6×4 под R4 6×4,5 слева, R2 3×8,5 справа: прямая x=6 общая у R1 и R4 (одна цепочка стен)."""
    return {'units': 'm', 'levels': [{'id': 'L1', 'rooms': [room('R1', sq(0, 0, 6, 4)), room('R4', sq(0, 4, 6, 4.5)), room('R2', sq(6, 0, 3, 8.5))],
                                      'walls': [W('e1', 'exterior', (0, 0), (6, 0)), W('e2', 'exterior', (6, 0), (9, 0)), W('e3', 'exterior', (9, 0), (9, 8.5)),
                                                W('e4', 'exterior', (9, 8.5), (6, 8.5)), W('e5', 'exterior', (6, 8.5), (0, 8.5)), W('e6', 'exterior', (0, 8.5), (0, 4)),
                                                W('e7', 'exterior', (0, 4), (0, 0)), W('i1', 'interior', (6, 0), (6, 4)), W('i2', 'interior', (6, 4), (6, 8.5)),
                                                W('i3', 'interior', (0, 4), (6, 4))], 'openings': []}]}


def C(z, src='ruki'):
    return {'znach': z, 'src': src, 'zhyoltoe': False}


def row(nomer, plan, poly_area, **cells):
    r = {'nomer': nomer, 'nazvanie': plan, 'imya_na_liste': plan, 'tip': 'other', 'pt': None,
         'ploshchad': {'znach': poly_area, 'src': 'plan', 'plan': {'tekst': str(poly_area), 'znach': poly_area}}}
    r.update(cells)
    return r


def kom(rows, total=None):
    return {'stroki': rows, 'obshchaya': {'ploshchad': C(total) if total else {'znach': None, 'src': None}}, 'pravki': []}


def vnutr(plan, j):
    return PR.izmereniya(plan, R)[j]


def summa(plan):
    return sum(Polygon(r['polygon']).area for r in plan['levels'][0]['rooms'])


def wall(plan, wid):
    return next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)


# ── синтетика ответа 99 ❓3 ─────────────────────────────────────────────────────────────────────────────────

def test_dve_komnaty_storona_plyus_04_sdvig_obshchej_steny():
    p = dva()
    m0 = vnutr(p, 0)
    p2, f2, zh = PR.primenit(p, kom([row(0, 'A', 20.0, dlina=C(round(m0['w'] + 0.4, 3))), row(1, 'B', 12.0)]))
    pr = zh['pravki'][0]
    assert pr['status'] == 'primeneno' and pr['shag'] == 'B' and zh['k'] == 1.0 and zh['shag_b']['sdvigi'][0]['cepochka'] == ['i1']
    assert wall(p2, 'i1')['from'][0] == pytest.approx(5.4) and wall(p2, 'i1')['to'][0] == pytest.approx(5.4)
    assert vnutr(p2, 0)['w'] == pytest.approx(m0['w'] + 0.4, abs=1e-3)                    # A шире на 0,4
    assert vnutr(p2, 1)['w'] == pytest.approx(vnutr(p, 1)['w'] - 0.4, abs=1e-3)            # сосед B уже на 0,4
    assert summa(p2) == pytest.approx(summa(p))                                            # сумма площадей прежняя
    assert wall(p2, 'e1')['to'][0] == pytest.approx(5.4) and wall(p2, 'e2')['from'][0] == pytest.approx(5.4)   # наружные — по новой стене
    assert zh['komnaty']['0']['tekst'].startswith('по вашим цифрам (на плане было ')
    assert zh['komnaty']['0']['tekst_en'].startswith('per your figures (the plan had ') and ' m)' in zh['komnaty']['0']['tekst_en']   # EN — Э4 и тур (совет 107 § 1)
    assert p['levels'][0]['walls'][-1]['from'] == [5, 0]                                    # вход не изменён


def test_ryad_iz_treh_pravki_u_pervoj_i_tretej_raznye_steny():
    p = tri()
    w1, w3 = vnutr(p, 0)['w'], vnutr(p, 2)['w']
    p2, _f, zh = PR.primenit(p, kom([row(0, 'R1', 20.0, dlina=C(round(w1 + 0.4, 3))), row(1, 'R2', 14.0), row(2, 'R3', 22.0, dlina=C(round(w3 - 0.4, 3)))]))
    assert not zh['shag_a']['primenen']                                                     # кандидаты k 1,085 и 0,92 разошлись > 7 %
    assert sorted(tuple(s['cepochka']) for s in zh['shag_b']['sdvigi']) == [('i1',), ('i2',)]
    assert [x['status'] for x in zh['pravki']] == ['primeneno', 'primeneno']
    assert wall(p2, 'i1')['from'][0] == pytest.approx(5.4) and wall(p2, 'i2')['from'][0] == pytest.approx(8.9)
    assert vnutr(p2, 1)['w'] == pytest.approx(vnutr(p, 1)['w'], abs=1e-3)                  # R2 сдвинулась целиком, ширина прежняя


def test_obshchaya_plyus_8_shag_a_k_1039_fit_podelen():
    p = dva()
    S = PR.izmereniya(p, R)['_S']
    fit = {'found': 'fit', 'scale_px_per_unit_cm': 0.5, 'shift_px': [10, 20], 'inliers_share_le_3px': 0.9}
    p2, f2, zh = PR.primenit(p, kom([row(0, 'A', 20.0), row(1, 'B', 12.0)], total=round(S * 1.08, 4)), fit=fit)
    k = math.sqrt(1.08)
    assert zh['shag_a']['primenen'] and zh['k'] == pytest.approx(k, abs=1e-4) and round(zh['k'], 3) == 1.039
    assert f2['scale_px_per_unit_cm'] == pytest.approx(0.5 / k, abs=1e-5) and f2['shift_px'] == [10, 20] and fit['scale_px_per_unit_cm'] == 0.5
    assert wall(p2, 'e3')['from'][0] == pytest.approx(8 * k) and p2['levels'][0]['rooms'][0]['area'] == 20.0     # заявленная площадь листа — не масштабируется
    assert 'scale_po_cheloveku' in zh['flagi'] and zh['obshchaya']['status'] == 'primeneno'
    assert zh['shag_b']['sdvigi'] == []


def test_mezhdu_dvumya_naruzhnymi_ne_ulozhilos_plan_ne_tronut():
    p = {'units': 'm', 'levels': [{'id': 'L1', 'rooms': [room('A', sq(0, 0, 5, 4)), room('C', sq(0, 4, 5, 3))], 'walls': [
        W('e1', 'exterior', (0, 0), (5, 0)), W('e2', 'exterior', (5, 0), (5, 7)), W('e3', 'exterior', (5, 7), (0, 7)), W('e4', 'exterior', (0, 7), (0, 0)),
        W('i1', 'interior', (0, 4), (5, 4))]}]}
    m0 = vnutr(p, 0)
    p2, _f, zh = PR.primenit(p, kom([row(0, 'A', 20.0, dlina=C(round(m0['w'] + 0.3, 3))), row(1, 'C', 15.0)]))
    assert p2 is p and zh['pravki'][0]['status'] == 'ne_ulozhilos' and zh['pravki'][0]['prichina'] == 'naruzhnaya'
    assert 'стена наружная' in zh['komnaty']['0']['tekst'] and 'ruki_ne_ulozhilos' in zh['flagi']
    assert zh['komnaty']['0']['tekst_en'].startswith('your size ') and 'outer wall' in zh['komnaty']['0']['tekst_en'] and ',' not in zh['pravki'][0]['tekst_en'].split(':')[0]


def test_proyom_na_sdvigaemoj_stene_edet_s_nej_na_primykayushchej_stoit():
    p = dva()
    p['levels'][0]['openings'] = [{'id': 'd1', 'wall': 'i1', 'type': 'door', 'offset': 1.0, 'width': 0.9},
                                  {'id': 'o1', 'wall': 'e2', 'type': 'window', 'offset': 1.5, 'width': 1.0},
                                  {'id': 'o2', 'wall': 'e1', 'type': 'window', 'offset': 1.0, 'width': 1.2}]
    m0 = vnutr(p, 0)
    p2, _f, zh = PR.primenit(p, kom([row(0, 'A', 20.0, dlina=C(round(m0['w'] + 0.4, 3))), row(1, 'B', 12.0)]))
    op = {o['id']: o for o in p2['levels'][0]['openings']}
    assert zh['pravki'][0]['status'] == 'primeneno'
    assert op['d1']['offset'] == 1.0 and wall(p2, 'i1')['from'][0] == pytest.approx(5.4)              # дверь едет со стеной
    assert wall(p2, 'e2')['from'][0] + op['o1']['offset'] == pytest.approx(6.5) and op['o1']['width'] == 1.0   # окно на месте
    assert op['o2']['offset'] == 1.0


def _kraya(plan):
    """id проёма → (края вдоль стены в координатах плана, по порядку точек; ширина) — не зависит от направления from/to стены."""
    out = {}
    for o in plan['levels'][0]['openings']:
        w = wall(plan, o['wall'])
        (x1, y1), (x2, y2) = w['from'], w['to']
        L = math.hypot(x2 - x1, y2 - y1)
        pts = sorted((x1 + (x2 - x1) * s / L, y1 + (y2 - y1) * s / L) for s in (o['offset'], o['offset'] + o['width']))
        out[o['id']] = ([c for p in pts for c in p], o['width'])
    return out


def _s_proyomami():
    p = dva()
    p['levels'][0]['openings'] = [{'id': 'o1', 'wall': 'e1', 'type': 'window', 'offset': 2.8, 'width': 1.8},
                                  {'id': 'a1', 'wall': 'e3', 'type': 'passage', 'offset': 0.5, 'width': 1.2},
                                  {'id': 'd1', 'wall': 'i1', 'type': 'door', 'offset': 1.5, 'width': 0.8}]
    return p


def test_proyom_pri_masshtabe_stoit_na_svoyom_meste_steny():
    """T-20261207-34 (ufa-11672687, k 0,877): окно и проход — оба края × k; дверь — центр × k, ширина прежняя."""
    k = 0.877
    q = PR.masshtab(_s_proyomami(), k)
    op = {o['id']: o for o in q['levels'][0]['openings']}
    assert op['o1']['offset'] == pytest.approx(2.8 * k, abs=1e-4) and op['o1']['width'] == pytest.approx(1.8 * k, abs=1e-4)
    assert op['a1']['offset'] == pytest.approx(0.5 * k, abs=1e-4) and op['a1']['width'] == pytest.approx(1.2 * k, abs=1e-4)
    assert op['d1']['width'] == 0.8 and op['d1']['offset'] + 0.4 == pytest.approx((1.5 + 0.4) * k, abs=1e-4)


def test_proyom_pri_razvorote_steny_stoit_tam_zhe():
    """Тот же план, у стен поменяны from/to (offset отсчитан от другого конца): после × k проёмы физически там же — положение зеркально по offset."""
    p = _s_proyomami()
    r = json.loads(json.dumps(p))
    for o in r['levels'][0]['openings']:
        w = wall(r, o['wall'])
        o['offset'] = math.hypot(w['to'][0] - w['from'][0], w['to'][1] - w['from'][1]) - o['offset'] - o['width']
        w['from'], w['to'] = w['to'], w['from']
    a, b = _kraya(PR.masshtab(p, 0.877)), _kraya(PR.masshtab(r, 0.877))
    for i in a:
        assert b[i][0] == pytest.approx(a[i][0], abs=2e-4) and b[i][1] == a[i][1]


def test_proyom_ostaetsya_menshe_06_otkat():
    p = dva()
    p['levels'][0]['openings'] = [{'id': 'o1', 'wall': 'e2', 'type': 'window', 'offset': 0.1, 'width': 0.65}]
    m0 = vnutr(p, 0)
    p2, _f, zh = PR.primenit(p, kom([row(0, 'A', 20.0, dlina=C(round(m0['w'] + 0.4, 3))), row(1, 'B', 12.0)]))
    assert p2 is p and zh['pravki'][0]['status'] == 'ne_ulozhilos' and zh['pravki'][0]['prichina'] == 'proyom'


def test_kosaya_komnata_pometka_plan_ne_tronut():
    poly = [[0, 0], [5, 0], [5.6, 4], [0, 4]]                                              # как h0wE: одна стена наискось
    p = {'units': 'm', 'levels': [{'id': 'L1', 'rooms': [room('A', poly), room('B', [[5, 0], [8, 0], [8, 4], [5.6, 4]])], 'walls': [
        W('e1', 'exterior', (0, 0), (5, 0)), W('e2', 'exterior', (5, 0), (8, 0)), W('e3', 'exterior', (8, 0), (8, 4)), W('e4', 'exterior', (8, 4), (5.6, 4)),
        W('e5', 'exterior', (5.6, 4), (0, 4)), W('e6', 'exterior', (0, 4), (0, 0)), W('i1', 'interior', (5, 0), (5.6, 4))]}]}
    p2, _f, zh = PR.primenit(p, kom([row(0, 'A', 21.2, shirina=C(3.0)), row(1, 'B', 10.8)]))
    assert p2 is p and zh['pravki'][0]['prichina'] == 'forma' and 'не прямоугольная' in zh['komnaty']['0']['tekst']


def test_dve_komnaty_soglasny_shag_a():
    p = tri()
    w1, w3 = vnutr(p, 0)['w'], vnutr(p, 2)['w']
    _p2, _f, zh = PR.primenit(p, kom([row(0, 'R1', 20.0, dlina=C(round(w1 * 1.05, 3))), row(1, 'R2', 14.0), row(2, 'R3', 22.0, dlina=C(round(w3 * 1.05, 3)))]))
    assert zh['shag_a']['primenen'] and zh['k'] == pytest.approx(1.05, abs=2e-3) and zh['shag_b']['sdvigi'] == []


def test_odna_storona_odnoj_komnaty_ne_masshtab():
    """k_min_komnat: правка одной стороны одной комнаты — о комнате, не о всём плане (весь план не растягиваем)."""
    p = dva()
    _p2, _f, zh = PR.primenit(p, kom([row(0, 'A', 20.0, dlina=C(round(vnutr(p, 0)['w'] * 1.08, 3))), row(1, 'B', 12.0)]))
    assert not zh['shag_a']['primenen'] and zh['pravki'][0]['shag'] == 'B'


# ── −контроли ───────────────────────────────────────────────────────────────────────────────────────────────

def test_kontrol_1_bez_pravok_pobajtno(tmp_path):
    p = dva()
    pf, kf, ff = tmp_path / 'plan-clean.json', tmp_path / 'komnaty.json', tmp_path / 'fit.json'
    pf.write_text(json.dumps(p, indent=1), encoding='utf-8')
    kf.write_text(json.dumps(kom([row(0, 'A', 20.0, dlina=C(5.0, src='plan'))])), encoding='utf-8')
    ff.write_text('{"shift_px": [1, 2], "scale_px_per_unit_cm": 0.5}', encoding='utf-8')
    assert PR.main(['--plan', str(pf), '--komnaty', str(kf), '--fit', str(ff), '--out', str(tmp_path / 'plan-ruki.json'),
                    '--fit-out', str(tmp_path / 'fit-ruki.json'), '--zhurnal', str(tmp_path / 'ruki.json'), '--sverka', str(tmp_path / 'sverka.json')]) == 0
    assert (tmp_path / 'plan-ruki.json').read_bytes() == pf.read_bytes() and (tmp_path / 'fit-ruki.json').read_bytes() == ff.read_bytes()
    zh = json.loads((tmp_path / 'ruki.json').read_text(encoding='utf-8'))
    assert zh['pravki'] == [] and zh['pochemu'] == 'правок человека нет' and (tmp_path / 'sverka.json').exists()
    p2, f2, _zh = PR.primenit(p, kom([]), fit={'a': 1})
    assert p2 is p and f2 == {'a': 1}


def test_kontrol_1b_vyklyucheno():
    p = dva()
    p2, _f, zh = PR.primenit(p, kom([row(0, 'A', 20.0, dlina=C(5.2))]), R=dict(R, enabled=False))
    assert p2 is p and zh['pravki'] == []


def test_kontrol_2_pravka_ravna_planu():
    p = dva()
    p2, _f, zh = PR.primenit(p, kom([row(0, 'A', 20.0, dlina=C(round(vnutr(p, 0)['w'], 3))), row(1, 'B', 12.0)]))
    assert p2 is p and zh['pravki'][0]['status'] == 'sovpalo' and zh['komnaty'] == {} and zh['flagi'] == []


def test_kontrol_3_35_vmesto_35_slishkom_mnogo():
    p = dva()
    p2, _f, zh = PR.primenit(p, kom([row(0, 'A', 20.0, shirina=C(35.0)), row(1, 'B', 12.0)]))
    assert p2 is p and zh['pravki'][0]['prichina'] == 'slishkom_mnogo' and 'проверьте число' in zh['komnaty']['0']['tekst']


def test_kontrol_4_net_tochki_i_pary_ne_nashli():
    p = dva()
    p2, _f, zh = PR.primenit(p, kom([row(0, 'X', 55.0, dlina=C(7.0))]))
    assert p2 is p and zh['pravki'][0]['status'] == 'ne_ulozhilos' and zh['pravki'][0]['prichina'] == 'ne_nashli'
    assert zh['pravki'][0]['komnata'] is None


def test_kontrol_5_vtoraya_lomaet_pervuyu_otkat_b_shag_a_ostaetsya():
    p = stopka()
    S = PR.izmereniya(p, R)['_S']
    w1, w4 = vnutr(p, 0)['w'], vnutr(p, 1)['w']
    p2, _f, zh = PR.primenit(p, kom([row(0, 'R1', 24.0, dlina=C(round(w1 + 0.45, 3))), row(1, 'R4', 27.0, dlina=C(round(w4 - 0.35, 3))),
                                     row(2, 'R2', 25.5)], total=round(S * 1.04, 4)))
    k = math.sqrt(1.04)
    assert zh['shag_a']['primenen'] and zh['k'] == pytest.approx(k, abs=1e-4) and 'только по общей' in zh['shag_a']['kak']
    assert zh['shag_b']['otkat'] and zh['shag_b']['sdvigi'] == []
    assert [x['prichina'] for x in zh['pravki'] if x['stroka'] != 'obshchaya'] == ['otkat', 'otkat']
    assert wall(p2, 'i1')['from'][0] == pytest.approx(6 * k) and wall(p2, 'e3')['from'][0] == pytest.approx(9 * k)   # план = только шаг А


# ── сверка С5 после правок ──────────────────────────────────────────────────────────────────────────────────

FIT = {'found': 'fit', 'scale_px_per_unit_cm': 1.0, 'shift_px': [0, 0], 'inliers_share_le_3px': 0.9, 'sheet_px': [1000, 1000]}   # 100 px на метр


def test_sverka_pometka_lista_a_pravka_cheloveka_bez_pometki():
    p = dva()
    m0 = vnutr(p, 0)
    rows = [row(0, 'A', 20.0, dlina=C(round(m0['w'] + 0.4, 3))), row(1, 'B', 12.0, shirina=C(3.6, src='plan'))]   # B: лист 3,6 против ~2,7 вектора
    rows[0]['pt'], rows[1]['pt'] = [250, 200], [650, 200]
    k = kom(rows)
    p2, f2, zh = PR.primenit(p, k, fit=FIT)
    assert zh['pravki'][0]['privyazka'] == 'po_podpisi' and zh['pravki'][0]['status'] == 'primeneno'
    sv, marks = PR.sverka_komnat(k, p2, f2, zh)
    assert 0 not in marks                                                                  # правка человека уложена — пометки нет
    assert marks[1]['tekst'].startswith('размер не сходится с листом: 3,6 м против ') and marks[1]['pometki'][0]['src'] == 'plan'
    assert marks[1]['tekst_en'].startswith('size does not match the sheet: 3.6 m vs ')
    assert sv['privyazka']['kak'] == 'по чернилам'


# ── врезка в задание /try (подмена агента) ──────────────────────────────────────────────────────────────────

def _run(tmp_path, sheet, monkeypatch, plan_in, komnaty=None):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_razbor', lambda ctx, src: None)

    def komnaty_step(ctx, l5, l6, ocr=None):
        if komnaty is not None:
            (Path(ctx.wd) / 'komnaty.json').write_text(json.dumps(komnaty, ensure_ascii=False), encoding='utf-8')
        return komnaty
    a = T.job_args(tmp_path, sheet)
    chain = T.fake_chain(tmp_path, plan=plan_in)
    chain['komnaty'] = komnaty_step
    assert te.run_job(a, chain) == 0
    wd = Path(a.workdir)
    res = json.loads((wd / 'result.json').read_text(encoding='utf-8'))
    pc = list(wd.rglob('opus/plan-clean.json'))[0]
    return res, pc, wd


def test_job_storona_v_plan_i_3d(tmp_path, sheet, monkeypatch):
    p = dva()
    w = vnutr(p, 0)['w']
    res, pc, wd = _run(tmp_path, sheet, monkeypatch, p, kom([row(0, 'A', 20.0, dlina=C(round(w + 0.4, 3))), row(1, 'B', 12.0)]))
    r0 = next(r for r in res['panels'][0]['rooms'] if r['id'] == 'p0-r0')
    assert r0['ruki']['status'] == 'primeneno' and r0['ruki']['tekst'].startswith('по вашим цифрам') and r0['bbox']['w'] == pytest.approx(540.0)
    assert r0['ruki']['tekst_en'].startswith('per your figures (the plan had ')              # try_etazhi кладёт и EN (совет 107 § 1)
    assert 'ruki_primeneno' in res['flags'] and 'scale_po_cheloveku' not in res['flags']
    assert json.loads(pc.read_text(encoding='utf-8')) == json.loads(pc.with_name('plan-ruki.json').read_text(encoding='utf-8'))   # кнопка 3D — по правке
    assert json.loads(pc.with_name('plan-clean.do-ruki.json').read_text(encoding='utf-8')) == p
    zh = json.loads((wd / 'ruki.json').read_text(encoding='utf-8'))
    assert zh['decide_scale']['status'] == res['scale']['status'] and pc.with_name('sverka.json').exists()
    assert (pc.parent / 'overlay' / 'fit-ruki.json').exists()


def test_job_obshchaya_masshtab_po_cheloveku(tmp_path, sheet, monkeypatch):
    p = dva()
    S = PR.izmereniya(p, R)['_S']
    res, pc, _wd = _run(tmp_path, sheet, monkeypatch, p, kom([row(0, 'A', 20.0), row(1, 'B', 12.0)], total=round(S * 1.08, 4)))
    k = math.sqrt(1.08)
    assert res['scale']['status'] == 'area' and res['scale']['areaSrc'] == 'person' and 'scale_po_cheloveku' in res['flags']
    assert res['panels'][0]['sheet']['pxPerCm'] == pytest.approx(0.5 / k, abs=1e-5)       # лист в Э4 лежит как лежал
    assert json.loads((pc.parent / 'overlay' / 'fit-ruki.json').read_text())['scale_px_per_unit_cm'] == pytest.approx(0.5 / k, abs=1e-5)


def test_job_bez_pravok_vsyo_kak_bylo(tmp_path, sheet, monkeypatch):
    p = dva()
    res, pc, wd = _run(tmp_path, sheet, monkeypatch, p, kom([row(0, 'A', 20.0), row(1, 'B', 12.0)]))
    assert json.loads(pc.read_text(encoding='utf-8')) == p and not pc.with_name('plan-clean.do-ruki.json').exists()
    assert pc.with_name('plan-ruki.json').read_bytes() == pc.read_bytes()
    assert not any('ruki' in r for r in res['panels'][0]['rooms']) and not any(f.startswith('ruki_') for f in res['flags'])
    assert (wd / 'ruki.json').exists() and pc.with_name('sverka.json').exists()


def test_job_bez_tablicy_nichego_novogo(tmp_path, sheet, monkeypatch):
    p = dva()
    res, pc, wd = _run(tmp_path, sheet, monkeypatch, p, None)
    assert not pc.with_name('plan-ruki.json').exists() and not (wd / 'ruki.json').exists() and not pc.with_name('sverka.json').exists()
    assert json.loads(pc.read_text(encoding='utf-8')) == p


def test_job_sboj_modulya_ne_ronyaet(tmp_path, sheet, monkeypatch):
    import plan_ruki
    monkeypatch.setattr(plan_ruki, 'primenit', lambda *a, **kw: 1 / 0)
    p = dva()
    res, pc, wd = _run(tmp_path, sheet, monkeypatch, p, kom([row(0, 'A', 20.0, dlina=C(5.2))]))
    assert json.loads(pc.read_text(encoding='utf-8')) == p and not (wd / 'ruki.json').exists() and res['panels'][0]['rooms']


# ── повторный проход build в той же папке (совет 104 § 3: повтор после сбоя / аренды) ─────────────────────────────

def s_lestnicej(p):
    """Тот же план + лестница подъезда на одноуровневом плане: правило владельца её снимает (`plan_pravila`) — есть копия `do-pravil`."""
    p = json.loads(json.dumps(p))
    p['levels'][0]['stairs'] = [{'id': 's1', 'from': [6, 1], 'to': [6, 3], 'width': 1, 'steps': 14}]
    return p


def _dvazhdy(tmp_path, sheet, monkeypatch, plan_in, komnaty):
    """run_job дважды в одной папке. Второй раз агент ответ не перезапрашивает (как раннер: лежащий ответ берётся с диска) —
    plan-clean.json остаётся тем, что оставил первый проход. → (файлы после 1-го, файлы после 2-го, папка, plan-clean)."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_razbor', lambda ctx, src: None)
    br = te.build_result
    monkeypatch.setattr(te, 'build_result', lambda ctx, col, l5, person=None, now=None: br(ctx, col, l5, person, now=1764446400.0))   # readAt — одно время

    def komnaty_step(ctx, l5, l6, ocr=None):
        (Path(ctx.wd) / 'komnaty.json').write_text(json.dumps(komnaty, ensure_ascii=False), encoding='utf-8')
        return komnaty
    a = T.job_args(tmp_path, sheet)
    chain = T.fake_chain(tmp_path, plan=plan_in)
    chain['komnaty'] = komnaty_step
    agent = chain['agent']
    chain['agent'] = lambda ctx: 0 if (ctx.opus / 'answer.txt').exists() else agent(ctx)
    wd = Path(a.workdir)

    def snimok():
        pc = list(wd.rglob('opus/plan-clean.json'))[0]
        names = {'result': wd / 'result.json', 'ruki': wd / 'ruki.json', 'fit-ruki': pc.parent / 'overlay' / 'fit-ruki.json', 'plan-clean': pc,
                 'do-ruki': pc.with_name('plan-clean.do-ruki.json'), 'do-pravil': pc.with_name('plan-clean.do-pravil.json'),
                 'plan-ruki': pc.with_name('plan-ruki.json'), 'sverka': pc.with_name('sverka.json')}
        return {k: (v.read_bytes() if v.exists() else None) for k, v in names.items()}, pc
    assert te.run_job(a, chain) == 0
    s1, _ = snimok()
    assert te.run_job(a, chain) == 0
    s2, pc = snimok()
    return s1, s2, wd, pc


@pytest.mark.parametrize('kak', ['storona', 'obshchaya'])
def test_job_build_dvazhdy_pobajtno(tmp_path, sheet, monkeypatch, kak):
    """Правка человека не удваивается: result.json, ruki.json, fit-ruki.json (и план для 3D) после второго прохода побайтно те же;
    do-ruki == план после правил (без лестницы), do-pravil == ответ агента."""
    monkeypatch.setattr(PP, 'lestnica_vklyucheno', lambda: True)          # правилу нужно что-то изменить; на /try лестница ВЫКЛ (TG 4562)
    p = s_lestnicej(dva())
    if kak == 'storona':
        k = kom([row(0, 'A', 20.0, dlina=C(round(vnutr(dva(), 0)['w'] + 0.4, 3))), row(1, 'B', 12.0)])
    else:
        k = kom([row(0, 'A', 20.0), row(1, 'B', 12.0)], total=round(PR.izmereniya(dva(), R)['_S'] * 1.08, 4))
    s1, s2, wd, pc = _dvazhdy(tmp_path, sheet, monkeypatch, p, k)
    for f in ('result', 'ruki', 'fit-ruki', 'plan-clean', 'plan-ruki', 'sverka', 'do-ruki', 'do-pravil'):
        assert s1[f] is not None and s2[f] == s1[f], f
    assert json.loads(s2['do-pravil']) == p
    assert json.loads(s2['do-ruki']) == dict(p, levels=[dict(p['levels'][0], stairs=[])])     # план после правил = до правок человека
    assert json.loads(s2['plan-clean']) != json.loads(s2['do-ruki'])                          # правка человека в плане для 3D есть (одна)


def test_job_build_dvazhdy_bez_pravil_do_ruki_ishodnyj(tmp_path, sheet, monkeypatch):
    """Правила ничего не меняют (копии do-pravil нет): второй проход берёт план с do-ruki, а не уже поправленный plan-clean."""
    p = dva()
    s1, s2, wd, pc = _dvazhdy(tmp_path, sheet, monkeypatch, p, kom([row(0, 'A', 20.0, dlina=C(round(vnutr(p, 0)['w'] + 0.4, 3))), row(1, 'B', 12.0)]))
    assert s1['do-pravil'] is None and s2['do-pravil'] is None
    for f in ('result', 'ruki', 'fit-ruki', 'plan-clean', 'do-ruki'):
        assert s2[f] == s1[f], f
    assert json.loads(s2['do-ruki']) == p


def test_ruki_v_result_pravka_bez_komnaty_otdelnym_spiskom():
    """Правка, не легшая ни на одну комнату (не нашли / номер не сверен, T-nomera-komnat), — в result.ruki_bez_komnaty: Э4 и тур пишут её строкой."""
    b = [{"name": "5 · Кладовая", "tekst": "ваш размер 1,5 м² не получилось уложить: комната с этим номером на плане не сошлась — поправьте", "tekst_en": "x"}]
    res = te.ruki_v_result({"panels": [{"rooms": [{"id": "p0-r0"}]}], "flags": []}, {"ruki": {}, "sverka": {}, "zh": {"flagi": ["ruki_ne_ulozhilos"]}, "bez_komnaty": b})
    assert res["ruki_bez_komnaty"] == b and res["flags"] == ["ruki_ne_ulozhilos"]
    res2 = te.ruki_v_result({"panels": [], "flags": []}, {"ruki": {}, "sverka": {}, "zh": {}, "bez_komnaty": []})
    assert "ruki_bez_komnaty" not in res2                                  # нечего — поля нет (старые результаты так же)
