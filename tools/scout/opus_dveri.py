"""МЕБЕЛЬ НЕ ЗАГОРАЖИВАЕТ ДВЕРИ — ОБЩЕЕ ПРАВИЛО ТУРОВ ЭТАЖЕЙ (T-20261209-a2-noch Н5; ночь 09→10.12, владелец TG 4417/4422/4436; ещё одно
исключение из «только ответ нейросети», ADR-0543, рядом со стульями `opus_stulya.py`). Нейросеть иногда ставит шкаф, диван или тумбу в проход к двери
или на дугу створки — в туре дверь не открыть, не пройти.

Правило (`rules/opus-mebel-tur.json` → `dveri_ne_zagorazhivat`, выключатель `enabled`):
  • зона двери — полоса перед проёмом: ширина проёма × `polosa_cm` (80) внутрь комнаты, плюс (`stvorka`) дуга створки: четверть круга радиуса полотна (`swing_cm`)
    от петли; петля неизвестна (`bez_storony`), створок две (полотно ≈ половина проёма) — от обоих косяков; створка уходит наружу (`into: False`) — только полоса;
  • проверяется каждый предмет, кроме плоских (ковёр), настенных и всего на воде/канализации (`ne_proveryat`; решение директора 09.12: ванну, унитаз, раковину, душ, стиральную и посудомоечную машину, бойлер не убираем и не двигаем,
    а зашедших в зону двери только считаем — `pometka_u_dveri`, «у двери»): пятно на полу — прямоугольник ответа (центр, ширина, глубина, поворот);
  • загородило (пятно пересекает зону больше `dopusk_cm2`) — по порядку: 1) УМЕНЬШИТЬ — укоротить ширину и/или глубину (шагом `shag_umenshit`, не ниже `umenshit_do` от
    ответа и не меньше `min_storona_cm`), дальний от двери край стоит на месте; дальше товар и коробка подбираются уже по новому размеру (`choose`);
    2) иначе СДВИНУТЬ — вдоль осей предмета на `shag_cm` до `sdvig_max_cm`, ближайшее место, где зона свободна, пятно в контуре комнаты и на других предметах
    не больше, чем было; 3) иначе УБРАТЬ — предмета в туре нет, в счётчиках `ubrano` и в списке с видом и комнатой (не молча);
  • чинит и ошибку нейросети, и достроенные стулья; число загороженных дверей — до и после (`zagorozheno_bylo` → `zagorozheno_stalo`).
Чистая функция: без сети и файлов — проверяется `tools/scout/tests/test_opus_dveri.py`."""
from __future__ import annotations

import math

from shapely.affinity import rotate as _rotate
from shapely.geometry import Point, Polygon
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


def _ukorotit(it: dict, r: Polygon, hit, zone, others: list, cfg: dict, unit):
    """Меньший предмет: ширина и/или глубина короче, дальний от двери край стоит. → (c, w, d) или None."""
    tol = float(cfg['dopusk_cm2'])
    c, w, d, rot = it['c'], float(it['w']), float(it['d']), it['rot']
    ax, ay = unit(rot), unit(rot + 90)
    ic = hit.centroid
    far = [1 if (c[0] - ic.x) * a[0] + (c[1] - ic.y) * a[1] >= 0 else -1 for a in (ax, ay)]   # в какую сторону оси лежит дальний край
    k = 1.0
    step = float(cfg['shag_umenshit'])
    while True:
        k = round(k - step, 4)
        if k < float(cfg['umenshit_do']) - 1e-9:
            return None
        for mw, md in ((k, 1.0), (1.0, k), (k, k)):
            w2, d2 = w * mw, d * md
            if min(w2, d2) < float(cfg['min_storona_cm']):
                continue
            c2 = (c[0] + ax[0] * far[0] * (w - w2) / 2 + ay[0] * far[1] * (d - d2) / 2,
                  c[1] + ax[1] * far[0] * (w - w2) / 2 + ay[1] * far[1] * (d - d2) / 2)
            r2 = _rect(c2, w2, d2, rot)
            if r2.intersection(zone).area <= tol:
                return c2, w2, d2


def _sdvinut(it: dict, r: Polygon, zone, others: list, P: Polygon, cfg: dict, unit):
    """Тот же предмет на ближайшем месте вдоль его осей: зона свободна, пятно не выходит из комнаты больше, чем было, на других предметах не больше, чем было."""
    tol = float(cfg['dopusk_cm2'])
    c, w, d, rot = it['c'], float(it['w']), float(it['d']), it['rot']
    ax, ay = unit(rot), unit(rot + 90)
    out0 = r.difference(P).area
    ov0 = sum(r.intersection(o).area for o in others)
    t = float(cfg['shag_cm'])
    while t <= float(cfg['sdvig_max_cm']) + 1e-9:
        for v in (ax, (-ax[0], -ax[1]), ay, (-ay[0], -ay[1])):
            c2 = (c[0] + v[0] * t, c[1] + v[1] * t)
            r2 = _rect(c2, w, d, rot)
            if (r2.intersection(zone).area <= tol and r2.difference(P).area <= out0 + tol
                    and sum(r2.intersection(o).area for o in others) <= ov0 + tol):
                return c2
        t += float(cfg['shag_cm'])
    return None


def prover(here: list, zones: list, P: Polygon, cfg: dict, unit, ploskie=()) -> tuple:
    """Предметы комнаты (`korobki.predmet`: type, c, w, d, rot) + зоны её дверей → (предметы без убранных, счётчики).
    Счётчики: dverej, predmetov (проверяемых), zagorozheno_bylo/stalo (мебелью — сантехника отдельно), umensheno, sdvinuto, ubrano, ubrano_spisok [вид];
    u_dveri / u_dveri_spisok — сантехника (`pometka_u_dveri`) в зоне двери: остаётся на месте с пометкой."""
    tol = float(cfg['dopusk_cm2'])
    sc = {'dverej': len(zones), 'predmetov': 0, 'zagorozheno_bylo': 0, 'zagorozheno_stalo': 0, 'umensheno': 0, 'sdvinuto': 0, 'ubrano': 0, 'u_dveri': 0,
          'ubrano_spisok': [], 'u_dveri_spisok': []}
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
    gone: set = set()
    new = {i: here[i] for i in range(len(here))}
    for i in checked:
        r = rects[i]
        hit = r.intersection(union)
        if hit.area <= tol:
            continue
        it = new[i]
        others = [rects[j] for j in rects if j != i and j not in gone]
        k = _ukorotit(it, r, hit, union, others, cfg, unit)
        if k:
            c2, w2, d2 = k
            new[i] = {**it, 'c': [c2[0], c2[1]], 'w': w2, 'd': d2, 'dveri': 'umensheno'}
            sc['umensheno'] += 1
        else:
            c2 = _sdvinut(it, r, union, others, P, cfg, unit)
            if c2 is not None:
                new[i] = {**it, 'c': [c2[0], c2[1]], 'dveri': 'sdvinuto'}
                sc['sdvinuto'] += 1
            else:
                gone.add(i)
                sc['ubrano'] += 1
                sc['ubrano_spisok'].append(it['type'])
                continue
        rects[i] = _rect(new[i]['c'], new[i]['w'], new[i]['d'], new[i]['rot'])
    sc['zagorozheno_stalo'] = _zagorozheno([rects[i] for i in checked if i not in gone], zones, tol)
    return [new[i] for i in range(len(here)) if i not in gone], sc
