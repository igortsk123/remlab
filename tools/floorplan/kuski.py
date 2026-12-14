#!/usr/bin/env python3
"""Чтение кусками: агент-рисующий видит лист целиком + до 4 увеличенных кусков листа в ОДНОМ вызове (T-20261201-kuski-kod; владелец TG 2857
«куски листа — да, после косых стен и толщины»; план `.memory_bank/plans/try-podtyazhka-sten-01.md` § 13, замер — `~/remlab-logs/rab1r-kuski/`).

Зачем. Модель видит лист целиком в предел картинки (2576 по длинной): на крупном листе мелкие цифры, двери, тонкие стены и балконы — несколько точек.
Кусок того же листа, увеличенный в тот же предел, даёт им в 1,5–4 раза больше точек. Ответ модели — весь план в метрах (не точки картинки),
поэтому сшивать координаты не нужно: куски — только добавочные картинки, положение на листе ищет прежняя привязка, проверяют прежние наложение и сторож.

Шаги (числа — `kuski_rules.json` рядом с модулем; предел картинки, k_max, контраст, JPEG — те же, что у листа, из `uvelich_rules.json`):
  1. Рамка квартиры (`rama`): точки комнат читателя подписей labels5 (сетка 0–1000), ≥ labels_min → их рамка + labels_pad стороны на край,
     дорастить до линий чертежа, которые её касаются (`uvelich.wall_mask`, способ kachestvo; огромное пятно — только редкое и с точками внутри рамки);
     подписей мало → строгая маска стен (`uvelich.wall_mask_layers`, перцентили mask_pct, поле mask_pad); нет и её → весь лист.
  2. Нарезка рамки (`narezat`): рамка ≤ malo длинной стороны листа — 1 кусок (сама рамка); иначе сторона ≥ dvoe длинной стороны рамки делится на 2,
     то есть 1×2 / 2×1 / 2×2; перекрытие соседей — perekrytie стороны рамки.
  3. Увеличение (`k_kuska`): k = min(k_max, предел / длинная сторона самого длинного куска), LANCZOS4, контраст CLAHE с тем же clip, что у листа.
  4. Кусков нет, если выигрыш k куска / k листа < vyigrysh_min: мелкий лист уже увеличен uvelich ×3–4, новых точек в куске нет.
Выключатель `on` (по умолчанию false): выключен — `dlya_modeli` возвращает [] и сообщение агенту то же байт в байт (opus_agent.build_message без кусков).
Файлы листа для сторожа/наложения/привязки не трогаются."""
import hashlib
import io
import json
import os
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import uvelich as UV  # noqa: E402

RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kuski_rules.json')
PRIPISKA = ('\n\nImage 1 is the whole sheet: take the layout, the outline and every position from it. The images after it are enlarged crops of the same '
            'sheet (where each crop sits is written before it); use them only to read small numbers, room names, door swings, thin walls and balconies. '
            'A wall seen in two overlapping crops is one wall. Answer for the whole plan, in metres, exactly as asked above.')


def rules(path=None):
    with open(path or RULES_PATH, encoding='utf-8') as f:
        return json.load(f)


def labels_pts(path):
    """Точки комнат из labels5.json (сетка 0–1000): [(x, y), …]. Нет файла / битый / нет точек — []."""
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError, TypeError):
        return []
    out = []
    for r in (d.get('rooms') if isinstance(d, dict) else None) or []:
        p = r.get('pt') if isinstance(r, dict) else None
        if isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in p):
            out.append((float(p[0]), float(p[1])))
    return out


def _clip_box(x0, y0, x1, y1, w, h):
    return (int(max(0, x0)), int(max(0, y0)), int(min(w, x1)), int(min(h, y1)))


