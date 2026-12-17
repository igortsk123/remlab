#!/usr/bin/env python3
"""Лист для чтения, шаг ПЕРЕД увеличением: ровный свет + тонкие штрихи темнее, пятна слабее, ничего не удаляется (владелец TG 6833/6843/6845/6958; правило v2 z47, директор 15:31/15:32).
Только OpenCV/numpy; все пороги — `uvelich_rules.json` → `plosk_svet` (выключателя нет: правило на каждый лист /try и сотни). Меняет ТОЛЬКО байты для агента (зовёт `uvelich.prepare`).

  1. Свет: фон = замыкание по серому окном ~bg_frac длинной стороны + размытие; лист / фон; белая точка — процентиль white_pct (бумага не выжигается, бледные линии остаются).
  2. Маска штрихов — Саувола по выровненному листу, только для УСИЛЕНИЯ; вне маски пиксели = выровненный лист (в белое не стираем).
  3. Крупные тёмные связные куски (диск радиуса blob_r_frac длинной стороны помещается) НЕ удаляются; признаки: вытянутость P²/(4S), доля прямых краёв (Hough по контуру),
     резкость края (градиент на границе). Стена (вытянута, прямые, резкий край) — затемняем как линию; явное пятно (не прямые, мягкий край) — только ослабляем; сомнительное — как в выровненном листе.
  4. Сторож: лист цветной / и так контрастный → исходный; тёмных пикселей после > dark_max → исходный; скелет штрихов выровненного исходника — доля и непрерывность
     сохранённых линий после обработки ниже порога → исходный.
Возврат: (PIL RGB серый | None — оставить исходный, info) — info идёт в мету листа (calls.jsonl)."""
import cv2
import numpy as np
from PIL import Image


def _params(P=None):
    if P is None:
        import uvelich
        P = uvelich.rules()['plosk_svet']
    return P


def vyrovnyat(gray, P):
    """Шаг 1 → (lev 0..1 float32, радиус диска r)."""
    L = max(gray.shape)
    k = max(int(P['bg_min']), int(P['bg_frac'] * L)) | 1
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    bg = cv2.GaussianBlur(bg, (0, 0), k / 3.0).astype(np.float32)
    flat = np.clip(gray.astype(np.float32) / np.maximum(bg, 1.0) * 255.0, 0, 255)
    wp = max(float(np.percentile(flat, P['white_pct'])), float(P['white_min']))
    return np.clip(flat / wp, 0, 1), max(int(P['blob_r_min']), int(P['blob_r_frac'] * L))


def _sauvola(lev, L, P):
    g = lev * 255.0
    w = max(int(P['sav_win_min']), int(P['sav_win_frac'] * L)) | 1
    m = cv2.boxFilter(g, -1, (w, w))
    s = np.sqrt(np.maximum(cv2.boxFilter(g * g, -1, (w, w)) - m * m, 0))
    return (g < m * (1 + P['sav_k'] * (s / P['sav_r'] - 1))).astype(np.uint8)


def _skelet(mask):
    """Скелет Лантуэжуля (эрозии/раскрытия) — ximgproc/skimage в окружении нет."""
    el = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    img, sk = mask.copy(), np.zeros_like(mask)
    while img.any():
        er = cv2.erode(img, el)
        sk |= img & (1 - cv2.dilate(er, el))
        img = er
    return sk


def _blobs(gray_u8, r, P):
    k = 2 * r + 1
    return cv2.morphologyEx((gray_u8 < P['dark_t']).astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))


