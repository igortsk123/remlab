#!/usr/bin/env python3
"""Рендер 3D-модели товара БЕЗ видеокарты: свой растеризатор на numpy.

Зачем свой: на fal рендера готовых моделей нет (проверено 2026-08-05 — там только «фото → модель»),
а на машине разработки нет ни видеокарты, ни OpenGL. Треугольный z-буфер на numpy обходится без
драйверов: модель товара рендерится под НУЖНЫМ УГЛОМ и вставляется в наш коллаж.

Части модели рендерятся ПО ОТДЕЛЬНОСТИ: при склейке теряются текстурные координаты, и столешница
выходила чёрной.

  ~/venvs/scout/bin/python mesh_render.py model.glb --yaw 155 --out t.png
"""
import contextlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile

import numpy as np
import trimesh
from PIL import Image

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import glb_teksturi as GT  # noqa: E402     # AVIF/WebP-текстуры → совместимая копия для trimesh (Z167-n21)


# СЖАТЫЕ МОДЕЛИ (директор 14.12): конвейер отдаёт GLB с EXT_meshopt_compression + KHR_mesh_quantization + KHR_texture_transform. Браузер их читает, trimesh — нет:
# модель выходила ПУСТОЙ, фото с ней не собиралось. Распаковывает декодер meshoptimizer (`gltfpack -noq`, ставит `tools/ops/ustanovit_gltfpack.py`); сдвиг и масштаб
# текстуры trimesh не знает — переносим их в развёртку сами.
NUZHEN_DEKODER = ('EXT_meshopt_compression', 'KHR_mesh_quantization', 'KHR_texture_transform')


def gltfpack_put() -> str | None:
    p = os.environ.get('GLTFPACK') or os.path.expanduser('~/.local/bin/gltfpack')
    return p if os.path.isfile(p) else shutil.which('gltfpack')


def glb_json(path) -> dict:
    """JSON-часть GLB; не GLB — пусто."""
    with open(path, 'rb') as f:
        head = f.read(20)
        if len(head) < 20 or head[:4] != b'glTF' or head[16:20] != b'JSON':
            return {}
        return json.loads(f.read(struct.unpack('<I', head[12:16])[0]))


def _sdvig_tekstur_v_razvertku(path: str) -> None:
    """KHR_texture_transform основной текстуры → прямо в UV (после `gltfpack -noq` они float; правим байты на месте, файл временный)."""
    with open(path, 'rb') as f:
        b = bytearray(f.read())
    n = struct.unpack_from('<I', b, 12)[0]
    j = json.loads(b[20:20 + n])
    sdelano: dict = {}
    for mesh in j.get('meshes', []):
        for pr in mesh.get('primitives', []):
            mat = j['materials'][pr['material']] if 'material' in pr else {}
            tex = (mat.get('pbrMetallicRoughness') or {}).get('baseColorTexture') or {}
            t = (tex.get('extensions') or {}).get('KHR_texture_transform')
            if not t:
                continue
            i = pr['attributes'].get(f'TEXCOORD_{t.get("texCoord", tex.get("texCoord", 0))}')
            kak = (tuple(t.get('offset', (0, 0))), tuple(t.get('scale', (1, 1))))
            if i is None or t.get('rotation') or sdelano.get(i, kak) != kak:
                raise ValueError('сдвиг текстуры, который загрузчик не умеет (поворот, нет развёртки или она общая с другим сдвигом)')
            if i in sdelano:
                continue
            sdelano[i] = kak
            a = j['accessors'][i]
            v = j['bufferViews'][a['bufferView']]
            if a['componentType'] != 5126 or a['type'] != 'VEC2':
                raise ValueError('развёртка после распаковки не float')
            nachalo = 20 + n + 8 + v.get('byteOffset', 0) + a.get('byteOffset', 0)
            uv = np.ndarray((a['count'], 2), '<f4', buffer=b, offset=nachalo, strides=(v.get('byteStride') or 8, 4))
            uv[:] = uv * np.asarray(kak[1], np.float32) + np.asarray(kak[0], np.float32)
    if sdelano:
        with open(path, 'wb') as f:
            f.write(b)


