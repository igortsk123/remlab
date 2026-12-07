"""Ч1: столбики и обрывки стен (T-20261207-31; владелец TG 4404; план etazhi-nejroset-chistki-01 Ф2, совет 283 § 2 Ч1). Без сети, моделей и данных DEV.
  + стена 0,6 м посреди комнаты → удалена (копия с src chistka_Ch1); квадрат 0,4 × 0,4 посреди комнаты → удалён;
  − стенка 1 м от стены прихожей (один конец свободен) → осталась; квадрат 0,4 × 0,4 у стены (короб) → остался; стена с проёмом — осталась;
  выкл (obryvki_sten.json enabled) — план тот же объект (контроль: тест способен упасть)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import obryvki_sten as O  # noqa: E402
import plan_edits as PE  # noqa: E402
import plan_pravila as PP  # noqa: E402


def stena(i, a, b, t=0.1, kind='interior'):
    return {'id': i, 'from': list(a), 'to': list(b), 'kind': kind, 'thickness': t}


def kv(*lishnie, openings=()):
    walls = [stena('w1', (0, 0), (6, 0), 0.3, 'exterior'), stena('w2', (6, 0), (6, 4), 0.3, 'exterior'),
             stena('w3', (6, 4), (0, 4), 0.3, 'exterior'), stena('w4', (0, 4), (0, 0), 0.3, 'exterior'), *lishnie]
    return {'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': list(openings),
                                      'rooms': [{'id': 'r1', 'name': 'Прихожая', 'polygon': [[0, 0], [6, 0], [6, 4], [0, 4]]}]}]}


def korob(x, y, s=0.4):
    u = [(x, y), (x + s, y), (x + s, y + s), (x, y + s)]
    return [stena('k%d' % i, u[i], u[(i + 1) % 4]) for i in range(4)]


def ids(p):
    return [w['id'] for w in p['levels'][0]['walls']]


def test_obryvok_posredi_komnaty_udalen():
    p, notes = kv(stena('s', (3, 2), (3.6, 2))), []
    q = O.primenit(p, notes)
    assert ids(q) == ['w1', 'w2', 'w3', 'w4'] and ids(p)[-1] == 's'                      # вход не изменён
    assert q['levels'][0]['udaleno_chistkoj'] == [dict(p['levels'][0]['walls'][-1], src='chistka_Ch1')]
    assert len(notes) == 1 and 'Прихожая' in notes[0] and '0.60 м' in notes[0]
    assert 'udaleno_chistkoj' not in PE.ubrat_sluzhebnoe(q)['levels'][0]                  # строгая схема 3D-просмотрщика
    assert ids(O.primenit(kv(*korob(3, 2)))) == ['w1', 'w2', 'w3', 'w4']                  # малый замкнутый контур 0,16 м²


def test_stenka_ot_steny_ostalas():
    p = kv(stena('s', (3, 0), (3, 1)))                                                  # один конец на стене прихожей, второй свободен
    assert O.primenit(p) is p
    bok = kv(stena('s', (3, 0.18), (3, 1)))                                               # до бока стены 0,18 − 0,15 = 3 см ≤ 5 см
    assert O.primenit(bok) is bok
    g = kv(stena('a', (3, 2), (4, 2)), stena('b', (3.5, 2), (3.5, 2.8)))                  # Т из двух: не «ничего не примыкает» — не трогаем
    assert O.primenit(g) is g
    bolshoj = kv(*korob(2, 1, 0.9))                                                     # 0,81 м² ≥ 0,5 — не артефакт
    assert O.primenit(bolshoj) is bolshoj


def test_korob_u_steny_i_stena_s_proyomom_ostalis():
    p = kv(*korob(0, 1))                                                                # короб прижат к левой стене
    assert O.primenit(p) is p
    s = kv(stena('s', (2, 2), (4, 2)), openings=[{'id': 'd1', 'wall': 's', 'type': 'door', 'offset': 0.5, 'width': 0.8}])
    notes = []
    assert O.primenit(s, notes) is s and 'проём — не трогаю' in notes[0]


def test_vkl_s_why_v_konvejere_i_vykl(monkeypatch):
    assert O.PRAVILA['enabled'] is True and 'TG 4404' in O.PRAVILA['_enabled_why']
    q, _h, _s, notes = PP.primenit(kv(stena('s', (3, 2), (3.6, 2))), podpisi='')
    assert 's' not in ids(q) and any(n.startswith('Ч1') for n in notes)
    p = kv(stena('s', (3, 2), (3.6, 2)))
    monkeypatch.setitem(O.PRAVILA, 'enabled', False)
    assert O.primenit(p) is p and 's' in ids(PP.primenit(p, podpisi='')[0])
