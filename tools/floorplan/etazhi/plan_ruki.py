#!/usr/bin/env python3
"""Цифры человека из таблицы комнат /try → в вектор плана, КОДОМ после агента (T-plan-ruki; владелец TG 2364, ответ советника 99).

Человек поправил длину/ширину/площадь комнаты или общую площадь на экране Э2 (`komnaty-pravki.json`) или написал их словами — в таблице
(`komnaty.json`) это клетки с `src` ruki/person. Opus этих цифр не получает (проверка чтения остаётся честной); план правит этот модуль —
после правил владельца (`plan_pravila`), до переходника `plan_to_result` и 3D. Чистая функция, без сети и моделей; пороги и тексты —
`rules/plan-ruki.json`.

  0. Чьи цифры: только клетки человека (src ruki/person) и общая площадь человека. Цифры листа сюда не идут (они — в масштабе и стороже).
  1. Строка → комната: точка подписи строки (`pt`, сетка 0–1000) → метры плана той же привязкой, что сверка С5 (`try_sverka.sverit`:
     по площадям, иначе по чернилам fit.json); не попала — по площади ±max(0,15 м²; 3 %), только если такая комната одна; нет — `ne_nashli`.
  2. Шаг А — общий множитель k (весь план крупнее/мельче): кандидаты √(общая/сумма чистых), √(площадь/чистая), сторона/сторона;
     k = медиана, если все в 7 % от неё и цифры есть у ≥ 2 комнат или есть общая (общая в допуске — шаг А не нужен);
     разошлись — k только по общей. |k − 1| ≤ 25 %. Координаты × k (толщины и ширины проёмов — нет), fit: масштаб / k (лист в Э4 лежит как лежал).
  3. Шаг Б — сдвиг ОДНОЙ внутренней стены комнаты, которая после k всё ещё расходится (комната почти прямоугольная, стены по осям):
     двигается вся прямая цепочка стен, вершины контуров на ней (у комнаты и соседей), концы примыкающих стен; проёмы на цепочке едут
     с ней, на примыкающих — остаются на месте и урезаются по стене (< 0,6 м — откат). Наружную не двигаем; сосед не уже 0,9 м и его цифра
     человека не ломается; |Δ| ≤ max(0,5 м; 15 % стороны). Правки — по очереди от меньшей |Δ|, после каждой — проверка 4.
  4. Проверка (сбой → откат ВСЕГО шага Б, шаг А остаётся): контуры без самопересечений и новых наложений, проёмы на своих стенах,
     применённые и прежде сходившиеся цифры человека — в допуске, общая — не хуже, сумма площадей — не больше, чем требуют сдвиги.
  5. Правок человека нет / выключено — план тот же объект (CLI: файл побайтно равен входу).
Сторож, мерка чтения и `decide_scale` считаются по плану ДО правок (это делает вызывающий, `try_etazhi.build_result`).

Сверка С5 (`sverka_komnat`, совет 100): после правок таблица сверяется с планом (`try_sverka.sverit`); пометка у комнаты — где сторона/площадь
расходится с листом сверх порога С5 и это НЕ цифра человека из журнала правок (её показывает пометка правки).

  python tools/floorplan/etazhi/plan_ruki.py --plan plan-clean.json --komnaty komnaty.json [--labels6 labels6-try.json] [--fit fit.json]
         [--sheet-px W H] --out plan-ruki.json [--fit-out fit-ruki.json] [--zhurnal ruki.json] [--sverka sverka.json]
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import shutil
import statistics
import sys
from pathlib import Path

from shapely.geometry import Point, Polygon, box

HERE = Path(__file__).resolve().parent                     # tools/floorplan/etazhi
FP = HERE.parent                                           # tools/floorplan: area_flag, try_sverka
for _p in (FP, FP.parent / 'ops'):
    if str(_p) not in sys.path:
        sys.path.append(str(_p))                           # в конец: модули вызывающего не заслоняем
try:
    from run_card import carded  # noqa: E402  (П1.161 шаг 5: карточка прогона RUN.json у CLI; сбой карточки прогон не валит)
except ImportError as _rc_err:  # файл скопирован плоско, без tools/ops
    print('plan_ruki: карточка прогона недоступна (%s) — прогон идёт без неё' % _rc_err, file=sys.stderr)

    def carded(run_dir, task=None, intermediate=None):
        return lambda fn: fn
import area_flag as AF  # noqa: E402
import try_sverka as TS  # noqa: E402

RULES_PATH = HERE / 'rules' / 'plan-ruki.json'
UNIT = {'m': 1.0, 'cm': 0.01, 'mm': 0.001}
CHEL = ('ruki', 'person')                                  # клетка таблицы — цифра человека: правка руками (Э2) или его слова
POLYA = ('dlina', 'shirina', 'ploshchad')
EPS = 1e-9


class Ne(Exception):
    """Правку не уложить: `kod` — ключ `teksty.prichiny` правил."""

    def __init__(self, kod: str):
        super().__init__(kod)
        self.kod = kod


def rules(path=None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def rules_ver(path=None) -> str:
    return hashlib.sha256(Path(path or RULES_PATH).read_bytes()).hexdigest()[:12]


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _fm(v: float, en: bool = False) -> str:
    s = ('%.2f' % v).rstrip('0').rstrip('.')
    return s if en else s.replace('.', ',')


def _ed(pole: str, en: bool = False) -> str:
    return ('m²' if en else 'м²') if pole == 'ploshchad' else ('m' if en else 'м')


def _skleit(a: str | None, b: str | None) -> str | None:
    return b if not a else (a if not b else a + '; ' + b)


# ── цифры человека и измерения плана ─────────────────────────────────────────────────────────────────────────

def cifry_cheloveka(komnaty: dict | None) -> list:
    """Клетки человека таблицы → [{'stroka': nomer|'obshchaya', 'pole', 'znach', 'src', 'nazvanie', 'list' (число листа|None)}]."""
    out = []
    for r in (komnaty or {}).get('stroki') or []:
        if not isinstance(r, dict):
            continue
        for pole in POLYA:
            c = r.get(pole) or {}
            z = _num(c.get('znach'))
            if c.get('src') in CHEL and z is not None and z > 0:
                pl = c.get('plan')
                out.append({'stroka': r.get('nomer'), 'pole': pole, 'znach': z, 'src': c['src'], 'nazvanie': r.get('nazvanie'),
                            'list': _num(pl.get('znach')) if isinstance(pl, dict) else None})
    c = ((komnaty or {}).get('obshchaya') or {}).get('ploshchad') or {}
    z = _num(c.get('znach'))
    if c.get('src') in CHEL and z is not None and z > 0:
        out.append({'stroka': 'obshchaya', 'pole': 'ploshchad', 'znach': z, 'src': c['src'], 'nazvanie': 'общая', 'list': None})
    return out


def _lv0(plan: dict) -> dict:
    lv = (plan or {}).get('levels') or []
    return lv[0] if lv and isinstance(lv[0], dict) else {}


def _ided(plan: dict) -> dict:
    """Копия плана с id комнат «#j» (уровень 0) и «#L.j» (прочие): сверка и площади возвращают ответ по id — так он однозначно ведёт к индексу."""
    p = copy.deepcopy(plan)
    for li, lv in enumerate(p.get('levels') or []):
        for j, r in enumerate(lv.get('rooms') or []):
            r['id'] = '#%d' % j if li == 0 else '#%d.%d' % (li, j)
    return p


