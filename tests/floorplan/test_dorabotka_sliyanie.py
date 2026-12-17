"""«Поправить рамкой» на /try, К1 (Z44): слияние ответа с планом ДО по `id` — всё вне замкнутой зоны равно базе по хешу (tools/floorplan/dorabotka_sliyanie.py).
Без сети и моделей: ответ нейросети — подмена (в том числе «враждебная»). Окружение CI-job floorplan; числа слияния — из rules/dorabotka-sliyanie.json."""
import copy
import json
import math
import random
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
FIX = Path(__file__).resolve().parent / 'fixtures' / 'dorabotka'
sys.path.insert(0, str(TOOLS))
import dorabotka_core as C  # noqa: E402
import dorabotka_sliyanie as S  # noqa: E402

PLANY = ['plan-e050.json', 'plan-e013.json', 'plan-e020.json']


def stena(i, a, b, **kw):
    d = {'id': i, 'from': list(a), 'to': list(b), 'px_from': [a[0] * 100 + 10, a[1] * 100 + 20], 'px_to': [b[0] * 100 + 10, b[1] * 100 + 20], 'thickness': 0.2}
    d.update(kw)
    return d


def plan():
    """Три комнаты 4×3 м в ряд; у стены top1 — два окна (одно в рамке, второе далеко); отдельная перегородка sh."""
    return {'version': 1, 'name': 'План', 'units': 'm', 'sheet_view': 'flat', 'image_px': [1300, 400], 'meta': {'notes': ''},
            'levels': [{'id': 'L0', 'height': 2.7,
                        'walls': [stena('top1', [0, 0], [4, 0]), stena('top2', [4, 0], [8, 0]), stena('top3', [8, 0], [12, 0]),
                                  stena('bot1', [0, 3], [4, 3]), stena('bot2', [4, 3], [8, 3]), stena('bot3', [8, 3], [12, 3]),
                                  stena('left', [0, 0], [0, 3]), stena('mid1', [4, 0], [4, 3]), stena('mid2', [8, 0], [8, 3]), stena('right', [12, 0], [12, 3]),
                                  stena('sh', [2, 0.4], [2, 2.6], thickness=0.1)],
                        'openings': [{'id': 'win1', 'wall': 'top1', 'type': 'window', 'offset': 1.0, 'width': 1.0},
                                     {'id': 'win1b', 'wall': 'top1', 'type': 'window', 'offset': 3.0, 'width': 0.8},
                                     {'id': 'win3', 'wall': 'top3', 'type': 'window', 'offset': 1.0, 'width': 1.0},
                                     {'id': 'd1', 'wall': 'mid1', 'type': 'door', 'offset': 1.0, 'width': 0.9},
                                     {'id': 'd2', 'wall': 'mid2', 'type': 'door', 'offset': 1.0, 'width': 0.9}],
                        'rooms': [{'id': 'r1', 'name': 'Спальня', 'polygon': [[0, 0], [4, 0], [4, 3], [0, 3]], 'area': 12.0},
                                  {'id': 'r2', 'name': 'Кухня', 'polygon': [[4, 0], [8, 0], [8, 3], [4, 3]], 'area': 12.0},
                                  {'id': 'r3', 'name': 'Зал', 'polygon': [[8, 0], [12, 0], [12, 3], [8, 3]], 'area': 12.0}],
                        'furniture': [{'id': 'f1', 'type': 'кровать', 'room': 'r1', 'center': [3.0, 1.5], 'size': [1.6, 2.0]},
                                      {'id': 'f2', 'type': 'стол', 'room': 'r2', 'center': [6.0, 1.5], 'size': [1.0, 0.8]},
                                      {'id': 'f3', 'type': 'диван', 'room': 'r3', 'center': [10.0, 1.5], 'size': [2.0, 0.9]}],
                        'stairs': []}]}


def ramka(x1, y1, x2, y2, n=1, uroven=None):
    return {'n': n, 'uroven': uroven, 'oblast_m': {'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2}}


FW = ramka(0.5, -0.5, 1.5, 0.5)              # у стены top1 слева: окно win1 в рамке, win1b — на той же стене вне рамки
FA = ramka(1.5, 0.2, 2.5, 1.0)               # у конца перегородки sh и кровати: sh.to — свободный конец вне рамки
FK = ramka(5.0, 0.8, 7.0, 2.2)               # внутри комнаты r2 (стола)
OBLASTI_ZONA_PUSTO = ramka(20, 20, 22, 22)   # вне плана


def el(p, vid, ident, lv=0):
    return next(x for x in p['levels'][lv][vid] if x['id'] == ident)


def ids_vne(baza, otchet):
    """id базы, которых нет ни в зоне, ни среди связанных (по этажам и видам)."""
    zona, sv = otchet['zona'], otchet['svyazannye']
    out = {}
    for lv in baza['levels']:
        for vid in C.VIDY:
            out[(lv['id'], vid)] = [x['id'] for x in lv.get(vid) or []
                                    if x['id'] not in zona.get(lv['id'], {}).get(vid, []) and x['id'] not in sv.get(lv['id'], {}).get(vid, [])]
    return out


def vne_ravno_baze(baza, itog, otchet):
    """Независимая сверка: каждый элемент базы вне зоны есть в итоге и равен по тексту JSON; порядок их тот же; общие поля плана и этажей те же."""
    for k in C.GLOBALNYE:
        assert itog.get(k) == baza.get(k), k
    assert [lv['id'] for lv in itog['levels']] == [lv['id'] for lv in baza['levels']]
    for lb, li in zip(baza['levels'], itog['levels']):
        for k in set(lb) - set(C.VIDY):
            assert li.get(k) == lb[k], k
    for (lid, vid), ids in ids_vne(baza, otchet).items():
        lb = next(lv for lv in baza['levels'] if lv['id'] == lid)
        li = next(lv for lv in itog['levels'] if lv['id'] == lid)
        db = {x['id']: x for x in lb.get(vid) or []}
        di = {x['id']: x for x in li.get(vid) or []}
        for i in ids:
            assert i in di, (vid, i, 'пропал вне зоны')
            assert json.dumps(di[i], sort_keys=True, ensure_ascii=False) == json.dumps(db[i], sort_keys=True, ensure_ascii=False), (vid, i)
        assert [x['id'] for x in li.get(vid) or [] if x['id'] in set(ids)] == ids, (vid, 'порядок')


def slit(b, a, oblasti, **kw):
    kw.setdefault('mebel_iz_bazy', False)             # старые 101 тест — про прежнее поведение (мебель по ответу); новые — mebel_iz_bazy по умолчанию
    return S.slit(b, a, oblasti, kw.pop('lim', None), **kw)


def vo(b, oblasti, **kw):
    kw.setdefault('mebel_iz_bazy', False)
    return S.v_oblasti_ploskij(b, oblasti, **kw)


# ── основное: ответ без правок, зона, замыкание ─────────────────────────────────────────────────────────────

def test_otvet_raven_baze_itog_raven_baze_i_nichego_ne_prinyato():
    b = plan()
    itog, o = slit(b, copy.deepcopy(b), [FW])
    assert itog == b and o['hash_vne_ok'] is True and o['prinyato'] == 0 and o['otbrosheno_vne'] == 0 and o['prizhato'] == 0


def test_zona_zamykaetsya_stena_tyanet_proyomy_i_komnatu_komnata_mebel():
    b = plan()
    ids = vo(b, [FW])
    assert set(ids) == {'top1', 'win1', 'win1b', 'r1', 'f1'}         # окно далеко от рамки, но стоит на задетой стене; кровать — в задетой комнате
    _, o = slit(b, copy.deepcopy(b), [FW])
    assert o['v_oblasti'] == ids and o['zona'] == {'L0': {'walls': ['top1'], 'openings': ['win1', 'win1b'], 'rooms': ['r1'], 'furniture': ['f1']}}
    assert 'win3' not in ids and 'top2' not in ids and 'f2' not in ids


def test_ramka_vnutri_komnaty_trogaet_komnatu_i_mebel_a_ne_steny():
    assert set(vo(plan(), [FK])) == {'r2', 'f2'}


def test_ramka_vne_plana_zona_pusta_a_otvet_ignoriruetsya():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'rooms', 'r2')['name'] = 'Чулан'
    el(a, 'walls', 'mid1')['from'] = [4.0, 0.5]
    itog, o = slit(b, a, [OBLASTI_ZONA_PUSTO])
    assert itog == b and o['v_oblasti'] == [] and o['otbrosheno_vne'] == 2 and o['hash_vne_ok']


def test_pravka_vnutri_ramki_prinimaetsya_a_vne_net():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'furniture', 'f1')['type'] = 'диван'                 # в зоне
    el(a, 'furniture', 'f2')['type'] = 'шкаф'                  # вне зоны
    el(a, 'rooms', 'r3')['name'] = 'Гостиная'                  # вне зоны
    itog, o = slit(b, a, [FA])
    assert el(itog, 'furniture', 'f1')['type'] == 'диван'
    assert el(itog, 'furniture', 'f2') == el(b, 'furniture', 'f2') and el(itog, 'rooms', 'r3') == el(b, 'rooms', 'r3')
    assert o['otbrosheno_vne'] == 2 and o['izmeneno'] == 1 and o['prinyato'] == 1 and o['hash_vne_ok']
    vne_ravno_baze(b, itog, o)


