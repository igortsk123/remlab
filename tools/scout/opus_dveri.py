"""МЕБЕЛЬ НЕ ЗАГОРАЖИВАЕТ ДВЕРИ — ОБЩЕЕ ПРАВИЛО ТУРОВ ЭТАЖЕЙ (T-20261209-a2-noch Н5; ночь 09→10.12, владелец TG 4417/4422/4436; ещё одно
исключение из «только ответ нейросети», ADR-0543, рядом со стульями `opus_stulya.py`). Нейросеть иногда ставит шкаф, диван или тумбу в проход к двери
или на дугу створки — в туре дверь не открыть, не пройти.

Правило (`rules/opus-mebel-tur.json` → `dveri_ne_zagorazhivat`, выключатель `enabled`):
  • зона двери — полоса перед проёмом: ширина проёма × `polosa_cm` (80) внутрь комнаты, плюс (`stvorka`) дуга створки: четверть круга радиуса полотна (`swing_cm`)
    от петли; петля неизвестна (`bez_storony`), створок две (полотно ≈ половина проёма) — от обоих косяков; створка уходит наружу (`into: False`) — только полоса;
  • проверяется каждый предмет, кроме плоских (ковёр), настенных и всего на воде/канализации (`ne_proveryat`; решение директора 09.12: ванну, унитаз, раковину, душ, стиральную и посудомоечную машину, бойлер не убираем и не двигаем,
    а зашедших в зону двери только считаем — `pometka_u_dveri`, «у двери»): пятно на полу — прямоугольник ответа (центр, ширина, глубина, поворот);
  • загородило (пятно пересекает зону больше `dopusk_cm2`) — ТОЛЬКО СДВИНУТЬ (владелец 17.12, TG 7423, ❓109): вдоль оси предмета, параллельной его стене
    (ближайшее ребро контура комнаты), в любую из двух сторон, ровно на столько, сколько надо, чтобы зона двери освободилась (шаг `shag_cm`, не дальше `sdvig_max_cm`);
    пятно в контуре комнаты и на других предметах не больше, чем было. Размер не меняем и предмет не убираем: места для сдвига нет — предмет остаётся
    где был, в счётчиках `ne_sdvinuto` и в списке с видом и комнатой (не молча);
  • чинит и ошибку нейросети, и достроенные стулья; число загороженных дверей — до и после (`zagorozheno_bylo` → `zagorozheno_stalo`).
Чистая функция: без сети и файлов — проверяется `tools/scout/tests/test_opus_dveri.py`."""
from __future__ import annotations

import math

from shapely.affinity import rotate as _rotate
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union


def _rect(c: tuple, w: float, d: float, rot_deg: float) -> Polygon:
    """Пятно предмета: ширина `w` вдоль оси `rot` ((cos, sin), как `opus_mebel_tur._unit`), глубина `d` поперёк. Тот же прямоугольник, что у `opus_stulya._rect`."""
    r = Polygon([(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)])
    r = _rotate(r, rot_deg, origin=(0, 0), use_radians=False)
    return Polygon([(c[0] + x, c[1] + y) for x, y in r.exterior.coords])


def zony(doors: list, shift: tuple, ring: list, P: Polygon, cfg: dict) -> list:
    """Зоны дверей `poly_openings` (координаты комнаты) → [Polygon] в координатах листа: полоса + дуга створки (см. шапку)."""
    out = []
    n = len(ring)
    depth = float(cfg['polosa_cm'])
    for o in doors:
        a, b = ring[o['edge']], ring[(o['edge'] + 1) % n]
        L = math.dist(a, b) or 1.0
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        p1 = (a[0] + ux * o['offset_cm'] + shift[0], a[1] + uy * o['offset_cm'] + shift[1])
        w = float(o['width_cm'])
        p2 = (p1[0] + ux * w, p1[1] + uy * w)
        nx, ny = -uy, ux
        mid = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        if not P.contains(Point(mid[0] + nx * 10, mid[1] + ny * 10)):
            nx, ny = -nx, -ny                                          # нормаль внутрь комнаты
        parts = [Polygon([p1, p2, (p2[0] + nx * depth, p2[1] + ny * depth), (p1[0] + nx * depth, p1[1] + ny * depth)])]
        leaf = float(o.get('swing_cm') or 0)
        if cfg.get('stvorka') and o.get('kind') == 'door' and o.get('into') is not False and leaf > 0:
            two = leaf * 2 <= w * 1.05                                  # две створки: полотно ≈ половина проёма — обе петли
            if o.get('bez_storony') or two or not o.get('hinge'):
                hinges = [(p1, 1), (p2, -1)]
            else:
                hinges = [(p1, 1)] if o['hinge'] == 'left' else [(p2, -1)]   # 'left' — петля у меньшей координаты вдоль ребра (`trial_room._swing_of`)
            for (jx, jy), sg in hinges:
                quad = Polygon([(jx, jy), (jx + ux * leaf * sg, jy + uy * leaf * sg),
                                (jx + ux * leaf * sg + nx * leaf, jy + uy * leaf * sg + ny * leaf), (jx + nx * leaf, jy + ny * leaf)])
                parts.append(Point(jx, jy).buffer(leaf, quad_segs=16).intersection(quad))
        out.append(unary_union(parts).buffer(0))
    return out


