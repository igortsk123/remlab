#!/usr/bin/env python3
"""ТУР С МЕБЕЛЬЮ ПО ОТВЕТУ НЕЙРОСЕТИ (T-20261208-41, владелец TG 4940/4941): `demo-data.json` тура, где во ВСЕХ комнатах стоит мебель
из поля `furniture` ответа — центр и размер РОВНО из ответа (ADR-0543: кодом не двигаем и не режем). У вида есть годная модель
подходящей формы — модель (растянута в размер из ответа), иначе — только для видов из `data/flat3d/fixture-roles.json` —
рисунок кодом (`strategy: opus_box`), остальное не ставится. На 2D-плане тура —
значки (`trial.mebel_znachki`, `trial.panels[].furniture`). Комната тура — весь контур комнаты (`rooms_geo[].poly`), не вырезанное «ядро»:
мебель стоит там, где её поставила нейросеть, в любой части комнаты.

Исключения из «кодом не двигаем» — общие правила владельца: стулья к обеденному столу (`opus_stulya.py`, с 17.12 выключено) и мебель не загораживает двери —
только сдвинуть вдоль своей стены, ровно настолько, чтобы не закрывать дверь (`opus_dveri.py`, правила `dveri_ne_zagorazhivat`, выключатель `enabled`; владелец 17.12, TG 7423).

Ось поворота — ровно из ответа нейросети (`rotation`; нет в ответе — 0): код её не меняет (владелец 17.12, TG 7423, ❓110). Единственное, что решает код, — какой из двух сторон этой оси
смотрит ЛИЦО у сидений (диван, кресло, пуф, банкетка): `storona_sidenya`, правило `sidenya` (владелец 18.12, TG 7763/7771), и у остального по типу —
кровать изголовьем, шкаф, комод, стеллаж, тумбы, кухня задом к ближней стене, стул лицом к столу: `storona_po_tipu`, правило `storona_po_tipu` (владелец 19.12, TG 8103).
Правила — `rules/opus-mebel-tur.json`.
Сборка отдельная: сайт /try её не вызывает.

  ~/venvs/scout/bin/python opus_mebel_tur.py <job_id> <result.json> <plan-clean.json> --out demo-data.json [--no-cams] [--old <прежняя версия>] [--vne <комнаты вне зоны>] [--tovary-iz-zhivogo]   # --old: пары ракурсов комнат с тем же ключом входов переносятся (считаются только правленые)
  # --vne (Z44 К2, нужен --old): комнаты вне зоны доработки «id,id» или «новый=прежний» — мебель, товары, ракурсы и значки берутся из --old как есть (байт в байт,
  # `dorabotka_storozh.py`), пересобираются только комнаты в зоне; сторож не сошёлся — код выхода 2, версию не публиковать. Без --vne — как всегда
Список видов без единой модели (под генерацию, по одному товару на вид) — `zakaz()`. Код выхода: 0 — собрано, 2 — честный отказ.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FLOORPLAN = os.path.join(HERE, '..', 'floorplan')
for p in (HERE, FLOORPLAN):
    if p not in sys.path:
        sys.path.insert(0, p)

from shapely.geometry import LineString, Point, Polygon  # noqa: E402
from shapely.geometry.polygon import orient  # noqa: E402
from shapely.ops import nearest_points, unary_union  # noqa: E402

import catalog_rules as CR  # noqa: E402
import korobki as K  # noqa: E402
import opus_dekor as ODK  # noqa: E402
import opus_dveri as OD  # noqa: E402
import opus_stulya as OS  # noqa: E402
import opus_storozh_mebeli as SM  # noqa: E402
import slot_rules as SR  # noqa: E402
import mesh_photo as MP  # noqa: E402

RULES = os.path.join(HERE, 'rules', 'opus-mebel-tur.json')
UMENSHENA = 'уменьшена'          # почему у `choose`: ни одна модель не подошла по форме — взята и уменьшена (правило `bez_korobok`)
PUSTO = 'opus_empty'              # код отказа гостиной/спальни, когда по ответу нейросети в ней не встал ни один предмет (исход «не удалось подобрать мебель»)
BOX = 'opus_box'                 # `strategy` предмета без модели: 3D рисует коробку его размера (`lib/configurator/fromDemo.ts`)


def rules() -> dict:
    with open(RULES, encoding='utf-8') as f:
        return json.load(f)


# ───────────────────────── куда смотрит предмет ─────────────────────────

def _unit(deg: float) -> tuple[float, float]:
    r = math.radians(deg)
    return (math.cos(r), math.sin(r))


def lico(item: dict) -> tuple[float, float, float]:
    """Предмет `korobki.predmet` (c, w, d, rot) → (угол лица тура, ширина, глубина) — как в ответе нейросети: `rot` без изменений, ширина и глубина не меняются местами."""
    return (item['rot'], item['w'], item['d'])


def wall_gap(c: tuple, n: tuple, half: float, poly: Polygon) -> float:
    """Расстояние от задней грани предмета (`n` — куда смотрит лицо) до стены комнаты за спиной, см. Центр вне комнаты — далеко."""
    far = LineString([c, (c[0] - n[0] * 5000, c[1] - n[1] * 5000)])
    hit = far.intersection(poly.exterior)
    if hit.is_empty:
        return 1e9
    return max(0.0, Point(c).distance(hit) - half)


def storona_sidenya(item: dict, others: list, poly: Polygon, scfg: dict) -> tuple[float, str | None]:
    """СТОРОНА ЛИЦА у сиденья (владелец TG 7763/7771, 18.12; правило `sidenya` в `rules/opus-mebel-tur.json`). Ось ответа нейросети (0/90/180/270)
    не меняем — решаем только, какой из двух сторон этой оси лицо. Нейросеть сторону не называет (в 21 туре сотни у всех диванов и кресел `rot` только 0 или 90).
    Лицо тура = (sin rot, cos rot). Правило (то же, что было в `facing()` до Z71, но только две стороны одной оси): спинкой к ближней стене;
    стоит не у стены (дальше `u_steny_cm`) — лицом к ближнему из `centry` (телевизор, камин, столик), нет такого — к ближней стене спинкой; обе стороны
    одинаково — лицом к середине комнаты. СТОРОЖ: лицо ближе `v_stenu_cm` к стене, а с обратной стороны просторнее — разворот на 180°.
    → (rot, причина: None — как в ответе | 'storona' — выбрана другая сторона | 'storozh' — сторож развернул)."""
    rot = float(item['rot'])
    if not scfg.get('enabled') or item['type'] not in scfg['vidy'] or rot % 90:
        return item['rot'], None
    c, half = (item['c'][0], item['c'][1]), item['d'] / 2

    def face(r: float) -> tuple[float, float]:
        return (round(math.sin(math.radians(r)), 6), round(math.cos(math.radians(r)), 6))

    cand = [rot % 360, (rot + 180) % 360]
    back = [wall_gap(c, face(r), half, poly) for r in cand]       # зазор от спинки до стены за ней при каждой из двух сторон
    i = min(range(2), key=lambda j: (round(back[j]), j))
    pick = None
    if abs(back[0] - back[1]) < 1:                                  # обе стороны одинаково — лицом к середине комнаты
        m = poly.representative_point()
        pick = max(cand, key=lambda r: face(r)[0] * (m.x - c[0]) + face(r)[1] * (m.y - c[1]))
    elif back[i] > scfg['u_steny_cm']:                              # не у стены — к якорю: телевизор, камин, столик
        targets = [o for o in others if o['type'] in scfg['centry']]
        if targets:
            near = min(targets, key=lambda o: math.dist(c, o['c']))
            vx, vy = near['c'][0] - c[0], near['c'][1] - c[1]
            pick = max(cand, key=lambda r: face(r)[0] * vx + face(r)[1] * vy)
    pick = cand[i] if pick is None else pick
    why = 'storona' if round(pick % 360) != round(rot % 360) else None
    ahead = wall_gap(c, tuple(-v for v in face(pick)), half, poly)   # зазор от лица до стены впереди
    behind = wall_gap(c, face(pick), half, poly)
    fx, fy = face(pick)
    anchor_ahead = any(o['type'] in scfg['centry'] and (o['c'][0] - c[0]) * fx + (o['c'][1] - c[1]) * fy > 0
                       and math.dist(c, o['c']) <= ahead + half + 50 for o in others)   # телевизор у этой стены впереди — «стена» за ним не в счёт
    if ahead < scfg['v_stenu_cm'] and behind > ahead and not anchor_ahead:
        return (pick + 180) % 360, 'storozh'
    return pick, why


def os_po_dline(item: dict, tcfg: dict) -> tuple[dict, bool]:
    """ОСЬ КРОВАТИ (T-20261220-krovat-podushki, владелец TG 5768): ответ «ширина 2 м, длина 1,4–1,6» без поворота — кровать лежит вдоль длинной
    стороны пятна, а не поперёк. Пятно на плане то же: ширина и глубина меняются местами вместе с поворотом на 90°. Виды — `dlinoj_vdol`.
    → (предмет, поправлен ли)."""
    if not tcfg.get('enabled') or item['type'] not in tcfg.get('dlinoj_vdol', ()) or item['rot'] % 90 or item['w'] <= item['d']:
        return item, False
    return {**item, 'w': item['d'], 'd': item['w'], 'rot': (item['rot'] + 90) % 360}, True


def proemy_linii(geo: dict, sdvig: tuple, vidy) -> list:
    """Проёмы комнаты (`room_geo`: `poly_openings` на рёбрах `poly`) видов `vidy` → отрезки в координатах плана."""
    ring, out = geo['poly'], []
    for o in geo['poly_openings']:
        if o.get('kind') not in vidy:
            continue
        a, b = ring[o['edge']], ring[(o['edge'] + 1) % len(ring)]
        length = math.dist(a, b) or 1.0
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        out.append(LineString([(a[0] + ux * s + sdvig[0], a[1] + uy * s + sdvig[1]) for s in (o['offset_cm'], o['offset_cm'] + o['width_cm'])]))
    return out


def proem_za_spinoj(item: dict, rot: float, poly: Polygon, proemy: list, nahlyost: float) -> bool:
    """Есть ли проём на стене за задней гранью: полоса шириной предмета (без `nahlyost` с краёв) от центра назад до стены пересекает проём."""
    c = (item['c'][0], item['c'][1])
    n = (math.sin(math.radians(rot)), math.cos(math.radians(rot)))
    half = max(1.0, item['w'] / 2 - nahlyost)
    far = item['d'] / 2 + wall_gap(c, n, item['d'] / 2, poly) + 10
    t = (-n[1], n[0])
    e = (c[0] - n[0] * far, c[1] - n[1] * far)
    polosa = Polygon([(c[0] + t[0] * half, c[1] + t[1] * half), (c[0] - t[0] * half, c[1] - t[1] * half),
                      (e[0] - t[0] * half, e[1] - t[1] * half), (e[0] + t[0] * half, e[1] + t[1] * half)])
    return any(polosa.intersects(line) for line in proemy)


def krovat_ryadom(t: dict, beds: list) -> dict | None:
    """Кровать, при которой стоит прикроватная тумба (ближняя из тех, до чьей середины не дальше полудиагонали + 60 см)."""
    near = [b for b in beds if math.dist(t['c'], b['c']) <= math.hypot(b['w'], b['d']) / 2 + 60]
    return min(near, key=lambda b: math.dist(t['c'], b['c'])) if near else None


def proverka_krovatej(items: list, poly: Polygon, tcfg: dict) -> list:
    """АВТОПРОВЕРКА СБОРКИ (T-20261220-krovat-podushki, защита TG 2671). Предметы комнаты в координатах `poly` с итоговым поворотом:
    изголовье кровати не дальше `v_stenu_cm` от стены; прикроватная тумба рядом с кроватью — у её изголовья, а не у ног.
    → нарушения [{'chto': 'izgolovie' | 'tumba', 'cm': насколько}]."""
    if not tcfg.get('enabled'):
        return []
    out, beds = [], [i for i in items if i['type'] == 'кровать' and not i['rot'] % 90]

    def lico_vektor(r: float) -> tuple[float, float]:
        return (round(math.sin(math.radians(r)), 6), round(math.cos(math.radians(r)), 6))

    for bed in beds:
        gap = wall_gap((bed['c'][0], bed['c'][1]), lico_vektor(bed['rot']), bed['d'] / 2, poly)
        if gap > tcfg['v_stenu_cm']:
            out.append({'chto': 'izgolovie', 'cm': round(gap)})
    for t in (i for i in items if i['type'] == 'тумба прикроватная'):
        bed = krovat_ryadom(t, beds)
        if bed is None:
            continue
        fx, fy = lico_vektor(bed['rot'])
        k_nogam = (t['c'][0] - bed['c'][0]) * fx + (t['c'][1] - bed['c'][1]) * fy   # >0 — от середины кровати в сторону ног
        if k_nogam > -bed['d'] * 0.2:
            out.append({'chto': 'tumba', 'cm': round(k_nogam + bed['d'] / 2)})       # на сколько тумба отстоит от торца изголовья
    return out


def os_po_tumbam(bed: dict, tumby: list) -> float | None:
    """ОСЬ ПО ТУМБАМ (лист 068 сотни): ответ поставил обе тумбы у торцов кровати, а не по бокам — значит кровать лежит поперёк своего пятна и
    изголовьем к тумбам. Только когда тумб две с разных торцов, обе по одну сторону от середины и после поворота на 90° встают по бокам.
    → новый rot или None."""
    if len(tumby) < 2 or bed['rot'] % 90:
        return None
    fx, fy = (round(math.sin(math.radians(bed['rot']))), round(math.cos(math.radians(bed['rot']))))
    tx, ty = -fy, fx
    dv = [(t['c'][0] - bed['c'][0], t['c'][1] - bed['c'][1]) for t in tumby]
    vdol = [x * fx + y * fy for x, y in dv]
    poperek = [x * tx + y * ty for x, y in dv]
    u_torcov = all(abs(a) > bed['d'] / 2 for a in vdol) and min(vdol) < 0 < max(vdol)
    sboku = all(abs(a) > bed['w'] / 2 for a in vdol) and all(abs(p) <= bed['d'] / 2 for p in poperek)
    if not (u_torcov and sboku and (all(p > 0 for p in poperek) or all(p < 0 for p in poperek))):
        return None
    s = 1 if poperek[0] > 0 else -1                                  # изголовье — в сторону тумб, лицо — от них
    return math.degrees(math.atan2(-s * tx, -s * ty)) % 360


def prizhat_krovati(items: list, plan: list, geo: dict, sdvig: tuple, poly: Polygon, tcfg: dict, dveri: dict) -> list:
    """КРОВАТЬ ИЗГОЛОВЬЕМ К СТЕНЕ (T-20261220-krovat-podushki, 2-й круг; правило `prizhat`). Разворот стороны не помог — кровать дальше
    `v_stenu_cm` от стены (ответ поставил с отступом; уменьшенная модель встала по середине пятна): придвигаем вдоль её оси к стене за
    изголовьем вместе с тумбами; под окном оставляем `u_okna_cm` (радиатор, шторы). Не двигаем, если дальше `do_cm`, за изголовьем дверь или
    проём, на пути другая мебель, зона двери или стена. Ось по тумбам — `os_po_tumbam`. `items` — предметы в координатах комнаты, `plan` — те же
    в координатах листа (тот же порядок); оба меняются на месте. → [{'i', 'bylo_c', 'cm', 'os', 'pochemu_net'}]."""
    cfg = tcfg.get('prizhat') or {}
    if not tcfg.get('enabled') or not cfg.get('enabled'):
        return []
    okna = proemy_linii(geo, sdvig, ('window',))
    prohody = proemy_linii(geo, sdvig, ('door', 'opening'))
    zony = OD.zony([o for o in geo['poly_openings'] if o.get('kind') == 'door'], sdvig, geo['poly'], poly, dveri) if dveri.get('enabled') else []
    ploskoe = (ODK.RUG_ROLE, ODK.MIRROR_ROLE, 'полка', 'картина')
    beds = [p for p in plan if p['type'] == 'кровать' and not p['rot'] % 90]
    out = []

    def lico_vektor(r: float) -> tuple[float, float]:
        return (round(math.sin(math.radians(r))), round(math.cos(math.radians(r))))

    def do_steny(c: tuple, f: tuple) -> float:                      # от середины предмета назад (против лица) до стены
        hit = LineString([c, (c[0] - f[0] * 5000, c[1] - f[1] * 5000)]).intersection(poly.exterior)
        return 1e9 if hit.is_empty else Point(c).distance(hit)

    def mesto(p: dict, c=None) -> Polygon:
        return OD._rect(c or p['c'], p['w'], p['d'], p['rot'])

    for i, bed in enumerate(plan):
        if not any(bed is b for b in beds):
            continue
        svoi = [j for j, t in enumerate(plan) if t['type'] == 'тумба прикроватная' and krovat_ryadom(t, beds) is bed]
        zapis = {'i': i, 'bylo_c': tuple(bed['c']), 'cm': 0, 'os': False, 'pochemu_net': None}
        rot = os_po_tumbam(bed, [plan[j] for j in svoi])
        if rot is not None:
            bed['rot'] = items[i]['rot'] = rot
            zapis['os'] = True
            for j in svoi:
                if abs(plan[j]['w'] - plan[j]['d']) <= tcfg['tumba_povorot_do_cm']:
                    plan[j]['rot'] = items[j]['rot'] = rot
        f = lico_vektor(bed['rot'])
        zazor = do_steny(tuple(bed['c']), f) - bed['d'] / 2
        if zazor <= tcfg['v_stenu_cm'] and not (zapis['os'] and zazor < 0):
            if zapis['os']:
                out.append(zapis)
            continue
        u_okna = proem_za_spinoj(bed, bed['rot'], poly, okna, tcfg['proem_nahlyost_cm'])
        delta = zazor - (cfg['u_okna_cm'] if u_okna and zazor > 0 else 0)          # >0 — к изголовью
        hody = {i: delta}
        for j in svoi:                                               # тумба идёт за кроватью, но не дальше своей стены
            t = plan[j]
            polu = (t['w'] if (t['rot'] - bed['rot']) % 180 else t['d']) / 2
            hody[j] = max(0.0, min(delta, do_steny(tuple(t['c']), f) - polu))
        novye = {j: (round(plan[j]['c'][0] - f[0] * h, 1), round(plan[j]['c'][1] - f[1] * h, 1)) for j, h in hody.items()}
        prochie = [p for j, p in enumerate(plan) if j not in hody and p['type'] not in ploskoe]
        net = None
        if abs(delta) > cfg['do_cm']:
            net = 'далеко'
        elif delta > 0 and proem_za_spinoj(bed, bed['rot'], poly, prohody, tcfg['proem_nahlyost_cm']):
            net = 'за изголовьем дверь или проём'
        for j, c in novye.items():
            if net or not hody[j]:
                continue
            bylo, stalo = mesto(plan[j]), mesto(plan[j], c)
            put = bylo.union(stalo).convex_hull
            chuzhoe = next((p['type'] for p in prochie if put.intersection(mesto(p)).area > bylo.intersection(mesto(p)).area + 1), None)
            if chuzhoe:
                net = f'на пути {chuzhoe}'
            elif any(stalo.intersection(z).area > bylo.intersection(z).area + 1 for z in zony):
                net = 'встанет в зону двери'
            elif stalo.difference(poly.buffer(1)).area > bylo.difference(poly.buffer(1)).area + 1:
                net = 'не помещается в комнату'
        if net:
            zapis['pochemu_net'] = net
        else:
            for j, c in novye.items():
                if hody[j]:
                    plan[j]['c'] = c
                    items[j].update(x=round(c[0] - sdvig[0], 1), y=round(c[1] - sdvig[1], 1))
            zapis['cm'] = round(delta)
        out.append(zapis)
    return out


def perelozhit_kovyor(items: list, plan: list, beds: list, sdvig: tuple, poly: Polygon, otvet: list) -> int:
    """Ковёр кода под кроватью, которую повернули или придвинули, кладём заново тем же `opus_dekor.kovyor_mesto`; ковёр ответа нейросети не
    трогаем. `beds` — [(кровать плана, где была)]. Не лёг в комнату — сдвигаем вместе с кроватью. → сколько переложено."""
    x0, y0, n = sdvig[0], sdvig[1], 0
    for bed, bylo_c in beds:
        for it, p in zip(items, plan):
            if p['type'] != ODK.RUG_ROLE or any(a['type'] == ODK.RUG_ROLE and math.dist(a['c'], p['c']) <= 30 for a in otvet) \
                    or math.dist(p['c'], bylo_c) > max(bed['w'], bed['d']):
                continue
            x, _ = ODK.kovyor_mesto('bedroom', [bed], poly, lambda w, d, r=p: {'w': r['w'], 'd': r['d'], 'sid': ''},
                                    lambda c, w, d, rot: {'x': round(c[0] - x0, 1), 'y': round(c[1] - y0, 1), 'w': round(w, 1), 'd': round(d, 1), 'rot': rot})
            if not x:
                c = (round(p['c'][0] + bed['c'][0] - bylo_c[0], 1), round(p['c'][1] + bed['c'][1] - bylo_c[1], 1))
                if c == tuple(p['c']) or not poly.buffer(2).contains(OD._rect(c, p['w'], p['d'], p['rot'])):
                    continue
                x = {'x': round(c[0] - x0, 1), 'y': round(c[1] - y0, 1), 'w': p['w'], 'd': p['d'], 'rot': p['rot']}
            it.update(x)
            p.update(c=(x['x'] + x0, x['y'] + y0), w=x['w'], d=x['d'], rot=x['rot'])
            n += 1
    return n


def znachok(item: dict, sdvig: tuple, info: dict) -> dict:
    """ЗНАЧОК 2D = ПРЕДМЕТ 3D (T-20261220-krovat-podushki: 2D рисовал подушки у стены, а 3D — от стены). Место, размер и сторона берутся из
    предмета тура (`x`, `y`, `w`, `d`, `rot`; `sdvig` — начало комнаты на плане), вид и подписи — из `info`. Одна функция у сборки и перевыпуска.
    Изголовье значка — у местного −d/2, поэтому поворот плана = −поворот тура."""
    return {'type': info['type'], 'c': [round(item['x'] + sdvig[0], 1), round(item['y'] + sdvig[1], 1)], 'h': info['h'], 'ru': info['ru'],
            'en': info['en'], 'w': item['w'], 'd': item['d'], 'rot': (-item['rot']) % 360, 'goods': item.get('strategy') != BOX,
            **({'flat': True} if info.get('flat') else {})}


def perenesennaya_komnata(items: list, geo: dict, sdvig: tuple, poly: Polygon, tcfg: dict, otvet: list,
                          dveri: dict | None = None, scfg: dict | None = None) -> tuple[list, dict]:
    """ПЕРЕНЕСЁННАЯ МЕБЕЛЬ ГОТОВОГО ТУРА — то же правило стороны, что у сборки (T-20261220-krovat-podushki: перевыпуск переносил мебель 18.12,
    и правило 19.12 до сотни не доходило). `items` — предметы тура (координаты комнаты, `sdvig` — её начало на плане), `geo` — `room_geo` той же
    комнаты, `otvet` — мебель ответа по этому этажу (`trial.panels[].furniture` сборщика: пятно ДО подгонки модели). Место предмета (`x`, `y`)
    не меняется, кроме кровати не у стены (`prizhat_krovati`: придвигаем изголовьем); у кровати поперёк пятна — поворот оси, уменьшенная модель подгоняется заново (не крупнее пятна), ковёр под кроватью, положенный
    кодом, переложен тем же `opus_dekor.kovyor_mesto`. Сиденья — правилом `sidenya` (`scfg`, по умолчанию из правил; Z95, TG 5786), как у сборки.
    → (предметы, {'povernuto': [...], 'os': n, 'kovry': n, 'narusheniya': [...]})."""
    import trial_bundle as TB
    res = [{**it, **({'sku': dict(it['sku'])} if isinstance(it.get('sku'), dict) else {})} for it in items]
    itog = {'povernuto': [], 'os': 0, 'kovry': 0, 'prizhato': [], 'narusheniya': []}
    if not tcfg.get('enabled'):
        return res, itog
    x0, y0 = sdvig
    plan = [{'type': TB._base_role(it.get('role') or ''), 'c': (it['x'] + x0, it['y'] + y0), 'w': it['w'], 'd': it['d'], 'rot': float(it['rot'])}
            for it in res]

    def iz_otveta(p: dict) -> dict | None:
        near = [a for a in otvet if a['type'] == p['type'] and math.dist(a['c'], p['c']) <= 100]
        return min(near, key=lambda a: math.dist(a['c'], p['c'])) if near else None

    mesta, povorot_osi = [], []
    for it, p in zip(res, plan):
        a = iz_otveta(p)
        mesto = dict(p)                                                 # пятно предмета: по нему решает сборка (а не по уменьшенной модели)
        if a is not None:
            vdol = (p['rot'] - a['rot']) % 180 == 0                     # ось предмета ещё та, что в ответе
            mesto['w'], mesto['d'] = (a['w'], a['d']) if vdol else (a['d'], a['w'])
        fixed, bylo = os_po_dline(mesto, tcfg)
        if bylo:
            w, d, h = it['w'], it['d'], it['h']
            if abs(w - mesto['w']) < 1.5 and abs(d - mesto['d']) < 1.5:      # модель растянута ровно по пятну — меняем стороны местами
                nw, nd, nh = d, w, h
            else:                                                       # уменьшенная (`vpisat`) — вписываем ту же модель в повёрнутое пятно
                k = min(fixed['w'] / w, fixed['d'] / d)
                nw, nd, nh = round(w * k, 1), round(d * k, 1), round(h * k, 1)
            sku = it.get('sku') or {}
            if sku.get('w') == round(w) and sku.get('d') == round(d):     # в карточке — размер места: держим вместе с предметом
                sku.update(w=round(nw), d=round(nd), h=round(nh))
            it.update(w=nw, d=nd, h=nh, rot=fixed['rot'])
            p.update(w=nw, d=nd, rot=fixed['rot'])
            itog['os'] += 1
            povorot_osi.append(p)
        mesta.append(fixed)
    proemy = proemy_linii(geo, sdvig, tcfg.get('za_izgolovem_ne', ()))
    scfg = (rules().get('sidenya') or {}) if scfg is None else scfg
    for i, (it, p, mesto) in enumerate(zip(res, plan, mesta)):
        others = [o for j, o in enumerate(mesta) if j != i]
        rot, why_s = storona_sidenya({**mesto, 'rot': p['rot']}, others, poly, scfg)      # как у сборки: сначала сиденья (Z95), потом по типу
        rot, why = storona_po_tipu({**mesto, 'rot': rot}, others, poly, tcfg, proemy)
        if round(float(rot) % 360) != round(p['rot'] % 360):
            itog['povernuto'].append({'role': it.get('role'), 'bylo': p['rot'], 'stalo': rot, 'pochemu': why or f'sidenya_{why_s}'})
            it['rot'] = p['rot'] = rot
    izmeneny = [(p, tuple(p['c'])) for p in povorot_osi]
    itog['prizhato'] = prizhat_krovati(res, plan, geo, sdvig, poly, tcfg, dveri if dveri is not None else rules().get('dveri_ne_zagorazhivat') or {})
    for z in itog['prizhato']:
        if (z['cm'] or z['os']) and not any(p is plan[z['i']] for p, _ in izmeneny):
            izmeneny.append((plan[z['i']], z['bylo_c']))
    itog['kovry'] = perelozhit_kovyor(res, plan, izmeneny, sdvig, poly, otvet)
    itog['narusheniya'] = proverka_krovatej(plan, poly, tcfg)
    return res, itog


def storona_po_tipu(item: dict, others: list, poly: Polygon, tcfg: dict, proemy: list = ()) -> tuple[float, str | None]:
    """СТОРОНА ЛИЦА ПО ТИПУ, кроме сидений (владелец TG 8103, 19.12; правило `storona_po_tipu` в `rules/opus-mebel-tur.json`). Страховка, ответ
    нейросети не заменяет: центр, размер и пятно не меняются, выбор только между rot и rot+180 (нет поворота в ответе — между 0 и 180).
    `k_stene` (кровать — изголовьем, шкаф, комод, стеллаж, тумбы, кухня…) — задом к ближней стене, обе стороны одинаково — лицом к середине
    комнаты; `k_stolu` (стул) — лицом к ближнему столу не дальше `stol_do_cm`. СТОРОЖ: лицо ближе `v_stenu_cm` к стене, а сзади просторнее —
    разворот на 180°. Виды `gluhaya` (кровать): за задом проём из `proemy` (окно, дверь), а другой конец той же оси упирается в глухую стену
    (не дальше `v_stenu_cm`) — спинкой к глухой. Угол не кратен 90 (весь план на листе повёрнут) — не трогаем.
    Виды `kak_krovat` (прикроватная тумба) рядом с кроватью смотрят туда же, куда изножье: по оси из ответа обе тумбы у боковой стены
    оказывались ящиками в кровать. Поворот на 90° — только тумбе почти квадратной (`tumba_povorot_do_cm`), причина 'krovat'.
    Z95 (владелец TG 5786): виды `k_stene_dop` (унитаз, раковина, стиральная машина, вешалка) — как `k_stene`; `stul_4` — почти квадратный стул
    (|w − d| ≤ `kvadrat_do_cm`) смотрит на стол с любой из 4 сторон, а не только rot/rot+180 (стол сбоку оси — стул стоял боком).
    → (rot, причина: None — как в ответе | 'storona' — задом к стене / лицом к столу | 'storozh' — сторож развернул | 'gluhaya' — к глухой стене)."""
    rot = float(item['rot'])
    tip = item['type']
    stoly = (tcfg.get('k_stolu') or {}).get(tip)
    dop = tcfg.get('k_stene_dop') or {}
    k_stene = set(tcfg.get('k_stene', ())) | set(dop.get('vidy', ()) if dop.get('enabled') else ())
    if not tcfg.get('enabled') or rot % 90 or (tip not in k_stene and not stoly):
        return item['rot'], None
    if tip in tcfg.get('kak_krovat', ()):
        bed = krovat_ryadom(item, [o for o in others if o['type'] == 'кровать'])
        if bed is not None:
            brot = storona_po_tipu(bed, [o for o in others if o is not bed], poly, tcfg, proemy)[0] % 360
            chetvert = (brot - rot) % 180 != 0
            if not brot % 90 and not (chetvert and abs(item['w'] - item['d']) > tcfg['tumba_povorot_do_cm']):
                return (brot, 'krovat') if brot != rot % 360 else (item['rot'], None)
    c, half = (item['c'][0], item['c'][1]), item['d'] / 2

    def face(r: float) -> tuple[float, float]:
        return (round(math.sin(math.radians(r)), 6), round(math.cos(math.radians(r)), 6))

    cand = [rot % 360, (rot + 180) % 360]
    pick = None
    if stoly:
        near = [o for o in others if o['type'] in stoly and math.dist(c, o['c']) <= tcfg['stol_do_cm']]
        if not near:
            return item['rot'], None
        s = min(near, key=lambda o: math.dist(c, o['c']))
        vx, vy = s['c'][0] - c[0], s['c'][1] - c[1]
        s4 = tcfg.get('stul_4') or {}
        if s4.get('enabled') and abs(item['w'] - item['d']) <= s4['kvadrat_do_cm']:
            cand = [(rot + k * 90) % 360 for k in range(4)]             # пятно почти квадратное — поворот на 90° его не меняет
        dots = [face(r)[0] * vx + face(r)[1] * vy for r in cand]
        best = max(dots)
        if sum(1 for x in dots if best - x < 1) > 1:                     # две стороны одинаково к столу (стол сбоку оси / по диагонали) — не решить
            return item['rot'], None
        pick = cand[dots.index(best)]
    else:
        back = [wall_gap(c, face(r), half, poly) for r in cand]       # зазор от задней грани до стены за ней при каждой из двух сторон
        if abs(back[0] - back[1]) < 1:
            m = poly.representative_point()
            pick = max(cand, key=lambda r: face(r)[0] * (m.x - c[0]) + face(r)[1] * (m.y - c[1]))
        else:
            pick = cand[0] if back[0] < back[1] else cand[1]
        if tip in tcfg.get('gluhaya', ()) and proemy:                   # за изголовьем не окно и не дверь, если есть глухая стена напротив
            okno = [proem_za_spinoj(item, r, poly, proemy, tcfg['proem_nahlyost_cm']) for r in cand]
            j = cand.index(pick)
            if okno[j] and not okno[1 - j] and back[1 - j] <= tcfg['v_stenu_cm']:
                return cand[1 - j], 'gluhaya'                           # сторожа не зовём: вернул бы к окну
        ahead = wall_gap(c, tuple(-v for v in face(pick)), half, poly)
        behind = wall_gap(c, face(pick), half, poly)
        if ahead < tcfg['v_stenu_cm'] and behind > ahead:
            return (pick + 180) % 360, 'storozh'
    return pick, ('storona' if round(pick % 360) != round(rot % 360) else None)


# ───────────────────────── товары ─────────────────────────

def _f(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x > 0 else None


def load_catalog(cfg: dict, fetch=None, has_mesh=None, foto=None) -> dict:
    """{тип: [товар]} по ролям правил: товар в продаже с размерами. `mesh` — годная для кадра модель (`trial_demo.item_has_mesh`:
    лежит на сервере и своего цвета), `msid` — её ключ. `foto(sid, адрес)` → 'img/…' | None — фото плоского товара (ковра): нет функции —
    только готовая плитка витрины `/demo/img`; нет фото — товара как будто нет."""
    import catalog_items as CI
    real = fetch is None and has_mesh is None
    fetch = fetch or CI.fetch
    rows: dict = {}
    for r in fetch(f"select cat_role, shop_mid, external_id, name, w_cm, d_cm, h_cm, {MP.photo_sql(None)}, len_cm, dia_cm "
                   f"from products p where {CR.products_shown_sql()}"):    # то же условие показа, что у коробок /try (korobki.sql_rolej): товар с мёртвым фото в тур не ставим
        rows.setdefault(f'products:{r[0]}', []).append((r[1:], 'products'))
    for room in ('bedroom', 'hall'):
        M = CI._rc(room)
        for r in fetch(f"select role, shop_mid, external_id, name, w_cm, d_cm, h_cm, {MP.photo_sql(None)}, null, null "
                       f"from room_catalog where {M.shown_where(M.rules())}"):
            rows.setdefault(f'{room}:{r[0]}', []).append((r[1:], f'room_catalog:{room}'))
    if has_mesh is None:
        import flat215_demo as FD
        import scene_inputs as SI
        import trial_demo as TD

        def has_mesh(mid, eid, name):  # noqa: E306
            m = FD._msid(f'{mid}_{eid}') if TD.item_has_mesh({'mid': mid, 'eid': eid, 'name': name}) else None
            return m if m and SI.mesh_path(m) else None     # модель на сайте есть, а файла у рендера нет — «Сделать фото» даёт 409 inputs_missing (T-20261218-mesh-bez-fajla): моделью не ставим
    out = Catalog()
    seen_mesh: dict = {}
    for tip, keys in cfg['roli'].items():
        got = []
        ne = [s.lower() for s in cfg['ne_beryom'].get(tip, [])]
        for key in keys:
            for (mid, eid, name, w, d, h, img, ln, dia), origin in rows.get(key, []):
                w, d, h = _f(w) or _f(ln) or _f(dia), _f(d) or _f(dia), _f(h)
                if not (w and d and h) or any(s in str(name).lower() for s in ne) or h > cfg['vysota_max_cm'].get(tip, 1e9) \
                        or h < (cfg.get('vysota_min_cm') or {}).get(tip, 0):
                    continue
                sid = f'{mid}_{eid}'
                if sid not in seen_mesh:
                    seen_mesh[sid] = has_mesh(mid, eid, name)
                got.append({'sid': sid, 'name': name, 'w': w, 'd': d, 'h': h, 'img': img, 'origin': origin, 'msid': seen_mesh[sid],
                            'role': key.split(':', 1)[1]})
        out[tip] = got
    for tip, keys in cfg.get('ploskie', {}).items():
        out[tip] = _ploskie(tip, [r for key in keys for r in rows.get(key, [])], cfg, foto)
    if real and (cfg.get('dekor') or {}).get('enabled'):
        try:
            out.dekor = ODK.load_kandidaty()
        except Exception as e:  # noqa: BLE001 — декор не должен ронять тур: без кандидатов декора нет
            print(f'WARN:opus_dekor: кандидаты не загружены: {repr(e)[:200]}', flush=True)
    return out


class Catalog(dict):
    """{тип: [товар]} + `dekor` — кандидаты декора (`opus_dekor.load_kandidaty`); у подставных каталогов тестов поля нет — декора нет."""
    dekor = None


def _ploskie(tip: str, rows: list, cfg: dict, foto=None) -> list:
    """ПЛОСКИЕ ВИДЫ (ковёр; владелец TG 4964, стратегия `procedural_plane` канона `rules/asset-strategies.json`): модели нет и не будет —
    тур рисует плоскость ТОЧНОГО размера товара с вырезкой его фото. Нужны фото и две стороны; высота не нужна; детские, резиновые и
    прочие «не для комнаты» (`unfit`, `rug_kids`) не берём."""
    import rug_kids
    import unfit
    import trial_bundle as TB
    own_foto = foto is None
    foto = foto or (lambda sid, url: (lambda f: f if f and ODK.na_prode(f) else None)(TB.demo_img(url)))    # плитка не на проде — ковёр без фото в 3D, товара как будто нет
    ne = [x.lower() for x in cfg['ne_beryom'].get(tip, [])]
    cand = []
    for (mid, eid, name, w, d, h, img, ln, dia), origin in rows:
        w, d = _f(w) or _f(ln), _f(d) or _f(dia)
        if not (w and d and img) or any(x in str(name).lower() for x in ne) or unfit.unfit(tip, name, None, None, d=d) \
                or rug_kids.is_kids_rug(img):
            continue
        cand.append((mid, eid, name, w, d, img, origin))
    if own_foto:
        ODK.prefetch([TB.demo_img(c[5]) for c in cand])           # плитки проверяем пулом заранее — ниже `na_prode` отвечает из памяти
    got = []
    for mid, eid, name, w, d, img, origin in cand:
        sid = f'{mid}_{eid}'
        f = foto(sid, img)
        if f:
            got.append({'sid': sid, 'name': name, 'w': w, 'd': d, 'h': cfg['ploskie_tolschina_cm'], 'img': img, 'foto': f, 'origin': origin,
                        'msid': None, 'role': tip})
    return got


def bez_tyazhyolyh(catalog: dict, ves, cfg: dict) -> int:
    """Модель на сайте ≤ `model_max_bytes` (P-040): `ves(msid)` — размер файла, который реально отдаст сервер (лёгкая копия, иначе исходник
    галереи), None — не отдаётся. Тяжёлой или пропавшей модели у товара как будто нет. → сколько разных моделей отсеяно."""
    drop: dict = {}
    for pool in catalog.values():
        for p in pool:
            if p['msid']:
                if p['msid'] not in drop:
                    n = ves(p['msid'])
                    drop[p['msid']] = n is None or n > cfg['model_max_bytes']
                if drop[p['msid']]:
                    p['msid'] = None
    return sum(drop.values())


def misfit(w: float, d: float, p: dict, cfg: dict) -> float | None:
    """Насколько товар не подходит месту w×d (0 — точь-в-точь); None — модель растягивать нельзя. Длинная/короткая стороны сравниваются
    как есть: у каталога ширина и глубина записаны вдоль тех же осей, что у предмета после `facing`."""
    rw, rd = w / p['w'], d / p['d']
    if max(rw, 1 / rw, rd, 1 / rd) > cfg['storona_max'] or max(rw / rd, rd / rw) > cfg['proporciya_max']:
        return None
    return abs(math.log(rw)) + abs(math.log(rd))


def vpisat(w: float, d: float, p: dict) -> tuple[float, float, float]:
    """Габарит модели, вписанной в место w×d одним коэффициентом по трём сторонам (без искажения; не увеличиваем) → (w, d, h)."""
    k = min(1.0, w / p['w'], d / p['d'])
    return p['w'] * k, p['d'] * k, p['h'] * k


_NOVYE: dict = {}


def novye_sid(rule: dict) -> frozenset:
    """Товары отбора Z60 (`novye_pervymi.spisok` — json рядом с правилами, ключ `sid`)."""
    name = rule['spisok']
    if name not in _NOVYE:
        with open(os.path.join(os.path.dirname(RULES), name), encoding='utf-8') as f:
            _NOVYE[name] = frozenset(json.load(f)['sid'])
    return _NOVYE[name]


def _rotaciya(seed: str, tip: str, sid: str) -> str:
    return hashlib.sha1(f'{seed}|{tip}|{sid}'.encode()).hexdigest()


def razmer_mesta_ok(p: dict, w: float, d: float, u_dveri: bool, rule: dict) -> bool:
    """Правило `razmer_mesta` (владелец TG 7754): у двери/прохода размер места — максимум (товар не больше ни по одной стороне, `dopusk_cm` — на округление
    каталога); в остальных местах — коридор от размера места, числа те же, что у шаблонов комнат (`zones.json → template_slot_envelopes.tolerance`, −20 % / +10 %)."""
    if u_dveri:
        return p['w'] <= w + rule['dopusk_cm'] and p['d'] <= d + rule['dopusk_cm']
    lo, hi = SR.slot_envelopes().get('tolerance') or [0.8, 1.1]
    return lo <= p['w'] / w <= hi and lo <= p['d'] / d <= hi


def choose(tip: str, w: float, d: float, catalog: dict, cfg: dict, seed: str = '', u_dveri: bool = False) -> tuple[dict | None, str]:
    """(товар с моделью | None, почему коробка: '' | 'нет товара' | 'нет модели' | 'форма'). Из моделей вида — ближайшая по размеру;
    ни одна не подходит без заметного искажения — коробка. Правило `novye_pervymi`: среди моделей, чья посадка не хуже лучшей больше чем на `dopusk`,
    первыми идут новые (отбор Z60); какая именно — по хешу `seed` (лист) + вида + товара, чтобы на разных листах вставали разные."""
    pool = catalog.get(tip) or []
    if not pool:
        return None, 'нет товара'
    with_mesh = [p for p in pool if p['msid']]
    if not with_mesh:
        return None, 'нет модели'
    fits = [(m, p) for p in with_mesh if (m := misfit(w, d, p, cfg)) is not None]
    rm = cfg.get('razmer_mesta') or {}
    razmer = bool(rm.get('enabled')) and fits
    if razmer:
        fits = [x for x in fits if razmer_mesta_ok(x[1], w, d, u_dveri, rm)]
    if not fits:
        if not cfg.get('bez_korobok'):
            return None, 'размер места' if razmer else 'форма'
        # без коробок (T-20261214, показ): модель вида с самой похожей пропорцией, уменьшенная целиком (`vpisat`)
        return min(with_mesh, key=lambda p: (round(abs(math.log((w / d) / (p['w'] / p['d']))), 3), round(abs(math.log(w / p['w'])), 3),
                                             p['sid'])), UMENSHENA
    best = min(fits, key=lambda x: (round(x[0], 3), x[1]['sid']))
    rule = cfg.get('novye_pervymi') or {}
    if rule.get('enabled'):
        novye = novye_sid(rule)
        ok = [x for x in fits if x[1]['sid'] in novye and round(x[0], 3) <= round(best[0], 3) + rule['dopusk']]
        if ok:
            return min(ok, key=lambda x: (_rotaciya(seed, tip, x[1]['sid']), x[1]['sid']))[1], ''
    return best[1], ''


def choose_flat(tip: str, w: float, d: float, catalog: dict) -> dict | None:
    """Плоский товар (ковёр), ближайший по размеру месту w×d: стороны сравниваются длинная с длинной. Ничего нет — None (останется
    плоская плита места без фото)."""
    pool = catalog.get(tip) or []
    a, b = max(w, d), min(w, d)
    return min(pool, key=lambda p: (round(abs(math.log(a / max(p['w'], p['d']))) + abs(math.log(b / min(p['w'], p['d']))), 3), p['sid']),
               default=None)


def _klyuch(p: dict) -> str:
    """Ключ «этот товар уже стоит в другой комнате»: модель (`msid`), у плоского товара без модели — `sid`."""
    return str(p.get('msid') or p['sid'])


def _ball_ploskogo(p: dict, w: float, d: float) -> float:
    a, b = max(w, d), min(w, d)
    return abs(math.log(a / max(p['w'], p['d']))) + abs(math.log(b / min(p['w'], p['d'])))


def vybrat(tip: str, w: float, d: float, catalog: dict, cfg: dict, zanyato: set, seed: str = '', u_dveri: bool = False) -> tuple[dict | None, str, str]:
    """Выбор товара на место с «памятью комнат» (Z27: одна и та же кровать/комод во всех комнатах квартиры).
    → (товар | None, почему коробка — как у `choose`, причина повтора: '' | 'нет другой' | 'хуже посадка').
    Правило `bez_povtorov` выключено или `zanyato` пуст — ровно прежний выбор. Ближайший по размеру товар уже стоит в другой комнате → берём ближайший из
    НЕзанятых, если посадка не хуже ближайшего больше чем на `dobavka_max` (сумма |ln| сторон; у «уменьшенной» модели порога нет, она и так вписана);
    иначе остаётся прежний (повтор допускается и записывается причиной)."""
    flat = tip in cfg.get('ploskie', {})
    prod, why = (choose_flat(tip, w, d, catalog), '') if flat else choose(tip, w, d, catalog, cfg, seed, u_dveri)
    rule = cfg.get('bez_povtorov') or {}
    if not rule.get('enabled') or prod is None or _klyuch(prod) not in zanyato:
        return prod, why, ''
    free = [p for p in catalog.get(tip) or [] if _klyuch(p) not in zanyato]
    if not free:
        return prod, why, 'нет другой'
    alt_cat = {**catalog, tip: free}
    if flat:
        alt = choose_flat(tip, w, d, alt_cat)
        return (alt, '', '') if alt is not None and _ball_ploskogo(alt, w, d) <= _ball_ploskogo(prod, w, d) + rule['dobavka_max'] else (prod, '', 'хуже посадка')
    alt, why2 = choose(tip, w, d, alt_cat, cfg, seed, u_dveri)
    if alt is None:                                # у незанятых нет модели или она не подходит по форме
        return prod, why, 'нет другой' if why2 in ('нет товара', 'нет модели') else 'хуже посадка'
    if why == UMENSHENA:
        return alt, why2, ''
    if why2 == '' and misfit(w, d, alt, cfg) <= misfit(w, d, prod, cfg) + rule['dobavka_max']:
        return alt, '', ''
    return prod, why, 'хуже посадка'


def tovary_zhivogo(old: dict | None, by_src: dict) -> dict:
    """Z94-хвост (`--tovary-iz-zhivogo`, перевыпуск «мебель заново по ответу»): товары ЖИВОЙ версии по месту — {(комната новой версии, роль): `sku` предмета с товаром}.
    Комнату сопоставляем по (панель, id комнаты плана) через `trial.panels` обеих версий (как `trial_reissue.room_keys`), а не по id страницы; у старой версии без `src_id` —
    по id страницы. Предмет без товара (брусок «пока без модели») в словарь не идёт: там живое место пусто, подбор — как обычно."""
    if not old:
        return {}
    kl = {}
    for pn in (old.get('trial') or {}).get('panels') or []:
        for r in pn.get('rooms') or []:
            kl[r['id']] = (pn.get('id'), r['src_id']) if r.get('src_id') is not None else None
    out = {}
    for v in old.get('variants') or []:
        old_id = v.get('room_id')
        k = kl.get(old_id)
        new_id = by_src.get(k) if k else old_id
        if new_id is None:
            continue
        for it in v.get('items') or []:
            sku = it.get('sku') or {}
            if sku.get('pid') or sku.get('msid'):
                out.setdefault((new_id, it.get('role')), sku)
    return out


def kartiny_zhivogo(old: dict | None, by_src: dict) -> dict:
    """Картины декора ЖИВОЙ версии по комнате новой версии: {комната: [`sku` картины, …]} (комнаты сопоставлены, как в `tovary_zhivogo`)."""
    if not old:
        return {}
    kl = {}
    for pn in (old.get('trial') or {}).get('panels') or []:
        for r in pn.get('rooms') or []:
            kl[r['id']] = (pn.get('id'), r['src_id']) if r.get('src_id') is not None else None
    out: dict = {}
    for v in old.get('variants') or []:
        k = kl.get(v.get('room_id'))
        new_id = by_src.get(k) if k else v.get('room_id')
        for it in v.get('decor') or []:
            if new_id is not None and str(it.get('role') or '').split(' ')[0] == ODK.ART_ROLE and (it.get('sku') or {}).get('pid'):
                out.setdefault(new_id, []).append(it['sku'])
    return out


def kartiny_iz_zhivogo(sku_list: list, kand: list) -> list:
    """Кандидаты картин каталога, которые стоят в живой версии (по `pid`); нет ни одного — [] (подбор как обычно)."""
    import trial_bundle as TB
    pids = {s['pid'] for s in sku_list}
    return [c for c in kand if TB.pid_of(c['sid']) in pids]


def najti_tovar(sku: dict, tip: str, catalog: dict) -> dict | None:
    """Товар каталога по `sku` живого предмета: публичный ключ `pid` (`trial_bundle.pid_of(sid)`), без него — модель `msid`. Товара в каталоге уже нет — None."""
    import trial_bundle as TB
    pid, msid = sku.get('pid'), sku.get('msid')
    pool = catalog.get(tip) or []
    if pid:
        for p in pool:
            if TB.pid_of(p['sid']) == pid:
                return p
    if msid:
        for p in pool:
            if str(p.get('msid')) == str(msid):
                return p
    return None


def tovar_iz_zhivogo(sku: dict, tip: str, w: float, d: float, catalog: dict, cfg: dict, u_dveri: bool, svezhee: tuple) -> tuple[dict | None, str, str]:
    """Товар живого предмета на то же место: → (товар | None, почему, причина «оставлен»/«не подошёл»/«пропал из каталога»). Годен тем же условием, что у `choose`:
    модель не растягивается (`misfit`) и размер в коридоре места (`razmer_mesta_ok`); плоскому (ковёр) — длинная/короткая сторона в том же коридоре. Не годен, а свежий подбор
    всё равно только «уменьшенная целиком» (`UMENSHENA`) — тоже оставляем живой (он и был так вписан). Иначе — свежий подбор (`svezhee`)."""
    p = najti_tovar(sku, tip, catalog)
    if p is None:
        return None, '', 'пропал из каталога'
    rm = cfg.get('razmer_mesta') or {}
    if tip in cfg.get('ploskie', {}):
        a, b = max(w, d), min(w, d)
        lo, hi = SR.slot_envelopes().get('tolerance') or [0.8, 1.1]
        if not rm.get('enabled') or (lo <= max(p['w'], p['d']) / a <= hi and lo <= min(p['w'], p['d']) / b <= hi):
            return p, '', 'оставлен'
        return None, '', 'не подошёл'
    if not p.get('msid'):
        return None, '', 'не подошёл'
    if misfit(w, d, p, cfg) is not None and (not rm.get('enabled') or razmer_mesta_ok(p, w, d, u_dveri, rm)):
        return p, '', 'оставлен'
    if svezhee[1] == UMENSHENA:
        return p, UMENSHENA, 'оставлен'
    return None, '', 'не подошёл'


def zakaz(catalog: dict, tipichnyj: dict, cfg: dict) -> list:
    """ОДНА МОДЕЛЬ НА ВИД (совет 289): виды мебели, у которых в каталоге есть товары, но ни у одного нет модели, — по ОДНОМУ товару на вид
    под генерацию: с фото, ближайший к типичному размеру вида (`tipichnyj` — {вид: (ширина, глубина) см}). Плоскому (`bez_zakaza`)
    модель не нужна."""
    out, roli = [], set()
    for tip, pool in sorted(catalog.items()):
        if tip in cfg['bez_zakaza'] or not pool or any(p['msid'] for p in pool):
            continue
        if {(p['origin'], p['role']) for p in pool} & roli:      # «письменный стол» и «стол рабочий» — одна роль каталога, модель одна
            continue
        w, d = tipichnyj.get(tip) or (None, None)
        with_img = [p for p in pool if p['img']]
        if not with_img:
            continue

        def far(p):
            return (abs(math.log(w / p['w'])) + abs(math.log(d / p['d'])) if w and d else 0.0, p['sid'])
        p = min(with_img, key=far)
        roli.add((p['origin'], p['role']))
        out.append({'sku': p['sid'].replace('_', ':', 1), 'photo': p['img'], 'role': p['role'], 'vid': tip, 'name': p['name'],
                    'origin': p['origin'], 'dims_cm': [p['w'], p['d'], p['h']]})
    return out


# ───────────────────────── комната тура ─────────────────────────

def kuski_kontura(contour: list) -> tuple[int, list]:
    """СЧЁТ КУСКОВ (п.5 девяти самовольных; советник за владельца 20.12, TG 3709, ADR-0569): контур комнаты после `buffer(0)` распался на несколько кусков, берётся
    наибольший (`room_geo`, ниже, и контур для мебели) — остальные теряются. Здесь ТОЛЬКО счёт: сборка не меняется; выключатель `try-sovetnik-0569.json:schet_kuskov`
    (false — (1, []), счёта нет). → (число кусков, [площади потерянных, м², по убыванию])."""
    import trial_bundle as TB
    if not TB.sovetnik().vkl('schet_kuskov'):
        return 1, []
    S = Polygon(contour).buffer(0)
    if S.geom_type != 'MultiPolygon':
        return 1, []
    g = sorted(S.geoms, key=lambda x: x.area, reverse=True)
    return len(g), [round(x.area / 1e4, 3) for x in g[1:]]


def room_geo(panel: dict, room: dict, tr_cfg: dict) -> dict:
    """Комната тура = весь контур: коробка по охвату, `poly` — стены, проёмы листа на их рёбрах. → geo + `_shift` (сдвиг плана в комнату)."""
    import trial_room as TR
    x0, y0 = min(p[0] for p in room['contour']), min(p[1] for p in room['contour'])
    pts = [(p[0] - x0, p[1] - y0) for p in room['contour']]
    S = Polygon(pts).buffer(0)
    if S.geom_type == 'MultiPolygon':
        S = max(S.geoms, key=lambda g: g.area)
    S = S.simplify(1.0, preserve_topology=True)
    ring = [(round(x, 1), round(y, 1)) for x, y in list(orient(S, 1.0).exterior.coords)[:-1]]
    w, d = max(p[0] for p in ring), max(p[1] for p in ring)

    def T(pt):
        return (pt[0] - x0, pt[1] - y0)
    ours, _amb = TR._openings_of(panel, room, tr_cfg)
    on_poly, dropped = TR.poly_openings({'T': T}, ring, ours, tr_cfg)
    # проёмы на сторонах охвата — и в `openings` (их читают свет, шторы, ракурсы и ходьба), как у косых комнат (`trial_bundle.with_poly`)
    core = []
    for o in on_poly:
        a, b = ring[o['edge']], ring[(o['edge'] + 1) % len(ring)]
        L = math.dist(a, b) or 1.0
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        p1 = (a[0] + ux * o['offset_cm'], a[1] + uy * o['offset_cm'])
        p2 = (p1[0] + ux * o['width_cm'], p1[1] + uy * o['width_cm'])
        for wall, axis, val in (('south', 1, 0.0), ('north', 1, d), ('west', 0, 0.0), ('east', 0, w)):
            if abs(p1[axis] - val) < 3 and abs(p2[axis] - val) < 3:
                k = 1 - axis
                core.append({**{kk: v for kk, v in o.items() if kk != 'edge'}, 'wall': wall, 'offset_cm': round(min(p1[k], p2[k]), 1)})
                break
    # Z82 (владелец TG 8013): балкон/лоджия — каждое ребро контура: стена дома / ограждение / стекло (`balkon_kraya`); прочим комнатам поля нет
    kraya = None
    if 'outdoor' in (room.get('flags') or []):
        import balkon_kraya as BK
        kraya = BK.kraya_balkona(ring, (x0, y0), [r['contour'] for r in panel.get('rooms') or [] if r is not room and 'outdoor' not in (r.get('flags') or [])],
                                 panel.get('wallAxes') or [], [o['c'] for o in panel.get('openings') or [] if o.get('kind') == 'window'])
    return {'w': round(w, 1), 'd': round(d, 1), 'openings': core, 'radiators': [], 'poly': [list(p) for p in ring],
            'poly_openings': on_poly, '_shift': (x0, y0), **({'poly_dropped': dropped} if dropped else {}),
            **({'poly_edges': kraya} if kraya else {})}


def assign(levels_items: list, rooms: list) -> dict:
    """Предмет этажа → комната итога: та, чей контур содержит центр; ни одна — ближайшая. {id комнаты итога: [предметы]}."""
    polys = [(r['id'], Polygon(r['contour']).buffer(0)) for r in rooms]
    out: dict = {}
    for it in levels_items:
        out.setdefault(K.komnata_mesta(Point(it['c']), polys), []).append(it)
    return out


def vidy_kodom() -> frozenset:
    """Виды, которые 3D рисует кодом, когда модели нет (`data/flat3d/fixture-roles.json`); остальное без модели не ставим."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'data', 'flat3d', 'fixture-roles.json')
    with open(path, encoding='utf-8') as f:
        return frozenset(v for vidy in json.load(f)['roles'].values() for v in vidy)