def _rect(poly: list, R: dict) -> bool:
    """Почти прямоугольник по осям: все стороны не дальше ugol_grad от осей, контур заполняет ≥ pryamougolnost своей рамки."""
    if len(poly) < 3:
        return False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i][:2], poly[(i + 1) % len(poly)][:2]
        if math.hypot(x2 - x1, y2 - y1) < 1e-9:
            continue
        a = math.degrees(math.atan2(abs(y2 - y1), abs(x2 - x1)))
        if min(a, 90 - a) > float(R['ugol_grad']) + EPS:
            return False
    g = Polygon([tuple(p[:2]) for p in poly])
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    bb = (max(xs) - min(xs)) * (max(ys) - min(ys))
    return g.is_valid and bb > 0 and g.area / bb >= float(R['pryamougolnost']) - EPS


def izmereniya(plan: dict, R: dict) -> dict:
    """Комнаты уровня 0 → {j: {'net': чистая м² (area_flag, своя толщина или 0,40/0,15), 'w'/'h': стороны по внутренним граням вдоль x/y, м
    (полосы стен как у сверки С5), 'rect', 'outdoor', 'area_decl' (заявленная, м²|None)}}, плюс '_S' — сумма чистых без балконов по всем уровням."""
    ku = UNIT[plan.get('units')]
    pid = _ided(plan)
    net = AF.net_detail(pid, 'typical')
    vr = TS.vector_rooms(pid, ku)
    shapes = TS.inner_shapes(pid, vr, ku, TS.storozh_rules())
    inner = {r['id']: s for r, s in zip(vr, shapes)}
    out = {}
    S = 0.0
    for li, lv in enumerate(pid.get('levels') or []):
        for j, r in enumerate(lv.get('rooms') or []):
            if r['id'] in net and not AF.is_outdoor(r):
                S += net[r['id']]['area']
            if li or len(r.get('polygon') or []) < 3:
                continue
            g = TS._biggest(inner.get(r['id'])) if inner.get(r['id']) is not None else None
            w = h = 0.0
            if g is not None:
                x0, y0, x1, y1 = g.bounds
                w, h = x1 - x0, y1 - y0
            a = _num(r.get('area'))
            out[j] = {'net': net.get(r['id'], {}).get('area', 0.0), 'w': w, 'h': h, 'rect': _rect(r['polygon'], R), 'outdoor': AF.is_outdoor(r),
                      'area_decl': a * ku * ku if a else None}
    out['_S'] = S
    return out


def _v_dopuske(t: float, v: float, pole: str, R: dict, obshchaya: bool = False) -> bool:
    if pole == 'ploshchad':
        return abs(v - t) <= float(R['dopusk_obshchaya' if obshchaya else 'dopusk_komnata']) * t + EPS
    return abs(v - t) <= max(float(R['storona_m']), float(R['storona_dolya']) * t) + EPS


def osi(row: dict, j: int, M: dict) -> dict:
    """Какая сторона строки — какая ось комнаты: {'dlina': 'w'|'h', 'shirina': …}. Обе стороны в таблице — сопоставление с меньшей суммой
    расхождений (человек мог сделать «длину» короче «ширины»); одна — длина ↔ большая сторона (как сверка С5)."""
    m = M[j]
    big, small = ('w', 'h') if m['w'] >= m['h'] else ('h', 'w')
    A, B = {'dlina': big, 'shirina': small}, {'dlina': small, 'shirina': big}
    td, ts = _num((row.get('dlina') or {}).get('znach')), _num((row.get('shirina') or {}).get('znach'))
    if td is not None and ts is not None:
        cost = lambda o: abs(td - m[o['dlina']]) + abs(ts - m[o['shirina']])   # noqa: E731
        return B if cost(B) < cost(A) - EPS else A
    return A


def _znach_plana(e: dict, M: dict, OS: dict):
    if e['stroka'] == 'obshchaya':
        return M['_S']
    j = e['j']
    return M[j]['net'] if e['pole'] == 'ploshchad' else M[j][OS[j][e['pole']]]


def _ok(e: dict, M: dict, OS: dict, R: dict) -> bool:
    return _v_dopuske(e['znach'], _znach_plana(e, M, OS), e['pole'], R, e['stroka'] == 'obshchaya')


def _dev(e: dict, M: dict, OS: dict) -> float:
    return abs(_znach_plana(e, M, OS) - e['znach'])


# ── строка → комната ────────────────────────────────────────────────────────────────────────────────────────

def sopostavit(komnaty: dict, plan: dict, M: dict, R: dict, fit=None, sheet_px=None) -> tuple:
    """{nomer строки: (j, 'po_nomeru'|'po_podpisi'|'po_ploshchadi')} и ответ сверки. Номера комнат в таблице (`komnaty.nomera`, T-nomera-komnat) —
    ТОЛЬКО сверенные `etazhi/nomera.sverit` (одна точка — одна комната; слитые, мимо, без привязки — нет пары, правка не ложится: совет 96 ❓2).
    По площади пару с номерами не ищем вовсе. Старая таблица без номеров — как раньше: по подписи привязкой `try_sverka.sverit`, без неё — по площади."""
    nom = (komnaty or {}).get('nomera')
    if isinstance(nom, dict) and nom.get('nomera'):
        import nomera as NM                                 # тот же каталог etazhi/; только здесь — старый путь без него не зависит
        nv = NM.sverit(nom, komnaty, plan, fit=fit, sheet_px=sheet_px)
        return {int(v['stroka']): (int(j), 'po_nomeru') for j, v in nv['komnaty'].items()}, nv
    sv = TS.sverit(komnaty, _ided(plan), sheet_px=sheet_px, fit=fit)
    out = {}
    for row in sv.get('stroki') or []:
        km = row.get('komnata') or {}
        kid = str(km.get('id') or '')
        if kid.startswith('#') and '.' not in kid:
            out[row['nomer']] = (int(kid[1:]), 'po_podpisi')
    zanyato = {j for j, _ in out.values()}
    for r in (komnaty or {}).get('stroki') or []:
        if not isinstance(r, dict) or r.get('nomer') in out:
            continue
        c = r.get('ploshchad') or {}
        pl = c.get('plan')
        a = (_num(pl.get('znach')) if isinstance(pl, dict) else None) or _num(c.get('znach'))
        if not a:
            continue
        tol = max(float(R['para_ploshchad_abs']), float(R['para_ploshchad_dolya']) * a)
        kand = [j for j, m in M.items() if j != '_S' and j not in zanyato and abs((m['area_decl'] or m['net']) - a) <= tol]
        if len(kand) == 1:
            out[r['nomer']] = (kand[0], 'po_ploshchadi')
            zanyato.add(kand[0])
    return out, sv