def test_obshchie_polya_plana_i_etazha_vsegda_iz_bazy_a_meta_iz_otveta():
    b = plan()
    a = copy.deepcopy(b)
    a['image_px'] = [1, 1]
    a['sheet_view'] = 'perspective'
    a['levels'][0]['height'] = 9.9
    a['meta'] = {'notes': 'доработка: переставил кровать'}
    itog, o = slit(b, a, [FA])
    assert itog['image_px'] == b['image_px'] and itog['sheet_view'] == 'flat' and itog['levels'][0]['height'] == 2.7
    assert itog['meta'] == {'notes': 'доработка: переставил кровать'} and o['otbrosheno_vne'] == 3 and o['hash_vne_ok']


def test_itog_ne_aliasit_bazu_i_otvet():
    b = plan()
    a = copy.deepcopy(b)
    itog, _ = slit(b, a, [FA])
    itog['levels'][0]['walls'][0]['from'][0] = 99
    assert b == plan() and a == b


# ── враждебные ответы ───────────────────────────────────────────────────────────────────────────────────────

def test_vrazhdebnyj_otvet_menyaet_vse_vne_zony_ostayotsya_baza():
    b = plan()
    a = copy.deepcopy(b)
    for w in a['levels'][0]['walls']:
        w['to'] = [w['to'][0] + 0.2, w['to'][1] + 0.2]
    for r in a['levels'][0]['rooms']:
        r['name'] = 'X'
    a['levels'][0]['furniture'] = []
    a['levels'][0]['openings'] = a['levels'][0]['openings'][:1]
    try:
        itog, o = slit(b, a, [FA])
    except S.Otkaz:
        return                                                 # допустимо: итог не прошёл проверки — версии нет
    assert o['hash_vne_ok'] is True
    vne_ravno_baze(b, itog, o)
    assert o['otbrosheno_vne'] > 0


def test_chuzhoj_id_novyj_element_v_ramke_pod_id_vneshnego_poluchaet_svezhij():
    b = plan()
    a = copy.deepcopy(b)
    a['levels'][0]['walls'] = [w for w in a['levels'][0]['walls'] if w['id'] != 'right']
    a['levels'][0]['walls'].append(stena('right', [1.5, 0.6], [2.5, 0.6]))        # id внешней стены дан новой стене в рамке
    itog, o = slit(b, a, [FA])
    assert el(itog, 'walls', 'right') == el(b, 'walls', 'right')
    assert el(itog, 'walls', 'right_n1')['from'] == [1.5, 0.6]
    assert o['id_pereimenovany'] == [{'uroven': 'L0', 'vid': 'walls', 'bylo': 'right', 'stalo': 'right_n1'}] and o['hash_vne_ok']
    vne_ravno_baze(b, itog, o)


def test_novyj_id_vne_ramki_otbroshen_i_nazvan_a_v_ramke_prinyat():
    b = plan()
    a = copy.deepcopy(b)
    a['levels'][0]['walls'] += [stena('zz', [9, 1], [10, 1]), stena('nov', [1.6, 0.5], [2.4, 0.5])]
    a['levels'][0]['furniture'].append({'id': 'f9', 'type': 'стул', 'room': 'r3', 'center': [11, 2], 'size': [0.5, 0.5]})
    itog, o = slit(b, a, [FA])
    assert {w['id'] for w in itog['levels'][0]['walls']} == {w['id'] for w in b['levels'][0]['walls']} | {'nov'}
    assert [x['id'] for x in itog['levels'][0]['furniture']] == ['f1', 'f2', 'f3']
    assert sorted(x['id'] for x in o['novye_id_otbrosheny']) == ['f9', 'zz'] and o['dobavleno'] == 1 and o['hash_vne_ok']


def test_razrezannaya_stena_i_proyom_vne_ramki_perevyazan_po_metram():
    b = plan()
    a = copy.deepcopy(b)
    w = el(a, 'walls', 'top1')
    w['to'] = [2.0, 0.0]                                                         # top1 стала короче, вторая половина — новый id вне рамки
    a['levels'][0]['walls'].append(stena('top1b', [2, 0], [4, 0]))
    el(a, 'openings', 'win1b')['offset'] = 3.0                                    # модель оставила его мимо стены (offset за её концом)
    itog, o = slit(b, a, [FW])
    kb = C._os_proema(el(b, 'openings', 'win1b'), {x['id']: x for x in b['levels'][0]['walls']})
    ki = C._os_proema(el(itog, 'openings', 'win1b'), {x['id']: x for x in itog['levels'][0]['walls']})
    assert all(math.dist(p, q) < 1e-6 for p, q in zip(sorted(kb), sorted(ki)))                    # то же место в метрах
    assert el(itog, 'openings', 'win1b')['wall'] == 'top1b' and el(itog, 'openings', 'win1b')['offset'] == 1.0
    assert 'top1b' in [x['id'] for x in itog['levels'][0]['walls']]               # отколотый кусок стены зоны принят, хоть и вне рамки
    assert o['proemy_perevyazany'][0]['id'] == 'win1b' and o['hash_vne_ok']
    vne_ravno_baze(b, itog, o)


