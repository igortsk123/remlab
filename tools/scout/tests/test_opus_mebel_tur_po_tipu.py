"""Сторона лица по типу в туре /try (владелец 19.12, TG 8103): кровать изголовьем, шкаф/комод/стеллаж/тумбы/кухня задом к ближней стене,
стул лицом к столу. Только разворот на 180° — центр, размер, ось ответа нейросети не меняются; угол не кратен 90 — не трогаем.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_opus_mebel_tur_po_tipu.py -q"""
import math
import os
import sys

from shapely.geometry import LineString, Polygon

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import opus_mebel_tur as O  # noqa: E402
import trial_bundle as TB  # noqa: E402
from test_trial_bundle import CTX, DOOR, JOB, WINDOW, panel, result, room  # noqa: E402

T = O.rules()['storona_po_tipu']
SPALNYA = Polygon([(0, 0), (350, 0), (350, 400), (0, 400)])


def it(tip, c, w, d, rot):
    return {'type': tip, 'c': list(c), 'w': w, 'd': d, 'rot': float(rot)}


def zazor_spiny(item, rot, poly):
    n = (math.sin(math.radians(rot)), math.cos(math.radians(rot)))
    return O.wall_gap(tuple(item['c']), n, item['d'] / 2, poly)


def test_pravilo_vklyucheno():
    assert T['enabled'] == 1 and {'кровать', 'шкаф', 'комод', 'стеллаж', 'тумба прикроватная'} <= set(T['k_stene']) and T['v_stenu_cm'] == 30
    assert 'диван' not in T['k_stene']                              # сиденья — своим правилом sidenya


def test_krovat_bez_povorota_izgolovem_k_stene():
    """Тур 19.12 08:29 (HMCcv): кровать без поворота в ответе → rot 0 → лицом вниз листа, изголовье в 168 см от стены, ноги у стены."""
    bed = it('кровать', (175, 299), 160, 200, 0)                     # изножье в 1 см от нижней стены
    assert zazor_spiny(bed, 0, SPALNYA) > 150
    rot, why = O.storona_po_tipu(bed, [], SPALNYA, T)
    assert (rot, why) == (180.0, 'storona') and zazor_spiny(bed, rot, SPALNYA) < 5


def test_pravilnaya_ne_trogaetsya_i_os_ne_menyaetsya():
    bed = it('кровать', (175, 101), 160, 200, 0)                     # изголовье у верхней стены, лицо вниз листа — верно
    assert O.storona_po_tipu(bed, [], SPALNYA, T) == (0.0, None)
    for r0 in (0, 90, 180, 270):
        for c in ((30, 200), (320, 200), (175, 30), (175, 370)):
            rot, _ = O.storona_po_tipu(it('шкаф', c, 120, 60, r0), [], SPALNYA, T)
            assert rot % 180 == r0 % 180                              # только сторона одной оси


def test_shkaf_fasadom_v_stenu_razvorot():
    shkaf = it('шкаф', (320, 200), 150, 60, 90)                      # rot 90 → лицо +x, к правой стене в 0 см
    rot, why = O.storona_po_tipu(shkaf, [], SPALNYA, T)
    assert (rot, why) == (270.0, 'storona') and zazor_spiny(shkaf, rot, SPALNYA) < 1


def test_stul_licom_k_stolu():
    stol = it('стол обеденный', (175, 200), 120, 80, 0)
    stul = it('стул', (175, 270), 45, 45, 0)                          # под столом снизу, rot 0 — лицом от стола
    assert O.storona_po_tipu(stul, [stol], SPALNYA, T) == (180.0, 'storona')
    assert O.storona_po_tipu(it('стул', (175, 130), 45, 45, 0), [stol], SPALNYA, T) == (0.0, None)
    assert O.storona_po_tipu(stul, [], SPALNYA, T) == (0.0, None)                       # стола нет — как в ответе
    bokom = it('стул', (175, 270), 45, 45, 90)                                            # стол сбоку оси: с Z95 — на 4 стороны, лицом к столу
    assert O.storona_po_tipu(bokom, [stol], SPALNYA, T) == (180.0, 'storona')
    assert O.storona_po_tipu(bokom, [stol], SPALNYA, {**T, 'stul_4': {**T['stul_4'], 'enabled': 0}}) == (90.0, None)   # выключено — как раньше


