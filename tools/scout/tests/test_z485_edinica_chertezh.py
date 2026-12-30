#!/usr/bin/env python3
"""Z485: правило «чертёж принят ⇒ единица ширины и высоты подтверждена» (tools/scout/rules/dim-parser.json#edinica_po_chertezhu, код —
drawing_dims.unit_rule_on / confirm_units, вызывается из overlay). Рубильник vklyucheno=false по умолчанию: выключено — overlay как раньше.
Без БД и сети: кэш чертежей — словарь в тесте.

  python3 tools/scout/tests/test_z485_edinica_chertezh.py
"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import dim_resolver as DR  # noqa: E402
import drawing_dims as DD  # noqa: E402

RULE = 'edinica_po_chertezhu'
SHA = 'cd' * 32
TODAY = '2026-12-30'


def line(view, axis, typ, value, unit='см'):
    return {'view': view, 'axis': axis, 'type': typ, 'value': value, 'unit': unit, 'text': f'{value} {unit}'}


def read(w=342, h=82, d=115, unit='см', with_h=True):
    ls = [line('front', 'horizontal', 'overall', w, unit), line('top', 'vertical', 'overall', d, unit)]
    if with_h:
        ls.append(line('front', 'vertical', 'overall', h, unit))
    return {'configurations': 1, 'lines': ls, 'sha': SHA, 'model': DD.MODEL, 'prompt_ver': DD.PROMPT_VER, 'schema_ver': DD.SCHEMA_VER}


def cache(rd, mid=114667, raw='/upload/x/razmernik.jpg'):
    try:
        url = DD.drawing_url(mid, raw)
    except KeyError:                    # divan.ru и др.: у шага чертежей нет адреса магазина
        url = raw
    return {'reads': {DD.cache_key(SHA): rd}, 'urls': {url: {'sha': SHA, 'at': TODAY}}, 'sku': {}}


def ev0(w=342.0, h=82.0, wsrc='prior', hsrc='prior'):
    return {'w': {'raw': w, 'unit': 'cm', 'source': wsrc, 'unit_source': wsrc, 'param_key': 'Ширина', 'value_source': 'param'},
            'h': {'raw': h, 'unit': 'cm', 'source': hsrc, 'unit_source': hsrc, 'param_key': 'Высота', 'value_source': 'param'}}


def dims0(w=342.0, h=82.0):
    return {'w': w, 'd': None, 'h': h, 'len': None, 'dia': None}


def params(mid=114667, raw='/upload/x/razmernik.jpg'):
    return {DD.PARAM: raw, 'Ширина': '342', 'Высота': '82'} if raw else {'Ширина': '342', 'Высота': '82'}


class On:
    """Включить правило на время теста (подмена загруженных правил), потом вернуть файл."""
    def __init__(self, on=True):
        self.on = on

    def __enter__(self):
        DR._PARSER_RULES = None
        allr = copy.deepcopy(DR.parser_rules(enabled_only=False))
        allr[RULE]['vklyucheno'] = self.on
        DR._PARSER_RULES = allr

    def __exit__(self, *a):
        DR._PARSER_RULES = None


def run(mid=114667, name='Модульный диван Ричмонд Модуль Макс', role='диван', d0=None, e0=None, src0='prior:2', rd=None, raw='/upload/x/razmernik.jpg', **kw):
    return DD.overlay(mid, name, params(mid, raw), role, d0 or dims0(), e0 if e0 is not None else ev0(), src0,
                      cache(rd or read(**kw), mid, raw or '/upload/x/razmernik.jpg'), today=TODAY, eid='1')


def test_rubilnik_po_umolchaniyu_vykl_i_nichego_ne_menyaet():
    DR._PARSER_RULES = None
    assert DR.parser_rules(enabled_only=False)[RULE]['vklyucheno'] is False
    assert DR.parser_rules() == {} or RULE not in DR.parser_rules()
    assert DD.unit_rule_on(114667, 'диван') is False
    dm, ev, src = run()
    assert dm['d'] == 115.0 and src == 'prior:2 drawing:1'          # как до Z485: глубина с чертежа, единицы по-прежнему угаданы
    assert ev['w']['unit_source'] == 'prior' and ev['h']['unit_source'] == 'prior' and ev['d']['source'] == 'drawing'
    assert 'unit_rule' not in ev['w']


def test_mnogomebeli_chertezh_prinyat_edinica_podtverzhdena():
    with On():
        assert DD.unit_rule_on(114667, 'диван') is True
        dm, ev, src = run()
    assert dm == {**dims0(), 'd': 115.0}                            # значения не меняются, кроме глубины с чертежа (как и без правила)
    assert src == 'drawing:3'                                       # prior:2 drawing:1 → drawing:3
    for ax in ('w', 'h'):
        assert ev[ax]['unit_source'] == 'drawing' and ev[ax]['source'] == 'drawing' and ev[ax]['unit_was'] == 'prior'
        assert ev[ax]['value_source'] == 'param' and ev[ax]['unit_rule'] == RULE and ev[ax]['unit_sha'] == SHA


def test_divanboss_chertezh_prinyat_edinica_podtverzhdena():
    with On():
        dm, ev, src = run(mid=114082, name='Угловой диван Босс Классик', d0=dims0(263.0, 96.0), e0=ev0(263.0, 96.0), rd=read(w=263, h=96, d=156))
    assert dm['d'] == 156.0 and src == 'drawing:3' and ev['w']['unit_source'] == 'drawing'


def test_chertezh_ne_prinyat_edinica_ostayotsya():
    with On():
        dm, ev, src = run(d0=dims0(300.0, 82.0), e0=ev0(300.0, 82.0))      # ширина на чертеже 342 ≠ карточка 300 → width-mismatch
    assert dm['d'] is None and src == 'prior:2'
    assert ev['w']['unit_source'] == 'prior' and ev['h']['unit_source'] == 'prior'


def test_net_chertezha_ne_menyaet_nichego():
    with On():
        dm, ev, src = DD.overlay(114667, 'Диван', {'Ширина': '342'}, 'диван', dims0(), ev0(), 'prior:2', cache(read()), today=TODAY, eid='1')
    assert (dm, ev, src) == (dims0(), ev0(), 'prior:2')


def test_konflikt_edinicy_karta_34_cm_chertezh_342_ne_podtverzhdaetsya():
    with On():
        dm, ev, src = run(d0=dims0(34.2, 8.2), e0=ev0(34.2, 8.2))          # карточка прочитана в «см» там, где число — мм (342 мм = 34,2 см)
    assert dm['d'] is None and src == 'prior:2' and ev['w']['unit_source'] == 'prior'


def test_chertezh_v_mm_podtverzhdaet_kartochku_v_cm():
    with On():
        dm, ev, src = run(rd=read(w=3420, h=820, d=1150, unit='мм'))      # подпись в мм: 3420 мм = 342 см = карточка
    assert dm['d'] == 115.0 and src == 'drawing:3' and ev['w']['unit_source'] == 'drawing'


def test_vysota_ne_prochitana_podtverzhdena_tolko_shirina():
    with On():
        dm, ev, src = run(with_h=False)
    assert src == 'prior:1 drawing:2' and ev['w']['unit_source'] == 'drawing' and ev['h']['unit_source'] == 'prior'


def test_divan_ru_i_ne_divan_ne_trogaem():
    with On():
        # divan.ru — не магазин правила и не магазин чертежей: overlay ничего не делает
        assert run(mid=112923, rd=read(), raw='/upload/x/razmernik.jpg')[2] == 'prior:2'
        # другая роль — overlay (чертёж только у диванов) и правило не срабатывают
        assert run(role='кресло')[2] == 'prior:2'
        assert DD.unit_rule_on(112923, 'диван') is False and DD.unit_rule_on(114667, 'кресло') is False


def test_osi_s_edinicej_iz_dannyh_magazina_ne_trogaem():
    with On():
        dm, ev, src = run(e0=ev0(wsrc='param', hsrc='plaus'), src0='param:1 plaus:1')
    assert ev['w']['unit_source'] == 'param' and ev['h']['unit_source'] == 'drawing' and src == 'param:1 drawing:2'


def test_rassinhron_schetchika_ne_podtverzhdaem():
    with On():
        dm, ev, src = run(src0='param:2')                                  # токена prior нет, а в evidence prior — трогать опасно
    assert ev['w']['unit_source'] == 'prior' and src == 'param:2 drawing:1'


def test_otpechatok_pravil_ne_menyaetsya_poka_vykl():
    DR._PARSER_RULES = None
    fp0 = DR.rules_fingerprint()
    with On(True):
        fp1 = DR.rules_fingerprint()
    DR._PARSER_RULES = None
    assert fp0 == DR.rules_fingerprint() and fp0 != fp1                  # выкл — отпечаток прежний; включение его меняет (HASH_VERSION — слово директора)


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
