#!/usr/bin/env python3
"""T-20261130-kadr-masshtab · кадр проверки `vetka-a/kadry/<лист>__b-opus.png` в масштабе ЛИСТА, из той же привязки, что и верное наложение.

Что не так было. Кадр рисовала `vetka_a_eval.evaluate` снимка воронки: она подгоняет план к листу СВОЕЙ подгонкой (`fit_plan`, чернила без стен и без поворота) и
рисует по ней. На листах с фоном/тенью подгонка садилась в ложный минимум: план вдвое мельче листа и в углу (bYWzzMgN: ≈35 px/м вместо 63), а «support 1.00 (control 0.96)»
в шапке этого не замечал. Верная привязка плана к листу — `<opus>/overlay/fit.json` (`vetka_fit` внутри `overlay_status.measure`, по ней же считаются стены, числа 2б/2в и ярлык).

Что делает модуль. Рисует тот же кадр (лист | наложение), но линии плана кладёт по `fit.json` — одному источнику: масштаб px/см, сдвиг, поворот и отражение (как
`steny_core._px`). Своей подгонки и своей шкалы нет. Если размер листа не равен `fit.sheet_px` (кому-то отдали увеличенный лист агента `__m.jpg`, а привязка посчитана на
`__b.jpg`) — масштаб и сдвиг домножаются на отношение размеров, чтобы линии всё равно легли на лист. Привязка итога — как у сайта: `overlay/fit-ruki.json` (после правок человека), иначе `fit.json`;
`found` 'fit' и 'frame' (T-20261206-09: после замены/поиска формы привязка заморожена `vetka_fit --no-fit` = 'frame'; раньше такой кадр писал ложное «no sheet fit»). Нет привязки — кадр ложной картинкой не остаётся:
лист и подпись «привязки нет». Только кадр для глаза: ни на 3D, ни на решения, ни на ярлык не влияет.

  python3 -I kadr_proverki.py --opus <run>/<лист>/opus --run <run> --sid <лист> [--var b]"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np

UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}            # единицы плана → см (как overlay_status.UNIT; тест сверяет)
MAX_W = 2400                                          # ширина готового кадра, как у рисовалки снимка
WALL_EXT = (200, 90, 0)                               # BGR: наружная стена
WALL_INT = (200, 0, 160)                              # BGR: остальные
OPENING = {'door': (0, 0, 255), 'window': (255, 200, 0), 'passage': (0, 200, 255)}
KADR_AGENT = 'kadr-agent.png'                         # прежний кадр раннера — рядом, в put-agent/


def _load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def rot_about(Q, deg, c):
    """Повернуть точки плана (N×2, см) на deg градусов вокруг c — та же формула, что `vetka_fit.rot_about` (тест сверяет)."""
    a = np.radians(deg)
    ca, sa = np.cos(a), np.sin(a)
    d = np.asarray(Q, float) - np.array(c, float)
    return np.stack([c[0] + d[:, 0] * ca - d[:, 1] * sa, c[1] + d[:, 0] * sa + d[:, 1] * ca], 1)


FOUND_OK = ('fit', 'frame')                           # 'frame' — привязка заморожена (`vetka_fit --no-fit --frame`: после поиска формы / замены), она такая же верная


def itog_fit(opus):
    """Привязка итога так же, как у сайта (`try_etazhi.to_result` кладёт в result.json `overlay/fit-ruki.json` — привязку после правок человека): → (fit, имя файла) или (None, None).
    `fit-ruki.json` есть и читается — он; иначе `fit.json`; нет обоих (или не читаются) — (None, None)."""
    for name in ('fit-ruki.json', 'fit.json'):
        p = Path(opus) / 'overlay' / name
        if p.is_file():
            with contextlib.suppress(OSError, ValueError):
                d = _load(p)
                if isinstance(d, dict):
                    return d, name
    return None, None


def privyazka(fit: dict, img_wh: tuple) -> tuple | None:
    """fit.json / fit-ruki.json → (масштаб px/см на ЭТОМ листе, tx, ty, rot_deg, центр поворота, flipy) или None, если привязки нет.
    Годятся `found` 'fit' и 'frame' (замороженная привязка итога после замены/поиска формы); остальное — нет привязки.
    Размер листа ≠ fit.sheet_px — поправка k = ширина / sheet_px[0] (лист увеличен или уменьшен после привязки)."""
    if not isinstance(fit, dict) or fit.get('found') not in FOUND_OK or 'scale_px_per_unit_cm' not in fit or 'shift_px' not in fit:
        return None
    s = float(fit['scale_px_per_unit_cm'])
    tx, ty = (float(v) for v in fit['shift_px'])
    k = 1.0
    sp = fit.get('sheet_px')
    if sp and sp[0] and abs(img_wh[0] - float(sp[0])) > 1.0:
        k = img_wh[0] / float(sp[0])
    return s * k, tx * k, ty * k, float(fit.get('rot_deg') or 0.0), fit.get('rot_center_cm'), bool(fit.get('flipy'))


def to_px(P, pv):
    """Точки плана (N×2, СМ) → пиксели листа: поворот, отражение по y, масштаб, сдвиг — порядок как `steny_core._px` и `overlay_status._zone`."""
    s, tx, ty, rot, rc, flipy = pv
    Q = np.asarray(P, float).reshape(-1, 2)
    if rot and rc:
        Q = rot_about(Q, rot, rc)
    if flipy:
        Q = Q * [1.0, -1.0]
    return Q * s + [tx, ty]


def gomografiya_poiska(fit: dict, poisk: dict | None) -> np.ndarray | None:
    """fit-poisk.json (шаг 1 /try, поиск формы взят; T-20261202-6) → гомография 3×3 «пиксель по привязке fit → пиксель ИСХОДНОГО листа» или None: файла нет, «не принят»,
    привязка в нём другая (масштаб, сдвиг, поворот, отражение не совпали — устарел), не 3×3 из конечных чисел. Тот же отбор, что у `plan_to_result.sheet_h` (страница)."""
    try:
        if not isinstance(fit, dict) or not isinstance(poisk, dict) or poisk.get('found') == 'ne_prinyat' or not poisk.get('gomografiya'):
            return None
        if any(poisk.get(key) != fit.get(key) for key in ('scale_px_per_unit_cm', 'shift_px', 'rot_deg', 'rot_center_cm', 'flipy')):
            return None
        Hm = np.array(poisk['gomografiya'], float)
        return Hm if Hm.shape == (3, 3) and np.isfinite(Hm).all() else None
    except (TypeError, ValueError):
        return None


def narisovat(sheet, plan: dict, fit: dict, title: str = '', poisk: dict | None = None, fit_name: str = 'fit.json'):
    """Кадр (BGR): слева лист, справа наложение плана по `fit`; есть `poisk` (fit-poisk.json, найденное положение) — по нему: точка плана → по привязке fit → найденная гомография.
    `sheet` — BGR-картинка листа. Нет привязки — справа тот же лист с подписью."""
    import cv2
    H, W = sheet.shape[:2]
    pv = privyazka(fit, (W, H))
    out = sheet.copy()
    if pv is None:
        cv2.putText(out, 'no sheet fit: plan overlay not drawn', (12, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2, cv2.LINE_AA)
    else:
        k = UNIT.get(plan.get('units', 'cm'), 1.0)
        Hp = gomografiya_poiska(fit, poisk)
        kl = pv[0] / float(fit['scale_px_per_unit_cm'])         # лист увеличен/уменьшен после привязки: гомография посчитана в пикселях sheet_px привязки

        def f(xy):
            q = to_px([[xy[0] * k, xy[1] * k]], pv)[0]
            if Hp is not None:
                x, y = q[0] / kl, q[1] / kl
                w = max(Hp[2, 0] * x + Hp[2, 1] * y + Hp[2, 2], 0.3)       # как `vypryamlenie._fun_H`
                q = np.array([(Hp[0, 0] * x + Hp[0, 1] * y + Hp[0, 2]) / w, (Hp[1, 0] * x + Hp[1, 1] * y + Hp[1, 2]) / w]) * kl
            return (int(round(q[0])), int(round(q[1])))
        shade = sheet.copy()
        rng = np.random.RandomState(5)
        for lv in plan.get('levels') or []:
            for r in lv.get('rooms') or []:
                pg = r.get('polygon') or []
                if len(pg) >= 3:
                    cv2.fillPoly(shade, [np.array([f(q) for q in pg], np.int32)], tuple(int(v) for v in rng.randint(80, 230, 3)))
        out = cv2.addWeighted(shade, 0.35, sheet, 0.65, 0)
        for lv in plan.get('levels') or []:
            walls = {w['id']: w for w in lv.get('walls') or [] if 'id' in w}
            for w in walls.values():
                cv2.line(out, f(w['from']), f(w['to']), WALL_EXT if w.get('kind') == 'exterior' else WALL_INT, 2)
            for o in lv.get('openings') or []:
                w = walls.get(o.get('wall'))
                if not w:
                    continue
                a, b = np.array(w['from'], float), np.array(w['to'], float)
                L = float(np.linalg.norm(b - a))
                if L < 1e-9:
                    continue
                u = (b - a) / L
                p1, p2 = a + u * o['offset'], a + u * (o['offset'] + o['width'])
                cv2.line(out, f(p1), f(p2), OPENING.get(o.get('type'), (0, 0, 0)), 5)
            for r in lv.get('rooms') or []:
                pg = r.get('polygon') or []
                nm = str(r.get('name') or r.get('id') or '')
                if pg and nm.isascii():                          # cv2.putText кириллицу не рисует — без вопросиков
                    cv2.putText(out, nm[:14], f(np.mean(pg, 0)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 1, cv2.LINE_AA)

    def panel(im, text):
        bar = np.full((30, im.shape[1], 3), 255, np.uint8)
        cv2.putText(bar, text, (6, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
        return np.vstack([bar, im])
    if pv is not None and not title:
        title = '%s: %.3f px/cm, residual median %s px' % (fit_name, pv[0], (fit or {}).get('residual_median_px'))
    if pv is not None and gomografiya_poiska(fit, poisk) is not None:
        title = title + ' | fit-poisk.json (found position)'
    big = np.hstack([panel(sheet, 'sheet'), panel(out, title[:150])])
    kk = float(MAX_W) / big.shape[1]
    if kk < 1:
        big = cv2.resize(big, None, fx=kk, fy=kk, interpolation=cv2.INTER_AREA)
    return big


def zapisat(opus, run, sid: str, var: str | None = None) -> str | None:
    """Перерисовать кадр `<run>/vetka-a/kadry/<sid>__<var>-opus.png` по `<opus>/plan-clean.json` и привязке итога (`itog_fit`: `overlay/fit-ruki.json`, иначе `overlay/fit.json`; в шапке — какой файл). Прежний кадр раннера — в `<opus>/put-agent/kadr-agent.png`
    (один раз). Ничего не бросает: → None (нарисовано) или строка причины (кадр остался прежним)."""
    try:
        import cv2
        opus, run = Path(opus), Path(run)
        if var is None:
            gj = opus / 'guard.json'
            var = (_load(gj).get('вар') if gj.exists() else None) or 'b'
        pc = opus / 'plan-clean.json'
        sheet_p = run / 'vetka-a' / 'input' / ('%s__%s.jpg' % (sid, var))
        if not pc.exists():
            return 'кадр проверки: нет plan-clean.json'
        if not sheet_p.exists():
            return 'кадр проверки: нет листа %s' % sheet_p.name
        sheet = cv2.imread(str(sheet_p), cv2.IMREAD_COLOR)
        if sheet is None:
            return 'кадр проверки: лист не читается'
        fit, fit_name = itog_fit(opus)                                   # как сайт: fit-ruki.json, иначе fit.json
        fpj = opus / 'overlay' / 'fit-poisk.json'                        # найденное положение (шаг 1, поиск формы взят): рисуем по нему; нет файла — как раньше
        poisk = None
        with contextlib.suppress(OSError, ValueError):
            poisk = _load(fpj) if fpj.exists() else None
        big = narisovat(sheet, _load(pc), fit, ('%s__%s | opus | ' % (sid, var)) + ('%s: %.3f px/cm, residual median %s px' % (
            fit_name, float(fit['scale_px_per_unit_cm']), fit.get('residual_median_px')) if privyazka(fit, (1, 1)) else 'no sheet fit'), poisk=poisk, fit_name=fit_name or 'fit.json')
        kd = run / 'vetka-a' / 'kadry'
        kd.mkdir(parents=True, exist_ok=True)
        target = kd / ('%s__%s-opus.png' % (sid, var))
        keep = opus / 'put-agent'
        if target.exists() and not (keep / KADR_AGENT).exists():
            keep.mkdir(exist_ok=True)
            shutil.copy(target, keep / KADR_AGENT)
        tmp = kd / ('.%s.tmp.png' % target.stem)
        if not cv2.imwrite(str(tmp), big):
            return 'кадр проверки: не записан'
        os.replace(tmp, target)
        return None
    except Exception as e:  # noqa: BLE001 — кадр только для глаза: сбой не валит задание, причина — строкой
        return 'кадр проверки: %s: %s' % (type(e).__name__, str(e)[:160])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--opus', required=True)
    ap.add_argument('--run', required=True)
    ap.add_argument('--sid', required=True)
    ap.add_argument('--var')
    a = ap.parse_args(argv)
    err = zapisat(a.opus, a.run, a.sid, a.var)
    print('[kadr_proverki] ' + (err or 'кадр перерисован по fit.json'), flush=True)
    return 1 if err else 0


if __name__ == '__main__':
    sys.exit(main())
