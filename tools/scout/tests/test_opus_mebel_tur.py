"""Тур с мебелью по ответу нейросети (T-20261208-41, владелец TG 4940/4941). Без сети, банка и сервера: каталог и контекст подставлены.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_opus_mebel_tur.py -q"""
import math
import os
import sys

from shapely.geometry import Polygon
from shapely.ops import unary_union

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


def test_povorot_tolko_ot_nejroseti_kodom_ne_menyaetsya():
    """Владелец 17.12 (TG 7423, ❓110): поворот — как в ответе нейросети (нет — 0); ни стена, ни стол его не меняют."""
    for it in (item('диван', (250, 355), 220, 90), item('диван', (250, 45), 220, 90), item('диван', (45, 200), 220, 90, 90.0),
               item('диван', (60, 60), 220, 90, 180.0), item('стул', (250, 130), 45, 45, 180.0), item('стул', (250, 130), 45, 45)):
        assert O.lico(it) == (it['rot'], it['w'], it['d'])
    assert not hasattr(O, 'facing')       # сторону лица у сидений решает отдельно `storona_sidenya` (18.12, TG 7763/7771; тесты — test_opus_mebel_tur_sidenya.py)


def prod(sid, w, d, msid=None, role='диван', h=80.0):
    return {'sid': sid, 'name': sid, 'w': w, 'd': d, 'h': h, 'img': f'https://x/{sid}.jpg', 'origin': 'products', 'msid': msid, 'role': role}


def test_choose_blizhajshaya_model_ili_prichina():
    cat = {'диван': [prod('1_a', 220, 95, 'm1'), prod('1_b', 160, 90, 'm2'), prod('1_c', 200, 90)], 'стул': [prod('1_d', 45, 45)]}
    assert O.choose('диван', 210, 90, cat, CFG)[0]['sid'] == '1_a'
    # форма не подходит ни у одной модели: без правила — коробка с причиной, с правилом «без коробок» (T-20261214) — уменьшенная модель
    assert O.choose('диван', 900, 90, cat, {**CFG, 'bez_korobok': 0}) == (None, 'форма')
    p, why = O.choose('диван', 900, 90, cat, {**CFG, 'bez_korobok': 1})
    w, d, _h = O.vpisat(900, 90, p)
    assert (p['sid'], why) == ('1_a', O.UMENSHENA) and w <= 900 and d <= 90 + 1e-6
    assert O.choose('стул', 45, 45, cat, CFG) == (None, 'нет модели')
    assert O.choose('ванна', 170, 70, cat, CFG) == (None, 'нет товара')


def test_novye_pervymi_v_dopuske_s_rotaciej():
    """T-20261218-novye-pervymi (TG 7664/7665/7667): при равной посадке (в допуске) первыми новые модели Z60; размеры не ломаем; по листам — разные."""
    rule = CFG['novye_pervymi']
    n1, n2, n3 = sorted(O.novye_sid(rule))[:3]
    on = {**CFG, 'novye_pervymi': {**rule, 'enabled': 1, 'dopusk': 0.1}}
    off = {**CFG, 'novye_pervymi': {**rule, 'enabled': 0}}
    cat = {'диван': [prod('1_old', 220, 95, 'm0'), prod(n1, 218, 95, 'm1'), prod(n2, 225, 93, 'm2'), prod(n3, 300, 95, 'm3'),
                     prod('1_old2', 215, 95, 'm4')]}
    assert O.choose('диван', 220, 95, cat, off)[0]['sid'] == '1_old'                       # правило выключено — как раньше
    got = {O.choose('диван', 220, 95, cat, on, seed=f'лист{i}')[0]['sid'] for i in range(40)}
    assert got == {n1, n2}                                                                # n3 хуже допуска — не берётся; на разных листах — разные
    assert O.choose('диван', 220, 95, cat, on, seed='a') == O.choose('диван', 220, 95, cat, on, seed='a')   # на одном листе — стабильно
    # новая вне допуска или не проходит форму — прежний выбор
    far = {'диван': [prod('1_old', 220, 95, 'm0'), prod(n3, 300, 95, 'm3'), prod(n1, 100, 95, 'm1')]}
    assert O.choose('диван', 220, 95, far, on, seed='a')[0]['sid'] == '1_old'
    assert O.choose('диван', 900, 90, {'диван': [prod(n1, 220, 95, 'm1')]}, {**on, 'bez_korobok': 0}) == (None, 'форма')
    # новая без модели не берётся (место ищется среди моделей)
    assert O.choose('диван', 220, 95, {'диван': [prod('1_old', 220, 95, 'm0'), prod(n1, 218, 95)]}, on, seed='a')[0]['sid'] == '1_old'


def test_novye_pervymi_spisok_i_vybrat_nesyot_seed():
    rule = CFG['novye_pervymi']
    ids = O.novye_sid(rule)
    assert len(ids) == 446 and all('_' in s for s in ids)
    assert not ids & {'114082_11973739397287708709', '114667_14556198550323006071', '112923_2624231075466891394'}  # без глубины в паспорте
    assert not ids & {'114082_1962902156970073544', '114082_2755758162581990714', '114082_8482087892754270211'}  # антресоли, не стеллажи (P-034 18.12)
    n1, n2 = sorted(ids)[:2]
    cat = {'диван': [prod('1_old', 220, 95, 'm0'), prod(n1, 220, 95, 'm1'), prod(n2, 220, 95, 'm2')]}
    on = {**CFG, 'novye_pervymi': {**rule, 'enabled': 1}}
    assert {O.vybrat('диван', 220, 95, cat, on, set(), f'л{i}')[0]['sid'] for i in range(40)} == {n1, n2}
    # обе новые заняты (bez_povtorov) → свободный старый
    busy = O.vybrat('диван', 220, 95, cat, {**on, 'bez_povtorov': {'enabled': 1, 'dobavka_max': 0.25}}, {'m1', 'm2'}, 'x')
    assert busy[0]['sid'] == '1_old'


