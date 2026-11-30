"""Замер толщины стен по пикселям листа (T-20261130-tolshchina-po-pikselyam, план try-tolshchina-po-pikselyam-01).
Парами «хороший молчит / плохой ловит» на синтетических листах (генератор tolshchina_sintez; листов в репозитории нет — test_no_frozen_sheets_in_repo).
Привязка в тестах задана точно (масштаб s, сдвиг = смещение генератора): проверяется ЗАМЕР, а не vetka_fit."""
import copy
import json
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
import tolshchina as T  # noqa: E402
import tolshchina_sintez as SZ  # noqa: E402

S = 1.0  # px на см


def _plan():
    """Комната 600×400 см: 4 наружные (kind exterior), перегородка по x=300 (interior) с окном и без, Т-стык."""
    W = [
        {'id': 'n', 'from': [0, 0], 'to': [600, 0], 'kind': 'exterior', 'thickness': 40},
        {'id': 'e', 'from': [600, 0], 'to': [600, 400], 'kind': 'exterior', 'thickness': 40},
        {'id': 's', 'from': [600, 400], 'to': [0, 400], 'kind': 'exterior', 'thickness': 40},
        {'id': 'w', 'from': [0, 400], 'to': [0, 0], 'kind': 'exterior', 'thickness': 40},
        {'id': 'p', 'from': [300, 0], 'to': [300, 400], 'kind': 'interior', 'thickness': 15},
    ]
    return {'units': 'cm', 'levels': [{'id': 'L1', 'walls': W, 'openings': [{'id': 'o1', 'wall': 'n', 'offset': 100, 'width': 90, 'type': 'window'}],
                                         'rooms': []}]}


def _list(stil, truth, kak=None, pen=2, shtrih_kontur=True):
    plan = _plan()
    img, _, (ox, oy) = SZ.render(plan, stil, S, truth, 7, kontur_pen=pen, shtrih_kontur=shtrih_kontur)
    if kak:
        img = SZ.portit(img, kak, 7)
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return plan, g, {'scale_px_per_unit_cm': S, 'shift_px': [ox, oy]}


def _izmer(stil, truth, **kw):
    plan, g, fit = _list(stil, truth, **kw)
    p2, otch = T.tolshchina_v_plan(plan, g, fit)
    return p2, {o['id']: o for o in otch}


TRUTH = {'n': 0.30, 'e': 0.30, 's': 0.30, 'w': 0.30, 'p': 0.12}


def test_horoshiy_zalivka_tochno():
    """Хороший: залитая рисовка → толщина в пределах 2 см у каждой стены, ok=True."""
    p2, o = _izmer('zalivka', TRUTH)
    w = {x['id']: x for x in p2['levels'][0]['walls']}
    for wid, t in TRUTH.items():
        assert w[wid]['thickness_px_ok'] is True, (wid, o[wid])
        assert abs(w[wid]['thickness_px'] - t) <= 0.02, (wid, w[wid]['thickness_px'], t)


def test_vse_vidy_v_predelah():
    """Все 4 вида листа дают верное число (серая, контур, штриховка) — а не только залитая."""
    for stil in ('seraya', 'kontur', 'shtrihovka'):
        p2, o = _izmer(stil, TRUTH)
        got = [(x['id'], x.get('thickness_px')) for x in p2['levels'][0]['walls'] if x.get('thickness_px_ok')]
        assert len(got) >= 3, (stil, o)
        for wid, v in got:
            assert abs(v - TRUTH[wid]) <= 0.03, (stil, wid, v, TRUTH[wid])


def test_plohoy_kontur_ne_pero():
    """Плохой ловится: контурный лист (две линии, тёмное = перо, внутри бумага). Наивная мерка «ширина тёмного через ось» врёт на 15–45 см,
    замер видит вид «контур» и меряет расстояние между НАРУЖНЫМИ краями — не перо."""
    p2, o = _izmer('kontur', TRUTH, pen=2)
    assert o['n']['vid'] == 'kontur', o['n']
    assert o['n']['ok'] and abs(o['n']['thickness_m'] - 0.30) <= 0.03


