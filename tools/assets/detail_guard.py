#!/usr/bin/env python3
"""Сторож мелких деталей при сжатии модели (T-20261211-szhatie, П1.261, модели 75).

ЗАЧЕМ. Сжатие геометрии (gltfpack `-si`) режет грани по «ошибке 1 % габарита» и не знает, что это ручка: у тумбы Торвалль верхняя ручка
(≈1,5 см на 90 см) была в сырой модели и пропала после `-si 0.5`, у Морриса бледнели канавки. Модель — один цельный кусок, «связных
кусков» в ней нет, поэтому деталь ищем по ОТКЛОНЕНИЮ: точки поверхности до сжатия, от которых до поверхности после сжатия дальше допуска,
склеиваем в пятна; пятно с площадью не меньше порога — потерянная деталь (размер, на сколько срезана, где по высоте).

ПРАВИЛО НА ВСЕ ТОВАРЫ, без ID: `shrink_keep_details` берёт самую густую копию, что влезает в предел файла И не потеряла детали; не нашлось —
отказ с названием пропавшей детали. Допуск и порог площади — `RULES` ниже, в одном месте.

  detail_guard.py <до.glb> <после.glb>      → JSON со списком потерянных деталей; код 1 — есть потери
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

RULES = {
    'tol_rel': 0.004,          # допуск отклонения — доля габарита (0,4 %: у модели 90 см — 3,6 мм); ниже — это не деталь, а шум сжатия
    'tol_floor_x': 3.0,        # …но не меньше 3 шагов выборки точек «после» (иначе меряем собственный шаг сетки)
    'min_area_cm2': 0.6,       # пятно меньше — не деталь (волосок сетки); ручка 1,5 см даёт ≈ 1,8 см², канавка ≥ 1 см²
    'samples_before': 300_000,
    'samples_after': 700_000,
    'seed': 7,
    'ratios': (1.0, 0.7, 0.5, 0.35, 0.25, 0.12, 0.06),   # доли граней по убыванию: 1.0 — только упаковка без упрощения
    'errors': (0.01, 0.004, 0.0015),                       # gltfpack -se по очереди: строже — деталь живёт дольше
}
GLTFPACK = os.path.expanduser('~/.local/bin/gltfpack')


def _flat(path: str, tmpdir: str) -> str:
    """GLB без meshopt/квантования (gltfpack -noq) — trimesh читает любое после этого."""
    with open(path, 'rb') as f:
        head = f.read(20)
        n = int.from_bytes(head[12:16], 'little') if len(head) == 20 else 0
        js = f.read(n) if head[16:20] == b'JSON' else b''
    if js and b'EXT_meshopt_compression' not in js and b'KHR_mesh_quantization' not in js:
        return path                                      # обычный GLB — gltfpack не нужен
    exe = GLTFPACK if os.path.exists(GLTFPACK) else shutil.which('gltfpack')
    if not exe:
        raise RuntimeError('gltfpack не найден — детали не проверить')
    out = os.path.join(tmpdir, os.path.basename(path) + '.flat.glb')
    r = subprocess.run([exe, '-i', path, '-o', out, '-noq'], capture_output=True, text=True, timeout=900)
    if r.returncode or not os.path.exists(out):
        raise RuntimeError('не разобрать ' + os.path.basename(path) + ': ' + (r.stderr or r.stdout)[-200:])
    return out


def _load(path: str, tmpdir: str):
    import trimesh
    sc = trimesh.load(_flat(path, tmpdir), force='scene')
    m = sc.to_geometry() if hasattr(sc, 'to_geometry') else sc.dump(concatenate=True)      # узлы с поворотом/масштабом — в мировые координаты
    return np.asarray(m.vertices, dtype=np.float64), np.asarray(m.faces)


def _sample(V, F, n: int, rng) -> np.ndarray:
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    p = area / area.sum()
    idx = rng.choice(len(F), size=n, p=p)
    u, v = rng.random(n), rng.random(n)
    f = u + v > 1
    u[f], v[f] = 1 - u[f], 1 - v[f]
    return a[idx] + (b[idx] - a[idx]) * u[:, None] + (c[idx] - a[idx]) * v[:, None], float(area.sum())


def describe(pts: np.ndarray, depth: float, ext: float, lo, hi, unit_cm: float, area_cm2: float) -> dict:
    """Имя пятна по месту: высота в долях габарита (Y вверх), размер в см, на сколько срезано."""
    h = (pts[:, 1].mean() - lo[1]) / max(hi[1] - lo[1], 1e-9)
    where = 'верху' if h > 0.66 else 'в середине' if h > 0.33 else 'внизу'
    size = np.ptp(pts, axis=0) * unit_cm
    return {'где': f'{where} (высота {h * 100:.0f} % габарита)', 'размер_см': sorted((round(float(s), 1) for s in size), reverse=True),
            'площадь_см2': round(area_cm2, 1), 'срезано_см': round(depth * unit_cm, 2), 'центр': [round(float(x), 4) for x in pts.mean(0)]}


_BEFORE: dict = {}


def _before(path: str, n: int, seed: int):
    """Выборка точек «до» — один раз на файл (лестница зовёт сторожа по несколько раз с одним «до»); держим одну запись."""
    key = (os.path.abspath(path), os.path.getmtime(path), os.path.getsize(path), n, seed)
    if key not in _BEFORE:
        _BEFORE.clear()
        with tempfile.TemporaryDirectory(prefix='detail-guard-') as td:
            V0, F0 = _load(path, td)
        P0, area0 = _sample(V0, F0, n, np.random.default_rng(seed + 1))
        _BEFORE[key] = (V0.min(0), V0.max(0), float((V0.max(0) - V0.min(0)).max()), P0, area0, len(F0))
    return _BEFORE[key]


def lost_details(before: str, after: str, rules: dict | None = None, unit_cm: float = 100.0) -> dict:
    """→ {'потеряно': [детали], 'допуск_см', 'шаг_см', 'габарит_см', 'граней_до', 'граней_после'}. unit_cm — сантиметров в единице GLB (метр → 100)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    R = dict(RULES, **(rules or {}))
    rng = np.random.default_rng(R['seed'])
    lo, hi, ext, P0, area0, nF0 = _before(before, R['samples_before'], R['seed'])
    with tempfile.TemporaryDirectory(prefix='detail-guard-') as td:
        V1, F1 = _load(after, td)
    P1, area1 = _sample(V1, F1, R['samples_after'], rng)
    F0 = range(nF0)
    step1 = (area1 / len(P1)) ** 0.5
    step0 = (area0 / len(P0)) ** 0.5
    tol = max(R['tol_rel'] * ext, R['tol_floor_x'] * step1)
    d = cKDTree(P1).query(P0, workers=-1)[0]
    far = P0[d > tol]
    dfar = d[d > tol]
    out = []
    if len(far):
        tr = cKDTree(far)
        sp = tr.sparse_distance_matrix(tr, 3 * step0, output_type='coo_matrix')
        n, lab = connected_components(coo_matrix((np.ones(len(sp.row)), (sp.row, sp.col)), shape=(len(far), len(far))), directed=False)
        cell = step0 ** 2 * unit_cm ** 2
        for c in range(n):
            m = lab == c
            area = float(m.sum()) * cell
            if area >= R['min_area_cm2']:
                out.append(describe(far[m], float(dfar[m].max()), ext, lo, hi, unit_cm, area))
    out.sort(key=lambda x: -x['площадь_см2'])
    return {'потеряно': out, 'допуск_см': round(tol * unit_cm, 2), 'шаг_см': round(step1 * unit_cm, 2), 'габарит_см': round(ext * unit_cm, 1),
            'граней_до': int(nF0), 'граней_после': int(len(F1))}


