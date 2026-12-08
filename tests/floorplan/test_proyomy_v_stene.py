"""Проём внутри своей стены в плане для Planwalk (T-20261201-okna-balkona-e007, директор router 01.12; план ~/remlab-logs/rab32-okna-e007/plan-okna-e007.md).
Живой дефект: окно без `height`/`sill` на стене-парапете `height: 1.0` (балкон/лоджия; и дорисованное кодом, и нарисованное агентом) → просмотрщик берёт умолчания
окна 1,2/0,9 м и пишет E007 «window is 1.2 m tall but wall is only 1 m high» + красный значок. `plan_edits.vpisat_proyomy` приводит ТОЛЬКО нарушителей;
эмулятор E007 здесь — то же условие, что в `public/vendor/planwalk/planwalk.html` (тест держит его по тексту вендорного файла)."""
import copy
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'floorplan'))
import plan_edits as PE  # noqa: E402

TOL = 0.001


def _plan(units='m', lh=None, walls=None, ops=None):
    """Мини-план по образцу a1-141852: обычные стены (без height) и три стены-парапета height 1.0 с окнами без высоты."""
    k = {'m': 1.0, 'cm': 100.0, 'mm': 1000.0}[units]
    lv = {'id': 'L0', 'walls': walls if walls is not None else [
        {'id': 'w1', 'from': [0, 0], 'to': [6 * k, 0], 'kind': 'exterior', 'thickness': 0.3 * k},
        {'id': 'w22', 'from': [0, 0], 'to': [2 * k, 0], 'kind': 'exterior', 'height': 1.0 * k},
        {'id': 'w23', 'from': [2 * k, 0], 'to': [2 * k, 1.5 * k], 'kind': 'exterior', 'height': 1.0 * k},
    ], 'openings': ops if ops is not None else [
        {'id': 'win_ok', 'type': 'window', 'wall': 'w1', 'offset': 1 * k, 'width': 1.2 * k, 'height': 1.45 * k, 'sill': 0.85 * k},
        {'id': 'win_balkon_1', 'type': 'window', 'wall': 'w22', 'offset': 0.2 * k, 'width': 1.6 * k, 'src': 'okna_balkona_kodom'},
        {'id': 'win_loggia', 'type': 'window', 'wall': 'w23', 'offset': 0.2 * k, 'width': 1.0 * k},
    ]}
    if lh is not None:
        lv['height'] = lh * k
    return {'version': 1, 'name': 'мини', 'units': units, 'levels': [lv]}


def e007(plan):
    """Эмуляция E007 просмотрщика: height > wall.height (+0,001) ИЛИ sill + height > wall.height (+0,001); умолчания — из planwalk.html."""
    um = PE.planwalk_umolchaniya()
    k = PE.unit_k(plan) / 100.0
    res = []
    for lv in plan['levels']:
        lh = float(lv['height']) * k if lv.get('height') is not None else um['level']
        walls = {w['id']: w for w in lv['walls']}
        for o in lv['openings']:
            w = walls.get(o['wall'])
            if not w:
                continue
            wh = float(w['height']) * k if w.get('height') is not None else lh
            dh, ds = um.get(o['type'], um['door'])
            h = float(o['height']) * k if o.get('height') is not None else dh
            s = float(o['sill']) * k if o.get('sill') is not None else ds
            if h > wh + TOL or s + h > wh + TOL:
                res.append(o['id'])
    return res


def _op(plan, oid):
    return next(o for lv in plan['levels'] if isinstance(lv, dict) for o in lv['openings'] if isinstance(o, dict) and o['id'] == oid)


def test_plohoj_lovitsya_okno_bez_vysoty_na_parapete():
    """− контроль: до правила два E007 (дорисованное кодом и нарисованное агентом); после — ни одного; парапет 1 м → подоконник 0, высота 1,0."""
    p = _plan()
    assert e007(p) == ['win_balkon_1', 'win_loggia']
    q = PE.vpisat_proyomy(p)
    assert e007(q) == []
    for oid in ('win_balkon_1', 'win_loggia'):
        assert (_op(q, oid)['sill'], _op(q, oid)['height']) == (0.0, 1.0), oid
    assert _op(q, 'win_balkon_1')['src'] == 'okna_balkona_kodom'      # прочие поля проёма не трогаем (их чистит ubrat_sluzhebnoe)
    assert e007(p) == ['win_balkon_1', 'win_loggia']                  # вход не меняется (копия)


def test_horoshij_molchit_obychnye_i_yavnye_vysoty():
    """+ контроль: окно с явной 1,45/0,85 на обычной стене, окна/двери без высоты на обычной стене (умолчания влезают) — план побайтно тот же."""
    ops = [
        {'id': 'win_ok', 'type': 'window', 'wall': 'w1', 'offset': 1, 'width': 1.2, 'height': 1.45, 'sill': 0.85},
        {'id': 'win_def', 'type': 'window', 'wall': 'w1', 'offset': 3, 'width': 1.2},
        {'id': 'd1', 'type': 'door', 'wall': 'w1', 'offset': 4.5, 'width': 0.9},
        {'id': 'p1', 'type': 'passage', 'wall': 'w1', 'offset': 5, 'width': 0.8, 'height': 2.1},
    ]
    p = _plan(ops=ops)
    assert e007(p) == []
    assert PE.vpisat_proyomy(p) == p