def test_perevyornutaya_stena_proyom_vne_ramki_na_tom_zhe_meste():
    b = plan()
    a = copy.deepcopy(b)
    w = el(a, 'walls', 'top1')
    w['from'], w['to'] = w['to'], w['from']                                       # from ↔ to: offset проёмов теперь от другого конца
    itog, o = slit(b, a, [FW])
    kb = C._os_proema(el(b, 'openings', 'win1b'), {x['id']: x for x in b['levels'][0]['walls']})
    ki = C._os_proema(el(itog, 'openings', 'win1b'), {x['id']: x for x in itog['levels'][0]['walls']})
    assert all(math.dist(p, q) < 1e-6 for p, q in zip(sorted(kb), sorted(ki)))
    assert el(itog, 'openings', 'win1b')['offset'] == 0.2 and o['hash_vne_ok']


def test_proyom_vne_ramki_kotoryj_model_udalila_vozvrashchaetsya():
    b = plan()
    a = copy.deepcopy(b)
    a['levels'][0]['openings'] = [x for x in a['levels'][0]['openings'] if x['id'] != 'win1b']
    itog, o = slit(b, a, [FW])
    assert el(itog, 'openings', 'win1b') == el(b, 'openings', 'win1b') and o['udaleno'] == 0 and o['hash_vne_ok']
    assert [x['id'] for x in itog['levels'][0]['openings']] == [x['id'] for x in b['levels'][0]['openings']]     # на прежнем месте списка


def test_net_steny_pod_proyomom_vne_ramki_otkaz():
    b = plan()
    a = copy.deepcopy(b)
    a['levels'][0]['walls'] = [w for w in a['levels'][0]['walls'] if w['id'] != 'top1']                  # модель стену убрала (и окно в рамке тоже)
    a['levels'][0]['openings'] = [o for o in a['levels'][0]['openings'] if o['wall'] != 'top1']
    with pytest.raises(S.Otkaz) as e:
        slit(b, a, [FW])
    assert 'win1b' in e.value.prichina


def test_stena_s_zakreplyonnymi_koncami_ne_uezzhaet_a_proyom_ostayotsya():
    b = plan()
    a = copy.deepcopy(b)
    w = el(a, 'walls', 'top1')
    w['from'], w['to'] = [0.0, 0.6], [4.0, 0.6]                                    # стену увели на 60 см внутрь комнаты; концы — узлы с left и mid1 вне зоны
    itog, o = slit(b, a, [FW])
    assert el(itog, 'walls', 'top1')['from'] == [0, 0] and el(itog, 'walls', 'top1')['to'] == [4, 0]
    assert el(itog, 'openings', 'win1b') == el(b, 'openings', 'win1b') and o['prizhato'] == 2 and o['hash_vne_ok']


def test_element_vynesen_iz_zony_stoit_po_otvetu_a_vne_zony_baza():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'furniture', 'f1')['center'] = [10.0, 1.5]                               # кровать из зоны унесена в зал
    itog, o = slit(b, a, [FA])
    assert el(itog, 'furniture', 'f1')['center'] == [10.0, 1.5]
    assert el(itog, 'furniture', 'f3') == el(b, 'furniture', 'f3') and o['hash_vne_ok']
    vne_ravno_baze(b, itog, o)


@pytest.mark.parametrize('otvet', ['', '{"levels": [{"id": "L0", "walls": [', '{}', '[]', 'не json', '{"foo": 1}', None])
def test_pustoj_obrezannyj_i_chuzhoj_otvet_otkaz(otvet):
    with pytest.raises(S.Otkaz):
        slit(plan(), otvet, [FA])


def test_otvet_drugoj_skhemy_i_bez_etazha_otkaz():
    b = plan()
    a = copy.deepcopy(b)
    a['levels'][0]['rooms'] = []
    with pytest.raises(S.Otkaz):
        slit(b, a, [FA])
    a = copy.deepcopy(b)
    a['levels'][0]['walls'][0]['id'] = 'top2'                                      # повторяющийся id
    with pytest.raises(S.Otkaz):
        slit(b, a, [FA])
    a = copy.deepcopy(b)
    a['levels'][0]['id'] = 'L9'
    with pytest.raises(S.Otkaz) as e:
        slit(b, a, [FA])
    assert 'L0' in e.value.prichina


def test_otvet_strokoj_s_obolochkoj_razbiraetsya():
    b = plan()
    itog, o = slit(b, '```json\n' + json.dumps(b, ensure_ascii=False) + '\n```', [FA])
    assert itog == b


@pytest.mark.parametrize('ob', [[], None, [{'n': 1}], [ramka(1, 1, 1, 2)], [ramka(1, 1, 2, 1)], [ramka(0, 0, float('nan'), 2)], [ramka(1, 1, 2, 2, uroven='L7')], ['x']])
def test_plokhie_ramki_otkaz(ob):
    b = plan()
    with pytest.raises(S.Otkaz):
        S.slit(b, copy.deepcopy(b), ob)


def test_baza_ne_prohodit_proverku_otkaz():
    b = plan()
    b['levels'][0]['walls'] = []
    with pytest.raises(S.Otkaz):
        S.slit(b, plan(), [FA])


# ── прижатие, узлы ──────────────────────────────────────────────────────────────────────────────────────────

def _sdvig_konca(dx, lim=None):
    b = plan()
    a = copy.deepcopy(b)
    w = el(a, 'walls', 'sh')
    w['to'] = [w['to'][0] + dx, w['to'][1]]                                        # свободный конец перегородки, вне рамки
    w['px_to'] = [w['px_to'][0] + 3, w['px_to'][1]]
    return b, slit(b, a, [FA], lim=lim)


def test_prizhatie_menshe_N_baza_bajt_v_bajt():
    b, (itog, o) = _sdvig_konca(0.01)
    assert el(itog, 'walls', 'sh') == el(b, 'walls', 'sh') and o['prizhato'] == 1 and o['hash_vne_ok']        # и px_to — как в базе
    assert json.dumps(el(itog, 'walls', 'sh'), sort_keys=True) == json.dumps(el(b, 'walls', 'sh'), sort_keys=True)


def test_prizhatie_rovno_N_tozhe_baza_a_bolshe_N_otvet():
    N = S.zagruzit_lim()['prizhat_sm'] / 100.0
    b, (itog, o) = _sdvig_konca(N)
    assert el(itog, 'walls', 'sh')['to'] == el(b, 'walls', 'sh')['to'] and o['prizhato'] == 1
    b, (itog, o) = _sdvig_konca(N + 0.05)
    assert el(itog, 'walls', 'sh')['to'][0] == pytest.approx(2.0 + N + 0.05) and o['prizhato'] == 0 and o['hash_vne_ok']


def test_bolshe_N_pri_rezhime_baza_vne_ramki_vozvrashchaetsya_v_bazu():
    b, (itog, o) = _sdvig_konca(0.3, lim={'vne_bolshe_N': 'baza'})
    assert el(itog, 'walls', 'sh')['to'] == [2, 2.6] and o['prizhato'] == 1


def test_tochka_v_ramke_ne_prizhimaetsya():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'walls', 'sh')['from'] = [2.0, 0.41]                                     # конец стены ВНУТРИ рамки FA (y 0,2…1,0) — правка человека
    itog, o = slit(b, a, [FA])
    assert el(itog, 'walls', 'sh')['from'] == [2.0, 0.41] and o['prizhato'] == 0