def furniture_of(plan: dict, kcfg: dict) -> list:
    """Мебель по этажам плана в сантиметрах: [[предмет], …] — тот же разбор, что у коробок T-29 (`korobki.predmet`);
    `rot_est` — назвала ли нейросеть поворот (разбор отсутствующий поворот пишет нулём)."""
    k = K.UNIT.get(plan.get('units', 'cm'), 1.0)
    out = []
    for lv in plan.get('levels') or []:
        got = ((K.predmet(f, k, set(), kcfg), f) for f in lv.get('furniture') or [])
        out.append([{**x, 'rot_est': f.get('rotation') is not None} for x, f in got if x])
    return out


# ───────────────────────── сборка ─────────────────────────

def sverka(plan: dict, levels: list, kcfg: dict) -> dict:
    """МЕБЕЛЬ ТУРА = МЕБЕЛЬ ОТВЕТА (мерка совета 289): сколько предметов в ответе, сколько разобрано в тур и что не рисуется и почему."""
    k = K.UNIT.get(plan.get('units', 'cm'), 1.0)
    vsego, ne_risuem, bitye = 0, {}, 0
    for lv in plan.get('levels') or []:
        for f in lv.get('furniture') or []:
            vsego += 1
            if K.predmet(f, k, set(), kcfg) is None:
                if f.get('type') in kcfg.get('ne_risuem', []):
                    ne_risuem[f['type']] = ne_risuem.get(f['type'], 0) + 1
                else:
                    bitye += 1
    return {'v_otvete': vsego, 'razobrano': sum(len(x) for x in levels), 'ne_risuem': ne_risuem, 'bez_mesta_ili_razmera': bitye}