def priznaki_kuskov(lev, r, P):
    """Крупные тёмные куски выровненного листа → [{box, m, area, elong, straight, sharp}]."""
    h, w = lev.shape
    b0 = _blobs(np.clip(lev * 255, 0, 255).astype(np.uint8), r, P)
    n, lab, st, _ = cv2.connectedComponentsWithStats(b0, connectivity=8)
    sm = cv2.GaussianBlur(lev, (0, 0), float(P['edge_sigma']))
    gm = np.hypot(cv2.Sobel(sm, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(sm, cv2.CV_32F, 0, 1, ksize=3)) / 8.0
    res = []
    for i in range(1, n):
        x, y, bw, bh, area = (int(v) for v in st[i])
        pad = r + int(P['box_pad'])
        x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(w, x + bw + pad), min(h, y + bh + pad)
        m = (lab[y0:y1, x0:x1] == i).astype(np.uint8)
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        c = max(cs, key=cv2.contourArea)
        elong = cv2.arcLength(c, True) ** 2 / (4.0 * max(area, 1))
        cm = np.zeros_like(m)
        cv2.drawContours(cm, [c], -1, 1, 1)
        segs = cv2.HoughLinesP(cm * 255, 1, np.pi / 180, threshold=max(int(P['hough_thr_min']), r * 2),
                               minLineLength=max(int(P['hough_len_min']), 3 * r), maxLineGap=max(int(P['hough_gap_min']), r // 2))
        cov = np.zeros_like(m)
        if segs is not None:
            for s in segs.reshape(-1, 4):
                cv2.line(cov, (int(s[0]), int(s[1])), (int(s[2]), int(s[3])), 1, int(P['hough_thick']))
        straight = float((cm & cov).sum()) / max(int(cm.sum()), 1)
        ys, xs = np.nonzero(cm)
        sharp = float(np.median(gm[y0:y1, x0:x1][ys, xs]))
        res.append(dict(box=(x0, y0, x1, y1), m=m, area=area / float(h * w), elong=elong, straight=straight, sharp=sharp))
    return res


def klass(p, P):
    if p['elong'] >= P['elong_wall'] and p['straight'] >= P['straight_wall'] and p['sharp'] >= P['sharp_wall']:
        return 'stena'
    if p['straight'] < P['straight_stain'] and p['sharp'] < P['sharp_stain']:
        return 'pyatno'
    return 'somnitelno'


def prigotovit(im, P=None):
    """PIL-лист → (PIL RGB серый | None, info). None — сторож оставил исходный; причина — info['ostavit']."""
    P = _params(P)
    rgb = np.array(im.convert('RGB'))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    L = max(h, w)
    info = {}
    sat = float(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)[:, :, 1].mean())
    p2, p98 = np.percentile(gray, (2, 98))
    razmah, rms = float(p98 - p2), float(gray.std())
    info.update(sat=round(sat, 1), razmah=round(razmah, 1), rms=round(rms, 1))
    if sat > P['sat_max']:
        info['ostavit'] = 'цветной лист (заливки)'
        return None, info
    if razmah >= P['range_ok'] and rms >= P['std_ok']:
        info['ostavit'] = 'лист и так контрастный'
        return None, info

    lev, r = vyrovnyat(gray, P)
    ink = _sauvola(lev, L, P)
    stain = np.zeros((h, w), np.uint8)       # куски, исключённые из усиления
    weak = np.zeros((h, w), np.uint8)        # куски, которые ослабляем
    wall = np.zeros((h, w), np.uint8)
    cnt = {'stena': 0, 'pyatno': 0, 'somnitelno': 0}
    for p in priznaki_kuskov(lev, r, P):
        kl = klass(p, P)
        cnt[kl] += 1
        x0, y0, x1, y1 = p['box']
        tgt = wall if kl == 'stena' else weak if kl == 'pyatno' else stain
        tgt[y0:y1, x0:x1] |= p['m']
    info['kuski'] = cnt
    zone = cv2.dilate(stain | weak, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    use = ((ink & (1 - zone)) | wall).astype(np.uint8)
    wk = np.clip(cv2.GaussianBlur(cv2.dilate(use, np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), 1.0), 0, 1)
    out = lev * (1 - wk) + (lev ** P['gamma']) * wk
    ww = np.clip(cv2.GaussianBlur(weak.astype(np.float32), (0, 0), r / 3.0), 0, 1)
    out = out * (1 - ww) + (1 - (1 - out) * P['stain_k']) * ww
    out8 = np.clip(out * 255.0, 0, 255).astype(np.uint8)

    dark0, dark1 = float((gray < P['dark_t']).mean()), float((out8 < P['dark_t']).mean())
    info.update(dark_do=round(dark0, 4), dark_posle=round(dark1, 4))
    if dark1 > P['dark_max']:
        info['ostavit'] = f"тёмных пикселей {dark1:.3f} > {P['dark_max']}"
        return None, info
    ink0 = _sauvola(lev, L, P)
    sk = _skelet(ink0)
    if sk.sum() > 0:
        before, after = 1.0 - lev, 1.0 - out8.astype(np.float32) / 255.0
        ok = (after >= P['keep_contrast'] * before) | (before < P['keep_eps'])
        share = float((ok & (sk > 0)).sum()) / float(sk.sum())
        keep = (ink0 > 0) & ok

        def _area(mk):
            n, _, st, _ = cv2.connectedComponentsWithStats(mk.astype(np.uint8), connectivity=8)
            a = st[1:, cv2.CC_STAT_AREA]
            return float(a[a >= int(P['cont_min_area'])].sum())
        cont = _area(keep) / max(_area(ink0 > 0), 1.0)
        info.update(skelet_dolya=round(share, 3), nepreryvnost=round(cont, 3))
        if share < P['keep_share'] or cont < P['keep_cont']:
            info['ostavit'] = f'линии не сохранены: доля {share:.2f}, непрерывность {cont:.2f}'
            return None, info
    return Image.fromarray(out8).convert('RGB'), info


if __name__ == '__main__':
    import json
    import sys
    if len(sys.argv) < 3:
        print('использование: plosk_svet.py <лист> <выход.png>   — печатает info (исходный оставлен — выход не пишется)')
        sys.exit(2)
    o, i = prigotovit(Image.open(sys.argv[1]))
    if o is not None:
        o.save(sys.argv[2])
    print(json.dumps(i, ensure_ascii=False))