def test_uzel_s_nepodvizhnoj_stenoj_derzhitsya_dazhe_pri_bolshom_sdvige():
    b = plan()
    b['levels'][0]['walls'].append(stena('sh2', [2, 2.6], [3.5, 2.6], thickness=0.1))        # вне рамки FA, общий конец с sh
    a = copy.deepcopy(b)
    el(a, 'walls', 'sh')['to'] = [2.0, 2.2]
    itog, o = slit(b, a, [FA])
    assert el(itog, 'walls', 'sh')['to'] == [2, 2.6] and o['hash_vne_ok']


def test_komnata_zadetaya_lish_kraem_imya_iz_bazy():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'rooms', 'r1')['name'] = 'Кабинет'
    r = ramka(3.5, 1.0, 4.5, 2.0)                                                  # центр r1 (2; 1,5) вне рамки; рамка режет r1, mid1 и r2
    itog, o = slit(b, a, [r])
    assert el(itog, 'rooms', 'r1')['name'] == 'Спальня' and o['hotela_pomenyat'] and 'Кабинет' in o['hotela_pomenyat'][0]['chto']
    assert not hasattr(S, 'nazvano') and 'nazvano' not in S.slit.__code__.co_varnames[:S.slit.__code__.co_argcount]       # параметр удалён (К11)
    a2 = copy.deepcopy(b)
    el(a2, 'rooms', 'r2')['name'] = 'Столовая'
    itog, o = slit(b, a2, [ramka(5.0, 0.8, 7.0, 2.2)])                             # центр r2 в рамке — имя меняется без «названо»
    assert el(itog, 'rooms', 'r2')['name'] == 'Столовая'


# ── несколько рамок, весь план, этажи ───────────────────────────────────────────────────────────────────────

def test_dve_peresekayushchiesya_ramki_zona_ob_edinyonnaya_bez_povtorov():
    b = plan()
    a = ramka(0.5, -0.5, 1.5, 0.5, n=1)
    c = ramka(1.0, -0.5, 2.5, 1.0, n=2)
    ids = vo(b, [a, c])
    assert len(ids) == len(set(ids)) and set(ids) == set(vo(b, [a])) | set(vo(b, [c]))
    itog, o = slit(b, copy.deepcopy(b), [a, c])
    assert itog == b


def test_dve_ramki_na_raznyh_mestah_zona_obeih_a_serednina_baza():
    b = plan()
    ids = vo(b, [FA, ramka(10.5, 0.8, 11.5, 2.2, n=2)])
    assert {'r1', 'f1', 'sh', 'r3', 'f3'} <= set(ids) and not {'r2', 'f2'} & set(ids)


def test_ves_plan_zona_vsyo_otvet_prinimaetsya_prizhatie_ne_meshaet():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'walls', 'sh')['to'] = [2.0, 2.61]                                       # 1 см: при рамке прижали бы, при «весь план» — нет рамки «вне»
    el(a, 'rooms', 'r3')['name'] = 'Зал'
    el(a, 'rooms', 'r2')['name'] = 'Столовая'
    a['image_px'] = [5, 5]
    itog, o = slit(b, a, [{'n': 1, 'uroven': None, 'oblast_m': 'ves_plan'}])
    assert el(itog, 'walls', 'sh')['to'] == [2.0, 2.61] and el(itog, 'rooms', 'r2')['name'] == 'Столовая'
    assert itog['image_px'] == b['image_px'] and o['prizhato'] == 0 and len(o['v_oblasti']) == len(set(o['v_oblasti']))
    assert set(o['v_oblasti']) >= {'top1', 'r1', 'f3', 'win3', 'd2'} and o['hash_vne_ok'] and o['chislo_vne'] == 0


def test_ves_plan_vmeste_s_ramkoj_eto_ves_plan():
    assert set(vo(plan(), [FA, {'n': 2, 'oblast_m': 'ves_plan'}])) >= {'top3', 'f3'}


def test_ramka_perevernuta_i_spiskom_prinimaetsya():
    b = plan()
    assert set(vo(b, [{'n': 1, 'oblast_m': [2.5, 1.0, 1.5, 0.2]}])) == set(vo(b, [FA]))


def test_dva_etazha_ramka_na_odnom_drugoj_ne_trogaem():
    b = plan()
    l1 = copy.deepcopy(b['levels'][0])
    l1['id'] = 'L1'
    b['levels'].append(l1)
    a = copy.deepcopy(b)
    for lv in a['levels']:
        el(a, 'furniture', 'f1', 0 if lv['id'] == 'L0' else 1)['type'] = 'диван'
        el(a, 'rooms', 'r3', 0 if lv['id'] == 'L0' else 1)['name'] = 'Гостиная'
    itog, o = slit(b, a, [ramka(1.5, 0.2, 2.5, 1.0, uroven='L1')])
    assert el(itog, 'furniture', 'f1', 1)['type'] == 'диван' and el(itog, 'furniture', 'f1', 0) == el(b, 'furniture', 'f1', 0)
    assert el(itog, 'rooms', 'r3', 1)['name'] == 'Зал' and el(itog, 'rooms', 'r3', 0)['name'] == 'Зал' and o['hash_vne_ok']
    assert vo(b, [ramka(1.5, 0.2, 2.5, 1.0, uroven='L1')]) == vo(b, [ramka(1.5, 0.2, 2.5, 1.0, uroven='L0')])      # id те же, зона в L1
    vne_ravno_baze(b, itog, o)


def test_novyj_etazh_otvet_otbroshen_a_nuzhnogo_etazha_net_otkaz():
    b = plan()
    a = copy.deepcopy(b)
    a['levels'].append(copy.deepcopy(a['levels'][0]))
    a['levels'][1]['id'] = 'L9'
    itog, o = slit(b, a, [FA])
    assert [lv['id'] for lv in itog['levels']] == ['L0'] and o['otbrosheno_vne'] == 1


def test_lim_beretsya_iz_json_i_ne_podmenyaetsya_molchalivo(tmp_path):
    lim = S.zagruzit_lim()
    assert lim['prizhat_sm'] > 0 and lim['vne_bolshe_N'] in ('otvet', 'baza')
    p = tmp_path / 'r.json'
    p.write_text('{"prizhat_sm": 2}', encoding='utf-8')
    with pytest.raises(S.Otkaz):
        S.zagruzit_lim(str(p))
    with pytest.raises(S.Otkaz):
        S.zagruzit_lim(str(tmp_path / 'net.json'))
    with pytest.raises(S.Otkaz):
        slit(plan(), plan(), [FA], lim={'prizhat_sm': -1})


# ── свойство на 3 реальных планах × 20 случайных рамок ──────────────────────────────────────────────────────

def rnd_ramka(rng, b):
    xs = [p[0] for r in b['levels'][0]['rooms'] for p in r['polygon']]
    ys = [p[1] for r in b['levels'][0]['rooms'] for p in r['polygon']]
    x1, y1 = rng.uniform(min(xs) - 1, max(xs)), rng.uniform(min(ys) - 1, max(ys))
    return ramka(x1, y1, x1 + rng.uniform(0.3, 3.5), y1 + rng.uniform(0.3, 3.5))


