"""ПОЗА КАМЕРЫ К ФОТО — один код на все конвейеры (план konveyer-75-vse-01, a2). Две дороги, один модуль:

1. ОДНО ФОТО, готовая форма (доворот к3, TG 5597/5602): ровная форма → поворот под камеру фото (`pod_kameru`) → покраска → обратный доворот (`v_komnatu`).
   Узел покраски Pixal3D считает камеру фронтальной (азимут 0, высота 0, почти без перспективы), поэтому ровно стоящая форма совмещается с фото хуже косой:
   на тумбе Дигарс 87 % против 95 % после доворота. Порог совмещения (IoU силуэтов < 0,90 — брак `sovmeshchenie`) меряется на ДОВЁРНУТОЙ форме, до денег.
   Код этой дороги взят из `poza_k3.py` (r3, ветка t-20261212-18-k3konv, 7ad9a7dd4) как есть; r3 оставляет у себя только вызовы.
2. НЕСКОЛЬКО ФОТО, mv (`pozy_vidov`): позы камер между кадрами по самим фото (VGGT, запасной путь — силуэт готовой формы) и вход mv — см. `pozy.py`.

CLI (перед пакетом покраски): python3 -m tools.scout.konveyer.poza --forma ровная.glb --rgba вырезка.png --vyhod под_камеру.glb
  пишет GLB и рядом `<vyhod>.poza.json`; код выхода 0 — годна, 2 — брак совмещения (в пакет не брать)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile

import numpy as np

_SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_SCOUT, os.path.join(_SCOUT, 'salad', 'trellis')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

KOD_BRAKA = 'sovmeshchenie'
_IMENA = {'IOU_MIN': 'poza_iou_min', 'HOLST': 'poza_holst', 'GRANEJ': 'poza_granej', 'NEVYAZKA_MAX': 'poza_nevyazka_max'}   # пороги — в rules/pozy.json (не в коде)


def _pr() -> dict:
    try:
        from tools.scout.konveyer import pozy as PZ
    except ImportError:
        import pozy as PZ
    return PZ.pravila()


def __getattr__(imya):                                  # старые имена (poza_k3.IOU_MIN и др.) читают то же правило
    if imya in _IMENA:
        return _pr()[_IMENA[imya]]
    raise AttributeError(imya)


def _libs():
    import mesh_c_pose as P
    import mesh_rovno_razmer as RR
    return P, RR


def chitat(glb: str, work: str):
    """→ (путь к плоской несжатой модели, вершины, грани)."""
    P, RR = _libs()
    flat, _ = RR.flatten(glb, work, keep_scale=True)
    V, F = P.load(flat)
    return flat, np.asarray(V, float), np.asarray(F)


def povorot(az: float, el: float) -> np.ndarray:
    """Матрица, переносящая камеру (азимут, высота; градусы) в положение «спереди»: v' = v @ M.T."""
    a, b = np.radians(-az), np.radians(el)
    Ry = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    Rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    return Rx @ Ry


