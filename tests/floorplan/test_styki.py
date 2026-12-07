"""«Стыки Claude не рвём» (T-20261207-04 (г), совет 273; `tools/floorplan/etazhi/styki.py`, тип `ugol` в `pryamye_linii.narusheniya`). Синтетика, см; 1 px = 1 см."""
import copy
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import plastilin as PL  # noqa: E402
import pryamye_linii as PR  # noqa: E402
import styki as ST  # noqa: E402

R = PL.load_rules()


def plan(*steny, openings=(), rooms=()):
    return {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': list(a), 'to': list(b), 'thickness': 12} for i, a, b in steny],
                                       'openings': copy.deepcopy(list(openings)), 'rooms': copy.deepcopy(list(rooms))}]}


def stena(p, i):
    w = next(w for w in p['levels'][0]['walls'] if w['id'] == i)
    return w['from'], w['to']


def razryvy(a, b):
    A = {w['id']: (np.array(w['from'], float), np.array(w['to'], float)) for w in a['levels'][0]['walls']}
    B = {w['id']: (np.array(w['from'], float), np.array(w['to'], float)) for w in b['levels'][0]['walls']}
    return sorted(v['tip'] for v in PR.narusheniya([A[i] for i in A], [B[i] for i in A], 1.0, R) if v['tip'] in ('ugol', 'styk'))


CLAUDE = plan(('v', (0, 0), (0, 300)), ('h', (0, 300), (400, 300)))


def test_po_umolchaniyu_vyklyucheno():
    assert R['vkl_styki_ne_rvem'] is False


def test_razoshedshijsya_ugol_10_sm_soedinyaetsya_peresecheniem():
    posle = plan(('v', (0, 0), (0, 290)), ('h', (10, 300), (400, 300)),
                 openings=[{'wall': 'h', 'offset': 100, 'width': 90}], rooms=[{'polygon': [[10, 300], [400, 300], [400, 0]]}])
    assert razryvy(CLAUDE, posle) == ['ugol']
    out, zh = ST.pochinit(CLAUDE, posle, 1.0, R)
    assert stena(out, 'v') == ([0.0, 0.0], [0.0, 300.0]) and stena(out, 'h') == ([0.0, 300.0], [400.0, 300.0])
    assert out['levels'][0]['openings'][0]['offset'] == 110.0                    # начало стены ушло на 10 назад — проём остался на месте
    assert out['levels'][0]['rooms'][0]['polygon'][0] == [0.0, 300.0]
    assert razryvy(CLAUDE, out) == [] and len(zh['pochineny']) == 1 and not zh['ne_vosstanovleny']


def test_t_styk_konec_dotyagivaetsya_do_pryamoj_hozyajki():
    claude = plan(('host', (0, 0), (400, 0)), ('per', (200, 0), (200, 250)))
    posle = plan(('host', (0, -8), (400, -8)), ('per', (200, 0), (200, 250)))
    out, zh = ST.pochinit(claude, posle, 1.0, R)
    assert stena(out, 'per') == ([200.0, -8.0], [200.0, 250.0]) and stena(out, 'host') == ([0, -8], [400, -8])
    assert [x['tip'] for x in zh['pochineny']] == ['styk'] and razryvy(claude, out) == []


def test_pryamye_sten_ne_menyayutsya():
    posle = plan(('v', (3, 0), (3, 288)), ('h', (14, 303), (400, 303)))
    out, _zh = ST.pochinit(CLAUDE, posle, 1.0, R)
    assert stena(out, 'v') == ([3.0, 0.0], [3.0, 303.0]) and stena(out, 'h') == ([3.0, 303.0], [400.0, 303.0])


def test_svobodnyj_konec_claude_ostaetsya():
    claude = plan(('host', (0, 0), (400, 0)), ('per', (200, 60), (200, 250)))       # перегородка не доходит 60 см — так нарисовал Claude
    posle = plan(('host', (0, -8), (400, -8)), ('per', (200, 60), (200, 250)))
    out, zh = ST.pochinit(claude, posle, 1.0, R)
    assert out is posle and not any(zh.values())


