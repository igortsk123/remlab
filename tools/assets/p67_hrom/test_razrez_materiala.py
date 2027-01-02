"""Тесты Z4475: razrez_materiala.py на синтетических GLB (куб из двух-трёх деталей одного материала; собираются здесь же), без сети, Blender и реальных моделей.
Запуск (cpu1): python -I -B -m pytest test_razrez_materiala.py -q -p no:cacheprovider. Файлы — только в tmp_path."""
import copy
import json
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'p67_metall'))
import material_parametry as M  # noqa: E402
import razrez_materiala as R  # noqa: E402

# куб: 8 вершин, 12 треугольников (по 2 на грань куба)
VERSHINY = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
TRI = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6), (1, 2, 6), (1, 6, 5), (3, 0, 4), (3, 4, 7)]
FM = {5121: 'B', 5123: 'H', 5125: 'I'}
RZ = {5121: 1, 5123: 2, 5125: 4}


class Kodek:
    """Заглушка кодека meshopt: «сжатый» поток = сырые индексы + 3 байта хвоста (длина не кратна 4 — проверяет выравнивание и сдвиг соседних кусков)."""

    HV = b'XYZ'          # хвост «сжатого» потока; тесты меняют его, чтобы новый поток получился другой длины

    def __init__(self):
        self.vyzovy = []

    def zakodirovat(self, syroj, schet, razmer):
        self.vyzovy.append(('z', schet, razmer))
        return bytes(syroj) + type(self).HV

    def dekodirovat(self, sjatyj, schet, razmer):
        self.vyzovy.append(('d', schet, razmer))
        assert bytes(sjatyj[schet * razmer:]).startswith(b'XYZ')
        return bytes(sjatyj[:schet * razmer])


def mat(name, m=0.0, r=0.6, c=None, **kw):
    d = {'name': name, 'pbrMetallicRoughness': {'metallicFactor': m, 'roughnessFactor': r, 'baseColorFactor': c or [0.5, 0.4, 0.3, 1.0]}}
    d.update(kw)
    return d


def glb(materials, meshes, comp=5123, extra=None, szhat=False):
    """meshes: [[(материал или None, треугольники, mode или None)] — примитивы меша]; вершины общие на весь GLB; картинка после геометрии"""
    binb = b''
    bvs, acc, fb = [], [], [0]

    def kusok(data):
        nonlocal binb
        binb += bytes(-len(binb) % 4)
        bvs.append({'buffer': 0, 'byteOffset': len(binb), 'byteLength': len(data)})
        binb += data
        return len(bvs) - 1

    pos = b''.join(struct.pack('<3f', *v) for v in VERSHINY)
    nor = b''.join(struct.pack('<3f', *(x / 1.7320508 for x in v)) for v in VERSHINY)
    uv = b''.join(struct.pack('<2f', (v[0] + 1) / 2, (v[1] + 1) / 2) for v in VERSHINY)
    for data, tip in ((pos, 'VEC3'), (nor, 'VEC3'), (uv, 'VEC2')):
        acc.append({'bufferView': kusok(data), 'componentType': 5126, 'count': 8, 'type': tip})
    ms = []
    for prims in meshes:
        pp = []
        for mi, tris, mode in prims:
            p = {'attributes': {'POSITION': 0, 'NORMAL': 1, 'TEXCOORD_0': 2}}
            if tris is not None:
                ind = [i for t in tris for i in t]
                syroj = struct.pack('<%d%s' % (len(ind), FM[comp]), *ind)
                if szhat:
                    bi = kusok(Kodek().zakodirovat(syroj, len(ind), RZ[comp]))
                    e = {'buffer': 0, 'byteOffset': bvs[bi]['byteOffset'], 'byteLength': bvs[bi]['byteLength'], 'byteStride': RZ[comp], 'mode': 'TRIANGLES', 'count': len(ind)}
                    bvs[bi] = {'buffer': 1, 'byteOffset': fb[0], 'byteLength': len(syroj), 'target': 34963, 'extensions': {'EXT_meshopt_compression': e}}
                    fb[0] += len(syroj)
                else:
                    bi = kusok(syroj)
                acc.append({'bufferView': bi, 'componentType': comp, 'count': len(ind), 'type': 'SCALAR', 'min': [min(ind)], 'max': [max(ind)]})
                p['indices'] = len(acc) - 1
            if mi is not None:
                p['material'] = mi
            if mode is not None:
                p['mode'] = mode
            pp.append(p)
        ms.append({'primitives': pp})
    kart = b'\x89PNG' + bytes(200000)        # как у настоящей модели: текстура тяжелее JSON, иначе +2 % на крошечном кубе не держатся
    img = kusok(kart)
    js = {'asset': {'version': '2.0'}, 'materials': materials, 'meshes': ms, 'accessors': acc, 'bufferViews': bvs,
          'images': [{'bufferView': img, 'mimeType': 'image/png'}], 'textures': [{'source': 0}],
          'nodes': [{'mesh': 0}], 'scenes': [{'nodes': [0]}], 'scene': 0, 'buffers': [{'byteLength': len(binb)}]}
    js.update(extra or {})
    binb += bytes(-len(binb) % 4)
    js['buffers'][0]['byteLength'] = len(binb)
    if szhat:
        js['buffers'].append({'byteLength': fb[0], 'extensions': {'EXT_meshopt_compression': {'fallback': True}}})
        js['extensionsUsed'] = ['EXT_meshopt_compression']
        js['extensionsRequired'] = ['EXT_meshopt_compression']
    return M.sobrat(js, [(b'BIN\0', binb)])


def pasport(*parts):
    return {'product_id': 'sint', 'parts': [dict({'pack_ids': [], 'faces': None}, **p) for p in parts]}


