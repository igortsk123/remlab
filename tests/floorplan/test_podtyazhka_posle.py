"""Защита подтяжки «хуже не станет» (T-20261205-30; совет 260 § 3; владелец TG 3596): модуль `podtyazhka_posle.py` на синтетике, $0, без сети и чужих папок.
Лист — нарисованные чернилами линии «настоящих» стен; план ДО — нарисованное агентом, ПОСЛЕ — что сделала подтяжка. Пары «хорошее принимается / плохое возвращается» и −контроли:
стена на свою линию — принята; наклонилась (> порога) или ушла с линии — возвращена как нарисовано; стыки соседей не рвутся (концы идут в старый узел); комнаты идут за итоговыми стенами;
общие проверки (`proverki`) хуже, чем было, / целостность хуже / доля на линии по плану ниже / В3 ниже / сбой проверки — весь план как ДО; проверка, не прошедшая уже у ДО, отказа не даёт;
вход не меняется; по умолчанию ВЫКЛ."""
import copy
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podtyazhka_posle as PP  # noqa: E402

FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [50.0, 50.0], 'flipy': False, 'rot_deg': 0.0}
RULES = PP.load_rules()


def _wall(i, a, b):
    return {'id': i, 'from': list(a), 'to': list(b), 'thickness': 0.02, 'kind': 'exterior' if i != 'w5' else 'interior'}


def _plan(w5x=2.0, uglov=None):
    """комната 4×3 м (метры) + внутренняя стена; uglov — необязательно: {'w1': (from, to), …} вместо стандартных концов."""
    ws = {'w1': ((0.0, 0.0), (4.0, 0.0)), 'w2': ((4.0, 0.0), (4.0, 3.0)), 'w3': ((4.0, 3.0), (0.0, 3.0)), 'w4': ((0.0, 3.0), (0.0, 0.0)), 'w5': ((w5x, 0.0), (w5x, 3.0))}
    ws.update(uglov or {})
    return {'units': 'm', 'levels': [{'walls': [_wall(i, a, b) for i, (a, b) in ws.items()], 'openings': [],
                                      'rooms': [{'polygon': [[0.05, 0.05], [3.95, 0.05], [3.95, 2.95], [0.05, 2.95]], 'area': 11.7}]}]}


def _dt():
    ink = np.zeros((400, 500), np.uint8)
    for p, q in (((50, 50), (450, 50)), ((450, 50), (450, 350)), ((450, 350), (50, 350)), ((50, 350), (50, 50)), ((250, 50), (250, 350))):
        cv2.line(ink, p, q, 255, 3)
    return cv2.distanceTransform((ink == 0).astype(np.uint8), cv2.DIST_L2, 3)


def _vse_horosho(star, nov, fit_star=None, fit_nov=None):
    return [{'imya': n, 'proshla': True, 'podrobno': ''} for n in ('комнат', 'площади', 'контур', 'окна')]


def _celostnost_net(plan):
    return []


def _idi(do, posle, **kw):
    kw.setdefault('proverki', _vse_horosho)
    kw.setdefault('celostnost', _celostnost_net)
    return PP.podtyanut_posle(do, posle, None, FIT, RULES, dt=_dt(), **kw)


def _w(plan, i):
    return next(w for w in plan['levels'][0]['walls'] if w['id'] == i)


def _kosaya_verhnyaya():
    """подтяжка наклонила верхнюю стену (+25 см справа, ≈ 3,6°) и повела за ней концы соседей — как у плохих листов честного прогона."""
    return _plan(uglov={'w1': ((0.0, 0.0), (4.0, 0.25)), 'w2': ((4.0, 0.25), (4.0, 3.0))})


def test_horoshee_prinimaetsya():
    do, posle = _plan(w5x=2.06), _plan(w5x=2.0)
    itog, zh = _idi(do, posle)
    assert zh['reshenie'] == 'prinyato' and zh['vernuto'] == 0
    assert abs(_w(itog, 'w5')['from'][0] - 2.0) < 1e-9 and [s['itog'] for s in zh['steny']] == ['prinyata']


def test_kosaya_vernulas_kak_narisovano_i_styki_ne_rvutsya():
    do = _plan(w5x=2.06)
    posle = _kosaya_verhnyaya()
    _w(posle, 'w5')['from'][0] = _w(posle, 'w5')['to'][0] = 2.0              # заодно подтяжка честно поправила внутреннюю стену — её принимаем
    itog, zh = _idi(do, posle)
    assert zh['reshenie'] == 'chastichno' and abs(_w(itog, 'w5')['from'][0] - 2.0) < 1e-9
    for i in ('w1', 'w2'):
        assert _w(itog, i) == _w(do, i)                                  # косую вернули, а её сосед (конец на ней) идёт в старый узел — зазора нет
    assert _w(itog, 'w1')['to'] == _w(itog, 'w2')['from']
    vernuty = {s['id']: s['prichina'] for s in zh['steny'] if s['itog'] == 'vernuta'}
    assert 'w1' in vernuty and 'угол' in vernuty['w1']


def test_ushla_s_linii_vozvrashchena_hotya_ne_kosaya():
    do, posle = _plan(w5x=2.0), _plan(w5x=2.08)                          # параллельно на 8 см мимо чернил: угол 0, доля 100 → 0 %
    itog, zh = _idi(do, posle)
    assert _w(itog, 'w5') == _w(do, 'w5') and 'доля на линии хуже' in zh['steny'][0]['prichina']


