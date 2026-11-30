"""ОКНО ЧЕРЕЗ ЛОДЖИЮ (T-20261130-okno-cherez-lodzhiyu; директор common 30.11, живое задание HoZDNqT5): окно лоджии/балкона, куда из комнаты ведёт дверь или проём,
считается окном комнаты — для мебели (`trial_room.light_of`: отказ гостиной `living_no_window`, флаг `no_window` спальни) и для имени (`neutral_names.room_facts`).
Плюс: лоджия без окна — окна нет; нет двери/проёма в лоджию — нет; комната сама уличная — нет; выключатель выкл — как было; одна функция на оба места.
  ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_okno_lodzhiya.py -q"""
import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import trial_room as TR  # noqa: E402

ETAZHI = os.path.abspath(os.path.join(HERE, '..', '..', 'floorplan', 'etazhi'))
_sp = importlib.util.spec_from_file_location('okno_lodzhiya_test', os.path.join(ETAZHI, 'okno_lodzhiya.py'))
OK = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(OK)
sys.path.insert(0, ETAZHI)
import neutral_names as NN  # noqa: E402

sys.modules.pop('neutral_names', None)       # сторож /try сверяет, что neutral_names взят из снимка — модуль в процессе не оставляем

from shapely.geometry import Point, Polygon  # noqa: E402


# ───────────────────────── функция правила ─────────────────────────

ROOM = Polygon([(0, 150), (500, 150), (500, 550), (0, 550)])
LOGG = Polygon([(0, 0), (500, 0), (500, 150), (0, 150)])


def test_funkciya_plus_i_minus():
    win, door = [Point(250, 0)], [Point(100, 150)]
    assert OK.okno_cherez_lodzhiyu(ROOM, [LOGG], door, win, 35, True)
    assert not OK.okno_cherez_lodzhiyu(ROOM, [LOGG], door, [], 35, True)                    # лоджия без окна
    assert not OK.okno_cherez_lodzhiyu(ROOM, [LOGG], [Point(100, 450)], win, 35, True)      # дверь не в лоджию
    assert not OK.okno_cherez_lodzhiyu(ROOM, [LOGG], [], win, 35, True)                     # нет проёма вовсе
    assert not OK.okno_cherez_lodzhiyu(ROOM, [], door, win, 35, True)                       # лоджии нет
    assert not OK.okno_cherez_lodzhiyu(ROOM, [LOGG], door, win, 35, False)                  # выключатель выкл
    assert not OK.okno_cherez_lodzhiyu(ROOM, [LOGG], door, [Point(250, 300)], 35, True)     # окно не у лоджии (у самой комнаты) — это не «через лоджию»


def test_vyklyuchatel_vklyuchen_po_umolchaniyu():
    assert OK.vklyucheno() is True
    assert OK.vklyucheno('/нет/такого/файла.json') is True


# ───────────────────────── мебель: trial_room ─────────────────────────

def room(rid, kind, contour, flags=()):
    xs, ys = [p[0] for p in contour], [p[1] for p in contour]
    return {'id': rid, 'name': kind, 'kind': kind, 'contour': [list(p) for p in contour],
            'bbox': {'x': min(xs), 'y': min(ys), 'w': max(xs) - min(xs), 'd': max(ys) - min(ys)}, 'areaM2': 0, 'flags': list(flags)}


def op(kind, c, w, exterior=False):
    return {'kind': kind, 'c': list(c), 'widthCm': w, 'exterior': exterior}


def result(rooms, openings):
    return {'version': 1, 'units': 'cm', 'source': {'mime': 'image/png', 'pages': 1, 'usedPages': 1, 'imageW': 1, 'imageH': 1},
            'scale': {'status': 'listing', 'ppm': 50, 'inliers': 3, 'n': 3},
            'panels': [{'id': 'p0', 'title': 'Ground', 'rooms': rooms, 'walls': [], 'openings': openings}],
            'flags': [], 'timings': {}, 'costUsd': 0}


LIVING = room('r1', 'living', list(ROOM.exterior.coords)[:-1])
LOGGIA = room('r0', 'other', list(LOGG.exterior.coords)[:-1], flags=['outdoor'])
ENTRY = op('door', (100, 550), 90)                   # вход в гостиную
LOGG_WINDOW = op('window', (250, 0), 150, True)
LOGG_DOOR = op('door', (100, 150), 90)               # дверь комната → лоджия


def adapt(rooms, ops):
    return TR.adapt(result(rooms, ops))


def refusal(rooms, ops):
    with pytest.raises(TR.Refusal) as e:
        adapt(rooms, ops)
    return e.value.code


def test_gostinaya_okno_cherez_lodzhiyu_plus():
    ad = adapt([LOGGIA, LIVING], [LOGG_WINDOW, LOGG_DOOR, ENTRY])
    assert 'window_via_outdoor' in ad['flags']


