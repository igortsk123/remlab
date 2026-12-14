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
    vo.izmerit_vershiny = lambda v, f, role='', **k: {'status': 'ne_proshla', 'prichina': 'волнистость фасада 2.4 мм (95-й процентиль) > 1 мм', 'chisla': {'vol_p95_mm': 2.4}}
    monkeypatch.setitem(sys.modules, 'volnistost', vo)
    V, F = np.zeros((3, 3)), np.array([[0, 1, 2]])
    sh, txt = PO.volny_fasada(V, F, {'role': 'комод'}, PO.DEFAULTS)
    assert sh['status'] == 'ne_proshla' and sh['chisla']['vol_p95_mm'] == 2.4 and 'смотрит глаз' in txt and 'не брак' in txt
    vo.izmerit_vershiny = lambda v, f, role='', **k: {'status': 'proshla', 'prichina': '', 'chisla': {'vol_p95_mm': 0.3}}
    assert PO.volny_fasada(V, F, {'role': 'комод'}, PO.DEFAULTS)[1] is None

    def boom(*a, **k):
        raise ValueError('нет карты глубины')
    vo.izmerit_vershiny = boom
    sh, txt = PO.volny_fasada(V, F, {'role': 'комод'}, PO.DEFAULTS)
    assert sh['status'] == 'ne_provereno' and txt is None
    sh, txt = PO.volny_fasada(V, F, {'role': 'комод'}, dict(PO.DEFAULTS, volny_vorota=False))
    assert sh['status'] == 'vyklyuchen' and txt is None


def _komod_na_nozhkah(nozhki_mm):
    """Комод 1,6 × 0,4 м на пяти ножках (положение как у комода 15473120): корпус ровный, у каждой ножки свой зазор над полом, мм. Вершины — метры, y вверх."""
    import mesh_c_pose as MP
    tv, tf = MP._box([1.6, 0.66, 0.4])
    parts = [(tv + [0, 0.15 + 0.33, 0], tf)]
    for (x, z), gap in zip([(-0.77, -0.13), (-0.74, 0.10), (0.0, 0.01), (0.77, -0.15), (0.76, 0.13)], nozhki_mm):
        h = 0.15 - gap / 1000
        lv, lf = MP._box([0.04, h, 0.04])
        parts.append((lv + [x, 0.15 - h / 2, z], lf))
    v = np.concatenate([p[0] for p in parts])
    f, base = [], 0
    for pv, pf in parts:
        f.append(pf + base)
        base += len(pv)
    return v, np.concatenate(f)


def test_visyachaya_nozhka_ne_brak_esli_telo_stoit_na_ostalnyh():
    """Комод 15473120 (k2): одна ножка короче на 20 мм, четыре на полу, центр массы внутри их опоры → пометка «глазом», не твёрдый брак."""
    kar = {'role': 'комод', 'name': 'Комод', 'card_cm': None}
    v, f = _komod_na_nozhkah([0, 0, 0, 0, 20])
    o, why = PO.opory(v, f, kar, PO.DEFAULTS)
    assert why is None and o['ok'] and o['polosa'] == 'glazom' and o['stoit_na_ostalnyh']['stoit'] and o['visyat'] == 1, o
    assert 'стоит на 4' in o['zametka']
    off = dict(PO.DEFAULTS, noga_stoit_na_ostalnyh=False)                                      # выключатель: прежнее поведение — брак
    assert PO.opory(v, f, kar, off)[1] is not None


def test_visyachaya_nozhka_brak_esli_telo_ne_stoit():
    """Две ножки у одного края висят, на полу только три с другой стороны (центр массы на краю опоры, не внутри) — брак как прежде; слишком большой зазор тоже."""
    kar = {'role': 'комод', 'name': 'Комод', 'card_cm': None}
    v, f = _komod_na_nozhkah([0, 0, 0, 20, 20])                                                 # на полу три ножки с одного края: центр массы на краю опоры
    assert PO.opory(v, f, kar, PO.DEFAULTS)[1] is not None
    v, f = _komod_na_nozhkah([0, 0, 0, 0, 40])                                                  # 40 мм > 4 % высоты (0,81 м → 32 мм): слишком высоко, брак
    assert PO.opory(v, f, kar, PO.DEFAULTS)[1] is not None


def test_visyachaya_nozhka_brak_esli_na_polu_odna_nozhka():
    """Стол 864005 (k2, глазом — настоящий брак): ножки 12–26 мм над полом, на полу одна: «три низшие» не пол — тело качается, брак как прежде."""
    kar = {'role': 'комод', 'name': 'Комод', 'card_cm': None}
    v, f = _komod_na_nozhkah([20, 12, 0, 12, 23])
    o, why = PO.opory(v, f, kar, PO.DEFAULTS)
    assert why is not None and not o['stoit_na_ostalnyh']['stoit'] and 'на полу 1' in o['stoit_na_ostalnyh']['tekst'], o


