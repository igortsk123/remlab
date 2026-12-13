"""Общая постановка внутри шага forma: правила и маршрутизация причин (T-20261212-23, совет 312, TG 5646). Тяжёлого не считает — постановка подменена."""
import json
import os

import numpy as np

from tools.scout.konveyer import postanovka as PO
from tools.scout.konveyer import shag_forma as SF

PRAVILA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'rules', 'forma-postanovka.json')


def test_pravila_spiski_ne_peresekayutsya_i_pokryvayut_gruppy():
    R = PO.rules()
    tverd, somn = set(R['tverdyj_brak']), set(R['somnenie'])
    assert not (tverd & somn)
    assert tverd == {'lishnij_kusok', 'visyashchaya_nozhka', 'naklon', 'dyra'}                    # совет 312, путь В
    assert {'proporcii', 'neverna_glubina', 'perekos', 'forma_drugoe', 'net_polki', 'trapeciya'} <= somn
    assert tverd <= set(SF.GRUPPA)                                                                 # у твёрдого кода есть путь переделки
    assert not any(k.startswith('_') for k in R)
    assert 'nastoyashchie' in R['proba'] and len(R['proba']['godnye6']) == 6
    with open(PRAVILA, encoding='utf-8') as f:
        assert json.load(f)['version']


def test_razdelit_tverdyj_i_somnenie():
    pr = [{'kod': 'lishnij_kusok', 'tekst': 'a'}, {'kod': 'proporcii', 'tekst': 'b'}, {'kod': 'neizvestnyj', 'tekst': 'c'}]
    tverd, somn = PO.razdelit(pr)
    assert [p['kod'] for p in tverd] == ['lishnij_kusok']
    assert [p['kod'] for p in somn] == ['proporcii', 'neizvestnyj']                                # неизвестный код — сомнение, не брак


def _fake(po):
    return lambda *a, **k: po


def test_postavit_tverdyj_brak(monkeypatch, tmp_path):
    monkeypatch.setattr(PO, 'postanovka', _fake({'status': 'brak', 'prichiny': [{'kod': 'dyra', 'tekst': 'дыра в боку'}], 'telo': None}))
    ch = {}
    st, why, posed, glazom = SF._postavit('x.glb', 'x.png', {'card_cm': [1, 1, 1]}, 'flat.glb', str(tmp_path), ch)
    assert st == SF.NE_PROSHLA and 'дыра' in why and posed is None and ch['postanovka_kod'] == 'dyra'


def test_postavit_ne_izmerit(monkeypatch, tmp_path):
    monkeypatch.setattr(PO, 'postanovka', _fake({'status': 'ne_provereno', 'prichiny': [], 'ne_provereno': ['низ: неясен'], 'telo': None}))
    st, why, posed, _ = SF._postavit('x.glb', 'x.png', {}, 'flat.glb', str(tmp_path), {})
    assert st == SF.NE_PROVERENO and 'низ' in why and posed is None


def test_postavit_somnenie_idet_dalshe_glazom(monkeypatch, tmp_path):
    import mesh_rovno_razmer as RR
    vyzovy = []
    po = {'status': 'brak', 'prichiny': [{'kod': 'proporcii', 'tekst': 'пропорции 40 %'}], 'glazom': [], 'ne_provereno': [],
          'telo': (np.zeros((3, 3)), np.zeros((1, 3), int)), 'M': np.eye(3), 'shift': np.zeros(3)}
    monkeypatch.setattr(PO, 'postanovka', _fake(po))
    monkeypatch.setattr(RR.P, 'bake', lambda src, dst, M, shift=None: vyzovy.append((src, dst)))
    st, why, posed, glazom = SF._postavit('x.glb', 'x.png', {}, 'flat.glb', str(tmp_path), {})
    assert st is None and posed.endswith('postavlen.glb') and vyzovy == [('flat.glb', posed)]
    assert any('proporcii' in g and 'решает глаз' in g for g in glazom)