def chast(pid, sem, grani, mesh='0', pack=None):
    return {'part_id': pid, 'material': sem, 'faces': {mesh: list(grani)}, 'pack_ids': [pack or pid.upper()]}


def kub(comp=5123):
    return glb([mat('M')], [[(0, TRI, None)]], comp)


def det(otchet, pid):
    return next(d for d in otchet['detali'] if d['part_id'] == pid)


def razobrat(b):
    js, kuski = M.razobrat(b)
    return js, next(d for t, d in kuski if t == b'BIN\0')


def treugolniki_primitiva(js, telo, pr):
    return R._treugolniki(R._chitat_indeksy(js, telo, pr['indices'], None)[0])


PAS = pasport(chast('d1', 'metal', range(0, 6), pack='77'), chast('d2', 'fabric', range(6, 12)))


# ── основное ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_metall_vydelen_v_svoj_primitiv_i_svoj_material():
    b = kub()
    otchet, novyj = R.razrezat(b, PAS)
    assert novyj is not None and 'otkaz' not in otchet
    assert det(otchet, 'd1')['verdict'] == 'razrezan'
    assert 'd2' not in {d['part_id'] for d in otchet['detali']}          # не блестящая деталь не обрабатывается
    js, telo = razobrat(novyj)
    prims = js['meshes'][0]['primitives']
    assert len(prims) == 2 and len(js['materials']) == 2
    ost, det1 = prims                                                    # остаток остаётся исходным примитивом, деталь — новый в конце
    assert ost['material'] == 0 and det1['material'] == 1
    assert js['materials'][1]['name'] == 'M_77'                          # как сборщик p67 называет материал детали
    assert treugolniki_primitiva(js, telo, det1) == [TRI[i] for i in range(0, 6)]
    assert treugolniki_primitiva(js, telo, ost) == [TRI[i] for i in range(6, 12)]
    assert R.ekvivalentny(b, novyj) == []


def test_kopiya_materiala_ta_zhe_tekstury_i_chisla():
    m = mat('M', 0.3, 0.7, [0.1, 0.2, 0.3, 1.0], emissiveFactor=[0, 0, 0])
    m['pbrMetallicRoughness']['baseColorTexture'] = {'index': 0}
    b = glb([m], [[(0, TRI, None)]])
    _o, novyj = R.razrezat(b, PAS)
    mm = razobrat(novyj)[0]['materials']
    assert {k: v for k, v in mm[1].items() if k != 'name'} == {k: v for k, v in mm[0].items() if k != 'name'}
    assert mm[1]['pbrMetallicRoughness']['baseColorTexture'] == {'index': 0}


def test_vershiny_i_atributy_bajt_v_bajt_a_bin_ne_vyros():
    b = kub()
    _o, novyj = R.razrezat(b, PAS)
    ja, ta = razobrat(b)
    jb, tb = razobrat(novyj)
    assert len(ta) == len(tb)
    assert jb['accessors'][0] == ja['accessors'][0] and jb['accessors'][1] == ja['accessors'][1] and jb['accessors'][2] == ja['accessors'][2]
    for k in range(3):                                                    # POSITION, NORMAL, TEXCOORD — те же байты
        bv = ja['bufferViews'][ja['accessors'][k]['bufferView']]
        s, e = bv['byteOffset'], bv['byteOffset'] + bv['byteLength']
        assert ta[s:e] == tb[s:e]
    for k in ('images', 'textures', 'nodes', 'scenes'):
        assert ja[k] == jb[k]
    assert jb['meshes'][0]['primitives'][1]['attributes'] == ja['meshes'][0]['primitives'][0]['attributes']


def test_ves_rastet_tolko_na_json_dvoichnaya_chast_toj_zhe_dliny():
    b = kub()
    otchet, novyj = R.razrezat(b, PAS)
    assert len(razobrat(novyj)[1]) == len(razobrat(b)[1])
    assert len(novyj) > len(b) and otchet['ves_bylo'] == len(b) and otchet['ves_stalo'] == len(novyj)


def test_ves_bolshoj_modeli_v_2_procenta():
    tri = [(i % 8, (i + 1) % 8, (i + 2) % 8) for i in range(20000)]
    b = glb([mat('M')], [[(0, tri, None)]], 5125)
    p = pasport(chast('d1', 'metal', range(0, 9000), pack='77'), chast('d2', 'metal', range(9000, 11000), pack='78'))
    otchet, novyj = R.razrezat(b, p)
    assert novyj is not None and len(novyj) <= len(b) * 1.02, (len(b), len(novyj))


def test_nomera_granej_ischodnogo_poryadka_v_extras():
    p = pasport(chast('d1', 'metal', [1, 2, 3, 7], pack='77'))
    _o, novyj = R.razrezat(kub(), p)
    js, telo = razobrat(novyj)
    ost, det1 = js['meshes'][0]['primitives']
    assert det1['extras']['razrez_grani'] == [[1, 3], [7, 7]]
    assert ost['extras']['razrez_grani'] == [[0, 0], [4, 6], [8, 11]]
    assert treugolniki_primitiva(js, telo, det1) == [TRI[i] for i in (1, 2, 3, 7)]
    assert treugolniki_primitiva(js, telo, ost) == [TRI[i] for i in (0, 4, 5, 6, 8, 9, 10, 11)]
    assert js['asset']['extras'][R.METKA] == 1