def test_kosoj_divan_i_chuzhie_ne_trogaem():
    assert O.storona_po_tipu(it('кровать', (175, 299), 160, 200, 75), [], SPALNYA, T) == (75.0, None)
    assert O.storona_po_tipu(it('диван', (175, 299), 200, 90, 0), [], SPALNYA, T) == (0.0, None)
    assert O.storona_po_tipu(it('ковёр', (175, 299), 200, 90, 0), [], SPALNYA, T) == (0.0, None)
    assert O.storona_po_tipu(it('кровать', (175, 299), 160, 200, 0), [], SPALNYA, {**T, 'enabled': 0}) == (0.0, None)


def test_posredi_licom_k_seredine():
    kv = Polygon([(0, 0), (400, 0), (400, 400), (0, 400)])
    rot, _ = O.storona_po_tipu(it('комод', (200, 200), 100, 50, 0), [], kv, T)
    assert rot in (0.0, 180.0)                                        # обе стороны одинаково — решает середина, ось та же


# ───────── T-20261220-krovat-podushki (владелец TG 5768): ось кровати, глухая стена, автопроверка, 2D из 3D ─────────
UZKAYA = Polygon([(0, 0), (350, 0), (350, 230), (0, 230)])           # кровати 200 см по оси — оба конца у стен
OKNO = [LineString([(115, 0), (235, 0)])]                            # окно на верхней стене, за изголовьем кровати с rot 0


def test_krovat_poperek_pyatna_kladyotsya_vdol():
    bed = it('кровать', (100, 90), 200, 160, 0)                       # ответ «ширина 2 м, длина 1,6»
    new, bylo = O.os_po_dline(bed, T)
    assert bylo and (new['w'], new['d'], new['rot']) == (160, 200, 90.0) and new['c'] == bed['c']
    assert O.os_po_dline(new, T) == (new, False)                      # второй раз не крутим
    assert O.os_po_dline(it('кровать', (100, 90), 160, 200, 0), T)[1] is False
    assert O.os_po_dline(it('шкаф', (100, 90), 200, 60, 0), T)[1] is False                       # только кровать
    assert O.os_po_dline(bed, {**T, 'enabled': 0}) == (bed, False)


def test_pod_oknom_izgolovem_k_gluhoj_stene():
    bed = it('кровать', (175, 108), 160, 200, 0)                      # верх: 8 см до стены с окном, низ: 22 см до глухой
    assert O.storona_po_tipu(bed, [], UZKAYA, T) == (0.0, None)                                  # проёмов не знаем — к ближней
    assert O.storona_po_tipu(bed, [], UZKAYA, T, OKNO) == (180.0, 'gluhaya')
    assert O.storona_po_tipu(bed, [], UZKAYA, T, [LineString([(0, 0), (30, 0)])]) == (0.0, None)         # окно в стороне от изголовья
    assert O.storona_po_tipu(it('кровать', (175, 108), 160, 200, 0), [], SPALNYA, T, OKNO) == (0.0, None)     # напротив стены нет — остаётся
    assert O.storona_po_tipu(it('комод', (175, 108), 160, 200, 0), [], UZKAYA, T, OKNO) == (0.0, None)   # правило про кровать


def test_proemy_komnaty_v_koordinatah_plana():
    geo = {'poly': [[0, 0], [350, 0], [350, 230], [0, 230]],
           'poly_openings': [{'edge': 0, 'offset_cm': 115, 'width_cm': 120, 'kind': 'window'}, {'edge': 1, 'offset_cm': 10, 'width_cm': 80, 'kind': 'radiator'}]}
    (line,) = O.proemy_linii(geo, (1000, 50), T['za_izgolovem_ne'])
    assert [tuple(round(v) for v in p) for p in line.coords] == [(1115, 50), (1235, 50)]