def test_razmer_mesta_u_dveri_maksimum_i_koridor_iz_zones_json():
    """Владелец TG 7754: у двери размер места — максимум (больше по любой стороне → отказ, берём следующий); в остальных местах — коридор −20 %/+10 % из zones.json."""
    import slot_rules as SR
    rm = CFG['razmer_mesta']
    assert rm['enabled'] and (SR.slot_envelopes()['tolerance'] == [0.8, 1.1])            # числа коридора — из шаблонов комнат, в правилах не копируются
    off = {**CFG, 'razmer_mesta': {**rm, 'enabled': 0}, 'novye_pervymi': {**CFG['novye_pervymi'], 'enabled': 0}}
    on = {**CFG, 'novye_pervymi': {**CFG['novye_pervymi'], 'enabled': 0}}
    cat = {'диван': [prod('1_big', 222, 95, 'm1'), prod('1_in', 218, 94, 'm2'), prod('1_small', 190, 80, 'm3')]}
    assert O.choose('диван', 220, 95, cat, off, u_dveri=True)[0]['sid'] == '1_big'          # без правила потолка нет — больший побеждает
    assert O.choose('диван', 220, 95, cat, on, u_dveri=True)[0]['sid'] == '1_in'            # у двери больший — отказ, берём следующий
    assert O.choose('диван', 220, 95, {'диван': [prod('1_a', 220, 96, 'm1')]}, on, u_dveri=True)[0] is not None    # 1 см — на округление
    assert O.choose('диван', 220, 95, {'диван': [prod('1_a', 220, 97, 'm1')]}, {**on, 'bez_korobok': 0}, u_dveri=True) == (None, 'размер места')
    # у двери ничего не влезает — вписанная уменьшенная модель, больше места она не бывает
    p, why = O.choose('диван', 200, 90, {'диван': [prod('1_a', 230, 100, 'm1')]}, {**on, 'bez_korobok': 1}, u_dveri=True)
    w, d, _h = O.vpisat(200, 90, p)
    assert why == O.UMENSHENA and w <= 200 and d <= 90 + 1e-6
    # не у двери: коридор [0,8; 1,1] по каждой стороне
    c2 = {'диван': [prod('1_wide', 250, 95, 'm1'), prod('1_ok', 236, 100, 'm2'), prod('1_low', 180, 80, 'm3')]}      # 250/220=1,14 (вне), 236/220=1,07, 180/220=0,82
    assert O.choose('диван', 220, 95, c2, on)[0]['sid'] == '1_ok'
    assert O.choose('диван', 220, 95, {'диван': [prod('1_wide', 250, 95, 'm1'), prod('1_tiny', 170, 95, 'm2')]}, {**on, 'bez_korobok': 0}) == (None, 'размер места')
    assert O.choose('диван', 220, 95, {'диван': [prod('1_ok', 236, 100, 'm2')]}, off)[0]['sid'] == '1_ok'
    # новые первыми работают внутри разрешённого: новая, не прошедшая потолок у двери, не берётся
    n1 = sorted(O.novye_sid(CFG['novye_pervymi']))[0]
    nov = {**CFG, 'novye_pervymi': {**CFG['novye_pervymi'], 'enabled': 1, 'dopusk': 0.1}}
    cat2 = {'диван': [prod('1_old', 220, 95, 'm0'), prod(n1, 225, 95, 'm1')]}
    assert O.choose('диван', 220, 95, cat2, nov, 'a', u_dveri=True)[0]['sid'] == '1_old'
    assert O.choose('диван', 220, 95, cat2, nov, 'a')[0]['sid'] == n1
    assert O.vybrat('диван', 220, 95, cat2, nov, set(), 'a', True)[0]['sid'] == '1_old'      # vybrat несёт признак «у двери»


def test_razmer_mesta_u_dveri_v_sborke_tura():
    """В сборке «у двери» = пятно места не дальше `u_dveri_cm` от зоны двери (`opus_dveri.zony`): считается после сдвига от двери, мебель без двери — коридор."""
    import opus_dveri as OD
    dcfg = CFG['dveri_ne_zagorazhivat']
    ring = [(0, 0), (500, 0), (500, 400), (0, 400)]
    P = Polygon(ring)
    z = OD.zony([{'edge': 0, 'offset_cm': 100, 'width_cm': 90, 'kind': 'door'}], (0, 0), ring, P, dcfg)
    uz = unary_union(z)
    near = OD._rect((145, 110), 80, 40, 0)                 # лежит за полосой двери (80 см вглубь), вплотную: расстояние 0–20 см
    far = OD._rect((400, 300), 80, 40, 0)
    assert near.distance(uz) <= CFG['razmer_mesta']['u_dveri_cm'] < far.distance(uz)


def test_zakaz_odin_tovar_na_vid_bez_modeli():
    stoly = [prod('1_big', 160, 80, role='стол рабочий'), prod('1_fit', 120, 60, role='стол рабочий')]
    cat = {'стол рабочий': stoly, 'письменный стол': stoly, 'диван': [prod('1_s', 200, 90, 'm1')], 'полка': [prod('1_p', 80, 25, role='полка')]}
    got = O.zakaz(cat, {'стол рабочий': (120, 60), 'письменный стол': (120, 60)}, CFG)
    assert [(x['sku'], x['role']) for x in got] == [('1:fit', 'стол рабочий')]    # одна роль каталога — одна модель; плоское не заказываем


def test_tyazhyolaya_i_propavshaya_model_ne_stavitsya():
    cat = {'диван': [prod('1_a', 200, 90, 'light'), prod('1_b', 200, 90, 'heavy'), prod('1_c', 200, 90, 'gone')]}
    assert O.bez_tyazhyolyh(cat, {'light': 400_000, 'heavy': 9_000_000}.get, CFG) == 2
    assert [p['msid'] for p in cat['диван']] == ['light', None, None]


