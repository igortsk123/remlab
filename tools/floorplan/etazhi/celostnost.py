"""Целостность плана перед 3D (T-20261130-celostnost-plana, владелец TG 2857; совет 132 с 4 правками; план `.memory_bank/completed_plans/try-celostnost-plana-01.md`).
Чистая функция `proverit(plan, ne_legla)` — без сети и моделей; план НЕ меняет, на вердикт и «готово» не влияет: результат уходит в `etazhi.celostnost` итога /try и
показывается СЛУЖЕБНОЙ строкой страницы проверки («Целостность плана: …»), не звонком сторожа и не отказом. Вход — тот план, что идёт в 3D (`plan-clean.json` после правил и правок человека).

Что ловим (К-номера — как в мерке на 189 готовых планах; пороги и `_why` — `rules/celostnost.json`):
  К1 `nalozhenie`         — пара комнат уровня 0 налезает больше `nalozhenie_m2` (готовая сумма — `plan_ruki._nalozhenie`; здесь поштучно, чтобы назвать комнаты);
  К2 `samoperesechenie`   — контур комнаты самопересекается (`plan_ruki._valid`, shapely.is_valid);
  К3а `proyom_za_stenoj`  — проём (не окно) вылез за конец своей стены больше `proyom_dopusk_m` или стены нет (как `plan_ruki._proyomy_ok`, но с допуском 5 см);
  К3б `dver_v_pustotu`    — дверь/проход внутренней стены не между двумя комнатами, либо дверь не касается ни одной комнаты («на листе комната есть, в плане её нет»).
                            Лист «не легло» (`overlay_status`) — одной строкой без перечня комнат (поля `komnaty` нет);
  К3в `proyomy_nalezayut` — два проёма одной стены налезают друг на друга больше `nalez_proyomov_m`;
  К5 `kontur_ne_zamknut`  — наружные стены (kind=exterior) с буфером `kontur_dopusk_m` не замыкают кольцо вокруг жилых комнат; `steny` — id внутренних стен у внешней границы
                            («наружная стена названа внутренней»), ТОЛЬКО поле, связки с толщиной стен нет.
НЕ ловим (по мерке — «так нарисовано на листе», совет 132): К4 висячие концы стен, К6 узкий коридор, К7 широкая дверь.
Готовые проверки не дублируем: `plan_ruki._valid/_nalozhenie/_lv0/_num/_len`, `area_flag.is_outdoor`; касание 0,30 м — то же значение, что `storozh.TOUCH_M` (держит тест).
Выход: [{'kod', 'n', 'komnaty'?, 'steny'?}] в порядке К-номеров; всё в порядке / выключено / план не прочитался — []. Выключатель — `rules/celostnost.json#enabled`."""
import json
import math
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

import area_flag as AF
import plan_ruki as PR
from slipshiesya_dveri import perekrytie

PRAVILA_PATH = Path(__file__).resolve().parent / 'rules' / 'celostnost.json'
PRAVILA = json.loads(PRAVILA_PATH.read_text(encoding='utf-8'))
KODY = ('nalozhenie', 'samoperesechenie', 'proyom_za_stenoj', 'dver_v_pustotu', 'proyomy_nalezayut', 'kontur_ne_zamknut',
        'komnata_otbroshena', 'proyom_otbroshen')   # = enum контракта contracts/trial.ts; последние два — журнал выбросов (п.2, ADR-0569), только в итоге (`dlya_itoga`), не в `proverit`
OKONNYE = ('window',)


def _imya(r: dict) -> str:
    return str(r.get('name') or r.get('id') or '?').strip()[:80]


def _komnaty(plan: dict, ku: float) -> list:
    """[(комната, Polygon|None)] уровня 0 — контур без самопересечения лечится buffer(0), как в мерке."""
    out = []
    for r in PR._lv0(plan).get('rooms') or []:
        pg = r.get('polygon') or []
        g = None
        if len(pg) >= 3:
            g = Polygon([(float(a[0]) * ku, float(a[1]) * ku) for a in pg])
            g = g if g.is_valid else g.buffer(0)
        out.append((r, g))
    return out


def _steny(plan: dict, ku: float) -> dict:
    res = {}
    for w in PR._lv0(plan).get('walls') or []:
        f, t = w.get('from'), w.get('to')
        if isinstance(f, list) and isinstance(t, list) and len(f) >= 2 and len(t) >= 2:
            res[w.get('id')] = {'a': (float(f[0]) * ku, float(f[1]) * ku), 'b': (float(t[0]) * ku, float(t[1]) * ku), 'kind': w.get('kind')}
    return res