def _srezy(forma, n_srezov=8, tochek=300):
    """Облако вершин (y вверх): круглые срезы радиуса r(h) или квадратные 0,7 × 0,7 м; для проверки `krugloe_v_plane`."""
    rng = np.random.default_rng(1)
    pts = []
    for i in range(n_srezov):
        y = 0.05 * i
        t = rng.uniform(0, 2 * np.pi, tochek)
        if forma == 'krug':
            r = 0.35 - 0.02 * i
            pts.append(np.c_[r * np.cos(t), np.full(tochek, y), r * np.sin(t)])
        else:                                                                                      # граница квадрата: точки по периметру
            s = rng.uniform(-0.35, 0.35, tochek)
            side = rng.integers(0, 4, tochek)
            x = np.where(side == 0, -0.35, np.where(side == 1, 0.35, s))
            z = np.where(side == 2, -0.35, np.where(side == 3, 0.35, s))
            pts.append(np.c_[x, np.full(tochek, y), z])
    return np.concatenate(pts)


def test_krugloe_v_plane_stol_na_konuse_da_kvadrat_net():
    """Круглый столик 122989 (на конусе): перёд не нужен — тело вращения; квадратный стол — не круглое, перёд решает нейросеть, как прежде."""
    ok, rep = PO.krugloe_v_plane(_srezy('krug'), PO.DEFAULTS, [70.0, 40.0, 70.0])
    assert ok and rep['cv_tela'] < 0.01, rep
    ok, rep = PO.krugloe_v_plane(_srezy('kvadrat'), PO.DEFAULTS, [70.0, 40.0, 70.0])
    assert not ok and rep['cv_tela'] > 0.05, rep
    assert not PO.krugloe_v_plane(_srezy('krug'), PO.DEFAULTS, [120.0, 40.0, 70.0])[0]               # круг по облаку, но карточка Ш ≠ Г — не доверяем: овал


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


def test_dve_visyashchie_na_ravnoj_vysote_brak():
    """Стул Эйлин (14.12): ножки 0, 0, 53, 45 мм проходили как «одна, 7,8 мм» — пол брали по третьей. Пол — по самой низкой."""
    kar = {'role': 'комод', 'name': 'Комод', 'card_cm': None}
    for zazory, visyat in (([0, 0, 0, 20, 20], 2), ([0, 0, 50, 50, 50], 3), ([0, 0, 53, 45, 45], 3)):
        v, f = _komod_na_nozhkah(zazory)
        o, why = PO.opory(v, f, kar, PO.DEFAULTS)
        assert why is not None and o['visyat'] == visyat and o['pol_mm'] < 1, (zazory, o)


def _stol_nogi_vroz(korotkie=(0, 0, 0, 0), zaval=0.0, razvod=0.15):
    """Стол 46 см на четырёх круглых ногах (по умолчанию врозь, 8,5°); korotkie — на сколько нога не достаёт до пола, м; zaval — все ноги вбок в одну сторону."""
    rng = np.random.default_rng(3)
    pts = []
    for (fx, fz), h0 in zip(((-0.3, -0.2), (0.3, -0.2), (-0.3, 0.2), (0.3, 0.2)), korotkie):
        y, a = rng.uniform(h0, 0.45, 3000), rng.uniform(0, 2 * np.pi, 3000)
        vroz = razvod * (0.45 - y)
        pts.append(np.c_[fx + np.sign(fx) * vroz + zaval * y + 0.02 * np.cos(a), y, fz + np.sign(fz) * vroz + 0.02 * np.sin(a)])
    pts.append(np.c_[rng.uniform(-0.35, 0.35, 2000), np.full(2000, 0.46), rng.uniform(-0.25, 0.25, 2000)])
    return np.vstack(pts)


def test_nogi_vroz_ne_naklon_dazhe_esli_ne_vse_na_polu():
    """Стол 3006281657332922245 (14.12): две ноги из четырёх не доставали до пола, в одну «стойку» мерки попадали две ноги — разводка читалась завалом 29,7°.
    Ноги врозь — не брак «наклон»; что ноги не достают до пола, говорит проверка опор."""
    import mesh_rovno_razmer as RR
    nofaces = np.zeros((0, 3), int)
    kar = {'role': 'стол', 'name': 'Стол', 'card_cm': None}
    for korotkie in ((0, 0, 0, 0), (0.03, 0.03, 0, 0), (0.03, 0, 0.03, 0)):
        v = _stol_nogi_vroz(korotkie)
        ln = RR.lean_posts(v)
        assert ln is not None and max(abs(ln[0]), abs(ln[1])) < 1.0, (korotkie, ln)
        assert (PO.opory(v, nofaces, kar, PO.DEFAULTS)[1] is not None) == any(korotkie), korotkie
        ln = RR.lean_posts(_stol_nogi_vroz(korotkie, zaval=0.15, razvod=0.0))                  # настоящий завал всех ног вбок виден и так
        assert ln is not None and ln[0] > RR.LEAN_REFUSE_DEG and abs(ln[1]) < 1.0, (korotkie, ln)
