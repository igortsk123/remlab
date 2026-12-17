"""«Поправить рамкой» на /try — слияние ответа нейросети с планом ДО (Z44, К1; план `T-20261217-z44-plan/plan.md` § 4, `razbivka.md` § 4).

Чистая функция, без сети и моделей: `slit(baza_plan, otvet_plan, oblasti, lim) -> (plan_itog, otchet)`. Всё, что вне замкнутой зоны, берётся из базы
БАЙТ В БАЙТ; ответ модели вне зоны игнорируется, а число такого «трогала вне» идёт в отчёт. Проверяет КОД, а не промпт.

Зона = элементы базы, которых касается рамка (`dorabotka_core.kasaetsya`, идея этажей, код не правим), и их замыкание:
  стена → её проёмы и комнаты, чей край лежит на ней; комната → её мебель.
Слияние по `id` (не по геометрии ответа):
  • `id` из зоны → версия ответа (нет в ответе → удалён); её точки вне рамки, ушедшие от базы меньше N см, возвращаются в базу («прижатие»);
  • `id` вне зоны → база; чужой `id` (ответ отдал его другому, далёкому элементу в рамке) → новому выдаётся свежий `id`;
  • новый `id` → берётся, только если касается рамки (или это отколотый кусок стены зоны); иначе отброшен и назван в отчёте;
  • общие поля плана и поля этажа — всегда из базы; имя/тип комнаты, лишь задетой рамкой, — из базы, если центр вне рамки и комментарий её не называет.
Проём в зоне, но вне рамки, перепривязывается к стене под ним по прежним метрам (`wall`, `offset`); нет стены под ним — `Otkaz`.
Итог проходит `dorabotka_core.validate_plan` и проверки «не хуже базы» (проём не вылез, контур не самопересекается, комнаты не наложились).
`otchet['hash_vne_ok'] == False` — баг слияния: версию не публиковать (сам `slit` в этом случае не бросает — решает вызывающий).
Числа — `rules/dorabotka-sliyanie.json`."""
import copy
import hashlib
import json
import math
import os

import dorabotka_core as C

_HERE = os.path.dirname(os.path.abspath(__file__))
PRAVILA = os.path.join(_HERE, 'rules', 'dorabotka-sliyanie.json')
CHISLA = ('prizhat_sm', 'vne_bolshe_N', 'chuzhoj_id_sm', 'zamykanie_dopusk_sm', 'proem_dopusk_sm', 'proverka_dopusk_sm', 'max_bajt', 'podrobno_max')
GEOM_KOMNATY = ('polygon', 'area', 'length', 'width')      # остальные поля комнаты — «смысл» (имя, тип…): правило § 4а
EPS = 1e-6


class Otkaz(Exception):
    """Ответ не годится в новую версию: причина — человеку (`prichina`)."""

    def __init__(self, prichina):
        super().__init__(prichina)
        self.prichina = prichina


