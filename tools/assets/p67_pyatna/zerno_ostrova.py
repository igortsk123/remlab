#!/usr/bin/env python3
"""zerno_ostrova.py — Z3190 (p21, 31.12.2026): «зерно ткани ОСТРОВАМИ» на обивке: рядом с зернистыми кусками текстуры детали лежат гладкие куски без зерна
(кадр владельца TG 1731, букле). Правило и код, без номеров товаров. Живые konveyer_po_id.py, faktura_*.py, fabric_rules.json, gotovo-1230, страница не меняются.

Правило: на детали, где ткань вообще нанесена (есть зерно), гладких кусков быть не должно. Зерно — высокочастотная энергия яркости L (HF = |L − размытие σ=2|).
  Деталь режется на клетки CELL×CELL px целиком внутри своих текселей (отступ от края ERODE). Клетка = медиана HF по ней (рёбра и швы медиану не портят).
  g = p80 по клеткам детали — «уровень зерна». Клетка гладкая, если HF < REL·g. Остров = связная (8 соседей) группа гладких клеток от MIN_KLETOK.
  Деталь с зерном (g ≥ G_MIN), у которой в островах ≥ DOLYA_FAIL клеток — FAIL «зерно островами». Деталь без зерна (g < G_MIN), то есть ткань не наносили, — «bez_zerna» (не FAIL: зерна нет нигде, пятен нет).
Выравнивание: в островах (плюс запас RASHIRENIE клеток, плавный край) цвет и тени остаются (низкие частоты σ=SIGMA_NIZ), поверх кладётся зерно донора — куска ТОЙ ЖЕ детали, где зерно есть
  (окно DONOR_KL×DONOR_KL клеток с уровнем ближе всего к g), зеркальной плиткой. Детали без зерна и детали из списка «нельзя» (металл, дерево — ведёт вызывающий) не трогаются.
Пороги — стартовые, в правилах проекта их нет; названы до прогона на реальных моделях, под результат не менять.

Запуск (cpu1): python3 -I -B zerno_ostrova.py proverka --spisok список.tsv --w /mnt/a2/n41k/n60 --out itog.tsv
               python3 -I -B zerno_ostrova.py ispravit --id nNN --glb вход.glb --w /mnt/a2/n41k/n60 --out новая.glb --cap БАЙТ [--ne-trogat d0,s0.0] [--png папка]
  список.tsv — колонки id, glb. TKAN_KOD=/mnt/a2/n41k/n60 (там n60_glb_zamena.py); tkan_ne_na_metall.py — в репо, tools/assets/p67_tkan/ (Z4308)."""
import argparse
import csv
import hashlib
import os
import sys

import cv2
import numpy as np

VERS = hashlib.sha256(open(os.path.abspath(__file__), 'rb').read()).hexdigest()[:16]
CELL = 8
ERODE = 4
SIGMA_HF = 2.0
SIGMA_HF2 = 0.0
REL = 0.4                # гладкая клетка: HF меньше доли уровня зерна
G_MIN = 0.3              # ниже — зерна как у ткани нет (шум, складки простыни, «Было» без ткани): зона не оценивается и не правится
P_ZERNO = 80             # перцентиль «уровня зерна»
MIN_KLETOK = 6           # остров не меньше 16 клеток (32×32 px)
DOLYA_FAIL = 0.05        # доля клеток детали в островах, с которой деталь FAIL
MIN_DETAL_KLETOK = 120
RASHIRENIE = 3           # остров при правке шире на клетку: гладкий край тоже зернится
SIGMA_NIZ = 6.0
DONOR_KL = 16
DONOR_DOLYA = 0.9        # окно донора: не меньше этой доли клеток зернистых (атлас рваный, целиком чистых окон почти нет)
SHAPKA = ['id', 'glb_sha16', 'status', 'detalej_s_zernom', 'detalej_fail', 'detal', 'g', 'klеток', 'v_ostrovah', 'ostrovov', 'maks_ostrov_kletok', 'vers_koda']


def hf_karta(rgb):
    lab = cv2.cvtColor(rgb.astype(np.float32) / 255.0, cv2.COLOR_RGB2Lab)
    L = lab[..., 0]
    verh = cv2.GaussianBlur(L, (0, 0), SIGMA_HF2) if SIGMA_HF2 > 0 else L      # SIGMA_HF2 > 0 — полоса мелких деталей (DoG), 0 — яркость минус размытие
    return np.minimum(np.abs(verh - cv2.GaussianBlur(L, (0, 0), SIGMA_HF)), 1.0)