def test_gostinaya_lodzhiya_bez_okna_minus():
    assert refusal([LOGGIA, LIVING], [LOGG_DOOR, ENTRY]) == 'living_no_window'


def test_gostinaya_net_proyoma_v_lodzhiyu_minus():
    assert refusal([LOGGIA, LIVING], [LOGG_WINDOW, ENTRY]) == 'living_no_window'


def test_gostinaya_prohod_vmesto_dveri():
    ad = adapt([LOGGIA, LIVING], [LOGG_WINDOW, op('opening', (100, 150), 90), ENTRY])
    assert 'window_via_outdoor' in ad['flags']


def test_komnata_ne_ulichnaya_ne_daet_okno():
    """«лоджия» без флага outdoor — обычная комната: её окно окном гостиной не становится"""
    plain = room('r0', 'other', list(LOGG.exterior.coords)[:-1])
    assert refusal([plain, LIVING], [LOGG_WINDOW, LOGG_DOOR, ENTRY]) == 'living_no_window'


def test_vyklyuchatel_vykl_kak_bylo(monkeypatch):
    monkeypatch.setattr(TR._okno(), 'vklyucheno', lambda path=None: False)
    assert refusal([LOGGIA, LIVING], [LOGG_WINDOW, LOGG_DOOR, ENTRY]) == 'living_no_window'


def test_svoyo_okno_ne_menyaetsya():
    """своё окно у гостиной — путь прежний: свет есть, флага «через лоджию» нет"""
    ad = adapt([LOGGIA, LIVING], [op('window', (250, 550), 150, True), LOGG_DOOR, ENTRY, LOGG_WINDOW])
    assert 'window_via_outdoor' not in ad['flags']


def test_spalnya_tem_zhe_pravilom():
    """спальня зовёт ту же функцию (одно место): через лоджию свет есть, без окна лоджии — нет"""
    res = result([LOGGIA, room('r1', 'bedroom', list(ROOM.exterior.coords)[:-1])], [LOGG_WINDOW, LOGG_DOOR, ENTRY])
    panel, rm = res['panels'][0], res['panels'][0]['rooms'][1]
    cfg = TR.rules()
    assert TR.light_of(panel, rm, [], cfg) == (True, ['window_via_outdoor'])
    panel['openings'] = [LOGG_DOOR, ENTRY]
    assert TR.light_of(panel, rm, [], cfg) == (False, [])
    src = open(os.path.join(HERE, '..', 'trial_bedroom.py'), encoding='utf-8').read()
    assert 'TR.light_of(panel, room, ours, cfg)' in src and 'TR._light(' not in src


# ───────────────────────── имя: neutral_names.room_facts ─────────────────────────

def rc(x0, y0, w, h):
    return [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]


def plan(rooms, opens):
    rs = [{'id': f'r{i}', 'name': n, 'polygon': p} for i, (n, p) in enumerate(rooms)]
    ws = [{'id': f'w{j}', 'from': [x - 0.5, y], 'to': [x + 0.5, y], 'kind': 'interior'} for j, (_t, (x, y)) in enumerate(opens)]
    os_ = [{'id': f'o{j}', 'wall': f'w{j}', 'type': t, 'offset': 0, 'width': 1.0} for j, (t, _p) in enumerate(opens)]
    return {'units': 'm', 'levels': [{'rooms': rs, 'walls': ws, 'openings': os_, 'furniture': []}]}


def imena(p, on=True):
    NN._okno().vklyucheno = lambda path=None: on
    new, _rep = NN.neutral(p, False)
    return [r['name'] for r in new['levels'][0]['rooms']]


# «~Living room» — с окном (второй жилой нужен, чтобы «~Room» не стала единственной жилой); «~Room» — за лоджией
BASE = [('~Living room', rc(6, 0, 5, 4)), ('~Room', rc(0, 3, 4, 4)), ('Лоджия', rc(0, 0, 4, 3))]


def test_imya_komnata_za_lodzhiyei_plus():
    p = plan(BASE, [('window', (8.5, -0.1)), ('window', (2.0, -0.1)), ('door', (2.0, 3.0))])
    assert imena(p) == ['Гостиная', 'Комната 1', 'Лоджия']          # две жилые: гостиная + комната (окно — через лоджию)
    assert imena(p, on=False) == ['Комната 1', 'Помещение 1', 'Лоджия']                     # выкл — как было


def test_imya_lodzhiya_bez_okna_minus():
    p = plan(BASE, [('window', (8.5, -0.1)), ('door', (2.0, 3.0))])
    assert imena(p) == ['Комната 1', 'Помещение 1', 'Лоджия']


def test_imya_net_proyoma_minus():
    p = plan(BASE, [('window', (8.5, -0.1)), ('window', (2.0, -0.1))])
    assert imena(p) == ['Комната 1', 'Помещение 1', 'Лоджия']