def zagruzit_lim(put=PRAVILA):
    """Числа слияния из json. Нет файла или числа — Otkaz, а не молчаливое значение."""
    try:
        with open(put, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise Otkaz('нет файла правил слияния: %s' % e)
    for k in CHISLA:
        if k not in d:
            raise Otkaz('в правилах слияния нет %s' % k)
    if d['vne_bolshe_N'] not in ('otvet', 'baza'):
        raise Otkaz('vne_bolshe_N: otvet или baza')
    return {k: d[k] for k in CHISLA}


def _lim(lim):
    d = zagruzit_lim() if lim is None else dict(zagruzit_lim(), **lim)
    for k in CHISLA:
        if k != 'vne_bolshe_N' and not (isinstance(d[k], (int, float)) and not isinstance(d[k], bool) and d[k] >= 0):
            raise Otkaz('правила слияния: %s — не число' % k)
    return d


def _kanon(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _chislo(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _pt(v):
    return isinstance(v, (list, tuple)) and len(v) == 2 and all(_chislo(x) for x in v)


def _rect(m):
    if isinstance(m, dict):
        v = (m.get('x1'), m.get('y1'), m.get('x2'), m.get('y2'))
    elif isinstance(m, (list, tuple)) and len(m) == 4:
        v = tuple(m)
    else:
        raise Otkaz('рамка: нужны x1, y1, x2, y2 в метрах или "ves_plan"')
    if not all(_chislo(x) for x in v):
        raise Otkaz('рамка: координаты не числа')
    r = (min(v[0], v[2]), min(v[1], v[3]), max(v[0], v[2]), max(v[1], v[3]))
    if r[2] - r[0] <= 0 or r[3] - r[1] <= 0:
        raise Otkaz('рамка без площади')
    return r


def _ramki(plan, oblasti):
    """→ (ves_plan, {id этажа: [рамка…]}). Нет рамок / этажа / «весь план» вместе с рамкой — как «весь план»."""
    if not isinstance(oblasti, (list, tuple)) or not oblasti:
        raise Otkaz('нет рамок')
    ves, po = False, {}
    for o in oblasti:
        if not isinstance(o, dict):
            raise Otkaz('рамка не объект')
        m = o.get('oblast_m', o.get('oblast'))
        if m == 'ves_plan':
            ves = True
            continue
        try:
            lid = C.uroven_ramki(plan, o.get('uroven'))
        except C.PlanError as e:
            raise Otkaz('рамка: %s' % e)
        po.setdefault(lid, []).append(_rect(m))
    return ves, po


# ── зона ─────────────────────────────────────────────────────────────────────────────────────────────────

def _komnata_na_stene(room, w, tol):
    """Край контура комнаты лежит на стене: оба конца стены не дальше tol от прямой края и по длине они пересекаются."""
    p = room.get('polygon') or []
    a, b = w.get('from'), w.get('to')
    if not (_pt(a) and _pt(b)):
        return False
    for i in range(len(p)):
        c, d = p[i], p[(i + 1) % len(p)]
        L = math.dist(c, d)
        if L < EPS or not (_pt(c) and _pt(d)):
            continue
        ux, uy = (d[0] - c[0]) / L, (d[1] - c[1]) / L
        t = [(q[0] - c[0]) * ux + (q[1] - c[1]) * uy for q in (a, b)]
        h = [abs((q[0] - c[0]) * uy - (q[1] - c[1]) * ux) for q in (a, b)]
        if max(h) <= tol and min(max(t), L) - max(min(t), 0.0) > EPS:
            return True
    return False


def _zona_urovnya(lv, rects, ves, lim):
    """→ (зона {вид: {id}}, касание {вид: {id}}). Зона = касание + замыкание."""
    kas = {vid: set() for vid in C.VIDY}
    if ves:
        for vid in C.VIDY:
            kas[vid] = {el['id'] for el in lv.get(vid) or []}
        return {vid: set(s) for vid, s in kas.items()}, kas
    walls = {w['id']: w for w in lv.get('walls') or []}
    for vid in C.VIDY:
        for el in lv.get(vid) or []:
            if any(C.kasaetsya(vid, el, walls, r) for r in rects):
                kas[vid].add(el['id'])
    z = {vid: set(s) for vid, s in kas.items()}
    for w in lv.get('walls') or []:
        if w['id'] not in kas['walls']:
            continue
        tol = float(w.get('thickness') or 0.0) / 2 + lim['zamykanie_dopusk_sm'] / 100.0
        z['openings'] |= {o['id'] for o in lv.get('openings') or [] if o.get('wall') == w['id']}
        z['rooms'] |= {r['id'] for r in lv.get('rooms') or [] if _komnata_na_stene(r, w, tol)}
    z['furniture'] |= {f['id'] for f in lv.get('furniture') or [] if f.get('room') in z['rooms']}
    return z, kas


def _zony(baza, oblasti, lim):
    ves, po = _ramki(baza, oblasti)
    out, kas, ram = {}, {}, {}
    for lv in baza['levels']:
        rects = [] if ves else po.get(lv['id'], [])
        out[lv['id']], kas[lv['id']] = _zona_urovnya(lv, rects, ves, lim)
        ram[lv['id']] = rects
    return ves, out, kas, ram


def v_oblasti(baza_plan, oblasti, lim=None):
    """`id` элементов зоны (плоский список без повторов) — для промпта (K5): менять модели разрешено только их. Считает код до вызова модели."""
    lim = _lim(lim)
    _bazovyj(baza_plan, lim)
    _, z, _, _ = _zony(baza_plan, oblasti, lim)
    return _ploskij(baza_plan, z)


def _ploskij(baza, z):
    seen, out = set(), []
    for lv in baza['levels']:
        for vid in C.VIDY:
            for el in lv.get(vid) or []:
                if el['id'] in z[lv['id']][vid] and el['id'] not in seen:
                    seen.add(el['id'])
                    out.append(el['id'])
    return out


# ── геометрия элементов ─────────────────────────────────────────────────────────────────────────────────

def _tsentr(vid, el, walls):
    """Опорная точка элемента (для «чужого id»); не читается — None."""
    try:
        if vid in ('walls', 'stairs'):
            return ((el['from'][0] + el['to'][0]) / 2, (el['from'][1] + el['to'][1]) / 2)
        if vid == 'openings':
            a, b = C._os_proema(el, walls)
            return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if vid == 'rooms':
            p = el['polygon']
            return (sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p))
        if vid == 'furniture':
            return (el['center'][0], el['center'][1])
    except (TypeError, KeyError, ValueError, IndexError, ZeroDivisionError):
        pass
    return None


def _v_rect(p, rect):
    return rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3]


def _vne_ramok(p, rects):
    return bool(rects) and not any(_v_rect(p, r) for r in rects)


def _otrezok_na_stene(el, zwalls):
    """Новая стена целиком лежит на стене зоны базы (отколотый кусок разрезанной стены)."""
    for w in zwalls:
        a, b = w['from'], w['to']
        L = math.dist(a, b)
        if L < EPS:
            continue
        tol = float(w.get('thickness') or 0.0) / 2 + 0.02
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        if all(abs((q[0] - a[0]) * uy - (q[1] - a[1]) * ux) <= tol and -tol <= (q[0] - a[0]) * ux + (q[1] - a[1]) * uy <= L + tol
               for q in (el['from'], el['to'])):
            return True
    return False


def _ugol_pt(a, pb, N, ramki, fiks, rezhim_baza):
    """Одна точка зоны-элемента ответа a → прижатая к базе pb или как есть. fiks — неподвижные узлы (концы стен вне зоны)."""
    if not (_pt(a) and _pt(pb)):
        return a, False
    d = math.dist(a, pb)
    if d <= 0 or not _vne_ramok(pb, ramki):
        return a, False
    if d <= N + EPS or rezhim_baza or any(math.dist(pb, u) <= N + EPS for u in fiks):
        return [pb[0], pb[1]], True
    return a, False


def _prizhat(vid, e, b, N, ramki, fiks, rezhim_baza):
    """Правит e (копия ответа) на месте, → сколько точек возвращено в базу."""
    n = 0
    if vid in ('walls', 'stairs'):
        for k in ('from', 'to'):
            if k in e and k in b:
                p, ok = _ugol_pt(e[k], b[k], N, ramki, fiks if vid == 'walls' else (), rezhim_baza)
                if ok:
                    e[k] = p
                    n += 1
                    if 'px_' + k in b:
                        e['px_' + k] = copy.deepcopy(b['px_' + k])
    elif vid == 'rooms' and isinstance(e.get('polygon'), list) and isinstance(b.get('polygon'), list):
        bp = [q for q in b['polygon'] if _pt(q)]
        for i, a in enumerate(e['polygon']):
            if _pt(a) and bp:
                pb = min(bp, key=lambda q: math.dist(a, q))
                p, ok = _ugol_pt(a, pb, N, ramki, (), rezhim_baza)
                if ok:
                    e['polygon'][i] = p
                    n += 1
    elif vid == 'furniture' and 'center' in e and 'center' in b:
        p, ok = _ugol_pt(e['center'], b['center'], N, ramki, (), rezhim_baza)
        if ok:
            e['center'] = p
            n += 1
    return n


def _poryadok_smysl(e, b):
    """Комната, лишь задетая рамкой: геометрия из ответа, остальные поля (имя, тип…) — из базы. → что хотела поменять."""
    hot = []
    for k in set(e) | set(b):
        if k in GEOM_KOMNATY or e.get(k) == b.get(k):
            continue
        hot.append('%s: %r → %r' % (k, b.get(k), e.get(k)))
        if k in b:
            e[k] = copy.deepcopy(b[k])
        else:
            del e[k]
    return hot


# ── проёмы ───────────────────────────────────────────────────────────────────────────────────────────────

def _pin_proema(o_baza, kontsy, walls_itog, lim):
    """→ (элемент, перевязан?). kontsy — концы проёма в метрах по базе."""
    wid = o_baza.get('wall')
    dop = lim['proem_dopusk_sm'] / 100.0
    if wid in walls_itog:
        now = C._os_proema(o_baza, walls_itog)
        L = math.dist(walls_itog[wid]['from'], walls_itog[wid]['to'])
        if (now and math.dist(now[0], kontsy[0]) < EPS and math.dist(now[1], kontsy[1]) < EPS      # то же место в метрах и стена всё ещё под ним (не за её концом)
                and o_baza['offset'] >= -dop and o_baza['offset'] + o_baza['width'] <= L + dop):
            return copy.deepcopy(o_baza), False
    best = None
    for w in walls_itog.values():
        a, b = w['from'], w['to']
        L = math.dist(a, b)
        if L < EPS:
            continue
        tol = float(w.get('thickness') or 0.0) + dop
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        t = [(q[0] - a[0]) * ux + (q[1] - a[1]) * uy for q in kontsy]
        h = max(abs((q[0] - a[0]) * uy - (q[1] - a[1]) * ux) for q in kontsy)
        if h > tol or min(t) < -tol or max(t) > L + tol:
            continue
        score = h + (0.0 if w['id'] == wid else 1e-6)
        if best is None or score < best[0]:
            best = (score, w['id'], max(0.0, min(t)))
    if best is None:
        raise Otkaz('нет стены под проёмом %s (стена, на которой он стоял, убрана или сдвинута)' % o_baza.get('id'))
    el = copy.deepcopy(o_baza)
    el['wall'] = best[1]
    el['offset'] = round(best[2], 3)
    return el, True


# ── проверки итога «не хуже базы» ────────────────────────────────────────────────────────────────────────

def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _peresek(a, b, c, d, tol):
    """Отрезки ab и cd пересекаются «по-настоящему»: каждый конец дальше tol от прямой другого и по разные стороны."""
    la, lc = math.dist(a, b), math.dist(c, d)
    if la < EPS or lc < EPS:
        return False
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if d1 * d2 >= 0 or d3 * d4 >= 0:
        return False
    return min(abs(d1) / lc, abs(d2) / lc, abs(d3) / la, abs(d4) / la) > tol


def _glubina(pt, poly):
    best = math.inf
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / L)) if L else 0.0
        best = min(best, math.hypot(pt[0] - a[0] - t * dx, pt[1] - a[1] - t * dy))
    return best