# ── шаг А: общий множитель ──────────────────────────────────────────────────────────────────────────────────

_PT_KEYS = ('center', 'from', 'to', 'position')


def _sc_pt(p, k):
    return [p[0] * k, p[1] * k] + list(p[2:]) if isinstance(p, (list, tuple)) and len(p) >= 2 and all(_num(x) is not None for x in p[:2]) else p


FIT_RUKI = 'fit-ruki.json'
RUKI_ZHURNAL = 'ruki.json'                                 # <wd>/ruki.json — журнал правок человека (его пишет `try_etazhi.build_result`)
FIT_POISK = 'fit-poisk.json'


def fit_poisk(fit) -> Path:
    """ЕДИНСТВЕННОЕ место, где решается, ГДЕ лежит `fit-poisk.json` (найденное положение шага 1, поиск формы взят): рядом с привязкой плана (`overlay/`), как пишет его `try_etazhi.podtyazhka_sten`
    (T-30 fix 3: защита подтяжки нового плана искала его рядом с планом, `opus/`, — отказ «подтяжка шла по положению поиска» не срабатывал никогда). `fit` — любая привязка из `overlay/` (fit.json / fit-ruki.json)."""
    return Path(fit).with_name(FIT_POISK)


def fit_posle_pravok(fit, ruki: dict | None = None, zhurnal=None) -> Path:
    """ЕДИНСТВЕННОЕ место, где решается, по какой привязке мерить и тянуть план ПОСЛЕ правок человека (T-30, проба №4 sochi 06.12). Шаг А (`primenit`) умножает план на k и делит
    масштаб привязки на k — получается `overlay/fit-ruki.json`; голый `overlay/fit.json` подходит только плану ДО шага А. Все, кто меряет или тянет план по листу
    (толщина, проёмы, окна, подтяжка стен, защита подтяжки нового плана второго прохода), берут привязку отсюда.
    fit — `col['fit']` (привязка до правок, может не быть → `Path('')`); ruki — результат `try_etazhi.plan_po_rukam` этой же сборки: есть — его `fit` (как в сборке);
    нет (зовут уже после сборки) и дан zhurnal (`<wd>/ruki.json`) — `fit-ruki.json` рядом с fit, но только если он СОГЛАСОВАН с журналом: масштаб = масштаб fit / k журнала
    (иначе чужой или остаток прежнего прохода → ValueError, отказ при сомнении). Нет ни `fit-ruki.json`, ни журнала — сама fit."""
    if ruki and ruki.get('fit'):
        return Path(ruki['fit'])
    if not fit:
        return Path('')
    fp = Path(fit)
    if ruki is not None or zhurnal is None:
        return fp
    fr = fp.with_name(FIT_RUKI)
    if not fr.is_file():
        return fp
    try:
        k = float(json.loads(Path(zhurnal).read_text(encoding='utf-8')).get('k') or 1.0)
        s0 = float(json.loads(fp.read_text(encoding='utf-8'))['scale_px_per_unit_cm'])
        s1 = float(json.loads(fr.read_text(encoding='utf-8'))['scale_px_per_unit_cm'])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError('fit-ruki.json не сверить с журналом правок человека (%s: %s)' % (type(e).__name__, e)) from e
    if not (k > 0 and abs(s1 - s0 / k) <= 2e-6 + 1e-4 * abs(s1)):
        raise ValueError('fit-ruki.json не от этих правок человека: масштаб %g, ожидался %g (k = %g)' % (s1, s0 / k if k > 0 else float('nan'), k))
    return fr


def masshtab(plan: dict, k: float) -> dict:
    """Копия плана × k: стены, контуры, мебель, лестницы; проёмы — центр × k, ширина прежняя; толщины, высоты и заявленные площади — прежние."""
    p = copy.deepcopy(plan)
    for lv in p.get('levels') or []:
        for w in lv.get('walls') or []:
            for key in ('from', 'to'):
                w[key] = _sc_pt(w.get(key), k)
        for r in lv.get('rooms') or []:
            r['polygon'] = [_sc_pt(q, k) for q in r.get('polygon') or []]
        for o in lv.get('openings') or []:
            off, wid = _num(o.get('offset')), _num(o.get('width'))
            if off is not None and wid is not None:
                o['offset'] = round((off + wid / 2.0) * k - wid / 2.0, 4)
        for grp in ('furniture', 'stairs'):
            for f in lv.get(grp) or []:
                for key in _PT_KEYS:
                    if key in f:
                        f[key] = _sc_pt(f[key], k)
                if isinstance(f.get('polygon'), list):
                    f['polygon'] = [_sc_pt(q, k) for q in f['polygon']]
    return p


