"""Z167-n21 § 9 плана ночи 27→28.12 (Astra): GLB с ЧЕТЫРЬМЯ картами — альбедо, normal, MR (металл/шероховатость), sheenColor — в AVIF/PNG.
Прохождение GLB с одной текстурой этого не гарантирует: проверяем сохранность остальных карт, KHR_texture_transform, KHR_materials_sheen, meshopt после gltfpack, общие картинки.
Запуск: python tools/scout/tests/test_glb_4karty.py (нужны numpy, pillow с AVIF/WebP, trimesh; gltfpack — как в test_glb_teksturi)."""
from __future__ import annotations

import copy
import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_glb_4karty')

import glb_fixture as F  # noqa: E402
import glb_teksturi as GT  # noqa: E402

TR_MR = {'scale': [2.0, 2.0], 'offset': [0.1, 0.2]}
TR_SHEEN = {'scale': [3.0, 3.0]}
PNG = {i: F.kodirovat(F.kartinka(128, s), 'PNG') for i, s in enumerate((1, 2, 3, 4))}          # 0 альбедо · 1 normal · 2 MR · 3 sheenColor


def glb_4karty(obshchaya_s_sheen: bool = False) -> bytes:
    """Квадрат с материалом: baseColor (тек. 0), normal (1), metallicRoughness (2), KHR_materials_sheen.sheenColorTexture (3); у normal/MR/sheen — KHR_texture_transform."""
    js, b = GT.razobrat(F.kvadrat_glb(PNG[0]))
    b = bytearray(b)
    ids = [0] + [GT._dobavit_kartinku(js, b, PNG[i], 'image/png') for i in (1, 2, 3)]
    js['textures'] = [{'source': i} for i in ids]
    if obshchaya_s_sheen:
        js['textures'][3] = {'source': 0}                 # sheenColor читает ТУ ЖЕ картинку, что альбедо
    js['materials'] = [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}, 'metallicFactor': 1.0, 'roughnessFactor': 0.35,
                                                'metallicRoughnessTexture': {'index': 2, 'extensions': {'KHR_texture_transform': copy.deepcopy(TR_MR)}}},
                        'normalTexture': {'index': 1, 'scale': 0.8, 'extensions': {'KHR_texture_transform': copy.deepcopy(TR_MR)}},
                        'extensions': {'KHR_materials_sheen': {'sheenColorFactor': [1, 1, 1], 'sheenRoughnessFactor': 0.5,
                                                               'sheenColorTexture': {'index': 3, 'extensions': {'KHR_texture_transform': copy.deepcopy(TR_SHEEN)}}}}}]
    js['extensionsUsed'] = ['KHR_texture_transform', 'KHR_materials_sheen']
    return GT.sobrat(js, bytes(b))


def _kartinka_tekstury(js, binb, i):
    return GT.bajty_kartinki(js['images'][GT.istochnik(js['textures'][i])], js, binb)


def _avif(i):
    return F.kodirovat(F.kartinka(128, i + 10), 'AVIF')


def _s_avif_alb_sheen(data):
    d = GT.s_kartinkoj(data, _avif(0), GT.AVIF, tekstura=0)
    return GT.s_kartinkoj(d, _avif(3), GT.AVIF, tekstura=3)


def test_avif_na_albedo_i_sheen_normal_i_mr_ostayutsya_png_bajt_v_bajt():
    js, b = GT.razobrat(_s_avif_alb_sheen(glb_4karty()))
    assert [GT.rasshirenie_tekstury(t) for t in js['textures']] == [GT.AVIF, None, None, GT.AVIF]
    assert 'source' not in js['textures'][0] and 'source' not in js['textures'][3]
    assert _kartinka_tekstury(js, b, 1) == PNG[1] and _kartinka_tekstury(js, b, 2) == PNG[2], 'карты данных не тронуты'
    assert GT.format_po_bajtam(_kartinka_tekstury(js, b, 0)) == GT.format_po_bajtam(_kartinka_tekstury(js, b, 3)) == 'avif'
    assert GT.AVIF in js['extensionsUsed'] and GT.AVIF in js['extensionsRequired']


def test_texture_transform_i_sheen_ne_teryayutsya():
    ishod = GT.razobrat(glb_4karty())[0]['materials']
    js = GT.razobrat(_s_avif_alb_sheen(glb_4karty()))[0]
    assert js['materials'] == ishod, 'материал (KHR_materials_sheen, KHR_texture_transform, factors) не изменился ни в одном поле'
    assert 'KHR_texture_transform' in js['extensionsUsed'] and 'KHR_materials_sheen' in js['extensionsUsed']


def test_normal_i_mr_v_avif_otkaz_a_sheen_i_albedo_mozhno():
    g = glb_4karty()
    for i in (1, 2):
        try:
            GT.s_kartinkoj(g, _avif(i), GT.AVIF, tekstura=i)
            raise AssertionError(f'текстура {i} (карта данных) ушла в AVIF')
        except ValueError as e:
            assert 'карта данных' in str(e), e
    GT.s_kartinkoj(g, _avif(1), GT.AVIF, tekstura=1, linejnaya=True)          # явное слово — можно
    GT.s_kartinkoj(g, F.kodirovat(F.kartinka(128, 5), 'PNG'), None, tekstura=1)  # PNG — всегда можно


def test_roli_tekstury():
    js = GT.razobrat(glb_4karty())[0]
    assert GT.roli_tekstury(js, 0) == {'baseColorTexture'} and GT.roli_tekstury(js, 1) == {'normalTexture'}
    assert GT.roli_tekstury(js, 2) == {'metallicRoughnessTexture'} and GT.roli_tekstury(js, 3) == {'sheenColorTexture'}
    assert GT.roli_tekstury(js, 9) == set()


