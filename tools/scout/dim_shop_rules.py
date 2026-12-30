#!/usr/bin/env python3
"""Правила размеров по магазинам — чтение файла данных и сопоставление (Z236; сами числа считает `dim_resolver.shop_rule_dims`).

Файл — `tools/scout/rules/razmery-pravila-magazinov.json` (путь можно сменить `SCOUT_DIM_SHOP_RULES` — для тестов без данных вне git).
Каждое правило выключено (`vkl: false`), пока директор не включит: тогда `resolve` отдаёт то же, что раньше, а отпечаток правил размеров не меняется
(`signature()` пуст). Включённые правила входят в отпечаток → смена `load3.HASH_VERSION` по слову директора.

Режимы `force` (только для сухого прогона и тестов, в боевой разбор не попадает):
    None  — как в файле (vkl);   'all' — считать включёнными все правила;   {id, …} — только названные.

  python3 tools/scout/dim_shop_rules.py --selftest
  python3 tools/scout/dim_shop_rules_dry.py              # сухой прогон по живой выборке (ТОЛЬКО ЧТЕНИЕ базы): сколько sku изменится, примеры
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(HERE, 'rules', 'razmery-pravila-magazinov.json')
TYPES = ('osi_iz_poley', 'razdvizhnoj_a_plus_b', 'ne_brat_trojku')


def path() -> str:
    return os.environ.get('SCOUT_DIM_SHOP_RULES') or DEFAULT_PATH


def load(p: str | None = None) -> dict:
    """→ {id: правило}. Файла нет или он битый — {} (правил нет, разбор прежний); ключи с `_` — комментарии."""
    try:
        with open(p or path(), encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    rules = d.get('pravila') if isinstance(d, dict) else None
    if not isinstance(rules, dict):
        return {}
    return {k: v for k, v in rules.items() if isinstance(v, dict) and not str(k).startswith('_') and v.get('tip') in TYPES}


def pick(rules: dict, force=None) -> dict:
    """Какие из `rules` считаются включёнными: по `vkl` (force=None), все ('all') или названные."""
    if force == 'all':
        return rules
    if force:
        return {k: v for k, v in rules.items() if k in force}
    return {k: v for k, v in rules.items() if v.get('vkl') is True}


def active(force=None, p: str | None = None) -> dict:
    return pick(load(p), force)


def signature(p: str | None = None, rules: dict | None = None) -> str | None:
    """Отпечаток ВКЛЮЧЁННЫХ правил для `dim_resolver.rules_fingerprint`; нет включённых — None (отпечаток прежний)."""
    act = pick(load(p) if rules is None else rules)
    if not act:
        return None
    blob = json.dumps({k: {kk: vv for kk, vv in v.items() if not str(kk).startswith('osnovanie')} for k, v in sorted(act.items())}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def applies_to(rule: dict, mid: int, role: str | None) -> bool:
    """Магазин и роль правила (`roli` — точные, `roli_nachalo` — по началу слова); роль не нужна у правил без списка ролей."""
    if rule.get('magazin') != mid:
        return False
    roli, nach = rule.get('roli'), rule.get('roli_nachalo')
    if roli is None and nach is None:
        return True
    r = (role or '').strip().lower()
    return (bool(roli) and r in roli) or (bool(nach) and any(r.startswith(x) for x in nach))


def model_ok(rule: dict, params: dict) -> bool:
    """Список моделей (пуфы): значение поля `param` должно быть в `znacheniya`; списка нет — модель не ограничена."""
    m = rule.get('modeli')
    if not m:
        return True
    v = re.sub(r'\s+', ' ', str(params.get(m.get('param')) or '')).strip().lower()
    return bool(v) and v in {re.sub(r'\s+', ' ', str(x)).strip().lower() for x in m.get('znacheniya', [])}


def skip_title(mid: int, role: str | None, name: str, force=None) -> str | None:
    """id правила `ne_brat_trojku`, по которому тройку из названия брать нельзя; None — берём как обычно."""
    for rid, r in active(force).items():
        if r['tip'] == 'ne_brat_trojku' and applies_to(r, mid, role) and re.search(r.get('regex', '$^'), name or '', re.I):
            return rid
    return None


def _selftest() -> int:
    bad = 0

    def check(c, m):
        nonlocal bad
        print(('ok   ' if c else 'FAIL ') + m)
        bad += 0 if c else 1
    r = load()
    check(set(r) >= {'mnogomebeli_stul_komod', 'mnogomebeli_puf', 'tvoydom_razdvizhnoj_stol', 'tvoydom_razobrannyj'}, 'в файле все четыре правила Z236')
    check(all(v.get('vkl') is False for v in r.values()), 'все правила выключены по умолчанию')
    check(active() == {} and signature() is None, 'включённых нет → отпечаток прежний (signature=None)')
    check(set(active('all')) == set(r), "force='all' включает все (сухой прогон)")
    check(applies_to(r['tvoydom_razdvizhnoj_stol'], 99272, 'стол садовый') and not applies_to(r['tvoydom_razdvizhnoj_stol'], 99272, 'плед'), 'роль «стол…» по началу слова, плед нет')
    check(not applies_to(r['mnogomebeli_stul_komod'], 114667, 'диван') and applies_to(r['mnogomebeli_stul_komod'], 114667, 'стул'), 'роли стул/комод точные')
    on = {'a': dict(r['mnogomebeli_stul_komod'], vkl=True)}
    check(list(pick(on)) == ['a'] and signature(rules=on) is not None, 'vkl=true → правило активно и есть отпечаток')
    check(signature(rules=on) != signature(rules={'a': dict(on['a'], osi={'w': 'Ширина', 'd': 'Длина', 'h': 'Высота'})}), 'смена содержимого включённого правила меняет отпечаток')
    check(load('/нет/такого/файла.json') == {}, 'файла нет → правил нет')
    sp = {'modeli': {'param': 'Тип габарита', 'znacheniya': ['Пуф BOSS XL Soro']}}
    check(model_ok(sp, {'Тип габарита': 'Пуф BOSS XL Soro'}) and not model_ok(sp, {'Тип габарита': 'Пуф Другой'}) and not model_ok(sp, {}) and model_ok(r['mnogomebeli_puf'], {}), 'modeli: только модель из списка; у пуфа списка нет (Z1644) — любая модель')
    check({'mnogomebeli_stul_komod', 'mnogomebeli_puf', 'divanboss_osi_iz_poley'} <= set(r) and applies_to(r['divanboss_osi_iz_poley'], 114082, 'пуф') and applies_to(r['mnogomebeli_stul_komod'], 114667, 'кресло') and not applies_to(r['divanboss_osi_iz_poley'], 114667, 'пуф'), 'Z1654: правила осей из полей — mnogomebeli (+кресло) и divanboss (114082)')
    check(skip_title(99272, 'стул', 'Стул TC Sweden разобранный 100х41х40', 'all') == 'tvoydom_razobrannyj' and skip_title(99272, 'стул', 'Стул TC Sweden разобранный 100х41х40') is None, 'R1: «разобранный» — только когда правило включено')
    return bad


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(1 if _selftest() else 0)
    print(__doc__)
