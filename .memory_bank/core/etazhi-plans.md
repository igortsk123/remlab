---
tier: 1
topic: etazhi-plans
scope: Этажи — РФ-планы → 3D
tier2: ../domain/etazhi-vneshnee-issledovanie-2026-11-26.md
last_verified: 2026-12-15
updated: 2026-12-26
importance: high
source: manual
status: working
review_after: 2027-01-05
---

# Этажи: плохие планировки → 3D — Tier 1

Планы — `plans/etazhi-walls-model-01.md`, с 07.12 — `plans/etazhi-nejroset-chistki-01.md`, «Доработать» — `plans/etazhi-dorabotka-01.md`; решения — ADR-0485…0553, 0560, 0565–0567, 0569 (что код меняет поверх ответа), 0574, 0580.

## Как устроено сейчас (ADR-0543 08.12, ADR-0569 17.12)
- /try = ТОЛЬКО ответ нейросети: чистки и имена ВЫКЛ, кроме оформления, `imena_v3_kak_u_opus`, `tools/floorplan/etazhi/vhod_naruzhu.json` (вход наружу всегда, TG 4267) и `tools/floorplan/etazhi/rules/plan-ruki.json`; 2 защиты 3D. Живое — снимок voronka/ZHIVOY (1256).
- С 17.12 (ADR-0569): проёмы к стандарту (`tools/floorplan/etazhi/podgonka_proemov.json`), фасад, декор, мебель от двери — `../domain/try-isklyucheniya.md`.
- Opus по подписке (`opus_agent.py`), учётки перебором (`uchetki.py`); ≥97 % недели — не брать (TG 6251); /try без учётки — платно по API (ADR-0580).
- Двери 2D — полотно 30°; сторона — от нейросети, нет — `door-side.ts` (кладовка < 1 м², санузел, вход — наружу; TG 4541).
- Промпты: включённые — `tools/floorplan/prompty/AKTIVNYE.json` (Opus v18 с 17.12, Gemini v3-3; ADR-0544/0547); замена — `tools/ops/prompt_swap.py`. Gemini /try — из рабочей копии (1247).
- Мебель (TG 4267): места — нейросеть, товар — наш; нет товара — коробка только видам из `data/flat3d/fixture-roles.json`, остальное не ставится (`opus_mebel_tur.py`); `TRIAL_ETAZHI_FURNISH=2` с 14.12 (откат `=1`); урок 1368.
- /try = этажи (TG 5339–5353): одна страница `tools/scout/flat215-demo/index.html`.
- Ссылка сотни (ADR-0550): фото | 2D; комната — 3D, площадь — правка (`lib/etazhi/ruchnaya-pravka.ts`).
- Площадь — как на листе (ADR-0541); контур по осям стен (1172).

## Прогон набора и пробы
- Набор (вне репо): чтение без heavy-slot, полный путь — Salad (ADR-0541); /try — под heavy-slot (`try_etazhi.py`); `rc=3` — `error.json` листа.
- Приёмка — живым туром (1193), слепые пары (1088), «хорошие» кодом не считать; проба ≤ 20 листов, в бой — на 12 не хуже (TG 2741).
- «Лист + 4 куска» (`kuski.py`) ВЫКЛ; цифры — `plans/etazhi-nejroset-chistki-01.md`.
- Принцип (ADR-0488): просьба владельца — строкой в промпт (TG 3299); цифра на листе главнее рисунка (TG 3494); набор 1000 (`ru_collect_1000.py`).