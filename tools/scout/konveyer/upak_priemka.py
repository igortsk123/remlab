#!/usr/bin/env python3
"""Z167-n8 · АВТОПРИЁМКА упаковки «как несжатый» (совет Astra, otvet-szhatie §3). Наш код, процессор (кадры — Chromium+swiftshader на cpu1, это МЕРКА, не показ). Платного нет.

Эталон — `syroj.glb` (краска 1.1 после формы). Варианты — `szhatyj-<цель>k.glb` из `upak_kak_nesz.py`. Камеры, масштаб, свет, экспозиция одни у всех (камеру берёт эталон, `render_merka.mjs`).
Кадры 1024²: 8 ракурсов по кругу (каждые 45°), вид сверху и 2 крупных плана (кадр 2048², окно 1024²) на «проблемных местах» — там, где СТАРОЕ сжатие (`szhatyj.glb`) дальше всего от эталона
(нет старого — места по самому худшему кадру варианта). Пороги на КАЖДОМ кадре (стартовые, калибруются по замечаниям владельца; `PORO`):
  SSIM внутри силуэта ≥ 0,985 · медиана ΔE2000 ≤ 1,0 · P95 ≤ 3,0 · IoU силуэтов ≥ 0,995 · новое светлое/тёмное пятно (связная область |ΔL*| > 5 после размытия σ=2 px) ≤ 0,10 % предмета.
Фон исключён, внешний контур отступлен на 3 px, внутренние швы остаются. Любой кадр красный — вариант не прошёл; из прошедших — самый лёгкий по байтам; нет прошедшего — «не принимать».
Не измерено ≠ прошло (Z167-n32, урок 923): мерка None/NaN (SSIM у предмета тоньше окна, цвет у предмета тоньше отступа) — кадр `review` с причиной «не измерено: <мерка>», вариант не выбирается;
нет ни одного ok, но есть review — `vybor.status = review`. Тонкие детали (IoU маски) — отдельной строкой `tonkie_detali` у кадра и варианта.
Свет — страницы (нейтральный); режим «чистое альбедо» в просмотрщике не снять (нет безсветного режима) — отдельно меряется атлас (ΔE2000 JPEG ↔ PNG по пикселям атласа, `atlas`).
Результат — `merki.json` рядом с вариантами. Бракует человек; мерка только подсказывает.

  python3 upak_priemka.py <syroj.glb> <папка_novoe> [--staroe szhatyj.glb] [--rab папка_кадров]"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (HERE, os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

PORO = dict(ssim=0.985, de_med=1.0, de_p95=3.0, iou=0.995, pyatno=0.001, dl_pyatna=5.0, sigma=2.0, otstup=3, okno_goryachee=96)
VIDY = [dict(name=f'a{a:03d}', theta=a, phi=75) for a in range(0, 360, 45)] + [dict(name='sverhu', theta=0, phi=8)]
KRUPNO = 2048          # кадр крупного плана
OKNO = 1024            # окно крупного плана (px на кадре 2048²)
JS = os.path.join(HERE, 'render_merka.mjs')


# ── цвет ───────────────────────────────────────────────────────────────────────────────────────────────
def rgb_lab(rgb: np.ndarray) -> np.ndarray:
    from color_fidelity import rgb_to_lab
    return rgb_to_lab(rgb.astype(np.uint8)).astype(np.float64)


def ciede2000(l1: np.ndarray, l2: np.ndarray) -> np.ndarray:
    """ΔE2000 (Sharma 2005), массивы (...,3) Lab."""
    L1, a1, b1 = l1[..., 0], l1[..., 1], l1[..., 2]
    L2, a2, b2 = l2[..., 0], l2[..., 1], l2[..., 2]
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cb = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25.0 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp, dCp = L2 - L1, C2p - C1p
    dh = h2p - h1p
    dh = np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh))
    dh = np.where(C1p * C2p == 0, 0, dh)
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh) / 2)
    Lb, Cpb = (L1 + L2) / 2, (C1p + C2p) / 2
    hs = h1p + h2p
    hb = np.where(np.abs(h1p - h2p) <= 180, hs / 2, np.where(hs < 360, (hs + 360) / 2, (hs - 360) / 2))
    hb = np.where(C1p * C2p == 0, hs, hb)
    T = 1 - 0.17 * np.cos(np.radians(hb - 30)) + 0.24 * np.cos(np.radians(2 * hb)) + 0.32 * np.cos(np.radians(3 * hb + 6)) - 0.20 * np.cos(np.radians(4 * hb - 63))
    dth = 30 * np.exp(-(((hb - 275) / 25) ** 2))
    Rc = 2 * np.sqrt(Cpb ** 7 / (Cpb ** 7 + 25.0 ** 7))
    Sl = 1 + 0.015 * (Lb - 50) ** 2 / np.sqrt(20 + (Lb - 50) ** 2)
    Sc, Sh = 1 + 0.045 * Cpb, 1 + 0.015 * Cpb * T
    Rt = -np.sin(np.radians(2 * dth)) * Rc
    return np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


# ── мерка одной пары кадров ────────────────────────────────────────────────────────────────────────────
def najbolshee_pyatno(maska: np.ndarray) -> int:
    from scipy.ndimage import label
    if not maska.any():
        return 0
    lab, n = label(maska)
    return int(np.bincount(lab.ravel())[1:].max())


def merka_pary(ref_rgba: np.ndarray, cand_rgba: np.ndarray, P: dict | None = None) -> dict:
    """Две RGBA-картинки одного размера → числа и «прошёл» по порогам P. Предмет — alpha > 250 (общая часть, контур отступлен), IoU — по alpha > 127."""
    from PIL import Image
    from scipy.ndimage import binary_erosion, gaussian_filter

    import shag_upak as SU
    P = {**PORO, **(P or {})}
    ar, ac = ref_rgba[..., 3], cand_rgba[..., 3]
    ur, uc = ar > 127, ac > 127
    iou = float((ur & uc).sum() / max((ur | uc).sum(), 1))
    obshch = (ar > 250) & (ac > 250)
    vn = binary_erosion(obshch, iterations=int(P['otstup']))
    r = dict(iou=round(iou, 5), pikselej=int(vn.sum()))
    r['tonkie_detali'] = dict(iou_maski=round(iou, 5), porog=P['iou'], status=STATUS_OK if iou >= P['iou'] else STATUS_NE)   # отдельной строкой: тонкое (ножки, проволока) видит только маска
    if (ur | uc).sum() < 100:
        r.update(status=STATUS_NE, prochla=False, plohie=['net_predmeta'], ne_izmereno=[], prichiny=['предмет в кадре не найден'], prichina='предмет в кадре не найден')
        return r
    r.update(de_med=None, de_p95=None, de_max=None, ssim=None, svetloe_pyatno=None, temnoe_pyatno=None)
    if vn.sum() >= 100:                     # меньше — предмет тоньше отступа: цвет и пятна не мерить, «не измерено», не «прошло»
        lr, lc = rgb_lab(ref_rgba[..., :3]), rgb_lab(cand_rgba[..., :3])
        de = ciede2000(lr[vn], lc[vn])
        r['de_med'], r['de_p95'], r['de_max'] = round(float(np.median(de)), 3), round(float(np.percentile(de, 95)), 3), round(float(de.max()), 2)
        r['ssim'] = SU.ssim_vnutri(Image.fromarray(ref_rgba), Image.fromarray(cand_rgba))
        dl = gaussian_filter(lc[..., 0], P['sigma']) - gaussian_filter(lr[..., 0], P['sigma'])
        predmet = float(max(ur.sum(), 1))
        r['svetloe_pyatno'] = round(najbolshee_pyatno((dl > P['dl_pyatna']) & vn) / predmet, 5)
        r['temnoe_pyatno'] = round(najbolshee_pyatno((dl < -P['dl_pyatna']) & vn) / predmet, 5)
    r.update(ocenit({**r, 'iou': iou}, P))
    r['prichina'] = '; '.join(r['prichiny'])
    return r


STATUS_OK, STATUS_REVIEW, STATUS_NE = 'ok', 'review', 'ne_proshla'


def izmereno(x) -> bool:
    """Мерка есть: конечное число (не None, не NaN, не inf)."""
    try:
        return x is not None and bool(np.isfinite(float(x)))
    except (TypeError, ValueError):
        return False


def ocenit(zn: dict, P: dict | None = None) -> dict:
    """{мерка: значение} → {status ok|review|ne_proshla, prochla, plohie, ne_izmereno, prichiny}. Не измерено ≠ прошло (урок 923, находка Astra n32):
    None/NaN по ЛЮБОЙ мерке — review с причиной «не измерено: <мерка>»; нарушен порог — ne_proshla (главнее review). prochla — только ok."""
    P = {**PORO, **(P or {})}
    usl = {'iou': lambda x: x >= P['iou'], 'de_med': lambda x: x <= P['de_med'], 'de_p95': lambda x: x <= P['de_p95'], 'ssim': lambda x: x >= P['ssim'],
           'svetloe_pyatno': lambda x: x <= P['pyatno'], 'temnoe_pyatno': lambda x: x <= P['pyatno']}
    ne_izm = [k for k in usl if not izmereno(zn.get(k))]
    plohie = [k for k, f in usl.items() if k not in ne_izm and not f(float(zn[k]))]
    status = STATUS_NE if plohie else (STATUS_REVIEW if ne_izm else STATUS_OK)
    return dict(status=status, prochla=status == STATUS_OK, plohie=plohie, ne_izmereno=ne_izm,
                prichiny=[f'не прошло: {k}' for k in plohie] + [f'не измерено: {k}' for k in ne_izm])


def status_varianta(kadry: dict) -> str:
    """Статусы кадров → статус варианта: любой красный — ne_proshla; иначе любой «не измерено» — review; все ok — ok."""
    st = {c.get('status', STATUS_OK if c.get('prochla') else STATUS_NE) for c in kadry.values()}
    return STATUS_NE if STATUS_NE in st or not kadry else (STATUS_REVIEW if STATUS_REVIEW in st else STATUS_OK)


def vybrat(varianty: dict) -> dict:
    """{метка: {bajt, vse_kadry_prochli}} → {'vybran': метка самого лёгкого прошедшего | None, 'status': proshla|ne_proshla}. Равные байты — меньше граней (меньшая метка по числу)."""
    proshli = [(v['bajt'], int(''.join(c for c in k if c.isdigit()) or 0), k) for k, v in varianty.items() if v.get('vse_kadry_prochli')]
    na_review = sorted(k for k, v in varianty.items() if v.get('status') == STATUS_REVIEW)
    dop = {'na_review': na_review} if na_review else {}
    if not proshli:
        return {'vybran': None, 'status': STATUS_REVIEW if na_review else 'ne_proshla', **dop}
    return {'vybran': min(proshli)[2], 'status': 'proshla', **dop}


def goryachee(ref_rgba: np.ndarray, old_rgba: np.ndarray, P: dict | None = None):
    """Центр окна, где СТАРОЕ сжатие дальше всего от эталона (средний ΔE2000 в окне `okno_goryachee`); → (cy, cx, оценка)."""
    from scipy.ndimage import uniform_filter
    P = {**PORO, **(P or {})}
    m = (ref_rgba[..., 3] > 250) & (old_rgba[..., 3] > 250)
    de = np.zeros(m.shape)
    de[m] = ciede2000(rgb_lab(ref_rgba[..., :3])[m], rgb_lab(old_rgba[..., :3])[m])
    w = int(P['okno_goryachee'])
    sm = uniform_filter(de, w) * (uniform_filter(m.astype(float), w) > 0.6)
    cy, cx = np.unravel_index(int(np.argmax(sm)), sm.shape)
    return int(cy), int(cx), float(sm[cy, cx])


def okno(cy: int, cx: int, razmer: int, okno_px: int = OKNO) -> tuple:
    """Окно okno_px² вокруг (cy,cx) на кадре razmer², целиком внутри кадра → (y0,y1,x0,x1)."""
    y0 = int(min(max(cy - okno_px // 2, 0), razmer - okno_px))
    x0 = int(min(max(cx - okno_px // 2, 0), razmer - okno_px))
    return y0, y0 + okno_px, x0, x0 + okno_px


# ── съёмка ─────────────────────────────────────────────────────────────────────────────────────────────
def snyat(rab: str, modeli: dict, vidy: list, ref: str = 'ref', timeout: int = 3000) -> dict:
    """modeli {тег: путь glb} → кадры в rab/kadry. Файлы подкладываются ссылками в rab/rd (модели не копируются)."""
    rd = os.path.join(rab, 'rd')
    os.makedirs(rd, exist_ok=True)
    mv = os.environ.get('MODEL_VIEWER_JS', '/home/remlab/repo/public/vendor/model-viewer.min.js')
    if not os.path.exists(os.path.join(rd, 'model-viewer.min.js')):
        os.symlink(mv, os.path.join(rd, 'model-viewer.min.js'))
    files = {}
    for t, p in modeli.items():
        ln = os.path.join(rd, f'{t}.glb')
        if os.path.lexists(ln):
            os.unlink(ln)
        os.symlink(os.path.abspath(p), ln)
        files[t] = f'{t}.glb'
    kad = os.path.join(rab, 'kadry')
    spec = dict(dir=rd, out=kad, ref=ref, models=files, views=vidy, fov=25)
    sp = os.path.join(rab, f'spec-{len(vidy)}-{vidy[0]["name"]}.json')
    with open(sp, 'w', encoding='utf-8') as f:
        json.dump(spec, f)
    p = subprocess.run(['node', JS, sp], capture_output=True, text=True, timeout=timeout)
    with open(os.path.join(kad, 'render.json'), encoding='utf-8') as f:
        info = json.load(f)
    info['rc'] = p.returncode
    return info


def kadr(rab: str, tag: str, name: str) -> np.ndarray:
    from PIL import Image
    return np.asarray(Image.open(os.path.join(rab, 'kadry', f'{tag}__{name}.png')).convert('RGBA'))


def priemka(syroj: str, papka: str, staroe: str | None = None, rab: str | None = None, P: dict | None = None) -> dict:
    """Все варианты `szhatyj-*k.glb` папки против syroj. → словарь (пишется в papka/merki.json)."""
    from PIL import Image
    papka = os.path.abspath(papka)
    rab = os.path.abspath(rab or os.path.join(papka, 'rab'))
    os.makedirs(rab, exist_ok=True)
    kand = {f[len('szhatyj-'):-len('.glb')]: os.path.join(papka, f) for f in sorted(os.listdir(papka)) if f.startswith('szhatyj-') and f.endswith('.glb')}
    modeli = {'ref': syroj, **{('k' + k): p for k, p in kand.items()}}
    if staroe:
        modeli['staroe'] = staroe
    info = snyat(rab, modeli, VIDY)
    res = dict(syroj=os.path.abspath(syroj), porogi=None, kamera=info.get('kamera'), oshibki_s_emki=info.get('oshibki'), varianty={})
    res['porogi'] = {**PORO, **(P or {})}
    ref_k = {v['name']: kadr(rab, 'ref', v['name']) for v in VIDY}
    # проблемные места: где старое сжатие дальше всего от эталона (или, нет старого, — где хуже всего первый вариант)
    donor = 'staroe' if staroe else ('k' + next(iter(kand)))
    gor = sorted(((goryachee(ref_k[v['name']], kadr(rab, donor, v['name']), P), v) for v in VIDY), key=lambda t: -t[0][2])
    mesta = []
    for (cy, cx, sc), v in gor:
        if len(mesta) == 2:
            break
        if any(m['vid']['name'] == v['name'] and np.hypot(m['cy'] - cy, m['cx'] - cx) < 300 for m in mesta):
            continue
        mesta.append(dict(vid=v, cy=cy, cx=cx, ocenka=round(sc, 2)))
    krup = []
    for i, m in enumerate(mesta):
        nm = f'krupno{i + 1}'
        krup.append(dict(name=nm, theta=m['vid']['theta'], phi=m['vid']['phi'], size=KRUPNO))
        m['okno_na_2048'] = okno(m['cy'] * 2, m['cx'] * 2, KRUPNO)
    if krup:
        snyat(rab, modeli, krup)
    res['mesta'] = [dict(vid=m['vid']['name'], cy=m['cy'], cx=m['cx'], ocenka_de_starogo=m['ocenka'], okno=m['okno_na_2048']) for m in mesta]
    for k, p in kand.items():
        tag = 'k' + k
        kadry = {}
        for v in VIDY:
            kadry[v['name']] = merka_pary(ref_k[v['name']], kadr(rab, tag, v['name']), P)
        for i, m in enumerate(mesta):
            nm = f'krupno{i + 1}'
            y0, y1, x0, x1 = m['okno_na_2048']
            a, b = kadr(rab, 'ref', nm)[y0:y1, x0:x1], kadr(rab, tag, nm)[y0:y1, x0:x1]
            kadry[nm] = merka_pary(a, b, P)
            lenta = np.concatenate([a[..., :3], b[..., :3]], 1)
            Image.fromarray(lenta).save(os.path.join(papka, f'krupno{i + 1}-{k}.png'))
        st = status_varianta(kadry)
        plohie = sorted({(n, x) for n, c in kadry.items() for x in c.get('plohie', ['net_predmeta'] if not c['prochla'] else [])})
        ne_izm = sorted({(n, x) for n, c in kadry.items() for x in c.get('ne_izmereno', [])})
        tonk = {n: c['tonkie_detali'] for n, c in kadry.items() if 'tonkie_detali' in c}
        res['varianty'][k] = dict(put=p, bajt=os.path.getsize(p), status=st, vse_kadry_prochli=st == STATUS_OK, plohie_kadry=[f'{n}:{x}' for n, x in plohie],
                                  ne_izmereno_kadry=[f'{n}:{x}' for n, x in ne_izm], prichiny=sorted({f'не измерено: {x}' for _, x in ne_izm}),
                                  tonkie_detali=dict(iou_maski_min=min((t['iou_maski'] for t in tonk.values()), default=None),
                                                     kadry_nizhe_poroga=sorted(n for n, t in tonk.items() if t['status'] != STATUS_OK)), kadry=kadry)
    if staroe:
        res['staroe_dlya_sravneniya'] = {v['name']: merka_pary(ref_k[v['name']], kadr(rab, 'staroe', v['name']), P) for v in VIDY}
    res.update(vybor=vybrat(res['varianty']))
    with open(os.path.join(papka, 'merki.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o))
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('syroj')
    ap.add_argument('papka')
    ap.add_argument('--staroe', default=None)
    ap.add_argument('--rab', default=None)
    a = ap.parse_args(argv)
    r = priemka(a.syroj, a.papka, a.staroe, a.rab)
    for k, v in r['varianty'].items():
        print(k, {STATUS_OK: 'прошёл', STATUS_REVIEW: 'НА ПРОВЕРКУ (не измерено)'}.get(v['status'], 'НЕ прошёл'), v['bajt'], v['plohie_kadry'][:6], v['ne_izmereno_kadry'][:6])
        print(f"  тонкие детали (IoU маски): min {v['tonkie_detali']['iou_maski_min']} · ниже порога: {v['tonkie_detali']['kadry_nizhe_poroga'] or 'нет'}")
    print('выбран:', r['vybor'])
    return 0 if r['vybor']['status'] == 'proshla' else 1


if __name__ == '__main__':
    sys.exit(main())
