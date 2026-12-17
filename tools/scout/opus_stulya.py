"""СТУЛЬЯ К ОБЕДЕННОМУ СТОЛУ — ОБЩЕЕ ПРАВИЛО ТУРОВ ЭТАЖЕЙ (T-20261209-04 п.8; слово владельца 09.12 TG 3925/3931/3934, исключение из «только ответ
нейросети», ADR-0543). Нейросеть часто ставит обеденный стол без стульев (из 170 столов в 100 ответах v8 у 92 нет ни одного стула рядом) — кодом достраиваем.

Правило (`rules/opus-mebel-tur.json` → `stulya_k_stolu`, выключатель `enabled`):
  • столы — `stoly` {вид стола: вид стула}: «стол обеденный» → «стул», «садовый стол» → «садовое кресло»;
  • число мест: прямоугольный стол (длинная сторона ≥ `kvadrat_do` × короткой) — обе ДЛИННЫЕ стороны по `max(1, длина // mesto_cm)` мест на сторону;
    квадратный/круглый — все четыре стороны по `max(1, сторона // mesto_cm)` (периметр);
  • уже стоящие рядом стулья того же вида (центр не дальше `u_stola_cm` от стола) занимают ближайшие места, достраиваем только недостающие;
  • место не берём, если стул выходит за контур комнаты, налезает на другой предмет или стоит на проходе к двери (полоса `dver_polosa_cm` внутрь комнаты
    от проёма, по ширине проёма);
  • размер и высота стула — `razmer_cm` / по таблице высот коробок; товар и модель подбирает обычный `choose` (ближайший по размеру), нет товара — серая коробка.
Добавленный предмет помечен `dobavlen: True` (сверка «мебель тура = ответ» считает его отдельно, см. `opus_mebel_tur.sverka`).
Чистая функция: без сети и файлов — проверяется `tools/scout/tests/test_opus_mebel_tur.py`."""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point, Polygon
from shapely.affinity import rotate as _rotate
from shapely.ops import unary_union


def _rect(c: tuple, w: float, d: float, rot_deg: float) -> Polygon:
    """Прямоугольник центра `c`, ширины `w` (ось rot), глубины `d`. Ось ширины ответа = `_unit(rot)` = (cos, sin) в `opus_mebel_tur._unit`."""
    r = Polygon([(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)])
    r = _rotate(r, rot_deg, origin=(0, 0), use_radians=False)
    return Polygon([(c[0] + x, c[1] + y) for x, y in r.exterior.coords])


def door_zones(doors: list, shift: tuple, ring: list, P: Polygon, depth_cm: float) -> list:
    """Полосы проходов к дверям в координатах листа: проём на ребре `ring[edge]→ring[edge+1]` (координаты комнаты) сдвигается на `shift`, выдвигается внутрь комнаты на `depth_cm`."""
    out = []
    n = len(ring)
    for o in doors:
        a, b = ring[o['edge']], ring[(o['edge'] + 1) % n]
        L = math.dist(a, b) or 1.0
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        p1 = (a[0] + ux * o['offset_cm'] + shift[0], a[1] + uy * o['offset_cm'] + shift[1])
        p2 = (p1[0] + ux * o['width_cm'], p1[1] + uy * o['width_cm'])
        nx, ny = -uy, ux
        mid = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        if not P.contains(Point(mid[0] + nx * 10, mid[1] + ny * 10)):
            nx, ny = -nx, -ny                                          # нормаль внутрь комнаты
        out.append(Polygon([p1, p2, (p2[0] + nx * depth_cm, p2[1] + ny * depth_cm), (p1[0] + nx * depth_cm, p1[1] + ny * depth_cm)]).buffer(0))
    return out