def kletki(hf, own, cell=CELL, erode=ERODE):
    """→ (знач (ny,nx) медиана HF клетки, полная (ny,nx) bool: клетка целиком внутри eroded own)"""
    h, w = own.shape
    ny, nx = h // cell, w // cell
    e = cv2.erode(own.astype(np.uint8), np.ones((2 * erode + 1, 2 * erode + 1), np.uint8)).astype(bool)[:ny * cell, :nx * cell]
    h4 = hf[:ny * cell, :nx * cell].reshape(ny, cell, nx, cell).transpose(0, 2, 1, 3).reshape(ny, nx, -1)
    e4 = e.reshape(ny, cell, nx, cell).transpose(0, 2, 1, 3).reshape(ny, nx, -1)
    return np.median(h4, axis=2), e4.all(axis=2)


def ostrova(znach, polnaya):
    """→ (g, karta гладких клеток bool, метки островов int, число островов, их размеры). g=None — зерна нет / мало клеток"""
    from scipy import ndimage
    v = znach[polnaya]
    if v.size < MIN_DETAL_KLETOK:
        return None, None, None, 0, []
    g = float(np.percentile(v, P_ZERNO))
    if g < G_MIN:
        return g, None, None, 0, []
    gl = polnaya & (znach < REL * g)
    lab, n = ndimage.label(gl, structure=np.ones((3, 3), int))
    razm = ndimage.sum(gl, lab, index=np.arange(1, n + 1)) if n else np.array([])
    keep = np.zeros_like(gl)
    ost = []
    for i, s in enumerate(razm, 1):
        if s >= MIN_KLETOK:
            keep |= lab == i
            ost.append(int(s))
    lab2, n2 = ndimage.label(keep, structure=np.ones((3, 3), int))
    return g, keep, lab2, n2, ost


def ocenit_detal(rgb, own):
    """→ dict: g, kletok, v_ostrovah, dolya, ostrovov, maks, status (ok | FAIL | bez_zerna | malo)"""
    znach, polnaya = kletki(hf_karta(rgb), own)
    return ocenit_pole(znach, polnaya)


def ocenit_pole(znach, polnaya):
    """то же по готовому полю клеток (znach — медиана HF клетки, polnaya — клетка целиком в детали): границы порогов проверяются на полях без картинки"""
    g, keep, lab, n, ost = ostrova(znach, polnaya)
    nk = int(polnaya.sum())
    if g is None:
        return dict(g=None, kletok=nk, v_ostrovah=0, dolya=0.0, ostrovov=0, maks=0, status='malo'), (znach, polnaya, None)
    if keep is None:
        return dict(g=g, kletok=nk, v_ostrovah=0, dolya=0.0, ostrovov=0, maks=0, status='bez_zerna'), (znach, polnaya, None)
    vo = int(keep.sum())
    dolya = vo / max(1, nk)
    return dict(g=g, kletok=nk, v_ostrovah=vo, dolya=dolya, ostrovov=n, maks=max(ost) if ost else 0, status='FAIL' if dolya >= DOLYA_FAIL else 'ok'), (znach, polnaya, keep)


