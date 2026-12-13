"""Мерка цвета и отдаваемый файл — один материал (13.12, стул к5: «брак» по блику, которого на сайте нет). Без Chromium: рисовальщик листа подменён."""
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

from tools.scout.konveyer import shag_cvet as C
from tools.scout.konveyer import shag_cvet_k2 as K2

sys.path.append(str(Path(__file__).resolve().parents[3] / 'assets'))
import runtime_mesh as RM  # noqa: E402

MARKA = (RM.weight_rule()['material'] or {}).get('stage_mark')


def _glb(put, extras=None):
    pbr = {'baseColorTexture': {'index': 0}, 'metallicRoughnessTexture': {'index': 1}, 'metallicFactor': 1.0, 'roughnessFactor': 1.0}
    j = {'asset': {'version': '2.0', **({'extras': extras} if extras else {})}, 'materials': [{'pbrMetallicRoughness': pbr, 'occlusionTexture': {'index': 1}}]}
    js = json.dumps(j).encode()
    js += b' ' * ((4 - len(js) % 4) % 4)
    put.write_bytes(struct.pack('<4sII', b'glTF', 2, 28 + len(js)) + struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', 0, 0x004E4942))
    return str(put)


def _material(put):
    b = Path(put).read_bytes()
    return json.loads(b[20:20 + struct.unpack('<I', b[12:16])[0]])['materials'][0]


def test_bez_otmetki_etapa_kadr_matovyj_kak_na_sajte(tmp_path):
    put = C.kak_otdaem(_glb(tmp_path / 'm.glb'), str(tmp_path))
    m = _material(put)
    assert put != str(tmp_path / 'm.glb') and 'metallicRoughnessTexture' not in m['pbrMetallicRoughness'] and 'occlusionTexture' not in m
    assert m['pbrMetallicRoughness']['metallicFactor'] == 0.0 and m['pbrMetallicRoughness']['roughnessFactor'] == 1.0
    assert 'metallicRoughnessTexture' in _material(tmp_path / 'm.glb')['pbrMetallicRoughness']          # исходник не тронут


def test_modeli_etapa_materiala_karty_ostayutsya(tmp_path):
    glb = _glb(tmp_path / 'm.glb', extras={MARKA['key']: MARKA['value']})
    assert C.kak_otdaem(glb, str(tmp_path)) == glb


@pytest.mark.parametrize('snyat', [lambda glb, foto: C.kadry_tura(glb, [(foto, 0.0, 8.0)], 0.0, 8),
                                   lambda glb, foto: K2.kadr_tura(glb, foto, 0.0, 8.0, 8)], ids=['po_chastyam', 'k2'])
def test_oba_snimka_tura_berut_otdavaemyj_material(tmp_path, monkeypatch, snyat):
    import sides_sheet as SS
    from PIL import Image
    videl = []

    def batch(items, out, **kw):
        videl.append(_material(items[0]['glb']))
        d = Path(out) / '_work' / 'm'
        d.mkdir(parents=True)
        Image.fromarray(np.zeros((8, 8, 3), np.uint8)).save(d / '0.png')
        return {'m': {'ok': True}}

    monkeypatch.setattr(SS, 'batch', batch)
    monkeypatch.setattr(C, '_povorot_uzlov', lambda glb: False)
    snyat(_glb(tmp_path / 'm.glb'), str(tmp_path / 'f.png'))
    assert videl and 'metallicRoughnessTexture' not in videl[0]['pbrMetallicRoughness'], videl
