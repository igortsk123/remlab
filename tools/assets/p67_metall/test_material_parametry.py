"""Тесты Z4311: material_parametry.py на синтетических GLB (собираются здесь же), без сети, без Blender и без реальных моделей.
Запуск (cpu1): python -I -B -m pytest test_material_parametry.py -q -p no:cacheprovider. Файлы — только в tmp_path."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import material_parametry as M  # noqa: E402


def mat(name, m=None, r=None, c=None, **kw):
    pbr = {}
    if m is not None:
        pbr['metallicFactor'] = m
    if r is not None:
        pbr['roughnessFactor'] = r
    if c is not None:
        pbr['baseColorFactor'] = c
    for k in ('baseColorTexture', 'metallicRoughnessTexture'):
        if kw.pop(k, False):
            pbr[k] = {'index': 0}
    d = {'name': name, 'pbrMetallicRoughness': pbr}
    d.update(kw)
    return d


def glb(materials, meshes):
    """meshes: [[(материал или None, граней), …] — примитивы меша], геометрия — нули нужной длины; одна картинка, чтобы было что «не трогать»"""
    acc, bvs, binb, ms = [], [], b'', []
    for prims in meshes:
        pp = []
        for mi, n in prims:
            bvs.append({'buffer': 0, 'byteOffset': len(binb), 'byteLength': n * 3 * 12})
            binb += bytes(n * 3 * 12)
            acc.append({'bufferView': len(bvs) - 1, 'componentType': 5126, 'count': n * 3, 'type': 'VEC3'})
            p = {'attributes': {'POSITION': len(acc) - 1}}
            if mi is not None:
                p['material'] = mi
            pp.append(p)
        ms.append({'primitives': pp})
    kart = b'\x89PNG' + bytes(60)
    bvs.append({'buffer': 0, 'byteOffset': len(binb), 'byteLength': len(kart)})
    binb += kart
    js = {'asset': {'version': '2.0'}, 'materials': materials, 'meshes': ms, 'accessors': acc, 'bufferViews': bvs,
          'images': [{'bufferView': len(bvs) - 1, 'mimeType': 'image/png'}], 'textures': [{'source': 0}], 'buffers': [{'byteLength': len(binb)}]}
    binb += bytes(-len(binb) % 4)
    return M.sobrat(js, [(b'BIN\0', binb)])


def pasport(*parts):
    return {'product_id': 'sint', 'parts': [dict({'pack_ids': [], 'faces': None}, **p) for p in parts]}


def vse_grani(n):
    return list(range(n))


def odna(sem, material, granej=4):
    """модель: меш 0 — обивка (свой материал 0), меш 1 — деталь sem целиком (материал 1)"""
    return glb([mat('obivka', 0, 0.8, [0.5, 0.4, 0.3, 1]), material], [[(0, 10)], [(1, granej)]]), pasport(
        {'part_id': 'obivka', 'material': 'fabric', 'faces': {'0': vse_grani(10)}},
        {'part_id': 'x', 'material': sem, 'faces': {'1': vse_grani(granej)}})


def det(otchet, pid='x'):
    return next(d for d in otchet['detali'] if d['part_id'] == pid)


# ── хром ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
KHROM_OK = dict(m=1.0, r=0.15, c=[0.8, 0.8, 0.82, 1])


@pytest.mark.parametrize('kw,ok', [
    (KHROM_OK, True),
    (dict(KHROM_OK, m=0.9), True), (dict(KHROM_OK, m=0.89), False),           # граница metallic 0,9
    (dict(KHROM_OK, r=0.25), True), (dict(KHROM_OK, r=0.26), False),          # граница roughness 0,25
    (dict(KHROM_OK, c=[0.1, 0.1, 0.1, 1]), False),                            # тёмный
    (dict(KHROM_OK, c=[0.95, 0.7, 0.4, 1]), False),                           # золото — не нейтральный
    (dict(KHROM_OK, c=[0.6, 0.6, 0.6, 1]), True), (dict(KHROM_OK, c=[0.59, 0.59, 0.59, 1]), False),   # граница «светлый»
    (dict(KHROM_OK, c=[0.8, 0.8, 0.86, 1]), True), (dict(KHROM_OK, c=[0.8, 0.8, 0.87, 1]), False),    # граница «нейтральный»
    (dict(KHROM_OK, baseColorTexture=True), False),                           # цвет из фото вместо пресета
    (dict(KHROM_OK, metallicRoughnessTexture=True), False),                   # карта множит числа
    (dict(c=[0.8, 0.8, 0.8, 1]), False),                                      # нет чисел: по glTF roughness 1
])
def test_khrom_granicy(kw, ok):
    g, p = odna('chrome', mat('khrom', **kw))
    o, novyj = M.proverit(g, p)
    assert det(o)['verdict'] == ('ok' if ok else 'ispravit'), det(o)['prichiny']
    assert novyj is None                                                     # без ispravit=True модель не трогаем


def test_khrom_pravka_chisla_ne_tekstura_ves_ne_rastet():
    g, p = odna('chrome', mat('khrom', 0.0, 0.7, [0.3, 0.2, 0.1, 1], baseColorTexture=True, metallicRoughnessTexture=True))
    o, novyj = M.proverit(g, p, ispravit=True)
    d = det(o)
    assert d['verdict'] == 'ispravleno'
    assert d['bylo']['#1']['metallic'] == 0.0 and d['stalo']['#1']['metallic'] == 1.0
    js, kuski = M.razobrat(novyj)
    pbr = js['materials'][1]['pbrMetallicRoughness']
    assert pbr['roughnessFactor'] <= 0.25 and 'baseColorTexture' not in pbr and 'metallicRoughnessTexture' not in pbr
    assert M.oshibki('chrome', js['materials'][1]) == []
    assert js['materials'][0] == mat('obivka', 0, 0.8, [0.5, 0.4, 0.3, 1])  # чужой материал не тронут
    assert kuski == M.razobrat(g)[1] and o['bin_ne_menyalsya']               # геометрия и картинки байт в байт
    assert len(js['images']) == 1                                            # картинка не удалена и не добавлена
    assert o['ves_stalo'] <= o['ves_bylo']                                   # вес не вырос
    o2, novyj2 = M.proverit(novyj, p, ispravit=True)                        # второй проход: годно, правки нет
    assert det(o2)['verdict'] == 'ok' and novyj2 is None


def test_khrom_alfa_sohranyaetsya():
    g, p = odna('chrome', mat('khrom', 0.2, 0.9, [0.2, 0.2, 0.2, 0.5]))
    js = M.razobrat(M.proverit(g, p, ispravit=True)[1])[0]
    assert js['materials'][1]['pbrMetallicRoughness']['baseColorFactor'][3] == 0.5


# ── металл (тон с фото) ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_metall_tolko_metallic_ton_s_foto_ne_trogaem():
    g, p = odna('black_metal', mat('chern', 0.5, 0.6, [0.05, 0.05, 0.05, 1], baseColorTexture=True))
    o, novyj = M.proverit(g, p, ispravit=True)
    assert det(o)['verdict'] == 'ispravleno' and det(o)['material'] == 'metal'
    pbr = M.razobrat(novyj)[0]['materials'][1]['pbrMetallicRoughness']
    assert pbr['metallicFactor'] == 1.0 and pbr['roughnessFactor'] == 0.6 and pbr['baseColorFactor'] == [0.05, 0.05, 0.05, 1] and 'baseColorTexture' in pbr
    g2, p2 = odna('metal', mat('m', 0.9, 0.7, [0.1, 0.1, 0.1, 1]))
    assert det(M.proverit(g2, p2)[0])['verdict'] == 'ok'
    g3, p3 = odna('metal', mat('m', 0.89, 0.7))
    assert det(M.proverit(g3, p3)[0])['verdict'] == 'ispravit'


# ── зеркало ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('m,r,ok', [(1.0, 0.05, True), (1.0, 0.02, True), (1.0, 0.051, False), (0.99, 0.05, False), (1.0, 0.4, False)])
def test_zerkalo_granicy(m, r, ok):
    g, p = odna('mirror', mat('zerkalo', m, r, [0.75, 0.76, 0.79, 1]))
    assert det(M.proverit(g, p)[0])['verdict'] == ('ok' if ok else 'ispravit')


def test_zerkalo_pravka():
    g, p = odna('mirror', mat('zerkalo', 0.3, 0.4, [0.75, 0.76, 0.79, 1]))
    o, novyj = M.proverit(g, p, ispravit=True)
    pbr = M.razobrat(novyj)[0]['materials'][1]['pbrMetallicRoughness']
    assert det(o)['verdict'] == 'ispravleno' and pbr['metallicFactor'] == 1.0 and pbr['roughnessFactor'] <= 0.05
    assert pbr['baseColorFactor'] == [0.75, 0.76, 0.79, 1]


# ── стекло ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('kw,ok', [
    (dict(c=[0.9, 0.95, 1, 0.3], alphaMode='BLEND'), True),
    (dict(c=[0.9, 0.95, 1, 0.3]), False),                                    # альфа при OPAQUE не действует
    (dict(c=[0.9, 0.95, 1, 1.0], alphaMode='BLEND'), False),                 # BLEND, но непрозрачно
    (dict(c=[1, 1, 1, 1], extensions={'KHR_materials_transmission': {'transmissionFactor': 0.9}}), True),
    (dict(c=[1, 1, 1, 1], extensions={'KHR_materials_transmission': {'transmissionFactor': 0.0}}), False),
    (dict(c=[1, 1, 1, 1]), False),
])
def test_steklo(kw, ok):
    g, p = odna('glass', mat('steklo', 0, 0.1, **kw))
    assert det(M.proverit(g, p)[0])['verdict'] == ('ok' if ok else 'ispravit')


def test_steklo_pravka():
    g, p = odna('glass', mat('steklo', 0.5, 0.5, [0.9, 0.95, 1, 1]))
    o, novyj = M.proverit(g, p, ispravit=True)
    m1 = M.razobrat(novyj)[0]['materials'][1]
    assert det(o)['verdict'] == 'ispravleno' and m1['alphaMode'] == 'BLEND' and m1['pbrMetallicRoughness']['baseColorFactor'][3] < 1


# ── свой материал или общий ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_odin_mesh_na_vsyu_model_net_svoego():
    """модель из одного меша с одним текстурным материалом: хром — часть граней; параметры не ставим, модель не трогаем"""
    g = glb([mat('vse', 0, 0.9, baseColorTexture=True)], [[(0, 100)]])
    p = pasport({'part_id': 'nozhki', 'material': 'chrome', 'faces': {'0': list(range(20))}})
    o, novyj = M.proverit(g, p, ispravit=True)
    d = det(o, 'nozhki')
    assert d['verdict'] == 'net_svoego' and novyj is None
    assert any('разрез меша' in x for x in d['prichiny'])


def test_material_obshchij_s_obivkoj_net_svoego():
    """хром — свой меш целиком, но его материал стоит и на обивке"""
    g = glb([mat('obshchij', 0, 0.9)], [[(0, 10)], [(0, 4)]])
    p = pasport({'part_id': 'obivka', 'material': 'fabric', 'faces': {'0': vse_grani(10)}},
                {'part_id': 'x', 'material': 'chrome', 'faces': {'1': vse_grani(4)}})
    o, novyj = M.proverit(g, p, ispravit=True)
    assert det(o)['verdict'] == 'net_svoego' and novyj is None


def test_odin_material_na_dve_detali_odnogo_vida_svoj():
    """две хромовые ножки одним материалом — материал свой (других пользователей нет)"""
    g = glb([mat('obivka', 0, 0.8), mat('khrom', 0.1, 0.9, [0.8, 0.8, 0.8, 1])], [[(0, 10)], [(1, 4)], [(1, 4)]])
    p = pasport({'part_id': 'obivka', 'material': 'fabric', 'faces': {'0': vse_grani(10)}},
                {'part_id': 'n1', 'material': 'chrome', 'faces': {'1': vse_grani(4)}},
                {'part_id': 'n2', 'material': 'chrome', 'faces': {'2': vse_grani(4)}})
    o, novyj = M.proverit(g, p, ispravit=True)
    assert {d['part_id']: d['verdict'] for d in o['detali']} == {'n1': 'ispravleno', 'n2': 'ispravleno'}
    assert M.razobrat(novyj)[0]['materials'][1]['pbrMetallicRoughness']['metallicFactor'] == 1.0


def test_khrom_i_zerkalo_odnim_materialom_net_svoego():
    """один материал на хроме и на зеркале — пороги разные, общий материал не лечим"""
    g = glb([mat('blesk', 1.0, 0.1, [0.8, 0.8, 0.8, 1])], [[(0, 4)], [(0, 4)]])
    p = pasport({'part_id': 'k', 'material': 'chrome', 'faces': {'0': vse_grani(4)}},
                {'part_id': 'z', 'material': 'mirror', 'faces': {'1': vse_grani(4)}})
    o, _ = M.proverit(g, p, ispravit=True)
    assert {d['part_id']: d['verdict'] for d in o['detali']} == {'k': 'net_svoego', 'z': 'net_svoego'}


# ── связь детали с GLB ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_svyaz_cherez_pak():
    g = glb([mat('obivka', 0, 0.8), mat('m1', 0.2, 0.9, [0.8, 0.8, 0.8, 1])], [[(0, 10)], [(1, 6)]])
    p = pasport({'part_id': 'd7', 'material': 'chrome', 'pack_ids': ['d7']})
    pak = {'detali': [{'id': 'd7', 'grani': {'1': vse_grani(6)}}]}
    o, _ = M.proverit(g, p, pak)
    assert det(o, 'd7')['verdict'] == 'ispravit' and det(o, 'd7')['uverennost'] == 'yavno' and 'пак' in det(o, 'd7')['otkuda']


def test_svyaz_po_imeni_materiala():
    """у детали нет граней, но сборщик назвал материал «…_d7» — косвенно"""
    g = glb([mat('n60p-g1', 0, 0.5), mat('n60p-c_d7', 0, 0.6, [0.28, 0.12, 0.07, 1]), mat('n60p-c_d17', 0, 0.6)], [[(0, 10), (1, 4), (2, 4)]])
    p = pasport({'part_id': 'd7', 'material': 'metal', 'pack_ids': ['d7']})
    o, novyj = M.proverit(g, p, ispravit=True)
    d = det(o, 'd7')
    assert d['verdict'] == 'ispravleno' and d['uverennost'] == 'kosvenno' and d['materialy_glb'] == ['#1 n60p-c_d7']
    js = M.razobrat(novyj)[0]
    assert js['materials'][1]['pbrMetallicRoughness']['metallicFactor'] == 1.0
    assert js['materials'][2]['pbrMetallicRoughness']['metallicFactor'] == 0                # «_d17» не спутан с «_d7»


def test_imya_materiala_tochnoe():
    """«_d1» — это d1, а не d17 и не d1x"""
    g = glb([mat('c_d17', 0, 0.6), mat('c_d1', 0, 0.6), mat('c_d1x', 0, 0.6)], [[(0, 4), (1, 4), (2, 4)]])
    o, _ = M.proverit(g, pasport({'part_id': 'd1', 'material': 'metal', 'pack_ids': ['d1']}))
    assert det(o, 'd1')['materialy_glb'] == ['#1 c_d1'] and det(o, 'd1')['verdict'] == 'ispravit'


@pytest.mark.parametrize('part,slovo', [
    ({'part_id': 'x', 'material': 'chrome'}, 'нет связи'),
    ({'part_id': 'x', 'material': 'chrome', 'faces': {'5': [0]}}, 'меша 5 нет'),
    ({'part_id': 'x', 'material': 'chrome', 'pack_ids': ['d9']}, 'нет связи'),
])
def test_net_svyazi_unknown(part, slovo):
    g = glb([mat('a', 1, 0.1, [0.8, 0.8, 0.8, 1])], [[(0, 4)]])
    o, novyj = M.proverit(g, pasport(part), {'detali': [{'id': 'd1', 'grani': {'0': [0]}}]}, ispravit=True)
    assert det(o)['verdict'] == 'unknown' and slovo in det(o)['prichiny'][0] and novyj is None


def test_mesh_iz_neskolkih_primitivov_po_granyam_unknown():
    g = glb([mat('a', 0, 0.5), mat('b', 0, 0.5)], [[(0, 4), (1, 4)]])
    o, _ = M.proverit(g, pasport({'part_id': 'x', 'material': 'chrome', 'faces': {'0': [0, 1]}}))
    assert det(o)['verdict'] == 'unknown' and 'примитивов' in det(o)['prichiny'][0]


def test_grani_neodnoznachny_zapas_po_imeni():
    """пак даёт грани меша из нескольких примитивов, но сборщик назвал материал «…_d2» — берём его, косвенно, с причиной"""
    g = glb([mat('c_d1', 0, 0.5), mat('c_d2', 0.1, 0.5, [0.8, 0.8, 0.8, 1])], [[(0, 4), (1, 4)]])
    o, novyj = M.proverit(g, pasport({'part_id': 'd2', 'material': 'chrome', 'pack_ids': ['d2']}),
                          {'detali': [{'id': 'd2', 'grani': {'0': [4, 5]}}]}, ispravit=True)
    d = det(o, 'd2')
    assert d['verdict'] == 'ispravleno' and d['uverennost'] == 'kosvenno' and 'примитивов' in d['otkuda'] and d['materialy_glb'] == ['#1 c_d2']
    js = M.razobrat(novyj)[0]
    assert js['materials'][0]['pbrMetallicRoughness']['metallicFactor'] == 0 and js['materials'][1]['pbrMetallicRoughness']['metallicFactor'] == 1.0


def test_drugie_materialy_ne_proveryayutsya_r22_unknown():
    g, p = odna('chrome', mat('khrom', **KHROM_OK))
    o, _ = M.proverit(g, p)
    assert [d['part_id'] for d in o['detali']] == ['x']                     # обивка этим шагом не судится
    assert o['r22'].startswith('UNKNOWN') and 'Blender' in o['r22']
    assert o['itog'] == {'ok': 1, 'ispravleno': 0, 'ispravit': 0, 'net_svoego': 0, 'unknown': 0}


def test_ne_glb():
    with pytest.raises(ValueError):
        M.proverit(b'not a glb at all....', pasport())


def test_main_pishet_tolko_ukazannoe(tmp_path):
    g, p = odna('chrome', mat('khrom', 0, 0.9, [0.8, 0.8, 0.8, 1]))
    (tmp_path / 'v.glb').write_bytes(g)
    (tmp_path / 'p.json').write_text(json.dumps(p), encoding='utf-8')
    assert M.main(['--pasport', str(tmp_path / 'p.json'), '--glb', str(tmp_path / 'v.glb')]) == 0
    assert sorted(x.name for x in tmp_path.iterdir()) == ['p.json', 'v.glb']      # без --vyhod ничего не пишет
    assert M.main(['--pasport', str(tmp_path / 'p.json'), '--glb', str(tmp_path / 'v.glb'), '--vyhod', str(tmp_path / 'o.glb'),
                   '--otchet', str(tmp_path / 'o.json')]) == 0
    assert (tmp_path / 'v.glb').read_bytes() == g                                   # вход не тронут
    assert det(json.loads((tmp_path / 'o.json').read_text(encoding='utf-8')))['verdict'] == 'ispravleno'
    assert M.oshibki('chrome', M.razobrat((tmp_path / 'o.glb').read_bytes())[0]['materials'][1]) == []


# ── Z4311 (круг 2, приёмка p18): карта metallicRoughness у металла; выжившие поломки ──────────────────────────────────────────────────────
def test_metall_karta_mr_ne_oshibka_i_ne_snimaetsya():
    """пример p18: у металла блеск лежит в карте, roughnessFactor нет — правка не должна снимать карту и делать металл матовым (roughness 1 по умолчанию)"""
    g, p = odna('metal', mat('m', 1.0, None, [0.2, 0.2, 0.2, 1], metallicRoughnessTexture=True))
    o, novyj = M.proverit(g, p, ispravit=True)
    assert det(o)['verdict'] == 'ok' and novyj is None                        # карта у металла — не ошибка
    g, p = odna('black_metal', mat('m', 0.4, None, [0.2, 0.2, 0.2, 1], metallicRoughnessTexture=True))
    o, novyj = M.proverit(g, p, ispravit=True)
    assert det(o)['verdict'] == 'ispravleno'
    pbr = M.razobrat(novyj)[0]['materials'][1]['pbrMetallicRoughness']
    assert pbr['metallicFactor'] == 1.0 and 'metallicRoughnessTexture' in pbr and 'roughnessFactor' not in pbr   # карта осталась, roughness не выдумали
    o2, novyj2 = M.proverit(novyj, p, ispravit=True)
    assert det(o2)['verdict'] == 'ok' and novyj2 is None


@pytest.mark.parametrize('m,r', [(1.0, 0.05), (0.3, 0.4)])
def test_zerkalo_karta_mr_oshibka_i_snimaetsya(m, r):
    g, p = odna('mirror', mat('zerkalo', m, r, [0.75, 0.76, 0.79, 1], metallicRoughnessTexture=True))
    assert det(M.proverit(g, p)[0])['verdict'] == 'ispravit'                  # карта множит числа зеркала
    o, novyj = M.proverit(g, p, ispravit=True)
    pbr = M.razobrat(novyj)[0]['materials'][1]['pbrMetallicRoughness']
    assert det(o)['verdict'] == 'ispravleno' and 'metallicRoughnessTexture' not in pbr and pbr['roughnessFactor'] <= 0.05 and pbr['metallicFactor'] == 1.0


def test_chisla_po_umolchaniyu_kak_v_gltf():
    """нет metallicFactor — по glTF он 1: хром, зеркало и металл без него годны"""
    assert det(M.proverit(*odna('chrome', mat('k', None, 0.15, [0.8, 0.8, 0.82, 1])))[0])['verdict'] == 'ok'
    assert det(M.proverit(*odna('mirror', mat('z', None, 0.05, [0.75, 0.76, 0.79, 1])))[0])['verdict'] == 'ok'
    assert det(M.proverit(*odna('metal', mat('m')))[0])['verdict'] == 'ok'
    assert M.chisla(mat('q'))['metallic'] == 1.0 and M.chisla(mat('q'))['roughness'] == 1.0


def test_steklo_pravka_chisla_metallic_i_roughness():
    g, p = odna('glass', mat('steklo', 0.5, 0.5, [0.9, 0.95, 1, 1]))
    pbr = M.razobrat(M.proverit(g, p, ispravit=True)[1])[0]['materials'][1]['pbrMetallicRoughness']
    assert pbr['metallicFactor'] == 0.0 and pbr['roughnessFactor'] == 0.05 and pbr['baseColorFactor'][3] == 0.3


def test_primitiv_bez_materiala_net_svoego():
    g = glb([mat('obivka', 0, 0.8)], [[(0, 10)], [(None, 4)]])
    p = pasport({'part_id': 'obivka', 'material': 'fabric', 'faces': {'0': vse_grani(10)}},
                {'part_id': 'x', 'material': 'chrome', 'faces': {'1': vse_grani(4)}})
    o, novyj = M.proverit(g, p, ispravit=True)
    d = det(o)
    assert d['verdict'] == 'net_svoego' and novyj is None and d['materialy_glb'] == ['без материала']
    assert any('нет материала' in x for x in d['prichiny'])


def test_potolok_rosta_vesa(monkeypatch):
    """правка, выросшая больше потолка, отказывается; потолок — 1 КБ"""
    assert M.PRIBAVKA_MAX == 1024
    g, p = odna('chrome', mat('khrom', c=[0.8, 0.8, 0.82, 1]))                # чисел нет → правка добавляет два поля
    assert M.proverit(g, p, ispravit=True)[1] is not None
    monkeypatch.setattr(M, 'PRIBAVKA_MAX', 0)
    with pytest.raises(ValueError, match='растит вес'):
        M.proverit(g, p, ispravit=True)


def test_bin_ne_menyalsya_lovit_izmenenie(monkeypatch):
    g, p = odna('chrome', mat('khrom', 0, 0.9, [0.8, 0.8, 0.8, 1]))
    assert M.proverit(g, p, ispravit=True)[0]['bin_ne_menyalsya'] is True
    iskh = M.sobrat
    monkeypatch.setattr(M, 'sobrat', lambda js, k: iskh(js, [(tip, d + bytes(4)) for tip, d in k]))
    assert M.proverit(g, p, ispravit=True)[0]['bin_ne_menyalsya'] is False


def test_nomerov_tovarov_v_kode_net():
    t = open(M.__file__, encoding='utf-8').read()
    assert not re.search(r'\bn\d{1,3}\b', t)