def _tochka_proyoma(w: dict, o: dict, ku: float):
    """Центр проёма на стене, м; нет цифр или стена нулевой длины — None."""
    (ax, ay), (bx, by) = w['a'], w['b']
    L = math.hypot(bx - ax, by - ay)
    off, wid = PR._num(o.get('offset')), PR._num(o.get('width'))
    if not L or off is None or wid is None:
        return None
    t = (off + wid / 2.0) / (L / ku)
    return (ax + (bx - ax) * t, ay + (by - ay) * t)


def _k1(G: list, pr: dict) -> list:
    pairs = []
    for i in range(len(G)):
        for j in range(i + 1, len(G)):
            if G[i][1] is None or G[j][1] is None:
                continue
            if G[i][1].intersection(G[j][1]).area > pr['nalozhenie_m2']:
                pairs.append((G[i][0], G[j][0]))
    return pairs


def _k3a(plan: dict, ku: float, pr: dict) -> set:
    """Индексы проёмов (не окон), вылезших за свою стену больше допуска, либо без стены/цифр."""
    tol = pr['proyom_dopusk_m'] / ku
    syrye = {w.get('id'): w for w in PR._lv0(plan).get('walls') or [] if isinstance(w.get('from'), list) and isinstance(w.get('to'), list)}
    bad = set()
    for i, o in enumerate(PR._lv0(plan).get('openings') or []):
        if o.get('type') in OKONNYE:
            continue
        w = syrye.get(o.get('wall'))
        off, wid = PR._num(o.get('offset')), PR._num(o.get('width'))
        if w is None or off is None or wid is None or off < -tol or off + wid > PR._len(w) + tol:
            bad.add(i)
    return bad


def _k3b(plan: dict, W: dict, G: list, ku: float, pr: dict, propustit: set) -> list:
    """[(проём, [имена комнат рядом])] — дверь/проход внутренней стены, рядом с которой меньше двух комнат; дверь, рядом с которой нет ни одной, — и у наружной."""
    out = []
    for i, o in enumerate(PR._lv0(plan).get('openings') or []):
        if o.get('type') in OKONNYE or i in propustit:
            continue
        w = W.get(o.get('wall'))
        pt = _tochka_proyoma(w, o, ku) if w else None
        if pt is None:
            continue
        ryadom = [r for r, g in G if g is not None and g.distance(Point(pt)) <= pr['kasanie_m']]
        if not ryadom or (w['kind'] == 'interior' and len(ryadom) < 2):
            out.append((o, ryadom))
    return out


def _k3v(plan: dict, pr: dict, ku: float) -> int:
    po_stenam = {}
    for o in PR._lv0(plan).get('openings') or []:
        if PR._num(o.get('offset')) is not None and PR._num(o.get('width')) is not None:
            po_stenam.setdefault(o.get('wall'), []).append(o)
    n = 0
    for lst in po_stenam.values():
        for a in range(len(lst)):
            for b in range(a + 1, len(lst)):
                x, y = lst[a], lst[b]
                if perekrytie(x['offset'], x['offset'] + x['width'], y['offset'], y['offset'] + y['width']) > pr['nalez_proyomov_m'] / ku:
                    n += 1
    return n


def _k5(W: dict, G: list, pr: dict):
    """None — проверять нечего (нет наружных стен); иначе (замкнут?, id внутренних стен у внешней границы жилой части)."""
    ext = [LineString([v['a'], v['b']]) for v in W.values() if v['kind'] == 'exterior' and v['a'] != v['b']]
    if not ext:
        return None
    kolco = unary_union(ext).buffer(pr['kontur_dopusk_m'])
    polys = list(kolco.geoms) if kolco.geom_type == 'MultiPolygon' else [kolco]
    dyra = sum(Polygon(h).area for pg in polys for h in pg.interiors)
    zhilye = [g for r, g in G if g is not None and not AF.is_outdoor(r)]
    if not zhilye:
        return None
    vsego = unary_union(zhilye)
    if dyra >= pr['kontur_dolya'] * vsego.area:
        return True, []
    granica = vsego.boundary.buffer(pr['kasanie_m'])
    steny = []
    for k, v in W.items():
        if v['kind'] != 'interior' or v['a'] == v['b']:
            continue
        ln = LineString([v['a'], v['b']])
        if ln.intersection(granica).length >= pr['granica_dolya'] * ln.length:
            steny.append(str(k)[:80])
    return False, steny


