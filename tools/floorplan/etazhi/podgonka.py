#!/usr/bin/env python3
"""Вырожденная подгонка плана к листу (T-20261130-podgonka-vyrozhd; совет 117 § 1; директор router 30.11).

Подгонка плана к чернилам (`overlay/fit.json`, её делает `vetka_fit` замороженного снимка — его НЕ трогаем) иногда «ложится на кусочек листа»: spb-10463179 и
живое bWQn3SF1 — план 3,5 % листа, масштаб ≈ 0,024 px/см; у здоровой kazan-10643283 — 41 %. Доля точек стен в 3 px при этом высокая (точки собрались на одном пятне
чернил), поэтому порог надёжности её не ловит, а всё, что опирается на подгонку (сверка номеров, имена по номерам, сверка С5, положение правок человека, ДК), получает
ложное «сверено 0 из N». Здесь — ОДНО место признака и второй попытки; потребители (`try_sverka.fit_T`, `privyazka`, `nomera.sverit`) читают блок `fit['vyrozhd']`.

  proverit(fit, plan, sheet, tablica=None, kljuch=None) → fit (тот же объект, если подгонка здорова / признак не определён) ИЛИ копия с блоком `vyrozhd`:
    • признак 1 — площадь рамки плана после подгонки / площадь рамки чернил листа (`vetka_fit.ink_mask`, без полей; нет картинки — рамка точек подписей 8b при ≥ min_tochek_8b)
      меньше `min_dolya_ramki` (порог из json, в коридоре `koridor_dolya_ramki`);
    • признак 2, независимый — масштаб подгонки против масштаба по площадям √(площадь рамки чернил px² / сумма комнат плана м²)/100: расходятся > `max_otnoshenie_masshtaba`;
    • вырождена → ВТОРАЯ ПОПЫТКА ТОЙ ЖЕ подгонки (`vetka_fit.cost`, Нелдер–Мид, 3 параметра): допустимый масштаб — масштаб по площадям ± `dopusk_masshtaba`, старт — центр рамки чернил;
      вышла невырожденной и доля точек в 3 px ≥ fit_min_doli_3px → `vyrozhd.itog = «ispravlena»`, в копии fit — новые масштаб и сдвиг;
    • вторая тоже вырождена → `vyrozhd.itog = «vyrozhdena»` (масштаб и сдвиг fit не меняются): `fit_T` отдаёт None, `privyazka` — «вырождена» / по площадям только для номеров.
    • признак 3 (T-20261201-podgonka-plosh, a1-015850): подгонка НЕ вырождена, но доля точек стен в 3 px ниже порога /try `privyazka.fit_min_doli_3px` («легла не туда»,
      поиск vetka_fit застрял в соседнем минимуме) → та же вторая попытка по аккуратной маске. Берём, только если на ТОЙ ЖЕ маске доля выросла не меньше чем на
      `malo_tochek_min_prirost`, стала ≥ порога, новая подгонка не вырождена и «оторвалась» от своих копий, сдвинутых на `malo_tochek_sdvig` меньшей стороны плана
      (доля минус средняя доля сдвинутых ≥ `malo_tochek_min_otryv`: на чертеже сдвиг роняет долю, на фактуре фото — окна дома — нет)
      (`vyrozhd.itog = «ispravlena»`, `bylo.p3`); иначе fit как был, без блока.
  Память на задание: по `kljuch` (путь fit.json) вторая попытка считается ОДИН раз на все места, где fit читают (`plan_po_rukam`, `nomera_v_result`).
Чистая: входы не меняет, на диск не пишет. Модуль `vetka_fit` берёт из `etazhi/steny/work/` (копия под SHA256SUMS), не копирует; cv2/scipy — лениво, при первом вызове `proverit`
(нет их — подгонка остаётся как была, без блока). Чистые части (`porog`, `priznaki`, `ramka_tochek`, `ramka_plana`) cv2 не требуют."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FP = HERE.parent
if str(FP) not in sys.path:
    sys.path.append(str(FP))
import try_sverka as TS  # noqa: E402

VF_PATH = HERE / 'steny' / 'work' / 'vetka_fit.py'
_VF = None
_LOG = logging.getLogger('podgonka')
_PAMYAT: dict = {}                                     # kljuch → (отпечаток fit, результат)
ENV_OFF = ('INK_PALE', 'INK_THICK', 'INK_LAYERS', 'INK_LOCAL', 'CORRECT_V2', 'SOFT_INK', 'FIT_V3')   # как у `try_polnyj`: fit.json на /try считается без этих настроек


def _vf():
    """Модуль vetka_fit репозитория (тот же файл, что в снимке: хэш в steny/work/SHA256SUMS), импорт один раз, настройки окружения на время импорта сняты, байткод не пишем."""
    global _VF
    if _VF is None:
        saved = {k: os.environ.pop(k, None) for k in ENV_OFF}
        wb = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec = importlib.util.spec_from_file_location('podgonka_vetka_fit', str(VF_PATH))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _VF = mod
        finally:
            sys.dont_write_bytecode = wb
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v
    return _VF


def rules() -> dict:
    return TS.rules()['privyazka']['vyrozhd']


def porog(V: dict) -> float:
    """Порог доли рамки из json, но не вне коридора (совет 117: ниже 0,035 не опускать, выше 0,4 не поднимать)."""
    lo, hi = V['koridor_dolya_ramki']
    return min(max(float(V['min_dolya_ramki']), float(lo)), float(hi))


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def primenima(fit) -> bool:
    """Признак считаем только для подгонки, которую вообще берёт `fit_T`: found = fit, без отражения и поворота, масштаб и сдвиг — числа, размер листа известен."""
    if not isinstance(fit, dict) or fit.get('found') != 'fit' or fit.get('flipy') or fit.get('rot_deg'):
        return False
    sh, sp = fit.get('shift_px'), fit.get('sheet_px')
    return bool(_num(fit.get('scale_px_per_unit_cm')) and fit['scale_px_per_unit_cm'] > 0 and isinstance(sh, (list, tuple)) and len(sh) == 2
                and all(_num(v) is not None for v in sh) and isinstance(sp, (list, tuple)) and len(sp) == 2 and all(_num(v) for v in sp))


def ramka_plana(segs, s: float, sh) -> tuple:
    """Рамка концов стен плана на листе после подгонки (px): (x0, y0, x1, y1). segs — `vetka_fit.segs_of` (см)."""
    xs = [v for (x0, _y0, x1, _y1, *_r) in segs for v in (x0, x1)]
    ys = [v for (_x0, y0, _x1, y1, *_r) in segs for v in (y0, y1)]
    return (min(xs) * s + sh[0], min(ys) * s + sh[1], max(xs) * s + sh[0], max(ys) * s + sh[1])


def _ploshchad(r) -> float:
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def ramka_tochek(tablica, sheet_px, n_min: int):
    """Рамка точек подписей 8b взятой квартиры (сетка 0–1000 → px листа) при ≥ n_min точках; иначе None."""
    pts = []
    for r in (tablica or {}).get('stroki') or []:
        pt = r.get('pt') if isinstance(r, dict) else None
        if isinstance(pt, (list, tuple)) and len(pt) == 2 and all(_num(v) is not None for v in pt):
            pts.append((float(pt[0]) * sheet_px[0] / 1000.0, float(pt[1]) * sheet_px[1] / 1000.0))
    if len(pts) < n_min:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def summa_komnat_m2(plan) -> float | None:
    """Сумма площадей комнат плана в м² (контуры комнат уровня 0 в метрах — `try_sverka.vector_rooms`); нет комнат — None."""
    k = TS.UNITS.get((plan or {}).get('units') or 'm')
    if k is None:
        return None
    rooms = TS.vector_rooms(plan, k)
    a = sum(float(r['geom'].area) for r in rooms)
    return a if a > 0 else None


def _bez_temnogo_kraya(g, V: dict):
    """Тёмный край фото (полоса вдоль края листа, скрепка, стол) → цвет бумаги, ДО выделения чернил. Иначе порог Оцу берётся по этой полосе, бледный чертёж в маску не попадает,
    а «рамка чернил» — сама полоса (находка шага 3: bWQn3S, lCS4S5 — рамка 33×999 px вместо чертежа). Край — тёмные пиксели (темнее `temnyj_kraj_dolya_bumagi` × медиана листа),
    связанные с краем картинки, компонента ≥ `temnyj_kraj_min_dolya_lista` листа; расширяется на `temnyj_kraj_rasshirit_px` (размытая кромка)."""
    import cv2
    import numpy as np
    paper = float(np.median(g))
    dark = (g < float(V['temnyj_kraj_dolya_bumagi']) * paper).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(dark, 8)
    H, W = g.shape
    need = float(V['temnyj_kraj_min_dolya_lista']) * H * W
    kraj = np.zeros(n, bool)
    for i in range(1, n):
        x, y, w, h, a = (int(v) for v in st[i, :5])
        if a >= need and (x == 0 or y == 0 or x + w >= W or y + h >= H):
            kraj[i] = True
    if not kraj.any():
        return g
    m = kraj[lab].astype(np.uint8)
    r = int(V['temnyj_kraj_rasshirit_px'])
    if r > 0:
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    out = g.copy()
    out[m > 0] = np.uint8(min(255.0, paper))
    return out


def _kontrast(g, V: dict):
    """Растяжение яркости листа по его же размаху: `temnyj` перцентиль → 0, медиана (бумага) → 255. У тёмного малоконтрастного фото (бумага 165, линии 118–145) линии иначе не проходят
    абсолютные пороги `vetka_fit.ink_mask` (потолок яркости 150, «темнее 75 % бумаги») — маска пуста, рамка чернил не чертёж. У обычного листа (бумага ~240) преобразование почти тождественно."""
    import numpy as np
    paper = float(np.median(g))
    lo = float(np.percentile(g, float(V['kontrast_pct'])))
    if paper - lo < 1.0:
        return g
    return (np.clip((g.astype(np.float32) - lo) / (paper - lo), 0.0, 1.0) * 255.0).astype(np.uint8)


def _bez_pyaten_u_kraya(ink, V: dict):
    """Из маски чернил убираем сплошные пятна, касающиеся края картинки (остатки тёмной полосы фото: заполнение рамки ≥ `kraj_zapolnenie`); линии чертежа — тонкие, заполнение мало."""
    import cv2
    import numpy as np
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    H, W = ink.shape
    keep = np.ones(n, bool)
    keep[0] = False
    for i in range(1, n):
        x, y, w, h, a = (int(v) for v in st[i, :5])
        if (x == 0 or y == 0 or x + w >= W or y + h >= H) and min(w, h) >= float(V['kraj_min_storona_dolya']) * max(H, W) and a >= float(V['kraj_zapolnenie']) * w * h:
            keep[i] = False
    return keep[lab] & (lab > 0)


def chernila(sheet, sheet_px, akkuratno: bool = False):
    """(рамка чернил px, маска) на размере подгонки (sheet_px); нет листа / не читается / чернил нет — None. Лист другого размера приводится к sheet_px.
    akkuratno=False — маска `vetka_fit.ink_mask` как есть (как у подгонки); True — «аккуратная» (тёмный край фото, растяжение яркости, пятна у края убраны): только для листов,
    где признак по обычной маске сработал, — подтверждение и рамка для второй попытки (на здоровых листах обычная маска не трогается)."""
    if sheet is None or not Path(str(sheet)).exists():
        return None
    try:
        import cv2
        vf = _vf()
        g = vf.load_gray(str(sheet))
        W, H = int(round(sheet_px[0])), int(round(sheet_px[1]))
        if g.shape != (H, W):
            if abs(g.shape[1] / g.shape[0] - W / H) > 0.03 * (W / H):          # другая пропорция — это не тот же лист: признак не считаем
                return None
            g = cv2.resize(g, (W, H), interpolation=cv2.INTER_AREA)
        import numpy as np
        V = rules()
        if akkuratno:                                                       # маска для листов под подозрением: без тёмного края фото, с растяжением яркости, без пятен у края
            g = _kontrast(_bez_temnogo_kraya(g, V), V)
            ink = _bez_pyaten_u_kraya(vf.ink_mask(g), V)
        else:
            ink = vf.ink_mask(g)
        if int(ink.sum()) < vf.EMPTY_INK_PX:
            return None
        ys, xs = np.nonzero(ink)
        return (float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())), ink
    except Exception:  # noqa: BLE001 — сбой чтения листа: признак не определён, подгонка как была
        _LOG.warning('chernila: лист %s не прочитался — признак не определён', sheet, exc_info=True)
        return None


def masshtab_po_ploshchadyam(ramka_ch, sum_m2) -> float | None:
    """масштаб по площадям, px на см: √(площадь рамки чернил px² / сумма комнат м²) / 100; нечего считать — None. Одна формула для подгонки и поиска формы."""
    a = _ploshchad(ramka_ch)
    return math.sqrt(a / sum_m2) / 100.0 if a > 0 and sum_m2 else None


def priznaki(fit, segs, ramka_ch, sum_m2, V) -> dict:
    """→ {'dolya_ramki', 'otnoshenie_masshtaba', 'p1', 'p2', 'vyrozhdena'}; ramka_ch — рамка чернил (px) или None (признак не определён → всё None/False)."""
    o = {'dolya_ramki': None, 'otnoshenie_masshtaba': None, 'p1': False, 'p2': False, 'vyrozhdena': False}
    if ramka_ch is None:
        return o
    s, sh = float(fit['scale_px_per_unit_cm']), fit['shift_px']
    a_ch = _ploshchad(ramka_ch)
    if a_ch <= 0:
        return o
    o['dolya_ramki'] = _ploshchad(ramka_plana(segs, s, sh)) / a_ch
    o['p1'] = o['dolya_ramki'] < porog(V)
    if sum_m2:
        s_ar = masshtab_po_ploshchadyam(ramka_ch, sum_m2)                   # px на см
        q = s / s_ar
        o['otnoshenie_masshtaba'] = q
        o['p2'] = max(q, 1.0 / q) > float(V['max_otnoshenie_masshtaba'])
    o['vyrozhdena'] = o['p1'] or o['p2']
    return o


def _vtoraya(fit, plan, segs, ink, ramka_ch, sum_m2, V) -> dict | None:
    """Вторая попытка ТОЙ ЖЕ подгонки (цена `vetka_fit.cost`, Нелдер–Мид, один масштаб на обе оси): масштаб — по площадям ±dopusk, старт — центр рамки чернил.
    → {'s', 'tx', 'ty', 'cost', 'inliers', 'median'} или None (нечего считать)."""
    import cv2
    import numpy as np
    from scipy.optimize import minimize
    vf = _vf()
    a_ch = _ploshchad(ramka_ch)
    if not (a_ch > 0 and sum_m2):
        return None
    s_ar = masshtab_po_ploshchadyam(ramka_ch, sum_m2)
    lo, hi = s_ar * (1.0 - float(V['dopusk_masshtaba'])), s_ar * (1.0 + float(V['dopusk_masshtaba']))
    P, _owner = vf.sample(segs, 5.0)
    dt = cv2.distanceTransform((~ink).astype(np.uint8), cv2.DIST_L2, 3)
    c_i = ((ramka_ch[0] + ramka_ch[2]) / 2.0, (ramka_ch[1] + ramka_ch[3]) / 2.0)
    c_p = ((P[:, 0].min() + P[:, 0].max()) / 2.0, (P[:, 1].min() + P[:, 1].max()) / 2.0)

    def f(x):                                                              # цена vetka_fit, масштаб зажат в допуск + штраф за выход
        s = min(max(float(x[0]), lo), hi)
        return vf.cost((s, x[1], x[2]), P, dt, False) + 100.0 * abs(float(x[0]) - s) / lo

    starts = []
    n = max(3, int(V['pogranichnye_starty']))
    for i in range(n):
        s = lo + (hi - lo) * i / (n - 1)
        t0 = (c_i[0] - c_p[0] * s, c_i[1] - c_p[1] * s)
        starts.append((f([s, *t0]), s, t0))
    starts.sort(key=lambda a: a[0])
    best = None
    for _c, s, t0 in starts[:5]:
        r = minimize(f, [s, *t0], method='Nelder-Mead',
                     options={'xatol': 0.01, 'fatol': 1e-4, 'maxiter': 600, 'initial_simplex': np.array([[s, *t0], [s * 1.03, *t0], [s, t0[0] + 12, t0[1]], [s, t0[0], t0[1] + 12]])})
        if best is None or r.fun < best.fun:
            best = r
    s = min(max(float(best.x[0]), lo), hi)
    return _ocenka(vf, P, dt, s, float(best.x[1]), float(best.x[2]))


def _ocenka(vf, P, dt, s, tx, ty) -> dict:
    """Подгонка (s, tx, ty) на поле расстояний dt маски: цена vetka_fit, доля точек стен в 3 px, медиана расстояния."""
    import numpy as np
    H, W = dt.shape
    xi, yi = np.round(P[:, 0] * s + tx).astype(int), np.round(P[:, 1] * s + ty).astype(int)
    inside = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
    d = np.full(len(xi), vf.CAP)
    d[inside] = dt[yi[inside], xi[inside]]
    return {'s': s, 'tx': tx, 'ty': ty, 'cost': float(vf.cost((s, tx, ty), P, dt, False)), 'inliers': float((d <= 3).mean()), 'median': float(np.median(d))}


def _otryv(vf, P, dt, v, V) -> float:
    """Доля точек в 3 px у подгонки v минус средняя доля у её копий, сдвинутых на ±d по каждой оси (d — `malo_tochek_sdvig` меньшей стороны рамки плана, ≥ 4 px)."""
    w = float(P[:, 0].max() - P[:, 0].min()) * v['s']
    h = float(P[:, 1].max() - P[:, 1].min()) * v['s']
    d = max(4.0, float(V['malo_tochek_sdvig']) * min(w, h))
    c = [_ocenka(vf, P, dt, v['s'], v['tx'] + dx, v['ty'] + dy)['inliers'] for dx, dy in ((d, 0.0), (-d, 0.0), (0.0, d), (0.0, -d))]
    return v['inliers'] - sum(c) / len(c)


def _novyj_fit(fit, v2) -> dict:
    return dict(fit, scale_px_per_unit_cm=round(v2['s'], 5), shift_px=[round(v2['tx'], 1), round(v2['ty'], 1)], residual_mean_px_capped=round(v2['cost'], 2),
                residual_median_px=round(v2['median'], 2), inliers_share_le_3px=round(v2['inliers'], 3))


def _malo_tochek(fit, plan, segs, sheet, sp, sum_m2, V):
    """Признак 3 (см. модуль): здоровая по рамке и масштабу подгонка с долей точек в 3 px ниже порога /try → вторая попытка; лучше — копия с блоком, иначе fit."""
    porog3 = float(TS.rules()['privyazka']['fit_min_doli_3px'])
    d0 = _num(fit.get('inliers_share_le_3px'))
    if d0 is None or d0 >= porog3 or not sum_m2:
        return fit
    ch2 = chernila(sheet, sp, akkuratno=True)
    if not ch2:
        return fit
    try:
        import cv2
        import numpy as np
        vf = _vf()
        v2 = _vtoraya(fit, plan, segs, ch2[1], ch2[0], sum_m2, V)
        P, _owner = vf.sample(segs, 5.0)
        dt = cv2.distanceTransform((~ch2[1]).astype(np.uint8), cv2.DIST_L2, 3)
        v0 = _ocenka(vf, P, dt, float(fit['scale_px_per_unit_cm']), float(fit['shift_px'][0]), float(fit['shift_px'][1]))
    except Exception:  # noqa: BLE001 — нет cv2/scipy или сбой счёта: подгонка как была
        _LOG.warning('_malo_tochek: вторая попытка не посчиталась — подгонка как была', exc_info=True)
        return fit
    if v2 is None or v2['inliers'] < porog3 or v2['inliers'] < v0['inliers'] + float(V['malo_tochek_min_prirost']):
        return fit
    otr = _otryv(vf, P, dt, v2, V)
    if otr < float(V['malo_tochek_min_otryv']):
        return fit
    nf = _novyj_fit(fit, v2)
    pr2 = priznaki(nf, segs, ch2[0], sum_m2, V)
    if pr2['vyrozhdena']:
        return fit
    pr0 = priznaki(fit, segs, ch2[0], sum_m2, V)
    bylo = {'scale': float(fit['scale_px_per_unit_cm']), 'shift_px': [float(v) for v in fit['shift_px']], 'inliers_share_le_3px': d0,
            'inliers_ta_zhe_maska': round(v0['inliers'], 3), 'dolya_ramki': pr0['dolya_ramki'], 'otnoshenie_masshtaba': pr0['otnoshenie_masshtaba'],
            'p1': False, 'p2': False, 'p3': True, 'ramka': 'чернила листа'}
    stalo = {'scale': nf['scale_px_per_unit_cm'], 'shift_px': nf['shift_px'], 'inliers_share_le_3px': nf['inliers_share_le_3px'], 'dolya_ramki': pr2['dolya_ramki'],
             'otnoshenie_masshtaba': pr2['otnoshenie_masshtaba'], 'otryv': round(otr, 3)}
    nf['vyrozhd'] = _blok('ispravlena', 'мало точек стен в 3 px (%s при пороге %s) — исправлена второй попыткой (%s)'
                          % ('{:.0%}'.format(d0), '{:.0%}'.format(porog3), '{:.0%}'.format(v2['inliers'])), bylo, stalo, 2)
    return nf


def _blok(itog, prichina, bylo, stalo=None, popytka=1):
    b = {'v': 1, 'itog': itog, 'prichina': prichina, 'popytka': popytka, 'bylo': bylo}
    if stalo is not None:
        b['stalo'] = stalo
    return b


def _otpechatok(fit) -> str:
    return hashlib.sha1(json.dumps(fit, sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')).hexdigest()


def proverit(fit, plan, sheet=None, tablica=None, kljuch=None, R: dict | None = None):
    """См. модуль. kljuch — ключ памяти на задание (путь fit.json): тот же fit с тем же ключом второй раз не пересчитывается (возвращается тот же результат)."""
    if kljuch is not None:
        pm = _PAMYAT.get(kljuch)
        if pm is not None and pm[0] == _otpechatok(fit):
            return pm[1]
    res = _proverit(fit, plan, sheet, tablica, R)
    if kljuch is not None:
        _PAMYAT[kljuch] = (_otpechatok(fit), res)
    return res


def _proverit(fit, plan, sheet, tablica, R):
    if not primenima(fit) or not isinstance(plan, dict):
        return fit
    V = R or rules()
    try:
        segs = _vf().segs_of(plan)                                          # тот же разбор стен, что у подгонки; нет cv2/scipy (import vetka_fit) — признак не считаем, подгонка как была
    except Exception:  # noqa: BLE001
        _LOG.warning('_proverit: разбор стен плана не удался — признак не считаем', exc_info=True)
        return fit
    if not segs:
        return fit
    sp = (float(fit['sheet_px'][0]), float(fit['sheet_px'][1]))
    ch = chernila(sheet, sp)
    ink = ch[1] if ch else None
    ramka = ch[0] if ch else ramka_tochek(tablica, sp, int(V['min_tochek_8b']))
    sum_m2 = summa_komnat_m2(plan) if ch else None                          # масштаб по площадям — только по рамке чернил (рамка точек — не площадь листа)
    pr = priznaki(fit, segs, ramka, sum_m2, V)
    if not pr['vyrozhdena']:
        return _malo_tochek(fit, plan, segs, sheet, sp, sum_m2, V) if ch else fit
    if ch:                                                                  # подозрение: перепроверка по аккуратной маске (она же — рамка второй попытки); не подтвердилось — здорова
        ch2 = chernila(sheet, sp, akkuratno=True)
        if ch2:
            pr2c = priznaki(fit, segs, ch2[0], sum_m2, V)
            if not pr2c['vyrozhdena']:
                return _malo_tochek(fit, plan, segs, sheet, sp, sum_m2, V)
            ch, ink, ramka, pr = ch2, ch2[1], ch2[0], pr2c
    s0, sh0 = float(fit['scale_px_per_unit_cm']), [float(v) for v in fit['shift_px']]
    bylo = {'scale': s0, 'shift_px': sh0, 'inliers_share_le_3px': fit.get('inliers_share_le_3px'), 'dolya_ramki': pr['dolya_ramki'],
            'otnoshenie_masshtaba': pr['otnoshenie_masshtaba'], 'p1': pr['p1'], 'p2': pr['p2'], 'ramka': 'чернила листа' if ch else 'точки 8b'}
    why = 'площадь плана после подгонки — %s от рамки %s' % ('{:.1%}'.format(pr['dolya_ramki']).replace('.', ','), 'чернил листа' if ch else 'точек подписей 8b')
    if pr['p2']:
        why += '; масштаб подгонки в %s раза отличается от масштаба по площадям' % ('{:.1f}'.format(max(pr['otnoshenie_masshtaba'], 1.0 / pr['otnoshenie_masshtaba'])).replace('.', ','))
    out = dict(fit)
    if ch is None:                                                          # картинки нет — второй попытки нет: честно «вырождена»
        out['vyrozhd'] = _blok('vyrozhdena', 'подгонка плана к листу вырождена (%s); картинки листа нет — второй попытки нет' % why, bylo)
        return out
    try:
        v2 = _vtoraya(fit, plan, segs, ink, ch[0], sum_m2, V)
    except Exception as e:  # noqa: BLE001 — нет scipy/cv2 или сбой счёта: вторая попытка не удалась
        out['vyrozhd'] = _blok('vyrozhdena', 'подгонка плана к листу вырождена (%s); вторая попытка не посчиталась: %s' % (why, type(e).__name__), bylo)
        return out
    if v2 is None:
        out['vyrozhd'] = _blok('vyrozhdena', 'подгонка плана к листу вырождена (%s); второй попытки нет' % why, bylo)
        return out
    nf = _novyj_fit(fit, v2)
    pr2 = priznaki(nf, segs, ch[0], sum_m2, V)
    PV = TS.rules()['privyazka']
    stalo = {'scale': nf['scale_px_per_unit_cm'], 'shift_px': nf['shift_px'], 'inliers_share_le_3px': nf['inliers_share_le_3px'], 'dolya_ramki': pr2['dolya_ramki'],
             'otnoshenie_masshtaba': pr2['otnoshenie_masshtaba']}
    if pr2['vyrozhdena'] or v2['inliers'] < float(PV['fit_min_doli_3px']):
        out['vyrozhd'] = _blok('vyrozhdena', 'подгонка плана к листу вырождена (%s); вторая попытка (масштаб по площадям ±%d %%) тоже не легла: точек в 3 px %s'
                               % (why, round(100 * float(V['dopusk_masshtaba'])), '{:.0%}'.format(v2['inliers'])), bylo, stalo, 2)
        return out
    nf['vyrozhd'] = _blok('ispravlena', 'вырождена (%s) — исправлена второй попыткой' % why, bylo, stalo, 2)
    return nf


# ── план-точка в КОНЕЧНОМ ответе (T-20261207-02): `proverit` помечает вырожденную подгонку для своих потребителей, а рамку листа в result.json не отвергал никто ──

TOCHKA_PATH = HERE / 'rules' / 'privyazka_tochka.json'


def tochka_rules() -> dict:
    return json.loads(TOCHKA_PATH.read_text(encoding='utf-8'))


def tochki_paneli(p: dict) -> list:
    """точки панели result.json (см): контуры комнат и внешние контуры стен."""
    pts = [q for r in p.get('rooms') or [] for q in r.get('contour') or []]
    return pts + [q for w in p.get('walls') or [] for poly in w.get('polys') or [] for q in poly.get('outer') or []]


def _na_liste(sh: dict, q, po_h: bool) -> tuple:
    """точка панели (см) → пиксель листа, как рисует страница: по гомографии `h`, нет её — по x0/y0/pxPerCm."""
    x, y = float(q[0]), float(q[1])
    h = sh.get('h') if po_h else None
    if h:
        d = h[6] * x + h[7] * y + h[8]
        return ((h[0] * x + h[1] * y + h[2]) / d, (h[3] * x + h[4] * y + h[5]) / d)
    k = float(sh['pxPerCm'])
    return (float(sh['x0']) + x * k, float(sh['y0']) + y * k)


def _ramka(pts) -> tuple:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def ramka_rezultata(res: dict, po_h: bool = True) -> tuple | None:
    """общая рамка на листе (px) всех панелей с рамкой листа; таких нет — None."""
    pts = [_na_liste(p['sheet'], q, po_h) for p in res.get('panels') or [] if p.get('sheet') for q in tochki_paneli(p)]
    return _ramka(pts) if pts else None


def oblast_lista(sheet, wh, R: dict) -> tuple:
    """область чертежа на листе → (рамка px, имя): рамка чернил (аккуратная маска, нет — обычная); чернил нет или их рамка сама меньше читаемого плана — весь лист."""
    for akkuratno in (True, False):
        ch = chernila(sheet, wh, akkuratno=akkuratno)
        if ch and max(ch[0][2] - ch[0][0], ch[0][3] - ch[0][1]) >= float(R['min_dlinnaya_storona_px']):
            return ch[0], 'рамки чернил листа'
    return (0.0, 0.0, float(wh[0]), float(wh[1])), 'листа'


def tochka(ramka, oblast, R: dict, imya: str = 'области чертежа') -> dict | None:
    """план-точка: и длинная сторона рамки меньше порога, и площадь — меньшая доля области чертежа. → числа с причиной; нет — None."""
    w, h = ramka[2] - ramka[0], ramka[3] - ramka[1]
    a = _ploshchad(oblast)
    dolya = _ploshchad(ramka) / a if a > 0 else 0.0
    if not (max(w, h) < float(R['min_dlinnaya_storona_px']) and dolya < float(R['min_dolya_oblasti'])):
        return None
    return {'plan_px': [round(w, 1), round(h, 1)], 'dolya_oblasti': round(dolya, 5),
            'prichina': 'план на листе — %.0f×%.0f px, %s %% %s' % (w, h, ('%.2f' % (100 * dolya)).replace('.', ','), imya)}


def tochka_v_rezultate(res: dict, sheet, po_h: bool = True, R: dict | None = None) -> dict | None:
    """result.json ставит план точкой на лист? → числа `tochka` или None (выключено, рамки листа нет, план нормальный)."""
    R = R or tochka_rules()
    if R.get('vkl') is not True:
        return None
    r = ramka_rezultata(res, po_h)
    if r is None or max(r[2] - r[0], r[3] - r[1]) >= float(R['min_dlinnaya_storona_px']):   # читаемый размер — не точка: маску чернил не считаем
        return None
    src = res.get('source') or {}
    wh = (src.get('imageW'), src.get('imageH'))
    try:
        from PIL import Image
        with Image.open(sheet) as im:
            wh = im.size
    except Exception:  # noqa: BLE001 — листа нет: размер из ответа
        pass
    if not (wh[0] and wh[1]):
        return None
    obl, imya = oblast_lista(sheet, wh, R)
    return tochka(r, obl, R, imya)


def tochka_po_fit(res: dict, fit, sheet) -> bool:
    """та же панель ответа, поставленная по привязке `fit` (масштаб, сдвиг), была бы точкой? Так видно, что замер `collect` (он по `overlay/fit.json`) мерил точку,
    хотя в ответе план уже нормальный: привязку починили раньше (`plan_po_rukam` → `proverit`)."""
    if not (isinstance(fit, dict) and fit.get('shift_px') and fit.get('scale_px_per_unit_cm')):
        return False
    sh = {'x0': fit['shift_px'][0], 'y0': fit['shift_px'][1], 'pxPerCm': fit['scale_px_per_unit_cm']}
    probe = dict(res, panels=[dict(p, sheet=sh) for p in res.get('panels') or [] if p.get('sheet')])
    return tochka_v_rezultate(probe, sheet, po_h=False) is not None


def _ramka_po_h(res: dict) -> None:
    """поиск формы дал годную гомографию, а x0/y0/pxPerCm остались от точки: рамка листа (по ней режут превью) — по той же гомографии."""
    for p in res.get('panels') or []:
        sh = p.get('sheet')
        pts = tochki_paneli(p)
        if not (sh and sh.get('h') and pts):
            continue
        cm, px = _ramka(pts), _ramka([_na_liste(sh, q, True) for q in pts])
        if _ploshchad(cm) > 0 and _ploshchad(px) > 0:
            k = math.sqrt(_ploshchad(px) / _ploshchad(cm))
            p['sheet'] = dict(sh, x0=round(px[0] - cm[0] * k, 1), y0=round(px[1] - cm[1] * k, 1), pxPerCm=round(k, 6))


def perepriviazat(res: dict, plan, fit, sheet, vyshlo: dict | None = None) -> str | None:
    """план-точка → другая привязка тем, что уже есть: поиск формы (`h`), иначе вторая подгонка (`proverit`, только «исправлена»). Меняет `res['panels'][].sheet`;
    → чем перепривязали; нечем — None, панели как были. `vyshlo['fit']` — принятая вторая подгонка: по ней вызывающий ставит комплект замера (панели = её сдвиг и масштаб)."""
    if tochka_v_rezultate(res, sheet) is None:
        if tochka_v_rezultate(res, sheet, po_h=False) is None:
            return None
        _ramka_po_h(res)
        return 'поиск формы'
    nf = proverit(fit, plan, sheet)
    if not (isinstance(nf, dict) and (nf.get('vyrozhd') or {}).get('itog') == 'ispravlena'):
        return None
    bylo = [p.get('sheet') for p in res.get('panels') or []]
    for p in res.get('panels') or []:
        if p.get('sheet'):
            p['sheet'] = {'x0': nf['shift_px'][0], 'y0': nf['shift_px'][1], 'pxPerCm': nf['scale_px_per_unit_cm']}
    if tochka_v_rezultate(res, sheet) is None:
        if vyshlo is not None:
            vyshlo['fit'] = nf
        return 'вторая подгонка'
    for p, sh in zip(res.get('panels') or [], bylo):
        if sh:
            p['sheet'] = sh
    return None
