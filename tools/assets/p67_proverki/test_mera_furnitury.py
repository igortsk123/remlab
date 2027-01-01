"""Тесты mera_furnitury.py (Z4310, план Астры №11 «сохранена фурнитура»): синтетика на масках и картинках 100×100, GLB — собранные в памяти; cpu1-модулей и живых файлов нет.
Номера товаров — только здесь."""
import json
import os
import re
import struct
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mera_furnitury as M  # noqa: E402

SHAPE = (100, 100)
FORMA_OK = dict(status='ok', prichina='')
BAZA = (120, 80, 60)


def img(rgb=BAZA):
    a = np.zeros(SHAPE + (3,), np.uint8)
    a[:] = rgb
    return a


def reg(r0, r1, c0, c1):
    m = np.zeros(SHAPE, bool)
    m[r0:r1, c0:c1] = True
    return m


def pas(*parts):
    return dict(product_id='n501', parts=[dict(part_id=p[0], pack_ids=list(p[1]), role=p[2], material=p[3] if len(p) > 3 else 'metal', status='planned') for p in parts])


PAS = pas(('d0', ['d0'], 'karkas', 'wood'), ('d1', ['d1'], 'furnitura', 'chrome'), ('d2', ['d2'], 'nozhka', 'metal'), ('ostatok', [], 'obivka_ostatok', 'fabric'))
MASKS = {'d0': reg(0, 100, 0, 50), 'd1': reg(10, 20, 60, 70), 'd2': reg(80, 90, 60, 70), '': reg(0, 100, 50, 100) & ~reg(10, 20, 60, 70) & ~reg(80, 90, 60, 70)}


def sdvig(a, maska, delta):
    b = a.astype(int).copy()
    b[maska] = np.clip(b[maska] + np.array(delta), 0, 255)
    return b.astype(np.uint8)


def stroka(rows, pid):
    return next(r for r in rows if r['part_id'] == pid)


# ───────────────────────── роли ─────────────────────────

def test_roli_iz_pravil_a_ne_iz_koda():
    assert M.roli_furnitury() == {'furnitura': 'furnitura', 'nozhka': 'opora', 'stoyka': 'opora'}
    assert M.roli_furnitury({'roli_semejstva': {'_': 'x', 'ruchka': 'furnitura', 'panel': 'korpus', 'noga': 'opora', 'kromka': 'kromka'}}) == {'ruchka': 'furnitura', 'noga': 'opora'}


def test_detali_furnitury_tolko_ruchki_petli_nozhki_po_poryadku_pasporta():
    d = M.detali_furnitury(PAS)
    assert [x['part_id'] for x in d] == ['d1', 'd2']
    assert M.detali_furnitury(pas(('a', ['a'], 'karkas'), ('b', ['b'], 'panel'))) == []


# ───────────────────────── цвет ─────────────────────────

def test_ne_izmenena_OK_nulevoj_de00():
    rows = M.izmerit(PAS, MASKS, img(), img())
    assert {r['part_id'] for r in rows} == {'d1', 'd2'} and all(r['status'] == 'OK' for r in rows)
    assert all(r['de00']['med'] == 0 and r['de00']['max'] == 0 and r['istochnik'] == 'pasport' and r['prichina'] is None for r in rows)
    assert stroka(rows, 'd1')['tekselej'] == 100 and stroka(rows, 'd1')['semejstvo'] == 'furnitura' and stroka(rows, 'd2')['semejstvo'] == 'opora'


def test_malyj_sdvig_v_dopuske_bolshoj_FAIL_s_prichinoj():
    bylo = img()
    r1 = M.izmerit(PAS, MASKS, bylo, sdvig(bylo, MASKS['d1'], (1, 0, 0)))
    assert stroka(r1, 'd1')['status'] == 'OK' and 0 < stroka(r1, 'd1')['de00']['med'] < 1.0
    r2 = M.izmerit(PAS, MASKS, bylo, sdvig(bylo, MASKS['d1'], (30, 0, 0)))
    s = stroka(r2, 'd1')
    assert s['status'] == 'FAIL' and s['de00']['med'] > 1.0 and 'изменён' in s['prichina'] and 'медиана' in s['prichina']
    assert stroka(r2, 'd2')['status'] == 'OK'                       # соседняя фурнитура не задета


