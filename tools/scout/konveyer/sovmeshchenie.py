"""Совмещение уточнённой сетки с исходной (конвейер 2, Pixal3D → Direct3D; владелец TG 5257, T-20261212-12).

Краска переносится с исходной сетки: если уточнённая сместилась или повернулась, цвет ляжет не на то место. Мерка — IoU силуэтов в трёх проекциях в общих координатах.

    python3 -m tools.scout.konveyer.sovmeshchenie <исходная.glb> <уточнённая.glb>   → JSON {front, side, top, min, verdict}
"""
import gc
import json
import sys

import numpy as np

POROG = 0.5            # min IoU ниже — краска не с того места
PX, TOCHEK = 256, 600_000


def tochki(put: str) -> np.ndarray:
    """Точки поверхности. Только геометрия: силуэту материалы не нужны, а их загрузка вместе с кольцевыми ссылками trimesh держала ≈1,5 ГБ на товар — прогон из 19 товаров
    доходил до 12,8 ГБ и его снимал earlyoom (13.12). Мусор собираем сразу, пока не начат следующий товар."""
    import trimesh
    m = trimesh.load(put, force='mesh', process=False, skip_materials=True)
    p = np.asarray(trimesh.sample.sample_surface(m, TOCHEK, seed=1)[0])
    del m
    gc.collect()
    return p


def _maska(p, osi, lo, razmer):
    from scipy import ndimage
    ij = np.clip(((p[:, osi] - lo[osi]) / razmer * (PX - 1)).astype(int), 0, PX - 1)
    g = np.zeros((PX, PX), bool)
    g[ij[:, 0], ij[:, 1]] = True
    return ndimage.binary_fill_holes(ndimage.binary_closing(g, iterations=2))


def sravnit(a: np.ndarray, c: np.ndarray) -> dict:
    lo = np.minimum(a.min(0), c.min(0))
    razmer = float((np.maximum(a.max(0), c.max(0)) - lo).max())
    res = {}
    for imya, osi in (('front', [0, 1]), ('side', [2, 1]), ('top', [0, 2])):
        x, y = _maska(a, osi, lo, razmer), _maska(c, osi, lo, razmer)
        res[imya] = round(float((x & y).sum() / max(1, (x | y).sum())), 3)
    res['min'] = min(res[k] for k in ('front', 'side', 'top'))
    res['verdict'] = 'ok' if res['min'] >= POROG else 'mimo'
    return res


def sravnit_faily(ishodnaya: str, utochnennaya: str) -> dict:
    return sravnit(tochki(ishodnaya), tochki(utochnennaya))


if __name__ == '__main__':
    print(json.dumps(sravnit_faily(sys.argv[1], sys.argv[2])))