def test_vypolnit_zovyot_postanovku_i_kod_tverdogo_braka(monkeypatch, tmp_path):
    """vypolnit(): код твёрдого брака постановки идёт в паспорт как есть (не гадаем по словам), группа переделки — из GRUPPA."""
    monkeypatch.setattr(SF, '_vypolnit', lambda *a, **k: (SF.NE_PROSHLA, 'оторванный кусок 8 %', {'postanovka_kod': 'lishnij_kusok'}))
    st, why, ch = SF.vypolnit('x.glb', 'x.png', str(tmp_path / 'o.glb'), {}, SF.DEFAULTS)
    assert st == SF.NE_PROSHLA and ch['prichina_kod'] == 'lishnij_kusok' and ch['gruppa_peredelki'] == 'B' and why.startswith('lishnij_kusok:')


def test_vybor_180_nichya_ostavlyaet_povorot_vhoda_a_ne_shum():
    R = PO.DEFAULTS
    # Дигарс (r3, 12.12): силуэт 0,964 / 0,969 — ничья; раньше разворачивало на 180° по шуму, тумба вставала задом
    assert PO.vybor_180(0, 0.964, 0.969, R) == (0, True)
    assert PO.vybor_180(2, 0.964, 0.969, R) == (0, True)               # ничья, k=2 — возвращаем к входному 0
    assert PO.vybor_180(1, 0.9, 0.905, R) == (1, True)                 # 1 и 3 равноудалены — остаётся как есть, но спорный
    assert PO.vybor_180(3, 0.9, 0.905, R) == (3, True)


def test_vybor_180_yasnaya_raznica_ne_trogaet_vybor():
    R = PO.DEFAULTS
    assert PO.vybor_180(2, 0.95, 0.80, R) == (2, False)                # разница ≥ порога — силуэт решил, k0 остаётся
    assert PO.vybor_180(0, 0.80, 0.95, R) == (0, False)


def test_volny_fasada_vorota_pometka_ne_brak(monkeypatch):
    """З21: волна выше порога — пометка «глазом» (не брак, не стоп); ровный фасад и сбой мерки — без пометки; выключатель в rules."""
    import sys
    import types
    import numpy as np
    vo = types.ModuleType('volnistost')
    vo.izmerit_vershiny = lambda v, f, role='': {'status': 'ne_proshla', 'prichina': 'волнистость фасада 2.4 мм (95-й процентиль) > 1 мм', 'chisla': {'vol_p95_mm': 2.4}}
    monkeypatch.setitem(sys.modules, 'volnistost', vo)
    V, F = np.zeros((3, 3)), np.array([[0, 1, 2]])
    sh, txt = PO.volny_fasada(V, F, {'role': 'комод'}, PO.DEFAULTS)
    assert sh['status'] == 'ne_proshla' and sh['chisla']['vol_p95_mm'] == 2.4 and 'смотрит глаз' in txt and 'не брак' in txt
    vo.izmerit_vershiny = lambda v, f, role='': {'status': 'proshla', 'prichina': '', 'chisla': {'vol_p95_mm': 0.3}}
    assert PO.volny_fasada(V, F, {'role': 'комод'}, PO.DEFAULTS)[1] is None

    def boom(*a, **k):
        raise ValueError('нет карты глубины')
    vo.izmerit_vershiny = boom
    sh, txt = PO.volny_fasada(V, F, {'role': 'комод'}, PO.DEFAULTS)
    assert sh['status'] == 'ne_provereno' and txt is None
    sh, txt = PO.volny_fasada(V, F, {'role': 'комод'}, dict(PO.DEFAULTS, volny_vorota=False))
    assert sh['status'] == 'vyklyuchen' and txt is None


