---
tier: 1
topic: etazhi-plans
scope: Этажи — РФ-планы → 3D: чтение нейросетью, проверки, набор
tier2: ../domain/etazhi-vneshnee-issledovanie-2026-11-26.md
last_verified: 2026-12-08
updated: 2026-12-09
importance: high
source: manual
status: working
review_after: 2026-12-10
---

# Этажи: плохие планировки → 3D — Tier 1

Приоритет владельца 26.11 (TG 2958). Планы — `plans/etazhi-walls-model-01.md`, с 07.12 — `plans/etazhi-nejroset-chistki-01.md`, «Доработать» — `plans/etazhi-dorabotka-01.md`; решения — ADR-0485…0488, 0492/0493, 0499–0502, 0519, 0531, 0540–0544.

## Как устроено сейчас (ADR-0543, 08.12)
- /try = ТОЛЬКО ответ нейросети (TG 4562–4571): все наши чистки — выключатели ВЫКЛ (`tools/floorplan/etazhi/*.json`); в `tools/floorplan/etazhi/rules/imena.json` правила имён ВЫКЛ, кроме оформления (без номера листа, без склейки «A + B») и `imena_v3_kak_u_opus` — не переименовывать имена Opus из списка; остаются 2 защиты 3D (высота 2,4–3,5 м, окно в низкой стенке). Живое — снимок voronka/ZHIVOY (урок 1256; журнал и откат — `ZHIVOY-ZHURNAL.md`).
- Читает агент Opus по подписке (`tools/floorplan/opus_agent.py`), учётка — перебором (`tools/floorplan/uchetki.py`, урок 1253).
- Двери 2D — полотно 30° без дуги (`tools/scout/rules/plan-editor.json#door_leaf_deg`, `lib/trial/plan-edit.ts`); открывания нет — проём (TG 4592).
- Промпты: включённые — `tools/floorplan/prompty/AKTIVNYE.json` (08.12: Opus v8, Gemini v3-3, ADR-0544/0546); замена — `tools/ops/prompt_swap.py`. Таблицу Gemini /try берёт из рабочей копии (урок 1247).
- Мебель нейросети (поле `furniture`) — [[furniture]].
- «Хорошие планы» кодом владельцу не считать — смотрит сам (TG 4497).
- Площадь комнаты — как на листе, без округления, в 2D и 3D (ADR-0541); контур — по осям стен, с листом сравнивать чистую площадь (уроки 1085, 1101, 1172).

## Прогон набора
- Набор (скрипты вне репо): чтение без heavy-slot, полный путь — Salad пачками (ADR-0541); /try читает под heavy-slot (`tools/floorplan/try_etazhi.py`).
- `rc=3` = отказ с `error.json` листа (`tools/floorplan/regress_cache.py`); фото целого этажа дома — «не план».
- Приёмка видимого — живым туром (урок 1193); правки, меняющие ответ, — слепыми парами (урок 1088).
- Проба промпта ≤ 20 листов, перепрогон — те же 100 (TG 4937).

## Принцип и набор (ADR-0488)
- Просьбы владельца — и строкой в промпт (TG 3299); цифра на листе главнее рисунка (TG 3494).
- Стенд 88, набор 1000 (`ru_collect_1000.py`).