def _naruzheniya(plan, tol):
    out = set()
    for lv in plan['levels']:
        lid = lv['id']
        walls = {w['id']: w for w in lv.get('walls') or []}
        for o in lv.get('openings') or []:
            w = walls.get(o['wall'])
            if w and (o['offset'] < -tol or o['offset'] + o['width'] > math.dist(w['from'], w['to']) + tol):
                out.add('проём вылез|%s|%s' % (lid, o['id']))
        rooms = lv.get('rooms') or []
        for r in rooms:
            p, n = r['polygon'], len(r['polygon'])
            if any(_peresek(p[i], p[(i + 1) % n], p[j], p[(j + 1) % n], tol) for i in range(n) for j in range(i + 2, n) if (j + 1) % n != i):
                out.add('контур самопересекается|%s|%s' % (lid, r['id']))
        for i, ra in enumerate(rooms):
            for rb in rooms[i + 1:]:
                A, B = ra['polygon'], rb['polygon']
                na, nb = len(A), len(B)
                kr = any(_peresek(A[x], A[(x + 1) % na], B[y], B[(y + 1) % nb], tol) for x in range(na) for y in range(nb))
                vn = any(C._vnutri(q, B) and _glubina(q, B) > tol for q in A) or any(C._vnutri(q, A) and _glubina(q, A) > tol for q in B)
                if kr or vn:
                    out.add('комнаты наложились|%s|%s+%s' % (lid, ra['id'], rb['id']))
    return out


