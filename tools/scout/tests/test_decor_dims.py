"""Настольный декор: правило размеров по типу — одно на сборку вариантов и ленту замен (T-20261208-07). Без сети, базы и модели.

Владелец (TG 4528 п.3, 4530): ваза круглая — диаметр = ширина = глубина; есть только высота — в список с ценой не идёт; правило —
настройкой по типу (`rules/demo-swap.json:decor_dims`), не условием в коде.
    ~/venvs/scout/bin/python tools/scout/tests/test_decor_dims.py"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'services', 'planner-solver'))   # CI: draft_render держит путь DEV-машины
fails = 0


def check(name, cond, info=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {info}' if info and not cond else ''))
    fails += 0 if cond else 1


import decor_dims as DD  # noqa: E402
import demo_swap_pool as DSP  # noqa: E402
import flat215_demo as F  # noqa: E402
import catalog_media as CM  # noqa: E402

CM._CACHE = {}   # каталог — без базы: `media()` отдаёт None, размеры берутся из самой карточки теста

# 1) настройка покрывает все типы настольного декора — новый тип без строки не пройдёт молча
check('строка правила есть у каждого типа декора', set(DD.RULES) == F.DECOR_ROLES, str(set(DD.RULES) ^ F.DECOR_ROLES))
check('сцене нужны все три размера — правило их и требует', all(set(r['need']) == {'w', 'd', 'h'} for r in DD.RULES.values()))

# 2) само правило
only_h = {'name': 'Ваза 28 см', 'w': None, 'd': None, 'h': 28, 'dia': None}
check('только высота — не берём', DD.sized('ваза', only_h) is None)
round_ = DD.sized('ваза', {**only_h, 'dia': 14})
check('круглая: диаметр = ширина = глубина', bool(round_) and (round_['w'], round_['d'], round_['h']) == (14, 14, 28), str(round_))
check('без высоты — не берём', DD.sized('ваза', {'w': 14, 'd': 14, 'h': None}) is None)
check('ширину в глубину не переносим', DD.sized('ваза', {'w': 14, 'd': None, 'h': 28}) is None)
check('номер экземпляра не в счёт', DD.sized('ваза 2', only_h) is None)
check('некруглому типу диаметр не размер', DD.sized('часы', {'w': None, 'd': None, 'h': 30, 'dia': 30}) is None)
sofa = {'w': None, 'd': None, 'h': None}
check('не настольный декор правило не трогает', DD.sized('диван', sofa) is sofa and DD.sized('подушка', sofa) is sofa)

# 3) список варианта гостиной
card = {'mid': 1, 'eid': 'v', 'name': 'Ваза', 'price': 2599, 'img': '//i/v.jpg', 'url': 'https://s/v', 'h': 28}
keep = (F._basis, F._pack_of, F._msid, F.scene_dims)
F._basis, F._pack_of, F._msid = lambda *a: 'feed', lambda *a: 1, lambda s: s
F.scene_dims = lambda sid, dims: dict(dims)   # привязки моделей читаются из базы — тесту они не нужны
try:
    unknown = []
    rows = F.set_decor({'ваза': dict(card), 'ваза 2': {**card, 'eid': 'r', 'dia': 14}}, unknown, 'set7')
    check('в списке с ценой — только ваза с размерами', [x['role'] for x in rows] == ['ваза 2'], str(rows))
    check('у неё ширина и глубина из диаметра', bool(rows) and (rows[0]['sku']['w'], rows[0]['sku']['d']) == (14, 14), str(rows))
    check('отброшенная названа в dims_unknown', [x['role'] for x in unknown] == ['ваза'], str(unknown))
    check('в списке нет list_only', not any(x.get('list_only') for x in rows))

    # 4) лента замен — то же правило
    check('лента: ваза с одной высотой не предлагается', F.set_feed_row('ваза', dict(card), 'сканди') is None)
finally:
    F._basis, F._pack_of, F._msid, F.scene_dims = keep

# 5) пул каталога: настройка некруглого типа доходит до запроса; у сегодняшних ролей пула запрос прежний
check('все декор-роли пула круглые — запрос без добавки', DD.sql_not_round(DSP.ROLES) == '')
check('некруглая роль в пуле требует ширину и глубину', "p.cat_role not in ('часы')" in DD.sql_not_round(('диван', 'часы')))

# 6) правило не продублировано: обе сборки зовут одну функцию
for mod in ('flat215_demo.py', 'demo_room.py'):
    tree = ast.parse(open(os.path.join(HERE, '..', mod), encoding='utf-8').read())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'sized']
    check(f'{mod}: размеры декора — через decor_dims.sized', bool(calls))

print('ИТОГ:', 'все проверки пройдены' if not fails else f'провалено {fails}')
sys.exit(1 if fails else 0)
