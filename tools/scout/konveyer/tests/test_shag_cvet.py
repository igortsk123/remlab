"""`tools/scout/konveyer/shag_cvet.py` — шаг «цвет по частям» (P0-6, р.5, ночь 11→12.12): тесты чистых функций и сквозной проход на синтетической коробке
(нужны numpy, scipy, pillow, trimesh, opencv-python-headless):  python tools/scout/konveyer/tests/test_shag_cvet.py"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_shag_cvet')
import shag_cvet as S  # noqa: E402

LAB_GREY = np.array([60.0, 0.0, 0.0])


def _lab(l, a, b):
    return np.array([l, a, b], float)


# ───────────── группы материалов ─────────────
def test_gruppy_merge_similar_split_different_and_small_zones():
    mean = [_lab(60, 10, 10), _lab(62, 11, 9), _lab(30, 0, 0), _lab(20, 0, 0), _lab(50, 5, 5)]
    names = ['seat', 'back', 'wood frame', 'leg', 'dust']
    share = [0.4, 0.3, 0.2, 0.01, 0.0001]
    g = S.gruppy_materialov(mean, share, names)
    grp = sorted(sorted(x) for x in g['группы'])
    assert [0, 1] in grp                      # сиденье и спинка одного цвета — один материал
    assert [2] in grp                         # другая текстура — отдельный
    assert [3] in grp                         # ножка — своя зона, не склеена и не выкинута
    assert 4 in g['без_сдвига']               # крошечная часть — без сдвига, причина названа
    assert 3 not in g['без_сдвига']


def test_gruppy_small_part_same_colour_not_merged():
    g = S.gruppy_materialov([_lab(60, 10, 10), _lab(60, 10, 10)], [0.5, 0.01], ['sofa body', 'handle'])
    assert sorted(sorted(x) for x in g['группы']) == [[0], [1]]


# ───────────── сдвиг и пределы ─────────────
def test_sdvig_within_limits_untouched():
    sh, fl = S.ogranichit_sdvig(_lab(70, 12, 10), _lab(66, 10, 9))
    assert fl == [] and np.allclose(sh, [4, 2, 1])


def test_sdvig_saturation_capped_at_1_5():
    m = _lab(60, 10, 0)
    sh, fl = S.ogranichit_sdvig(_lab(60, 30, 0), m)        # цель втрое насыщеннее
    assert any('насыщенность' in f for f in fl)
    assert abs(np.hypot(m[1] + sh[1], m[2] + sh[2]) - 15.0) < 0.2   # 10 × 1,5


def test_sdvig_hue_capped_at_15_degrees():
    m = _lab(60, 20, 0)
    t = _lab(60, 0, 20)                                    # поворот на 90°
    sh, fl = S.ogranichit_sdvig(t, m)
    assert any('тон' in f for f in fl)
    ab = m[1:] + sh[1:]
    ang = np.degrees(np.arctan2(ab[1], ab[0]))
    assert abs(ang - 15.0) < 0.5


def test_sdvig_neutral_model_not_hue_limited():
    sh, fl = S.ogranichit_sdvig(_lab(60, 0, 20), _lab(60, 0, 0))   # серая модель: тон не определён
    assert not any('тон' in f or 'насыщенность' in f for f in fl) and abs(sh[2] - 20) < 1e-6


def test_sdvig_lightness_capped():
    sh, fl = S.ogranichit_sdvig(_lab(90, 0, 0), _lab(50, 0, 0))
    assert sh[0] == S.DEFAULTS['dl_max'] and 'светлота' in fl


# ───────────── мерка по части ─────────────
def test_merka_thresholds():
    assert S.merka_chasti(_lab(60, 0, 0), _lab(56, 0, 0))['ok']           # ΔL −4, ΔE 4 — в мерке
    assert not S.merka_chasti(_lab(60, 0, 0), _lab(54, 0, 0))['ok']       # ΔL −6 — темнее порога
    assert S.merka_chasti(_lab(60, 0, 0), _lab(63, 0, 0))['ok']           # светлее на 3 — можно
    assert not S.merka_chasti(_lab(60, 0, 0), _lab(60, 4, 4))['ok']       # ΔE 5,66 > 5
    assert S.merka_chasti(_lab(60, 0, 0), _lab(60, 3, 4))['ok']           # ровно 5


# ───────────── статус шага ─────────────
def _part(st, nm='p', dl=0.0, de=0.0):
    return {'статус': st, 'имя': nm, 'ΔL': dl, 'ΔE': de}


def test_itog_all_ok_is_proshla():
    st, why, n = S.itog_shaga({0: _part('ok'), 1: _part('ok')}, {0: 0.6, 1: 0.4}, {'итог': 'проходит'})
    assert st == S.PROSHLA and why == '' and n['покрытие'] == 1.0


def test_itog_one_bad_part_is_ne_proshla_with_name():
    st, why, _ = S.itog_shaga({0: _part('ok'), 1: _part('ne_ok', 'shelf', -9.0, 12.0)}, {0: 0.6, 1: 0.4})
    assert st == S.NE_PROSHLA and 'shelf' in why and '12.0' in why


def test_itog_pcc_brak_is_ne_proshla_even_if_parts_ok():
    pcc = {'итог': 'брак', 'причины': [{'проверка': 'color_excess', 'причина': 'серое непокрашенное место'}]}
    st, why, _ = S.itog_shaga({0: _part('ok')}, {0: 1.0}, pcc)
    assert st == S.NE_PROSHLA and 'серое непокрашенное' in why


def test_itog_unmeasured_is_never_proshla():
    st, _w, n = S.itog_shaga({0: _part('ne_provereno'), 1: _part('ne_provereno')}, {0: 0.5, 1: 0.5})
    assert st == S.NE_PROVERENO and n['измерено_частей'] == 0
    st2, _w2, n2 = S.itog_shaga({0: _part('ok'), 1: _part('ne_provereno')}, {0: 0.3, 1: 0.7})      # измерено 30 % < 50 %
    assert st2 == S.NE_PROVERENO and n2['покрытие'] == 0.3


def test_itog_tiny_unmeasured_part_does_not_block():
    st, _w, _n = S.itog_shaga({0: _part('ok'), 1: _part('ne_provereno')}, {0: 0.995, 1: 0.005})
    assert st == S.PROSHLA


def test_itog_pcc_not_measured_does_not_fail():
    st, _w, n = S.itog_shaga({0: _part('ok')}, {0: 1.0}, {'итог': 'не измерено', 'ошибка': 'нет фото'})
    assert st == S.PROSHLA and n['paint_color_check'] == 'не измерено'




# ───────────── сквозной проход на синтетической коробке ─────────────
def _have_geo():
    try:
        import cv2  # noqa: F401
        import trimesh  # noqa: F401
        from scipy import ndimage  # noqa: F401
        return True
    except ImportError:
        return False


def _box_glb(path, rgb):
    import trimesh
    from PIL import Image
    b = trimesh.creation.box(extents=(1.0, 0.6, 0.5))
    verts = b.vertices[b.faces].reshape(-1, 3)
    faces = np.arange(len(verts)).reshape(-1, 3)
    uv = (verts[:, :2] - verts[:, :2].min(0)) / np.ptp(verts[:, :2], axis=0)
    m = trimesh.Trimesh(verts, faces, visual=trimesh.visual.TextureVisuals(uv=uv, image=Image.new('RGB', (64, 64), tuple(rgb))), process=False)
    m.export(path)


def _photo_of(true_rgb, d):
    import color_fidelity as CF
    from PIL import Image
    p = os.path.join(d, 'true.glb')
    _box_glb(p, true_rgb)
    j, binc, ii, tex, V, F, uvc = CF.load_glb(p)
    img, msk = CF.render_flat(V, F, CF.face_colors(tex, uvc), 30.0, 8.0, 384)
    rgba = np.dstack([img, (msk * 255).astype(np.uint8)])
    out = os.path.join(d, 'foto.rgba.png')
    Image.fromarray(rgba, 'RGBA').save(out)
    return out


def test_e2e_box_colour_fixed_is_proshla():
    if not _have_geo():
        print('  (нет cv2/trimesh — пропуск)')
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))                      # модель чуть темнее и тусклее фото
        out = os.path.join(d, 'cvet.glb')
        rep = S.vypolnit(glb, foto, out, pcc=False)
        assert os.path.exists(out) and os.path.getsize(out) > 0
        assert rep['статус'] == S.PROSHLA, rep['причина']
        p = rep['части'][0]
        assert p['статус'] == 'ok' and p['ΔE'] <= 5.0 and p['ΔL'] >= -5.0
        assert rep['материалы'][0]['сдвиг'] is not None
        assert rep['svet_tura'] == 'ne_provereno'
        assert os.path.getsize(glb) > 0                    # исходный файл формы на месте


def test_e2e_box_colour_out_of_reach_is_ne_proshla():
    if not _have_geo():
        print('  (нет cv2/trimesh — пропуск)')
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((200, 40, 40), d)                 # красная по фото
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (128, 128, 128))                     # серая модель: за предел сдвига a*b*
        rep = S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), pcc=False)
        assert rep['статус'] == S.NE_PROSHLA, (rep['статус'], rep['причина'])
        assert rep['части'][0]['статус'] == 'ne_ok' and rep['части'][0]['ΔE'] > 5.0


def test_e2e_already_in_merka_is_not_shifted():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((150, 100, 80), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))                      # модель совпадает с фото: сдвига быть не должно
        rep = S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), pcc=False)
        assert rep['материалы'][0]['сдвиг'] == [0.0, 0.0, 0.0] and 'уже в мерке' in rep['материалы'][0]['почему']
        assert rep['статус'] == S.PROSHLA, (rep['статус'], rep['причина'])


def test_e2e_original_glb_bytes_untouched():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))
        before = open(glb, 'rb').read()
        S.vypolnit(glb, foto, os.path.join(d, 'cvet.glb'), pcc=False)
        assert open(glb, 'rb').read() == before


# ───────────── шаг по договору kontrakt.py ─────────────
def _tovar(d, **fayly):
    import kontrakt as K
    return K.Tovar(nomer='112923:123456', papka=d, fayly=fayly)


def _kont(d):
    import kontrakt as K
    return K.Kontekst(papka_progona=d)


def test_run_without_input_is_ne_provereno_no_files():
    with remlab_tmp.tmpdir('cvet-') as d:
        r = S.run(_tovar(d), _kont(d))
    assert r.status == 'ne_provereno' and 'нет файла' in r.prichina and r.vyhod == {}
    r.proverit()


def test_run_bad_input_is_ne_provereno_not_crash():
    with remlab_tmp.tmpdir('cvet-') as d:
        bad = os.path.join(d, 'x.glb')
        open(bad, 'wb').write(b'not a glb')
        r = S.run(_tovar(d, glb_forma=bad, rgba=bad), _kont(d))
    assert r.status == 'ne_provereno' and 'сбой шага цвета' in r.prichina and r.vyhod == {}


def test_run_packed_input_is_ne_provereno_with_reason_not_indexerror():
    import json
    import struct
    with remlab_tmp.tmpdir('cvet-') as d:
        js = json.dumps({'asset': {'version': '2.0'}, 'extensionsUsed': ['EXT_meshopt_compression', 'KHR_mesh_quantization']}).encode()
        js += b' ' * ((4 - len(js) % 4) % 4)
        packed = os.path.join(d, 'packed.glb')
        open(packed, 'wb').write(b'glTF' + struct.pack('<III', 2, 20 + len(js), len(js)) + b'JSON' + js)
        r = S.run(_tovar(d, glb_forma=packed, rgba=packed), _kont(d))
    assert r.status == 'ne_provereno' and 'вход сжат' in r.prichina and 'meshopt' in r.prichina and r.vyhod == {}
    r.proverit()


def test_run_contract_proshla_and_ne_proshla():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((170, 115, 90), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (150, 100, 80))
        pap = os.path.join(d, 'tovar')
        os.makedirs(pap)
        r = S.run(_tovar(pap, glb_forma=glb, rgba=foto), _kont(d))
        assert r.status in ('proshla', 'ne_proshla', 'ne_provereno'), r.status
        r.proverit()                                       # договор: причина у не-proshla, файлы только у не-ne_provereno
        if r.status != 'ne_provereno':
            assert os.path.isfile(r.vyhod['glb_cvet'])
        assert os.path.isfile(os.path.join(pap, 'cvet-otchet.json'))
        assert 'части' in r.chisla and r.chisla['svet_tura'] == 'ne_provereno'


def test_run_tolko_po_chastyam_bez_metok_ne_pravit_cvet():
    with remlab_tmp.tmpdir('cvet-') as d:
        bad = os.path.join(d, 'x.glb')
        open(bad, 'wb').write(b'not a glb')                # до чтения модели дело не доходит
        kont = _kont(d)
        kont.dop = {'cvet_tolko_po_chastyam': True}
        r = S.run(_tovar(d, glb_forma=bad, rgba=bad), kont)
    assert r.status == 'ne_provereno' and 'только по частям' in r.prichina and r.vyhod == {}
    r.proverit()


def test_run_ne_proshla_returns_file_and_reason():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('cvet-') as d:
        foto = _photo_of((200, 40, 40), d)
        glb = os.path.join(d, 'forma.glb')
        _box_glb(glb, (128, 128, 128))
        pap = os.path.join(d, 'tovar')
        os.makedirs(pap)
        r = S.run(_tovar(pap, glb_forma=glb, rgba=foto), _kont(d))
        assert r.status == 'ne_proshla' and r.prichina and os.path.isfile(r.vyhod['glb_cvet'])
        r.proverit()


if __name__ == '__main__':
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('ok  ', name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                print('FAIL', name, type(e).__name__, e)
    print(f'shag_cvet: {"FAIL" if fails else "OK"} ({fails} упало)')
    sys.exit(1 if fails else 0)