def _hash_vne(plan, bazovye_vne):
    """sha256 по всему, что вне зоны: общие поля, поля этажей, элементы с id из bazovye_vne ({этаж: {вид: {id}}}) в порядке плана. → (дайджест, число элементов)."""
    h, n = hashlib.sha256(), 0
    for k in C.GLOBALNYE:
        h.update(_kanon([k, plan.get(k)]).encode('utf-8'))
    for lv in plan['levels']:
        lid = lv['id']
        for k in sorted(set(lv) - set(C.VIDY)):
            h.update(_kanon([lid, k, lv[k]]).encode('utf-8'))
        for vid in C.VIDY:
            ids = bazovye_vne.get(lid, {}).get(vid, ())
            for el in lv.get(vid) or []:
                if el['id'] in ids:
                    h.update(_kanon([lid, vid, el]).encode('utf-8'))
                    n += 1
    return h.hexdigest(), n


def _bazovyj(baza, lim):
    try:
        C.validate_plan(baza, lim['max_bajt'])
    except C.PlanError as e:
        raise Otkaz('план ДО не годится: %s' % e)


# ── слияние ──────────────────────────────────────────────────────────────────────────────────────────────

def _svezhij(ident, zanyato):
    k = 1
    while '%s_n%d' % (ident, k) in zanyato:
        k += 1
    zanyato.add('%s_n%d' % (ident, k))
    return '%s_n%d' % (ident, k)


