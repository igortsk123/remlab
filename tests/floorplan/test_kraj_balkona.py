"""Край балкона тонкой линией — свой класс стены (T-20261207-04 (в); `tools/floorplan/etazhi/kraj_balkona.py`). Синтетические листы, масштаб 1 px = 1 см.
Положительный: ограждение на тонкой черте → класс «край балкона», свой цвет, мерка не штрафует. Отрицательные: черты нет (выдуманная стена), стена в 30 см от черты
(сдвинутая), черта — грань стены дома, комната не балкон — класс не меняется. Выключатель по умолчанию ВЫКЛ."""
import csv
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tests' / 'floorplan'))
import horoshij as HOR  # noqa: E402
import kraj_balkona as KB  # noqa: E402
from test_sudya_balkony import FIT, balkon, sheet_balkon  # noqa: E402

KLASSY = {'top': 'на линии', 'mid': 'на линии', 'rail': 'выдуманная'}


def _zamer(papka: Path, g, klassy=KLASSY, shapka=30):
    with (papka / 'walls.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['стена', 'класс', 'длина_px'])
        for i, k in klassy.items():
            w.writerow([i, k, 400])
    cv2.imwrite(str(papka / 'overlay.png'), np.vstack([np.full((shapka, g.shape[1], 3), 255, np.uint8), cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)]))


def _klassy(papka: Path) -> dict:
    with (papka / 'walls.csv').open(encoding='utf-8') as f:
        return {r['стена']: r['класс'] for r in csv.DictReader(f)}


def test_po_umolchaniyu_vyklyucheno():
    assert KB.load_rules()['vkl_kraj_balkona'] is False


def test_ograzhdenie_na_chernoj_cherte_poluchaet_svoj_klass_i_cvet(tmp_path):
    plan, g = balkon(), sheet_balkon()
    _zamer(tmp_path, g)
    assert KB.pometit(tmp_path, plan, g, FIT) == ['rail']
    assert _klassy(tmp_path) == {'top': 'на линии', 'mid': 'на линии', 'rail': HOR.KRAJ_BALKONA}
    kadr = cv2.imread(str(tmp_path / 'overlay.png'))
    assert kadr.shape == (24 + 30 + g.shape[0], g.shape[1], 3)
    assert tuple(int(v) for v in kadr[24 + 30 + 520, 300]) == KB.CVET


@pytest.mark.parametrize('chto', ['net_cherty', 'sdvinuta_30', 'gran_doma', 'ne_balkon'])
def test_vydumannaya_ili_sdvinutaya_stena_ne_prohodit(tmp_path, chto):
    plan, g = balkon(), sheet_balkon()
    if chto == 'net_cherty':
        g[515:526, 115:486] = 255
    elif chto == 'sdvinuta_30':
        plan = balkon(rail_y=550)                  # черта на листе по-прежнему на y = 520
    elif chto == 'gran_doma':
        g = sheet_balkon(prodolzhenie=True)
    else:
        room = plan['levels'][0]['rooms'][1]
        room['name'], room['use'] = 'Кухня', 'kitchen'
    _zamer(tmp_path, g)
    do = (tmp_path / 'walls.csv').read_bytes(), (tmp_path / 'overlay.png').read_bytes()
    assert KB.pometit(tmp_path, plan, g, FIT) == []
    assert ((tmp_path / 'walls.csv').read_bytes(), (tmp_path / 'overlay.png').read_bytes()) == do


def test_prinyatuyu_zamerom_stenu_ne_peresmatrivaem(tmp_path):
    plan, g = balkon(), sheet_balkon()
    _zamer(tmp_path, g, {'rail': 'на линии'})
    assert KB.pometit(tmp_path, plan, g, FIT) == []


def test_kadr_ne_togo_razmera_nichego_ne_menyaet(tmp_path):
    plan, g = balkon(), sheet_balkon()
    _zamer(tmp_path, g)
    cv2.imwrite(str(tmp_path / 'overlay.png'), np.zeros((100, 100, 3), np.uint8))
    do = (tmp_path / 'walls.csv').read_bytes()
    with pytest.raises(ValueError):
        KB.pometit(tmp_path, plan, g, FIT)
    assert (tmp_path / 'walls.csv').read_bytes() == do


def test_merka_kraj_balkona_ne_shtrafuet_i_ne_zaschityvaet():
    """4 стены на линии + 2 края балкона: без класса доля 4/6 < 0,8 (не хороший), с классом — 4 из 4. Сами по себе края хорошим план не делают."""
    byl = {'a': 'на линии', 'b': 'на линии', 'c': 'на линии', 'd': 'на линии', 'e': 'выдуманная', 'f': 'выдуманная'}
    stal = dict(byl, e=HOR.KRAJ_BALKONA, f=HOR.KRAJ_BALKONA)
    ocenit = lambda k: HOR.ocenka('floor_plan', 'легло', k, opredelenie='В0', vkl_d=False)
    assert ocenit(byl)['horoshij'] is False
    assert ocenit(stal) == {'mesto_verno': True, 'sten_na_linii': 4, 'sten': 4, 'horoshij': True}
    assert ocenit({'e': HOR.KRAJ_BALKONA})['horoshij'] is False


def test_zamer_zovet_razmetku_tolko_pri_vklyuchennom_pravile(tmp_path, monkeypatch):
    """`try_etazhi._kraj_balkona`: ВЫКЛ → None и файлы не тронуты; ВКЛ → класс записан."""
    import json
    sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
    import try_etazhi as TE
    plan, g = balkon(), sheet_balkon()
    _zamer(tmp_path, g)
    pc, sheet = tmp_path / 'plan.json', tmp_path / 'sheet.png'
    pc.write_text(json.dumps(plan), encoding='utf-8')
    cv2.imwrite(str(sheet), g)
    do = (tmp_path / 'walls.csv').read_bytes()
    assert TE._kraj_balkona(tmp_path, pc, sheet, FIT) is None
    assert (tmp_path / 'walls.csv').read_bytes() == do
    monkeypatch.setattr(KB, 'load_rules', lambda *a, **k: {'vkl_kraj_balkona': True})
    assert TE._kraj_balkona(tmp_path, pc, sheet, FIT) == ['rail']
    assert _klassy(tmp_path)['rail'] == HOR.KRAJ_BALKONA
