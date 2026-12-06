"""Защита подтяжки «хуже не станет» (T-20261205-30; совет 260 § 3; владелец TG 3596: «если наша правка делает стену хуже — чтобы такого не было»).

Подтяжка (`podtyazhka.py` + `plastilin.py`) двигает стены нового плана к линиям листа. Здесь — РЕШЕНИЕ «принять ли подтяжку», поверх её результата:
  вход  — план ДО подтяжки, план ПОСЛЕ, картинка листа и привязка (fit);
  выход — итоговый план и журнал по каждой стене.
Правила (пороги — `rules/podtyazhka_posle.json`, числами, не в коде):
  1. Стена, которая после подтяжки стала косой к своей исходной (угол > ugol_max_grad), остаётся как нарисовано.
  2. Стена, у которой доля оси на чернилах листа упала (после < до − ne_huzhe), остаётся как нарисовано.
  3. Стыки двигаются вместе: у оставленной стены соседи (концы у неё или на ней) идут в старый узел — контур не рвётся; соседа, ставшего косым или худшим от этого, тоже
     оставляем как было (цепочка до устойчивого состояния).
  4. Итог целиком проверяют ОБЩИМИ проверками `zamena.proverki(было=ДО, стало=ПОСЛЕ)` (не копия правил: функция приходит извне или из `zamena`), целостностью (`celostnost.proverit`:
     число находок каждого вида не больше, чем у ДО — в первую очередь `kontur_ne_zamknut`), долей на линии по плану (не меньше, чем у ДО) и, если дана, мерой В3 (`v3`: не меньше). Хоть что-то
     не прошло — весь план как ДО. Проверка, не прошедшая уже у ДО, нового отказа не даёт (не хуже, чем было).
  5. (T-20261206-07, совет 265; ключ `zashchita_po_stenam`, ВЫКЛ) Мера САЙТА по каждой стене: стена, сдвинутая подтяжкой (> dvig_min_cm), которая в `walls.csv` замера сайта (тот же полный путь,
     та же данная привязка, k0 = план ДО, k1 = итог правил 1–3) стала хуже — класс «на линии» → иной, ранг класса ниже или доля на чернилах упала больше ne_huzhe, — возвращается в ДО со
     стыками (правило 3), мера считается заново; до `zamery_max` замеров (ограничение по времени, не по качеству), не сошлось — весь лист ДО. Мера листа целиком (ниже) остаётся последним рубежом.
     Журнал по стене: класс и доля k0/k1/итог, откатана ли и почему; число замеров и секунды — `zamery`. Сторож `soshli_posle` (итог сайта против k1 по стенам) только пишет, ничего не откатывает.
  Асимметрии «хорошие не трогаем» нет: подтяжка лечит именно хорошие-с-огрехами.
Любой сбой проверки (нет `zamena`, исключение) — план как ДО (отказ при сомнении). Включает ключ `podtyazhka_novogo` в try-vtoroj-prohod.json (умолчание false), подключение — `try_podtyazhka_novogo.py`.
Код чистый (без сети и записи на диск); тяжёлое — только `ink_dt` листа, его можно передать готовым (`dt`)."""
from __future__ import annotations

import copy
import csv
import json
import math
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'rules' / 'podtyazhka_posle.json'
M_NA_CM = {'m': 100.0, 'cm': 1.0, 'mm': 0.1}
CELY_PLAN = 'celyj_plan_kak_do'


def load_rules(path: Path | None = None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))




# --- геометрия плана --------------------------------------------------------------------------------------------------
def _k_cm(plan: dict) -> float:
    return M_NA_CM.get(plan.get('units', 'cm'), 1.0)


def _steny(plan: dict) -> list:
    return [w for lv in plan.get('levels') or [] for w in lv.get('walls') or []]


def _po_id(plan: dict) -> dict:
    return {str(w['id']): w for w in _steny(plan)}