def test_granica_mediany_vklyuchitelno():
    bylo = img()
    stalo = sdvig(bylo, MASKS['d1'], (3, 0, 0))
    med = stroka(M.izmerit(PAS, MASKS, bylo, stalo), 'd1')['de00']['med']
    assert 0 < med < 1.0
    assert stroka(M.izmerit(PAS, MASKS, bylo, stalo, de_max=med), 'd1')['status'] == 'OK'             # ≤, не <
    assert stroka(M.izmerit(PAS, MASKS, bylo, stalo, de_max=med * 0.999), 'd1')['status'] == 'FAIL'


def test_perekrashena_chast_detali_ne_prohodit_hotya_mediana_nol():
    bylo = img()
    chast = reg(10, 13, 60, 70)                                     # 30 из 100 текселей
    stalo = sdvig(bylo, chast, (60, 0, 0))
    s = stroka(M.izmerit(PAS, MASKS, bylo, stalo), 'd1')
    assert s['de00']['med'] == 0 and s['de00']['p95'] > M.P95_K * M.DE_MAX
    assert s['status'] == 'FAIL' and 'p95' in s['prichina']


def test_v_dopuske_granicy_mediany_i_p95():
    assert M.v_dopuske(dict(med=1.0, p95=3.0))
    assert not M.v_dopuske(dict(med=1.0001, p95=1.0))
    assert not M.v_dopuske(dict(med=0.5, p95=3.0001))
    assert M.v_dopuske(dict(med=0.5, p95=5.0), de_max=1.0, p95_k=5.0) and not M.v_dopuske(dict(med=0.5, p95=5.1), de_max=1.0, p95_k=5.0)
    assert M.v_dopuske(dict(med=2.0, p95=6.0), de_max=2.0) and not M.v_dopuske(dict(med=2.0, p95=6.1), de_max=2.0)


def test_drugie_detali_menyat_mozhno_zona_tolko_furnitura():
    bylo = img()
    stalo = sdvig(sdvig(bylo, MASKS['d0'], (80, 0, 0)), MASKS[''], (0, 80, 0))       # каркас и остаток перекрашены сильно
    rows = M.izmerit(PAS, MASKS, bylo, stalo)
    assert all(r['status'] == 'OK' for r in rows)


def mk(d1):
    """маски с заданной маской ручки: остаток — всё правое поле без ручки и ножки (ручка делит текселей только с каркасом d0)"""
    d2 = reg(80, 90, 60, 70)
    return {'d0': reg(0, 100, 0, 50), 'd1': d1, 'd2': d2, '': reg(0, 100, 50, 100) & ~d1 & ~d2}


def test_obshchie_teksely_s_ne_furnituroj_ne_schitayutsya():
    masks = mk(reg(10, 20, 60, 70) | reg(0, 3, 40, 50))                   # +30 текселей, общих с каркасом d0 (столбцы 0–50)
    bylo = img()
    stalo = sdvig(bylo, reg(0, 3, 40, 50), (90, 0, 0))                     # общий кусок изменён законно (каркас)
    s = stroka(M.izmerit(PAS, masks, bylo, stalo), 'd1')
    assert s['status'] == 'OK' and s['stik_tekselej'] == 30 and s['tekselej'] == 100


def test_bolshe_poloviny_obshchego_UV_UNKNOWN():
    masks = mk(reg(0, 10, 40, 60))                                        # 200 текселей: 100 своих (столбцы 50–60), 100 общих с каркасом — ровно половина → ещё можно
    s = stroka(M.izmerit(PAS, masks, img(), img()), 'd1')
    assert s['status'] == 'OK' and s['stik_tekselej'] == 100 and s['tekselej'] == 100
    masks2 = mk(reg(0, 10, 35, 55))                                       # 150 общих из 200
    s2 = stroka(M.izmerit(PAS, masks2, img(), img()), 'd1')
    assert s2['status'] == 'UNKNOWN' and 'общий UV' in s2['prichina']


def test_malo_tekselej_i_granica_UNKNOWN_a_ne_chisto():
    mal = mk(reg(10, 11, 60, 79))                                          # 19 текселей
    s = stroka(M.izmerit(PAS, mal, img(), img()), 'd1')
    assert s['status'] == 'UNKNOWN' and 'мало' in s['prichina'] and s['tekselej'] == 19
    rovno = mk(reg(10, 11, 60, 80))                                        # ровно 20
    assert stroka(M.izmerit(PAS, rovno, img(), img()), 'd1')['status'] == 'OK'
    # даже сильно изменённая мелочь — UNKNOWN (оценить нечем), не «чисто» и не «FAIL»
    assert stroka(M.izmerit(PAS, mal, img(), sdvig(img(), mal['d1'], (90, 0, 0))), 'd1')['status'] == 'UNKNOWN'