def test_stena_v_vozduhe_ne_merim():
    """Плохой ловится: стена плана там, где на листе пусто (агент выдумал) → ok=False, thickness_px нет."""
    plan, g, fit = _list('zalivka', TRUTH)
    plan['levels'][0]['walls'].append({'id': 'air', 'from': [100, 100], 'to': [250, 100], 'kind': 'interior', 'thickness': 15})
    p2, otch = T.tolshchina_v_plan(plan, g, fit)
    o = {x['id']: x for x in otch}
    w = {x['id']: x for x in p2['levels'][0]['walls']}
    assert not o['air']['ok']
    assert 'thickness_px' not in w['air'] or w['air']['thickness_px_ok'] is False


def test_okno_ne_portit():
    """Хороший молчит: окно в стене n (offset 100..190) не искажает толщину этой стены."""
    p2, o = _izmer('zalivka', TRUTH)
    assert o['n']['ok'] and abs(o['n']['thickness_m'] - 0.30) <= 0.02


def test_t_styk_perekladyvaetsya():
    """Хороший молчит: у Т-стыка перегородки с наружными сечения не берутся (стык ±0,5 м) — перегородка измеряется по своей длине, не по наружной."""
    p2, o = _izmer('zalivka', TRUTH)
    assert o['p']['ok'] and abs(o['p']['thickness_m'] - 0.12) <= 0.02


def test_dvoynaya_liniya_ne_ok():
    """Плохой ловится: рядом вторая линия (двойная линия БТИ) → ok=False (ответ 131: не «лечим» до мерки)."""
    plan, g, fit = _list('zalivka', TRUTH)
    ox, oy = fit['shift_px']
    x = int(round(300 * S + ox + 22))   # вторая тёмная линия 22 см от оси перегородки
    cv2.line(g, (x, int(oy + 20)), (x, int(oy + 380)), 20, 5)
    p2, otch = T.tolshchina_v_plan(plan, g, fit)
    o = {x_['id']: x_ for x_ in otch}
    assert not o['p']['ok'], o['p']


def test_malo_sechenii_n_menshe_5():
    """Плохой ловится: короткая стена, n < 5 сечений → ok=False (не пишем уверенное число по горстке)."""
    plan, g, fit = _list('zalivka', TRUTH)
    plan['levels'][0]['walls'].append({'id': 'short', 'from': [300, 150], 'to': [300, 215], 'kind': 'interior', 'thickness': 15})
    p2, otch = T.tolshchina_v_plan(plan, g, fit)
    o = {x['id']: x for x in otch}
    assert o['short']['ok'] in (False, None)


def test_bolshoy_razbros_ne_ok():
    """Плохой ловится: толщина «ползёт» вдоль стены (клин) → разброс > 0,08 м → ok=False."""
    plan, g, fit = _list('zalivka', TRUTH)
    ox, oy = fit['shift_px']
    g[:] = 245
    for y in range(20, 380):
        half = int(round((6 + 20 * (y - 20) / 360.0) / 2.0 * 2))   # ширина 0,06 → 0,26 м вдоль стены
        g[int(oy + y), int(300 * S + ox) - half:int(300 * S + ox) + half + 1] = 20
    p2, otch = T.tolshchina_v_plan(plan, g, fit)
    o = {x['id']: x for x in otch}
    assert not o['p']['ok'], o['p']


def test_vid_ne_opredelyon_pustoy_list():
    """Плохой ловится: лист без контраста (чистая бумага) → вид не определён: thickness_px_n=0, thickness_px_ok=False, числа нет."""
    plan, g, fit = _list('zalivka', TRUTH)
    g[:] = 245
    p2, otch = T.tolshchina_v_plan(plan, g, fit)
    for w in p2['levels'][0]['walls']:
        assert w.get('thickness_px_ok') is not True
        assert 'thickness_px' not in w


def test_slabyy_kontrast_ne_ok():
    """Плохой ловится: бледный лист (контраст стены ~33 из 255, как фото со складками) → вид определяется, число есть, но ok=False («слабо»)."""
    plan, g, fit = _list('zalivka', TRUTH)
    g2 = (245 - (245.0 - g) * 0.15).astype(np.uint8)
    p2, otch = T.tolshchina_v_plan(plan, g2, fit)
    for o in otch:
        assert o['ok'] is not True, o


