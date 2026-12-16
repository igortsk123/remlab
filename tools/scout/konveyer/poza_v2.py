"""Поза v2 для к5 (К5.2, P1; план `.memory_bank/plans/k5-2-dorabotka-01.md`): камера фото ищется в КАМЕРЕ ГРАФА покраски, а не по совмещённым рамкам.

Почему: старая мерка (`poza.iou_speredi`) сначала совмещает рамки силуэтов — сдвиг и масштаб не видит. Граф Pixal3D MV (узел 13, `framing=auto`) кладёт форму в куб по ДЛИННЕЙШЕЙ оси 3D,
ставит центр 3D-коробки в середину кадра, камера — pinhole fov 0,1 рад, расстояние `0,5 / (tan(fov/2) · fill)`, `fill` — доля кадра, занятая фото (замер P0 `T-20261216-k52-p0/otchet.md`,
хеш узлов = `4c117c3`). Здесь IoU считается ровно так: куб, камера, без перенормировки рамок; отдельно — с лучшим сдвигом вырезки (его делает адаптер варианта Б) и сам сдвиг.

`poza.py` и к3 не меняются. Выход `pod_kameru_v2` — форма под камеру (как `poza.pod_kameru`) + `<форма>.poza.json` в прежнем виде (az, el, iou, iou_rovno, fov_kadra, perekos…), чтобы `_porog` и
`poza.v_komnatu` работали без правок, + поля v2: `v2`, `iou_graf`, `iou_graf_bez_sdviga`, `sdvig_vyrezki_px` (кадр 1024), `vorota` (`align_ok` | `align_review` | `align_failed`), `kandidaty`.
Числа и пороги — в `rules/k5-2.json`, не в коде. Только numpy и cv2 (видеокарты нет).
"""
from __future__ import annotations

import json
import math
import os
import tempfile

import numpy as np

try:
    from . import poza as Z
except ImportError:  # запуск из папки конвейера (poza.py так же)
    import poza as Z

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, '..', 'rules', 'k5-2.json')
VERSIYA = 1


def pravila(path: str | None = None) -> dict:
    with open(path or os.environ.get('K52_RULES') or RULES, encoding='utf-8') as f:
        return json.load(f)


# ───────────────────────── камера графа ─────────────────────────

def graf_uv(W: np.ndarray, fill: float, n: int, fov: float = 0.1) -> np.ndarray:
    """Пиксели кадра n×n, куда камера графа кладёт вершины W (Y вверх, +Z к камере): `preprocess_mesh` (центр коробки, масштаб 0,99999 / длиннейшая ось), pinhole, расстояние по fill."""
    lo, hi = W.min(0), W.max(0)
    p = (W - (lo + hi) / 2) * (0.99999 / (hi - lo).max())
    t = math.tan(fov / 2)
    f = (n / 2) / t
    z = 0.5 / (t * fill) - p[:, 2]
    return np.stack([n / 2 + f * p[:, 0] / z, n / 2 - f * p[:, 1] / z], 1)


def silhuet(uv: np.ndarray, F: np.ndarray, n: int) -> np.ndarray:
    import cv2
    m = np.zeros((n, n), np.uint8)
    for t in np.round(uv * 16).astype(np.int32)[F]:
        cv2.fillConvexPoly(m, t, 255, lineType=cv2.LINE_8, shift=4)
    return cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0


def iou(a: np.ndarray, b: np.ndarray) -> float:
    return float((a & b).sum() / max(1, (a | b).sum()))


def luchshij_sdvig(s: np.ndarray, foto: np.ndarray, r: int) -> tuple[float, int, int]:
    """Лучший сдвиг силуэта по кадру (±r px, шаг 1 у малых r): → (IoU, dx, dy). Сдвиг вырезки фото = −(dx, dy)."""
    from scipy.signal import fftconvolve
    n = s.shape[0]
    sf, ff = s.astype(np.float32), foto.astype(np.float32)
    inter = fftconvolve(ff, sf[::-1, ::-1], mode='full')           # inter[n-1+dy, n-1+dx] = пересечение foto и s, сдвинутого на (dx, dy)
    c = n - 1
    okno = inter[c - r:c + r + 1, c - r:c + r + 1]
    uni = sf.sum() + ff.sum() - okno
    v = okno / np.maximum(uni, 1.0)
    iy, ix = np.unravel_index(int(np.argmax(v)), v.shape)
    return float(v[iy, ix]), int(ix - r), int(iy - r)


# ───────────────────────── фото ─────────────────────────

