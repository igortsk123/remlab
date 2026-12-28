"""Z167 ночь 27→28.12: модуль материалов 67 (`materialy_modul`) — флаг, контракт part_id/material_id, manifest, QA, экспорт AVIF с картами.
Разметка проверяется на форме данных a2 (Шерман: части 1, 2, 3, 101–105; класс ткань/хром/пластик). Запуск: python tools/scout/tests/test_materialy_modul.py (numpy, pillow с AVIF)."""
from __future__ import annotations

import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_materialy_modul')

import numpy as np  # noqa: E402
import glb_fixture as F  # noqa: E402
import glb_teksturi as GT  # noqa: E402
import materialy_modul as M  # noqa: E402

PNG = {i: F.kodirovat(F.kartinka(128, s), 'PNG') for i, s in enumerate((1, 2, 3, 4))}          # 0 альбедо · 1 normal · 2 MR · 3 sheenColor
GRUPPY = [{'material_id': 'tkan', 'part_ids': [1]}, {'material_id': 'hrom', 'part_ids': [2]},
          {'material_id': 'plastik', 'part_ids': [3, 101, 102, 103, 104, 105]}]


def razmetka(n=1000):
    """Как у a2: 82 % ткань (часть 1), 14 % хром (2), остальное — колонна и пять колёс."""
    part = np.zeros(n, dtype=np.int16)
    klass = np.zeros(n, dtype=np.int8)
    a, b, c = int(n * 0.82), int(n * 0.96), int(n * 0.98)
    part[:a], klass[:a] = 1, 1
    part[a:b], klass[a:b] = 2, 2
    part[b:c], klass[b:c] = 3, 3
    for k, p in enumerate((101, 102, 103, 104, 105)):
        s = c + k * ((n - c) // 5)
        part[s:s + (n - c) // 5], klass[s:s + (n - c) // 5] = p, 3
    return part, klass


def glb_4karty() -> bytes:
    js, b = GT.razobrat(F.kvadrat_glb(PNG[0]))
    b = bytearray(b)
    ids = [0] + [GT._dobavit_kartinku(js, b, PNG[i], 'image/png') for i in (1, 2, 3)]
    js['textures'] = [{'source': i} for i in ids]
    tr = {'KHR_texture_transform': {'scale': [2.0, 2.0]}}
    js['materials'] = [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}, 'metallicRoughnessTexture': {'index': 2, 'extensions': copy.deepcopy(tr)}},
                        'normalTexture': {'index': 1, 'extensions': copy.deepcopy(tr)},
                        'extensions': {'KHR_materials_sheen': {'sheenColorTexture': {'index': 3, 'extensions': copy.deepcopy(tr)}}}}]
    js['extensionsUsed'] = ['KHR_texture_transform', 'KHR_materials_sheen']
    return GT.sobrat(js, bytes(b))


def avif(i):
    return F.kodirovat(F.kartinka(128, i + 10), 'AVIF')


def _kandidat():
    return M.eksport_avif(glb_4karty(), {0: avif(0), 3: avif(3)})


def _imena(qa, status):
    return {p['imya'] for p in qa['proverki'] if p['status'] == status}


# ── флаг ──
def test_flag_tolko_yavnyj_true():
    assert M.vklyuchen({'materialy_modul': True})
    for n in (None, {}, {'materialy_modul': False}, {'materialy_modul': 'true'}, {'materialy_modul': 1}, {'drugoe': True}):
        assert not M.vklyuchen(n), n


# ── контракт ──
def test_kontrakt_razmetka_a2_chistaya():
    part, klass = razmetka()
    err, warn = M.proverit_kontrakt(GRUPPY, part, n_granej_setki=1000, klass=klass, glb_sha='a', glb_sha_ozhid='a')
    assert err == [] and warn == [], (err, warn)


def test_kontrakt_prinimaet_klyuch_part_id_kak_u_a2():
    part, klass = razmetka()
    a2 = [{'material_id': g['material_id'], 'part_id': g['part_ids']} for g in GRUPPY]             # gruppy.json a2: part_id (список)
    err, warn = M.proverit_kontrakt(a2, part, n_granej_setki=1000, klass=klass)
    assert err == [] and warn == [], (err, warn)
    err, _ = M.proverit_kontrakt([{'material_id': 'tkan'}] + a2[1:], part)
    assert any('part_ids' in e for e in err), err


