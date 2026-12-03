"""Фигура целиком по графу (T-20261202-14b; `tools/floorplan/etazhi/figura_graf.py`, план try-podtyazhka-sten-01 § 21): синтетика без внешних файлов.

Лист рисуем кодом из тех же стен, что вектор: толстые полосы на белом, потом смещаем, увеличиваем, добавляем «мебель» и сравниваем.
  • граф вектора: коробка с перегородкой — узлы Г и Т, соосные стены без развилки — одно ребро;
  • тот же план на листе (другой масштаб, сдвиг, мебель) → «похожесть» ≥ порога gr_porог, пары узлов найдены, положение подобия сходится с истиной;
  • чужая планировка (другая связность) на том же листе → ниже порога, «похожесть» не завышена;
  • лист пустой/белый → «не найдена», без исключения; функции чистые: план и лист после вызова те же;
  • `vkl_graf` в правилах ВЫКЛ (код проба, в /try не встроен); включён в правилах → test_vykl_po_umolchaniyu красный;
  • ИЗВЕСТНАЯ НЕУСТОЙЧИВОСТЬ (xfail, не strict): граф листа на идеальной синтетике в части вариантов масштаба/сдвига теряет перегородку — см. причину в тесте.
  Тесты идут в job `floorplan` (pytest папкой tests/floorplan; нужен pygmtools — в requirements-ci-floorplan.txt); без pygmtools/cv2/scipy — пропуск (importorskip).
"""
import copy
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
cv2 = pytest.importorskip('cv2')
pytest.importorskip('pygmtools')
pytest.importorskip('scipy')
import figura_graf as FG  # noqa: E402

TOL = 0.2          # толщина стены вектора, м
PX_M = 150         # px на метр листа


def plan_kvartira():
    """коробка 6×4 м, перегородка по x=3.5 насквозь (Т сверху и снизу), поперечная от неё вправо на y=2.2 (Т)."""
    W = [('w1', (0, 0), (3.5, 0)), ('w2', (3.5, 0), (6, 0)), ('w3', (6, 0), (6, 2.2)), ('w4', (6, 2.2), (6, 4)), ('w5', (6, 4), (3.5, 4)), ('w6', (3.5, 4), (0, 4)),
         ('w7', (0, 4), (0, 0)), ('w8', (3.5, 0), (3.5, 4)), ('w9', (3.5, 2.2), (6, 2.2))]
    return {'units': 'm', 'levels': [{'walls': [{'id': i, 'from': list(a), 'to': list(b), 'thickness': TOL} for i, a, b in W], 'openings': []}]}


def plan_chuzhoj():
    """другая связность: две параллельные длинные стены и три коротких перемычки (лесенка), без коробки."""
    W = [('c1', (0, 0), (8, 0)), ('c2', (0, 1.6), (8, 1.6)), ('c3', (1, 0), (1, 1.6)), ('c4', (4, 0), (4, 1.6)), ('c5', (7, 0), (7, 1.6))]
    return {'units': 'm', 'levels': [{'walls': [{'id': i, 'from': list(a), 'to': list(b), 'thickness': TOL} for i, a, b in W], 'openings': []}]}


def narisovat(plan, shape=(760, 1100), x0=120, y0=110, px_m=PX_M, mebel=True, seed=3):
    g = np.full(shape, 255, np.uint8)
    for w in plan['levels'][0]['walls']:
        a = np.array(w['from'], float) * px_m + [x0, y0]
        b = np.array(w['to'], float) * px_m + [x0, y0]
        cv2.line(g, tuple(np.round(a).astype(int)), tuple(np.round(b).astype(int)), 0, int(round(w['thickness'] * px_m)), cv2.LINE_8)
    if mebel:                                           # «мебель»: тонкие прямоугольники внутри комнат (не стены)
        for (px, py, sx, sy) in ((0.6, 0.5, 1.2, 0.5), (4.1, 0.6, 0.8, 0.8), (0.6, 2.8, 1.5, 0.6), (4.2, 2.9, 1.2, 0.6)):
            p = (int(x0 + px * px_m), int(y0 + py * px_m))
            cv2.rectangle(g, p, (p[0] + int(sx * px_m), p[1] + int(sy * px_m)), 0, 2)
    return g