def donor(znach, polnaya, keep, g, dk=DONOR_KL):
    """окно dk×dk клеток, целиком зернистое (≥ REL·g) и не в островах, уровень ближе всего к g → (y0, x0 в клетках) или None"""
    horosh = polnaya & (znach >= 0.8 * g)
    if keep is not None:
        horosh &= ~keep
    ny, nx = horosh.shape
    best = None
    for k in (dk, dk // 2, dk // 4):
        if k < 2:
            break
        ii = cv2.integral(horosh.astype(np.uint8))
        for y in range(0, ny - k + 1, 2):
            for x in range(0, nx - k + 1, 2):
                if ii[y + k, x + k] - ii[y, x + k] - ii[y + k, x] + ii[y, x] >= DONOR_DOLYA * k * k:
                    sc = abs(float(np.median(znach[y:y + k, x:x + k])) - g)
                    if best is None or sc < best[0]:
                        best = (sc, y, x, k)
        if best is not None:
            return best[1], best[2], best[3]
    return None


def vyrovnyat_detal(rgb, own, znach, polnaya, keep, g):
    """rgb uint8 (H,W,3) → (новый rgb, сколько px тронуто, примечание). Только тексели детали own."""
    d = donor(znach, polnaya, keep, g)
    if d is None:
        return rgb, 0, 'нет донора'
    y0, x0, k = d
    h, w = own.shape
    f = rgb.astype(np.float32)
    nizk = cv2.GaussianBlur(f, (0, 0), SIGMA_NIZ)
    res = f - nizk
    p = res[y0 * CELL:(y0 + k) * CELL, x0 * CELL:(x0 + k) * CELL]
    ph, pw = p.shape[:2]
    py = np.arange(h) % (2 * ph)
    px = np.arange(w) % (2 * pw)
    py = np.where(py < ph, py, 2 * ph - 1 - py)        # зеркальная плитка: швов нет
    px = np.where(px < pw, px, 2 * pw - 1 - px)
    plitka = p[py[:, None], px[None, :]]
    ny, nx = keep.shape
    m = np.zeros((h, w), np.float32)
    kk = cv2.dilate(keep.astype(np.uint8), np.ones((2 * RASHIRENIE + 1, 2 * RASHIRENIE + 1), np.uint8))
    m[:ny * CELL, :nx * CELL] = np.kron(kk, np.ones((CELL, CELL), np.uint8)).astype(np.float32)
    m = cv2.GaussianBlur(m, (0, 0), 5.0) * own.astype(np.float32)
    novyj = nizk + plitka
    out = f * (1 - m[..., None]) + novyj * m[..., None]
    return np.clip(out, 0, 255).astype(np.uint8), int((m > 0.01).sum()), ''


# ───────────────────────── модель (cpu1) ─────────────────────────
def maski_modeli(path, nid, W):
    sys.path.insert(0, os.environ.get('TKAN_KOD', '/mnt/a2/n41k/n60'))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'p67_tkan'))      # один источник — в репо (Z4308)
    import tkan_ne_na_metall as T
    a = T.atlas(path)
    geo, det, zam = T.geometriya_i_detali(W, nid)
    h, w = a.shape[:2]
    if geo is None:
        # пака деталей нет или пуст: обивкой считаем все занятые гранями тексели (запретных деталей не знаем — их надо вести списком --ne-trogat)
        D = '%s/dekod/%s' % (W, nid)
        if not os.path.exists(D + '/meta.json'):
            return a, None, None, zam
        import json
        from n60_glb_zamena import chitat_geometriyu
        meta = json.load(open(D + '/meta.json'))
        P, UV, F = chitat_geometriyu(D, meta)
        tt = T._tt(W, nid)
        UV = UV * np.array(tt.get('scale', [1, 1])) + np.array(tt.get('offset', [0, 0]))
        m = np.zeros((h, w), np.uint8)
        cv2.fillPoly(m, list(np.round(UV[F] * np.array([w, h])).astype(np.int32)), 1)
        return a, {'obivka': m.astype(bool)}, T, zam + ' · запасной путь: все тексели граней'
    UV, F = geo
    uvpx = UV[F] * np.array([w, h])
    masks, cover = T.maski_detalej(uvpx, det, (h, w))
    # детали пака на деле часто куски той же обивки (спинка, бортики) и простыня; цвет и зерно решают, что ткань — зоны по цвету в edinicy
    return a, {'obivka': cover == 1}, T, zam


K_ZON = 4
MIN_ZONA = 20000


