#!/usr/bin/env python3
"""Сплошное остекление на скосе/дуге и «балкон за тонкой стеной» — кодом после нейросети (замечания владельца №1, №4, №6 по странице
«100 планов»; T-20261207-15, план .memory_bank/plans/zamechaniya-steny100-01.md). Общие правила на все планы, без модели и без ID листов.

ПРАВИЛО БАЛКОНА (№6, TG 4037 «если за окнами есть тонкая стена тоньше стены с окнами это балкон»). От середины окна жилой комнаты наружу
первая стена — тоньше стены с окном, стоит в 0,4–2,9 м, не под прямым углом, за ней комнат нет → пространство между ними — балкон: комната
получает имя «Балкон» и `use: balcony`. Лоджия утоплена в дом, балкон выступает (TG 3962): есть толстая боковая стена →
прежнюю «Лоджию» не переименовываем, а безымянное пространство называем «Лоджия». Не трогаем: подписанную на листе «Лоджию», комнату с именем вида («Кухня», «Кладовая»), крупную или
широкую. Комнаты в этом месте нет — берём замкнутый стенами контур (если он есть). Новому балкону окна и дверь дают те же правила, что всегда
(`okna_balkona`, `dver_balkona`).

ПРАВИЛО ОСТЕКЛЕНИЯ (№1, TG 4024; №4, TG 4034 «если на планировке 2 и более окна на внешней стене под углом или в дуге это сплошное
остекление здания»). Участок — цепочка наружных стен, идущих под углом к главным осям плана или дугой (ломаная из коротких звеньев; прямой
угол и резкая смена толщины участок рвут). Два и более окна участка стоят рядом (глухой стены между ними ≤ `zazor_okon_max_m`) → остекление сплошное: от окна до
окна и до краёв участка, на стыках звеньев без простенков; двери остаются дверьми. Окна, разделённые длинной глухой стеной, не склеиваются.

Выключатели и пороги — `rules/ostekleni_balkony.json` (у каждого `_why`); оба выкл → тот же объект плана. Чистый модуль: вход не меняет.
Зовёт `try_etazhi.ostekleni_i_balkony` — после подтяжки стен и ширин окон (стены уже на местах), до переходника.
Тест — tests/floorplan/test_ostekleni_balkony.py."""
import copy
import json
import math
import re
from pathlib import Path

import dver_balkona
import okna_balkona

RULES_PATH = Path(__file__).resolve().parent / 'rules' / 'ostekleni_balkony.json'
UNIT_M = {'m': 1.0, 'cm': 0.01, 'mm': 0.001}
SRC = 'splosh_osteklenie_kodom'                 # `src` окна, поставленного правилом остекления (дорисованные кодом окна балкона сохраняют свой `src`)
NE_NARUZHNAYA = ('interior', 'partition')
LODZHIYA = re.compile(r'лодж|loggia', re.I)
BALKON = re.compile(r'балкон|balcon', re.I)
NEJTRALNOE = re.compile(r'^\s*(?:(?:комнат|помещени)\w*\s*)?(?:\d+(?:[.,]\d+)?\s*[а-яa-z]?)?\s*$', re.I)    # «», «Комната 4», «Помещение», « 2», «2а»
ULICHNOE_IMYA = re.compile(r'^\s*(?:балкон|лоджи[яи]|balcony|loggia)\s*(\d+\s*[а-яa-z]?)?\s*$', re.I)