def test_avtoproverka_krovati_i_tumb():
    bed = it('кровать', (175, 100), 160, 200, 0)
    tumby = [it('тумба прикроватная', (70, 20), 45, 40, 0), it('тумба прикроватная', (280, 20), 45, 40, 0)]
    assert O.proverka_krovatej([bed, *tumby], SPALNYA, T) == []
    plohaya = O.proverka_krovatej([{**bed, 'rot': 180.0}, *tumby], SPALNYA, T)
    assert [n['chto'] for n in plohaya] == ['izgolovie', 'tumba', 'tumba'] and plohaya[0]['cm'] == 200
    assert O.proverka_krovatej([{**bed, 'rot': 180.0}], SPALNYA, {**T, 'enabled': 0}) == []


def test_tumba_u_krovati_smotrit_kak_krovat():
    poly = Polygon([(0, 0), (352, 0), (352, 515), (0, 515)])
    tcfg = O.rules()['storona_po_tipu']
    bed = it('кровать', (240, 247), 160, 200, 90)          # изголовьем станет к правой стене: rot 270
    for y, rot in ((137, 0), (357, 0), (357, 180)):
        t = it('тумба прикроватная', (315, y), 45, 40, rot)
        assert O.storona_po_tipu(t, [bed], poly, tcfg)[0] % 360 == 270, (y, rot)
    shirokaya = it('тумба прикроватная', (315, 357), 70, 40, 0)   # широкую на 90° не крутим: пятно вылезет
    assert O.storona_po_tipu(shirokaya, [bed], poly, tcfg)[0] % 180 == 0
    daleko = it('тумба прикроватная', (30, 30), 45, 40, 0)
    assert O.storona_po_tipu(daleko, [bed], poly, tcfg)[1] != 'krovat'


def test_znachok_iz_predmeta_tura():
    item = {'x': 100.0, 'y': 80.0, 'w': 160, 'd': 200, 'rot': 90.0}
    z = O.znachok(item, (300, 40), {'type': 'кровать', 'h': 45, 'ru': 'кровать', 'en': 'bed'})
    assert (z['c'], z['w'], z['d'], z['rot'], z['goods']) == ([400.0, 120.0], 160, 200, 270.0, True)
    assert O.znachok({**item, 'strategy': O.BOX}, (0, 0), {'type': 'ванна', 'h': 60, 'ru': 'ванна', 'en': 'bath'})['goods'] is False


def test_perenesennaya_umenshennaya_krovat_i_kovyor_koda():
    """Боевая сотня: в пятне 200×160 стояла уменьшенная модель 145,8×160 поперёк, ковёр кода — вдоль неё. После правки модель вписана в 160×200,
    ковёр переложен под изножье; ковёр из ответа нейросети на месте."""
    geo = {'poly': [[0, 0], [350, 0], [350, 400], [0, 400]], 'poly_openings': []}
    bed = {'role': 'кровать', 'x': 160.0, 'y': 130.0, 'rot': 0.0, 'w': 145.8, 'd': 160.0, 'h': 77.2, 'sku': {'w': 146, 'd': 160, 'h': 77}}
    rug = {'role': 'ковёр', 'x': 160.0, 'y': 170.0, 'rot': 0.0, 'w': 225.0, 'd': 150.0, 'h': 1.0, 'sku': {}, 'strategy': 'procedural_plane'}
    otvet = [{'type': 'кровать', 'c': [160, 130], 'w': 200, 'd': 160, 'rot': 0.0}]
    items, rep = O.perenesennaya_komnata([bed, rug], geo, (0, 0), SPALNYA, T, otvet)
    new_bed, new_rug = items
    assert (new_bed['w'], new_bed['d'], new_bed['rot'], new_bed['x'], new_bed['y']) == (160.0, 175.6, 90.0, 87.8, 130.0)       # изголовьем придвинута к левой стене
    assert (new_bed['sku']['w'], new_bed['sku']['d']) == (160, 176) and bed['sku'] == {'w': 146, 'd': 160, 'h': 77}        # вход не тронут
    assert rep['os'] == 1 and rep['kovry'] == 1 and new_rug['rot'] == 90.0 and new_rug['x'] > new_bed['x']              # изголовье слева — ковёр к изножью
    _, rep2 = O.perenesennaya_komnata([bed, rug], geo, (0, 0), SPALNYA, T, [*otvet, {'type': 'ковёр', 'c': [160, 170], 'w': 225, 'd': 150, 'rot': 0.0}])
    assert rep2['kovry'] == 0


