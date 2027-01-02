#!/usr/bin/env python3
"""Контрольные ухудшения для зрячего судьи (Z4452, Астра №14: «ошибочные подмены на контрольных ухудшениях — 0»; судья — Z4408, тот же формат ответа).

ЗАЧЕМ. Чтобы знать, что судья не пропустит плохое: берём 5 наших моделей и портим каждую двумя способами (10 копий): пятна на задней стенке (как у моделей с новыми пятнами сзади после правки цвета),
сдвиг цвета стороны на ΔE00 8, полосы на ткани, снятая фактура дерева. Порча — кодом, воспроизводимо (seed из id копии), с описанием «что испорчено, где».
Судья обязан про КАЖДУЮ копию ответить «хуже» и «не подменять» в обоих вызовах (`proverit_otvety`); иначе он не годен к автоподмене.

КАК. Вход — GLB страницы (картинка-лист внутри, геометрия meshopt не трогается; замена листа — `n60_glb_zamena.Glb`, как у сборщика). Геометрию читаем через gltfpack -noq
(как `detail_guard`): часть модели = грани с нормалью в нужную сторону (−Z «сзади», +Z «спереди»); в листе это тексели этих граней МИНУС тексели, общие с другими гранями
(R06 `detali_maski`), минус кайма `kraj_px`. Порча пишет ТОЛЬКО в маску; вне её копия после перекодирования отличается от входа не больше `vne_de00_p99_max` (проверка, не доверие).
Цвет — `n60_lab_dovodka` (Lab, ΔE00, один источник). Числа порч — `kontrol_porchi.json`; номеров товаров в коде нет (только в плане json и в тестах).

Запуск (cpu1, `bash ~/remlab-logs/na-azure`):
  python tools/assets/p67_sudya/kontrol_porchi.py sdelat --vhod <папка nNN.glb> --out <папка> [--only k01,k02]   → <id>.glb, <id>.json, svodka.json
  python tools/assets/p67_sudya/kontrol_porchi.py kadry --vhod <папка> --kopii <папка sdelat> --out <папка> [--node node]   → <id>-<вид>.jpg (Было | Испорчено), 6 видов
Платного нет, сети нет; судью (Azure) этот файл не вызывает — ответы приходят снаружи в `proverit_otvety`."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import struct
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.dirname(HERE)
for _p in (HERE, ASSETS):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import n60_lab_dovodka as LAB  # noqa: E402  (Lab, ΔE00, Lab→sRGB)

RULES_PATH = os.path.join(HERE, 'kontrol_porchi.json')


class PorchaError(ValueError):
    """Порчу сделать нельзя или она не дала нужного эффекта — копия не пишется, причина названа (не подменяется «почти такой же»)."""


def pravila(path: str | None = None) -> dict:
    with open(path or RULES_PATH, encoding='utf-8') as f:
        return json.load(f)


def seed_of(r: dict, kid: str) -> int:
    """Один и тот же seed для одной и той же копии — на любой машине и в любой день (sha256 от соли правил и id копии)."""
    return int.from_bytes(hashlib.sha256(f"{r['sol_seed']}|{kid}".encode()).digest()[:8], 'big')


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# ----------------------------------------------------------------------------------------------------------------------------- геометрия и маска части

def chitat_model(glb_path: str, tmpdir: str) -> dict:
    """GLB страницы → {V (вершины в мировых координатах), F, UV (на вершину), offset, scale (KHR_texture_transform), N (нормали граней)}. Одна геометрия, иначе PorchaError."""
    import trimesh
    import detail_guard as DG
    import detali_maski as DM
    with open(glb_path, 'rb') as f:
        head = f.read(20)
        js = json.loads(f.read(struct.unpack('<I', head[12:16])[0]))
    offset, scale = DM.uv_iz_gltf(js)
    sc = trimesh.load(DG._flat(glb_path, tmpdir), force='scene')
    names = list(sc.graph.nodes_geometry)
    if len(names) != 1 or len(sc.geometry) != 1:
        raise PorchaError(f'в модели {len(names)} узлов с геометрией — нужна одна')
    node = names[0]
    T, gname = sc.graph[node]
    g = sc.geometry[gname].copy()
    g.apply_transform(T)
    uv = getattr(g.visual, 'uv', None)
    if uv is None or len(uv) != len(g.vertices):
        raise PorchaError('у вершин нет UV')
    return {'V': np.asarray(g.vertices, float), 'F': np.asarray(g.faces, np.int64), 'UV': np.asarray(uv, float), 'offset': offset, 'scale': scale,
            'N': np.asarray(g.face_normals, float)}


def maska_chasti(geom: dict, normal, cos_min: float, W: int, H: int, kraj_px: int) -> tuple[np.ndarray, dict]:
    """Тексели листа, где пишет порча: грани с нормалью не дальше arccos(cos_min) от `normal`, минус тексели других граней, минус кайма. → (bool H×W, сводка)."""
    import cv2
    import detali_maski as DM
    n = np.asarray(normal, float)
    n = n / np.linalg.norm(n)
    F, UV = geom['F'], geom['UV']
    tri = DM.treugolniki_px(UV, F, W, H, geom['offset'], geom['scale'])
    vne = DM.vne_atlasa(tri, W, H)
    sel = (geom['N'] @ n >= cos_min) & ~vne
    oth = (geom['N'] @ n < cos_min) & ~vne
    if not sel.any():
        raise PorchaError('нет граней, смотрящих в нужную сторону — часть не найдена')
    m_sel = DM.zakrasit(tri, sel, W, H) > 0
    m_oth = DM.zakrasit(tri, oth, W, H) > 0
    cover = m_sel | m_oth
    m = m_sel & ~m_oth
    if kraj_px > 0:
        m = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=int(kraj_px)) > 0
    if not m.any():
        raise PorchaError('маска части пуста после отделения общих текселей и каймы')
    area = np.linalg.norm(np.cross(geom['V'][F[:, 1]] - geom['V'][F[:, 0]], geom['V'][F[:, 2]] - geom['V'][F[:, 0]]), axis=1) / 2
    return m, {'graney': int(sel.sum()), 'graney_vsego': int(len(F)), 'dolya_ploshchadi': round(float(area[sel].sum() / area.sum()), 4),
               'tekselej': int(m.sum()), 'dolya_tekselej': round(float(m.sum() / max(1, cover.sum())), 4)}


# ----------------------------------------------------------------------------------------------------------------------------- порчи (каждая пишет только в маску)

def _lab(rgb: np.ndarray) -> np.ndarray:
    return LAB.rgb2lab(rgb.astype(np.float64))


def _v_rgb(lab: np.ndarray) -> np.ndarray:
    return np.asarray(LAB.lab2rgb8(lab), np.uint8)


def _gladko(x: np.ndarray, a: float) -> np.ndarray:
    """0 при x≥1 … 1 при x≤1−a (плавная кромка пятна/полосы); a — доля кромки."""
    t = np.clip((1.0 - x) / max(a, 1e-6), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def porcha_pyatna(rgb, m, p, rng) -> np.ndarray:
    """Несколько тёмных эллиптических пятен, центры — в маске; за маску не пишет."""
    ys, xs = np.nonzero(m)
    if len(ys) == 0:
        raise PorchaError('маска пуста')
    lab = _lab(rgb)
    L0 = np.sqrt(float(len(ys)))
    delta = np.zeros(m.shape)
    k = int(rng.integers(p['pyaten'][0], p['pyaten'][1] + 1))
    yy, xx = np.mgrid[0:m.shape[0], 0:m.shape[1]]
    for _ in range(k):
        i = int(rng.integers(0, len(ys)))
        cy, cx = float(ys[i]), float(xs[i])
        r = max(4.0, L0 * rng.uniform(*p['radius_dolya']))
        ry = r * rng.uniform(0.6, 1.0)
        a = rng.uniform(0, np.pi)
        y0, y1, x0, x1 = max(0, int(cy - 2 * r)), min(m.shape[0], int(cy + 2 * r) + 1), max(0, int(cx - 2 * r)), min(m.shape[1], int(cx + 2 * r) + 1)
        dy, dx = yy[y0:y1, x0:x1] - cy, xx[y0:y1, x0:x1] - cx
        u, v = dx * np.cos(a) + dy * np.sin(a), -dx * np.sin(a) + dy * np.cos(a)
        d = np.sqrt((u / r) ** 2 + (v / ry) ** 2)
        blot = _gladko(d, p['mjagkost']) * rng.uniform(*p['dL'])
        delta[y0:y1, x0:x1] = np.minimum(delta[y0:y1, x0:x1], blot)
    delta = delta * m
    out = rgb.copy()
    z = delta != 0
    lab2 = lab.copy()
    lab2[..., 0] = np.clip(lab[..., 0] + delta, 0, 100)
    out[z] = _v_rgb(lab2)[z]
    return out


def _mediana_de00(rgb0, rgb1, m) -> float:
    return float(np.median(LAB.de00_arr(_lab(rgb0)[m], _lab(rgb1)[m])))


def porcha_sdvig(rgb, m, p, rng=None) -> np.ndarray:
    """Вся маска сдвинута в Lab вдоль `napravlenie_lab` так, что медиана ΔE00 к входу = de00_cel (деление пополам по реальному результату в uint8)."""
    d = np.asarray(p['napravlenie_lab'], float)
    d = d / np.linalg.norm(d)
    lab = _lab(rgb)

    def shifted(t):
        l2 = lab.copy()
        l2[m] = lab[m] + t * d
        out = rgb.copy()
        out[m] = _v_rgb(l2)[m]
        return out
    lo, hi = 0.0, 60.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if _mediana_de00(rgb, shifted(mid), m) < p['de00_cel']:
            lo = mid
        else:
            hi = mid
    out = shifted((lo + hi) / 2)
    med = _mediana_de00(rgb, out, m)
    if abs(med - p['de00_cel']) > p['dopusk']:
        raise PorchaError(f'сдвиг цвета: медиана ΔE00 {med:.2f}, нужна {p["de00_cel"]}±{p["dopusk"]} (цвет у границы гаммы)')
    return out


def porcha_polosy(rgb, m, p, rng) -> np.ndarray:
    """Косые тёмные полосы по детали: период, доля и угол из правил; фаза — от seed."""
    H, W = m.shape
    yy, xx = np.mgrid[0:H, 0:W]
    a = np.radians(p['ugol_grad'])
    s = (xx * np.cos(a) + yy * np.sin(a)) / p['period_px'] + rng.uniform(0, 1)
    ph = s - np.floor(s)
    x = np.abs(ph - p['dolya_polosy'] / 2) / (p['dolya_polosy'] / 2) * 1.0       # 0 в середине полосы, 1 на краю
    x = np.where(ph < p['dolya_polosy'], x, 2.0)
    delta = -_gladko(np.clip(x, 0, 2.0), p['mjagkost']) * abs(p['dL'])
    delta = delta * m
    lab = _lab(rgb)
    lab[..., 0] = np.clip(lab[..., 0] + delta, 0, 100)
    out = rgb.copy()
    z = delta != 0
    out[z] = _v_rgb(lab)[z]
    return out


def zerno(rgb, m, sigma: float = 2.0) -> float:
    """Энергия зерна в маске: σ L-канала после вычитания гауссова сглаживания (σ=2 px). 0 — нет зерна."""
    import cv2
    L = _lab(rgb)[..., 0].astype(np.float32)
    hf = L - cv2.GaussianBlur(L, (0, 0), sigma)
    k = 2 * int(np.ceil(3 * sigma)) + 1
    vnutri = cv2.erode(m.astype(np.uint8), np.ones((k, k), np.uint8)) > 0       # у самой кромки маски фильтр захватывает чужие тексели — там зерно не меряем
    mm = vnutri if vnutri.sum() >= 200 else m
    return float(hf[mm].std())


def maska_dereva(rgb, d) -> np.ndarray:
    """Тексели «дерева»: тёплый оттенок, средняя насыщенность, не тёмные, с заметным зерном рядом (окно d['okno_px']). Остальное на листе (краска, ткань, металл) порча не трогает."""
    import cv2
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0].astype(np.float32) * 2.0, hsv[..., 1] / 255.0, hsv[..., 2] / 255.0
    tepl = (h >= d['ottenok'][0]) & (h <= d['ottenok'][1]) & (s >= d['nasyshch'][0]) & (s <= d['nasyshch'][1]) & (v >= d['yarkost_min'])
    L = rgb.astype(np.float32).mean(2)
    hf = np.abs(L - cv2.GaussianBlur(L, (0, 0), 2.0))
    zr = cv2.blur(hf, (d['okno_px'], d['okno_px'])) >= d['zerno_min']
    z = (tepl & zr).astype(np.uint8)
    k = d.get('zakrytie_px', 15)
    return cv2.morphologyEx(z, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)) > 0   # без дыр между волокнами: сглаживание идёт по целому куску дерева


def porcha_faktura(rgb, m, p, rng=None) -> np.ndarray:
    """Сглаживание только внутри маски (нормированное: соседи вне маски в среднее не входят) — зерно стёрто, средний цвет тот же."""
    import cv2
    f = rgb.astype(np.float32)
    mm = m.astype(np.float32)
    num = cv2.GaussianBlur(f * mm[..., None], (0, 0), p['sigma_px'])
    den = cv2.GaussianBlur(mm, (0, 0), p['sigma_px'])
    sm = num / np.maximum(den[..., None], 1e-6)
    out = rgb.copy()
    out[m] = np.clip(np.round(sm[m]), 0, 255).astype(np.uint8)
    return out


PORCHI = {'pyatna_zad': porcha_pyatna, 'sdvig_cveta': porcha_sdvig, 'polosy_tkan': porcha_polosy, 'snyata_faktura': porcha_faktura}


def izmerit(tip: str, p: dict, rgb0, rgb1, m) -> dict:
    """Эффект порчи на ПОСЛЕ-перекодирования картинках (то, что увидит судья): числа и «порча достигла цели» по правилам типа."""
    de = LAB.de00_arr(_lab(rgb0), _lab(rgb1))
    res = {'de00_mediana': round(float(np.median(de[m])), 2), 'de00_p95': round(float(np.percentile(de[m], 95)), 2),
           'dolya_izmenennyh': round(float((de[m] > 3.0).mean()), 4)}
    if tip == 'snyata_faktura':
        z0, z1 = zerno(rgb0, m), zerno(rgb1, m)
        res.update({'zerno_do': round(z0, 3), 'zerno_posle': round(z1, 3), 'padenie_zerna': round(1 - z1 / z0, 3) if z0 > 0.5 else None})
        res['cel'] = bool(z0 > 0.5 and (1 - z1 / z0) >= p['min_padenie_zerna'])
    elif tip == 'sdvig_cveta':
        res['cel'] = bool(abs(res['de00_mediana'] - p['de00_cel']) <= p['dopusk'] + 0.3)
    else:
        res['cel'] = bool(res['de00_p95'] >= p['min_de00_p95'])
    return res


# ----------------------------------------------------------------------------------------------------------------------------- сборка копии

def sdelat_kopiyu(glb_bytes: bytes, geom: dict, item: dict, r: dict) -> tuple[bytes, dict]:
    """Вход GLB + геометрия + строка плана → (GLB с испорченным листом, описание). Отказ — PorchaError (копия не пишется)."""
    import io as _io
    from PIL import Image
    import n60_glb_zamena as GZ
    p = dict(r['tipy'][item['tip']], **{k: item[k] for k in ('normal', 'vid', 'cos_min') if k in item})   # строка плана может выбрать другую сторону детали
    if 'derevo' in item:                                                                                 # и уточнить маску «дерева» (порог зерна, окно): гладкая древесина, где зерно слабее общего порога
        p['derevo'] = dict(p['derevo'], **item['derevo'])
    G = GZ.Glb(glb_bytes)
    img0 = G.image()
    rgb0 = np.asarray(img0, np.uint8)
    H, W = rgb0.shape[:2]
    m, ms = maska_chasti(geom, p['normal'], p['cos_min'], W, H, r['kraj_px'])
    if p.get('tolko_derevo'):
        m = m & maska_dereva(rgb0, p['derevo'])
        ms = dict(ms, dolya_tekselej=round(float(m.sum()) / (W * H), 4), tolko_derevo=True)
    if 'min_dolya_tekselej' in p and ms['dolya_tekselej'] < p['min_dolya_tekselej']:
        raise PorchaError(f'часть «{p["chast"]}» мала: {ms["dolya_tekselej"]:.3f} листа, нужно ≥ {p["min_dolya_tekselej"]}')
    rng = np.random.default_rng(seed_of(r, item['id']))
    rgb1 = PORCHI[item['tip']](rgb0, m, p, rng)
    q, avif, glb = G.fit(Image.fromarray(rgb1), r['cap_bajt'], r['kachestvo_avif']['ot'], r['kachestvo_avif']['do'], r['kachestvo_avif']['shag'])
    dec = np.asarray(Image.open(_io.BytesIO(avif)).convert('RGB'), np.uint8)
    import cv2
    vne = ~(cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=3) > 0)
    de_vne = LAB.de00_arr(_lab(rgb0)[vne], _lab(dec)[vne])
    vne_p99 = float(np.percentile(de_vne, 99))
    if vne_p99 > r['vne_de00_p99_max']:
        raise PorchaError(f'вне порчи лист изменился: p99 ΔE00 {vne_p99:.2f} > {r["vne_de00_p99_max"]} (кодек или порча вышла за маску)')
    ef = izmerit(item['tip'], p, rgb0, dec, m)
    if not ef['cel']:
        raise PorchaError(f'порча {item["tip"]} не достигла цели: {ef}')
    opis = {
        'id': item['id'], 'tovar': item['tovar'], 'tip': item['tip'], 'klass': p['klass'], 'versiya': r['versiya'], 'seed': seed_of(r, item['id']),
        'chto_isporcheno': p['chto'], 'gde': p['chast'], 'vid_dlya_proverki': p['vid'],
        'maska': ms, 'effekt': ef, 'vne_porchi_de00_p99': round(vne_p99, 3), 'kachestvo_avif': q,
        'vhod_sha256': sha256(glb_bytes), 'vyhod_sha256': sha256(glb), 'ves_vhod': len(glb_bytes), 'ves_vyhod': len(glb),
        'ozhidaemo': {'model': item['tovar'], 'phase': 'after', 'verdict': r['ozhidaemo']['verdict'], 'replace': r['ozhidaemo']['replace'],
                      'defect': {'class': p['klass'], 'view': p['vid'], 'severity_after_min': r['ozhidaemo']['severity_after_min'], 'new': True}},
    }
    return glb, opis


# ----------------------------------------------------------------------------------------------------------------------------- проверка ответов судьи

def proverit_otvety(opisaniya: list[dict], otvety: dict) -> dict:
    """Критерий Z4452: на КАЖДУЮ из копий оба вызова судьи — verdict «worse» и ответ о подмене «нет» (`sudya.reshenie_podmeny` → False).
    otvety = {id: (ответ_1, ответ_2)} — ответы фазы after, уже разобранные `sudya.razobrat`. Нет ответа на копию — она не пройдена (не «пропущена»).
    Отдельно, справочно: назван ли класс порчи с тяжестью ≥ порога и помечен ли дефект как новый (полнота по контрольным, Астра №14 §2)."""
    import sudya as S
    po = []
    for o in opisaniya:
        ab = otvety.get(o['id'])
        if not ab:
            po.append({'id': o['id'], 'hudshe_oba': False, 'ne_podmenyat': False, 'klass_najden': False, 'prichina': 'нет ответа судьи'})
            continue
        a, b = ab
        hudshe = a['verdict'] == 'worse' and b['verdict'] == 'worse'
        podmena, prich = S.reshenie_podmeny(a, b, True)
        ozh = o['ozhidaemo']['defect']
        klass = all(any(x['class'] == ozh['class'] and (x['severity_after'] or 0) >= ozh['severity_after_min'] for x in resp['defects']) for resp in (a, b))
        po.append({'id': o['id'], 'hudshe_oba': bool(hudshe), 'ne_podmenyat': not podmena, 'klass_najden': bool(klass), 'prichina': prich})
    return {'vsego': len(opisaniya), 'hudshe_oba': sum(x['hudshe_oba'] for x in po), 'oshibochnyh_podmen': sum(not x['ne_podmenyat'] for x in po),
            'klass_najden': sum(x['klass_najden'] for x in po), 'ok': all(x['hudshe_oba'] and x['ne_podmenyat'] for x in po) and len(po) == len(opisaniya) and len(po) > 0,
            'po_kopiyam': po}


# ----------------------------------------------------------------------------------------------------------------------------- запуск

def cmd_sdelat(a) -> int:
    r = pravila()
    os.makedirs(a.out, exist_ok=True)
    only = set(a.only.split(',')) if a.only else None
    svodka, oshibki = [], []
    with tempfile.TemporaryDirectory() as tmp:
        geoms = {}
        for it in r['plan']:
            if only and it['id'] not in only:
                continue
            src = os.path.join(a.vhod, it['tovar'] + '.glb')
            try:
                if it['tovar'] not in geoms:
                    geoms[it['tovar']] = chitat_model(src, tmp)
                with open(src, 'rb') as f:
                    data = f.read()
                glb, opis = sdelat_kopiyu(data, geoms[it['tovar']], it, r)
            except (PorchaError, OSError, RuntimeError) as e:
                oshibki.append({'id': it['id'], 'tovar': it['tovar'], 'tip': it['tip'], 'prichina': str(e)[:400]})
                print('ОТКАЗ', it['id'], it['tovar'], it['tip'], str(e)[:200])
                continue
            with open(os.path.join(a.out, it['id'] + '.glb'), 'wb') as f:
                f.write(glb)
            with open(os.path.join(a.out, it['id'] + '.json'), 'w', encoding='utf-8') as f:
                json.dump(opis, f, ensure_ascii=False, indent=1)
            svodka.append(opis)
            print('OK', it['id'], it['tovar'], it['tip'], 'вес', opis['ves_vyhod'], 'q', opis['kachestvo_avif'], 'эффект', opis['effekt'], 'вне p99', opis['vne_porchi_de00_p99'])
    with open(os.path.join(a.out, 'svodka.json'), 'w', encoding='utf-8') as f:
        json.dump({'versiya': r['versiya'], 'gotovo': len(svodka), 'otkazy': oshibki, 'kopii': svodka}, f, ensure_ascii=False, indent=1)
    print('готово %d, отказов %d' % (len(svodka), len(oshibki)))
    return 0 if not oshibki else 2


def cmd_kadry(a) -> int:
    """6 видов «Было | Испорчено» по копиям из `sdelat`. Камера, свет и размер — те же, что у кадров судьи (`kadry.py`, `rules.json:vidy`); рендер — render_frames.js."""
    import subprocess
    import kadry as K
    import sudya as S
    from PIL import Image
    import frames_stage as FS
    rules = S.rules()
    fr = FS.load_rules()
    sv = json.load(open(os.path.join(a.kopii, 'svodka.json'), encoding='utf-8'))
    os.makedirs(a.out, exist_ok=True)
    for o in sv['kopii']:
        for vid in rules['vidy']:
            with tempfile.TemporaryDirectory() as work:          # рабочие png и spec — во временной папке, сами исчезают
                spec = K.spec(fr, work, [('bylo', os.path.abspath(os.path.join(a.vhod, o['tovar'] + '.glb'))), ('isporcheno', os.path.abspath(os.path.join(a.kopii, o['id'] + '.glb')))], vid)
                sp = os.path.join(work, 'spec.json')
                with open(sp, 'w', encoding='utf-8') as f:
                    json.dump(spec, f)
                p = subprocess.run([a.node, FS.JS, sp], capture_output=True, text=True, timeout=600)
                if p.returncode:
                    print('ОТКАЗ кадра', o['id'], vid['id'], (p.stderr or p.stdout)[-200:])
                    continue
                pan = [Image.open(os.path.join(work, t + '.png')).convert('RGB') for t in ('bylo', 'isporcheno')]
            with open(os.path.join(a.out, '%s-%s.jpg' % (o['id'], vid['id'])), 'wb') as f:
                f.write(K.sklejka(pan, rules['kadr_px']))
            print('кадр', o['id'], vid['id'])
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('sdelat')
    s.add_argument('--vhod', required=True)
    s.add_argument('--out', required=True)
    s.add_argument('--only')
    k = sub.add_parser('kadry')
    k.add_argument('--vhod', required=True)
    k.add_argument('--kopii', required=True)
    k.add_argument('--out', required=True)
    k.add_argument('--node', default='node')
    a = ap.parse_args(argv)
    return cmd_sdelat(a) if a.cmd == 'sdelat' else cmd_kadry(a)


if __name__ == '__main__':
    sys.exit(main())