def shag_a(cif: list, M: dict, OS: dict, R: dict) -> tuple:
    """→ (k, отчёт). Кандидаты — по каждой сопоставленной цифре и общей; применяется по правилам п.2 шапки, иначе k = 1."""
    tot = next((e for e in cif if e['stroka'] == 'obshchaya'), None)
    kand = []
    for e in cif:
        if e.get('j') is None and e['stroka'] != 'obshchaya':
            continue
        v = _znach_plana(e, M, OS)
        if v and v > 0:
            kand.append((math.sqrt(e['znach'] / v) if e['pole'] == 'ploshchad' else e['znach'] / v, e['stroka'] if e['stroka'] == 'obshchaya' else e['j']))
    rep = {'kandidaty': [round(c, 4) for c, _ in kand], 'k': 1.0, 'primenen': False, 'pochemu': None}
    if not kand:
        rep['pochemu'] = 'нет сопоставленных цифр'
        return 1.0, rep
    kt = next((c for c, s in kand if s == 'obshchaya'), None)
    nuzhno = [e for e in cif if e.get('j') is not None and not _ok(e, M, OS, R)]
    if not nuzhno and (kt is None or abs(kt - 1) < float(R['k_min_sdvig'])):   # общая — по самому k (ответ 99: «общая +8 %» → k 1,039, хоть и в 10 %)
        rep['pochemu'] = 'все цифры человека уже сходятся с планом'
        return 1.0, rep
    kmed = statistics.median([c for c, _ in kand])
    komnat = {s for _, s in kand if s != 'obshchaya'}
    soglasny = all(abs(c / kmed - 1) <= float(R['k_dopusk']) + EPS for c, _ in kand)
    if soglasny and (tot is not None or len(komnat) >= int(R['k_min_komnat'])):
        k, rep['kak'] = kmed, 'медиана кандидатов'
    elif tot is not None:
        k, rep['kak'] = kt, 'только по общей (кандидаты разошлись больше %g %%)' % (100 * float(R['k_dopusk']))
    else:
        rep['pochemu'] = ('цифры у одной комнаты — это о комнате, не о всём плане' if soglasny else 'кандидаты разошлись, общей нет') + ' → шаг Б'
        return 1.0, rep
    if abs(k - 1) > float(R['k_predel']) + EPS:
        rep['pochemu'] = 'k = %.3f дальше %g %% от 1 — не применяем' % (k, 100 * float(R['k_predel']))
        return 1.0, rep
    if abs(k - 1) < float(R['k_min_sdvig']):
        rep['pochemu'] = 'k = %.4f почти 1 — план не трогаем' % k
        return 1.0, rep
    rep.update(k=round(k, 6), primenen=True)
    return k, rep


# ── шаг Б: сдвиг одной внутренней стены ─────────────────────────────────────────────────────────────────────

def _len(w) -> float:
    return math.hypot(w['to'][0] - w['from'][0], w['to'][1] - w['from'][1])


def sdvinut(lv: dict, ax: int, c: float, d: float, j: int, R: dict, ku: float) -> tuple:
    """Сдвиг прямой `coord[ax] = c` (в единицах плана) на d, начиная со стороны комнаты j. → (новый уровень, сведения) или Ne(причина).
    Цепочка — стены на этой прямой, касающиеся стены комнаты и друг друга (продолжают её без излома); в ней наружная — Ne('naruzhnaya')."""
    tol = float(R['na_pryamoj_m']) / ku
    oth = 1 - ax
    on = lambda p: isinstance(p, (list, tuple)) and len(p) >= 2 and abs(p[ax] - c) <= tol   # noqa: E731
    walls = lv.get('walls') or []
    naline = {i: tuple(sorted((w['from'][oth], w['to'][oth]))) for i, w in enumerate(walls)
              if on(w.get('from')) and on(w.get('to')) and abs(w['from'][oth] - w['to'][oth]) > tol}
    rp = lv['rooms'][j]['polygon']
    span = [tuple(sorted((rp[i][oth], rp[(i + 1) % len(rp)][oth]))) for i in range(len(rp)) if on(rp[i]) and on(rp[(i + 1) % len(rp)])]
    if not span:
        raise Ne('net_steny')
    e0, e1 = min(s[0] for s in span), max(s[1] for s in span)
    chain = {i for i, (s0, s1) in naline.items() if min(s1, e1) - max(s0, e0) > tol}
    if not chain:
        raise Ne('net_steny')
    a, b = min(naline[i][0] for i in chain), max(naline[i][1] for i in chain)
    grew = True
    while grew:
        grew = False
        for i, (s0, s1) in naline.items():
            if i not in chain and s1 >= a - tol and s0 <= b + tol:
                chain.add(i)
                a, b, grew = min(a, s0), max(b, s1), True
    if any(walls[i].get('kind') == 'exterior' for i in chain):
        raise Ne('naruzhnaya')
    dvig, storona, prolet = {}, {}, {}
    for ri, r in enumerate(lv.get('rooms') or []):
        pts = r.get('polygon') or []
        n = len(pts)
        if n < 3:
            continue
        for i in range(n):
            p, q = pts[i], pts[(i + 1) % n]
            if not (on(p) and on(q)):
                continue
            s0, s1 = sorted((p[oth], q[oth]))
            if min(s1, b) - max(s0, a) <= tol:
                continue
            if s0 < a - tol or s1 > b + tol:
                raise Ne('forma' if ri == j else 'sosed_forma')
            dvig.setdefault(ri, set()).update((i, (i + 1) % n))
            lo, hi = prolet.get(ri, (s0, s1))
            prolet[ri] = (min(lo, s0), max(hi, s1))
            if ri not in storona:
                pr = [0.0, 0.0]
                pr[ax], pr[oth] = c + 2 * tol, (s0 + s1) / 2.0
                storona[ri] = 1 if Polygon([tuple(x[:2]) for x in pts]).buffer(0).contains(Point(pr)) else -1
    if j not in dvig:
        raise Ne('net_steny')
    lv2 = copy.deepcopy(lv)
    for ri, idx in dvig.items():
        pg = lv2['rooms'][ri]['polygon']
        for i in idx:
            q = list(pg[i])
            q[ax] = q[ax] + d
            pg[i] = q
    sdvig = {}                                                  # индекс стены → (сдвиг начала, сдвиг конца) вдоль оси ax
    for i, w in enumerate(lv2.get('walls') or []):
        f, t = w.get('from'), w.get('to')
        if not (isinstance(f, list) and isinstance(t, list)):
            continue
        if i in chain:
            df = dt = d
        else:
            df = d if on(f) and a - tol <= f[oth] <= b + tol else 0.0
            dt = d if on(t) and a - tol <= t[oth] <= b + tol else 0.0
        if df or dt:
            L0 = _len(w)
            w['from'] = [f[0] + (df if ax == 0 else 0), f[1] + (df if ax == 1 else 0)] + list(f[2:])
            w['to'] = [t[0] + (dt if ax == 0 else 0), t[1] + (dt if ax == 1 else 0)] + list(t[2:])
            if i not in chain and _len(w) < 2 * tol:
                raise Ne('sosed_uzko')
            sdvig[w.get('id')] = (i in chain, df, L0, [f[0], f[1]], [t[0], t[1]])
    pmin = float(R['proyom_min_m']) / ku
    for o in lv2.get('openings') or []:
        s = sdvig.get(o.get('wall'))
        if not s or s[0]:
            continue                                            # проём на цепочке едет вместе со стеной (смещение вдоль стены прежнее)
        _, df, L0, f0, t0 = s
        w = next(x for x in lv2['walls'] if x.get('id') == o.get('wall'))
        ux, uy = (t0[0] - f0[0]) / L0, (t0[1] - f0[1]) / L0
        off, wid = _num(o.get('offset')), _num(o.get('width'))
        if off is None or wid is None:
            continue
        off -= (df if ax == 0 else 0) * ux + (df if ax == 1 else 0) * uy    # проём на примыкающей стене стоит на месте: начало стены сдвинулось
        L1, cut = _len(w), False
        if off < 0:
            wid, off, cut = wid + off, 0.0, True
        if off + wid > L1:
            wid, cut = L1 - off, True
        if cut and wid < pmin - EPS:
            raise Ne('proyom')
        o['offset'], o['width'] = round(off, 4), round(wid, 4)
    return lv2, {'cepochka': [walls[i].get('id') for i in sorted(chain)], 'a': a, 'b': b, 'storona': storona, 'prolet': prolet, 'j': j,
                 'dlina_m': (b - a) * ku}


