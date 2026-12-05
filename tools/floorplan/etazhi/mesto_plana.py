"""Стоит ли план на своём месте листа — мерка для допуска места (план `try-mesto-plana-01` Ш0/Ш1; совет 193; T-20261204-19).

ЗАЧЕМ. Статус «легло» черновика считал стену внутри толстой залитой полосы «не на линии»: из 79 глазом верных 16 получали «мимо» (прогон 100). Здесь та же мерка снимка
(`overlay_po_poisku.kolonka`: привязка задана, без подгонки) и тот же порог из `overlay_status_config.json`, но стена между двух граней одной полосы (`между_гранями` в walls.csv)
засчитывается целиком. Замер на 94 листах: верных принято 63 → 73, неверных принято 5 из 15 (больше не стало).
Второе: после принятого поиска формы у привязки оставался остаток СТАРОГО положения, и «весь план мимо листа» срабатывал по нему — `fit_s_ostatkom` считает его на том листе, где план теперь.

Правки T-20261204-35 (совет 193 § 4): «покрыто» — только по стеноподобным чернилам внутри области чертежа (`stenovye_chernila`; мебель не в знаменателе);
бледный лист — чернила по местному контрасту (`blednyj`; за выключателем `MESTO_BLEDNYJ=1`, по умолчанию ВЫКЛ — совет 211: берёт шум бумаги и 3D-картинки, на 94 листах сработал на 32);
обычная маска пуста — «измерить нельзя», никакая копия не судит; стена в одну линию не «по внешней грани».
Мерить на плане ДО местных правок стен (после общего преобразования) — у всех листов одинаково: иначе правка стен подгоняет статус под себя.
Модуль ничего не включает и не меняет: решение «стены не двигать» принимает место вызова под своим выключателем."""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
KOLONKA = HERE.parent / 'overlay_po_poisku.py'
SHAG_CM = 5.0                                               # точка каждые 5 см стены — как у подгонки vetka_fit
RAZRYV_CM = 50.0        # область чертежа: куски стен, между которыми ≤ 2 × это (дверной проём ~1 м), — один ком
BLEDNYJ_VKL = os.environ.get('MESTO_BLEDNYJ') == '1'   # ВЫКЛЮЧАТЕЛЬ правила «бледный лист»; по умолчанию ВЫКЛ
BLEDNYJ_DOLYA = 0.5     # лист бледный: обычная маска берёт меньше этой доли стеноподобных чернил местной
M_NA_CM = {'m': 100.0, 'cm': 1.0, 'mm': 0.1}


def _krug(d_px: float) -> np.ndarray:
    import cv2
    d = max(1, int(round(d_px))) | 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))


def _tolshchina(w: dict, k: float) -> float:
    """толщина стены, см — как у `overlay_status._zone` / `vetka_fit.segs_of`."""
    return float(w['thickness']) * k if w.get('thickness') else {'exterior': 30.0, 'partition': 8.0}.get(w.get('kind'), 12.0)