def huligan(b, rng):
    """Ответ «модели»: правит всё подряд, кое-где шумит на 1 см, переименовывает, удаляет, добавляет элементы, отдаёт чужие id."""
    a = copy.deepcopy(b)
    lv = a['levels'][0]

    def sdvig(p, s):
        p[0] += rng.uniform(-s, s)
        p[1] += rng.uniform(-s, s)
    for w in lv['walls']:
        r = rng.random()
        if r < 0.25:
            sdvig(w['from'], 0.6)
        elif r < 0.5:
            sdvig(w['to'], 0.6)
        elif r < 0.7:
            sdvig(w['from'], 0.01)
            sdvig(w['to'], 0.01)
        elif r < 0.75:
            w['from'], w['to'] = w['to'], w['from']
    for o in lv['openings']:
        if rng.random() < 0.3:
            o['offset'] = max(0.0, o['offset'] + rng.uniform(-0.5, 0.5))
    for rm in lv['rooms']:
        r = rng.random()
        if r < 0.2:
            rm['name'] = 'Х%d' % rng.randint(0, 9)
        elif r < 0.5:
            for p in rm['polygon']:
                sdvig(p, 0.4)
    for f in lv['furniture']:
        if rng.random() < 0.4:
            sdvig(f['center'], 1.0)
    for vid in ('walls', 'openings', 'furniture'):
        if len(lv[vid]) > 3 and rng.random() < 0.5:
            del lv[vid][rng.randrange(len(lv[vid]))]
    if rng.random() < 0.7:
        x, y = rng.uniform(0, 8), rng.uniform(0, 8)
        lv['walls'].append(stena('new%d' % rng.randint(0, 99), [x, y], [x + 1, y]))
    if rng.random() < 0.4 and len(lv['walls']) > 3:                                # чужой id: новая стена под id чужой
        lv['walls'][rng.randrange(len(lv['walls']))]['id'] = lv['walls'][0]['id'] + 'x'
    if rng.random() < 0.3:
        a['image_px'] = [1, 1]
    return a


@pytest.mark.parametrize('fajl', PLANY)
def test_svojstvo_vne_zony_ravno_baze_na_realnom_plane_20_ramok(fajl):
    b = json.loads((FIX / fajl).read_text(encoding='utf-8'))
    rng = random.Random(fajl)
    uspeh = 0
    for k in range(20):
        ob = [rnd_ramka(rng, b)] + ([rnd_ramka(rng, b)] if k % 4 == 0 else [])
        for popytka in range(3):
            a = huligan(b, rng)
            try:
                itog, o = slit(b, a, ob)
            except S.Otkaz:
                continue
            uspeh += 1
            assert o['hash_vne_ok'] is True
            C.validate_plan(itog, 1_000_000)
            vne_ravno_baze(b, itog, o)
            # независимый проверяльщик этажей: то, что изменилось ЦЕЛИКОМ вне рамки, обязано лежать в замкнутой зоне (рамка → замыкание), а не на «свободном» месте
            for r in ob:
                for e in C.vne_ramki(b, itog, r['oblast_m'])['elementy']:
                    if e['chto'] in ('изменён', 'пропал'):
                        svyaz = [i for z in o['svyazannye'].values() for ids in z.values() for i in ids]
                        assert e['id'] in o['v_oblasti'] or e['id'] in svyaz or e['vid'] == 'plan', (e, o['v_oblasti'])
            assert len(o['v_oblasti']) <= sum(len(b['levels'][0][v]) for v in C.VIDY)
    assert uspeh >= 12, 'свойство не проверялось: ответов, дошедших до итога, слишком мало (%d из 60)' % uspeh


@pytest.mark.parametrize('fajl', PLANY)
def test_svojstvo_chistyj_otvet_dayot_bazu_a_ves_plan_beret_otvet(fajl):
    b = json.loads((FIX / fajl).read_text(encoding='utf-8'))
    rng = random.Random(fajl + 'x')
    for _ in range(20):
        itog, o = slit(b, copy.deepcopy(b), [rnd_ramka(rng, b)])
        assert itog == b and o['hash_vne_ok'] and o['prinyato'] == 0
    a = copy.deepcopy(b)
    a['levels'][0]['rooms'][0]['name'] = 'Новая'
    itog, o = slit(b, a, [{'n': 1, 'uroven': None, 'oblast_m': 'ves_plan'}])
    assert itog['levels'][0]['rooms'][0]['name'] == 'Новая' and o['hash_vne_ok']


def test_v_oblasti_rovno_otchetu_na_realnyh_planah():
    rng = random.Random(7)
    for fajl in PLANY:
        b = json.loads((FIX / fajl).read_text(encoding='utf-8'))
        for _ in range(10):
            ob = [rnd_ramka(rng, b)]
            assert vo(b, ob) == slit(b, copy.deepcopy(b), ob)[1]['v_oblasti']


def sl(b, a, oblasti, **kw):
    return S.slit(b, a, oblasti, kw.pop('lim', None), **kw)


# ══ К11 (Z44, промпт v3): связанные 1-го порядка, узлы, заморозка, мебель из базы, «план не уехал» ═══════════════════════

def svyaz_ids(o):
    return {i for z in o['svyazannye'].values() for ids in z.values() for i in ids}


def sdvinut_top1(a, dy, sosedi=True):
    """Ответ «модель сдвинула стену top1 на dy и потянула за ней соседей по узлам»: left, mid1, top2 и комнаты r1, r2."""
    w = el(a, 'walls', 'top1')
    w['from'], w['to'] = [0.0, dy], [4.0, dy]
    if sosedi:
        el(a, 'walls', 'left')['from'] = [0.0, dy]
        el(a, 'walls', 'mid1')['from'] = [4.0, dy]
        el(a, 'walls', 'top2')['from'] = [4.0, dy]
        el(a, 'rooms', 'r1')['polygon'] = [[0, dy], [4, dy], [4, 3], [0, 3]]
        el(a, 'rooms', 'r2')['polygon'][0] = [4.0, dy]
    return a


def plan_s_tee():
    b = plan()
    b['levels'][0]['walls'].append(stena('tee', [2.0, 0.0], [2.0, 2.0], thickness=0.1))          # Т-стык: начало на теле top1
    return b


def test_v_oblasti_dva_spiska_razreshennye_i_svyazannye_bez_mebeli():
    b = plan()
    r = S.v_oblasti(b, [FW])
    assert set(r) == {'razreshennye', 'svyazannye'}
    assert r['razreshennye'] == ['top1', 'win1', 'win1b', 'r1']                    # мебель f1 не в зоне: она из базы
    assert set(r['svyazannye']) == {'top2', 'left', 'mid1', 'd1', 'r2'}            # стены/комната с концом в узле на top1 и проём связанной mid1
    assert not set(r['razreshennye']) & set(r['svyazannye'])
    assert S.v_oblasti(b, [FW], mebel_iz_bazy=False)['razreshennye'] == ['top1', 'win1', 'win1b', 'r1', 'f1']


def test_v_oblasti_ploskij_prezhnij_vid_spisok_zony():
    b = plan()
    assert S.v_oblasti_ploskij(b, [FW]) == S.v_oblasti(b, [FW])['razreshennye']
    assert S.v_oblasti_ploskij(b, [FW], mebel_iz_bazy=False) == ['top1', 'win1', 'win1b', 'r1', 'f1']