@pytest.mark.parametrize('comp', [5121, 5123, 5125])
def test_tipy_indeksov(comp):
    b = kub(comp)
    otchet, novyj = R.razrezat(b, PAS)
    assert novyj is not None
    js, telo = razobrat(novyj)
    a = [js['accessors'][p['indices']] for p in js['meshes'][0]['primitives']]
    assert all(x['componentType'] == comp for x in a)
    assert a[0]['count'] + a[1]['count'] == 36 and 'min' not in a[0]
    assert R.ekvivalentny(b, novyj) == []


def test_tri_detali_na_odnom_primitive():
    p = pasport(chast('d1', 'metal', range(0, 4), pack='77'), chast('d2', 'chrome', range(4, 8), pack='78'), chast('d3', 'fabric', range(8, 12)))
    otchet, novyj = R.razrezat(kub(), p)
    js, telo = razobrat(novyj)
    prims = js['meshes'][0]['primitives']
    assert len(prims) == 3 and [x['material'] for x in prims] == [0, 1, 2]
    assert [x['name'] for x in js['materials']] == ['M', 'M_77', 'M_78']
    assert det(otchet, 'd1')['verdict'] == det(otchet, 'd2')['verdict'] == 'razrezan'
    assert R.ekvivalentny(kub(), novyj) == []


def test_detal_zanimayut_vse_grani_pervaya_ostaetsya_v_ishodnom_primitive():
    p = pasport(chast('d1', 'metal', range(0, 6), pack='77'), chast('d2', 'mirror', range(6, 12), pack='78'))
    _o, novyj = R.razrezat(kub(), p)
    js, telo = razobrat(novyj)
    prims = js['meshes'][0]['primitives']
    assert len(prims) == 2 and prims[0]['material'] == 1 and prims[1]['material'] == 2     # исходный материал M не остался ни у одной грани
    assert R.ekvivalentny(kub(), novyj) == []


def test_posle_razreza_etap_6_stavit_chisla_tolko_detali():
    b = kub()
    _o, v0 = M.proverit(b, PAS, None, ispravit=True)
    assert [d['verdict'] for d in _o['detali']] == ['net_svoego']   # до разреза числа не поставить
    assert v0 is None
    _r, novyj = R.razrezat(b, PAS)
    otchet, ispr = M.proverit(novyj, PAS, None, ispravit=True)
    d1 = next(d for d in otchet['detali'] if d['part_id'] == 'd1')
    assert d1['verdict'] == 'ispravleno', d1
    mm = razobrat(ispr)[0]['materials']
    assert mm[0]['pbrMetallicRoughness']['metallicFactor'] == 0.0           # обивка не тронута
    assert mm[1]['pbrMetallicRoughness']['metallicFactor'] == 1.0           # металл — свой материал
    assert razobrat(ispr)[1] == razobrat(novyj)[1]


def test_celyj_primitiv_s_obshchim_materialom_poluchaet_kopiyu_bez_razreza():
    b = glb([mat('M')], [[(0, TRI[:6], None)], [(0, TRI[6:], None)]])
    p = pasport(chast('d1', 'metal', range(0, 6), mesh='1', pack='77'))
    otchet, novyj = R.razrezat(b, p)
    js, _t = razobrat(novyj)
    assert det(otchet, 'd1')['verdict'] == 'novyj_material'
    assert [len(m['primitives']) for m in js['meshes']] == [1, 1]
    assert js['meshes'][0]['primitives'][0]['material'] == 0 and js['meshes'][1]['primitives'][0]['material'] == 1
    assert R.ekvivalentny(b, novyj) == []


def test_celyj_primitiv_so_svoim_materialom_ne_trogaem():
    b = glb([mat('M'), mat('N')], [[(0, TRI[:6], None)], [(1, TRI[6:], None)]])
    otchet, novyj = R.razrezat(b, pasport(chast('d1', 'metal', range(0, 6), mesh='1', pack='77')))
    assert det(otchet, 'd1')['verdict'] == 'uzhe_svoj' and novyj is None


def test_detal_na_dvuh_mesah_tolko_ee_material_uzhe_svoj():
    b = glb([mat('M')], [[(0, TRI[:6], None)], [(0, TRI[6:], None)]])
    p = pasport({'part_id': 'd1', 'material': 'metal', 'pack_ids': ['77'], 'faces': {'0': list(range(6)), '1': list(range(6))}})
    otchet, novyj = R.razrezat(b, p)
    assert det(otchet, 'd1')['verdict'] == 'uzhe_svoj' and novyj is None


def test_detal_na_dvuh_mesah_s_materialom_tretego_odin_svoj_material_na_oba():
    b = glb([mat('M')], [[(0, TRI[:4], None)], [(0, TRI[4:8], None)], [(0, TRI[8:], None)]])
    p = pasport({'part_id': 'd1', 'material': 'metal', 'pack_ids': ['77'], 'faces': {'0': list(range(4)), '1': list(range(4))}})
    otchet, novyj = R.razrezat(b, p)
    js, _t = razobrat(novyj)
    assert len(js['materials']) == 2 and [m['primitives'][0]['material'] for m in js['meshes']] == [1, 1, 0]
    assert det(otchet, 'd1')['verdict'] == 'novyj_material' and R.ekvivalentny(b, novyj) == []


def test_primitiv_bez_materiala_poluchaet_svoj_chistyj_material():
    b = glb([], [[(None, TRI, None)]])
    _o, novyj = R.razrezat(b, PAS)
    js, _t = razobrat(novyj)
    assert [x.get('material') for x in js['meshes'][0]['primitives']] == [None, 0] and js['materials'][0]['name'] == 'material_77'


def test_perekrytie_grani_dostayutsya_pervoj_detali():
    p = pasport(chast('d1', 'metal', range(0, 6), pack='77'), chast('d2', 'chrome', range(3, 9), pack='78'))
    otchet, novyj = R.razrezat(kub(), p)
    js, telo = razobrat(novyj)
    assert [x['extras']['razrez_grani'] for x in js['meshes'][0]['primitives']] == [[[9, 11]], [[0, 5]], [[6, 8]]]
    assert R.ekvivalentny(kub(), novyj) == []


