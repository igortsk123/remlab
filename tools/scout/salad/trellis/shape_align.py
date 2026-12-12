#!/usr/bin/env python3
"""Чужая сетка (Hunyuan) → кадр фото и обратно (T-20261212-18, конвейер 3; рецепт владельца §4 п. 1–2).

ЧТО ДЕЛАЕТ. Direct3D-V3 уточняет сетку по фото, только если она стоит так, как предмет на фото, а Hunyuan отдаёт «лицом вперёд». Здесь тот же поиск позы, что у покраски
(`worker_trellis.fit_photo`: поворот, наклон, «верх», IoU силуэта), поворот вершин и обратный поворот после уточнения — конечная модель остаётся в своих осях.

    shape_align.py --mesh форма.glb --photo товар.rgba.png --out повёрнутая.glb --pose поза.json
    shape_align.py --restore уточнённая.glb --pose поза.json --out готовая.glb

КОД ВЫХОДА: 0 — готово; 3 — силуэт не совпал с фото (IoU ниже ворот, повёрнутая сетка не пишется: не уточнять и не красить); 2 — ошибка входа.
"""
import argparse
import json
import sys

import numpy as np

import worker_trellis as W

FOV_RAD = 0.35          # камера поиска позы (≈20°): масштаб фото подбирается самим поиском, перспектива на выбор поворота почти не влияет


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
    fit = W.fit_photo(mesh.vertices, mesh.faces, W.crop_square_rgba(rgba), fov, dist)
    R = W.rot_x(fit['pitch_deg']) @ W.rot_y(fit['yaw_deg']) @ W.rot_x(fit['up_deg'])          # тот же порядок, что в `to_cube`
    pose = {'yaw_deg': fit['yaw_deg'], 'pitch_deg': fit['pitch_deg'], 'up_deg': fit['up_deg'], 'iou': round(float(fit['iou']), 4),
            'iou_by_yaw': fit.get('iou_by_yaw'), 'iou_by_up': fit.get('iou_by_up'), 'fov_rad': fov, 'R': np.asarray(R).tolist()}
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