def test_antresol_ne_stellazh():
    """P-034 18.12: в категории «Стеллажи» магазинов 114082/114667 лежат одни антресоли (навесные, 40 см) — на месте стеллажа их нет."""
    rows = [['стеллаж', '114082', 'a', 'Антресоль 80 2Д Кашемир', '80', '35', '40', 'u', None, None],
            ['стеллаж', '112923', 'b', 'Стеллаж divan.ru Моррис 80x205 Латте', '80', '35', '205', 'u', None, None]]
    fetch = lambda sql: rows if 'from products' in sql else []  # noqa: E731
    got = O.load_catalog(CFG, fetch=fetch, has_mesh=lambda *a: None)
    assert [p['sid'] for p in got['стеллаж']] == ['112923_b']
    assert 'антресол' in CFG['ne_beryom']['стеллаж']
    # контроль −: без стоп-слова антресоль в каталог проходит (тест видит дефект)
    bez = {**CFG, 'ne_beryom': {**CFG['ne_beryom'], 'стеллаж': []}}
    assert [p['sid'] for p in O.load_catalog(bez, fetch=fetch, has_mesh=lambda *a: None)['стеллаж']] == ['114082_a', '112923_b']


def test_barnyj_stul_ne_berom():
    rows = [['стул', '1', 'a', 'Стул барный', '45', '45', '100', 'u', None, None], ['стул', '1', 'b', 'Стул высокий', '45', '45', '118', 'u', None, None],
            ['стул', '1', 'c', 'Стул мягкий', '45', '50', '90', 'u', None, None]]
    got = O.load_catalog(CFG, fetch=lambda sql: rows if 'from products' in sql else [], has_mesh=lambda *a: None)
    assert [p['sid'] for p in got['стул']] == ['1_c']


def test_tur_i_korobki_berut_odno_uslovie_pokaza_tovara():
    """Приёмка 76 В: туры и коробки /try — один и тот же `catalog_rules.products_shown_sql()` (не копия). Товар с мёртвым фото в тур не ставим, как и коробка его «товаром» не считает."""
    import catalog_rules as CR
    seen = []
    O.load_catalog(CFG, fetch=lambda sql: seen.append(sql) or [], has_mesh=lambda *a: None)
    tour_sql = next(s for s in seen if 'from products' in s)
    box_sql = next(s for s in O.K.sql_rolej(log=lambda *a: None).split(' union ') if 'from products' in s)
    assert CR.products_shown_sql() in tour_sql
    assert CR.products_shown_sql() in box_sql
    assert 'in_stock and cat_role is not null' not in tour_sql          # прежнее «только наличие» (без фото) — не осталось


def test_tovar_s_mertvym_foto_v_tur_ne_popadaet():
    import sqlite3
    c = sqlite3.connect(':memory:')
    c.execute('create table products (cat_role text, shop_mid int, external_id text, name text, w_cm real, d_cm real, h_cm real, image_url_hd text, image_url text,'
              ' len_cm real, dia_cm real, in_stock int, photo_alive int, status text)')
    row = lambda eid, alive, hd='u', stock=1, status='active': ('стул', 1, eid, 'Стул мягкий', 45, 50, 90, hd, None, None, None, stock, alive, status)  # noqa: E731
    c.executemany('insert into products values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  [row('live', 1), row('unknown', None), row('dead', 0), row('nophoto', 1, hd=''), row('out', 1, stock=0),
                   row('archived', 1, status='archived'), row('missing', 1, status='missing')])
    fetch = lambda sql: [list(r) for r in c.execute(sql)] if 'from products' in sql else []  # noqa: E731
    got = O.load_catalog(CFG, fetch=fetch, has_mesh=lambda *a: None)
    # NULL «не проверяли» не блокирует; мёртвое фото, нет фото, нет в наличии, выпал из фида (archived/missing) — нет: у такого товара нет карточки (Z87, диван тура №4)
    assert sorted(p['sid'] for p in got['стул']) == ['1_live', '1_unknown']


def test_otbor_i_kartochka_tovara_odno_uslovie_nalichiya():
    """Z87 (P-034): отбор берёт только то, что `catalog_media` назовёт `available` (`status = active` и `in_stock`) — иначе в туре модель без карточки товара.
    Правило по тексту условия показа и по записи каталога: состояния сверены с `catalog_media._load` (active и in_stock → available, остальное → gone/unknown)."""
    import catalog_rules as CR
    sql = CR.products_shown_sql()
    assert "p.status = 'active'" in sql and 'p.in_stock' in sql
    src = open(os.path.join(os.path.dirname(__file__), '..', 'catalog_media.py'), encoding='utf-8').read()
    assert "active = (p[6] == 'active' and p[7] == '1')" in src, 'карточка товара считает «в наличии» иначе — условие показа надо сверить заново'


PLAN = {'units': 'm', 'levels': [{'furniture': [
    {'id': 'f1', 'type': 'диван', 'room': 'r1', 'center': [2.5, 3.5], 'size': [2.2, 0.9], 'rotation': 180},
    {'id': 'f2', 'type': 'ванна', 'room': 'r1', 'center': [0.4, 1.0], 'size': [1.7, 0.7], 'rotation': 90},
    {'id': 'f3', 'type': 'столик', 'room': 'r1', 'center': [2.5, 2.3], 'size': [0.8, 0.5]}]}]}


def test_balkon_i_lodzhiya_bez_mebeli(monkeypatch):
    """Владелец TG 3704: предмет нейросети на балконе не идёт ни в предметы, ни в значки плана; выключатель — как раньше."""
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    plan = {'units': 'm', 'levels': [{'furniture': [{'id': 'f1', 'type': 'стул', 'room': 'r1', 'center': [6.0, 1.0], 'size': [0.5, 0.5], 'rotation': 0},
                                                   {'id': 'f2', 'type': 'диван', 'room': 'r0', 'center': [2.5, 3.5], 'size': [2.2, 0.9], 'rotation': 180}]}]}
    balkon = room('r1', 'balcony', [(510, 0), (700, 0), (700, 400), (510, 400)], name='Балкон')
    balkon['flags'] = ['outdoor']
    res = result(panel('p0', [room('r0', 'living', name='Гостиная'), balkon], [WINDOW, DOOR]))
    for vkl, v_3d in ((True, ['диван']), (False, ['диван', 'стул'])):
        pravila = {**O.K.rules(), 'bez_mebeli_na_ulice': vkl}
        monkeypatch.setattr(O.K, 'rules', lambda path=None: pravila)
        data, st = O.build(JOB, res, plan, catalog={}, ctx=CTX)
        assert sorted(it['role'] for v in data['variants'] for it in v['items']) == v_3d
        assert sorted(f['type'] for f in data['trial']['panels'][0]['furniture']) == v_3d
        # сам балкон из 3D не пропадает — убрана только мебель
        assert (st['na_ulice'], st['vne_komnat'], len(data['rooms_geo'])) == ((1, 0, 2) if vkl else (0, 0, 2))