def _proveryaem(it: dict, cfg: dict, ploskie) -> bool:
    return not (it.get('flat') or it['type'] in ploskie or it['type'] in cfg['ne_proveryat'])


def _zagorozheno(rects: list, zones: list, tol: float) -> int:
    """Сколько дверей загорожено хотя бы одним из пятен."""
    return sum(1 for z in zones if any(r.intersection(z).area > tol for r in rects))


def _os_steny(c: tuple, P: Polygon, ax: tuple, ay: tuple) -> tuple:
    """Ось предмета (ширина `ax` или глубина `ay`), параллельная ближайшему к нему ребру контура комнаты, — вдоль своей стены."""
    ring = list(P.exterior.coords)
    pt = Point(c)
    best = min(range(len(ring) - 1), key=lambda i: pt.distance(LineString([ring[i], ring[i + 1]])))
    ex, ey = ring[best + 1][0] - ring[best][0], ring[best + 1][1] - ring[best][1]
    L = math.hypot(ex, ey) or 1.0
    ex, ey = ex / L, ey / L
    return ax if abs(ax[0] * ex + ax[1] * ey) >= abs(ay[0] * ex + ay[1] * ey) else ay


def _sdvinut(it: dict, r: Polygon, zone, others: list, P: Polygon, cfg: dict, unit):
    """Тот же предмет, сдвинутый вдоль своей стены на наименьшее расстояние, при котором зона двери свободна (пятно не выходит из комнаты больше, чем было,
    и не ложится на другие предметы больше, чем было). Нет такого сдвига — None."""
    tol = float(cfg['dopusk_cm2'])
    c, w, d, rot = it['c'], float(it['w']), float(it['d']), it['rot']
    v = _os_steny(c, P, unit(rot), unit(rot + 90))
    out0 = r.difference(P).area
    ov0 = sum(r.intersection(o).area for o in others)
    t = float(cfg['shag_cm'])
    while t <= float(cfg['sdvig_max_cm']) + 1e-9:
        for sg in (1, -1):
            c2 = (c[0] + v[0] * t * sg, c[1] + v[1] * t * sg)
            r2 = _rect(c2, w, d, rot)
            if (r2.intersection(zone).area <= tol and r2.difference(P).area <= out0 + tol
                    and sum(r2.intersection(o).area for o in others) <= ov0 + tol):
                return c2
        t += float(cfg['shag_cm'])
    return None


def prover(here: list, zones: list, P: Polygon, cfg: dict, unit, ploskie=()) -> tuple:
    """Предметы комнаты (`korobki.predmet`: type, c, w, d, rot) + зоны её дверей → (предметы на тех же местах или сдвинутые, счётчики).
    Счётчики: dverej, predmetov (проверяемых), zagorozheno_bylo/stalo (мебелью — сантехника отдельно), sdvinuto, ne_sdvinuto, ne_sdvinuto_spisok [вид];
    u_dveri / u_dveri_spisok — сантехника (`pometka_u_dveri`) в зоне двери: остаётся на месте с пометкой."""
    tol = float(cfg['dopusk_cm2'])
    sc = {'dverej': len(zones), 'predmetov': 0, 'zagorozheno_bylo': 0, 'zagorozheno_stalo': 0, 'sdvinuto': 0, 'ne_sdvinuto': 0, 'u_dveri': 0,
          'ne_sdvinuto_spisok': [], 'u_dveri_spisok': []}
    if not zones:
        return list(here), sc
    union = unary_union(zones)
    for it in here:                                                    # сантехника у двери: стоит где стоит (не убираем, не двигаем), но видна в счётчиках
        if it['type'] in cfg.get('pometka_u_dveri', ()) and _rect(it['c'], it['w'], it['d'], it['rot']).intersection(union).area > tol:
            sc['u_dveri'] += 1
            sc['u_dveri_spisok'].append(it['type'])
    checked = [i for i, it in enumerate(here) if _proveryaem(it, cfg, ploskie)]
    sc['predmetov'] = len(checked)
    rects = {i: _rect(here[i]['c'], here[i]['w'], here[i]['d'], here[i]['rot']) for i in range(len(here))}
    sc['zagorozheno_bylo'] = _zagorozheno([rects[i] for i in checked], zones, tol)
    new = {i: here[i] for i in range(len(here))}
    for i in checked:
        r = rects[i]
        hit = r.intersection(union)
        if hit.area <= tol:
            continue
        it = new[i]
        others = [rects[j] for j in rects if j != i]
        c2 = _sdvinut(it, r, union, others, P, cfg, unit)
        if c2 is None:
            sc['ne_sdvinuto'] += 1
            sc['ne_sdvinuto_spisok'].append(it['type'])
            continue
        new[i] = {**it, 'c': [c2[0], c2[1]], 'dveri': 'sdvinuto'}
        sc['sdvinuto'] += 1
        rects[i] = _rect(new[i]['c'], new[i]['w'], new[i]['d'], new[i]['rot'])
    sc['zagorozheno_stalo'] = _zagorozheno([rects[i] for i in checked], zones, tol)
    return [new[i] for i in range(len(here))], sc
