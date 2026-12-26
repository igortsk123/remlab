"""Z116 шаг 6 (а, б): эталон цвета с фото — устойчивый основной цвет, а не «светлые места»; две мерки и запись «нужный сдвиг / применённый / предел». Без Chromium и моделей."""
import numpy as np

from tools.scout.konveyer import shag_cvet_k2 as K2

P = K2.DEFAULTS


def _tochki_s_biklami():
    """Глянцевый фасад / дерево: основная краска с мелким разбросом, 40 % точек — блик (светлее и бледнее: смесь с белым), 5 % — глубокая тень."""
    rng = np.random.default_rng(3)
    n = 4000
    kraska = np.array([150.0, 100.0, 60.0])
    rgb = kraska + rng.normal(0, 4, (n, 3))
    blik = rng.random(n) < 0.4
    t = rng.uniform(0.25, 0.6, blik.sum())[:, None]
    rgb[blik] = rgb[blik] * (1 - t) + 235.0 * t
    ten = (~blik) & (rng.random(n) < 0.07)
    rgb[ten] *= 0.35
    return np.clip(rgb, 0, 249).astype(np.uint8), kraska.astype(np.uint8)


def test_yadro_ne_idet_v_cvet_bika_a_svetlye_mesta_idut():
    import color_fidelity as CF
    from tools.scout.konveyer import shag_cvet as C
    rgb, kraska = _tochki_s_biklami()
    R = CF.rules()
    osnovnoj = CF.rgb_to_lab(kraska[None, :])[0]
    yadro = K2.yadro_cveta(rgb, R, P)[0]
    svetlye = C._svetlye(rgb, R, C.DEFAULTS['win'])[0]
    assert np.abs(yadro - osnovnoj).max() < 3.0, (yadro, osnovnoj)
    assert svetlye[0] - osnovnoj[0] > 4.0 and np.hypot(*svetlye[1:]) < np.hypot(*osnovnoj[1:]) - 2.0, (svetlye, osnovnoj)      # прежний эталон — светлее и бледнее краски (Маунт, Венда)


def test_tochka_cveta_vybor_sposoba_odin_klyuch():
    import color_fidelity as CF
    from tools.scout.konveyer import shag_cvet as C
    rgb, _ = _tochki_s_biklami()
    R = CF.rules()
    assert np.allclose(K2.tochka_cveta(rgb, R, {**P, 'etalon': 'svetlye'})[0], C._svetlye(rgb, R, C.DEFAULTS['win'])[0])
    assert np.allclose(K2.tochka_cveta(rgb, R, {**P, 'etalon': 'yadro'})[0], K2.yadro_cveta(rgb, R, P)[0])
    assert K2.yadro_cveta(rgb[:10], R, P) is None and K2.yadro_cveta(np.full((100, 3), 255, np.uint8), R, P) is None     # мало точек / всё пересвечено


def test_predely_sdviga_nazyvaet_sorvavshijsya_predel():
    assert K2.predely_sdviga(np.array([10.0, 3.0, -2.0]), np.array([10.0, 3.0, -2.0]), P) == []
    assert K2.predely_sdviga(np.array([30.0, 0.0, 0.0]), np.array([18.0, 0.0, 0.0]), P) == ['sdvig_l']
    assert K2.predely_sdviga(np.array([45.0, 0.0, 0.0]), np.array([40.0, 0.0, 0.0]), {**P, 'sdvig_l_vverh': 40.0}) == ['sdvig_l_rovnaya']
    assert K2.predely_sdviga(np.array([0.0, -30.0, 28.0]), np.array([0.0, -24.0, 24.0]), P) == ['sdvig_ab']


def test_mediana_po_ves_a_ne_srednee():
    lab = np.array([[10.0, 0, 0], [50.0, 0, 0], [52.0, 1, 1], [90.0, 0, 0]])
    assert np.allclose(K2.mediana_po_ves(lab, np.array([1.0, 1, 1, 1]))[0], 50.0)
    assert K2.mediana_po_ves(lab, np.array([0.1, 0.1, 0.1, 5.0]))[0] == 90.0        # вес — площадь грани: большая грань решает