def test_yavnoe_znachenie_na_parapete_ne_ostavlyaem_vyshe_steny():
    """Агент сам дал окну 1,45/0,85 на парапете 1,0 — тоже нарушитель; уже влезающее на парапете (sill 0, height 1,0 или 0,3/0,5) не трогаем."""
    ops = [
        {'id': 'bad', 'type': 'window', 'wall': 'w22', 'offset': 0.2, 'width': 1.0, 'height': 1.45, 'sill': 0.85},
        {'id': 'fit1', 'type': 'window', 'wall': 'w23', 'offset': 0.1, 'width': 0.5, 'height': 1.0, 'sill': 0.0},
        {'id': 'fit2', 'type': 'window', 'wall': 'w23', 'offset': 0.8, 'width': 0.5, 'height': 0.5, 'sill': 0.3},
    ]
    p = _plan(ops=ops)
    q = PE.vpisat_proyomy(p)
    assert e007(q) == []
    assert (_op(q, 'bad')['sill'], _op(q, 'bad')['height']) == (0.0, 1.0)
    assert _op(q, 'fit1') == _op(p, 'fit1') and _op(q, 'fit2') == _op(p, 'fit2')


def test_vetka_rezhem_vysotu_podokonnik_ostaetsya():
    """Стена 1,5 м, подоконник 0,9 → над ним 0,6 ≥ 0,4: подоконник остаётся, высота 0,6; стена 1,2 м → над подоконником 0,3 < 0,4: подоконник 0, высота 1,2."""
    walls = [{'id': 'a', 'from': [0, 0], 'to': [3, 0], 'height': 1.5}, {'id': 'b', 'from': [3, 0], 'to': [3, 3], 'height': 1.2}]
    ops = [{'id': 'oa', 'type': 'window', 'wall': 'a', 'offset': 0.2, 'width': 1.0}, {'id': 'ob', 'type': 'window', 'wall': 'b', 'offset': 0.2, 'width': 1.0}]
    q = PE.vpisat_proyomy(_plan(walls=walls, ops=ops))
    assert e007(q) == []
    assert (_op(q, 'oa')['sill'], _op(q, 'oa')['height']) == (0.9, 0.6)
    assert (_op(q, 'ob')['sill'], _op(q, 'ob')['height']) == (0.0, 1.2)


def test_dver_i_prohod_na_nizkoj_stene():
    """Правило общее — не только окна: дверь/проход (умолчания 2,05 / 2,1) на стене 1,0 → подоконник 0, высота 1,0."""
    walls = [{'id': 'a', 'from': [0, 0], 'to': [3, 0], 'height': 1.0}]
    ops = [{'id': 'd', 'type': 'door', 'wall': 'a', 'offset': 0.2, 'width': 0.8}, {'id': 'p', 'type': 'passage', 'wall': 'a', 'offset': 1.5, 'width': 0.8}]
    q = PE.vpisat_proyomy(_plan(walls=walls, ops=ops))
    assert e007(q) == []
    assert all((_op(q, i)['sill'], _op(q, i)['height']) == (0.0, 1.0) for i in ('d', 'p'))


def test_vysota_etazha_i_umolchanie():
    """Стена без height — высота этажа: level.height 1,1 → окно 1,2/0,9 не влезает → подоконник 0, высота 1,1; level.height нет → 2,7 м, окно влезает, не трогаем."""
    walls = [{'id': 'a', 'from': [0, 0], 'to': [3, 0]}]
    ops = [{'id': 'o', 'type': 'window', 'wall': 'a', 'offset': 0.2, 'width': 1.0}]
    q = PE.vpisat_proyomy(_plan(lh=1.1, walls=copy.deepcopy(walls), ops=copy.deepcopy(ops)))
    assert (_op(q, 'o')['sill'], _op(q, 'o')['height']) == (0.0, 1.1) and e007(q) == []
    p = _plan(walls=walls, ops=ops)
    assert PE.vpisat_proyomy(p) == p


def test_edinicy_cm_i_mm():
    """Единицы плана: числа пишем в единицах плана (cm: 0 и 100; mm: 0 и 1000), не в метрах."""
    for u, one in (('cm', 100.0), ('mm', 1000.0)):
        p = _plan(units=u)
        assert e007(p) == ['win_balkon_1', 'win_loggia'], u
        q = PE.vpisat_proyomy(p)
        assert e007(q) == [], u
        assert (_op(q, 'win_loggia')['sill'], _op(q, 'win_loggia')['height']) == (0.0, one), u


