"""«Доработать» на этажах: что человек увидит изменённым (T-20261208-43; «Ф3 — обязательное», советник, ответ 287).

Старый и новый план сравниваются ЦЕЛИКОМ по геометрии с допуском, НЕ по id и не по словам нейросети: стены, проёмы, помещения,
подписи, площади, мебель, лестницы → «изменено / удалено / добавлено» с пометкой «в рамке / вне рамки». Только по этому списку
страница подсвечивает и считает «Изменено вне рамки». Код ничего не правит и не отклоняет.

Стена, порезанная или склеенная без перемены линии, вида и толщины, — не изменение. «В рамке» — тем же правилом, что в промпте и в
`dorabotka_core.vne_ramki`: элемент касается рамки по ПРЕЖНЕМУ положению (новый — по новому).
Точки — метры плана: стена и лестница — 2 конца оси, проём — 2 конца вдоль стены, комната (и её подпись, площадь) — контур,
мебель — 4 угла."""
import math

import dorabotka_core as C

DOPUSK = 0.05            # м: ближе — та же точка
TOLSHCHINA = 0.03        # м
PLOSHCHAD = 0.05         # м²
SDVIG_STENY = 0.6        # м: параллельная стена ближе — та же, передвинутая
RYADOM = 1.0             # м: проём, мебель, лестница с центром ближе — тот же, изменённый
TOCHEK_MAX = 200         # потолок контракта


def _tochki(pts):
    try:
        out = [[round(float(x), 3), round(float(y), 3)] for x, y in pts]
    except (TypeError, ValueError):
        return None
    return out[:TOCHEK_MAX] if len(out) >= 2 else None


def _blizko(p, q):
    return math.dist(p, q) <= DOPUSK


def _te_zhe_koncy(a, b):
    return bool(a and b) and ((_blizko(a[0], b[0]) and _blizko(a[1], b[1])) or (_blizko(a[0], b[1]) and _blizko(a[1], b[0])))


