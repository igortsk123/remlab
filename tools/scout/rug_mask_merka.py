"""Мерка правила маски ковра по ВСЕМ коврам каталога в наличии: сколько с дырами и выеденными краями «было» (прежняя маска `draft_render._paste_rug`:
порог 22 от цвета углов, замыкание, крупнейший кусок, заливка дыр) и «стало» (`rug_mask.rug_mask`) + лист худших «фото магазина | было | стало».
Бесплатно, без нейросетей. Фото — папка `skachat.py` (`<sku>.jpg`, `spisok.tsv`).
  python tools/scout/rug_mask_merka.py <папка фото> <куда писать> [--worst 20]"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rug_mask as RM  # noqa: E402

HOLE_TH = 0.02          # «с дырами»: доля дыр сырой маски внутри контура
LOSS_TH = 0.03          # «выедены края»: доля выпуклой оболочки, не вошедшая в маску


def old_mask(rgb: np.ndarray) -> tuple[np.ndarray, float]:
    """Прежнее правило `_paste_rug` ДО правки (копия кода, чтобы мерить «было»). → (маска, доля дыр сырой маски до заливки)."""
    from scipy import ndimage as nd
    src = rgb.astype(np.float32)
    corn = np.concatenate([src[:6, :6].reshape(-1, 3), src[:6, -6:].reshape(-1, 3), src[-6:, :6].reshape(-1, 3), src[-6:, -6:].reshape(-1, 3)])
    bg = np.median(corn, axis=0)
    m = np.linalg.norm(src - bg, axis=2) > 22
    m = nd.binary_closing(m, iterations=3)
    lab, n = nd.label(m)
    holes = 0.0
    if n:
        m = lab == (int(np.argmax(np.bincount(lab.ravel())[1:])) + 1)
        filled = nd.binary_fill_holes(m)
        holes = float((filled & ~m).sum() / max(filled.sum(), 1))
        m = filled
    if m.mean() < 0.30:
        m = np.ones(m.shape, bool)
    return m, holes


def put(rgb: np.ndarray, mask: np.ndarray, label: str, bad: bool) -> Image.Image:
    out = np.where(mask[..., None], rgb, np.array([255, 0, 255], np.uint8)).astype(np.uint8)
    im = Image.fromarray(out)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, im.width, 16], fill=(255, 255, 255))
    d.text((4, 2), label, fill=(190, 0, 0) if bad else (0, 110, 0))
    return im


def main():
    src, out = sys.argv[1].rstrip('/'), sys.argv[2].rstrip('/')
    worst_n = int(sys.argv[sys.argv.index('--worst') + 1]) if '--worst' in sys.argv else 20
    os.makedirs(out, exist_ok=True)
    names = dict(ln.rstrip('\n').split('\t', 1) for ln in open(f'{src}/spisok.tsv', encoding='utf-8') if '\t' in ln)
    rows = []
    for sku, name in names.items():
        f = f"{src}/{sku.replace(':', '_')}.jpg"
        if not os.path.exists(f):
            continue
        rgb = np.asarray(Image.open(f).convert('RGB'))
        om, oh = old_mask(rgb)
        nm, info = RM.rug_mask(rgb)
        r = {'sku': sku, 'name': name, 'было_дыры': round(oh, 4), 'было_выедено': round(RM.solidity_loss(om), 4),
             'форма': info.get('форма'), 'принято': bool(info.get('ok')), 'дыры_сырой': info.get('дыры'), 'стало_выедено': round(RM.solidity_loss(nm), 4),
             'причина': info.get('причина', ''), 'съедено_было': round(float((nm & ~om).sum() / max(nm.sum(), 1)), 4)}
        convex = r['форма'] in ('прямоугольный', 'круглый')   # «выедено» (вмятины) меряем только там, где у ковра выпуклая форма; у меховых накидок вмятины — их силуэт
        r['было_плохо'] = r['было_дыры'] > HOLE_TH or (convex and r['было_выедено'] > LOSS_TH) or r['съедено_было'] > LOSS_TH
        r['стало_плохо'] = (not r['принято']) or (convex and r['стало_выедено'] > LOSS_TH)
        rows.append((r, rgb, om, nm))
    R = [r for r, *_ in rows]
    n = len(R)
    summ = {'всего_ковров_в_наличии': n,
            'было': {'с_дырами': sum(r['было_дыры'] > HOLE_TH for r in R), 'выедены_края': sum(r['было_выедено'] > LOSS_TH for r in R if r['форма'] in ('прямоугольный', 'круглый')),
                     'съедено_против_нового_контура': sum(r['съедено_было'] > LOSS_TH for r in R), 'плохих_всего': sum(r['было_плохо'] for r in R)},
            'стало': {'не_принято_сторожем': sum(not r['принято'] for r in R), 'принято_но_выедено': sum(r['принято'] and r['форма'] in ('прямоугольный', 'круглый') and r['стало_выедено'] > LOSS_TH for r in R),
                      'плохих_всего': sum(r['стало_плохо'] for r in R),
                      'формы': {k: sum(r['форма'] == k for r in R) for k in sorted({r['форма'] for r in R}, key=str)}},
            'пороги': {'дыры': HOLE_TH, 'выедено': LOSS_TH, **RM.RULES}}
    json.dump({'сводка': summ, 'ковры': R}, open(f'{out}/merka.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    worst = sorted(rows, key=lambda t: -(t[0]['съедено_было'] + t[0]['было_дыры'] + t[0]['было_выедено']))[:worst_n]
    cell_h = 220
    tiles = []
    for r, rgb, om, nm in worst:
        s = cell_h / rgb.shape[0]
        wpx = int(rgb.shape[1] * s)
        ims = [Image.fromarray(rgb).resize((wpx, cell_h)), put(rgb, om, f"было: дыры {r['было_дыры']:.0%} выедено {r['было_выедено']:.0%} съедено {r['съедено_было']:.0%}", True).resize((wpx, cell_h)),
               put(rgb, nm, f"стало: {r['форма']}" + ('' if r['принято'] else ' НЕ ПРИНЯТО'), not r['принято']).resize((wpx, cell_h))]
        t = Image.new('RGB', (wpx * 3 + 8, cell_h + 18), 'white')
        for i, im in enumerate(ims):
            t.paste(im, (i * (wpx + 4), 18))
        ImageDraw.Draw(t).text((4, 3), f"{r['sku']} {r['name'][:60]}", fill=(0, 0, 0))
        tiles.append(t)
    cols = 2
    cw, ch = max(t.width for t in tiles), max(t.height for t in tiles)
    sheet = Image.new('RGB', (cols * cw, ((len(tiles) + cols - 1) // cols) * ch), 'white')
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * cw, (i // cols) * ch))
    sheet.save(f'{out}/list-hudshie.jpg', quality=88)
    print(json.dumps(summ, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
