"""Кадр «до/после» волнистости фасада (T-20261212-08, TG 5215): карта высоты фасада (мм от плоскости) → «рельефная тень» с боковым светом и усилением (иначе доли миллиметра не видны), две модели друг под другом, одна и та же шкала.
    python tools/scout/konveyer/volna_kadr.py ДО.glb ПОСЛЕ.glb РОЛЬ ВЫХОД.png "подпись до" "подпись после" [--gain 25]
Модели — выровненные (GLB из `volnistost.py --out`, геометрия)."""
import argparse
import os
import sys

import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proreza as PR  # noqa: E402
import volnistost as VO  # noqa: E402


def relef(glb, role):
    m = trimesh.load(glb, process=False, force='mesh')
    v, f = np.asarray(m.vertices), np.asarray(m.faces)
    best = None
    for nm, vv, st in VO._storony(v):
        k = PR.karta_glubiny(vv, f, st)
        if k is None:
            continue
        D, occ, cell, org, Dp = k
        plos = VO._ploskost_fasada(D, occ, cell, Dp)
        if plos is None:
            continue
        if best is None or plos[3].sum() > best[0]:
            best = (int(plos[3].sum()), D, occ, cell, plos)
    _n, D, occ, cell, plos = best
    gy, gx = np.mgrid[0:D.shape[0], 0:D.shape[1]]
    P = plos[0] + plos[1] * gx * cell + plos[2] * gy * cell
    r = np.where(plos[3], D - P, 0.0)
    return r, plos[3], cell


def main(argv=None):
    import scipy.ndimage as ndi
    ap = argparse.ArgumentParser()
    ap.add_argument('do')
    ap.add_argument('posle')
    ap.add_argument('role')
    ap.add_argument('out')
    ap.add_argument('t1')
    ap.add_argument('t2')
    ap.add_argument('--gain', type=float, default=25.0)
    a = ap.parse_args(argv)
    panels = []
    for g in (a.do, a.posle):
        r, mask, cell = relef(g, a.role)
        h = ndi.gaussian_filter(np.where(mask, r, 0.0), 3.0 / cell)               # убрать зерно мельче 3 мм: оно не волна
        gy, gx = np.gradient(h, cell)
        sh = 0.5 + a.gain * (-0.75 * gx + 0.35 * gy)                                # боковой свет слева-сверху; gain — усиление наклона
        img = np.clip(sh, 0, 1) * 255
        img = np.where(mask, img, 255).astype(np.uint8)
        ys, xs = np.nonzero(mask)
        img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        panels.append(Image.fromarray(img).resize((img.shape[1] * 3 // 2 if img.shape[1] < 700 else img.shape[1], img.shape[0] * (3 if img.shape[1] < 700 else 2) // (2 if img.shape[1] < 700 else 1))))
    W = max(p.width for p in panels)
    H = sum(p.height for p in panels) + 100
    im = Image.new('L', (W, H), 255)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 24)
    d.text((8, 6), a.t1, fill=0, font=f)
    im.paste(panels[0], (0, 40))
    d.text((8, 46 + panels[0].height), a.t2, fill=0, font=f)
    im.paste(panels[1], (0, 84 + panels[0].height))
    im.save(a.out)
    print(im.size)
    return 0


if __name__ == '__main__':
    sys.exit(main())
