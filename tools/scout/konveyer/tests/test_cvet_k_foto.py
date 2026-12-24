"""«Цвет к фото» для бесцветных товаров (Z116, пятна на тёмном глянце): оранжевое пятно на чёрном товаре подтягивается к цвету фото, светлота не меняется, цветной товар и чистая текстура не
трогаются, «слишком много» — не меняем и говорим «не проверено». Крошечные GLB собираются здесь же."""
from __future__ import annotations

import json
import os
import struct

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('scipy')
trimesh = pytest.importorskip('trimesh')
Image = pytest.importorskip('PIL.Image')

from tools.scout.konveyer import cvet_k_foto as CF  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402

CHERNYJ, SERYJ, OR = (22, 23, 22), (96, 98, 97), (150, 85, 30)      # оранжево-коричневое, как на Фитче


def _model(path, tex):
    """Выпуклая «крышка» с развёрткой; картина цвета — `tex` (uint8 H×W×3); у материала своя карта блеска и двусторонность — их шаг трогать не должен."""
    n = 16
    u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n))
    V = np.stack([u - 0.5, v - 0.5, 0.25 * np.sin(np.pi * u) * np.sin(np.pi * v)], -1).reshape(-1, 3)
    F = []
    for r in range(n - 1):
        for c in range(n - 1):
            a = r * n + c
            F += [[a, a + 1, a + n + 1], [a, a + n + 1, a + n]]
    uv = np.stack([0.02 + 0.96 * u, 0.02 + 0.96 * v], -1).reshape(-1, 2)
    mr = np.full(tex.shape, 200, np.uint8)
    mat = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(tex), metallicRoughnessTexture=Image.fromarray(mr), metallicFactor=1.0, roughnessFactor=1.0, doubleSided=True)
    m = trimesh.Trimesh(V, np.array(F), process=False)
    m.visual = trimesh.visual.TextureVisuals(uv=uv, material=mat)
    m.export(str(path))
    return str(path)


def _tex(osnova, pyatno=None, dolya=0.0):
    t = np.zeros((256, 256, 3), np.uint8)
    t[:] = osnova
    if pyatno and dolya:
        t[40:40 + int(256 * dolya), 60:180] = pyatno
    return t


def _foto(path, cvet):
    a = np.zeros((128, 128, 4), np.uint8)
    a[10:118, 10:118] = (*cvet, 255)
    Image.fromarray(a).save(str(path))
    return str(path)


def _doc(glb):
    b = open(glb, 'rb').read()
    return json.loads(b[20:20 + struct.unpack('<I', b[12:16])[0]])


def _lab_hroma(rgb):
    lab = CF.srgb_to_lab(np.asarray(rgb, np.uint8).reshape(1, 1, 3))[0, 0]
    return float(lab[0]), float(np.hypot(lab[1], lab[2]))


def test_pyatno_na_chernom_podtyagivaetsya_svetlota_ta_zhe(tmp_path):
    glb = _model(tmp_path / 'm.glb', _tex(CHERNYJ, OR, 0.25))
    r = CF.proverit(glb, _foto(tmp_path / 'f.png', CHERNYJ))
    assert r['itog'] == CF.ITOG_PODOGNANO, r
    t = CF._kartinka_cveta(glb)
    L0, h0 = _lab_hroma(OR)
    L1, h1 = _lab_hroma(t[60, 100])
    assert h0 > 30 and h1 < 3.5, (h0, h1)                                       # было ярко-оранжевое, стало бесцветное
    assert abs(L1 - L0) < 1.5, (L0, L1)                                          # светлота (блик) — прежняя
    assert (t[200, 20] == np.array(CHERNYJ)).all()                               # вне пятна — байт в байт
    mat = _doc(glb)['materials'][0]
    assert 'metallicRoughnessTexture' in mat['pbrMetallicRoughness'] and mat['doubleSided'] is True
    assert CF.proverit(glb, tmp_path / 'f.png')['itog'] == CF.ITOG_CHISTO       # повторный прогон ничего не меняет


def test_chistaya_tekstura_fajl_ne_menyaetsya(tmp_path):
    glb = _model(tmp_path / 'm.glb', _tex(SERYJ))
    do = open(glb, 'rb').read()
    r = CF.proverit(glb, _foto(tmp_path / 'f.png', SERYJ))
    assert r['itog'] == CF.ITOG_CHISTO and open(glb, 'rb').read() == do, r


def test_cvetnoj_tovar_ne_trogaem(tmp_path):
    derevo = (150, 100, 55)
    glb = _model(tmp_path / 'm.glb', _tex(derevo, OR, 0.25))
    do = open(glb, 'rb').read()
    r = CF.proverit(glb, _foto(tmp_path / 'f.png', derevo))
    assert r['itog'] == CF.ITOG_NE_CVET and open(glb, 'rb').read() == do, r