@contextlib.contextmanager
def chitaemyj(path):
    """→ путь к той же модели, который читает trimesh: сжатую распаковываем во временный файл, обычную отдаём как есть."""
    j = glb_json(path) if str(path).lower().endswith('.glb') and os.path.isfile(path) else {}
    used = set(j.get('extensionsUsed') or []) | set(j.get('extensionsRequired') or [])
    nuzhna_sovm = bool(used & set(GT.NASHI))                 # AVIF/WebP: trimesh их не читает, браузер читает — службе фото отдаём СОВМЕСТНУЮ копию (текстуры → PNG), файл не трогаем
    if not nuzhna_sovm and not set(j.get('extensionsUsed') or []) & set(NUZHEN_DEKODER):
        yield path
        return
    with tempfile.TemporaryDirectory(prefix='glb-') as td:
        if nuzhna_sovm:
            sovm = os.path.join(td, 'sovmestnaya.glb')
            with open(path, 'rb') as f, open(sovm, 'wb') as g:
                g.write(GT.sovmestnaya_kopiya(f.read()))
            path = sovm
            if not set(glb_json(path).get('extensionsUsed') or []) & set(NUZHEN_DEKODER):
                yield path
                return
        exe = gltfpack_put()
        if not exe:
            raise RuntimeError('модель сжата meshopt, а декодера gltfpack нет (GLTFPACK или ~/.local/bin/gltfpack)')
        out = os.path.join(td, 'flat.glb')
        r = subprocess.run([exe, '-i', str(path), '-o', out, '-noq', '-km'], capture_output=True, text=True, timeout=300)
        if r.returncode or not os.path.isfile(out):
            raise RuntimeError(f'gltfpack не распаковал {os.path.basename(str(path))}: {(r.stderr or r.stdout)[-200:]}')
        _sdvig_tekstur_v_razvertku(out)
        yield out


def load_parts(path: str) -> list:
    """GLB → список частей со своими текстурами, вписанных в единичный куб."""
    with chitaemyj(path) as p:
        scene = trimesh.load(p, force='scene')
    if hasattr(scene, 'geometry'):
        parts = []
        for name, geom in scene.geometry.items():
            # без `geom.copy()` (T-20261118-10/3): сцена `trimesh.load` одноразовая и дальше не используется, каждая геометрия берётся один раз — копия (глубокая, вместе с декодом и копией
            # текстуры) стоила ≈0,15–0,3 с на меш и только удваивала память; текстура остаётся «ленивой» и декодируется там, где её читают
            g = geom
            try:
                g.apply_transform(scene.graph.get(name)[0])
            except Exception:  # noqa: BLE001 — часть без трансформа берём как есть
                pass
            parts.append(g)
    else:
        parts = [scene]
    allv = np.vstack([np.asarray(p.vertices, np.float64) for p in parts])
    centre = (allv.max(axis=0) + allv.min(axis=0)) / 2
    scale = 1.0 / max((allv.max(axis=0) - allv.min(axis=0)).max(), 1e-6)
    for p in parts:
        p.apply_translation(-centre)
        p.apply_scale(scale)
    return parts


# ЛЁГКИЕ КОПИИ МЕШЕЙ ДЛЯ ЭСКИЗА (план draft-render-speed, 02.09). Замер: в сцене 320 000
# треугольников (8 предметов по 40 000), растеризация на Python съедает 10 из 11,6 секунд кадра.
# Для эскиза 960×640 такая плотность бессмысленна. Упрощение до ~10 тыс. даёт ×3 и стоит 0,03 с
# на меш — дешевле любого железа.
#
# ГЛАВНАЯ ЛОВУШКА: наши меши ТЕКСТУРНЫЕ, а `simplify_quadric_decimation` возвращает
# плоско-серый `ColorVisuals` — цвет теряется целиком (в замере 18 % изменившихся пикселей
# на ЛЮБОМ уровне упрощения, то есть портилась не форма, а окраска). Поэтому UV переносим сами
# на ближайшую исходную вершину и ОСТАВЛЯЕМ ТОТ ЖЕ материал: он и хранит картинку
# (`PBRMaterial.baseColorTexture`).
LITE_FACES = int(os.environ.get('MESH_LITE_FACES', 10000))   # цель по граням на часть
LITE_MIN = 2500
# ГРАНИЦЫ ОБОЛОЧКИ ПРИ УПРОЩЕНИИ НЕ ТРОГАЕМ (владелец 02.09: «на диване проплешины»).
# Меши товаров НЕ замкнуты (у дивана 6156 открытых рёбер): упрощатель схлопывал вершины на
# открытой границе, соседние куски расходились, и в щель было видно стену. Замер на одной сцене:
# дырок внутри предметов 1425 → 63 (уровень полного меша), время кадра то же (14,1 → 14,2 с),
# граней столько же (9999 → 10000). Это и есть настоящее лечение «проплешин» — заплатки в кадре
# после этого добирают единицы пикселей, а не тысячи.
LITE_BORDER = os.environ.get('MESH_LITE_BORDER', '1') == '1'
LITE_CAP = float(os.environ.get('MESH_LITE_CAP', '1.6'))   # во сколько раз выше цели ещё терпим                                              # мельче не трогаем — нечего экономить
# ТЕКСТУРА ВАЖНЕЕ СКОРОСТИ (T-20261105-51/2; включён по умолчанию с T-51/3 — ведущий принял лист «было/стало»: на кроватях
# пятна уходят полностью, у гостиной меняется 4 меша из 25, эскиз гостиной ~+33 % времени, кэш по ключу; выкл — =0):
# у меша с текстурой упрощение без защиты границы тянет UV через швы атласа — на эскизе пятна чужого цвета (кровати
# спальни Барроу и Юген: полный GLB чистый, пятна только в эскизной копии). Такой меш рисуем полным: дольше, но верно.
LITE_TEXTURE_SAFE = os.environ.get('LITE_TEXTURE_SAFE', '1') == '1'
_LITE_CACHE: dict = {}


