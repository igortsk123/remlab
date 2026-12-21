"""Z82 (владелец TG 8013/8020): каким рисовать каждое ребро контура балкона/лоджии в 3D тура «Этажи».

Схема владельца: окон нет — балкон открытый, ограждение по норме; остеклён только перед — стекло только спереди; перед и бок — и перед, и обе боковины.
Стекло идёт от парапета (по умолчанию 1,0 м) до потолка этажа, над остеклённым балконом — плита. Стена дома (ребро вдоль соседней комнаты) — прежняя стена.

Вход — всё в координатах панели итога (см): `ring` — контур комнаты в её системе (сдвиг `shift` переводит в панель), `others` — контуры прочих
(не уличных) комнат панели, `axes` — `panel['wallAxes']` (поле `hp` — высота стены 0,9–1,5 м из ответа нейросети, `plan_to_result.convert_level`),
`windows` — центры окон панели. Выход — по записи на ребро `ring`: {'kind': 'wall'} | {'kind': 'rail', 'hCm'} | {'kind': 'glass', 'hCm'}.
Читает `lib/configurator/fromDemo.ts` (`poly_edges` → `room.polyEdges`), рисует `lib/viewer3d/outdoor-edges.ts`.
"""
from shapely.geometry import LineString, Point, Polygon

RAIL_NORM_CM = 120.0     # ограждение по норме, когда нейросеть высоту стены не дала (СП 54: не ниже 1,0 м; советник 18.12 — 1,2 м)
GLASS_FROM_CM = 100.0    # низ стекла остеклённой стороны, когда высоты стены нет
HOUSE_TOL_CM = 35.0      # ребро лежит на границе соседней комнаты (толщина стены между ними с запасом) — стена дома
HOUSE_SHARE = 0.5        # … если вдоль неё не менее этой доли длины ребра
WINDOW_TOL_CM = 25.0     # окно «на ребре»: центр не дальше этого от линии ребра
AXIS_TOL_CM = 15.0       # стена плана «на ребре»: ось в таком коридоре и ложится на ребро …
AXIS_SHARE = 0.4         # … не менее этой доли его длины


def kraya_balkona(ring, shift, others, axes, windows):
    x0, y0 = shift
    n = len(ring)
    house = [Polygon(o).buffer(0).boundary for o in others if len(o) >= 3]
    out = []
    for i in range(n):
        a = (ring[i][0] + x0, ring[i][1] + y0)
        b = (ring[(i + 1) % n][0] + x0, ring[(i + 1) % n][1] + y0)
        e = LineString([a, b])
        length = e.length
        if length < 1.0:
            out.append({'kind': 'wall'})
            continue
        zone = e.buffer(HOUSE_TOL_CM, cap_style=2)
        if any(zone.intersection(h).length >= HOUSE_SHARE * length for h in house):
            out.append({'kind': 'wall'})
            continue
        hp = None
        for ax in axes:
            if not ax.get('hp'):
                continue
            seg = LineString([ax['a'], ax['b']])
            if e.buffer(AXIS_TOL_CM, cap_style=2).intersection(seg).length >= AXIS_SHARE * min(length, seg.length):
                hp = float(ax['hp'])
                break
        if any(e.distance(Point(c)) <= WINDOW_TOL_CM for c in windows):
            out.append({'kind': 'glass', 'hCm': hp or GLASS_FROM_CM})
        else:
            out.append({'kind': 'rail', 'hCm': hp or RAIL_NORM_CM})
    return out
