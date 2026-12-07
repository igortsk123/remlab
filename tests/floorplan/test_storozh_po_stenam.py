"""T-20261207-04 (TG 3934): поворот листа отвергается сторожем наклона, только если без него стен «на линии» больше (`try_etazhi._poisk_s_arbitrom`).
Поиск, сторож и замер подменены: снимок и модель не нужны."""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

FP = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
sys.path.insert(0, str(FP / 'etazhi'))
sys.path.insert(0, str(FP))

import storozh_naklona as SNK  # noqa: E402
import try_etazhi as TE  # noqa: E402
import vypryamlenie as V  # noqa: E402

POVOROT = {'fit2': {'gomografiya': [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}, 'sheet2': 'povorot.png', 'fit_g2': {'kto': 'povorot'}}
DRUGOJ = {'fit2': {}, 'sheet2': 'drugoj.png', 'fit_g2': {'kto': 'drugoj'}}


def _zapusk(monkeypatch, tmp_path, vozrazhaet, na, drugoj=DRUGOJ, oshibka=False):
    """na = (стен на линии с поворотом, без него) → (итог, сколько раз мерили)."""
    def poisk(plan, g, fit, Rv, rabota=None):
        return drugoj if Rv['vkl_storozh_naklona'] else POVOROT
    poisk.prichina = None
    zamery = []

    def sten(ctx, plan, sheet, fit, rab):
        if oshibka:
            raise RuntimeError('замер не вышел')
        zamery.append(str(sheet))
        return na[0] if str(sheet) == 'povorot.png' else na[1]
    VYP = SimpleNamespace(poisk_dlya_shaga1=poisk, _kontekst_poiska=lambda *a: {'bb': (0, 0, 1, 1)})
    monkeypatch.setattr(SNK, 'otrezki', lambda *a: None)
    monkeypatch.setattr(SNK, 'schet', lambda *a: {})
    monkeypatch.setattr(SNK, 'prichina', lambda *a: 'линии стали кривее' if vozrazhaet else None)
    monkeypatch.setattr(TE, '_sten_na_linii', sten)
    return TE._poisk_s_arbitrom(None, VYP, {}, np.full((20, 20), 255, np.uint8), {}, {}, tmp_path), len(zamery)


def test_vykl_po_umolchaniyu():
    assert V.load_rules()['vkl_storozh_naklona_po_stenam'] is False


def test_storozh_molchit_povorot_bez_zamerov(monkeypatch, tmp_path):
    assert _zapusk(monkeypatch, tmp_path, False, (0, 9)) == (POVOROT, 0)


@pytest.mark.parametrize('na, itog', [((9, 9), POVOROT), ((10, 9), POVOROT), ((9, 10), DRUGOJ)])
def test_otkaz_tolko_kogda_bez_povorota_bolshe(monkeypatch, tmp_path, na, itog):
    assert _zapusk(monkeypatch, tmp_path, True, na) == (itog, 2)


def test_bez_drugogo_kandidata_merim_ishodnyj_list(monkeypatch, tmp_path):
    assert _zapusk(monkeypatch, tmp_path, True, (5, 8), drugoj=None) == (None, 2)
    assert _zapusk(monkeypatch, tmp_path, True, (8, 5), drugoj=None) == (POVOROT, 2)


def test_zamer_ne_vyshel_povorot_ostaetsya(monkeypatch, tmp_path):
    assert _zapusk(monkeypatch, tmp_path, True, (0, 0), oshibka=True)[0] == POVOROT
