"""Пересчёт примерных площадей (Н8, план ploshchadi-primernye-01 Ф3): общие примеры tests/fixtures/ploshchadi-primernye.json — те же гоняет TS-тест
tests/unit/areas-approx.test.ts. Модель и сеть не нужны."""
import copy
import json
import sys
from pathlib import Path

import pytest

KORNI = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KORNI / 'tools' / 'floorplan' / 'etazhi'))
import ploshchadi_primernye as P  # noqa: E402

SLUCHAI = json.loads((KORNI / 'tests' / 'fixtures' / 'ploshchadi-primernye.json').read_text(encoding='utf-8'))['cases']


def _idi(c):
    return c['what'][:50]


def _vypolnit(c):
    return (P.pravka(c['rooms'], c['edit']['id'], c['edit']['value'], c['total'], c.get('rules'))
            if 'edit' in c else P.pereschitat(c['rooms'], c['total'], c.get('rules')))


@pytest.mark.parametrize('c', SLUCHAI, ids=_idi)
def test_obshchie_primery(c):
    want = c['want']
    if want.get('rejected'):
        with pytest.raises(ValueError):
            _vypolnit(c)
        return
    rez = _vypolnit(c)
    po = {r['id']: r for r in rez['komnaty']}
    for i, v in want['areas'].items():
        assert po[i]['area'] == pytest.approx(v, abs=1e-9), i
    for i, v in want.get('approx', {}).items():
        assert po[i]['area_approx'] is v, i
    for i, v in want.get('by', {}).items():
        assert po[i]['area_by'] == v, i
    assert rez['proverit'] is want['check']
    assert rez['prichina'] == want['why']


@pytest.mark.parametrize('c', [c for c in SLUCHAI if not c['want'].get('rejected')], ids=_idi)
def test_tochnye_ne_menyayutsya_i_vhod_ne_trogaetsya(c):
    """Точные (с листа или от человека) — те же числа; входной список не изменён."""
    vkhod = copy.deepcopy(c['rooms'])
    rez = _vypolnit(c)
    assert c['rooms'] == vkhod
    redakt = c.get('edit', {}).get('id')
    for r0 in vkhod:
        r = next(x for x in rez['komnaty'] if x['id'] == r0['id'])
        if r0.get('area_approx') is not True and r0['id'] != redakt:
            assert r['area'] == r0['area'], r0['id']


@pytest.mark.parametrize('c', [c for c in SLUCHAI if not c['want'].get('rejected') and 'edit' not in c], ids=_idi)
def test_povtor_dayet_to_zhe(c):
    """Пересчёт идемпотентен: второй раз — те же числа."""
    r1 = P.pereschitat(c['rooms'], c['total'], c.get('rules'))
    r2 = P.pereschitat(r1['komnaty'], c['total'], c.get('rules'))
    assert [x['area'] for x in r2['komnaty']] == [x['area'] for x in r1['komnaty']]


def test_summa_ravna_obshchej():
    """Правка одной примерной: точные + пересчитанные примерные = общая (план Ф3 «сумма = S»)."""
    c = next(x for x in SLUCHAI if x['what'].startswith('человек поправил примерную B до 25'))
    rez = _vypolnit(c)
    assert sum(r['area'] for r in rez['komnaty']) == pytest.approx(c['total'], abs=1e-9)


def test_vyklyuchatel_po_umolchaniyu_vklyuchen():
    assert P.PRAVILA['enabled'] is True
    assert P.PRAVILA['min_primernaya_m2'] == 0.5


def test_kontur_m2():
    assert P.kontur_m2([[0, 0], [4, 0], [4, 5], [0, 5]]) == 20
    assert P.kontur_m2([[0, 0], [1, 1]]) == 0
    assert P.kontur_m2(None) == 0
