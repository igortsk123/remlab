"""Тесты Z3427 (ves_v_dopusk_c4). Номера товаров — только здесь. Запуск: ~/venvs/scout/bin/python -I -B test_ves_v_dopusk_c4.py (нужны numpy, PIL с AVIF). Файлы — только в системной tmp."""
import io
import json
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
N41 = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, N41)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
import ves_v_dopusk_c4 as W  # noqa: E402
import vorota_vesa as V  # noqa: E402
import vorota_vesa_stranica_v2 as VW  # noqa: E402
from n60_glb_zamena import Glb  # noqa: E402


def kartinka(razmer=384, zerno=18, seed=3):
    rng = np.random.RandomState(seed)
    y, x = np.mgrid[0:razmer, 0:razmer]
    a = np.stack([128 + 90 * np.sin(x / 23.0), 120 + 80 * np.cos(y / 31.0), 100 + 60 * np.sin((x + y) / 41.0)], -1)
    a = a + rng.normal(0, zerno, a.shape)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def sobrat_glb(avif, geom):
    """GLB в формате страницы: bufferView 0 — картинка, bufferView 1 — геометрия с EXT_meshopt_compression.byteOffset после картинки."""
    n_end = (len(avif) + 3) // 4 * 4
    j = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': 0}], 'images': [{'bufferView': 0, 'mimeType': 'image/avif'}],
         'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(avif)},
                         {'buffer': 0, 'byteLength': 0, 'extensions': {'EXT_meshopt_compression': {'buffer': 0, 'byteOffset': n_end, 'byteLength': len(geom), 'count': 1, 'byteStride': 4}}}]}
    binb = avif + b'\0' * (n_end - len(avif)) + geom
    j['buffers'][0]['byteLength'] = len(binb)
    jb = json.dumps(j, separators=(',', ':')).encode()
    jb += b' ' * ((4 - len(jb) % 4) % 4)
    body = struct.pack('<I4s', len(jb), b'JSON') + jb + struct.pack('<I4s', len(binb), b'BIN\0') + binb
    return struct.pack('<4sII', b'glTF', 2, 12 + len(body)) + body


def fikstura(q=95, geom_bajt=20000):
    bio = io.BytesIO()
    kartinka().save(bio, 'AVIF', quality=q, speed=4)
    geom = np.random.RandomState(9).bytes(geom_bajt)
    return sobrat_glb(bio.getvalue(), geom), geom


def test_predel_chisla_iz_zhivoj_stranicy_i_pyat_mb():
    assert W.predel(946340) == 993657          # n45: допуск из Z3401
    assert W.predel(1124220) == 1180431        # n48
    assert W.predel(1806960) == 1897308        # n65
    assert W.predel(10 * 1024 * 1024) == V.MAKS_BAYT


def test_predel_beryot_porog_tolko_iz_vorota_vesa():
    staryj = V.MAKS_PRIROST_PROC
    try:
        V.MAKS_PRIROST_PROC = 10
        assert W.predel(1000000) == 1100000
    finally:
        V.MAKS_PRIROST_PROC = staryj


