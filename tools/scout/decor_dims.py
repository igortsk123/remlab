"""РАЗМЕРЫ НАСТОЛЬНОГО ДЕКОРА — ПРАВИЛО ПО ТИПУ (T-20261208-07, владелец TG 4528/4530).

ЗАЧЕМ. Мебель без размеров в сцену и в цену не идёт (`flat215_demo._dims_of`), а декор шёл в список с ценой без проверки: ваза с
одной высотой стояла в цене, в 3D её не было, и сторож «в цене — в 3D» (`priced_vs_3d.py`) не выпускал витрину.

ПРАВИЛО — данные, не код: `rules/demo-swap.json:decor_dims`, строка на тип. `round` — диаметр служит шириной и глубиной
(как у мебели: только диаметр, ширину в глубину не переносим); `need` — без каких размеров товар не идёт ни в цену, ни в замены.
Одна функция на сборку вариантов (гостиная — `flat215_demo`, комнаты — `demo_room`) и на ленту замен (`set_feed_row`,
`demo_swap_pool`). Тип без строки — не настольный декор, правило его не трогает.
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, 'rules', 'demo-swap.json'), encoding='utf-8') as _f:
    RULES = {k: v for k, v in json.load(_f)['decor_dims'].items() if not k.startswith('_')}


def rule(role: str | None) -> dict | None:
    """Правило типа; номер экземпляра («ваза 2») не в счёт."""
    return RULES.get(re.sub(r'\s+\d+$', '', role or ''))


def sized(role: str | None, sku: dict) -> dict | None:
    """Товар с размерами по правилу его типа, или None — в цену и в замены не берём. Не настольный декор — тот же объект."""
    r = rule(role)
    if r is None:
        return sku
    w, d = sku.get('w'), sku.get('d')
    if r['round'] and sku.get('dia') and not (w and d):
        w = d = sku['dia']
    got = {'w': w, 'd': d, 'h': sku.get('h')}
    if not all(got[k] for k in r['need']):
        return None
    return sku if (w, d) == (sku.get('w'), sku.get('d')) else dict(sku, w=w, d=d)


def sql_not_round(roles) -> str:
    """Условие для запроса пула каталога: у некруглых типов диаметр за ширину и глубину не принимаем. Таких ролей в пуле нет —
    пустая строка (запрос не меняется)."""
    strict = [x for x in roles if x in RULES and not RULES[x]['round']]
    if not strict:
        return ''
    lit = ','.join("'" + x.replace("'", "''") + "'" for x in strict)
    return f'\n     and (p.cat_role not in ({lit}) or (p.w_cm is not null and p.d_cm is not null))'