def _tolshchina(lv: dict, ri: int, ax: int, prolet: tuple) -> float:
    """Толщина комнаты вдоль оси ax в полосе её отрезка на сдвигаемой прямой (в единицах плана)."""
    g = Polygon([tuple(p[:2]) for p in lv['rooms'][ri]['polygon']]).buffer(0)
    big = 1e9
    strip = box(prolet[0], -big, prolet[1], big) if ax == 1 else box(-big, prolet[0], big, prolet[1])   # полоса поперёк прямой: пролёт — по другой оси
    piece = g.intersection(strip)
    if piece.is_empty:
        return 0.0
    x0, y0, x1, y1 = piece.bounds
    return (x1 - x0) if ax == 0 else (y1 - y0)


def _s_urovnem(plan: dict, lv: dict) -> dict:
    p = dict(plan)
    p['levels'] = [lv] + list((plan.get('levels') or [])[1:])
    return p


def popytka(plan: dict, z: dict, cif: list, OS: dict, R: dict) -> tuple:
    """Одна правка шага Б: z = {'j', 'os': 'w'|'h', 'delta_m'}. Обе поперечные стены комнаты — варианты; годные — внутренние, сосед ≥ sosed_min,
    цифры человека соседа (за стеной) не хуже допуска. Из годных — где у соседа нет цифры человека, иначе где Δ — меньшая доля соседа.
    → (план, сведения) или Ne(причина)."""
    ku = UNIT[plan['units']]
    lv = _lv0(plan)
    j, ax = z['j'], (0 if z['os'] == 'w' else 1)
    pts = lv['rooms'][j]['polygon']
    lo, hi = min(p[ax] for p in pts), max(p[ax] for p in pts)
    M0 = izmereniya(plan, R)
    cif_r = {}
    for e in cif:
        if e.get('j') is not None:
            cif_r.setdefault(e['j'], []).append(e)
    varianty, prichiny = [], []
    for c, sgn in ((hi, 1), (lo, -1)):
        try:
            lv2, inf = sdvinut(lv, ax, c, sgn * z['delta_m'] / ku, j, R, ku)
            sj = inf['storona'][j]
            sosedi = [ri for ri, s in inf['storona'].items() if s != sj]
            vse = [ri for ri in inf['storona'] if ri != j]
            for ri in vse:
                if _tolshchina(lv2, ri, ax, inf['prolet'][ri]) * ku < float(R['sosed_min_m']) - EPS:
                    raise Ne('sosed_uzko')
            p2 = _s_urovnem(plan, lv2)
            M2 = izmereniya(p2, R)
            s_cif = False
            for ri in sosedi:
                for e in cif_r.get(ri, []):
                    s_cif = True
                    if not (_ok(e, M2, OS, R) or _dev(e, M2, OS) <= _dev(e, M0, OS) + 1e-6):
                        raise Ne('sosed_cifra')
            dolya = max([abs(z['delta_m']) / max(_tolshchina(lv, ri, ax, inf['prolet'][ri]) * ku, 1e-6) for ri in sosedi] or [0.0])
            varianty.append((s_cif, dolya, p2, inf))
        except Ne as e:
            prichiny.append(e.kod)
    if not varianty:
        raise Ne('naruzhnaya' if all(p == 'naruzhnaya' for p in prichiny) else next(p for p in prichiny if p != 'naruzhnaya'))
    s_cif, dolya, p2, inf = min(varianty, key=lambda v: (v[0], v[1]))
    return p2, inf


def _nalozhenie(plan: dict) -> float:
    ku = UNIT[plan['units']]
    gs = []
    for r in _lv0(plan).get('rooms') or []:
        pg = r.get('polygon') or []
        if len(pg) >= 3:
            g = Polygon([(p[0] * ku, p[1] * ku) for p in pg])
            gs.append(g if g.is_valid else g.buffer(0))
    return sum(gs[i].intersection(gs[k]).area for i in range(len(gs)) for k in range(i + 1, len(gs)))


def _valid(plan: dict) -> list:
    return [len(r.get('polygon') or []) >= 3 and Polygon([tuple(p[:2]) for p in r['polygon']]).is_valid for r in _lv0(plan).get('rooms') or []]


def _proyomy_ok(plan: dict) -> dict:
    walls = {w.get('id'): w for w in _lv0(plan).get('walls') or [] if isinstance(w.get('from'), list) and isinstance(w.get('to'), list)}
    out = {}
    for i, o in enumerate(_lv0(plan).get('openings') or []):
        w, off, wid = walls.get(o.get('wall')), _num(o.get('offset')), _num(o.get('width'))
        out[i] = bool(w) and off is not None and wid is not None and off >= -1e-6 and off + wid <= _len(w) + 1e-6
    return out


def _summa(plan: dict) -> float:
    ku = UNIT[plan['units']]
    return sum(Polygon([(p[0] * ku, p[1] * ku) for p in r['polygon']]).buffer(0).area for r in _lv0(plan).get('rooms') or [] if len(r.get('polygon') or []) >= 3)


