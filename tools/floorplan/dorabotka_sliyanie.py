"""«Поправить рамкой» на /try — слияние ответа нейросети с планом ДО (Z44, К1; план `T-20261217-z44-plan/plan.md` § 4, `razbivka.md` § 4).

Чистая функция, без сети и моделей: `slit(baza_plan, otvet_plan, oblasti, lim, zamorozheno=(), mebel_iz_bazy=True) -> (plan_itog, otchet)`. Всё, что вне
(зона ∪ связанные), берётся из базы БАЙТ В БАЙТ; ответ модели вне них игнорируется, а число такого «трогала вне» идёт в отчёт. Проверяет КОД, а не промпт.

Зона = элементы базы, которых касается рамка (`dorabotka_core.kasaetsya`, идея этажей, код не правим), и их замыкание:
  стена → её проёмы и комнаты, чей край лежит на ней; комната → её мебель (мебель — только при `mebel_iz_bazy=False`).
Связанные 1-го порядка (Z1, v3): не в зоне, но стена с концом в узле или Т-стыке на стене зоны; комната с вершиной в таком узле;
  проёмы связанных стен. Их точка берётся из ответа, только если лежит в N см от нового положения узла зоны-элемента (узел следует за зоной);
  любая другая точка и всё прочее поле связанных — из базы. Проём связанной стены остаётся на ней (при сдвиге стены — перепривязка).
Слияние по `id` (не по геометрии ответа):
  • `id` из зоны → версия ответа (нет в ответе → удалён); её точки вне рамки, ушедшие от базы меньше N см, возвращаются в базу («прижатие»);
    точка в узле со связанными может уйти до `svyaz_D_sm` (режим `vne_bolshe_N` и «otkaz» — как было; воркер видит `uzly_svyaz`);
  • `id` из `zamorozheno` (правка человека руками) в зоне → база, ответ игнорируется (`zamorozheno_popytki`), его концы — неподвижные узлы;
  • `id` вне зоны и связанных → база; чужой `id` (ответ отдал его другому, далёкому элементу в рамке) → новому выдаётся свежий `id`;
  • новый `id` → берётся, только если касается рамки (или это отколотый кусок стены зоны); иначе отброшен и назван в отчёте;
  • общие поля плана и поля этажа — всегда из базы; имя/тип комнаты, лишь задетой рамкой, — из базы, если центр вне рамки (комментария у рамок нет);
  • мебель (`mebel_iz_bazy`, по умолчанию да) — всегда из базы, ответ про мебель игнорируется.
До слияния — «план не уехал» (`proverka_sistemnogo_sdviga`): сдвиг/масштаб всего вне (зона ∪ связанные) → `Otkaz`.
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
CHISLA = ('prizhat_sm', 'vne_bolshe_N', 'chuzhoj_id_sm', 'zamykanie_dopusk_sm', 'proem_dopusk_sm', 'proverka_dopusk_sm', 'max_bajt', 'podrobno_max',
          'svyaz_D_sm', 'sdvig_dopusk_sm', 'masshtab_dopusk')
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


def _dist_otr(p, a, b):
    """→ (расстояние от точки p до отрезка ab, ближайшая точка отрезка)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 < EPS * EPS else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    f = (a[0] + t * dx, a[1] + t * dy)
    return math.dist(p, f), f


def _tol_steny(w, lim):
    return float(w.get('thickness') or 0.0) / 2 + lim['zamykanie_dopusk_sm'] / 100.0


def _svyazannye_urovnya(lv, z, lim):
    """Связанные 1-го порядка (Z1) вне зоны z: стена с концом в узле/Т-стыке на стене зоны (допуск замыкания), комната с вершиной в таком узле,
    проёмы связанных стен. → {вид: {id}}."""
    sv = {vid: set() for vid in C.VIDY}
    zw = [w for w in lv.get('walls') or [] if w['id'] in z['walls']]
    if not zw:
        return sv

    def u_steny_zony(q):
        return any(_dist_otr(q, w['from'], w['to'])[0] <= _tol_steny(w, lim) for w in zw)

    for w in lv.get('walls') or []:
        if w['id'] not in z['walls'] and any(u_steny_zony(q) for q in (w['from'], w['to'])):
            sv['walls'].add(w['id'])
    for r in lv.get('rooms') or []:
        if r['id'] not in z['rooms'] and any(u_steny_zony(q) for q in r['polygon']):
            sv['rooms'].add(r['id'])
    sv['openings'] = {o['id'] for o in lv.get('openings') or [] if o.get('wall') in sv['walls'] and o['id'] not in z['openings']}
    return sv