def test_obshchaya_kartinka_ne_menyaetsya_na_meste():
    """sheenColor и альбедо читают ОДНУ картинку; AVIF на альбедо не должен превращать картинку sheen в AVIF без расширения."""
    g = glb_4karty(obshchaya_s_sheen=True)
    js, b = GT.razobrat(GT.s_kartinkoj(g, _avif(0), GT.AVIF, tekstura=0))
    assert GT.rasshirenie_tekstury(js['textures'][0]) == GT.AVIF and GT.rasshirenie_tekstury(js['textures'][3]) is None
    raw3 = _kartinka_tekstury(js, b, 3)
    assert GT.format_po_bajtam(raw3) == 'png' and js['images'][GT.istochnik(js['textures'][3])]['mimeType'] == 'image/png', 'картинка sheen осталась PNG'
    assert GT.istochnik(js['textures'][0]) != GT.istochnik(js['textures'][3])


def test_sovmestnaya_kopiya_chetyrjoh_kart():
    import numpy as np
    from PIL import Image
    d = _s_avif_alb_sheen(glb_4karty())
    js, b = GT.razobrat(GT.sovmestnaya_kopiya(d))
    assert not GT.zayavleno_avif_webp(js) and GT.AVIF not in (js.get('extensionsUsed') or [])
    assert 'KHR_texture_transform' in js['extensionsUsed'] and 'KHR_materials_sheen' in js['extensionsUsed']
    assert js['materials'] == GT.razobrat(glb_4karty())[0]['materials']
    assert _kartinka_tekstury(js, b, 1) == PNG[1] and _kartinka_tekstury(js, b, 2) == PNG[2]
    for i in (0, 3):
        raw = _kartinka_tekstury(js, b, i)
        assert GT.format_po_bajtam(raw) == 'png'
        im = np.asarray(Image.open(io.BytesIO(raw)).convert('RGB'), float)
        ref = np.asarray(Image.open(io.BytesIO(_avif(i))).convert('RGB'), float)
        assert abs(im - ref).max() <= 1, 'PNG-копия = декодированный AVIF'


def test_posle_gltfpack_avif_na_albedo_i_sheen_meshopt_transform_i_vse_karty_celi():
    import trimesh
    import mesh_render as MR
    exe = MR.gltfpack_put()
    assert exe, 'gltfpack нужен (CI ставит ustanovit_gltfpack.py)'
    with remlab_tmp.tmpdir('n21-4karty-') as td:
        a, pk = os.path.join(td, 'a.glb'), os.path.join(td, 'p.glb')
        open(a, 'wb').write(glb_4karty())
        r = subprocess.run([exe, '-i', a, '-o', pk, '-cc'], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-200:]
        pack = open(pk, 'rb').read()
        js0, b0 = GT.razobrat(pack)
        assert 'EXT_meshopt_compression' in js0['extensionsUsed'] and len(js0['textures']) == 4
        # gltfpack сам дописал KHR_texture_transform альбедо (квантование UV) и умножил масштабы остальных — это «исходное» для проверки
        izm = GT.razobrat(_perezapis(pack))[0]
        assert izm['materials'] == js0['materials']
        out = _s_avif_alb_sheen(pack)
        js, b = GT.razobrat(out)
        assert js['materials'] == js0['materials'], 'ни одно поле материала после подмены картинок не изменилось'
        assert [GT.rasshirenie_tekstury(t) for t in js['textures']] == [GT.AVIF, None, None, GT.AVIF]
        assert _kartinka_tekstury(js, b, 1) == _kartinka_tekstury(js0, b0, 1) and _kartinka_tekstury(js, b, 2) == _kartinka_tekstury(js0, b0, 2)
        assert 'EXT_meshopt_compression' in js['extensionsRequired'] and GT.AVIF in js['extensionsRequired']
        _prover_bufer(js, b)
        q = os.path.join(td, 'q.glb')
        open(q, 'wb').write(out)
        with MR.chitaemyj(q) as path:                            # служба фото: совместимая копия (AVIF → PNG), геометрия meshopt открывается
            sc = trimesh.load(path, force='scene')
            assert sum(len(g.faces) for g in sc.geometry.values()) == 2
        assert len(out) < len(pack), 'AVIF должен весить меньше PNG'


def _perezapis(data):
    js, b = GT.razobrat(data)
    return GT.sobrat(js, GT.perepakovat(js, b))                  # пустая подмена: байты каждого bufferView те же, смещения пересчитаны


def _prover_bufer(js, b):
    """Каждый bufferView буфера 0 внутри бинарного чанка, диапазоны (по реальным байтам, у meshopt — из расширения) не пересекаются."""
    spans = []
    for bv in js['bufferViews']:
        bufer, off, ln = GT._gde_dannye(bv)
        if bufer == 0:
            assert off + ln <= len(b), (off, ln, len(b))
            spans.append((off, off + ln))
    spans.sort()
    assert all(x[1] <= y[0] for x, y in zip(spans, spans[1:])), 'байты bufferView перекрываются'


TESTS = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]

if __name__ == '__main__':
    bad = 0
    for t in TESTS:
        try:
            t()
            print('ok  ', t.__name__)
        except AssertionError as e:
            bad += 1
            print('FAIL', t.__name__, e)
    print(f'{len(TESTS) - bad} passed, {bad} failed')
    sys.exit(1 if bad else 0)