DVA_KUSKA = [(0, 0), (300, 0), (300, 300), (600, 300), (600, 600), (300, 600), (300, 300), (0, 300)]    # два квадрата, касающиеся углом: buffer(0) → два куска


def test_schet_kuskov_kontura():
    """П.5 (советник за владельца 20.12, TG 3709, ADR-0569): счёт кусков контура — сколько и сколько потеряно (м²); целый контур — один кусок, ничего не потеряно."""
    assert O.kuski_kontura([list(p) for p in ROOM.exterior.coords][:-1]) == (1, [])
    n, poteryano = O.kuski_kontura([list(p) for p in DVA_KUSKA])
    assert n == 2 and poteryano == [9.0]


def test_schet_kuskov_vyklyuchatel(monkeypatch, tmp_path):
    """Выключатель `schet_kuskov` = false — счёта нет, даже для контура из двух кусков; в журнал задания (stats.kuski_poteryany) счёт попадает, сборка прежняя."""
    import sovetnik_0569 as S
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    plan = {'units': 'm', 'levels': [{'furniture': [{'id': 'f2', 'type': 'диван', 'room': 'r0', 'center': [1.5, 1.5], 'size': [2.2, 0.9], 'rotation': 0}]}]}
    res = result(panel('p0', [room('r0', 'living', name='Гостиная')], [WINDOW, DOOR]))
    monkeypatch.setattr(O, 'kuski_kontura', lambda contour: (2, [9.0]))      # настоящий контур из двух кусков сборка не пропускает раньше (convert_level чинит buffer(0))
    data, st = O.build(JOB, res, plan, catalog={}, ctx=CTX)
    assert st['kuski_poteryany'] == [{'room': st['kuski_poteryany'][0]['room'], 'kuskov': 2, 'poteryano_m2': [9.0]}] and len(data['rooms_geo']) == 1
    monkeypatch.undo()
    off = tmp_path / 'sov.json'
    off.write_text('{"schet_kuskov": false}', encoding='utf-8')
    monkeypatch.setattr(S, 'RULES', off)
    assert O.kuski_kontura([list(p) for p in DVA_KUSKA]) == (1, [])


def test_mebel_tura_rovno_mebel_otveta(monkeypatch):
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})      # подкраска и семьи моделей читаются из банка — в тесте его нет
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    cat = {'диван': [prod('1_a', 220, 95, 'm1', h=85.0)]}
    data, st = O.build(JOB, res, PLAN, catalog=cat, ctx=CTX)
    assert (st['items'], st['mesh'], st['box'], st['bez_rotation'], st['vne_komnat']) == (3, 1, 2, 1, 0)
    assert st['sverka']['v_otvete'] == 3 == st['sverka']['razobrano']
    plan2d = {x['type']: x for x in data['trial']['panels'][0]['furniture']}
    assert data['trial']['mebel_znachki'] is True
    for f in PLAN['levels'][0]['furniture']:                                      # место и пятно на полу — как в ответе
        got = plan2d[f['type']]
        assert got['c'] == [round(f['center'][0] * 100, 1), round(f['center'][1] * 100, 1)]
        assert footprint(got['w'], got['d'], got['rot']) == footprint(f['size'][0] * 100, f['size'][1] * 100, f.get('rotation', 0))
    items = {i['role']: i for i in data['variants'][0]['items']}
    assert items['диван']['sku']['msid'] == 'm1' and 'strategy' not in items['диван']
    assert items['ванна']['strategy'] == O.BOX and items['ванна']['sku']['msid'] is None


def test_tovar_bez_plitki_foto_stavitsya_v_ochered_nochnogo_kesha(monkeypatch):
    """Товар каталога без плитки витрины (в туре «нет фото», 38 товаров сотни): адреса его фото уходят в очередь ночного кэша плиток, как у тура
    старой сборки (`trial_bundle.build`); раньше сборщик этого тура очередь не вёл — плитки не появлялись никогда."""
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    cat = {'диван': [prod('1_a', 220, 95, 'm1', h=85.0)]}
    queued = []
    ctx = {**CTX, 'goods': lambda sid, role: {'name': 'Диван', 'price': 100, 'img': None, '_imgs': ['https://shop/p.jpg']},
           'img_queue': lambda want: queued.append(want) or len(want)}
    data, st = O.build(JOB, res, PLAN, catalog=cat, ctx=ctx)
    assert queued == [{'1_a': ['https://shop/p.jpg']}] and st['img_queued'] == {'new': 1, 'want': 1}
    assert 'img' not in data['variants'][0]['items'][0]['sku'] or not data['variants'][0]['items'][0]['sku']['img']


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


def test_kovyor_plitka_goods_ne_na_prode_beryom_foto_kataloga(monkeypatch):
    # z47-040: плитка ковра из goods лежит локально, но не на проде (чёрная плоскость в 3D) — ставим опубликованное фото каталога
    import opus_dekor as ODK
    monkeypatch.setattr(TB, "scene_live", lambda skus: {})
    monkeypatch.setattr(ODK, "na_prode", lambda img: img != "img/00000000000000de.jpg")
    plan = {"units": "m", "levels": [{"furniture": [{"id": "f1", "type": "ковёр", "room": "r1", "center": [2.5, 2.0], "size": [1.5, 2.1], "rotation": 90}]}]}
    res = result(panel("p0", [room("r1", "living", name="Гостиная")], [WINDOW, DOOR]))
    cat = {"ковёр": [{**prod("1_a", 210, 150, role="ковёр", h=1.0), "foto": "img/00000000000000ae.jpg"}]}
    ctx = {**CTX, "goods": lambda sid, role: {"name": "Ковёр", "price": 100, "img": "img/00000000000000de.jpg", "_imgs": []}}
    data, _ = O.build(JOB, res, plan, catalog=cat, ctx=ctx)
    assert data["variants"][0]["items"][0]["sku"]["img"] == "img/00000000000000ae.jpg"