def _korobka(tmp_path, tex_rgb, foto_rgb, shum=0.0):
    import trimesh
    from PIL import Image
    from trimesh.visual import TextureVisuals
    from trimesh.visual.material import PBRMaterial
    box = trimesh.creation.box(extents=(0.8, 0.5, 0.4)).subdivide().subdivide()
    box.unmerge_vertices()
    box.visual = TextureVisuals(uv=np.full((len(box.vertices), 2), 0.5), material=PBRMaterial(baseColorTexture=Image.new('RGB', (64, 64), tex_rgb), metallicFactor=0.0))
    glb, foto = str(tmp_path / 'm.glb'), str(tmp_path / 'f.png')
    box.export(glb)
    rgb = np.full((400, 400, 3), foto_rgb, float) + np.random.default_rng(0).normal(0, shum, (400, 400, 1))
    alfa = np.zeros((400, 400), np.uint8)
    alfa[100:300, 40:360] = 255
    Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alfa]), 'RGBA').save(foto)
    return glb, foto


def _tur_kak_tekstura(glb_, foto_, yaw, el, px):                  # «свет тура» отдаёт цвет записанной текстуры как есть
    import color_fidelity as CF
    return np.full((px, px, 3), np.asarray(CF.load_glb(glb_)[3])[0, 0, :3], np.uint8)


def test_otchet_dve_merki_i_predel_sdviga(tmp_path):
    """Сильно тёмная модель, светлое ровное фото: нужный сдвиг светлоты больше предела для ровной краски → в отчёте именно этот предел; мерка «без света» видит, что модель темнее фото."""
    glb, foto = _korobka(tmp_path, (10, 10, 10), (190, 190, 190))
    r = K2.vypolnit(glb, foto, str(tmp_path / 'a.glb'), tur=_tur_kak_tekstura, pcc=lambda *a, **k: {})
    mk = r['числа']['merki']
    assert set(mk) == {'способ_эталона', 'эталон_фото_Lab', 'без_света', 'тур_0.9', 'сдвиг'} and mk['способ_эталона'] == 'yadro', mk
    assert mk['сдвиг']['нужный'][0] > P['sdvig_l_rovnaya'] and 'sdvig_l_rovnaya' in mk['сдвиг']['сработавший_предел'], mk
    assert abs(mk['сдвиг']['применённый'][0] - P['sdvig_l_rovnaya']) < 1.0, mk
    assert mk['без_света']['ΔL'] < -5 and not mk['без_света']['ok'] and not mk['без_света']['svetlee_foto'], mk
    assert mk['тур_0.9']['ΔL'] == r['числа']['ΔL'] and mk['тур_0.9']['ΔE'] == r['числа']['ΔE']


def test_merka_bez_sveta_svetlee_foto_otmechaetsya_no_status_ne_menyaet(tmp_path):
    """Модель светлее фото на много L: мерка без света это записывает (шаг 6в — осветление Венды/Маунта видно в отчёте); статус решает мерка тура, как раньше."""
    import color_fidelity as CF
    glb, foto = _korobka(tmp_path, (230, 230, 230), (120, 120, 120))
    cel = CF.rgb_to_lab(np.array([[120, 120, 120]], np.uint8))[0]

    def tur_ok(glb_, foto_, yaw, el, px):                          # свет тура «всегда сходится» с фото, а краска файла при этом остаётся светлой
        return np.full((px, px, 3), 120, np.uint8)

    r = K2.vypolnit(glb, foto, str(tmp_path / 'b.glb'), tur=tur_ok, pcc=lambda *a, **k: {})
    mk = r['числа']['merki']
    assert r['статус'] == K2.C.PROSHLA and mk['тур_0.9']['ok'], r
    assert mk['без_света']['ΔL'] > P['svetlee_foto'] and mk['без_света']['svetlee_foto'] and not mk['без_света']['ok'], mk
    assert abs(mk['эталон_фото_Lab'][0] - cel[0]) < 1.0 and mk['без_света']['модель_Lab'][0] > 85, mk


