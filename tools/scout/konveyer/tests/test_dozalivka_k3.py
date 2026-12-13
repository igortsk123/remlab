"""Дозаливка непрокрашенного в к3 (T-20261212-18): белёсое пятно заливается, настоящий белый цвет товара не трогается, материал краски сохраняется, непоправимое — брак с моделью."""
from __future__ import annotations

import json
import os
import struct

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('scipy')
trimesh = pytest.importorskip('trimesh')
Image = pytest.importorskip('PIL.Image')

from tools.scout.konveyer import dozalivka_k3 as DZ  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402

TKAN, BEL = (130, 112, 92), (178, 170, 180)


def _model(path, dolya_beloj: float):
    """Выпуклая «крышка» с развёрткой; полоса шириной `dolya_beloj` — белёсая. Материал — как у краски: своя карта блеска, двусторонний."""
    n = 24
    u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n))
    V = np.stack([u - 0.5, v - 0.5, 0.25 * np.sin(np.pi * u) * np.sin(np.pi * v)], -1).reshape(-1, 3)
    F = []
    for r in range(n - 1):
        for c in range(n - 1):
            a = r * n + c
            F += [[a, a + 1, a + n + 1], [a, a + n + 1, a + n]]
    uv = np.stack([0.02 + 0.96 * u, 0.02 + 0.96 * v], -1).reshape(-1, 2)
    tex = np.zeros((256, 256, 3), np.uint8)
    tex[:] = TKAN
    if dolya_beloj:
        tex[:, 100:100 + int(256 * dolya_beloj)] = BEL
    mr = np.full((256, 256, 3), 200, np.uint8)
    mat = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(tex), metallicRoughnessTexture=Image.fromarray(mr), metallicFactor=1.0, roughnessFactor=1.0, doubleSided=True)
    m = trimesh.Trimesh(V, np.array(F), process=False)
    m.visual = trimesh.visual.TextureVisuals(uv=uv, material=mat)
    m.export(str(path))
    return str(path)


def _foto(path, s_belym: bool = False):
    a = np.zeros((128, 128, 4), np.uint8)
    a[10:118, 10:118] = (*TKAN, 255)
    if s_belym:
        a[90:118, 10:118] = (*BEL, 255)
    Image.fromarray(a).save(str(path))
    return str(path)


def _doc(glb):
    b = open(glb, 'rb').read()
    return json.loads(b[20:20 + struct.unpack('<I', b[12:16])[0]])


def test_pyatno_zalito_material_cel(tmp_path):
    glb, rgba = _model(tmp_path / 'm.glb', 0.12), _foto(tmp_path / 'f.png')
    r = DZ.proverit(glb, rgba)
    assert r['itog'] == DZ.ITOG_ZALITO, r
    assert r['chisla']['nepokrasheno_do'] > 0.08 and r['chisla']['nepokrasheno_posle'] <= r['chisla']['nepokrasheno_porog']
    mat = _doc(glb)['materials'][0]
    assert 'metallicRoughnessTexture' in mat['pbrMetallicRoughness'] and mat['doubleSided'] is True
    povtor = DZ.proverit(glb, rgba)                                             # повторный прогон ничего не меняет
    assert povtor['itog'] == DZ.ITOG_CHISTO, povtor


@pytest.mark.parametrize('dolya, s_belym, itog', [(0.12, True, DZ.ITOG_NE), (0.0, False, DZ.ITOG_CHISTO), (0.45, False, DZ.ITOG_BRAK)])
def test_fajl_ne_menyaetsya(tmp_path, dolya, s_belym, itog):
    glb, rgba = _model(tmp_path / 'm.glb', dolya), _foto(tmp_path / 'f.png', s_belym)
    bylo = open(glb, 'rb').read()
    r = DZ.proverit(glb, rgba)
    assert r['itog'] == itog, r
    assert open(glb, 'rb').read() == bylo


def _tovar(tmp_path, dolya: float, s_belym: bool = False):
    papka = tmp_path / 't'
    papka.mkdir()
    fayly = {'glb_forma': _model(papka / 'glb_forma.glb', dolya), 'rgba': _foto(papka / 'rgba.png', s_belym)}
    return K.Tovar('1:2', str(papka), fayly)


@pytest.mark.parametrize('dolya, s_belym, status, zalit', [(0.12, False, 'proshla', True), (0.0, False, 'proshla', False),
                                                           (0.12, True, 'ne_provereno', False), (0.45, False, 'ne_proshla', False)])
def test_shag(tmp_path, dolya, s_belym, status, zalit):
    t = _tovar(tmp_path, dolya, s_belym)
    bylo = K.sha_fayla(t.fayl('glb_forma'))
    r = DZ.run(t, None).proverit()
    assert r.status == status, r
    assert K.sha_fayla(t.fayl('glb_forma')) == bylo                              # чужой выход не переписывается
    assert list(r.vyhod) == (['glb_shvy'] if zalit else [])
    assert os.path.isfile(os.path.join(t.papka, 'glb_shvy.glb')) == zalit
    assert r.chisla['nepokrasheno_porog'] > 0
    if status != 'proshla':
        assert 'непрокрашен' in r.prichina


def test_shagi_k3(tmp_path):
    koren = os.path.dirname(os.path.abspath(DZ.__file__))
    with open(os.path.join(koren, 'shagi-k3.json'), encoding='utf-8') as f:
        cfg = json.load(f)
    p = cfg['poryadok']
    assert p.index('gen') < p.index('dozalivka') < p.index('cvet') and p.index('chasti') < p.index('dozalivka')
    assert cfg['shagi']['gen']['versiya'] == '1'                                  # версия gen не поднимается: готовые пересчитались бы платно
    assert cfg['shagi']['dozalivka']['mashina'] is False and cfg['shagi']['dozalivka']['ocenka_dollary'] == 0.0
    assert 'glb_shvy' in cfg['shagi']['cvet']['vhod']
    z = cfg['zamena_vhoda']
    assert (z['glb_cvet'], z['glb_shvy'], z['glb_forma'], z['glb_postavlen']) == ('glb_shvy', 'glb_forma', 'glb_postavlen', 'glb_syroy')   # цвета нет — в упаковку идёт залитое