def _proemy(plan: dict) -> dict:
    out: dict = {}
    for lv in plan.get('levels') or []:
        for o in lv.get('openings') or []:
            out.setdefault(str(o.get('wall')), []).append(o)
    return out


def _dist_tochka_otrezok(p, a, b) -> float:
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def ugol_grad(a: dict, b: dict) -> float:
    """угол между двумя стенами как прямыми, 0…90°."""
    a0 = math.atan2(a['to'][1] - a['from'][1], a['to'][0] - a['from'][0])
    a1 = math.atan2(b['to'][1] - b['from'][1], b['to'][0] - b['from'][0])
    d = abs(math.degrees(a1 - a0)) % 180.0
    return min(d, 180.0 - d)


def dvig_cm(a: dict, b: dict, k: float) -> float:
    return max(math.hypot(b[e][0] - a[e][0], b[e][1] - a[e][1]) for e in ('from', 'to')) * k


# --- доля на линии ------------------------------------------------------------------------------------------------------
def dolya_steny(dt, w: dict, proemy: list, k: float, topx, s: float, rules: dict):
    """доля оси стены на чернилах листа (None — мало точек). Допуск — tol_px плюс полтолщины стены в px (у стены двойной линией чернил на оси нет); проёмы не считаются."""
    from podtyazhka import share  # noqa: PLC0415
    P = topx([[w['from'][0] * k, w['from'][1] * k], [w['to'][0] * k, w['to'][1] * k]])
    L = math.hypot(w['to'][0] - w['from'][0], w['to'][1] - w['from'][1])
    skip = []
    for o in proemy or []:
        if L > 0:
            skip.append((max(0.0, float(o['offset']) / L - 0.03), min(1.0, (float(o['offset']) + float(o['width'])) / L + 0.03)))
    tol = float(rules['tol_px']) + float(w.get('thickness') or 0.0) * k * s / 2.0
    return share(dt, P[0], P[1], tol, skip)


def dolya_plana(plan: dict, dt, fit: dict, rules: dict, proemy_po_id: dict):
    """доля на линии по плану: средняя по стенам, вес — длина (px); None — нечего считать."""
    import tolshchina as TL  # noqa: PLC0415
    topx, s = TL.to_px_fn(fit)
    k = _k_cm(plan)
    num = den = 0.0
    for w in _steny(plan):
        d = dolya_steny(dt, w, proemy_po_id.get(str(w['id'])), k, topx, s, rules)
        if d is None:
            continue
        L = math.hypot(w['to'][0] - w['from'][0], w['to'][1] - w['from'][1]) * k * s
        num += d * L
        den += L
    return (num / den) if den > 0 else None


# --- сборка плана с учётом откатов ------------------------------------------------------------------------------------------
def _sobrat(plan_do: dict, plan_posle: dict, otkat: set, k: float, snap_cm: float, proj_cm: float = 0.0) -> dict:
    """план ПОСЛЕ, где стены из `otkat` — как были, а концы остальных, лежащие у (на) такой стене в плане ДО, идут в старое место (стык не рвётся); Т-стык на одной такой стене —
    проекция конца ПОСЛЕ на неё (если не дальше proj_cm от старого места)."""
    w_do = _po_id(plan_do)
    plan_posle_w = _po_id(plan_posle)
    rej = [(w_do[i]['from'], w_do[i]['to']) for i in otkat]
    itog = copy.deepcopy(plan_posle)
    for w in _steny(itog):
        i = str(w['id'])
        o = w_do[i]
        if i in otkat:
            w['from'], w['to'] = list(o['from']), list(o['to'])
            continue
        for e in ('from', 'to'):
            blizko = [(a, b) for a, b in rej if _dist_tochka_otrezok(o[e], a, b) * k <= snap_cm]
            if not blizko:
                continue
            w[e] = list(o[e])                                       # конец был у (на) возвращённой стены — по умолчанию в старое место
            if len(blizko) == 1 and proj_cm > 0:                    # Т-стык на ОДНОЙ возвращённой стене: конец остаётся на ней, где поставила подтяжка (проекция), если уехал не дальше proj_cm
                a, b = (np.array(v, float) for v in blizko[0])
                ab = b - a
                L2 = float(ab @ ab)
                v_uglu = min(math.hypot(*(np.array(o[e], float) - a)), math.hypot(*(np.array(o[e], float) - b))) * k <= snap_cm     # угол (конец к концу) — только в старый узел, иначе узел разъедется
                if L2 > 0 and not v_uglu:
                    t = max(0.0, min(1.0, float((np.array(plan_posle_w[i][e], float) - a) @ ab) / L2))
                    q = a + t * ab
                    if math.hypot(*(q - np.array(o[e], float))) * k <= proj_cm:
                        w[e] = [round(float(q[0]), 6), round(float(q[1]), 6)]
    return itog


