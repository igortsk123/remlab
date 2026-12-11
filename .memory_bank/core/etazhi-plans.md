---
tier: 1
topic: etazhi-plans
scope: Этажи — РФ-планы → 3D: чтение нейросетью, проверки, набор
tier2: ../domain/etazhi-vneshnee-issledovanie-2026-11-26.md
last_verified: 2026-12-08
updated: 2026-12-11
importance: high
source: manual
status: working
review_after: 2026-12-25
---

# Этажи: плохие планировки → 3D — Tier 1

Планы — `plans/etazhi-walls-model-01.md`, с 07.12 — `plans/etazhi-nejroset-chistki-01.md`, «Доработать» — `plans/etazhi-dorabotka-01.md`; решения — ADR-0485…0553 (индекс `decisions.md`).

## Как устроено сейчас (ADR-0543, 08.12)
- /try = ТОЛЬКО ответ нейросети: наши чистки ВЫКЛ (`tools/floorplan/etazhi/*.json`); правила имён (`tools/floorplan/etazhi/rules/imena.json`) ВЫКЛ, кроме оформления и `imena_v3_kak_u_opus` (имена Opus не менять); остаются 2 защиты 3D. Живое — снимок voronka/ZHIVOY (1256).
- Читает агент Opus по подписке (`tools/floorplan/opus_agent.py`), учётка — перебором (`tools/floorplan/uchetki.py`, 1253); неделя ≥60 % — стоп, выше — по допуску владельца (1316).
- Двери 2D — полотно 30° (`plan-editor.json#door_leaf_deg`); сторона — от нейросети, нет — `door-side.ts`: внутрь комнаты, но не в прихожую; кладовка < 1 м² (TG 4541, `plan-editor.json`) и санузел — наружу; вход — всегда наружу (`tools/floorplan/etazhi/vhod_naruzhu.json` vsegda, TG 4267).
- Промпты: включённые — `tools/floorplan/prompty/AKTIVNYE.json` (Opus v10, Gemini v3-3; ADR-0544/0547); замена — `tools/ops/prompt_swap.py`. Таблицу Gemini /try берёт из рабочей копии (1247).
- Мебель (TG 4267): места — нейросеть, товар — наш, нет — коробка (`tools/scout/opus_mebel_tur.py`); на живом /try выключено до слова владельца (`TRIAL_ETAZHI_FURNISH`: 1 — старый путь, 2 — новый).
- «Хорошие планы» кодом не считать. Ссылка сотни (ADR-0550): лист = фото | 2D; нажатие на комнату — 3D, на площадь — правка названия и площади (`lib/etazhi/ruchnaya-pravka.ts`).
- Площадь — как на листе, без округления (ADR-0541); контур по осям стен (1172).

## Прогон набора
- Набор (вне репо): чтение без heavy-slot, полный путь — Salad пачками (ADR-0541); /try читает под heavy-slot (`tools/floorplan/try_etazhi.py`).
- `rc=3` = отказ с `error.json` листа (`tools/floorplan/regress_cache.py`).
- Приёмка — живым туром (1193), правки ответа — слепыми парами (1088); проба промпта ≤ 20 листов.

## Принцип и набор (ADR-0488)
- Просьбы владельца — и строкой в промпт (TG 3299); цифра на листе главнее рисунка (TG 3494).
- Стенд 88, набор 1000 (`ru_collect_1000.py`).