def test_kontrakt_drugaya_setka():
    part, _ = razmetka()
    err, _ = M.proverit_kontrakt(GRUPPY, part, n_granej_setki=999)
    assert any('другой сетке' in e for e in err), err
    err, _ = M.proverit_kontrakt(GRUPPY, part, glb_sha='b', glb_sha_ozhid='a')
    assert any('sha GLB' in e for e in err), err


def test_kontrakt_chast_bez_materiala_i_lishnyaya_chast():
    part, _ = razmetka()
    err, _ = M.proverit_kontrakt(GRUPPY[:2], part)
    assert any('часть 3' in e and 'без материала' in e for e in err), err
    err, _ = M.proverit_kontrakt(GRUPPY + [{'material_id': 'derevo', 'part_ids': [9]}], part)
    assert any('часть 9' in e and 'ни одной грани' in e for e in err), err


def test_kontrakt_chast_v_dvuh_materialah_i_povtor_material_id():
    part, _ = razmetka()
    err, _ = M.proverit_kontrakt(GRUPPY + [{'material_id': 'hrom2', 'part_ids': [2]}], part)
    assert any('в двух материалах' in e for e in err), err
    err, _ = M.proverit_kontrakt(GRUPPY + [{'material_id': 'tkan', 'part_ids': [7]}], part)
    assert any('повторяется' in e for e in err), err


def test_kontrakt_plohie_part_ids():
    part, _ = razmetka()
    for plohoj in ([], [0], [True], ['1'], None):
        err, _ = M.proverit_kontrakt([{'material_id': 'x', 'part_ids': plohoj}] + GRUPPY[1:], part)
        assert any('part_ids' in e for e in err), (plohoj, err)
    err, _ = M.proverit_kontrakt([{'material_id': '', 'part_ids': [1]}] + GRUPPY[1:], part)
    assert any('без material_id' in e for e in err), err


def test_kontrakt_ne_razmecheno_preduprezhdenie_i_oshibka():
    part, _ = razmetka()
    p10 = part.copy()
    p10[:100] = 0                                                   # 10 % без части — review
    err, warn = M.proverit_kontrakt(GRUPPY, p10)
    assert not any('не размечено' in e for e in err) and any('не размечено 10%' in w for w in warn), (err, warn)
    p40 = part.copy()
    p40[:400] = 0
    err, _ = M.proverit_kontrakt(GRUPPY, p40)
    assert any('не размечено 40%' in e for e in err), err


def test_kontrakt_neskolko_klassov_v_chasti_preduprezhdenie():
    part, klass = razmetka()
    klass = klass.copy()
    idx = np.nonzero(part == 1)[0]
    klass[idx[::2]] = 3                                             # половина ткани — «пластик»
    err, warn = M.proverit_kontrakt(GRUPPY, part, klass=klass)
    assert err == [] and any('часть 1' in w and 'несколько материалов' in w for w in warn), (err, warn)


def test_kontrakt_pustoj_part():
    err, _ = M.proverit_kontrakt(GRUPPY, np.zeros(0, dtype=np.int16))
    assert err, err


# ── manifest ──
def _manifest():
    g = [{'material_id': 'tkan', 'part_ids': [1], 'istochnik': 'foto_magazina', 'sposob': 'cvet_po_chastyam', 'alternativy': [],
          'masshtab': 1.0, 'povorot': 0, 'parametry': {'roughness': 0.8}}]
    return M.sobrat_manifest({'path': 'original.glb', 'sha256': 'a' * 64, 'bytes': 100}, {'path': 'candidate.glb', 'sha256': 'b' * 64, 'bytes': 90},
                             {'n_faces': 1000, 'glb_sha256': 'c' * 64}, g, versii={'modul': 1})


def test_manifest_polnyj():
    assert M.proverit_manifest(_manifest()) == []


def test_manifest_original_ne_perezapisyvaetsya():
    m = _manifest()
    m['kandidat']['path'] = m['original']['path']
    assert any('поверх оригинала' in e for e in M.proverit_manifest(m))
    m = _manifest()
    m['kandidat']['sha256'] = m['original']['sha256']
    assert any('изменений нет' in e for e in M.proverit_manifest(m))