def _komnaty_za_stenami(itog: dict, plan_posle: dict, k: float, radius_cm: float) -> None:
    """комнаты (углы контуров) идут за итоговыми стенами: подтяжка вела их вместе со стенами ПОСЛЕ; у возвращённых стен концы другие — вершина комнаты смещается на средневзвешенную (1/d²)
    поправку «итог − после» концов стен в радиусе radius_cm (концы без поправки держат вершину на месте). Меняет `itog` на месте."""
    ends_src, ends_dlt = [], []
    w_po = _po_id(plan_posle)
    for i, w in _po_id(itog).items():
        for e in ('from', 'to'):
            ends_src.append([w_po[i][e][0] * k, w_po[i][e][1] * k])
            ends_dlt.append([(w[e][0] - w_po[i][e][0]) * k, (w[e][1] - w_po[i][e][1]) * k])
    if not ends_src or not any(abs(v) > 1e-9 for d in ends_dlt for v in d):
        return
    S, Dl = np.array(ends_src, float), np.array(ends_dlt, float)
    for lv in itog.get('levels') or []:
        for r in lv.get('rooms') or []:
            if not r.get('polygon'):
                continue
            nov = []
            for p in r['polygon']:
                q = np.array([float(p[0]) * k, float(p[1]) * k])
                d = np.hypot(*(S - q).T)
                m = d <= radius_cm
                if not m.any():
                    nov.append([p[0], p[1]])
                    continue
                w = 1.0 / (d[m] + 1.0) ** 2
                dq = (Dl[m] * w[:, None]).sum(0) / w.sum()
                nov.append([round(float(p[0]) + float(dq[0]) / k, 4), round(float(p[1]) + float(dq[1]) / k, 4)])
            r['polygon'] = nov


def _otkaz(plan_do: dict, prichina: str, zh: dict) -> tuple:
    zh.update({'reshenie': 'otkat', 'prichina': prichina, 'vernuto_vse': True})
    if zh.get('mera'):
        zh['mera'] = {'do': zh['mera']['do'], 'posle': zh['mera']['do'], 'kandidat': zh['mera']['posle']}
    return copy.deepcopy(plan_do), zh


def mera_plana(plan: dict, dt, fit: dict, rules: dict, proemy_po_id: dict) -> dict:
    """«своя мерка» плана для решения о замене (звать до `reshit`): доля оси на чернилах по плану (вес — длина) и число стен, у которых доля ≥ na_linii_porog (старая мерка «на линии»)."""
    import tolshchina as TL  # noqa: PLC0415
    topx, s = TL.to_px_fn(fit)
    k = _k_cm(plan)
    ds = [dolya_steny(dt, w, proemy_po_id.get(str(w['id'])), k, topx, s, rules) for w in _steny(plan)]
    ok = [d for d in ds if d is not None]
    return {'dolya_plana': None if not ok else round(float(dolya_plana(plan, dt, fit, rules, proemy_po_id) or 0.0), 4), 'sten': len(ds), 'sten_s_meroj': len(ok),
            'sten_na_linii': sum(1 for d in ok if d >= float(rules['na_linii_porog']))}