def stenovye_chernila(plan: dict, g: np.ndarray, ink: np.ndarray, s: float) -> np.ndarray:
    """чернила `ink` картинки `g`, лежащие на стеноподобных кусках внутри области чертежа; s — px/см. От ПОЛОЖЕНИЯ плана не зависит (из плана берутся только толщины стен).
    Стеноподобное — как у независимого судьи: закрытие по толщине стены (полая стена из двух линий — полоса), открытие убирает тонкое (контур мебели, размерные),
    из этого — прямые куски ≥ 0,6 м. Крупные тёмные пятна толще самой толстой стены (PAIR_EXT_CM) выброшены заранее; ищутся по самой картинке: в маске чернил сплошное пятно —
    это толстая «рамка» по его краю (середина сошла за бумагу), и она прошла бы за стену. Область чертежа — самый большой ком таких кусков."""
    import cv2

    import podtyazhka as PT
    import sudya_nezavisimyj as SN
    vf, R = PT._vf(), SN.load_rules()
    k = M_NA_CM.get(plan.get('units', 'cm'), 1.0)
    steny = [w for lv in plan.get('levels', []) for w in lv.get('walls', [])]
    pusto = np.zeros(ink.shape, bool)
    if not steny or not ink.any():
        return pusto
    tolshchiny = {float(np.median([_tolshchina(w, k) for w in steny if (w.get('kind') == 'exterior') is vn]))
                  for vn in (True, False) if any((w.get('kind') == 'exterior') is vn for w in steny)}
    svet = vf.temnoe_pole(g)[0]
    porog = min(float(cv2.threshold(svet, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]), 150.0)     # тёмное — как у `vetka_fit.ink_mask`
    pyatna = cv2.morphologyEx((svet < porog).astype(np.uint8), cv2.MORPH_OPEN, _krug(vf.PAIR_EXT_CM * s))
    ink = ink & ~cv2.dilate(pyatna, np.ones((3, 3), np.uint8)).astype(bool)
    m8 = ink.astype(np.uint8)
    maska = np.zeros(ink.shape, np.uint8)
    for t in sorted(tolshchiny):
        kz = SN.kz_dlya(max(t * s, R['tolshchina_min_px']), R)
        od = max(2, int(round(R['otkrytie_k_tolshchiny'] * kz)))
        polosa = cv2.morphologyEx(m8, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kz, kz)))
        maska |= cv2.morphologyEx(polosa, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (od, od)))
    kuski = SN.dlinnye(maska.astype(bool), s, R)
    if not kuski.any():
        return pusto
    slito = cv2.dilate(kuski.astype(np.uint8), _krug(2 * RAZRYV_CM * s))
    _n, lab = cv2.connectedComponents(slito, connectivity=8)
    ves = np.bincount(lab[kuski], minlength=lab.max() + 1)
    ves[0] = 0
    oblast = lab == int(ves.argmax())
    ryadom = cv2.dilate(kuski.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    return ink & ryadom & oblast


def blednyj(plan: dict, g: np.ndarray, s: float) -> bool:
    """бледный лист: обычная маска чернил теряет больше половины стеноподобных чернил, видных по местному контрасту."""
    import podtyazhka as PT
    vf = PT._vf()
    mestnye = stenovye_chernila(plan, g, vf.ink_local(g), s)
    n = int(mestnye.sum())
    return n >= vf.EMPTY_INK_PX and int((vf.ink_mask(g) & mestnye).sum()) < BLEDNYJ_DOLYA * n


def pokrytie_po_stenam(plan: dict, g: np.ndarray, ink: np.ndarray, fit: dict, zone_margin_cm: float) -> tuple[float, float] | None:
    """(покрыто, покрыто в зоне квартиры) по стеноподобным чернилам: доля их под полосами стен плана (полоса и зона — как у `overlay_status._zone`).
    Стеноподобных чернил меньше EMPTY_INK_PX — None (измерить нельзя)."""
    import cv2

    import podtyazhka as PT
    import tolshchina as TL
    vf = PT._vf()
    topx, s = TL.to_px_fn(fit)
    steny = stenovye_chernila(plan, g, ink, s)
    if int(steny.sum()) < vf.EMPTY_INK_PX:
        return None
    k = M_NA_CM.get(plan.get('units', 'cm'), 1.0)
    polosy = np.zeros(ink.shape, np.uint8)
    zona = np.zeros(ink.shape, np.uint8)
    for lv in plan.get('levels', []):
        for r in lv.get('rooms', []):
            cv2.fillPoly(zona, [np.rint(topx(np.asarray(r['polygon'], float) * k)).astype(np.int32)], 1)
        for w in lv.get('walls', []):
            a, b = np.rint(topx(np.array([w['from'], w['to']], float) * k)).astype(int)
            cv2.line(polosy, tuple(int(v) for v in a), tuple(int(v) for v in b), 1, int(2 * (0.5 * _tolshchina(w, k) * s + vf.TOL_MIN) + 1))
    pod = steny & polosy.astype(bool)
    vsego = float(pod.sum() / steny.sum())
    if not zona.any():
        return vsego, vsego
    mg = int(round(zone_margin_cm * s))
    if mg > 0:
        zona = cv2.dilate(zona, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * mg + 1, 2 * mg + 1)))
    v_zone = steny & zona.astype(bool)
    return vsego, float((v_zone & polosy.astype(bool)).sum() / max(int(v_zone.sum()), 1))