def zony(rgb, m, k=K_ZON):
    """обивка (маска m) делится по ЦВЕТУ на k зон (k-средних по Lab сглаженного σ=4): простыня, подушка и ткань в одну кучу — не зерно и не гладь одного материала.
    → {'z0': маска, ...} только зоны ≥ MIN_ZONA текселей, по возрастанию яркости. Детерминировано (фиксированное зерно генератора)."""
    lab = cv2.cvtColor(cv2.GaussianBlur(rgb, (0, 0), 4.0).astype(np.float32) / 255.0, cv2.COLOR_RGB2Lab)
    pts = lab[m]
    if len(pts) < MIN_ZONA:
        return {}
    cv2.setRNGSeed(12345)
    sub = pts[:: max(1, len(pts) // 100000)]
    _, _, c = cv2.kmeans(sub.astype(np.float32), k, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5), 1, cv2.KMEANS_PP_CENTERS)
    d = ((pts[:, None, :] - c[None, :, :]) ** 2).sum(-1)
    lab_z = d.argmin(1)
    out = {}
    for i in np.argsort(c[:, 0]):
        z = np.zeros(m.shape, bool)
        z[np.nonzero(m)[0][lab_z == i], np.nonzero(m)[1][lab_z == i]] = True
        if z.sum() >= MIN_ZONA:
            out['z%d' % len(out)] = z
    return out


def edinicy(a, own, ne_trogat=()):
    """→ {имя: маска}: зоны каждой «обивки»; имена деталей из ne_trogat пропускаются"""
    out = {}
    for did, m in sorted(own.items()):
        if did in ne_trogat:
            continue
        for zn, zm in zony(a, m).items():
            out['%s.%s' % (did, zn)] = zm
    return out


def proverit_model(path, nid, W, ne_trogat=()):
    a, own, T, zam = maski_modeli(path, nid, W)
    if own is None:
        return [], zam
    rows = []
    for did, m in sorted(edinicy(a, own, ne_trogat).items()):
        r, _ = ocenit_detal(a, m)
        r['id'] = did
        rows.append(r)
    return rows, zam


def sha16(p):
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()[:16]


def itog(rows):
    if not rows:
        return 'UNKNOWN'
    if any(r['status'] == 'FAIL' for r in rows):
        return 'FAIL'
    if any(r['status'] == 'ok' for r in rows):
        return 'chisto'
    return 'bez_zerna'


def ispravit(path_in, nid, W, path_out, cap, ne_trogat=(), png=None):
    sys.path.insert(0, os.environ.get('TKAN_KOD', '/mnt/a2/n41k/n60'))
    from n60_glb_zamena import Glb
    a, own, T, zam = maski_modeli(path_in, nid, W)
    if own is None:
        raise SystemExit('нет деталей: ' + zam)
    novyj = a.copy()
    zhurnal = []
    for did, m in sorted(edinicy(a, own, ne_trogat).items()):
        r, (znach, polnaya, keep) = ocenit_detal(novyj, m)
        if r['status'] != 'FAIL':
            zhurnal.append((did, r['status'], r['dolya'], 0, ''))
            continue
        novyj, px, pr = vyrovnyat_detal(novyj, m, znach, polnaya, keep, r['g'])
        r2, _ = ocenit_detal(novyj, m)
        zhurnal.append((did, 'FAIL→%s' % r2['status'], r['dolya'], px, pr or 'доля островов после %.3f' % r2['dolya']))
    from PIL import Image
    g = Glb(open(path_in, 'rb').read())
    q, avif, _ = g.fit(Image.fromarray(novyj), cap, q_from=70, q_to=22, step=2)
    data = g.build(avif)
    open(path_out, 'wb').write(data)
    if png:
        cv2.imwrite(os.path.join(png, 'atl-%s-novaya.png' % nid), cv2.cvtColor(novyj, cv2.COLOR_RGB2BGR))
    return zhurnal, q, len(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('rezhim', choices=['proverka', 'ispravit'])
    ap.add_argument('--spisok')
    ap.add_argument('--id')
    ap.add_argument('--glb')
    ap.add_argument('--w', default='/mnt/a2/n41k/n60')
    ap.add_argument('--out')
    ap.add_argument('--cap', type=int)
    ap.add_argument('--ne-trogat', default='')
    ap.add_argument('--png')
    a = ap.parse_args()
    if a.rezhim == 'proverka':
        sp = list(csv.DictReader(open(a.spisok, encoding='utf-8'), delimiter='\t'))
        with open(a.out, 'w', encoding='utf-8') as f:
            f.write('\t'.join(['id', 'glb_sha16', 'status', 'detal', 'g', 'kletok', 'v_ostrovah', 'dolya', 'ostrovov', 'maks_ostrov', 'primechanie', 'vers']) + '\n')
            for s in sp:
                try:
                    rows, zam = proverit_model(s['glb'], s['id'], a.w)
                except Exception as e:      # noqa: BLE001
                    f.write('\t'.join([s['id'], sha16(s['glb']), 'ОШИБКА', '', '', '', '', '', '', '', str(e)[:120], VERS]) + '\n')
                    print(s['id'], 'ОШИБКА', str(e)[:100], flush=True)
                    continue
                it = itog(rows)
                print(s['id'], it, ' '.join('%s:%s %.0f%%' % (r['id'], r['status'], 100 * r['dolya']) for r in rows), flush=True)
                if not rows:
                    f.write('\t'.join([s['id'], sha16(s['glb']), 'UNKNOWN', '', '', '', '', '', '', '', zam, VERS]) + '\n')
                for r in rows:
                    f.write('\t'.join([s['id'], sha16(s['glb']), r['status'], r['id'], '' if r['g'] is None else '%.3f' % r['g'], str(r['kletok']), str(r['v_ostrovah']), '%.3f' % r['dolya'], str(r['ostrovov']), str(r['maks']), zam, VERS]) + '\n')
    else:
        zh, q, n = ispravit(a.glb, a.id, a.w, a.out, a.cap, tuple(x for x in a.ne_trogat.split(',') if x), a.png)
        for z in zh:
            print(*z)
        print('q=%s байт=%d' % (q, n))


if __name__ == '__main__':
    main()
