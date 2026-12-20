"""Декор тура /try кодом на типовых местах (владелец TG 7492/7493, 17.12): люстра по центру, лампа на комоде/тумбе. Без сети и банка.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_opus_dekor.py -q"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import opus_dekor as ODK  # noqa: E402
import opus_mebel_tur as O  # noqa: E402
import trial_bundle as TB  # noqa: E402
from test_opus_mebel_tur import CFG, prod  # noqa: E402
from test_trial_bundle import CTX, DOOR, JOB, WINDOW, panel, result, room  # noqa: E402

CHANDELIER = {'mid': '9', 'eid': 'c1', 'name': 'Люстра тест', 'w': 40.0, 'd': 40.0, 'h': 30.0, 'dia': 40.0, '_ext': (40.0, 60.0, 40.0),
              'msid': 'mc', '_base': None}
LAMP = {'mid': '9', 'eid': 'l1', 'name': 'Лампа тест', 'w': 9.0, 'd': 9.0, 'h': 30.0, 'dia': None, '_ext': (9.0, 30.0, 9.0),
        'msid': 'ml', '_base': None}

LIVING = {'units': 'm', 'levels': [{'furniture': [
    {'id': 'f1', 'type': 'диван', 'room': 'r1', 'center': [2.5, 3.5], 'size': [2.2, 0.9], 'rotation': 180},
    {'id': 'f2', 'type': 'столик', 'room': 'r1', 'center': [2.5, 2.3], 'size': [0.8, 0.5]},
    {'id': 'f3', 'type': 'комод', 'room': 'r1', 'center': [0.4, 2.0], 'size': [0.4, 1.0], 'rotation': 90}]}]}
BEDROOM = {'units': 'm', 'levels': [{'furniture': [
    {'id': 'f1', 'type': 'кровать', 'room': 'r1', 'center': [2.5, 1.5], 'size': [1.6, 2.0], 'rotation': 0},
    {'id': 'f2', 'type': 'тумба прикроватная', 'room': 'r1', 'center': [1.4, 0.5], 'size': [0.45, 0.4]},
    {'id': 'f3', 'type': 'тумба прикроватная', 'room': 'r1', 'center': [3.6, 0.5], 'size': [0.45, 0.4]}]}]}
CAT_L = {'диван': [prod('1_a', 220, 95, 'm1', h=85.0)], 'столик': [prod('1_t', 80, 50, 'm2', role='столик', h=45.0)],
         'комод': [prod('1_k', 100, 40, 'm3', role='комод', h=80.0)]}
CAT_B = {'кровать': [prod('1_b', 160, 200, 'm4', role='кровать', h=60.0)],
         'тумба прикроватная': [prod('1_n', 45, 40, 'm5', role='тумба прикроватная', h=50.0)]}


def tur(monkeypatch, kind, plan, cat, dekor, cfg_dekor=None):
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    cat = O.Catalog(cat)
    cat.dekor = dekor
    if cfg_dekor is not None:
        monkeypatch.setattr(O, 'rules', lambda: {**CFG, 'dekor': cfg_dekor})
    res = result(panel('p0', [room('r1', kind, name='Комната')], [WINDOW, DOOR]))
    data, st = O.build(JOB, res, plan, catalog=cat, ctx=CTX)
    return data['variants'][0], st


def test_gostinaya_lyustra_nad_zonoj_i_lampa_na_komode(monkeypatch):
    v, st = tur(monkeypatch, 'living', LIVING, CAT_L, {'люстра': [CHANDELIER], 'лампа': [LAMP]})
    d = {x['role']: x for x in v['decor']}
    assert set(d) == {'люстра', 'лампа'} and st['dekor'] == {'komnat': 1, 'люстра': 1, 'лампа': 1}
    lu = d['люстра']
    assert lu['strategy'] == 'ceiling_over' and lu['sku']['msid'] == 'mc' and lu['sku']['hang']['w'] == 40.0 and lu['sku']['dia'] == 40.0
    assert 0 < lu['place']['x'] < 500 and 0 < lu['place']['y'] < 400 and 150 < lu['place']['bottom_cm'] < 270
    lp = d['лампа']
    assert lp['strategy'] == 'carrier_surface' and lp['sku']['msid'] == 'ml' and lp['place']['carrier']['role'] == 'комод'
    assert all('_sid' not in x['sku'] for x in v['decor'])
    assert [i['role'] for i in v['items']] == ['диван', 'столик', 'комод']       # мебель — ровно ответ нейросети, декор её не меняет


def test_spalnya_lyustra_v_centre_i_lampa_na_kazhdoj_tumbe(monkeypatch):
    v, st = tur(monkeypatch, 'bedroom', BEDROOM, CAT_B, {'люстра': [CHANDELIER], 'лампа': [LAMP]})
    d = {x['role']: x for x in v['decor']}
    assert {'люстра', 'лампа', 'лампа 2'} <= set(d)
    lu = d['люстра']['place']
    assert abs(lu['x'] - 250) < 60 and abs(lu['y'] - 200) < 60                      # центр комнаты 500×400
    assert d['лампа']['place']['carrier']['ordinal'] != d['лампа 2']['place']['carrier']['ordinal']


def test_dekor_vyklyuchatel_i_vidy(monkeypatch):
    kand = {'люстра': [CHANDELIER], 'лампа': [LAMP]}
    v, st = tur(monkeypatch, 'living', LIVING, CAT_L, kand, {**CFG['dekor'], 'enabled': 0})
    assert not v['decor'] and st['dekor'] == {'komnat': 0}
    v, _ = tur(monkeypatch, 'living', LIVING, CAT_L, kand, {**CFG['dekor'], 'vidy': {'люстра': 1, 'лампа': 0}})
    assert [x['role'] for x in v['decor']] == ['люстра']
    v, _ = tur(monkeypatch, 'living', LIVING, CAT_L, kand, {**CFG['dekor'], 'komnaty': ['bedroom']})
    assert not v['decor']


def test_net_modeli_net_dekora_i_podstavnoj_katalog_bez_dekora(monkeypatch):
    v, st = tur(monkeypatch, 'living', LIVING, CAT_L, {'люстра': [], 'лампа': []})
    assert not v['decor'] and st['dekor'] == {'komnat': 0}
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    data, st = O.build(JOB, res, LIVING, catalog=dict(CAT_L), ctx=CTX)          # обычный dict (подставной каталог) — декора нет и БД не трогаем
    assert not data['variants'][0]['decor'] and st['dekor'] == {'komnat': 0}


def art(eid, w, h):
    return {'sid': f'9_{eid}', 'mid': '9', 'eid': eid, 'name': f'Картина {eid}', 'w': w, 'h': h, 'img': f'img/{eid}.jpg'}


def test_kartina_nad_divanom_i_nad_krovatyu_raznye_v_komnatah(monkeypatch):
    v, st = tur(monkeypatch, 'living', LIVING, CAT_L, {'картина': [art('a1', 140, 90)]})
    k = [x for x in v['decor'] if x['role'] == 'картина']
    assert len(k) == 1 and k[0]['strategy'] == 'procedural_plane' and k[0]['sku']['w'] == 140 and k[0]['sku']['h'] == 90
    assert k[0]['place'] == {} and k[0]['sku'].get('msid') in (None, '') and st['dekor']['картина'] == 1
    bed_at_wall = {'units': 'm', 'levels': [{'furniture': [{**BEDROOM['levels'][0]['furniture'][0], 'center': [2.5, 1.2]}, *BEDROOM['levels'][0]['furniture'][1:]]}]}
    v, _ = tur(monkeypatch, 'bedroom', bed_at_wall, CAT_B, {'картина': [art('b1', 100, 70)]})                # изголовье в 20 см от стены — опора
    assert [x['role'] for x in v['decor']] == ['картина']
    v, _ = tur(monkeypatch, 'bedroom', BEDROOM, CAT_B, {'картина': [art('b1', 100, 70)]})                    # изголовье в 50 см — придвинута (prizhat), картина есть
    assert [x['role'] for x in v['decor']] == ['картина']
    monkeypatch.setattr(O, 'prizhat_krovati', lambda *a: [])                                                 # не придвинуть: изголовье в 50 см — сцена не вешает (z47-068), в цену не берём
    v, _ = tur(monkeypatch, 'bedroom', BEDROOM, CAT_B, {'картина': [art('b1', 100, 70)]})
    assert not [x for x in v['decor'] if x['role'] == 'картина']
    v, _ = tur(monkeypatch, 'living', LIVING, CAT_L, {'картина': [art('c1', 30, 20)]})       # не в доле ширины опоры (45–85 %) — не вешаем
    assert not v['decor']


def vase(eid, w, h):
    return {'mid': '9', 'eid': eid, 'name': f'Ваза {eid}', 'w': w, 'd': w, 'h': h, 'dia': None, '_ext': (w, h, w), 'msid': f'mv{eid}'}


def test_vaza_na_zhurnalnyj_stolik_po_razmeru_opory(monkeypatch):
    v, st = tur(monkeypatch, 'living', LIVING, CAT_L, {'ваза': [vase('v1', 60, 30), vase('v2', 18, 30), vase('v3', 15, 70), vase('v4', 12, 8)]})
    d = [x for x in v['decor'] if x['role'] == 'ваза']
    assert len(d) == 1 and d[0]['sku']['msid'] == 'mvv2' and d[0]['place'] == {} and st['dekor']['ваза'] == 1    # v1 не влезает на столик 80×50, v3 высока, v4 низкая
    assert 'strategy' not in d[0] and (d[0]['sku']['w'], d[0]['sku']['d'], d[0]['sku']['h']) == (18, 18, 30)
    v, _ = tur(monkeypatch, 'bedroom', BEDROOM, CAT_B, {'ваза': [vase('v2', 18, 30)]})                        # в спальне нет столика — вазы нет
    assert not v['decor']


def test_vaza_ne_na_kovre_i_ne_na_polu(monkeypatch):
    rug = {'id': 'f4', 'type': 'ковёр', 'room': 'r1', 'center': [2.5, 2.3], 'size': [2.0, 1.4]}
    cat = {**CAT_L, 'ковёр': [{**prod('1_c', 200, 140, 'm6', role='ковёр', h=1.0), 'foto': 'img/0000000000000001.jpg'}]}
    living = {'units': 'm', 'levels': [{'furniture': [f for f in LIVING['levels'][0]['furniture'] if f['type'] != 'столик'] + [rug]}]}
    v, st = tur(monkeypatch, 'living', living, cat, {'ваза': [vase('v2', 18, 30)]})                   # ковёр есть, столика нет — вазы нет (ковёр не носитель)
    assert not [x for x in v['decor'] if x['role'] == 'ваза']
    living['levels'][0]['furniture'].append(LIVING['levels'][0]['furniture'][1])                         # столик на ковре — ваза на столике, строка без места на полу
    v, _ = tur(monkeypatch, 'living', living, cat, {'ваза': [vase('v2', 18, 30)]})
    d = [x for x in v['decor'] if x['role'] == 'ваза']
    assert len(d) == 1 and d[0]['place'] == {} and any(i['role'] == 'столик' for i in v['items'])


def rug(sid='1_r', w=240, d=170):
    return {**prod(sid, w, d, None, role='ковёр', h=1.0), 'foto': 'img/0000000000000002.jpg'}


def test_kovyor_pod_divanom_i_krovatyu_ploskost_s_foto(monkeypatch):
    v, st = tur(monkeypatch, 'living', LIVING, {**CAT_L, 'ковёр': [rug()]}, {})
    r = [i for i in v['items'] if i['role'] == 'ковёр']
    assert len(r) == 1 and r[0]['sku']['msid'] in (None, '') and (r[0]['w'], r[0]['d']) == (240, 170)
    assert abs(r[0]['x'] - 250) < 1 and abs(r[0]['y'] - 280) < 1 and r[0]['dims_src'] == 'каталог' and st['dekor']['ковёр'] == 1   # перед диваном, задним краем под ним
    v, st = tur(monkeypatch, 'bedroom', BEDROOM, {**CAT_B, 'ковёр': [rug()]}, {})
    r = [i for i in v['items'] if i['role'] == 'ковёр'][0]
    bed = next(i for i in v['items'] if i['role'] == 'кровать')
    assert (r['w'], r['d']) == (240, 170) and r['y'] > bed['y'] + 40           # от середины кровати к изножью (изголовье у ближней стены y=0)


def test_kovyor_ne_dobavlyaem_esli_nejroset_dala_i_net_tovara(monkeypatch):
    living = {'units': 'm', 'levels': [{'furniture': LIVING['levels'][0]['furniture'] + [{'id': 'f4', 'type': 'ковёр', 'room': 'r1', 'center': [2.5, 2.3], 'size': [2.0, 1.4]}]}]}
    v, st = tur(monkeypatch, 'living', living, {**CAT_L, 'ковёр': [rug()]}, {})
    assert [i['role'] for i in v['items']].count('ковёр') == 1 and 'ковёр' not in st['dekor']       # один — её, наш не добавлен
    v, st = tur(monkeypatch, 'living', LIVING, {**CAT_L, 'ковёр': [rug('1_x', 80, 50)]}, {})        # маленький коврик не под диван
    assert not [i for i in v['items'] if i['role'] == 'ковёр']
    v, _ = tur(monkeypatch, 'living', LIVING, {**CAT_L, 'ковёр': [rug()]}, {}, {**CFG['dekor'], 'vidy': {**CFG['dekor']['vidy'], 'ковёр': 0}})
    assert not [i for i in v['items'] if i['role'] == 'ковёр']


def test_kashpo_u_torca_divana_na_polu(monkeypatch):
    pot = prod('1_p', 40, 40, 'mp', role='кашпо', h=70.0)
    v, st = tur(monkeypatch, 'living', LIVING, {**CAT_L, 'кашпо': [pot]}, {})
    k = [i for i in v['items'] if i['role'] == 'кашпо']
    assert len(k) == 1 and k[0]['sku']['msid'] == 'mp' and st['dekor']['кашпо'] == 1
    sofa = [i for i in v['items'] if i['role'] == 'диван'][0]
    assert abs(k[0]['x'] - sofa['x']) > sofa['w'] / 2 and abs(k[0]['y'] - sofa['y']) < sofa['d']      # сбоку от дивана, не на нём


def hall_zerkalo(w, h, sid='9_m1'):
    return {'sid': sid, 'mid': '9', 'eid': sid[2:], 'name': f'Зеркало {sid}', 'w': w, 'h': h}


def test_zerkalo_prihozhej_plosk_nad_konsolyu(monkeypatch):
    hall_c = [(500, 0), (800, 0), (800, 200), (500, 200)]
    plan = {'units': 'm', 'levels': [{'furniture': LIVING['levels'][0]['furniture'] + [
        {'id': 'f9', 'type': 'консоль', 'room': 'r2', 'center': [6.5, 0.175], 'size': [1.0, 0.35], 'rotation': 0}]}]}
    cat = {**CAT_L, 'консоль': [prod('1_k', 100, 35, 'mk', role='консоль', h=80.0)]}

    def go(kand, cfg_d):
        monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
        monkeypatch.setattr(O, 'rules', lambda: {**CFG, 'dekor': cfg_d})
        c = O.Catalog(cat)
        c.dekor = kand
        res = result(panel('p0', [room('r1', 'living', name='Гостиная'), room('r2', 'hall', contour=hall_c, name='Прихожая')], [WINDOW, DOOR]))
        data, st = O.build(JOB, res, plan, catalog=c, ctx=CTX)
        return [i for x in data['variants'] for i in x['items'] if i['role'] == 'зеркало'], st
    cfg = {**CFG['dekor'], 'komnaty': ['living'], 'zerkalo_komnaty': ['hall']}
    m, st = go({'зеркало': [hall_zerkalo(120, 80, '9_big'), hall_zerkalo(80, 100, '9_m1'), hall_zerkalo(60, 140, '9_tall')]}, cfg)
    assert len(m) == 1 and m[0]['strategy'] == 'procedural_plane' and m[0]['h'] > m[0]['d'] and m[0]['w'] == 80 and m[0]['elev'] >= 105   # над консолью 80 см, не шире её
    assert abs(m[0]['x'] - 150) < 1 and m[0]['sku']['msid'] in (None, '') and st['dekor']['зеркало'] == 1
    m, _ = go({'зеркало': [hall_zerkalo(80, 100)]}, {**cfg, 'zerkalo_komnaty': []})
    assert not m


def test_zerkalo_visit_na_stene_a_ne_pered_predmetom():
    from shapely.geometry import box
    car = {'role': 'банкетка', 'x': 160.0, 'y': 202.0, 'rot': 0.0, 'w': 90.0, 'd': 40.0, 'h': 45.0}   # нейросеть повернула её лицом к южной стене (7,5 см)
    m, _ = ODK.zerkalo([car], [{'sid': '9_a', 'mid': '9', 'eid': 'a', 'name': 'З', 'w': 70, 'h': 90}], 262, box(0, 0, 380, 229.5), (0.0, 0.0))
    assert m['y'] > 215 and m['rot'] == 180.0                                   # у стены, лицом в комнату
    m, _ = ODK.zerkalo([{**car, 'y': 100.0}], [{'sid': '9_a', 'mid': '9', 'eid': 'a', 'name': 'З', 'w': 70, 'h': 90}], 262, box(0, 0, 380, 229.5), (0.0, 0.0))
    assert m['y'] < 100 and m['rot'] == 0.0                                      # y=100: ближе северная стена (100 до неё, 129,5 до южной) — за спиной предмета


def test_na_prode_plitka_ne_na_prode_kartiny_net(monkeypatch):
    import urllib.error
    import urllib.request
    monkeypatch.delenv('OPUS_DEKOR_IMG_CHECK', raising=False)
    monkeypatch.setattr(ODK, '_PUBLISHED', {})
    calls = []

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(req, timeout=0):
        calls.append(req.full_url)
        if req.full_url.endswith('/ok.jpg'):
            return Resp()
        raise urllib.error.HTTPError(req.full_url, 404, 'no', None, None)
    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    assert ODK.na_prode('img/ok.jpg') and not ODK.na_prode('img/new.jpg')
    assert ODK.na_prode('img/ok.jpg') and len(calls) == 2                     # повтор — из памяти процесса
    assert all(c.startswith('https://remont-lab.online/demo/img/') for c in calls)


def test_kartiny_bez_opublikovannoj_plitki_ne_beryom(monkeypatch):
    import wall_art as WA
    monkeypatch.setattr(ODK, '_ART_VERDICT', {})
    monkeypatch.setattr(TB, 'demo_img', lambda url: 'img/' + url)
    monkeypatch.setattr(WA, 'art_stats', lambda path, p, r: {})
    monkeypatch.setattr(WA, 'has_content', lambda m, r=None: True)
    monkeypatch.setattr(ODK, 'na_prode', lambda img: img == 'img/pub')
    rows = [['9', 'a', 'Картина А', '60', '80', 'pub'], ['9', 'b', 'Картина Б', '60', '80', 'new']]
    got = ODK._kartiny(lambda sql: rows)
    assert [k['eid'] for k in got] == ['a']


def test_kovyor_bez_opublikovannoj_plitki_ne_beryom(monkeypatch):
    import rug_kids
    monkeypatch.setattr(rug_kids, 'is_kids_rug', lambda img: False)
    monkeypatch.setattr(TB, 'demo_img', lambda url: 'img/' + url)
    monkeypatch.setattr(ODK, 'na_prode', lambda img: img == 'img/pub')
    rows = [(('1', n, 'Ковёр ' + n, '200', '140', None, u, None, None), 'products') for n, u in (('a', 'pub'), ('b', 'new'))]
    got = O._ploskie('ковёр', rows, CFG)
    assert [p['sid'] for p in got] == ['1_a']


def test_kashpo_chasha_i_nastennoe_ne_beryom():
    rows = [['кашпо', '1', n, name, '30', '30', h, 'u', None, None] for n, name, h in
            (('a', 'Кашпо напольное Glasar 30х30х40 см', '40'), ('b', 'Чаша декоративная латунная 30 см', '40'), ('c', 'Кашпо настенное Glasar 27х14х46 см', '46'),
             ('g', 'Кашпо с ручками Glasar Мадагаскар 40х40х26 см', '26'), ('d', 'Миска-кашпо керамическая', '40'),
             ('e', 'Кронштейн Verdemax для кашпо 35 см', '35'), ('f', 'Кашпо подвесное Bama 28 см', '40'))]
    got = O.load_catalog(CFG, fetch=lambda sql: rows if 'from products' in sql else [], has_mesh=lambda *a: None)
    assert [p['sid'] for p in got['кашпо']] == ['1_a']


def test_dekor_v_zhivyh_pravilah_vklyuchen_17_12():
    assert CFG['dekor']['enabled'] == 1 and CFG['dekor']['vidy']['люстра'] == 1 and CFG['dekor']['vidy']['лампа'] == 1
    assert CFG['dekor']['vidy']['картина'] == 1