def fit_s_ostatkom(plan: dict, g: np.ndarray, fit: dict) -> dict:
    """копия `fit` с `residual_median_px` и `residual_mean_px_capped`, посчитанными по плану на листе `g` (как их считает vetka_fit: все стены, точка каждые 5 см,
    расстояние до чернил, средняя — с усечением CAP). Доля на чернилах не трогается. Нет масштаба, стен или чернил — привязка как есть."""
    if 'scale_px_per_unit_cm' not in fit:
        return fit
    import podtyazhka as PT
    import tolshchina as TL
    topx, _s = TL.to_px_fn(fit)
    vf = PT._vf()
    ink = vf.ink_mask(g)
    if int(ink.sum()) < vf.EMPTY_INK_PX:
        return fit
    dt = PT.ink_dt(g)
    k = {'m': 100.0, 'cm': 1.0, 'mm': 0.1}.get(plan.get('units', 'cm'), 1.0)
    tochki = []
    for lv in plan.get('levels', []):
        for w in lv.get('walls', []):
            a, b = np.asarray(w['from'], float) * k, np.asarray(w['to'], float) * k
            n = max(2, int(float(np.hypot(*(b - a))) / SHAG_CM) + 1)
            tochki.append(a + (b - a) * np.linspace(0, 1, n)[:, None])
    if not tochki:
        return fit
    P = np.asarray(topx(np.concatenate(tochki)), float)
    H, W = dt.shape
    xi, yi = np.rint(P[:, 0]).astype(int), np.rint(P[:, 1]).astype(int)
    vnutri = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
    d = np.full(len(P), float(vf.CAP))
    d[vnutri] = dt[yi[vnutri], xi[vnutri]]                  # медиана — без усечения для точек на листе, как в vetka_fit
    return dict(fit, residual_median_px=round(float(np.median(d)), 2), residual_mean_px_capped=round(float(np.minimum(d, vf.CAP).mean()), 2))


def na_vypryamlennyj(fun, q, shagov: int = 60, dopusk_px: float = 0.05):
    """точка px ИСХОДНОГО листа → px выправленного: обратное к `fun` (выправленный → исходный), численно (Ньютон). Не сошлось — None."""
    q = np.asarray(q, float).reshape(1, 2)
    p = q.copy()
    for _ in range(shagov):
        r = np.asarray(fun(p), float) - q
        if not np.isfinite(r).all():
            return None
        if np.abs(r).max() < dopusk_px:
            return p[0]
        J = np.stack([(np.asarray(fun(p + e), float) - np.asarray(fun(p - e), float)) / 2.0 for e in (np.array([1.0, 0.0]), np.array([0.0, 1.0]))], axis=2)
        try:
            p = p - np.linalg.solve(J, r[:, :, None])[:, :, 0]
        except np.linalg.LinAlgError:
            return None
    return None


def podpisi_na_vypryamlennyj(stroki, fun, wh0, wh2):
    """копии записей с точкой `pt` в сетке 0–1000 (подписи читателя, строки и номера таблицы): точка исходного листа → та же точка выправленного, в той же сетке.
    Точка не переносится (обратное не сошлось) — `pt` убирается: «нет точки» лучше точки с чужого места. Записи без точки — как есть; не список — как есть."""
    if not isinstance(stroki, list):
        return stroki
    out = []
    for s in stroki:
        pt = s.get('pt') if isinstance(s, dict) else None
        if not (isinstance(pt, (list, tuple)) and len(pt) == 2):
            out.append(s)
            continue
        q = na_vypryamlennyj(fun, [float(pt[0]) * wh0[0] / 1000.0, float(pt[1]) * wh0[1] / 1000.0])
        out.append(dict(s, pt=None if q is None else [float(q[0]) * 1000.0 / wh2[0], float(q[1]) * 1000.0 / wh2[1]]))
    return out


def tablica_na_vypryamlennyj(kom: dict, fun, wh0, wh2) -> dict:
    """копия `komnaty.json` с точками строк и номеров на выправленном листе (для сверки имён по найденному положению); остальное как есть."""
    out = dict(kom, stroki=podpisi_na_vypryamlennyj(kom.get('stroki'), fun, wh0, wh2))
    if isinstance(kom.get('nomera'), dict):
        out['nomera'] = dict(kom['nomera'], nomera=podpisi_na_vypryamlennyj(kom['nomera'].get('nomera'), fun, wh0, wh2))
    return out


