#!/usr/bin/env python3
"""pyatna_detalej.py — Z3190 (p21): общая проверка и чистка пятен ПО ДЕТАЛЯМ паспорта, все материалы. Без номеров товаров. Живые файлы не меняет.

Вход: паспорт деталей <товар>.parts.json (схему ведёт p7, Z3199; см. edinyj-format-v2-2215.md) + GLB товара.
  Паспорт — схема p7 (Z3199, materials-1, schema.json): parts[].part_id/role/material/uverennost/texture_required/pack_ids; «где деталь» — pack_ids (id деталей пака),
    part_id=ostatok (поверхность вне деталей пака); для проб также:
    faces       — номера граней (треугольников) GLB;
    uv_mask     — путь к PNG-маске в координатах атласа (белое = деталь);
    pack_details — id деталей пака (как у tkan_ne_na_metall: d0, s1.0 …).
  Нет ни одного — деталь пропущена со статусом «net_maski» (материал сама не угадываю и маску не выдумываю).
Выход: GLB (если что-то исправлено) + паспорт-копия <out>.parts.p21.json: у каждой детали блок p21 {zerno, ton, deistvie, popytka} (до и после); исходный паспорт не меняется.

Что проверяется на каждой детали (одинаково для всех материалов):
  • ТОН ОСТРОВАМИ — клетки 8 px, цвет клетки (медиана Lab) отличается от ожидаемого ЛОКАЛЬНО (медиана по окну TON_OKNO клеток) больше DE_TON, связная группа ≥ MIN_TON_KLETOK;
    деталь FAIL, если в таких островах ≥ DOLYA_TON клеток. Плавные общие тени не считаются (локальное окно), одиночные точки тоже (MIN_TON_KLETOK).
  • ЗЕРНО ОСТРОВАМИ — для деталей с texture_required (ткань, кожзам и пр.): zerno_ostrova.ocenit_detal.
Правка (только материалы из PRAVIT: ткань, кожзам, пластик): тон — сдвиг низких частот острова к локальному ожидаемому, мелкий рисунок остаётся; зерно — зерно донора той же детали.
Дерево — только измерение (его чистят p10/p18), металл, зеркало, стекло — не трогаются никогда (p9), с причиной в протоколе.
Пороги названы до прогона на кадрах владельца (TG 1731, 1746), не подгонялись под результат; калибровка на 67 — этап II."""
import argparse
import hashlib
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zerno_ostrova as Z  # noqa: E402

CELL = Z.CELL
TON_OKNO = 41            # окно «ожидаемого тона» в клетках (≈ 330 px): больше любого пятна, меньше общей формы
DE_TON = 3.0             # отличие клетки от ожидаемого: sqrt((0,5·ΔL)² + Δa² + Δb²)
MIN_TON_KLETOK = 12      # остров тона не меньше 12 клеток (≈ 28 px по стороне)
DOLYA_TON = 0.03         # доля клеток детали в островах тона, с которой деталь FAIL
MIN_DETAL_PX = 20000
PRAVIT = {'velour', 'velvet', 'rogozhka', 'boucle', 'chenille', 'faux_fur', 'ecoleather', 'fabric', 'fabric_unknown', 'leather', 'plastic'}   # материалы — словарь паспорта p7 (schema.json)
NE_TROGAT = {'chrome', 'black_metal', 'metal', 'mirror', 'glass'}
SLOVA_TKAN = {'velour', 'rogozhka', 'boucle', 'chenille', 'fabric'}


def klass(material):
    """→ 'pravit' | 'izmerit' | 'ne_trogat' (дерево — wood_*, пока не знаем — измерить)"""
    m = (material or '').lower()
    if m in NE_TROGAT:
        return 'ne_trogat'
    if m in PRAVIT:
        return 'pravit'
    return 'izmerit'


# ───────────────────────── тон островами ─────────────────────────
def kletki_lab(rgb, own):
    lab = cv2.cvtColor(rgb.astype(np.float32) / 255.0, cv2.COLOR_RGB2Lab)
    cl, pol = Z.kletki(lab[..., 0], own)
    ca, _ = Z.kletki(lab[..., 1], own)
    cb, _ = Z.kletki(lab[..., 2], own)
    return np.stack([cl, ca, cb], -1), pol