def seats(table: dict, cfg: dict, size: tuple, unit) -> list:
    """Места вокруг стола: [(центр (x, y), сторона)] — по правилу числа мест. `unit(deg)` = (cos, sin) оси."""
    c, w, d, rot = table['c'], table['w'], table['d'], table['rot']
    ax, ay = unit(rot), unit(rot + 90)                                  # оси ширины и глубины стола
    long_w = w >= d
    L, S = (w, d) if long_w else (d, w)
    la, sa = (ax, ay) if long_w else (ay, ax)                           # вдоль длинной, вдоль короткой стороны
    mesto = float(cfg['mesto_cm'])
    gap = float(cfg['zazor_cm'])
    ch = max(size)                                                      # стул квадратный по умолчанию; глубина вынесения — по большей стороне
    out = []

    def side(axis_along, axis_out, length, off, sign):
        n = max(1, int(length // mesto))
        for i in range(n):
            t = length * ((i + 0.5) / n - 0.5)
            out.append(((c[0] + axis_along[0] * t + axis_out[0] * sign * off, c[1] + axis_along[1] * t + axis_out[1] * sign * off),
                        (axis_out[0] * -sign, axis_out[1] * -sign)))

    if L >= S * float(cfg['kvadrat_do']):
        for sign in (1, -1):
            side(la, sa, L, S / 2 + ch / 2 + gap, sign)
    else:
        for sign in (1, -1):
            side(la, sa, L, S / 2 + ch / 2 + gap, sign)
            side(sa, la, S, L / 2 + ch / 2 + gap, sign)
    return out


def extra_seats(table: dict, cfg: dict, size: tuple, unit) -> list:
    """Запасные места для тех, что не влезли на длинную сторону (директор 09.12): сперва ТОРЦЫ стола (по `max(1, короткая // mesto_cm)` с каждого торца),
    потом свободная длинная сторона плотнее — шаг `size[0] + plotno_cm`. Квадратный/круглый стол: торцы уже в основных местах — только плотная сторона."""
    c, w, d, rot = table['c'], table['w'], table['d'], table['rot']
    ax, ay = unit(rot), unit(rot + 90)
    long_w = w >= d
    L, S = (w, d) if long_w else (d, w)
    la, sa = (ax, ay) if long_w else (ay, ax)
    gap, ch = float(cfg['zazor_cm']), max(size)
    out = []

    def side(axis_along, axis_out, length, off, sign, pitch):
        n = max(1, int(length // pitch))
        for i in range(n):
            t = length * ((i + 0.5) / n - 0.5)
            out.append((c[0] + axis_along[0] * t + axis_out[0] * sign * off, c[1] + axis_along[1] * t + axis_out[1] * sign * off))

    if L >= S * float(cfg['kvadrat_do']):
        for sign in (1, -1):
            side(sa, la, S, L / 2 + ch / 2 + gap, sign, float(cfg['mesto_cm']))
    pitch = size[0] + float(cfg['plotno_cm'])
    for sign in (1, -1):
        side(la, sa, L, S / 2 + ch / 2 + gap, sign, pitch)
    return out


def wall_solid(walls: list | None, z_max: float = 90.0):
    """Тело стен плана (`panel['walls']` итога: куски `z0`, `z1`, `polys` = [{outer, holes}]) → одна геометрия или None. Берём куски, что начинаются ниже `z_max` см
    (стены целиком и подоконные; надоконные от 210 см стулу не мешают). Контур комнаты идёт по ОСИ стены, внутренняя грань — на полтолщины ближе (лист 4 владельца 17.12)."""
    parts = []
    for w in walls or []:
        if float(w.get('z0') or 0.0) >= z_max:
            continue
        for q in w.get('polys') or []:
            try:
                parts.append(Polygon(q['outer'], q.get('holes') or []).buffer(0))
            except (ValueError, TypeError, KeyError):
                continue
    return unary_union(parts) if parts else None


def dostavit(here: list, cfg: dict, P: Polygon, zones: list, make, unit, walls=None) -> tuple[list, dict]:
    """→ (новые предметы комнаты, счёт {'stolov','mest','bylo','dobavleno','ne_vlezlo'}). `make(tip, c, w, d)` → предмет в формате `korobki.predmet`
    (с `rot_est=False`); `here` — предметы комнаты (в координатах листа, см); `walls` — `wall_solid(...)`: стул в тело стены не ставим."""
    stat = {'stolov': 0, 'mest': 0, 'bylo': 0, 'dobavleno': 0, 'ne_vlezlo': 0, 'perenesno': 0, 'bez_stula': 0}
    if not cfg or not int(cfg.get('enabled', 0)):
        return [], stat
    new: list = []
    busy = [_rect(tuple(o['c']), o['w'], o['d'], o['rot']) for o in here]
    zone = unary_union(zones) if zones else None
    room = P.buffer(-float(cfg['u_steny_cm']))
    for t in here:
        chair = cfg['stoly'].get(t['type'])
        if not chair:
            continue
        stat['stolov'] += 1
        w, d = cfg['razmer_cm'].get(chair, [45, 45])
        places = seats(t, cfg, (w, d), unit)
        stat['mest'] += len(places)
        rect_t = _rect(tuple(t['c']), t['w'], t['d'], t['rot'])
        have = [o for o in here + new if o['type'] == chair and rect_t.distance(Point(o['c'])) <= float(cfg['u_stola_cm'])]
        stat['bylo'] += len(have)
        taken = set()
        for h in have:                                                  # стоящий стул занимает ближайшее место
            j = min((k for k in range(len(places)) if k not in taken), key=lambda k: math.dist(places[k][0], h['c']), default=None)
            if j is not None:
                taken.add(j)
        added = 0
        failed = 0

        def try_put(pc):
            r = _rect(pc, w, d, 0.0)
            if not room.contains(r) or (zone is not None and zone.intersects(r)) or any(r.buffer(-1.0).intersects(b) for b in busy):
                return False
            if walls is not None and walls.intersects(r.buffer(-1.0)):
                return False
            item = make(chair, pc, w, d)
            item['dobavlen'] = True
            new.append(item)
            busy.append(r)
            return True

        for j, (pc, _face) in enumerate(places):
            if j in taken:
                continue
            if try_put(pc):
                added += 1
            else:
                failed += 1
        moved = 0
        if failed:                                      # не влезшие — на торцы, потом на свободную длинную сторону; «не влезло» — только остаток
            for pc in extra_seats(t, cfg, (w, d), unit):
                if moved >= failed:
                    break
                if try_put(pc):
                    moved += 1
        stat['perenesno'] += moved
        stat['dobavleno'] += added + moved
        stat['ne_vlezlo'] += failed - moved
        if not have and not added and not moved:
            stat['bez_stula'] += 1                      # стол остался совсем без стула
    return new, stat