def test_manifest_net_polej():
    m = _manifest()
    m['gruppy'][0]['masshtab'] = None
    assert any('нет поля masshtab' in e for e in M.proverit_manifest(m))
    m = _manifest()
    m['setka'] = {}
    assert any('setka' in e for e in M.proverit_manifest(m))
    m = _manifest()
    m['gruppy'] = []
    assert any('нет ни одной группы' in e for e in M.proverit_manifest(m))
    m = _manifest()
    m['gruppy'][0]['prichina_otkata'] = '  '
    assert any('prichina_otkata' in e for e in M.proverit_manifest(m))


def test_manifest_prichina_otkata_dopustima():
    m = _manifest()
    m['gruppy'][0]['prichina_otkata'] = 'ухудшило группу при боковом свете'
    assert M.proverit_manifest(m) == []


# ── QA ──
def test_qa_horoshij_kandidat_pass():
    kand = _kandidat()
    qa = M.qa_glb(kand, original_sha_ozhid=M.sha256_baytov(glb_4karty()), original_bajty=glb_4karty(), vremya_sek={'eksport': 1.0}, vram_mb=0, stoimost=0)
    assert qa['status'] == 'pass', qa
    assert {t['tekstura'] for t in qa['tekstury']} == {0, 1, 2, 3}
    assert [t['format'] for t in qa['tekstury']] == ['avif', 'png', 'png', 'avif'], qa['tekstury']
    assert qa['vremya_sek'] == {'eksport': 1.0} and qa['vram_mb'] == 0


def test_qa_razmer_bolshe_predela_fail():
    qa = M.qa_glb(_kandidat(), limit=100)
    assert qa['status'] == 'fail' and 'razmer' in _imena(qa, 'fail'), qa
    assert M.qa_glb(_kandidat(), limit=len(_kandidat()))['status'] == 'pass'                    # ровно предел — можно


def test_qa_original_izmenen_fail():
    qa = M.qa_glb(_kandidat(), original_sha_ozhid='0' * 64, original_bajty=glb_4karty())
    assert 'original_ne_izmenen' in _imena(qa, 'fail'), qa


def test_qa_karta_dannyh_v_avif_fail():
    js_glb = GT.s_kartinkoj(glb_4karty(), avif(1), GT.AVIF, tekstura=1, linejnaya=True)          # normal в AVIF — в обход защиты экспорта
    qa = M.qa_glb(js_glb)
    assert 'tekstura_1_karta_dannyh' in _imena(qa, 'fail'), qa


def test_qa_karta_dannyh_v_jpeg_review():
    js_glb = GT.s_kartinkoj(glb_4karty(), F.kodirovat(F.kartinka(128, 5), 'JPEG'), None, tekstura=1, linejnaya=True)
    qa = M.qa_glb(js_glb)
    assert qa['status'] == 'review' and 'tekstura_1_karta_dannyh' in _imena(qa, 'review'), qa


def test_qa_rasshirenie_ne_obyavleno_fail():
    js, b = GT.razobrat(_kandidat())
    js['extensionsUsed'] = [e for e in js['extensionsUsed'] if e != 'KHR_texture_transform']
    qa = M.qa_glb(GT.sobrat(js, b))
    assert 'rasshireniya_obyavleny' in _imena(qa, 'fail'), qa
    js, b = GT.razobrat(_kandidat())
    js['extensionsUsed'] = [e for e in js['extensionsUsed'] if e != GT.AVIF]
    assert 'rasshireniya_obyavleny' in _imena(M.qa_glb(GT.sobrat(js, b)), 'fail')


def test_qa_required_bez_used_fail():
    js, b = GT.razobrat(_kandidat())
    js['extensionsRequired'] = ['KHR_draco_mesh_compression']
    assert 'required_v_used' in _imena(M.qa_glb(GT.sobrat(js, b)), 'fail')


def test_qa_bitaya_kartinka_fail():
    js, b = GT.razobrat(_kandidat())
    bv = js['bufferViews'][js['images'][GT.istochnik(js['textures'][1])]['bufferView']]
    bb = bytearray(b)
    bb[bv['byteOffset']:bv['byteOffset'] + 12] = b'\x00' * 12                                    # затираем сигнатуру PNG normal
    qa = M.qa_glb(GT.sobrat(js, bytes(bb)))
    assert 'tekstura_1_kartinka' in _imena(qa, 'fail'), qa


