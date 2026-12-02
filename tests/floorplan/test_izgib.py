"""Изгиб страницы поверх поиска формы (T-20261202-7; `vypryamlenie.izgib_stranicy`, `fun_fit2`, встройка в `poisk_dlya_shaga1` под `vkl_izgib`; план try-podtyazhka-sten-01 § 19 ч. 2).
Синтетика как в test_poisk_formy (прямоугольник 8×6 м, две внутренние стены крестом; лист 560×640 px, полосы 10 px). Изогнутый лист рисуется НЕ моделью изгиба:
правая половина страницы поднята параболой h = k·(x − x0)² над столом, точка проецируется из центра листа (фокус 700 px), дуга сжимается по длине — модели кода (кубика, сгиб с мягким максимумом) другие.
«хороший молчит / плохой ловит»: изогнутый лист — изгиб находится, отображение ≈ настоящее (≪ плоского), стены на выправленном листе прямые (все на чернилах), chamfer падает; ровный лист — изгиб не берётся
(прогиб ≈ 0 или балл не вырос); выключатель ВЫКЛ — `poisk_dlya_shaga1` побайтно как без изгиба и `izgib_stranicy` не зовётся; в правилах репозитория ВЫКЛ."""
import math
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import vypryamlenie as V  # noqa: E402

from test_poisk_formy import FIT, RV, SHAPE, WALLS, _plan, _px, _sheet  # noqa: E402

RVI = dict(RV, vkl_izgib=True)
ID = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def _gnut(P, k=0.002, x0=320.0, f=700.0):
    """настоящий изгиб (не модель кода): правее x0 страница поднята h = k·(x − x0)²; длина вдоль страницы сохраняется (дуга → проекция короче), центральная проекция из центра листа."""
    P = np.asarray(P, float)
    H, W = SHAPE
    c = np.array([(W - 1) / 2.0, (H - 1) / 2.0])
    xs = np.linspace(0, 1200, 12001)
    dz = np.where(xs > x0, 2 * k * (xs - x0), 0.0)
    xp = np.concatenate([[0.0], np.cumsum(0.5 * (1 / np.sqrt(1 + dz[1:] ** 2) + 1 / np.sqrt(1 + dz[:-1] ** 2)) * np.diff(xs))])
    x = np.interp(P[:, 0], xs, xp)
    h = np.where(P[:, 0] > x0, k * (P[:, 0] - x0) ** 2, 0.0)
    q = np.stack([x, P[:, 1]], 1)
    return c + (q - c) / (1.0 - h / f)[:, None]


def _sheet_gnut():
    img = np.full(SHAPE, 255, np.uint8)
    for _i, a, b in WALLS:
        t = np.linspace(0, 1, 400)[:, None]
        pts = _gnut(_px(np.array(a, float) + (np.array(b, float) - np.array(a, float)) * t))
        cv2.polylines(img, [np.round(pts).astype(np.int32)], False, 0, 10, cv2.LINE_AA)
    return img


def _fit2():
    return dict(FIT, gomografiya=ID, poisk={'tip': 'proba'})


def test_izognutyj_list_izgib_nahoditsya():
    """изогнутый лист, старт — плоское положение (верное слева): изгиб берётся (балл выше и поиска, и плоской поправки), прогиб заметный, chamfer план→лист падает;
    отображение — в ≤ 2 px в среднем от настоящего и вдвое ближе плоского; на выправленном листе стены прямые: доля точек стен на чернилах ≥ 0,99 и не ниже плоского."""
    g = _sheet_gnut()
    fit3 = V.izgib_stranicy(_plan(), g, FIT, _fit2(), RVI)
    assert fit3 is not None, (V.izgib_stranicy.prichina, V.izgib_stranicy.info)
    inf = fit3['poisk']['izgib']
    assert fit3['izgib']['progib_px'] >= 5.0 and inf['ball_izgib'] >= max(inf['ball_poisk'], inf['ball_ploskij']) + RVI['izgib_prirost_ball']
    assert inf['metriki_izgib']['chamfer_plan_list'] < inf['metriki_poisk']['chamfer_plan_list']
    g2, _kt, fun = V.list_po_fit2(g, fit3, RVI)
    g_flat, _k2, _f2 = V.list_po_fit2(g, _fit2(), RVI)
    d_iz, d_flat = V.dolya_na_chernilah(_plan(), g2, FIT), V.dolya_na_chernilah(_plan(), g_flat, FIT)
    assert d_iz >= 0.99 and d_iz >= d_flat, (d_flat, d_iz)
    t = np.linspace(0.05, 0.95, 12)[:, None]
    ss = np.concatenate([_px(np.array(a, float) + (np.array(b, float) - np.array(a, float)) * t) for _i, a, b in WALLS])
    err = np.hypot(*(fun(ss) - _gnut(ss)).T)
    err0 = np.hypot(*(ss - _gnut(ss)).T)
    assert err.mean() <= 2.0 and err.mean() <= 0.5 * err0.mean(), (err.mean(), err0.mean())
    assert np.allclose(V.fun_fit2(fit3)(ss), fun(ss))


def test_rovnyj_list_izgib_nol():
    """ровный лист и верное положение: изгиб не берётся (прогиб ≈ 0 или балл не вырос), причина названа."""
    assert V.izgib_stranicy(_plan(), _sheet(), FIT, _fit2(), RVI) is None
    pr = V.izgib_stranicy.prichina
    assert pr and ('изгиб ≈ 0' in pr or 'балл не вырос' in pr), pr


def test_vyklyuchatel_vykl_pobajtno(monkeypatch, tmp_path):
    """в правилах репозитория vkl_izgib ВЫКЛ; при ВЫКЛ `poisk_dlya_shaga1` не зовёт изгиб и выдаёт то же, что без ключа (лист повёрнут на 90° — поиск берётся)."""
    assert V.load_rules()['vkl_izgib'] is False
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    r0 = V.poisk_dlya_shaga1(_plan(), gr, FIT, {k: v for k, v in RV.items() if k != 'vkl_izgib'}, rabota=tmp_path / 'a')

    def nelzya(*a, **k):
        raise AssertionError('изгиб при ВЫКЛ')
    monkeypatch.setattr(V, 'izgib_stranicy', nelzya)
    r1 = V.poisk_dlya_shaga1(_plan(), gr, FIT, dict(RV, vkl_izgib=False), rabota=tmp_path / 'b')
    assert r0 is not None and r1 is not None
    assert r0['g2'].tobytes() == r1['g2'].tobytes() and r0['fit2'] == r1['fit2'] and r0['poisk_info'] == r1['poisk_info']
    assert 'izgib' not in r1['fit2'] and (tmp_path / 'a' / 'list-poisk.png').read_bytes() == (tmp_path / 'b' / 'list-poisk.png').read_bytes()


def test_fun_fit2_bez_izgiba_gomografiya():
    """fit2 без 'izgib' — отображение ровно гомография (потребители наложения не меняются)."""
    Hm = [[1.02, 0.01, 3.0], [-0.02, 0.99, -4.0], [1e-5, -2e-5, 1.0]]
    P = np.array([[10.0, 20.0], [300.0, 200.0], [600.0, 500.0]])
    assert np.array_equal(V.fun_fit2({'gomografiya': Hm})(P), V._fun_H(Hm)(P))
    assert math.isclose(float(V._kubika(np.array([0.0, 1.0]), 0.3, -0.2)[0].max()), 0.0, abs_tol=1e-12)