def names(res: dict) -> str:
    return '; '.join(f"деталь {x['размер_см'][0]}×{x['размер_см'][1]} см {x['где']}, срезано {x['срезано_см']} см" for x in res['потеряно'])


def shrink_keep_details(src: str, dst: str, limit: int, rules: dict | None = None, pack=None, guard=None) -> dict:
    """Упаковать `src` → `dst` ≤ `limit` байт, не потеряв детали. Идём от густой копии к редкой; для каждой доли граней — от мягкого `-se`
    к строгому; копия берётся, если влезла И сторож чист. → {ok, ratio, error, bytes, tried:[…], lost:[…]|None}; ok=False — лучшая из влезших
    с потерями записана НЕ в dst (dst не трогаем), в `lost` — названия."""
    R = dict(RULES, **(rules or {}))
    if pack is None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import runtime_mesh as RM
        pack = RM.pack
    guard = guard or (lambda a, b: lost_details(a, b, R))
    tried, lost_last = [], None
    base = dst + '.try.glb'
    for ratio in R['ratios']:
        for err in ((None,) if ratio >= 1.0 else R['errors']):
            ok, msg = pack(src, base, simplify=0.0 if ratio >= 1.0 else ratio, ktx2=False, **({} if err is None else {'error': err}))
            size = os.path.getsize(base) if ok and os.path.exists(base) else None
            row = {'доля': ratio, 'ошибка': err, 'байт': size}
            if not ok or size is None:
                row['сбой'] = str(msg)[:80]
                tried.append(row)
                continue
            if size > limit:
                row['больше предела'] = True
                tried.append(row)
                continue                                   # строже ошибка — файл ещё больше: к следующей доле — но другие ошибки той же доли не легче
            res = guard(src, base)
            row['потеряно'] = len(res['потеряно'])
            tried.append(row)
            if not res['потеряно']:
                shutil.move(base, dst)
                return {'ok': True, 'ratio': ratio, 'error': err, 'bytes': size, 'tried': tried, 'lost': None}
            lost_last = res['потеряно']
    return {'ok': False, 'ratio': None, 'error': None, 'bytes': None, 'tried': tried, 'lost': lost_last}


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    res = lost_details(sys.argv[1], sys.argv[2])
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if res['потеряно']:
        print('ПОТЕРЯНО: ' + names(res), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