def dolya_po_granyam(walls_csv: Path) -> float | None:
    """доля длины стен «на линиях», где стена между двух граней полосы засчитана целиком. Нет файла или длин — None."""
    try:
        rows = [r for r in csv.DictReader(Path(walls_csv).open(encoding='utf-8')) if r.get('длина_px')]
        L = sum(float(r['длина_px']) for r in rows)
        if L <= 0:
            return None
        return sum(float(r['длина_px']) * (1.0 if r.get('между_гранями') else float(r['доля_на_чернилах'])) for r in rows) / L
    except (OSError, ValueError, KeyError):
        return None


def leglo(on: float, pokryto: float, pokryto_v_zone: float, cfg: dict) -> bool:
    """то же правило «легло», что `overlay_status.column` (с ослаблением по зоне квартиры), для подставленной доли «на линиях»."""
    def po(zona: bool) -> bool:
        if zona:
            return on >= cfg['on_line_zone_min'] and pokryto_v_zone >= cfg['covered_zone_min']
        return on >= cfg['on_line_min'] and pokryto >= cfg['covered_min']
    return po(bool(cfg.get('use_zone_for_status'))) or bool(cfg.get('zone_rescue') and po(True))


def mesto_po_granyam(plan: dict, sheet, fit: dict, snap_dir, out_dir, py: str | None = None, timeout_s: float = 900) -> dict:
    """план `plan` (до правок стен) на листе-картинке `sheet` с привязкой `fit` → {'est': True легло | False мимо | None измерить нельзя, 'prichina', 'na_linii',
    'po_granyam', 'pokryto', 'pokryto_v_zone' (по стеноподобным чернилам — по ним и решение), 'pokryto_vse', 'pokryto_v_zone_vse' (по всем чернилам, как раньше),
    'blednyj' (None — не решалось: выключатель ВЫКЛ или лист не дошёл до этого)}. Пишет только в `out_dir` (своя папка, не opus/overlay). Исключений не бросает."""
    net = {'est': None, 'prichina': None, 'na_linii': None, 'po_granyam': None, 'pokryto': None, 'pokryto_v_zone': None, 'pokryto_vse': None, 'pokryto_v_zone_vse': None, 'blednyj': None}
    try:
        if 'scale_px_per_unit_cm' not in fit:
            return dict(net, prichina='измерить нельзя: у привязки нет масштаба')
        import podtyazhka as PT
        vf = PT._vf()
        g = vf.load_gray(str(sheet))
        ink = vf.ink_mask(g)
        if int(ink.sum()) < vf.EMPTY_INK_PX:                # решает ИСХОДНЫЙ лист: пусто на нём — копия по местному контрасту не судит (урок 067)
            return dict(net, prichina='измерить нельзя: чернил не найдено')
        pale = blednyj(plan, g, float(fit['scale_px_per_unit_cm'])) if BLEDNYJ_VKL else None
        net = dict(net, blednyj=pale)
        if pale:
            ink = vf.ink_local(g)
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / 'walls.csv').unlink(missing_ok=True)         # прошлый замер в этой же папке не должен сойти за новый
        pp, fp = out / 'plan-vhod.json', out / 'privyazka.json'
        pp.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
        fp.write_text(json.dumps(fit, ensure_ascii=False, default=float), encoding='utf-8')
        r = subprocess.run([py or sys.executable, '-B', '-I', str(KOLONKA), '--snap', str(snap_dir), '--plan', str(pp), '--sheet', str(sheet),
                            '--out', str(out), '--fit', str(fp)] + (['--mestnyj'] if pale else []), capture_output=True, text=True, timeout=timeout_s)
        if r.returncode != 0:
            return dict(net, prichina='измерить нельзя: сбой замера rc=%d %s' % (r.returncode, (r.stderr or r.stdout)[-200:].replace('\n', ' ')))
        kol = json.loads(r.stdout.strip().splitlines()[-1])
        if kol.get('на_линии') is None:
            return dict(net, prichina='измерить нельзя: %s' % (kol.get('причина') or kol.get('overlay_status')))
        res = dict(net, na_linii=kol['на_линии'], pokryto_vse=kol['покрыто'], pokryto_v_zone_vse=kol['покрыто_в_зоне'])
        on = dolya_po_granyam(out / 'walls.csv')
        if on is None:
            return dict(res, prichina='измерить нельзя: нет таблицы стен')
        res['po_granyam'] = round(on, 3)
        cfg = json.loads((Path(snap_dir) / 'overlay_status_config.json').read_text(encoding='utf-8'))
        pok = pokrytie_po_stenam(plan, g, ink, fit, float(cfg['zone_margin_cm']))
        if pok is None:
            return dict(res, prichina='измерить нельзя: стеноподобных чернил не найдено')
        res.update(pokryto=round(pok[0], 3), pokryto_v_zone=round(pok[1], 3))
        est = leglo(on, res['pokryto'], res['pokryto_v_zone'], cfg)
        return dict(res, est=est, prichina=None if est else 'мимо: на линиях %.2f (по граням), покрыто %.2f, в зоне квартиры %.2f' % (on, res['pokryto'], res['pokryto_v_zone']))
    except Exception as e:  # noqa: BLE001 — замер не должен ронять сборку тура: «измерить нельзя»
        if type(e).__name__ == 'TolkoSalad':           # отказ сторожа пачки в дочернем процессе — не «шаг не вышел»
            raise
        return dict(net, prichina='измерить нельзя: %s: %s' % (type(e).__name__, str(e)[:160]))


