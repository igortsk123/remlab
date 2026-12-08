"""«Санузел» неподписанному и не нарисованному санузлу (T-20261207-16; владелец 07.12 TG 4025/4030): `neutral_names.sanuzel_malenkoe` и вызов из `plan_pravila.primenit`."""
import sys
from pathlib import Path

import pytest

ET = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ET))
import neutral_names as NN  # noqa: E402
import plan_pravila as PP  # noqa: E402


def komnata(rid, name, x, y, w, h, **kw):
    return dict({'id': rid, 'name': name, 'polygon': [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]}, **kw)


def plan(*extra, furniture=()):
    rooms = [komnata('zal', 'Комната 1', 0, 0, 4, 4), komnata('hall', 'Прихожая', 4, 0, 2, 4)] + list(extra)
    return {'units': 'm', 'levels': [{'id': 'L0', 'rooms': rooms, 'walls': [], 'openings': [], 'furniture': list(furniture)}]}


def imena(p):
    return {r['id']: r['name'] for r in p['levels'][0]['rooms']}


VANNA = komnata('b', 'Помещение 1', 6, 0, 1.7, 1.7)       # 2,89 м²
TUALET = komnata('c', 'Помещение 2', 6, 2, 1.0, 1.4)      # 1,4 м²
SHAHTA = komnata('s', 'Помещение 3', 6, 4, 0.6, 0.9)      # 0,54 м² — шахта


def test_samoe_malenkoe_krome_shahty():
    p = plan(VANNA, TUALET, SHAHTA)
    new, got = NN.sanuzel_malenkoe(p)
    assert imena(new)['c'] == 'Санузел'
    assert [g[0] for g in got] == ['c']
    assert imena(new)['b'] == 'Помещение 1' and imena(new)['s'] == 'Помещение 3'
    assert imena(p)['c'] == 'Помещение 2'                   # исходный план не меняем


def test_ploshchad_s_lista_vazhnee_kontura():
    p = plan(dict(VANNA, area=1.9), dict(TUALET, area=2.5))   # по контуру меньше «c», на листе — «b»
    assert [g[0] for g in NN.sanuzel_malenkoe(p)[1]] == ['b']
    p = plan(dict(VANNA, area=1.9), TUALET)                    # площадь есть не у всех — по контуру
    assert [g[0] for g in NN.sanuzel_malenkoe(p)[1]] == ['c']


@pytest.mark.parametrize('slovo', ['Санузел', 'С.у.', 'с/у', 'C/У', 'СУ', 'Сан. узел', 'Уборная', 'Ванная', 'Туалет', 'WC'])
def test_sanuzel_podpisan_na_plane(slovo):
    p = plan(TUALET, komnata('b', slovo, 6, 0, 1.7, 1.7))
    assert NN.sanuzel_malenkoe(p) == (p, [])


def test_slovo_v_podpisyah_lista():
    p = plan(TUALET)
    assert NN.sanuzel_malenkoe(p, podpisi='Кухня\nСанузел\nОбщая 41,2') == (p, [])
    assert NN.sanuzel_malenkoe(p, podpisi='Кухня\nОбщая 41,2')[1]


@pytest.mark.parametrize('znachok', ['toilet', 'bathtub', 'shower', 'basin'])
def test_znachok_santehniki(znachok):
    p = plan(TUALET, furniture=[{'type': znachok, 'center': [1, 1]}])
    assert NN.sanuzel_malenkoe(p) == (p, [])


def test_ne_berem_balkon_shkaf_i_nazvannoe():
    p = plan(VANNA, komnata('bal', '', 6, 4, 1.0, 1.5, use='balcony'), komnata('gard', 'Гардеробная', 6, 6, 1.0, 1.2),
             komnata('shk', '', 6, 8, 1.0, 1.3), komnata('kor', 'Коридор', 6, 10, 1.0, 1.6), komnata('ul', 'Помещение 4', 6, 12, 1.0, 1.1),
             furniture=[{'type': 'wardrobe', 'center': [6.5, 8.6]}])
    new, got = NN.sanuzel_malenkoe(p, krome={'ul'})
    assert [g[0] for g in got] == ['b']


def test_tolko_bolshie_ne_sanuzel():
    p = plan(komnata('k2', 'Комната 2', 6, 0, 3, 3))
    assert NN.sanuzel_malenkoe(p) == (p, [])


def s_dveryami(rooms, dveri):
    """Двери — на стенках длиной 0,8 м с центром в точке (x, y), стенка вертикальная."""
    walls = [{'id': f'w{i}', 'from': [x, y - 0.4], 'to': [x, y + 0.4]} for i, (x, y) in enumerate(dveri)]
    ops = [{'id': f'd{i}', 'wall': f'w{i}', 'type': 'door', 'offset': 0.0, 'width': 0.8} for i in range(len(dveri))]
    p = plan(*rooms)
    p['levels'][0]['walls'], p['levels'][0]['openings'] = walls, ops
    p['levels'][0]['walls'].append({'id': 'wo', 'from': [0, 0], 'to': [4, 0]})
    p['levels'][0]['openings'].append({'id': 'o', 'wall': 'wo', 'type': 'window', 'offset': 1.0, 'width': 1.2})
    return p


def test_garderob_pri_zhiloj_ustupaet():
    gard = komnata('g', 'Помещение 1', -1.2, 1, 1.2, 1.0)     # дверь только в комнату с окном, меньше ванной
    vanna = komnata('b', 'Помещение 2', 6, 1, 1.7, 1.7)        # дверь из прихожей
    p = s_dveryami([gard, vanna], [(0, 1.5), (6, 1.8)])
    assert [g[0] for g in NN.sanuzel_malenkoe(p)[1]] == ['b']
    odna = s_dveryami([gard], [(0, 1.5)])                      # других нет — берём и такое
    assert [g[0] for g in NN.sanuzel_malenkoe(odna)[1]] == ['g']


def test_v_pravilah_plana_i_vyklyuchatel(monkeypatch):
    assert not PP.sanuzel_vklyucheno()                         # imena.json: на /try ВЫКЛ (владелец TG 4528, 4562–4570)
    assert imena(PP.primenit(plan(VANNA, TUALET))[0])['c'] == 'Помещение 2'
    monkeypatch.setattr(PP, 'sanuzel_vklyucheno', lambda: True)
    p2, _h, _src, notes = PP.primenit(plan(VANNA, TUALET))
    assert imena(p2)['c'] == 'Санузел'
    assert any(n.startswith('санузел:') for n in notes)
    monkeypatch.setattr(PP, 'sanuzel_vklyucheno', lambda: False)
    p3 = PP.primenit(plan(VANNA, TUALET))[0]
    assert imena(p3)['c'] == 'Помещение 2'
