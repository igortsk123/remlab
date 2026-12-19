---
tier: 1
topic: etazhi-plans
scope: Этажи — РФ-планы → 3D
tier2: ../domain/etazhi-vneshnee-issledovanie-2026-11-26.md
last_verified: 2026-12-15
updated: 2026-12-15
importance: high
source: manual
status: working
review_after: 2026-12-25
---

# Этажи: плохие планировки → 3D — Tier 1

Планы — `plans/etazhi-walls-model-01.md`, с 07.12 — `plans/etazhi-nejroset-chistki-01.md`, «Доработать» — `plans/etazhi-dorabotka-01.md`; решения — ADR-0485…0553.

## Как устроено сейчас (ADR-0543, 08.12)
- /try = ТОЛЬКО ответ нейросети: чистки и имена ВЫКЛ, кроме оформления, `imena_v3_kak_u_opus`, `tools/floorplan/etazhi/vhod_naruzhu.json` (вход наружу всегда, TG 4267) и `tools/floorplan/etazhi/rules/plan-ruki.json`; 2 защиты 3D. Живое — снимок voronka/ZHIVOY (1256).
- Читает Opus по подписке (`tools/floorplan/opus_agent.py`), учётка — перебором (`uchetki.py`); неделя ≥97 % — стоп (TG 6251).
- Двери 2D — полотно 30°; сторона — от нейросети, нет — `door-side.ts` (кладовка < 1 м², санузел, вход — наружу; TG 4541).
- Промпты: включённые — `tools/floorplan/prompty/AKTIVNYE.json` (Opus v10, Gemini v3-3; ADR-0544/0547); замена — `tools/ops/prompt_swap.py`. Gemini /try — из рабочей копии (1247).
- Мебель (TG 4267): места — нейросеть, товар — наш, нет — коробка (`opus_mebel_tur.py`); `TRIAL_ETAZHI_FURNISH=2` на живом с 14.12 (откат `=1`); сторону лица (ось из ответа не меняется, только разворот 180°) код решает по типу: сиденья — `storona_sidenya` (TG 7763), кровать/шкаф/комод/стеллаж/тумбы/кухня задом к стене и стул к столу — `storona_po_tipu` (TG 8103), правила `rules/opus-mebel-tur.json`; показ, v13+4, двери — урок 1368. «~» у площади (TG 2635) при живом v10 ставит код (`lib/trial/areas-approx.ts`), нейросеть — с v11.
- /try = этажи (TG 5339–5353): страница одна (`tools/scout/flat215-demo/index.html`), сведение — `plans/try-kak-etazhi-01.md`
- «Хорошие планы» кодом не считать. Ссылка сотни (ADR-0550): фото | 2D; комната — 3D, площадь — правка (`lib/etazhi/ruchnaya-pravka.ts`).
- Площадь — как на листе, без округления (ADR-0541); контур по осям стен (1172).

## Прогон набора и пробы
- Набор (вне репо): чтение без heavy-slot, полный путь — Salad (ADR-0541); /try — под heavy-slot (`try_etazhi.py`); `rc=3` — `error.json` листа.
- Приёмка — живым туром (1193), правки — слепыми парами (1088); проба ≤ 20 листов, в бой — если на 12 не хуже (TG 2741); мебель — не ухудшение (TG 2693).
- «Лист + 4 куска» (`kuski.py`, ВЫКЛ) — лучший по 12×4 (13.12); цифры — `plans/etazhi-nejroset-chistki-01.md`.

## Принцип и набор (ADR-0488)
- Просьбы владельца — и строкой в промпт (TG 3299); цифра на листе главнее рисунка (TG 3494).
- Стенд 88, набор 1000 (`ru_collect_1000.py`).