def test_net_maski_UNKNOWN():
    masks = {k: v for k, v in MASKS.items() if k != 'd2'}
    s = stroka(M.izmerit(PAS, masks, img(), img()), 'd2')
    assert s['status'] == 'UNKNOWN' and 'нет маски' in s['prichina'] and s['tekselej'] == 0


def test_kontrol_shuma_kodeka_ne_dayot_sudit():
    bylo = img()
    stalo = sdvig(bylo, MASKS['d1'], (30, 0, 0))
    shumnyj = sdvig(bylo, MASKS['d1'], (30, 0, 0))                          # пересжатое «Было» само далеко от «Было»
    s = stroka(M.izmerit(PAS, MASKS, bylo, stalo, kontrol=shumnyj), 'd1')
    assert s['status'] == 'UNKNOWN' and 'кодек' in s['prichina'] and s['kontrol_de00']['med'] > 1.0
    chistyj = stroka(M.izmerit(PAS, MASKS, bylo, stalo, kontrol=bylo.copy()), 'd1')          # шума нет — изменение настоящее
    assert chistyj['status'] == 'FAIL' and chistyj['kontrol_de00']['med'] == 0
    # шум ниже допуска, но p95 шума выше — тоже не судим: проверяем оба показателя
    chast = sdvig(bylo, reg(10, 13, 60, 70), (60, 0, 0))
    assert stroka(M.izmerit(PAS, MASKS, bylo, stalo, kontrol=chast), 'd1')['status'] == 'UNKNOWN'


# ───────────────────────── итог ─────────────────────────

def _r(st, pid='d1'):
    return dict(part_id=pid, status=st, prichina=None if st == 'OK' else 'причина-%s' % st)


def test_itog_pustoj_spisok_NA_s_prichinoj():
    st, pr = M.itog([], FORMA_OK)
    assert st == 'N/A' and 'фурнитуры нет' in pr[0]
    assert M.itog([], None)[0] == 'N/A'


def test_itog_poryadok_FAIL_UNKNOWN_OK():
    assert M.itog([_r('OK'), _r('OK', 'd2')], FORMA_OK) == ('OK', [])
    st, pr = M.itog([_r('OK'), _r('UNKNOWN', 'd2')], FORMA_OK)
    assert st == 'UNKNOWN' and any('d2' in p and 'причина-UNKNOWN' in p for p in pr)
    st, pr = M.itog([_r('UNKNOWN'), _r('FAIL', 'd2')], FORMA_OK)
    assert st == 'FAIL' and len(pr) == 2 and 'причина-FAIL' in pr[0]        # FAIL называется первым


def test_itog_geometriya():
    assert M.itog([_r('OK')], None)[0] == 'UNKNOWN' and 'не сверена' in M.itog([_r('OK')], None)[1][0]
    st, pr = M.itog([_r('OK')], dict(status='UNKNOWN', prichina='нет модуля'))
    assert st == 'UNKNOWN' and 'нет модуля' in pr[0]
    st, pr = M.itog([_r('OK')], dict(status='FAIL', prichina='хеш другой'))
    assert st == 'FAIL' and 'геометрия изменилась' in pr[0] and 'хеш другой' in pr[0]
    assert M.itog([_r('UNKNOWN')], dict(status='FAIL', prichina='х'))[0] == 'FAIL'           # форма FAIL сильнее неоценённой детали


# ───────────────────────── поиск по GLB ─────────────────────────

def glb(meshes, nodes, materials=None):
    """meshes: [(имя, (min), (max), индекс материала|None)] → GLB в памяти; nodes: [{'mesh': i, …}]"""
    acc = [dict(min=list(mn), max=list(mx), componentType=5126, count=3, type='VEC3') for _, mn, mx, _m in meshes]
    j = dict(asset=dict(version='2.0'), accessors=acc, meshes=[dict(name=n, primitives=[dict(attributes=dict(POSITION=i), **({} if m is None else dict(material=m)))])
                                                               for i, (n, _a, _b, m) in enumerate(meshes)], nodes=nodes, materials=materials or [])
    b = json.dumps(j).encode()
    b += b' ' * (-len(b) % 4)
    return b'glTF' + struct.pack('<II', 2, 12 + 8 + len(b)) + struct.pack('<II', len(b), 0x4E4F534A) + b


