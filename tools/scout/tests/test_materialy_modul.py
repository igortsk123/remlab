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
