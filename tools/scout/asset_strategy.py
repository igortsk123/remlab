#!/usr/bin/env python3
"""Единственный загрузчик канона стратегий ассета (rules/asset-strategies.json).

Дыра 30.08: правило «ковёр без меша» жило в трёх разошедшихся списках, и flat215-источник
его обошёл — ковёр уехал в Hunyuan. Теперь канон один; каждый потребитель импортирует
ЭТОТ модуль, а воркер дополнительно пересчитывает стратегию сам (страховка до траты GPU).
"""
import json
import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
# Канон ищем в двух местах: `rules/` (раскладка внутри образа воркера) и плоским файлом рядом
# с модулем (так он лежит в репозитории). Жёсткий единственный путь ронял ЛЮБОЙ вызов
# strategy() на дев-машине с FileNotFoundError — а это первый шаг каждого прогона (31.08).
_PATHS = [os.path.join(_HERE, 'rules', 'asset-strategies.json'),
          os.path.join(_HERE, 'asset-strategies.json')]
_CACHE = None


def _load() -> dict:
    global _CACHE
    if _CACHE is None:
        for p in _PATHS:
            if os.path.exists(p):
                _CACHE = json.load(open(p, encoding='utf-8'))
                return _CACHE
        raise FileNotFoundError(f'канон стратегий не найден: {_PATHS}')
    return _CACHE


def base_role(role: str | None) -> str:
    """«кресло 3» → «кресло», но «стол обеденный» ОСТАЁТСЯ собой: срезается только
    ЧИСЛОВОЙ суффикс (Codex q27: split-по-пробелу ломал составные роли)."""
    return re.sub(r'\s+\d+$', '', (role or '').strip())


def strategy(role: str | None) -> str:
    r = _load()['roles']
    return r.get(base_role(role), r.get('_default', 'hunyuan3d'))


NO_3D_LINE = '{role} — не 3D (слово владельца), пропущен'


def no_3d_roles() -> set:
    """Роли, которые НИКОГДА не уходят в 3D-генерацию и покраску (`no_3d_roles` канона: ковёр, картина — слово владельца TG 4964/4611). Ключа нет — пусто."""
    return {base_role(r).lower() for r in (_load().get('no_3d_roles') or ())}


def is_no_3d(role: str | None) -> bool:
    return bool(role) and base_role(role).lower() in no_3d_roles()


def drop_no_3d(items, role_of, key_of=str, say=print) -> tuple[list, dict]:
    """ОДИН вход-сторож «ковёр — не 3D» для всех путей генерации формы и покраски: из `items` убирает товары запрещённых ролей (`no_3d_roles`), на каждого пишет строку
    `NO_3D_LINE` + ключ, возвращает (оставшиеся, итог `{'no_3d_skipped': N, 'no_3d_by_role': {роль: n}, 'no_3d_keys': [...]}`) — итог кладут в итог прогона.
    `role_of(item)` — роль товара из того, что есть у входа (строка входа, каталог, БД); роли нет (None/'') — товар остаётся (стратегию такой роли решает `strategy`)."""
    keep, keys, by = [], [], {}
    for it in items:
        role = role_of(it)
        if is_no_3d(role):
            r = base_role(role)
            say(f'{NO_3D_LINE.format(role=r)}: {key_of(it)}')
            keys.append(str(key_of(it)))
            by[r] = by.get(r, 0) + 1
        else:
            keep.append(it)
    return keep, {'no_3d_skipped': len(keys), 'no_3d_by_role': by, 'no_3d_keys': keys}


def mesh_strategies() -> tuple:
    """Стратегии, которые дают роли 3D-модель (`mesh_strategies` канона): лёгкая копия на /rt/ и показ в галерее мешей — вместо
    литерала `== 'hunyuan3d'` у потребителей (T-20261120-150/1). Ключа нет — прежнее поведение: только `hunyuan3d`."""
    return tuple(_load().get('mesh_strategies') or ('hunyuan3d',))


def has_mesh(role: str | None) -> bool:
    return strategy(role) in mesh_strategies()


