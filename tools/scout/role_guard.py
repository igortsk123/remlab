"""Z1730: роль от модели не должна противоречить роли каталога (P-034, дефект «ГАРДЕРОБНАЯ СИСТЕМА ТИТАН-GS → ШКАФ»).

Дефект: у hoff.ru категория «гардеробная система» / «вешалка» (role_feed), а модель отвечает role «шкаф» — товар попадает в пул шкафов
(`candidates.py` берёт model.role), под него строится закрытый корпус, которого на фото нет (открытая стойка/рейл/полки).
Правило: если роль каталога (role_feed) входит в `rules/role-feed-guard.json:pravila[].role_feed`, а ответ модели — в `zapret`, роль = `podstavit`
(«другое» — честное «не для гостиной/не корпусная»; так модель отвечает у большинства таких товаров, 128 из 130 у вешалок, 46 из 95 у систем).
Один код на все пути записи (sync, batch, Azure): вызывается из `enrich.save`. Номеров товаров нет — только роль каталога. Рубильник `vklyucheno` ВЫКЛ."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(HERE, 'rules', 'role-feed-guard.json')


def load_rules(path: str | None = None) -> dict:
    with open(path or RULES_PATH, encoding='utf-8') as f:
        return json.load(f)


def fix_role(role_feed: str | None, role_model: str | None, rules: dict | None = None) -> str | None:
    """Роль после правила; рубильник выключен, роли нет или правило не подошло — роль модели без изменений."""
    rules = rules if rules is not None else load_rules()
    if not rules.get('vklyucheno') or not role_feed or not role_model:
        return role_model
    for p in rules.get('pravila', []):
        if role_feed in p['role_feed'] and role_model in p['zapret']:
            return p['podstavit']
    return role_model


def guard(r0: dict, m: dict, rules: dict | None = None) -> dict:
    """Копия ответа модели `m` с исправленной ролью; прежняя роль — в `role_do_pravila` (видно, чем разошлись). `m` не меняется."""
    new = fix_role((r0 or {}).get('role_feed'), (m or {}).get('role'), rules)
    if new == (m or {}).get('role'):
        return m
    out = dict(m)
    out['role_do_pravila'] = m.get('role')
    out['role'] = new
    return out