def _zona_urovnya(lv, rects, ves, lim, mebel_iz_bazy=True):
    """→ (зона {вид: {id}}, касание {вид: {id}}, связанные {вид: {id}}). Зона = касание + замыкание; мебель в зону не входит, если она — из базы."""
    kas = {vid: set() for vid in C.VIDY}
    if ves:
        for vid in C.VIDY:
            kas[vid] = {el['id'] for el in lv.get(vid) or []}
        z = {vid: set(s) for vid, s in kas.items()}
        if mebel_iz_bazy:
            z['furniture'] = set()
        return z, kas, {vid: set() for vid in C.VIDY}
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
    if mebel_iz_bazy:
        z['furniture'] = set()
    else:
        z['furniture'] |= {f['id'] for f in lv.get('furniture') or [] if f.get('room') in z['rooms']}
    return z, kas, _svyazannye_urovnya(lv, z, lim)


def _zony(baza, oblasti, lim, mebel_iz_bazy=True):
    ves, po = _ramki(baza, oblasti)
    out, kas, ram, sv = {}, {}, {}, {}
    for lv in baza['levels']:
        rects = [] if ves else po.get(lv['id'], [])
        out[lv['id']], kas[lv['id']], sv[lv['id']] = _zona_urovnya(lv, rects, ves, lim, mebel_iz_bazy)
        ram[lv['id']] = rects
    return ves, out, kas, ram, sv


def v_oblasti(baza_plan, oblasti, lim=None, mebel_iz_bazy=True):
    """→ {'razreshennye': [id…], 'svyazannye': [id…]} (плоские списки без повторов, порядок плана) — для промпта (K5), считает код до вызова модели.
    razreshennye — зона (менять можно); svyazannye — Z1 (только следовать за узлом зоны). Мебель при `mebel_iz_bazy` (по умолчанию) в списки не входит."""
    lim = _lim(lim)
    _bazovyj(baza_plan, lim)
    _, z, _, _, sv = _zony(baza_plan, oblasti, lim, mebel_iz_bazy)
    return {'razreshennye': _ploskij(baza_plan, z), 'svyazannye': _ploskij(baza_plan, sv)}


def v_oblasti_ploskij(baza_plan, oblasti, lim=None, mebel_iz_bazy=True):
    """Прежний вид `v_oblasti` — плоский список id зоны (без связанных)."""
    return v_oblasti(baza_plan, oblasti, lim, mebel_iz_bazy)['razreshennye']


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


class Uzly:
    """Узлы уровня для прижатия точек зоны-элемента: fiks — неподвижные концы стен вне зоны и связанных; zam — концы стен, исправленных человеком;
    svyaz — точки базы (концы связанных стен, вершины связанных комнат, узловые концы стен зоны), рядом с которыми точка зоны «в узле со связанными»;
    tol — радиус «рядом»; D — допуск ухода узловой точки (м); derzhat — концы стен ответа: узел, который держит конец другой стены ответа (разрезанная стена), не рвётся."""

    def __init__(self, fiks=(), zam=(), svyaz=(), tol=0.0, D=0.0, derzhat=()):
        self.fiks, self.zam, self.svyaz, self.tol, self.D, self.derzhat = list(fiks), list(zam), list(svyaz), tol, D, list(derzhat)


_BEZ_UZLOV = Uzly()


def _ugol_pt(a, pb, N, ramki, uz, rezhim_baza):
    """Одна точка зоны-элемента ответа a → (прижатая к базе pb или как есть, прижата?, в узле со связанными?)."""
    if not (_pt(a) and _pt(pb)):
        return a, False, False
    d = math.dist(a, pb)
    if d <= 0:
        return a, False, False
    if any(math.dist(pb, u) <= N + EPS for u in uz.zam):                       # конец стены, исправленной человеком: узел неподвижен, и в рамке тоже
        return [pb[0], pb[1]], True, False
    if not _vne_ramok(pb, ramki):
        return a, False, False
    uzel = any(math.dist(pb, u) <= uz.tol + EPS for u in uz.svyaz)
    if d <= N + EPS or any(math.dist(pb, u) <= N + EPS for u in uz.fiks):
        return [pb[0], pb[1]], True, uzel
    if (uzel and d > uz.D + EPS and not any(math.dist(pb, u) <= N + EPS for u in uz.derzhat)) or (rezhim_baza and d > N + EPS):                # узел со связанными ушёл дальше D — узел не рвём, возвращаем в базу (в любом режиме)
        return [pb[0], pb[1]], True, uzel
    return a, False, uzel


