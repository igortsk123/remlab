"""Мерка правила маски ковра по ВСЕМ коврам каталога в наличии: сколько с дырами и выеденными краями «было» (прежняя маска `draft_render._paste_rug`:
порог 22 от цвета углов, замыкание, крупнейший кусок, заливка дыр) и «стало» (`rug_mask.rug_mask`), сколько ковров с логотипом магазина на фото, и лист
ТОЛЬКО ИЗМЕНЁННЫХ относительно прошлой версии правила (`--prev <файл rug_mask прошлой версии>`): «фото магазина | было | стало». Бесплатно, без нейросетей.
Фото — папка `skachat.py` (`<sku>.jpg`, `spisok.tsv`).
  python tools/scout/rug_mask_merka.py <папка фото> <куда писать> [--prev <rug_mask_vN.py>] [--worst 30]"""
import importlib.util
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rug_mask as RM  # noqa: E402

HOLE_TH = 0.02          # «с дырами»: доля дыр сырой маски внутри контура
LOSS_TH = 0.03          # «выедены края»: доля выпуклой оболочки, не вошедшая в маску
CHANGED = 0.995         # маска «изменилась», если пересечение с прошлой версией меньше
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'     # русские буквы (шрифт PIL по умолчанию их не рисует — были квадраты)


def font(n: int):
    try:
        return ImageFont.truetype(FONT, n)
    except OSError:
        return ImageFont.load_default()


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


def load_prev(path: str):
    spec = importlib.util.spec_from_file_location('rug_mask_prev', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def lost_frame(rgb: np.ndarray, mask: np.ndarray) -> bool:
    """Ковёр потерял СВОЮ рамку: часть контура ковра, не вошедшая в маску (кроме тонкого кольца внутреннего среза), ≥ 0,2 % контура и по цвету ближе к телу ковра, чем к фону."""
    from scipy import ndimage as nd
    raw, info = RM.raw_silhouette(rgb)
    if raw is None or not mask.any() or mask.all():
        return False
    sil = nd.binary_fill_holes(raw)
    rin = int(round(min(rgb.shape[:2]) * RM.RULES['edge_inset']))
    cut = sil & ~nd.binary_dilation(mask, RM._disk(rin + 2))
    if cut.sum() < 0.002 * sil.sum():
        return False
    px = rgb[..., :3].astype(np.float32)
    body = np.median(px[nd.binary_erosion(mask, RM._disk(max(2, int(min(rgb.shape[:2]) * 0.05))))], axis=0) if nd.binary_erosion(mask, RM._disk(max(2, int(min(rgb.shape[:2]) * 0.05)))).any() else np.median(px[mask], axis=0)
    strip = np.median(px[cut], axis=0)
    bg = np.array(info.get('фон') or [[255, 255, 255]], np.float32)
    return bool(float(np.min(np.linalg.norm(bg - strip, axis=1))) > float(np.linalg.norm(strip - body)))


def put(rgb: np.ndarray, mask: np.ndarray, label: str, bad: bool) -> Image.Image:
    out = np.where(mask[..., None], rgb, np.array([255, 0, 255], np.uint8)).astype(np.uint8)
    im = Image.fromarray(out)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, im.width, 20], fill=(255, 255, 255))
    d.text((4, 3), label, fill=(190, 0, 0) if bad else (0, 110, 0), font=font(13))
    return im


_PREV = None


def _one(job):
    sku, name, f, prev_path = job
    global _PREV
    if prev_path and _PREV is None:
        _PREV = load_prev(prev_path)                                        # в рабочем процессе (старт не через fork) прошлую версию грузим сами
    im0 = Image.open(f).convert('RGB')
    if max(im0.size) > RM.RULES['work_px']:                                # все три маски (было / прошлая версия / стало) считаем на одном кадре — как правило
        s = RM.RULES['work_px'] / max(im0.size)
        im0 = im0.resize((round(im0.width * s), round(im0.height * s)), Image.BILINEAR)
    rgb = np.asarray(im0)
    om, oh = old_mask(rgb)
    nm, info = RM.rug_mask(rgb)
    pm, pinfo = _PREV.rug_mask(rgb) if _PREV else (None, {})
    return sku, name, rgb, om, oh, nm, info, pm, pinfo