def proverka(pre: dict, post: dict, cif: list, OS: dict, R: dict, prim: set, ok_do: set, dopusk_summy: float) -> str | None:
    """Проверка п.4 после правки шага Б. pre — план до шага Б. → None или словами, что сломалось."""
    v0, v1 = _valid(pre), _valid(post)
    if any(a and not b for a, b in zip(v0, v1)):
        return 'контур комнаты стал самопересекающимся'
    if _nalozhenie(post) > _nalozhenie(pre) + float(R['nalozhenie_m2']):
        return 'контуры комнат налезли друг на друга'
    p0, p1 = _proyomy_ok(pre), _proyomy_ok(post)
    if any(p0.get(i) and not p1.get(i) for i in p0):
        return 'проём сошёл со своей стены'
    M0, M1 = izmereniya(pre, R), izmereniya(post, R)
    for n, e in enumerate(cif):
        if e.get('j') is None and e['stroka'] != 'obshchaya':
            continue
        if e['stroka'] == 'obshchaya':
            if not (_ok(e, M1, OS, R) or _dev(e, M1, OS) <= _dev(e, M0, OS) + 1e-6):
                return 'общая площадь человека разошлась сильнее'
        elif (n in prim or n in ok_do) and not _ok(e, M1, OS, R):
            return 'цифра человека «%s» %s %s вышла из допуска' % (e['nazvanie'], e['pole'], _fm(e['znach']))
    if abs(_summa(post) - _summa(pre)) > dopusk_summy + float(R['summa_zapas_m2']):
        return 'сумма площадей изменилась больше, чем требуют сдвиги'
    return None


# ── главное ─────────────────────────────────────────────────────────────────────────────────────────────────