def _prizhat(vid, e, b, N, ramki, uz, rezhim_baza, uzly_ot=None):
    """Правит e (копия ответа) на месте, → сколько точек возвращено в базу. uzly_ot — список для записей «точка стоит в узле со связанными и ушла»."""
    n = 0

    def zapis(k, pb, p, uzel):
        if uzly_ot is not None and uzel and _pt(p) and math.dist(p, pb) > 0:
            uzly_ot.append((vid, k, list(pb), [p[0], p[1]], math.dist(p, pb)))

    if vid in ('walls', 'stairs'):
        for k in ('from', 'to'):
            if k in e and k in b:
                p, ok, uzel = _ugol_pt(e[k], b[k], N, ramki, uz if vid == 'walls' else _BEZ_UZLOV, rezhim_baza)
                if ok:
                    e[k] = p
                    n += 1
                    if 'px_' + k in b:
                        e['px_' + k] = copy.deepcopy(b['px_' + k])
                zapis(k, b[k], e[k], uzel)
    elif vid == 'rooms' and isinstance(e.get('polygon'), list) and isinstance(b.get('polygon'), list):
        bp = [q for q in b['polygon'] if _pt(q)]
        for i, a in enumerate(e['polygon']):
            if _pt(a) and bp:
                pb = min(bp, key=lambda q: math.dist(a, q))
                p, ok, uzel = _ugol_pt(a, pb, N, ramki, Uzly(svyaz=uz.svyaz, tol=uz.tol, D=uz.D, derzhat=uz.derzhat), rezhim_baza)
                if ok:
                    e['polygon'][i] = p
                    n += 1
                zapis('polygon[%d]' % i, pb, e['polygon'][i], uzel)
    elif vid == 'furniture' and 'center' in e and 'center' in b:
        p, ok, _ = _ugol_pt(e['center'], b['center'], N, ramki, _BEZ_UZLOV, rezhim_baza)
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


# ── связанные (Z1): точка следует за узлом зоны ──────────────────────────────────────────────────────────

def _kandidaty(e, zw, zm, lim):
    """Базовая точка e стоит в узле/Т-стыке на стенах зоны zw ({id: база}); zm — их версии в итоге ({id: стена}, нет id — стену удалили).
    → (в узле?, кандидаты нового положения): ('t', новый конец, e со сдвигом конца) — узел в конце стены зоны; ('b', начало, конец нового тела, h, проекция) — Т-стык."""
    v_uzle, kand = False, []
    for wid, w in zw.items():
        h, _ = _dist_otr(e, w['from'], w['to'])
        if h > _tol_steny(w, lim):
            continue
        v_uzle = True
        m = zm.get(wid)
        if m is None:
            continue
        df, dt = math.dist(e, w['from']), math.dist(e, w['to'])
        if min(df, dt) <= _tol_steny(w, lim):
            k = 'from' if df <= dt else 'to'
            kand.append(('t', m[k], (e[0] + m[k][0] - w[k][0], e[1] + m[k][1] - w[k][1])))
        else:
            kand.append(('b', m['from'], m['to'], h, _dist_otr(e, m['from'], m['to'])[1]))
    return v_uzle, kand


def _prinyata(a, kand, N, D):
    """Точка ответа a годится как новое положение узловой точки: в N от нового конца стены зоны, либо (Т-стык) в N от прежнего расстояния до нового тела
    стены зоны и не дальше D от проекции базовой точки на него."""
    if not _pt(a):
        return False
    for k in kand:
        if k[0] == 't':
            if math.dist(a, k[1]) <= N + EPS or math.dist(a, k[2]) <= N + EPS:
                return True
        elif abs(_dist_otr(a, k[1], k[2])[0] - k[3]) <= N + EPS and math.dist(a, k[4]) <= D + EPS:
            return True
    return False


