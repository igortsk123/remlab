"""Поиск формы плана на листе: поворот, наклон камеры, Б2 по углам и стыкам (T-20261202-4, rab-1 router; план try-podtyazhka-sten-01 § 17; tools/floorplan/etazhi/vypryamlenie.py).
Синтетика (листов в репозитории нет): прямоугольник 8×6 м, две внутренние стены крестом; лист 560×640 px, полосы стен 10 px.
«хороший молчит / плохой ловит»: верная привязка — поиск None; лист повёрнут на 90° и на 180° — поворот находится (отображение в ≤ 3 px); лист под наклоном (гомография) — находится, chamfer падает;
ложный центр (план вне листа, листа с фигурой нет) — None; Б2: узлы плана — 4 угла и 4 Т-стыка, углы находятся на смещённом листе; выключатели ВЫКЛ в правилах."""
import math
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import vypryamlenie as V  # noqa: E402

FIT = {'scale_px_per_unit_cm': 0.55, 'shift_px': [70.0, 80.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False}
SHAPE = (560, 640)
WALLS = [
    ('w1', (0, 0), (800, 0)), ('w2', (800, 0), (800, 600)), ('w3', (800, 600), (0, 600)), ('w4', (0, 600), (0, 0)),
    ('w5', (300, 0), (300, 600)), ('w6', (0, 250), (800, 250)),
]
RV = dict(V.load_rules(), vkl_poisk_formy=True)


def _plan():
    return {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': list(a), 'to': list(b), 'kind': 'exterior', 'thickness': 15.0} for i, a, b in WALLS], 'openings': []}]}


def _px(P):
    return np.asarray(P, float) * FIT['scale_px_per_unit_cm'] + np.array(FIT['shift_px'])


def _sheet():
    img = np.full(SHAPE, 255, np.uint8)
    for _i, a, b in WALLS:
        cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 0, 10, cv2.LINE_AA)
    return img


def _sample():
    t = np.linspace(0.05, 0.95, 12)[:, None]
    return np.concatenate([_px(np.array(a, float) + (np.array(b, float) - np.array(a, float)) * t) for _i, a, b in WALLS])


def test_verhnyaya_privyazka_poisk_molchit():
    """привязка верна: ничего заметно лучше нет — None, причина названа."""
    assert V.poisk_formy(_plan(), _sheet(), FIT, RV) is None
    assert V.poisk_formy.prichina and 'заметно лучше' in V.poisk_formy.prichina


def test_povernutyj_list_90_i_180_nahoditsya():
    """лист повёрнут на 90° и 180° (привязка прежняя, теперь неверная): поиск возвращает fit2, отображение плана совпадает с ожидаемым в пределах полосы стены (≤ 5 px в среднем: цена плоская внутри 10-px полосы; дальше уточняет шаг 1)."""
    g = _sheet()
    H, W = g.shape
    for code, f_exp in ((cv2.ROTATE_90_CLOCKWISE, lambda p: np.stack([H - 1 - p[:, 1], p[:, 0]], 1)), (cv2.ROTATE_180, lambda p: np.stack([W - 1 - p[:, 0], H - 1 - p[:, 1]], 1))):
        gr = cv2.rotate(g, code)
        fit2 = V.poisk_formy(_plan(), gr, FIT, RV)
        assert fit2 is not None, V.poisk_formy.prichina
        ss = _sample()
        err = np.hypot(*(V._fun_H(fit2['gomografiya'])(ss) - f_exp(ss)).T)
        assert err.mean() <= 5.0 and err.max() <= 9.0, (code, err.mean(), err.max())
        assert fit2['poisk']['metriki_posle']['iou'] > fit2['poisk']['metriki_do']['iou'] + 0.03


def test_naklon_kamery_gomografiya():
    """лист снят под углом (гомография: верх шире низа на ~12 %, сдвиг): поиск находит гомографию, chamfer план→лист падает, отображение — в ≤ 5 px в среднем от настоящего."""
    g = _sheet()
    src = np.float32([[0, 0], [639, 0], [639, 559], [0, 559]])
    dst = np.float32([[18, 22], [621, 10], [590, 548], [40, 530]])
    Hm = cv2.getPerspectiveTransform(src, dst)
    gp = cv2.warpPerspective(g, Hm, (SHAPE[1], SHAPE[0]), borderValue=255)
    fit2 = V.poisk_formy(_plan(), gp, FIT, RV)
    assert fit2 is not None, V.poisk_formy.prichina
    ss = _sample()
    exp = cv2.perspectiveTransform(ss.reshape(-1, 1, 2).astype(np.float32), Hm).reshape(-1, 2)
    err = np.hypot(*(V._fun_H(fit2['gomografiya'])(ss) - exp).T)
    assert err.mean() <= 5.0, err.mean()
    m = fit2['poisk']
    assert m['metriki_posle']['chamfer_plan_list'] < m['metriki_do']['chamfer_plan_list']


def test_anizotropiya_podobie_1_rastyazhenie_bolshe():
    """вытянутость = отношение сингулярных чисел локальной аффинной части: подобие (поворот, масштаб, сдвиг) → 1; растяжение по одной оси ×1,5 → 1,5 (живое 5c2F44: 1,4–1,5)."""
    bb = (0.0, 0.0, 600.0, 500.0)
    c, s = np.cos(0.3), np.sin(0.3)
    assert abs(V.anizotropiya([[2 * c, -2 * s, 40], [2 * s, 2 * c, -9], [0, 0, 1]], bb) - 1.0) < 1e-6
    assert abs(V.anizotropiya([[0.5, 0, 10], [0, 0.75, 20], [0, 0, 1]], bb) - 1.5) < 1e-6
    assert abs(V.anizotropiya([[0.75, 0, 10], [0, 0.5, 20], [0, 0, 1]], bb) - 1.5) < 1e-6


def test_slaboe_ili_vytyanutoe_polozhenie_ne_beryotsya_hot_i_luchshe_ishodnogo():
    """лист повёрнут на 180° (поиск находит; ±-контроль — тест выше): абсолютные страховки `poisk_ball_min` / `poisk_anizotropiya_max` — слишком строгие отказывают с причиной «слабое», в правилах по умолчанию — берётся.
    Живое 5c2F44 (T-20261202-6): исходная привязка вдвое крупнее листа, найденное «лучше» (балл −0,33 → 0,09, вытянутость 1,5) тянуло план за квартиру."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_180)
    ok = V.poisk_formy(_plan(), gr, FIT, RV)
    assert ok is not None, V.poisk_formy.prichina
    assert ok['poisk']['anizotropiya'] <= RV['poisk_anizotropiya_max'] and ok['poisk']['ball_posle'] >= RV['poisk_ball_min']
    for kl, val in (('poisk_ball_min', 1.5), ('poisk_anizotropiya_max', 0.9)):
        assert V.poisk_formy(_plan(), gr, FIT, dict(RV, **{kl: val})) is None
        assert V.poisk_formy.prichina and 'слабое' in V.poisk_formy.prichina, V.poisk_formy.prichina


def test_perspektiva_predel_ne_dopuskaet_skhlopyvaniya():
    """предел наклона и площади: сторож `_proverki_gom` отказывает гомографии с знаменателем вне предела и со схлопнутой рамкой."""
    Q = np.array([[0, 0], [100, 0], [100, 80], [0, 80]], float)
    c1 = Q.mean(0)
    assert V._proverki_gom(c1, 100.0, np.zeros(8), Q, RV) is None
    assert V._proverki_gom(c1, 100.0, np.array([0, 0, 0, 0, 0, 0, 1.9, 0.0]), Q, RV) is not None            # знаменатель вне 1,6×
    assert V._proverki_gom(c1, 100.0, np.array([-0.35, 0, 0, 0, -0.35, 0, 0, 0]), Q, RV) is not None         # площадь ×0,42


def test_b2_uzly_plana_ugly_i_stiki():
    """узлы плана: 4 угла контура и 4 Т-стыка крестом (w5, w6 упираются в контур), все с двумя стенами под углом; в центре — крест двух проходов (4 направления)."""
    nodes = V.uzly_plana(_plan(), FIT, RV)
    ugly = [n for n in nodes if n['ugol']]
    assert len(ugly) >= 9, len(ugly)
    for n in ugly:
        assert len(n['inc']) >= 2


def test_b2_ugly_nahodyatsya_na_smeshchyonnom_liste():
    """лист сдвинут на (6, −4) px: звезда осей стен каждого узла ложится на полосы, сдвиг пары ≈ (6, −4) в ≤ 2 px; пары собираются, TPS даёт f ≈ сдвиг в углах."""
    g = _sheet()
    g = cv2.warpAffine(g, np.float32([[1, 0, 6], [0, 1, -4]]), (SHAPE[1], SHAPE[0]), borderValue=255)
    ink = V._inkmask(g)
    S_plan = V.silhuet_plana(_plan(), FIT, g.shape, RV)
    fun, info = V.ugly_stiki_tps(_plan(), g, FIT, ink, S_plan, RV)
    assert fun is not None, info
    assert info['par'] >= 6
    P = np.array([n['p'] for n in V.uzly_plana(_plan(), FIT, RV) if n['ugol']])
    d = fun(P) - P
    assert np.hypot(*(d - np.array([6.0, -4.0])).T).mean() <= 2.0, d


def test_b2_net_uglov_otkaz():
    """лист пустой: пар нет, функция отказывает причиной, не падает."""
    g = np.full(SHAPE, 255, np.uint8)
    ink = V._inkmask(g)
    fun, info = V.ugly_stiki_tps(_plan(), g, FIT, ink, np.zeros(SHAPE, np.uint8), RV)
    assert fun is None and info.get('prichina')


def test_vyklyuchateli_v_pravilah():
    R = V.load_rules()
    assert R['vkl_poisk_formy'] is True and R['vkl_forma_b2'] is False and R.get('_why')  # поиск ВКЛ с 02.12 (владелец TG 3383/3384), Б2 ВЫКЛ


def test_figura_lista_nahodit_kvartiru_bez_polozheniya_plana():
    """ч. 3: фигура находится по листу и описанию плана БЕЗ положения: IoU с силуэтом плана по верной привязке высокий; лист повёрнут на 90° (привязка стала неверной) — фигура всё равно находится, IoU со старой привязкой низкий."""
    g = _sheet()
    op = V.opisanie_plana(_plan(), FIT, RV)
    mask, info = V.figura_lista(g, RV, op)
    assert mask is not None, info
    S = V.silhuet_plana(_plan(), FIT, g.shape, RV)
    iou = float(((mask > 0) & (S > 0)).sum()) / float(((mask > 0) | (S > 0)).sum())
    assert iou >= 0.85, iou
    gr = cv2.rotate(g, cv2.ROTATE_90_CLOCKWISE)
    mask2, _i2 = V.figura_lista(gr, RV, op)
    assert mask2 is not None
    S2 = V.silhuet_plana(_plan(), FIT, gr.shape, RV)
    iou2 = float(((mask2 > 0) & (S2 > 0)).sum()) / max(float(((mask2 > 0) | (S2 > 0)).sum()), 1.0)
    assert iou2 < iou - 0.2, (iou, iou2)


def test_figura_lista_pustoj_list_ne_najdena():
    """ч. 3: пустой лист и лист-сплошное-фото — фигуры нет (None с причиной), а не выдуманная."""
    op = V.opisanie_plana(_plan(), FIT, RV)
    mask, info = V.figura_lista(np.full(SHAPE, 255, np.uint8), RV, op)
    assert mask is None and info.get("prichina")
    mask, info = V.figura_lista(np.zeros(SHAPE, np.uint8), RV, op)
    assert mask is None


def test_figura_zamer_pishet_kadr_i_ne_menyaet_resheniya(tmp_path):
    """ч. 3: мерка пишет figura.png/figura.json и возвращает IoU; на сбое (плана нет) не бросает; решение поиска от неё не зависит."""
    g = _sheet()
    do = V.poisk_formy(_plan(), g, FIT, RV)
    out = V.figura_zamer(_plan(), g, FIT, RV, rabota=tmp_path)
    assert out["figura"] and out["iou_staroj"] >= 0.85
    assert (tmp_path / "figura.png").is_file() and (tmp_path / "figura.json").is_file()
    assert (V.poisk_formy(_plan(), g, FIT, RV) is None) == (do is None)
    bad = V.figura_zamer({"units": "cm", "levels": []}, g, FIT, RV)
    assert bad["figura"] is None


FIT_NEVERNYJ = {'scale_px_per_unit_cm': 0.2, 'shift_px': [300.0, 10.0], 'rot_deg': 90.0, 'rot_center_cm': None, 'flipy': False}


def test_poisk_po_figure_ne_zavisit_ot_staroj_privyazki():
    """ч. 3в: положение от фигуры листа — привязка (масштаб/сдвиг/поворот вдвое-втрое неверные) на результат не влияет: IoU силуэта ≥ 0,85 и доля стен в полосе допуска ≥ 0,8, как с верной привязкой."""
    g = _sheet()
    r1, i1 = V.poisk_po_figure(_plan(), g, RV, FIT)
    r2, i2 = V.poisk_po_figure(_plan(), g, RV, FIT_NEVERNYJ)
    assert r1 is not None and r2 is not None, (i1, i2)
    for r in (r1, r2):
        assert r['iou'] >= 0.85 and r['steny'] >= 0.8, (r['iou'], r['steny'])
    # найденный масштаб близок к истинному 0,55 px/см (а не к исходному неверному 0,2)
    assert abs(r2['fit_f']['scale_px_per_unit_cm'] * math.exp(r2['p'][0]) - 0.55) < 0.06


def test_poisk_po_figure_pustoj_list_none():
    """ч. 3в, контр-проба: пустой лист — фигуры нет, положение не придумывается."""
    r, info = V.poisk_po_figure(_plan(), np.full(SHAPE, 255, np.uint8), RV, FIT)
    assert r is None and info.get('prichina')


def test_poisk_po_figure_zakryvaet_proem_v_naruzhnoj_stene():
    """ч. 3в: окно/дверь в наружной стене (разрыв ≈ 1,6 м) не даёт зубца: фигура — полный прямоугольник квартиры, а пунктиром (ok=False) стали точки стены вектора на разрыве."""
    g = _sheet()
    a, b = _px((300, 0)), _px((520, 0))
    cv2.rectangle(g, (int(a[0]), int(a[1]) - 8), (int(b[0]), int(b[1]) + 8), 255, -1)
    r, info = V.poisk_po_figure(_plan(), g, RV, FIT)
    assert r is not None, info
    S = V.silhuet_plana(_plan(), FIT, g.shape, RV)
    F = r['F'] > 0
    assert float((F & (S > 0)).sum()) / float((F | (S > 0)).sum()) >= 0.85
    assert r['iou'] >= 0.85 and not r['ok'].all()


def test_pohozhest_priznaki_verny_vysoki_sdvinut_nizkie():
    """совет по похожести: три признака (IoU, BF контура, BF внутренних стен) у верно найденного положения ≥ 0,85, у вектора, сдвинутого на пол-квартиры, — заметно ниже; решений не меняет."""
    g = _sheet()
    r, info = V.poisk_po_figure(_plan(), g, RV, FIT)
    assert r is not None, info
    ok = V.pohozhest_priznaki(r, RV)
    assert ok['iou'] >= 0.85 and ok['bf_kontur'] >= 0.85 and ok['bf_vnutr'] >= 0.85, ok
    bad = dict(r, fun=lambda Q, f=r['fun']: np.asarray(f(Q), float) + np.array([150.0, 120.0]))
    pl = V.pohozhest_priznaki(bad, RV)
    assert pl['iou'] < ok['iou'] - 0.2 and pl['bf_kontur'] < ok['bf_kontur'] - 0.3 and pl['bf_vnutr'] < ok['bf_vnutr'] - 0.3, (ok, pl)


def test_vkl_figura_zamer_v_pravilah():
    assert V.load_rules().get("vkl_figura_zamer") is True


def test_figura_lista_serye_steny_zalivkoj():
    """ч. 3б: стены сплошной серой заливкой (тон 137, чернила их не берут) — фигура находится по пику тона; IoU с планом по верной привязке ≥ 0,8."""
    img = np.full(SHAPE, 255, np.uint8)
    for _i, a, b in WALLS:
        cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 137, 10)
    op = V.opisanie_plana(_plan(), FIT, RV)
    mask, info = V.figura_lista(img, RV, op)
    assert mask is not None, info
    S = V.silhuet_plana(_plan(), FIT, img.shape, RV)
    assert float(((mask > 0) & (S > 0)).sum()) / float(((mask > 0) | (S > 0)).sum()) >= 0.8


def test_tona_zalivki_ne_beryot_fon():
    """ч. 3б: мода листа (фон) пиком заливки не считается: лист целиком серый 192 с редкими тёмными линиями — пик 192 не берётся."""
    img = np.full(SHAPE, 192, np.uint8)
    cv2.line(img, (50, 50), (500, 50), 90, 9)
    masks = V._tona_zalivki(img, SHAPE[0], SHAPE[1], RV)
    assert all(int((m > 0).mean()) == 0 or abs(int(img[m > 0].mean()) - 192) > 8 for m in masks)
