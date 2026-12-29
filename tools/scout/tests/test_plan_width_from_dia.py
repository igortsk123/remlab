#!/usr/bin/env python3
"""Z347 (Z309б): `room_bindings.plan_width` — паспорт круглого без ширины берёт Ш = диаметр, за флагом `passport.plan_depth.w_from_dia`
(ключа в catalog-bindings.json нет = выключено, файл не меняем). Без базы и сети.

  python3 tools/scout/tests/test_plan_width_from_dia.py
"""
import copy
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import room_bindings as RB  # noqa: E402

POL = RB.policy()
RND = {'w': None, 'd': None, 'h': 145.0, 'dia': 45.0}           # манифест круглого торшера: диаметр и высота
CAT = [{'w': 45.0, 'd': 45.0, 'h': 145.0}]                      # каталог после правила Z309: Ш = Г = диаметр


def _on(pol=POL):
    p = copy.deepcopy(pol)
    p['passport']['plan_depth']['w_from_dia'] = True
    return p


def _reasons(pol, gen=RND, cat=CAT, name='Торшер напольный ZOYI'):
    g, _ = RB.plan_width(gen, pol)
    g, _ = RB.plan_depth(g, cat, name, pol)
    return RB.passport_check(g, cat, pol)


def test_klyucha_v_faile_net_vyklyucheno():
    assert 'w_from_dia' not in POL['passport']['plan_depth']       # файл правил не менялся: вход сборки витрины прежний ни на байт
    assert RB.plan_width(RND, POL) == (RND, False) and RB.plan_width(RND, POL)[0] is RND


def test_vykl_rezultat_prezhnij():
    assert _reasons(POL) == ['passport_dim_missing:w']             # как у 8 круглых в Z326
    p = copy.deepcopy(POL)
    p['passport']['plan_depth']['w_from_dia'] = False
    assert RB.plan_width(RND, p) == (RND, False) and _reasons(p) == ['passport_dim_missing:w']


def test_vkl_sh_ravna_diametru_i_ready_po_pasportu():
    assert RB.plan_width(RND, _on()) == ({'w': 45.0, 'd': None, 'h': 145.0, 'dia': 45.0}, True)
    assert _reasons(_on()) == []                                    # Ш = диаметр, Г — старым правилом (квадрат в плане), В как есть


def test_vkl_ne_trogaet_ne_kruglye_i_svoyu_shirinu():
    on = _on()
    assert RB.plan_width({'w': 50.0, 'd': 53.0, 'h': 96.0, 'dia': None}, on)[1] is False                # нет диаметра — не круглый
    nodia = {'w': None, 'd': None, 'h': 145.0, 'dia': None}                                              # ни ширины, ни диаметра — нечего брать
    assert RB.plan_width(nodia, on) == (nodia, False)
    g = {'w': 40.0, 'd': None, 'h': 145.0, 'dia': 45.0}
    assert RB.plan_width(g, on) == (g, False)                                                           # своя ширина главнее
    assert RB.plan_width(None, on) == (None, False) and RB.plan_width({}, on) == ({}, False)
    off = copy.deepcopy(on)
    off['passport']['plan_depth']['enabled'] = False                                                    # главный выключатель plan_depth сильнее
    assert RB.plan_width(RND, off) == (RND, False)


def test_vkl_mismatch_po_diametru_ostayotsya_blokom():
    assert _reasons(_on(), cat=[{'w': 60.0, 'd': 60.0, 'h': 145.0}]) == ['passport_mismatch:w', 'passport_mismatch:d']


def test_privyazka_vyklyucheno_i_vklyucheno():
    pol, G, F, cat, full = RB._fixture()
    import copy as _c
    mans = {'role': 'торшер', 'input': {'dims_cm': dict(RND), 'image_url': 'u2'}}
    F2 = _c.copy(F)
    F2.manifest = lambda g: mans if g.get('path') == '/g/2' else F.manifest(g)
    c = cat(2, 'b', 45, 45, 145, role='комод', urls=('u2',))
    off = RB.offer_binding('2:b', c, F2, pol, G, {}, {})
    assert 'passport_dim_missing:w' in off['reasons'] and 'passport_w_from_dia' not in off['warnings']
    p_on = _on(pol)
    on = RB.offer_binding('2:b', c, F2, p_on, G, {}, {})
    assert 'passport_dim_missing:w' not in on['reasons'] and 'passport_w_from_dia' in on['warnings'], (on['reasons'], on['warnings'])
    assert not any(r.startswith('passport') for r in on['reasons'])
    # у стула (w есть) привязка включённым флагом не меняется
    chair = RB.offer_binding('1:a', cat(1, 'a', 178, 212, 101), F2, p_on, G, {}, {})
    assert chair == RB.offer_binding('1:a', cat(1, 'a', 178, 212, 101), F2, pol, G, {}, {})


def test_fingerprint_faila_pravil_ne_izmenilsya():
    # файл-вход сборки витрины — тот же, что в origin/main (метка от базы Z326 сверяется в отчёте; здесь — что ключа нет и файл читается как был)
    raw = open(RB.POLICY, 'rb').read()
    assert b'w_from_dia' not in raw and hashlib.sha256(raw).hexdigest() and json.loads(raw)['policy_version'] == POL['policy_version']


if __name__ == '__main__':
    fails = 0
    for n, f in sorted(globals().items()):
        if n.startswith('test_') and callable(f):
            try:
                f()
                print('ok  ', n)
            except Exception as e:  # noqa: BLE001
                fails += 1
                print('FAIL', n, repr(e))
    sys.exit(1 if fails else 0)
