"""Ч3: стекло балкона и лоджии (T-20261207-33; владелец TG 4404/4452; план etazhi-nejroset-chistki-01 Ф2, совет 283 § 2 Ч3). Без сети, моделей и данных DEV.
  + балкон с окном только на фронте → торцы застеклены (src chistka_Ch3); балкон без окон → фронт и торцы; общая с квартирой стена — без окна;
  + лоджия → только фронт, торцы глухие; лоджия, утопленная между комнатами, — фронт по короткой стороне;
  − комната с именем «Комната» (случай salavat-14712544) → ничего; широкое помещение «Балкон» внутри квартиры → ничего; открытое ограждение → без окон;
  выкл (steklo_balkona.json enabled) — план тот же объект (контроль: тест способен упасть)."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import plan_pravila as PP  # noqa: E402
import steklo_balkona as SB  # noqa: E402
import tip_komnaty as TK  # noqa: E402


def sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def plan(name='Балкон', ops=(), units='m', walls_extra=None, balkon=None):
    """Комната A 4×4 (y 0..4); снаружи под ней помещение B 3×1,2 (контуры по осям стен): общая стена w_sh (y=4), фронт w_bot (y=5,2), торцы w_l, w_r."""
    s = 100.0 if units == 'cm' else 1.0
    w = lambda i, a, b, kind='exterior': {'id': i, 'from': [a[0] * s, a[1] * s], 'to': [b[0] * s, b[1] * s], 'kind': kind}
    walls = [w('w_t', (0, 0), (4, 0)), w('w_al', (0, 0), (0, 4)), w('w_ar', (4, 0), (4, 4)), w('w_sh', (0, 4), (4, 4)),
             w('w_bot', (0.5, 5.2), (3.5, 5.2)), w('w_l', (0.5, 4), (0.5, 5.2)), w('w_r', (3.5, 4), (3.5, 5.2))]
    for x in walls:
        x.update((walls_extra or {}).get(x['id'], {}))
    ops = [{'id': 'd_bal', 'wall': 'w_sh', 'type': 'door', 'offset': 1.5, 'width': 0.8}, *ops]
    ops = [dict(o, offset=o['offset'] * s, width=o['width'] * s) for o in ops]
    f = lambda pts: [[x * s, y * s] for x, y in pts]
    rooms = [{'id': 'A', 'name': 'Комната', 'polygon': f(sq(0, 0, 4, 4))},
             {'id': 'B', 'name': name, 'polygon': f(sq(0.5, 4, 3.5, 5.2)), **(balkon or {})}]
    return {'units': units, 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops, 'rooms': rooms}]}


def novye(p):
    return {o['wall']: (o['offset'], o['width']) for o in p['levels'][0]['openings'] if o.get('src') == 'chistka_Ch3'}


FRONT = {'id': 'win_f', 'wall': 'w_bot', 'type': 'window', 'offset': 0.2, 'width': 2.6}


@pytest.fixture(autouse=True)
def _pravilo_vklyucheno(monkeypatch):
    """На /try правило выключено (владелец TG 4562–4568: только ответ нейросети) — тесты поведения включают его сами."""
    monkeypatch.setitem(SB.PRAVILA, 'enabled', True)


def test_vyklyuchatel():
    zhivoj = json.loads((Path(SB.__file__).resolve().parent / 'steklo_balkona.json').read_text(encoding='utf-8'))
    assert zhivoj['enabled'] is False and 'TG 4562' in zhivoj['_enabled_why']
    assert 'TG 4452' in SB.PRAVILA['_why']
    p = plan()
    assert SB.primenit(p, pr=dict(SB.PRAVILA, enabled=False)) is p


def test_okno_tolko_na_fronte_torcy_zasteklit():
    p = plan(ops=[FRONT])
    do = copy.deepcopy(p)
    notes = []
    q = SB.primenit(p, notes)
    assert p == do                                                   # вход не меняется
    assert novye(q) == {'w_l': (0.15, 0.9), 'w_r': (0.15, 0.9)}      # торцы по всей длине минус отступ; фронт — окно нейросети
    assert [o for o in q['levels'][0]['openings'] if o['id'] == 'win_f'] == [FRONT]
    assert any('добавлено окон 2' in n for n in notes)
    assert SB.primenit(q) is q                                       # второй прогон ничего не добавляет


def test_balkon_bez_okon_front_i_torcy_obshchaya_net():
    got = novye(SB.primenit(plan()))
    assert set(got) == {'w_bot', 'w_l', 'w_r'}
    assert got['w_bot'] == (0.15, 2.7)


def test_tolstyj_torec_gluhoj_front_net():
    notes = []
    q = SB.primenit(plan(walls_extra={'w_l': {'thickness': 0.45}, 'w_r': {'thickness': 0.2}, 'w_bot': {'thickness': 0.4}}), notes)
    assert set(novye(q)) == {'w_bot', 'w_r'}                          # торец 0,45 — стена дома; 0,2 — ограждение; фронт толщиной не судим
    assert any('стена дома' in n for n in notes)


def test_santimetry():
    assert novye(SB.primenit(plan(units='cm')))['w_bot'] == (15.0, 270.0)


def test_lodzhiya_tolko_front():
    notes = []
    assert set(novye(SB.primenit(plan('Лоджия'), notes))) == {'w_bot'}
    assert sum('торец лоджии' in n for n in notes) == 2


def test_lodzhiya_utoplennaya_front_po_korotkoj_storone():
    p = plan('Лоджия')
    rooms = p['levels'][0]['rooms']
    rooms += [{'id': 'C', 'name': 'Кухня', 'polygon': sq(-2.5, 4, 0.5, 5.2)}, {'id': 'D', 'name': 'Спальня', 'polygon': sq(3.5, 4, 6, 5.2)}]
    assert set(novye(SB.primenit(p))) == {'w_bot'}                   # боковые стороны — общие с комнатами


def test_komnatu_ne_steklit():
    for name in ('Комната', 'Жилая комната', '', '5.3', 'Кухня', 'Терраса'):
        p = plan(name)
        assert SB.primenit(p) is p, name


def test_shirokoe_vnutri_kvartiry_ne_balkon():
    p = plan('Балкон')
    L = p['levels'][0]
    L['rooms'] = [{'id': 'B', 'name': 'Балкон', 'polygon': sq(0, 0, 4, 4)}, {'id': 'A', 'name': 'Комната', 'polygon': sq(-4, -4, 8, 0)},
                  {'id': 'C', 'name': 'Комната', 'polygon': sq(-4, 4, 8, 8)}]
    assert SB.primenit(p) is p


def test_otkrytoe_ograzhdenie_bez_okon():
    ogr = {i: {'height': 1.0} for i in ('w_bot', 'w_l', 'w_r')}
    p = plan(walls_extra=ogr)
    assert SB.primenit(p) is p
    notes = []
    odna = plan(walls_extra={'w_l': {'height': 1.0}})                          # ограждение на одной стороне — балкон открыт целиком
    assert SB.primenit(odna, notes) is odna and any('открытый — не стеклю' in n for n in notes)
    assert SB.primenit(plan(balkon={'ceiling': False}))['levels'][0]['openings'] == plan()['levels'][0]['openings']
    q = SB.primenit(p, pr=dict(SB.PRAVILA, steklit_ograzhdenie=True))          # контроль: выключатель читается
    assert all(o['sill'] == 1.0 for o in q['levels'][0]['openings'] if o.get('src') == 'chistka_Ch3') and len(novye(q)) == 3


def test_imena():
    assert [TK.tip(n) for n in ('Балкон', '~Balcony', 'Балкон (3в)', 'лоджия', 'Loggia 2', 'балк.')] == ['Балкон', 'Балкон', 'Балкон', 'Лоджия', 'Лоджия', 'Балкон']
    assert [TK.tip(n) for n in ('Жилая комната (3)', '1ж', 'Комната 2', 'мастер спальня', 'кухня-зал', 'С/У', 'Кухня 4')] == \
        ['Комната', 'Комната', 'Комната', 'Спальня', 'Кухня-гостиная', 'Санузел', 'Кухня']
    assert [TK.tip(n) for n in ('', '7', '5,3 м²', 'Кухня / прихожая', 'Помещение 1', None)] == [None] * 6


def test_v_cepochke_pravil():
    """Подключён: сборка плана (`plan_pravila.primenit`) стеклит балкон без окон, комнату — нет."""
    q, _h, _src, notes = PP.primenit(plan())
    assert set(novye(q)) == {'w_bot', 'w_l', 'w_r'} and any('добавлено окон' in n for n in notes)
    assert not novye(PP.primenit(plan('Комната'))[0])