def ozhidaemyj_ton(pole, pol, okno=TON_OKNO):
    """локальная медиана по окну (клетки вне детали заменены медианой детали → край не тянет к нулю)"""
    from scipy import ndimage
    med = np.median(pole[pol], axis=0)
    zap = np.where(pol[..., None], pole, med[None, None, :])
    ref = np.stack([ndimage.median_filter(zap[..., c], size=okno, mode='nearest') for c in range(3)], -1)
    return ref


def ton_ostrova(rgb, own, de=DE_TON, min_kl=MIN_TON_KLETOK):
    """→ dict(status, kletok, v_ostrovah, dolya, ostrovov, maks) , (pole, pol, ref, keep)"""
    pole, pol = kletki_lab(rgb, own)
    nk = int(pol.sum())
    if nk < Z.MIN_DETAL_KLETOK:
        return dict(status='malo', kletok=nk, v_ostrovah=0, dolya=0.0, ostrovov=0, maks=0), (pole, pol, None, None)
    ref = ozhidaemyj_ton(pole, pol)
    r, keep = ton_po_polyu(pole, pol, ref, de, min_kl)
    return r, (pole, pol, ref, keep)


def ton_po_polyu(pole, pol, ref, de=DE_TON, min_kl=MIN_TON_KLETOK):
    """острова тона по готовым полям клеток (pole — Lab клетки, pol — клетка целиком в детали, ref — ожидаемый тон): границы порогов проверяются без картинки. → dict, keep"""
    from scipy import ndimage
    nk = int(pol.sum())
    d = pole - ref
    dE = np.sqrt((0.5 * d[..., 0]) ** 2 + d[..., 1] ** 2 + d[..., 2] ** 2)
    bad = pol & (dE > de)
    lab, n = ndimage.label(bad, structure=np.ones((3, 3), int))
    razm = ndimage.sum(bad, lab, index=np.arange(1, n + 1)) if n else np.array([])
    keep = np.zeros_like(bad)
    ost = []
    for i, s in enumerate(razm, 1):
        if s >= min_kl:
            keep |= lab == i
            ost.append(int(s))
    vo = int(keep.sum())
    dolya = vo / max(1, nk)
    return dict(status='FAIL' if dolya >= DOLYA_TON else 'ok', kletok=nk, v_ostrovah=vo, dolya=dolya, ostrovov=len(ost), maks=max(ost) if ost else 0), keep


def maska_pravki(keep, own):
    """плавная маска правки: острова + запас RASHIRENIE клеток, мягкий край; вне детали own строго 0"""
    h, w = own.shape
    ny, nx = keep.shape
    kk = cv2.dilate(keep.astype(np.uint8), np.ones((2 * Z.RASHIRENIE + 1,) * 2, np.uint8))
    m = np.zeros((h, w), np.float32)
    m[:ny * CELL, :nx * CELL] = np.kron(kk, np.ones((CELL, CELL), np.float32))
    return cv2.GaussianBlur(m, (0, 0), 5.0) * own.astype(np.float32)


def vyrovnyat_ton(rgb, own, pole, ref, keep):
    """низкие частоты в островах (+ запас, плавный край) сдвигаются к ожидаемому тону; мелкий рисунок (HF) остаётся. → (rgb, тронуто px)"""
    h, w = own.shape
    ny, nx = keep.shape
    delta = np.where(keep[..., None], ref - pole, 0.0).astype(np.float32)
    big = np.zeros((h, w, 3), np.float32)
    for c in range(3):
        big[:ny * CELL, :nx * CELL, c] = np.kron(delta[..., c], np.ones((CELL, CELL), np.float32))
    m = maska_pravki(keep, own)
    big = cv2.GaussianBlur(big, (0, 0), 4.0) * (m > 0.01)[..., None]
    lab = cv2.cvtColor(rgb.astype(np.float32) / 255.0, cv2.COLOR_RGB2Lab)
    lab += big
    out = cv2.cvtColor(lab, cv2.COLOR_Lab2RGB)
    return np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8), int((m > 0.01).sum())