def _sliyanie_urovnya(lb, la, zona, kas, rects, ves, lim, ot, nazvano):
    N = lim['prizhat_sm'] / 100.0
    rezhim_baza = lim['vne_bolshe_N'] == 'baza'
    lid = lb['id']
    zb = {vid: {el['id']: el for el in lb.get(vid) or []} for vid in C.VIDY}
    za = {vid: {el['id']: el for el in la.get(vid) or []} for vid in C.VIDY}
    wb, wa = zb['walls'], za['walls']
    zona_steny = [wb[i] for i in zona['walls']]
    zanyato = {vid: set(zb[vid]) | set(za[vid]) for vid in C.VIDY}

    def podrobno(vid, ident, chto):
        if len(ot['vne_podrobno']) < lim['podrobno_max']:
            ot['vne_podrobno'].append({'uroven': lid, 'vid': vid, 'id': ident, 'chto': chto})

    novye = {vid: [] for vid in C.VIDY}          # (старый id в ответе, новый id, элемент)
    pereim = {vid: {} for vid in C.VIDY}
    for vid in C.VIDY:
        for ident, e in za[vid].items():
            b = zb[vid].get(ident)
            kasaet = ves or any(C.kasaetsya(vid, e, wa, r) for r in rects)
            if b is None:
                if kasaet or (vid == 'walls' and _pt(e.get('from')) and _pt(e.get('to')) and _otrezok_na_stene(e, zona_steny)):
                    novye[vid].append((ident, ident, copy.deepcopy(e)))
                else:
                    ot['novye_id_otbrosheny'].append({'uroven': lid, 'vid': vid, 'id': ident})
                    podrobno(vid, ident, 'новый id вне рамки отброшен')
            elif ident not in zona[vid] and e != b:
                p, q = _tsentr(vid, e, wa), _tsentr(vid, b, wb)
                if kasaet and p and q and math.dist(p, q) > lim['chuzhoj_id_sm'] / 100.0:
                    fresh = _svezhij(ident, zanyato[vid])
                    pereim[vid][ident] = fresh
                    novye[vid].append((ident, fresh, copy.deepcopy(e)))
                    ot['id_pereimenovany'].append({'uroven': lid, 'vid': vid, 'bylo': ident, 'stalo': fresh})
                else:
                    ot['otbrosheno_vne'] += 1
                    podrobno(vid, ident, 'изменён')
        for ident in zb[vid]:
            if ident not in zona[vid] and ident not in za[vid]:
                ot['otbrosheno_vne'] += 1
                podrobno(vid, ident, 'пропал')

    def ssylki(vid, e):                           # ссылка на стену/комнату с переименованным id
        if vid == 'openings' and e.get('wall') in pereim['walls']:
            e['wall'] = pereim['walls'][e['wall']]
        if vid == 'furniture' and e.get('room') in pereim['rooms']:
            e['room'] = pereim['rooms'][e['room']]

    # узлы: концы стен ВНЕ зоны не двигаются; конец стены зоны, стоявший в таком узле, возвращается туда, если узел больше никто из принятых стен ответа не держит
    kontsy_otveta = ([q for ident, e in za['walls'].items() if ident in zona['walls'] for q in (e['from'], e['to'])]
                     + [q for _, _, e in novye['walls'] for q in (e['from'], e['to'])])
    fiks = [q for i, w in wb.items() if i not in zona['walls'] for q in (w['from'], w['to'])
            if not any(math.dist(q, p) <= N + EPS for p in kontsy_otveta)]
    itog = {}
    for vid in C.VIDY:
        out = []
        for b in lb.get(vid) or []:
            ident = b['id']
            if ident not in zona[vid]:
                out.append(copy.deepcopy(b))
                continue
            if vid == 'openings' and not ves and ident not in kas['openings']:       # проём зоны вне рамки: остаётся там, где был в метрах
                kontsy = C._os_proema(b, wb)
                el, pere = _pin_proema(b, kontsy, {w['id']: w for w in itog['walls']}, lim) if kontsy else (copy.deepcopy(b), False)
                if pere:
                    ot['proemy_perevyazany'].append({'uroven': lid, 'id': ident, 'stena': el['wall'], 'offset': el['offset']})
                    ot['izmeneno'] += 1
                out.append(el)
                continue
            e = za[vid].get(ident)
            if e is None:
                ot['udaleno'] += 1
                continue
            e = copy.deepcopy(e)
            ssylki(vid, e)
            ot['prizhato'] += _prizhat(vid, e, b, N, rects, fiks, rezhim_baza)         # весь план: рамок «вне» нет, прижатие не мешает
            if vid == 'rooms' and not ves and not _centr_v_ramke(b, rects) and ident not in nazvano and b.get('name') not in nazvano:
                for s in _poryadok_smysl(e, b):
                    ot['hotela_pomenyat'].append({'uroven': lid, 'id': ident, 'chto': s})
            if e != b:
                ot['izmeneno'] += 1
            out.append(e)
        for staryj, fresh, e in novye[vid]:
            e['id'] = fresh
            ssylki(vid, e)
            ot['dobavleno'] += 1
            out.append(e)
        itog[vid] = out
    lv = {k: (itog[k] if k in C.VIDY else copy.deepcopy(v)) for k, v in lb.items()}               # порядок ключей этажа — как в базе
    for vid in C.VIDY:
        if vid not in lv and itog[vid]:
            lv[vid] = itog[vid]
    for k in sorted((set(la) | set(lb)) - set(C.VIDY)):               # поля этажа — всегда из базы
        if la.get(k) != lb.get(k):
            ot['otbrosheno_vne'] += 1
            podrobno('level', k, 'поле этажа изменено')
    return lv


