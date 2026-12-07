"""T-20261207-04: новый вариант шага, теряющий стены «на линии», заменяется прежним (`try_etazhi._vybrat_po_linii`, `_pravila_otkata`). Шаг и замер подменены."""
import json
import sys
from pathlib import Path

import pytest

FP = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
sys.path.insert(0, str(FP / 'etazhi'))
sys.path.insert(0, str(FP))

import plastilin as PL  # noqa: E402
import try_etazhi as TE  # noqa: E402


def _prognat(prezhnij, novyj, pokr=(0.8, 0.8)):
    zvali = []

    def shag(p):
        zvali.append(p)
        return {'kto': 'prezhnij' if p else 'novyj'}

    def sten(pt):
        i = 0 if pt['kto'] == 'prezhnij' else 1
        n = (prezhnij, novyj)[i]
        if isinstance(n, Exception):
            raise n
        return n, pokr[i]
    pt, zapis = TE._vybrat_po_linii(shag, sten, 4, 0.03)
    return pt['kto'], zapis['otkat'], zvali


def test_poterya_s_porogom_ostavlyaet_prezhnij():
    assert _prognat(19, 15) == ('prezhnij', True, [True, False, True])
    assert _prognat(29, 8) == ('prezhnij', True, [True, False, True])


@pytest.mark.parametrize('prezhnij, novyj', [(35, 32), (20, 20), (10, 14)])
def test_malaya_poterya_i_vyigrysh_ostayutsya_novymi(prezhnij, novyj):
    assert _prognat(prezhnij, novyj) == ('novyj', False, [True, False])


def test_padenie_pokrytiya_bolshe_poroga():
    assert _prognat(20, 20, (0.84, 0.76))[:2] == ('prezhnij', True)
    assert _prognat(20, 20, (0.74, 0.71))[:2] == ('novyj', False)          # ровно порог — не «больше»
    assert _prognat(20, 20, (0.54, 0.61))[:2] == ('novyj', False)
    assert _prognat(20, 20, (0.84, None))[:2] == ('novyj', False)          # покрытие не измерено — признак молчит


def test_zamer_ne_vyshel_ostaetsya_novyj():
    assert _prognat(RuntimeError('нет замера'), 3)[:2] == ('novyj', False)
    assert _prognat(30, RuntimeError('нет замера'))[:2] == ('novyj', False)


def _fajl(tmp_path, **kv):
    p = tmp_path / 'plastilin.json'
    p.write_text(json.dumps(dict(PL.load_rules(), **kv)), encoding='utf-8')
    return p


def test_vykl_po_umolchaniyu_i_bez_novyh_pravil_ne_nuzhen(tmp_path):
    assert PL.load_rules()['vkl_otkat_po_linii'] is False
    assert TE._pravila_otkata(None, None) is None
    assert TE._pravila_otkata(None, _fajl(tmp_path, vkl_pl_pryamoe_ostaetsya=True)) is None          # откат выключен
    assert TE._pravila_otkata(None, _fajl(tmp_path, vkl_otkat_po_linii=True)) is None                  # сравнивать не с чем
    assert TE._pravila_otkata(None, _fajl(tmp_path, vkl_otkat_po_linii=True, vkl_styki_ne_rvem=True)) is not None