def test_uzhe_v_dopuske_ne_trogaem():
    data, _ = fikstura()
    rep, gl = W.sozhat(data, len(data))
    assert rep['status'] == 'УЖЕ_В_ДОПУСКЕ' and gl is None
    rep, gl = W.sozhat(data, len(data) * 100 // 105 + 1)       # ровно на границе: предел ≥ размера
    assert rep['status'] == 'УЖЕ_В_ДОПУСКЕ' or gl is not None


def test_szhatie_do_predela_geometriya_ta_zhe_i_vorota_ok():
    data, geom = fikstura()
    baza = int(len(data) / 1.12)
    assert VW.proverit_baza(len(data), baza)[0] == 'НАРУШЕНИЕ'
    rep, gl = W.sozhat(data, baza, shkaly=(1.0, 0.85), speedy=(4,))
    assert gl is not None and rep['status'] in ('СЖАТО_БЕЗ_ПОТЕРИ', 'ПОТЕРЯ_ВИДНА'), rep
    assert len(gl) <= W.predel(baza) and VW.proverit_baza(len(gl), baza)[0] == 'ОК'
    G0, G1 = Glb(data), Glb(gl)
    assert G0.rest == G1.rest and geom in gl                      # геометрия и всё, кроме картинки, байт в байт
    assert G1.js['bufferViews'][1]['extensions']['EXT_meshopt_compression']['byteOffset'] == (G1.js['bufferViews'][0]['byteLength'] + 3) // 4 * 4
    assert Image.open(io.BytesIO(G1.img_bytes)).size == (384, 384) or rep['vybrano']['masshtab'] < 1.0
    assert rep['vybrano']['de00_mediana'] >= 0 and rep['sha256_stalo']
    assert rep['pol']['de00_mediana'] >= 0 and abs(rep['de00_mediana_sverh_pola'] - (rep['vybrano']['de00_mediana'] - rep['pol']['de00_mediana'])) < 0.002


def test_porog_kachestva_otdelyaet_poteryu_ot_sjatiya_bez_poteri():
    data, _ = fikstura()
    baza = int(len(data) / 1.12)
    rep, gl = W.sozhat(data, baza, shkaly=(1.0, 0.85), speedy=(4,), de_med=0.0, de_p95=0.0)           # строже некуда — «потеря видна»
    assert rep['status'] == 'ПОТЕРЯ_ВИДНА' and gl is not None
    rep, gl = W.sozhat(data, baza, shkaly=(1.0, 0.85), speedy=(4,), de_med=100.0, de_p95=100.0)       # мягче некуда — «без потери»
    assert rep['status'] == 'СЖАТО_БЕЗ_ПОТЕРИ'


def test_nevozmozhno_kogda_geometriya_sama_ne_vlezaet():
    data, _ = fikstura()
    rep, gl = W.sozhat(data, 5000, shkaly=(1.0,), speedy=(4,))                                     # предел ~5250 Б — меньше одной геометрии (20000 Б)
    assert rep['status'] == 'НЕВОЗМОЖНО' and gl is None


def test_ostanov_na_krupnom_masshtabe_i_obe_skorosti():
    data, _ = fikstura()
    baza = int(len(data) / 1.12)
    rep, gl = W.sozhat(data, baza, shkaly=(1.0, 0.85, 0.5), speedy=(4, 6), de_med=100.0, de_p95=100.0)
    assert [(k['masshtab'], k['speed']) for k in rep['kandidaty']] == [(1.0, 4), (1.0, 6)]      # прошёл на 1.0 — меньшие масштабы не считаем, обе скорости посчитаны
    assert rep['vybrano']['masshtab'] == 1.0


def test_net_bazy_i_chuzhaya_struktura():
    data, _ = fikstura()
    assert W.sozhat(data, None)[0]['status'] == 'НЕТ_БАЗЫ'
    plohoj = data.replace(b'"bufferView":0', b'"bufferView":1', 1)
    rep, gl = W.sozhat(plohoj, 1000)
    assert rep['status'] == 'НЕВОЗМОЖНО' and gl is None


def test_vyhod_tolko_vnutri_p67():
    data, _ = fikstura()
    p = os.path.join('/tmp', 'ves-test-vhod.glb')
    open(p, 'wb').write(data)
    assert W.main(['--glb', p, '--baza', '1000', '--out', '/tmp/ves-test-out']) == 2


def test_v_kode_net_nomerov_tovarov():
    t = open(os.path.join(HERE, 'ves_v_dopusk_c4.py'), encoding='utf-8').read()
    t = re.sub(r'"""[\s\S]*?"""', '', t)
    assert not re.search(r'\bn\d+\b', t)


if __name__ == '__main__':
    k = 0
    for nm, f in sorted(globals().items()):
        if nm.startswith('test_') and callable(f):
            f()
            print('ok', nm)
            k += 1
    print('# тестов %d' % k)
