"""Один сторож «привязка вырождена» (план стянут в точку) для подтяжки и статуса наложения (T-20261204-52, совет 218 § 2).
`vetka_fit.fit` ищет без нижней границы масштаба: точки плана могут стянуться в одно тёмное пятно — остаток 0, доля на чернилах 1,0 (урок N05: «легло» 43 из 43).
Пороги — `etazhi/rules/podtyazhka.json` (`privyazka_dolya_lista_min`, `privyazka_ostatok_min_px`), своих чисел нет. Чистая, только стандартная библиотека."""
from __future__ import annotations

import json
import os

UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}
HERE = os.path.dirname(os.path.abspath(__file__))
PRAVILA = (os.path.join(HERE, 'podtyazhka.json'), os.path.join(HERE, '..', '..', 'rules', 'podtyazhka.json'))    # рядом (плоская копия) или в репо


def porogi() -> dict:
    """числа правил подтяжки. Нет файла — ошибка: включённый сторож без порогов не должен молча пропускать всё."""
    for p in PRAVILA:
        if os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                return json.load(f)
    raise FileNotFoundError('нет podtyazhka.json для сторожа привязки: %s' % ', '.join(PRAVILA))


def vyrozhdena(plan: dict, fit: dict, R: dict, ostatok: bool = True) -> tuple:
    """(числа, причина | None, (ширина, высота плана в см)). Числа None — судить не по чему (нет стен, масштаба или размера листа).
    (а) рамка плана в px < `privyazka_dolya_lista_min` площади листа; (б) остаток < `privyazka_ostatok_min_px` при доле на чернилах 1,0 — только при `ostatok`.
    Статус наложения зовёт без (б): на чистом чертеже верная привязка тоже даёт остаток 0 (048: остаток 0,02, доля 1,0, план 39 % листа)."""
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    pts = [(float(p[0]) * k, float(p[1]) * k) for lv in plan.get('levels') or [] for w in lv.get('walls') or [] for p in (w['from'], w['to'])]
    if not pts or 'scale_px_per_unit_cm' not in fit or not fit.get('sheet_px'):
        return None, None, None
    W, H = fit['sheet_px']
    s = float(fit['scale_px_per_unit_cm'])
    pw = max(p[0] for p in pts) - min(p[0] for p in pts)
    ph = max(p[1] for p in pts) - min(p[1] for p in pts)
    dolya = pw * s * ph * s / max(float(W * H), 1.0)
    res_, inl = fit.get('residual_mean_px_capped'), fit.get('inliers_share_le_3px')
    chisla = {'plan_px': [round(pw * s, 1), round(ph * s, 1)], 'list_px': [W, H], 'dolya_lista': round(dolya, 4), 'masshtab_px_cm': s,
              'ostatok_px': res_, 'dolya_na_chernilah': inl}
    prichina = None
    if dolya < R['privyazka_dolya_lista_min']:
        prichina = 'план занимает %.2f %% листа — меньше %g %%' % (100 * dolya, 100 * R['privyazka_dolya_lista_min'])
    elif ostatok and res_ is not None and inl is not None and res_ < R['privyazka_ostatok_min_px'] and inl >= 1.0:
        prichina = 'вырожденная подгонка: остаток %s px при доле на чернилах 1,0' % res_
    return chisla, prichina, (pw, ph)