def primenit(plan: dict, komnaty: dict | None, l6: dict | None = None, fit: dict | None = None, R: dict | None = None, sheet_px=None) -> tuple:
    """plan-clean (после правил) + таблица комнат + ответ labels6-try + fit.json → (план, fit, журнал). Правок нет / выключено / не уложилось
    ничего — тот же объект `plan` и тот же `fit`. Входы не меняются."""
    R = R or rules()
    zh = {'versiya': 1, 'pravila': rules_ver(), 'k': 1.0, 'shag_a': None, 'shag_b': None, 'pravki': [], 'komnaty': {}, 'obshchaya': None,
          'flagi': [], 'pochemu': None}
    if not R.get('enabled'):
        zh['pochemu'] = 'выключено (enabled=false)'
        return plan, fit, zh
    cif = cifry_cheloveka(komnaty)
    if not cif:
        zh['pochemu'] = 'правок человека нет'
        return plan, fit, zh
    T, TE = R['teksty'], R.get('teksty_en') or R['teksty']
    rows = {r.get('nomer'): r for r in (komnaty or {}).get('stroki') or [] if isinstance(r, dict)}
    if l6:                                                      # точка подписи строки — из ответа читателя, если в таблице её нет
        kom = copy.deepcopy(komnaty)
        l6r = [r for r in l6.get('rooms') or [] if isinstance(r, dict)]
        for r in kom.get('stroki') or []:
            if isinstance(r, dict) and r.get('pt') is None and isinstance(r.get('nomer'), int) and r['nomer'] < len(l6r) and not r.get('iz_teksta'):
                r['pt'] = l6r[r['nomer']].get('pt')
        komnaty = kom
    if sheet_px is None and isinstance(fit, dict) and fit.get('sheet_px'):
        sheet_px = tuple(fit['sheet_px'])
    ku = UNIT.get(plan.get('units'))
    if ku is None or not any(len(r.get('polygon') or []) >= 3 for r in _lv0(plan).get('rooms') or []):
        for e in cif:
            zh['pravki'].append({**e, 'status': 'ne_ulozhilos', 'prichina': 'ne_nashli', 'tekst': None})
        zh['pochemu'] = 'в плане нет комнат или единицы неизвестны'
        zh['flagi'] = ['ruki_ne_ulozhilos']
        return plan, fit, zh
    M = izmereniya(plan, R)
    sop, _sv = sopostavit(komnaty, plan, M, R, fit=fit, sheet_px=sheet_px)
    po_nomeram = 'sverennye' in _sv                             # номера комнат: без сверенной пары — «номер не сошёлся», а не «не нашли»
    if po_nomeram:
        zh['nomera'] = {'itog': _sv.get('itog'), 'privyazka': _sv.get('privyazka'), 'raskhozhdeniya': [r['tekst'] for r in _sv.get('raskhozhdeniya') or []]}
    OS = {}
    for e in cif:
        if e['stroka'] != 'obshchaya':
            jj = sop.get(e['stroka'])
            e['j'], e['privyazka'] = (jj[0], jj[1]) if jj else (None, None)
            if jj is None and po_nomeram:
                e['net_pary'] = 'ne_sverena'
            if e['j'] is not None and e['j'] not in OS:
                OS[e['j']] = osi(rows.get(e['stroka']) or {}, e['j'], M)
    for e in cif:                                               # «было на плане» — до любых правок
        e['bylo'] = _znach_plana(e, M, OS) if (e.get('j') is not None or e['stroka'] == 'obshchaya') else None
    ok_do = {n for n, e in enumerate(cif) if e['bylo'] is not None and _ok(e, M, OS, R)}

    # шаг А
    k, zh['shag_a'] = shag_a(cif, M, OS, R)
    plan_a, fit_a = plan, fit
    if zh['shag_a']['primenen']:
        plan_a = masshtab(plan, k)
        if isinstance(fit, dict) and _num(fit.get('scale_px_per_unit_cm')):
            fit_a = dict(fit, scale_px_per_unit_cm=round(float(fit['scale_px_per_unit_cm']) / k, 6))
        zh['k'] = round(k, 6)
    Ma = izmereniya(plan_a, R)
    status = {}
    for n, e in enumerate(cif):
        if e['bylo'] is None:
            status[n] = ('ne_ulozhilos', e.get('net_pary') or 'ne_nashli', None)
        elif _ok(e, Ma, OS, R):
            status[n] = ('sovpalo', None, None) if (n in ok_do and not zh['shag_a']['primenen']) else ('primeneno', None, 'A')

    # шаг Б
    zadachi = []
    for n, e in enumerate(cif):
        if n in status or e['stroka'] == 'obshchaya':
            continue
        j = e['j']
        if e['pole'] != 'ploshchad':
            zadachi.append({'n': [n], 'j': j, 'os': OS[j][e['pole']], 'delta_m': e['znach'] - Ma[j][OS[j][e['pole']]]})
        elif not any(x.get('j') == j and x['pole'] != 'ploshchad' and m not in status for m, x in enumerate(cif)):
            zadachi.append({'n': [n], 'j': j, 'os': None, 'ploshchad': e['znach']})
    plan_b = plan_a
    prim, primeneno_b, otkat = set(), [], None
    dopusk_summy = 0.0
    for z in sorted(zadachi, key=lambda z: abs(z.get('delta_m') or 0.0)):
        n0 = z['n'][0]
        try:
            Mb = izmereniya(plan_b, R)
            j = z['j']
            if not Mb[j]['rect']:
                raise Ne('forma')
            if z['os'] is None:                                 # площадь без стороны: та ось, где стену можно сдвинуть; обе — бо́льшая сторона
                vars_ = []
                for os_ in sorted(('w', 'h'), key=lambda o: -Mb[j][o]):
                    other = 'h' if os_ == 'w' else 'w'
                    zz = dict(z, os=os_, delta_m=z['ploshchad'] / max(Mb[j][other], 1e-6) - Mb[j][os_])
                    try:
                        vars_.append((zz, popytka(plan_b, dict(zz, _proba=True), cif, OS, R) if _v_predele(zz, Mb, R) else _ne('slishkom_mnogo')))
                    except Ne as ex:
                        vars_.append((zz, ex))
                good = [(zz, v) for zz, v in vars_ if not isinstance(v, Ne)]
                if not good:
                    ks = [v.kod for _, v in vars_]
                    raise Ne('naruzhnaya' if all(x == 'naruzhnaya' for x in ks) else next(x for x in ks if x != 'naruzhnaya'))
                z, (p2, inf) = good[0]
            else:
                if _ok(cif[n0], Mb, OS, R):                     # сошлась от сдвига соседней правки — своя стена не нужна
                    prim.add(n0)
                    primeneno_b.append({'n': n0, 'j': j, 'os': z['os'], 'delta_m': 0.0, 'cepochka': []})
                    continue
                z = dict(z, delta_m=cif[n0]['znach'] - Mb[j][z['os']])   # от плана после прежних сдвигов
                if not _v_predele(z, Mb, R):
                    raise Ne('slishkom_mnogo')
                p2, inf = popytka(plan_b, z, cif, OS, R)
            dop = dopusk_summy + abs(z['delta_m']) * inf['dlina_m']
            bad = proverka(plan_a, p2, cif, OS, R, prim | {n0}, ok_do, dop)
            if bad:
                otkat = {'pravka': n0, 'chto': bad}
                break
            plan_b, dopusk_summy = p2, dop
            prim.add(n0)
            primeneno_b.append({'n': n0, 'j': z['j'], 'os': z['os'], 'delta_m': round(z['delta_m'], 4), 'cepochka': inf['cepochka']})
        except Ne as ex:
            status[n0] = ('ne_ulozhilos', ex.kod, None)
    if otkat:
        plan_b = plan_a
        for p in primeneno_b:
            status[p['n']] = ('ne_ulozhilos', 'otkat', None)
        for z in zadachi:
            status.setdefault(z['n'][0], ('ne_ulozhilos', 'otkat', None))
        primeneno_b = []
    else:
        for p in primeneno_b:
            status[p['n']] = ('primeneno', None, 'B')
    zh['shag_b'] = {'sdvigi': primeneno_b, 'otkat': otkat}
    Mf = izmereniya(plan_b, R)
    for n, e in enumerate(cif):                                 # что не было своей задачей (площадь при правленых сторонах) — по итоговому плану
        if n not in status:
            status[n] = ('primeneno', None, 'B') if _ok(e, Mf, OS, R) else ('ne_ulozhilos', 'protivorechie', None)

    # журнал и пометки комнат
    for n, e in enumerate(cif):
        st, why, shag = status[n]
        txt = txt_en = None                                     # то же по-английски — `teksty_en` (Э4 и тур при EN, совет 107 § 1)
        if st == 'ne_ulozhilos':
            txt = T['ne_ulozhilos'].format(znach='%s %s' % (_fm(e['znach']), _ed(e['pole'])), prichina=T['prichiny'].get(why, why))
            txt_en = TE['ne_ulozhilos'].format(znach='%s %s' % (_fm(e['znach'], True), _ed(e['pole'], True)), prichina=TE['prichiny'].get(why, why))
        elif st == 'primeneno' and shag == 'B' and e['bylo'] is not None:
            txt = T['primeneno'].format(bylo='%s %s' % (_fm(e['bylo']), _ed(e['pole'])))
            txt_en = TE['primeneno'].format(bylo='%s %s' % (_fm(e['bylo'], True), _ed(e['pole'], True)))
        stalo = _znach_plana(e, Mf, OS) if e['bylo'] is not None else None
        zh['pravki'].append({'stroka': e['stroka'], 'pole': e['pole'], 'znach': e['znach'], 'src': e['src'], 'nazvanie': e['nazvanie'],
                             'komnata': e.get('j'), 'privyazka': e.get('privyazka'), 'bylo': None if e['bylo'] is None else round(e['bylo'], 3),
                             'stalo': None if stalo is None else round(stalo, 3), 'status': st, 'shag': shag, 'prichina': why, 'tekst': txt,
                             'tekst_en': txt_en})
    for p in zh['pravki']:
        if p['stroka'] == 'obshchaya':
            zh['obshchaya'] = {k2: p[k2] for k2 in ('znach', 'bylo', 'stalo', 'status', 'prichina')}
            if p['status'] == 'ne_ulozhilos':
                p['prichina'] = p['prichina'] if p['prichina'] != 'protivorechie' else 'obshchaya'
                zh['obshchaya']['prichina'] = p['prichina']
            continue
        j = p['komnata']
        if j is None or p['status'] == 'sovpalo':
            continue
        kk = zh['komnaty'].setdefault(str(j), {'status': p['status'], 'bylo': p['bylo'], 'pole': p['pole'], 'tekst': None, 'tekst_en': None,
                                               'shag': p['shag']})
        if p['status'] == 'ne_ulozhilos' and kk['status'] != 'ne_ulozhilos':
            kk.update(status='ne_ulozhilos', bylo=p['bylo'], pole=p['pole'], tekst=None, tekst_en=None, shag=None)
        if p['tekst'] and p['status'] == kk['status']:
            kk['tekst'] = _skleit(kk['tekst'], p['tekst'])
            kk['tekst_en'] = _skleit(kk.get('tekst_en'), p.get('tekst_en'))
    # правка без комнаты плана (не нашли / номер не сверен) — пометки у комнаты нет, поэтому отдельным списком: Э4 и тур пишут её строкой
    # с именем строки таблицы (`result.ruki_bez_komnaty`, try_etazhi.ruki_v_result); иначе человек не узнал бы, что его цифру не взяли
    zh['bez_komnaty'] = [{'stroka': p['stroka'], 'nazvanie': p['nazvanie'], 'prichina': p['prichina'], 'tekst': p['tekst'], 'tekst_en': p['tekst_en']}
                         for p in zh['pravki'] if p['stroka'] != 'obshchaya' and p['komnata'] is None and p['tekst']]
    st_all = [p['status'] for p in zh['pravki']]
    if 'primeneno' in st_all:
        zh['flagi'].append('ruki_primeneno')
    if 'ne_ulozhilos' in st_all:
        zh['flagi'].append('ruki_ne_ulozhilos')
    if zh['shag_a']['primenen']:
        zh['flagi'].append('scale_po_cheloveku')
    # площадь комнаты, которую человек назвал и которая уложена, — его число (переходник берёт заявленную площадь в areaM2)
    vyhod = plan_b
    zayav = [(e['j'], e['znach']) for n, e in enumerate(cif) if e['pole'] == 'ploshchad' and e['stroka'] != 'obshchaya' and status[n][0] == 'primeneno'
             and status[n][2] is not None]
    if zayav:
        vyhod = copy.deepcopy(plan_b)
        for j, v in zayav:
            vyhod['levels'][0]['rooms'][j]['area'] = round(v / (ku * ku), 4)
    if vyhod is plan_a and not zh['shag_a']['primenen']:
        return plan, fit, zh
    return vyhod, fit_a, zh