def lite_parts(path: str, target: int | None = None) -> list:
    """Части меша, упрощённые под эскиз, с сохранением текстуры."""
    target = int(target or LITE_FACES)
    key = (path, target, LITE_BORDER, LITE_TEXTURE_SAFE)   # флаги обязаны быть в ключе (нашёл Codex 02.09)
    if key in _LITE_CACHE:
        return _LITE_CACHE[key]
    parts = load_parts(path)
    out = []
    for m in parts:
        n = len(m.faces)
        if n <= max(LITE_MIN, target):
            out.append(m)
            continue
        try:
            import fast_simplification as _fs
            V = np.asarray(m.vertices, np.float32)
            F = np.asarray(m.faces, np.int32)
            red = max(0.05, 1.0 - target / n)
            uv = getattr(getattr(m, 'visual', None), 'uv', None)
            mat = getattr(getattr(m, 'visual', None), 'material', None)
            # UV ПЕРЕНОСИМ ТЕМИ ЖЕ СХЛОПЫВАНИЯМИ, что и вершины (владелец 02.09: «на диване
            # проплешины»). Прежний способ — брать координату у БЛИЖАЙШЕЙ исходной вершины —
            # местами попадал в соседний кусок текстурного атласа, и на модели появлялись пятна
            # чужого цвета. Упрощатель умеет вернуть последовательность схлопываний; прогоняем
            # по ней массив UV (дополненный до трёх столбцов) — получаем те же координаты, что
            # и у полного меша, без догадок о близости.
            border = LITE_BORDER
            if border:
                # ПРЕДОХРАНИТЕЛЬ ПО ВЕСУ (нашёл Codex 02.09). У части моделей граница — это почти
                # весь меш (до 70 % вершин граничные, сотни отдельных оболочек), и с её
                # сохранением упрощать нечего: замер по 44 мешам кэша — у четырёх выходило
                # 18–25 тысяч граней вместо 10 тысяч, и растеризация этого предмета дорожала в
                # 2,5 раза. Такие меши упрощаем по-старому: щели у них добьёт заплатка кадра,
                # зато обещание «5 секунд на кадр» остаётся честным.
                probe = _fs.simplify(V, F, target_reduction=red, preserve_border=True)[1]
                if len(probe) > LITE_CAP * max(target, 1):
                    if LITE_TEXTURE_SAFE and uv is not None and mat is not None:
                        print(f'  {os.path.basename(path)}: граница не даёт ужать ({len(probe)} граней), '
                              f'у меша текстура — рисую полный ({n} граней)')
                        out.append(m)
                        continue
                    border = False
                    print(f'  {os.path.basename(path)}: граница не даёт ужать '
                          f'({len(probe)} граней) — упрощаю без неё')
            if uv is not None and mat is not None:
                vv, ff, coll = _fs.simplify(V, F, target_reduction=red, return_collapses=True,
                                            preserve_border=border)
                uv3 = np.column_stack([np.asarray(uv, np.float32),
                                       np.zeros(len(uv), np.float32)]).astype(np.float32)
                uvv = np.asarray(_fs.replay_simplification(uv3, F, coll)[0])[:, :2]
                nm = trimesh.Trimesh(vertices=np.asarray(vv), faces=np.asarray(ff), process=False)
                nm.visual = trimesh.visual.TextureVisuals(uv=uvv, material=mat)
            else:                                   # текстуры нет — переносим цвета граней
                vv, ff = _fs.simplify(V, F, target_reduction=red, preserve_border=border)
                nm = trimesh.Trimesh(vertices=np.asarray(vv), faces=np.asarray(ff), process=False)
                try:
                    nm.visual = m.visual.copy()
                except Exception:  # noqa: BLE001
                    pass
            out.append(nm)
        except Exception as e:  # noqa: BLE001 — не упростили: рисуем как есть, но не молча
            print(f'  меш не упрощён ({str(e)[:60]}) — рисуем полный')
            out.append(m)
    _LITE_CACHE[key] = out
    return out


