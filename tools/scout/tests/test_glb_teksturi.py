"""Z167-n21: текстуры GLB в AVIF / WebP (EXT_texture_avif / EXT_texture_webp) — рецепт Astra `T-20261227-astra-salad/otvet-polaya/otvet.md` §4–5.
Проверяет ОБЩИЙ модуль `glb_teksturi.py` и два места: ночной сторож `scene_artifacts.glb_textures` и службу фото `mesh_render` (`chitaemyj` → совместимая копия).
Места runtime_mesh (/rt/) — `tools/assets/tests/test_rt_avif.py`, SSIM упаковки — `tools/scout/konveyer/tests/test_shag_upak_avif.py`.
Запуск: python tools/scout/tests/test_glb_teksturi.py (нужны numpy, pillow с AVIF/WebP, trimesh)."""
from __future__ import annotations

import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_glb_teksturi')  # временное теста — на диске, не в /tmp; папка убирается при выходе (T-20261107-13)

import glb_fixture as F  # noqa: E402
import glb_teksturi as GT  # noqa: E402


def _glb_json(data: bytes) -> dict:
    return GT.razobrat(data)[0]


def test_pillow_umeet_avif_i_webp():
    from PIL import features
    assert features.check('avif'), 'в Pillow нет AVIF — ставьте Pillow ≥ 11.3 с libavif'
    assert features.check('webp'), 'в Pillow нет WebP'


def test_istochnik_porjadok_rasshirenij():
    assert GT.istochnik({'source': 3}) == 3
    assert GT.istochnik({'extensions': {GT.AVIF: {'source': 5}}}) == 5            # у текстуры только расширение — раньше возвращалось None
    assert GT.istochnik({'extensions': {GT.WEBP: {'source': 6}}}) == 6
    assert GT.istochnik({'source': 1, 'extensions': {GT.AVIF: {'source': 5}}}) == 5   # расширение главнее запасной картинки
    assert GT.istochnik({'source': 1, 'extensions': {GT.BASISU: {'source': 7}, GT.AVIF: {'source': 5}}}) == 7
    assert GT.istochnik({}) is None and GT.istochnik({'source': True}) is None and GT.istochnik({'extensions': {GT.AVIF: {}}}) is None
    assert GT.rasshirenie_tekstury({'extensions': {GT.AVIF: {'source': 0}}}) == GT.AVIF and GT.rasshirenie_tekstury({'source': 0}) is None


def test_format_po_bajtam_po_podpisi():
    assert GT.format_po_bajtam(F.kodirovat(F.kartinka(32), 'AVIF')) == 'avif'
    assert GT.format_po_bajtam(F.kodirovat(F.kartinka(32), 'WEBP')) == 'webp'
    assert GT.format_po_bajtam(F.kodirovat(F.kartinka(32), 'PNG')) == 'png'
    assert GT.format_po_bajtam(F.kodirovat(F.kartinka(32), 'JPEG')) == 'jpeg'
    assert GT.format_po_bajtam(b'\xabKTX 20\xbb\r\n\x1a\n' + b'0' * 20) == 'ktx2' and GT.format_po_bajtam(b'xxxx') == ''


def test_s_kartinkoj_avif_pravila_rasshirenij_i_ves():
    png = F.glb_png()
    avif = F.glb_avif()
    js = _glb_json(avif)
    t = js['textures'][0]
    assert 'source' not in t and t['extensions'] == {GT.AVIF: {'source': 0}}, t        # запасной картинки нет (рецепт §5.5)
    assert GT.AVIF in js['extensionsUsed'] and GT.AVIF in js['extensionsRequired']
    assert js['images'][0]['mimeType'] == 'image/avif' and len(js['images']) == 1
    b, binb = js['bufferViews'][3], GT.razobrat(avif)[1]
    assert GT.format_po_bajtam(binb[b['byteOffset']: b['byteOffset'] + b['byteLength']]) == 'avif'
    assert len(avif) < len(png) * 0.7, (len(avif), len(png))                          # старая PNG не осталась в чанке — вес упал
    assert 0 <= len(binb) - js['buffers'][0]['byteLength'] < 4, (len(binb), js['buffers'][0]['byteLength'])      # длина буфера = данные, чанк добит до 4
    ws = _glb_json(F.glb_webp())
    assert ws['textures'][0]['extensions'] == {GT.WEBP: {'source': 0}} and GT.WEBP in ws['extensionsRequired'] and ws['images'][0]['mimeType'] == 'image/webp'