def naruzhnyj_kontur(plan: dict, px_na_cm: float = 0.5, shag_cm: float = SHAG_CM, zapas_cm: float = 15.0, zakryt_cm: float = 40.0):
    """точки по стенам наружного контура плана (см) и направление наружу: [(x, y)], [(nx, ny)]. «Наружу» — та сторона стены, откуда есть выход за план
    (заливка силуэта стен снаружи); стены, у которых обе стороны внутри или обе снаружи, не берутся. От листа и привязки не зависит."""
    import cv2
    k = {'m': 100.0, 'cm': 1.0, 'mm': 0.1}.get(plan.get('units', 'cm'), 1.0)
    W = [(np.asarray(w['from'], float) * k, np.asarray(w['to'], float) * k, float(w.get('thickness') or 12.0) * k) for lv in plan.get('levels', []) for w in lv.get('walls', [])]
    if not W:
        return np.zeros((0, 2)), np.zeros((0, 2))
    xy = np.array([p for a, b, _t in W for p in (a, b)])
    pole = zakryt_cm + zapas_cm + max(t for _a, _b, t in W) + 20.0
    x0 = xy.min(0) - pole
    razm = np.ceil((xy.max(0) + pole - x0) * px_na_cm).astype(int) + 1
    m = np.zeros((razm[1], razm[0]), np.uint8)
    for a, b, t in W:
        cv2.line(m, tuple(np.rint((a - x0) * px_na_cm).astype(int)), tuple(np.rint((b - x0) * px_na_cm).astype(int)), 1, max(1, int(round(t * px_na_cm))))
    j = max(3, int(round(zakryt_cm * px_na_cm)) | 1)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((j, j), np.uint8))
    n_, lab = cv2.connectedComponents((m == 0).astype(np.uint8), connectivity=4)
    snaruzhi = lab == lab[0, 0]

    def vne(p):
        x, y = np.rint((p - x0) * px_na_cm).astype(int)
        return not (0 <= x < razm[0] and 0 <= y < razm[1]) or bool(snaruzhi[y, x])
    tochki, naruzhu = [], []
    for a, b, t in W:
        L = float(np.hypot(*(b - a)))
        if L <= 0:
            continue
        nrm = np.array([-(b - a)[1], (b - a)[0]]) / L
        for u in np.linspace(0, 1, max(2, int(L / shag_cm) + 1)):
            p = a + (b - a) * u
            plus, minus = vne(p + nrm * (t / 2 + zapas_cm)), vne(p - nrm * (t / 2 + zapas_cm))
            if plus != minus:
                tochki.append(p)
                naruzhu.append(nrm if plus else -nrm)
    return np.array(tochki).reshape(-1, 2), np.array(naruzhu).reshape(-1, 2)