GEO = {'poly': [[0, 0], [350, 0], [350, 400], [0, 400]], 'poly_openings': []}
DVERI = O.rules()['dveri_ne_zagorazhivat']


def komnata(*predmety, openings=()):
    """Комната 350×400: предметы (вид, центр, w, d, rot) → (предметы комнаты, они же на плане, geo)."""
    items = [{'role': t, 'x': float(c[0]), 'y': float(c[1]), 'w': w, 'd': d, 'rot': float(r), 'h': 50, 'sku': {}} for t, c, w, d, r in predmety]
    plan = [{'type': TB._base_role(i['role']), 'c': (i['x'], i['y']), 'w': i['w'], 'd': i['d'], 'rot': i['rot']} for i in items]
    return items, plan, {**GEO, 'poly_openings': list(openings)}


def prizhat(items, plan, geo):
    return O.prizhat_krovati(items, plan, geo, (0, 0), SPALNYA, T, DVERI)


def test_krovat_pridvigaetsya_izgolovem_vmeste_s_tumbami():
    items, plan, geo = komnata(('кровать', (175, 160), 160, 200, 0), ('тумба прикроватная', (60, 80), 40, 40, 0),
                               ('тумба прикроватная 2', (290, 80), 40, 40, 0))
    r = prizhat(items, plan, geo)
    assert [(z['cm'], z['pochemu_net']) for z in r] == [(60, None)]
    assert (items[0]['y'], items[1]['y'], items[2]['y']) == (100.0, 20.0, 20.0)          # изголовье и тумбы у стены
    assert prizhat(items, plan, geo) == []                                               # второй проход ничего не двигает
    blizko = komnata(('кровать', (175, 130), 160, 200, 0))
    assert prizhat(*blizko) == [] and blizko[0][0]['y'] == 130.0                          # 30 см — уже «у стены»


def test_pod_oknom_ostayotsya_mesto_dlya_radiatora():
    okno = {'kind': 'window', 'edge': 0, 'offset_cm': 100, 'width_cm': 150}
    items, plan, geo = komnata(('кровать', (175, 140), 160, 200, 0), openings=[okno])
    assert prizhat(items, plan, geo)[0]['cm'] == 20 and items[0]['y'] == 120.0


def test_krovat_ne_dvigaetsya_v_dver_na_mebel_i_daleko():
    dver = {'kind': 'door', 'edge': 0, 'offset_cm': 130, 'width_cm': 90}
    items, plan, geo = komnata(('кровать', (175, 160), 160, 200, 0), openings=[dver])
    assert prizhat(items, plan, geo)[0]['pochemu_net'] and items[0]['y'] == 160.0
    items, plan, geo = komnata(('кровать', (175, 170), 160, 200, 0), ('комод', (175, 30), 100, 50, 0))
    assert prizhat(items, plan, geo)[0]['pochemu_net'] == 'на пути комод' and items[0]['y'] == 170.0
    items, plan, geo = komnata(('кровать', (175, 270), 140, 200, 0))                      # 170 см до стены за изголовьем
    assert prizhat(items, plan, geo)[0]['pochemu_net'] == 'далеко' and items[0]['y'] == 270.0