def test_detal_polnostyu_pod_pervoj_ne_rezhetsya():
    p = pasport(chast('d1', 'metal', range(0, 6), pack='77'), chast('d2', 'chrome', range(1, 4), pack='78'))
    otchet, novyj = R.razrezat(kub(), p)
    assert det(otchet, 'd2')['verdict'] == 'net' and det(otchet, 'd1')['verdict'] == 'razrezan' and novyj is not None
    assert len(razobrat(novyj)[0]['meshes'][0]['primitives']) == 2


# ── отказы ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_net_granej_detali():
    otchet, novyj = R.razrezat(kub(), pasport({'part_id': 'd1', 'material': 'metal', 'pack_ids': ['77'], 'faces': None}))
    assert det(otchet, 'd1')['verdict'] == 'net' and novyj is None


def test_grani_vne_chisla_treugolnikov():
    otchet, novyj = R.razrezat(kub(), pasport(chast('d1', 'metal', [0, 12], pack='77')))
    assert det(otchet, 'd1')['verdict'] == 'net' and 'вне' in det(otchet, 'd1')['prichiny'][0] and novyj is None


def test_mesh_ne_iz_odnogo_primitiva():
    b = glb([mat('M')], [[(0, TRI[:6], None), (0, TRI[6:], None)]])
    otchet, novyj = R.razrezat(b, PAS)
    assert det(otchet, 'd1')['verdict'] == 'net' and '2 примитивов' in det(otchet, 'd1')['prichiny'][0] and novyj is None


def test_net_indeksov():
    otchet, novyj = R.razrezat(glb([mat('M')], [[(0, None, None)]]), PAS)
    assert det(otchet, 'd1')['verdict'] == 'net' and novyj is None and 'индекс' in det(otchet, 'd1')['prichiny'][0]


def test_ne_treugolniki():
    otchet, novyj = R.razrezat(glb([mat('M')], [[(0, TRI, 1)]]), PAS)
    assert det(otchet, 'd1')['verdict'] == 'net' and 'режим' in det(otchet, 'd1')['prichiny'][0] and novyj is None


def test_indeksnyj_akssesor_delyat_dva_primitiva():
    b = glb([mat('M')], [[(0, TRI, None)], [(0, TRI, None)]])
    js, kuski = M.razobrat(b)
    js['meshes'][1]['primitives'][0]['indices'] = js['meshes'][0]['primitives'][0]['indices']
    otchet, novyj = R.razrezat(M.sobrat(js, kuski), PAS)
    assert det(otchet, 'd1')['verdict'] == 'net' and 'делят' in det(otchet, 'd1')['prichiny'][0] and novyj is None


def test_sparse_akssesor():
    b = kub()
    js, kuski = M.razobrat(b)
    js['accessors'][3]['sparse'] = {'count': 1}
    otchet, novyj = R.razrezat(M.sobrat(js, kuski), PAS)
    assert det(otchet, 'd1')['verdict'] == 'net' and novyj is None


def test_draco_otkaz():
    b = glb([mat('M')], [[(0, TRI, None)]], extra={'extensionsUsed': [R.DRACO]})
    otchet, novyj = R.razrezat(b, PAS)
    assert novyj is None and 'Draco' in otchet['otkaz']


def test_draco_na_primitive_net():
    b = kub()
    js, kuski = M.razobrat(b)
    js['meshes'][0]['primitives'][0]['extensions'] = {R.DRACO: {'bufferView': 0}}
    otchet, novyj = R.razrezat(M.sobrat(js, kuski), PAS)
    assert det(otchet, 'd1')['verdict'] == 'net' and 'Draco' in det(otchet, 'd1')['prichiny'][0] and novyj is None


def test_povtorno_ne_rezhet():
    _o, novyj = R.razrezat(kub(), PAS)
    otchet, dva = R.razrezat(novyj, PAS)
    assert dva is None and 'уже разрезан' in otchet['otkaz']


def test_ves_vyshe_dopuska_otkaz(monkeypatch):
    monkeypatch.setattr(R, 'VES_MAX', 0.0)
    otchet, novyj = R.razrezat(kub(), PAS)
    assert novyj is None and 'вес растёт' in otchet['otkaz']


def test_detal_ne_iz_semejstva_ne_trogaetsya():
    b = kub()
    otchet, novyj = R.razrezat(b, pasport(chast('d2', 'fabric', range(6, 12))))
    assert otchet['detali'] == [] and novyj is None


def test_chislo_indeksov_ne_kratno_trem():
    b = kub()
    js, kuski = M.razobrat(b)
    js['accessors'][3]['count'] = 35
    otchet, novyj = R.razrezat(M.sobrat(js, kuski), PAS)
    assert det(otchet, 'd1')['verdict'] == 'net' and novyj is None and 'нестандартный' in det(otchet, 'd1')['prichiny'][0]


def test_otricatelnyj_nomer_grani():
    otchet, novyj = R.razrezat(kub(), pasport(chast('d1', 'metal', [-1, 2], pack='77')))
    assert det(otchet, 'd1')['verdict'] == 'net' and novyj is None


def test_detal_na_dvuh_mesah_ne_rezhetsya_napolovinu():
    b = glb([mat('M')], [[(0, TRI[:6], None)], [(0, TRI[6:], None)]])
    p = pasport({'part_id': 'd1', 'material': 'metal', 'pack_ids': ['77'], 'faces': {'0': [0, 1], '1': [99]}})
    otchet, novyj = R.razrezat(b, p)
    assert det(otchet, 'd1')['verdict'] == 'net' and novyj is None