def test_s_kartinkoj_otkazyvaet_na_nesovpadenii_formata():
    png = F.glb_png()
    for ext, fmt in ((GT.AVIF, 'WEBP'), (GT.WEBP, 'AVIF'), (GT.AVIF, 'PNG')):
        try:
            GT.s_kartinkoj(png, F.kodirovat(F.kartinka(48), fmt), ext)
        except ValueError:
            continue
        raise AssertionError(f'{ext} с байтами {fmt} должно отказать')
    try:
        GT.s_kartinkoj(png, F.kodirovat(F.kartinka(48), 'AVIF'), None)               # без расширения кладём только PNG/JPEG
    except ValueError:
        pass
    else:
        raise AssertionError('AVIF без расширения — отказ')
    back = GT.s_kartinkoj(F.glb_avif(), F.kodirovat(F.kartinka(48), 'JPEG'), None)     # обратно в обычную: расширение уходит отовсюду
    jb = _glb_json(back)
    assert jb['textures'][0].get('source') == 0 and 'extensions' not in jb['textures'][0] and 'extensionsRequired' not in jb and 'extensionsUsed' not in jb, jb


def test_perepakovat_meshopt_vid_smeshcheniya_celye():
    """Рецепт §5.4: при замене картинки в упакованном GLB пересчитываются смещения, в том числе EXT_meshopt_compression.byteOffset; чужие байты те же."""
    a, b, c, img = b'A' * 13, b'B' * 30, b'C' * 7, b'IMG' * 50
    raskladka = bytearray(207)                                                   # a@0, b@16, картинка@48 (150 байт), c@200 — между ними пустота
    raskladka[0:13], raskladka[16:46], raskladka[48:198], raskladka[200:207] = a, b, img, c
    binb = bytes(raskladka)
    js = {'buffers': [{'byteLength': len(binb)}, {'byteLength': 99, 'extensions': {'EXT_meshopt_compression': {'fallback': True}}}],
          'bufferViews': [
              {'buffer': 1, 'byteLength': 99, 'extensions': {'EXT_meshopt_compression': {'buffer': 0, 'byteOffset': 0, 'byteLength': 13, 'count': 1, 'byteStride': 12, 'mode': 'ATTRIBUTES'}}},
              {'buffer': 0, 'byteOffset': 16, 'byteLength': 30},
              {'buffer': 0, 'byteOffset': 48, 'byteLength': len(img)},
              {'buffer': 1, 'byteLength': 50, 'extensions': {'EXT_meshopt_compression': {'buffer': 0, 'byteOffset': 200, 'byteLength': 7, 'count': 1, 'byteStride': 2, 'mode': 'TRIANGLES'}}}]}
    new = GT.perepakovat(js, binb, {2: b'N' * 10})
    v = js['bufferViews']
    e0, e3 = v[0]['extensions']['EXT_meshopt_compression'], v[3]['extensions']['EXT_meshopt_compression']
    assert new[e0['byteOffset']: e0['byteOffset'] + e0['byteLength']] == a
    assert new[v[1]['byteOffset']: v[1]['byteOffset'] + v[1]['byteLength']] == b
    assert new[v[2]['byteOffset']: v[2]['byteOffset'] + v[2]['byteLength']] == b'N' * 10
    assert new[e3['byteOffset']: e3['byteOffset'] + e3['byteLength']] == c and e3['byteOffset'] < 200, e3        # пустота на месте старой картинки схлопнулась
    assert all(x % 4 == 0 for x in (e0['byteOffset'], v[1]['byteOffset'], v[2]['byteOffset'], e3['byteOffset']))
    assert js['buffers'][0]['byteLength'] == len(new) and v[0]['buffer'] == 1 and v[0]['byteLength'] == 99     # запасной буфер и «разжатая» длина не тронуты