MAT = [dict(pbrMetallicRoughness=dict(metallicFactor=0.0)), dict(pbrMetallicRoughness=dict(metallicFactor=1.0)), dict(pbrMetallicRoughness=dict()), dict(name='без pbr')]
KORPUS = ('korpus', (0, 0, 0), (1, 2, 0.5), 0)


def test_glb_melkaya_metallicheskaya_ruchka_najdena_korpus_net():
    data = glb([KORPUS, ('ruchka', (0, 0, 0), (0.1, 0.02, 0.02), 1)], [dict(mesh=0), dict(mesh=1, translation=[0.4, 1, 0.5])], MAT)
    kand, sv = M.furnitura_po_glb(data)
    assert [k['imya'] for k in kand] == ['ruchka'] and kand[0]['zadan'] and kand[0]['metallicFactor'] == 1.0 and 0 < kand[0]['dolya_gabarita'] <= M.MALYJ_GABARIT
    assert sv['meshej'] == 2


def test_glb_ne_kandidat_melkij_nemetall_krupnyj_metall_odin_mesh():
    mel = ('vint', (0, 0, 0), (0.05, 0.05, 0.05), 0)                       # мелкий, но металличность 0
    krup = ('korpus2', (0, 0, 0), (1, 2, 0.5), 1)                          # металлический, но модель целиком
    assert M.furnitura_po_glb(glb([KORPUS, mel], [dict(mesh=0), dict(mesh=1)], MAT))[0] == []
    assert M.furnitura_po_glb(glb([krup, ('p', (0, 0, 0), (0.9, 1.8, 0.4), 1)], [dict(mesh=0), dict(mesh=1)], MAT))[0] == []
    kand, sv = M.furnitura_po_glb(glb([krup], [dict(mesh=0)], MAT))
    assert kand == [] and sv['meshej'] == 1 and 'меньше двух' in sv['prichina']


def test_glb_metallichnost_po_umolchaniyu_gltf_pomechena_i_granica():
    sm = ('zamok', (0, 0, 0), (0.1, 0.1, 0.1), 2)                          # pbr без metallicFactor → 1.0 по умолчанию glTF
    kand, _ = M.furnitura_po_glb(glb([KORPUS, sm], [dict(mesh=0), dict(mesh=1)], MAT))
    assert [k['imya'] for k in kand] == ['zamok'] and not kand[0]['zadan']
    assert 'по умолчанию' in M.stroki_po_glb(kand)[0]['prichina']
    bez = ('petlya', (0, 0, 0), (0.1, 0.1, 0.1), None)                     # без материала вовсе — тоже по умолчанию 1.0
    assert [k['imya'] for k in M.furnitura_po_glb(glb([KORPUS, bez], [dict(mesh=0), dict(mesh=1)], MAT))[0]] == ['petlya']
    for mf, ozhid in ((0.5, True), (0.49, False)):
        mt = [dict(pbrMetallicRoughness=dict(metallicFactor=0.0)), dict(pbrMetallicRoughness=dict(metallicFactor=mf))]
        assert bool(M.furnitura_po_glb(glb([KORPUS, ('r', (0, 0, 0), (0.1, 0.02, 0.02), 1)], [dict(mesh=0), dict(mesh=1)], mt))[0]) is ozhid