def test_pochti_parallelnye_ne_sshivayutsya():
    claude = plan(('a', (0, 0), (200, 0)), ('b', (202, 0), (400, 10)))
    posle = plan(('a', (0, 0), (200, 0)), ('b', (202, 15), (400, 25)))
    out, zh = ST.pochinit(claude, posle, 1.0, R)
    assert zh['ne_vosstanovleny'][0]['prichina'] == 'почти параллельны' and not zh['pochineny']
    assert stena(out, 'b') == ([202.0, 0.0], [400.0, 10.0]) and razryvy(claude, out) == []        # не сшиваем, а откатываем виновную правку


def test_sverh_potolka_ne_tyanem():
    posle = plan(('v', (0, 0), (0, 250)), ('h', (45, 300), (400, 300)))
    out, zh = ST.pochinit(CLAUDE, posle, 1.0, R)
    assert zh['ne_vosstanovleny'][0]['prichina'] == 'дальше потолка' and zh['otkaty'] and razryvy(CLAUDE, out) == []
    korotkie = plan(('v', (0, 0), (0, 40)), ('h', (0, 40), (400, 40)))              # треть короткой стены — 13 см
    out, zh = ST.pochinit(korotkie, plan(('v', (0, 0), (0, 22)), ('h', (0, 40), (400, 40))), 1.0, R)
    assert zh['ne_vosstanovleny'][0]['prichina'] == 'дальше потолка'


def test_stenu_cheloveka_ne_dvigaem():
    posle = plan(('v', (0, 0), (0, 290)), ('h', (10, 300), (400, 300)))
    out, zh = ST.pochinit(CLAUDE, posle, 1.0, R, bez={'v'})
    assert zh['ne_vosstanovleny'][0]['prichina'] == 'стену двигал человек'
    assert stena(out, 'v') == ([0, 0], [0, 290])                                  # стену человека не трогает и откат


def test_otkat_snachala_k_shagu_1():
    """пересечение не годится (дальше потолка) — стены возвращаются на положение после шага 1, если там стык цел."""
    shag1 = plan(('v', (4, 0), (4, 300)), ('h', (4, 300), (400, 300)))
    posle = plan(('v', (4, 0), (4, 240)), ('h', (60, 300), (400, 300)))
    out, zh = ST.pochinit(CLAUDE, posle, 1.0, R, plan_prezh=shag1)
    assert stena(out, 'v') == ([4.0, 0.0], [4.0, 300.0]) and stena(out, 'h') == ([4.0, 300.0], [400.0, 300.0])
    assert {x['k'] for x in zh['otkaty']} == {'shag1'} and not zh['ostalis']


def test_t_styk_za_koncom_prinimayushchej_ili_v_proem_ne_chinim():
    claude = plan(('host', (0, 0), (400, 0)), ('per', (200, 0), (200, 250)))
    koroche = plan(('host', (0, -8), (180, -8)), ('per', (200, 0), (200, 250)))
    out, zh = ST.pochinit(claude, koroche, 1.0, R)
    assert zh['ne_vosstanovleny'][0]['prichina'] == 'точка за концом принимающей стены' and razryvy(claude, out) == []
    s_dveryu = plan(('host', (0, -8), (400, -8)), ('per', (200, 0), (200, 250)), openings=[{'wall': 'host', 'offset': 160, 'width': 90}])
    out, zh = ST.pochinit(claude, s_dveryu, 1.0, R)
    assert zh['ne_vosstanovleny'][0]['prichina'] == 'примыкание попало бы в проём'


def test_pochinka_ne_rvet_sosednij_styk():
    """три стены в одном углу, прямые не сходятся в точку: пара не чинится ценой третьей — итогом порванных нет."""
    claude = plan(('v', (0, 0), (0, 300)), ('h', (0, 300), (400, 300)), ('d', (0, 300), (-200, 500)))
    posle = plan(('v', (0, 0), (0, 288)), ('h', (12, 300), (400, 300)), ('d', (9, 303), (-191, 503)))
    out, zh = ST.pochinit(claude, posle, 1.0, R)
    assert not zh['ostalis'] and razryvy(claude, out) == []
