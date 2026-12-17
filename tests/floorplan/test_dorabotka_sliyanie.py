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
    """id базы, которых нет в зоне (по этажам и видам)."""
    zona = otchet['zona']
    out = {}
    for lv in baza['levels']:
        for vid in C.VIDY:
            out[(lv['id'], vid)] = [x['id'] for x in lv.get(vid) or [] if x['id'] not in zona.get(lv['id'], {}).get(vid, [])]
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
    return S.slit(b, a, oblasti, kw.pop('lim', None), **kw)


# ── основное: ответ без правок, зона, замыкание ─────────────────────────────────────────────────────────────

def test_otvet_raven_baze_itog_raven_baze_i_nichego_ne_prinyato():
    b = plan()
    itog, o = slit(b, copy.deepcopy(b), [FW])
    assert itog == b and o['hash_vne_ok'] is True and o['prinyato'] == 0 and o['otbrosheno_vne'] == 0 and o['prizhato'] == 0


def test_zona_zamykaetsya_stena_tyanet_proyomy_i_komnatu_komnata_mebel():
    b = plan()
    ids = S.v_oblasti(b, [FW])
    assert set(ids) == {'top1', 'win1', 'win1b', 'r1', 'f1'}         # окно далеко от рамки, но стоит на задетой стене; кровать — в задетой комнате
    _, o = slit(b, copy.deepcopy(b), [FW])
    assert o['v_oblasti'] == ids and o['zona'] == {'L0': {'walls': ['top1'], 'openings': ['win1', 'win1b'], 'rooms': ['r1'], 'furniture': ['f1']}}
    assert 'win3' not in ids and 'top2' not in ids and 'f2' not in ids


def test_ramka_vnutri_komnaty_trogaet_komnatu_i_mebel_a_ne_steny():
    assert set(S.v_oblasti(plan(), [FK])) == {'r2', 'f2'}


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


def test_komnata_zadetaya_lish_kraem_imya_iz_bazy_pokuda_komentarij_ne_nazval():
    b = plan()
    a = copy.deepcopy(b)
    el(a, 'rooms', 'r1')['name'] = 'Кабинет'
    r = ramka(3.5, 1.0, 4.5, 2.0)                                                  # центр r1 (2; 1,5) вне рамки; рамка режет r1, mid1 и r2
    itog, o = slit(b, a, [r])
    assert el(itog, 'rooms', 'r1')['name'] == 'Спальня' and o['hotela_pomenyat'] and 'Кабинет' in o['hotela_pomenyat'][0]['chto']
    itog, o = slit(b, a, [r], nazvano=['r1'])
    assert el(itog, 'rooms', 'r1')['name'] == 'Кабинет' and not o['hotela_pomenyat']
    itog, o = slit(b, a, [r], nazvano=['Спальня'])
    assert el(itog, 'rooms', 'r1')['name'] == 'Кабинет'
    a2 = copy.deepcopy(b)
    el(a2, 'rooms', 'r2')['name'] = 'Столовая'
    itog, o = slit(b, a2, [ramka(5.0, 0.8, 7.0, 2.2)])                             # центр r2 в рамке — имя меняется без «названо»
    assert el(itog, 'rooms', 'r2')['name'] == 'Столовая'


# ── несколько рамок, весь план, этажи ───────────────────────────────────────────────────────────────────────

def test_dve_peresekayushchiesya_ramki_zona_ob_edinyonnaya_bez_povtorov():
    b = plan()
    a = ramka(0.5, -0.5, 1.5, 0.5, n=1)
    c = ramka(1.0, -0.5, 2.5, 1.0, n=2)
    ids = S.v_oblasti(b, [a, c])
    assert len(ids) == len(set(ids)) and set(ids) == set(S.v_oblasti(b, [a])) | set(S.v_oblasti(b, [c]))
    itog, o = slit(b, copy.deepcopy(b), [a, c])
    assert itog == b


def test_dve_ramki_na_raznyh_mestah_zona_obeih_a_serednina_baza():
    b = plan()
    ids = S.v_oblasti(b, [FA, ramka(10.5, 0.8, 11.5, 2.2, n=2)])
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
    assert set(S.v_oblasti(plan(), [FA, {'n': 2, 'oblast_m': 'ves_plan'}])) >= {'top3', 'f3'}


def test_ramka_perevernuta_i_spiskom_prinimaetsya():
    b = plan()
    assert set(S.v_oblasti(b, [{'n': 1, 'oblast_m': [2.5, 1.0, 1.5, 0.2]}])) == set(S.v_oblasti(b, [FA]))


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
    assert S.v_oblasti(b, [ramka(1.5, 0.2, 2.5, 1.0, uroven='L1')]) == S.v_oblasti(b, [ramka(1.5, 0.2, 2.5, 1.0, uroven='L0')])      # id те же, зона в L1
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
                        assert e['id'] in o['v_oblasti'] or e['vid'] == 'plan', (e, o['v_oblasti'])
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
            assert S.v_oblasti(b, ob) == slit(b, copy.deepcopy(b), ob)[1]['v_oblasti']