def test_glb_masshtab_i_matritsa_uzla_uchityvayutsya():
    mal = ('ruchka', (0, 0, 0), (0.01, 0.01, 0.01), 1)
    uzly_krupno = [dict(mesh=0), dict(mesh=1, scale=[60, 60, 60])]         # масштаб 60 делает «мелкий» меш огромным → не мелкий
    assert M.furnitura_po_glb(glb([KORPUS, mal], uzly_krupno, MAT))[0] == []
    mat = [60, 0, 0, 0, 0, 60, 0, 0, 0, 0, 60, 0, 0, 0, 0, 1]
    assert M.furnitura_po_glb(glb([KORPUS, mal], [dict(mesh=0), dict(mesh=1, matrix=mat)], MAT))[0] == []
    assert [k['imya'] for k in M.furnitura_po_glb(glb([KORPUS, mal], [dict(mesh=0), dict(mesh=1)], MAT))[0]] == ['ruchka']
    # сдвиг узла расширяет габарит модели: та же «средняя» деталь становится мелкой относительно далёкого соседа
    sred = ('sred', (0, 0, 0), (1, 1, 1), 1)
    assert M.furnitura_po_glb(glb([('a', (0, 0, 0), (1, 1, 1), 0), sred], [dict(mesh=0), dict(mesh=1)], MAT))[0] == []
    assert [k['imya'] for k in M.furnitura_po_glb(glb([('a', (0, 0, 0), (1, 1, 1), 0), sred], [dict(mesh=0), dict(mesh=1, translation=[10, 0, 0])], MAT))[0]] == ['sred']


def test_glb_granica_gabarita_vklyuchitelno_ravno_chetverti():
    mal = ('zamok', (0, 0, 0), (3, 4, 0), 1)                                # диагональ 5
    bol = ('korpus', (0, 0, 0), (12, 16, 0), 0)                             # диагональ 20 — общий габарит; 5/20 = 0.25 ровно
    kand, _ = M.furnitura_po_glb(glb([bol, mal], [dict(mesh=0), dict(mesh=1)], MAT))
    assert [k['imya'] for k in kand] == ['zamok'] and kand[0]['dolya_gabarita'] == 0.25 == M.MALYJ_GABARIT
    shire = ('zamok', (0, 0, 0), (3, 4.1, 0), 1)
    assert M.furnitura_po_glb(glb([bol, shire], [dict(mesh=0), dict(mesh=1)], MAT))[0] == []


def test_glb_matritsa_so_sdvigom_stolbtsy_gltf():
    a = ('a', (0, 0, 0), (1, 1, 1), 0)
    sred = ('sred', (0, 0, 0), (1, 1, 1), 1)
    mat = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 10, 0, 0, 1]                # glTF: сдвиг в последнем столбце — элементы 12–14
    assert [k['imya'] for k in M.furnitura_po_glb(glb([a, sred], [dict(mesh=0), dict(mesh=1, matrix=mat)], MAT))[0]] == ['sred']


def test_glb_imya_iz_uzla_pervee_imeni_mesha_i_plohoj_fajl():
    data = glb([KORPUS, ('ruchka', (0, 0, 0), (0.1, 0.02, 0.02), 1)], [dict(mesh=0), dict(mesh=1, name='handle-1')], MAT)
    assert M.furnitura_po_glb(data)[0][0]['imya'] == 'handle-1'
    with pytest.raises(ValueError):
        M.furnitura_po_glb(b'not a glb at all, just bytes......')
    with pytest.raises(ValueError):
        M.furnitura_po_glb(b'glTF' + struct.pack('<II', 2, 40) + struct.pack('<II', 8, 0x004E4942) + b'{}      ')


# ───────────────────────── вся мера ─────────────────────────

def test_proverit_po_pasportu_glb_ne_nuzhen():
    r = M.proverit(PAS, MASKS, img(), img(), FORMA_OK, glb_stalo=b'ne glb')
    assert r['status'] == 'OK' and [x['istochnik'] for x in r['rows']] == ['pasport', 'pasport'] and r['prichiny'] == []
    assert r['izmereniya']['de_max'] == M.DE_MAX and r['izmereniya']['vers_koda'] == M.VERS


def test_proverit_fail_po_tsvetu_i_po_forme():
    bylo = img()
    r = M.proverit(PAS, MASKS, bylo, sdvig(bylo, MASKS['d2'], (40, 0, 0)), FORMA_OK)
    assert r['status'] == 'FAIL' and 'd2' in r['prichiny'][0]
    r2 = M.proverit(PAS, MASKS, bylo, bylo, dict(status='FAIL', prichina='вершины сдвинуты'))
    assert r2['status'] == 'FAIL' and 'вершины сдвинуты' in ' '.join(r2['prichiny'])


