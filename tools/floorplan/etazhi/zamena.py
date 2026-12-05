"""Правило замены плана при втором проходе /try (T-20261205-28; совет 256 § 3, план `try-knopka-peredelat-01`).

ЗАЧЕМ. Второй проход рисует план заново (вариант А пилота перерисовки) для листов, где нынешний план «нехороший». Новый план заменяет нынешний ТОЛЬКО при явной победе:
нынешний «нехороший» по В3, новый «хороший» по В3 (та же `horoshij.ocenka`, режим Д — не копия) И новый прошёл проверки, НЕ зависящие от чернил листа
(мерка В3 смотрит чернила — «лучше по мерке, хуже глазом» этой проверкой не поймать). Иначе остаётся нынешний: хуже, чем сейчас, не станет; на хороших ничего не меняем.

Проверки (пороги записаны ДО счёта на пилоте, не подбирались):
  1. комнат не меньше, чем у нынешнего (`komnat`);
  2. площади комнат против подписей листа (`area` комнаты — число с листа): средняя относительная ошибка не хуже нынешней + `PLOSHCHAD_DOPUSK`; подписи есть у нынешнего, у нового
     нет — не прошла; у нынешнего подписей нет — «неприменимо» (проходит);
  3. наружный контур замкнут: стены `kind=exterior` без висячих концов, ≥ 3 стен, одна связная петля (≥ `KONTUR_ODNA_DOLYA` длины в крупнейшей компоненте);
  4. вход есть (проём `d_entrance`);
  5. окна не потеряны: каждое окно нынешнего плана (центр на листе, px) имеет окно нового в пределах max(`OKNO_ROVNO_PX_MIN`, `OKNO_ROVNO_DOLYA` × ширины окна);
     доля покрытой ширины ≥ `OKNA_DOLYA_MIN`; без привязок — по суммарной ширине. Остекление лоджии/балкона — те же `window`.
Комнатность из строки объявления (совет 256 § 3, п. 1) — НЕ здесь: комнатность из объявления в данные чернил-независимой проверки не входит (нужна строка и разбор «спальня/гостиная»);
параметр `komnat_obyavl` принимается, но проверяется только как «комнат не меньше, чем жилых по объявлению» и лишь если передан.

Чистые функции (план, привязка, оценки → решение), на диск не пишут; `izmerit` запускает боевой путь замера (overlay_po_poisku снимка + мерка сечений) как сборка тура."""
from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import horoshij as HOR  # noqa: E402
import os_po_secheniyam as OS  # noqa: E402

PLOSHCHAD_DOPUSK = 0.02          # новая средняя ошибка площади ≤ нынешней + 2 п. п.
SNAP_M = 0.15                    # концы наружных стен ближе — один узел
KONTUR_ODNA_DOLYA = 0.9
OKNA_DOLYA_MIN = 0.8
OKNO_ROVNO_DOLYA = 0.75
OKNO_ROVNO_PX_MIN = 40.0
VID_3D = HOR.VID_3D
VID_PLAN = 'floor_plan'


# --- чистые признаки плана ------------------------------------------------------------------------------------
def _urovni(plan: dict) -> list:
    return list(plan.get('levels') or [])


def _k_cm(plan: dict) -> float:
    return OS.MP.M_NA_CM.get(plan.get('units', 'cm'), 1.0)


def komnat(plan: dict) -> int:
    return sum(len(lv.get('rooms') or []) for lv in _urovni(plan))


def ploshchad_m2(polygon: list) -> float:
    s = 0.0
    for i, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(i + 1) % len(polygon)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def oshibka_ploshchadej(plan: dict) -> dict:
    """комнаты с подписью `area` (м² с листа): {'n': сколько, 'srednyaya': средняя |S − подпись| / подпись или None}. План в метрах (units m) или сантиметрах."""
    k2 = (_k_cm(plan) / 100.0) ** 2
    err = []
    for lv in _urovni(plan):
        for r in lv.get('rooms') or []:
            a, poly = r.get('area'), r.get('polygon') or []
            if a and float(a) > 0 and len(poly) >= 3:
                err.append(abs(ploshchad_m2(poly) * k2 - float(a)) / float(a))
    return {'n': len(err), 'srednyaya': (sum(err) / len(err)) if err else None}