def texture_of(mesh):
    """Картинка текстуры и UV вершин, если они есть."""
    vis = getattr(mesh, 'visual', None)
    uv = getattr(vis, 'uv', None)
    mat = getattr(vis, 'material', None)
    img = getattr(mat, 'baseColorTexture', None) if mat is not None else None
    if img is None and mat is not None:
        img = getattr(mat, 'image', None)
    if uv is None or img is None:
        return None, None
    return np.asarray(img.convert('RGB')), np.asarray(uv, np.float32)


def flat_colors(mesh) -> np.ndarray:
    """Запасной цвет граней, если текстуры нет."""
    vis = getattr(mesh, 'visual', None)
    try:
        fc = getattr(vis, 'face_colors', None)
        if fc is not None:
            return np.asarray(fc)[:, :3].astype(np.float32)
        vc = getattr(vis, 'vertex_colors', None)
        if vc is not None:
            return np.asarray(vc)[:, :3].astype(np.float32)[mesh.faces].mean(axis=1)
    except Exception:  # noqa: BLE001
        pass
    return np.full((len(mesh.faces), 3), 175.0, np.float32)


def render(parts, yaw_deg: float, pitch_deg: float = 18.0,
           size: tuple[int, int] = (900, 900), light=(0.35, 0.7, 0.9),
           flat: tuple[int, int, int] | None = None) -> Image.Image:
    """Ортографический рендер с общим z-буфером. RGBA, фон прозрачный.

    `flat` — залить одним цветом вместо текстуры: нужен для СХЕМЫ, где важна форма и место
    предмета, а внешний вид модель берёт с эталона (владелец, 2026-08-05).
    """
    if not isinstance(parts, (list, tuple)):
        parts = [parts]
    W, H = size
    cy, sy = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    cp, sp = math.cos(math.radians(pitch_deg)), math.sin(math.radians(pitch_deg))
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], np.float32)
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], np.float32)
    rot = ry.T @ rx.T

    allp = np.vstack([np.asarray(m.vertices, np.float32) @ rot for m in parts])
    span = max(np.ptp(allp[:, 0]), np.ptp(allp[:, 1])) * 1.08 or 1.0
    ox, oy = allp[:, 0].mean(), allp[:, 1].mean()

    img = np.zeros((H, W, 3), np.float32)
    zbuf = np.full((H, W), -1e9, np.float32)
    alpha = np.zeros((H, W), bool)
    key = np.array(light, np.float32) / np.linalg.norm(light)

    for mesh in parts:
        p = np.asarray(mesh.vertices, np.float32) @ rot
        f = np.asarray(mesh.faces, np.int32)
        sx = (p[:, 0] - ox) / span * W + W / 2
        sv = H / 2 - (p[:, 1] - oy) / span * W
        depth = p[:, 2]
        tex, uv = texture_of(mesh)
        cols = flat_colors(mesh)
        n = np.asarray(mesh.face_normals, np.float32) @ rot
        lam = np.clip(np.abs(n @ key), 0.0, 1.0)
        fill = np.clip(np.abs(n[:, 2]), 0.0, 1.0)
        # UNLIT=1 — рендер БЕЗ света: на экран идёт чистый baseColor. Нужен для замера цвета
        # (Codex 01.09): со светом мерка меряет наш же ламберт, а не то, чем модель покрашена.
        shade = (np.ones_like(lam) if os.environ.get('UNLIT') == '1'
                 else (0.55 + 0.5 * lam + 0.2 * fill))[:, None]

        for idx in np.argsort(depth[f].mean(axis=1)):
            a, b, c = f[idx]
            xs = np.array([sx[a], sx[b], sx[c]])
            ys = np.array([sv[a], sv[b], sv[c]])
            x0, x1 = int(max(0, xs.min())), int(min(W - 1, xs.max()) + 1)
            y0, y1 = int(max(0, ys.min())), int(min(H - 1, ys.max()) + 1)
            if x1 <= x0 or y1 <= y0:
                continue
            det = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(det) < 1e-9:
                continue
            gy, gx = np.mgrid[y0:y1, x0:x1]
            w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / det
            w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / det
            w2 = 1 - w0 - w1
            inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
            if not inside.any():
                continue
            z = w0 * depth[a] + w1 * depth[b] + w2 * depth[c]
            sub = zbuf[y0:y1, x0:x1]
            upd = inside & (z > sub)
            if not upd.any():
                continue
            sub[upd] = z[upd]
            if flat is not None:
                col = np.repeat(np.array(flat, np.float32)[None, :], inside.size, axis=0)
                col = col.reshape(inside.shape + (3,)) * shade[idx]
                img[y0:y1, x0:x1][upd] = np.clip(col[upd], 0, 255)
            elif tex is not None:
                th, tw = tex.shape[:2]
                u = w0 * uv[a, 0] + w1 * uv[b, 0] + w2 * uv[c, 0]
                vv = w0 * uv[a, 1] + w1 * uv[b, 1] + w2 * uv[c, 1]
                tx = np.clip((u % 1.0) * (tw - 1), 0, tw - 1).astype(int)
                ty = np.clip((1.0 - (vv % 1.0)) * (th - 1), 0, th - 1).astype(int)
                col = tex[ty, tx].astype(np.float32) * shade[idx]
                img[y0:y1, x0:x1][upd] = np.clip(col[upd], 0, 255)
            else:
                img[y0:y1, x0:x1][upd] = np.clip(cols[idx] * shade[idx], 0, 255)
            alpha[y0:y1, x0:x1] |= upd

    return Image.fromarray(np.dstack([img.astype(np.uint8),
                                      (alpha * 255).astype(np.uint8)]), 'RGBA')


