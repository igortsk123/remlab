#!/usr/bin/env python3
"""Единый предикат «у товара есть годный меш» + shadow-отчёт покрытия сетов (ADR-0131).

Правило владельца: сеты собираются только из товаров с мешами — вводится ЭТАПНО (q25):
  MESH_GATE_PHASE=off      — предикат никого не режет, отчёта тоже нет;
  MESH_GATE_PHASE=shadow   (СЕЙЧАС, по умолчанию с 17.12.2026, владелец TG 6354) — первая ступень: только отчёт покрытия (`--coverage`, шаг mesh_coverage в refresh_daily), ничего не режет;
  MESH_GATE_PHASE=hard_new — новые сеты не публикуются без мешей (гейт в подборе);
  MESH_GATE_PHASE=rolling / full — по решению владельца после цифр coverage.
Один и тот же предикат обязан использоваться и первичной сборкой, и лечением слотов —
fail-closed в hard-фазах (сейчас первичная сборка идёт мимо _slot_ok, q25).

  ~/venvs/scout/bin/python mesh_ready.py --coverage [--json ФАЙЛ]   # shadow-отчёт по sets3.json (цифры — и в JSON)
  ~/venvs/scout/bin/python mesh_ready.py --shadow     # тень: прежний предикат против `product_photo_current` (T-20261118-04/22; пропало должно быть 0)

Откуда хеш ТЕКУЩЕГО фото — выключатель `rules/mesh-ready.json:photo_current` (по потребителю, `_why` у каждого поля).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from asset_strategy import non_mesh_roles  # noqa: E402
from mesh_queue import db, q  # noqa: E402

RULES = os.path.join(HERE, 'rules', 'mesh-ready.json')

# Кэш по РЕЖИМУ: False — прежний путь (хеш фото из `mesh_demand`), True — через `product_photo_current` (T-20261118-04/22).
_CACHE: dict[bool, dict[str, bool] | None] = {False: None, True: None}
_RULES: dict | None = None

REV_OK = "r.status in ('accepted','generated') and r.origin <> 'legacy-local'"


def rules() -> dict:
    """`rules/mesh-ready.json`; нет файла или он не читается — {} (все выключатели выключены, прежний путь)."""
    global _RULES
    if _RULES is None:
        try:
            _RULES = json.load(open(RULES, encoding='utf-8'))
        except (OSError, ValueError):
            _RULES = {}
    return _RULES


def photo_current_on(consumer: str | None = None) -> bool:
    """Считать готовность по `product_photo_current` (а не по строке спроса `mesh_demand`) для потребителя? Выключатель —
    `rules/mesh-ready.json:photo_current` (по потребителю: `bank_ready`, остальные — `others`); неизвестное/нет поля — False."""
    p = rules().get('photo_current') or {}
    return bool(p.get('bank_ready' if consumer == 'bank_ready' else 'others', False))


SAME_TABLE = 'photo_same_verdict'     # вердикты «фото сменилось, вид тот же» (db/init/107; пишет photo_same_judge.py --sql)


def photo_same_on() -> bool:
    """Z4615: рубильник «ревизия годна и для сменившегося фото, если вид тот же» — `rules/mesh-ready.json:photo_same_verdict.on`. Только строгое `true`; нет файла/поля — ВЫКЛ."""
    return (rules().get('photo_same_verdict') or {}).get('on') is True


def photo_match_sql(base: str, sha_expr: str, on: bool | None = None, same_table: str = SAME_TABLE) -> str:
    """Z4615: ОДНО место условия «ревизия `r` годна для ТЕКУЩЕГО фото». `base` — прежнее условие («хеш в ключе ревизии — префикс текущего `sha_expr`»),
    которое вызывающий собрал как раньше; рубильник ВЫКЛ → возвращается `base` БЕЗ ИЗМЕНЕНИЯ (побайтно прежний SQL). ВКЛ → `base` ИЛИ вердикт 'same' на пару
    хешей: старое фото ревизии (16 знаков из ключа) + ПОЛНЫЙ хеш текущего фото. Сменилось фото ещё раз — хеш другой, вердикт не действует. 'colour'/'other' не годят.
    `on=None` — по рубильнику; `same_table` — чем заменить таблицу (сухой счёт подставляет VALUES). Требует алиас `r` (asset_revisions) у вызывающего."""
    if not (photo_same_on() if on is None else on):
        return base
    return (f"({base} or exists (select 1 from {same_table} v where v.sku = r.sku and v.verdict = 'same' "
            f"and v.old_sha16 = split_part(r.revision_key,'|',2) and v.new_sha = {sha_expr}))")


def revision_current_sql(sku_expr: str, sha_expr: str, pipeline: str | None = None) -> str:
    """Условие `exists (…)`: у товара есть ГОДНАЯ ревизия ТЕКУЩЕГО фото — не legacy, accepted|generated, хеш фото в ключе ревизии (16 знаков)
    — префикс текущего `sha_expr` (полного); `pipeline` — ещё и версия конвейера в ключе. Одно правило у готовности и у планировщика
    (Codex 18.11: планировщик сверял только `accepted` и полный хеш, ревизия «generated» его не гасила — меш с неразрешённой ориентацией
    ставили в генерацию повторно)."""
    pv = f" and split_part(r.revision_key,'|',3) = {q(pipeline)}" if pipeline else ''
    return ("exists (select 1 from asset_revisions r "
            f"where r.sku = {sku_expr} and {REV_OK} "
            f"and coalesce({sha_expr},'') <> '' and " + photo_match_sql(f"{sha_expr} like split_part(r.revision_key,'|',2) || '%'", sha_expr) + f"{pv})")


def ready_sql(photo_current: bool = False, cols: tuple = ('r.sku',), same: bool | None = None, same_table: str = SAME_TABLE) -> str:
    """SQL готовности: SKU (представитель), у которого есть годная ревизия ТЕКУЩЕГО фото и решённая ориентация ЭТОГО ЖЕ glb.
    `photo_current=False` — прежний текст (хеш фото — `mesh_demand.source_sha`); `True` — хеш фото из `product_photo_current`
    (канон `photo_hash`, им же пользуется `mesh_bind.enforce_ready_invariant`): готовность не зависит от того, есть ли у товара
    строка изменяемой таблицы спроса (Codex 18.11: у меша, сделанного очередью demo/комнат, строки спроса не бывает)."""
    if photo_current:
        join_src, sha = "join product_photo_current c on c.sku = r.sku ", "c.source_sha"
        sha_ok = "  and coalesce(c.source_sha,'') <> '' "
    else:
        join_src, sha = "join mesh_demand d on d.sku = r.sku ", "d.source_sha"
        sha_ok = "  and d.source_sha is not null "
    return (
        f"select {', '.join(cols)} from asset_revisions r "
        + join_src +
        # ОРИЕНТАЦИЯ — ТОГО ЖЕ ФИЗИЧЕСКОГО МЕША (05.09, план mesh-owner-audit). Ключи двух таблиц
        # несравнимы напрямую: средний сегмент у ревизии — хеш ФОТО, у ориентации — хеш МОДЕЛИ.
        # С 01.09 связывали по SKU — и перегон (новый seed) наследовал решённую ориентацию
        # старого меша, которую для него никто не считал. Честная связка уже была в
        # `mesh_dims.py`: `resolution->>'glb_sha'` (полный) против `asset_revisions.glb_sha`
        # (16 знаков); все auto/human_resolved строки его несут (1542/1542 на 05.09).
        "join orientation_state o on split_part(o.revision_key,'|',1) = r.sku "
        "  and left(o.resolution->>'glb_sha',16) = r.glb_sha "
        # ГОДЕН ПО УМОЛЧАНИЮ, ПОКА ВЛАДЕЛЕЦ НЕ СКАЗАЛ ОБРАТНОЕ (решение владельца 01.09: «те меши,
        # которые идут автоматом, пусть становятся проверенными, пока я не отмечу обратное»).
        # Прежнее условие требовало статус `accepted`, а его не проставлял НИКТО: на 01.09 в
        # `asset_revisions` 310 ревизий и ноль принятых — предикат готовности возвращал пустоту
        # для всего каталога, и подбор замены не отличал товар с мешом от товара без меша.
        # Теперь принимаем и `generated`; брак остаётся браком: `flat_shape`, `superseded` и
        # явный отказ владельца (`owner_reject`) сюда не попадают.
        f"where {REV_OK} "
        + sha_ok +
        # СРАВНИВАЕМ ПО ПРЕФИКСУ, А НЕ НА РАВЕНСТВО (01.09). В ключе ревизии хеш фото ОБРЕЗАН
        # до 16 знаков, в `mesh_demand.source_sha` он полный (64) — точное равенство не
        # выполнялось НИКОГДА, и предикат готовности возвращал пустоту для всех 405 ревизий.
        # Смысл проверки при этом верный и сохраняется: меш, сделанный по СТАРОМУ фото, годным
        # не считается — просто сверяем ту часть хеша, которая есть в обоих местах.
        "  and " + photo_match_sql(f"{sha} like split_part(r.revision_key, '|', 2) || '%'", sha, same, same_table) + " "
        "  and o.status in ('auto_resolved','human_resolved') "
        "  and coalesce(o.resolution->>'unusable','') <> 'true' "
        f"group by {', '.join(cols)}")


FAMILY_SQL = ("select shop_mid||':'||external_id, mesh_family_rep from products "
              "where mesh_family_rep is not null and mesh_family_rep <> shop_mid||':'||external_id")


def _load(photo_current: bool = False) -> dict[str, bool]:
    """SKU → готов ли: принятая ревизия ТЕКУЩЕГО фото (Salad, не legacy) + решённая ориентация.

    Сверка текущего фото обязательна. Без неё меш, сделанный по СТАРОЙ картинке,
    продолжает считаться готовым после того, как магазин заменил фото, — и «заменитель с готовым
    мешом» оказывается мешом другого на вид товара. Ключ ревизии — `sku|source_sha|pipeline`,
    поэтому сверяем среднюю часть: `split_part(revision_key, '|', 2)`. Хеш текущего фото — `mesh_demand.source_sha`
    (прежний путь) или `product_photo_current.source_sha` (`photo_current=True`, см. `ready_sql`).
    """
    if _CACHE[photo_current] is not None:
        return _CACHE[photo_current]
    rows = db(ready_sql(photo_current))
    out = {r[0]: True for r in rows if r and r[0]}
    # ОДИН МЕШ НА МОДЕЛЬ (владелец 05.09): цветовой вариант готов, когда готов представитель
    # его семейства (`products.mesh_family_rep`, `mesh_family.py`) — своего меша у варианта нет.
    # Фото представителя — потому что ревизия и `product_photo_current` лежат на самом представителе (`c.sku = r.sku`).
    for r in db(FAMILY_SQL):
        if len(r) == 2 and r[1] in out:
            out[r[0]] = True
    _CACHE[photo_current] = out
    return out


def mesh_ready_raw(consumer: str | None = None) -> set:
    """Множество SKU с готовым мешом — нужно `render_strategy`, чтобы не дублировать запрос. `consumer` — имя потребителя
    для выключателя `rules/mesh-ready.json:photo_current` (`bank_ready`; без имени — `others`)."""
    return set(_load(photo_current_on(consumer)))


def mesh_ready(sku: str, consumer: str | None = None) -> bool:
    """Готов = принятый меш И решённая ориентация. Единственная точка истины предиката."""
    return _load(photo_current_on(consumer)).get(sku, False)


def shadow() -> int:
    """Тень: старый предикат против нового (только чтение). Печатает, сколько SKU добавилось и пропало; пропало хоть одно — код 1."""
    old, new = set(_load(False)), set(_load(True))
    add, lost = new - old, old - new
    print(f'[mesh-ready shadow] прежний {len(old)} · через product_photo_current {len(new)} · добавилось {len(add)} · пропало {len(lost)}', flush=True)
    for s in sorted(lost)[:20]:
        print(f'  ПРОПАЛ {s}', flush=True)
    return 1 if lost else 0


PHASES = ('off', 'shadow', 'hard_new', 'rolling', 'full')
HARD_PHASES = ('hard_new', 'rolling', 'full')
DEFAULT_PHASE = 'shadow'    # первая ступень (владелец TG 6354, 17.12.2026): только отчёт покрытия, ничего не режет


def gate_phase() -> str:
    """Фаза гейта «сеты только с мешами» (ADR-0131) — из env `MESH_GATE_PHASE`; не задана или не из PHASES (опечатка) — `shadow`: жёсткую фазу опечаткой не включить."""
    v = os.environ.get('MESH_GATE_PHASE', DEFAULT_PHASE)
    return v if v in PHASES else DEFAULT_PHASE


def gate_active() -> bool:
    """Режет ли гейт: только жёсткие фазы (hard_new / rolling / full); off и shadow не режут."""
    return gate_phase() in HARD_PHASES


def _rola(slot: str) -> str:
    return slot.split(' ')[0] if slot.split(' ')[-1].isdigit() else slot


def coverage_numbers(sets: list, ready) -> dict:
    """Цифры покрытия сетов мешами (чистая функция: `ready(sku) -> bool`; мягкому декору и плоскому меш не нужен — `non_mesh_roles`).
    → {'sets': {'vsego', 'polnostyu', 'chastichno', 'ni_odnogo'}, 'sku': {'vsego', 'gotovo'}, 'slotov': {'vsego', 'gotovo'},
       'roli': {роль: {'slotov', 'gotovo', 'sku', 'sku_gotovo', 'setov_bez_mesha'}}, 'otrezala_by_hard_new': сетов, где хоть одного меша нет}.
    Это ровно то, что отрезала бы жёсткая фаза hard_new: ничего не режется, цифры — для решения владельца о ступени."""
    skip = non_mesh_roles()
    full = part = none = 0
    sku_all: set = set()
    sku_ok: set = set()
    slots_all = slots_ok = 0
    roli: dict = {}
    for s in sets:
        items = {slot: v for slot, v in (s.get('items') or {}).items() if _rola(slot) not in skip}
        skus = {f"{v.get('mid')}:{v.get('eid')}" for v in items.values() if v and v.get('mid') is not None}
        ok = {k for k in skus if ready(k)}
        sku_all |= skus
        sku_ok |= ok
        if skus and ok == skus:
            full += 1
        elif ok:
            part += 1
        elif skus:
            none += 1
        bez = set()
        for slot, v in items.items():
            if not v or v.get('mid') is None:
                continue
            k = f"{v['mid']}:{v['eid']}"
            r = roli.setdefault(_rola(slot), {'slotov': 0, 'gotovo': 0, 'sku': set(), 'sku_gotovo': set(), 'setov_bez_mesha': 0})
            r['slotov'] += 1
            r['sku'].add(k)
            slots_all += 1
            if ready(k):
                r['gotovo'] += 1
                r['sku_gotovo'].add(k)
                slots_ok += 1
            else:
                bez.add(_rola(slot))
        for rl in bez:
            roli[rl]['setov_bez_mesha'] += 1
    for r in roli.values():
        r['sku'], r['sku_gotovo'] = len(r['sku']), len(r['sku_gotovo'])
    n = len(sets)
    return {'sets': {'vsego': n, 'polnostyu': full, 'chastichno': part, 'ni_odnogo': none}, 'sku': {'vsego': len(sku_all), 'gotovo': len(sku_ok)},
            'slotov': {'vsego': slots_all, 'gotovo': slots_ok}, 'roli': roli, 'otrezala_by_hard_new': part + none}


def coverage(json_path: str | None = None) -> dict:
    sets = json.load(open(os.path.join(HERE, 'sets3.json')))
    c = coverage_numbers(sets, mesh_ready)
    n = c['sets']['vsego']
    print(f"[mesh-coverage] фаза {gate_phase()} (режет: {'да' if gate_active() else 'нет'}) · сетов полностью с мешами: {c['sets']['polnostyu']}/{n}", flush=True)
    print(f"  сетов: полностью {c['sets']['polnostyu']} · частично {c['sets']['chastichno']} · ни одного меша {c['sets']['ni_odnogo']} · жёсткая фаза hard_new не собрала бы {c['otrezala_by_hard_new']} из {n}", flush=True)
    print(f"  товаров в сетах: {c['sku']['gotovo']}/{c['sku']['vsego']} с мешем · ячеек: {c['slotov']['gotovo']}/{c['slotov']['vsego']}", flush=True)
    print('  роль: ячеек с мешем / всего · товаров с мешем / всего · сетов, где этой роли меша нет', flush=True)
    for role in sorted(c['roli'], key=lambda r: -c['roli'][r]['slotov']):
        r = c['roli'][role]
        print(f"  {role:16s} {r['gotovo']}/{r['slotov']} · {r['sku_gotovo']}/{r['sku']} · {r['setov_bez_mesha']}", flush=True)
    if json_path:
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
    return c


if __name__ == '__main__':
    if '--coverage' in sys.argv:
        coverage(sys.argv[sys.argv.index('--json') + 1] if '--json' in sys.argv else None)
    elif '--shadow' in sys.argv:
        sys.exit(shadow())
    else:
        print(__doc__)
