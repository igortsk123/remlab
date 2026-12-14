"""Предел потоков OCR (tools/floorplan/ocr_potoki.py): пакеты подменные, настоящий движок не нужен."""
import os
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(__file__), '..', '..')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'floorplan'))
import ocr_potoki as OP  # noqa: E402
import ocr_stroki as OS  # noqa: E402

INTRA = 'EngineConfig.onnxruntime.intra_op_num_threads'
INTER = 'EngineConfig.onnxruntime.inter_op_num_threads'


@pytest.fixture
def pakety(monkeypatch):
    vyzovy, cv = [], []
    ocr = types.ModuleType('rapidocr')
    ocr.RapidOCR = lambda params=None: vyzovy.append(params)
    cv2 = types.ModuleType('cv2')
    cv2.setNumThreads = cv.append
    monkeypatch.setitem(sys.modules, 'rapidocr', ocr)
    monkeypatch.setitem(sys.modules, 'cv2', cv2)
    monkeypatch.delenv('REMLAB_OCR_POTOKI', raising=False)
    return ocr, vyzovy, cv


def test_predel_po_umolchaniyu_i_yavnye_params_vazhnee(pakety):
    ocr, vyzovy, cv = pakety
    assert OP.ogranichit() and OP.ogranichit()                      # второй раз не оборачивает
    ocr.RapidOCR(params={'Rec.lang_type': 'ru'})
    ocr.RapidOCR(params={INTRA: 5})
    assert vyzovy == [{INTRA: 2, INTER: 1, 'Rec.lang_type': 'ru'}, {INTRA: 5, INTER: 1}]
    assert cv == [2, 2]


@pytest.mark.parametrize('v,zhdu', [('1', 1), ('4', 4), ('0', 2), ('много', 2), ('', 2)])
def test_svoj_predel_iz_okruzheniya(v, zhdu):
    assert OP.potoki({'REMLAB_OCR_POTOKI': v}) == zhdu


def test_bez_paketa_ne_padaet(pakety, monkeypatch):
    monkeypatch.setitem(sys.modules, 'rapidocr', None)
    assert OP.ogranichit() is False


def test_stroki_ocr_sozdayut_dvizhok_uzhe_s_predelom(pakety, tmp_path, monkeypatch):
    _, vyzovy, _ = pakety
    (tmp_path / 'words_on_sheet.py').write_text(
        'def ocr_items(p):\n    from rapidocr import RapidOCR\n    RapidOCR(params={})\n    return []\n', encoding='utf-8')
    monkeypatch.delitem(sys.modules, 'words_on_sheet', raising=False)
    monkeypatch.setattr(sys, 'path', list(sys.path))
    try:
        assert OS.stroki(tmp_path / 'list.png', tmp_path) == []
    finally:
        sys.modules.pop('words_on_sheet', None)
    assert vyzovy == [{INTRA: 2, INTER: 1}]
