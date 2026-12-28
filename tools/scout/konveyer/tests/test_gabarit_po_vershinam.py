"""28.12, урок Несты №6: после чистки осколков в GLB остались заявленные min/max аксессоров (глубина 34,3 см), реально вершины давали 23,5 см → k неверный.
Габарит для k и сверки — по самим вершинам (с матрицами узлов); заявленные min/max — только когда вершин не прочитать (сжатие)."""
import json
import os
import struct
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import mesh_c_glb as G  # noqa: E402
from tools.scout.konveyer import forma_zamechanie as FZ  # noqa: E402
from tools.scout.konveyer import na_polu as NP  # noqa: E402
from tools.scout.konveyer import sverka_razmera as SR  # noqa: E402

REAL = (0.8, 1.9, 0.235)                                        # Ш × В × Г модели без осколка, м
USTAREVSHIJ = (0.8, 1.9, 0.343)                                 # что заявлено в файле: глубина с осколком (Неста: 34,3 вместо 23,5)


def korobka(x, y, z):
    return [[sx * x / 2, sy * y / 2, sz * z / 2] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]


def zapisat(path, verts, zayavleno, *, comp=5126, normalized=False, uzel=None, meshopt=False):
    """GLB с настоящей бинарной частью (вершины `verts`) и ЗАЯВЛЕННЫМИ min/max `zayavleno` (полуразмеры по осям, м) — они могут врать."""
    data = np.asarray(verts, dtype={5126: '<f4', 5122: '<i2'}[comp]).tobytes()
    data += b'\0' * (-len(data) % 4)
    h = np.array(zayavleno, float) / 2
    mn, mx = list(-h), list(h)
    if normalized:
        mn, mx = [int(round(v)) for v in -h * 32767], [int(round(v)) for v in h * 32767]
    acc = {'bufferView': 0, 'componentType': comp, 'count': len(verts), 'type': 'VEC3', 'min': mn, 'max': mx}
    if normalized:
        acc['normalized'] = True
    j = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{**(uzel or {}), 'mesh': 0}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}], 'accessors': [acc],
         'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(data)}], 'buffers': [{'byteLength': len(data)}]}
    if meshopt:
        j['bufferViews'][0]['extensions'] = {'EXT_meshopt_compression': {}}
    G.write_glb(path, j, struct.pack('<I4s', len(data), b'BIN\x00') + data)
    return j, data


def blizko(a, b, tol=1e-4):
    return np.allclose(np.array(a, float), np.array(b, float), atol=tol)


def test_extent_po_vershinam_a_ne_po_zayavlennym(tmp_path):
    j, data = zapisat(str(tmp_path / 'a.glb'), korobka(*REAL), USTAREVSHIJ)
    assert blizko(G.extent(j, data), REAL), G.extent(j, data)                      # вершины: глубина 0,235
    assert blizko(G.extent(j), USTAREVSHIJ), 'без бинарной части — по заявленным, как раньше'


def test_granicy_vershin_uzel_povorot_masshtab(tmp_path):
    """Матрица узла применяется к вершинам: масштаб 2 и поворот на 90° вокруг Y меняют местами ширину и глубину."""
    uzel = {'rotation': [0, 0.70710678, 0, 0.70710678], 'scale': [2, 2, 2]}
    j, data = zapisat(str(tmp_path / 'u.glb'), korobka(*REAL), USTAREVSHIJ, uzel=uzel)
    assert blizko(G.extent(j, data), (REAL[2] * 2, REAL[1] * 2, REAL[0] * 2)), G.extent(j, data)


