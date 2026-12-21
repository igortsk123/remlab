"""Z82 (владелец TG 8013/8020): балкон/лоджия в 3D по схеме владельца — ребро контура: стена дома / ограждение / стекло.

Окон нет — открытый, ограждение по норме 1,2 м; остеклён перед — стекло только спереди; перед и бок — и перед, и боковины. Высота стены 0,9–1,5 м из ответа
нейросети (`wall.height`) — высота ограждения/парапета; иная высота и стена не у балкона — не читаем. Лёгкие: без сети, без стенда."""
import sys
from pathlib import Path

from shapely.geometry import Polygon

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'scout'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import balkon_kraya as BK  # noqa: E402
import plan_to_result as P  # noqa: E402

# комната 0..400 × 0..300 (панель, см); балкон над ней: x 100..300, y 300+30..300+130 (толщина стены дома 30)
ROOM = [(0, 0), (400, 0), (400, 300), (0, 300)]
BAL = [(100, 330), (300, 330), (300, 430), (100, 430)]       # юг — к дому, затем восток, север (фасад), запад
RING = [(0.0, 0.0), (200.0, 0.0), (200.0, 100.0), (0.0, 100.0)]  # то же в системе комнаты: сдвиг (100, 330)
SHIFT = (100, 330)


def kinds(axes=(), windows=()):
    return [e['kind'] for e in BK.kraya_balkona(RING, SHIFT, [ROOM], list(axes), list(windows))]


def test_otkrytyj_bez_okon_ograzhdenie_po_norme():
    r = BK.kraya_balkona(RING, SHIFT, [ROOM], [], [])
    assert [e['kind'] for e in r] == ['wall', 'rail', 'rail', 'rail']        # юг — стена дома; прочие — открыты
    assert all(e['hCm'] == BK.RAIL_NORM_CM for e in r[1:])


def test_vysota_steny_neirosety_stanovitsya_ograzhdeniem():
    ax = [{'a': [100, 430], 'b': [300, 430], 'hp': 110.0}]
    r = BK.kraya_balkona(RING, SHIFT, [ROOM], ax, [])
    assert r[2] == {'kind': 'rail', 'hCm': 110.0}                              # фасад — её высота
    assert r[1]['hCm'] == BK.RAIL_NORM_CM and r[3]['hCm'] == BK.RAIL_NORM_CM    # боковины — норма


def test_steklo_tolko_gde_okno_pered():
    assert kinds(windows=[(200, 430)]) == ['wall', 'rail', 'glass', 'rail']


def test_steklo_pered_i_bok_pered_bokovina_i_obe():
    assert kinds(windows=[(200, 430), (300, 380)]) == ['wall', 'glass', 'glass', 'rail']
    assert kinds(windows=[(200, 430), (300, 380), (100, 380)]) == ['wall', 'glass', 'glass', 'glass']


def test_okno_na_stene_doma_ne_steklo():
    assert kinds(windows=[(200, 330)])[0] == 'wall'      # балконная дверь/окно в стене комнаты — стена дома


def test_parapet_stekla_iz_vysoty_steny_ili_1m():
    ax = [{'a': [100, 430], 'b': [300, 430], 'hp': 120.0}]
    r = BK.kraya_balkona(RING, SHIFT, [ROOM], ax, [(200, 430)])
    assert r[2] == {'kind': 'glass', 'hCm': 120.0}
    r2 = BK.kraya_balkona(RING, SHIFT, [ROOM], [], [(200, 430)])
    assert r2[2] == {'kind': 'glass', 'hCm': BK.GLASS_FROM_CM}


def test_zapis_na_kazhdoe_rebro_i_dom_ne_ulichnyj():
    assert len(kinds()) == len(RING)
    # без соседней комнаты ни одно ребро не «стена дома» — все открыты
    assert [e['kind'] for e in BK.kraya_balkona(RING, SHIFT, [], [], [])] == ['rail'] * 4


# --- plan_to_result: высота стены читается только у балкона и только 0,9–1,5 м ---
BALC = Polygon([(100, 330), (300, 330), (300, 430), (100, 430)])


def test_parapet_cm_tolko_u_balkona_v_predelah():
    assert P.parapet_cm({'height': 1.2}, ((100, 430), (300, 430)), [BALC], 100.0) == 120.0   # единицы плана — метры, k=100 → 120 см
    assert P.parapet_cm({'height': 1.2}, ((100, 430), (300, 430)), [BALC], 1.0) is None   # k=1: 1,2 см — вне 0,9–1,5 м
    assert P.parapet_cm({'height': 120}, ((100, 430), (300, 430)), [BALC], 1.0) == 120.0
    assert P.parapet_cm({'height': 260}, ((100, 430), (300, 430)), [BALC], 1.0) is None  # стена в потолок — не ограждение
    assert P.parapet_cm({'height': 80}, ((100, 430), (300, 430)), [BALC], 1.0) is None   # ниже 0,9 м — ошибка чтения
    assert P.parapet_cm({'height': 120}, ((0, 0), (400, 0)), [BALC], 1.0) is None        # стена не у балкона — не читаем
    assert P.parapet_cm({'height': 120}, ((100, 430), (300, 430)), [], 1.0) is None      # балкона нет
    assert P.parapet_cm({}, ((100, 430), (300, 430)), [BALC], 1.0) is None
    assert P.parapet_cm({'height': True}, ((100, 430), (300, 430)), [BALC], 1.0) is None


def test_convert_level_pishet_hp_tolko_balkonu():
    lv = {'id': 'l0', 'height': 2.6, 'walls': [
        {'id': 'w1', 'from': [1.0, 4.3], 'to': [3.0, 4.3], 'kind': 'exterior', 'thickness': 0.1, 'height': 1.2},
        {'id': 'w2', 'from': [0.0, 0.0], 'to': [4.0, 0.0], 'kind': 'exterior', 'thickness': 0.3, 'height': 1.2},
        {'id': 'w3', 'from': [0.0, 3.0], 'to': [4.0, 3.0], 'kind': 'interior', 'thickness': 0.1}],
        'openings': [], 'furniture': [], 'stairs': [],
        'rooms': [{'id': 'r0', 'name': 'Гостиная', 'polygon': [[0, 0], [4, 0], [4, 3], [0, 3]]},
                  {'id': 'r1', 'name': 'Балкон', 'polygon': [[1, 3.3], [3, 3.3], [3, 4.3], [1, 4.3]]}]}
    pan = P.convert_level(lv, 100.0, 0, [])
    hp = [a.get('hp') for a in pan['wallAxes']]
    assert hp == [120.0, None, None]        # w1 — у балкона (120 см); w2 той же высоты, но не у балкона; w3 без высоты
