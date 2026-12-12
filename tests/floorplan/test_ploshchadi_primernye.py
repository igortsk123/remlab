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


# ── area = null → length × width, area_approx=true, area_by="код" (e038: лист без печатных площадей) ───────────────────────────────

E038 = json.loads((KORNI / 'tests' / 'fixtures' / 'e038-opus-komnaty.json').read_text(encoding='utf-8'))


def test_e038_null_ploshchadi_ocenivayutsya_po_dlina_shirina():
    rez = P.pereschitat(E038['rooms'], None)
    assert rez['proverit'] is False and rez['prichina'] is None
    for r in rez['komnaty']:
        assert r['area'] == pytest.approx(E038['want_area'][r['id']], abs=1e-9), r['id']
        assert r['area_approx'] is True and r['area_by'] == 'код', r['id']
    assert all(r['area'] is None for r in E038['rooms'])                       # вход не тронут


def test_ocenka_ne_trogaet_est_ploshchad_i_bez_razmerov():
    komnaty = [{'id': 'a', 'area': 12.5, 'area_approx': False, 'length': 3, 'width': 3},
               {'id': 'b', 'area': None, 'length': None, 'width': 2},
               {'id': 'c', 'area': None, 'length': 0, 'width': 2},
               {'id': 'd', 'area': None, 'length': 2, 'width': 2.5}]
    po = {r['id']: r for r in P.ocenit_po_razmeram(komnaty)}
    assert po['a']['area'] == 12.5 and po['a']['area_approx'] is False and 'area_by' not in po['a']
    assert po['b']['area'] is None and po['c']['area'] is None
    assert po['d']['area'] == 5.0 and po['d']['area_approx'] is True and po['d']['area_by'] == 'код'


def test_ocenka_pod_tem_zhe_vyklyuchatelem():
    rez = P.pereschitat(E038['rooms'], None, {'enabled': False})
    assert all(r['area'] is None and 'area_approx' not in r for r in rez['komnaty'])


def test_ocenka_potom_proporcionalno_pri_obshchej_ploshchadi():
    """Есть общая S и одна точная: остальные (оценки по размерам) делят остаток по контурам; точная не тронута."""
    komnaty = copy.deepcopy(E038['rooms'])
    komnaty[0]['area'], komnaty[0]['area_approx'] = 12.0, False
    rez = P.pereschitat(komnaty, 100.0)
    po = {r['id']: r for r in rez['komnaty']}
    assert po['r1']['area'] == 12.0 and rez['proverit'] is False
    assert sum(r['area'] for r in rez['komnaty']) == pytest.approx(100.0, abs=1e-9)
    assert all(po[i]['area_by'] == 'код' for i in po if i != 'r1')


# ── метка «~» в итоге /try (pometit_v_result): комнаты без напечатанной площади / area_approx от нейросети ─────────────────────────────

def _itog_i_plan():
    plan = {'levels': [{'rooms': [
        {'id': 'a', 'area': 12.5, 'polygon': [[0, 0], [1, 0], [1, 1]]},                      # напечатана — точная
        {'id': 'b', 'area': None, 'polygon': [[0, 0], [1, 0], [1, 1]]},                      # не напечатана — «код»
        {'id': 'c', 'area': 9.0, 'area_approx': True, 'polygon': [[0, 0], [1, 0], [1, 1]]},  # от нейросети — «нейросеть»
        {'id': 'd', 'area': 0, 'polygon': [[0, 0], [1, 0], [1, 1]]}]}]}
    res = {'panels': [{'rooms': [{'id': 'p0-r0', 'areaM2': 12.5, 'flags': ['area_from_label']}, {'id': 'p0-r1', 'areaM2': 7.0, 'flags': []},
                                 {'id': 'p0-r2', 'areaM2': 9.0, 'flags': ['area_from_label']}, {'id': 'p0-r3', 'areaM2': 3.0, 'flags': ['outdoor']},
                                 {'id': 'p0-r9', 'areaM2': 1.0, 'flags': []}]}]}
    return res, plan


def test_metka_v_itoge_po_umolchaniyu_vklyuchena_i_vyklyuchatelem_gasitsya():
    # T-20261212-24: на этажах «~» есть, на /try тоже (владелец TG 5339–5345); false в правиле — итог как был
    assert P.PRAVILA['metka_v_itoge'] is True
    res, plan = _itog_i_plan()
    assert P.pometit_v_result(res, plan, {'metka_v_itoge': False}) == 0 and 'area_approx' not in str(res)