# ───────────────────────── паспорт ─────────────────────────
def chitat_pasport(path):
    p = json.load(open(path, encoding='utf-8'))
    if not isinstance(p.get('parts'), list):
        raise ValueError('в паспорте нет parts[]')
    return p


def maska_detali(part, geo, det, shape, masks_pack=None, cover=None):
    """→ bool (h,w) или None (нет «где деталь»)"""
    h, w = shape
    if part.get('faces') is not None and geo is not None:
        UV, F = geo
        m = np.zeros((h, w), np.uint8)
        fl = np.asarray(part['faces'], int)
        cv2.fillPoly(m, list(np.round(UV[F[fl]] * np.array([w, h])).astype(np.int32)), 1)
        return m.astype(bool)
    if part.get('uv_mask'):
        im = cv2.imread(part['uv_mask'], cv2.IMREAD_GRAYSCALE)
        if im is None:
            return None
        if im.shape != (h, w):
            im = cv2.resize(im, (w, h), interpolation=cv2.INTER_NEAREST)
        return im > 127
    ids = part.get('pack_ids') if part.get('pack_ids') is not None else part.get('pack_details')
    if masks_pack is not None and (ids or eto_ostatok(part)):
        if eto_ostatok(part) and not ids:
            m = masks_pack.get('')
            return None if m is None else (m & (cover == 1))
        m = np.zeros((h, w), bool)
        for pid in ids:
            if pid in masks_pack:
                m |= masks_pack[pid] & (cover == 1)
        return m if m.any() else None
    return None


def eto_ostatok(part):
    """поверхность вне деталей пака (паспорт p7: part_id ostatok / role obivka_ostatok)"""
    return part.get('part_id') in ('ostatok', 'vse') or part.get('role') == 'obivka_ostatok'


def dostatochno(m):
    """деталь стоит проверки: маска есть и не меньше MIN_DETAL_PX текселей"""
    return m is not None and int(m.sum()) >= MIN_DETAL_PX


def edinica(novyj, m, part, r, pravit=True):
    """одна деталь паспорта с маской m: измерить тон и зерно, при классе «pravit» исправить. → (rgb, тронули ли); итог — в словаре r"""
    if r['klass'] == 'ne_trogat':
        tj, _ = ton_ostrova(novyj, m)
        r.update(deistvie='ne_trogat', prichina='металл/зеркало/стекло — ветка p9', ton_do=tj)
        return novyj, False
    zr = None
    if part.get('texture_required'):
        zr, (zn, pol, keep) = Z.ocenit_detal(novyj, m)
    tj, (pole, pol2, ref, keep_t) = ton_ostrova(novyj, m)
    r.update(zerno_do=zr, ton_do=tj, popytka=int(part.get('popytka', 0)) + 1)
    r['deistvie'] = 'izmereno'
    if r['klass'] != 'pravit' or not pravit:
        if r['klass'] == 'izmerit':
            r['prichina'] = 'материал вне списка правки (дерево — p10/p18, неизвестный — до решения p7): только измерение'
        return novyj, False
    if zr is not None and zr['status'] == 'FAIL':
        novyj, px, pr = Z.vyrovnyat_detal(novyj, m, zn, pol, keep, zr['g'])
        r['zerno_tronuto_px'] = px
        r['zerno_prim'] = pr
        r['deistvie'] = 'ispravleno'
        tj, (pole, pol2, ref, keep_t) = ton_ostrova(novyj, m)
    if tj['status'] == 'FAIL':
        novyj, px = vyrovnyat_ton(novyj, m, pole, ref, keep_t)
        r['ton_tronuto_px'] = px
        r['deistvie'] = 'ispravleno'
    if r['deistvie'] == 'ispravleno':
        r['zerno_posle'] = Z.ocenit_detal(novyj, m)[0] if zr is not None else None
        r['ton_posle'] = ton_ostrova(novyj, m)[0]
    return novyj, r['deistvie'] == 'ispravleno'


