"""Шаг «упаковка» конвейера 75 (P0-7, план konveyer-75-plan-itog.md): несжатый цветной GLB (`glb_cvet`) → основной файл ≤ 5 000 000 байт (`glb`) и телефонная копия (`glb_tel`).

Не переписывает упаковку, а собирает готовое в один шаг с проверкой:
  1. текстуры → JPEG до стороны/качества лестницы `TEX_LADDER` (`runtime_mesh.optimise`, как `glb_slim.py`);
  2. геометрия: от густой копии к редкой, на каждой доле — сторож мелких деталей (`detail_guard.shrink_keep_details`): ручка Торвалля, канавки Морриса;
     копия берётся, только если влезла в предел И сторож не нашёл пропавшей детали;
  3. SSIM цветовых текстур несжатой и сжатой копии (по каждой, берём худшую) ≥ `SSIM_MIN` — иначе «не прошла»; не сошлось число текстур или нет их — «не проверено»/«не применяется»,
     «не проверено» НЕ равно «прошла» (договор частей);
  4. телефонная копия (`phone_copy.make`, ≤ 150 тыс. граней, KTX2): её габариты и детали проверяет сам `phone_copy`; SSIM по KTX2 здесь не считается (нет декодера) — это записано, не замалчивается.

Статус шага — одно из четырёх (`proshla` / `ne_proshla` / `ne_provereno` / `ne_primenyaetsya`), причина — слово из таблицы «дефект → действие» плана P0-8
(«ручка пропала после сжатия → другая ступень упаковки»). Шаг НЕ пишет паспорт и не зовёт другие шаги: возвращает словарь; `run(tovar, kontekst)` — тонкая обёртка под договор `kontrakt.py`.

Без платного; тяжёлое (упрощение + сторож на 700 тыс. граней) — под `tools/ops/heavy-slot.sh`.
Запуск без конвейера: `python -m tools.scout.konveyer.shag_upak <вход.glb> <выход.glb>` → строка JSON, код 0 при `proshla`.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.abspath(os.path.join(HERE, '..', '..', 'assets'))
if ASSETS not in sys.path:
    sys.path.insert(0, ASSETS)

LIMIT_BYTES = 5_000_000                       # предел плана P0-7: один на основную копию («5 МБ» = 5 000 000 байт, не 5 МиБ)
SSIM_MIN = 0.95                               # сжатая и несжатая картинка цвета не расходятся сильнее
TEX_LADDER = ((2048, 82), (2048, 92), (4096, 90))   # (сторона, качество JPEG): если SSIM низкий — следующая ступень, пока файл влезает в предел
SSIM_SIDE = 1024                              # обе картинки приводятся к этой стороне перед сравнением (скорость; мелкий рисунок ткани живёт и на 1024)
SSIM_WIN = 7                                  # окно, как у skimage.metrics.structural_similarity по умолчанию

PROSHLA, NE_PROSHLA, NE_PROVERENO, NE_PRIMENYAETSYA = 'proshla', 'ne_proshla', 'ne_provereno', 'ne_primenyaetsya'
# причины — слова таблицы P0-8; povtor.py (р.1) берёт из них действие
P_DETAL = 'detal_poteryana_pri_szhatii'       # → другая ступень упаковки
P_RAZMER = 'bolshe_predela'                   # не влезло даже при самом редком упрощении
P_SSIM = 'ssim_nizkiy'                        # ткань испорчена сжатием
P_VHOD = 'net_vhoda'


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for blk in iter(lambda: f.read(1 << 20), b''):
            h.update(blk)
    return h.hexdigest()


# ---------- SSIM ----------

def ssim_gray(a: np.ndarray, b: np.ndarray) -> float:
    """Средний SSIM двух серых картинок одного размера (0..255), равномерное окно `SSIM_WIN`, K1=0,01, K2=0,03 — как skimage по умолчанию (без skimage в venv scout)."""
    from scipy.ndimage import uniform_filter
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    n = SSIM_WIN * SSIM_WIN
    cov_norm = n / (n - 1)
    ux, uy = uniform_filter(a, SSIM_WIN), uniform_filter(b, SSIM_WIN)
    uxx, uyy, uxy = uniform_filter(a * a, SSIM_WIN), uniform_filter(b * b, SSIM_WIN), uniform_filter(a * b, SSIM_WIN)
    vx, vy, vxy = cov_norm * (uxx - ux * ux), cov_norm * (uyy - uy * uy), cov_norm * (uxy - ux * uy)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    s = ((2 * ux * uy + c1) * (2 * vxy + c2)) / ((ux ** 2 + uy ** 2 + c1) * (vx + vy + c2))
    pad = (SSIM_WIN - 1) // 2
    return float(s[pad:-pad, pad:-pad].mean()) if min(s.shape) > 2 * pad else float(s.mean())


def ssim_images(img_a, img_b, side: int = SSIM_SIDE) -> float:
    """SSIM двух PIL-картинок: оба в RGB на фоне серого, к стороне `side` (одинаковый размер), по яркости и по трём каналам — берём худшее из четырёх."""
    from PIL import Image
    a, b = (_flat_rgb(i).resize((side, side), Image.LANCZOS) for i in (img_a, img_b))
    wa, wb = np.asarray(a), np.asarray(b)
    gray = lambda x: x.astype(np.float64) @ np.array([0.299, 0.587, 0.114])
    vals = [ssim_gray(gray(wa), gray(wb))] + [ssim_gray(wa[..., c], wb[..., c]) for c in range(3)]
    return min(vals)


def _flat_rgb(im):
    from PIL import Image
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGBA', im.size, (128, 128, 128, 255))
        bg.alpha_composite(im)
        return bg.convert('RGB')
    return im.convert('RGB')


def color_images(glb_path: str) -> list:
    """[(ключ, PIL-картинка)] цветовых текстур (baseColorTexture) по материалам в порядке материалов; ключ — индекс материала. Нет текстур — пусто. KTX2/другой формат, который PIL
    не открывает, — исключение ValueError (шаг тогда пишет «не проверено»)."""
    import runtime_mesh as RM
    from PIL import Image
    js, bin_chunk = RM.parse_glb(open(glb_path, 'rb').read())
    out = []
    for mi, m in enumerate(js.get('materials', [])):
        t = (m.get('pbrMetallicRoughness') or {}).get('baseColorTexture')
        if not t:
            continue
        tex = js['textures'][t['index']]
        src = tex.get('source')
        if src is None:
            raise ValueError('текстура без source (расширение сжатия) — декодера нет')
        im = js['images'][src]
        if im.get('mimeType') not in ('image/png', 'image/jpeg'):
            raise ValueError(f"формат текстуры {im.get('mimeType')} — декодера нет")
        bv = js['bufferViews'][im['bufferView']]
        raw = bin_chunk[bv.get('byteOffset', 0): bv.get('byteOffset', 0) + bv['byteLength']]
        out.append((mi, Image.open(io.BytesIO(raw))))
    return out


def ssim_glb(before: str, after: str) -> dict:
    """{'status': proshla|ne_proshla|ne_provereno|ne_primenyaetsya, 'prichina', 'ssim_min', 'tekstur', 'po_tekstoram': [..]}."""
    try:
        a = color_images(before)
    except (ValueError, OSError, KeyError) as e:
        return {'status': NE_PROVERENO, 'prichina': f'несжатая копия: {e}'[:160], 'ssim_min': None, 'tekstur': 0, 'po_tekstoram': []}
    if not a:
        return {'status': NE_PRIMENYAETSYA, 'prichina': 'в модели нет цветовых текстур', 'ssim_min': None, 'tekstur': 0, 'po_tekstoram': []}
    try:
        b = color_images(after)
    except (ValueError, OSError, KeyError) as e:
        return {'status': NE_PROVERENO, 'prichina': f'сжатая копия: {e}'[:160], 'ssim_min': None, 'tekstur': len(a), 'po_tekstoram': []}
    if len(a) != len(b):
        return {'status': NE_PROVERENO, 'prichina': f'число цветовых текстур разное: {len(a)} → {len(b)}', 'ssim_min': None, 'tekstur': len(a), 'po_tekstoram': []}
    rows = [round(ssim_images(x[1], y[1]), 4) for x, y in zip(a, b)]
    worst = min(rows)
    return {'status': PROSHLA if worst >= SSIM_MIN else NE_PROSHLA, 'prichina': '' if worst >= SSIM_MIN else P_SSIM, 'ssim_min': worst, 'tekstur': len(rows), 'po_tekstoram': rows}


# ---------- упаковка ----------

def _tmp_dir(dst: str) -> str:
    return os.environ.get('SLIM_TMP') or os.path.dirname(os.path.abspath(dst))


def upakovat(src: str, dst: str, limit: int = LIMIT_BYTES, ladder: tuple = TEX_LADDER, optimise=None, shrink=None, ssim=None, phone=None) -> dict:
    """Основная копия + SSIM + телефон. Параметры `optimise`, `shrink`, `ssim`, `phone` — подмена для тестов (по умолчанию настоящие `runtime_mesh.optimise`,
    `detail_guard.shrink_keep_details`, `ssim_glb`, `phone_copy.make`). Возврат: {status, prichina, chisla{}, vyhod{}, popytki[], detali[]}."""
    t0 = time.time()
    res = {'status': NE_PROVERENO, 'prichina': '', 'chisla': {}, 'vyhod': {}, 'popytki': [], 'detali': []}
    if not os.path.exists(src):
        res.update(prichina=P_VHOD)
        return res
    if optimise is None or shrink is None or phone is None:
        import detail_guard as DG
        import phone_copy as PC
        import runtime_mesh as RM
        optimise = optimise or RM.optimise
        shrink = shrink or DG.shrink_keep_details
        phone = phone or PC.make
    ssim = ssim or ssim_glb
    data = open(src, 'rb').read()
    res['chisla']['bytes_vhod'] = len(data)
    ssim_row = None
    for i, (side, q) in enumerate(ladder):
        out, _info = optimise(data, side, q)
        tmp = os.path.join(_tmp_dir(dst), os.path.basename(dst) + '.tmp.glb')
        open(tmp, 'wb').write(out)
        r = shrink(tmp, dst, limit)
        row = {'storona': side, 'kachestvo': q, 'ok': bool(r['ok']), 'bayt': r.get('bytes'), 'dolya_granej': r.get('ratio'), 'lest_shagov': len(r.get('tried') or [])}
        if not r['ok']:
            lost = r.get('lost')
            row['prichina'] = P_DETAL if lost else P_RAZMER
            res['popytki'].append(row)
            res['detali'] = [f"{x.get('где')} {x.get('размер_см')}" for x in (lost or [])]
            # на первой ступени — это причина шага; на следующей (ступень текстур выше не влезла) настоящая причина прежняя — ssim
            res['status'], res['prichina'] = NE_PROSHLA, (row['prichina'] if i == 0 else P_SSIM)
            break
        ssim_row = ssim(src, dst)
        row['ssim'] = ssim_row.get('ssim_min')
        res['popytki'].append(row)
        res['chisla'].update(bytes=r['bytes'], dolya_granej=r['ratio'], ssim_min=ssim_row.get('ssim_min'), tekstur=ssim_row.get('tekstur'), ssim_po_tekstoram=ssim_row.get('po_tekstoram'),
                             storona_tekstur=side, kachestvo_jpeg=q)
        res['status'], res['prichina'] = ssim_row['status'], ssim_row['prichina']
        if ssim_row['status'] != NE_PROSHLA:            # прошла / не проверено / не применяется — дальше по лестнице текстур не идём; не прошла — ступень качества выше
            break
    have = bool(res['popytki']) and res['popytki'][-1]['ok'] and os.path.exists(dst)
    if have:
        res['vyhod']['glb'] = [dst, sha256_file(dst)]
        res['chisla']['bytes'] = os.path.getsize(dst)
        if res['chisla']['bytes'] > limit:                  # сторож предела на слово не берём
            res['status'], res['prichina'] = NE_PROSHLA, P_RAZMER
    if have and res['status'] != NE_PROSHLA:
        p = phone(dst)
        res['chisla']['telefon'] = p.get('used')
        if p.get('used') == 'phone' and p.get('path') and os.path.exists(p['path']):
            res['vyhod']['glb_tel'] = [p['path'], sha256_file(p['path'])]
            res['chisla'].update(bytes_tel=os.path.getsize(p['path']), granej_tel=p.get('phone_tris'))
            res['chisla']['ssim_tel'] = 'ne_provereno: KTX2, декодера нет (габариты и детали проверил phone_copy)'
        else:
            res['chisla']['telefon_prichina'] = p.get('reason') or ''
    res['chisla']['vremya_s'] = round(time.time() - t0, 1)
    return res


def run(tovar, kontekst=None):
    """Шаг по договору частей (`kontrakt.py`): вход — файл `glb_cvet` (несжатый, цвет принят), выход — `glb` и `glb_tel` в папке товара. Паспорт не пишет."""
    from . import kontrakt as K  # noqa: PLC0415 — договор приходит с каркасом р.8
    src = tovar.fayl('glb_cvet')
    dst = os.path.join(tovar.papka, 'upak', 'model.glb') if hasattr(tovar, 'papka') else os.path.splitext(src)[0] + '-upak.glb'
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    r = upakovat(src, dst)
    return K.Rezultat(status=r['status'], prichina=r['prichina'], chisla=r['chisla'], vyhod=r['vyhod'], vremya_s=r['chisla'].get('vremya_s', 0.0), dollary=0.0)


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__.split('\n')[0])
        return 2
    r = upakovat(argv[0], argv[1])
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r['status'] == PROSHLA else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
