"""Стоит ли план на своём месте листа — мерка для допуска места (план `try-mesto-plana-01` Ш0/Ш1; совет 193; T-20261204-19).

ЗАЧЕМ. Статус «легло» черновика считал стену внутри толстой залитой полосы «не на линии»: из 79 глазом верных 16 получали «мимо» (прогон 100). Здесь та же мерка снимка
(`overlay_po_poisku.kolonka`: привязка задана, без подгонки) и тот же порог из `overlay_status_config.json`, но стена между двух граней одной полосы (`между_гранями` в walls.csv)
засчитывается целиком. Замер на 94 листах: верных принято 63 → 73, неверных принято 5 из 15 (больше не стало).
Второе: после принятого поиска формы у привязки оставался остаток СТАРОГО положения, и «весь план мимо листа» срабатывал по нему — `fit_s_ostatkom` считает его на том листе, где план теперь.

Мерить на плане ДО местных правок стен (после общего преобразования) — у всех листов одинаково: иначе правка стен подгоняет статус под себя.
Модуль ничего не включает и не меняет: решение «стены не двигать» принимает место вызова под своим выключателем."""
from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
KOLONKA = HERE.parent / 'overlay_po_poisku.py'
SHAG_CM = 5.0                                               # точка каждые 5 см стены — как у подгонки vetka_fit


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
    'po_granyam', 'pokryto', 'pokryto_v_zone'}. Пишет только в `out_dir` (своя папка, не opus/overlay). Исключений не бросает."""
    net = {'est': None, 'prichina': None, 'na_linii': None, 'po_granyam': None, 'pokryto': None, 'pokryto_v_zone': None}
    try:
        if 'scale_px_per_unit_cm' not in fit:
            return dict(net, prichina='измерить нельзя: у привязки нет масштаба')
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / 'walls.csv').unlink(missing_ok=True)         # прошлый замер в этой же папке не должен сойти за новый
        pp, fp = out / 'plan-vhod.json', out / 'privyazka.json'
        pp.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
        fp.write_text(json.dumps(fit, ensure_ascii=False, default=float), encoding='utf-8')
        r = subprocess.run([py or sys.executable, '-B', '-I', str(KOLONKA), '--snap', str(snap_dir), '--plan', str(pp), '--sheet', str(sheet),
                            '--out', str(out), '--fit', str(fp)], capture_output=True, text=True, timeout=timeout_s)
        if r.returncode != 0:
            return dict(net, prichina='измерить нельзя: сбой замера rc=%d %s' % (r.returncode, (r.stderr or r.stdout)[-200:].replace('\n', ' ')))
        kol = json.loads(r.stdout.strip().splitlines()[-1])
        if kol.get('на_линии') is None:
            return dict(net, prichina='измерить нельзя: %s' % (kol.get('причина') or kol.get('overlay_status')))
        res = dict(net, na_linii=kol['на_линии'], pokryto=kol['покрыто'], pokryto_v_zone=kol['покрыто_в_зоне'])
        on = dolya_po_granyam(out / 'walls.csv')
        if on is None:
            return dict(res, prichina='измерить нельзя: нет таблицы стен')
        cfg = json.loads((Path(snap_dir) / 'overlay_status_config.json').read_text(encoding='utf-8'))
        est = leglo(on, res['pokryto'], res['pokryto_v_zone'], cfg)
        return dict(res, po_granyam=round(on, 3), est=est, prichina=None if est else 'мимо: на линиях %.2f (по граням), покрыто %.2f, в зоне квартиры %.2f' % (on, res['pokryto'], res['pokryto_v_zone']))
    except Exception as e:  # noqa: BLE001 — замер не должен ронять сборку тура: «измерить нельзя»
        if type(e).__name__ == 'TolkoSalad':           # отказ сторожа пачки в дочернем процессе — не «шаг не вышел»
            raise
        return dict(net, prichina='измерить нельзя: %s: %s' % (type(e).__name__, str(e)[:160]))
