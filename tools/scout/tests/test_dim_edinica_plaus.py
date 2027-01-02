#!/usr/bin/env python3
"""Z4542: единица «plaus → мм» принимается только со вторым подтверждением (tools/scout/dim_resolver.py, ступень 4).

Ошибка ×10 (сверка Z4514): высота подвеса 157–225 см читалась как 15,7–22,5 см, потому что «>150 и /10 правдоподобно» считалось
доказательством мм. Теперь: явная единица в названии/описании → она; признак подвеса (люстра, h) → см и ветка `-suspension`;
см невозможны с запасом или остальные оси карточки тоже только в мм → мм; иначе ось пустая, `prichina: unit-ne-podtverzhdena`.
Числа фикстур — с четырёх проверенных карточек (без id товаров). Без сети и базы:  python3 tools/scout/tests/test_dim_edinica_plaus.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ['SCOUT_PRIORS_PATH'] = os.path.join(HERE, 'fixtures', 'unit-priors-mini.json')
sys.path.insert(0, os.path.dirname(HERE))
import dim_resolver as DR  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  OK  ' if cond else '  FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def h(name, params, role, desc=None, mid=99272):
    dims, ev, summ = DR.resolve(mid, name, params, role, desc)
    return dims, ev, summ


# 1) четыре карточки Z4514: высота подвеса в см, а не мм → высота не пишется как размер, вылет с числом в см
d, ev, _ = h('Люстра подвесная Модель А', {'Высота': '225'}, 'люстра', desc='Люстра потолочная, высота – 225 см, цоколь E14')
ok('225 см в описании → см, ветка suspension, cm=225', d['h'] is None and ev['h']['source'] == 'desc-suspension' and ev['h']['cm'] == 225.0, str(ev['h']))
d, ev, _ = h('Подвесной светильник Б', {'Высота': '165', 'Высота максимальная': '165 см'}, 'люстра')
ok('«Высота максимальная» → см, suspension, cm=165', d['h'] is None and ev['h']['source'] == 'pendant-suspension' and ev['h']['cm'] == 165.0, str(ev['h']))
d, ev, _ = h('Подвесной светильник В', {'Высота': '169,5', 'Высота максимальная': '169,5 см'}, 'люстра')
ok('169,5 с «Высота максимальная» → cm=169.5', d['h'] is None and ev['h']['source'] == 'pendant-suspension' and ev['h']['cm'] == 169.5, str(ev['h']))
d, ev, _ = h('Люстра подвесная Г', {'Высота': '157'}, 'люстра', desc='Люстра, высота – 1570 мм, 12 ламп')
ok('«1570 мм» при сыром 157 → 157 см (suspension), не 15,7', d['h'] is None and ev['h']['source'] == 'desc-suspension' and ev['h']['cm'] == 157.0, str(ev['h']))
d, ev, _ = h('Люстра Д', {'Высота': '200', DR.DROP_ADJ_KEY: 'да'}, 'люстра')
ok('«Регулируемая высота» → см (suspension)', ev['h']['source'] == 'pendant-suspension' and ev['h']['cm'] == 200.0, str(ev['h']))
d, ev, _ = h('Люстра Е', {'Высота': '180', DR.DROP_CHAIN_KEY: '120 см'}, 'люстра')
ok('«Длина цепи» → см (suspension)', ev['h']['source'] == 'pendant-suspension', str(ev['h']))

# 2) без подтверждения мм молча не выбирается: ось пустая, причина названа, кандидат виден
d, ev, summ = h('Люстра Ж', {'Высота': '200'}, 'люстра')
ok('люстра h 200 без признаков → ось пустая, «единица не подтверждена»',
   d['h'] is None and ev['h']['source'] == 'unresolved' and ev['h'].get('prichina') == 'unit-ne-podtverzhdena' and ev['h'].get('kandidat_mm_cm') == 20.0, str(ev['h']))
ok('…и в сводке это unresolved, не мм', 'unresolved:1' in (summ or '') and '-mm' not in (summ or ''), str(summ))
d, ev, _ = h('Ваза З', {'Высота': '130'}, 'ваза')
ok('ваза h 130 одна, без подтверждения → не мм', d['h'] is None and ev['h'].get('prichina') == 'unit-ne-podtverzhdena', str(ev['h']))

# 3) мм со вторым подтверждением остаётся мм
d, ev, _ = h('Люстра подвесная', {'Высота': '780'}, 'люстра')
ok('люстра 780: см невозможны (> потолка подвеса) → 78 мм-plaus', d['h'] == 78.0 and ev['h']['source'] == 'plaus' and ev['h']['unit'] == 'mm', str(ev['h']))
d, ev, _ = h('Стеллаж', {'Ширина': '1200'}, 'стеллаж', mid=116933)
ok('стеллаж w 1200: см невозможны → 120 мм-plaus', d['w'] == 120.0 and ev['w']['unit'] == 'mm', str(ev['w']))
d, ev, _ = h('Ваза И', {'Высота': '130', 'Ширина': '80'}, 'ваза', mid=116933)
ok('ваза h 130 + w 80 (обе только в мм) → 13 и 8 мм', d['h'] == 13.0 and d['w'] == 8.0 and ev['h']['source'] == 'plaus', str(ev))
d, ev, _ = h('Ваза К', {'Высота': '130', 'Ширина': '25 см'}, 'ваза', mid=116933)
ok('ваза h 130, но w «25 см» (см) → h не мм', d['h'] is None and ev['h'].get('prichina') == 'unit-ne-podtverzhdena' and d['w'] == 25.0, str(ev))
d, ev, _ = h('Ваза К2', {'Высота': '130', 'Ширина': '80', 'Глубина': '25 см'}, 'ваза', mid=116933)
ok('ваза: одна ось только мм (80), другая явно в см → противоречие, h не мм', d['h'] is None and ev['h'].get('prichina') == 'unit-ne-podtverzhdena', str(ev['h']))
d, ev, _ = h('Люстра П', {'Высота': '400'}, 'люстра')
ok('люстра h 400 без признаков: подвес до 6 м бывает → мм не принимаем (потолок — PENDANT_MAX_CM, не 2×150)', d['h'] is None and ev['h'].get('prichina') == 'unit-ne-podtverzhdena', str(ev['h']))
d, ev, _ = h('Ваза Л', {'Высота': '130'}, 'ваза', desc='Ваза керамическая, высота 130 мм')
ok('явные мм в описании → 13 см (source desc)', d['h'] == 13.0 and ev['h']['source'] == 'desc' and ev['h']['unit'] == 'mm', str(ev['h']))

# 4) не сломано и не лишнее
d, ev, _ = h('Люстра Каскад', {'Высота': '230 см'}, 'люстра')
ok('явные «230 см» в значении → прежняя ветка param-suspension', ev['h']['source'] == 'param-suspension' and ev['h']['cm'] == 230.0, str(ev['h']))
d, ev, _ = h('Люстра М', {'Высота': '120'}, 'люстра', desc='высота – 225 см')
ok('число описания не совпало с сырым → описание не трогает (120 см)', d['h'] == 120.0 and ev['h']['unit'] == 'cm' and 'suspension' not in ev['h']['source'], str(ev['h']))
d, ev, _ = h('Бра Н', {'Высота': '200', 'Высота максимальная': '200 см'}, 'бра')
ok('признак подвеса только для люстры: бра 200 → не suspension', 'suspension' not in ev['h']['source'], str(ev['h']))
d, ev, _ = h('Люстра О', {'Высота': '700', 'Высота максимальная': '700 см'}, 'люстра')
ok('выше PENDANT_MAX_CM признак подвеса не действует (700 → мм, см невозможны)', ev['h']['source'] != 'pendant-suspension', str(ev['h']))
ok('desc_unit: другая ось не путается (ширина 225 см при h 225)', DR.desc_unit('h', 225.0, 'ширина – 225 см') is None)

print('test_dim_edinica_plaus: ' + ('OK' if not bad else f'FAIL ({bad})'))
sys.exit(1 if bad else 0)