def pravila(path: Path | None = None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


# ── геометрия ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _steny(lv, k) -> list:
    """Стены уровня в метрах: {id, a, b, L, u, t, vneshn, w}."""
    out = []
    for w in lv.get('walls') or []:
        try:
            a = (float(w['from'][0]) * k, float(w['from'][1]) * k)
            b = (float(w['to'][0]) * k, float(w['to'][1]) * k)
            t = float(w['thickness']) * k if w.get('thickness') is not None else None
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        L = math.dist(a, b)
        if L < 0.05 or w.get('id') is None:
            continue
        out.append({'id': w['id'], 'a': a, 'b': b, 'L': L, 'u': ((b[0] - a[0]) / L, (b[1] - a[1]) / L), 't': t,
                    'vneshn': w.get('kind') not in NE_NARUZHNAYA, 'w': w})
    return out


def _komnaty(lv, k) -> list:
    out = []
    for r in lv.get('rooms') or []:
        p = okna_balkona._poly(r, k)
        if p is not None:
            out.append((r, p))
    return out


def _v_komnate(rooms, p):
    return next((r for r, poly in rooms if okna_balkona._inside(p[0], p[1], poly)), None)


def _ugol_mezhdu(u, v) -> float:
    """Угол между прямыми (0…90°)."""
    return math.degrees(math.acos(min(1.0, abs(u[0] * v[0] + u[1] * v[1]))))


def _luch(c, d, s) -> float | None:
    """Расстояние по лучу (c, единичный d) до отрезка стены s; None — не пересекает."""
    ex, ey = s['b'][0] - s['a'][0], s['b'][1] - s['a'][1]
    den = d[0] * ey - d[1] * ex
    if abs(den) < 1e-9:
        return None
    ax, ay = s['a'][0] - c[0], s['a'][1] - c[1]
    t = (ax * ey - ay * ex) / den
    q = (ax * d[1] - ay * d[0]) / den
    return t if t > 0 and -1e-3 <= q <= 1 + 1e-3 else None


def _ploshchad(poly) -> float:
    return abs(sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))) / 2


def _glubina(poly, u) -> float:
    """Размер контура поперёк стены с окном (направление u)."""
    vals = [-u[1] * x + u[0] * y for x, y in poly]
    return max(vals) - min(vals)


def _utoplen(lv, k, poly, u, R) -> bool:
    """Вдоль боковой стороны контура (поперёк стены с окном, направление u) идёт толстая стена — пространство утоплено в дом."""
    steny = [s for s in _steny(lv, k) if (s['t'] or 0) > R['tonkaya_max_m']]
    for i, a in enumerate(poly):
        b = poly[(i + 1) % len(poly)]
        L = math.dist(a, b)
        if L < R['bok_dlina_min_m']:
            continue
        e = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        if _ugol_mezhdu(e, u) <= R['bok_ugol_min_deg']:
            continue
        for s in steny:
            if _ugol_mezhdu(e, s['u']) > R['bok_perekos_max_deg']:
                continue
            if abs((s['a'][1] - a[1]) * e[0] - (s['a'][0] - a[0]) * e[1]) > s['t'] / 2 + R['bok_dopusk_m']:
                continue
            p, q = sorted((x[0] - a[0]) * e[0] + (x[1] - a[1]) * e[1] for x in (s['a'], s['b']))
            if min(q, L) - max(p, 0.0) >= R['bok_dlina_min_m']:
                return True
    return False


# ── балкон за тонкой стеной ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def mesta_za_oknami(lv, k, R) -> list:
    """Окна, за которыми снаружи стоит стена тоньше стены с окном → [{okno, stena, tonkaya, dist_m, tochka, komnata}] (komnata None — контура нет)."""
    steny = _steny(lv, k)
    po_id = {s['id']: s for s in steny}
    rooms = _komnaty(lv, k)
    out = []
    for o in lv.get('openings') or []:
        s = po_id.get(o.get('wall'))
        if o.get('type') != 'window' or s is None or s['t'] is None:
            continue
        try:
            m = (float(o['offset']) + float(o['width']) / 2) * k
        except (KeyError, TypeError, ValueError):
            continue
        c = (s['a'][0] + s['u'][0] * m, s['a'][1] + s['u'][1] * m)
        for znak in (1, -1):
            n = (-s['u'][1] * znak, s['u'][0] * znak)
            szadi = _v_komnate(rooms, (c[0] - n[0] * (s['t'] / 2 + R['shag_ot_steny_m']), c[1] - n[1] * (s['t'] / 2 + R['shag_ot_steny_m'])))
            if szadi is None or okna_balkona.ulichnaya(szadi):
                continue                                    # с этой стороны не жилая комната — окно смотрит не туда
            hits = [(d, q) for q in steny if q is not s for d in [_luch(c, n, q)] if d is not None and d > s['t'] / 2]
            if not hits:
                continue
            d, q = min(hits, key=lambda h: h[0])
            if not (R['dist_min_m'] <= d <= R['dist_max_m']) or q['t'] is None or not q['vneshn']:
                continue
            if q['t'] > R['tonkaya_max_m'] or q['t'] > s['t'] * R['tonshe_vo_skolko'] or _ugol_mezhdu(s['u'], q['u']) > R['ugol_max_deg']:
                continue
            if _v_komnate(rooms, (c[0] + n[0] * (d + R['shag_ot_steny_m']), c[1] + n[1] * (d + R['shag_ot_steny_m']))) is not None:
                continue                                    # за тонкой стеной ещё комната — это перегородка, не край дома
            mid = (c[0] + n[0] * (s['t'] / 2 + d) / 2, c[1] + n[1] * (s['t'] / 2 + d) / 2)
            r = _v_komnate(rooms, mid)
            if r is szadi:
                continue
            out.append({'okno': o.get('id'), 'stena': s, 'tonkaya': q['id'], 'dist_m': d, 'tochka': mid, 'komnata': r})
    return out