def po_vneshney_grani(plan: dict, ink: np.ndarray, fun_cm, dolya_storony_min: float = 0.10) -> dict:
    """лёг ли наружный контур плана на ВНЕШНИЙ край толстой стены листа (совет 200; та же пара граней, что «между_гранями» в walls.csv: постоянные vetka_fit).
    fun_cm: точки плана (см) → px листа; ink — маска чернил этого листа. Точка «по внешней»: ось на чернилах, дальше наружу в пределах толщины наружной стены чернил
    нет, а внутрь есть (вторая грань). Сторона (лево / право / верх / низ листа) «по внешней», если таких точек ≥ PAIR_MIN_SHARE; план «по внешней» — хоть одна сторона
    длиной ≥ `dolya_storony_min` контура. Стена в одну линию не помечается: у точек «по внешней» вторая грань внутрь должна идти на ОДНОМ расстоянии (± tol) у ≥ PAIR_MIN_SHARE из них
    (разрозненное внутри — мебель, поперечные стены — не грань). → {'po_vneshney': bool | None (контура нет), 'storony': {сторона: доля}, 'vtoraya': {сторона: доля}}."""
    import cv2

    import podtyazhka as PT
    vf = PT._vf()
    P, N = naruzhnyj_kontur(plan)
    if not len(P):
        return {'po_vneshney': None, 'storony': {}, 'vtoraya': {}}
    q = np.asarray(fun_cm(P), float)
    u = np.asarray(fun_cm(P + N * 10.0), float) - q
    dl = np.hypot(u[:, 0], u[:, 1])
    ok = dl > 1e-9
    q, u, dl = q[ok], u[ok] / dl[ok][:, None], dl[ok]
    if not len(q):
        return {'po_vneshney': None, 'storony': {}, 'vtoraya': {}}
    H, W = ink.shape
    tol = int(round(vf.TOL_MIN + 1.0))
    gap = np.maximum(tol + 1, np.rint(vf.PAIR_EXT_CM * dl / 10.0).astype(int))
    d = np.arange(-int(gap.max()), int(gap.max()) + 1)
    xy = np.rint(q[:, None, :] + u[:, None, :] * d[None, :, None]).astype(int)
    vnutri = (xy[..., 0] >= 0) & (xy[..., 0] < W) & (xy[..., 1] >= 0) & (xy[..., 1] < H)
    c = np.zeros(vnutri.shape, bool)
    c[vnutri] = ink[xy[..., 1][vnutri], xy[..., 0][vnutri]] > 0
    v_predele = np.abs(d)[None, :] <= gap[:, None]
    na_osi = (c & (np.abs(d) <= tol)[None, :]).any(1)
    snaruzhi = (c & v_predele & (d > tol)[None, :]).any(1)
    vnutr = (c & v_predele & (d < -tol)[None, :]).any(1)
    vneshn = na_osi & ~snaruzhi & vnutr
    gor = np.abs(u[:, 0]) >= np.abs(u[:, 1])
    vglub = (c & v_predele & (d < -tol)[None, :]).astype(np.uint8)
    vglub = cv2.dilate(vglub, np.ones((1, 2 * tol + 1), np.uint8)).astype(bool) & (d < -tol)[None, :]
    storony, vtoraya, po = {}, {}, False
    for imya, maska in (('лево', gor & (u[:, 0] < 0)), ('право', gor & (u[:, 0] >= 0)), ('верх', ~gor & (u[:, 1] < 0)), ('низ', ~gor & (u[:, 1] >= 0))):
        if maska.sum() < max(1.0, dolya_storony_min * len(q)):
            continue
        storony[imya] = round(float(vneshn[maska].mean()), 3)
        tochki = maska & vneshn
        vtoraya[imya] = round(float(vglub[tochki].mean(0).max()), 3) if tochki.any() else 0.0
        po = po or (storony[imya] >= vf.PAIR_MIN_SHARE and vtoraya[imya] >= vf.PAIR_MIN_SHARE)
    return {'po_vneshney': bool(po), 'storony': storony, 'vtoraya': vtoraya}