def test_v_oblasti_ves_plan_svyazannyh_net():
    r = S.v_oblasti(plan(), [{'n': 1, 'oblast_m': 'ves_plan'}])
    assert r['svyazannye'] == [] and 'top3' in r['razreshennye'] and 'f3' not in r['razreshennye']


def test_uzel_sleduet_za_stenoj_zony_svyazannye_prinyaty_i_proyom_perevyazan():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    itog, o = sl(b, a, [FW], mebel_iz_bazy=True)
    assert el(itog, 'walls', 'top1')['from'] == [0.0, 0.2] and el(itog, 'walls', 'top1')['to'] == [4.0, 0.2]
    assert el(itog, 'walls', 'left')['from'] == [0.0, 0.2] and el(itog, 'walls', 'left')['to'] == [0, 3]
    assert el(itog, 'walls', 'mid1')['from'] == [4.0, 0.2] and el(itog, 'walls', 'top2')['from'] == [4.0, 0.2]
    assert el(itog, 'rooms', 'r2')['polygon'] == [[4.0, 0.2], [8, 0], [8, 3], [4, 3]]            # остальные вершины связанной комнаты — из базы
    assert {x['id'] for x in o['svyazannye_izmeneno']} == {'left', 'mid1', 'top2', 'r2', 'd1'}
    assert o['hash_vne_ok'] and svyaz_ids(o) == {'left', 'mid1', 'top2', 'd1', 'r2'}
    assert o['sistemnyj_sdvig']['mediana_sm'] == 0.0
    d1 = el(itog, 'openings', 'd1')                                                                # проём связанной mid1: то же место в метрах, offset от нового начала
    assert d1['wall'] == 'mid1' and abs(d1['offset'] - 0.8) < 1e-9 and 'd1' in [x['id'] for x in o['proemy_perevyazany']]
    vne_ravno_baze(b, itog, o)


def test_uzel_ne_sleduet_stena_zony_na_meste_svyazannaya_ne_uezzhaet():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'walls', 'left')['from'] = [0.0, 0.2]                                    # модель дёрнула связанную стену, а top1 не трогала
    el(a, 'rooms', 'r2')['polygon'][0] = [4.0, 0.2]
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'left') == el(b, 'walls', 'left') and el(itog, 'rooms', 'r2') == el(b, 'rooms', 'r2')
    assert o['svyazannye_izmeneno'] == [] and o['otbrosheno_vne'] >= 2 and o['hash_vne_ok']


def test_svyazannaya_stena_prinimaet_tolko_tochki_polya_ostalnoe_iz_bazy():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    el(a, 'walls', 'left')['thickness'] = 0.9
    el(a, 'walls', 'left')['to'] = [0.0, 2.7]                                      # дальний конец — не узел
    itog, o = sl(b, a, [FW])
    e = el(itog, 'walls', 'left')
    assert e['from'] == [0.0, 0.2] and e['to'] == [0, 3] and e['thickness'] == 0.2


def test_tochka_svyazannoj_ne_v_uzle_baza_dazhe_esli_ushla_malo():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    el(a, 'walls', 'top2')['to'] = [8.0, 0.1]
    el(a, 'rooms', 'r2')['polygon'][1] = [8.0, 0.1]
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'top2')['to'] == [8, 0] and el(itog, 'rooms', 'r2')['polygon'][1] == [8, 0]
    assert el(itog, 'walls', 'top2')['from'] == [4.0, 0.2]


def test_tochka_svyazannoj_v_uzle_no_ne_na_novom_konce_zony_baza():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    el(a, 'walls', 'mid1')['from'] = [4.0, 0.9]                                    # узел top1.to ушёл на 0,2, а связанная стена — на 0,9: не оно
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'mid1')['from'] == [4, 0]


def test_tee_t_styk_sleduet_za_telom_sdvinutoj_steny():
    b = plan_s_tee()
    a = sdvinut_top1(copy.deepcopy(b), 0.2, sosedi=False)
    el(a, 'walls', 'tee')['from'] = [2.0, 0.2]
    assert 'tee' in S.v_oblasti(b, [FW])['svyazannye']
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'tee')['from'] == [2.0, 0.2] and el(itog, 'walls', 'tee')['to'] == [2, 2]
    assert [x['id'] for x in o['svyazannye_izmeneno']] == ['tee']


def test_tee_skolzit_po_telu_dalshe_D_baza():
    b = plan_s_tee()
    a = sdvinut_top1(copy.deepcopy(b), 0.2, sosedi=False)
    el(a, 'walls', 'tee')['from'] = [2.4, 0.2]                                     # на новом теле, но на 40 см вдоль — дальше D (30 см)
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'tee')['from'] == [2, 0]
    el(a, 'walls', 'tee')['from'] = [2.25, 0.2]                                    # 25 см — в допуске
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'tee')['from'] == [2.25, 0.2]


def test_tee_ne_na_tele_a_v_storone_baza():
    b = plan_s_tee()
    a = sdvinut_top1(copy.deepcopy(b), 0.2, sosedi=False)
    el(a, 'walls', 'tee')['from'] = [2.0, 0.6]                                     # от нового тела 40 см вместо прежних 0
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'tee')['from'] == [2, 0]


def test_dva_svyazannyh_na_odnoj_stene_oba_sleduyut():
    b = plan_s_tee()
    b['levels'][0]['walls'].append(stena('tee2', [3.0, 0.0], [3.0, 1.5], thickness=0.1))
    a = sdvinut_top1(copy.deepcopy(b), 0.2, sosedi=False)
    el(a, 'walls', 'tee')['from'] = [2.0, 0.2]
    el(a, 'walls', 'tee2')['from'] = [3.0, 0.2]
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'tee')['from'] == [2.0, 0.2] and el(itog, 'walls', 'tee2')['from'] == [3.0, 0.2]
    assert {x['id'] for x in o['svyazannye_izmeneno']} == {'tee', 'tee2'}


def test_svyazannaya_komnata_tolko_uzlovye_vershiny():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    el(a, 'rooms', 'r2')['name'] = 'Чужая'
    el(a, 'rooms', 'r2')['polygon'][2] = [8.5, 3.0]
    itog, o = sl(b, a, [FW])
    r2 = el(itog, 'rooms', 'r2')
    assert r2['name'] == 'Кухня' and r2['polygon'] == [[4.0, 0.2], [8, 0], [8, 3], [4, 3]] and r2['area'] == 12.0


def test_uzel_ushyol_dalshe_D_vozvrashchaetsya_v_bazu_a_svyazannye_ne_ezdyat():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.4)
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'top1')['from'] == [0, 0] and el(itog, 'walls', 'top1')['to'] == [4, 0]
    assert el(itog, 'walls', 'left') == el(b, 'walls', 'left') and el(itog, 'walls', 'mid1') == el(b, 'walls', 'mid1')
    assert o['svyazannye_izmeneno'] == [] and o['uzly_svyaz'] == []
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    itog, o = sl(b, a, [FW], lim={'svyaz_D_sm': 10})                                 # число из правил, а не из кода: 20 см > 10 см
    assert el(itog, 'walls', 'top1')['from'] == [0, 0] and el(itog, 'walls', 'left') == el(b, 'walls', 'left')
    itog, o = sl(b, a, [FW], lim={'svyaz_D_sm': 20})                                 # ровно D — ещё в допуске
    assert el(itog, 'walls', 'top1')['from'] == [0.0, 0.2] and el(itog, 'walls', 'left')['from'] == [0.0, 0.2]


