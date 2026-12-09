"""Тур с мебелью по ответу нейросети (T-20261208-41, владелец TG 4940/4941). Без сети, банка и сервера: каталог и контекст подставлены.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_opus_mebel_tur.py -q"""
import math
import os
import sys

from shapely.geometry import Polygon

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import opus_mebel_tur as O  # noqa: E402
import trial_bundle as TB  # noqa: E402
from test_trial_bundle import CTX, DOOR, JOB, WINDOW, panel, result, room  # noqa: E402

CFG = O.rules()
ROOM = Polygon([(0, 0), (500, 0), (500, 400), (0, 400)])


def item(tip, c, w, d, rot=None):
    return {'type': tip, 'c': list(c), 'w': w, 'd': d, 'rot': rot or 0.0, 'rot_est': rot is not None}


def front(rot):
    return (round(math.sin(math.radians(rot))), round(math.cos(math.radians(rot))))


def footprint(w, d, rot):
    a = math.radians(rot)
    return (round(abs(w * math.cos(a)) + abs(d * math.sin(a))), round(abs(w * math.sin(a)) + abs(d * math.cos(a))))


def test_spinka_k_blizhnej_stene_bez_rotation():
    rot, w, d = O.facing(item('диван', (250, 355), 220, 90), [], ROOM, CFG)       # у нижней стены
    assert front(rot) == (0, -1) and (w, d) == (220, 90)
    rot, w, d = O.facing(item('диван', (250, 45), 220, 90), [], ROOM, CFG)        # у верхней
    assert front(rot) == (0, 1)


def test_rotation_90_zadayot_pryamougolnik_a_storonu_stena():
    for x, kuda in ((45, (1, 0)), (455, (-1, 0))):                                # при 90 стена бывает с обеих сторон
        rot, w, d = O.facing(item('диван', (x, 200), 220, 90, 90.0), [], ROOM, CFG)
        assert front(rot) == kuda and footprint(w, d, rot) == (90, 220)


def test_rotation_180_i_270_zadayut_storonu():
    for r, kuda in ((180.0, (0, -1)), (270.0, (-1, 0))):
        rot, w, d = O.facing(item('диван', (60, 60), 220, 90, r), [], ROOM, CFG)  # стена ближе с другой стороны — слово ответа важнее
        assert rot == r and front(rot) == kuda and (w, d) == (220, 90)


def test_stul_licom_k_stolu():
    stol = item('стол обеденный', (250, 200), 140, 80)
    rot, _w, _d = O.facing(item('стул', (250, 130), 45, 45, 180.0), [stol], ROOM, CFG)
    assert front(rot) == (0, 1)


def prod(sid, w, d, msid=None, role='диван', h=80.0):
    return {'sid': sid, 'name': sid, 'w': w, 'd': d, 'h': h, 'img': f'https://x/{sid}.jpg', 'origin': 'products', 'msid': msid, 'role': role}


def test_choose_blizhajshaya_model_ili_prichina():
    cat = {'диван': [prod('1_a', 220, 95, 'm1'), prod('1_b', 160, 90, 'm2'), prod('1_c', 200, 90)], 'стул': [prod('1_d', 45, 45)]}
    assert O.choose('диван', 210, 90, cat, CFG)[0]['sid'] == '1_a'
    assert O.choose('диван', 900, 90, cat, CFG) == (None, 'форма')
    assert O.choose('стул', 45, 45, cat, CFG) == (None, 'нет модели')
    assert O.choose('ванна', 170, 70, cat, CFG) == (None, 'нет товара')


def test_zakaz_odin_tovar_na_vid_bez_modeli():
    stoly = [prod('1_big', 160, 80, role='стол рабочий'), prod('1_fit', 120, 60, role='стол рабочий')]
    cat = {'стол рабочий': stoly, 'письменный стол': stoly, 'диван': [prod('1_s', 200, 90, 'm1')], 'полка': [prod('1_p', 80, 25, role='полка')]}
    got = O.zakaz(cat, {'стол рабочий': (120, 60), 'письменный стол': (120, 60)}, CFG)
    assert [(x['sku'], x['role']) for x in got] == [('1:fit', 'стол рабочий')]    # одна роль каталога — одна модель; плоское не заказываем


def test_tyazhyolaya_i_propavshaya_model_ne_stavitsya():
    cat = {'диван': [prod('1_a', 200, 90, 'light'), prod('1_b', 200, 90, 'heavy'), prod('1_c', 200, 90, 'gone')]}
    assert O.bez_tyazhyolyh(cat, {'light': 400_000, 'heavy': 9_000_000}.get, CFG) == 2
    assert [p['msid'] for p in cat['диван']] == ['light', None, None]