def zanyato_iz_staroj(old: dict, komnaty: list, catalog: dict) -> set:
    """Z44 К2: «память комнат» (`zanyato`) от комнат вне зоны, которые переносятся из прежней версии как есть: ключи их товаров (`_klyuch`) — модель `msid`
    предмета, у плоского товара без модели — `sid`, его находим по публичному ключу `sku.pid` среди товаров каталога (`trial_bundle.pid_of`). Товар, которого
    в каталоге уже нет, в память не попадает: пересобираемые комнаты его и так не выберут."""
    import trial_bundle as TB
    kl: set = set()
    bez_modeli: set = set()
    for v in old.get('variants') or []:
        if v.get('room_id') not in komnaty:
            continue
        for it in v.get('items') or []:
            sku = it.get('sku') or {}
            if sku.get('msid'):
                kl.add(str(sku['msid']))
            elif sku.get('pid'):
                bez_modeli.add(sku['pid'])
    if bez_modeli:
        for rows in catalog.values():
            for p in rows or []:
                if TB.pid_of(p['sid']) in bez_modeli:
                    kl.add(_klyuch(p))
    return kl


def sdelat(data: dict, result: dict, plan: dict, catalog: dict, cfg: dict, kcfg: dict, goods=None, tr_cfg: dict | None = None,
           prezhnyaya: dict | None = None, vne=None, ctx: dict | None = None, dekor_kand: dict | None = None, seed: str = '', iz_zhivogo: bool = False) -> dict:
    """`data` — версия «только стены» (`trial_bundle.build(..., walls_only=True)`), меняется на месте: все комнаты — с мебелью ответа.
    → счётчики {'rooms', 'items', 'mesh', 'box', 'pochemu_korobka', 'sverka'}.
    Z44 К2 (доработка рамкой, план v3 § 4в): `prezhnyaya` — прежняя версия, `vne` — комнаты вне зоны (список id или {id в новой: id в прежней}). Они НЕ подбираются
    заново: берутся из `prezhnyaya` как есть (`dorabotka_storozh.perenesti`), их товары заранее кладутся в «память комнат», пересобираются только комнаты в зоне.
    Без `vne` (или без `prezhnyaya`) — ровно прежний путь, ни одной строки поведения не меняется.
    `iz_zhivogo` (Z94-хвост, перевыпуск «по ответу»): место, где в `prezhnyaya` (живая версия) комната и роль те же и товар годен месту, получает ТОТ ЖЕ товар; подбор — только там,
    где в живой пусто или товар не подошёл/пропал. Без флага — как всегда."""
    import trial_bundle as TB
    import trial_room as TR
    tr_cfg = tr_cfg or TR.rules()
    DS = None
    kvne: dict = {}
    if vne and prezhnyaya:
        import dorabotka_storozh as DS
        kvne = DS.bez_ulichnyh(DS.karta(vne), data)     # балкон и лоджия из прежней версии не переносятся (TG 3704)
    by_src = {(p['id'], r['src_id']): r['id'] for p in data['trial']['panels'] for r in p['rooms']}
    zhivye = tovary_zhivogo(prezhnyaya, by_src) if iz_zhivogo and prezhnyaya else {}
    zhivye_kart = kartiny_zhivogo(prezhnyaya, by_src) if iz_zhivogo and prezhnyaya else {}
    levels = furniture_of(plan, kcfg)
    stats = {'rooms': 0, 'items': 0, 'na_ulice': 0, 'mesh': 0, 'box': 0, 'pochemu_korobka': {}, 'bez_rotation': 0,
             'ploskie': 0, 'ploskie_otlichie': [], 'sverka': sverka(plan, levels, kcfg),
             'pustye': [], 'povtory': [], 'stulya': {'stolov': 0, 'mest': 0, 'bylo': 0, 'dobavleno': 0, 'ne_vlezlo': 0, 'perenesno': 0, 'bez_stula': 0},
             'dveri': {'dverej': 0, 'predmetov': 0, 'zagorozheno_bylo': 0, 'zagorozheno_stalo': 0, 'sdvinuto': 0, 'ne_sdvinuto': 0, 'u_dveri': 0},
             'dveri_ne_sdvinuto': [], 'u_dveri_mest': [], 'dveri_u_dveri': [], 'zaglushki': {}, 'proemy_poteryany': [], 'proemy_suzheny': [], 'kuski_poteryany': [], 'dekor': {'komnat': 0}, 'sidenya': {'storona': 0, 'storozh': 0}, 'po_tipu': {'storona': 0, 'storozh': 0, 'gluhaya': 0, 'krovat': 0},
             'os_popravlena': 0, 'krovat_narusheniya': [], 'prizhato': [],
             'mesto': {'sdvinuto': 0, 'ne_sdvinuto': 0}, 'mesto_spisok': []}      # Z107 (TG 4081): вышел за стену / наехал на предмет → минимальный сдвиг; не вышло — остался, строка в журнал
    if iz_zhivogo:
        stats['iz_zhivogo'] = {'ostavleno': 0, 'novyj_gde_pusto': 0, 'ne_podoshel': 0, 'propal_iz_kataloga': 0, 'kartin_ostavleno': 0}
    kodom = vidy_kodom()
    art_used: set = set()                             # картины, уже висящие в других комнатах листа: в разных комнатах — разные товары
    zanyato: set = set()                            # Z27 (`bez_povtorov`): товары, уже вставшие в предыдущих комнатах квартиры
    if kvne:                                          # Z44 К2: товары комнат вне зоны заняты заранее — комнаты в зоне их не повторят
        zanyato |= zanyato_iz_staroj(prezhnyaya, list(kvne.values()), catalog)
        stats['vne_zony'] = {'komnat': 0, 'predmetov_v_plane': 0}
    rooms_geo, variants, plan2d = {}, [], {}
    entries = {r['id']: r for r in data['apartment_rooms']}
    for panel in result['panels']:
        pid = str(panel['id'])
        i = int(pid[1:]) if pid[:1] == 'p' and pid[1:].isdigit() else -1
        vse = levels[i] if 0 <= i < len(levels) else []
        items = K.bez_ulicy(vse, K.komnaty_itoga(panel), kcfg)       # балкон и лоджия — без мебели (TG 3704)
        stats['na_ulice'] += len(vse) - len(items)
        got = assign(items, panel['rooms']) if panel['rooms'] else {}
        pyatna_etazha: list = []                          # Z107: итоговые пятна предметов уже расставленных комнат этажа — для сдвига «с наезда на соседа через стену»
        for room in panel['rooms']:
            rid = by_src.get((panel['id'], room['id']))
            if rid is None or rid not in entries:
                continue
            if rid in kvne:                           # Z44 К2: вне зоны — не пересобираем, комната придёт из прежней версии (`perenesti` ниже)
                stats['vne_zony']['komnat'] += 1
                stats['vne_zony']['predmetov_v_plane'] += len(got.get(room['id'], []))
                continue
            geo = room_geo(panel, room, tr_cfg)
            x0, y0 = geo.pop('_shift')
            P = Polygon(room['contour']).buffer(0)
            if P.geom_type == 'MultiPolygon':
                P = max(P.geoms, key=lambda g: g.area)
            here = got.get(room['id'], [])
            tcfg = cfg.get('storona_po_tipu') or {}
            popravleny = [os_po_dline(it, tcfg) for it in here]          # ось кровати — до дверей, декора и подбора модели
            here = [it for it, _ in popravleny]
            for it, bylo in popravleny:
                if bylo:
                    stats['os_popravlena'] += 1
                    print(f'opus_mebel: «{it["type"]}» в комнате {rid}: ось по длине, {it["d"]:g}×{it["w"]:g} → {it["w"]:g}×{it["d"]:g}', flush=True)
            proemy = proemy_linii(geo, (x0, y0), tcfg.get('za_izgolovem_ne', ())) if tcfg.get('enabled') else []
            scfg = cfg.get('stulya_k_stolu') or {}
            if scfg.get('enabled'):                       # п.8: стулья к обеденному столу — общее правило (`opus_stulya.py`), нейросеть их часто не даёт
                zones = OS.door_zones([o for o in geo['poly_openings'] if o.get('kind') == 'door'], (x0, y0), geo['poly'], P, scfg['dver_polosa_cm'])

                def make(tip, c, w, d):
                    x = K.predmet({'type': tip, 'center': [c[0], c[1]], 'size': [w, d], 'rotation': 0}, 1.0, set(), kcfg)
                    return {**x, 'rot_est': False} if x else None
                new, sc = OS.dostavit(here, scfg, P, zones, make, _unit, OS.wall_solid(panel.get('walls')))
                here = here + [x for x in new if x]
                for k, v in sc.items():
                    stats['stulya'][k] += v
            dcfg = cfg.get('dveri_ne_zagorazhivat') or {}
            rmc = cfg.get('razmer_mesta') or {}
            dzu = None                                    # зона дверей комнаты для `razmer_mesta`: место в `u_dveri_cm` от неё — «у двери»
            if dcfg.get('enabled'):                       # Н5: мебель не загораживает двери — только сдвинуть вдоль своей стены (`opus_dveri.py`)
                dz = OD.zony([o for o in geo['poly_openings'] if o.get('kind') in dcfg['vidy']], (x0, y0), geo['poly'], P, dcfg)
                dzu = unary_union(dz) if dz and rmc.get('enabled') else None
                here, sc = OD.prover(here, dz, P, dcfg, _unit, cfg.get('ploskie', {}))
                for k, v in sc.items():
                    if not k.endswith('_spisok'):
                        stats['dveri'][k] += v
                stats['dveri_ne_sdvinuto'] += [{'room': rid, 'type': t} for t in sc['ne_sdvinuto_spisok']]
                stats['dveri_u_dveri'] += [{'room': rid, 'type': t} for t in sc['u_dveri_spisok']]       # сантехника у двери: на месте, с пометкой
            mcfg = cfg.get('storozh_mesta') or {}
            if mcfg.get('enabled') and here:              # Z107 (владелец TG 3998/4081): предмет не через стену и не на соседе — минимальный сдвиг кодом, не вышло — остаётся (`opus_storozh_mebeli.py`)
                zm = unary_union(dz) if (dcfg.get('enabled') and dz) else None
                here, sc = SM.sdvinut(here, P, pyatna_etazha, zm, mcfg, cfg.get('ploskie', {}))
                stats['mesto']['sdvinuto'] += sc['sdvinuto']
                stats['mesto']['ne_sdvinuto'] += sc['ne_sdvinuto']
                stats['mesto_spisok'] += [{'room': rid, **z} for z in sc['sdvinuto_spisok'] + sc['ne_sdvinuto_spisok']]
                for line in sc['zhurnal']:
                    print(f'opus_mebel: комната {rid}: {line}', flush=True)
            dk = cfg.get('dekor') or {}
            vd = dk.get('vidy') or {}
            kind = entries[rid]['kind']
            if dk.get('enabled') and here and kind in (dk.get('komnaty') or []) and (vd.get(ODK.RUG_ROLE) or vd.get(ODK.PLANTER_ROLE)):
                def mk(tip, c, w, d, rot):
                    x = K.predmet({'type': tip, 'center': [c[0], c[1]], 'size': [w, d], 'rotation': rot}, 1.0, set(), kcfg)
                    return {**x, 'rot_est': True, 'dekor': True} if x else None
                extra, dlog = [], []
                if vd.get(ODK.RUG_ROLE):                  # ковёр под диван/кровать — плоскость каталожного размера с фото (не 3D)
                    x, lg = ODK.kovyor_mesto(kind, here, P, lambda w, d: vybrat(ODK.RUG_ROLE, w, d, catalog, cfg, zanyato, seed)[0],
                                             lambda c, w, d, rot: mk(ODK.RUG_ROLE, c, w, d, rot))
                    extra, dlog = extra + [x] * bool(x), dlog + lg
                if vd.get(ODK.PLANTER_ROLE) and kind == TB.LIVING:
                    dz2 = OD.zony([o for o in geo['poly_openings'] if o.get('kind') == 'door'], (x0, y0), geo['poly'], P, {**dcfg, 'polosa_cm': 80, 'stvorka': 1})
                    x, lg = ODK.kashpo_mesto(here, P, dz2, lambda c, w, d, rot: mk(ODK.PLANTER_ROLE, c, w, d, rot))
                    extra, dlog = extra + [x] * bool(x), dlog + lg
                for line in dlog:
                    print(f'opus_dekor: {rid}: {line}', flush=True)
                here = here + extra
            out_items = []
            vstali: list = []                             # предметы, как они встали (координаты плана) — для автопроверки кроватей
            znachki_s = len(plan2d.get(panel['id'], []))  # с этого места в плане этажа — значки этой комнаты, в порядке `out_items`
            seen_roles: dict = {}
            room_used: set = set()                        # товары этой комнаты: другим комнатам — после неё (парные предметы внутри комнаты не расходим)
            for it in here:
                rot, w, d = lico(it)
                tip = it['type']
                rot, why_rot = storona_sidenya({**it, 'rot': rot}, [o for o in here if o is not it], P, cfg.get('sidenya') or {})
                if why_rot:                                   # лицо сиденья выбрано кодом (ось ответа не тронута): строка в журнал сборки и счётчик
                    stats['sidenya'][why_rot] += 1
                    why_txt = 'сторож: лицо было в стену' if why_rot == 'storozh' else 'спинкой к ближней стене / лицом к якорю'
                    print(f'opus_mebel: сиденье «{tip}» в комнате {rid}: ответ rot={it["rot"]:g}, стало {rot:g} ({why_txt})', flush=True)
                rot, why_tip = storona_po_tipu({**it, 'rot': rot}, [o for o in here if o is not it], P, tcfg, proemy)
                if why_tip:                                   # сторона лица по типу (TG 8103): только разворот на 180°, строка в журнал сборки и счётчик
                    stats['po_tipu'][why_tip] += 1
                    why_txt = 'как кровать рядом' if why_tip == 'krovat' else 'сторож: лицо было в стену' if why_tip == 'storozh' else 'к глухой стене, а не под окно или дверь' if why_tip == 'gluhaya' else ('лицом к столу' if tip in (tcfg.get('k_stolu') or {}) else 'задом к ближней стене')
                    print(f'opus_mebel: «{tip}» в комнате {rid}: ответ rot={it["rot"]:g}, стало {rot:g} ({why_txt})', flush=True)
                flat = tip in cfg.get('ploskie', {})
                u_dveri = (dzu is not None and OD._proveryaem(it, dcfg, cfg.get('ploskie', {}))
                           and OD._rect(it['c'], w, d, rot).distance(dzu) <= rmc['u_dveri_cm'])
                prod, why, povtor = vybrat(tip, w, d, catalog, cfg, zanyato, seed, u_dveri)
                if iz_zhivogo:                                 # Z94-хвост: товар живой версии на том же месте остаётся
                    zh_role = tip if seen_roles.get(tip, 0) == 0 else f'{tip} {seen_roles[tip] + 1}'
                    zh = zhivye.get((rid, zh_role))
                    if zh is None:
                        stats['iz_zhivogo']['novyj_gde_pusto'] += 1
                    else:
                        p_zh, why_zh, itog = tovar_iz_zhivogo(zh, tip, w, d, catalog, cfg, u_dveri, (prod, why))
                        if p_zh is not None:
                            prod, why, povtor = p_zh, why_zh, ''
                            stats['iz_zhivogo']['ostavleno'] += 1
                        else:
                            stats['iz_zhivogo']['propal_iz_kataloga' if itog == 'пропал из каталога' else 'ne_podoshel'] += 1
                            stats.setdefault('zameny_zhivogo', []).append({'room': rid, 'role': zh_role, 'pochemu': itog})
                            print(f'opus_mebel: товар живой версии «{tip}» в комнате {rid} {itog} — подбор заново', flush=True)
                if u_dveri:
                    stats['u_dveri_mest'].append({'room': rid, 'type': tip, 'sid': prod['sid'] if prod else None, 'pochemu': why})
                if prod is not None:
                    room_used.add(_klyuch(prod))
                if povtor:
                    stats['povtory'].append({'room': rid, 'type': tip, 'sid': prod['sid'], 'pochemu': povtor})
                    print(f'opus_mebel: повтор «{tip}» {prod["sid"]} в комнате {rid} ({povtor}) — стоит и в другой комнате', flush=True)
                mesh = prod is not None and not flat
                if not mesh and not flat and it.get('dekor'):      # кашпо кодом без модели — не ставим: в учёт ответа нейросети оно не входит
                    continue
                if not mesh and not flat and tip not in kodom:    # владелец TG 8026: предмет ответа без модели в каталоге — брусок его места с пометкой «пока без модели», не снимаем
                    stats['zaglushki'][tip] = stats['zaglushki'].get(tip, 0) + 1
                    print(f'opus_mebel: нет модели вида «{tip}» ({why}), комната {rid} — брусок места с пометкой', flush=True)
                if flat and prod:                     # плита каталожного размера вдоль длинной стороны места (центр и поворот — ответа)
                    long_, short_ = max(prod['w'], prod['d']), min(prod['w'], prod['d'])
                    stats['ploskie_otlichie'].append(round(max(abs(max(w, d) - long_) / max(w, d), abs(min(w, d) - short_) / min(w, d)), 3))
                    w, d = (long_, short_) if w >= d else (short_, long_)
                seen_roles[tip] = seen_roles.get(tip, 0) + 1
                role = tip if seen_roles[tip] == 1 else f'{tip} {seen_roles[tip]}'
                h = it['h']
                sid = None
                if flat and prod:
                    sid, h = prod['sid'], prod['h']
                    stats['ploskie'] += 1
                elif mesh:
                    sid, h = prod['sid'], prod['h']
                    if why == UMENSHENA:
                        w, d, h = vpisat(w, d, prod)
                        stats['umensheno'] = stats.get('umensheno', 0) + 1
                else:
                    stats['pochemu_korobka'][why] = stats['pochemu_korobka'].get(why, 0) + 1
                ru, en = it['ru'], it['en']
                sku = {'name': ru, 'name_en': en, 'colour_en': '', 'msid': prod['msid'] if mesh else None, 'w': round(w), 'd': round(d),
                       'h': round(h)}
                plosk = bool(flat and prod)
                if sid and goods is not None:
                    sku = TB.attach_goods(sku, sid, tip, goods, prod['origin'])
                if plosk and not (sku.get('img') and ODK.na_prode(sku['img'])):
                    sku['img'] = prod['foto']                  # плитки витрины нет или она не на проде (чёрная плоскость) — опубликованное фото из каталога
                item = {'role': role, 'x': round(it['c'][0] - x0, 1), 'y': round(it['c'][1] - y0, 1), 'rot': rot, 'w': round(w, 1),
                        'd': round(d, 1), 'h': round(h, 1), 'dims_src': 'каталог' if plosk else ('правило стульев' if it.get('dobavlen') else ('декор кодом' if it.get('dekor') else 'нейросеть')), 'sku': sku,
                        **({} if mesh or plosk else {'strategy': BOX})}
                if sid:
                    item = TB._keep_sid(item, sid)
                out_items.append(item)
                if it.get('dekor'):                       # ковёр/кашпо кодом — считаем только вставшие (без модели кашпо не ставим)
                    stats['dekor'][tip] = stats['dekor'].get(tip, 0) + 1
                    stats['dekor_predmetov'] = stats.get('dekor_predmetov', 0) + 1
                if not plosk:
                    stats['mesh' if mesh else 'box'] += 1
                stats['items'] += 1
                stats['bez_rotation'] += not it['rot_est']
                plan2d.setdefault(panel['id'], []).append(znachok(item, (x0, y0), it))
                vstali.append({'type': tip, 'c': it['c'], 'w': item['w'], 'd': item['d'], 'rot': rot})
            prizhato = prizhat_krovati(out_items, vstali, geo, (x0, y0), P, tcfg, dcfg)
            sdvinuty = [(vstali[z['i']], z['bylo_c']) for z in prizhato if z['cm'] or z['os']]
            if sdvinuty:
                perelozhit_kovyor(out_items, vstali, sdvinuty, (x0, y0), P,
                                  [a for a in here if not a.get('dekor')])
                for z2d, item in zip(plan2d.get(panel['id'], [])[znachki_s:], out_items):      # 2D = 3D: значки за предметами
                    z2d.update(c=[round(item['x'] + x0, 1), round(item['y'] + y0, 1)], w=item['w'], d=item['d'], rot=(-item['rot']) % 360)
            for z in prizhato:
                stats['prizhato'].append({'room': rid, 'cm': z['cm'], 'os': z['os'], 'pochemu_net': z['pochemu_net']})
                print(f'opus_mebel: кровать в комнате {rid}: ' + (f'не придвинута — {z["pochemu_net"]}' if z['pochemu_net'] else
                      f'придвинута изголовьем на {z["cm"]} см' + (', ось по тумбам' if z['os'] else '')), flush=True)
            for n in proverka_krovatej(vstali, P, tcfg):
                stats['krovat_narusheniya'].append({'room': rid, **n})
                chto = f'изголовье в {n["cm"]} см от стены' if n['chto'] == 'izgolovie' else f'тумба не у изголовья ({n["cm"]} см от торца)'
                print(f'opus_mebel: ПРОВЕРКА кровати в комнате {rid}: {chto}', flush=True)
            if out_items and dk.get('enabled') and vd.get(ODK.MIRROR_ROLE) and kind in (dk.get('zerkalo_komnaty') or []):
                if dekor_kand is None:
                    dekor_kand = getattr(catalog, 'dekor', None) or {}
                m, lg = ODK.zerkalo(out_items, dekor_kand.get(ODK.MIRROR_ROLE) or [], result.get('ceilingCm'), P, (x0, y0))
                for line in lg:
                    print(f'opus_dekor: {rid}: {line}', flush=True)
                if m:                                          # настенная плоскость: рама без фото, товар — поля магазина (`fromDemo.ts:wallPlanes`)
                    sku = {'name': 'Зеркало', 'name_en': 'Mirror', 'colour_en': '', 'msid': None, 'w': round(m['w']), 'd': round(m['d']), 'h': round(m['h'])}
                    sid = m.pop('sid')
                    m.pop('name')
                    if goods is not None:
                        sku = TB.attach_goods(sku, sid, ODK.MIRROR_ROLE, goods, None)
                    out_items.append(TB._keep_sid({**m, 'sku': sku, 'strategy': 'procedural_plane'}, sid))
                    stats['dekor'][ODK.MIRROR_ROLE] = stats['dekor'].get(ODK.MIRROR_ROLE, 0) + 1
            entry = entries[rid]
            title = {'w': geo['w'], 'd': geo['d'], **TB._geo_titles(room, geo, entry['kind'])}
            full = {**title, **{k: geo[k] for k in ('openings', 'radiators', 'poly', 'poly_openings', 'poly_edges') if k in geo}, 'approx': TB._approx(room, geo)}
            suzh = [{'kind': o['kind'], 'bylo_cm': o['suzheno_ot_cm'], 'stalo_cm': o['width_cm']} for o in geo['poly_openings'] if o.get('suzheno_ot_cm')]
            if suzh:                                         # п.3: проём шире стены сужен, а не выброшен — в журнал задания (сколько и чего)
                stats['proemy_suzheny'].append({'room': rid, 'proemy': suzh})
            kuskov, poteryano = kuski_kontura(room['contour'])   # п.5: контур распался на куски, взят наибольший — счёт потерянных (сборка не меняется)
            if kuskov > 1:
                stats['kuski_poteryany'].append({'room': rid, 'kuskov': kuskov, 'poteryano_m2': poteryano})
            if geo.get('poly_dropped'):
                full['poly_dropped'] = geo['poly_dropped']
                stats['proemy_poteryany'].append({'room': rid, 'idx': geo['poly_dropped']})
            if entry['kind'] != TB.LIVING:
                full['kind'] = entry['kind']
            if result.get('ceilingCm'):
                full['height_cm'] = TB._num(float(result['ceilingCm']))
            old = data['rooms_geo'].get(rid) or {}
            if old.get('storey') is not None:
                full['storey'] = old['storey']
            elif entry.get('storey') is not None:
                full['storey'] = entry['storey']
            zanyato |= room_used
            decor_rows = []
            if out_items and (cfg.get('dekor') or {}).get('enabled') and entry['kind'] in cfg['dekor']['komnaty']:
                if dekor_kand is None:
                    dekor_kand = getattr(catalog, 'dekor', None) or {}
                c = P.centroid if P.contains(P.centroid) else P.representative_point()
                decor_rows, dlog = None, []
                kk = kartiny_iz_zhivogo(zhivye_kart.get(rid) or [], dekor_kand.get(ODK.ART_ROLE) or []) if iz_zhivogo else []
                if kk:                                # Z94-хвост: картины живой версии — только они кандидаты; не встали (нет опоры/размера) — подбор как обычно
                    used2 = set(art_used)
                    r2, l2 = ODK.dekor_komnaty(entry['kind'], out_items, (geo['w'], geo['d']), result.get('ceilingCm'), (c.x - x0, c.y - y0),
                                               {**dekor_kand, ODK.ART_ROLE: kk}, cfg['dekor'], used2)
                    if any(r['role'].split(' ')[0] == ODK.ART_ROLE for r in r2):
                        decor_rows, dlog = r2, l2
                        art_used |= used2
                        stats['iz_zhivogo']['kartin_ostavleno'] += 1
                if decor_rows is None:
                    decor_rows, dlog = ODK.dekor_komnaty(entry['kind'], out_items, (geo['w'], geo['d']), result.get('ceilingCm'),
                                                         (c.x - x0, c.y - y0), dekor_kand, cfg['dekor'], art_used)
                    if kk or zhivye_kart.get(rid):    # у живой картина была, а осталась не она — замена объявлена сборщиком (сверка мебели её пропускает)
                        stats.setdefault('zameny_zhivogo', []).extend({'room': rid, 'role': ro, 'pochemu': 'картина не встала'} for ro in (ODK.ART_ROLE, ODK.ART_ROLE + ' 2'))
                for line in dlog:
                    print(f'opus_dekor: {rid}: {line}', flush=True)
                stats['dekor']['komnat'] += bool(decor_rows)
                for r in decor_rows:
                    stats['dekor'][r['role'].split(' ')[0]] = stats['dekor'].get(r['role'].split(' ')[0], 0) + 1
            if not out_items:
                # ничего не встало (нейросеть не дала предметов комнаты, или ни одному не нашлось модели/места): `ready` без предметов сервер не принимает
                # (`ready_without_items`, 422 на живом листе 16.12 — версия с мебелью не публиковалась вовсе). Как у версии «стены»: цель мебели (гостиная,
                # спальня) — честный отказ с текстом и пустым видом, прочие комнаты — «не обставляем», без вида. Коробка комнаты есть и у них
                # (T-20261220-kod-vs-nejroset): без неё на месте коридора или туалета в 3D дыра; голый вид добавляет страница (`trOwnVariants`).
                # Балкон и лоджия — тоже: плиту балкона у соседней комнаты этот сборщик не рисует, без коробки балкон пропадал из 3D целиком.
                stats['pustye'].append(rid)
                entry.pop('approx_consent', None)
                if entry['kind'] in (TB.LIVING, TB.BEDROOM) and not entry.get('outdoor'):
                    rooms_geo[rid] = full
                    v = TB._empty_variant(rid, full, 'failed', {'code': PUSTO})
                    v.update(id=f'opus-{rid}')
                    variants.append(v)
                    entry.update(TB._outcome('refused', PUSTO), contentState='ready', photo_ok=False)
                else:
                    rooms_geo[rid] = full
                    entry.update(TB._outcome('not_furnished', 'room_kind_not_furnished'), contentState='soon', photo_ok=False)
                continue
            rooms_geo[rid] = full
            v = TB._empty_variant(rid, full, 'ready')
            v.update(id=f'opus-{rid}', items=out_items)
            if decor_rows:
                v['decor'] = [TB._decor_item({**r, 'colour_en': TB.colour_en(r.get('name'), r['role'])}, goods) for r in decor_rows]
            variants.append(v)
            # доверие к размерам — общее правило страницы и сервера (`TB.photo_ok`): подтверждённая планировка (user_dims) открывает фото, неподтверждённая — нет;
            # раньше тут стояло False всем — у подтверждённого листа сотни «Фото» просило подтвердить планировку (T-20261218-foto-podtverdite)
            consent = entry.get('approx_consent') is True or TB.APPROX_CONSENT in (room.get('flags') or [])
            entry.update(TB._outcome('ready'), contentState='ready', photo_ok=TB.photo_ok(result, room, entry['kind'], 'ready', consent))
            entry.pop('approx_consent', None)
            stats['rooms'] += 1
    if not variants and not kvne:
        raise TB.BundleRefused('no_rooms', 'ни одной комнаты')
    variants.sort(key=lambda v: entries[v['room_id']]['ordinal'])
    TB.name_items(variants)
    TB.put_swatches(variants)
    TB.scene_fields(variants, TB.scene_live if goods is not None else None)
    if stats['proemy_poteryany']:
        data['trial']['flags'] = sorted(set(data['trial'].get('flags') or []) | {TB.OPENING_DROPPED})
    data.update(variants=variants, rooms_geo=rooms_geo, room=rooms_geo.get(TB.LIVING) or (rooms_geo[variants[0]['room_id']] if variants else data.get('room')),
                rooms_enabled=sorted(v['room_id'] for v in variants), feeds={}, sofa_feed=[])   # коробка без вида — не «готовая» комната
    trial = data['trial']
    trial.update(furniture='ready', complete=True, furniture_outcome=TB.furniture_summary(data['apartment_rooms']), mebel_znachki=True,
                 refused_rooms=[], **TB.goods_meta(variants, TB.uk_money() if goods is not None else None))
    trial.pop('pometki', None)
    if cfg.get('dver_3d_deg'):                       # п.7: двери в 3D открыты на этот угол (страница читает `trial.door_leaf_deg`; нет поля — как раньше)
        trial['door_leaf_deg'] = float(cfg['dver_3d_deg'])
    for p in trial['panels']:
        if plan2d.get(p['id']):
            p['furniture'] = plan2d[p['id']]
        else:
            p.pop('furniture', None)
    if kvne:                                              # Z44 К2: комнаты вне зоны — байты прежней версии; итоги версии пересчитаны по итоговым комнатам
        stats['pereneseno'] = DS.perenesti(prezhnyaya, data, kvne)
    if ctx is not None:                                   # ленты замен и кружки цвета — как у сборщика старого пути и перевыпуска (`lenty_tura`)
        stats.update(lenty_tura(data, goods, ctx))
    TB.assert_public(data, [], goods=True)
    stats['vne_komnat'] = stats['sverka']['razobrano'] - stats['na_ulice'] - (stats['vne_zony']['predmetov_v_plane'] if kvne else 0) - (stats['items'] - stats.get('dekor_predmetov', 0) - stats['stulya']['dobavleno'])   # этаж или комната без тура — предмет не показан; с двери предметы не убираются
    return stats


