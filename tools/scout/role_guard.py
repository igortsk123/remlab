"""Z1730: роль от модели не должна противоречить роли каталога (P-034, дефект «ГАРДЕРОБНАЯ СИСТЕМА ТИТАН-GS → ШКАФ»).

Дефект: у hoff.ru категория «гардеробная система» / «вешалка» (role_feed), а модель отвечает role «шкаф» — товар попадает в пул шкафов
(`candidates.py` берёт model.role), под него строится закрытый корпус, которого на фото нет (открытая стойка/рейл/полки).
Правило: если роль каталога (role_feed) входит в `rules/role-feed-guard.json:pravila[].role_feed`, а ответ модели — в `zapret`, роль = `podstavit`
(«другое» — честное «не для гостиной/не корпусная»; так модель отвечает у большинства таких товаров, 128 из 130 у вешалок, 46 из 95 у систем).
Z1760 (уточнение по Z1748, глазом 44 товара): в категории «гардеробная система» есть настоящие шкафы («Угловой шкаф 1-дверный Оскар Мун» —
закрытый, с дверцей), их правило портило. У правила появилось необязательное условие `nazvanie_soderzhit` — правило для «гардеробной системы»
применяется, только если в НАЗВАНИИ товара есть «систем» (без учёта регистра); у «вешалки» условия нет (прежнее поведение). Названия нет — условие
не выполнено, роль модели не трогаем (осторожно: лучше пропустить, чем испортить настоящий шкаф).
Один код на все пути записи (sync, batch, Azure): вызывается из `enrich.save`. Номеров товаров нет — только роль каталога и слово в названии. Рубильник `vklyucheno` ВЫКЛ."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(HERE, 'rules', 'role-feed-guard.json')


def load_rules(path: str | None = None) -> dict:
    with open(path or RULES_PATH, encoding='utf-8') as f:
        return json.load(f)


def _name_ok(p: dict, name: str | None) -> bool:
    """Условие по названию (Z1760): нет `nazvanie_soderzhit` — выполнено всегда; есть — нужно название с любой из подстрок (регистр не важен)."""
    need = p.get('nazvanie_soderzhit')
    if not need:
        return True
    low = (name or '').lower()
    return bool(low) and any(s.lower() in low for s in need)


def fix_role(role_feed: str | None, role_model: str | None, rules: dict | None = None, name: str | None = None) -> str | None:
    """Роль после правила; рубильник выключен, роли нет, правило не подошло или названия нет при условии по названию — роль модели без изменений."""
    rules = rules if rules is not None else load_rules()
    if not rules.get('vklyucheno') or not role_feed or not role_model:
        return role_model
    for p in rules.get('pravila', []):
        if role_feed in p['role_feed'] and role_model in p['zapret'] and _name_ok(p, name):
            return p['podstavit']
    return role_model


def guard(r0: dict, m: dict, rules: dict | None = None, name: str | None = None) -> dict:
    """Копия ответа модели `m` с исправленной ролью; прежняя роль — в `role_do_pravila` (видно, чем разошлись). `m` не меняется.
    `name` — название товара (`it['name']`), нужно правилам с условием по названию."""
    new = fix_role((r0 or {}).get('role_feed'), (m or {}).get('role'), rules, name)
    if new == (m or {}).get('role'):
        return m
    out = dict(m)
    out['role_do_pravila'] = m.get('role')
    out['role'] = new
    return out
