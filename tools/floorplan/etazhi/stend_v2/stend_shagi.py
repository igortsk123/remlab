"""Стенд v2 — шаг подтяжки чёрным ящиком: f(plan, g, fit, sheet) → (план после, привязка после, журнал).
net — «ничего не трогать» (минус-контроль: ошибка = заданная, порча 0, охват 0); ideal — «идеальная подтяжка» (плюс-контроль: каждая стена ровно
на истину, порча 0, улучшено 100 %); podtyazhka — `podtyazhka.podtyanut` из указанного worktree (правила его json + поправки --R);
modul:func — своя фабрика func(wt, R_over) → f из модуля в worktree (для будущих шагов v2)."""
import copy
import importlib
import sys

import numpy as np

import stend_geom as G


def net(wt=None, R_over=None):
    def f(case, plan, g, fit, sheet, ist):
        return plan, fit, {}
    return f


def ideal(wt=None, R_over=None):
    def f(case, plan, g, fit, sheet, ist):
        p = copy.deepcopy(plan)
        k = G.k_plana(p)
        L0 = {i: float(np.hypot(*(ab[1] - ab[0]))) for i, ab in G.steny_cm(p).items()}
        for w in p['levels'][0]['walls']:
            if w['id'] in ist:
                A, B = G.iz_px(fit, np.array(ist[w['id']]))
                w['from'], w['to'] = [float(v) for v in A / k], [float(v) for v in B / k]
        L1 = {i: float(np.hypot(*(ab[1] - ab[0]))) for i, ab in G.steny_cm(p).items()}
        for o in p['levels'][0].get('openings', []) or []:                 # проём держит долю своей стены
            w = o.get('wall')
            if w in L0 and L0[w] > 1e-9:
                r = L1[w] / L0[w]
                o['offset'] = float(o.get('offset') or 0) * r
                o['width'] = float(o.get('width') or 0) * r
        return p, fit, {}
    return f


def podtyazhka(wt, R_over=None):
    for sub in ('tools/floorplan', 'tools/floorplan/etazhi', 'tools/floorplan/etazhi/steny'):
        sys.path.insert(0, wt.rstrip('/') + '/' + sub)
    P = importlib.import_module('podtyazhka')
    R = dict(P.load_rules(wt.rstrip('/') + '/tools/floorplan/etazhi/rules/podtyazhka.json'), **(R_over or {}))

    def f(case, plan, g, fit, sheet, ist):
        p2, zh = P.podtyanut(copy.deepcopy(plan), g, dict(fit), R, sheet=sheet)
        z0 = zh.get('shag0') or {}
        return p2, (z0.get('fit') or fit), {'svodka': zh.get('svodka'), 'fit_shag0': z0.get('fit'), 'stroka': P.stroka(zh.get('svodka') or {})}
    return f


def fabrika(imya, wt=None, R_over=None):
    if imya in ('net', 'ideal', 'podtyazhka'):
        return globals()[imya](wt, R_over)
    mod, fn = imya.split(':')
    if wt:
        for sub in ('tools/floorplan', 'tools/floorplan/etazhi'):
            sys.path.insert(0, wt.rstrip('/') + '/' + sub)
    return getattr(importlib.import_module(mod), fn)(wt, R_over)