def test_barnyj_stul_ne_berom():
    rows = [['стул', '1', 'a', 'Стул барный', '45', '45', '100', 'u', None, None], ['стул', '1', 'b', 'Стул высокий', '45', '45', '118', 'u', None, None],
            ['стул', '1', 'c', 'Стул мягкий', '45', '50', '90', 'u', None, None]]
    got = O.load_catalog(CFG, fetch=lambda sql: rows if 'from products' in sql else [], has_mesh=lambda *a: None)
    assert [p['sid'] for p in got['стул']] == ['1_c']


PLAN = {'units': 'm', 'levels': [{'furniture': [
    {'id': 'f1', 'type': 'диван', 'room': 'r1', 'center': [2.5, 3.5], 'size': [2.2, 0.9], 'rotation': 180},
    {'id': 'f2', 'type': 'ванна', 'room': 'r1', 'center': [0.4, 1.0], 'size': [1.7, 0.7], 'rotation': 90},
    {'id': 'f3', 'type': 'столик', 'room': 'r1', 'center': [2.5, 2.3], 'size': [0.8, 0.5]}]}]}


def test_mebel_tura_rovno_mebel_otveta(monkeypatch):
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})      # подкраска и семьи моделей читаются из банка — в тесте его нет
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    cat = {'диван': [prod('1_a', 220, 95, 'm1', h=85.0)]}
    data, st = O.build(JOB, res, PLAN, catalog=cat, ctx=CTX)
    assert (st['items'], st['mesh'], st['box'], st['bez_rotation'], st['vne_komnat']) == (3, 1, 2, 1, 0)
    assert st['storona_nasha'] == 2 and st['sverka']['v_otvete'] == 3 == st['sverka']['razobrano']
    plan2d = {x['type']: x for x in data['trial']['panels'][0]['furniture']}
    assert data['trial']['mebel_znachki'] is True
    for f in PLAN['levels'][0]['furniture']:                                      # место и пятно на полу — как в ответе
        got = plan2d[f['type']]
        assert got['c'] == [round(f['center'][0] * 100, 1), round(f['center'][1] * 100, 1)]
        assert footprint(got['w'], got['d'], got['rot']) == footprint(f['size'][0] * 100, f['size'][1] * 100, f.get('rotation', 0))
    items = {i['role']: i for i in data['variants'][0]['items']}
    assert items['диван']['sku']['msid'] == 'm1' and 'strategy' not in items['диван']
    assert items['ванна']['strategy'] == O.BOX and items['ванна']['sku']['msid'] is None


def test_kovyor_plosko_tochnogo_razmera_kataloga(monkeypatch):
    # владелец TG 4964: ковёр моделью не делаем — плита каталожного размера на месте из ответа, с фото товара; не коробка
    monkeypatch.setattr(TB, "scene_live", lambda skus: {})
    plan = {"units": "m", "levels": [{"furniture": [{"id": "f1", "type": "ковёр", "room": "r1", "center": [2.5, 2.0], "size": [1.5, 2.1], "rotation": 90}]}]}
    res = result(panel("p0", [room("r1", "living", name="Гостиная")], [WINDOW, DOOR]))
    rug = lambda sid, w, d: {**prod(sid, w, d, role="ковёр", h=1.0), "foto": "img/%016x.jpg" % int(sid[2:], 16)}   # noqa: E731
    cat = {"ковёр": [rug("1_a", 300, 200), rug("1_b", 200, 140)]}
    data, st = O.build(JOB, res, plan, catalog=cat, ctx=CTX)
    assert (st["items"], st["ploskie"], st["mesh"], st["box"]) == (1, 1, 0, 0)
    it = data["variants"][0]["items"][0]
    assert (it["w"], it["d"]) == (140.0, 200.0) and "strategy" in it and it["strategy"] != O.BOX      # длинная сторона места — длинная товара
    assert it["dims_src"] == "каталог" and data["trial"]["panels"][0]["furniture"][0]["c"] == [250.0, 200.0]      # центр — из ответа
    assert it["sku"]["img"] == "img/000000000000000b.jpg" and it["sku"]["msid"] is None
    assert st["ploskie_otlichie"] == [0.067]          # 200×140 против 210×150 (больший перекос — по короткой стороне): ближайший ковёр, отличие считаем


def test_kamera_iz_steny_vozvraschaetsya_v_komnatu():
    # комната с уступом: полоска x<97 есть только при y от 272 до 478, камера (23, 483) — в стене под уступом
    poly = [[97, 0], [408, 0], [408, 597], [97, 597], [97, 478], [0, 478], [0, 272], [97, 272]]
    data = {'room': {'poly': poly}, 'variants': [{'cams': [{'x': 23, 'y': 483}, {'x': 200, 'y': 300}]}]}
    assert O.kamery_v_komnatu(data, 15) == 1
    a, b = data['variants'][0]['cams']
    assert (a['x'], a['y']) == (23, 463)
    assert (b['x'], b['y']) == (200, 300)
