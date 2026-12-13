#!/usr/bin/env python3
"""Чужая сетка (Hunyuan) → кадр фото и обратно (T-20261212-18, конвейер 3; рецепт владельца §4 п. 1–2).

ЧТО ДЕЛАЕТ. Direct3D-V3 уточняет сетку по фото, только если она стоит так, как предмет на фото, а Hunyuan отдаёт «лицом вперёд». Здесь тот же поиск позы, что у покраски
(`worker_trellis.fit_photo`: поворот, наклон, «верх», IoU силуэта), поворот вершин и обратный поворот после уточнения — конечная модель остаётся в своих осях.
Сверху — СОВМЕСТНЫЙ перебор поворота и наклона (`joint_pose`): пошаговый поиск идёт по одной оси и принимает шаг от +0,01 IoU, а у коробки под углом поворот и наклон
улучшают совпадение только вместе — тумба Дигарс осталась «в лоб» (0,89), хотя фото снято на 16° и 8° (0,95), и Direct3D сдвинул швы фасада.

    shape_align.py --mesh форма.glb --photo товар.rgba.png --out повёрнутая.glb --pose поза.json
    shape_align.py --restore уточнённая.glb --pose поза.json --out готовая.glb

КОД ВЫХОДА: 0 — готово; 3 — силуэт не совпал с фото (IoU ниже ворот, повёрнутая сетка не пишется: не уточнять и не красить); 2 — ошибка входа.
"""
import argparse
import json
import os
import sys

import numpy as np

import worker_trellis as W

FOV_RAD = 0.35          # камера поиска позы (≈20°): масштаб фото подбирается самим поиском, перспектива на выбор поворота почти не влияет

GRID_YAW, GRID_PITCH, GRID_STEP = 24, 12, 4   # совместный перебор вокруг стороны, найденной fit_photo, градусы
GRID_TIE = 0.003                              # равные по IoU позы: берём меньший поворот
PRAVILA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'rules', 'pozy.json')


def granej_poiska() -> int:
    """Выключатель `poza_poisk_granej` (rules/pozy.json): до скольких граней упростить копию формы для ПОИСКА позы; 0 или нет правил — ищем по всей форме."""
    try:
        with open(os.environ.get('POZY_RULES') or PRAVILA, encoding='utf-8') as f:
            return int(json.load(f).get('poza_poisk_granej', 0))
    except (OSError, ValueError):
        return 0


def uproshit(verts, faces, n: int | None = None) -> tuple:
    """Копия (вершины, грани) для поиска позы: не больше ≈ n граней (`None` — по правилу). Нет библиотеки упрощения — форма как есть (медленнее, не хуже)."""
    v, f = np.asarray(verts), np.asarray(faces)
    n = granej_poiska() if n is None else n
    if n <= 0 or len(f) <= n:
        return v, f
    try:
        import fast_simplification
    except ImportError:
        print('fast_simplification не установлен — поиск позы по всей форме (медленнее)', file=sys.stderr)
        return v, f
    sv, sf = fast_simplification.simplify(v.astype(np.float32), f, target_reduction=1 - n / len(f))
    return np.asarray(sv, dtype=np.float64), np.asarray(sf)