def _centr(pts):
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def _chislo(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def _pary(a, b, schet):
    """Жадно: лучшие пары первыми. `schet(i, j)` — чем больше, тем ближе; None — не пара. → (пары, одинокие a, одинокие b)."""
    vse = sorted(((s, i, j) for i in range(len(a)) for j in range(len(b)) for s in [schet(i, j)] if s is not None),
                 key=lambda t: (-t[0], t[1], t[2]))
    pary, za, zb = [], set(), set()
    for _s, i, j in vse:
        if i not in za and j not in zb:
            za.add(i)
            zb.add(j)
            pary.append((i, j))
    return sorted(pary), [i for i in range(len(a)) if i not in za], [j for j in range(len(b)) if j not in zb]


# ── стены ───────────────────────────────────────────────────────────────────────────────────────────────

def _os(w):
    """(начало, единичный вектор, длина); нулевая стена — None."""
    a, b = w['from'], w['to']
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    return (a, ((b[0] - a[0]) / L, (b[1] - a[1]) / L), L) if L > 1e-9 else None


def _vdol(os_, p):
    """Точка в осях стены: (вдоль, поперёк)."""
    (x0, y0), (ux, uy), _L = os_
    dx, dy = p[0] - x0, p[1] - y0
    return dx * ux + dy * uy, -dx * uy + dy * ux


def _nahlest(w, o, sdvig):
    """Длина общего участка стены `o` вдоль `w` и расстояние между ними; не параллельны или дальше `sdvig` — None."""
    os_ = _os(w)
    if os_ is None:
        return None
    (t0, p0), (t1, p1) = _vdol(os_, o['from']), _vdol(os_, o['to'])
    if max(abs(p0), abs(p1)) > sdvig or abs(p0 - p1) > max(DOPUSK, 0.17 * abs(t1 - t0)):
        return None
    dlina = min(os_[2], max(t0, t1)) - max(0.0, min(t0, t1))
    return (dlina, (abs(p0) + abs(p1)) / 2) if dlina > DOPUSK else None


def _tot_zhe_vid(a, b):
    return (a.get('kind') == b.get('kind') and a.get('height') == b.get('height')
            and abs(_chislo(a.get('thickness')) - _chislo(b.get('thickness'))) <= TOLSHCHINA)


def _pokryta(w, drugie):
    """Вся ли стена лежит на стенах того же вида из `drugie` (одной или нескольких подряд)."""
    os_ = _os(w)
    if os_ is None:
        return any(_te_zhe_koncy((w['from'], w['to']), (o['from'], o['to'])) for o in drugie)
    kuski = []
    for o in drugie:
        if not _tot_zhe_vid(w, o):
            continue
        (t0, p0), (t1, p1) = _vdol(os_, o['from']), _vdol(os_, o['to'])
        if max(abs(p0), abs(p1)) <= DOPUSK:
            kuski.append((min(t0, t1), max(t0, t1)))
    konec = 0.0
    for s, e in sorted(kuski):
        if s > konec + DOPUSK:
            break
        konec = max(konec, e)
    return konec >= os_[2] - DOPUSK


def _luchshaya(w, drugie):
    """Стена из `drugie`, лежащая на той же линии с наибольшим общим участком; нет — None."""
    est = [(n[0], o) for o in drugie for n in [_nahlest(w, o, DOPUSK)] if n]
    return max(est, key=lambda t: t[0])[1] if est else None


def _steny(a, b):
    """→ [(старая | None, новая | None)] — только изменённое."""
    staryh = [w for w in a if not _pokryta(w, b)]
    novyh = [w for w in b if not _pokryta(w, a)]

    def schet(i, j):
        n = _nahlest(staryh[i], novyh[j], SDVIG_STENY)
        return None if n is None else n[0] / (1 + 10 * n[1])

    pary, odni_a, odni_b = _pary(staryh, novyh, schet)
    out = [(staryh[i], novyh[j]) for i, j in pary]
    out += [(staryh[i], _luchshaya(staryh[i], b)) for i in odni_a]             # укоротили — пара есть среди уцелевших
    out += [(_luchshaya(novyh[j], a), novyh[j]) for j in odni_b]               # удлинили
    return out


# ── проёмы, мебель, лестницы ────────────────────────────────────────────────────────────────────────────

def _proem(o, walls):
    """Проём в координатах листа: концы, вид, где петля и куда открывается — не зависит от направления стены."""
    ends = C._os_proema(o, walls)
    petlya = storona = None
    if ends:
        dx, dy = ends[1][0] - ends[0][0], ends[1][1] - ends[0][1]
        if o.get('hinge') in ('start', 'end'):
            petlya = ends[0 if o['hinge'] == 'start' else 1]
        if o.get('opens_to') in ('left', 'right'):          # «слева» при взгляде от from к to; y плана — вниз
            k = 1 if o['opens_to'] == 'left' else -1
            storona = (k * dy, -k * dx)
    return {'el': o, 'pts': list(ends) if ends else None, 'petlya': petlya, 'storona': storona}


def _tot_zhe_proem(a, b):
    ea, eb = a['el'], b['el']
    if not _te_zhe_koncy(a['pts'], b['pts']) or any(ea.get(k) != eb.get(k) for k in ('type', 'height', 'sill')):
        return False
    if (a['petlya'] is None) != (b['petlya'] is None) or (a['storona'] is None) != (b['storona'] is None):
        return False
    if a['petlya'] and not _blizko(a['petlya'], b['petlya']):
        return False
    return not a['storona'] or a['storona'][0] * b['storona'][0] + a['storona'][1] * b['storona'][1] > 0


def _ugly(f):
    try:
        (cx, cy), (w, d) = f['center'], f['size']
        r = math.radians(_chislo(f.get('rotation')))
        c, s = math.cos(r), math.sin(r)
        return [(cx + x * c - y * s, cy + x * s + y * c) for x, y in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]
    except (TypeError, KeyError, ValueError):
        return None


def _mebel(f):
    return {'el': f, 'pts': _ugly(f)}


def _odin_kontur(p, q):
    return bool(p and q) and all(any(_blizko(x, y) for y in q) for x in p) and all(any(_blizko(x, y) for x in p) for y in q)


def _ta_zhe_mebel(a, b):
    return a['el'].get('type') == b['el'].get('type') and _odin_kontur(a['pts'], b['pts'])


def _lestnica(s):
    ok = C._pt(s.get('from')) and C._pt(s.get('to'))
    return {'el': s, 'pts': [s['from'], s['to']] if ok else None}


def _ta_zhe_lestnica(a, b):
    return _te_zhe_koncy(a['pts'], b['pts']) and all(a['el'].get(k) == b['el'].get(k) for k in ('width', 'to_level', 'type'))


def _predmety(a, b, tot_zhe):
    """Общий разбор штучного: сперва совпавшие целиком, потом ближайшие пары. → [(старый | None, новый | None)] — только изменённое."""
    _p, ia, ib = _pary(a, b, lambda i, j: 0 if tot_zhe(a[i], b[j]) else None)
    a, b = [a[i] for i in ia], [b[j] for j in ib]

    def schet(i, j):
        if not (a[i]['pts'] and b[j]['pts']):
            return None
        d = math.dist(_centr(a[i]['pts']), _centr(b[j]['pts']))
        return None if d > RYADOM else (1 if a[i]['el'].get('type') == b[j]['el'].get('type') else 0) * 10 - d

    pary, odni_a, odni_b = _pary(a, b, schet)
    return [(a[i], b[j]) for i, j in pary] + [(a[i], None) for i in odni_a] + [(None, b[j]) for j in odni_b]


# ── помещения ───────────────────────────────────────────────────────────────────────────────────────────

def _bez_lishnih(poly):
    """Контур без повторов и точек посреди прямой — «та же комната, лишняя вершина» не считается правкой."""
    p = [x for i, x in enumerate(poly) if not _blizko(x, poly[i - 1])] if len(poly) > 1 else list(poly)
    i = 0
    while len(p) > 3 and i < len(p):
        a, b, c = p[i - 1], p[i], p[(i + 1) % len(p)]
        L = math.dist(a, c)
        if L > DOPUSK and abs((c[0] - a[0]) * (a[1] - b[1]) - (a[0] - b[0]) * (c[1] - a[1])) / L <= DOPUSK:
            p.pop(i)
        else:
            i += 1
    return p


def _iou(p, q):
    ax, ay, bx, by = [x[0] for x in p], [x[1] for x in p], [x[0] for x in q], [x[1] for x in q]
    w = min(max(ax), max(bx)) - max(min(ax), min(bx))
    h = min(max(ay), max(by)) - max(min(ay), min(by))
    obshch = max(0.0, w) * max(0.0, h)
    vsego = (max(ax) - min(ax)) * (max(ay) - min(ay)) + (max(bx) - min(bx)) * (max(by) - min(by)) - obshch
    return obshch / vsego if vsego > 0 else 0.0


def _komnaty(a, b):
    """→ пары и одинокие; контуры уже без лишних точек."""
    ka, kb = [_bez_lishnih(r['polygon']) for r in a], [_bez_lishnih(r['polygon']) for r in b]

    def schet(i, j):
        if _odin_kontur(ka[i], kb[j]):
            return 10 + (a[i].get('name') == b[j].get('name'))
        s = _iou(ka[i], kb[j])
        return None if s < 0.2 else s + 0.5 * (a[i].get('name') == b[j].get('name'))

    pary, odni_a, odni_b = _pary(a, b, schet)
    return [(i, j, _odin_kontur(ka[i], kb[j])) for i, j in pary], odni_a, odni_b


# ── весь план ───────────────────────────────────────────────────────────────────────────────────────────

def _urovni(staryj, novyj):
    """[(старый этаж | None, новый | None)]: по id, оставшиеся — по порядку."""
    a, b = list(staryj.get('levels') or []), list(novyj.get('levels') or [])
    pary, odni_a, odni_b = _pary(a, b, lambda i, j: 0 if a[i].get('id') == b[j].get('id') else None)
    po_poryadku = list(zip(odni_a, odni_b))
    out = [(a[i], b[j]) for i, j in pary + po_poryadku]
    out += [(a[i], None) for i in odni_a[len(po_poryadku):]]
    out += [(None, b[j]) for j in odni_b[len(po_poryadku):]]
    return out


def izmeneniya(staryj, novyj, oblast, uroven=None):
    """→ [{uroven, vid, chto, v_ramke, bylo, stalo}] (форма — contracts/etazhi-dorabotka.ts: dorabotkaIzmenenie)."""
    ves = oblast == 'ves_plan'
    rect = None if ves else (oblast['x1'], oblast['y1'], oblast['x2'], oblast['y2'])
    zdes = None if ves else C.uroven_ramki(staryj, uroven)
    out = []
    for a, b in _urovni(staryj, novyj):
        lid = str((b or a).get('id'))
        a, b = a or {}, b or {}
        etot = bool(a) and a.get('id') == zdes
        wa = {w['id']: w for w in a.get('walls') or []}
        wb = {w['id']: w for w in b.get('walls') or []}

        def v_ramke(vid, staroe, novoe):
            if ves:
                return True
            el, walls = (staroe, wa) if staroe is not None else (novoe, wb)
            return etot and C.kasaetsya(vid, el, walls, rect)

        def add(vid, gde, staroe, novoe, bylo, stalo):
            chto = 'dobavleno' if staroe is None else 'udaleno' if novoe is None else 'izmeneno'
            out.append({'uroven': lid, 'vid': vid, 'chto': chto, 'v_ramke': bool(v_ramke(gde, staroe, novoe)),
                        'bylo': None if bylo is None else _tochki(bylo), 'stalo': None if stalo is None else _tochki(stalo)})

        osi = lambda w: None if w is None else (w['from'], w['to'])
        for s, n in _steny(a.get('walls') or [], b.get('walls') or []):
            add('stena', 'walls', s, n, osi(s), osi(n))

        for vid, gde, kak, tot_zhe in (
                ('proem', 'openings', None, _tot_zhe_proem), ('mebel', 'furniture', _mebel, _ta_zhe_mebel),
                ('lestnica', 'stairs', _lestnica, _ta_zhe_lestnica)):
            va = [(kak or (lambda o: _proem(o, wa)))(x) for x in a.get(gde) or []]
            vb = [(kak or (lambda o: _proem(o, wb)))(x) for x in b.get(gde) or []]
            for s, n in _predmety(va, vb, tot_zhe):
                add(vid, gde, s and s['el'], n and n['el'], s and s['pts'], n and n['pts'])

        ra, rb = a.get('rooms') or [], b.get('rooms') or []
        pary, odni_a, odni_b = _komnaty(ra, rb)
        for i, j, tot_zhe_kontur in pary:
            s, n = ra[i], rb[j]
            sp, np_ = s['polygon'], n['polygon']
            if not tot_zhe_kontur or any(s.get(k) != n.get(k) for k in ('floor', 'ceiling')):
                add('komnata', 'rooms', s, n, sp, np_)
            if any(s.get(k) != n.get(k) for k in ('name', 'ceiling_text')):
                add('podpis', 'rooms', s, n, sp, np_)
            sa, na = s.get('area'), n.get('area')
            if (sa is None) != (na is None) or (sa is not None and abs(_chislo(sa) - _chislo(na)) > PLOSHCHAD):
                add('ploshchad', 'rooms', s, n, sp, np_)
        for i in odni_a:
            add('komnata', 'rooms', ra[i], None, ra[i]['polygon'], None)
        for j in odni_b:
            add('komnata', 'rooms', None, rb[j], None, rb[j]['polygon'])
    return out