def _tochki_bleklye_toj_zhe_svetloty():
    """Краска с заметным разбросом + 48 % точек той же светлоты, но почти без цвета (серый налёт): светлотой их не отсечь — только цветностью."""
    rng = np.random.default_rng(5)
    n = 4000
    seryj = rng.random(n) < 0.48
    rgb = np.array([150.0, 100.0, 60.0]) + rng.normal(0, 6, (n, 3))
    rgb[seryj] = 112.0 + rng.normal(0, 2, (seryj.sum(), 3))
    return np.clip(rgb, 0, 249).astype(np.uint8), seryj


def test_yadro_otsekaet_seryj_nalet_po_cvetnosti_a_ne_tolko_po_svetlote():
    import color_fidelity as CF
    R = CF.rules()
    rgb, seryj = _tochki_bleklye_toj_zhe_svetloty()
    kraska = np.median(CF.rgb_to_lab(rgb[~seryj]), axis=0)
    s_filtrom = K2.yadro_cveta(rgb, R, P)[0]
    bez_filtra = K2.yadro_cveta(rgb, R, {**P, 'yadro_ab': 1e9})[0]
    d_s, d_bez = np.linalg.norm(s_filtrom - kraska), np.linalg.norm(bez_filtra - kraska)
    assert d_s < d_bez - 2.0, (d_s, d_bez, s_filtrom, bez_filtra, kraska)


def test_kadr_tura_idet_cherez_tot_zhe_etalon_chto_foto(tmp_path):
    """Кадр тура с бликами (40 % точек светлее и бледнее): при эталоне «ядро» мерка тура не видит осветления, при прежних «светлых местах» видит — значит, кадр берёт тот же способ, что и фото."""
    glb, foto = _korobka(tmp_path, (150, 100, 60), (150, 100, 60))

    def tur_s_biklami(glb_, foto_, yaw, el, px):
        rng = np.random.default_rng(7)
        kadr = np.full((px, px, 3), (150.0, 100.0, 60.0)) + rng.normal(0, 3, (px, px, 3))
        blik = rng.random((px, px)) < 0.4
        t = rng.uniform(0.3, 0.6, (px, px, 1))
        kadr = np.where(blik[..., None], kadr * (1 - t) + 235.0 * t, kadr)
        return np.clip(kadr, 0, 249).astype(np.uint8)

    r_yadro = K2.vypolnit(glb, foto, str(tmp_path / 'y.glb'), tur=tur_s_biklami, pcc=lambda *a, **k: {})
    r_svetlye = K2.vypolnit(glb, foto, str(tmp_path / 's.glb'), P={'etalon': 'svetlye'}, tur=tur_s_biklami, pcc=lambda *a, **k: {})
    mk = r_yadro['числа']['merki']['тур_0.9']
    assert abs(mk['ΔL']) < 3.0, mk
    assert abs(r_svetlye['числа']['merki']['тур_0.9']['ΔL']) > abs(mk['ΔL']) + 2.0, r_svetlye['числа']['merki']


def test_yadro_otsekaet_svetlyj_nalet_toj_zhe_cvetnosti_po_svetlote():
    """Блик, чья цветность близка к краске (цветность его не отсекает), но светлее на 6–7 L: в ядро входить не должен (отсечение по MAD светлоты)."""
    import color_fidelity as CF
    rng = np.random.default_rng(5)
    n = 4000
    kraska = np.array([150.0, 100.0, 60.0])
    rgb = kraska + rng.normal(0, 3, (n, 3))
    nalet = rng.random(n) < 0.48
    rgb[nalet] = rgb[nalet] * 1.18
    rgb = np.clip(rgb, 0, 249).astype(np.uint8)
    R = CF.rules()
    osnovnoj = CF.rgb_to_lab(kraska.astype(np.uint8)[None, :])[0]
    yadro = K2.yadro_cveta(rgb, R, P)[0]
    assert abs(yadro[0] - osnovnoj[0]) < 0.8, (yadro, osnovnoj)