def test_os_po_tumbam_u_torcov():
    """Лист 068: пятно кровати вдоль y, а обе тумбы — у торцов справа: кровать лежит поперёк, изголовьем вправо."""
    items, plan, geo = komnata(('кровать', (258, 200), 160, 200, 180), ('тумба прикроватная', (320, 75), 44, 40, 0),
                               ('тумба прикроватная 2', (320, 325), 44, 40, 0))
    r = prizhat(items, plan, geo)
    assert r[0]['os'] and items[0]['rot'] == 270.0 and items[0]['x'] == 250.0              # вписана в комнату: изголовье у правой стены
    assert [i['rot'] for i in items[1:]] == [270.0, 270.0]
    assert O.proverka_krovatej(plan, SPALNYA, T) == [] and prizhat(items, plan, geo) == []
    items, _, geo = komnata(('кровать', (258, 200), 160, 200, 180), ('тумба прикроватная', (320, 75), 44, 40, 0),
                            ('тумба прикроватная 2', (320, 325), 44, 40, 0))
    otvet = [{'type': 'кровать', 'c': [258, 200], 'w': 160, 'd': 200, 'rot': 0.0}]                      # перевыпуск дважды: ось не откатывается
    raz, _ = O.perenesennaya_komnata(items, geo, (0, 0), SPALNYA, T, otvet)
    dva, rep = O.perenesennaya_komnata(raz, geo, (0, 0), SPALNYA, T, otvet)
    assert raz[0]['rot'] == 270.0 and dva == raz and rep['narusheniya'] == []
    sboku = komnata(('кровать', (175, 100), 160, 200, 0), ('тумба прикроватная', (60, 20), 40, 40, 0),
                    ('тумба прикроватная 2', (290, 20), 40, 40, 0))
    assert prizhat(*sboku) == [] and sboku[0][0]['rot'] == 0.0


def test_perenesennaya_pridvinutaya_krovat_s_kovrom_i_povtor():
    bed = {'role': 'кровать', 'x': 175.0, 'y': 240.0, 'rot': 180.0, 'w': 160.0, 'd': 176.0, 'h': 77.0, 'sku': {}}
    rug = {'role': 'ковёр', 'x': 175.0, 'y': 200.0, 'rot': 180.0, 'w': 225.0, 'd': 150.0, 'h': 1.0, 'sku': {}, 'strategy': 'procedural_plane'}
    otvet = [{'type': 'кровать', 'c': [175, 240], 'w': 160, 'd': 200, 'rot': 0.0}]
    items, rep = O.perenesennaya_komnata([bed, rug], GEO, (0, 0), SPALNYA, T, otvet)
    assert items[0]['y'] == 312.0 and rep['prizhato'][0]['cm'] == 72 and rep['kovry'] == 1 and items[1]['y'] > 200.0
    again, rep2 = O.perenesennaya_komnata(items, GEO, (0, 0), SPALNYA, T, otvet)
    assert again == items and rep2['prizhato'] == [] and rep2['narusheniya'] == []


PEREVYORNUTAYA = {'units': 'm', 'levels': [{'furniture': [
    {'id': 'f1', 'type': 'кровать', 'room': 'r1', 'center': [1.6, 1.1], 'size': [2.0, 1.6]},          # поперёк пятна и без поворота
    {'id': 'f2', 'type': 'тумба прикроватная', 'room': 'r1', 'center': [0.25, 0.15], 'size': [0.45, 0.4]},
    {'id': 'f3', 'type': 'тумба прикроватная', 'room': 'r1', 'center': [0.25, 2.05], 'size': [0.45, 0.4]}]}]}


def test_sborka_krovat_vdol_izgolovem_k_stene_2d_kak_3d(monkeypatch):
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    data, st = O.build(JOB, res, PEREVYORNUTAYA, catalog={}, ctx=CTX)
    bed = next(i for i in data['variants'][0]['items'] if i['role'] == 'кровать')
    z = next(f for f in data['trial']['panels'][0]['furniture'] if f['type'] == 'кровать')
    assert (bed['w'], bed['d'], bed['rot']) == (160, 200, 90.0)          # вдоль пятна, изголовьем к левой стене
    assert (z['w'], z['d'], z['rot'], z['c']) == (160, 200, 270.0, [100.0, 110.0])     # придвинута на 60 см, значок там же
    assert st['os_popravlena'] == 1 and st['krovat_narusheniya'] == []
    assert st['prizhato'] == [{'room': 'living', 'cm': 60, 'os': False, 'pochemu_net': None}]