def test_qa_karta_clearcoat_v_avif_fail():
    """Список «не цветовая» берётся из glb_teksturi (CVETOVYE_KARTY), а не из своего: clearcoat/sheenRoughness в AVIF — fail, в JPEG — review."""
    js, b = GT.razobrat(glb_4karty())
    b = bytearray(b)
    i = GT._dobavit_kartinku(js, b, PNG[1], 'image/png')
    js['textures'].append({'source': i})
    js['materials'][0]['extensions']['KHR_materials_clearcoat'] = {'clearcoatTexture': {'index': len(js['textures']) - 1}}
    js['extensionsUsed'].append('KHR_materials_clearcoat')
    d = GT.sobrat(js, bytes(b))
    nomer = len(js['textures']) - 1
    qa = M.qa_glb(GT.s_kartinkoj(d, avif(1), GT.AVIF, tekstura=nomer, linejnaya=True))
    assert f'tekstura_{nomer}_karta_dannyh' in _imena(qa, 'fail') and qa['status'] == 'fail', qa
    qa = M.qa_glb(GT.s_kartinkoj(d, F.kodirovat(F.kartinka(128, 5), 'JPEG'), None, tekstura=nomer, linejnaya=True))
    assert f'tekstura_{nomer}_karta_dannyh' in _imena(qa, 'review') and qa['status'] == 'review', qa


def test_qa_karta_dannyh_v_webp_fail():
    qa = M.qa_glb(GT.s_kartinkoj(glb_4karty(), F.kodirovat(F.kartinka(128, 6), 'WEBP'), GT.WEBP, tekstura=1, linejnaya=True))
    assert 'tekstura_1_karta_dannyh' in _imena(qa, 'fail') and qa['status'] == 'fail', qa


