"""Налезание краски (TG 2987): штанга шкафа 531761 и кромка стола 935022 после цвета должны остаться собой."""
import io
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(os.path.dirname(HERE))
ROOT = os.path.dirname(os.path.dirname(SCOUT))
for _p in (ROOT, os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools.scout.konveyer import nalezanie as NZ   # noqa: E402

BELYJ, DEREVO, TEN_BELOGO = [85.0, 0.0, 0.0], [55.0, 14.0, 24.0], [68.0, 0.5, 1.0]


def test_sdvig_tolko_po_svoemu_materialu_kromka_stola():
    lab = np.array([BELYJ, TEN_BELOGO, DEREVO])
    assert NZ.ves_svoego(lab, np.array(BELYJ)).tolist() == [1.0, 1.0, 0.0]


def _stol(posle_kromki):
    do = np.array([BELYJ] * 60 + [DEREVO] * 40)
    return do, np.array([[75.0, -1.0, -3.0]] * 60 + [posle_kromki] * 40), np.ones(100)


def test_utyanutaya_kromka_brak_a_netronutaya_net():
    do, posle, s = _stol([66.0, 2.0, 4.0])               # дерево уехало вместе с белой рамой
    assert NZ.dolya_utyanutogo(do, posle, s) > NZ.POROG
    do, posle, s = _stol(DEREVO)
    assert NZ.dolya_utyanutogo(do, posle, s) == 0.0


def test_svoj_sdvig_kazhdoj_chasti_ne_brak():
    do, posle, s = _stol([45.0, 14.0, 24.0])
    chast = np.array([0] * 60 + [1] * 40)                 # кромка — своя часть со своим сдвигом
    assert NZ.dolya_utyanutogo(do, posle, s, chast) == 0.0


def test_propavshij_metall_shtangi():
    lab, s = np.array([BELYJ] * 100), np.ones(100)
    do, posle = np.r_[np.zeros(98), [253, 253]], np.zeros(100)
    assert NZ.dolya_utyanutogo(lab, lab, s, None, do, posle) > NZ.POROG
    assert NZ.dolya_utyanutogo(lab, lab, s, None, do, do) == 0.0


def test_rovnyj_blesk_ne_snimaet_metall_shtangi():
    from tools.scout.konveyer import shag_cvet_k2 as K2
    import a1_tone as A
    mr = np.zeros((8, 8, 3), np.uint8)
    mr[..., 1], mr[..., 2] = 60, 100                      # пятна генератора «металл 0,4»
    mr[:2, :, 2] = 253                                    # штанга
    buf = io.BytesIO()
    Image.fromarray(mr).save(buf, 'PNG')
    png = buf.getvalue()
    j = {'asset': {'version': '2.0'}, 'materials': [{'pbrMetallicRoughness': {'metallicRoughnessTexture': {'index': 0}}}], 'textures': [{'source': 0}],
         'images': [{'bufferView': 0, 'mimeType': 'image/png'}], 'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(png)}], 'buffers': [{'byteLength': len(png)}]}
    nj, nb, pravil = K2.rovnyj_blesk(j, png, np.ones((8, 8), bool))
    out = np.array(Image.open(io.BytesIO(A.image_bytes(nj, nb, 0))).convert('RGB'))
    assert pravil and (out[:2, :, 2] == 253).all() and (out[2:, :, 2] == 0).all()


def test_melkij_metall_detal_a_metallicheskaya_veshch_net():
    vsya = np.ones((10, 10), bool)
    m = np.zeros((10, 10), bool)
    m[0] = True                                           # штанга — 10 %
    assert NZ.detal(m, vsya).sum() == 10
    assert NZ.detal(vsya, vsya).sum() == 0                # вещь из металла целиком: цвет правится
    assert NZ.detal(None, vsya).sum() == 0