def lenty_tura(data: dict, goods, ctx: dict) -> dict:
    """Ленты замен тура = ленты /demo под слот комнаты (T-20261110-37) по ИТОГОВЫМ вариантам (после переноса комнат вне зоны), тем же `feeds_for`,
    что у сборщика старого пути и перевыпуска: без них у предмета нет «Заменить» и кружков цвета (владелец TG 7436/6547: сотня = /try как есть).
    Меняет `data` на месте: `feeds`, `sofa_feed`, `rules.slot_band_cm`, цвет предметов лент. → {'feeds': {ключ: штук}, 'feeds_short', 'names'}."""
    import trial_bundle as TB
    demo = ctx['demo_feeds']() if ctx.get('demo_feeds') else None
    variants = data['variants']
    bands: dict = {}
    feeds, short = TB.feeds_for(variants, demo, geo=data['rooms_geo'], bands=bands)
    names = TB.unify_cards(variants, feeds, goods, TB.known_sids(demo))
    rules = dict(data.get('rules') or {})
    rules['slot_band_cm'] = {**(rules.get('slot_band_cm') or {}), **bands}
    TB.put_swatches([{'items': [{'sku': f} for f in lst if isinstance(f, dict)]} for lst in feeds.values()])
    data.update(feeds=feeds, sofa_feed=feeds.get('диван', []), rules=rules)
    return {'feeds': {k: len(v) for k, v in feeds.items()}, 'feeds_short': short, 'names': names}