def test_metka_v_itoge_pomechaet_tolko_bez_pechatnoj_ili_ot_nejroseti():
    res, plan = _itog_i_plan()
    assert P.pometit_v_result(res, plan, {'metka_v_itoge': True}) == 3
    po = {r['id']: r for r in res['panels'][0]['rooms']}
    assert 'area_approx' not in po['p0-r0']['flags'] and 'area_approx' not in po['p0-r0']                     # с листа — точная
    assert po['p0-r1']['flags'] == ['area_approx'] and po['p0-r1']['area_approx'] is True and po['p0-r1']['area_by'] == 'код'
    assert po['p0-r2']['flags'] == ['area_from_label', 'area_approx'] and po['p0-r2']['area_by'] == 'нейросеть'
    assert po['p0-r3']['flags'] == ['outdoor', 'area_approx']                                                 # площадь 0 — не напечатана
    assert 'area_approx' not in po['p0-r9']['flags']                                                           # комнаты нет в плане — не трогаем
    assert po['p0-r1']['areaM2'] == 7.0                                                                        # показываемая площадь не меняется
    assert P.pometit_v_result(res, plan, {'metka_v_itoge': True}) == 3 and po['p0-r1']['flags'] == ['area_approx']   # повтор не дублирует флаг


def test_metka_v_itoge_pod_vyklyuchatelem_enabled_i_bez_paneli():
    res, plan = _itog_i_plan()
    assert P.pometit_v_result(res, plan, {'metka_v_itoge': True, 'enabled': False}) == 0
    assert P.pometit_v_result({}, plan, {'metka_v_itoge': True}) == 0 and P.pometit_v_result(res, {}, {'metka_v_itoge': True}) == 0


def test_metka_v_itoge_e038_vse_komnaty_pomecheny():
    plan = {'levels': [{'rooms': E038['rooms']}]}
    res = {'panels': [{'rooms': [{'id': 'p0-r%d' % j, 'areaM2': 1.0, 'flags': []} for j in range(8)]}]}
    assert P.pometit_v_result(res, plan, {'metka_v_itoge': True}) == 8
    assert all('area_approx' in r['flags'] and r['area_by'] == 'код' for r in res['panels'][0]['rooms'])


# ── готовые файлы тура: pometit_d и командная строка `metka` (тестовый сайт сотни) ──────────────────────────────────────────────────────

def _d_file():
    return {'trial': {'panels': [{'rooms': [
        {'id': 'hall-1', 'src_id': 'p0-r0', 'areaM2': 6.6, 'flags': ['area_from_label']},
        {'id': 'corr', 'src_id': 'p0-r1', 'areaM2': 7.85, 'flags': []},
        {'id': 'loj', 'src_id': 'p0-r2', 'areaM2': 3.0, 'flags': ['outdoor']}]}]}}


def test_pometit_d_bez_plana_po_flagu_area_from_label():
    d = _d_file()
    assert P.pometit_d(d, None, {'metka_v_itoge': True}) == 2
    po = {r['id']: r for r in d['trial']['panels'][0]['rooms']}
    assert 'area_approx' not in po['hall-1']['flags'] and 'area_approx' not in po['hall-1']
    assert po['corr']['flags'] == ['area_approx'] and po['corr']['area_approx'] is True and po['corr']['area_by'] == 'код'
    assert po['loj']['flags'] == ['outdoor', 'area_approx']
    assert P.pometit_d(d, None, {'metka_v_itoge': True}) == 2 and po['corr']['flags'] == ['area_approx']     # повтор не дублирует


def test_pometit_d_s_planom_i_vyklyuchatel_gasit():
    d = _d_file()
    assert P.pometit_d(d, None, {'metka_v_itoge': False}) == 0 and 'area_approx' not in str(d)      # T-20261212-24: по умолчанию метка включена
    plan = {'levels': [{'rooms': [{'area': 6.6}, {'area': 9.0, 'area_approx': True}, {'area': 3.0}]}]}
    assert P.pometit_d(d, plan, {'metka_v_itoge': True}) == 1
    assert d['trial']['panels'][0]['rooms'][1]['area_by'] == 'нейросеть'
    assert P.pometit_d({}, None, {'metka_v_itoge': True}) == 0


def test_cli_metka_vklyuchaet_vyklyuchatel_sam(tmp_path):
    import subprocess
    f = tmp_path / 'd.json'
    f.write_text(json.dumps(_d_file(), ensure_ascii=False), encoding='utf-8')
    r = subprocess.run([sys.executable, '-I', str(KORNI / 'tools' / 'floorplan' / 'etazhi' / 'ploshchadi_primernye.py'), 'metka', str(f), '--out', str(tmp_path / 'o.json')],
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == '2', r.stderr
    o = json.loads((tmp_path / 'o.json').read_text(encoding='utf-8'))
    assert o['trial']['panels'][0]['rooms'][1]['area_approx'] is True
    assert 'area_approx' not in f.read_text(encoding='utf-8')                                      # без --out исходный не тронут, пока не просили
    assert P.PRAVILA['metka_v_itoge'] is True                                                      # T-20261212-24: «~» на /try включён правилом (как на этажах)