def pochemu_ne_otkroetsya(path: str) -> str:
    """'' — служба фото модель откроет (тем же загрузчиком: есть грани, текстура читается); иначе причина. Ворота выкладки (`mesh_publish`)."""
    try:
        j = glb_json(path)
        if not j:
            return 'не GLB'
        chuzhoe = {'KHR_texture_basisu', 'KHR_draco_mesh_compression'} & set(j.get('extensionsRequired') or [])      # AVIF/WebP читаем через совместимую копию (`chitaemyj`)
        if chuzhoe:
            return f'загрузчик службы не читает {", ".join(sorted(chuzhoe))}'
        parts = load_parts(path)
        if not sum(len(getattr(p, 'faces', [])) for p in parts):
            return 'в модели нет граней'
        if j.get('images') and not any(texture_of(p)[0] is not None for p in parts):
            return 'текстура не прочиталась'
    except Exception as e:  # noqa: BLE001 — любая причина не открыть = не публиковать
        return f'{type(e).__name__}: {str(e)[:160]}'
    return ''


def main() -> None:
    if sys.argv[1] == '--proverit':                                  # по строке на модель: путь<таб>причина (пусто — откроется)
        for p in sys.argv[2:]:
            print(f'{p}\t{pochemu_ne_otkroetsya(p)}', flush=True)
        return
    path = sys.argv[1]
    yaw = float(sys.argv[sys.argv.index('--yaw') + 1]) if '--yaw' in sys.argv else 30.0
    pitch = float(sys.argv[sys.argv.index('--pitch') + 1]) if '--pitch' in sys.argv else 18.0
    out = sys.argv[sys.argv.index('--out') + 1] if '--out' in sys.argv else 'render.png'
    parts = load_parts(path)
    print(f'частей {len(parts)}, граней {sum(len(p.faces) for p in parts)}')
    render(parts, yaw, pitch).save(out)
    print(out)


if __name__ == '__main__':
    main()