def test_vykl_po_umolchaniyu():
    R = FG.load_rules()
    assert R['vkl_graf'] is False and FG.vklyucheno(R) is False


def test_graf_vektora_uzly_i_rebra():
    Gv = FG.graf_vektora(plan_kvartira())
    # узлы: 4 угла коробки + 2 Т на верхней/нижней стене (x=3.5) + Т на правой (6, 2.2) + Т на перегородке (3.5, 2.2) = 8
    assert len(Gv['uzly']) == 8
    # стена w1 и w2 — соосные, но между ними развилка (Т перегородки) → два ребра, не одно
    assert Gv['stena']['w1'] != Gv['stena']['w2']
    # перегородка w8 (4 м) делится Т (3.5, 2.2) на два ребра: её цепочка не длиннее 2,5 м (а не весь отрезок 4 м)
    assert Gv['rebra'][Gv['stena']['w8']][2] <= 2.5 + 1e-6
    # левая стена w7 — без развилки: одно ребро в 4 м
    assert abs(Gv['rebra'][Gv['stena']['w7']][2] - 4.0) < 1e-6


def test_chistota_vyzova():
    pl, g = plan_kvartira(), narisovat(plan_kvartira())
    pl0, g0 = copy.deepcopy(pl), g.copy()
    FG.najti_figuru(g, pl)
    assert pl == pl0 and np.array_equal(g, g0)


def test_ta_zhe_figura_na_liste_najdena():
    pl = plan_kvartira()
    g = narisovat(pl, shape=(900, 1400), px_m=170, x0=200, y0=90)      # другой масштаб и сдвиг, мебель на месте
    r = FG.najti_figuru(g, pl)
    R = FG.load_rules()
    assert r['sop']['pohozhest'] >= R['gr_porog'], r['sop']['pohozhest']
    assert len(r['sop']['pary']) >= 8                    # все 8 узлов вектора нашли пару
    poz = r['poz']
    assert poz and poz['dolya'] >= 0.7


@pytest.mark.xfail(strict=False, reason='ИЗВЕСТНАЯ НЕУСТОЙЧИВОСТЬ (14b, 03.12): на идеальной синтетике в части вариантов масштаба/сдвига граф листа теряет перегородку, похожесть 0,33–0,44 '
                                         'вместо 1,0 (около 5 из 18 вариантов; размытие не лечит). Тест зелёный (XPASS), когда в ≥ 17 из 18 вариантов похожесть ≥ порога.')
def test_ustojchivost_k_masshtabu_i_sdvigu():
    pl = plan_kvartira()
    R = FG.load_rules()
    ok = 0
    n = 0
    for px in (115, 130, 150, 170, 190, 100):
        for (x0, y0) in ((120, 110), (200, 90), (90, 150)):
            g = narisovat(pl, shape=(max(760, int(4 * px) + 300), max(1100, int(6 * px) + 350)), x0=x0, y0=y0, px_m=px, mebel=False)
            n += 1
            ok += FG.najti_figuru(g, pl)['sop']['pohozhest'] >= R['gr_porog']
    assert ok >= n - 1, '%d из %d' % (ok, n)


def test_chuzhaya_planirovka_nizhe_poroga():
    g = narisovat(plan_kvartira())
    r = FG.najti_figuru(g, plan_chuzhoj())
    assert r['sop']['pohozhest'] < FG.load_rules()['gr_porog'], r['sop']['pohozhest']


def test_pustoj_list_ne_najdena():
    g = np.full((600, 800), 255, np.uint8)
    r = FG.najti_figuru(g, plan_kvartira())
    assert r['sop']['pohozhest'] < FG.load_rules()['gr_porog']
    assert not r['sop']['pary'] or r['poz'] is None or r['poz']['dolya'] < 0.7