def test_proverit_net_v_pasporte_ishchet_po_glb_UNKNOWN_s_prichinoj():
    pas_bez = pas(('d0', ['d0'], 'karkas', 'wood'), ('ostatok', [], 'obivka_ostatok', 'fabric'))
    data = glb([KORPUS, ('ruchka', (0, 0, 0), (0.1, 0.02, 0.02), 1)], [dict(mesh=0), dict(mesh=1)], MAT)
    r = M.proverit(pas_bez, MASKS, img(), img(), FORMA_OK, glb_stalo=data)
    assert r['status'] == 'UNKNOWN' and len(r['rows']) == 1 and r['rows'][0]['istochnik'] == 'glb' and r['rows'][0]['imya'] == 'ruchka'
    assert 'в паспорте такой детали нет' in r['rows'][0]['prichina'] and 'ruchka' in r['prichiny'][0]
    # без GLB и без фурнитуры в паспорте — N/A, а не «чисто»
    assert M.proverit(pas_bez, MASKS, img(), img(), FORMA_OK)['status'] == 'N/A'
    assert M.proverit(pas_bez, MASKS, img(), img(), FORMA_OK, glb_stalo=glb([KORPUS], [dict(mesh=0)], MAT))['status'] == 'N/A'


# ───────────────────────── геометрия ─────────────────────────

POS = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0.5]], np.float32)
IDX = np.array([0, 1, 2, 1, 3, 2], np.uint16)


def glb_geo(pos, idx=IDX, nodes=None, stride=None, meshopt=False, prim=1):
    """GLB с бинарным блоком: POSITION (float32 VEC3) и индексы (uint16); stride — построчное чередование с пустыми байтами; prim — число одинаковых примитивов"""
    pos = np.asarray(pos, np.float32)
    if stride:
        b = b''.join(r.tobytes() + b'\0' * (stride - 12) for r in pos)
    else:
        b = pos.tobytes()
    ib = np.asarray(idx, np.uint16).tobytes()
    ib += b'\0' * (-len(ib) % 4)
    bv = [dict(buffer=0, byteOffset=0, byteLength=len(b), **(dict(byteStride=stride) if stride else {})), dict(buffer=0, byteOffset=len(b), byteLength=len(ib))]
    if meshopt:
        bv[0]['extensions'] = {'EXT_meshopt_compression': dict(buffer=0, byteOffset=0, byteLength=len(b))}
    acc = [dict(bufferView=0, componentType=5126, count=len(pos), type='VEC3', min=pos.min(0).tolist(), max=pos.max(0).tolist()),
           dict(bufferView=1, componentType=5123, count=len(idx), type='SCALAR')]
    j = dict(asset=dict(version='2.0'), buffers=[dict(byteLength=len(b) + len(ib))], bufferViews=bv, accessors=acc,
             meshes=[dict(primitives=[dict(attributes=dict(POSITION=0), indices=1)] * prim)], nodes=nodes or [dict(mesh=0)])
    js = json.dumps(j).encode()
    js += b' ' * (-len(js) % 4)
    bn = b + ib
    bn += b'\0' * (-len(bn) % 4)
    return b'glTF' + struct.pack('<II', 2, 12 + 8 + len(js) + 8 + len(bn)) + struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', len(bn), 0x004E4942) + bn


def test_forma_odinakovaya_ok_i_ne_zavisit_ot_shaga_bufera():
    assert M.forma_glb(glb_geo(POS), glb_geo(POS))['status'] == 'ok'
    assert M.forma_glb(glb_geo(POS), glb_geo(POS, stride=16))['status'] == 'ok'          # то же содержимое с другим шагом чередования байт


def test_forma_izmenena_vershina_indeks_ili_uzel_FAIL():
    p2 = POS.copy()
    p2[3, 2] += 0.001
    f = M.forma_glb(glb_geo(POS), glb_geo(p2))
    assert f['status'] == 'FAIL' and 'вершины' in f['prichina']
    assert M.forma_glb(glb_geo(POS), glb_geo(POS, idx=[0, 1, 2, 1, 2, 3]))['status'] == 'FAIL'
    assert M.forma_glb(glb_geo(POS), glb_geo(POS, nodes=[dict(mesh=0, translation=[0, 0, 0.1])]))['status'] == 'FAIL'


