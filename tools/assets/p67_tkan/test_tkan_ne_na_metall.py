"""Тесты tkan_ne_na_metall.py (Z4308: перенос из /mnt/a2 в репо): чистые функции на синтетике, без GLB и cpu-тяжёлого. Номера товаров — только здесь."""
import os
import re
import sys

import numpy as np
import pytest

import cv2  # noqa: E402,F401 — в CI есть (requirements-ci-scout-*.txt); молчаливый пропуск не допускаем
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'p67_zashchita'))
import tkan_ne_na_metall as T  # noqa: E402

SHAPE = (64, 64)


def rgb(v):
    return np.full(SHAPE + (3,), v, np.uint8)


def reg(r0, r1, c0, c1):
    m = np.zeros(SHAPE, bool)
    m[r0:r1, c0:c1] = True
    return m


def test_izmennye_odinakovye_nichego_ne_dayut():
    a = rgb(120)
    assert not T.izmennye(a, a.copy()).any()


def test_izmennye_shum_pererzhatiya_ne_izmenenie():
    a = rgb(120)
    rng = np.random.default_rng(1)
    b = np.clip(a.astype(int) + rng.integers(-2, 3, a.shape), 0, 255).astype(np.uint8)
    assert not T.izmennye(a, b).any()


def test_izmennye_vidit_zalituyu_oblast():
    a = rgb(120)
    b = a.copy()
    b[10:30, 10:30] = (200, 60, 60)
    m = T.izmennye(a, b)
    assert m[20, 20] and not m[50, 50]
    assert 300 <= int(m.sum()) <= 600


def test_izmennye_raznyj_razmer_oshibka():
    with pytest.raises(ValueError):
        T.izmennye(rgb(1), np.zeros((32, 32, 3), np.uint8))


def test_maski_detalej_perekrytie_schitaetsya():
    uv = np.array([[[2, 2], [30, 2], [2, 30]], [[10, 10], [40, 10], [10, 40]]], float)
    det = np.array(['dA', 'dB'], dtype=object)
    masks, cover = T.maski_detalej(uv, det, SHAPE)
    assert set(masks) == {'dA', 'dB'}
    assert masks['dA'].any() and masks['dB'].any()
    assert int(cover.max()) == 2 and int(cover[(masks['dA'] & masks['dB'])].min()) == 2
    assert int(cover[masks['dA'] & ~masks['dB']].max()) == 1


def test_klass_detali_tochnyj_potom_osnova_potom_none():
    f5 = {'d0': ('metall', 'a'), 'd0.1': ('derevo', 'b')}
    assert T.klass_detali('d0.1', f5) == ('derevo', 'b')
    assert T.klass_detali('d0.7', f5) == ('metall', 'a')
    assert T.klass_detali('s9', f5) is None


def test_zapret_klassy_i_odnoton():
    assert T.zapret(('metall', 'x')) and T.zapret(('derevo', 'x')) and T.zapret(('tkan', 'odnoton'))
    assert not T.zapret(('tkan', 'foto')) and not T.zapret(None)


def _ocenka(izm, izk=None):
    masks = {'d0': reg(0, 20, 0, 20), 'd1': reg(0, 20, 30, 50), 'd2': reg(40, 60, 0, 20), 'd3': reg(60, 63, 40, 43)}
    cover = sum(m.astype(np.uint8) for m in masks.values())
    f5 = {'d0': ('metall', 'a'), 'd1': ('tkan', 'foto'), 'd3': ('metall', 'a')}
    rows = T.ocenit(izm, masks, cover, f5, izm_kontrol=izk)
    return {r['id']: r for r in rows}


def test_ocenit_statusy_po_klassam():
    by = _ocenka(reg(0, 20, 0, 20) | reg(0, 20, 30, 50))
    assert by['d0']['status'] == 'FAIL' and by['d0']['izm_chistaya'] == 1.0
    assert by['d1']['status'] == 'ne_zapret'          # обивка — ткань здесь и должна быть
    assert by['d2']['status'] == 'UNKNOWN'            # класс неизвестен — не «можно»
    assert by['d3']['status'] == 'malo'               # мелочь — пропущена с пометкой


def test_ocenit_chistyj_metall_ok_i_shum_vychitaetsya():
    assert _ocenka(np.zeros(SHAPE, bool))['d0']['status'] == 'ok'
    izm = reg(0, 20, 0, 20)
    assert _ocenka(izm, izm.copy())['d0']['status'] == 'ok'          # то же изменение дал и контроль пересжатия — это шум


def test_itog_modeli():
    ok = dict(status='ok')
    assert T.itog_modeli([ok, dict(status='FAIL')]) == 'FAIL'
    assert T.itog_modeli([dict(status='ne_zapret')]) == 'UNKNOWN'     # нет проверенных запретных деталей — не «чисто»
    assert T.itog_modeli([ok, dict(status='UNKNOWN')]) == 'UNKNOWN'
    assert T.itog_modeli([ok, dict(status='malo'), dict(status='ne_zapret')]) == 'chisto'


def test_odin_istochnik_v_repo(monkeypatch):
    """защита соседей берёт модуль из репо (p67_tkan), а не из /mnt/a2; n60_glb_zamena ищется в tools/assets"""
    import zashchita_sosedej as Z
    assert os.path.dirname(os.path.abspath(Z._tkan().__file__)) == HERE
    assert os.path.isfile(os.path.join(T.ASSETS, 'n60_glb_zamena.py'))
    monkeypatch.delenv('TKAN_KOD', raising=False)
    assert T._kod() == T.ASSETS
    monkeypatch.setenv('TKAN_KOD', '/tmp/inoj')
    assert T._kod() == '/tmp/inoj'


def test_pyatna_tozhe_berut_modul_iz_repo():
    """pyatna_detalej и zerno_ostrova перед `import tkan_ne_na_metall` ставят в путь p67_tkan (один источник, не /mnt/a2)"""
    pyatna = os.path.join(os.path.dirname(HERE), 'p67_pyatna')
    for fn in ('pyatna_detalej.py', 'zerno_ostrova.py'):
        src = open(os.path.join(pyatna, fn), encoding='utf-8').read()
        i = src.index('import tkan_ne_na_metall as T')
        assert "'p67_tkan')" in src[max(0, i - 400):i], fn


def test_bez_nomerov_tovarov_v_kode():
    src = open(os.path.join(HERE, 'tkan_ne_na_metall.py'), encoding='utf-8').read()
    src = re.sub(r'""".*?"""', '', src, flags=re.S)
    assert not re.search(r"['\"]n\d{1,2}['\"]", src)