def test_sovmestnaya_kopiya_dlya_trimesh():
    avif = F.glb_avif()
    sov = GT.sovmestnaya_kopiya(avif)
    js = _glb_json(sov)
    assert 'extensions' not in js['textures'][0] and isinstance(js['textures'][0]['source'], int) and 'extensionsUsed' not in js and 'extensionsRequired' not in js, js
    im = js['images'][js['textures'][0]['source']]
    assert im['mimeType'] == 'image/png' and GT.format_po_bajtam(GT.bajty_kartinki(im, js, GT.razobrat(sov)[1])) == 'png'
    assert _glb_json(avif)['textures'][0].get('source') is None                          # исходный GLB не менялся (он иммутабельный bytes, но и JSON тот же)
    plain = F.glb_png()
    assert GT.sovmestnaya_kopiya(plain) is plain                                          # нечего менять — те же байты, ничего не пишется
    # картинка совместимой копии — те же пиксели, что в AVIF (в пределах кодека)
    from PIL import Image
    import io
    a = np.asarray(Image.open(io.BytesIO(GT.bajty_kartinki(js['images'][js['textures'][0]['source']], js, GT.razobrat(sov)[1]))).convert('RGB'), float)
    o = np.asarray(F.kartinka(), float)
    assert np.abs(a - o).mean() < 6, np.abs(a - o).mean()


def test_storozh_scene_artifacts_prinimaet_avif_i_webp():
    import scene_artifacts as SA
    for glb in (F.glb_avif(), F.glb_webp(), F.glb_png()):
        good, probs = SA.glb_textures(glb)
        assert good == 1 and probs == [], (good, probs)


def test_storozh_scene_artifacts_lovit_vranyo_i_bitoe():
    import scene_artifacts as SA
    png_v_avif = GT.sobrat(*_podmena(F.glb_png(), GT.AVIF))                               # расширение AVIF, а байты PNG
    good, probs = SA.glb_textures(png_v_avif)
    assert good == 0 and any('расширение EXT_texture_avif' in p and 'png' in p for p in probs), (good, probs)
    avif = F.glb_avif()
    js, binb = GT.razobrat(avif)
    bv = js['bufferViews'][3]
    bitaya = binb[:bv['byteOffset'] + 40] + b'\x00' * (bv['byteLength'] - 40) + binb[bv['byteOffset'] + bv['byteLength']:]      # заголовок цел, дальше нули
    good, probs = SA.glb_textures(GT.sobrat(js, bitaya))
    assert good == 0 and probs and 'не открывается' in probs[0], (good, probs)


def _podmena(glb: bytes, ext: str):
    """JSON и чанк GLB, в котором у текстуры стоит расширение `ext`, а байты картинки остались PNG (враньё в заявленном формате)."""
    js, binb = GT.razobrat(glb)
    js['textures'][0] = {'extensions': {ext: {'source': 0}}}
    js['images'][0]['mimeType'] = GT.MIME[ext]
    js['extensionsUsed'] = js['extensionsRequired'] = [ext]
    return js, binb


def test_sluzhba_foto_otkroet_avif_i_webp_cherez_sovmestnuyu_kopiyu():
    import mesh_render as MR
    ishod = {}
    with tempfile.TemporaryDirectory(prefix='avif-mr-') as td:
        for nm, glb in (('avif', F.glb_avif()), ('webp', F.glb_webp()), ('png', F.glb_png())):
            ishod[nm] = glb
            p = os.path.join(td, f'{nm}.glb')
            with open(p, 'wb') as f:
                f.write(glb)
            assert MR.pochemu_ne_otkroetsya(p) == '', (nm, MR.pochemu_ne_otkroetsya(p))
            parts = MR.load_parts(p)
            tex, uv = MR.texture_of(parts[0])
            assert tex is not None and uv is not None and tex.shape[0] >= 64, nm            # текстура дошла до растеризатора, а не «серый цвет»
            o = np.asarray(F.kartinka(), float).mean(axis=(0, 1))
            assert np.abs(tex.reshape(-1, 3).mean(axis=0) - o).max() < 4, (nm, tex.reshape(-1, 3).mean(axis=0), o)
        with open(os.path.join(td, 'avif.glb'), 'rb') as f:
            disk = f.read()
        assert disk == ishod['avif']                                                     # файл на диске не тронут (совместимая копия — только временная)
        # другие обязательные расширения, которых загрузчик не умеет, по-прежнему отказ с причиной
        js, binb = GT.razobrat(F.glb_png())
        js['extensionsRequired'] = ['KHR_texture_basisu']
        p = os.path.join(td, 'bas.glb')
        with open(p, 'wb') as f:
            f.write(GT.sobrat(js, binb))
        assert 'KHR_texture_basisu' in MR.pochemu_ne_otkroetsya(p)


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
    print('%d passed, %d failed' % (len(TESTS) - bad, bad))
    sys.exit(1 if bad else 0)