def _kontur_po_stenam(lv, k, tochka, R):
    """Замкнутый стенами контур вокруг точки (м) или None. Нет shapely — None."""
    try:
        from shapely.geometry import LineString, Point
        from shapely.ops import polygonize, unary_union
    except ImportError:
        return None
    lines = [LineString([s['a'], s['b']]) for s in _steny(lv, k)]
    for face in polygonize(unary_union(lines)):
        if face.contains(Point(tochka)) and R['ploshchad_min_m2'] <= face.area <= R['ploshchad_max_m2']:
            return [list(p) for p in face.exterior.coords][:-1]
    return None


def balkony(plan, notes, R, lodzhii=(), lodzhiya_na_liste=False) -> tuple:
    """→ (план: тот же объект или копия, множество id комнат, ставших уличными). lodzhii — id комнат, названных лоджией в ответе агента;
    lodzhiya_na_liste — слово «лоджия» напечатано на листе (тогда ни одну «Лоджию» не переименовываем)."""
    k = UNIT_M.get(plan.get('units') or 'm', 1.0)
    out = copy.deepcopy(plan)
    changed, novye = False, set()
    for li, lv in enumerate(out.get('levels') or []):
        mesta = mesta_za_oknami(lv, k, R)
        utopleny = {m['komnata'].get('id') for m in mesta
                    if m['komnata'] is not None and _utoplen(lv, k, okna_balkona._poly(m['komnata'], k), m['stena']['u'], R)}
        for m in mesta:
            r = m['komnata']
            if r is None:
                if _v_komnate(_komnaty(lv, k), m['tochka']) is not None:
                    continue                                # комнату здесь уже добавило прошлое окно
                poly = _kontur_po_stenam(lv, k, m['tochka'], R)
                if poly is None:
                    notes.append(f'балкон за тонкой стеной ур.{li}: у окна {m["okno"]} стены не замыкают пространство — не трогаю')
                    continue
                ids = {x.get('id') for x in lv.get('rooms') or []}
                n = 1
                while f'r_balkon_kodom_{n}' in ids:
                    n += 1
                vid = 'Лоджия' if _utoplen(lv, k, poly, m['stena']['u'], R) else 'Балкон'
                r = {'id': f'r_balkon_kodom_{n}', 'name': vid, 'use': 'balcony', 'imya_ulicy': vid,
                     'polygon': [[round(x / k, 4), round(y / k, 4)] for x, y in poly]}
                lv.setdefault('rooms', []).append(r)
                novye.add(r['id'])
                changed = True
                notes.append(f'балкон за тонкой стеной ур.{li}: у окна {m["okno"]} добавлена комната «{vid}»')
                continue
            imya = str(r.get('name') or '')
            ul = ULICHNOE_IMYA.match(imya)
            if not (ul or NEJTRALNOE.match(imya)):
                continue                                    # «Кухня», «Кладовая», «Открытая терраса» — имя вида не наше
            poly = okna_balkona._poly(r, k)
            if _ploshchad(poly) > R['ploshchad_max_m2'] or _glubina(poly, m['stena']['u']) > R['glubina_max_m']:
                continue
            if LODZHIYA.search(imya) and lodzhiya_na_liste:
                continue                                    # подписано «Лоджия» — так и оставить
            if r.get('id') in lodzhii:
                continue
            utoplen = r.get('id') in utopleny
            if utoplen and ul:
                continue                                    # утоплена в дом — имя «Лоджия»/«Балкон» оставляем какое было
            vid = 'Лоджия' if utoplen else 'Балкон'
            novoe = imya if BALKON.search(imya) else ('%s %s' % (vid, ul.group(1)) if ul and ul.group(1) else vid)
            ulica = okna_balkona.ulichnaya(r)
            if ulica and novoe == imya:
                continue
            if not ulica:
                r['use'] = 'balcony'
                novye.add(r.get('id'))
            r['name'] = r['imya_ulicy'] = novoe
            changed = True
            notes.append(f'балкон за тонкой стеной ур.{li}: комната {r.get("id")} «{imya}» → «{novoe}» (стена {m["tonkaya"]} тоньше стены с окном '
                         f'{m["stena"]["id"]}, до неё {m["dist_m"]:.1f} м)')
    return (out if changed else plan), novye


