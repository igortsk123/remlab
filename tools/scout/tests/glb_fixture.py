"""Фикстура тестов AVIF/WebP-текстур (Z167-n21): настоящий маленький GLB — квадрат с цветовой текстурой, который читают и наши разборщики, и trimesh.
Картинка — гладкий «фотографический» узор с шумом (не плоский цвет: AVIF/WebP на нём честно легче PNG)."""
from __future__ import annotations

import io
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
ASSETS = os.path.abspath(os.path.join(HERE, '..', '..', 'assets'))
for _p in (SCOUT, ASSETS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import glb_teksturi as GT  # noqa: E402


def kartinka(n: int = 192, seed: int = 7):
    """RGB-узор n×n: плавные градиенты + мелкий шум. Детерминированный."""
    from PIL import Image
    rng = np.random.RandomState(seed)
    y, x = np.mgrid[0:n, 0:n] / float(n)
    base = np.stack([120 + 90 * np.sin(6 * x + 2 * y), 110 + 80 * np.cos(5 * y - x), 90 + 70 * np.sin(4 * (x + y))], axis=-1)
    arr = np.clip(base + rng.normal(0, 1.5, base.shape), 0, 255).astype(np.uint8)
    return Image.fromarray(arr, 'RGB')


def kodirovat(im, fmt: str) -> bytes:
    b = io.BytesIO()
    kw = {'PNG': {}, 'JPEG': dict(quality=95, subsampling=0), 'AVIF': dict(quality=85, subsampling='4:4:4', speed=8), 'WEBP': dict(quality=95, method=4)}[fmt]
    im.save(b, fmt, **kw)
    return b.getvalue()


def kvadrat_glb(kartinka_bajty: bytes, mime: str = 'image/png') -> bytes:
    """GLB: квадрат (2 треугольника), UV, материал 0 с baseColorTexture 0, картинка — в бинарном чанке (как у наших моделей)."""
    pos = np.array([[-.5, -.5, 0], [.5, -.5, 0], [.5, .5, 0], [-.5, .5, 0]], '<f4')
    uv = np.array([[0, 1], [1, 1], [1, 0], [0, 0]], '<f4')
    idx = np.array([0, 1, 2, 0, 2, 3], '<u2')
    binb = pos.tobytes() + uv.tobytes() + idx.tobytes()                      # 48 + 32 + 12 = 92 байта, кратно 4
    binb += kartinka_bajty
    js = {
        'asset': {'version': '2.0'},
        'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}, 'indices': 2, 'material': 0}]}],
        'materials': [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}}}],
        'textures': [{'source': 0}],
        'images': [{'bufferView': 3, 'mimeType': mime}],
        'accessors': [
            {'bufferView': 0, 'componentType': 5126, 'count': 4, 'type': 'VEC3', 'min': [-.5, -.5, 0], 'max': [.5, .5, 0]},
            {'bufferView': 1, 'componentType': 5126, 'count': 4, 'type': 'VEC2'},
            {'bufferView': 2, 'componentType': 5123, 'count': 6, 'type': 'SCALAR'},
        ],
        'bufferViews': [
            {'buffer': 0, 'byteOffset': 0, 'byteLength': 48, 'target': 34962},
            {'buffer': 0, 'byteOffset': 48, 'byteLength': 32, 'target': 34962},
            {'buffer': 0, 'byteOffset': 80, 'byteLength': 12, 'target': 34963},
            {'buffer': 0, 'byteOffset': 92, 'byteLength': len(kartinka_bajty)},
        ],
        'buffers': [{'byteLength': len(binb)}],
    }
    return GT.sobrat(js, binb)


def glb_png(n: int = 192) -> bytes:
    return kvadrat_glb(kodirovat(kartinka(n), 'PNG'))


def glb_avif(n: int = 192) -> bytes:
    return GT.s_kartinkoj(glb_png(n), kodirovat(kartinka(n), 'AVIF'), GT.AVIF)


def glb_webp(n: int = 192) -> bytes:
    return GT.s_kartinkoj(glb_png(n), kodirovat(kartinka(n), 'WEBP'), GT.WEBP)


def est_avif() -> bool:
    from PIL import features
    return bool(features.check('avif'))
