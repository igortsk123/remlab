"""tools/scout/konveyer/normali.py и шаг upak с `dop.upak_normali_izlom` (Z167-n2, 27.12): у сетки TRELLIS нет NORMAL — вьюер красит грани плоско
(«царапины» на упрощённой сетке, r13 Z116-n8). Сглаживаем с порогом излома: плавное — гладко, ребро корпуса — остро. Без сети и машин."""
import json
import os
import shutil

import numpy as np
import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import normali as NM
from tools.scout.konveyer import shag_upak as UP

KARTINKA = b'\x89PNG-kartinka-ne-menyaetsya'


def _glb(V, F, s_normalyami=False, ext=None):
    """GLB из вершин и граней (без NORMAL), с картинкой в буфере — проверить, что её байты не трогаются."""
    v, f = np.asarray(V, '<f4'), np.asarray(F, '<u4').reshape(-1)
    binb = bytearray(KARTINKA + b'\0' * (-len(KARTINKA) % 4))
    vids, acc = [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(KARTINKA)}], []

    def dob(arr, tip, ct, target):
        nonlocal binb
        binb += b'\0' * (-len(binb) % 4)
        vids.append({'buffer': 0, 'byteOffset': len(binb), 'byteLength': arr.nbytes, 'target': target})
        binb += arr.tobytes()
        acc.append({'bufferView': len(vids) - 1, 'componentType': ct, 'count': len(arr) if tip != 'SCALAR' else arr.size, 'type': tip})
        return len(acc) - 1
    at = {'POSITION': dob(v, 'VEC3', 5126, 34962)}
    if s_normalyami:
        at['NORMAL'] = dob(np.tile(np.asarray([[0, 0, 1]], '<f4'), (len(v), 1)), 'VEC3', 5126, 34962)
    ind = dob(f, 'SCALAR', 5125, 34963)
    js = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': 0}], 'bufferViews': vids, 'accessors': acc,
          'images': [{'bufferView': 0, 'mimeType': 'image/png'}], 'meshes': [{'primitives': [{'attributes': at, 'indices': ind}]}]}
    if ext:
        js['extensionsUsed'] = [ext]
    js['buffers'][0]['byteLength'] = len(binb)
    return NM.sobrat(js, bytes(binb))


def _krysha(ugol):
    """Два квадрата по общему ребру x=0, каждый со своими копиями вершин ребра (как шов развёртки); между гранями — излом `ugol` градусов."""
    a = np.radians((180 - ugol) / 2)
    L, P = [-np.cos(a), 0, -np.sin(a)], [np.cos(a), 0, -np.sin(a)]
    V = [[0, 0, 0], [0, 1, 0], [L[0], 0, L[2]], [L[0], 1, L[2]],            # левый: 0 1 — ребро
         [0, 0, 0], [0, 1, 0], [P[0], 0, P[2]], [P[0], 1, P[2]]]            # правый: 4 5 — те же места
    F = [[0, 2, 1], [1, 2, 3], [4, 5, 6], [5, 7, 6]]
    return V, F


def _normali_fayla(b):
    js, binb = NM.razobrat(b)
    pr = js['meshes'][0]['primitives'][0]
    return NM._accessor(js, binb, pr['attributes']['NORMAL']), js, binb


def test_plavnyj_izgib_gladko_rebro_ostro():
    V, F = _krysha(170)                                                   # почти плоско (излом 10°)
    N = NM.normali(np.asarray(V), np.asarray(F), 35)
    assert np.allclose(N[0], N[4], atol=1e-6) and abs(N[0][2]) > 0.99    # копии вершины на шве — одна нормаль, вверх
    V, F = _krysha(90)                                                    # ребро корпуса 90°
    N = NM.normali(np.asarray(V), np.asarray(F), 35)
    assert np.degrees(np.arccos(np.clip(N[0] @ N[4], -1, 1))) > 85         # остаётся острым
    assert np.allclose(NM.normali(np.asarray(V), np.asarray(F), 100)[0], NM.normali(np.asarray(V), np.asarray(F), 100)[4], atol=1e-6)