def glb_dva(pa, pb, swap=False):
    """GLB с двумя разными примитивами (без индексов) в одном меше; swap — те же два, но в другом порядке"""
    pa, pb = np.asarray(pa, np.float32), np.asarray(pb, np.float32)
    ba, bb = pa.tobytes(), pb.tobytes()
    j = dict(asset=dict(version='2.0'), buffers=[dict(byteLength=len(ba) + len(bb))],
             bufferViews=[dict(buffer=0, byteOffset=0, byteLength=len(ba)), dict(buffer=0, byteOffset=len(ba), byteLength=len(bb))],
             accessors=[dict(bufferView=0, componentType=5126, count=len(pa), type='VEC3'), dict(bufferView=1, componentType=5126, count=len(pb), type='VEC3')],
             meshes=[dict(primitives=[dict(attributes=dict(POSITION=i)) for i in ((1, 0) if swap else (0, 1))])], nodes=[dict(mesh=0)])
    js = json.dumps(j).encode()
    js += b' ' * (-len(js) % 4)
    bn = ba + bb
    return b'glTF' + struct.pack('<II', 2, 12 + 8 + len(js) + 8 + len(bn)) + struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', len(bn), 0x004E4942) + bn


def test_forma_poryadok_primitivov_ne_vazhen_chislo_vazhno():
    assert M.forma_glb(glb_dva(POS, POS + 1), glb_dva(POS, POS + 1, swap=True))['status'] == 'ok'       # те же два примитива, другой порядок
    assert M.forma_glb(glb_dva(POS, POS + 1), glb_dva(POS, POS + 2))['status'] == 'FAIL'
    assert M.forma_glb(glb_geo(POS, prim=2), glb_geo(POS, prim=2))['status'] == 'ok'
    assert M.forma_glb(glb_geo(POS, prim=1), glb_geo(POS, prim=2))['status'] == 'FAIL'


def test_forma_szhataya_ravnaya_ok_razlichnaya_UNKNOWN():
    assert M.forma_glb(glb_geo(POS, meshopt=True), glb_geo(POS, meshopt=True))['status'] == 'ok'
    f = M.forma_glb(glb_geo(POS, meshopt=True), glb_geo(POS + 1, meshopt=True))
    assert f['status'] == 'UNKNOWN' and 'сжата' in f['prichina']


def test_forma_nechitaemoe_UNKNOWN_s_prichinoj():
    f = M.forma_glb(b'no glb here, just some bytes..', glb_geo(POS))
    assert f['status'] == 'UNKNOWN' and 'прочесть не удалось' in f['prichina']
    obrezan = glb_geo(POS)[:-40]                                           # бинарный блок обрезан: аксессор выходит за границы
    f2 = M.forma_glb(obrezan, glb_geo(POS))
    assert f2['status'] == 'UNKNOWN' and 'границ' in f2['prichina']


# ───────────────────────── ввод-вывод ─────────────────────────

class StubT:
    def __init__(self, bylo, stalo, masks):
        self.a = {'bylo.glb': bylo, 'stalo.glb': stalo}
        self.masks = masks

    def atlas(self, path):
        return self.a[os.path.basename(path)]

    def geometriya_i_detali(self, W, nid):
        return (np.zeros((3, 2)), np.zeros((1, 3), int)), {}, ''

    def maski_detalej(self, uv, det, shape):
        return self.masks, 1.0

    def kontrol_shuma(self, path, cap):
        return self.a['bylo.glb'].copy(), 40


def _zashchita(monkeypatch, T):
    import zashchita_sosedej as Z
    monkeypatch.setattr(Z, '_tkan', lambda: T)
    return Z


def _fajly(tmp_path, pos_stalo=None, pas_=PAS):
    (tmp_path / 'bylo.glb').write_bytes(glb_geo(POS))
    (tmp_path / 'stalo.glb').write_bytes(glb_geo(POS if pos_stalo is None else pos_stalo))
    (tmp_path / 'p.json').write_text(json.dumps(pas_), encoding='utf-8')
    return str(tmp_path / 'bylo.glb'), str(tmp_path / 'stalo.glb'), str(tmp_path / 'p.json')