def obrabotat(pasport_path, glb_in, nid, W, glb_out, cap, protokol_out, pravit=True):
    sys.path.insert(0, os.environ.get('TKAN_KOD', '/mnt/a2/n41k/n60'))
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'p67_tkan'))      # один источник — в репо (Z4308)
    from n60_glb_zamena import Glb
    from PIL import Image
    import tkan_ne_na_metall as T
    P = chitat_pasport(pasport_path)
    a = T.atlas(glb_in)
    h, w = a.shape[:2]
    geo, det, zam = T.geometriya_i_detali(W, nid)
    masks_pack = cover = None
    if geo is not None:
        UV, F = geo
        masks_pack, cover = T.maski_detalej(UV[F] * np.array([w, h]), det, (h, w))
    else:                                    # товар без пака: вся поверхность = «остаток»
        _, own, _, _ = Z.maski_modeli(glb_in, nid, W)
        if own:
            masks_pack, cover = {'': own['obivka']}, np.ones((h, w), np.uint8)
    novyj = a.copy()
    trogali = False
    for part in P['parts']:
        r = {'material': part.get('material'), 'klass': klass(part.get('material'))}
        part['p21'] = r
        m = maska_detali(part, geo, det, (h, w), masks_pack, cover)
        if not dostatochno(m):
            r['deistvie'] = 'net_maski' if m is None else 'malo_pikselej'
            continue
        if eto_ostatok(part) and not part.get('pack_ids'):
            # «остаток» = вся поверхность вне деталей пака: дерево, металл, ткань вперемешку, геометрией не доказано → зоны по цвету, ТОЛЬКО измерение
            # (правка — когда p7 даст маску обивки или uverennost=yavno)
            r['zony'] = {}
            for zn, zm in Z.zony(novyj, m).items():
                tj, _ = ton_ostrova(novyj, zm)
                zr = Z.ocenit_detal(novyj, zm)[0] if part.get('texture_required') else None
                r['zony'][zn] = {'ton_do': tj, 'zerno_do': zr}
            if part.get('uverennost') == 'yavno' and r['klass'] == 'pravit' and pravit:
                r['prichina'] = 'остаток помечен «yavno»: правка по зонам не реализована, только измерение'
            else:
                r['prichina'] = 'остаток без доказательства геометрией: обивка вперемешку с деревом и металлом, нужна маска обивки (p7) — только измерение'
            r['deistvie'] = 'izmereno_ne_dokazano'
            continue
        novyj, tr = edinica(novyj, m, part, r, pravit)
        trogali = trogali or tr
    itog = {'glb_in_sha16': Z.sha16(glb_in), 'vers_koda': hashlib.sha256(open(os.path.abspath(__file__), 'rb').read()).hexdigest()[:16], 'zerno_vers': Z.VERS}
    if trogali:
        g = Glb(open(glb_in, 'rb').read())
        q, avif, _ = g.fit(Image.fromarray(novyj), cap, q_from=70, q_to=22, step=2)
        data = g.build(avif)
        open(glb_out, 'wb').write(data)
        itog.update(glb_out_sha16=Z.sha16(glb_out), bajt=len(data), q=q)
    P['p21_itog'] = itog
    json.dump(P, open(protokol_out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=float)
    return P


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--parts', required=True)
    ap.add_argument('--glb', required=True)
    ap.add_argument('--id', required=True)
    ap.add_argument('--w', default='/mnt/a2/n41k/n60')
    ap.add_argument('--out', required=True, help='новый GLB (пишется только если что-то исправлено)')
    ap.add_argument('--cap', type=int, required=True)
    ap.add_argument('--protokol', required=True)
    ap.add_argument('--tolko-izmerit', action='store_true')
    a = ap.parse_args()
    P = obrabotat(a.parts, a.glb, a.id, a.w, a.out, a.cap, a.protokol, pravit=not a.tolko_izmerit)
    for p in P['parts']:
        r = p.get('p21', {})
        print(p.get('part_id'), r.get('material'), r.get('deistvie'), 'ton', (r.get('ton_do') or {}).get('status'), '→', (r.get('ton_posle') or {}).get('status'), 'zerno', (r.get('zerno_do') or {}).get('status'), '→', (r.get('zerno_posle') or {}).get('status'))
    print(P['p21_itog'])


if __name__ == '__main__':
    main()