def main():
    src, out = sys.argv[1].rstrip('/'), sys.argv[2].rstrip('/')
    worst_n = int(sys.argv[sys.argv.index('--worst') + 1]) if '--worst' in sys.argv else 30
    prev = load_prev(sys.argv[sys.argv.index('--prev') + 1]) if '--prev' in sys.argv else None
    os.makedirs(out, exist_ok=True)
    names = dict(ln.rstrip('\n').split('\t', 1) for ln in open(f'{src}/spisok.tsv', encoding='utf-8') if '\t' in ln)
    rows = []
    from multiprocessing import Pool
    prev_path = sys.argv[sys.argv.index('--prev') + 1] if '--prev' in sys.argv else None
    jobs = [(sku, name, f"{src}/{sku.replace(':', '_')}.jpg", prev_path) for sku, name in names.items() if os.path.exists(f"{src}/{sku.replace(':', '_')}.jpg")]
    with Pool(int(os.environ.get('MERKA_PROCS', '6'))) as pool:               # маски по коврам независимы — считаем параллельно
        done = pool.map(_one, jobs, chunksize=2)
    for sku, name, rgb, om, oh, nm, info, pm, pinfo in done:
        r = {'sku': sku, 'name': name, 'было_дыры': round(oh, 4), 'было_выедено': round(RM.solidity_loss(om), 4),
             'форма': info.get('форма'), 'принято': bool(info.get('ok')), 'дыры_сырой': info.get('дыры'), 'стало_выедено': round(RM.solidity_loss(nm), 4),
             'причина': info.get('причина', ''), 'съедено_было': round(float((nm & ~om).sum() / max(nm.sum(), 1)), 4),
             'логотип': bool(info.get('логотип')), 'мелочи_вне_контура': info.get('мелочи_вне_контура', 0), 'углы': info.get('углы'),
             'угол_поворота': info.get('угол_поворота'), 'срезано_каймы_px': info.get('срезано_каймы_px', 0), 'кромка_сохранена': info.get('кромка_сохранена', '')}
        r['рамка_потеряна'] = lost_frame(rgb, nm)
        if pm is not None:
            r['рамка_потеряна_прошлой'] = lost_frame(rgb, pm)
            r['схожесть_с_прошлой'] = round(float((pm & nm).sum() / max((pm | nm).sum(), 1)), 4)
            r['форма_прошлой'] = pinfo.get('форма')
        r['было_плохо'] = r['было_дыры'] > HOLE_TH or (r['форма'] in ('прямоугольный', 'круглый') and r['было_выедено'] > LOSS_TH) or r['съедено_было'] > LOSS_TH
        r['стало_плохо'] = (not r['принято']) or (r['форма'] in ('прямоугольный', 'круглый') and r['стало_выедено'] > LOSS_TH)
        rows.append((r, rgb, om, nm, pm))
    R = [r for r, *_ in rows]
    n = len(R)
    summ = {'всего_ковров_в_наличии': n,
            'было': {'с_дырами': sum(r['было_дыры'] > HOLE_TH for r in R),
                     'выедены_края': sum(r['было_выедено'] > LOSS_TH for r in R if r['форма'] in ('прямоугольный', 'круглый')),
                     'съедено_против_нового_контура': sum(r['съедено_было'] > LOSS_TH for r in R), 'плохих_всего': sum(r['было_плохо'] for r in R)},
            'стало': {'не_принято_сторожем': sum(not r['принято'] for r in R),
                      'принято_но_выедено': sum(r['принято'] and r['форма'] in ('прямоугольный', 'круглый') and r['стало_выедено'] > LOSS_TH for r in R),
                      'плохих_всего': sum(r['стало_плохо'] for r in R),
                      'формы': {k: sum(r['форма'] == k for r in R) for k in sorted({r['форма'] for r in R}, key=str)},
                      'прямоугольных_с_углами_90': sum(r['форма'] == 'прямоугольный' and r['углы'] == 90 for r in R),
                      'прямоугольных_в_перспективе': sum(r['форма'] == 'прямоугольный' and r['углы'] == 'перспектива' for r in R)},
            'с_логотипом_на_фото': sum(r['логотип'] for r in R),
            'логотип_список': [r['sku'] for r in R if r['логотип']],
            'срезана_кайма_у': sum(r['срезано_каймы_px'] > 0 for r in R),
            'рамка_потеряна_стало': sum(r['рамка_потеряна'] for r in R),
            'рамка_потеряна_прошлой_версией': sum(r.get('рамка_потеряна_прошлой', False) for r in R),
            'кромка_сохранена_у': sum(bool(r['кромка_сохранена']) for r in R),
            'пороги': {'дыры': HOLE_TH, 'выедено': LOSS_TH, **RM.RULES}}
    changed = [t for t in rows if t[4] is not None and t[0]['схожесть_с_прошлой'] < CHANGED]
    if prev:
        summ['изменено_против_прошлой_версии'] = len(changed)
    json.dump({'сводка': summ, 'ковры': R}, open(f'{out}/merka.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    show = sorted(changed, key=lambda t: t[0]['схожесть_с_прошлой'])[:worst_n] if prev else sorted(
        rows, key=lambda t: -(t[0]['съедено_было'] + t[0]['было_дыры'] + t[0]['было_выедено']))[:worst_n]
    cell_h = 230
    tiles = []
    for r, rgb, om, nm, pm in show:
        s = cell_h / rgb.shape[0]
        wpx = int(rgb.shape[1] * s)
        mid = pm if pm is not None else om
        mid_label = (f"было (v1): {r['форма_прошлой']}" if pm is not None else f"было: дыры {r['было_дыры']:.0%} выедено {r['было_выедено']:.0%}")
        tag = 'логотип' if r['логотип'] else ''
        ims = [Image.fromarray(rgb).resize((wpx, cell_h)), put(rgb, mid, mid_label, True).resize((wpx, cell_h)),
               put(rgb, nm, f"стало: {r['форма']} {tag}".strip() + ('' if r['принято'] else ' НЕ ПРИНЯТО'), not r['принято']).resize((wpx, cell_h))]
        t = Image.new('RGB', (wpx * 3 + 8, cell_h + 22), 'white')
        for i, im in enumerate(ims):
            t.paste(im, (i * (wpx + 4), 22))
        ImageDraw.Draw(t).text((4, 3), f"{r['sku']}  {r['name'][:70]}", fill=(0, 0, 0), font=font(13))
        tiles.append(t)
    if tiles:
        cols = 2
        cw, ch = max(t.width for t in tiles), max(t.height for t in tiles)
        sheet = Image.new('RGB', (cols * cw, ((len(tiles) + cols - 1) // cols) * ch), 'white')
        for i, t in enumerate(tiles):
            sheet.paste(t, ((i % cols) * cw, (i // cols) * ch))
        sheet.save(f'{out}/list-izmenennyh.jpg', quality=88)
    print(json.dumps(summ, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
