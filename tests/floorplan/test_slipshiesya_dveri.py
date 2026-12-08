"""Ч2: слипшиеся двери (T-20261207-31; владелец TG 4404; план etazhi-nejroset-chistki-01 Ф2, совет 283 § 2 Ч2). Без сети, моделей и данных DEV.
  + две двери 0,8 с налезанием 0,3 → одна 0,8 по центру объединения, src chistka_Ch2; объединение > 1,2 м → двустворчатая; стена, разбитая в узле, — тоже пара;
  − две двери с простенком 0,2 → обе на месте; окно рядом с дверью — не пара; перегородка между дверями — не трогаем;
  выкл (slipshiesya_dveri.json enabled) — план тот же объект (контроль: тест способен упасть)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import celostnost as C  # noqa: E402
import plan_pravila as PP  # noqa: E402
import slipshiesya_dveri as S  # noqa: E402


def stena(i, a, b, t=0.1, kind='interior'):
    return {'id': i, 'from': list(a), 'to': list(b), 'kind': kind, 'thickness': t}


def dv(i, off, w, wall='m', typ='door', **kw):
    return dict({'id': i, 'wall': wall, 'type': typ, 'offset': off, 'width': w}, **kw)


def kv(*openings, seredina=None, dop=(), niz='Коридор'):
    walls = [stena('w1', (0, 0), (6, 0), 0.3, 'exterior'), stena('w2', (6, 0), (6, 4), 0.3, 'exterior'),
             stena('w3', (6, 4), (0, 4), 0.3, 'exterior'), stena('w4', (0, 4), (0, 0), 0.3, 'exterior'),
             *(seredina or [stena('m', (0, 2), (6, 2))]), *dop]
    return {'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': list(openings),
                                      'rooms': [{'id': 'r1', 'name': 'Комната', 'polygon': [[0, 0], [6, 0], [6, 2], [0, 2]]},
                                                {'id': 'r2', 'name': niz, 'polygon': [[0, 2], [6, 2], [6, 4], [0, 4]]}]}]}


def proyomy(p):
    return [(o['id'], o['wall'], o['type'], round(o['offset'], 3), round(o['width'], 3)) for o in p['levels'][0]['openings']]


@pytest.fixture(autouse=True)
def _pravilo_vklyucheno(monkeypatch):
    """На /try правило выключено (владелец TG 4562–4568: только ответ нейросети) — тесты поведения включают его сами."""
    monkeypatch.setitem(S.PRAVILA, 'enabled', True)


def test_nalezayut_odna_standartnaya_dver():
    p, notes = kv(dv('d1', 1.0, 0.6, hinge='left', opens_to='left'), dv('d2', 1.4, 0.6)), []     # объединение 1,0…2,0
    assert any(x['kod'] == 'proyomy_nalezayut' for x in C.proverit(p))                            # было: К3в
    q = S.primenit(p, notes)
    assert proyomy(q) == [('d1', 'm', 'door', 1.1, 0.8)]                                         # межкомнатная 0,8 по центру 1,5
    o = q['levels'][0]['openings'][0]
    assert o['src'] == 'chistka_Ch2' and o['opens_to'] == 'left' and 'hinge' not in o
    assert [x['id'] for x in q['levels'][0]['udaleno_chistkoj']] == ['d1', 'd2'] and len(p['levels'][0]['openings']) == 2
    assert len(notes) == 1 and 'Комната–Коридор' in notes[0] and 'налезают на 0.20 м' in notes[0]
    assert not any(x['kod'] == 'proyomy_nalezayut' for x in C.proverit(q))                        # стало
    assert proyomy(S.primenit(kv(dv('d1', 1.0, 0.6), dv('d2', 1.4, 0.6), niz='Ванная')))[0][4] == 0.7
    vh = kv(dv('d_entrance', 1.0, 0.6, 'w1'), dv('d2', 1.4, 0.6, 'w1'))
    assert proyomy(S.primenit(vh)) == [('d_entrance', 'w1', 'door', 1.05, 0.9)]


def test_shire_12_dvustvorchataya_i_stena_razbita_v_uzle():
    assert proyomy(S.primenit(kv(dv('d1', 1.0, 0.8), dv('d2', 1.82, 0.8)))) == [('d1', 'm', 'door', 1.0, 1.62)]   # зазор 2 см
    dve = [stena('m1', (0, 2), (3, 2)), stena('m2', (6, 2), (3, 2.02))]                          # одна прямая ± 5 см, вторая задом наперёд
    p = kv(dv('d1', 2.2, 0.6, 'm1'), dv('d2', 2.7, 0.5, 'm2', 'passage', opens_to='right'), seredina=dve)   # 2,2…2,8 и 2,8…3,3
    q = S.primenit(p)
    assert len(proyomy(q)) == 1 and proyomy(q)[0][2] == 'door' and proyomy(q)[0][4] == 0.8
    tri = kv(dv('d1', 1.0, 0.5), dv('d2', 1.3, 0.5), dv('d3', 1.7, 0.4))                         # цепочка из трёх → один проём
    assert len(proyomy(S.primenit(tri))) == 1


def test_prostenok_okno_i_peregorodka_ne_trogaem():
    p = kv(dv('d1', 1.0, 0.8), dv('d2', 2.0, 0.8))                                              # простенок 0,2 м
    assert S.primenit(p) is p
    okno = kv(dv('d1', 1.0, 0.8, 'w1'), dv('o1', 1.7, 1.2, 'w1', 'window'))                      # окно у двери балкона — не пара
    assert S.primenit(okno) is okno
    per = kv(dv('d1', 1.0, 0.8), dv('d2', 1.82, 0.8), dop=[stena('p', (1.81, 2), (1.81, 4))])      # двери в разные комнаты
    notes = []
    assert S.primenit(per, notes) is per and 'перегородка p' in notes[0]
    ryadom = kv(dv('d1', 1.0, 0.6), dv('d2', 1.4, 0.6), dv('o1', 0.2, 0.92, typ='window'))          # 0,8 задел бы окно → минимум 0,7
    assert ('d1', 'm', 'door', 1.15, 0.7) in proyomy(S.primenit(ryadom))


def test_vkl_s_why_v_konvejere_i_vykl(monkeypatch):
    zhivoj = json.loads((Path(S.__file__).resolve().parent / 'slipshiesya_dveri.json').read_text(encoding='utf-8'))
    assert zhivoj['enabled'] is False and 'TG 4562' in zhivoj['_enabled_why']
    assert 'TG 4404' in S.PRAVILA['_enabled_why']
    p = kv(dv('d1', 1.0, 0.6), dv('d2', 1.4, 0.6))
    q, _h, _s, notes = PP.primenit(p, podpisi='')
    assert len(proyomy(q)) == 1 and any(n.startswith('Ч2') for n in notes)
    monkeypatch.setitem(S.PRAVILA, 'enabled', False)
    assert S.primenit(p) is p and len(proyomy(PP.primenit(p, podpisi='')[0])) == 2
