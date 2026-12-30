#!/usr/bin/env python3
"""Z308+Z309+Z326: правила парсера размеров (tools/scout/rules/dim-parser.json; dim_resolver.parser_rules / applied_parser_rules / dim_keys_for(params) /
round_diameter_dims / resolve(passport=); паспорт боевым вызывающим — dim_passport.passport_for). Рубильники vklyucheno=false по умолчанию.
FAIL-CLOSED (Z326): значение из правила принимается только при паспорте модели, сошедшемся в пределах 6 %; нет паспорта — не принимается. Без БД и сети.

  python3 tools/scout/tests/test_dim_parser_rules.py
"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import dim_resolver as DR  # noqa: E402
import dim_passport as DP  # noqa: E402

RULE = 'stul_shirina_gabaritnaya'
RULE2 = 'krugloe_diametr'
MID = 112923
TV = 99272
NAME = 'Стул полубарный divan.ru Энсли Рогожка Серый/Черный'
# карточка как у 30 стульев Z296: глубина и высота есть, «Длины габаритной» нет, «Ширина габаритная» — ширина стула
PARAMS = {'Размеры: Глубина габаритная': '53см', 'Размеры: Ширина габаритная': '50см', 'Размеры: Высота габаритная': '96см'}


def _rules(on: bool, names=(RULE,)) -> dict:
    DR._PARSER_RULES = None
    allr = copy.deepcopy(DR.parser_rules(enabled_only=False))
    for n in names:
        allr[n]['vklyucheno'] = on
    return allr


class _Switch:
    """Подмена загруженных правил на время теста (рубильник включён/выключен), потом возврат к файлу."""
    def __init__(self, on: bool, names=(RULE,)):
        self.on, self.names = on, names

    def __enter__(self):
        DR._PARSER_RULES = _rules(self.on, self.names)

    def __exit__(self, *a):
        DR._PARSER_RULES = None
        DP.set_source(None)


def test_rubilnik_po_umolchaniyu_vykl():
    DR._PARSER_RULES = None
    r = DR.parser_rules(enabled_only=False)[RULE]
    assert r['vklyucheno'] is False
    assert DR.parser_rules() == {}
    dims, ev, _ = DR.resolve(MID, NAME, PARAMS, 'стул')
    assert dims['w'] is None and dims['d'] == 53.0       # прежний разбор: ширина стула пуста, «Ширина габаритная» не берётся
    assert DR.needs_passport(MID, 'стул', PARAMS) is False
    assert DP.passport_for(MID, '1', 'стул', PARAMS) is None    # выкл: паспорт не нужен, база не читается


def test_est_klyuch_shiriny_w_iz_shiriny_gabaritnoj():
    with _Switch(True):
        dims, ev, src = DR.resolve(MID, NAME, PARAMS, 'стул', passport={'w': 50.0})
        assert dims['w'] == 50.0 and dims['d'] == 53.0 and dims['h'] == 96.0
        assert ev['w']['param_key'] == 'Размеры: Ширина габаритная' and ev['w']['parser_rule'] == RULE
        assert ev['d']['param_key'] == 'Размеры: Глубина габаритная'     # глубина не тронута и не копия ширины
        assert 'rule:' + RULE in src and src.count('param') >= 1


def test_net_klyucha_ostayotsya_blocked():
    p = {k: v for k, v in PARAMS.items() if k != 'Размеры: Ширина габаритная'}
    with _Switch(True):
        assert DR.applied_parser_rules(MID, 'стул', p) == []
        dims, _, _ = DR.resolve(MID, NAME, p, 'стул', passport={'w': 50.0})
        assert dims['w'] is None and dims['d'] == 53.0


def test_znachenie_ne_sovpalo_s_pasportom_ne_prinimaetsya():
    with _Switch(True):
        dims, ev, src = DR.resolve(MID, NAME, PARAMS, 'стул', passport={'w': 46.0})      # 50 против 46: 8,7 % > 6 %
        assert dims['w'] is None
        assert ev['w']['source'] == 'rule-rejected-passport' and ev['w']['rejected_cm'] == 50.0 and 'rule-rejected' in src
        dims, ev, _ = DR.resolve(MID, NAME, PARAMS, 'стул', passport={'w': 48.0})        # 50 против 48: 4,2 % ≤ 6 % — принято
        assert dims['w'] == 50.0 and ev['w']['parser_rule'] == RULE


def test_fail_closed_net_pasporta_ne_prinimaetsya():
    with _Switch(True):
        for pp in (None, {}, {'d': 99.0}, {'w': None}):        # нет паспорта вообще / пустой / нет оси ширины
            dims, ev, src = DR.resolve(MID, NAME, PARAMS, 'стул', passport=pp)
            assert dims['w'] is None and dims['d'] == 53.0 and dims['h'] == 96.0, pp
            assert ev['w']['source'] == 'rule-ne-provereno' and ev['w']['parser_rule'] == RULE, pp
            assert 'rule-ne-provereno' in src


def test_otkaz_ne_v_svodke_istochnikov():
    # до отказа в сводке `param:3` (w, d, h); после — ось ширины из неё снята, остаётся param:2
    with _Switch(True):
        _, _, ok = DR.resolve(MID, NAME, PARAMS, 'стул', passport={'w': 50.0})
        _, _, bad = DR.resolve(MID, NAME, PARAMS, 'стул', passport={'w': 40.0})
        assert 'param:3' in ok and 'param:2' in bad and 'rule-rejected:1' in bad and 'param:3' not in bad


def test_otkaz_okonchatelen_shape_pravila_ne_zapolnyayut_os():
    saved = (DR.one_horizontal, DR.flat_face)
    try:
        DR.one_horizontal = lambda *a, **k: ('w', 77.0, 'd')              # shape-правило пытается вернуть ширину
        DR.flat_face = lambda *a, **k: ({'w': 66.0}, 'x')
        with _Switch(True):
            dims, ev, src = DR.resolve(MID, NAME, PARAMS, 'стул', passport={'w': 40.0})
            assert dims['w'] is None and ev['w']['source'] == 'rule-rejected-passport'
            assert 'shape-one-hz' not in src and 'shape-flat-face' not in src
    finally:
        DR.one_horizontal, DR.flat_face = saved


def test_ne_dejstvuet_vne_usloviya():
    with _Switch(True):
        # есть «Длина габаритная» (комоды/диваны/прочие стулья): «Ширина габаритная» остаётся глубиной
        p = dict(PARAMS, **{'Размеры: Длина габаритная': '60см'})
        assert DR.applied_parser_rules(MID, 'стул', p) == []
        dims, _, _ = DR.resolve(MID, NAME, p, 'стул')
        assert dims['w'] == 60.0 and dims['d'] == 53.0
        # другая роль и другой магазин
        assert DR.applied_parser_rules(MID, 'кресло', PARAMS) == []
        assert DR.applied_parser_rules(99272, 'стул', PARAMS) == []
        # нет глубины габаритной — условие «есть» не выполнено, «Ширина габаритная» по-старому глубина
        p2 = {k: v for k, v in PARAMS.items() if k != 'Размеры: Глубина габаритная'}
        assert DR.applied_parser_rules(MID, 'стул', p2) == []
        assert DR.dim_keys_for(MID, 'стул')['d'] == DR.DIM_KEYS['d']          # без params — глобальная таблица, как была


def test_otpechatok_pravil_menyaetsya_tolko_pri_vklyuchenii():
    DR._PARSER_RULES = None
    off = DR.rules_fingerprint()
    with _Switch(True):
        on = DR.rules_fingerprint()
    assert off != on
    DR._PARSER_RULES = None
    assert DR.rules_fingerprint() == off
    assert DR._fingerprint_guard()          # выключенное правило: RULES_FINGERPRINT в load3 прежний


# ---- Z309: «Диаметр» круглого → Ш и Г (krugloe_diametr) ----
def _rd(role, name, params, passport='auto', on=True):
    if passport == 'auto':
        passport = {'dia': float(DR._numval(params.get('Диаметр', '0')) or 0)}      # паспорт сошёлся (диаметр модели = диаметр карточки)
    with _Switch(on, (RULE2,)):
        return DR.resolve(TV, name, params, role, None, passport)


def test_krugloe_rubilnik_po_umolchaniyu_vykl():
    DR._PARSER_RULES = None
    assert DR.parser_rules(enabled_only=False)[RULE2]['vklyucheno'] is False
    dims, _, _ = DR.resolve(TV, 'Торшер напольный ZOYI zy-4100fl', {'Высота': '145', 'Диаметр': '45'}, 'торшер', None, {'dia': 45.0})
    assert dims['w'] is None and dims['d'] is None and dims['dia'] == 45.0 and dims['h'] == 145.0


def test_krugloe_diametr_dayot_sh_i_g():
    dims, ev, src = _rd('торшер', 'Торшер напольный ZOYI zy-4100fl', {'Высота': '145', 'Диаметр': '45'})
    assert (dims['w'], dims['d'], dims['dia'], dims['h']) == (45.0, 45.0, 45.0, 145.0)
    assert ev['w']['source'] == 'parser_rule:' + RULE2 and ev['d']['from'] == 'dia' and 'rule:' + RULE2 in src
    dims, _, _ = _rd('люстра', 'Люстра Catic 75002/6 -хром', {'Высота': '52 см', 'Диаметр': '71 см'})
    assert (dims['w'], dims['d'], dims['h']) == (71.0, 71.0, 52.0)


def test_krugloe_kashpo_odna_ravna_diametru_dopolnyaet_druguyu():
    # tvoydom: «Ширина» кашпо → d (30), w пуст; Диаметр 30 подтверждает круглое — w = 30, d (30 из «Ширины») не трогаем
    dims, ev, _ = _rd('кашпо', 'Кашпо Bama Hedera лавандовый d30 (30132)', {'Высота': '22.5 см', 'Ширина': '30 см', 'Диаметр': '30 см'})
    assert (dims['w'], dims['d']) == (30.0, 30.0)
    assert ev['d']['param_key'] == 'Ширина' and ev['w']['source'] == 'parser_rule:' + RULE2


def test_krugloe_ne_trogaet_zapolnennoe_i_neravnoe():
    # «Ширина» 40 при диаметре 30 — это не круглое в плане, а широкая банка: диаметр Ш/Г не даёт
    dims, _, _ = _rd('кашпо', 'Кашпо Арт', {'Высота': '22 см', 'Ширина': '40 см', 'Диаметр': '30 см'})
    assert dims['w'] is None and dims['d'] == 40.0
    # обе оси заполнены — не трогаем
    dims, _, _ = _rd('торшер', 'Торшер', {'Высота': '150', 'Диаметр': '40', 'Длина': '35', 'Ширина': '38'})
    assert (dims['w'], dims['d']) == (35.0, 38.0)
    # другая роль и другой магазин; нет «Диаметр»
    assert _rd('ваза', 'Ваза', {'Высота': '30', 'Диаметр': '20'})[0]['w'] is None
    with _Switch(True, (RULE2,)):
        assert DR.resolve(112923, 'Торшер', {'Высота': '150', 'Диаметр': '40'}, 'торшер', None, {'dia': 40.0})[0]['w'] is None
    assert _rd('торшер', 'Торшер', {'Высота': '150'})[0]['w'] is None


def test_krugloe_diametr_ne_sovpal_s_pasportom_ne_prinimaetsya():
    p = {'Высота': '145', 'Диаметр': '45'}
    dims, ev, src = _rd('торшер', 'Торшер напольный ZOYI zy-4100fl', p, passport={'dia': 40.0})      # 45 против 40: 12,5 % > 6 %
    assert dims['w'] is None and dims['d'] is None and ev['w']['source'] == 'rule-rejected-passport' and 'rule-rejected' in src
    dims, _, _ = _rd('торшер', 'Торшер напольный ZOYI zy-4100fl', p, passport={'dia': 44.0})         # 2,3 % — принято
    assert (dims['w'], dims['d']) == (45.0, 45.0)


def test_krugloe_fail_closed_net_pasporta():
    p = {'Высота': '145', 'Диаметр': '45'}
    for pp in (None, {}, {'h': 145.0}):        # паспорт без диаметра и без ширины — как у 8 круглых из 57
        dims, ev, src = _rd('торшер', 'Торшер напольный ZOYI zy-4100fl', p, passport=pp)
        assert dims['w'] is None and dims['d'] is None and dims['dia'] == 45.0, pp
        assert ev['w']['source'] == 'rule-ne-provereno' and 'rule-ne-provereno' in src, pp


def test_otpechatok_menyaetsya_pri_vklyuchenii_vtorogo_pravila():
    DR._PARSER_RULES = None
    off = DR.rules_fingerprint()
    with _Switch(True, (RULE2,)):
        assert DR.rules_fingerprint() != off
    DR._PARSER_RULES = None
    assert DR.rules_fingerprint() == off


# ---- Z326: боевые вызывающие получают паспорт ----
def test_boevoj_vyzov_room_catalog_dims_of_s_pasportom():
    import room_catalog as RC
    o = {'mid': MID, 'eid': '10019924344611638640', 'name': NAME, 'params': PARAMS}
    R = {'dims_as': {}, 'bed_roles': ()}
    with _Switch(True):
        DP.set_source(lambda: {(MID, '10019924344611638640'): {'w': 46.0, 'd': 53.0, 'h': 96.0}})     # 50 против 46 — >6 %
        out = RC.dims_of(o, 'стул', R)
        assert out['w'] is None and out['ok'] is False
        DP.set_source(lambda: {(MID, '10019924344611638640'): {'w': 48.0}})                           # ≤6 % — принято
        assert RC.dims_of(o, 'стул', R)['w'] == 50.0
        DP.set_source(lambda: {})                                                                    # паспорта нет — не принимать
        assert RC.dims_of(o, 'стул', R)['w'] is None


def test_boevoj_vyzov_hall_catalog_dims_of_s_pasportom():
    import hall_catalog as HC
    o = {'mid': MID, 'eid': '10019924344611638640', 'name': NAME, 'params': PARAMS}
    R = {'dims_as': {}, 'bed_roles': (), 'dims_flat': {'стул': {}}}
    with _Switch(True):
        DP.set_source(lambda: {(MID, '10019924344611638640'): {'w': 46.0}})
        assert HC.dims_of(o, 'стул', R)['w'] is None
        DP.set_source(lambda: {(MID, '10019924344611638640'): {'w': 49.0}})
        assert HC.dims_of(o, 'стул', R)['w'] == 50.0


def test_passport_for_vykl_ne_chitaet_bazu():
    DP.set_source(lambda: (_ for _ in ()).throw(AssertionError('база прочитана при выключенных правилах')))
    DR._PARSER_RULES = None
    try:
        assert DP.passport_for(MID, 'x', 'стул', PARAMS) is None and DP.passport_for(TV, 'x', 'торшер', {'Диаметр': '40'}) is None
    finally:
        DP.set_source(None)


def test_karta_bez_eid_ne_padaet_i_pasport_ne_vklyuchaet():
    """Z358: карточка без `eid` (самопроверки, ручные карточки) — не KeyError. Правила выкл → None; вкл → `{}` (fail-closed: значение правила не принято),
    база не читается; боевой путь (eid есть) не меняется."""
    import room_catalog as RC
    import hall_catalog as HC
    o = {'mid': MID, 'name': NAME, 'params': PARAMS}                       # eid нет
    R = {'dims_as': {}, 'bed_roles': (), 'dims_flat': {'стул': {}}}
    boom = lambda: (_ for _ in ()).throw(AssertionError('база прочитана для карточки без eid'))  # noqa: E731
    DP.set_source(boom)
    try:
        DR._PARSER_RULES = None
        assert DP.passport_of(o, 'стул') is None                          # правила выкл
        assert RC.dims_of(o, 'стул', R)['w'] is None
        with _Switch(True):
            DP.set_source(boom)
            assert DP.passport_of(o, 'стул') == {}                         # вкл, паспорта нет → не принимать
            assert DP.passport_for(MID, None, 'стул', PARAMS) == {} and DP.passport_for(MID, '', 'стул', PARAMS) == {}
            assert RC.dims_of(o, 'стул', R)['w'] is None                   # ось w из ширины габаритной не принята без паспорта
            assert HC.dims_of(o, 'стул', R)['w'] is None
            DP.set_source(lambda: {(MID, 'x'): {'w': 50.0}})
            assert DP.passport_of(dict(o, eid='x'), 'стул') == {'w': 50.0}  # с eid — как раньше
            assert RC.dims_of(dict(o, eid='x'), 'стул', R)['w'] == 50.0
    finally:
        DP.set_source(None)
        DR._PARSER_RULES = None


def test_copied_d_ne_zavisit_ot_pravil():
    import room_bindings as RB
    pol = RB.policy()
    p_len = {'Размеры: Длина габаритная': '49см', 'Размеры: Ширина габаритная': '49см', 'Размеры: Высота габаритная': '82см'}
    cat = [{'w': 49.0, 'd': 49.0, 'h': 82.0}]
    base = (RB.copied_d(MID, NAME, p_len, 'стул', cat, pol), RB.copied_d(MID, NAME, PARAMS, 'стул', cat, pol))
    with _Switch(True):
        assert (RB.copied_d(MID, NAME, p_len, 'стул', cat, pol), RB.copied_d(MID, NAME, PARAMS, 'стул', cat, pol)) == base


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