def _ramka(maska: np.ndarray) -> np.ndarray:
    import cv2
    ys, xs = np.where(maska)
    c = maska[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    return cv2.resize(c, (_pr()['poza_holst'],) * 2, interpolation=cv2.INTER_LINEAR) > 127


def maska_foto(rgba: str) -> np.ndarray:
    from PIL import Image
    return _ramka(np.array(Image.open(rgba).convert('RGBA'))[..., 3] > 200)


def iou_speredi(V: np.ndarray, F: np.ndarray, foto: np.ndarray) -> float:
    """IoU силуэта «спереди» (камера узла, fov 0,1 рад) с силуэтом фото, рамки совмещены."""
    import cv2
    Ft = F[:: -(-len(F) // _pr()['poza_granej'])] if len(F) > _pr()['poza_granej'] else F
    P = V - (V.min(0) + V.max(0)) / 2
    d = (np.linalg.norm(V.max(0) - V.min(0)) / 2) / np.sin(0.05)
    z = d - P[:, 2]
    xy = np.stack([P[:, 0] * d / z, -P[:, 1] * d / z], 1)
    xy -= xy.min(0)
    xy *= (_pr()['poza_holst'] - 8) / xy.max()
    pts = np.round((xy + 4) * 16).astype(np.int32)[Ft]
    m = np.zeros((_pr()['poza_holst'],) * 2, np.uint8)
    for t in pts:
        cv2.fillConvexPoly(m, t, 255, lineType=cv2.LINE_8, shift=4)
    m = _ramka(cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0)
    return float((m & foto).sum() / max(1, (m | foto).sum()))


def najti_kameru(V: np.ndarray, F: np.ndarray, foto: np.ndarray) -> tuple[float, int, int]:
    """→ (IoU, азимут, высота): грубо по 4°, затем по 1° вокруг лучшего."""
    def ball(a, e):
        return iou_speredi(V @ povorot(a, e).T, F, foto), a, e
    _, a0, e0 = max(ball(a, e) for a in range(-32, 33, 4) for e in range(-8, 25, 4))
    return max(ball(a, e) for a in range(a0 - 3, a0 + 4) for e in range(e0 - 3, e0 + 4))


def _na_pol(V: np.ndarray) -> np.ndarray:
    """Сдвиг: низ на y = 0, центр по x и z."""
    return -np.array([(V[:, 0].min() + V[:, 0].max()) / 2, V[:, 1].min(), (V[:, 2].min() + V[:, 2].max()) / 2])


def pod_kameru(forma: str, rgba: str, vyhod: str) -> dict:
    """Ровная форма → форма под камерой фото (файл `vyhod`) + `vyhod.poza.json`. → словарь позы."""
    P, _ = _libs()
    foto = maska_foto(rgba)
    with tempfile.TemporaryDirectory(prefix='poza-k3-') as work:
        flat, V, F = chitat(forma, work)
        rovno = iou_speredi(V, F, foto)
        iou, az, el = najti_kameru(V, F, foto)
        M = povorot(az, el)
        P.bake(flat, vyhod, M, _na_pol(V @ M.T))
    poza = {'az': az, 'el': el, 'iou': round(iou, 4), 'iou_rovno': round(rovno, 4), 'porog': _pr()['poza_iou_min'], 'godna': iou >= _pr()['poza_iou_min']}
    with open(vyhod + '.poza.json', 'w', encoding='utf-8') as f:
        json.dump(poza, f, ensure_ascii=False, indent=1)
    return poza


def _cuboty():
    import itertools
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            m = np.zeros((3, 3))
            for r, (c, s) in enumerate(zip(perm, signs)):
                m[r, c] = s
            if np.linalg.det(m) > 0:
                yield m


def sovmestit_osi(V_pokr: np.ndarray, V_vhod: np.ndarray) -> tuple[np.ndarray, float]:
    """Узел может вернуть сетку в других осях и масштабе: → (матрица покрашенная → вход без сдвига, невязка)."""
    from scipy.spatial import cKDTree
    def norm(V):
        c = (V.min(0) + V.max(0)) / 2
        s = float((V.max(0) - V.min(0)).max())
        return (V - c) / s, s
    A, sa = norm(V_pokr)
    B, sb = norm(V_vhod)
    A = A[:: max(1, len(A) // 3000)]
    tree = cKDTree(B[:: max(1, len(B) // 60000)])
    d, Q = min(((float(tree.query(A @ q.T)[0].mean()), q) for q in _cuboty()), key=lambda t: t[0])
    return Q * (sb / sa), d


def v_komnatu(pokrashen: str, forma_pod_kameru: str, vyhod: str) -> dict:
    """Покрашенная сетка → ровная поза комнаты (наклон 0, перёд к +Z, низ на y = 0). Поза берётся из `forma_pod_kameru.poza.json`."""
    P, _ = _libs()
    with open(forma_pod_kameru + '.poza.json', encoding='utf-8') as f:
        poza = json.load(f)
    R = povorot(poza['az'], poza['el'])
    with tempfile.TemporaryDirectory(prefix='poza-k3-a-') as wa, tempfile.TemporaryDirectory(prefix='poza-k3-b-') as wb:
        flat, V, _F = chitat(pokrashen, wa)
        _, V_in, _ = chitat(forma_pod_kameru, wb)
        A, nevyazka = sovmestit_osi(V, V_in)
        if nevyazka > _pr()['poza_nevyazka_max']:
            return {'ok': False, 'nevyazka': round(nevyazka, 4), 'prichina': f'оси покрашенной сетки не совмещены с формой на входе (невязка {nevyazka:.4f})'}
        M = R.T @ A                                       # покрашенная → оси входа → обратный доворот
        tmp = vyhod + '.tmp.glb'
        P.bake(flat, tmp, M, _na_pol(V @ M.T))
        os.replace(tmp, vyhod)
    return {'ok': True, 'nevyazka': round(nevyazka, 4), 'az': poza['az'], 'el': poza['el'], 'iou': poza['iou']}


def poza_foto(forma: str, rgba: str) -> dict:
    """Поза камеры к фото БЕЗ записи файлов: те же поля, что у `pod_kameru` (az, el, iou, iou_rovno, porog, godna) + `istochnik`: 'silhuet'."""
    foto = maska_foto(rgba)
    with tempfile.TemporaryDirectory(prefix='poza-f-') as work:
        _flat, V, F = chitat(forma, work)
        rovno = iou_speredi(V, F, foto)
        iou, az, el = najti_kameru(V, F, foto)
    return {'az': az, 'el': el, 'iou': round(iou, 4), 'iou_rovno': round(rovno, 4), 'porog': _pr()['poza_iou_min'], 'godna': iou >= _pr()['poza_iou_min'], 'istochnik': 'silhuet'}


def pozy_vidov(nomer: str, views: list, vyrezka: str, row: dict, mv_papka: str, forma_glb: str = '', pravila: dict | None = None, zapusk=None) -> dict:
    """Несколько фото → позы между кадрами и вход mv. views — [{'view','path'}] (годные ракурсы шага put, первый — главный); vyrezka — вырезка главного кадра;
    row — строка товара (метка входа). Основной путь — VGGT по фото (кэш, heavy-slot), запасной — силуэт готовой формы `forma_glb`.
    → {'status': 'ok' | 'ne_poschitano', 'istochnik': 'vggt' | 'silhuet' | '', 'prichina', 'vidy': [{view, az, el, iou, vzyat}], 'vhod': путь | ''}. Не бросает исключений."""
    try:
        from tools.scout.konveyer import pozy as PZ
    except ImportError:
        import pozy as PZ
    return PZ.posty(nomer, views, vyrezka, row, mv_papka, pravila, forma_glb, zapusk)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--forma', required=True)
    ap.add_argument('--rgba', required=True)
    ap.add_argument('--vyhod', required=True)
    a = ap.parse_args(argv)
    r = pod_kameru(a.forma, a.rgba, a.vyhod)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r['godna'] else 2


if __name__ == '__main__':
    sys.exit(main())