def _svyaz_stena(b, a, zw, zm, N, D, lim):
    """Связанная стена: точка из ответа a только в узле и в допуске, иначе база. → (элемент, число изменённых точек, число точек ответа, не принятых)."""
    m, chto, otk = copy.deepcopy(b), 0, 0
    for k in ('from', 'to'):
        v_uzle, kand = _kandidaty(b[k], zw, zm, lim)
        if a is None or not _pt(a.get(k)):
            continue
        if v_uzle and _prinyata(a[k], kand, N, D):
            if list(a[k]) != list(b[k]):
                m[k] = [a[k][0], a[k][1]]
                chto += 1
                if 'px_' + k in a:
                    m['px_' + k] = copy.deepcopy(a['px_' + k])
        elif list(a[k]) != list(b[k]):
            otk += 1
    return m, chto, otk


def _svyaz_komnata(b, a, zw, zm, N, D, lim):
    """Связанная комната: вершина в узле — из ответа, если в допуске; остальные вершины и поля — из базы. Площадь — из базы (метка листа, не шнуровка)."""
    m, chto, otk = copy.deepcopy(b), 0, 0
    ap = [q for q in (a.get('polygon') if a else None) or [] if _pt(q)]
    for j, q in enumerate(b['polygon']):
        v_uzle, kand = _kandidaty(q, zw, zm, lim)
        if not ap or not v_uzle:
            continue
        pool = [a['polygon'][j]] if len(a['polygon']) == len(b['polygon']) and _pt(a['polygon'][j]) else ap
        ok = [x for x in pool if _prinyata(x, kand, N, D)]
        if ok:
            x = min(ok, key=lambda t: math.dist(t, q))
            if list(x) != list(q):
                m['polygon'][j] = [x[0], x[1]]
                chto += 1
        elif any(list(x) != list(q) for x in pool[:1]):
            otk += 1
    return m, chto, otk


def _svyaz_proem(o, steny_b, steny_i, lim):
    """Проём связанной стены остаётся на ней: стена не сдвинулась — как в базе; сдвинулась — по прежним метрам на ней (`_pin_proema` только на этой стене),
    иначе с тем же offset и width, пока помещается; не помещается — Otkaz. → (элемент, перевязан?)."""
    wid = o.get('wall')
    wb, wi = steny_b[wid], steny_i.get(wid)
    if wi is None or (wb['from'] == wi['from'] and wb['to'] == wi['to']):
        return copy.deepcopy(o), False
    dop = lim['proem_dopusk_sm'] / 100.0
    kontsy = C._os_proema(o, steny_b)
    if kontsy:
        try:
            return _pin_proema(o, kontsy, {wid: wi}, lim)
        except Otkaz:
            pass
    L = math.dist(wi['from'], wi['to'])
    if o['offset'] >= -dop and o['offset'] + o['width'] <= L + dop:
        return copy.deepcopy(o), False
    raise Otkaz('проём %s не помещается на связанной стене %s после её сдвига' % (o.get('id'), wid))


# ── «план не уехал» ──────────────────────────────────────────────────────────────────────────────────────

def _opornye(vid, el):
    try:
        if vid in ('walls', 'stairs'):
            pts = [el['from'], el['to']]
        elif vid == 'rooms':
            pts = list(el['polygon'])
        else:
            return None
    except (KeyError, TypeError):
        return None
    return pts if all(_pt(q) for q in pts) else None


def _mediana(xs):
    xs = sorted(xs)
    n = len(xs)
    return 0.0 if not n else (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2)