def kontur(plan: dict, tol_m: float = SNAP_M) -> dict:
    """наружный контур: {'zamknut': bool, 'vislyachih': n, 'sten': n, 'dolya_krupnoj': доля длины}. Считается по каждому уровню, берётся худший."""
    hudshij = None
    for lv in _urovni(plan):
        ext = [w for w in lv.get('walls') or [] if w.get('kind') == 'exterior']
        tol = tol_m * 100.0 / _k_cm(plan)                                     # допуск в единицах плана
        reps: list = []

        def uzel(p):
            for i, q in enumerate(reps):
                if math.hypot(p[0] - q[0], p[1] - q[1]) <= tol:
                    return i
            reps.append(tuple(p))
            return len(reps) - 1
        rebra = [(uzel(w['from']), uzel(w['to']), math.hypot(w['to'][0] - w['from'][0], w['to'][1] - w['from'][1])) for w in ext]
        rebra = [e for e in rebra if e[0] != e[1]]
        step: dict = {}
        for a, b, _ in rebra:
            step[a] = step.get(a, 0) + 1
            step[b] = step.get(b, 0) + 1
        rod = {i: i for i in step}

        def nayti(i):
            while rod[i] != i:
                rod[i] = rod[rod[i]]
                i = rod[i]
            return i
        for a, b, _ in rebra:
            rod[nayti(a)] = nayti(b)
        dl: dict = {}
        for a, _b, L in rebra:
            dl[nayti(a)] = dl.get(nayti(a), 0.0) + L
        vsego = sum(dl.values())
        dolya = (max(dl.values()) / vsego) if vsego else 0.0
        vis = sum(1 for n in step.values() if n == 1)
        r = {'zamknut': len(rebra) >= 3 and vis == 0 and dolya >= KONTUR_ODNA_DOLYA, 'vislyachih': vis, 'sten': len(rebra), 'dolya_krupnoj': round(dolya, 3)}
        if hudshij is None or (hudshij['zamknut'] and not r['zamknut']):
            hudshij = r
    return hudshij or {'zamknut': False, 'vislyachih': 0, 'sten': 0, 'dolya_krupnoj': 0.0}


def vhod_est(plan: dict) -> bool:
    return any(o.get('id') == 'd_entrance' for lv in _urovni(plan) for o in lv.get('openings') or [])


def okna_px(plan: dict, fit: dict) -> list:
    """окна плана на листе: [(x, y, ширина_px)] — центр проёма вдоль стены от её начала (offset) через привязку."""
    topx, s = OS.TL.to_px_fn(fit)
    k = _k_cm(plan)
    out = []
    for lv in _urovni(plan):
        po_id = {w['id']: w for w in lv.get('walls') or []}
        for o in lv.get('openings') or []:
            w = po_id.get(o.get('wall'))
            if o.get('type') != 'window' or w is None:
                continue
            A, B = [float(v) * k for v in w['from']], [float(v) * k for v in w['to']]
            L = math.hypot(B[0] - A[0], B[1] - A[1])
            if L <= 0:
                continue
            t = (float(o['offset']) + float(o['width']) / 2.0) * k / L
            c = topx([[A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t]])[0]
            out.append((float(c[0]), float(c[1]), float(o['width']) * k * s))
    return out


def shirina_okon_m(plan: dict) -> float:
    return sum(float(o['width']) for lv in _urovni(plan) for o in lv.get('openings') or [] if o.get('type') == 'window') * _k_cm(plan) / 100.0


def okna_pokryto(starye: list, novye: list) -> float:
    """доля ширины окон нынешнего (px листа), у которых есть окно нового рядом."""
    vsego = sum(w for _, _, w in starye)
    if vsego <= 0:
        return 1.0
    ok = 0.0
    for x, y, w in starye:
        lim = max(OKNO_ROVNO_PX_MIN, OKNO_ROVNO_DOLYA * w)
        if any(math.hypot(x - u, y - v) <= lim for u, v, _ in novye):
            ok += w
    return ok / vsego


# --- проверки и решение -----------------------------------------------------------------------------------------
def _p(imya: str, proshla: bool, podrobno: str) -> dict:
    return {'imya': imya, 'proshla': bool(proshla), 'podrobno': podrobno}