def test_imya_materiala_ne_povtoryaetsya():
    b = glb([mat('M'), mat('M_77')], [[(0, TRI, None)], [(1, TRI[:2], None)]])
    _o, novyj = R.razrezat(b, PAS)
    assert [m['name'] for m in razobrat(novyj)[0]['materials']] == ['M', 'M_77', 'M_77_2']


def test_detal_na_dvuh_mesah_s_raznymi_materialami_dva_svoih():
    b = glb([mat('M', 0.1), mat('N', 0.2), mat('X')], [[(0, TRI[:4], None)], [(1, TRI[4:8], None)], [(0, TRI[8:], None), ][:1], [(1, TRI[8:], None)]])
    p = pasport({'part_id': 'd1', 'material': 'metal', 'pack_ids': ['77'], 'faces': {'0': [0, 1], '1': [0, 1, 2, 3]}})
    _o, novyj = R.razrezat(b, p)
    js, _t = razobrat(novyj)
    nov = [m for m in js['materials'] if m['name'] in ('M_77', 'N_77')]
    assert sorted((m['name'], m['pbrMetallicRoughness']['metallicFactor']) for m in nov) == [('M_77', 0.1), ('N_77', 0.2)]
    assert js['meshes'][1]['primitives'][0]['material'] == next(i for i, m in enumerate(js['materials']) if m['name'] == 'N_77')
    assert R.ekvivalentny(b, novyj) == []


def test_celyj_primitiv_bez_materiala_poluchaet_svoj():
    b = glb([], [[(None, TRI[:6], None)], [(None, TRI[6:], None)]])
    otchet, novyj = R.razrezat(b, pasport(chast('d1', 'metal', range(6), mesh='1', pack='77')))
    js, _t = razobrat(novyj)
    assert det(otchet, 'd1')['verdict'] == 'novyj_material' and js['meshes'][1]['primitives'][0]['material'] == 0 and 'material' not in js['meshes'][0]['primitives'][0]


def test_rashozhdenie_ekvivalentnosti_ne_otdaet_glb(monkeypatch):
    monkeypatch.setattr(R, 'ekvivalentny', lambda a, b, k=None: ['что-то потеряно'])
    otchet, novyj = R.razrezat(kub(), PAS)
    assert novyj is None and 'потеряно' in otchet['otkaz'] and 'не совпал' in otchet['otkaz']


def test_detal_ostavshayasya_bez_granej_v_odnom_meshe_ne_rezhetsya_i_v_drugom():
    b = glb([mat('M')], [[(0, TRI[:6], None)], [(0, TRI[6:], None)], [(0, TRI[:2], None)]])
    p = pasport({'part_id': 'd1', 'material': 'metal', 'pack_ids': ['77'], 'faces': {'0': [0, 1, 2, 3, 4, 5]}},
                {'part_id': 'd2', 'material': 'chrome', 'pack_ids': ['78'], 'faces': {'0': [1, 2], '1': [0, 1]}})
    otchet, novyj = R.razrezat(b, p)
    js, _t = razobrat(novyj)
    assert det(otchet, 'd2')['verdict'] == 'net' and det(otchet, 'd1')['verdict'] in ('uzhe_svoj', 'novyj_material')
    assert [len(m['primitives']) for m in js['meshes']] == [1, 1, 1]
    assert js['meshes'][1]['primitives'][0]['material'] == 0               # меш 1 не тронут: часть детали d2 в нём не режется


def test_odin_primitiv_bez_materiala_celikom_detal_poluchaet_svoj_material():
    b = glb([], [[(None, TRI, None)]])
    otchet, novyj = R.razrezat(b, pasport(chast('d1', 'metal', range(12), pack='77')))
    assert det(otchet, 'd1')['verdict'] == 'novyj_material' and razobrat(novyj)[0]['meshes'][0]['primitives'][0]['material'] == 0


def test_min_max_indeksov_snyaty_s_obeih_chastej():
    _o, novyj = R.razrezat(kub(), PAS)
    js, _t = razobrat(novyj)
    for p in js['meshes'][0]['primitives']:
        assert 'min' not in js['accessors'][p['indices']] and 'max' not in js['accessors'][p['indices']]


def test_imya_materiala_tri_zanyatyh_podryad():
    b = glb([mat('M'), mat('M_77'), mat('M_77_2')], [[(0, TRI, None)], [(1, TRI[:2], None)], [(2, TRI[:2], None)]])
    _o, novyj = R.razrezat(b, PAS)
    assert razobrat(novyj)[0]['materials'][3]['name'] == 'M_77_3'


# ── сжатые индексы (EXT_meshopt_compression; кодек — заглушка) ──────────────────────────────────────────────────────────────────────────
def kubs(comp=5123):
    return glb([mat('M')], [[(0, TRI, None)]], comp, szhat=True)


def raschet(novyj, kod):
    js, telo = razobrat(novyj)
    return js, telo, [R._chitat_indeksy(js, telo, p['indices'], kod)[0] for p in js['meshes'][0]['primitives']]


def test_szhatye_indeksy_rezhutsya_odnim_potokom():
    b, kod = kubs(), Kodek()
    otchet, novyj = R.razrezat(b, PAS, None, kod)
    assert novyj is not None and det(otchet, 'd1')['verdict'] == 'razrezan', otchet
    js, telo, ind = raschet(novyj, Kodek())
    assert [tuple(ind[1][i:i + 3]) for i in range(0, 18, 3)] == TRI[:6] and [tuple(ind[0][i:i + 3]) for i in range(0, 18, 3)] == TRI[6:]
    assert [x for x in kod.vyzovy if x[0] == 'z'] == [('z', 36, 2)]          # все индексы — ОДИН поток (иначе вес растёт на «хвосты» кодека)
    assert R.ekvivalentny(b, novyj, Kodek()) == []