def joint_pose(verts, faces, rgba, fov: float, dist: float, fit: dict) -> dict:
    """Поза `fit` или лучшая из сетки «поворот × наклон» вокруг той же стороны (потом шаг вдвое мельче). Заменяет только при выигрыше IoU ≥ W.FINE_GAIN."""
    A = W.photo_mask(rgba, W.FIT_N)
    v = np.asarray(verts, dtype=np.float64) @ W.rot_x(fit['up_deg']).T
    base, seen = fit.get('yaw_base_deg', fit['yaw_deg']), {}

    def iou(yaw, pitch):
        if (yaw, pitch) not in seen:
            p = W.to_cube(v, yaw, pitch)[0]
            cache = {}

            def at(sc):
                k = round(sc, 5)
                if k not in cache:
                    uu, vv, _d = W.project_cube(p, fov, dist, k)
                    cache[k] = W.fit_similarity(A, W.surface_mask(uu, vv, faces, W.FIT_N), fix_sigma=True)[3]
                return cache[k]
            sb = fit['mesh_scale']
            for step in (0.05, 0.015):
                sb = max([sb * (1 + step * j) for j in (-2, -1, 0, 1, 2)], key=at)
            seen[(yaw, pitch)] = (at(sb), sb)
        return seen[(yaw, pitch)][0]

    def pick():
        top = max(x[0] for x in seen.values())
        return min((k for k, x in seen.items() if x[0] >= top - GRID_TIE), key=lambda k: abs(k[0] - base) + abs(k[1]))

    for dy in range(-GRID_YAW, GRID_YAW + 1, GRID_STEP):
        for pitch in range(-GRID_PITCH, GRID_PITCH + 1, GRID_STEP):
            iou(base + dy, pitch)
    y0, p0 = pick()
    for yaw in (y0 - GRID_STEP // 2, y0, y0 + GRID_STEP // 2):
        for pitch in (p0 - GRID_STEP // 2, p0, p0 + GRID_STEP // 2):
            iou(yaw, pitch)
    yaw, pitch = pick()
    best, sb = seen[(yaw, pitch)]
    if best < fit['iou'] + W.FINE_GAIN:
        return dict(fit, joint=False)
    return dict(fit, yaw_deg=yaw, pitch_deg=float(pitch), iou=float(best), mesh_scale=float(sb), joint=True, iou_stepwise=fit['iou'])


def load_mesh(path: str):
    import trimesh
    parts = trimesh.load(path, force='scene').dump()
    if not parts:
        raise ValueError(f'в {path} нет мешей')
    return parts[0] if len(parts) == 1 else trimesh.util.concatenate(parts)


def turn(verts, R):
    """Поворот вокруг центра габарита (центр остаётся на месте)."""
    v = np.asarray(verts, dtype=np.float64)
    c = (v.min(axis=0) + v.max(axis=0)) / 2.0
    return (v - c) @ np.asarray(R, dtype=np.float64).T + c


def align(mesh, rgba, fov: float = FOV_RAD, min_iou: float = W.MIN_FIT_IOU) -> tuple:
    """→ (повёрнутая сетка или None, поза). None — IoU ниже ворот."""
    import trimesh
    dist = float(0.5 / np.tan(fov / 2.0))
    square = W.crop_square_rgba(rgba)
    V, F = uproshit(mesh.vertices, mesh.faces)                          # поиск — по копии, поворачиваем ниже ПОЛНУЮ форму
    fit = joint_pose(V, F, square, fov, dist, W.fit_photo(V, F, square, fov, dist))
    R = W.rot_x(fit['pitch_deg']) @ W.rot_y(fit['yaw_deg']) @ W.rot_x(fit['up_deg'])          # тот же порядок, что в `to_cube`
    pose = {'yaw_deg': fit['yaw_deg'], 'pitch_deg': fit['pitch_deg'], 'up_deg': fit['up_deg'], 'iou': round(float(fit['iou']), 4), 'joint': fit['joint'], 'iou_stepwise': fit.get('iou_stepwise'),
            'iou_by_yaw': fit.get('iou_by_yaw'), 'iou_by_up': fit.get('iou_by_up'), 'fov_rad': fov, 'poisk_granej': len(F), 'R': np.asarray(R).tolist()}
    if fit['iou'] < min_iou:
        return None, pose
    return trimesh.Trimesh(vertices=turn(mesh.vertices, R), faces=mesh.faces, process=False), pose


def restore(mesh, pose: dict):
    """Обратный поворот (транспонированная матрица). Центр — габарита уточнённой сетки: его держит и Direct3D (итог в рамке входной)."""
    import trimesh
    return trimesh.Trimesh(vertices=turn(mesh.vertices, np.asarray(pose['R']).T), faces=mesh.faces, process=False)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--mesh', help='сетка для поворота в кадр фото')
    ap.add_argument('--photo', help='вырезка товара RGBA (та же, что уйдёт в задание)')
    ap.add_argument('--restore', help='уточнённая сетка: вернуть в свои оси по --pose')
    ap.add_argument('--pose', required=True, help='json позы: пишется при повороте, читается при возврате')
    ap.add_argument('--out', required=True)
    ap.add_argument('--fov', type=float, default=FOV_RAD)
    ap.add_argument('--min-iou', type=float, default=W.MIN_FIT_IOU)
    a = ap.parse_args(argv)
    if a.restore:
        with open(a.pose, encoding='utf-8') as fh:
            pose = json.load(fh)
        restore(load_mesh(a.restore), pose).export(a.out)
        print(f'возвращено в свои оси: {a.out}')
        return 0
    if not (a.mesh and a.photo):
        ap.print_usage(sys.stderr)
        return 2
    from PIL import Image
    im = Image.open(a.photo)
    if im.mode != 'RGBA':
        print(f'фото без альфы ({im.mode}): нужна вырезка RGBA', file=sys.stderr)
        return 2
    turned, pose = align(load_mesh(a.mesh), im, a.fov, a.min_iou)
    with open(a.pose, 'w', encoding='utf-8') as fh:
        json.dump(pose, fh, ensure_ascii=False, indent=1)
    print(f'IoU {pose["iou"]:.2f}, поворот {pose["yaw_deg"]}°, наклон {pose["pitch_deg"]}°, «верх» {pose["up_deg"]}°')
    if turned is None:
        print(f'силуэт не совпал с фото (ниже {a.min_iou:.2f}) — сетка не записана: не уточнять и не красить', file=sys.stderr)
        return 3
    turned.export(a.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