def _korpus_na_nozhkah(tochki, dliny):
    """Широкий корпус на ножках, сдвинутых к середине: крупнейшая грань оболочки идёт от ножек к краю корпуса, а не по полу."""
    import numpy as np
    import trimesh
    chasti = [trimesh.creation.box(extents=(0.8, 0.1, 0.4), transform=trimesh.transformations.translation_matrix((0, 0.1, 0)))]
    for (x, z), d in zip(tochki, dliny):
        chasti.append(trimesh.creation.box(extents=(0.02, d, 0.02), transform=trimesh.transformations.translation_matrix((x, 0.05 - d / 2, z))))
    m = trimesh.util.concatenate(chasti).subdivide().subdivide()
    return np.asarray(m.vertices, float), np.asarray(m.faces)


def test_niz_po_nozhkam_stavit_vse_nozhki_na_pol():
    import numpy as np
    from tools.scout.konveyer import postanovka as PO
    V, F = _korpus_na_nozhkah([(-0.1, -0.18), (-0.1, 0.18), (0.1, -0.18), (0.1, 0.18)], [0.05] * 4)
    R = dict(PO.DEFAULTS)
    RR = PO._libs()[0]
    M, rep, why = PO.niz(V, R, RR)
    A = V @ M.T
    pyatna = PO.nozhki_snizu(A, 0.3, 0.35)
    assert why is None and max(A[s, 1].min() for s in pyatna) - A[:, 1].min() > 0.02, rep      # прежний «низ»: ножки с одной стороны в воздухе
    M1, po = PO.niz_po_nozhkam(V, F, M, R)
    W = V @ M1.T
    pyatna = PO.nozhki_snizu(W, 0.12, 0.35)
    assert len(pyatna) == 4 and max(W[s, 1].min() for s in pyatna) - W[:, 1].min() < 0.002 and po['ploskosti_grad'] < 0.5, po
    assert PO.niz_po_nozhkam(V, F, np.eye(3), R) is None                                         # уже на полу — не трогаем


def test_niz_po_nozhkam_ne_pryachet_nozhku_raznoj_dliny():
    import numpy as np
    from tools.scout.konveyer import postanovka as PO
    R = dict(PO.DEFAULTS)
    V, F = _korpus_na_nozhkah([(-0.3, -0.18), (-0.3, 0.18), (0.3, -0.18), (0.3, 0.18)], [0.05, 0.05, 0.05, 0.03])
    assert PO.niz_po_nozhkam(V, F, np.eye(3), R) is None                                         # четвёртую на пол не поставить
    V, F = _korpus_na_nozhkah([(-0.3, -0.18), (-0.3, 0.18), (0.3, 0.0)], [0.05, 0.05, 0.02])
    assert PO.niz_po_nozhkam(V, F, np.eye(3), R) is None                                         # три ложатся всегда, но крышка завалилась бы


def test_niz_po_nozhkam_vidit_korotyshki_vyshe_nizhney_polosy():
    import numpy as np
    import trimesh
    from tools.scout.konveyer import postanovka as PO
    chasti = [trimesh.creation.box(extents=(0.8, 0.2, 0.5), transform=trimesh.transformations.translation_matrix((0, 0.2, 0)))]
    for x, z, d in [(x, z, 0.1) for x in (-0.3, 0.3) for z in (-0.2, 0.0)] + [(x, 0.2, 0.02) for x in (-0.3, 0.3)]:
        chasti.append(trimesh.creation.box(extents=(0.04, d, 0.04), transform=trimesh.transformations.translation_matrix((x, 0.1 - d / 2, z))))
    m = trimesh.util.concatenate(chasti).subdivide().subdivide()
    V, F = np.asarray(m.vertices, float), np.asarray(m.faces)
    a = np.radians(5)
    M = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])                  # длинные ножки с одной стороны в воздухе
    assert PO.niz_po_nozhkam(V, F, M, dict(PO.DEFAULTS)) is None                                  # ровно поставить можно только бросив коротышки в воздухе