def test_granicy_vershin_kvantovanie_int16(tmp_path):
    verts = [[sx * 32767, sy * 16384, sz * 8192] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    j, data = zapisat(str(tmp_path / 'q.glb'), verts, (3.0, 3.0, 3.0), comp=5122, normalized=True, uzel={'scale': [0.5, 0.5, 0.5]})
    assert blizko(G.extent(j, data), (1.0, 0.5, 0.25), 1e-3), G.extent(j, data)


def test_szhatye_vershiny_ne_prochitat_zayavlennye(tmp_path):
    j, data = zapisat(str(tmp_path / 's.glb'), korobka(*REAL), USTAREVSHIJ, meshopt=True)
    assert G.granicy_vershin(j, data) is None
    assert blizko(G.extent(j, data), USTAREVSHIJ), 'сжатие — читать нечего, берём заявленные'


def test_cikl_uzlov_ne_visit(tmp_path):
    j, data = zapisat(str(tmp_path / 'c.glb'), korobka(*REAL), REAL)
    j['nodes'] = [{'children': [1]}, {'children': [0], 'mesh': 0}]
    assert G.granicy_vershin(j, data) is None
    p = str(tmp_path / 'cikl.glb')
    G.write_glb(p, j, struct.pack('<I4s', len(data), b'BIN\x00') + data)
    with pytest.raises(ValueError):
        NP.granicy_fakt(p)


def test_granicy_fakt_i_sverka_razmera_po_vershinam(tmp_path):
    p = str(tmp_path / 'nesta.glb')
    zapisat(p, korobka(*REAL), USTAREVSHIJ)
    lo, hi = NP.granicy_fakt(p)
    assert blizko(hi - lo, REAL), hi - lo
    assert blizko(NP.granicy(NP._chitat(p)[0])[1] - NP.granicy(NP._chitat(p)[0])[0], USTAREVSHIJ), 'заявленные — как были (запасной путь)'
    gab = SR.gabarit(p)
    assert gab == [80.0, 190.0, 23.5], gab                                           # не 34,3
    assert SR.sravnit(gab, [80, 190, 23.5])[0] == 'sovpal'


def test_forma_zamechanie_gabarit_po_vershinam(tmp_path):
    p = str(tmp_path / 'f.glb')
    zapisat(p, korobka(*REAL), USTAREVSHIJ)
    assert blizko(FZ.gabarit_glb(p), REAL), FZ.gabarit_glb(p)


def test_bez_vershin_v_fajle_zayavlennye_kak_ranshe(tmp_path):
    """Старые синтетические GLB без бинарной части (границы заданы, вершин нет): запасной путь по заявленным min/max."""
    j = {'asset': {'version': '2.0'}, 'scenes': [{'nodes': [0]}], 'scene': 0, 'nodes': [{'mesh': 0}], 'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
         'accessors': [{'componentType': 5126, 'count': 8, 'type': 'VEC3', 'min': [-0.4, -0.95, -0.17], 'max': [0.4, 0.95, 0.17]}]}
    p = str(tmp_path / 'b.glb')
    G.write_glb(p, j, b'\x00\x00\x00\x00BIN\x00')
    assert SR.gabarit(p) == [80.0, 190.0, 34.0]
    assert blizko(FZ.gabarit_glb(p), (0.8, 1.9, 0.34))


def test_mesh_c_dims_k_po_vershinam_a_ne_po_ustarevshim(tmp_path):
    """Масштаб под карточку (mesh_c_dims.apply) считается по вершинам: модель уже в размере карточки → множитель 1, а не 0,69 по заявленной глубине."""
    import mesh_c_dims as D  # noqa: PLC0415
    src, dst = str(tmp_path / 'a.glb'), str(tmp_path / 'b.glb')
    zapisat(src, korobka(*REAL), USTAREVSHIJ)
    r = D.apply(src, dst, (80.0, 23.5, 190.0))                                      # Дл × Гл × В, см
    assert r['ok'] and blizko(r['scale'], [1.0, 1.0, 1.0], 1e-3), r


def test_granicy_vershin_sdvig_uzla_v_mirovoj_ramke(tmp_path):
    """Сдвиг узла попадает в мировые границы (низ и верх), а не только размах: по ним модель потом ставят на пол."""
    j, data = zapisat(str(tmp_path / 't.glb'), korobka(*REAL), USTAREVSHIJ, uzel={'translation': [1.0, 2.0, 3.0]})
    lo, hi = G.granicy_vershin(j, data)
    assert blizko(lo, (1 - REAL[0] / 2, 2 - REAL[1] / 2, 3 - REAL[2] / 2)) and blizko(hi, (1 + REAL[0] / 2, 2 + REAL[1] / 2, 3 + REAL[2] / 2)), (lo, hi)


def test_granicy_vershin_vlozhennyj_uzel_roditel_masshtab_i_sdvig(tmp_path):
    """Как корень proporcii-kartochki в mesh_c_dims: родитель с масштабом и сдвигом, меш — у ребёнка; матрицы перемножаются."""
    j, data = zapisat(str(tmp_path / 'v.glb'), korobka(*REAL), USTAREVSHIJ)
    j['nodes'] = [{'children': [1], 'scale': [2.0, 2.0, 2.0], 'translation': [5.0, 0.0, 0.0]}, {'mesh': 0, 'translation': [1.0, 0.0, 0.0]}]
    lo, hi = G.granicy_vershin(j, data)
    cx = 5.0 + 2.0 * 1.0                                                           # центр ребёнка: сдвиг родителя + масштаб × сдвиг ребёнка
    assert blizko(lo, (cx - REAL[0], -REAL[1], -REAL[2])) and blizko(hi, (cx + REAL[0], REAL[1], REAL[2])), (lo, hi)


def test_granicy_vershin_neskolko_meshej_obe_granicy(tmp_path):
    """Три узла с мешем: крайние — первый (низ по X) и второй (верх по Y); последний узел внутри — не должен подменять ни низ, ни верх."""
    j, data = zapisat(str(tmp_path / 'm.glb'), korobka(*REAL), USTAREVSHIJ)
    j['nodes'] = [{'mesh': 0, 'translation': [-1.0, 0.0, 0.0]}, {'mesh': 0, 'translation': [1.0, 3.0, 0.0]}, {'mesh': 0, 'translation': [0.0, 1.0, 0.0]}]
    j['scenes'] = [{'nodes': [0, 1, 2]}]
    lo, hi = G.granicy_vershin(j, data)
    assert blizko(lo, (-1 - REAL[0] / 2, -REAL[1] / 2, -REAL[2] / 2)) and blizko(hi, (1 + REAL[0] / 2, 3 + REAL[1] / 2, REAL[2] / 2)), (lo, hi)


def test_draco_vershin_ne_prochitat(tmp_path):
    j, data = zapisat(str(tmp_path / 'd.glb'), korobka(*REAL), USTAREVSHIJ)
    j['meshes'][0]['primitives'][0]['extensions'] = {'KHR_draco_mesh_compression': {}}
    assert G.granicy_vershin(j, data) is None
    assert blizko(G.extent(j, data), USTAREVSHIJ), 'draco — читать нечего, берём заявленные'