def _centr_v_ramke(room, rects):
    p = room.get('polygon') or []
    if not p or not all(_pt(q) for q in p):
        return False
    c = (sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p))
    return any(_v_rect(c, r) for r in rects)


def slit(baza_plan, otvet_plan, oblasti, lim=None, nazvano=()):
    """→ (plan_itog, otchet). `oblasti`: [{n, uroven, oblast_m: {x1,y1,x2,y2} | "ves_plan"}…]. `lim`: числа поверх rules/dorabotka-sliyanie.json (None — только файл).
    `nazvano`: id или имена комнат, которые называет комментарий человека (их имя/тип менять можно). Сбой — Otkaz(prichina)."""
    lim = _lim(lim)
    if isinstance(otvet_plan, str):
        try:
            otvet_plan = C.extract_json(otvet_plan)
        except C.PlanError as e:
            raise Otkaz('ответ не разобрать: %s' % e)
    if not isinstance(otvet_plan, dict):
        raise Otkaz('ответ не план (нет объекта)')
    _bazovyj(baza_plan, lim)
    try:
        C.validate_plan(otvet_plan, lim['max_bajt'])
    except C.PlanError as e:
        raise Otkaz('ответ другой схемы или обрезан: %s' % e)
    ves, zona, kas, ram = _zony(baza_plan, oblasti, lim)
    la_po_id = {lv['id']: lv for lv in otvet_plan['levels']}
    nuzhny = [lv['id'] for lv in baza_plan['levels'] if ves or ram[lv['id']]]
    for lid in nuzhny:
        if lid not in la_po_id:
            raise Otkaz('в ответе нет этажа %s' % lid)
    ot = {'prizhato': 0, 'otbrosheno_vne': 0, 'novye_id_otbrosheny': [], 'id_pereimenovany': [], 'proemy_perevyazany': [], 'hotela_pomenyat': [],
          'izmeneno': 0, 'dobavleno': 0, 'udaleno': 0, 'vne_podrobno': []}
    nazvano = set(nazvano or ())
    itog = copy.deepcopy(baza_plan)
    levels = []
    for lb in baza_plan['levels']:
        la = la_po_id.get(lb['id'])
        if la is None:                                          # этаж без рамок и без ответа — как в базе
            levels.append(copy.deepcopy(lb))
            continue
        levels.append(_sliyanie_urovnya(lb, la, zona[lb['id']], kas[lb['id']], ram[lb['id']], ves, lim, ot, nazvano))
    for lid in la_po_id:
        if lid not in {lv['id'] for lv in baza_plan['levels']}:
            ot['otbrosheno_vne'] += 1
            ot['vne_podrobno'].append({'uroven': lid, 'vid': 'level', 'id': lid, 'chto': 'новый этаж отброшен'})
    for k in C.GLOBALNYE:
        if otvet_plan.get(k) != baza_plan.get(k):
            ot['otbrosheno_vne'] += 1
    itog['levels'] = levels
    if isinstance(otvet_plan.get('meta'), dict):
        itog['meta'] = copy.deepcopy(otvet_plan['meta'])
    try:
        C.validate_plan(itog, lim['max_bajt'])
    except C.PlanError as e:
        raise Otkaz('итог не прошёл проверку плана: %s' % e)
    tol = lim['proverka_dopusk_sm'] / 100.0
    novye_narush = sorted(_naruzheniya(itog, tol) - _naruzheniya(baza_plan, tol))
    if novye_narush:
        raise Otkaz('итог хуже базы: %s' % '; '.join(novye_narush[:5]))
    vne = {lb['id']: {vid: {el['id'] for el in lb.get(vid) or []} - zona[lb['id']][vid] for vid in C.VIDY} for lb in baza_plan['levels']}
    h0, n0 = _hash_vne(baza_plan, vne)
    h1, n1 = _hash_vne(itog, vne)
    otchet = {'v_oblasti': _ploskij(baza_plan, zona),
              'prinyato': ot['izmeneno'] + ot['dobavleno'] + ot['udaleno'],
              'otbrosheno_vne': ot['otbrosheno_vne'],
              'prizhato': ot['prizhato'],
              'novye_id_otbrosheny': ot['novye_id_otbrosheny'],
              'hash_vne_ok': h0 == h1 and n0 == n1,
              'hash_vne': h0, 'chislo_vne': n0,
              'izmeneno': ot['izmeneno'], 'dobavleno': ot['dobavleno'], 'udaleno': ot['udaleno'],
              'id_pereimenovany': ot['id_pereimenovany'], 'proemy_perevyazany': ot['proemy_perevyazany'],
              'hotela_pomenyat': ot['hotela_pomenyat'], 'vne_podrobno': ot['vne_podrobno'],
              'zona': {lid: {vid: sorted(s) for vid, s in z.items() if s} for lid, z in zona.items()}}
    return itog, otchet
