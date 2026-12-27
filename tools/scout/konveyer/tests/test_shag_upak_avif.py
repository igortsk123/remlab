"""Z167-n21 (рецепт Astra §4): шаг «упаковка» читает цветовую текстуру AVIF/WebP — SSIM «до/после» (`shag_upak.color_images` / `ssim_glb`).
Раньше `tex.get('source')` у такой текстуры пуст → «текстура без source — декодера нет» → шаг писал «не проверено» на каждой AVIF-модели.
Без Chromium и gltfpack, на крошечных GLB из `tools/scout/tests/glb_fixture.py`."""
import importlib.util
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
KONV = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, os.path.abspath(os.path.join(KONV, '..', '..', 'assets')))
sys.path.insert(0, os.path.abspath(os.path.join(KONV, '..', 'tests')))
import glb_fixture as F  # noqa: E402
import glb_teksturi as GT  # noqa: E402

_spec = importlib.util.spec_from_file_location('konveyer_shag_upak_avif', os.path.join(KONV, 'shag_upak.py'))
U = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(U)


def _file(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


@pytest.mark.parametrize('glb_f,mime', [(F.glb_avif, 'image/avif'), (F.glb_webp, 'image/webp')])
def test_color_images_chitaet_avif_i_webp(tmp_path, glb_f, mime):
    p = _file(tmp_path, 'm.glb', glb_f())
    out = U.color_images(p)
    assert len(out) == 1 and out[0][0] == 0
    assert out[0][1].size == (192, 192) and out[0][1].convert('RGB').getpixel((10, 10)) is not None


@pytest.mark.parametrize('glb_f', [F.glb_avif, F.glb_webp])
def test_ssim_glb_png_protiv_avif_proshla(tmp_path, glb_f):
    a = _file(tmp_path, 'a.glb', F.glb_png())
    b = _file(tmp_path, 'b.glb', glb_f())
    r = U.ssim_glb(a, b)
    assert r['status'] == U.PROSHLA and r['tekstur'] == 1 and r['ssim_min'] >= U.SSIM_MIN, r      # раньше: ne_provereno «текстура без source»


def test_ssim_glb_lovit_ispechennuyu_avif(tmp_path):
    """AVIF с совсем другой картинкой — не «прошла»: SSIM ловит порчу, а не пропускает всё подряд."""
    from PIL import Image
    seryj = Image.new('RGB', (192, 192), (40, 200, 40))
    plokhoj = GT.s_kartinkoj(F.glb_png(), F.kodirovat(seryj, 'AVIF'), GT.AVIF)
    r = U.ssim_glb(_file(tmp_path, 'a.glb', F.glb_png()), _file(tmp_path, 'b.glb', plokhoj))
    assert r['status'] == U.NE_PROSHLA and r['ssim_min'] < U.SSIM_MIN, r


def test_ktx2_i_chuzhoj_format_po_prezhnemu_ne_proveren(tmp_path):
    js, binb = GT.razobrat(F.glb_png())
    js['images'][0]['mimeType'] = 'image/ktx2'
    r = U.ssim_glb(_file(tmp_path, 'a.glb', GT.sobrat(js, binb)), _file(tmp_path, 'b.glb', F.glb_avif()))
    assert r['status'] == U.NE_PROVERENO and 'декодера нет' in r['prichina'], r
    js['images'][0]['mimeType'] = 'image/gif'
    with pytest.raises(ValueError, match='декодера нет'):
        U.color_images(_file(tmp_path, 'g.glb', GT.sobrat(js, binb)))
    js['textures'][0] = {}                                                  # у текстуры нет вообще никакой картинки
    with pytest.raises(ValueError, match='без source'):
        U.color_images(_file(tmp_path, 'n.glb', GT.sobrat(js, binb)))
