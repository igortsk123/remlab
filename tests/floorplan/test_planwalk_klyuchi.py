"""План для Planwalk («Посмотреть в 3D») — только ключи его СТРОГОЙ схемы (T-20261130-planwalk-lishnie-klyuchi, директор router 30.11).
Живой дефект: дорисованные кодом окна и двери балкона (`etazhi/okna_balkona.py`, `etazhi/dver_balkona.py`) пишут в проём `src`, `storona`, `komnata`,
замер толщины — `thickness_px*` и `tolshchina_lista`; просмотрщик на каждый лишний ключ показывает жёлтую плашку «properties ignored» и значок ошибок.
Правило общее, список ключей — разбор вендорной схемы `public/vendor/planwalk/planwalk.html`, не руками."""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import plan_edits as PE  # noqa: E402


def _s(o):
    return json.dumps(o, ensure_ascii=False)


def _chistyj():
    """План только с разрешёнными схемой ключами (по одному объекту каждого вида, все ключи заполнены)."""
    ok = PE.planwalk_klyuchi()
    full = {
        'wall': {'id': 'w1', 'from': [0, 0], 'to': [6, 0], 'thickness': 0.3, 'kind': 'exterior', 'height': 1.0},
        'opening': {'id': 'o1', 'wall': 'w1', 'type': 'window', 'offset': 1, 'width': 1.2, 'height': 1.0, 'sill': 0.9, 'hinge': 'left', 'opens_to': 'in'},
        'room': {'id': 'r1', 'name': 'Кухня', 'polygon': [[0, 0], [6, 0], [6, 4], [0, 4]], 'use': 'kitchen', 'floor': 'wood', 'ceiling': True, 'area': 24},
        'stair': {'id': 's1', 'from': [1, 1], 'to': [1, 3], 'width': 1, 'steps': 10},
        'furniture': {'id': 'f1', 'type': 'bed-double', 'center': [2, 2]},
    }
    for kind, obj in full.items():
        assert set(obj) <= set(ok[kind]), (kind, set(obj) - set(ok[kind]))
    return {'version': 1, 'name': 'чистый', 'units': 'm', 'meta': {'source': 'image', 'notes': 'свободное поле', 'любой': {'вложенный': 1}},
            'levels': [{'id': 'L1', 'name': 'Этаж', 'height': 2.7, 'walls': [full['wall']], 'openings': [full['opening']], 'rooms': [full['room']],
                        'stairs': [full['stair']], 'furniture': [full['furniture']]}]}


def _lishnie(p, ok):
    out = [('root', k) for k in p if k not in ok['root']]
    for lv in p['levels']:
        out += [('level', k) for k in lv if k not in ok['level']]
        for key, kind in PE.PLANWALK_KINDS.items():
            out += [(kind, k) for x in lv.get(key) or [] for k in x if k not in ok[kind]]
    return sorted(set(out))


def test_razbor_shemy_nahodit_vse_vidy():
    """Разбор вендорного файла нашёл ключи всех видов объектов; проём — ровно как сказал директор (id wall type offset width height sill hinge opens_to)."""
    ok = PE.planwalk_klyuchi()
    assert set(ok) == {'root', 'level', 'wall', 'opening', 'room', 'stair', 'furniture'}
    assert ok['opening'] == ['id', 'wall', 'type', 'offset', 'width', 'height', 'sill', 'hinge', 'opens_to'], ok['opening']
    assert {'id', 'from', 'to', 'thickness', 'kind', 'height'} == set(ok['wall']) and {'version', 'levels', 'units', 'meta'} <= set(ok['root'])


