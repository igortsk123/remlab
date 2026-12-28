"""Какие комнаты задела правка агента — одно место (Z177, зона Д2; контракт `kontrakt-d2.md`).

Раньше то же считалось внутри `conveyor.EditRebuild.__init__` (`dirty`: `room_edits.dirty_keys ∪ opening_edits.dirty_rooms`) и переводилось в id страницы
в `_progress_init` (`prog_kind`). Теперь это три чистые функции — их зовут конвейер (`dirty`, ход), публикация версии (`affectedRooms`) и тесты:

  * `dirty_keys(done_edits, done_ops, result)`  → {(панель, id плана)} — ДО сборки: по нему стадии берут повтор незатронутого;
  * `page_rooms(dirty, cur, bedroom_kind)`      → {id страницы: 'living'|'bedroom'|'other'} — ПОСЛЕ первой версии (`cur`): то, что было `prog_kind`;
  * `affected(result, done_edits, done_ops, cur=None, confirm=False)` → итог: `rooms` (id страницы, `None` до `cur`), `keys`, `why`, `cause`.

Без ввода-вывода и новых зависимостей. Для тех же входов `dirty_keys` и `page_rooms` дают РОВНО прежнее (замок — `tests/floorplan/test_affected_rooms.py`).
`cause` — слова решения директора № 6 (`edit_room|edit_opening|recompute`; `upload` ставит конвейер при загрузке, не эта функция).
"""
from __future__ import annotations

import opening_edits as OE
import room_edits as RE

BEDROOM = 'bedroom'

# Стабильный словарь причин `why` (журнал и тесты; на публикацию идут только `rooms` и `cause`).
WHY = ('name', 'purpose', 'dims', 'contour', 'dims_ok', 'removed', 'split', 'opening', 'neighbor_opening')


def dirty_keys(done_edits: list, done_ops: list, result: dict) -> set:
    """Комнаты (панель, id плана), что нужно пересобрать: правленые комнаты + обе стороны стены с правленым проёмом. Ровно прежняя формула конвейера."""
    return RE.dirty_keys(done_edits) | OE.dirty_rooms(result, done_ops)


def page_ids(dirty: set, cur: dict | None, bedroom_kind: str = BEDROOM) -> list:
    """[(ключ (панель, id плана), id страницы, вид)] по собранной версии `cur`; порядок — как у прежнего `_progress_init`. Нет версии — пусто."""
    if not cur:
        return []
    page_kind = {a.get('id'): a.get('kind') for a in cur.get('apartment_rooms') or []}   # вид — и по списку комнат страницы
    out = []
    for p in (cur.get('trial') or {}).get('panels') or []:
        for r in p.get('rooms') or []:
            key = (p.get('id'), str(r.get('src_id')))
            if key not in dirty or not r.get('id'):
                continue
            kind = 'living' if r['id'] == 'living' else 'bedroom' if (r.get('kind') or page_kind.get(r['id'])) == bedroom_kind else 'other'
            out.append((key, r['id'], kind))
    return out


def page_rooms(dirty: set, cur: dict | None, bedroom_kind: str = BEDROOM) -> dict:
    """{id страницы: 'living'|'bedroom'|'other'} — прежний `EditRebuild.prog_kind`."""
    return {rid: kind for _key, rid, kind in page_ids(dirty, cur, bedroom_kind)}


def _edit_why(e: dict) -> list:
    """Причины по полям правки комнаты (как их применяет `room_edits.apply`): контур главнее габаритов; «размеры верны» — только флаг."""
    why = []
    if e.get('removed') is True:
        return ['removed']
    if e.get('split'):
        why.append('split')
    if str(e.get('name') or '').strip():
        why.append('name')
    if e.get('kind') in RE.KINDS:
        why.append('purpose')
    ct, w, d = e.get('contour'), e.get('wCm'), e.get('dCm')
    if isinstance(ct, list) and len(ct) >= 3:
        why.append('contour')
    elif isinstance(w, (int, float)) and isinstance(d, (int, float)) and w > 0 and d > 0:
        why.append('dims')
    elif e.get('dimsOk') is True:
        why.append('dims_ok')
    return why


def _opening_why(result: dict, done_ops: list) -> dict:
    """{(панель, id плана): 'opening'|'neighbor_opening'} — по той же геометрии, что `OE.dirty_rooms`: ближайшая к проёму комната — своя, остальные у стены — соседние."""
    pans = {p.get('id'): p for p in result.get('panels') or []}
    out = {}
    for e, pid, pts in done_ops:
        if e.get('built'):
            continue
        hit = []
        for r in (pans.get(pid) or {}).get('rooms') or []:
            dist = min((OE.wall_dist(r, p) for p in pts), default=None)
            if dist is not None and dist <= OE.TOUCH_CM:
                hit.append((dist, (pid, str(r['id']))))
        for i, (_dist, key) in enumerate(sorted(hit, key=lambda t: t[0])):
            tag = 'opening' if i == 0 else 'neighbor_opening'
            if out.get(key) != 'opening':
                out[key] = tag
    return out


def affected(result: dict, done_edits: list, done_ops: list, cur: dict | None = None, confirm: bool = False, bedroom_kind: str = BEDROOM) -> dict:
    """Итог: {'rooms': [id страницы] | None, 'keys': [(панель, id плана)], 'why': {ключ или id страницы: [причины]}, 'cause': …, 'labels_only': [ключи]}.
    `labels_only` — комнаты, где менялась ТОЛЬКО подпись (имя без вида и размеров): подсказка конвейеру (a4), что мебель и кадры пересобирать не нужно (спор Д2-1).

    `rooms` — `None`, пока нет собранной версии `cur` (id страницы до неё неизвестны); `why` — по id страницы, если `cur` есть, иначе по ключу.
    `cause`: есть правки комнат → `edit_room` (даже вместе с проёмами); только проёмы → `edit_opening`; ни того ни другого → `recompute`
    («Подтвердить» без правок, перечитать план)."""
    dirty = dirty_keys(done_edits, done_ops, result)
    why: dict = {}
    for e, pid, rid in done_edits:
        if not e.get('built'):
            why.setdefault((pid, str(rid)), []).extend(w for w in _edit_why(e) if w not in why.get((pid, str(rid)), []))
    for key, tag in _opening_why(result, done_ops).items():
        why.setdefault(key, [])
        if tag not in why[key]:
            why[key].append(tag)
    rows = page_ids(dirty, cur, bedroom_kind)
    if cur:
        rooms = sorted({rid for _key, rid, _kind in rows})
        by_page: dict = {}
        for key, rid, _kind in rows:
            by_page.setdefault(rid, [])
            by_page[rid].extend(w for w in why.get(key, []) if w not in by_page[rid])
        why_out = by_page
    else:
        rooms, why_out = None, dict(why)
    rooms_edited = any(not e.get('built') for e, _p, _r in done_edits)
    ops_edited = any(not e.get('built') for e, _p, _pts in done_ops)
    cause = 'edit_room' if rooms_edited else 'edit_opening' if ops_edited else 'recompute'
    labels_only = sorted(k for k in dirty if why.get(k) == ['name'])             # комнаты, где изменилась только подпись (мебель, камеры, фото от неё не зависят)
    return {'rooms': rooms, 'keys': sorted(dirty), 'why': why_out, 'cause': cause, 'labels_only': labels_only}