def test_szhatye_drugie_kuski_dvoichnoj_chasti_sdvinuty_tak_chto_kartinka_na_meste():
    b = kubs()
    ja, ta = razobrat(b)
    _o, novyj = R.razrezat(b, PAS, None, Kodek())
    jb, tb = razobrat(novyj)
    kart = lambda js, telo: telo[js['bufferViews'][js['images'][0]['bufferView']]['byteOffset']:][:200004]   # noqa: E731
    assert kart(ja, ta) == kart(jb, tb) and ja['bufferViews'][ja['images'][0]['bufferView']]['byteOffset'] != jb['bufferViews'][jb['images'][0]['bufferView']]['byteOffset']
    assert jb['buffers'][0]['byteLength'] == len(tb) and len(tb) % 4 == 0


def test_szhatye_odin_bufferview_dva_aksessora_so_smeshcheniem():
    b = kubs()
    ja, _ta = razobrat(b)
    _o, novyj = R.razrezat(b, PAS, None, Kodek())
    jb, tb = razobrat(novyj)
    prims = jb['meshes'][0]['primitives']
    acs = [jb['accessors'][p['indices']] for p in prims]
    assert len({x['bufferView'] for x in acs}) == 1 and [x['count'] for x in acs] == [18, 18] and [x.get('byteOffset', 0) for x in acs] == [0, 36]
    bv = jb['bufferViews'][acs[0]['bufferView']]
    e = bv['extensions']['EXT_meshopt_compression']
    assert bv['buffer'] == 1 and bv['byteLength'] == 72 and e['count'] == 36 and e['mode'] == 'TRIANGLES' and e['byteStride'] == 2 and e['byteOffset'] % 4 == 0
    assert e['byteLength'] == 72 + 3 and jb['buffers'][1] == ja['buffers'][1]          # запасной буфер не трогаем: вид тот же
    assert len(jb['bufferViews']) == len(ja['bufferViews']) and len(jb['accessors']) == len(ja['accessors']) + 1


def test_szhatye_nomera_granej_i_tri_detali():
    p = pasport(chast('d1', 'metal', range(0, 4), pack='77'), chast('d2', 'chrome', range(4, 8), pack='78'))
    b = kubs(5125)
    otchet, novyj = R.razrezat(b, p, None, Kodek())
    js, telo, ind = raschet(novyj, Kodek())
    assert [x['extras']['razrez_grani'] for x in js['meshes'][0]['primitives']] == [[[8, 11]], [[0, 3]], [[4, 7]]]
    assert [len(x) for x in ind] == [12, 12, 12]
    assert R.ekvivalentny(b, novyj, Kodek()) == []


def test_szhatye_bez_kodeka_nod_net_otkaz(monkeypatch):
    def net():
        raise RuntimeError('нет npm-пакета meshoptimizer')
    monkeypatch.setattr(R, 'najti_meshopt', net)
    otchet, novyj = R.razrezat(kubs(), PAS)
    assert novyj is None and 'meshoptimizer' in otchet['otkaz']


def test_nesjatye_indeksy_kodek_ne_nuzhen(monkeypatch):
    monkeypatch.setattr(R, 'najti_meshopt', lambda: 1 / 0)
    otchet, novyj = R.razrezat(kub(), PAS)
    assert novyj is not None and R.ekvivalentny(kub(), novyj) == []


@pytest.mark.parametrize('pravka', [{'mode': 'ATTRIBUTES'}, {'filter': 'OCTAHEDRAL'}, {'count': 30}, {'byteStride': 4}, {'buffer': 1}])
def test_szhatye_indeksy_ne_togo_vida_net(pravka):
    b = kubs()
    js, kuski = M.razobrat(b)
    bv = next(x for x in js['bufferViews'] if 'extensions' in x)
    bv['extensions']['EXT_meshopt_compression'].update(pravka)
    otchet, novyj = R.razrezat(M.sobrat(js, kuski), PAS, None, Kodek())
    assert det(otchet, 'd1')['verdict'] == 'net' and novyj is None


def test_szhatye_bufferview_delyat_dva_aksessora_net():
    b = kubs()
    js, kuski = M.razobrat(b)
    js['accessors'].append(dict(js['accessors'][3]))
    otchet, novyj = R.razrezat(M.sobrat(js, kuski), PAS, None, Kodek())
    assert det(otchet, 'd1')['verdict'] == 'net' and 'bufferView' in det(otchet, 'd1')['prichiny'][0] and novyj is None


def test_ekvivalentny_lovit_izmenennyj_szhatyj_potok_vershin():
    b = kubs()
    _o, novyj = R.razrezat(b, PAS, None, Kodek())
    js, kuski = M.razobrat(novyj)
    telo = bytearray(_bin(kuski))
    telo[js['bufferViews'][0].get('byteOffset', 0) + 1] ^= 1
    er = R.ekvivalentny(b, M.sobrat(js, [(b'BIN\0', bytes(telo))]), Kodek())
    assert er and 'bufferView 0' in er[0]


def _bin(kuski):
    return next(d for t, d in kuski if t == b'BIN\0')


def test_ekvivalentny_lovit_izmenennyj_aksessor_vershin():
    _o, novyj = R.razrezat(kub(), PAS)
    js, kuski = M.razobrat(novyj)
    js['accessors'][0]['count'] = 7
    assert any('аксессор 0' in x for x in R.ekvivalentny(kub(), M.sobrat(js, kuski)))


