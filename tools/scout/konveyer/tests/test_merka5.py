"""`tools/scout/konveyer/merka5.py` — мерка покраски из пяти показателей (Z116 шаг 1, план пятен v2): чистые функции на синтетической сетке
(нужны numpy, scipy, pillow, opencv-python-headless):  python -m pytest -q tools/scout/konveyer/tests/test_merka5.py"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..'))
sys.path.append(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.append(os.path.join(HERE, '..', '..', 'salad', 'trellis'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_merka5')
import merka5 as M  # noqa: E402
import kraska_ochistka as K  # noqa: E402

P = dict(K.DEFAULTS)
MM = dict(M.DEFAULTS)


def _setka(n, razryv_x=None):
    """Плоскость n×n клеток, по два треугольника; `razryv_x` — по этому столбцу вершины продублированы (разрыв развёртки, как шов UV). → V, F, центры граней по x."""
    xs, ys = np.meshgrid(np.arange(n + 1, dtype=float), np.arange(n + 1, dtype=float))
    V = np.stack([xs.ravel(), ys.ravel(), np.zeros((n + 1) ** 2)], 1)
    idx = lambda i, j: j * (n + 1) + i  # noqa: E731
    F = []
    for j in range(n):
        for i in range(n):
            F += [[idx(i, j), idx(i + 1, j), idx(i, j + 1)], [idx(i + 1, j), idx(i + 1, j + 1), idx(i, j + 1)]]
    F = np.array(F)
    if razryv_x is not None:
        col = np.nonzero(V[:, 0] == razryv_x)[0]
        dub = {int(v): len(V) + k for k, v in enumerate(col)}
        V = np.vstack([V, V[col]])
        cx = V[F].mean(1)[:, 0]
        pr = cx > razryv_x
        for r in np.nonzero(pr)[0]:
            F[r] = [dub.get(int(v), int(v)) for v in F[r]]
    return V, F


def _g(V, F, lab):
    p = V[F]
    area = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    return {'V': V, 'F': F, 'area': area, 'lab': lab}


def test_rebra_granej_parnye_grani_i_rebro_s_tremya_granyami_propuskaetsya():
    F = np.array([[0, 1, 2], [1, 3, 2], [2, 3, 4]])
    a, b, e = M.rebra_granej(F)
    assert sorted(zip(a.tolist(), b.tolist())) == [(0, 1), (2, 1)] or sorted(zip(b.tolist(), a.tolist())) == [(0, 1), (1, 2)]
    F3 = np.array([[0, 1, 2], [0, 1, 3], [0, 1, 4]])                       # одно ребро (0,1) у трёх граней — не пара
    a3, _b3, _e3 = M.rebra_granej(F3)
    assert len(a3) == 0


def test_krupnejshee_pyatno_beryot_naibolshuyu_svyaznuyu_gruppu_i_skleivaet_razryv():
    V, F = _setka(8, razryv_x=4.0)
    n = len(F)
    area = np.ones(n)
    cx = V[F].mean(1)
    pya = np.zeros(n, dtype=bool)
    pya[(cx[:, 0] > 3.0) & (cx[:, 0] < 5.0) & (cx[:, 1] < 3.0)] = True      # группа через разрыв развёртки x=4
    pya[(cx[:, 0] < 1.0) & (cx[:, 1] > 6.0)] = True                          # маленькая отдельная
    razr = M.krupnejshee_pyatno(pya, F, area, M.sklejka(V))
    bez = M.krupnejshee_pyatno(pya, F, area)
    assert razr > bez                                                        # без склейки группа рвётся пополам
    assert abs(razr - pya[(cx[:, 0] > 3.0) & (cx[:, 0] < 5.0) & (cx[:, 1] < 3.0)].sum() / n) < 1e-9
    assert M.krupnejshee_pyatno(np.zeros(n, dtype=bool), F, area) == 0.0


def test_pyatna_krupnoe_svyaznoe_pyatno_dayot_dolyu_i_krupnejshee_a_melkaya_krapina_net():
    V, F = _setka(40)
    n = len(F)
    cx = V[F].mean(1)
    lab = np.tile(np.array([60.0, 30.0, 30.0]), (n, 1))
    pya = (cx[:, 0] > 30) & (cx[:, 1] > 30)
    lab[pya] = [90.0, 0.0, 0.0]                                              # крупное пятно ~6 % площади
    g = _g(V, F, lab)
    dola, krup = M.pyatna(g, lab, {**P, 'okno_granej': 8})
    assert 0.04 < dola < 0.08 and abs(krup - dola) < 1e-9                    # одно связное
    rng = np.random.default_rng(3)
    lab2 = np.tile(np.array([60.0, 30.0, 30.0]), (n, 1))
    lab2[rng.random(n) < 0.03] = [90.0, 0.0, 0.0]                            # редкая крапинка, разбросана
    d2, k2 = M.pyatna(_g(V, F, lab2), lab2, P)
    assert d2 < 0.005 and k2 < 0.001


def _foto(L, a, b, n=2000):
    rng = np.random.default_rng(5)
    x = np.tile(np.array([L, a, b], dtype=float), (n, 1)) + rng.normal(0, 0.5, (n, 3))
    return x


def test_cvet_materialov_prohodit_blednyj_i_chuzhoj_ottenok_net_i_blik_foto_ne_osnovnoj_cvet():
    area = np.ones(1000)
    foto = np.vstack([_foto(55, 40, 40), _foto(100, 0, 0, 60)])               # оранжевый + 3 % бликов на фото
    ok = np.tile([55.0, 40.0, 40.0], (1000, 1))
    r = M.cvet_materialov(ok, area, foto, MM, P)
    assert r['проходит'] and r['dE_худший'] <= 1.0 and abs(r['dL_худший']) <= 1.0
    blednyj = np.tile([69.0, 40.0, 40.0], (1000, 1))                          # светлее фото на 14 L, как Венда
    r2 = M.cvet_materialov(blednyj, area, foto, MM, P)
    assert not r2['проходит'] and r2['dL_худший'] <= -13.0
    inoj = np.tile([55.0, -30.0, 20.0], (1000, 1))
    r3 = M.cvet_materialov(inoj, area, foto, MM, P)
    assert not r3['проходит'] and r3['dE_худший'] > 20.0
    temnyj = np.tile([48.0, 40.0, 40.0], (1000, 1))                           # темнее на 7 L: ΔL = +7 ≥ −5 — по порогу не бледный, но ΔE > 5
    r4 = M.cvet_materialov(temnyj, area, foto, MM, P)
    assert r4['dL_худший'] >= 6.0 and not r4['проходит']


def test_cvet_materialov_dva_materiala_kazhdyj_k_svoemu_cvetu_foto():
    area = np.ones(2000)
    foto = np.vstack([_foto(55, 40, 40, 1000), _foto(25, 5, -30, 1000)])
    lab = np.vstack([np.tile([55.0, 40.0, 40.0], (1000, 1)), np.tile([25.0, 5.0, -30.0], (1000, 1))])
    r = M.cvet_materialov(lab, area, foto, MM, P)
    assert len(r['материалы']) == 2 and r['проходит']
    lab[1000:] = [25.0, 5.0, 0.0]                                             # синюю дверцу покрасили серой: второй материал не совпал
    r2 = M.cvet_materialov(lab, area, foto, MM, P)
    assert not r2['проходит'] and r2['dE_худший'] > 20.0


def test_kadr_cvet_po_kadru_tura(tmp_path):
    from PIL import Image
    foto = _foto(55, 40, 40)
    ok = np.zeros((40, 40, 4), dtype=np.uint8)
    ok[8:32, 8:32] = (220, 90, 50, 255)                                        # оранжевый предмет, остальное прозрачно
    Image.fromarray(ok).save(tmp_path / 'ok.png')
    import paint_color_check as PCC
    lab_k = PCC.srgb_to_lab(np.array([[220, 90, 50]], dtype=np.uint8))[0]
    foto = np.tile(lab_k, (1000, 1)) + np.random.default_rng(1).normal(0, 0.4, (1000, 3))
    assert M.kadr_cvet(str(tmp_path / 'ok.png'), foto, MM, P)['проходит']
    bl = ok.copy()
    bl[8:32, 8:32] = (250, 170, 140, 255)                                      # тот же оттенок, но светлее
    Image.fromarray(bl).save(tmp_path / 'bl.png')
    r = M.kadr_cvet(str(tmp_path / 'bl.png'), foto, MM, P)
    assert not r['проходит'] and r['dL_худший'] < -5.0
    pust = np.zeros((40, 40, 4), dtype=np.uint8)
    Image.fromarray(pust).save(tmp_path / 'p.png')
    assert not M.kadr_cvet(str(tmp_path / 'p.png'), foto, MM, P)['проходит']   # на кадре нет предмета — не проходит


def test_shvy_pryzhok_cveta_na_razryve_razvyortki_dayot_izbytok_a_ravnyj_cvet_i_vnutri_net():
    V, F = _setka(20, razryv_x=10.0)
    n = len(F)
    cx = V[F].mean(1)
    ravnyj = np.tile([60.0, 30.0, 30.0], (n, 1))
    r0 = M.shvy(_g(V, F, ravnyj), ravnyj, MM)
    assert r0['проходит'] and r0['избыток'] == 0.0 and r0['швов_длина_доля'] > 0
    lab = ravnyj.copy()
    lab[cx[:, 0] > 10.0] = [75.0, 30.0, 30.0]                                  # справа от разрыва светлее на 15 L: ложный шов
    r1 = M.shvy(_g(V, F, lab), lab, MM)
    assert not r1['проходит'] and r1['шов_доля'] > 0.9 and r1['внутри_доля'] < 0.2
    V2, F2 = _setka(20)                                                         # то же без разрыва: тот же скачок цвета — не шов, а граница внутри острова
    cx2 = V2[F2].mean(1)
    lab2 = np.tile([60.0, 30.0, 30.0], (len(F2), 1))
    lab2[cx2[:, 0] > 10.0] = [75.0, 30.0, 30.0]
    r2 = M.shvy(_g(V2, F2, lab2), lab2, MM)
    assert r2['проходит'] and r2['швов_длина_доля'] == 0.0


def test_shvy_izlom_poverhnosti_ne_shov():
    V, F = _setka(20, razryv_x=10.0)
    V = V.copy()
    V[:, 2] = np.where(V[:, 0] > 10.0, (V[:, 0] - 10.0) * 2.0, 0.0)             # излом 63° по линии разрыва — нормали не параллельны
    n = len(F)
    cx = V[F].mean(1)
    lab = np.tile([60.0, 30.0, 30.0], (n, 1))
    lab[cx[:, 0] > 10.0] = [75.0, 30.0, 30.0]
    r = M.shvy(_g(V, F, lab), lab, MM)
    assert r['швов_длина_доля'] == 0.0 and r['проходит']


def _gtex(tex):
    h, w = tex.shape[:2]
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
    F = np.array([[0, 1, 2], [0, 2, 3]])
    uv = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])
    return {'V': V, 'F': F, 'uv': uv, 'tex': tex, 'area': np.array([0.5, 0.5])}


def test_risunok_otnoshenie_faktury_k_ishodnoj_zamylennaya_ne_prohodit_i_bez_ref_edinica():
    import cv2
    rng = np.random.default_rng(9)
    base = np.clip(150 + rng.normal(0, 20, (256, 256, 1)), 0, 255).astype(np.uint8).repeat(3, axis=2)
    zam = cv2.GaussianBlur(base, (0, 0), 5)
    r_ref = M.risunok(_gtex(base), None, MM, P)
    assert r_ref['фактура_отношение'] == 1.0 and r_ref['проходит']
    r_ok = M.risunok(_gtex(base), base, MM, P)
    assert r_ok['фактура_отношение'] == 1.0 and r_ok['проходит']
    r_zam = M.risunok(_gtex(zam), base, MM, P)
    assert r_zam['фактура_отношение'] < 0.4 and not r_zam['проходит']


def test_risunok_novaya_setka_ne_prohodit():
    rng = np.random.default_rng(2)
    base = np.clip(160 + rng.normal(0, 3, (512, 512, 1)), 0, 255).astype(np.uint8).repeat(3, axis=2)
    set_ = base.copy()
    yy, xx = np.mgrid[0:512, 0:512]
    liniya = ((yy % 16) < 3) | ((xx % 16) < 3)
    set_[(liniya) & (yy > 100) & (yy < 420) & (xx > 100) & (xx < 420)] = 90          # тёмная решётка на куске текстуры
    r = M.risunok(_gtex(set_), base, MM, P)
    assert r['решётка_прирост'] > MM['setka_prirost'] and not r['проходит']


def test_izmerit5_sobiraet_pyat_pokazatelej_i_spisok_ne_proshlo(monkeypatch):
    V, F = _setka(20)
    lab = np.tile([60.0, 30.0, 30.0], (len(F), 1))
    g = _g(V, F, lab)
    g.update({'uv': np.column_stack([np.linspace(0, 1, len(V))] * 2), 'tex': np.full((8, 8, 3), 128, dtype=np.uint8), 'uvc': np.zeros((len(F), 2))})
    monkeypatch.setattr(K, 'zagruzit', lambda glb: g)
    monkeypatch.setattr(K, 'kamera_foto', lambda gg, foto: ((0.0, 0.0, 0.0), ''))
    monkeypatch.setattr(K, 'tsveta_foto', lambda foto, rules, td: _foto(60, 30, 30))
    monkeypatch.setattr(K, 'izmerit', lambda *a, **k: {'доля_пятен': 0.02, 'нет_на_фото': 0.05, 'светлее_фото': 0, 'тёмных_выбросов': 0})
    monkeypatch.setattr(M, 'risunok', lambda *a, **k: {'проходит': True})
    monkeypatch.setattr(M, 'razmer_glb', lambda glb: {'байт': 1})
    import paint_color_check as PCC
    monkeypatch.setattr(PCC, 'load_rules', lambda: {})
    rep = M.izmerit5('x.glb', 'f.png')
    assert rep['статус'] == 'ok'
    assert rep['нет_на_фото']['проходит'] is False and rep['не_прошло'] == ['нет_на_фото'] and rep['проходит'] is False
    assert rep['пятна']['проходит'] and rep['цвет']['проходит'] and rep['швы']['проходит']
    monkeypatch.setattr(K, 'kamera_foto', lambda gg, foto: (None, 'нет'))
    assert M.izmerit5('x.glb', 'f.png')['статус'] == 'ne_provereno'


def test_pyatna_pyatno_cherez_razryv_razvyortki_odno_krupnejshee():
    V, F = _setka(40, razryv_x=20.0)
    n = len(F)
    cx = V[F].mean(1)
    lab = np.tile(np.array([60.0, 30.0, 30.0]), (n, 1))
    pya = (cx[:, 0] > 17) & (cx[:, 0] < 23) & (cx[:, 1] > 30)
    lab[pya] = [90.0, 0.0, 0.0]
    dola, krup = M.pyatna(_g(V, F, lab), lab, {**P, 'okno_granej': 8})
    assert dola > 0.02 and abs(krup - dola) < 1e-9                         # пятно лежит по обе стороны разрыва — это одно пятно


def test_shvy_odinakovyj_risunok_po_vsej_poverhnosti_ne_shov():
    V, F = _setka(60, razryv_x=30.0)
    rng = np.random.default_rng(4)
    lab = np.tile([60.0, 30.0, 30.0], (len(F), 1))
    lab[rng.random(len(F)) < 0.5] = [75.0, 30.0, 30.0]                         # ткань с рисунком: скачок цвета на половине рёбер и внутри, и на разрыве
    r = M.shvy(_g(V, F, lab), lab, MM)
    assert r['шов_доля'] > 0.3 and r['внутри_доля'] > 0.3 and abs(r['избыток']) < 0.2
    assert M.shvy(_g(V, F, lab), lab, {**MM, 'shov_max': 0.2})['проходит']        # избыток над внутренним мал — проходит, хотя сам шов «пёстрый»


def test_cvet_materialov_blik_na_foto_ne_osnovnoj_cvet_belaya_model_ne_prohodit():
    area = np.ones(1000)
    foto = np.vstack([_foto(55, 40, 40, 910), _foto(100, 0, 0, 90)])           # 9 % бликов на фото; после отсечения верхних 3 % их остаётся меньше доли материала
    bel = np.tile([100.0, 0.0, 0.0], (1000, 1))
    r = M.cvet_materialov(bel, area, foto, MM, P)
    assert not r['проходит'] and r['dE_худший'] > 30.0


def test_izmerit5_krupnoe_pyatno_i_shov_valyat_obshchij_itog(monkeypatch):
    V, F = _setka(20)
    lab = np.tile([60.0, 30.0, 30.0], (len(F), 1))
    g = _g(V, F, lab)
    g.update({'uv': np.column_stack([np.linspace(0, 1, len(V))] * 2), 'tex': np.full((8, 8, 3), 128, dtype=np.uint8), 'uvc': np.zeros((len(F), 2))})
    monkeypatch.setattr(K, 'zagruzit', lambda glb: g)
    monkeypatch.setattr(K, 'kamera_foto', lambda gg, foto: ((0.0, 0.0, 0.0), ''))
    monkeypatch.setattr(K, 'tsveta_foto', lambda foto, rules, td: _foto(60, 30, 30))
    monkeypatch.setattr(K, 'izmerit', lambda *a, **k: {'доля_пятен': 0.0, 'нет_на_фото': 0.0, 'светлее_фото': 0, 'тёмных_выбросов': 0})
    monkeypatch.setattr(M, 'risunok', lambda *a, **k: {'проходит': True})
    monkeypatch.setattr(M, 'razmer_glb', lambda glb: {'байт': 1})
    monkeypatch.setattr(M, 'pyatna', lambda g_, lab_, P_: (0.005, 0.005))            # доля 0,5 % — в норме, но одно пятно 0,5 % площади — крупнее 0,1 %
    monkeypatch.setattr(M, 'shvy', lambda *a, **k: {'проходит': False})
    import paint_color_check as PCC
    monkeypatch.setattr(PCC, 'load_rules', lambda: {})
    rep = M.izmerit5('x.glb', 'f.png')
    assert rep['не_прошло'] == ['пятна', 'швы'] and rep['проходит'] is False


def test_razmer_glb_delit_na_tekstury_i_formu(tmp_path):
    import json
    import struct
    bin_ = b'\x00' * 1000 + b'\x01' * 3000                                   # 1000 — сетка, 3000 — картинка
    j = {'asset': {'version': '2.0'}, 'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': 1000}, {'buffer': 0, 'byteOffset': 1000, 'byteLength': 3000}],
         'images': [{'bufferView': 1, 'mimeType': 'image/png'}], 'buffers': [{'byteLength': 4000}]}
    jb = json.dumps(j).encode()
    jb += b' ' * (-len(jb) % 4)
    tot = 12 + 8 + len(jb) + 8 + len(bin_)
    glb = struct.pack('<4sII', b'glTF', 2, tot) + struct.pack('<I4s', len(jb), b'JSON') + jb + struct.pack('<I4s', len(bin_), b'BIN\x00') + bin_
    f = tmp_path / 'm.glb'
    f.write_bytes(glb)
    r = M.razmer_glb(str(f))
    assert r['байт'] == tot and r['текстура_байт'] == 3000 and r['форма_байт'] == tot - 3000
    assert abs(r['доля_текстуры'] + r['доля_формы'] - 1.0) < 0.002 and r['до_5_МБ'] is True
    f2 = tmp_path / 'big.glb'
    f2.write_bytes(glb + b'\x00' * (6 * 1048576))
    assert M.razmer_glb(str(f2))['до_5_МБ'] is False


def test_izmerit5_uv_v_uglu_ili_vne_0_1_ne_provereno(monkeypatch):
    V, F = _setka(4)
    for uv, chto in ((np.random.default_rng(1).random((len(V), 2)) * 0.0625, 'в углу'), (np.random.default_rng(2).random((len(V), 2)) * 3.0, 'вне 0…1')):
        g = _g(V, F, np.tile([60.0, 30.0, 30.0], (len(F), 1)))
        g.update({'uv': uv, 'tex': np.full((8, 8, 3), 128, dtype=np.uint8), 'uvc': np.zeros((len(F), 2))})
        monkeypatch.setattr(K, 'zagruzit', lambda glb, g=g: g)
        rep = M.izmerit5('x.glb', 'f.png')
        assert rep['статус'] == 'ne_provereno' and chto in rep['причина'] and 'пятна' not in rep


def test_net_na_foto_zapas_1_5_lozhnyj_nol_pri_zapase_2_tajron(monkeypatch):
    """Цвет, занявший всю модель, а на фото — 60 %: при запасе шага цвета (2) «нет на фото» 0, у мерки (1,5) — 10 %. Мерка передаёт свой запас в izmerit и по нему же судит."""
    import copy
    import paint_color_check as PCC
    rng = np.random.default_rng(0)
    lab = np.tile([70.0, 5.0, 40.0], (400, 1)) + rng.normal(0, 0.5, (400, 3))
    ph = np.vstack([np.tile([70.0, 5.0, 40.0], (600, 1)), np.tile([40.0, 9.0, 19.0], (400, 1))]) + rng.normal(0, 0.5, (1000, 3))
    area = np.ones(400)
    ex = {}
    for r in (2.0, M.DEFAULTS['net_na_foto_ratio']):
        q = copy.deepcopy(PCC.load_rules())
        q['color_excess']['ratio'] = r
        ex[r] = float(PCC.color_excess(lab, area, ph, q)[0].sum())
    assert ex[2.0] == 0.0 and ex[M.DEFAULTS['net_na_foto_ratio']] > M.DEFAULTS['net_na_foto_max'], ex
    ph7 = np.vstack([np.tile([70.0, 5.0, 40.0], (700, 1)), np.tile([40.0, 9.0, 19.0], (300, 1))]) + rng.normal(0, 0.5, (1000, 3))   # на фото 70 % — тыл, которого фото не видит, это норма
    q = copy.deepcopy(PCC.load_rules())
    q['color_excess']['ratio'] = M.DEFAULTS['net_na_foto_ratio']
    assert float(PCC.color_excess(lab, area, ph7, q)[0].sum()) == 0.0
    q['color_excess']['ratio'] = 1.0
    assert float(PCC.color_excess(lab, area, ph7, q)[0].sum()) > M.DEFAULTS['net_na_foto_max']                                          # запас 1 судил бы норму как брак
    V, F = _setka(4)
    g = _g(V, F, np.tile([60.0, 30.0, 30.0], (len(F), 1)))
    g.update({'uv': np.column_stack([np.linspace(0, 1, len(V))] * 2), 'tex': np.full((8, 8, 3), 128, dtype=np.uint8), 'uvc': np.zeros((len(F), 2))})
    seen = {}
    monkeypatch.setattr(K, 'zagruzit', lambda glb: g)
    monkeypatch.setattr(K, 'kamera_foto', lambda g_, f: ((0, 0, 0), ''))
    monkeypatch.setattr(K, 'tsveta_foto', lambda f, r, d: np.zeros((3, 3)))
    monkeypatch.setattr(K, 'izmerit', lambda g_, fp, kam, rules, metki, P, tex=None: seen.update(ratio=rules['color_excess']['ratio']) or {'доля_пятен': 0.0, 'нет_на_фото': 0.1, 'светлее_фото': 0, 'тёмных_выбросов': 0})
    monkeypatch.setattr(M, 'cvet_materialov', lambda *a, **k: {'проходит': True})
    monkeypatch.setattr(M, 'shvy', lambda *a, **k: {'проходит': True})
    monkeypatch.setattr(M, 'risunok', lambda *a, **k: {'проходит': True})
    monkeypatch.setattr(M, 'razmer_glb', lambda glb: {})
    monkeypatch.setattr(M, 'pyatna', lambda g_, lab_, P: (0.0, 0.0))
    rep = M.izmerit5('x.glb', 'f.png')
    assert seen['ratio'] == M.DEFAULTS['net_na_foto_ratio'] and rep['нет_на_фото']['ratio'] == seen['ratio'] and rep['нет_на_фото']['проходит'] is False