def test_tonkaya_v_pikselyah_ne_ok():
    """Плохой ловится: стена в 3 px (масштаб 0,25 px/см, стена 0,12 м) — разрешения мало, ±1 px = ±4 см, число не принимаем."""
    plan = _plan()
    img, _, (ox, oy) = SZ.render(plan, 'zalivka', 0.25, TRUTH, 7)
    p2, otch = T.tolshchina_v_plan(plan, img, {'scale_px_per_unit_cm': 0.25, 'shift_px': [ox, oy]})
    o = {x['id']: x for x in otch}
    assert o['p']['ok'] is not True, o['p']


def test_tolshchina_lista_naruzhnye():
    """Хороший: 4 наружные ok-стены с одной толщиной → tolshchina_lista.exterior ≈ 0,30, n_ext 4; перегородка одна (< 3) → interior не пишем."""
    p2, o = _izmer('zalivka', TRUTH)
    lst = p2['tolshchina_lista']
    assert abs(lst['exterior'] - 0.30) <= 0.02 and lst['n_ext'] == 4, lst
    assert 'interior' not in lst and 'n_int' not in lst


def test_tolshchina_lista_razbros_ne_pishem():
    """Плохой ловится: разброс p90−p10 по виду > 0,06 м (наружные 0,10…0,40) → exterior в листе нет (А3 возьмёт агента, а не «среднюю по больнице»)."""
    plan, g, fit = _list('zalivka', {'n': 0.10, 'e': 0.20, 's': 0.30, 'w': 0.40, 'p': 0.12})
    p2, _ = T.tolshchina_v_plan(plan, g, fit)
    assert 'exterior' not in (p2.get('tolshchina_lista') or {}), p2.get('tolshchina_lista')


def test_tolshchina_lista_ustarevshaya_ne_ostayotsya():
    """Повторный проход по плану со старым tolshchina_lista: на пустом листе её нет."""
    plan, g, fit = _list('zalivka', TRUTH)
    p2, _ = T.tolshchina_v_plan(plan, g, fit)
    assert p2.get('tolshchina_lista')
    g[:] = 245
    p3, _ = T.tolshchina_v_plan(p2, g, fit)
    assert 'tolshchina_lista' not in p3


def test_pole_agenta_ne_trogaem():
    """thickness агента остаётся как был (в любых исходах)."""
    plan, g, fit = _list('zalivka', TRUTH)
    p2, _ = T.tolshchina_v_plan(plan, g, fit)
    old = {w['id']: w['thickness'] for w in plan['levels'][0]['walls']}
    assert {w['id']: w['thickness'] for w in p2['levels'][0]['walls']} == old


def test_ishodnyy_plan_ne_menyaetsya():
    """Вход не мутируется: функция возвращает копию."""
    plan, g, fit = _list('zalivka', TRUTH)
    before = copy.deepcopy(plan)
    T.tolshchina_v_plan(plan, g, fit)
    assert json.dumps(plan, sort_keys=True) == json.dumps(before, sort_keys=True)


def test_meters_i_mm_edinicy():
    """Единицы плана m/mm: число пишется в метрах и совпадает с сантиметровым планом."""
    plan, g, fit = _list('zalivka', TRUTH)
    p_cm, _ = T.tolshchina_v_plan(plan, g, fit)
    pm = copy.deepcopy(plan)
    pm['units'] = 'm'
    for w in pm['levels'][0]['walls']:
        w['from'] = [c / 100.0 for c in w['from']]
        w['to'] = [c / 100.0 for c in w['to']]
    for o in pm['levels'][0]['openings']:
        o['offset'] /= 100.0
        o['width'] /= 100.0
    fit_m = dict(fit, scale_px_per_unit_cm=S)   # scale — всегда px на СМ
    p_m, _ = T.tolshchina_v_plan(pm, g, fit_m)
    a = {w['id']: w.get('thickness_px') for w in p_cm['levels'][0]['walls']}
    b = {w['id']: w.get('thickness_px') for w in p_m['levels'][0]['walls']}
    assert a == b