def _v_predele(z: dict, Mb: dict, R: dict) -> bool:
    side = Mb[z['j']][z['os']]
    return abs(z['delta_m']) <= max(float(R['sdvig_m']), float(R['sdvig_dolya']) * side) + EPS


def _ne(kod: str):
    raise Ne(kod)


# ── сверка С5 после правок ──────────────────────────────────────────────────────────────────────────────────

def sverka_komnat(komnaty: dict, plan: dict, fit: dict | None = None, zh: dict | None = None, R: dict | None = None, sheet_px=None) -> tuple:
    """Таблица ↔ план ПОСЛЕ правок (`try_sverka.sverit`, пороги С5) → (sverka.json, {j: {'tekst', 'pometki'}}). Пометка у комнаты — расхождение
    с листом сверх порога С5, кроме цифр человека из журнала правок (уложенная — сошлась, не уложенная — у неё своя жёлтая пометка)."""
    R = R or rules()
    if sheet_px is None and isinstance(fit, dict) and fit.get('sheet_px'):
        sheet_px = tuple(fit['sheet_px'])
    sv = TS.sverit(komnaty, _ided(plan), sheet_px=sheet_px, fit=fit)
    chel = {(p['stroka'], p['pole']) for p in (zh or {}).get('pravki') or []}
    T, TE = R['teksty'], R.get('teksty_en') or R['teksty']
    out = {}
    for pm in sv.get('pometki') or []:
        pole = pm.get('pole') if pm.get('vid') == 'storona' else 'ploshchad'
        kid = str(pm.get('komnata_plana') or '')
        if (pm.get('nomer'), pole) in chel or not kid.startswith('#') or '.' in kid:
            continue
        j = int(kid[1:])
        klyuch = 'sverka_storona' if pm.get('vid') == 'storona' else 'sverka_ploshchad'
        t = T[klyuch].format(tablica=_fm(pm['tablica']), vektor=_fm(pm['vektor']))
        t_en = TE[klyuch].format(tablica=_fm(pm['tablica'], True), vektor=_fm(pm['vektor'], True))
        kk = out.setdefault(j, {'tekst': None, 'tekst_en': None, 'pometki': []})
        kk['pometki'].append({'vid': pm.get('vid'), 'pole': pole, 'nomer': pm.get('nomer'), 'tablica': pm['tablica'], 'vektor': pm['vektor'], 'src': pm.get('src')})
        kk['tekst'], kk['tekst_en'] = _skleit(kk['tekst'], t), _skleit(kk['tekst_en'], t_en)
    return sv, out


# ── CLI ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _json(p):
    return json.loads(Path(p).read_text(encoding='utf-8')) if p else None


def _card_dir(*a, **kw):
    """папка прогона для карточки RUN.json = папка выходного плана (--out)"""
    argv = a[0] if a and a[0] is not None else sys.argv[1:]
    for i, x in enumerate(argv):
        if x == '--out' and i + 1 < len(argv):
            return str(Path(argv[i + 1]).resolve().parent)
        if x.startswith('--out='):
            return str(Path(x[6:]).resolve().parent)
    return '.'


@carded(_card_dir)
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Цифры человека из таблицы комнат /try → в вектор плана (шаг А — k, шаг Б — сдвиг стены)')
    ap.add_argument('--plan', required=True, help='plan-clean.json после правил')
    ap.add_argument('--komnaty', required=True, help='komnaty.json фазы build (клетки src ruki/person)')
    ap.add_argument('--labels6', help='labels6-try.json (точки подписей строк, если в таблице их нет)')
    ap.add_argument('--fit', help='overlay/fit.json')
    ap.add_argument('--sheet-px', nargs=2, type=float, metavar=('W', 'H'))
    ap.add_argument('--out', required=True, help='plan-ruki.json')
    ap.add_argument('--fit-out', help='fit-ruki.json')
    ap.add_argument('--zhurnal', help='ruki.json')
    ap.add_argument('--sverka', help='sverka.json (сверка С5 после правок)')
    a = ap.parse_args(argv)
    plan, fit = _json(a.plan), _json(a.fit)
    kom = _json(a.komnaty)
    sp = tuple(a.sheet_px) if a.sheet_px else None
    plan2, fit2, zh = primenit(plan, kom, _json(a.labels6), fit, sheet_px=sp)
    if plan2 is plan:
        shutil.copyfile(a.plan, a.out)                          # без правок — побайтно прежний план
    else:
        Path(a.out).write_text(json.dumps(plan2, ensure_ascii=False), encoding='utf-8')
    if a.fit_out and a.fit:
        if fit2 is fit:
            shutil.copyfile(a.fit, a.fit_out)
        else:
            Path(a.fit_out).write_text(json.dumps(fit2, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    if a.sverka:
        sv, _marks = sverka_komnat(kom, plan2, fit2, zh, sheet_px=sp)
        Path(a.sverka).write_text(json.dumps(sv, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    if a.zhurnal:
        Path(a.zhurnal).write_text(json.dumps(zh, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    st = [p['status'] for p in zh['pravki']]
    print('правок человека %d: применено %d, не уложилось %d, совпало %d · k %.4f · сдвигов стен %d%s' % (
        len(st), st.count('primeneno'), st.count('ne_ulozhilos'), st.count('sovpalo'), zh['k'], len((zh.get('shag_b') or {}).get('sdvigi') or []),
        ' · откат шага Б: ' + zh['shag_b']['otkat']['chto'] if (zh.get('shag_b') or {}).get('otkat') else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
