#!/usr/bin/env python3
"""tkan_ne_na_metall.py — Z2304 (p21, 31.12.2026): автопроверка «новая ткань не легла на металл, дерево и однотон».
Вопрос владельца TG 1550 (ножки n28). План v2 №2. Код в копии: живые konveyer_po_id.py, faktura_*.py, a13_foto_tkan_r6.py, fabric_rules.json, gotovo-1230 не меняются; ID товаров в коде нет.

Что делает: по КАЖДОЙ детали модели сравнивает текстуру (картинку baseColor) прежней и новой модели; тексели детали считаются «изменёнными», если сглаженное отличие
цвета (ΔE по Lab, после размытия σ=1 px) больше DE_IZM. Деталь класса metall / derevo или с решением odnoton, у которой изменено больше DOLYA_MAX (1 %) её текселей, — FAIL с именем детали.
Состав деталей: пак a7 (detali.json) — грани → центроиды к pack-b (как faktura_inplace_derevo.py), либо, если pack-b нет, номер грани = номер грани модели (так же, как там, пометка в отчёте);
для модели без пака (a7) — UNKNOWN «нет пака»: честно, не «чисто». Класс детали — из f5-vybor-v3.tsv (колонки id, chast, tip_klass, istochnik, …); id детали пака вида d0.1 ищется в f5 как d0.1, потом d0.
Тексели, куда попадают грани РАЗНЫХ деталей (общие места атласа), не оценивают ни одну из них. Деталь, у которой своих текселей меньше MIN_TEKSELEJ, — UNKNOWN (мало данных).

Источник один — этот файл в репо (Z4308, перенесён из /mnt/a2/n41k/n60/p21-tkan без изменения логики; менялись только пути поиска n60_glb_zamena).
Запуск (на cpu1):
  python3 -I tools/assets/p67_tkan/tkan_ne_na_metall.py --spisok список.tsv --f5 f5-vybor-v3.tsv --w /mnt/a2/n41k/n60 --out tkan-ne-na-metall.tsv [--json подробно.json]
  список.tsv — колонки: id (n17), bylo (прежняя GLB), novaya (новая GLB), istochnik (подпись: страница / paket-tkan …)
Вывод: строка на модель (tsv) + «из N моделей с новой тканью чистых M, FAIL K, UNKNOWN U». Код возврата: 0 все чистые, 1 есть FAIL, 3 нет FAIL, но есть UNKNOWN, 2 неверный вызов."""
import argparse
import csv
import hashlib
import io
import json
import os
import sys
import time

import cv2
import numpy as np
from PIL import Image

VERS = hashlib.sha256(open(os.path.abspath(__file__), 'rb').read()).hexdigest()[:16]
ASSETS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # tools/assets: там n60_glb_zamena.py (Glb, chitat_geometriyu)


def _kod():
    """папка с n60_glb_zamena.py: TKAN_KOD (на cpu1 бывает старая копия) или tools/assets репозитория"""
    return os.environ.get('TKAN_KOD') or ASSETS


# ── пороги: рабочие, старт; в правилах проекта их нет, под результат не менять ──
DE_IZM = 3.0            # ΔE (Lab, Евклид) сглаженной разности текселя, выше — «изменён» (шум повторного сжатия AVIF — ниже)
DOLYA_MAX = 0.01        # доля изменённых текселей детали запрещённого класса, выше — FAIL
MIN_TEKSELEJ = 200      # меньше своих текселей — UNKNOWN
SIGMA = 1.0
ZAPRET_KLASS = ('metall', 'derevo')
ZAPRET_VID = ('odnoton',)
SHAPKA = ['id', 'istochnik', 'status', 'fail_detali', 'maks_dolya_zapret', 'ostatok_izm', 'detalej_zapret_proverenno', 'detalej_unknown', 'bylo_sha16', 'novaya_sha16', 'primechanie', 'vers_koda', 'vremya']