def test_kamera_iz_steny_vozvraschaetsya_v_komnatu():
    # комната с уступом: полоска x<97 есть только при y от 272 до 478, камера (23, 483) — в стене под уступом
    poly = [[97, 0], [408, 0], [408, 597], [97, 597], [97, 478], [0, 478], [0, 272], [97, 272]]
    data = {'room': {'poly': poly}, 'variants': [{'cams': [{'x': 23, 'y': 483}, {'x': 200, 'y': 300}]}]}
    assert O.kamery_v_komnatu(data, 15) == 1
    a, b = data['variants'][0]['cams']
    assert (a['x'], a['y']) == (23, 463)
    assert (b['x'], b['y']) == (200, 300)


# ───────────── п.8 (T-20261209-04): стулья к обеденному столу, общее правило под выключателем ─────────────
import opus_stulya as OS  # noqa: E402


STULYA_VKL = {**CFG['stulya_k_stolu'], 'enabled': 1}      # модуль рабочий, но в живых правилах выключен (17.12): тесты — с включённым


def _mk(tip, c, w, d):
    return {'type': tip, 'c': [c[0], c[1]], 'w': w, 'd': d, 'rot': 0.0, 'rot_est': False, 'h': 90.0, 'ru': tip, 'en': 'chair'}


def _go(here, cfg=None, zones=(), poly=ROOM):
    return OS.dostavit(here, cfg or STULYA_VKL, poly, list(zones), _mk, O._unit)


def test_stulya_pryamougolnyj_stol_po_dva_s_dlinnoj_storony():
    stol = item('стол обеденный', (250, 200), 140, 80)
    new, st = _go([stol])
    assert (st['stolov'], st['mest'], st['dobavleno']) == (1, 4, 4) and all(x['type'] == 'стул' and x['dobavlen'] for x in new)
    ys = sorted(round(x['c'][1]) for x in new)
    assert ys[0] == ys[1] < 200 < ys[2] == ys[3]                       # две с одной длинной стороны, две с другой
    assert all(not OS._rect(tuple(x['c']), 45, 45, 0).intersects(OS._rect((250, 200), 140, 80, 0)) for x in new)    # на столе не стоят


def test_stulya_malenkij_stol_po_odnomu_s_dlinnoj_storony():
    new, st = _go([item('стол обеденный', (250, 200), 100, 70)])
    assert (st['mest'], st['dobavleno']) == (2, 2)


def test_stulya_kvadratnyj_sadovyj_stol_chetyre_kresla():
    new, st = _go([item('садовый стол', (250, 200), 60, 60)])
    assert (st['mest'], st['dobavleno']) == (4, 4) and {x['type'] for x in new} == {'садовое кресло'}


def test_stulya_uzhe_stoyashchie_zanimayut_mesta():
    stol = item('стол обеденный', (250, 200), 140, 80)
    new, st = _go([stol, item('стул', (215, 140), 45, 45), item('стул', (285, 140), 45, 45)])
    assert (st['bylo'], st['dobavleno']) == (2, 2) and all(x['c'][1] > 200 for x in new)         # обе верхние места заняты — достраиваем нижние


def test_stulya_ne_na_prohode_k_dveri_mesta_perenosyatsya_na_tortsy():
    stol = item('стол обеденный', (250, 200), 140, 80)
    dver = Polygon([(180, 120), (320, 120), (320, 40), (180, 40)])      # полоса прохода над столом — верхние места закрыты
    new, st = _go([stol], zones=[dver])
    assert (st['dobavleno'], st['perenesno'], st['ne_vlezlo']) == (4, 2, 0)    # 2 снизу + 2 не влезших перенесены на торцы (директор 09.12)
    xs = sorted(round(x['c'][0]) for x in new if abs(x['c'][1] - 200) < 1)
    assert len(xs) == 2 and xs[0] < 180 and xs[1] > 320                  # торцы слева и справа
    assert all(not dver.intersects(OS._rect(tuple(x['c']), 45, 45, 0)) for x in new)


def test_stulya_u_steny_mesta_za_stenoj_ne_berem_a_perenosim():
    new, st = _go([item('стол обеденный', (250, 40), 140, 80)])
    assert st['dobavleno'] == 4 and st['ne_vlezlo'] == 0 and all(OS._rect(tuple(x['c']), 45, 45, 0).within(ROOM) for x in new)


def test_stulya_ne_na_drugom_predmete():
    shkaf = item('шкаф', (250, 262), 200, 20)                          # впритык под столом: нижние места заняты, торцы свободны
    new, st = _go([item('стол обеденный', (250, 200), 140, 80), shkaf])
    assert st['dobavleno'] == 4 and st['perenesno'] == 2 and all(abs(x['c'][1] - 262) > 10 for x in new)


def test_stulya_ne_vlezlo_tolko_ostatok_i_stol_bez_stula():
    tesno = Polygon([(100, 150), (400, 150), (400, 250), (100, 250)])    # комната 300×100: стол 280×90 — ни места, ни торцов
    new, st = _go([item('стол обеденный', (250, 200), 280, 90)], poly=tesno)
    assert new == [] and st['ne_vlezlo'] > 0 and st['bez_stula'] == 1 and st['dobavleno'] == 0


def test_stulya_vyklyuchatel():
    cfg = {**CFG['stulya_k_stolu'], 'enabled': 0}
    new, st = _go([item('стол обеденный', (250, 200), 140, 80)], cfg=cfg)
    assert new == [] and st['dobavleno'] == 0