def test_qa_obrezannyj_glb_fail():
    d = _kandidat()
    qa = M.qa_glb(d[:len(d) // 2])
    assert qa['status'] == 'fail' and ('glb_chitaetsya' in _imena(qa, 'fail') or any(n.endswith('_kartinka') for n in _imena(qa, 'fail'))), qa      # обрезан контейнер ИЛИ картинки в нём


def test_qa_fail_i_review_vmeste_fail():
    js_glb = GT.s_kartinkoj(glb_4karty(), F.kodirovat(F.kartinka(128, 5), 'JPEG'), None, tekstura=1, linejnaya=True)       # review: normal в JPEG
    assert M.qa_glb(js_glb)['status'] == 'review'
    qa = M.qa_glb(js_glb, limit=100)                                                                                         # + fail: размер
    assert qa['status'] == 'fail' and 'razmer' in _imena(qa, 'fail') and 'tekstura_1_karta_dannyh' in _imena(qa, 'review'), qa


def test_qa_ne_glb_fail_bez_padeniya():
    qa = M.qa_glb(b'not a glb at all')
    assert qa['status'] == 'fail' and 'glb_chitaetsya' in _imena(qa, 'fail'), qa


# ── экспорт ──
def test_eksport_cvetovye_avif_karty_dannyh_png():
    d = _kandidat()
    js, b = GT.razobrat(d)
    assert GT.rasshirenie_tekstury(js['textures'][0]) == GT.AVIF and GT.rasshirenie_tekstury(js['textures'][3]) == GT.AVIF
    for i in (1, 2):
        assert GT.bajty_kartinki(js['images'][GT.istochnik(js['textures'][i])], js, b) == PNG[i], i


def test_eksport_karta_dannyh_otkaz():
    for i in (1, 2):
        try:
            M.eksport_avif(glb_4karty(), {i: avif(i)})
        except ValueError as e:
            assert 'карта данных' in str(e), e
        else:
            raise AssertionError(f'карта данных {i} ушла в AVIF')


def test_eksport_bolshe_predela_otkaz():
    try:
        M.eksport_avif(glb_4karty(), {0: avif(0)}, limit=100)
    except ValueError as e:
        assert 'предела' in str(e), e
    else:
        raise AssertionError('файл больше предела отдан')


def test_manifest_setka_bez_chisla_granej():
    m = _manifest()
    m['setka'] = {'glb_sha256': 'c' * 64}
    assert any('n_faces' in e for e in M.proverit_manifest(m)), M.proverit_manifest(m)
    m['setka'] = {'n_faces': True, 'glb_sha256': 'c' * 64}
    assert any('n_faces' in e for e in M.proverit_manifest(m))


def test_manifest_alternativy_po_umolchaniyu_pustoj_spisok():
    m = M.sobrat_manifest({'path': 'o', 'sha256': 'a', 'bytes': 1}, {'path': 'k', 'sha256': 'b', 'bytes': 1}, {'n_faces': 1, 'glb_sha256': 'c'},
                          [{'material_id': 'x', 'part_ids': [1]}])
    assert m['gruppy'][0]['alternativy'] == [] and m['gruppy'][0]['prichina_otkata'] is None, m['gruppy'][0]


def test_predel_glb_zadanie_vladelca():
    assert M.LIMIT_GLB == 5_000_000                                  # задание владельца §8: стартовый предел, пока проект не задал другой


# ── масштаб и хеш финальной версии (обязательный QA конвейера, директор 28.12) ──
def _glb_s_uzlom(**uzel) -> bytes:
    """Квадрат 1×1 м, на узел сцены навешено то, что передали (scale/matrix/translation)."""
    js, b = GT.razobrat(F.kvadrat_glb(PNG[0]))
    js['nodes'][0].update(uzel)
    return GT.sobrat(js, bytes(b))


def _glb_bez_minmax(szhatyj: bool = True) -> bytes:
    """У POSITION нет min/max. `szhatyj` — вершины в сжатом виде (читать нечего): габарит не измерить совсем; иначе вершины читаются."""
    js, b = GT.razobrat(F.kvadrat_glb(PNG[0]))
    js['accessors'][0].pop('min')
    js['accessors'][0].pop('max')
    if szhatyj:
        js['bufferViews'][js['accessors'][0]['bufferView']]['extensions'] = {'EXT_meshopt_compression': {}}
        js['extensionsUsed'] = sorted({*(js.get('extensionsUsed') or []), 'EXT_meshopt_compression'})
    return GT.sobrat(js, bytes(b))


def _gab(glb: bytes):
    return M.masshtab_glb(GT.razobrat(glb)[0])


def test_masshtab_kvadrat_i_uzel():
    assert [round(x, 4) for x in _gab(F.kvadrat_glb(PNG[0]))] == [1.0, 1.0, 0.0]
    assert round(max(_gab(_glb_s_uzlom(scale=[2, 2, 2]))), 4) == 2.0, 'масштаб узла учтён'
    assert round(max(_gab(_glb_s_uzlom(translation=[5, 5, 5]))), 4) == 1.0, 'сдвиг размера не меняет'
    mat = [0.001, 0, 0, 0, 0, 0.001, 0, 0, 0, 0, 0.001, 0, 0, 0, 0, 1]
    assert round(max(_gab(_glb_s_uzlom(matrix=mat))), 6) == 0.001, 'матрица узла учтена'
    q = [0.0, 0.7071068, 0.0, 0.7071068]                                                           # поворот на 90° вокруг Y: квадрат 1×1×0 → 0×1×1, длинная сторона та же
    assert round(max(_gab(_glb_s_uzlom(rotation=q))), 3) == 1.0


def test_masshtab_kvantovannye_pozicii_kak_gltfpack():
    """KHR_mesh_quantization: позиции int16 (min/max в целых), масштаб лежит на узле — габарит должен выйти тем же, что у float-версии."""
    js, b = GT.razobrat(F.kvadrat_glb(PNG[0]))
    js['accessors'][0].update(componentType=5122, min=[-500, -500, 0], max=[500, 500, 0])
    js['nodes'][0]['scale'] = [0.001, 0.001, 0.001]
    assert round(max(M.masshtab_glb(js)), 4) == 1.0
    js['accessors'][0].update(normalized=True, min=[-32767, -32767, 0], max=[32767, 32767, 0])
    js['nodes'][0]['scale'] = [1, 1, 1]
    assert round(max(M.masshtab_glb(js)), 3) == 2.0, 'нормированные: делим на 32767 → [-1, 1] → габарит 2'


def test_masshtab_matrica_uzla_stolbcami_kak_v_gltf():
    """glTF хранит matrix по столбцам: x' = x + 2y, y' = y → квадрат 1×1 даёт 3×1 (транспонированная матрица дала бы 1×3)."""
    mat = [1, 0, 0, 0, 2, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    assert [round(x, 4) for x in _gab(_glb_s_uzlom(matrix=mat))] == [3.0, 1.0, 0.0]


def test_masshtab_chast_geometrii_bez_minmax_ne_izmerim():
    """Один примитив измерен, другой без min/max — габарит неполный, молча отдавать его нельзя."""
    js, _b = GT.razobrat(F.kvadrat_glb(PNG[0]))
    js['accessors'].append({'bufferView': 0, 'componentType': 5126, 'count': 4, 'type': 'VEC3'})
    js['meshes'][0]['primitives'].append({'attributes': {'POSITION': 3}})
    assert M.masshtab_glb(js) is None


def test_masshtab_ne_izmerim_bez_minmax_i_bez_geometrii():
    assert _gab(_glb_bez_minmax()) is None
    js, _b = GT.razobrat(F.kvadrat_glb(PNG[0]))
    js['nodes'] = [{}]
    assert M.masshtab_glb(js) is None


def test_masshtab_fajla_chitaet_fajl():
    with remlab_tmp.tmpdir('mm-') as d:
        p = os.path.join(d, 'a.glb')
        open(p, 'wb').write(_glb_s_uzlom(scale=[3, 3, 3]))
        assert M.masshtab_fajla(p) == 3.0
        q = os.path.join(d, 'ne.glb')
        open(q, 'wb').write(b'n' * 40)
        assert M.masshtab_fajla(q) is None


def _glb_ustarevshij(dlinnaya_zayavlena: float) -> bytes:
    """Квадрат 1×1 м (вершины в бинарной части настоящие), а в JSON заявлена другая длина по Y — как после чистки осколков (Неста №6)."""
    js, b = GT.razobrat(F.kvadrat_glb(PNG[0]))
    a = js['accessors'][0]
    a['max'] = [v * dlinnaya_zayavlena for v in a['max']]
    return GT.sobrat(js, bytes(b))


def test_masshtab_po_vershinam_a_ne_po_ustarevshim_minmax():
    js, b = GT.razobrat(F.kvadrat_glb(PNG[0]))
    real = max(M.masshtab_glb(js, bytes(b)))
    zayavlen = _glb_ustarevshij(1.0)
    assert real == 1.0 and M.masshtab_glb(GT.razobrat(zayavlen)[0]) is not None
    stale = _glb_ustarevshij(2.0)
    js2, b2 = GT.razobrat(stale)
    assert max(M.masshtab_glb(js2)) > 1.2, 'заявленные min/max врут: без бинарной части габарит завышен'
    assert max(M.masshtab_glb(js2, bytes(b2))) == 1.0, 'по вершинам — реальные 1,0 м'


def test_qa_masshtab_ustarevshij_minmax_ne_vliyaet():
    qa = M.qa_glb(_glb_ustarevshij(2.0), masshtab_ozhid=1.0)
    assert qa['status'] == 'pass' and qa['masshtab_dlinnaya_m'] == 1.0 and qa['masshtab_istochnik'] == 'vershiny', qa
    with remlab_tmp.tmpdir('mm-') as d:
        p = os.path.join(d, 'u.glb')
        open(p, 'wb').write(_glb_ustarevshij(2.0))
        assert M.masshtab_fajla(p) == 1.0


def test_qa_masshtab_sovpal_pass_i_otvet_nesyot_sha_i_dlinnuyu():
    kand = F.kvadrat_glb(PNG[0])
    qa = M.qa_glb(kand, masshtab_ozhid=1.0)
    assert qa['status'] == 'pass' and 'masshtab' in {p['imya'] for p in qa['proverki'] if p['status'] == 'pass'}, qa
    assert qa['sha256'] == M.sha256_baytov(kand) and qa['masshtab_dlinnaya_m'] == 1.0, qa
    assert M.qa_glb(_glb_s_uzlom(scale=[1.02, 1.02, 1.02]), masshtab_ozhid=1.0)['status'] == 'pass', '2 % — в допуске'


def test_qa_masshtab_ne_tot_fail():
    for k in (1000.0, 0.001, 1.05):                                                                 # метры↔миллиметры и просто «не тот» размер
        qa = M.qa_glb(_glb_s_uzlom(scale=[k, k, k]), masshtab_ozhid=1.0)
        assert qa['status'] == 'fail' and 'masshtab' in _imena(qa, 'fail'), (k, qa)
    assert M.qa_glb(_glb_s_uzlom(scale=[1000, 1000, 1000]))['status'] == 'pass', 'ожидаемого размера нет — масштаб не сверяем'


def test_qa_masshtab_ne_izmeren_review_ne_pass():
    qa = M.qa_glb(_glb_bez_minmax(), masshtab_ozhid=1.0)
    assert qa['status'] == 'review' and 'masshtab' in _imena(qa, 'review') and qa['masshtab_dlinnaya_m'] is None, ('не измерено ≠ прошёл (урок 923)', qa)


def test_qa_masshtab_istochnik_vershiny_ili_zayavleno_v_tekste_i_otvete():
    qa = M.qa_glb(F.kvadrat_glb(PNG[0]), masshtab_ozhid=1.0)
    tekst = next(p['tekst'] for p in qa['proverki'] if p['imya'] == 'masshtab')
    assert qa['masshtab_istochnik'] == 'vershiny' and 'по вершинам' in tekst and 'заявленным' not in tekst, (qa['masshtab_istochnik'], tekst)
    js, b = GT.razobrat(F.kvadrat_glb(PNG[0]))                                     # вершины сжаты (читать нечего), границы в JSON есть
    js['bufferViews'][js['accessors'][0]['bufferView']]['extensions'] = {'EXT_meshopt_compression': {}}
    js['extensionsUsed'] = sorted({*(js.get('extensionsUsed') or []), 'EXT_meshopt_compression'})
    qa2 = M.qa_glb(GT.sobrat(js, bytes(b)), masshtab_ozhid=1.0)
    tekst2 = next(p['tekst'] for p in qa2['proverki'] if p['imya'] == 'masshtab')
    assert qa2['masshtab_istochnik'] == 'zayavleno' and 'по заявленным min/max' in tekst2 and 'по вершинам' not in tekst2, (qa2['masshtab_istochnik'], tekst2)


def test_qa_masshtab_bez_minmax_no_vershiny_chitayutsya_pass():
    qa = M.qa_glb(_glb_bez_minmax(szhatyj=False), masshtab_ozhid=1.0)
    assert qa['status'] == 'pass' and qa['masshtab_dlinnaya_m'] == 1.0 and qa['masshtab_istochnik'] == 'vershiny', qa


def test_qa_hash_finalnoj():
    kand = F.kvadrat_glb(PNG[0])
    assert M.qa_glb(kand, sha_kandidata_ozhid=M.sha256_baytov(kand))['status'] == 'pass'
    qa = M.qa_glb(kand, sha_kandidata_ozhid='0' * 64)
    assert qa['status'] == 'fail' and 'hash_finalnoj' in _imena(qa, 'fail'), qa
    assert 'hash_finalnoj' not in {p['imya'] for p in M.qa_glb(kand)['proverki']}, 'не просили — не проверяем'


def test_qa_original_po_sha_posle_bez_bajtov():
    orig = glb_4karty()
    sha = M.sha256_baytov(orig)
    assert M.qa_glb(_kandidat(), original_sha_ozhid=sha, original_sha_posle=sha)['status'] == 'pass'
    qa = M.qa_glb(_kandidat(), original_sha_ozhid=sha, original_sha_posle='1' * 64)
    assert 'original_ne_izmenen' in _imena(qa, 'fail'), qa
    assert 'original_ne_izmenen' not in {p['imya'] for p in M.qa_glb(_kandidat(), original_sha_ozhid=sha)['proverki']}, 'нечего сравнивать — не проверяем (как раньше)'


def test_qa_ne_glb_otvet_s_sha256():
    qa = M.qa_glb(b'n' * 30)
    assert qa['status'] == 'fail' and qa['sha256'] == M.sha256_baytov(b'n' * 30) and qa['masshtab_dlinnaya_m'] is None


def test_dopusk_masshtaba_zadan():
    assert M.DOPUSK_MASSHTABA == 0.03


TESTS = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]

if __name__ == '__main__':
    bad = 0
    for t in TESTS:
        try:
            t()
            print('ok  ', t.__name__)
        except AssertionError as e:
            bad += 1
            print('FAIL', t.__name__, e)
    print(f'{len(TESTS) - bad} passed, {bad} failed')
    sys.exit(1 if bad else 0)
