"""Сводка судьи А/Б с одним знаменателем и проверкой вреда (T-20261203-14j; `tools/floorplan/etazhi/sudya_svodka.py`; советник 152 § 3, TG 4381 § 3).
Синтетика по двум пропущенным случаям (общий счёт вырос, а глазом стало хуже): L17 — зигзаг перегородки на общей вершине; №5 — перекошенная комната. Без листов объявлений, сети и моделей.
  + зигзаг → «ступенька» и «перекос», перекошенная комната → «komnata»; сдвинутая стена → «подтверждена → противоречит» с числом см;
  − тот же вариант → вреда нет; знаменатель один, стена не пропадает из отчёта (нет в плане → «неопределённо»); проёмы берутся из плана агента у обоих вариантов."""
import copy
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import sudya_balkony as SB  # noqa: E402
import sudya_nezavisimyj as SN  # noqa: E402
import sudya_svodka as SV  # noqa: E402

FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [0.0, 0.0]}
R = SN.load_rules()
CFG = SB.load_rules()


def wall(i, a, b, t=20):
    return {'id': i, 'from': list(a), 'to': list(b), 'thickness': t, 'kind': 'interior'}


def dom():
    """две комнаты друг над другом справа от перегородки x=400, перегородка из двух стен на одной прямой (`m1`, `m2`)."""
    walls = [wall('top', (100, 100), (700, 100)), wall('left', (100, 100), (100, 700)), wall('bot', (100, 700), (700, 700)), wall('r1', (700, 100), (700, 400)), wall('r2', (700, 400), (700, 700)),
             wall('m1', (400, 100), (400, 400)), wall('m2', (400, 400), (400, 700)), wall('h', (400, 400), (700, 400))]
    rooms = [{'id': 'a', 'name': 'Комната', 'polygon': [[100, 100], [400, 100], [400, 400], [400, 700], [100, 700]]},
             {'id': 'b', 'name': 'Комната', 'polygon': [[400, 100], [700, 100], [700, 400], [400, 400]]},
             {'id': 'c', 'name': 'Комната', 'polygon': [[400, 400], [700, 400], [700, 700], [400, 700]]}]
    return {'units': 'cm', 'levels': [{'walls': walls, 'rooms': rooms, 'openings': []}]}


def sheet():
    g = np.full((800, 800), 255, np.uint8)
    for w in dom()['levels'][0]['walls']:
        cv2.line(g, tuple(w['from']), tuple(w['to']), 0, 20)
    return g


def sdvinut(plan, old, new):
    """перенести вершину `old` → `new` во всех стенах и комнатах (как общая вершина подгонки)."""
    p = copy.deepcopy(plan)
    for w in p['levels'][0]['walls']:
        for k in ('from', 'to'):
            if w[k] == list(old):
                w[k] = list(new)
    for r in p['levels'][0]['rooms']:
        r['polygon'] = [list(new) if q == list(old) else q for q in r['polygon']]
    return p


def sravnit(b):
    return SV.sravnit(dom(), dom(), FIT, b, FIT, sheet(), R, CFG)


def test_tot_zhe_variant_bez_vreda():
    r = sravnit(dom())
    assert not r['vred'] and not r['poteri'] and not r['porcha_novaya']
    assert r['a'] == r['b'] and sum(r['a'].values()) == r['znamenatel_cm'] == 3300
    assert r['a']['podtverzhdena'] == 3300


def test_zigzag_na_obshchej_vershine_vred():
    r = sravnit(sdvinut(dom(), (400, 400), (350, 400)))
    assert r['vred']
    assert {v for v, _ in r['porcha_novaya']} >= {'perekos', 'stupenka', 'komnata'} or {v for v, _ in r['porcha_novaya']} >= {'perekos', 'komnata'}
    assert {p['id'] for p in r['poteri']} >= {'m1', 'm2'}
    assert all(p['sdvig_cm'] == 50.0 for p in r['poteri'] if p['id'] in ('m1', 'm2'))
    assert sum(r['b'].values()) == r['znamenatel_cm']


def test_stupenka_bez_perekosa():
    p = dom()
    for w in p['levels'][0]['walls']:
        if w['id'] == 'm2':
            w['from'], w['to'] = [440, 400], [440, 700]
    r = sravnit(p)
    assert ('stupenka', 'm1+m2') in r['porcha_novaya']
    assert not any(v == 'perekos' for v, _ in r['porcha_novaya'])


def test_perekoshennaya_komnata_vred():
    r = sravnit(sdvinut(dom(), (700, 700), (650, 700)))
    assert ('komnata', 'c') in r['porcha_novaya'] and ('perekos', 'r2') in r['porcha_novaya']


def test_samoperesechenie_kontura():
    p = dom()
    p['levels'][0]['rooms'][1]['polygon'] = [[400, 100], [700, 400], [700, 100], [400, 400]]
    assert ('peresechenie', 'b') in SV.porcha_formy(p, dom(), CFG, R)


def test_propavshaya_stena_neopredelenno_a_ne_ischezaet():
    p = dom()
    p['levels'][0]['walls'] = [w for w in p['levels'][0]['walls'] if w['id'] != 'h']
    r = sravnit(p)
    assert r['b']['neopredelenno'] == 300 and sum(r['b'].values()) == r['znamenatel_cm']
    assert [(x['id'], x['stalo'], x['sdvig_cm']) for x in r['poteri']] == [('h', 'neopredelenno', None)]


def test_proemy_zamorozheny_po_planu_agenta():
    ref = dom()
    ref['levels'][0]['openings'] = [{'id': 'd', 'wall': 'm1', 'type': 'door', 'offset': 60, 'width': 90}]
    drugoj = dom()
    drugoj['levels'][0]['openings'] = [{'id': 'x', 'wall': 'm1', 'type': 'door', 'offset': 0, 'width': 280}]
    z = SV.zamorozit_proemy(drugoj, ref)['levels'][0]['openings']
    assert z == [{'id': 'd', 'wall': 'm1', 'type': 'door', 'offset': 60.0, 'width': 90.0}]
