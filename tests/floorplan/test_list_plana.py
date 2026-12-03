"""«Лист, на котором живёт план» и автопроверка перспективы (T-20261203-14x; tools/floorplan/etazhi/list_plana.py).
Числа привязок настоящих прогонов — data/list_plana.json (perspektiva — поиск формы принят, prostoj — нет); сквозная проверка — на синтетике: дом 8×6 м, лист снят под наклоном."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import figura_chamfer as CH  # noqa: E402
import list_plana as LP  # noqa: E402
import plan_to_result as P2R  # noqa: E402
import podgonka_vershin as PV  # noqa: E402
import sudya_balkony as SB  # noqa: E402
import sudya_nezavisimyj as SN  # noqa: E402
import sudya_svodka as SS  # noqa: E402
import tolshchina as TL  # noqa: E402
import vybor_ab as V  # noqa: E402
import vypryamlenie as VYP  # noqa: E402

DANNYE = json.loads((Path(__file__).parent / 'data' / 'list_plana.json').read_text(encoding='utf-8'))

FIT = {'found': 'fit', 'scale_px_per_unit_cm': 0.55, 'shift_px': [70.0, 80.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False, 'sheet_px': [640, 560]}
NAKLON = [[0.93, 0.02, 24.0], [0.01, 0.95, 14.0], [0.00004, -0.00012, 1.0]]          # «пиксель по привязке → пиксель исходного листа»
WALLS = [('w1', (0, 0), (800, 0)), ('w2', (800, 0), (800, 600)), ('w3', (800, 600), (0, 600)), ('w4', (0, 600), (0, 0)),
         ('w5', (300, 0), (300, 600)), ('w6', (0, 250), (800, 250))]


def _plan():
    return {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': list(a), 'to': list(b), 'kind': 'exterior', 'thickness': 15.0} for i, a, b in WALLS], 'openings': [], 'rooms': []}]}


def _progon(tmp_path, fit, poisk):
    ov = tmp_path / 'opus' / 'overlay'
    ov.mkdir(parents=True)
    (ov / 'fit-ruki.json').write_text(json.dumps(fit), encoding='utf-8')
    if poisk is not None:
        (ov / 'fit-poisk.json').write_text(json.dumps(poisk), encoding='utf-8')
    return tmp_path / 'opus'


def _listy():
    """(лист плана — ровный, исходный лист — он же под наклоном NAKLON)."""
    rovnyj = np.full((560, 640), 255, np.uint8)
    topx, _s = TL.to_px_fn(FIT)
    for _i, a, b in WALLS:
        p = topx(np.array([a, b], float))
        cv2.line(rovnyj, tuple(int(round(v)) for v in p[0]), tuple(int(round(v)) for v in p[1]), 0, 9, cv2.LINE_AA)
    return rovnyj, cv2.warpPerspective(rovnyj, np.array(NAKLON), (640, 560), flags=cv2.INTER_LINEAR, borderValue=255)


def _stranica(fit, poisk, P_cm):
    """как кладёт точку страница (plan_to_result.sheet_h) — независимая запись той же гомографии."""
    H = np.array(P2R.sheet_h(fit, poisk), float).reshape(3, 3)
    q = np.c_[P_cm, np.ones(len(P_cm))] @ H.T
    return q[:, :2] / q[:, 2:3]


def test_perspektiva_est_list_vypryamlennyj_a_kadr_kak_na_stranice(tmp_path):
    d = DANNYE['perspektiva']
    g = np.full(d['fit_ruki']['sheet_px'][::-1], 255, np.uint8)
    g[::16] = 0
    lp = LP.list_po_progonu(_progon(tmp_path, d['fit_ruki'], d['fit_poisk']), g)
    assert lp['vypryamlen'] and lp['g'].shape == g.shape and not np.array_equal(lp['g'], g)
    assert 'gomografiya' not in lp['fit']
    P = np.array([p for ab in d['steny_cm'].values() for p in ab], float)
    assert np.allclose(lp['v_px'](P), TL.to_px_fn(d['fit_ruki'])[0](P))                       # на листе плана — простая привязка
    assert np.abs(lp['na_ishodnyj'](P) - _stranica(d['fit_ruki'], d['fit_poisk'], P)).max() < 0.01
    assert np.allclose(lp['px_na_ishodnyj'](lp['v_px'](P)), lp['na_ishodnyj'](P))
    uhod_cm = np.hypot(*(lp['na_ishodnyj'](P) - lp['v_px'](P)).T) / d['fit_ruki']['scale_px_per_unit_cm']
    assert uhod_cm.max() > 50                                                                 # без перспективы рисунок уходит на десятки см (14w)


def test_perspektivy_net_list_ishodnyj(tmp_path):
    d = DANNYE['prostoj']
    assert d['fit_poisk'] is None
    g = np.zeros(d['fit_ruki']['sheet_px'][::-1], np.uint8)
    lp = LP.list_po_progonu(_progon(tmp_path, d['fit_ruki'], None), g)
    P = np.array([p for ab in d['steny_cm'].values() for p in ab], float)
    assert not lp['vypryamlen'] and lp['g'] is g and lp['fit'] == d['fit_ruki']
    assert np.allclose(lp['na_ishodnyj'](P), lp['v_px'](P))


@pytest.mark.parametrize('porcha', [{'found': 'ne_prinyat'}, {'shift_px': [1.0, 2.0]}])
def test_nepriniatyj_ili_chuzhoj_fit_poisk_ne_beryotsya(tmp_path, porcha):
    g = np.zeros((560, 640), np.uint8)
    lp = LP.list_po_progonu(_progon(tmp_path, FIT, dict(FIT, gomografiya=NAKLON, **porcha)), g)
    assert not lp['vypryamlen'] and lp['g'] is g


def test_chuzhoj_razmer_lista_oshibka(tmp_path):
    with pytest.raises(LP.ListPlanaOshibka):
        LP.list_po_progonu(_progon(tmp_path, FIT, dict(FIT, gomografiya=NAKLON)), np.zeros((100, 100), np.uint8))


def test_sohranyonnyj_list_sajta_beryotsya_kak_est(tmp_path):
    opus = _progon(tmp_path, FIT, dict(FIT, gomografiya=NAKLON))
    (opus / 'poisk-formy').mkdir()
    metka = np.full((560, 640), 77, np.uint8)
    cv2.imwrite(str(opus / 'poisk-formy' / 'list-poisk.png'), metka)
    lp = LP.list_po_progonu(opus, _listy()[1])
    assert np.array_equal(lp['g'], metka) and lp['put'].endswith('list-poisk.png')


def test_sud_na_liste_plana_na_meste_a_bez_perspektivy_mimo(tmp_path):
    _rovnyj, ishodnyj = _listy()
    lp = LP.list_po_progonu(_progon(tmp_path, FIT, dict(FIT, gomografiya=NAKLON)), ishodnyj)
    na = lambda g, fit: SN.sudya(_plan(), g, fit)['list']['steny_na_meste']  # noqa: E731
    assert na(lp['g'], lp['fit']) == len(WALLS)
    assert na(ishodnyj, FIT) < len(WALLS)                                                     # так судил харнесс 14w — молча и мимо


def test_perspektivnaya_privyazka_v_novom_puti_oshibka():
    _rovnyj, g = _listy()
    plan, plohoj = _plan(), dict(FIT, gomografiya=NAKLON)
    vyzovy = {
        'судья': lambda: SN.sudya(plan, g, plohoj),
        'выбор, суд': lambda: V.sudit(plan, g, plohoj, V.load_rules()),
        'выбор, расхождение': lambda: V.rashozhdenie_cm(plan, FIT, plan, plohoj),
        'привязка балконов': lambda: SB.privyazat(plan, g, plohoj, cfg=dict(SB.load_rules(), vkl_privyazka=True)),
        'сводка судьи': lambda: SS.sravnit(plan, plan, FIT, plan, plohoj, g),
        'подгонка': lambda: PV.podgonka_vershin(plan, g, plohoj, dict(PV.load_rules(), vkl_podgonka=True)),
        'подгонка, старт от сайта': lambda: PV.podgonka_vershin(plan, g, FIT, dict(PV.load_rules(), vkl_podgonka=True), start={'plan_a': plan, 'fit_a': plohoj, 'najdena': False}),
        'поиск положения': lambda: CH.poisk(g, plan, privyazka=plohoj),
        'сверка положения': lambda: CH.sravnit_s_privyazkoj(g, plan, {}, plohoj),
    }
    for imya, f in vyzovy.items():
        with pytest.raises(LP.ListPlanaOshibka):
            f()
            pytest.fail(imya)


def test_prostaya_i_nepriniataya_privyazki_prohodyat():
    for fit in (FIT, None, dict(FIT, gomografiya=NAKLON, found='ne_prinyat')):
        assert LP.trebovat_prostuyu(fit, 'тест') is fit
    for fit in (dict(FIT, gomografiya=NAKLON), dict(FIT, izgib={'vid': 'kubika'})):
        with pytest.raises(LP.ListPlanaOshibka):
            LP.trebovat_prostuyu(fit, 'тест')


def test_otobrazhenie_to_zhe_chto_stroit_vypryamlennyj_list(tmp_path):
    poisk = dict(FIT, gomografiya=NAKLON)
    _rovnyj, ishodnyj = _listy()
    lp = LP.list_po_progonu(_progon(tmp_path, FIT, poisk), ishodnyj)
    assert np.array_equal(lp['g'], VYP.list_po_fit2(ishodnyj, poisk, VYP.load_rules())[0])
