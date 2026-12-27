"""`tools/scout/konveyer/kraska_ochistka.py` — Г1 «нет на фото → краска своей части» и Г3 «снять блеск и рельеф» (Z116, совет 25.12): чистые функции на массивах
и сквозной проход на синтетической коробке (нужны numpy, scipy, pillow, trimesh, opencv-python-headless):  python -m pytest tools/scout/konveyer/tests/test_kraska_ochistka.py"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..'))
sys.path.append(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.append(os.path.join(HERE, '..', '..', 'salad', 'trellis'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_kraska_ochistka')
import kraska_ochistka as K  # noqa: E402

P = dict(K.DEFAULTS)


def _have_geo():
    try:
        import cv2  # noqa: F401
        import trimesh  # noqa: F401
        from scipy import ndimage  # noqa: F401
        return True
    except ImportError:
        return False


def _g(lab, area=None):
    lab = np.asarray(lab, float)
    return {'lab': lab, 'area': np.ones(len(lab)) if area is None else np.asarray(area, float)}


# ───────────── Г1: какие грани красить ─────────────
def test_chuzhie_i_nevidimye_dalekie_perekrashivayutsya_svoi_i_videmye_net():
    # грани 0–5 видны фото и одного цвета (опора); 6 — видна, но «чужая» (мерка); 7 — не видна, далеко от опоры; 8 — не видна, близко к опоре
    # 9 — видна, не «чужая», цвет далёко, но мелкий (< доли материала): это пятно на видимой стороне, его красить нельзя — там судит мерка, а не «не видна фото»
    lab = [[60, 20, 30]] * 6 + [[60, 20, 30], [40, -30, 10], [62, 21, 29], [20, -40, -40]]
    kos = np.array([0.9] * 7 + [-0.5, -0.5, 0.9])
    chuzhie = np.array([False] * 6 + [True, False, False, False])
    cel, tbl, _k = K.vybrat_celi(_g(lab, [1] * 9 + [0.05]), kos, chuzhie, np.zeros(10, dtype=int), P)
    assert cel.tolist() == [False] * 6 + [True, True, False, False]
    assert tbl[0]['опоры'] == [[60.0, 20.0, 30.0]]


def test_vidimoe_dalekoe_krasitsya_tolko_po_klyuchu_i_dalshe_porogom():
    # видимые мелкие пятна: 6 — далеко (ΔE ~ 30 от опоры), 7 — умеренно (ΔE ~ 12), 8 — рядом; 9 — невидимая, но близко. Ключ выключен — видимое не трогаем, включён — только то, что дальше порога
    lab = [[60, 20, 30]] * 6 + [[60, 20, 30], [90, 20, 30], [60, 20, 30], [60, 20, 30]]
    lab = np.array(lab, float)
    lab[6] = [84, 20, 30]      # ΔL 24 — дальше порога 20
    lab[7] = [71, 20, 30]      # ΔL 11 — между «пятном» и порогом
    lab[8] = [62, 20, 30]
    kos = np.array([0.9] * 9 + [-0.5])
    area = [1] * 6 + [0.05] * 3 + [1]
    metki = np.zeros(10, dtype=int)
    cel0, _t, _k = K.vybrat_celi(_g(lab, area), kos, np.zeros(10, dtype=bool), metki, P)
    assert not cel0.any()
    cel1, _t, k1 = K.vybrat_celi(_g(lab, area), kos, np.zeros(10, dtype=bool), metki, {**P, 'vidimoe_de': 20.0})
    assert cel1.tolist() == [False] * 6 + [True, False, False, False] and k1[6] == 0


def test_chuzhie_grani_ne_stanovyatsya_centrom_materiala():
    # видимых «чужих» много (30 % видимой площади) — иначе они сами стали бы вторым материалом и мерка «нет на фото» перестала бы красить их в краску части
    lab = [[60, 20, 30]] * 7 + [[30, -40, -30]] * 3
    kos = np.array([0.9] * 10)
    chuzhie = np.array([False] * 7 + [True] * 3)
    cel, tbl, _k = K.vybrat_celi(_g(lab), kos, chuzhie, np.zeros(10, dtype=int), P)
    assert len(tbl[0]['опоры']) == 1 and cel.tolist() == [False] * 7 + [True] * 3


def test_nevidimoe_s_nastoyashchim_vtorym_cvetom_ne_trogaem_a_vydumannoe_krasim_v_blizhnij_centr():
    # на видимой стороне два цвета поровну — оба центры материалов; сзади: грань второго цвета — настоящая, грань третьего — выдумана
    lab = [[60, 20, 30]] * 3 + [[30, -10, -20]] * 3 + [[30, -10, -20], [45, 0, 0]]
    kos = np.array([0.9] * 6 + [-0.5, -0.5])
    cel, tbl, k = K.vybrat_celi(_g(lab), kos, np.zeros(8, dtype=bool), np.zeros(8, dtype=int), P)
    assert len(tbl[0]['опоры']) == 2
    assert cel.tolist() == [False] * 7 + [True] and k[7] in (0, 1) and (k[:7] == -1).all()


def test_net_oporu_chast_ne_trogaem_i_govorim_pochemu():
    lab = [[60, 20, 30]] * 2 + [[10, 0, 0]] * 98
    kos = np.array([0.9] * 2 + [-0.5] * 98)
    cel, tbl, _k = K.vybrat_celi(_g(lab), kos, np.zeros(100, dtype=bool), np.zeros(100, dtype=int), P)
    assert not cel.any() and tbl[0]['опоры'] is None and 'опоры нет' in tbl[0]['почему']


def test_kazhdaya_chast_so_svoimi_centrami():
    lab = [[60, 20, 30]] * 4 + [[30, 0, 0]] * 4 + [[60, 20, 30]] + [[30, 0, 0]]
    kos = np.array([0.9] * 8 + [-0.5, -0.5])
    metki = np.array([0] * 4 + [1] * 4 + [0, 1])
    chuzhie = np.zeros(10, dtype=bool)
    chuzhie[8] = chuzhie[9] = True                     # оба «чужие», но каждый совпадает со своей частью
    cel, tbl, _k = K.vybrat_celi(_g(lab), kos, chuzhie, metki, P)
    assert tbl[0]['опоры'] == [[60.0, 20.0, 30.0]] and tbl[1]['опоры'] == [[30.0, 0.0, 0.0]]
    assert cel[8] and cel[9]


# ───────────── развёртка → маска текселей ─────────────
def test_rastr_granej_zakryvaet_tolko_vybrannyj_treugolnik():
    uv = np.array([[0.0, 0.0], [0.5, 0.0], [0.0, 0.5], [0.6, 0.6], [1.0, 0.6], [0.6, 1.0]])
    F = np.array([[0, 1, 2], [3, 4, 5]])
    m = K.rastr_granej(uv, F, np.array([True, False]), 64, 64)
    assert m[8, 8] and not m[56, 56] and 0.1 < m.mean() < 0.2


def test_maska_obshchij_shov_ostayotsya_za_ostayushchimisya_granyami():
    uv = np.array([[0.0, 0.0], [0.5, 0.0], [0.0, 0.5], [0.5, 0.5]])
    F = np.array([[0, 1, 2], [1, 3, 2]])               # два треугольника, общее ребро 1–2
    sovm = K.rastr_granej(uv, F, np.array([False, True]), 64, 64)
    for kraj in (0, 1):                                  # без расширения и с ним: общий шов остаётся за оставшейся гранью
        m = K.maska_tekselej(uv, F, np.array([True, False]), 64, 64, {**P, 'kraj_px': kraj})
        assert m[8, 8] and not (m & sovm).any(), kraj


# ───────────── Г1: перекраска ─────────────
def _tex(rgb, n=64):
    return np.tile(np.array(rgb, np.uint8), (n, n, 1))


def test_perekrasit_krasit_tolko_masku_v_krasku_opory():
    import color_fidelity as CF
    tex = _tex((90, 60, 40))
    m = np.zeros((64, 64), bool)
    m[20:40, 20:40] = True
    ref = CF.rgb_to_lab(np.array([[200, 180, 160]], np.uint8))[0]
    out = K.perekrasit(tex, m, ref, P)
    assert (out[0:10, 0:10] == tex[0:10, 0:10]).all() and (out[50:, 50:] == tex[50:, 50:]).all()    # вне маски — байт в байт
    centr = CF.rgb_to_lab(out[28:32, 28:32].reshape(-1, 3)).mean(0)
    assert np.linalg.norm(centr - ref) < 4.0, centr


def test_perekrasit_sohranyaet_melkuyu_faktury_svetloty_i_ne_bolshe_kapa():
    import color_fidelity as CF
    tex = _tex((90, 60, 40))
    tex[::2, ::2] = (130, 100, 80)                    # мелкая светлотная «ткань» внутри маски
    m = np.ones((64, 64), bool)
    ref = CF.rgb_to_lab(np.array([[200, 180, 160]], np.uint8))[0]
    L = CF.rgb_to_lab(K.perekrasit(tex, m, ref, P).reshape(-1, 3))[:, 0]
    assert L.std() > 0.5                              # фактура осталась
    assert np.abs(L - ref[0]).max() <= P['faktura_cap'] + 3.0


# ───────────── Г3 ───────────────
def test_blesk_szhimaetsya_k_fotografii_a_ottenok_i_vne_maski_ne_menyayutsya():
    import color_fidelity as CF
    tex = _tex((120, 100, 90))
    tex[10:14, 10:14] = (250, 245, 240)               # блик
    m = np.ones((64, 64), bool)
    m[:, 50:] = False
    m[10:14, 10:14] = True
    foto_L = np.full(1000, CF.rgb_to_lab(np.array([[130, 110, 100]], np.uint8))[0, 0])
    out, ch = K.snyat_svet(tex, m, foto_L, P, relef=False)
    L0, L1 = K.svetlota(tex), K.svetlota(out)
    assert L1[11, 11] < L0[11, 11] - 20 and abs(L1[11, 11] - (foto_L[0] + P['blesk_zapas'])) < 12
    assert (out[:, 50:] == tex[:, 50:]).all()                                             # вне маски — как было
    a0, a1 = CF.rgb_to_lab(tex[5:8, 5:8].reshape(-1, 3)), CF.rgb_to_lab(out[5:8, 5:8].reshape(-1, 3))
    assert np.abs(a0[:, 1:] - a1[:, 1:]).max() < 1.0 and ch['сжато_светлых_доля'] > 0   # у нетронутого места a*, b* те же


def test_temnee_fotografii_tyanetsya_vverh_a_vne_maski_net():
    import color_fidelity as CF
    tex = _tex((120, 100, 90))
    tex[10:14, 10:14] = (5, 5, 5)                     # чёрная «дыра» глубже нижнего предела фото
    m = np.ones((64, 64), bool)
    m[:, 50:] = False
    foto_L = np.full(1000, CF.rgb_to_lab(np.array([[130, 110, 100]], np.uint8))[0, 0])
    out, ch = K.snyat_svet(tex, m, foto_L, P, relef=False)
    assert K.svetlota(out)[11, 11] > K.svetlota(tex)[11, 11] + 15 and ch['подтянуто_тёмных_доля'] > 0


def test_relef_temnye_pyatna_tyanutsya_k_mediane():
    import color_fidelity as CF
    tex = _tex((150, 150, 150))
    tex[30:34, 20:44] = (20, 20, 20)                  # тёмная полоса рельефа
    m = np.ones((64, 64), bool)
    foto_L = np.full(1000, CF.rgb_to_lab(np.array([[150, 150, 150]], np.uint8))[0, 0])
    P2 = {**P, 'temn_zapas': 100.0}                   # нижний предел фото сюда не мешает: проверяем именно рельеф
    out, ch = K.snyat_svet(tex, m, foto_L, P2, relef=True)
    assert K.svetlota(out)[31, 30] > K.svetlota(tex)[31, 30] + 25 and ch['рельеф_тёмных_доля'] > 0
    out2, _ = K.snyat_svet(tex, m, foto_L, P2, relef=False)
    assert K.svetlota(out2)[31, 30] <= K.svetlota(tex)[31, 30] + 1                       # без рельефа полоса на месте — это именно правка рельефа


# ───────────── мерка (как у c7: центры материалов) ─────────────
def _lab_n(*chasti):
    """[(Lab, доля)] → (lab, area) на 1000 граней."""
    lab = np.vstack([np.tile(np.array(c, float), (int(round(d * 1000)), 1)) for c, d in chasti])
    return lab, np.ones(len(lab))


def test_tsentry_odin_cvet_odin_centr_i_net_pyaten():
    lab, ar = _lab_n(([60, 20, 30], 1.0))
    assert len(K.tsentry_materialov(lab, ar)) == 1 and K.dolya_pyaten(lab, ar) == 0.0


def test_tsentry_nastoyashchij_vtoroj_cvet_ne_pyatno_a_melkoe_pyatno_pyatno():
    lab, ar = _lab_n(([60, 20, 30], 0.6), ([30, -10, -20], 0.4))
    assert len(K.tsentry_materialov(lab, ar)) == 2 and K.dolya_pyaten(lab, ar) == 0.0     # второй цвет 40 % — материал
    lab, ar = _lab_n(([60, 20, 30], 0.95), ([30, -10, -20], 0.05))
    assert len(K.tsentry_materialov(lab, ar)) == 1 and abs(K.dolya_pyaten(lab, ar) - 0.05) < 1e-9   # 5 % — меньше порога материала: пятно


def test_tsentry_dva_melkih_ostatka_po_otdelnosti_ne_materialy():
    # остаток 12 % — два разных цвета по 6 %: ни у одного круга нет 8 % — материалов нет, всё остаётся пятнами
    lab, ar = _lab_n(([60, 20, 30], 0.88), ([30, -10, -20], 0.06), ([80, 0, 0], 0.06))
    assert len(K.tsentry_materialov(lab, ar)) == 1 and abs(K.dolya_pyaten(lab, ar) - 0.12) < 1e-9


def test_pyatna_ne_bolshe_trekh_centrov_i_radius_desyat():
    lab, ar = _lab_n(([60, 20, 30], 0.5), ([30, -10, -20], 0.2), ([80, 0, 0], 0.2), ([20, 40, 40], 0.1))      # главный цвет > половины: его медиана — он сам
    assert len(K.tsentry_materialov(lab, ar)) == 3 and abs(K.dolya_pyaten(lab, ar) - 0.1) < 1e-9
    lab, ar = _lab_n(([60, 20, 30], 0.5), ([66, 20, 30], 0.5))                                  # разница ΔE 6 внутри радиуса
    assert K.dolya_pyaten(lab, ar) == 0.0


# ───────────── сквозной ход на синтетической коробке ─────────────
def _korobka_glb(path, tyl_rgb, perednyaya_rgb=(190, 150, 110)):
    """Коробка: перёд и бока — левая половина текстуры (цвет `perednyaya_rgb`), зад (−z) — правая (цвет `tyl_rgb`)."""
    import trimesh
    from PIL import Image
    b = trimesh.creation.box(extents=(1.0, 0.6, 0.5))
    V = b.vertices[b.faces].reshape(-1, 3)
    F = np.arange(len(V)).reshape(-1, 3)
    tyl = np.repeat(b.face_normals[:, 2] < -0.5, 3)
    # развёртка с площадью у всех шести сторон (u и v независимы внутри каждой стороны); зад — правая половина, остальное — левая
    u = np.where(tyl, 0.55, 0.05) + 0.15 * (V[:, 0] + 0.5) + 0.1 * (V[:, 2] + 0.25)
    v = 0.3 + 0.4 * (0.5 * (V[:, 1] + 0.3) / 0.6 + 0.5 * (V[:, 2] + 0.25) / 0.5)
    img = np.zeros((64, 64, 3), np.uint8)
    img[:, :32], img[:, 32:] = perednyaya_rgb, tyl_rgb
    trimesh.Trimesh(V, F, visual=trimesh.visual.TextureVisuals(uv=np.column_stack([u, v]), image=Image.fromarray(img)), process=False).export(path)


def _foto_pravdy(d, rgb):
    import color_fidelity as CF
    from PIL import Image
    p = os.path.join(d, 'istina.glb')
    _korobka_glb(p, rgb, rgb)
    _j, _b, _ii, tex, V, F, uvc = CF.load_glb(p)
    img, msk = CF.render_flat(V, F, CF.face_colors(tex, uvc), 30.0, 8.0, 384)
    out = os.path.join(d, 'foto.rgba.png')
    Image.fromarray(np.dstack([img, (msk * 255).astype(np.uint8)]), 'RGBA').save(out)
    return out


def test_skvoznoj_zelyonyj_zad_na_ryzhej_korobke_perekrashivaetsya_v_krasku_pered():
    if not _have_geo():
        return
    import color_fidelity as CF
    with remlab_tmp.tmpdir('kraska-') as d:
        foto = _foto_pravdy(d, (190, 150, 110))
        glb = os.path.join(d, 'forma.glb')
        _korobka_glb(glb, (40, 160, 70))                                               # генератор выдумал зелёный зад
        out = os.path.join(d, 'out.glb')
        rep = K.vypolnit(glb, foto, out, g3=False)
        assert rep['статус'] == 'ok', rep
        assert rep['числа_до']['нет_на_фото'] > 0.05, rep['числа_до']
        assert rep['числа_после']['нет_на_фото'] <= 0.02, rep['числа_после']
        _j, _b, _ii, tex, V, F, uvc = CF.load_glb(out)
        lab = CF.rgb_to_lab(CF.face_colors(tex, uvc))
        import trimesh
        nz = trimesh.Trimesh(V, F, process=False).face_normals[:, 2]
        zad, pered = lab[nz < -0.5].mean(0), lab[nz > 0.5].mean(0)
        assert np.linalg.norm(zad - pered) < 8.0, (zad, pered)
        assert np.array_equal(tex[:, :32], CF.load_glb(glb)[3][:, :32])                  # левая половина (перёд, бока) — байт в байт


def test_pravka_kraski_zovet_chuzhie_grani_bez_tyl_ne_meryaem():
    """Z167-n5: мерка цвета (`measure`) тыл при известной камере не сверяет, а правка краски обязана по-прежнему красить выдуманный сзади цвет (тур крутит модель): и Г1,
    и мерка до/после зовут `chuzhie_grani(..., tyl_ne_meryaem=False)`. Мутант «Г1 или izmerit зовёт с True» — красный."""
    if not _have_geo():
        return
    zvali = []
    import paint_color_check as PC
    nastoyashchaya = PC.chuzhie_grani

    def sled(*a, **kw):
        zvali.append(kw.get('tyl_ne_meryaem', True))
        return nastoyashchaya(*a, **kw)

    PC.chuzhie_grani = sled
    try:
        with remlab_tmp.tmpdir('kraska-') as d:
            foto = _foto_pravdy(d, (190, 150, 110))
            glb = os.path.join(d, 'forma.glb')
            _korobka_glb(glb, (40, 160, 70))
            rep = K.vypolnit(glb, foto, os.path.join(d, 'out.glb'), g3=False)
            assert rep['статус'] == 'ok', rep
    finally:
        PC.chuzhie_grani = nastoyashchaya
    assert len(zvali) >= 3 and not any(zvali), zvali           # до, Г1, после — все с False


def test_skvoznoj_glb_ishodnyj_ne_pravitsya_i_merka_bez_vyhoda():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('kraska-') as d:
        foto = _foto_pravdy(d, (190, 150, 110))
        glb = os.path.join(d, 'forma.glb')
        _korobka_glb(glb, (40, 160, 70))
        do = open(glb, 'rb').read()
        rep = K.vypolnit(glb, foto, None)
        assert rep['статус'] == 'ok' and open(glb, 'rb').read() == do
        assert 'числа_до' in rep and 'г1' in rep


# ───────────── Г3б: решётка на ткани ─────────────
PS = {**P, 'setka_min_dolya': 0.15}          # текстура теста 512² — маленькая: порог «области» растим пропорционально (на 4096² хватает 0,01)


def _tkan_s_setkoj():
    """Ткань с шумом 512×512; большая решётка тёмных клеток (шаг 17); маленький кусочек решётки; одиночные тёмные точки (винты)."""
    rng = np.random.default_rng(1)
    base = 112 + rng.normal(0, 5, (512, 512))
    tex = np.repeat(base[..., None], 3, axis=2)
    for y in range(100, 400, 17):
        for x in range(60, 400, 17):
            tex[y:y + 10, x:x + 10] = 60 + rng.normal(0, 3, (10, 10, 1))
    for y in range(450, 490, 17):                    # маленькая решётка 40×40 — не область, швы и мелкие рисунки
        for x in range(440, 480, 17):
            tex[y:y + 10, x:x + 10] = 60
    tex[460:510, 150:210] = 60                       # сплошное тёмное пятно (кнопка, шов): плотное, но маленькое — не решётка
    tex[30:36, 450:456] = 20                         # винты
    tex[30:36, 30:36] = 20
    return np.clip(tex, 0, 255).astype(np.uint8)


def test_setka_bolshaya_reshyotka_snimaetsya_a_tochki_i_malenkoe_net():
    if not _have_geo():
        return
    tex = _tkan_s_setkoj()
    out, ch = K.snyat_setku(tex, np.ones(tex.shape[:2], dtype=bool), PS)
    L0, L1 = K.svetlota(tex), K.svetlota(out)
    ser = (slice(140, 360), slice(100, 360))
    assert (L0[ser] < 35).mean() > 0.2 and (L1[ser] < 35).mean() < 0.02, ((L0[ser] < 35).mean(), (L1[ser] < 35).mean())
    assert abs(float(np.median(L1[ser])) - float(np.median(L0[:60, 100:400]))) < 4          # уровень — как у ткани рядом
    zerno = float(L0[:60].std())
    assert 0.5 * zerno < float(L1[ser].std()) < 1.6 * zerno, (zerno, float(L1[ser].std()))     # зерно как у ткани рядом: не серая плита и не шум громче ткани
    for sl in ((slice(30, 36), slice(450, 456)), (slice(30, 36), slice(30, 36)), (slice(440, 500), slice(430, 500)), (slice(455, 512), slice(140, 220)), (slice(0, 60), slice(0, 512))):
        assert np.array_equal(out[sl], tex[sl])                                              # точки, малая решётка, ткань вдали — байт в байт
    assert ch['решётка_доля_текстуры'] > 0.2


def test_setka_oblast_menshe_poroga_doli_ne_reshyotka():
    if not _have_geo():
        return
    tex = _tkan_s_setkoj()
    out, ch = K.snyat_setku(tex, np.ones(tex.shape[:2], dtype=bool), {**PS, 'setka_min_dolya': 0.6})       # решётка занимает ~0,4 текстуры — меньше порога
    assert np.array_equal(out, tex) and ch['решётка_доля_текстуры'] == 0.0, ch


def test_setka_splosnaya_temnaya_plita_ne_reshyotka():
    if not _have_geo():
        return
    rng = np.random.default_rng(3)
    tex = np.clip(112 + rng.normal(0, 5, (512, 512, 1)), 0, 255).astype(np.uint8).repeat(3, axis=2)
    tex[150:350, 150:350] = 40                                                    # низ дивана: сплошная тёмная плита, у границы плотная «рамка» тёмных
    tex[170:178, 170:178] = 15
    out, ch = K.snyat_setku(tex, np.ones(tex.shape[:2], dtype=bool), PS)
    assert np.array_equal(out, tex) and ch['решётка_доля_текстуры'] == 0.0, ch


def test_setka_ne_trogaet_tkan_bez_reshyotki_i_maska_ogranichivaet():
    if not _have_geo():
        return
    tex = _tkan_s_setkoj()
    tex[90:410, 50:410] = np.clip(112 + np.random.default_rng(2).normal(0, 5, (320, 360, 1)), 0, 255).astype(np.uint8)   # решётку заменили тканью
    out, ch = K.snyat_setku(tex, np.ones(tex.shape[:2], dtype=bool), PS)
    assert np.array_equal(out, tex) and ch['решётка_доля_текстуры'] == 0.0
    tex = _tkan_s_setkoj()
    maska = np.ones(tex.shape[:2], dtype=bool)
    maska[:, :230] = False                                          # левее 230 — не наши тексели
    out, _ch = K.snyat_setku(tex, maska, PS)
    assert np.array_equal(out[:, :230], tex[:, :230]) and not np.array_equal(out[:, 230:400], tex[:, 230:400])


PD = {**PS, 'setka_min_dolya': 0.01, 'setka_tolshina_dolya': 0.1}      # как в бою: область от 1 % текстуры, рамка вокруг большой дыры не стирается


def _maska_s_dyroj(h):
    """Решётка 300×340 и посреди неё квадрат ткани h×h (светлая «дыра» внутри решётки); → (маска решётки, строка центра, столбец центра)."""
    tex = _tkan_s_setkoj()
    cy, cx = 250, 230
    tex[cy - h // 2:cy + h // 2, cx - h // 2:cx + h // 2] = np.clip(112 + np.random.default_rng(5).normal(0, 5, (h, h, 1)), 0, 255).astype(np.uint8)
    return K.setka_maska(K.svetlota(tex), PD), cy, cx


def test_setka_maska_svetlaya_dyra_vnutri_reshyotki_tozhe_reshyotka():
    if not _have_geo():
        return
    for h in (40, 80, 110):
        m, cy, cx = _maska_s_dyroj(h)
        assert m[cy, cx] and m[cy - h // 2 + 2, cx] and m[cy, cx + h // 2 - 2], h            # дыра внутри решётки — часть решётки, иначе остаётся светлое окно с краем
    assert not _maska_s_dyroj(80)[0][20, 20] and not _maska_s_dyroj(80)[0][480, 480]         # вне решётки маска пуста


def test_setka_maska_krupnaya_dyra_lomaet_reshyotku_a_ne_zalivaetsya():
    if not _have_geo():
        return
    m, cy, cx = _maska_s_dyroj(130)
    assert not m[cy, cx] and m.sum() > 50000, int(m.sum())            # большое светлое поле среди клеток — не «дыра решётки»: центр не в маске, а рамка решётки вокруг осталась


def test_vidimoe_klyuch_cli_peredayot_porog_20(monkeypatch):
    seen = {}

    def fake(glb, foto, out, g1=True, g3=True, P=None):
        seen.update(glb=glb, foto=foto, out=out, g1=g1, g3=g3, P=P)
        return {'статус': 'ok'}
    monkeypatch.setattr(K, 'vypolnit', fake)
    assert K.main(['a.glb', 'f.png', 'o.glb']) == 0 and seen['P'] is None, seen
    assert K.main(['a.glb', 'f.png', 'o.glb', '--vidimoe']) == 0 and seen['P'] == {'vidimoe_de': 20.0} and seen['g1'] and seen['g3'], seen
    assert K.main(['a.glb', 'f.png', '--merka', '--vidimoe']) == 0 and seen['out'] is None and seen['P'] == {'vidimoe_de': 20.0}, seen


if __name__ == '__main__':
    import pytest
    raise SystemExit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))


# ───────────── мерка: окно по ткани (Z116, шаг 1: крапинка букле и сетка — не пятно) ─────────────
def _plita(n=60, shag=1.0):
    """Плоскость n×n граней (центры на сетке) → xyz (n*n, 3)."""
    ix, iy = np.meshgrid(np.arange(n) * shag, np.arange(n) * shag)
    return np.stack([ix.ravel(), iy.ravel(), np.zeros(n * n)], 1)


def test_okno_srednee_k1_kak_est_i_okno_usrednyaet_krapinku():
    xyz = _plita(20)
    lab = np.tile(np.array([80.0, 0.0, 0.0]), (len(xyz), 1))
    lab[::7, 0] = 20.0                                                   # крапинка: каждая 7-я грань тёмная
    assert K.okno_srednee(lab, np.ones(len(lab)), xyz, 1) is lab         # k ≤ 1 — те же краски
    sm = K.okno_srednee(lab, np.ones(len(lab)), xyz, 16)
    assert sm[:, 0].std() < lab[:, 0].std() / 3 and 60 < sm[:, 0].min() and sm[:, 0].max() <= 80    # окно сгладило: между светлым и тёмным


def test_rasstoyanie_do_smesi_tochka_otrezok_treugolnik():
    c1 = np.array([[50.0, 0, 0]])
    assert abs(K.rasstoyanie_do_smesi(np.array([[50.0, 30, 40]]), c1)[0] - 50) < 1e-9                       # один центр — расстояние до точки
    c2 = np.array([[90.0, 0, 0], [10.0, 0, 0]])
    d = K.rasstoyanie_do_smesi(np.array([[50.0, 0, 0], [50.0, 12, 0], [120.0, 0, 0]]), c2)
    assert d[0] < 1e-9 and abs(d[1] - 12) < 1e-9 and abs(d[2] - 30) < 1e-9                                  # середина отрезка — смесь; сбоку 12; за концом — до конца
    c3 = np.array([[90.0, 0, 0], [10.0, 0, 0], [50.0, 60, 0]])
    d = K.rasstoyanie_do_smesi(np.array([[50.0, 20, 0], [50.0, 20, 15], [50.0, -20, 0]]), c3)
    assert d[0] < 1e-9 and abs(d[1] - 15) < 1e-9 and abs(d[2] - 20) < 1e-9                                  # внутри треугольника — смесь; над плоскостью 15; вне — до ребра


def _model_s_krapinkoj(dolya, kusok):
    """Плита 60×60 граней цвета L=80; `dolya` граней — L=30: либо россыпью (kusok=False), либо одним куском (kusok=True)."""
    n = 60
    xyz = _plita(n)
    lab = np.tile(np.array([80.0, 0.0, 0.0]), (n * n, 1))
    m = int(round(dolya * n * n))
    if kusok:
        lab[:m, 0] = 30.0
    else:
        lab[np.linspace(0, n * n - 1, m).astype(int), 0] = 30.0
    return xyz, lab, np.ones(n * n)


def test_pyatna_okno_krapinka_ne_pyatno_a_krupnoe_pyatno_pyatno():
    xyz, lab, ar = _model_s_krapinkoj(0.06, kusok=False)
    assert len(K.tsentry_materialov(lab, ar)) == 1                       # 6 % — меньше доли материала
    assert abs(K.dolya_pyaten(lab, ar) - 0.06) < 0.002                   # по одной грани — крапинка считается пятном (как было)
    assert K.dolya_pyaten_okno(lab, ar, xyz, 32) < 0.005                 # по окну ткани — нет
    xyz, lab, ar = _model_s_krapinkoj(0.06, kusok=True)                  # то же 6 %, но ОДНИМ куском 216 граней — это пятно
    assert K.dolya_pyaten_okno(lab, ar, xyz, 32) > 0.03
    assert abs(K.dolya_pyaten_okno(lab, ar, xyz, 1) - K.dolya_pyaten(lab, ar)) < 1e-12     # k ≤ 1 — прежняя мерка


def test_pyatna_okno_cherno_beloe_bukle_mezhdu_materialami_ne_pyatno_a_chuzhoj_cvet_da():
    n = 60
    xyz = _plita(n)
    rng = np.random.default_rng(7)
    lab = np.tile(np.array([90.0, 0.0, 0.0]), (n * n, 1))
    lab[rng.random(n * n) < 0.45, 0] = 12.0                              # два материала вперемешку (45 % тёмных) — оба больше 8 %
    ar = np.ones(n * n)
    assert len(K.tsentry_materialov(lab, ar)) == 2
    assert K.dolya_pyaten_okno(lab, ar, xyz, 32) < 0.01                  # окно — смесь на отрезке между центрами
    lab[:300, :] = [55.0, 60.0, 40.0]                                    # красное пятно сплошным куском 300 граней (8 %)
    assert K.dolya_pyaten_okno(lab, ar, xyz, 32, min_dolya=0.2) > 0.03   # красное — вне отрезка между чёрным и белым (порог материала 20 %: само пятно материалом не стало) — пятно


def test_merka_pyaten_beryot_okno_iz_parametrov_shaga():
    xyz, lab, ar = _model_s_krapinkoj(0.06, kusok=False)
    F = np.arange(len(xyz) * 3).reshape(-1, 3)
    V = np.repeat(xyz, 3, 0)                                             # у каждой грани три совпавшие вершины: центр грани = её точка
    g = {'V': V, 'F': F, 'area': ar}
    assert K.merka_pyaten(g, lab, {**P, 'okno_granej': 32}) < 0.005
    assert abs(K.merka_pyaten(g, lab, {**P, 'okno_granej': 0}) - 0.06) < 0.002      # 0 — по одной грани, как раньше
    assert K.DEFAULTS['okno_granej'] >= 16


def test_okno_srednee_vzveshivaet_po_ploshchadi():
    xyz = np.array([[0.0, 0, 0], [1.0, 0, 0], [2.0, 0, 0]])
    lab = np.array([[0.0, 0, 0], [0.0, 0, 0], [100.0, 0, 0]])
    sm = K.okno_srednee(lab, np.array([1.0, 1.0, 8.0]), xyz, 3)
    assert abs(sm[0, 0] - 80.0) < 1e-9                                   # большая грань весит 8 из 10 — не 1 из 3


def test_pyatna_okno_ne_vyshe_prezhnej_melkoe_pyatno_ne_razdutoe_oknom():
    xyz, lab, ar = _model_s_krapinkoj(0.006, kusok=True)                 # пятно 21 грань: окно в 32 грани размазало бы его на соседей
    staroe = K.dolya_pyaten(lab, ar)
    novoe = K.dolya_pyaten_okno(lab, ar, xyz, 32)
    assert novoe <= staroe + 1e-12 and abs(staroe - 0.006) < 0.001
    for dolya, kusok in ((0.02, True), (0.06, False), (0.2, True)):
        xyz, lab, ar = _model_s_krapinkoj(dolya, kusok)
        assert K.dolya_pyaten_okno(lab, ar, xyz, 32) <= K.dolya_pyaten(lab, ar) + 1e-12


def test_pyatna_okno_seraya_krapinka_mezhdu_chernym_i_belym_smes_a_ne_pyatno():
    n = 60
    xyz = _plita(n)
    rng = np.random.default_rng(11)
    u = rng.random(n * n)
    lab = np.tile(np.array([90.0, 0.0, 0.0]), (n * n, 1))
    lab[u < 0.36, 0] = 12.0                                              # белое 60 % (медиана — оно), чёрное 36 % — два материала
    lab[u > 0.96, 0] = 50.0                                              # 4 % серой крапинки: не материал (< 8 %), от обоих центров дальше ΔE 10
    ar = np.ones(n * n)
    assert len(K.tsentry_materialov(lab, ar)) == 2 and K.dolya_pyaten(lab, ar) > 0.03
    assert K.dolya_pyaten_okno(lab, ar, xyz, 32) < 0.005                 # окно серой с чёрным и белым — на отрезке между центрами


# ───────────── KHR_texture_transform: UV упакованного файла лежат в углу, масштаб возвращает их в 0…1 ─────────────
def _j_transform(**e):
    return {'materials': [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0, 'extensions': {'KHR_texture_transform': e}}}}]}


def test_preobrazovanie_uv_masshtab_sdvig_povorot_i_net_rasshireniya():
    assert K.preobrazovanie_uv({'materials': [{}]}) is None and K.preobrazovanie_uv({}) is None
    assert K.preobrazovanie_uv(_j_transform(scale=[1.0, 1.0], offset=[0.0, 0.0])) is None
    uv = np.array([[0.0625, 0.03125], [0.0, 0.0]])
    r = K.primenit_uv(uv, K.preobrazovanie_uv(_j_transform(scale=[16.0, 16.0], offset=[0.0, 0.0078125])))
    assert np.allclose(r, [[1.0, 0.5 + 0.0078125], [0.0, 0.0078125]])
    q = K.primenit_uv(np.array([[1.0, 0.0]]), K.preobrazovanie_uv(_j_transform(rotation=np.pi / 2)))     # по glTF: u' = cos·u + sin·v, v' = −sin·u + cos·v
    assert np.allclose(q, [[0.0, -1.0]], atol=1e-9)
    assert K.primenit_uv(uv, None) is uv
    assert np.allclose(K.primenit_uv(np.array([[0.5, 0.5]]), K.preobrazovanie_uv(_j_transform(scale=[7.5, 16.0]))), [[3.75, 8.0]])     # масштабы по осям разные


def _s_transformom(src, dst, k):
    """Копия glb: UV вершин уменьшены в k раз, в материале `KHR_texture_transform` с масштабом k (так пишет упаковщик)."""
    import json
    import struct
    raw = open(src, 'rb').read()
    n = struct.unpack('<I', raw[12:16])[0]
    j = json.loads(raw[20:20 + n].decode('utf-8'))
    binc = bytearray(raw[20 + n + 8:])
    prim = j['meshes'][0]['primitives'][0]
    acc = j['accessors'][prim['attributes']['TEXCOORD_0']]
    bv = j['bufferViews'][acc['bufferView']]
    o = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
    uv = np.frombuffer(bytes(binc[o:o + acc['count'] * 8]), dtype='<f4').reshape(-1, 2) / k
    binc[o:o + acc['count'] * 8] = uv.astype('<f4').tobytes()
    j['materials'][0]['pbrMetallicRoughness']['baseColorTexture']['extensions'] = {'KHR_texture_transform': {'scale': [k, k], 'offset': [0.0, 0.0]}}
    j['extensionsUsed'] = ['KHR_texture_transform']
    jb = json.dumps(j).encode()
    jb += b' ' * (-len(jb) % 4)
    tot = 12 + 8 + len(jb) + 8 + len(binc)
    open(dst, 'wb').write(struct.pack('<4sII', b'glTF', 2, tot) + struct.pack('<I4s', len(jb), b'JSON') + jb + struct.pack('<I4s', len(binc), b'BIN\x00') + bytes(binc))


def test_zagruzit_primenyaet_khr_texture_transform_cveta_granej_te_zhe_chto_bez_nego():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('uvt-') as d:
        a = os.path.join(d, 'a.glb')
        b = os.path.join(d, 'b.glb')
        _korobka_glb(a, (40, 120, 200))
        g0 = K.zagruzit(a)
        _s_transformom(a, b, 16.0)
        g1 = K.zagruzit(b)
        assert g1['uv'].max() <= 1.0 + 1e-3 and np.allclose(g1['uv'], g0['uv'], atol=1e-4)
        assert np.abs(g1['lab'] - g0['lab']).max() < 1e-6 and len(np.unique(g0['lab'].round(1), axis=0)) > 1


def test_proverka_uv_vne_0_1_i_v_uglu_otkaz_a_normalnye_i_blizkie_k_krayu_net():
    assert K.proverka_uv(np.array([[0.0, 0.0], [1.0, 1.0]])) == ''
    assert K.proverka_uv(np.array([[0.0, 0.0], [1.0002, 0.9]])) == ''                       # масштаб ×16,0037 от 0,0625 даёт чуть больше 1 — допуск
    assert 'вне 0…1' in K.proverka_uv(np.array([[0.0, 0.0], [1.5, 1.0]]))
    assert 'вне 0…1' in K.proverka_uv(np.array([[-0.2, 0.0], [1.0, 1.0]]))
    assert 'в углу' in K.proverka_uv(np.array([[0.0, 0.0], [0.0625, 0.0625]]))


def test_vypolnit_i_merka_ne_trogayut_model_esli_uv_ne_prishli_v_0_1(monkeypatch):
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('uvg-') as d:
        a = os.path.join(d, 'a.glb')
        b = os.path.join(d, 'b.glb')
        out = os.path.join(d, 'o.glb')
        _korobka_glb(a, (40, 120, 200))
        _s_transformom(a, b, 16.0)
        monkeypatch.setattr(K, 'preobrazovanie_uv', lambda j: None)                           # преобразование «забыли» — UV остались в углу
        rep = K.vypolnit(b, os.path.join(d, 'нет.png'), out)
        assert rep['статус'] == 'ne_provereno' and 'в углу' in rep['причина'] and os.path.getsize(out) == os.path.getsize(b)
        monkeypatch.undo()
        assert K.proverka_uv(K.zagruzit(b)['uv']) == ''                                       # с применением — в порядке

