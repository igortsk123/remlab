"""Страховка «межкомнатная без явной дуги → в комнату» (T-20261209-a5-noch, директор 09.12: дверь комнаты 8 ↔ коридор на Воронеже 14865499; выключатель
`proemy_lista.json#bez_dugi_v_komnatu`, ВЫКЛ по умолчанию). Без сети и моделей:
  + Воронеж: реальный plan-clean ответа (tests/fixtures/voronezh-14865499-plan-clean.json), улики листа — как их дал `primenit` на реальном листе и привязке (fit-ruki):
    четыре двери с ясной дугой, d8 (Санузел↔Коридор) — дуги нет, нейросеть открыла в коридор → открывается в комнату 8; остальные не тронуты;
  + выключатель выкл — не меняется ничего; ясная дуга — не трогаем; наружная/входная, комната↔комната — не трогаем; `mokrye_naruzhu` — санузел остаётся как дала нейросеть;
  + весь путь `primenit` на синтетическом листе (дуги нарисованы, у одной двери нет) — тот же итог и строка в notes."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
pytest.importorskip('shapely')
import proemy_lista as PL  # noqa: E402

VKL = dict(PL.PRAVILA, bez_dugi_v_komnatu=True)
VORONEZH = json.loads((ROOT / 'tests' / 'fixtures' / 'voronezh-14865499-plan-clean.json').read_text(encoding='utf-8'))
# улики листа Воронежа (primenit на реальном листе, привязка fit-ruki, 09.12): сторона с листа `storona_i_petlya`; у d8 дуга неясная (сила 0,44 < 0,5) → None
LST = {'d10': {'side': -1, 'hinge': 'a'}, 'd9': {'side': -1, 'hinge': 'a'}, 'd8': None, 'd_liv': {'side': -1, 'hinge': 'a'}, 'd7': {'side': 1, 'hinge': 'b'}}


def gs_of(plan, lst, pr=PL.PRAVILA):
    """Двери плана с геометрией и сторонами; улики листа — из `lst` (id → сторона с листа или None)."""
    lv = plan['levels'][0]
    rooms = PL._rooms(lv, 1.0)
    gs = [g for g in PL._geom(lv, 1.0) if g['o'].get('type') == 'door']
    for g in gs:
        g['sides'] = PL._storony(g, rooms, float(pr['zond_m']))
        g['ext'] = g['wall'].get('kind') == 'exterior'
        g['lst'] = lst.get(g['o']['id'])
    return gs


def ops(plan):
    return {o['id']: o for lv in plan['levels'] for o in lv['openings']}


def prog(plan, lst, pr=VKL):
    p = copy.deepcopy(plan)
    rep = {'storozh': []}
    PL.storozh_bez_dugi(gs_of(p, lst), pr, rep)
    return p, rep


# ───────── Воронеж ─────────

def test_voronezh_dver_8_v_komnatu():
    """d8 (Санузел комн. 8 ↔ Коридор): нейросеть дала left — в коридор; дуги на листе нет → right — в комнату 8. Остальные четыре двери — без изменений."""
    assert ops(VORONEZH)['d8']['opens_to'] == 'left'
    assert PL.swing_otveta(ops(VORONEZH)['d8'])['side'] == -1
    p, rep = prog(VORONEZH, LST)
    assert rep['storozh'] == [{'id': 'd8', 'wall': 'w_8r', 'bylo': 'в коридор', 'komnata': 'Санузел'}]
    o = ops(p)
    assert o['d8']['opens_to'] == 'right' and o['d8']['opens_to_src'] == 'storozh_bez_dugi' and o['d8']['hinge'] == 'start'      # петля как была
    for k in ('d10', 'd9', 'd_liv', 'd7'):
        assert o[k] == ops(VORONEZH)[k], k
    assert PL.swing_otveta(o['d8'])['side'] == 1                      # сторона +n — к комнате 8 (Санузел на +n у стены w_8r)


def test_voronezh_vyklyuchatel_vykl_nichego_ne_menyaet():
    assert PL.PRAVILA['bez_dugi_v_komnatu'] is False                  # по умолчанию выкл: на /try сторону даёт нейросеть
    p, rep = prog(VORONEZH, LST, pr=dict(VKL, bez_dugi_v_komnatu=False))   # сама функция выключателя не читает — его читает primenit; страховка вызывается только им
    assert rep['storozh']                                             # (функция работает, когда её позвали; выкл проверяет primenit ниже)
    plan2, rep2 = PL.primenit(VORONEZH, None, None, None, PL.PRAVILA)    # pusto + арка выкл + страховка выкл → ранний выход: тот же объект
    assert plan2 is VORONEZH and rep2['storozh'] == []


def test_voronezh_mokrye_naruzhu_sanuzel_kak_dala_nejroset():
    p, rep = prog(VORONEZH, LST, pr=dict(VKL, mokrye_naruzhu=True))
    assert rep['storozh'] == [] and ops(p)['d8']['opens_to'] == 'left'


# ───────── общее правило ─────────

def test_yasnaya_duga_ne_trogaem():
    """Дуга на листе ясная (даже в коридор) — сторона как на листе/в ответе, страховка молчит."""
    lst = dict(LST, d8={'side': -1})
    p, rep = prog(VORONEZH, lst)
    assert rep['storozh'] == [] and ops(p)['d8']['opens_to'] == 'left'


def test_nejroset_uzhe_v_komnatu_ne_trogaem():
    p0 = copy.deepcopy(VORONEZH)
    ops(p0)['d8']['opens_to'] = 'right'
    p, rep = prog(p0, LST)
    assert rep['storozh'] == [] and ops(p)['d8']['opens_to'] == 'right'


def test_storony_net_stavim_v_komnatu():
    p0 = copy.deepcopy(VORONEZH)
    ops(p0)['d8'].pop('opens_to')
    p, rep = prog(p0, LST)
    assert rep['storozh'][0]['bylo'] == 'без стороны' and ops(p)['d8']['opens_to'] == 'right'


def test_komnata_komnata_i_vhodnaya_ne_trogayutsya():
    """d10 (Кладовая↔Лестница, обе не проходные) и входная d_entrance с полем «внутрь» — без изменений, хотя дуг на листе нет."""
    p0 = copy.deepcopy(VORONEZH)
    ops(p0)['d9']['id'] = 'd_entrance'
    lst = {k: None for k in LST} | {'d_entrance': None}
    p, rep = prog(p0, lst)
    o = ops(p)
    assert o['d10']['opens_to'] == 'left' and o['d_entrance']['opens_to'] == 'left'
    assert {r['id'] for r in rep['storozh']} == {'d8'}      # d_liv и d7 нейросеть уже открыла в комнату; d10 — две комнаты; d_entrance — входная


# ───────── весь путь primenit (синтетический лист) ─────────

def _sinteticheskij():
    """Лист и план из test_proemy_lista: прихожая H слева сверху + три комнаты; дуги у d1, d3, d4, у d2 (H↔R2) дуги нет; нейросеть открыла d2 в прихожую (left = −n = вверх)."""
    import test_proemy_lista as T   # noqa: PLC0415
    p = T.plan()
    for o in p['levels'][0]['openings']:
        if o['id'] == 'd2':
            o['opens_to'] = 'left'
    return T, p, T.sheet([T.D1, T.D3, T.D4])


def test_primenit_ves_put():
    T, p, g = _sinteticheskij()
    notes = []
    p2, rep = PL.primenit(p, g, T.FIT, notes, VKL)
    assert rep['stil'] == 'dugi' and [r['id'] for r in rep['storozh']] == ['d2']
    assert ops(p2)['d2']['opens_to'] == 'right' and ops(p)['d2']['opens_to'] == 'left'          # вход не изменён: правка — в копии
    assert any('d2' in n and 'bez_dugi_v_komnatu' in n for n in notes)
    # выключатель выкл — план без изменений тем же объектом
    p3, rep3 = PL.primenit(p, g, T.FIT, [], dict(VKL, bez_dugi_v_komnatu=False))
    assert p3 is p and rep3['storozh'] == []


def test_primenit_list_bez_dug_molchit():
    """Лист без дуг вообще (рисует иначе) — отсутствие дуги ни о чём не говорит: страховка молчит."""
    T, p, _g = _sinteticheskij()
    p2, rep = PL.primenit(p, T.sheet(), T.FIT, [], VKL)
    assert rep['storozh'] == [] and p2 is p


def test_json_vyklyuchatel_opisan():
    j = json.loads((ROOT / 'tools' / 'floorplan' / 'etazhi' / 'proemy_lista.json').read_text(encoding='utf-8'))
    assert j['bez_dugi_v_komnatu'] is False and j['mokrye_naruzhu'] is False
    assert '_bez_dugi_v_komnatu_why' in j and '_mokrye_naruzhu_why' in j