def proverka_sistemnogo_sdviga(baza, otvet, zona, lim=None):
    """До слияния: система не сдвинула и не перемасштабировала ВЕСЬ план. По элементам, общим для базы и ответа и стоящим ВНЕ `zona`
    ({этаж: {вид: {id}}} — зона ∪ связанные; их id пропускаются), медианный сдвиг опорных точек (концы стен и лестниц, вершины комнат) > `sdvig_dopusk_sm`
    или МЕДИАННОЕ отношение длин стен (ответ/база) вне 1 ± `masshtab_dopusk` → Otkaz (медиана, не сумма: правка одной стены вне зоны план не «перемасштабирует»). → числа для отчёта."""
    lim = _lim(lim)
    po_id = {lv.get('id'): lv for lv in otvet.get('levels') or [] if isinstance(lv, dict)}
    sdv, otnosh = [], []
    for lb in baza['levels']:
        la = po_id.get(lb['id'])
        if la is None:
            continue
        iskl = zona.get(lb['id'], {})
        for vid in ('walls', 'rooms', 'stairs'):
            ea = {x['id']: x for x in la.get(vid) or [] if isinstance(x, dict) and 'id' in x}
            for b in lb.get(vid) or []:
                e = ea.get(b['id'])
                if e is None or b['id'] in iskl.get(vid, ()):
                    continue
                pb, pa = _opornye(vid, b), _opornye(vid, e)
                if pb is None or pa is None or len(pb) != len(pa):
                    continue
                sdv += [math.dist(p, q) for p, q in zip(pb, pa)]
                if vid == 'walls' and math.dist(pb[0], pb[1]) > EPS:
                    otnosh.append(math.dist(pa[0], pa[1]) / math.dist(pb[0], pb[1]))
    med, n = _mediana(sdv), len(sdv)
    otn = _mediana(otnosh) if otnosh else 1.0
    chisla = {'tochek': n, 'mediana_sm': round(med * 100, 3), 'maks_sm': round((max(sdv) if n else 0.0) * 100, 3),
              'sten': len(otnosh), 'otnoshenie_dlin': round(otn, 5)}
    if med * 100 > lim['sdvig_dopusk_sm'] + EPS or abs(otn - 1) > lim['masshtab_dopusk'] + EPS:
        raise Otkaz('система сдвинула или перемасштабировала весь план (медианный сдвиг вне правки %.1f см, медианная длина стен вне — %.1f%% от прежней)'
                    % (med * 100, otn * 100))
    return chisla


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


