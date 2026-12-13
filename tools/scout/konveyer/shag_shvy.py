#!/usr/bin/env python3
"""Шаг конвейера «ШВЫ» (З15 плана konveyer-75-vse-01; ядро — `fasad_shvy.py`, план `fasad-shvy-kodom-01`): швы фасада корпусной мебели режутся кодом.

Зачем. Генерация (Direct3D, Hunyuan) стирает тонкие линии фасада — щели между дверцами и ящиками. Шаг находит их на фото (тёмные тонкие прямые, только настоящие: оба конца упираются в кромку, другой шов или
светлую стенку ниши/торец ящика), прорезает канавками на передней плоскости формы и сам проверяет «швы на фото = швы на форме». Шов, уже лежащий на ступени формы (край ниши), не режется — это была бы двойная линия.

Вход (`shagi.json`): `glb_forma` (после шага forma) и `rgba`. Выход: `glb_shvy` — ВСЕГДА (дальше цвет читает его): прорезанная форма либо тот же файл без изменений. Паспорт — в числах шага.
Статусы: `proshla` — режем или резать нечего/не вышло (число `shvy_status`: rezano | ne_rezano + причина; форма не хуже входной: любой отказ = форма без изменений, конвейер не останавливается);
`ne_primenyaetsya` — роль не из белого списка `kategorii` (rules/fasad-shvy.json; мягкая мебель, столы, стулья, кровати, стеклянные витрины и т. д.) или форма с текстурой (прорезка меняет топологию, UV не переживает — резать до краски).
Поза (ракурс фото): `poza.json`/`pose.json` в папке товара (`R`, шаг poza/shape_align) или поиск `shape_align.py` рядом (salad/trellis); нет ни того ни другого — `ne_rezano: поза не найдена`.
Правила и пороги — `tools/scout/rules/fasad-shvy.json` (единственное место). Деньги 0 долл., Salad не нужен.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from tools.scout.konveyer import kontrakt as K
except ImportError:                                    # pragma: no cover — файл запускают скриптом
    import kontrakt as K  # type: ignore

PROSHLA, NE_PROSHLA, NE_PROVERENO, NE_PRIMENYAETSYA = K.STATUSY
POSE_IMENA = ('poza.json', 'pose.json')


def _s_teksturoj(glb: str) -> bool:
    """В GLB есть текстура базового цвета (JSON-чанк)."""
    try:
        import trimesh
        sc = trimesh.load(glb, force='scene')
        for g in sc.geometry.values():
            m = getattr(getattr(g, 'visual', None), 'material', None)
            if m is not None and getattr(m, 'baseColorTexture', None) is not None:
                return True
    except Exception:  # noqa: BLE001
        return False
    return False


def _poza(tovar, glb, rgba, td):
    """→ (R 3×3 | None, откуда). R — матрица `turn` из shape_align (форма в своих осях → в ракурс фото)."""
    for im in POSE_IMENA:
        p = os.path.join(tovar.papka, im)
        if os.path.isfile(p):
            try:
                return np.array(json.load(open(p, encoding='utf-8'))['R'], float), im
            except Exception:  # noqa: BLE001
                continue
    sa = os.path.join(SCOUT, 'salad', 'trellis', 'shape_align.py')
    if os.path.isfile(sa):
        pj = os.path.join(td, 'pose.json')
        r = subprocess.run([sys.executable, sa, '--mesh', glb, '--photo', rgba, '--out', os.path.join(td, 'aligned.glb'), '--pose', pj, '--min-iou', '0.5'],
                           capture_output=True, text=True, timeout=900)
        if r.returncode == 0 and os.path.isfile(pj):
            return np.array(json.load(open(pj, encoding='utf-8'))['R'], float), 'shape_align'
    return None, None


def _raskrashennaya(glb: str):
    """Раскрашенная модель для сдвига: один меш из одного куска, узлы без преобразований, несжатые акцессоры. → (разбор | None, причина)."""
    from tools.scout import mesh_c_glb as G
    j, rest = G.read_glb(glb)
    mm = j.get('meshes') or []
    if len(mm) != 1 or len(mm[0]['primitives']) != 1:
        return None, f'кусков {sum(len(m["primitives"]) for m in mm)} ≠ 1'
    if any(not np.allclose(G._local(n), np.eye(4)) for n in j.get('nodes', [])):
        return None, 'узел сцены не единичный'
    pr = mm[0]['primitives'][0]
    at = pr['attributes']
    if 'indices' not in pr or 'POSITION' not in at or j['accessors'][at['POSITION']]['componentType'] != 5126:
        return None, 'нет индексов или позиции не float32'
    b = G.bin_chunk(rest)
    m = {'j': j, 'rest': rest, 'at': at, 'V': G.accessor(j, b, at['POSITION']), 'F': G.accessor(j, b, pr['indices']).astype(np.int64).reshape(-1, 3), 'tekstura': None}
    tex = ((j.get('materials') or [{}])[pr.get('material', 0)].get('pbrMetallicRoughness') or {}).get('baseColorTexture')
    if tex and 'TEXCOORD_0' in at:
        m['tekstura'] = (G.accessor(j, b, at['TEXCOORD_0']), G.image(j, b, tex['index']))
    return m, ''


def _zapisat_na_meste(m: dict, V2, dst: str) -> int:
    """glb байт в байт, кроме позиций, и нормалей (с касательными) у сдвинутых вершин и их соседей. → сколько вершин получили новую нормаль."""
    from tools.scout import mesh_c_glb as G
    from tools.scout.konveyer import fasad_shvy as FS
    j, rest, V, F = m['j'], bytearray(m['rest']), m['V'], m['F']

    def pisat(nazvanie, znach):
        a = j['accessors'][m['at'][nazvanie]]
        bv = j['bufferViews'][a['bufferView']]
        n = znach.shape[1]
        shag = bv.get('byteStride') or 4 * n
        off = 8 + bv.get('byteOffset', 0) + a.get('byteOffset', 0)          # 8 — заголовок бинарного куска
        vid = np.ndarray((len(znach), n), dtype='<f4', buffer=rest, offset=off, strides=(shag, 4))
        vid[:] = znach
        return a

    sdvinuty = np.any(V2 != V, axis=1)
    a = pisat('POSITION', V2.astype('<f4'))
    a['min'], a['max'] = [float(x) for x in V2.astype('<f4').min(0)], [float(x) for x in V2.astype('<f4').max(0)]
    n_norm = 0
    if 'NORMAL' in m['at']:
        _, kopii = np.unique(V, axis=0, return_inverse=True)                # копии одной точки (швы развёртки) получают одну нормаль
        kopii = kopii.reshape(-1)
        sdv_t = np.bincount(kopii, weights=sdvinuty) > 0
        gran = sdv_t[kopii[F]].any(1)
        sosedi = np.zeros(len(sdv_t), bool)
        sosedi[kopii[F[gran]].ravel()] = True
        nado = sosedi[kopii]
        tochki = np.zeros((len(sdv_t), 3))
        tochki[kopii] = V2
        vn = FS._normali(tochki, kopii[F])[kopii]
        b = G.bin_chunk(m['rest'])
        N = G.accessor(j, b, m['at']['NORMAL'])
        if np.median(np.sum(vn[nado] * N[nado], axis=1)) < 0:               # обход граней в файле может быть обратным
            vn = -vn
        N[nado] = vn[nado]
        pisat('NORMAL', N.astype('<f4'))
        if 'TANGENT' in m['at']:
            T = G.accessor(j, b, m['at']['TANGENT'])
            t = T[nado, :3] - np.sum(T[nado, :3] * N[nado], axis=1, keepdims=True) * N[nado]
            dl = np.linalg.norm(t, axis=1, keepdims=True)
            T[nado, :3] = np.where(dl > 1e-6, t / np.maximum(dl, 1e-12), T[nado, :3])
            pisat('TANGENT', T.astype('<f4'))
        n_norm = int(nado.sum())
    G.write_glb(dst, j, bytes(rest))
    return n_norm


def porezat(glb: str, rgba: str, dst: str, rol: str, R_pose, R=None, rabota: str | None = None, sdvig: bool = False) -> dict:
    """Ядро шага без договора: glb → dst (прорезанный; не вышло — dst не пишется). → паспорт fasad_shvy (+ 'shvy_status').
    sdvig — раскрашенная модель: канавки сдвигом вершин; файл остаётся тем же байт в байт, кроме позиций и нормалей/касательных у сдвинутых вершин и соседей."""
    import trimesh
    from PIL import Image
    from tools.scout.konveyer import fasad_shvy as FS
    R = R or FS.rules()
    W = FS._W()
    m = None
    if sdvig:
        m, pochemu = _raskrashennaya(glb)
        if m is None:
            return {'shvy_status': 'ne_rezano', 'status': 'ne_rezano', 'prichina': f'раскрашенная модель: {pochemu}'}
        V, F = m['V'], m['F']
    else:
        parts = trimesh.load(glb, force='scene').dump()
        mesh = parts[0] if len(parts) == 1 else trimesh.util.concatenate(parts)
        V, F = np.asarray(mesh.vertices, np.float64), np.asarray(mesh.faces)
    Rm = np.asarray(R_pose, float)
    V = FS.turn(V, Rm)
    im = Image.open(rgba)
    square = W.crop_square_rgba(im)
    V2, F2, pas = FS.shag(V, F, square, R, os.path.join(rabota, 'preview.png') if rabota else None, sdvig=sdvig, tekstura=m and m['tekstura'])
    pas['vershin_vhod'] = int(len(V))
    if V2 is not None:
        if rabota:
            trimesh.Trimesh(vertices=V2, faces=F2, process=False).export(os.path.join(rabota, 'shvy-kadr.glb'))      # в ракурсе фото — для листа
            trimesh.Trimesh(vertices=V, faces=F, process=False).export(os.path.join(rabota, 'shvy-do-kadr.glb'))
        if sdvig:
            assert len(V2) == len(V) and np.array_equal(F2, F)                  # топология не менялась
            # переносим только СДВИГ (поворот туда-обратно вокруг центра габарита сместил бы всю модель)
            V2m = (m['V'] + (V2 - V) @ Rm).astype(np.float32).astype(np.float64)
            pas['normalej_pereschitano'] = _zapisat_na_meste(m, V2m, dst)
            pas['rezhim'] = 'sdvig'
        else:
            trimesh.Trimesh(vertices=FS.turn(V2, Rm.T), faces=F2, process=False).export(dst)
        pas['razmer_mb'] = round(os.path.getsize(dst) / 1048576, 2)
    pas['shvy_status'] = 'rezano' if V2 is not None else 'ne_rezano'
    return pas


def run(tovar, kontekst):
    t0 = time.time()
    from tools.scout.konveyer import kodom as KD
    if KD.est(tovar):                                                   # зеркало/картина: модель строит код — швов нет
        return KD.propustit(tovar, 'glb_forma', 'glb_shvy', 'швы')
    dst = tovar.novyj_put('glb_shvy')
    try:
        glb = tovar.fayl('glb_forma')
        rgba = tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e), vremya_s=round(time.time() - t0, 2))
    os.makedirs(os.path.dirname(dst), exist_ok=True)

    def ne_rezhem(status, why, chisla):
        shutil.copyfile(glb, dst)                                       # дальше цвет читает glb_shvy: форма как есть
        return K.Rezultat(status=status, prichina=why, chisla=chisla, vyhod={'glb_shvy': dst}, vremya_s=round(time.time() - t0, 2))

    from tools.scout.konveyer import fasad_shvy as FS
    from tools.scout.konveyer import shag_forma as SF
    kar = SF.kartochka(tovar, kontekst)
    rol = (kar.get('role') or '')
    Rr = FS.rules()
    if not FS.kategoriya_podhodit(rol, Rr):
        return ne_rezhem(NE_PRIMENYAETSYA, f'не корпусная: роль «{rol}» вне белого списка kategorii', {'shvy_status': 'ne_primenyaetsya'})
    tekstura = _s_teksturoj(glb)
    if tekstura and not Rr.get('tekstura_sdvigom', True):
        return ne_rezhem(NE_PRIMENYAETSYA, 'форма с текстурой: прорезка меняет топологию — резать до краски', {'shvy_status': 'ne_primenyaetsya', 'tekstura': True})
    td = tempfile.mkdtemp(prefix='shvy-')
    try:
        Rm, otkuda = _poza(tovar, glb, rgba, td)
        if Rm is None:
            return ne_rezhem(PROSHLA, 'швы не режем: поза не найдена (нет poza.json и shape_align)', {'shvy_status': 'ne_rezano', 'prichina': 'поза не найдена'})
        try:
            pas = porezat(glb, rgba, dst, rol, Rm, Rr, td, sdvig=tekstura)
        except Exception as e:  # noqa: BLE001 — шов косметика: сбой = форма как есть, конвейер идёт
            return ne_rezhem(PROSHLA, f'швы не режем: {type(e).__name__}: {str(e)[:120]}', {'shvy_status': 'ne_rezano', 'prichina': f'{type(e).__name__}'})
        pas['poza_iz'] = otkuda
        if pas['shvy_status'] != 'rezano':
            return ne_rezhem(PROSHLA, 'швы не режем: ' + (pas.get('prichina') or '—'), pas)
        return K.Rezultat(status=PROSHLA, prichina=pas.get('somnenie') or '', chisla=json.loads(json.dumps(pas, ensure_ascii=False, default=str)),
                          vyhod={'glb_shvy': dst}, vremya_s=round(time.time() - t0, 2))
    finally:
        shutil.rmtree(td, ignore_errors=True)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description='Шаг «швы» одним файлом: glb_forma + фото → glb_shvy (поза — --pose json с R).')
    ap.add_argument('--mesh', required=True)
    ap.add_argument('--photo', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--pose', required=True)
    ap.add_argument('--rol', required=True)
    a = ap.parse_args(argv)
    from tools.scout.konveyer import fasad_shvy as FS
    Rr = FS.rules()
    if not FS.kategoriya_podhodit(a.rol, Rr):
        print(json.dumps({'status': 'ne_primenyaetsya', 'prichina': 'не корпусная'}, ensure_ascii=False))
        return 3
    pas = porezat(a.mesh, a.photo, a.out, a.rol, json.load(open(a.pose, encoding='utf-8'))['R'], Rr)
    print(json.dumps({k: pas.get(k) for k in ('shvy_status', 'status', 'prichina', 'shvov_foto', 'razmer_mb')}, ensure_ascii=False))
    return 0 if pas['shvy_status'] == 'rezano' else 1


if __name__ == '__main__':
    sys.exit(main())
