#!/usr/bin/env python3
"""Сжатая meshopt модель → кадр есть, и тот же, что у несжатой (директор 14.12: служба фото отклоняла модели конвейера, браузер их показывал)."""
import os
import subprocess
import sys
import tempfile

import numpy as np
import trimesh
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import mesh_render as MR  # noqa: E402
import remlab_tmp  # noqa: E402  временное теста — на диске, не в /tmp

remlab_tmp.use('mesh_szhatye-selftest')


def _model(put: str) -> None:
    """Ящик с картинкой из четырёх цветов по развёртке: поедет развёртка — поедут цвета."""
    kart = np.zeros((64, 64, 3), np.uint8)
    kart[:32, :32], kart[:32, 32:], kart[32:, :32], kart[32:, 32:] = (220, 30, 30), (30, 200, 30), (30, 30, 220), (230, 220, 30)
    m = trimesh.creation.box(extents=(1.0, 0.8, 0.6)).subdivide().subdivide()
    m.unmerge_vertices()
    v, nl = m.vertices, m.face_normals.repeat(3, axis=0)
    osi = np.argsort(np.abs(nl), axis=1)[:, :2]                        # две оси в плоскости грани
    uv = np.take_along_axis(v, np.sort(osi, axis=1), axis=1) + 0.5
    m.visual = trimesh.visual.TextureVisuals(uv=np.clip(uv, 0, 1), material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(kart)))
    m.export(put)


def _kadr(put: str) -> np.ndarray:
    return np.asarray(MR.render(MR.load_parts(put), 35.0, 25.0, size=(240, 240)).convert('RGB'), np.float32)


def test_szhataya_model_daet_kadr():
    exe = MR.gltfpack_put()
    assert exe, 'нет gltfpack: python3 tools/ops/ustanovit_gltfpack.py ~/.local/bin'
    with tempfile.TemporaryDirectory() as d:
        obychnaya, szhataya = os.path.join(d, 'a.glb'), os.path.join(d, 'b.glb')
        _model(obychnaya)
        subprocess.run([exe, '-i', obychnaya, '-o', szhataya, '-cc'], check=True, capture_output=True)
        ext = set(MR.glb_json(szhataya)['extensionsUsed'])
        assert {'EXT_meshopt_compression', 'KHR_texture_transform'} <= ext, ext
        try:
            golym = sum(len(g.faces) for g in trimesh.load(szhataya, force='scene').geometry.values())
        except Exception:  # noqa: BLE001
            golym = 0
        assert golym == 0, 'контроль: без декодера сжатая модель пустая'
        a, b = _kadr(obychnaya), _kadr(szhataya)
        cveta = {tuple(c) for c in (b[::4, ::4].reshape(-1, 3) > 150).astype(int).tolist()}
        assert {(1, 0, 0), (0, 1, 0), (0, 0, 1)} & cveta, cveta            # на кадре цвета картинки, а не серый ящик
        assert float(np.abs(a - b).mean()) < 4.0, float(np.abs(a - b).mean())
        assert MR.pochemu_ne_otkroetsya(szhataya) == '' and MR.pochemu_ne_otkroetsya(obychnaya) == ''


def test_neotkryvaemaya_model_nazvana():
    with tempfile.TemporaryDirectory() as d:
        put = os.path.join(d, 'x.glb')
        with open(put, 'wb') as f:
            f.write(b'x' * 100)
        assert MR.pochemu_ne_otkroetsya(put) == 'не GLB'


if __name__ == '__main__':
    test_szhataya_model_daet_kadr()
    test_neotkryvaemaya_model_nazvana()
    print('test_mesh_szhatye: ok')