def _celostnost_chisla(plan: dict, celostnost) -> dict:
    res: dict = {}
    for r in celostnost(plan) or []:
        res[r['kod']] = res.get(r['kod'], 0) + int(r.get('n', 1))
    return res


def _mera_sajta_huzhe(plan_do: dict, itog: dict, mera_sajta, mera_sajta_do, rules: dict, zh: dict):
    """финальная защита мерой сайта: → текст причины отката или None. `mera_sajta(plan)` → {'status', 'na_linii'} (мера /try: overlay_status.measure + status_of); ДО берётся из `mera_sajta_do`
    (если замер уже есть) или считается той же функцией. Хуже = статус ниже по `status_rang` ИЛИ «на линии» ниже, чем ДО, больше чем на `mera_sajta_dopusk` (по умолчанию 0 — любое падение). Непонятный статус / нет числа — отказ при сомнении."""
    rang = rules['status_rang']
    m0 = mera_sajta_do if mera_sajta_do is not None else mera_sajta(plan_do)
    m1 = mera_sajta(itog)
    zh['mera_sajta'] = {'do': m0, 'posle': m1}
    if all(isinstance(m, dict) and 'na_linii_syroe' in m for m in (m0, m1)):      # T-14: рядом со числом решения — сырое, по граням и «покрыто» до/после (тень: решает сырое, пока ключ mera_po_granyam ВЫКЛ)
        ch = {nm: [m0.get(kl), m1.get(kl)] for nm, kl in (('syroe', 'na_linii_syroe'), ('po_granyam', 'na_linii_po_granyam'), ('pokryto', 'pokryto'))}
        p0, p1 = ch['po_granyam']
        ch['reshaet'] = 'по граням' if rules.get('mera_po_granyam') is True else 'сырое'
        ch['ten_po_granyam_huzhe'] = None if p0 is None or p1 is None else bool(rang.get(m1.get('status'), 0) < rang.get(m0.get('status'), 0) or p1 < p0 - float(rules['mera_sajta_dopusk']) - 1e-9)
        zh['mera_sajta_chisla'] = ch
    for m in (m0, m1):
        if not isinstance(m, dict) or m.get('status') not in rang or m.get('na_linii') is None:
            return 'мера сайта непонятна (%s) — отказ при сомнении' % (m,)
    r0, r1 = rang[m0['status']], rang[m1['status']]
    if r1 < r0:
        return 'мера сайта: статус хуже — «%s» → «%s»' % (m0['status'], m1['status'])
    n0, n1 = float(m0['na_linii']), float(m1['na_linii'])
    if n1 < n0 - float(rules['mera_sajta_dopusk']) - 1e-9:                          # допуск 0: любое падение «на линии» против ДО — откат (1e-9 — только от шума float)
        return 'мера сайта: на линии ниже, чем до: %.3f → %.3f' % (n0, n1)
    return None