def test_uzly_svyaz_v_otchete_id_i_smeshenie():
    b = plan()
    itog, o = sl(b, sdvinut_top1(copy.deepcopy(b), 0.2), [FW])
    u = {(x['id'], x['tochka']): x for x in o['uzly_svyaz'] if x['vid'] == 'walls'}
    assert set(u) == {('top1', 'from'), ('top1', 'to')}
    assert all(abs(x['smeshenie_sm'] - 20.0) < 1e-6 and x['v_dopuske'] and x['uroven'] == 'L0' for x in u.values())
    assert u[('top1', 'from')]['bylo'] == [0, 0] and u[('top1', 'from')]['stalo'] == [0.0, 0.2]


def test_prochie_tochki_vne_ramki_po_prezhnemu_N_a_ne_D():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'walls', 'bot1')['from'] = [0.0, 3.2]                                    # конец чужой стены у связанной left, но bot1 — не зона; вне зоны — база
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'bot1') == el(b, 'walls', 'bot1') and o['uzly_svyaz'] == []
    a = copy.deepcopy(b)
    el(a, 'walls', 'sh')['to'] = [2.0, 2.3]                                        # стена зоны (ниже), свободный конец вне рамки: не узел, 30 см > N
    itog, o = sl(b, a, [FA], lim={'vne_bolshe_N': 'baza'})
    assert el(itog, 'walls', 'sh')['to'] == [2, 2.6] and o['uzly_svyaz'] == []


def test_rezhim_vne_bolshe_N_otvet_ne_menyaetsya():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'walls', 'sh')['to'] = [2.0, 2.3]
    itog, o = sl(b, a, [FA])                                                     # по умолчанию otvet: больше N — ответ
    assert el(itog, 'walls', 'sh')['to'] == [2.0, 2.3]


def test_zamorozhennaya_stena_zony_iz_bazy_popytka_v_otchete():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    itog, o = sl(b, a, [FW], zamorozheno=['top1'])
    assert el(itog, 'walls', 'top1') == el(b, 'walls', 'top1')
    assert {'uroven': 'L0', 'vid': 'walls', 'id': 'top1', 'chto': 'изменён'} in o['zamorozheno_popytki']
    assert el(itog, 'walls', 'left') == el(b, 'walls', 'left') and o['svyazannye_izmeneno'] == []      # связанные не за чем следовать


def test_zamorozhennaya_udalyonnaya_vozvrashchaetsya_a_ne_trogannaya_net_popytki():
    b = plan()
    a = copy.deepcopy(b)
    a['levels'][0]['walls'] = [w for w in a['levels'][0]['walls'] if w['id'] != 'top1']
    a['levels'][0]['openings'] = [x for x in a['levels'][0]['openings'] if x['wall'] != 'top1']
    itog, o = sl(b, a, [FW], zamorozheno=['top1'])
    assert el(itog, 'walls', 'top1') == el(b, 'walls', 'top1') and o['zamorozheno_popytki'][0]['chto'] == 'удалён' and o['udaleno'] == 1       # убрана только win1 (в рамке), не top1
    itog, o = sl(b, copy.deepcopy(b), [FW], zamorozheno=['top1'])
    assert o['zamorozheno_popytki'] == []


def test_zamorozhennaya_svyazannaya_stena_iz_bazy():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    itog, o = sl(b, a, [FW], zamorozheno=['left'])
    assert el(itog, 'walls', 'left') == el(b, 'walls', 'left')
    assert el(itog, 'walls', 'mid1')['from'] == [4.0, 0.2] and el(itog, 'walls', 'top1')['from'] == [0, 0]       # конец top1 у замороженной left — неподвижный узел
    assert [x['id'] for x in o['zamorozheno_popytki']] == ['left']


def test_koncy_zamorozhennoj_steny_nepodvizhnye_uzly():
    b = plan()
    fr = ramka(3.5, -0.5, 4.5, 0.5)                                                # зона: top1, top2, mid1
    a = copy.deepcopy(b)
    el(a, 'walls', 'top1')['to'] = [4.0, 0.2]
    el(a, 'walls', 'top2')['from'] = [4.0, 0.2]                                    # top2 заморожена: её from — узел, top1.to обязана остаться
    itog, o = sl(b, a, [fr], zamorozheno=['top2'])
    assert el(itog, 'walls', 'top2') == el(b, 'walls', 'top2') and el(itog, 'walls', 'top1')['to'] == [4, 0]
    itog, o = sl(b, a, [fr])
    assert el(itog, 'walls', 'top1')['to'] == [4.0, 0.2]


def test_mebel_iz_bazy_po_umolchaniyu_otvet_pro_mebel_ignoriruetsya():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'furniture', 'f1')['center'] = [2.0, 2.0]
    a['levels'][0]['furniture'] = [f for f in a['levels'][0]['furniture'] if f['id'] != 'f2']
    a['levels'][0]['furniture'].append({'id': 'f9', 'type': 'пуф', 'room': 'r1', 'center': [1.0, 1.0], 'size': [0.5, 0.5]})
    itog, o = sl(b, a, [FW], mebel_iz_bazy=True)
    assert itog['levels'][0]['furniture'] == b['levels'][0]['furniture']
    assert o['mebel_iz_bazy'] is True and o['otbrosheno_vne'] == 0 and o['novye_id_otbrosheny'] == [] and o['dobavleno'] == 0 and o['udaleno'] == 0
    assert o['zona']['L0'].get('furniture') is None and o['hash_vne_ok']
    assert S.slit.__defaults__[-1] is True                                          # по умолчанию — из базы


def test_mebel_iz_bazy_mebel_pri_sdvige_steny_ostayotsya_gde_byla():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    el(a, 'furniture', 'f1')['center'] = [3.0, 1.7]
    itog, o = S.slit(b, a, [FW])
    assert el(itog, 'furniture', 'f1') == el(b, 'furniture', 'f1')


def test_mebel_iz_bazy_False_staroe_povedenie_mebel_po_otvetu():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'furniture', 'f1')['center'] = [3.0, 1.7]
    itog, o = sl(b, a, [FW], mebel_iz_bazy=False)
    assert el(itog, 'furniture', 'f1')['center'] == [3.0, 1.7] and 'f1' in o['zona']['L0']['furniture']


def test_sistemnyj_sdvig_vsego_plana_otkaz():
    b = plan()
    a = copy.deepcopy(b)
    for w in a['levels'][0]['walls']:
        w['from'], w['to'] = [w['from'][0] + 0.1, w['from'][1]], [w['to'][0] + 0.1, w['to'][1]]
    for r in a['levels'][0]['rooms']:
        r['polygon'] = [[x + 0.1, y] for x, y in r['polygon']]
    with pytest.raises(S.Otkaz, match='сдвинула или перемасштабировала'):
        sl(b, a, [FW])