# ───────────────────────── чистые функции (тестируются на синтетике) ─────────────────────────
def lab_img(rgb):
    """RGB uint8 (H,W,3) → Lab float32 (OpenCV, шкала L 0..100, a/b со сдвигом 128 снят)"""
    x = cv2.cvtColor(rgb.astype(np.float32) / 255.0, cv2.COLOR_RGB2Lab)
    return x


def izmennye(rgb0, rgb1, de=DE_IZM, sigma=SIGMA):
    """булева карта: сглаженное ΔE между картинками > de. Размеры должны совпасть."""
    if rgb0.shape != rgb1.shape:
        raise ValueError('картинки разного размера %s и %s' % (rgb0.shape, rgb1.shape))
    d = lab_img(rgb0) - lab_img(rgb1)
    if sigma > 0:
        d = cv2.GaussianBlur(d, (0, 0), sigma)
    return np.sqrt((d ** 2).sum(-1)) > de


def maski_detalej(uvpx, det_of_face, shape):
    """uvpx (nf,3,2) пиксели атласа; det_of_face (nf,) id детали («» — не относится ни к какой). → ({id: bool-маска}, карта числа разных деталей на тексель)"""
    h, w = shape
    masks, cover = {}, np.zeros((h, w), np.uint8)
    for did in sorted(set(det_of_face.tolist())):
        sel = np.nonzero(det_of_face == did)[0]
        m = np.zeros((h, w), np.uint8)
        pts = np.round(uvpx[sel]).astype(np.int32)
        cv2.fillPoly(m, list(pts), 1)
        masks[did] = m.astype(bool)
        cover += m
    return masks, cover


def klass_detali(did, f5):
    """f5: {id части: (klass, vid)}; d0.1 → d0.1, потом d0; нет → None"""
    if did in f5:
        return f5[did]
    base = did.split('.')[0]
    return f5.get(base)


def zapret(kv):
    return kv is not None and (kv[0] in ZAPRET_KLASS or kv[1] in ZAPRET_VID)


def ocenit(izm, masks, cover, f5, dolya_max=DOLYA_MAX, min_t=MIN_TEKSELEJ, izm_kontrol=None):
    """→ строки по деталям. Строка: id, klass, vid, tekselej_svoih, izm_dolya (сырая), kontrol_dolya (шум пересжатия), izm_chistaya (сырая − шум, ≥0), status(FAIL|ok|malo|UNKNOWN|ne_zapret).
    izm_kontrol — та же карта для «прежняя картинка, пропущенная через то же сжатие AVIF»: доля шума вычитается; нет контроля — шум считается 0 (строже)."""
    rows = []
    for did, m in masks.items():
        if did == '':
            continue
        own = m & (cover == 1)
        n = int(own.sum())
        kv = klass_detali(did, f5)
        dol = float((izm & own).sum()) / n if n else None
        kdol = (float((izm_kontrol & own).sum()) / n if n else None) if izm_kontrol is not None else 0.0
        chist = None if dol is None else max(0.0, dol - kdol)
        if not zapret(kv):
            st = 'ne_zapret' if kv is not None else 'UNKNOWN'      # класс детали неизвестен — не «можно»
        elif n < min_t:
            st = 'malo'      # мелочь без своих текселей: пропущена с пометкой, модель не блокирует
        else:
            st = 'FAIL' if chist > dolya_max else 'ok'
        rows.append({'id': did, 'klass': kv[0] if kv else None, 'vid': kv[1] if kv else None, 'tekselej_svoih': n, 'izm_dolya': dol, 'kontrol_dolya': kdol, 'izm_chistaya': chist, 'status': st})
    return rows


def kontrol_shuma(path_bylo, cap, q_from=56, step=2):
    """прежняя картинка → то же сжатие AVIF до потолка cap байт (как при нанесении) → RGB; по ней считается шум пересжатия"""
    sys.path.insert(0, _kod())
    from n60_glb_zamena import Glb
    g = Glb(open(path_bylo, 'rb').read())
    q, avif, _ = g.fit(g.image(), cap, q_from=q_from, q_to=22, step=step)
    return np.array(Image.open(io.BytesIO(avif)).convert('RGB')), q