def build(job_id: str, result: dict, plan: dict, catalog: dict | None = None, ctx: dict | None = None,
          old: dict | None = None, vne=None, iz_zhivogo: bool = False) -> tuple[dict, dict]:
    """`catalog` и `ctx` — общие на пачку листов (каталог и банк читаются один раз). `old` + `vne` — Z44 К2, `iz_zhivogo` — Z94-хвост, см. `sdelat`."""
    import trial_bundle as TB
    cfg = rules()
    kcfg = K.rules()
    ctx = ctx or TB.default_ctx()
    data = TB.build(job_id, result, ctx=ctx, walls_only=True)
    if catalog is None:
        catalog = load_catalog(cfg)
    goods = TB._Goods(ctx.get('goods'), ctx.get('room_goods'))
    stats = sdelat(data, result, plan, catalog, cfg, kcfg, goods=goods, prezhnyaya=old, vne=vne, ctx=ctx, seed=job_id, iz_zhivogo=iz_zhivogo)
    if goods.want_img and ctx.get('img_queue'):      # товар без плитки фото — адреса в очередь ночного кэша, как у тура старой сборки (trial_bundle.build)
        try:
            stats['img_queued'] = {'new': ctx['img_queue'](goods.want_img), 'want': len(goods.want_img)}
        except OSError as e:
            print(f'WARN:trial_img_queue: {repr(e)[:160]}', flush=True)
    return data, stats