def test_povorot_treugolnika_kodekom_ne_oshibka():
    b = kubs()
    _o, novyj = R.razrezat(b, PAS, None, Kodek())

    class Povorot(Kodek):
        """Первый распакованный поток — как есть (исходный GLB), все следующие — с повёрнутыми треугольниками (разрезанный GLB)"""

        def dekodirovat(self, sjatyj, schet, razmer):
            ind = list(struct.unpack('<%dH' % schet, super().dekodirovat(sjatyj, schet, razmer)))
            if sum(1 for x in self.vyzovy if x[0] == 'd') > 1:
                for i in range(0, schet, 3):
                    ind[i:i + 3] = ind[i + 1:i + 3] + ind[i:i + 1]
            return struct.pack('<%dH' % schet, *ind)
    assert R.ekvivalentny(b, novyj, Kodek()) == [] and R.ekvivalentny(b, novyj, Povorot()) == []


def test_ekvivalentny_sam_sozdaet_kodek_dlya_szhatyh(monkeypatch):
    b = kubs()
    _o, novyj = R.razrezat(b, PAS, None, Kodek())
    sozdano = []
    monkeypatch.setattr(R, 'KodekNode', lambda *a, **k: sozdano.append(1) or Kodek())
    assert R.ekvivalentny(b, novyj) == [] and sozdano == [1]


def test_dva_szhatyh_potoka_vtoroj_sdvigaetsya_na_raznicu_dlin(monkeypatch):
    monkeypatch.setattr(Kodek, 'HV', b'XYZW')          # поток 72 + 4 = 76 байт — кратен 4: второй начинается ровно за концом первого
    b = glb([mat('M')], [[(0, TRI, None)], [(0, TRI, None)]], szhat=True)
    ja, ta = razobrat(b)
    monkeypatch.setattr(Kodek, 'HV', b'XYZW1234')      # новый поток первого меша длиннее на 4 байта
    otchet, novyj = R.razrezat(b, PAS, None, Kodek())
    assert novyj is not None, otchet
    jb, tb = razobrat(novyj)
    ea = [x['extensions']['EXT_meshopt_compression'] for x in ja['bufferViews'] if 'extensions' in x]
    eb = [x['extensions']['EXT_meshopt_compression'] for x in jb['bufferViews'] if 'extensions' in x]
    assert len(ea) == len(eb) == 2 and ea[1]['byteOffset'] == ea[0]['byteOffset'] + ea[0]['byteLength']        # до правки: вплотную
    assert eb[1]['byteOffset'] == ea[1]['byteOffset'] + 4 and eb[1]['byteLength'] == ea[1]['byteLength']
    assert tb[eb[1]['byteOffset']:eb[1]['byteOffset'] + eb[1]['byteLength']] == ta[ea[1]['byteOffset']:ea[1]['byteOffset'] + ea[1]['byteLength']]
    assert jb['buffers'][0]['byteLength'] == len(tb) == len(ta) + 4
    assert [len(x['primitives']) for x in jb['meshes']] == [2, 1] and R.ekvivalentny(b, novyj, Kodek()) == []


def test_szhatye_aksessor_so_smeshcheniem_net():
    b = kubs()
    js, kuski = M.razobrat(b)
    js['accessors'][3]['byteOffset'] = 6
    otchet, novyj = R.razrezat(M.sobrat(js, kuski), PAS, None, Kodek())
    assert det(otchet, 'd1')['verdict'] == 'net' and novyj is None


def test_szhatye_uint8_net():
    otchet, novyj = R.razrezat(kubs(5121), PAS, None, Kodek())
    assert det(otchet, 'd1')['verdict'] == 'net' and 'сжатые индексы' in det(otchet, 'd1')['prichiny'][0] and novyj is None


@pytest.mark.parametrize('pravka', [{'byteStride': 2}, {'buffer': 1}])
def test_nesjatye_indeksy_ne_v_dvoichnoj_chasti_net(pravka):
    b = kub()
    js, kuski = M.razobrat(b)
    js['bufferViews'][js['accessors'][3]['bufferView']].update(pravka)
    otchet, novyj = R.razrezat(M.sobrat(js, kuski), PAS)
    assert det(otchet, 'd1')['verdict'] == 'net' and 'не в двоичной части' in det(otchet, 'd1')['prichiny'][0] and novyj is None


# ── кодек node: команда и ошибки (node в тестах не запускается) ──────────────────────────────────────────────────────────────────────────
class _Proc:
    def __init__(self, rc=0, out=b'', err=b''):
        self.returncode, self.stdout, self.stderr = rc, out, err


def test_kodek_node_zovet_skript_s_argumentami(monkeypatch, tmp_path):
    vyzovy = []

    def fake(cmd, **kw):
        vyzovy.append((cmd, kw))
        return _Proc(0, b'OUT')
    monkeypatch.setattr(R.subprocess, 'run', fake)
    k = R.KodekNode(str(tmp_path))
    assert k.dekodirovat(b'IN', 6, 4) == b'OUT' and k.zakodirovat(bytearray(b'RAW'), 3, 2) == b'OUT'
    (c1, kw1), (c2, kw2) = vyzovy
    assert c1[0] == 'node' and c1[1].endswith('meshopt_kodek.mjs') and c1[2:] == ['decode', '6', '4'] and kw1['input'] == b'IN'
    assert c2[2:] == ['encode', '3', '2'] and kw2['input'] == b'RAW' and kw1['env']['MESHOPT_DIR'] == str(tmp_path)