def proverit(plan: dict, ne_legla: bool = False, pravila: dict | None = None) -> list:
    """Строки целостности плана → [{'kod', 'n', 'komnaty'?, 'steny'?}]; см. шапку модуля. `ne_legla` — лист «не легло» (К3б одной строкой, без комнат)."""
    pr = pravila if pravila is not None else PRAVILA
    if not pr.get('enabled'):
        return []
    mx = int(pr['max_komnat'])
    ku = PR.UNIT[plan.get('units') or 'm']
    G, W = _komnaty(plan, ku), _steny(plan, ku)
    out = []

    def add(kod, n, komnaty=None, steny=None):
        s = {'kod': kod, 'n': int(n)}
        if komnaty:
            s['komnaty'] = list(dict.fromkeys(komnaty))[:mx]
        if steny:
            s['steny'] = steny[:16]
        out.append(s)

    pary = _k1(G, pr)
    if pary:
        add('nalozhenie', len(pary), [_imya(r) for p in pary for r in p])
    kriv = [_imya(r) for (r, _g), ok in zip(G, PR._valid(plan)) if not ok]
    if kriv:
        add('samoperesechenie', len(kriv), kriv)
    za_stenoj = _k3a(plan, ku, pr)
    if za_stenoj:
        add('proyom_za_stenoj', len(za_stenoj))
    pustota = _k3b(plan, W, G, ku, pr, za_stenoj)
    if pustota:
        add('dver_v_pustotu', len(pustota), None if ne_legla else [_imya(r) for _o, rs in pustota for r in rs])
    nalez = _k3v(plan, pr, ku)
    if nalez:
        add('proyomy_nalezayut', nalez)
    k5 = _k5(W, G, pr)
    if k5 is not None and not k5[0]:
        add('kontur_ne_zamknut', 1, None, k5[1])
    return out


def vybrosy(plan: dict) -> tuple[list, int]:
    """ЖУРНАЛ ВЫБРОСОВ (п.2 девяти самовольных; советник за владельца 20.12, TG 3709, ADR-0569): что `plan_to_result.convert_level` молча выбрасывает при сборке 3D —
    комнату без контура (меньше трёх точек, самопересечение не лечится `buffer(0)`, нулевая рамка) и проём без своей стены (стены нет / длина < 1 см). Критерии — те же, что в
    `convert_level` (тест `test_celostnost_vybrosy` сверяет число с настоящей сборкой на плане); сама сборка и план НЕ меняются — только счёт. Стена короче 1 см — не информация, не считаем.
    → ([имена выброшенных комнат], число выброшенных проёмов)."""
    k = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}.get(plan.get('units', 'cm'), 1.0)         # как у `plan_to_result.main`
    komnaty, proemy = [], 0
    for lv in (plan.get('levels') or [])[:6]:
        walls = {w.get('id'): w for w in lv.get('walls') or []}
        for o in lv.get('openings') or []:
            w = walls.get(o.get('wall'))
            if not w or math.hypot((w['to'][0] - w['from'][0]) * k, (w['to'][1] - w['from'][1]) * k) < 1.0:
                proemy += 1
        for r in lv.get('rooms') or []:
            pts = [[x * k, y * k] for x, y in r['polygon']]
            if len(pts) < 3:
                komnaty.append(_imya(r))
                continue
            pg = Polygon(pts)
            if not pg.is_valid:
                pg = pg.buffer(0)
                if pg.geom_type != 'Polygon' or pg.is_empty:
                    komnaty.append(_imya(r))
                    continue
            xs, ys = [p[0] for p in pg.exterior.coords], [p[1] for p in pg.exterior.coords]
            if max(xs) - min(xs) <= 0 or max(ys) - min(ys) <= 0:
                komnaty.append(_imya(r))
    return komnaty, proemy


def zhurnal_vybrosov(plan: dict) -> list:
    """Строки журнала выбросов для итога: `komnata_otbroshena` (план «частично»: комнаты без контура в 3D не вошли) и `proyom_otbroshen`. Выключатель
    `try-sovetnik-0569.json:zhurnal_vybrosov` (false — строк нет, итог как до правила). Нет выбросов / сбой — []."""
    try:
        import sovetnik_0569 as SV
        if not SV.vkl('zhurnal_vybrosov'):
            return []
        komnaty, proemy = vybrosy(plan)
        out = []
        if komnaty:
            out.append({'kod': 'komnata_otbroshena', 'n': min(len(komnaty), 999), 'komnaty': list(dict.fromkeys(komnaty))[:int(PRAVILA['max_komnat'])]})
        if proemy:
            out.append({'kod': 'proyom_otbroshen', 'n': min(proemy, 999)})
        return out
    except Exception:  # noqa: BLE001 — служебная строка не должна ронять итог
        return []


def dlya_itoga(plan_path, overlay: dict | None = None) -> list:
    """Для `try_etazhi.build_result`: читает plan-clean.json, лист «не легло» берёт из `overlay_status` overlay.json. Любой сбой (нет файла, битый план) — [] (итог не роняем)."""
    try:
        if not PRAVILA.get('enabled'):
            return []
        plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
        ne_legla = (overlay or {}).get('overlay_status') in PRAVILA['ne_legla_statusy']
        return proverit(plan, ne_legla) + zhurnal_vybrosov(plan)
    except Exception:  # noqa: BLE001 — служебная строка не должна ронять итог
        return []