def rama_podpisi(pts, w, h, r):
    """Рамка по точкам подписей: ≥ labels_min точек → их рамка + labels_pad стороны (не меньше labels_min_span листа) на каждый край. Иначе None."""
    g = r['ramka']
    if len(pts) < g['labels_min']:
        return None
    xs = [p[0] * w / 1000.0 for p in pts]
    ys = [p[1] * h / 1000.0 for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    ex = g['labels_pad'] * max(x1 - x0, g['labels_min_span'] * w)
    ey = g['labels_pad'] * max(y1 - y0, g['labels_min_span'] * h)
    return _clip_box(x0 - ex, y0 - ey, x1 + ex, y1 + ey, w, h)


def dorastit(rgb, box, r, ru):
    """Рамку подписей дорастить до линий чертежа, которые её касаются: маска чернил (uvelich.wall_mask, способ kachestvo) → связные пятна,
    чей габарит пересекает рамку, → общая рамка + поле ink_pad. Огромное пятно (габарит > ink_blob_max листа) берём, только если у него есть точки
    ВНУТРИ рамки и оно редкое (доля точек в габарите ≤ ink_fill_max): так стены плана во весь лист — берём, а заливку баннера, фото дома и рамку страницы
    (точек внутри нет) — нет. Тоньше ink_blob_min_px — не берём. Маски нет — рамка как есть."""
    g = r['ramka']
    h, w = rgb.shape[:2]
    mask, _t = UV.wall_mask(rgb, ru, source='kachestvo')
    if mask is None:
        return box
    n, lab, st, _c = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    vnutri = set(np.unique(lab[box[1]:box[3], box[0]:box[2]]).tolist())
    x0, y0, x1, y1 = box
    for i in range(1, n):
        bx, by, bw, bh, area = (int(v) for v in st[i][:5])
        if bw < g['ink_blob_min_px'] or bh < g['ink_blob_min_px']:
            continue
        if not (bx < box[2] and bx + bw > box[0] and by < box[3] and by + bh > box[1]):
            continue
        if bw * bh > g['ink_blob_max'] * w * h and (i not in vnutri or area > g['ink_fill_max'] * bw * bh):
            continue
        x0, y0, x1, y1 = min(x0, bx), min(y0, by), max(x1, bx + bw), max(y1, by + bh)
    p = g['ink_pad'] * max(w, h)
    return _clip_box(x0 - p, y0 - p, x1 + p, y1 + p, w, h)


def rama(rgb, pts, r=None, ru=None):
    """→ (рамка (x0, y0, x1, y1) в точках листа, как найдена: 'подписи+линии' / 'маска стен' / 'весь лист')."""
    r = r or rules()
    ru = ru or UV.rules()
    h, w = rgb.shape[:2]
    b = rama_podpisi(pts, w, h, r)
    if b is not None:
        return dorastit(rgb, b, r, ru), 'подписи+линии'
    mask, _t = UV.wall_mask_layers(rgb, ru)
    if mask is None or not mask.any():
        return (0, 0, w, h), 'весь лист'
    g = r['ramka']
    ys, xs = np.nonzero(mask)
    x0, x1 = np.percentile(xs, g['mask_pct'])
    y0, y1 = np.percentile(ys, g['mask_pct'])
    p = g['mask_pad'] * max(w, h)
    box = _clip_box(x0 - p, y0 - p, x1 + p, y1 + p, w, h)
    if min((box[2] - box[0]) / w, (box[3] - box[1]) / h) < g['min_storona']:
        return (0, 0, w, h), 'весь лист'
    return box, 'маска стен'


def narezat(box, w, h, r=None):
    """Рамка → куски [(x0, y0, x1, y1)]: рамка ≤ malo длинной стороны листа — 1 кусок; иначе 1×2 / 2×1 / 2×2 с перекрытием perekrytie."""
    n = (r or rules())['narezka']
    x0, y0, x1, y1 = box
    fw, fh = x1 - x0, y1 - y0
    if max(fw, fh) <= n['malo'] * max(w, h):
        return [tuple(box)]
    L = max(fw, fh)
    nx = 2 if fw >= n['dvoe'] * L else 1
    ny = 2 if fh >= n['dvoe'] * L else 1
    pw = fw if nx == 1 else int(round(fw * (0.5 + n['perekrytie'] / 2.0)))
    ph = fh if ny == 1 else int(round(fh * (0.5 + n['perekrytie'] / 2.0)))
    return [(x0 + i * (fw - pw), y0 + j * (fh - ph), x0 + i * (fw - pw) + pw, y0 + j * (fh - ph) + ph) for j in range(ny) for i in range(nx)]


def k_kuska(boxes, ru=None):
    """Увеличение кусков: тот же предел длинной стороны картинки модели и k_max, что у листа (uvelich_rules.json)."""
    ru = ru or UV.rules()
    longest = max(max(b[2] - b[0], b[3] - b[1]) for b in boxes)
    return min(float(ru['uvelich']['k_max']), float(ru['gaps']['model_long_max']) / float(max(1, longest)))


def dolya(box, w, h):
    """Где кусок на листе, в процентах: (x от, x до, y от, y до) — целые, как в подписи куска."""
    return (int(round(100.0 * box[0] / w)), int(round(100.0 * box[2] / w)), int(round(100.0 * box[1] / h)), int(round(100.0 * box[3] / h)))


def podpis(i, n, d, k):
    return 'Crop %d/%d: x %d-%d %%, y %d-%d %% of the sheet, zoom ×%.1f' % (i, n, d[0], d[1], d[2], d[3], k)


def dlya_modeli(im, meta_lista, pts, r=None, ru=None):
    """PIL-лист (RGB, прозрачное уже белое) + мета листа от uvelich.for_model + точки подписей → (kuski, meta).
    kuski — {'pripiska', 'kuski': [{'i', 'n', 'box', 'dolya', 'k', 'razmer', 'podpis', 'data', 'sha256', 'bytes'}]} или None (кусков нет);
    meta — почему так (выключено / выигрыш мал), рамка, k куска, выигрыш — в журнал вызова."""
    r = r or rules()
    ru = ru or UV.rules()
    if not r['on']:
        return None, {'kuski_on': False, 'kuski_n': 0, 'kuski_pochemu': 'выключено (kuski_rules.json#on)'}
    rgb = np.array(im.convert('RGB'))
    h, w = rgb.shape[:2]
    box, kak = rama(rgb, pts, r, ru)
    boxes = narezat(box, w, h, r)[:int(r['narezka']['max_kuskov'])]
    k = k_kuska(boxes, ru)
    k_list = float(meta_lista.get('k') or 1.0)
    vy = k / k_list
    meta = {'kuski_on': True, 'kuski_ramka': list(box), 'kuski_ramka_kak': kak, 'kuski_k': round(k, 3), 'kuski_vyigrysh': round(vy, 2)}
    if vy < r['vyigrysh_min']:
        meta.update(kuski_n=0, kuski_pochemu='выигрыш ×%.2f < %.2f — лист уже увеличен, новых точек в куске нет' % (vy, r['vyigrysh_min']))
        return None, meta
    cap = int(ru['gaps']['model_long_max'])
    out = []
    for i, b in enumerate(boxes, 1):
        c = rgb[b[1]:b[3], b[0]:b[2]]
        cw, ch = min(cap, int(round(c.shape[1] * k))), min(cap, int(round(c.shape[0] * k)))
        c = cv2.resize(c, (max(1, cw), max(1, ch)), interpolation=cv2.INTER_LANCZOS4)
        if meta_lista.get('kontrast') and meta_lista.get('clip'):
            c = UV.clahe_l(c, meta_lista['clip'], ru['kontrast']['tile'])
        buf = io.BytesIO()
        Image.fromarray(c).save(buf, 'JPEG', quality=int(ru['jpeg_quality']))
        data = buf.getvalue()
        d = dolya(b, w, h)
        out.append({'i': i, 'n': len(boxes), 'box': list(b), 'dolya': list(d), 'k': round(k, 3), 'razmer': [c.shape[1], c.shape[0]],
                    'podpis': podpis(i, len(boxes), d, k), 'data': data, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
    meta.update(kuski_n=len(out), kuski_pochemu='куски: выигрыш ×%.2f' % vy)
    return {'pripiska': PRIPISKA, 'kuski': out}, meta


def polozhit(AG, im, meta_lista, r=None):
    """Раннер чтения: куски листа → `AG.KUSKI[sha256 байт листа для модели]`, почему так (рамка, выигрыш) — в поля журнала того же вызова (`AG.IMG_META`).
    Рамка — по линиям чертежа, точки labels5 не берём: так мерено (T-20261213-dveri); с точками — отдельный замер. Выключено — ничего не меняется.
    Сбой нарезки не роняет чтение: лист уходит без кусков, причина — в журнале."""
    sha = meta_lista['sha256']
    vkl = False
    try:
        r = r or rules()
        vkl = bool(r['on'])                                    # «включено» — только по прочитанному правилу, не по месту сбоя (ответ 16 § 3)
        ks, mm = dlya_modeli(im, meta_lista, [], r)
    except Exception as e:  # noqa: BLE001
        ks, mm = None, {'kuski_on': vkl, 'kuski_n': 0, 'kuski_pochemu': 'сбой %s: %s: %s' % ('нарезки' if vkl else 'правил', type(e).__name__, str(e)[:120])}
    else:
        if not mm.get('kuski_on'):
            return mm
    AG.IMG_META.setdefault(sha, {}).update(mm)
    if ks:
        AG.KUSKI[sha] = ks
    else:
        AG.KUSKI.pop(sha, None)
    return mm


def podpisi_do_opus(sids, have, call, budget_ok):
    """Подписи labels5 нужны рамке ДО вызова Opus, а раннер снимка читает их шагом 1б ПОСЛЕ. При включённых кусках раннер зовёт это до шага 1:
    по листу без labels5 (have(sid) False) — call(sid), пока budget_ok() (потолок шага подписей тот же, шаг 1б потом их не читает заново — файл уже есть).
    Возвращает {sid: 'было' / 'прочитано' / 'не получено' / 'потолок'}. Сети и денег здесь нет — их несёт call (subprocess reader_v2 раннера)."""
    out = {}
    for sid in sids:
        if have(sid):
            out[sid] = 'было'
            continue
        if not budget_ok():
            out[sid] = 'потолок'
            continue
        call(sid)
        out[sid] = 'прочитано' if have(sid) else 'не получено'
    return out


def reader_v2_call(vdir, l5dir, plans, budget, timeout=400):
    """call для podpisi_do_opus: тот же запуск reader_v2 снимка, что у шага 1б раннера (READER2_OUT / READER2_PLANS, потолок шага)."""
    env = dict(os.environ, READER2_OUT=l5dir, READER2_PLANS=plans)

    def call(sid):
        subprocess.run([sys.executable, '-I', vdir + '/reader_v2.py', '--cap', '%.3f' % budget, '--total-cap', '%.3f' % budget, sid],
                       env=env, capture_output=True, text=True, timeout=timeout)
    return call


if __name__ == '__main__':
    if len(sys.argv) < 3:
        print('использование: kuski.py <лист> <выход-папка> [labels5.json] [--on]   — нарезка листа (без модели), печатает мету')
        sys.exit(2)
    rr = rules()
    if '--on' in sys.argv:
        rr['on'] = True
    src = Image.open(sys.argv[1])
    if src.mode in ('RGBA', 'LA', 'P'):
        src = Image.alpha_composite(Image.new('RGBA', src.size, (255, 255, 255, 255)), src.convert('RGBA'))
    src = src.convert('RGB')
    _d, m0 = UV.for_model(src)
    args = [a for a in sys.argv[3:] if a != '--on']
    ks, mm = dlya_modeli(src, m0, labels_pts(args[0]) if args else [], rr)
    os.makedirs(sys.argv[2], exist_ok=True)
    for kk in (ks or {}).get('kuski', []):
        open(os.path.join(sys.argv[2], 'kusok%d.jpg' % kk['i']), 'wb').write(kk['data'])
    mm['kuski'] = [{x: kk[x] for x in ('box', 'dolya', 'k', 'razmer', 'podpis', 'sha256', 'bytes')} for kk in (ks or {}).get('kuski', [])]
    print(json.dumps(mm, ensure_ascii=False))
