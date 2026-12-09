---
tier: 1
topic: bedroom
scope: Спальня — каталог, наборы, показ, детская
tier2: "../domain/pipeline-order-details.md"
updated: 2026-11-24
importance: med
source: manual
status: working
source_of_truth: canonical
review_after: 2027-01-09
last_verified: 2026-12-09
---

# Спальня — Tier 1 сводка

## Каталог (v1, ADR-0279)
- `tools/scout/room_catalog.py`, роли `tools/scout/rules/bedroom-roles.json`, стиль `style-scores-bedroom.json`.
- **Кровать:** габарит ≠ спальное место (`tools/scout/bed_dims.py`, `room_catalog.line_dims`).

## /demo и банк
- **Набор:** `tools/scout/compose_bedroom.py` (`tools/scout/rules/bedroom-composition.json`) → `sets-bedroom.next.json`; ячейка
  `room_id|purpose|band|style|tier` (`tools/scout/room_identity.py:cell`); стиль без ядра не собирается (`core_skip`; из банка — ERROR).
- **Банк:** prepare → pending → promote (≤ 25 %) → `sets-bedroom.json`; флаги `tools/scout/rules/bank-candidate.json:rooms.bedroom`.
- **Витрина:** `tools/scout/demo_bedroom.py` поверх `tools/scout/demo_room.py`; пустую роль добирает `demo_room.py:role_spares`.
- **Модель:** `room_bindings.py:usable`. **3D (ADR-0417/0422/0425):** лампа от 33 см (`band_min.h`, `tools/scout/compose_common.py`),
  иначе соседний стиль (`tools/scout/dependent_decor.py`); лампа с моделью раньше лампы без модели (ADR-0431, `tools/scout/compose_bedroom.py:decor_pick`); плед — ярлык с фото и ценой (`data/flat3d/textile.json:label`), шторы — `tools/scout/textile_abstract.py`; сторож `tools/scout/priced_vs_3d.py`.

## Расстановка
- Угловая кровать — в угол; ковёр по выступу 45–60 см (до 70 при `overhang_tolerated`) (`tools/scout/compose_bedroom.py:rug_norm`).
- **Группы (ADR-0392, [[room-templates]]):** паспорт `services/planner-solver/rules/room-templates/bedroom.json`; движок —
  `services/planner-solver/planner/bedroom_checks.py:engine` (`groups`, откат `BEDROOM_ENGINE=items`); P1–P10 (ADR-0384): пара в тесной —
  140, в малой квадратной — без шкафа, без кровати — «кабинет»; гостевой — тумба через compact (ADR-0404).
  Бок без тумбы — к стене или проход 60 (compact 50) (`services/planner-solver/planner/bedroom.py:_free_side_ok`).
- **Каталог шаблонов (тень, T-120):** 24 шаблона `services/planner-solver/rules/room-templates/bedroom-catalog.json` (движок пока —
  `bedroom.json`); комната 6–7,5 м² — по числу комнат (ADR-0408).
- **Туры:** у окна — низкие рамы (`tools/scout/trial_bedroom.py:window_low_beds`); стиль — ≤ 16 решений кровать+тумбы, шкаф/комод +4 (ADR-0414).
- **Стили:** 6 (неоклассика — `core_skip`); в банке couple/single/guest.

**Tier 2:** `../domain/pipeline-order-details.md` § «Банки других комнат», «Спальня 10–12.11» · [[b2b-10-rooms-beyond-living]] · ADR-0330.