def test_slishkom_mnogo_ne_proveryaem_fajl_ne_menyaetsya(tmp_path):
    glb = _model(tmp_path / 'm.glb', _tex(OR))                                  # вся текстура оранжевая, фото чёрное — это не пятна
    do = open(glb, 'rb').read()
    r = CF.proverit(glb, _foto(tmp_path / 'f.png', CHERNYJ))
    assert r['itog'] == CF.ITOG_NE and open(glb, 'rb').read() == do, r


def test_foto_bez_tovara_ne_proveryaem(tmp_path):
    glb = _model(tmp_path / 'm.glb', _tex(CHERNYJ, OR, 0.25))
    pusto = tmp_path / 'p.png'
    Image.fromarray(np.zeros((64, 64, 4), np.uint8)).save(str(pusto))
    assert CF.proverit(glb, str(pusto))['itog'] == CF.ITOG_NE


def test_tonkij_ottenok_foto_ne_stiraetsya(tmp_path):
    """Тёплый серый (фото чуть тёплое) — слабый оттенок текстуры остаётся: подтягивается к цвету фото, а не к нулевой цветности."""
    teplyj = (110, 104, 96)
    glb = _model(tmp_path / 'm.glb', _tex(teplyj, OR, 0.25))
    r = CF.proverit(glb, _foto(tmp_path / 'f.png', teplyj))
    assert r['itog'] == CF.ITOG_PODOGNANO, r
    t = CF._kartinka_cveta(glb)
    assert (t[200, 20] == np.array(teplyj)).all()
    assert _lab_hroma(t[60, 100])[1] < _lab_hroma(teplyj)[1] + 4


def test_run_po_dogovoru_vyhod_tolko_pri_izmenenii(tmp_path):
    papka = tmp_path / '112923_1'
    papka.mkdir()
    glb = _model(papka / 'glb_forma.glb', _tex(CHERNYJ, OR, 0.25))
    foto = _foto(papka / 'rgba.png', CHERNYJ)
    tovar = K.Tovar('112923_1', str(papka), {'glb_forma': glb, 'rgba': foto})
    r = CF.run(tovar, {})
    assert r.status == 'proshla' and 'glb_cvet' in r.vyhod, r
    assert os.path.isfile(r.vyhod['glb_cvet']) and K.sha_fayla(r.vyhod['glb_cvet']) != K.sha_fayla(glb)
    chisto = tmp_path / '112923_2'
    chisto.mkdir()
    g2 = _model(chisto / 'glb_forma.glb', _tex(SERYJ))
    t2 = K.Tovar('112923_2', str(chisto), {'glb_forma': g2, 'rgba': _foto(chisto / 'rgba.png', SERYJ)})
    r2 = CF.run(t2, {})
    assert r2.status == 'proshla' and not r2.vyhod and not os.path.exists(str(chisto / 'glb_cvet.glb')), r2
    cv = tmp_path / '112923_3'
    cv.mkdir()
    g3 = _model(cv / 'glb_forma.glb', _tex((150, 100, 55)))
    t3 = K.Tovar('112923_3', str(cv), {'glb_forma': g3, 'rgba': _foto(cv / 'rgba.png', (150, 100, 55))})
    assert CF.run(t3, {}).status == 'ne_primenyaetsya'


def test_ne_podklyucheno_ni_v_odnom_konvejere():
    """ВЫКЛЮЧЕНО до показа владельцу «было | стало» (P-059): ни один shagi-*.json шаг не называет."""
    papka = os.path.dirname(CF.__file__)
    for f in os.listdir(papka):
        if f.startswith('shagi') and f.endswith('.json'):
            assert 'cvet_k_foto' not in open(os.path.join(papka, f), encoding='utf-8').read(), f


def test_svetlota_zaplatki_k_sosedyam_tolko_v_zaplatke(tmp_path):
    """«Стало 2»: в заплатке светлота подтягивается к соседним местам (блик нарисован вместе с оранжевым), вне заплаты и каймы — байт в байт; по умолчанию светлота не трогается."""
    glb = _model(tmp_path / 'm.glb', _tex(CHERNYJ, OR, 0.25))
    foto = _foto(tmp_path / 'f.png', CHERNYJ)
    R = {**CF.DEFAULTS, 'svetlota': True}
    r = CF.proverit(glb, foto, R)
    assert r['itog'] == CF.ITOG_PODOGNANO, r
    t = CF._kartinka_cveta(glb)
    L, h = _lab_hroma(t[60, 100])
    assert abs(L - _lab_hroma(CHERNYJ)[0]) < 2.5 and h < 3.5, (L, h)             # заплата слилась с чёрным: и цвет, и светлота
    assert (t[200, 20] == np.array(CHERNYJ)).all() and (t[150, 100] == np.array(CHERNYJ)).all()    # вдали от заплаты — байт в байт
    assert CF.proverit(glb, foto, R)['itog'] == CF.ITOG_CHISTO               # повтор ничего не меняет
    obychnyj = _model(tmp_path / 'm2.glb', _tex(CHERNYJ, OR, 0.25))
    CF.proverit(obychnyj, foto)
    assert _lab_hroma(CF._kartinka_cveta(obychnyj)[60, 100])[0] > 30             # без svetlota блик остаётся