def test_bez_modeli_stavim_brusok_s_pometkoj_a_ne_snimaem(monkeypatch):
    """Владелец TG 8026 (18.12): предмет ответа без модели в каталоге — брусок его места (`strategy: opus_box`), не снимается молча."""
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    tipy = ['диван', 'кровать', 'шкаф', 'ванна', 'холодильник', 'стол обеденный']
    plan = {'units': 'm', 'levels': [{'furniture': [{'id': f'f{i}', 'type': t, 'room': 'r1', 'center': [1.0 + i * 0.5, 1.0 + i * 0.4], 'size': [0.6, 0.6],
                                                    'rotation': 0} for i, t in enumerate(tipy)]}]}
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    data, st = O.build(JOB, res, plan, catalog={}, ctx=CTX)
    korobki = [i for i in data['variants'][0]['items'] if i.get('strategy') == O.BOX]
    assert len(korobki) == len(tipy) and st['items'] == len(tipy)                      # ни один предмет ответа не снят
    assert {'диван', 'кровать', 'шкаф'} <= set(st['zaglushki']) and st['vne_komnat'] == 0
    assert not set(st['zaglushki']) & O.vidy_kodom()                                    # виды «кодом» — свои модели 3D, не заглушки
    assert all(not i['sku']['msid'] for i in korobki)                                   # без модели: страница пишет «пока без модели»


def test_garderobnaya_kladovaya_kabinet_obstavlyayutsya_po_otvetu(monkeypatch):
    """Владелец TG 8026 (❓146): гардеробная, кладовая, кабинет — не «не обставляем», а по ответу нейросети; нет модели — брусок."""
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    for kind in ('dressing room', 'storage', 'study'):
        plan = {'units': 'm', 'levels': [{'furniture': [{'id': 'f1', 'type': 'шкаф', 'room': 'r1', 'center': [6.0, 1.0], 'size': [0.6, 0.6], 'rotation': 0}]}]}
        res = result(panel('p0', [room('r0', 'living', name='Гостиная'), room('r1', kind, [(510, 0), (700, 0), (700, 400), (510, 400)], name='Комната')], [WINDOW, DOOR]))
        data, st = O.build(JOB, res, plan, catalog={}, ctx=CTX)
        assert st['items'] == 1 and st['pustye'] == ['living'], kind              # гостиная пуста, комната ответа — обставлена
        v = [v for v in data['variants'] if v['room_id'] != 'living'][0]
        assert v['items'][0]['strategy'] == O.BOX and v['items'], kind


def test_stulya_v_zhivyh_pravilah_vyklyucheny_17_12(monkeypatch):
    """Владелец 17.12 (TG 7395): стулья к столу кодом на /try не ставятся — только то, что дала нейросеть."""
    assert CFG["stulya_k_stolu"]["enabled"] == 0
    monkeypatch.setattr(TB, "scene_live", lambda skus: {})
    plan = {"units": "m", "levels": [{"furniture": [{"id": "f1", "type": "стол обеденный", "room": "r1", "center": [2.5, 2.0], "size": [1.4, 0.8], "rotation": 0}]}]}
    res = result(panel("p0", [room("r1", "living", name="Гостиная")], [WINDOW, DOOR]))
    data, st = O.build(JOB, res, plan, catalog={"стул": [prod("s_1", 45, 50, "ms", role="стул", h=85.0)]}, ctx=CTX)
    assert st["stulya"]["dobavleno"] == 0 and st["items"] == 1


def test_stulya_v_ture_pomecheny_i_sverka_ne_lomaetsya(monkeypatch):
    monkeypatch.setattr(O, "rules", lambda: {**CFG, "stulya_k_stolu": STULYA_VKL})
    monkeypatch.setattr(TB, "scene_live", lambda skus: {})
    plan = {"units": "m", "levels": [{"furniture": [{"id": "f1", "type": "стол обеденный", "room": "r1", "center": [2.5, 2.0], "size": [1.4, 0.8], "rotation": 0}]}]}
    res = result(panel("p0", [room("r1", "living", name="Гостиная")], [WINDOW, DOOR]))
    data, st = O.build(JOB, res, plan, catalog={"стул": [prod("s_1", 45, 50, "ms", role="стул", h=85.0)]}, ctx=CTX)
    assert st["stulya"]["dobavleno"] >= 2 and st["items"] == 1 + st["stulya"]["dobavleno"] and st["vne_komnat"] == 0
    its = data["variants"][0]["items"]
    chairs = [i for i in its if i["dims_src"] == "правило стульев"]
    assert len(chairs) == st["stulya"]["dobavleno"] and all(i["sku"]["msid"] == "ms" and "strategy" not in i for i in chairs)
    assert st["zaglushki"] == {} and its[0]["strategy"] == O.BOX     # стол без модели рисуется кодом
    assert [i for i in its if i["dims_src"] == "нейросеть"][0]["w"] in (140.0, 80.0)                         # стол — как в ответе


def test_dver_3d_deg_v_dannyh_tura_pod_vyklyuchatelem(monkeypatch):
    """п.7 (T-20261209-04): `trial.door_leaf_deg` = rules `dver_3d_deg` (30); 0 — поля нет, страница ставит двери как раньше."""
    monkeypatch.setattr(TB, "scene_live", lambda skus: {})
    plan = {"units": "m", "levels": [{"furniture": []}]}
    res = result(panel("p0", [room("r1", "living", name="Гостиная")], [WINDOW, DOOR]))
    assert CFG["dver_3d_deg"] == 30
    data, _st = O.build(JOB, res, plan, catalog={}, ctx=CTX)
    assert data["trial"]["door_leaf_deg"] == 30.0
    monkeypatch.setattr(O, "rules", lambda: {**CFG, "dver_3d_deg": 0})
    data, _st = O.build(JOB, res, plan, catalog={}, ctx=CTX)
    assert "door_leaf_deg" not in data["trial"]