def painted_source() -> dict:
    """Источник «крашеная модель» (`painted_source` канона): source в manifest.json склада, store, значения поля guard."""
    return dict(_load()['painted_source'])


def policy_version() -> int:
    return int(_load().get('policy_version', 0))


def roles_with(strategy_name: str) -> set:
    """Роли канона с этой стратегией (`cutout` — мягкое и настенное, demo-24 `flat215_demo.soft_roles`)."""
    return {r for r, s in _load()['roles'].items() if s == strategy_name and not r.startswith('_')}


# НАСТОЛЬНЫЙ ДЕКОР СРЕДИ `cutout` (часы стоят на столешнице, как ваза, — `flat215_demo.DECOR_ROLES`): в «без места в 3D» не входит
_TABLETOP_CUTOUT = {'часы'}


def soft_roles() -> set:
    """МЯГКОЕ БЕЗ МЕСТА В 3D (demo-24, владелец 23.10): подушка, шторы, плед, покрывало (и настенная полка) — стратегия `cutout`,
    кроме настольного декора. Одно правило на экспорт (`flat215_demo.soft_roles` → `rules.soft_roles` страницы), сцену сервера
    (`draft_render.decor_layout` их не ставит) и «Улучшить фото» (`improve_mode.soft_items` — в запрос словами и фото).
    `soft_until_models` канона — роли, которым меш уже генерируется (hunyuan3d), а показ /demo ещё мягкий, пока его не
    переведут на модели (подушка, ADR-0402, T-20261113-03): генерация и показ переключаются раздельно."""
    return (roles_with('cutout') | set(_load().get('soft_until_models') or ())) - _TABLETOP_CUTOUT


def non_mesh_roles() -> set:
    """Роли, которым меш НЕ нужен (вклейка плоскостью и вырезка по контуру).

    Заменяет разошедшийся с каноном локальный список `MESH_EXCLUDE`: он жил в
    `mesh_queue.py`, был удалён как третья истина, и три модуля (`mesh_ready`,
    `pipeline_funnel`, `mesh_scheduler`) с тех пор падали на импорте — ночной конвейер
    молча не строил очередь (найдено разбором Codex 01.09).
    """
    return {r for r, s in _load()['roles'].items() if s != 'hunyuan3d'}


# ---------------------------------------------------------------- перед меша (T-20261106-78)
FRONT_KINDS = ('directed', 'by_back', 'none')


def front(role: str | None) -> str:
    """Есть ли у меша роли перед: `directed` | `by_back` (только со спинкой) | `none`. Канон — `front` в
    `rules/asset-strategies.json`. Роли без меша (плоскость, вырезка) — `none`; роль с мешем без записи — `directed`
    (безопаснее проверить ориентацию, чем поставить предмет задом: прихожая до T-78)."""
    r = base_role(role)
    if strategy(r) != 'hunyuan3d':
        return 'none'
    k = (_load().get('front') or {}).get(r, 'directed')
    if k not in FRONT_KINDS:
        raise ValueError(f'asset-strategies.json front[{r!r}] = {k!r}: допустимо {FRONT_KINDS}')
    return k


def is_directed(role: str | None, name: str = '', subtype: str = '') -> bool:
    """Направлен ли этот предмет: по роли, а у `by_back` — по признаку спинки в названии/подтипе (q25)."""
    k = front(role)
    if k == 'by_back':
        return 'спинк' in f'{name} {subtype or ""}'.lower()
    return k == 'directed'


def directed_roles(roles=()) -> set:
    """Направленные роли из карты `front` и переданных ролей (роли комнат — из профилей, их собирает вызывающий:
    нода Salad профилей не видит)."""
    known = set(_load().get('front') or {}) | {base_role(r) for r in roles if r}
    return {r for r in known if not r.startswith('_') and front(r) == 'directed'}


def front_hint(role: str | None) -> str:
    """Признаки сторон для VLM-свидетеля; нет подсказки — имя роли."""
    return (_load().get('front_hints') or {}).get(base_role(role), role or '')


def reserve_roles() -> set:
    """Роли резерва спроса на меши (деньги — отдельное решение от переда; каждая обязана быть directed)."""
    return set(_load().get('reserve_roles') or ())