# --- мера сайта по стенам (T-20261206-07) --------------------------------------------------------------------------------
def steny_sajta(walls_csv) -> dict:
    """`walls.csv` замера сайта → {id стены: [класс, доля на чернилах | None, между_гранями | None]} (строки без длины — не стены, как у сборки и `zamena.steny_csv`). Нет файла — {}.
    Третье — доля `между_гранями` (стена между двух граней одной полосы: чернила с обеих сторон оси; T-20261206-14, совет 266), пусто — стена мерилась по чернилам под осью."""
    p = Path(walls_csv)
    if not p.is_file():
        return {}
    out: dict = {}

    def chislo(x):
        try:
            return float(x) if x not in (None, '') else None
        except ValueError:
            return None
    with p.open(encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if not r.get('длина_px'):
                continue
            out[str(r['стена'])] = [r.get('класс') or '', chislo(r.get('доля_на_чернилах')), chislo(r.get('между_гранями'))]
    return out


def stena_huzhe(a, b, rules: dict) -> str | None:
    """Стена `a` = [класс, доля, между_гранями] в k0, `b` — в k1 (третьего может не быть) → текст «хуже в мере сайта» или None. (а) «на линии» → иной класс; ранг класса ниже — главный признак;
    (б) доля упала больше ne_huzhe — если включена `stena_dolya_po_sajtu` И стена мерилась ОДНИМ способом в обоих замерах (T-20261206-14, совет 266): `между_гранями` пусто в обоих — доли под осью,
    заполнено в обоих — сравниваются доли «между гранями». Перешла «с грани на середину» или обратно (пусто в одном, заполнено в другом) — только класс: иначе переход 1,0 → 0,92 даёт ложное «хуже»."""
    na, rang = rules['klass_na_linii'], rules['klass_rang']
    c0, d0, c1, d1 = a[0], a[1], b[0], b[1]
    if c0 == na and c1 != na:
        return 'класс «%s» → «%s»' % (c0, c1)
    if rang.get(c1, 0) < rang.get(c0, 0):
        return 'класс «%s» → «%s» (ранг ниже)' % (c0, c1)
    g0, g1 = (a[2] if len(a) > 2 else None), (b[2] if len(b) > 2 else None)
    if rules.get('stena_dolya_po_sajtu') is True:
        if rules.get('mera_po_granyam') is True:                 # по граням (решает ТОЛЬКО при включённом ключе, тень до глаза директора): способ замера должен быть одним
            if (g0 is None) != (g1 is None):
                return None
            nm, x0, x1 = ('доля между гранями', g0, g1) if g0 is not None else ('доля на чернилах', d0, d1)
        else:
            nm, x0, x1 = 'доля на чернилах', d0, d1                # как до T-14
        if x0 is not None and x1 is not None and x1 < x0 - float(rules['ne_huzhe']) - 1e-9:
            return '%s %.2f → %.2f' % (nm, x0, x1)
    return None


def _steny_huzhe(w_do: dict, itog: dict, otkat, k: float, s0: dict, s1: dict, rules: dict) -> dict:
    """Сдвинутые подтяжкой (не возвращённые) стены итога, ставшие хуже в мере сайта k0 → k1: {id: причина}. Стена без замера в k0 или k1 — не сравнивается (её id идёт в журнал отдельно)."""
    dmin = float(rules['dvig_min_cm'])
    out: dict = {}
    for i, w in _po_id(itog).items():
        if i in otkat or dvig_cm(w_do[i], w, k) < dmin:
            continue
        a, b = s0.get(i), s1.get(i)
        if a is None or b is None:
            continue
        why = stena_huzhe(a, b, rules)
        if why:
            out[i] = 'мера сайта: ' + why
    return out


def soshli_posle(steny_k1: dict, steny_itog: dict, rules: dict) -> list:
    """Сторож (T-20261206-07 п. 4; БЕЗ отката): стена «на линии» в замере сразу после подтяжки (k1) и не «на линии» в итоге сайта — её увёл поздний шаг (поиск формы, правки, окна, сборка).
    → [{'id', 'k1': [класс, доля], 'itog': [класс, доля]}] по общим id; строка в журнал — материал для следующей задачи, подтяжку за это не откатывать."""
    na = rules['klass_na_linii']
    return [{'id': i, 'k1': list(a), 'itog': list(steny_itog[i])} for i, a in steny_k1.items() if a[0] == na and i in steny_itog and steny_itog[i][0] != na]


def mera_sajta_iz_komandy(komanda: list, list_png: str, rabota: str):
    """готовая `mera_sajta` для вызова во втором проходе: план пишется в `rabota`, запускается `komanda + [план.json, лист.png, папка]`; последняя строка stdout — JSON {'status', 'na_linii', …}
    (пример команды — T-20261205-30/mera_one.py: overlay_status.measure + status_of, как cep29.mera_lista). Код возврата ≠ 0 — исключение (→ откат «сбой»)."""
    import itertools  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415
    schet = itertools.count(1)
    rab = Path(rabota)

    def mera(plan: dict) -> dict:
        n = next(schet)
        rab.mkdir(parents=True, exist_ok=True)
        pj = rab / ('plan-%d.json' % n)
        pj.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
        r = subprocess.run(list(komanda) + [str(pj), str(list_png), str(rab / ('m-%d' % n))], capture_output=True, text=True, timeout=1500)
        if r.returncode:
            raise RuntimeError('мера сайта упала: ' + (r.stderr or r.stdout)[-300:])
        return json.loads(r.stdout.strip().splitlines()[-1])
    return mera


def podtyanut_posle(plan_do: dict, plan_posle: dict, g, fit: dict, rules: dict | None = None, *, dt=None, proverki=None, celostnost=None, v3=None, mera_sajta=None, mera_sajta_do=None) -> tuple:
    """→ (итоговый план, журнал). `proverki(star, nov, fit_star, fit_nov)` → [{'imya', 'proshla', 'podrobno'}] — по умолчанию `zamena.proverki`; `celostnost(plan)` → [{'kod', 'n'}] — по умолчанию
    `celostnost.proverit`; `dt` — готовое расстояние до чернил листа (иначе `podtyazhka.ink_dt(g)`); `v3(plan)` → число (больше — лучше), необязательно;
    `mera_sajta(plan)` → {'status', 'na_linii'} — финальная защита мерой сайта (см. `_mera_sajta_huzhe`), `mera_sajta_do` — готовый замер ДО (экономит один запуск)."""
    rules = rules or load_rules()
    zh: dict = {'reshenie': 'prinyato', 'prichina': '', 'steny': [], 'vernuto': 0, 'krugov': 0, 'vernuto_vse': False}
    try:
        w_do, w_po = _po_id(plan_do), _po_id(plan_posle)
        if set(w_do) != set(w_po):
            return _otkaz(plan_do, 'набор стен до и после разошёлся (%d / %d)' % (len(w_do), len(w_po)), zh)
        k = _k_cm(plan_do)
        if _k_cm(plan_posle) != k:
            return _otkaz(plan_do, 'единицы плана до и после разные', zh)
        import tolshchina as TL  # noqa: PLC0415
        topx, s = TL.to_px_fn(fit)
        if dt is None:
            from podtyazhka import ink_dt  # noqa: PLC0415
            dt = ink_dt(g)
        pr = _proemy(plan_do)
        dmin, ugol_max, ne_huzhe, snap = float(rules['dvig_min_cm']), float(rules['ugol_max_grad']), float(rules['ne_huzhe']), float(rules['snap_cm'])
        sb = {i: dolya_steny(dt, w, pr.get(i), k, topx, s, rules) for i, w in w_do.items()}
        otkat: dict = {}

        def ustoyat():
            """правила 1–3 до устойчивого состояния от текущего набора `otkat` (дополняется на месте) → (итог без комнат, число кругов) | (None, кругов): не устоялось."""
            for krug in range(1, len(w_do) + 2):
                it = _sobrat(plan_do, plan_posle, set(otkat), k, snap, float(rules['tstyk_proekciya_cm']))
                novye = {}
                for i, w in _po_id(it).items():
                    if i in otkat or dvig_cm(w_do[i], w, k) < dmin:
                        continue
                    ug, pri = ugol_grad(w_do[i], w), []
                    if ug > ugol_max:
                        pri.append('угол %.1f° > %.1f°' % (ug, ugol_max))
                    sa = dolya_steny(dt, w, pr.get(i), k, topx, s, rules)
                    if sa is not None and sb[i] is not None and sa < sb[i] - ne_huzhe:
                        pri.append('доля на линии хуже: %.0f → %.0f %%' % (100 * sb[i], 100 * sa))
                    if pri:
                        novye[i] = ('; '.join(pri) + ('' if krug == 1 else ' (после отката соседа, круг %d)' % krug))
                if not novye:
                    return it, krug
                otkat.update(novye)
            return None, krug

        def s_komnatami(it: dict) -> dict:
            """итог с комнатами за стенами (если что-то возвращено) — ровно тот план, который мерит сайт и который уйдёт в выход."""
            c = copy.deepcopy(it)
            if otkat:
                _komnaty_za_stenami(c, plan_posle, k, float(rules['komnaty_radius_cm']))
            return c
        itog, krug = ustoyat()
        if itog is None:
            return _otkaz(plan_do, 'откаты не устоялись', zh)
        zh['krugov'] = krug
        itog = s_komnatami(itog)
        sajt: list = []                                    # замеры сайта по стенам: [k0, k1, …] — {id: [класс, доля]}
        m0_sajta = mera_sajta_do
        po_sajtu: set = set()                              # стены, возвращённые правилом 5
        if rules.get('zashchita_po_stenam') is True and mera_sajta is not None and any(dvig_cm(w_do[i], w, k) >= 1e-6 for i, w in _po_id(itog).items()):
            zamery_max = int(rules['zamery_max'])
            t_z = time.perf_counter()
            if m0_sajta is None:
                m0_sajta = mera_sajta(plan_do)
            if not isinstance(m0_sajta, dict) or not m0_sajta.get('steny'):
                raise RuntimeError('мера сайта не дала стены (walls.csv) — защита по стенам не посчиталась')
            sajt.append(m0_sajta['steny'])
            n_zamerov = 0
            while True:
                m1 = mera_sajta(itog)
                n_zamerov += 1
                if not isinstance(m1, dict) or not m1.get('steny'):
                    raise RuntimeError('мера сайта не дала стены (walls.csv) — защита по стенам не посчиталась')
                sajt.append(m1['steny'])
                huzhe = _steny_huzhe(w_do, itog, set(otkat), k, sajt[0], sajt[-1], rules)
                if not huzhe:
                    break
                if n_zamerov >= zamery_max:
                    zh['zamery'] = {'n': n_zamerov, 'sek': round(time.perf_counter() - t_z, 1), 'max': zamery_max}
                    return _otkaz(plan_do, 'правило 5 (мера сайта по стенам): не сошлось за %d замеров, хуже: %s' % (n_zamerov, ', '.join(sorted(huzhe))), zh)
                otkat.update(huzhe)
                po_sajtu.update(huzhe)
                itog, krug = ustoyat()
                if itog is None:
                    return _otkaz(plan_do, 'откаты не устоялись (правило 5)', zh)
                zh['krugov'] = krug
                itog = s_komnatami(itog)
                if all(dvig_cm(w_do[i], w, k) < 1e-6 for i, w in _po_id(itog).items()):
                    sajt.append(sajt[0])                   # всё возвращено — нечего мерить: итог = ДО, его мера = k0
                    break
            zh['zamery'] = {'n': n_zamerov, 'sek': round(time.perf_counter() - t_z, 1), 'max': zamery_max}
        # журнал по стенам: что двигалось, что принято и что оставлено (+ мера сайта по стене: k0 / k1 — первый замер итога правил 1–3 / итог — последний замер)
        for i, w in _po_id(itog).items():
            d = dvig_cm(w_do[i], w_po[i], k)
            if d < dmin and i not in otkat:
                continue
            e = {'id': i, 'dvig_cm': round(d, 1), 'ugol': round(ugol_grad(w_do[i], w_po[i]), 2), 'dolya_do': None if sb[i] is None else round(sb[i], 3),
                 'itog': 'vernuta' if i in otkat else 'prinyata', 'prichina': otkat.get(i, '')}
            if sajt:
                e['sajt'] = {nm: sajt[j].get(i) for nm, j in (('k0', 0), ('k1', 1), ('itog', len(sajt) - 1))}
                e['pravilo5'] = i in po_sajtu
                s0_, si_ = sajt[0].get(i), sajt[-1].get(i)
                if s0_ is not None and si_ is not None:        # тень T-14: что сказало бы правило 5 «по граням» (решает то, что в `pravilo5`/`prichina`)
                    e['ten_po_granyam'] = stena_huzhe(s0_, si_, dict(rules, mera_po_granyam=True))
            zh['steny'].append(e)
        zh['vernuto'] = len(otkat)
        zh['vernuto_po_sajtu'] = len(po_sajtu)
        if all(dvig_cm(w_do[i], w, k) < 1e-6 for i, w in _po_id(itog).items()):
            m0 = mera_plana(plan_do, dt, fit, rules, pr)
            zh.update({'reshenie': 'bez_izmenenij', 'prichina': 'подтяжка ничего не сдвинула или всё возвращено', 'mera': {'do': m0, 'posle': m0}})
            return itog, zh
        m0, m1 = mera_plana(plan_do, dt, fit, rules, pr), mera_plana(itog, dt, fit, rules, pr)
        zh['mera'] = {'do': m0, 'posle': m1}     # своя мерка до/после — для решения о замене (подтяжку звать ДО reshit); при отказе «после» = «до», кандидат — в 'kandidat'
        # общие проверки итога: ДО против ИТОГА, не хуже, чем было
        if proverki is None:
            import zamena  # noqa: PLC0415  (T-20261205-28; нет модуля — отказ при сомнении)
            proverki = zamena.proverki
        if celostnost is None:
            import celostnost as _cel  # noqa: PLC0415
            celostnost = _cel.proverit
        bylo = {p['imya']: p['proshla'] for p in proverki(plan_do, plan_do, fit, fit)}
        stalo = proverki(plan_do, itog, fit, fit)
        zh['proverki'] = [dict(p, bylo_proshla=bylo.get(p['imya'])) for p in stalo]
        huzhe = [p['imya'] for p in stalo if not p['proshla'] and bylo.get(p['imya'], True)]
        if huzhe:
            return _otkaz(plan_do, 'общие проверки: не прошла после подтяжки — ' + ', '.join(huzhe), zh)
        c0, c1 = _celostnost_chisla(plan_do, celostnost), _celostnost_chisla(itog, celostnost)
        zh['celostnost'] = {'do': c0, 'posle': c1}
        huzhe = [kod for kod, n in c1.items() if n > c0.get(kod, 0)]
        if huzhe:
            return _otkaz(plan_do, 'целостность хуже: ' + ', '.join(huzhe), zh)
        d0, d1 = dolya_plana(plan_do, dt, fit, rules, pr), dolya_plana(itog, dt, fit, rules, pr)
        zh['dolya_plana'] = {'do': None if d0 is None else round(d0, 4), 'posle': None if d1 is None else round(d1, 4)}
        if d0 is not None and d1 is not None and d1 < d0 - float(rules['dolya_plana_dopusk']):
            return _otkaz(plan_do, 'доля на линии по плану упала: %.1f → %.1f %%' % (100 * d0, 100 * d1), zh)
        if v3 is not None:
            v0, v1 = v3(plan_do), v3(itog)
            zh['v3'] = {'do': v0, 'posle': v1}
            if v1 < v0:
                return _otkaz(plan_do, 'мера В3 упала: %s → %s' % (v0, v1), zh)
        if mera_sajta is not None:                 # ФИНАЛЬНАЯ защита мерой сайта (та же мера, что видит /try): статус хуже или «на линии» ниже, чем ДО, — весь план как ДО, без частичного
            otkaz = _mera_sajta_huzhe(plan_do, itog, mera_sajta, m0_sajta, rules, zh)
            if otkaz:
                return _otkaz(plan_do, otkaz, zh)
        zh['reshenie'] = 'chastichno' if otkat else 'prinyato'
        zh['prichina'] = ('принято, %d стен оставлено как нарисовано' % len(otkat)) if otkat else 'принято целиком'
        if po_sajtu:
            zh['prichina'] += ' (из них %d — правило 5, мера сайта по стене)' % len(po_sajtu)
        return itog, zh
    except Exception as e:  # noqa: BLE001  — любой сбой проверки: план как ДО, причина в журнале
        return _otkaz(plan_do, 'сбой %s: %s' % (type(e).__name__, e), zh)