def foto_kadr(rgba: str, n: int) -> tuple[np.ndarray, float]:
    """Вход графа: квадратная вырезка по рамке альфы (> 0,8), поле 1,1, как `crop_square_rgba` воркера. → (маска n×n, fill)."""
    from PIL import Image
    im = Image.open(rgba).convert('RGBA')
    if max(im.size) > 1024:
        k = 1024 / max(im.size)
        im = im.resize((int(im.width * k), int(im.height * k)), Image.Resampling.LANCZOS)
    a = np.asarray(im)[:, :, 3]
    bb = np.argwhere(a > 0.8 * 255)
    if bb.size == 0:
        raise ValueError('на фото нет предмета: альфа пустая')
    x0, y0, x1, y1 = bb[:, 1].min(), bb[:, 0].min(), bb[:, 1].max(), bb[:, 0].max()
    size = int(max(x1 - x0, y1 - y0) * 1.1)
    X0, Y0 = int((x0 + x1) / 2 - size // 2), int((y0 + y1) / 2 - size // 2)
    sq = im.crop((X0, Y0, X0 + size, Y0 + size)).resize((n, n), Image.Resampling.LANCZOS)
    fill = (max(x1 - x0, y1 - y0) + 1) / size
    return np.asarray(sq.getchannel(3)) > 0.8 * 255, float(fill)


# ───────────────────────── поиск ─────────────────────────

def _forma_pod(V: np.ndarray, az: float, el: float, fov: float) -> np.ndarray:
    W = V @ Z.povorot(az, el).T
    return Z.pod_perspektivu(W, fov)[0] if fov != Z._pr()['poza_fov_uzla'] else W


def _ocenka(V, F, foto, fill, n, az, el, fov, r) -> tuple[float, int, int, float]:
    """→ (IoU со сдвигом, dx, dy, IoU без сдвига)."""
    s = silhuet(graf_uv(_forma_pod(V, az, el, fov), fill, n), F, n)
    bez = iou(s, foto)
    return (*luchshij_sdvig(s, foto, r), bez) if r else (bez, 0, 0, bez)


def poisk(V: np.ndarray, F: np.ndarray, foto: np.ndarray, fill: float, n: int, pr: dict, fov: float = 0.1, grubo: tuple | None = None, okolo: tuple | None = None) -> list[dict]:
    """Грубо по сетке (азимут по кругу — перёд и зад в одном списке, высота `v2_el`) на малой копии формы и кадре вдвое меньше, затем по 1° вокруг лучших на `V, F` и кадре n.
    → кандидаты по убыванию IoU со сдвигом. `grubo` = (вершины, грани, маска фото) малой копии; нет — грубо на тех же."""
    import cv2
    r = max(1, int(round(n * pr['v2_sdvig_max'])))
    a_sh, e_sh = pr['v2_setka']['az_shag'], pr['v2_setka']['el_shag']
    e0, e1 = pr['v2_setka']['el']
    Vc, Fc, fc = grubo or (V, F, foto)
    nc = fc.shape[0]
    if okolo:                                                      # перспектива: лишь рядом с найденной позой
        a_c, e_c = okolo
        gr = [(a, e) for a in range(a_c - 12, a_c + 13, 4) for e in range(max(e0, e_c - 12), min(e1, e_c + 12) + 1, 4)]
    else:
        a_min, a_max = pr['v2_az']
        gr = [(a, e) for a in range(a_min, a_max + 1, a_sh) for e in range(e0, e1 + 1, e_sh)]
    gr = [(a, e, _ocenka(Vc, Fc, fc, fill, nc, a, e, fov, max(1, r // 2))[0]) for a, e in gr]       # грубо: по форме со сдвигом рамки (поза не зависит от кадрирования), на малой копии
    gr.sort(key=lambda t: -t[2])
    out = {}
    def ocenit(a, e):
        if (a, e) not in out:                                      # iou_graf — ЧЕСТНЫЙ (без сдвига вырезки: так видит граф боевую вырезку), iou_graf_sdvig — форма совпала бы при сдвиге (вариант Б); поза ищется по второму, ворота — по первому
            v, dx, dy, bez = _ocenka(V, F, foto, fill, n, a, e, fov, r)
            out[(a, e)] = {'az': int(a), 'el': int(e), 'fov': fov, 'iou_graf': bez, 'iou_graf_sdvig': v, 'dx': dx, 'dy': dy}
        return out[(a, e)]['iou_graf_sdvig']

    for a0, e0_, _ in gr[:(2 if okolo else pr['v2_top_grubo'])]:      # из каждой лучшей ячейки — спуск по соседним углам: шаг 3°, затем 1° (окно ±половина ячейки промахивалась на 1°)
        a, e = a0, e0_
        for shag in (a_sh // 2, 1):
            while True:
                luch = max(((ocenit(a + da, e + de), a + da, e + de) for da in (-shag, 0, shag) for de in (-shag, 0, shag) if e0 <= e + de <= e1), key=lambda t: t[0])
                if (luch[1], luch[2]) == (a, e):
                    break
                a, e = luch[1], luch[2]
    return sorted(out.values(), key=lambda c: -c['iou_graf_sdvig'])


def _vorota(luchshij: dict, kandidaty: list[dict], razmer: tuple[float, float], pr: dict, orient: dict | None = None) -> tuple[str, str]:
    """→ (вердикт, причина). `align_ok`: IoU ≥ `iou_ok`; `align_review`: 0,85–0,90, поза сверху/сбоку, перёд-зад или лево-право не различить — глазом, новой платной попытки нет;
    `align_failed`: причина — «маска / пропорции / камера / форма»."""
    iou_ = luchshij['iou_graf']                                      # ЧЕСТНЫЙ: в камере графа, вырезка как есть, рамки не совмещены
    sv = luchshij['iou_graf_sdvig']                                  # тот же ракурс, но вырезка сдвинута на лучший (dx, dy): форма совпала, кадрирование — нет
    drugie = [c for c in kandidaty[1:] if abs(c['az'] - luchshij['az']) > pr['v2_raznye_az'] and sv - c['iou_graf_sdvig'] < pr['v2_nerazlichimo']]
    if iou_ < pr['iou_ok'] and sv >= pr['iou_ok'] and (abs(luchshij['dx']) + abs(luchshij['dy'])) * 1024 / pr['v2_n'] >= pr['v2_sdvig_px_review']:
        return 'align_review', (f'форма совпала (IoU {sv * 100:.1f} %), но граф видит {iou_ * 100:.1f} %: вырезка смещена на {luchshij["dx"] * 1024 // pr["v2_n"]}, {luchshij["dy"] * 1024 // pr["v2_n"]} px '
                                f'(кадр 1024) — нужна камера графу явно (вариант Б); с боевой вырезкой — глазом')
    if iou_ >= pr['iou_ok']:
        if abs(luchshij['el']) > pr['v2_el_glaz']:
            splyushena = ' — форма сплющена (брак формы?)' if min(razmer) < pr['v2_splyushena'] else ''
            return 'align_review', f'высота камеры {luchshij["el"]}° — лежащая форма? глазом; размер к фото {razmer[0]:.2f}×{razmer[1]:.2f}{splyushena}'
        if orient and orient['vybor_grafa'] != orient['verna'] and orient['iou'][orient['vybor_grafa']] - orient['iou'][orient['verna']] > pr['v2_orient_otryv']:
            return 'align_review', f'граф при auto выберет {orient["vybor_grafa"]} ({orient["iou"][orient["vybor_grafa"]]:.3f} против {orient["iou"][orient["verna"]]:.3f} у верного) — задать ориентацию явно'
        if drugie:
            return 'align_review', f'поза не однозначна: az {luchshij["az"]}° и {drugie[0]["az"]}° (IoU формы {drugie[0]["iou_graf_sdvig"]:.3f} против {sv:.3f}) — по контуру не различить'
        return 'align_ok', ''
    if iou_ >= pr['iou_review']:
        return 'align_review', f'IoU {iou_ * 100:.1f} % — от {pr["iou_review"] * 100:.0f} до {pr["iou_ok"] * 100:.0f} %, глазом'
    if min(razmer) < pr['v2_proporcii_min'] or max(razmer) > 1 / pr['v2_proporcii_min']:
        return 'align_failed', f'пропорции: размер формы к фото {razmer[0]:.2f}×{razmer[1]:.2f}'
    return 'align_failed', f'камера/форма: IoU {iou_ * 100:.1f} % < {pr["iou_review"] * 100:.0f} %'


def razmer_k_foto(V: np.ndarray, F: np.ndarray, foto: np.ndarray, fill: float, n: int, az: int, el: int, fov: float) -> tuple[float, float]:
    s = silhuet(graf_uv(_forma_pod(V, az, el, fov), fill, n), F, n)
    ys, xs = np.nonzero(s)
    yf, xf = np.nonzero(foto)
    return (xs.max() - xs.min() + 1) / (xf.max() - xf.min() + 1), (ys.max() - ys.min() + 1) / (yf.max() - yf.min() + 1)


def poza_v2(V: np.ndarray, F: np.ndarray, foto: np.ndarray, fill: float, pr: dict | None = None, n: int | None = None) -> dict:
    """Поза по готовым вершинам V (форма в комнатной позе) и маске фото в кадре графа. → словарь с кандидатами и вердиктом. Без записи файлов."""
    pr = pr or pravila()
    n = n or pr['v2_n']
    import shape_align as SA
    Vs, Fs = SA.uproshit(V, F, int(pr['v2_granej']))
    import cv2
    foto_n = foto if foto.shape[0] == n else cv2.resize(foto.astype(np.uint8) * 255, (n, n)) > 127
    Vc, Fc = SA.uproshit(V, F, int(pr['v2_granej_grubo']))
    grubo = (Vc, Fc, cv2.resize(foto_n.astype(np.uint8) * 255, (n // 2, n // 2), interpolation=cv2.INTER_AREA) > 127)
    uzel = Z._pr()['poza_fov_uzla']
    kand = poisk(Vs, Fs, foto_n, fill, n, pr, uzel, grubo)
    lu = kand[0]
    for fov in pr['v2_fov_kadra']:                                    # перспектива фото неизвестна: берём, только если лучше узла на `v2_fov_vyigrysh`
        c = poisk(Vs, Fs, foto_n, fill, n, pr, fov, grubo, (kand[0]['az'], kand[0]['el']))[0]
        if c['iou_graf_sdvig'] - lu['iou_graf_sdvig'] >= pr['v2_fov_vyigrysh']:
            lu = c
    kand = sorted(kand, key=lambda c: -c['iou_graf_sdvig'])
    lu_bez_persp = next((c for c in kand if c['az'] == lu['az'] and c['el'] == lu['el']), kand[0])
    razm = razmer_k_foto(Vs, Fs, foto_n, fill, n, lu['az'], lu['el'], lu['fov'])
    orient = orientaciya(Vs, Fs, foto_n, fill, n, lu['az'], lu['el'])
    vorota, prichina = _vorota(lu, kand, razm, pr, orient)
    return {'luchshij': lu, 'kandidaty': kand[:pr['v2_kandidatov']], 'iou_bez_perspektivy': lu_bez_persp['iou_graf'], 'razmer_k_foto': [round(razm[0], 4), round(razm[1], 4)],
            'orient': orient, 'vorota': vorota, 'prichina': prichina, 'fill': fill, 'n': n}


# ───────────────────────── ориентация (узел 27 mesh_orientation) ─────────────────────────

MO = {
    'none': np.eye(3),                                                        # в камере графа это вид СВЕРХУ
    '90 degrees': np.array([[1., 0, 0], [0, 0, 1], [0, -1, 0]]),               # (x, y, z) → (x, z, −y): вид СПЕРЕДИ для нашего Y-вверх GLB
    '-90 degrees': np.array([[1., 0, 0], [0, 0, -1], [0, 1, 0]]),              # (x, y, z) → (x, −z, y): вид сзади вверх ногами
}
ROT = np.array([[1., 0, 0], [0, 0, -1], [0, 1, 0]])                           # _view_silhouettes расширения 4c117c3
Z_ORIENT_SVERHU = 0.05      # вид сверху верен, только если лучше вида спереди больше чем на это (плоские подушки: 0,89 против 0,53; шум — доли процента)


def graf_uv_orient(W: np.ndarray, M: np.ndarray, fill: float, n: int, fov: float = 0.1) -> np.ndarray:
    """Та же цепочка, что у графа при `mesh_orientation=<M>`: candidate → preprocess_mesh → rot → камера Blender (на −Y, смотрит +Y, вверх +Z)."""
    V = W @ M.T
    lo, hi = V.min(0), V.max(0)
    p = (V - (lo + hi) / 2) * (0.99999 / (hi - lo).max())
    b = np.stack([p[:, 0], -p[:, 2], p[:, 1]], 1) @ ROT.T
    t = math.tan(fov / 2)
    f, D = (n / 2) / t, 0.5 / (t * fill)
    dep = D + b[:, 1]
    return np.stack([n / 2 + f * b[:, 0] / dep, n / 2 - f * b[:, 2] / dep], 1)


def orientaciya(V: np.ndarray, F: np.ndarray, foto: np.ndarray, fill: float, n: int, az: float, el: float, fov: float = 0.1) -> dict:
    """Что выберет граф при `mesh_orientation=auto` на форме, доверенной в позу (az, el), и что верно для ЭТОГО товара: вид спереди ('90 degrees'), а у плоской формы, снятой
    сверху (подушка), — 'none'. → {'iou': {имя: IoU}, 'vybor_grafa', 'verna', 'yavno': что писать в узел 27 | None, если auto уже выбирает верное, 'otryv': выбор графа − верное}."""
    W = V @ Z.povorot(az, el).T
    sc = {nm: round(iou(silhuet(graf_uv_orient(W, M, fill, n, fov), F, n), foto), 4) for nm, M in MO.items()}
    vybor = max(sc, key=sc.get)
    verna = 'none' if sc['none'] - sc['90 degrees'] > Z_ORIENT_SVERHU else '90 degrees'   # «вверх ногами» не бывает верным: из-за него и ошибается auto у годной тумбы (отрыв 0,0006)
    return {'iou': sc, 'vybor_grafa': vybor, 'verna': verna, 'yavno': None if vybor == verna else verna, 'otryv': round(sc[vybor] - sc[verna], 4)}


# ───────────────────────── файл ─────────────────────────

def pod_kameru_v2(forma: str, rgba: str, vyhod: str, pr: dict | None = None) -> dict:
    """Ровная форма → форма под камеру фото (файл `vyhod`) + `vyhod.poza.json` в прежнем виде и с полями v2. → словарь позы."""
    pr = pr or pravila()
    P, _ = Z._libs()
    foto, fill = foto_kadr(rgba, pr['v2_n'])
    with tempfile.TemporaryDirectory(prefix='poza-v2-') as work:
        flat, V, F = Z.chitat(forma, work)
        rez = poza_v2(V, F, foto, fill, pr)
        lu = rez['luchshij']
        az, el, fov = lu['az'], lu['el'], lu['fov']
        M = Z.povorot(az, el)
        k = None
        if fov != Z._pr()['poza_fov_uzla']:
            W, k = Z.pod_perspektivu(V @ M.T, fov)
            sdvig = Z._na_pol(W)
            k['c'] = (np.asarray(k['c']) + sdvig).tolist()
            P._glb(vyhod, W + sdvig, F)
        else:
            P.bake(flat, vyhod, M, Z._na_pol(V @ M.T))
        s0 = silhuet(graf_uv(V, fill, rez['n']), F[:: -(-len(F) // 40000)] if len(F) > 40000 else F, rez['n'])
    poza = {'az': az, 'el': el, 'iou_rovno': round(iou(s0, foto), 4), 'iou': round(lu['iou_graf'], 4), 'porog': pr['iou_ok'], 'godna': rez['vorota'] == 'align_ok',
            'fov_kadra': fov, 'iou_bez_perspektivy': round(rez['iou_bez_perspektivy'], 4), 'fov_spisok': list(Z._pr()['poza_fov_kadra']), 'merka': Z.MERKA,
            'v2': VERSIYA, 'iou_graf': round(lu['iou_graf'], 4), 'iou_graf_bez_sdviga': round(lu['iou_graf'], 4), 'iou_graf_so_sdvigom': round(lu['iou_graf_sdvig'], 4),
            'orient': rez['orient'],
            'sdvig_vyrezki_px': [-round(lu['dx'] * 1024 / rez['n'], 1), -round(lu['dy'] * 1024 / rez['n'], 1)], 'razmer_k_foto': rez['razmer_k_foto'],
            'vorota': rez['vorota'], 'vorota_prichina': rez['prichina'], 'fill': round(fill, 4),
            'kandidaty': [{kk: (round(v, 4) if isinstance(v, float) else v) for kk, v in c.items()} for c in rez['kandidaty']]}
    if k:
        poza['perekos'] = k
    if rez['vorota'] != 'align_ok':
        poza['na_poroge'] = True
    with open(vyhod + '.poza.json', 'w', encoding='utf-8') as f:
        json.dump(poza, f, ensure_ascii=False, indent=1)
    camera_fit = {'v2': VERSIYA, 'fov': fov, 'az': az, 'el': el, 'fill': round(fill, 6), 'n': rez['n'], 'iou_graf': round(lu['iou_graf'], 4), 'iou_graf_so_sdvigom': round(lu['iou_graf_sdvig'], 4),
                  'sdvig_vyrezki_px': poza['sdvig_vyrezki_px'], 'mesh_orientation': rez['orient']['yavno'] or 'auto', 'orient': rez['orient'], 'vorota': rez['vorota'],
                  '_kak_chitat': 'форма vyhod уже довёрнута под камеру фото; граф (узел 13, framing=auto, fov) ставит её по длиннейшей оси; sdvig_vyrezki_px — на сколько px (кадр 1024) сдвинуть вырезку фото, чтобы совпало (вариант Б)'}
    with open(vyhod + '.camera_fit.json', 'w', encoding='utf-8') as f:
        json.dump(camera_fit, f, ensure_ascii=False, indent=1)
    return poza