def test_proverit_paru_na_zaglushkah_OK_i_FAIL(tmp_path, monkeypatch):
    b, s, p = _fajly(tmp_path)
    _zashchita(monkeypatch, StubT(img(), img(), MASKS))
    r = M.proverit_paru('/nowhere', 'n501', b, s, p)
    assert r['status'] == 'OK' and len(r['rows']) == 2 and r['rows'][0]['kontrol_de00']['med'] == 0 and r['forma']['status'] == 'ok'
    _zashchita(monkeypatch, StubT(img(), sdvig(img(), MASKS['d1'], (40, 0, 0)), MASKS))
    assert M.proverit_paru('/nowhere', 'n501', b, s, p)['status'] == 'FAIL'
    b2, s2, p2 = _fajly(tmp_path, pos_stalo=POS + 0.5)                       # цвет тот же, вершины сдвинуты — FAIL по геометрии
    _zashchita(monkeypatch, StubT(img(), img(), MASKS))
    r3 = M.proverit_paru('/nowhere', 'n501', b2, s2, p2)
    assert r3['status'] == 'FAIL' and r3['forma']['status'] == 'FAIL' and 'геометрия изменилась' in ' '.join(r3['prichiny'])


def test_proverit_paru_glb_bez_kartinki_UNKNOWN_a_ne_padenie(tmp_path, monkeypatch):
    class BezKartinki(StubT):
        def atlas(self, path):
            raise KeyError('images')
    b, s, p = _fajly(tmp_path)
    _zashchita(monkeypatch, BezKartinki(img(), img(), MASKS))
    r = M.proverit_paru('/nowhere', 'n501', b, s, p)
    assert r['status'] == 'UNKNOWN' and 'images' in r['prichiny'][0] and 'не измерен' in r['prichiny'][0]


def test_proverit_paru_raznyj_razmer_i_net_masok_UNKNOWN(tmp_path, monkeypatch):
    b, s, p = _fajly(tmp_path)
    _zashchita(monkeypatch, StubT(img(), np.zeros((50, 50, 3), np.uint8), MASKS))
    r = M.proverit_paru('/nowhere', 'n501', b, s, p)
    assert r['status'] == 'UNKNOWN' and 'размер картинки' in r['prichiny'][0]
    T = StubT(img(), img(), MASKS)
    T.geometriya_i_detali = lambda W, nid: (None, None, 'нет пака')
    _zashchita(monkeypatch, T)
    r2 = M.proverit_paru('/nowhere', 'n501', b, s, p)
    assert r2['status'] == 'UNKNOWN' and 'нет пака' in r2['prichiny'][0]


def test_cli_pishet_json_net_fajlov_UNKNOWN_kod_0(tmp_path, monkeypatch, capsys):
    out = tmp_path / 'out'
    assert M.main(['--pid', 'n501', '--bylo', str(tmp_path / 'net.glb'), '--in', str(tmp_path / 'net2.glb'), '--pasport', str(tmp_path / 'net.json'), '--out', str(out)]) == 0
    d = json.load(open(out / 'mera_furnitury.json', encoding='utf-8'))
    assert d['status'] == 'UNKNOWN' and 'нет файла' in d['prichina'] and d['stage'] == 'mera_furnitury' and d['product_id'] == 'n501'
    assert 'n501 UNKNOWN' in capsys.readouterr().out
    b, s, p = _fajly(tmp_path)
    _zashchita(monkeypatch, StubT(img(), img(), MASKS))
    assert M.main(['--pid', 'n501', '--bylo', b, '--in', s, '--pasport', p, '--out', str(out)]) == 0
    d2 = json.load(open(out / 'mera_furnitury.json', encoding='utf-8'))
    assert d2['status'] == 'OK' and len(d2['detali']) == 2 and d2['forma']['status'] == 'ok'
    assert M.main(['--pid']) == 2                                           # плохие аргументы — 2, не трейсбек


def test_cli_oshibka_vnutri_UNKNOWN_s_prichinoj(tmp_path, monkeypatch):
    b, s, p = _fajly(tmp_path)

    def plohoj():
        raise RuntimeError('нет внешнего модуля')
    import zashchita_sosedej as Z
    monkeypatch.setattr(Z, '_tkan', plohoj)
    out = tmp_path / 'o2'
    assert M.main(['--pid', 'n501', '--bylo', b, '--in', s, '--pasport', p, '--out', str(out)]) == 0
    d = json.load(open(out / 'mera_furnitury.json', encoding='utf-8'))
    assert d['status'] == 'UNKNOWN' and 'RuntimeError' in d['prichina'] and 'нет внешнего модуля' in d['prichina']


def test_v_kode_net_nomerov_tovarov():
    src = open(os.path.join(HERE, 'mera_furnitury.py'), encoding='utf-8').read()
    assert re.search(r'(?<![/\w])n\d{2,3}\b', src) is None                   # путь папки данных «…/n60» — не номер товара