def test_dobavit_normal_kartinka_i_forma_te_zhe():
    V, F = _krysha(170)
    b = _glb(V, F)
    nb, info = NM.dobavit(b, 35)
    assert info['dobavleno'] == 1 and info['prichina'] == ''
    N, js, binb = _normali_fayla(nb)
    js0, binb0 = NM.razobrat(b)
    pr = js['meshes'][0]['primitives'][0]
    assert N.shape == (8, 3) and np.allclose(np.linalg.norm(N, axis=1), 1)
    assert binb[:len(KARTINKA)] == KARTINKA                                # картинка — те же байты
    assert np.array_equal(NM._accessor(js, binb, pr['attributes']['POSITION']), np.asarray(V, '<f4'))
    nb2, info2 = NM.dobavit(nb, 35)                                        # уже есть — не трогаем
    assert nb2 == nb and info2['dobavleno'] == 0 and info2['uzhe_bylo'] == 1


def test_szhatyj_i_bityj_kak_byl_s_prichinoj():
    V, F = _krysha(170)
    b = _glb(V, F, ext='EXT_meshopt_compression')
    nb, info = NM.dobavit(b, 35)
    assert nb == b and info['dobavleno'] == 0 and 'сжатый' in info['prichina']
    nb, info = NM.dobavit(b'glTFbitiy', 35)
    assert nb == b'glTFbitiy' and info['prichina'].startswith('не прочитан')


@pytest.mark.parametrize('izlom', [35, None])
def test_upak_po_grafu_paket_s_normalyami(tmp_path, monkeypatch, izlom):
    """Граф даёт upak_normali_izlom — упаковка получает файл с NORMAL и число в chisla; нет ключа — вход как был (прежние графы не меняются)."""
    V, F = _krysha(170)
    syr = tmp_path / 'glb_cvet.glb'
    syr.write_bytes(_glb(V, F))
    vidano = {}

    def kak_est(vhod, dst, **kw):
        vidano['b'], vidano['stupeni'] = open(vhod, 'rb').read(), kw.get('stupeni')
        shutil.copyfile(vhod, dst)
        return {'status': 'proshla', 'prichina': '', 'vyhod': {'glb': dst}, 'chisla': {}, 'detali': [], 'popytki': []}
    monkeypatch.setattr(UP, 'upakovat', kak_est)
    monkeypatch.setattr(UP, '_rovno', lambda *a: None)
    monkeypatch.setattr(UP, '_v_razmer_kartochki', lambda t, src, td: (src, ''))
    dop = {'upak_normali_izlom': izlom, 'upak_stupeni': [[4096, 92], [2048, 82]]} if izlom else {}
    rez = UP.run(K.Tovar('112923:1', str(tmp_path), {'glb_cvet': str(syr)}), K.Kontekst(papka_progona=str(tmp_path), versiya_koda="v", dop=dop))
    js, _b = NM.razobrat(vidano['b'])
    est = 'NORMAL' in js['meshes'][0]['primitives'][0]['attributes']
    if izlom:
        assert est and rez.chisla['normali']['dobavleno'] == 1 and rez.chisla['normali']['izlom_grad'] == 35.0
        assert vidano['stupeni'] == ((4096, 92), (2048, 82))
    else:
        assert not est and 'normali' not in rez.chisla and vidano['b'] == syr.read_bytes()


def test_graf_k6t_normali_i_4096():
    g = json.load(open(os.path.join(os.path.dirname(NM.__file__), 'shagi-k6t.json'), encoding='utf-8'))
    assert g['dop']['upak_normali_izlom'] == 35 and g['dop']['upak_stupeni'][0] == [4096, 92]
    assert g['shagi']['upak']['versiya'] == '2'