def test_idempotentno_i_pravka_vladeltsa_novoe_okno():
    """Повтор не меняет (путь `send_edited_plan`: исходный план с сервера уже приведён); новое окно владельца без высоты на парапете (`u_…`) приводится."""
    q = PE.vpisat_proyomy(_plan())
    assert PE.vpisat_proyomy(q) == q
    q['levels'][0]['openings'].append({'id': 'u_x', 'type': 'window', 'wall': 'w23', 'offset': 1.0, 'width': 0.4})
    r = PE.vpisat_proyomy(q)
    assert e007(r) == [] and (_op(r, 'u_x')['sill'], _op(r, 'u_x')['height']) == (0.0, 1.0)


def test_kriviye_uzly_ne_roniayut():
    """Проём без стены, стена без id, нечисловая высота, не-словарь — пропускаем, исключения нет; остальные нарушители всё равно приведены."""
    p = _plan()
    p['levels'][0]['openings'] += [{'id': 'bez_steny', 'type': 'window', 'wall': 'net', 'offset': 0, 'width': 1}, 'мусор',
                                   {'id': 'str_h', 'type': 'window', 'wall': 'w22', 'offset': 1.5, 'width': 0.3, 'height': 'abc'}]
    p['levels'][0]['walls'].append({'from': [0, 0], 'to': [1, 0]})
    p['levels'].append('не уровень')
    q = PE.vpisat_proyomy(p)
    assert _op(q, 'win_loggia')['height'] == 1.0 and _op(q, 'str_h')['height'] == 'abc'


def test_vyklyuchatel(monkeypatch):
    """`enabled: false` — копия как до правила (проёмы без явных sill/height)."""
    r = PE._proyomy_pravila()
    monkeypatch.setattr(PE, '_proyomy_pravila', lambda: {**r, 'enabled': False})
    p = _plan()
    assert PE.vpisat_proyomy(p) == p


def test_zapasnoj_put_esli_umolchanij_net(tmp_path):
    """Нет planwalk.html / формат сменился → запас из правил, правило работает, `log` говорит об этом."""
    bad = tmp_path / 'planwalk.html'
    bad.write_text('<html>без умолчаний</html>', encoding='utf-8')
    msgs = []
    q = PE.vpisat_proyomy(_plan(), log=msgs.append, path=str(bad))
    assert e007(q) == [] and msgs and 'умолчания Planwalk не прочитаны' in msgs[0]
    q2 = PE.vpisat_proyomy(_plan(), log=msgs.append, path=str(tmp_path / 'net.html'))
    assert e007(q2) == []


def test_umolchaniya_i_uslovie_e007_po_vendornomu_fajlu():
    """Страховка от «просмотрщик обновили»: умолчания = разбор planwalk.html = запас в правилах; условие E007 и допуск `Fn=.001` — в вендорном тексте как мы их эмулируем."""
    html = open(os.path.join(ROOT, 'public', 'vendor', 'planwalk', 'planwalk.html'), encoding='utf-8').read()
    um = PE.planwalk_umolchaniya()
    z = PE._proyomy_pravila()['umolchaniya_zapas']
    assert um['level'] == z['level'] and all(um[k] == tuple(z[k]) for k in ('door', 'window', 'passage'))
    assert um['window'] == (1.2, 0.9)
    assert re.search(r'A\.height>F\.height\+Fn\?t\("E007"', html) and re.search(r'A\.sill\+A\.height>F\.height\+Fn&&t\("E007"', html)
    assert '=.001' in html and PE._proyomy_pravila()['dopusk_m'] == TOL
    assert re.search(r'Fn=\.001', html)


def test_pravilo_bez_id_i_vstavka_v_worker():
    """Правило общее: ни одного id проёма/стены/плана в коде и правилах; в `worker._plan_out` шаг вызывается после `fill_areas` и не роняет отправку."""
    src = open(os.path.join(ROOT, 'tools', 'floorplan', 'plan_edits.py'), encoding='utf-8').read()
    body = src[src.index('def vpisat_proyomy'):src.index('def room_areas')]
    assert not re.search(r'w22|w23|a1-\d|win_balkon|win_loggia', body)
    rules = json.dumps(PE._proyomy_pravila(), ensure_ascii=False)
    assert not re.search(r'w22|w23|a1-\d{3}', rules.replace('a1-141852', ''))
    w = open(os.path.join(ROOT, 'tools', 'floorplan', 'worker.py'), encoding='utf-8').read()
    po = w[w.index('def _plan_out'):w.index('def send_edited_plan')]
    assert po.index('fill_areas') < po.index('vpisat_proyomy') < po.index('json.dumps(plan')
    assert 'except Exception' in po[po.index('vpisat_proyomy'):po.index('json.dumps(plan')]


def test_vse_nashi_polya_uhodyat_sill_height_v_skheme():
    """`sill` и `height` — ключи строгой схемы проёма: после `ubrat_sluzhebnoe` приведённые значения остаются (иначе правило потеряется при чистке)."""
    ok = PE.planwalk_klyuchi()
    assert 'sill' in ok['opening'] and 'height' in ok['opening']
    q = PE.ubrat_sluzhebnoe(PE.vpisat_proyomy(_plan()))
    assert _op(q, 'win_balkon_1')['height'] == 1.0 and 'src' not in _op(q, 'win_balkon_1') and e007(q) == []