def test_kodek_node_oshibka_skripta(monkeypatch, tmp_path):
    monkeypatch.setattr(R.subprocess, 'run', lambda *a, **k: _Proc(2, b'', 'сбой'.encode()))
    with pytest.raises(RuntimeError, match='сбой'):
        R.KodekNode(str(tmp_path)).dekodirovat(b'x', 3, 4)


def test_najti_meshopt_po_MESHOPT_DIR(monkeypatch, tmp_path):
    (tmp_path / 'meshopt_decoder.mjs').write_text('', encoding='utf-8')
    (tmp_path / 'meshopt_encoder.js').write_text('', encoding='utf-8')
    monkeypatch.setenv('MESHOPT_DIR', str(tmp_path))
    assert R.najti_meshopt() == str(tmp_path)


def test_najti_meshopt_net_paketa(monkeypatch):
    monkeypatch.setenv('MESHOPT_DIR', '/nonexistent-dir')
    monkeypatch.setattr(R.os.path, 'exists', lambda p: False)
    with pytest.raises(RuntimeError, match='meshoptimizer'):
        R.najti_meshopt()


# ── проверка эквивалентности: ловит подмену ────────────────────────────────────────────────────────────────────────────────────────────
def _pravka_bin(b, s):
    js, kuski = M.razobrat(b)
    telo = bytearray(next(d for t, d in kuski if t == b'BIN\0'))
    telo[s] ^= 1
    return M.sobrat(js, [(b'BIN\0', bytes(telo))])


def test_ekvivalentny_lovit_izmenennuyu_vershinu():
    _o, novyj = R.razrezat(kub(), PAS)
    er = R.ekvivalentny(kub(), _pravka_bin(novyj, 2))
    assert er and 'bufferView 0' in er[0]


def test_ekvivalentny_lovit_poteryannyj_treugolnik():
    _o, novyj = R.razrezat(kub(), PAS)
    js, kuski = M.razobrat(novyj)
    js['accessors'][js['meshes'][0]['primitives'][1]['indices']]['count'] -= 3
    er = R.ekvivalentny(kub(), M.sobrat(js, kuski))
    assert any('треугольников' in x for x in er)


def test_ekvivalentny_lovit_izmenennyj_material_po_chislam():
    _o, novyj = R.razrezat(kub(), PAS)
    js, kuski = M.razobrat(novyj)
    js['materials'][1]['pbrMetallicRoughness']['metallicFactor'] = 1.0
    assert R.ekvivalentny(kub(), M.sobrat(js, kuski))


def test_ekvivalentny_lovit_izmenennyj_razdel_kartinok():
    _o, novyj = R.razrezat(kub(), PAS)
    js, kuski = M.razobrat(novyj)
    js['images'] = []
    assert any('images' in x for x in R.ekvivalentny(kub(), M.sobrat(js, kuski)))


def test_ekvivalentny_tot_zhe_glb():
    assert R.ekvivalentny(kub(), kub()) == []


# ── командная строка ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_main_pishet_glb_i_otchet(tmp_path, capsys):
    (tmp_path / 'a.glb').write_bytes(kub())
    (tmp_path / 'p.json').write_text(json.dumps(PAS), encoding='utf-8')
    rc = R.main(['--pasport', str(tmp_path / 'p.json'), '--glb', str(tmp_path / 'a.glb'), '--vyhod', str(tmp_path / 'o.glb'), '--otchet', str(tmp_path / 'r.json')])
    assert rc == 0 and (tmp_path / 'o.glb').exists()
    assert json.loads((tmp_path / 'r.json').read_text(encoding='utf-8'))['itog'] == {'razrezan': 1}
    assert R.ekvivalentny((tmp_path / 'a.glb').read_bytes(), (tmp_path / 'o.glb').read_bytes()) == []
    assert json.loads(capsys.readouterr().out)['itog'] == {'razrezan': 1}


def test_main_bez_vyhoda_nichego_ne_pishet(tmp_path):
    (tmp_path / 'a.glb').write_bytes(kub())
    (tmp_path / 'p.json').write_text(json.dumps(PAS), encoding='utf-8')
    R.main(['--pasport', str(tmp_path / 'p.json'), '--glb', str(tmp_path / 'a.glb')])
    assert sorted(x.name for x in tmp_path.iterdir()) == ['a.glb', 'p.json']


def test_ishodnyj_glb_i_pasport_ne_menyayutsya():
    b, p = kub(), copy.deepcopy(PAS)
    R.razrezat(b, p)
    assert b == kub() and p == PAS


def test_ves_max_parametr_shire_dopuska():
    b = kub()
    otchet, novyj = R.razrezat(b, PAS, None, None, 0.0)
    assert novyj is None and 'вес растёт больше чем на 0 %' in otchet['otkaz'] and otchet['ves_max'] == 0.0
    otchet2, novyj2 = R.razrezat(b, PAS, None, None, 0.5)
    assert novyj2 is not None and otchet2['ves_max'] == 0.5 and R.razrezat(b, PAS)[0]['ves_max'] == R.VES_MAX


def test_cli_ves_max(tmp_path):
    (tmp_path / 'p.json').write_text(json.dumps(PAS), encoding='utf-8')
    (tmp_path / 'm.glb').write_bytes(kub())
    assert R.main(['--pasport', str(tmp_path / 'p.json'), '--glb', str(tmp_path / 'm.glb'), '--vyhod', str(tmp_path / 'o.glb'), '--ves-max', '0']) == 0
    assert not (tmp_path / 'o.glb').exists()
    assert R.main(['--pasport', str(tmp_path / 'p.json'), '--glb', str(tmp_path / 'm.glb'), '--vyhod', str(tmp_path / 'o.glb'), '--ves-max', '0.5']) == 0
    assert (tmp_path / 'o.glb').exists()