def _sliyanie_urovnya(lb, la, zona, sv, kas, rects, ves, lim, ot, zam, mebel):
    N = lim['prizhat_sm'] / 100.0
    D = lim['svyaz_D_sm'] / 100.0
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

    for vid in C.VIDY:                                         # человек исправил руками: попытка ответа это изменить — в отчёт
        if vid == 'furniture' and mebel:
            continue
        for ident in sorted(zam & (zona[vid] | sv[vid])):
            if za[vid].get(ident) != zb[vid].get(ident):
                ot['zamorozheno_popytki'].append({'uroven': lid, 'vid': vid, 'id': ident, 'chto': 'удалён' if ident not in za[vid] else 'изменён'})

    novye = {vid: [] for vid in C.VIDY}          # (старый id в ответе, новый id, элемент)
    pereim = {vid: {} for vid in C.VIDY}
    for vid in C.VIDY:
        if vid == 'furniture' and mebel:                       # мебель — из базы, ответ про неё не читаем и «вне зоны» не считаем
            continue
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
                elif ident not in sv[vid]:                    # связанные разбираем ниже: принятые точки — не «вне зоны»
                    ot['otbrosheno_vne'] += 1
                    podrobno(vid, ident, 'изменён')
        for ident in zb[vid]:
            if ident not in zona[vid] and ident not in za[vid]:
                ot['otbrosheno_vne'] += 1
                podrobno(vid, ident, 'связанный пропал, остался из базы' if ident in sv[vid] else 'пропал')

    def ssylki(vid, e):                           # ссылка на стену/комнату с переименованным id
        if vid == 'openings' and e.get('wall') in pereim['walls']:
            e['wall'] = pereim['walls'][e['wall']]
        if vid == 'furniture' and e.get('room') in pereim['rooms']:
            e['room'] = pereim['rooms'][e['room']]

    # узлы: концы стен ВНЕ зоны и связанных не двигаются; конец стены зоны, стоявший в таком узле, возвращается туда, если узел больше никто из принятых стен ответа не держит
    kontsy_otveta = ([q for ident, e in za['walls'].items() if ident in zona['walls'] for q in (e['from'], e['to'])]
                     + [q for _, _, e in novye['walls'] for q in (e['from'], e['to'])])
    fiks = [q for i, w in wb.items() if i not in zona['walls'] and i not in sv['walls'] for q in (w['from'], w['to'])
            if not any(math.dist(q, p) <= N + EPS for p in kontsy_otveta)]
    zam_uzly = [q for i in zam if i in wb for q in (wb[i]['from'], wb[i]['to'])]
    z1_tochki = [q for i in sv['walls'] for q in (wb[i]['from'], wb[i]['to'])] + [q for i in sv['rooms'] for q in zb['rooms'][i]['polygon']]
    tolz = max([float(wb[i].get('thickness') or 0.0) / 2 for i in zona['walls']] or [0.0]) + lim['zamykanie_dopusk_sm'] / 100.0
    uzly_zony = [q for i in zona['walls'] for q in (wb[i]['from'], wb[i]['to']) if any(math.dist(q, u) <= tolz + EPS for u in z1_tochki)]
    uz = Uzly(fiks, zam_uzly, z1_tochki + uzly_zony, tolz, D, kontsy_otveta)

    def zona_el(vid, b):
        """Элемент зоны → итог (None — удалён). Человеческая правка — из базы."""
        ident = b['id']
        if ident in zam:
            return copy.deepcopy(b)
        e = za[vid].get(ident)
        if e is None:
            ot['udaleno'] += 1
            return None
        e = copy.deepcopy(e)
        ssylki(vid, e)
        zapisi = []
        ot['prizhato'] += _prizhat(vid, e, b, N, rects, uz, rezhim_baza, zapisi)                  # весь план: рамок «вне» нет, прижатие не мешает
        for v, k, pb, p, d in zapisi:
            ot['uzly_svyaz'].append({'uroven': lid, 'vid': v, 'id': ident, 'tochka': k, 'bylo': pb, 'stalo': p, 'smeshenie_sm': round(d * 100, 2),
                                     'v_dopuske': d <= D + EPS})
        if vid == 'rooms' and not ves and not _centr_v_ramke(b, rects):
            for s in _poryadok_smysl(e, b):
                ot['hotela_pomenyat'].append({'uroven': lid, 'id': ident, 'chto': s})
        if e != b:
            ot['izmeneno'] += 1
        return e

    zw_baza = {i: wb[i] for i in zona['walls']}
    zw_itog = {}
    for i in zw_baza:                                         # стены зоны — первыми: связанные идут за их узлами
        e = zona_el('walls', wb[i])
        if e is not None:
            zw_itog[i] = e

    def zapis_svyaz(vid, ident, chto):
        if chto:
            ot['svyazannye_izmeneno'].append({'uroven': lid, 'vid': vid, 'id': ident, 'tochek': chto})

    def svyaz_el(vid, b, merge):
        ident = b['id']
        a = None if (ident in pereim[vid] or ident in zam) else za[vid].get(ident)
        if ident in zam:
            return copy.deepcopy(b)
        m, chto, otk = merge(b, a, zw_baza, zw_itog, N, D, lim)
        zapis_svyaz(vid, ident, chto)
        if a is not None and a != m:
            ot['otbrosheno_vne'] += 1
            podrobno(vid, ident, 'связанный: принята часть точек (в узле и в допуске), остальное из базы' if chto else 'связанный: ответ отброшен (не узел или не в допуске)')
        return m

    itog = {}
    for vid in C.VIDY:
        if vid == 'furniture' and mebel:
            itog[vid] = [copy.deepcopy(b) for b in lb.get(vid) or []]
            continue
        out = []
        for b in lb.get(vid) or []:
            ident = b['id']
            if ident in sv[vid]:
                if vid == 'walls':
                    out.append(svyaz_el(vid, b, _svyaz_stena))
                elif vid == 'rooms':
                    out.append(svyaz_el(vid, b, _svyaz_komnata))
                else:                                                                      # проём связанной стены
                    if ident in zam:
                        out.append(copy.deepcopy(b))
                        continue
                    el, pere = _svyaz_proem(b, wb, {w['id']: w for w in itog['walls']}, lim)
                    if pere:
                        ot['proemy_perevyazany'].append({'uroven': lid, 'id': ident, 'stena': el['wall'], 'offset': el['offset']})
                        zapis_svyaz(vid, ident, 1)
                    out.append(el)
                continue
            if ident not in zona[vid]:
                out.append(copy.deepcopy(b))
                continue
            if vid == 'walls':
                if ident in zw_itog:
                    out.append(zw_itog[ident])
                continue
            if vid == 'openings' and ident not in zam and not ves and ident not in kas['openings']:       # проём зоны вне рамки: остаётся там, где был в метрах
                kontsy = C._os_proema(b, wb)
                el, pere = _pin_proema(b, kontsy, {w['id']: w for w in itog['walls']}, lim) if kontsy else (copy.deepcopy(b), False)
                if pere:
                    ot['proemy_perevyazany'].append({'uroven': lid, 'id': ident, 'stena': el['wall'], 'offset': el['offset']})
                    ot['izmeneno'] += 1
                out.append(el)
                continue
            e = zona_el(vid, b)
            if e is not None:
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