def kamery_v_komnatu(data: dict, otstup: float) -> int:
    """Подбор ракурсов /demo в комнате с уступом иногда ставит камеру в стену (кадр — одна стена): такую возвращаем внутрь на
    `otstup` см от стен. Мебель не трогаем. → сколько камер вернули."""
    n = 0
    for v in data.get('variants') or []:
        g = (data.get('rooms_geo') or {}).get(v.get('room_id')) or data['room']
        poly = Polygon(g.get('poly') or [(0, 0), (g['w'], 0), (g['w'], g['d']), (0, g['d'])])
        vnutri = poly.buffer(-otstup, join_style=2)
        for c in v.get('cams') or []:
            p = Point(c['x'], c['y'])
            if not poly.contains(p) and not vnutri.is_empty:
                q = nearest_points(vnutri, p)[0]
                c['x'], c['y'] = round(q.x), round(q.y)
                n += 1
    return n


def save(data: dict, out: str, cams: bool = True, old: dict | None = None) -> str | None:
    import build_stamp as BS

    import trial_bundle as TB
    data['build'] = BS.stamp()
    TB.write_atomic(out, data)
    if not cams:
        return None
    note = TB.add_cams(out, [], old=old)          # `old` — версия, от которой считается пересборка: пары ракурсов комнат с тем же ключом входов переносятся (Z30 Ф2б)
    with open(out, encoding='utf-8') as f:
        gotovo = json.load(f)
    n = kamery_v_komnatu(gotovo, rules()['kamera_otstup_cm'])
    if n:
        TB.write_atomic(out, gotovo)
        note += f' · камер возвращено из стены в комнату: {n}'
    return note