def test_tur_rezhima_2_otdaet_lenty_zamen_kak_pokaz(monkeypatch):
    """Ленты замен и кружки цвета (владелец TG 7436/6547: сотня = /try как есть): сборщик «мебель по ответу нейросети» кладёт в данные те же `feeds`, что сборщик
    старого пути и перевыпуск (`feeds_for`) — иначе у предмета нет «Заменить». Товар витрины без фото или магазина в ленту не идёт."""
    import demo_feeds as DF
    monkeypatch.setattr(TB, "scene_live", lambda skus: {})
    res = result(panel("p0", [room("r1", "living", name="Гостиная")], [WINDOW, DOOR]))
    cat = {"диван": [prod("1_a", 220, 95, "m1", h=85.0)]}
    data0, _ = O.build(JOB, res, PLAN, catalog=cat, ctx=CTX)
    v0 = data0["variants"][0]
    row = {"sid": "8_s", "name": "Диван витрины", "w": 200, "d": 90, "h": 80, "style": v0["style"], "styles": [v0["style"]], "msid": "mS",
           "img": "img/aaaaaaaaaaaaaaaa.jpg", "url": "https://s.example/s", "shop": "Витрина", "price": 9000}
    demo = {DF.room_kind(v0["room_id"]): {"диван": [row, {**row, "sid": "8_nofoto", "name": "Диван без фото", "img": None},
                                                      {**row, "sid": "8_nourl", "name": "Диван без магазина", "url": None}]}}
    data, st = O.build(JOB, res, PLAN, catalog=cat, ctx={**CTX, "demo_feeds": lambda: demo})
    assert data["feeds"], "ленты замен пусты — у предмета нет кнопки «Заменить»"
    feed = next(iter(data["feeds"].values()))
    names = [r["name"] for r in feed]
    assert "Диван витрины" in names and "Диван без фото" not in names and "Диван без магазина" not in names
    assert all(DF.has_goods(r) for r in feed if r.get("src") == "pool")
    assert data["sofa_feed"] == data["feeds"].get("диван", []) and st["feeds"] == {k: len(x) for k, x in data["feeds"].items()}
    assert "slot_band_cm" in data["rules"]


def test_proyom_ne_vstavshij_na_rebro_ne_teryaetsya_molcha(monkeypatch):
    """Проём листа, не вставший на ребро контура, — не молча (❓29): в данных комнаты `poly_dropped`, в счёте `proemy_poteryany`, в бандле флаг
    `opening_dropped`; без потерь — ни того, ни другого."""
    import trial_room as TR
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    cat = {'диван': [prod('1_a', 220, 95, 'm1', h=85.0)]}
    data, st = O.build(JOB, res, PLAN, catalog=cat, ctx=CTX)
    assert st['proemy_poteryany'] == [] and 'opening_dropped' not in data['trial']['flags']
    assert not any('poly_dropped' in g for g in data['rooms_geo'].values())
    real = TR.poly_openings
    monkeypatch.setattr(TR, 'poly_openings', lambda fr, ring, ours, cfg: (real(fr, ring, ours, cfg)[0], [5]))
    data, st = O.build(JOB, res, PLAN, catalog=cat, ctx=CTX)
    assert st['proemy_poteryany'] and st['proemy_poteryany'][0]['idx'] == [5]
    assert 'opening_dropped' in data['trial']['flags'] and data['rooms_geo']['living']['poly_dropped'] == [5]


def test_stulya_ne_stavyatsya_v_telo_steny_list4_17_12():
    """Лист 4 владельца (z47-017, 17.12): контур комнаты идёт по оси фасада 0,4 м (y=400), внутренняя грань y=380 — стул 45 см у южной стороны стола заходил в стену на 15 см."""
    stol = item("стол обеденный", (250, 310), 80, 70)
    steny = OS.wall_solid([{"z0": 0.0, "z1": 260.0, "polys": [{"outer": [[0, 380], [500, 380], [500, 420], [0, 420]], "holes": []}]},
                           {"z0": 210.0, "z1": 260.0, "polys": [{"outer": [[0, 300], [10, 300], [10, 310], [0, 310]], "holes": []}]}])
    novye, _ = OS.dostavit([stol], STULYA_VKL, ROOM, [], _mk, O._unit)
    assert any(abs(x["c"][1] - 372.5) < 1 for x in novye)                          # без тела стен — прежнее поведение: стул «влез» по оси
    novye, st = OS.dostavit([stol], STULYA_VKL, ROOM, [], _mk, O._unit, steny)
    assert all(not steny.intersects(OS._rect(tuple(x["c"]), 45, 45, 0).buffer(-1.0)) for x in novye) and st["dobavleno"] >= 1
    assert not any(x["c"][1] > 330 for x in novye)                                  # у стены — ни одного


def _photo_ok_tura(monkeypatch, status, flags=()):
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    r1 = room('r1', 'living', name='Гостиная')
    r1['flags'] = list(flags)
    res = result(panel('p0', [r1], [WINDOW, DOOR]), status=status)
    data, _ = O.build(JOB, res, PLAN, catalog={'диван': [prod('1_a', 220, 95, 'm1', h=85.0)]}, ctx=CTX)
    gost = [e for e in data['apartment_rooms'] if e['kind'] == 'living']
    assert len(gost) == 1
    return gost[0]['photo_ok']


def test_foto_tura_podtverzhdyonnyj_list_otkryt_a_nepodtverzhdyonnyj_net(monkeypatch):
    # T-20261218-foto-podtverdite: у тура «мебель по ответу нейросети» признак фото шёл всегда False — у подтверждённого листа «Фото» просило подтвердить планировку
    assert _photo_ok_tura(monkeypatch, 'area') is False                          # масштаб по общей площади, размеры не подтверждены — просьба «подтвердите»
    assert _photo_ok_tura(monkeypatch, 'area', [TB.USER_DIMS]) is True           # агент подтвердил планировку — фото можно при любом масштабе
    assert _photo_ok_tura(monkeypatch, 'verified') is True                       # масштаб сверен — как у обычного тура
    assert _photo_ok_tura(monkeypatch, 'verified', [TB.APPROX_CONSENT]) is False  # «обставлена как есть» по согласию агента — фото нет, как у обычного тура


# --- Z94-хвост (21.12): --po-otvetu не меняет товары живого тура ---------------------------------------------------------------------------------
PLAN_ZH = {'units': 'm', 'levels': [{'furniture': [
    {'id': 'f1', 'type': 'диван', 'room': 'r1', 'center': [2.5, 3.5], 'size': [2.2, 0.9], 'rotation': 180},
    {'id': 'f3', 'type': 'столик', 'room': 'r1', 'center': [2.5, 2.3], 'size': [0.8, 0.5]}]}]}