# ── сплошное остекление ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _glavnaya_os(steny) -> float:
    """Главное направление стен плана, градусы 0…90 (по длинам)."""
    vsego = [((math.degrees(math.atan2(s['u'][1], s['u'][0]))) % 90, s['L']) for s in steny]
    if not vsego:
        return 0.0
    def ves(a):
        return sum(L for b, L in vsego if abs((b - a + 45) % 90 - 45) <= 3)
    return max((a for a, _L in vsego), key=ves)


def _naruzhu(s, rooms, R) -> bool:
    """Хотя бы с одной стороны стены (по середине) комнаты нет — она на краю дома."""
    cx, cy = (s['a'][0] + s['b'][0]) / 2, (s['a'][1] + s['b'][1]) / 2
    h = (s['t'] or 0.1) / 2 + R['shag_ot_steny_m']
    return any(_v_komnate(rooms, (cx - s['u'][1] * z * h, cy + s['u'][0] * z * h)) is None for z in (1, -1))


def _cepochki(steny, R) -> list:
    """Наружные стены → цепочки [(стена, развёрнута)], соседние стыкуются концами и поворачивают не круче `povorot_max_deg`."""
    konec = lambda s, e: s['a'] if e == 0 else s['b']
    pary = []
    for i, s in enumerate(steny):
        for j in range(i + 1, len(steny)):
            q = steny[j]
            for ei in (0, 1):
                for ej in (0, 1):
                    if math.dist(konec(s, ei), konec(q, ej)) > R['styk_m']:
                        continue
                    di = s['u'] if ei == 1 else (-s['u'][0], -s['u'][1])          # вход в стык по s
                    dj = q['u'] if ej == 0 else (-q['u'][0], -q['u'][1])          # выход из стыка по q
                    povorot = math.degrees(math.acos(max(-1.0, min(1.0, di[0] * dj[0] + di[1] * dj[1]))))
                    ts = sorted((s['t'] or 0.1, q['t'] or 0.1))
                    if povorot <= R['povorot_max_deg'] and ts[1] <= max(ts[0], 0.05) * R['tolshchiny_vo_skolko_max']:
                        pary.append((povorot, i, ei, j, ej))
    sosed = {}
    for _p, i, ei, j, ej in sorted(pary):
        if (i, ei) not in sosed and (j, ej) not in sosed:
            sosed[(i, ei)], sosed[(j, ej)] = (j, ej), (i, ei)
    vidny, out = set(), []

    def idti(i, vhod):
        put = []
        while i not in vidny:
            vidny.add(i)
            put.append((steny[i], vhod == 1))
            nxt = sosed.get((i, 1 - vhod))
            if nxt is None:
                break
            i, vhod = nxt
        return put
    for i in range(len(steny)):                       # сперва незамкнутые — с их концов
        for e in (0, 1):
            if i not in vidny and (i, e) not in sosed:
                out.append(idti(i, e))
    for i in range(len(steny)):                       # замкнутые кольца
        if i not in vidny:
            out.append(idti(i, 0))
    return out


def _napr(zveno):
    s, rev = zveno
    return (-s['u'][0], -s['u'][1]) if rev else s['u']


def uchastki(lv, k, R) -> list:
    """Участки под углом / дугой: [[(стена, развёрнута), …]] — подряд идущие звенья одной цепочки наружных стен."""
    steny = _steny(lv, k)
    rooms = _komnaty(lv, k)
    os_ = _glavnaya_os(steny)
    naruzh = [s for s in steny if s['vneshn'] and _naruzhu(s, rooms, R)]
    out = []
    for cep in _cepochki(naruzh, R):
        skos = [abs((math.degrees(math.atan2(s['u'][1], s['u'][0])) - os_ + 45) % 90 - 45) > R['skos_deg'] and s['L'] >= R['skos_zveno_min_m']
                for s, _r in cep]
        chlen = list(skos)
        rost = True
        while rost:                                   # пологие звенья дуги и перед эркера: короткие, плавно стыкуются с участником
            rost = False
            for i, (s, _r) in enumerate(cep):
                if chlen[i] or s['L'] > R['duga_zveno_max_m']:
                    continue
                for j in (i - 1, i + 1):
                    if 0 <= j < len(cep) and chlen[j]:
                        c = max(-1.0, min(1.0, sum(a * b for a, b in zip(_napr(cep[i]), _napr(cep[j])))))
                        if R['duga_povorot_min_deg'] <= math.degrees(math.acos(c)) <= R['povorot_max_deg']:
                            chlen[i] = rost = True
                            break
        tek = []
        for i, z in enumerate(cep + [None]):
            if z is not None and chlen[i]:
                tek.append(z)
            elif tek:
                out.append(tek)
                tek = []
    return out


