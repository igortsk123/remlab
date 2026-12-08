"""Ч4: окна одной стены у помещений одного назначения — одной ширины (T-20261207-33; владелец TG 4404/4452; совет 283 § 2 Ч4). Без сети, моделей и данных DEV.
  + спальня 1,40 и гостиная 1,48 на одном фасаде → обе 1,50 (центры на месте, src chistka_Ch4);
  − разные стандарты (1,20 и 1,50) не выравнивает; санузел и кухня — разные назначения; разные стороны дома; блок «дверь балкона + окно»; панорамное;
    расширению мешает конец стены или перегородка — не трогаем;
  выкл (okna_odinakovye.json enabled) — план тот же объект (контроль: тест способен упасть)."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import okna_odinakovye as OD  # noqa: E402
import plan_pravila as PP  # noqa: E402


def sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def plan(w1=1.40, w2=1.48, name1='Спальня', name2='Гостиная', off1=1.0, off2=5.0, extra=(), peregorodki=()):
    """Две комнаты 4×4 рядом; общий фасад сверху одной стеной w_f (y=0, x 0..8): по окну в каждой."""
    walls = [{'id': 'w_f', 'from': [0, 0], 'to': [8, 0], 'kind': 'exterior'}, {'id': 'w_m', 'from': [4, 0], 'to': [4, 4], 'kind': 'interior'},
             {'id': 'w_b', 'from': [0, 4], 'to': [8, 4], 'kind': 'exterior'}, *peregorodki]
    ops = [{'id': 'win1', 'wall': 'w_f', 'type': 'window', 'offset': off1, 'width': w1},
           {'id': 'win2', 'wall': 'w_f', 'type': 'window', 'offset': off2, 'width': w2}, *extra]
    rooms = [{'id': 'a', 'name': name1, 'polygon': sq(0, 0, 4, 4)}, {'id': 'b', 'name': name2, 'polygon': sq(4, 0, 8, 4)}]
    return {'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops, 'rooms': rooms}]}


def okna(p):
    return {o['id']: (o['offset'], o['width'], o.get('src')) for o in p['levels'][0]['openings'] if o['type'] == 'window'}


@pytest.fixture(autouse=True)
def _pravilo_vklyucheno(monkeypatch):
    """На /try правило выключено (владелец TG 4562–4568: только ответ нейросети) — тесты поведения включают его сами."""
    monkeypatch.setitem(OD.PRAVILA, 'enabled', True)


def test_vyklyuchatel():
    zhivoj = json.loads((Path(OD.__file__).resolve().parent / 'okna_odinakovye.json').read_text(encoding='utf-8'))
    assert zhivoj['enabled'] is False and 'TG 4562' in zhivoj['_enabled_why']
    assert 'TG 4452' in OD.PRAVILA['_why']
    p = plan()
    assert OD.primenit(p, pr=dict(OD.PRAVILA, enabled=False)) is p


def test_odin_standart_vyravnivaet_centr_na_meste():
    p = plan()
    do = copy.deepcopy(p)
    notes = []
    q = OD.primenit(p, notes)
    assert p == do
    got = okna(q)
    assert got['win1'] == (0.95, 1.5, 'chistka_Ch4') and got['win2'] == (4.99, 1.5, 'chistka_Ch4')
    assert len(notes) == 1 and '1.50' in notes[0]
    assert OD.primenit(q) is q


@pytest.mark.parametrize('w1,w2', [(1.20, 1.50), (1.20, 1.35), (0.90, 1.80), (1.50, 1.50)])
def test_raznye_standarty_i_ravnye_ne_trogaet(w1, w2):
    p = plan(w1, w2)
    assert OD.primenit(p) is p


@pytest.mark.parametrize('n1,n2', [('Санузел', 'Кухня'), ('Кухня', 'Комната'), ('', 'Комната'), ('Коридор', 'Коридор')])
def test_raznoe_naznachenie_ne_trogaet(n1, n2):
    p = plan(name1=n1, name2=n2)
    assert OD.primenit(p) is p


def test_raznye_storony_doma_ne_gruppa():
    p = plan()
    p['levels'][0]['openings'][1]['wall'] = 'w_b'
    assert OD.primenit(p) is p


def test_blok_s_dveryu_balkona_i_panorama_ne_trogaet():
    p = plan(extra=[{'id': 'd', 'wall': 'w_f', 'type': 'door', 'offset': 6.5, 'width': 0.7}])      # дверь в 2 см от win2
    assert OD.primenit(p) is p
    p = plan()
    p['levels'][0]['openings'][1]['sill'] = 0.1
    assert OD.primenit(p) is p


def test_ne_vlezaet_ne_trogaet():
    p = plan(off1=0.08)                                                     # расширение до 1,50 вышло бы за 10 см от угла
    assert OD.primenit(p) is p
    p = plan(peregorodki=[{'id': 'w_p', 'from': [2.5, 0], 'to': [2.5, 1], 'kind': 'interior'}])    # перегородка у правого края win1
    assert OD.primenit(p) is p


def test_tretye_drugogo_standarta_ostaetsya():
    p = plan(extra=[{'id': 'win3', 'wall': 'w_f', 'type': 'window', 'offset': 2.8, 'width': 0.9}])
    got = okna(OD.primenit(p))
    assert got['win1'][1] == got['win2'][1] == 1.5 and got['win3'] == (2.8, 0.9, None)


def test_v_cepochke_pravil():
    q = PP.primenit(plan())[0]
    assert okna(q) == {'win1': (0.95, 1.5, 'chistka_Ch4'), 'win2': (4.99, 1.5, 'chistka_Ch4')}
    assert not any(v[2] for v in okna(PP.primenit(plan(1.20, 1.50))[0]).values())