def itog_modeli(rows):
    fail = [r for r in rows if r['status'] == 'FAIL']
    unk = [r for r in rows if r['status'] == 'UNKNOWN']
    prov = [r for r in rows if r['status'] in ('ok', 'FAIL')]
    if fail:
        return 'FAIL'
    if not prov or unk:
        return 'UNKNOWN'      # нет проверенных запретных деталей или есть деталь с неизвестным классом — это не «чисто»
    return 'chisto'


# ───────────────────────── GLB, пак, геометрия (cpu1) ─────────────────────────
def sha16(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()[:16]


def sha16_bezopasno(p):
    try:
        return sha16(p)
    except OSError:
        return 'нет файла'


def atlas(path):
    """основная картинка (bufferView 0, как в Glb) → RGB uint8"""
    sys.path.insert(0, _kod())
    from n60_glb_zamena import Glb
    return np.array(Glb(open(path, 'rb').read()).image())


def chitat_f5(path, nid):
    """{id части: (klass, vid)} для товара; ВСЯ — одна запись"""
    out = {}
    with open(path, encoding='utf-8') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            if r.get('id') == nid:
                out[r['chast']] = (r.get('tip_klass'), r.get('istochnik'))
    return out


def geometriya_i_detali(W, nid):
    """→ (uvpx (nf,3,2), det_of_face (nf,), zametka) или (None, None, причина)"""
    sys.path.insert(0, _kod())
    from n60_glb_zamena import chitat_geometriyu
    n = int(nid[1:])
    pj = '%s/a7/pack-n%d/detali.json' % (W, n)
    if not os.path.exists(pj):
        return None, None, 'нет пака деталей a7'
    dj = json.load(open(pj, encoding='utf-8'))
    if not dj.get('detali'):
        return None, None, 'пак деталей пуст'
    D = '%s/dekod/%s' % (W, nid)
    meta = json.load(open(D + '/meta.json'))
    P, UV, F = chitat_geometriyu(D, meta)
    tt = _tt(W, nid)
    UV = UV * np.array(tt.get('scale', [1, 1])) + np.array(tt.get('offset', [0, 0]))
    zam = ''
    pb = '%s/pack-b/%s/model.glb' % (W, nid)
    if len(F) != dj['granej_modeli']:
        return None, None, 'граней модели %d, в паке %d' % (len(F), dj['granej_modeli'])
    if os.path.exists(pb):
        import trimesh
        from scipy.spatial import cKDTree
        sc = trimesh.load(pb, force='scene', process=False)
        mesh = list(sc.geometry.values())[0]
        Cp = np.asarray(mesh.triangles).mean(1)
        dist, near = cKDTree(Cp).query(P[F].mean(1))
        zam = 'грани по центроидам к pack-b, p99 %.2f мм' % (float(np.percentile(dist, 99)) * 1000)
    else:
        near = np.arange(len(F))
        zam = 'ДОПУЩЕНИЕ: pack-b нет, номер грани пака = номер грани модели'
    of_pack = {}
    for d in dj['detali']:
        for lst in d['grani'].values():
            for f in lst:
                of_pack[f] = d['id']
    det = np.array([of_pack.get(int(f), '') for f in near], dtype=object)
    return (UV, F), det, zam


def _tt(W, nid):
    sys.path.insert(0, _kod())
    from n60_glb_zamena import Glb
    g = Glb(open('%s/bylo/%s.glb' % (W, nid), 'rb').read())
    return g.js['materials'][0]['pbrMetallicRoughness']['baseColorTexture'].get('extensions', {}).get('KHR_texture_transform', {})


def proverit_model(W, nid, bylo, novaya, f5path):
    a0, a1 = atlas(bylo), atlas(novaya)
    if a0.shape != a1.shape:
        return {'status': 'UNKNOWN', 'primechanie': 'размер картинки разный %s и %s' % (a0.shape, a1.shape), 'rows': []}
    f5 = chitat_f5(f5path, nid)
    g, det, zam = geometriya_i_detali(W, nid)
    izm = izmennye(a0, a1)
    if g is None:
        return {'status': 'UNKNOWN', 'primechanie': zam, 'rows': [], 'izm_vsego': float(izm.mean())}
    UV, F = g
    h, w = a0.shape[:2]
    uvpx = UV[F] * np.array([w, h])
    masks, cover = maski_detalej(uvpx, det, (h, w))
    kon, qk = kontrol_shuma(bylo, os.path.getsize(bylo))      # потолок = размер прежнего файла, как при нанесении
    izk = izmennye(a0, kon)
    rows = ocenit(izm, masks, cover, f5, izm_kontrol=izk)
    # обивка = грани, не вошедшие ни в одну деталь пака («» — остаток): здесь ткань и должна быть; доля нужна, чтобы видеть, что проверка вообще «видит» изменение
    ost_dol = None
    om = masks.get('')
    if om is not None:
        own = om & (cover == 1)
        if own.sum():
            ost_dol = max(0.0, float((izm & own).sum()) / float(own.sum()) - float((izk & own).sum()) / float(own.sum()))
    return {'status': itog_modeli(rows), 'primechanie': zam + ' · шум: AVIF q%d' % qk, 'rows': rows, 'ostatok_izm': ost_dol, 'izm_vsego': float(izm.mean()), 'shum_vsego': float(izk.mean())}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('--spisok', required=True)
    ap.add_argument('--f5', required=True)
    ap.add_argument('--w', default='/mnt/a2/n41k/n60')
    ap.add_argument('--out', required=True)
    ap.add_argument('--json')
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    items = list(csv.DictReader(open(a.spisok, encoding='utf-8'), delimiter='\t'))
    res, tab = {}, []
    for it in items:
        nid = it['id']
        try:
            r = proverit_model(a.w, nid, it['bylo'], it['novaya'], a.f5)
        except Exception as e:      # любая ошибка = UNKNOWN с причиной, не «чисто»
            r = {'status': 'UNKNOWN', 'primechanie': 'ошибка: %s: %s' % (type(e).__name__, e), 'rows': []}
        zr = [x for x in r['rows'] if x['status'] in ('ok', 'FAIL')]
        fl = [x for x in r['rows'] if x['status'] == 'FAIL']
        ur = [x for x in r['rows'] if x['status'] == 'UNKNOWN']
        res[nid + '|' + it.get('istochnik', '')] = r
        tab.append({'id': nid, 'istochnik': it.get('istochnik', ''), 'status': r['status'],
                    'fail_detali': ','.join('%s(%.1f%%)' % (x['id'], 100 * x['izm_chistaya']) for x in fl),
                    'maks_dolya_zapret': '%.4f' % max([x['izm_chistaya'] for x in zr] or [0]) if zr else '-',
                    'ostatok_izm': '-' if r.get('ostatok_izm') is None else '%.3f' % r['ostatok_izm'],
                    'detalej_zapret_proverenno': len(zr), 'detalej_unknown': len(ur),
                    'bylo_sha16': sha16_bezopasno(it['bylo']), 'novaya_sha16': sha16_bezopasno(it['novaya']),
                    'primechanie': r.get('primechanie', ''), 'vers_koda': VERS, 'vremya': time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime())})
    with open(a.out, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, SHAPKA, delimiter='\t')
        w.writeheader()
        w.writerows(tab)
    if a.json:
        json.dump(res, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    n = len(tab)
    ch = sum(t['status'] == 'chisto' for t in tab)
    fl = sum(t['status'] == 'FAIL' for t in tab)
    un = sum(t['status'] == 'UNKNOWN' for t in tab)
    print('из %d моделей с новой тканью чистых %d, FAIL %d, UNKNOWN %d' % (n, ch, fl, un))
    for t in tab:
        print(t['id'], t['istochnik'], t['status'], t['fail_detali'], t['primechanie'])
    return 1 if fl else (3 if un else 0)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
