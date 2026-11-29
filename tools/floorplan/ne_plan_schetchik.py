#!/usr/bin/env python3
"""Счётчик отказов «это не план» и «вероятно ложных» (ответ советника 105, TG 2380, 29.11) — строка для обхода директора раз в 30 мин.

Читает журналы заданий `<база>/<задание>/<прогон>/ne-plan-zhurnal.json` (пишет `try_etazhi.ne_plan_step`; при «Всё равно попробовать» дописывается `poprobyval`)
и `result.json` рядом (есть — читатель дошёл до готового плана). Ничего не пишет, сети нет, в код /try не вмешивается.

  отказ              — `ne_plan.otkaz` истина; путь — `ne_plan.put`: «kod+chitatel» или «kind» (вид — `chitatel_plan.kind`, в строке пути: kind:<вид>);
  обойдён            — отказ + `poprobyval` (человек нажал «Всё равно попробовать»);
  вероятно ложный    — обойдён И рядом есть `result.json` (читатель дошёл до готового плана — это не «не план» и не пустое чтение).
Порог отката ВТОРОГО пути (`kind_refusal.enabled: false` сразу, без вопроса, и строкой владельцу): ложных среди отказов путём kind L ≥ 2 за сутки
или L/M > 5 % при M ≥ 20 (M — отказы путём kind за сутки). Отдельно считаем и ложные первого пути (kod+chitatel) — они порог отката kind не двигают, но видны в строке.
Запуск: `ne_plan_schetchik.py <база заданий> [--hours 24] [--json]`; код выхода 3 — порог отката достигнут."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

L_ABS = 2          # ложных путём kind за окно → откат
L_SHARE = 0.05     # доля ложных среди отказов путём kind …
M_MIN = 20         # … при отказах путём kind не меньше


def _load(p: Path):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def zapisi(base, now: float | None = None, hours: float = 24.0) -> list[dict]:
    """Отказы за окно: [{'zadanie', 'put', 'kind', 'plan', 'kod', 'poprobyval', 'gotovo', 'mtime'}]."""
    now = time.time() if now is None else now
    out = []
    for z in sorted(Path(base).glob('*/*/ne-plan-zhurnal.json')):
        try:
            mt = z.stat().st_mtime
        except OSError:
            continue
        if now - mt > hours * 3600:
            continue
        j = _load(z)
        np_ = (j or {}).get('ne_plan') or {}
        if not np_.get('otkaz'):
            continue
        ch = (j or {}).get('chitatel_plan') or {}
        kod = np_.get('kod') or {}
        out.append({'zadanie': z.parent.parent.name, 'put': np_.get('put'), 'kind': ch.get('kind'), 'plan': ch.get('plan'),
                    'kod': 'не план' if (kod.get('ne_plan') or kod.get('photo')) else ('план' if kod else None),
                    'poprobyval': bool(j.get('poprobyval')), 'gotovo': (z.parent / 'result.json').exists(), 'mtime': mt})
    return out


def schet(zs: list[dict]) -> dict:
    kind = [z for z in zs if z['put'] == 'kind']
    obojdeno = [z for z in zs if z['poprobyval']]
    lozh = [z for z in obojdeno if z['gotovo']]
    lk = [z for z in lozh if z['put'] == 'kind']
    n, m, k, l_, lk_n = len(zs), len(kind), len(obojdeno), len(lozh), len(lk)
    otkat_ = lk_n >= L_ABS or (m >= M_MIN and lk_n / m > L_SHARE)
    return {'otkazov': n, 'kind': m, 'obojdeno': k, 'veroyatno_lozhnyh': l_, 'lozhnyh_kind': lk_n, 'otkat': bool(otkat_),
            'lozhnye': [{x: z[x] for x in ('zadanie', 'put', 'kind', 'plan', 'kod')} for z in lozh]}


def stroka(s: dict, hours: float = 24.0) -> str:
    t = 'отказов %d, из них путём kind %d, обойдено %d, вероятно ложных %d (из них путём kind %d) за %g ч' % (
        s['otkazov'], s['kind'], s['obojdeno'], s['veroyatno_lozhnyh'], s['lozhnyh_kind'], hours)
    if s['otkat']:
        t += ' — ПОРОГ ОТКАТА: kind_refusal.enabled → false сразу и строкой владельцу'
    return t


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('base')
    ap.add_argument('--hours', type=float, default=24.0)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    s = schet(zapisi(a.base, hours=a.hours))
    print(json.dumps(s, ensure_ascii=False, indent=1) if a.json else stroka(s, a.hours))
    return 3 if s['otkat'] else 0


if __name__ == '__main__':
    sys.exit(main())