def _na_puti(uch, ops, k) -> tuple:
    """Проёмы участка в координатах пути: ([(s0, s1, проём)] окна, [(s0, s1)] двери и проходы, [начало звена], длина)."""
    okna, dveri, nach, S = [], [], [], 0.0
    for s, rev in uch:
        nach.append(S)
        for o in ops:
            if o.get('wall') != s['id']:
                continue
            try:
                a = float(o['offset']) * k
                b = a + float(o['width']) * k
            except (KeyError, TypeError, ValueError):
                continue
            a, b = max(0.0, a), min(s['L'], b)
            if b <= a:
                continue
            if rev:
                a, b = s['L'] - b, s['L'] - a
            if o.get('type') == 'window':
                okna.append((S + a, S + b, o))
            else:
                dveri.append((S + a, S + b))
        S += s['L']
    return sorted(okna, key=lambda x: x[:2]), sorted(dveri), nach, S


def _gluho(a, b, dveri) -> float:
    """Глухая стена между a и b пути: длина без дверей."""
    return (b - a) - sum(max(0.0, min(b, d1) - max(a, d0)) for d0, d1 in dveri)


def gruppy(uch, ops, k, R) -> list:
    """Группы из ≥ 2 окон участка, стоящих рядом → [(начало, конец остекления на пути, [окна группы])]."""
    okna, dveri, _nach, S = _na_puti(uch, ops, k)
    grup, tek, kraj = [], [], None
    for x in okna:
        if tek and _gluho(kraj, x[0], dveri) > R['zazor_okon_max_m']:
            grup.append(tek)
            tek = []
        tek.append(x)
        kraj = x[1] if kraj is None or len(tek) == 1 else max(kraj, x[1])
    if tek:
        grup.append(tek)
    out = []
    for g in grup:
        if len(g) < R['okon_min']:
            continue
        a, b = g[0][0], max(x[1] for x in g)
        # тонкое ограждение (весь участок) — остекление до самых краёв; толстую стену у края не стеклим, только стойку
        tonkij = all(0 < (s['t'] or 0) <= R['kraj_tonkaya_max_m'] for s, _r in uch)
        kraj_max = R['kraj_tonkoj_max_m'] if tonkij else R['zazor_okon_max_m']
        if _gluho(0.0, a, dveri) <= kraj_max:
            a = min(a, R['otstup_m'])
        if _gluho(b, S, dveri) <= kraj_max:
            b = max(b, S - R['otstup_m'])
        out.append((a, b, g))
    return out


def _kuski(a, b, vyrezy, mn) -> list:
    """[a, b] минус вырезы → куски длиной ≥ mn."""
    out, x = [], a
    for d0, d1 in sorted(vyrezy):
        if d1 <= x or d0 >= b:
            continue
        if d0 - x >= mn:
            out.append((x, d0))
        x = max(x, d1)
    if b - x >= mn:
        out.append((x, b))
    return out