def test_sistemnyj_masshtab_102_procenta_otkaz_a_shum_1_sm_norma():
    b = plan()
    a = copy.deepcopy(b)
    for w in a['levels'][0]['walls']:
        mx, my = (w['from'][0] + w['to'][0]) / 2, (w['from'][1] + w['to'][1]) / 2
        w['from'] = [mx + (w['from'][0] - mx) * 1.02, my + (w['from'][1] - my) * 1.02]
        w['to'] = [mx + (w['to'][0] - mx) * 1.02, my + (w['to'][1] - my) * 1.02]
    with pytest.raises(S.Otkaz, match='перемасштабировала'):
        sl(b, a, [FW], lim={'sdvig_dopusk_sm': 100})                              # сдвиг разрешён широко: срабатывает именно масштаб
    a = copy.deepcopy(b)
    for w in a['levels'][0]['walls']:
        w['to'] = [w['to'][0] + 0.01, w['to'][1]]
    itog, o = sl(b, a, [FW])                                                      # 1 см шума — норма (меньше N, стены вне — из базы)
    assert o['sistemnyj_sdvig']['mediana_sm'] <= 1.0 and o['hash_vne_ok']


def test_sistemnyj_sdvig_zona_i_svyazannye_ne_v_schet():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.4)
    for w in a['levels'][0]['walls']:
        if w['id'] in ('top1', 'left', 'mid1', 'top2'):
            w['from'] = [w['from'][0], w['from'][1] + 0.4]
    c = S.proverka_sistemnogo_sdviga(b, a, {'L0': {'walls': {'top1', 'left', 'mid1', 'top2'}, 'rooms': {'r1', 'r2'}}})
    assert c['mediana_sm'] == 0.0 and c['otnoshenie_dlin'] == 1.0 and c['tochek'] > 0
    # сдвиг на 1 м одной стены вне зоны: медиана остаётся 0 — правка одной чужой стены план не «двигает» (отбросится слиянием)
    a2 = copy.deepcopy(b)
    el(a2, 'walls', 'bot3')['to'] = [12.0, 4.0]
    assert S.proverka_sistemnogo_sdviga(b, a2, {'L0': {}})['mediana_sm'] == 0.0


def test_chisla_k11_iz_json_i_net_chisla_otkaz(tmp_path):
    lim = S.zagruzit_lim()
    assert lim['svyaz_D_sm'] == 30 and lim['sdvig_dopusk_sm'] == 2 * lim['prizhat_sm'] and lim['masshtab_dopusk'] == 0.01
    rules = json.loads((TOOLS / 'rules' / 'dorabotka-sliyanie.json').read_text(encoding='utf-8'))
    for k in ('svyaz_D_sm', 'sdvig_dopusk_sm', 'masshtab_dopusk'):
        assert rules.get('_why_' + k), k
        r2 = {kk: v for kk, v in rules.items() if kk != k}
        p = tmp_path / ('bez-%s.json' % k)
        p.write_text(json.dumps(r2), encoding='utf-8')
        with pytest.raises(S.Otkaz):
            S.zagruzit_lim(str(p))


def test_nazvano_udalyon_iz_podpisi_slit():
    with pytest.raises(TypeError):
        S.slit(plan(), plan(), [FA], None, nazvano=['r1'])


def test_hash_vne_na_novom_ostatke_svyazannye_ne_v_hashe_a_chuzhoe_v_hashe():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    itog, o = sl(b, a, [FW])
    assert o['hash_vne_ok'] and o['chislo_vne'] == sum(len(b['levels'][0][v]) for v in C.VIDY) - len(o['v_oblasti']) - len(svyaz_ids(o))
    el(itog, 'walls', 'bot2')['to'] = [8.0, 3.5]                                    # испортили остаток — хеш бы это заметил
    assert S._hash_vne(itog, {'L0': {v: {x['id'] for x in b['levels'][0][v]} - set(o['zona']['L0'].get(v, [])) - set(o['svyazannye']['L0'].get(v, []))
                                     for v in C.VIDY}})[0] != o['hash_vne']


def test_svyazannaya_propala_iz_otveta_ostayotsya_iz_bazy():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    a['levels'][0]['walls'] = [w for w in a['levels'][0]['walls'] if w['id'] != 'left']
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'left') == el(b, 'walls', 'left') and o['hash_vne_ok']


def test_svyazannyj_proyom_ne_uezzhaet_so_steny_i_nezavisim_ot_otveta():
    b = plan()
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    el(a, 'openings', 'd1')['wall'] = 'mid2'                                        # модель «перекинула» проём связанной стены на другую
    el(a, 'openings', 'd1')['offset'] = 0.0
    itog, o = sl(b, a, [FW])
    assert el(itog, 'openings', 'd1')['wall'] == 'mid1' and el(itog, 'openings', 'd1')['width'] == 0.9


def test_svyazannyj_proyom_stena_ne_sdvinuta_proyom_kak_v_baze():
    b = plan()
    itog, o = sl(b, copy.deepcopy(b), [FW])
    assert el(itog, 'openings', 'd1') == el(b, 'openings', 'd1') and o['proemy_perevyazany'] == []


def test_svyazannyj_proyom_dalnij_perevyazan_na_novoe_nachalo():
    b = plan()
    b['levels'][0]['openings'].append({'id': 'dlong', 'wall': 'mid1', 'type': 'door', 'offset': 2.2, 'width': 0.8})
    a = sdvinut_top1(copy.deepcopy(b), 0.2)
    el(a, 'walls', 'mid1')['to'] = [4.0, 2.5]                                       # сама связанная стена укорочена по дальнему концу — это не узел, остаётся из базы
    itog, o = sl(b, a, [FW])
    assert el(itog, 'walls', 'mid1')['to'] == [4, 3] and abs(el(itog, 'openings', 'dlong')['offset'] - 2.0) < 1e-9


@pytest.mark.parametrize('fajl', PLANY)
def test_svojstvo_k11_svyazannye_tolko_tochki_mebel_iz_bazy_hash_ostatka(fajl):
    b = json.loads((FIX / fajl).read_text(encoding='utf-8'))
    rng = random.Random(fajl + 'k11')
    uspeh = 0
    for k in range(20):
        ob = [rnd_ramka(rng, b)]
        for popytka in range(3):
            a = huligan(b, rng)
            try:
                itog, o = sl(b, a, ob)
            except S.Otkaz:
                continue
            uspeh += 1
            assert o['hash_vne_ok'] is True and o['mebel_iz_bazy'] is True
            assert itog['levels'][0]['furniture'] == b['levels'][0]['furniture']                      # мебель итога = база
            sv = o['svyazannye'].get('L0', {})
            db = {x['id']: x for x in b['levels'][0]['walls']}
            for e in itog['levels'][0]['walls']:
                if e['id'] in sv.get('walls', []):
                    assert e['id'] in db
                    assert {kk for kk in set(e) | set(db[e['id']]) if e.get(kk) != db[e['id']].get(kk)} <= {'from', 'to', 'px_from', 'px_to'}, e['id']
            for e in itog['levels'][0]['rooms']:
                if e['id'] in sv.get('rooms', []):
                    r0 = next(x for x in b['levels'][0]['rooms'] if x['id'] == e['id'])
                    assert {kk for kk in set(e) | set(r0) if e.get(kk) != r0.get(kk)} <= {'polygon'} and len(e['polygon']) == len(r0['polygon'])
    assert uspeh >= 12, 'свойство не проверялось: ответов, дошедших до итога, слишком мало (%d из 60)' % uspeh