def _sobrat(monkeypatch, cat, old=None, iz_zhivogo=False):
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    return O.build(JOB, res, PLAN_ZH, catalog=cat, ctx=CTX, old=old, iz_zhivogo=iz_zhivogo)


def _msid(data):
    return {i['role']: i['sku']['msid'] for v in data['variants'] for i in v['items']}


def test_tovar_zhivogo_ostaetsya_a_novyj_tolko_gde_pusto(monkeypatch):
    """Живая версия собрана по каталогу А; в каталоге появился товар ближе по размеру. Без флага диван сменится (прежнее поведение), с флагом — тот же;
    столик в живой был бруском (товара нет) — ему подбор как обычно."""
    a = prod('1_a', 220, 95, 'mA', h=85.0)
    b = prod('1_b', 220, 90, 'mB', h=85.0)
    t = prod('1_t', 80, 50, 'mT', role='столик', h=45.0)
    zhivoj, _ = _sobrat(monkeypatch, {'диван': [a]})
    assert _msid(zhivoj)['диван'] == 'mA' and not _msid(zhivoj)['столик']
    cat2 = {'диван': [a, b], 'столик': [t]}
    bez, st0 = _sobrat(monkeypatch, cat2, old=zhivoj)
    assert _msid(bez)['диван'] == 'mB' and 'iz_zhivogo' not in st0                       # без флага — ровно как раньше
    s, st = _sobrat(monkeypatch, cat2, old=zhivoj, iz_zhivogo=True)
    assert _msid(s)['диван'] == 'mA' and _msid(s)['столик'] == 'mT'
    z = st['iz_zhivogo']
    assert (z['ostavleno'], z['ne_podoshel'], z['propal_iz_kataloga']) == (1, 0, 0) and z['novyj_gde_pusto'] >= 1       # где в живой пусто (столик, декор кодом) — новый
    d0 = {i['role']: i for i in zhivoj['variants'][0]['items']}
    d1 = {i['role']: i for i in s['variants'][0]['items']}
    for k in ('pid', 'name', 'img', 'url', 'price', 'msid'):                              # тот же товар целиком — карточка не меняется
        assert d1['диван']['sku'].get(k) == d0['диван']['sku'].get(k)


def test_tovar_zhivogo_propal_iz_kataloga_podbor_zanovo(monkeypatch):
    a = prod('1_a', 220, 95, 'mA', h=85.0)
    b = prod('1_b', 220, 90, 'mB', h=85.0)
    zhivoj, _ = _sobrat(monkeypatch, {'диван': [a]})
    s, st = _sobrat(monkeypatch, {'диван': [b]}, old=zhivoj, iz_zhivogo=True)
    assert _msid(s)['диван'] == 'mB' and st['iz_zhivogo']['propal_iz_kataloga'] == 1 and st['iz_zhivogo']['ostavleno'] == 0


def test_tovar_zhivogo_ne_po_razmeru_mesta_menyaetsya():
    """Размер места поменялся (ответ нейросети другой) — живой товар не подходит, подбор заново; подходит — остаётся."""
    a = prod('1_a', 220, 95, 'mA', h=85.0)
    sku = {'pid': TB.pid_of('1_a'), 'msid': 'mA'}
    cfg = O.rules()
    assert O.tovar_iz_zhivogo(sku, 'диван', 220, 90, {'диван': [a]}, cfg, False, (None, ''))[2] == 'оставлен'
    assert O.tovar_iz_zhivogo(sku, 'диван', 100, 50, {'диван': [a]}, cfg, False, (None, 'форма')) == (None, '', 'не подошёл')
    assert O.tovar_iz_zhivogo(sku, 'диван', 220, 90, {'диван': []}, cfg, False, (None, '')) == (None, '', 'пропал из каталога')


def test_tovary_bez_zhivoj_versii_otkaz(monkeypatch, tmp_path, capsys):
    """`--tovary-iz-zhivogo` без `--old` — отказ rc 2, а не молчаливый подбор заново."""
    import json
    for n, obj in (('r.json', {}), ('p.json', {})):
        (tmp_path / n).write_text(json.dumps(obj), encoding='utf-8')
    rc = O.main([JOB, str(tmp_path / 'r.json'), str(tmp_path / 'p.json'), '--out', str(tmp_path / 'o.json'), '--tovary-iz-zhivogo'])
    assert rc == 2 and 'tovary_bez_staroj' in capsys.readouterr().out


def test_kartiny_zhivoj_versii_ostayutsya_kandidatami():
    """Z94-хвост, декор: картины живой версии (по `pid`, комната новой версии через `src_id`) — кандидаты первыми; нет в каталоге — пусто, подбор как обычно."""
    import trial_bundle as TB
    sid = '112923_555'
    live = {'trial': {'panels': [{'id': 'p0', 'rooms': [{'id': 'bedroom-1', 'src_id': 'r7'}]}]},
            'variants': [{'id': 'opus-bedroom-1', 'room_id': 'bedroom-1', 'items': [],
                          'decor': [{'role': 'картина', 'sku': {'pid': TB.pid_of(sid)}}, {'role': 'люстра', 'sku': {'pid': 'p1:x'}}]}]}
    zh = O.kartiny_zhivogo(live, {('p0', 'r7'): 'bedroom-9'})
    assert list(zh) == ['bedroom-9'] and [x['pid'] for x in zh['bedroom-9']] == [TB.pid_of(sid)]            # люстра — не картина; комната переименована
    kand = [{'sid': sid, 'mid': '112923', 'eid': '555'}, {'sid': '112923_777', 'mid': '112923', 'eid': '777'}]
    assert O.kartiny_iz_zhivogo(zh['bedroom-9'], kand) == kand[:1] and O.kartiny_iz_zhivogo(zh['bedroom-9'], kand[1:]) == []
    assert O.kartiny_zhivogo(None, {}) == {}