def test_vse_nashi_polya_uhodyat():
    """План со ВСЕМИ нашими служебными полями (замер толщины, src/storona/komnata у дорисованных проёмов, посторонний ключ на каждом уровне) →
    после очистки лишних по схеме 0; разрешённое и `meta` целы; исходный объект не изменён."""
    ok = PE.planwalk_klyuchi()
    p = _chistyj()
    p['tolshchina_lista'] = {'exterior': 0.3, 'n_ext': 4}
    p['kakoj_to_klyuch'] = 1
    lv = p['levels'][0]
    lv['postoronniy'] = 1
    lv['walls'][0].update(thickness_px=0.3, thickness_px_n=9, thickness_px_ok=True, thickness_px_vid='zalivka')
    lv['openings'].append({'id': 'door_balkon_0_0', 'type': 'door', 'wall': 'w1', 'offset': 2, 'width': 0.9, 'src': 'dver_balkona_kodom', 'storona': 'right', 'komnata': 'r1'})
    lv['openings'].append({'id': 'okno_balkon', 'type': 'window', 'wall': 'w1', 'offset': 3, 'width': 1.0, 'src': 'okna_balkona_kodom'})
    lv['rooms'][0]['nashe'] = 1
    lv['stairs'][0]['src'] = 'x'
    lv['furniture'][0]['src'] = 'mebel'
    assert len(_lishnie(p, ok)) >= 9, _lishnie(p, ok)
    snimok = _s(p)
    out = PE.ubrat_sluzhebnoe(p)
    assert _s(p) == snimok                                             # копия: вход не тронут
    assert _lishnie(out, ok) == [], _lishnie(out, ok)
    assert out['meta'] == p['meta'] and out['name'] == p['name'] and out['units'] == 'm'
    assert [o['id'] for o in out['levels'][0]['openings']] == ['o1', 'door_balkon_0_0', 'okno_balkon']
    d = out['levels'][0]['openings'][1]
    assert d == {'id': 'door_balkon_0_0', 'type': 'door', 'wall': 'w1', 'offset': 2, 'width': 0.9}


def test_kontrol_plan_bez_lishnego_pobaitno():
    """−Контроль: план без лишних ключей после очистки побайтно тот же (порядок ключей и значения не тронуты)."""
    p = _chistyj()
    assert _s(PE.ubrat_sluzhebnoe(p)) == _s(p)


def test_plan_agenta_iz_zhivogo_formata():
    """Типичный план агента (как в живых plan-clean.json: у стены id from to kind height thickness, проём sill/height/hinge) очистка не трогает."""
    p = {'version': 1, 'name': 'x', 'units': 'cm', 'meta': {'source': 'image'},
         'levels': [{'id': 'L1', 'walls': [{'id': 'a', 'from': [0, 0], 'to': [100, 0], 'kind': 'interior', 'height': 100, 'thickness': 12}],
                     'openings': [{'id': 'o', 'wall': 'a', 'type': 'door', 'offset': 10, 'width': 80, 'sill': 0, 'height': 210, 'hinge': 'left'}],
                     'rooms': [{'id': 'r', 'name': 'Комната', 'polygon': [[0, 0], [1, 0], [1, 1]], 'area': 1, 'floor': 'wood', 'ceiling': True}]}]}
    assert _s(PE.ubrat_sluzhebnoe(p)) == _s(p)


def test_zapasnoj_put_esli_shemy_net(tmp_path):
    """Схему не прочитать (файла нет) → не падаем: убираем известные поля замера толщины, остальное цело, `log` сказал."""
    p = _chistyj()
    p['tolshchina_lista'] = {'exterior': 0.3}
    p['levels'][0]['walls'][0]['thickness_px'] = 0.3
    p['levels'][0]['openings'][0]['src'] = 'x'                                  # запасной путь его не знает — остаётся, это известное ограничение запаса
    msgs = []
    out = PE.ubrat_sluzhebnoe(p, log=msgs.append, path=tmp_path / 'net.html')
    assert msgs and 'схема Planwalk не прочитана' in msgs[0]
    assert 'tolshchina_lista' not in out and 'thickness_px' not in out['levels'][0]['walls'][0]
    assert out['levels'][0]['openings'][0]['src'] == 'x'


def test_kriviye_uzly_ne_roniayut():
    """Нестандартные элементы (не словарь в списке, этаж не словарь, пустые списки) очистку не роняют."""
    p = {'version': 1, 'levels': [{'id': 'L', 'walls': [{'id': 'a', 'from': [0, 0], 'to': [1, 0]}, 5, None], 'openings': None, 'rooms': []}, 'мусор']}
    out = PE.ubrat_sluzhebnoe(copy.deepcopy(p))
    assert out['levels'][0]['walls'][0] == {'id': 'a', 'from': [0, 0], 'to': [1, 0]} and out['levels'][1] == 'мусор'