def test_nichego_ne_dvinulos():
    itog, zh = _idi(_plan(), _plan())
    assert zh['reshenie'] == 'bez_izmenenij' and itog == _plan()


def test_komnaty_idut_za_stenami():
    do, posle = _plan(), _kosaya_verhnyaya()
    posle['levels'][0]['rooms'][0]['polygon'] = [[0.05, 0.05], [3.95, 0.30], [3.95, 2.95], [0.05, 2.95]]   # подтяжка повела угол комнаты за косой стеной
    itog, zh = _idi(do, posle)
    pg = itog['levels'][0]['rooms'][0]['polygon']
    assert abs(pg[1][1] - 0.05) < 0.06, pg                                # вернулась к стене «как нарисовано»
    assert pg[0] == [0.05, 0.05] and pg[3] == [0.05, 2.95]


def test_obshchaya_proverka_huzhe_chem_bylo_ves_plan_kak_do():
    def prov(star, nov, fs=None, fn=None):
        return [{'imya': 'окна', 'proshla': nov == star, 'podrobno': 'x'}]
    do = _plan(w5x=2.06)
    itog, zh = _idi(do, _plan(w5x=2.0), proverki=prov)
    assert zh['reshenie'] == 'otkat' and itog == do and 'окна' in zh['prichina']


def test_proverka_provalennaya_uzhe_do_ne_dayot_otkaza():
    def prov(star, nov, fs=None, fn=None):
        return [{'imya': 'окна', 'proshla': False, 'podrobno': 'x'}]       # не прошла и у ДО — не хуже, чем было
    itog, zh = _idi(_plan(w5x=2.06), _plan(w5x=2.0), proverki=prov)
    assert zh['reshenie'] == 'prinyato'


def test_celostnost_huzhe_ves_plan_kak_do():
    do = _plan(w5x=2.06)

    def cel(plan):
        return [] if plan == do else [{'kod': 'kontur_ne_zamknut', 'n': 1}]
    itog, zh = _idi(do, _plan(w5x=2.0), celostnost=cel)
    assert zh['reshenie'] == 'otkat' and itog == do and 'kontur_ne_zamknut' in zh['prichina']


def test_celostnost_ne_huzhe_chem_bylo_ne_meshaet():
    itog, zh = _idi(_plan(w5x=2.06), _plan(w5x=2.0), celostnost=lambda p: [{'kod': 'samoperesechenie', 'n': 1}])
    assert zh['reshenie'] == 'prinyato'


def test_v3_upala_ves_plan_kak_do():
    do = _plan(w5x=2.06)
    itog, zh = _idi(do, _plan(w5x=2.0), v3=lambda p: 5 if p == do else 4)
    assert zh['reshenie'] == 'otkat' and 'В3' in zh['prichina']


def test_sboj_proverki_ves_plan_kak_do():
    def boom(*a, **k):
        raise RuntimeError('нет zamena')
    do = _plan(w5x=2.06)
    itog, zh = _idi(do, _plan(w5x=2.0), proverki=boom)
    assert zh['reshenie'] == 'otkat' and itog == do and 'сбой RuntimeError' in zh['prichina']


def test_nabor_sten_raznyj_ves_plan_kak_do():
    posle = _plan(w5x=2.0)
    posle['levels'][0]['walls'].pop()
    itog, zh = _idi(_plan(w5x=2.06), posle)
    assert zh['reshenie'] == 'otkat' and 'разошёлся' in zh['prichina']


def test_svoya_merka_do_posle_dlya_resheniya_o_zamene():
    itog, zh = _idi(_plan(w5x=2.06), _plan(w5x=2.0))
    m = zh['mera']
    assert m['do']['sten'] == 5 and m['posle']['sten_na_linii'] == m['do']['sten_na_linii'] + 1 and m['posle']['dolya_plana'] > m['do']['dolya_plana']
    do = _plan(w5x=2.06)
    itog, zh = _idi(do, _plan(w5x=2.0), v3=lambda p: 5 if p == do else 4)                  # отказ: «после» = «до», кандидат отдельно
    assert zh['mera']['posle'] == zh['mera']['do'] and zh['mera']['kandidat']['sten_na_linii'] > zh['mera']['do']['sten_na_linii']


def test_vhod_ne_menyaetsya():
    do, posle = _plan(), _kosaya_verhnyaya()
    d0, p0 = copy.deepcopy(do), copy.deepcopy(posle)
    _idi(do, posle)
    assert do == d0 and posle == p0


def test_vykl_po_umolchaniyu_i_poroghi_chislami():
    assert PP.vklyuchena() is False and PP.vklyuchena({'vkl_podtyazhka_posle': True}) is True
    assert {'ugol_max_grad', 'tol_px', 'ne_huzhe', 'dvig_min_cm', 'snap_cm', 'komnaty_radius_cm', 'dolya_plana_dopusk', 'na_linii_porog', 'tstyk_proekciya_cm'} <= set(RULES)


def test_ugol_i_dvig():
    a, b = _wall('a', (0, 0), (4, 0)), _wall('b', (0, 0), (4, 0.25))
    assert 3.5 < PP.ugol_grad(a, b) < 3.7 and abs(PP.dvig_cm(a, b, 100.0) - 25.0) < 1e-9