def slit(baza_plan, otvet_plan, oblasti, lim=None, zamorozheno=(), mebel_iz_bazy=True):
    """→ (plan_itog, otchet). `oblasti`: [{n, uroven, oblast_m: {x1,y1,x2,y2} | "ves_plan"}…]. `lim`: числа поверх rules/dorabotka-sliyanie.json (None — только файл).
    `zamorozheno`: id элементов, исправленных человеком руками (в зоне и связанных — из базы, ответ игнорируется, их концы — неподвижные узлы).
    `mebel_iz_bazy`: мебель итога = база, ответ про мебель игнорируется. Сбой — Otkaz(prichina)."""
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
    ves, zona, kas, ram, sv = _zony(baza_plan, oblasti, lim, mebel_iz_bazy)
    la_po_id = {lv['id']: lv for lv in otvet_plan['levels']}
    nuzhny = [lv['id'] for lv in baza_plan['levels'] if ves or ram[lv['id']]]
    for lid in nuzhny:
        if lid not in la_po_id:
            raise Otkaz('в ответе нет этажа %s' % lid)
    sdvig = proverka_sistemnogo_sdviga(baza_plan, otvet_plan, {lid: {vid: zona[lid][vid] | sv[lid][vid] for vid in C.VIDY} for lid in zona}, lim)
    ot = {'prizhato': 0, 'otbrosheno_vne': 0, 'novye_id_otbrosheny': [], 'id_pereimenovany': [], 'proemy_perevyazany': [], 'hotela_pomenyat': [],
          'izmeneno': 0, 'dobavleno': 0, 'udaleno': 0, 'vne_podrobno': [], 'svyazannye_izmeneno': [], 'zamorozheno_popytki': [], 'uzly_svyaz': []}
    zam = set(zamorozheno or ())
    levels = []
    for lb in baza_plan['levels']:
        la = la_po_id.get(lb['id'])
        if la is None:                                          # этаж без рамок и без ответа — как в базе
            levels.append(copy.deepcopy(lb))
            continue
        levels.append(_sliyanie_urovnya(lb, la, zona[lb['id']], sv[lb['id']], kas[lb['id']], ram[lb['id']], ves, lim, ot, zam, mebel_iz_bazy))
    itog = copy.deepcopy(baza_plan)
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
    vne = {lb['id']: {vid: {el['id'] for el in lb.get(vid) or []} - zona[lb['id']][vid] - sv[lb['id']][vid] for vid in C.VIDY} for lb in baza_plan['levels']}
    h0, n0 = _hash_vne(baza_plan, vne)
    h1, n1 = _hash_vne(itog, vne)
    otchet = {'v_oblasti': _ploskij(baza_plan, zona),
              'svyazannye': {lid: {vid: sorted(s) for vid, s in z.items() if s} for lid, z in sv.items()},
              'prinyato': ot['izmeneno'] + ot['dobavleno'] + ot['udaleno'],
              'otbrosheno_vne': ot['otbrosheno_vne'],
              'prizhato': ot['prizhato'],
              'novye_id_otbrosheny': ot['novye_id_otbrosheny'],
              'hash_vne_ok': h0 == h1 and n0 == n1,
              'hash_vne': h0, 'chislo_vne': n0,
              'izmeneno': ot['izmeneno'], 'dobavleno': ot['dobavleno'], 'udaleno': ot['udaleno'],
              'id_pereimenovany': ot['id_pereimenovany'], 'proemy_perevyazany': ot['proemy_perevyazany'],
              'hotela_pomenyat': ot['hotela_pomenyat'], 'vne_podrobno': ot['vne_podrobno'],
              'svyazannye_izmeneno': ot['svyazannye_izmeneno'], 'zamorozheno_popytki': ot['zamorozheno_popytki'],
              'uzly_svyaz': ot['uzly_svyaz'], 'sistemnyj_sdvig': sdvig, 'mebel_iz_bazy': bool(mebel_iz_bazy),
              'zona': {lid: {vid: sorted(s) for vid, s in z.items() if s} for lid, z in zona.items()}}
    return itog, otchet