def main(argv: list) -> int:
    import trial_bundle as TB
    args = list(argv)
    out = TB._arg(args, '--out')
    old_path = TB._arg(args, '--old')            # прежняя версия задания: ракурсы неправленых комнат берём из неё (Z30 Ф2б); нет файла — считаем всё
    vne_arg = TB._arg(args, '--vne')              # Z44 К2: комнаты вне зоны доработки «id,id» или «новый=прежний,…» — берутся из `--old` как есть, не пересобираются
    cams = '--no-cams' not in args
    iz_zhivogo = '--tovary-iz-zhivogo' in args        # Z94-хвост: товары живой версии (`--old`) остаются на своих местах; подбор — только где в живой пусто
    args = [a for a in args if a not in ('--no-cams', '--tovary-iz-zhivogo')]
    if len(args) != 3 or not out:
        print(__doc__)
        return 1
    job_id, result_path, plan_path = args
    with open(result_path, encoding='utf-8') as f:
        result = json.load(f)
    with open(plan_path, encoding='utf-8') as f:
        plan = json.load(f)
    old = TB.load_old(old_path)
    if iz_zhivogo and old is None:                 # «товары живой версии» без живой версии — не молча подбирать всё заново
        print(json.dumps({'refusal': 'tovary_bez_staroj', 'detail': f'--tovary-iz-zhivogo задан, а прежней версии нет или она не читается: {old_path}'}, ensure_ascii=False))
        return 2
    vne = None
    if vne_arg:
        if old is None:                            # «не пересобирать вне зоны» без прежней версии — не молча считать всё заново: вне зоны могло бы измениться
            print(json.dumps({'refusal': 'vne_bez_staroj', 'detail': f'--vne задан, а прежней версии нет или она не читается: {old_path}'}, ensure_ascii=False))
            return 2
        vne = {(p.split('=', 1)[0]): (p.split('=', 1)[-1]) for p in vne_arg.split(',') if p}
    try:
        data, stats = build(job_id, result, plan, old=old, vne=vne, iz_zhivogo=iz_zhivogo)
    except TB.BundleRefused as e:
        print(json.dumps({'refusal': e.code, 'detail': e.detail}, ensure_ascii=False))
        return 2
    except Exception as e:                         # noqa: BLE001 — перенос не вышел (`OtkazPerenosa`): версия не собрана, причина — наружу
        if vne and type(e).__name__ == 'OtkazPerenosa':
            print(json.dumps({'refusal': 'dorabotka_perenos', 'detail': e.prichina}, ensure_ascii=False))
            return 2
        raise
    note = save(data, out, cams, old)
    if iz_zhivogo:                                 # объявленные замены — сверке мебели `reissue.izmeneniya_mebeli` (`<out>.zamena.json`)
        TB.write_atomic(out + '.zamena.json', stats.get('zameny_zhivogo') or [])
    if note:
        print(note, flush=True)
    if vne:                                        # после ракурсов и `save` — ещё раз байты вне зоны из прежней версии и сторож (файл — вне зоны версия не публикуется при rc 2)
        import dorabotka_storozh as DS
        with open(out, encoding='utf-8') as f:
            gotovo = json.load(f)
        DS.perenesti(old, gotovo, vne)
        TB.write_atomic(out, gotovo)
        bad = DS.proverit(old, gotovo, vne)
        if bad:
            print(json.dumps({'refusal': 'dorabotka_vne_zony', 'narusheniya': bad}, ensure_ascii=False))
            return 2
    print(json.dumps({'ok': True, **stats}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