def ostekleni(plan, notes, R) -> dict:
    """→ план: тот же объект, если менять нечего, иначе копия с окнами участка во всю длину."""
    k = UNIT_M.get(plan.get('units') or 'm', 1.0)
    out = copy.deepcopy(plan)
    changed = False
    for li, lv in enumerate(out.get('levels') or []):
        ops = lv.get('openings')
        if not isinstance(ops, list):
            continue
        ids = {o.get('id') for o in ops}
        for nu, uch in enumerate(uchastki(lv, k, R)):
            for a, b, grup in gruppy(uch, ops, k, R):
                _okna, _dveri, nach, _S = _na_puti(uch, ops, k)
                src = okna_balkona.SRC if all(x[2].get('src') == okna_balkona.SRC for x in grup) else SRC
                bylo_n = nado_n = 0
                for (s, rev), s0 in zip(uch, nach):
                    lo, hi = max(0.0, a - s0), min(s['L'], b - s0)
                    if hi - lo < R['kusok_min_m']:
                        continue
                    if rev:
                        lo, hi = s['L'] - hi, s['L'] - lo
                    svoi = [o for o in ops if o.get('wall') == s['id']]
                    okna_st, dveri_st = [], []
                    for o in svoi:
                        oa = float(o['offset']) * k
                        ob = oa + float(o['width']) * k
                        if o.get('type') != 'window':
                            dveri_st.append((oa, ob))
                        elif ob > lo - 1e-6 and oa < hi + 1e-6:
                            okna_st.append((oa, ob, o))
                    lo = min([lo] + [x[0] for x in okna_st])
                    hi = max([hi] + [x[1] for x in okna_st])
                    lo, hi = max(0.0, lo), min(s['L'], hi)
                    nado = _kuski(lo, hi, dveri_st, R['kusok_min_m'])
                    est = sorted((x[0], x[1]) for x in okna_st)
                    if len(est) == len(nado) and all(abs(p - q) < 0.005 and abs(r - t) < 0.005 for (p, r), (q, t) in zip(est, nado)):
                        continue
                    if not nado:
                        continue
                    bylo_n += len(est)
                    nado_n += len(nado)
                    starye = [x[2] for x in sorted(okna_st, key=lambda x: x[0])]
                    mesto = min((ops.index(o) for o in starye), default=len(ops))
                    for o in starye:
                        ops.remove(o)
                    novye = []
                    for i, (p, q) in enumerate(nado):
                        o = dict(starye[i]) if i < len(starye) else {'type': 'window', 'wall': s['id']}
                        if 'id' not in o:
                            oid = f'win_splosh_{li}_{nu}_{len(ids)}'
                            while oid in ids:
                                oid += '_'
                            o['id'] = oid
                            ids.add(oid)
                        o.update(offset=round(p / k, 6), width=round((q - p) / k, 6), src=src)
                        novye.append(o)
                    ops[mesto:mesto] = novye
                    changed = True
                if nado_n:
                    notes.append(f'сплошное остекление ур.{li}: участок {"+".join(str(s["id"]) for s, _r in uch)} — окон рядом {len(grup)}, '
                                 f'остеклено {b - a:.1f} м без простенков')
    return out if changed else plan


# ── общий вход ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def tolko_tonkie(do, posle, notes, B):
    """Новому балкону стеклим только тонкое ограждение: окна, добавленные на стену толще tonkaya_max_m (боковые стены дома), снимаем."""
    if posle is do:
        return do
    k = UNIT_M.get(posle.get('units') or 'm', 1.0)
    snyato = 0
    for lv0, lv in zip(do.get('levels') or [], posle.get('levels') or []):
        byli = {o.get('id') for o in lv0.get('openings') or []}
        tolstye = {w.get('id') for w in lv.get('walls') or [] if float(w.get('thickness') or 0) * k > B['tonkaya_max_m']}
        ops = lv.get('openings') or []
        ostavit = [o for o in ops if o.get('id') in byli or o.get('wall') not in tolstye]
        snyato += len(ops) - len(ostavit)
        if len(ostavit) != len(ops):
            lv['openings'] = ostavit
    if snyato:
        notes.append(f'балкон за тонкой стеной: на толстых стенах окна не ставлю ({snyato})')
    return posle


def primenit(plan, notes=None, pr=None, lodzhii=(), lodzhiya_na_liste=False):
    """Балкон за тонкой стеной → окна и дверь новому балкону → сплошное остекление. Нечего менять или выключено — тот же объект плана."""
    notes = [] if notes is None else notes
    pr = pravila() if pr is None else pr
    p = plan
    B, O = pr.get('balkon') or {}, pr.get('osteklenie') or {}
    if B.get('enabled') is True:
        p, novye = balkony(p, notes, B, lodzhii, lodzhiya_na_liste)
        if novye:
            p = tolko_tonkie(p, okna_balkona.primenit(p, notes, ulichnye=novye), notes, B)
            p = dver_balkona.primenit(p, notes, ulichnye=novye)
    if O.get('enabled') is True:
        p = ostekleni(p, notes, O)
    return p
