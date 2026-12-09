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

Планы — `plans/etazhi-walls-model-01.md`, с 07.12 — `plans/etazhi-nejroset-chistki-01.md`, «Доработать» — `plans/etazhi-dorabotka-01.md`; решения — ADR-0485…0488, 0492/0493, 0499–0502, 0519, 0531, 0540–0544, 0547.

## Как устроено сейчас (ADR-0543, 08.12)
- /try = ТОЛЬКО ответ нейросети: все наши чистки — выключатели ВЫКЛ (`tools/floorplan/etazhi/*.json`); в `tools/floorplan/etazhi/rules/imena.json` правила имён ВЫКЛ, кроме оформления (без номера листа, без склейки «A + B») и `imena_v3_kak_u_opus` — не переименовывать имена Opus из списка; остаются 2 защиты 3D (высота 2,4–3,5 м, окно в низкой стенке). Живое — снимок voronka/ZHIVOY (урок 1256; журнал и откат — `ZHIVOY-ZHURNAL.md`).
- Читает агент Opus по подписке (`tools/floorplan/opus_agent.py`), учётка — перебором (`tools/floorplan/uchetki.py`, урок 1253).
- Двери 2D — полотно 30° (`plan-editor.json#door_leaf_deg`); сторона — от нейросети, нет — `door-side.ts`: внутрь; вход — всегда наружу (`tools/floorplan/etazhi/vhod_naruzhu.json` vsegda, TG 4267; 09.12 — в ветке 5a7f1b04a, вливается).
- Промпты: включённые — `tools/floorplan/prompty/AKTIVNYE.json` (09.12: Opus v10, Gemini v3-3; ADR-0544/0547); замена — `tools/ops/prompt_swap.py`. Таблицу Gemini /try берёт из рабочей копии (урок 1247).
- Мебель (TG 4267): места — нейросеть, товар — наш по размеру, нет — коробка (`tools/scout/opus_mebel_tur.py`, сборка тура); /try 09.12 ещё на старом — a2.
- «Хорошие планы» кодом не считать.
- Площадь комнаты — как на листе, без округления, в 2D и 3D (ADR-0541); контур — по осям стен, с листом сравнивать чистую площадь (урок 1172).

## Прогон набора
- Набор (скрипты вне репо): чтение без heavy-slot, полный путь — Salad пачками (ADR-0541); /try читает под heavy-slot (`tools/floorplan/try_etazhi.py`).
- `rc=3` = отказ с `error.json` листа (`tools/floorplan/regress_cache.py`);
- Приёмка — живым туром (урок 1193), правки ответа — слепыми парами (1088).
- Проба промпта ≤ 20 листов.

## Принцип и набор (ADR-0488)
- Просьбы владельца — и строкой в промпт (TG 3299); цифра на листе главнее рисунка (TG 3494).
- Стенд 88, набор 1000 (`ru_collect_1000.py`).