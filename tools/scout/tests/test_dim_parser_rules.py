#!/usr/bin/env python3
"""Z308: правило парсера «стул divan.ru: нет «Длина габаритная», есть «Глубина габаритная» → Ш = «Ширина габаритная»» (tools/scout/rules/dim-parser.json,
dim_resolver.parser_rules / applied_parser_rules / dim_keys_for(params) / resolve(passport=)). Рубильник vklyucheno=false по умолчанию. Без БД и сети.

  python3 tools/scout/tests/test_dim_parser_rules.py
"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import dim_resolver as DR  # noqa: E402

RULE = 'stul_shirina_gabaritnaya'
MID = 112923
NAME = 'Стул полубарный divan.ru Энсли Рогожка Серый/Черный'
# карточка как у 30 стульев Z296: глубина и высота есть, «Длины габаритной» нет, «Ширина габаритная» — ширина стула
PARAMS = {'Размеры: Глубина габаритная': '53см', 'Размеры: Ширина габаритная': '50см', 'Размеры: Высота габаритная': '96см'}


def _rules(on: bool) -> dict:
    DR._PARSER_RULES = None
    allr = copy.deepcopy(DR.parser_rules(enabled_only=False))
    allr[RULE]['vklyucheno'] = on
    return allr


class _Switch:
    """Подмена загруженных правил на время теста (рубильник включён/выключен), потом возврат к файлу."""
    def __init__(self, on: bool):
        self.on = on

    def __enter__(self):
        DR._PARSER_RULES = _rules(self.on)

    def __exit__(self, *a):
        DR._PARSER_RULES = None


def test_rubilnik_po_umolchaniyu_vykl():
    DR._PARSER_RULES = None
    r = DR.parser_rules(enabled_only=False)[RULE]
    assert r['vklyucheno'] is False
    assert DR.parser_rules() == {}
    dims, ev, _ = DR.resolve(MID, NAME, PARAMS, 'стул')
    assert dims['w'] is None and dims['d'] == 53.0       # прежний разбор: ширина стула пуста, «Ширина габаритная» не берётся


def test_est_klyuch_shiriny_w_iz_shiriny_gabaritnoj():
    with _Switch(True):
        dims, ev, src = DR.resolve(MID, NAME, PARAMS, 'стул')
        assert dims['w'] == 50.0 and dims['d'] == 53.0 and dims['h'] == 96.0
        assert ev['w']['param_key'] == 'Размеры: Ширина габаритная' and ev['w']['parser_rule'] == RULE
        assert ev['d']['param_key'] == 'Размеры: Глубина габаритная'     # глубина не тронута и не копия ширины
        assert 'rule:' + RULE in src


def test_net_klyucha_ostayotsya_blocked():
    p = {k: v for k, v in PARAMS.items() if k != 'Размеры: Ширина габаритная'}
    with _Switch(True):
        assert DR.applied_parser_rules(MID, 'стул', p) == []
        dims, _, _ = DR.resolve(MID, NAME, p, 'стул')
        assert dims['w'] is None and dims['d'] == 53.0


def test_znachenie_ne_sovpalo_s_pasportom_ne_prinimaetsya():
    with _Switch(True):
        dims, ev, src = DR.resolve(MID, NAME, PARAMS, 'стул', passport={'w': 46.0})      # 50 против 46: 8,7 % > 6 %
        assert dims['w'] is None
        assert ev['w']['source'] == 'rule-rejected-passport' and ev['w']['rejected_cm'] == 50.0 and 'rule-rejected' in src
        dims, ev, _ = DR.resolve(MID, NAME, PARAMS, 'стул', passport={'w': 48.0})        # 50 против 48: 4,2 % ≤ 6 % — принято
        assert dims['w'] == 50.0 and ev['w']['parser_rule'] == RULE
        dims, _, _ = DR.resolve(MID, NAME, PARAMS, 'стул', passport={'d': 99.0})         # паспорт без w — не сверяем, w как есть
        assert dims['w'] == 50.0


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