def proverki(star: dict, nov: dict, fit_star: dict | None = None, fit_nov: dict | None = None, komnat_obyavl: int | None = None) -> list:
    """независимые от чернил проверки нового плана против нынешнего → [{'imya', 'proshla', 'podrobno'}] (пять проверок, порядок фиксирован)."""
    res = []
    ks, kn = komnat(star), komnat(nov)
    ok = kn >= ks and (komnat_obyavl is None or kn >= komnat_obyavl)
    res.append(_p('комнат', ok, 'новый %d, нынешний %d%s' % (kn, ks, '' if komnat_obyavl is None else ', объявление %d' % komnat_obyavl)))
    es, en = oshibka_ploshchadej(star), oshibka_ploshchadej(nov)
    if es['srednyaya'] is None:
        res.append(_p('площади', True, 'неприменимо: у нынешнего нет подписей площади'))
    elif en['srednyaya'] is None:
        res.append(_p('площади', False, 'у нового нет подписей площади (у нынешнего %d)' % es['n']))
    else:
        res.append(_p('площади', en['srednyaya'] <= es['srednyaya'] + PLOSHCHAD_DOPUSK,
                      'ошибка новый %.0f %% (комнат с подписью %d), нынешний %.0f %% (%d)' % (100 * en['srednyaya'], en['n'], 100 * es['srednyaya'], es['n'])))
    kn_ = kontur(nov)
    res.append(_p('контур', kn_['zamknut'], 'стен %d, висячих концов %d, крупнейшая петля %.0f %%' % (kn_['sten'], kn_['vislyachih'], 100 * kn_['dolya_krupnoj'])))
    res.append(_p('вход', vhod_est(nov), 'есть' if vhod_est(nov) else 'нет d_entrance'))
    if fit_star and fit_nov:
        sw = okna_px(star, fit_star)
        dolya = okna_pokryto(sw, okna_px(nov, fit_nov))
        res.append(_p('окна', dolya >= OKNA_DOLYA_MIN, 'окон у нынешнего %d; покрыто новым %.0f %% ширины' % (len(sw), 100 * dolya)))
    else:
        ws, wn = shirina_okon_m(star), shirina_okon_m(nov)
        res.append(_p('окна', ws <= 0 or wn >= OKNA_DOLYA_MIN * ws, 'суммарная ширина новый %.1f м, нынешний %.1f м (без привязок)' % (wn, ws)))
    return res


def reshenie(star_ocenka: dict, nov_ocenka: dict, prov: list, vid: str = VID_PLAN) -> dict:
    """замена только при: нынешний «нехороший» И новый «хороший» (оба — `horoshij.ocenka`) И все проверки прошли. → {'zamenit': bool, 'prichina': строка для таблицы}."""
    if vid == VID_3D:
        return {'zamenit': False, 'prichina': 'нет: 3D-картинка'}
    if star_ocenka['horoshij']:
        return {'zamenit': False, 'prichina': 'нет: нынешний уже хороший (хорошие не трогаем)'}
    if not nov_ocenka['horoshij']:
        return {'zamenit': False, 'prichina': 'нет: новый не хороший по В3 (место %s, стен на линии %d из %d)' % (
            'верно' if nov_ocenka['mesto_verno'] else 'неверно', nov_ocenka['sten_na_linii'], nov_ocenka['sten'])}
    bad = [p['imya'] for p in prov if not p['proshla']]
    if bad:
        return {'zamenit': False, 'prichina': 'нет: не прошла проверка: ' + ', '.join(bad)}
    return {'zamenit': True, 'prichina': 'да: нынешний нехороший, новый хороший и все 5 проверок прошли'}


# --- замер боевым путём ---------------------------------------------------------------------------------------------
def steny_csv(path: Path) -> dict:
    """walls.csv замера наложения → {id стены: класс} (строки без длины — не стены, как у сборки)."""
    if not Path(path).is_file():
        return {}
    with Path(path).open(encoding='utf-8') as f:
        return {r['стена']: r['класс'] for r in csv.DictReader(f) if r.get('длина_px')}


def izmerit(plan_path: str, sheet_path: str, fit_path: str, out_dir: str, snap: str, py: str = sys.executable, timeout: int = 1500) -> dict:
    """место (статус «легло»/…) и стены плана на листе БЕЗ поиска места, привязка `fit_path`: `overlay_po_poisku.py` снимка (как сборка тура) → колонка + walls.csv.
    → {'kolonka': {...}, 'nyneshnie': {id: класс}}; сбой замера — исключение с хвостом stderr."""
    r = subprocess.run([py, '-B', '-I', str(HERE.parent / 'overlay_po_poisku.py'), '--snap', snap, '--plan', plan_path, '--sheet', sheet_path, '--out', out_dir, '--fit', fit_path],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError('замер упал: ' + (r.stderr or r.stdout)[-400:])
    kol = json.loads(r.stdout.strip().splitlines()[-1])
    return {'kolonka': kol, 'nyneshnie': steny_csv(Path(out_dir) / 'walls.csv')}


def ocenit(plan: dict, sheet_gray, fit: dict, status: str, nyneshnie: dict, kind: str = VID_PLAN) -> dict:
    """В3 по режиму Д одного плана: статус места (`status`) и классы нынешней мерки (`nyneshnie`) приходят из `izmerit`; здесь — мерка сечений (`os_po_secheniyam.izmerit`) и `horoshij.ocenka`."""
    novye = OS.izmerit(plan, sheet_gray, fit)['steny']
    return HOR.ocenka(kind, status, nyneshnie, novye, plan=plan, vkl_d=True, opredelenie='В3')
