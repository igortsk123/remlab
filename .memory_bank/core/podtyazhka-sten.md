---
tier: 1
topic: podtyazhka-sten
scope: Подтяжка стен /try — шаги 0–1, мерка
tier2: ../plans/try-podtyazhka-sten-01.md
last_verified: 2026-12-04
updated: 2026-12-06
importance: high
source: manual
status: working
review_after: 2026-12-15
---

# Подтяжка стен на /try — Tier 1

Стены плана нейросети садятся на линии листа. Решения — ADR-0525, 0527–0529, 0532; план — `plans/try-podtyazhka-sten-01.md` (путь — § 22).

## Шаги (`tools/floorplan/try_etazhi.py`, числа — `etazhi/rules/*.json`)
- **Подтяжка** `tools/floorplan/etazhi/podtyazhka.py`: Б + полоса (`polosa.py`) и «форма сохраняется» ВКЛ; шаг 0 ВЫКЛ.
- **Поиск формы** `vypryamlenie.py:poisk_formy` ВКЛ (пороги — `tools/floorplan/etazhi/rules/vypryamlenie.json`).
- **Пластилин** `tools/floorplan/etazhi/plastilin.py` ВКЛ (3ce9fb0ab): стена → своя полоса листа, 0,30 м, толщина ±60 %, угол ≤ 7°, соосные — цепочкой; срок 300 с + откат. Пропуск пластилина при «весь план мимо листа» — `vkl_plastilin_ne_pri_mimo` в `podtyazhka.json`, **ВЫКЛ** (T-20261204-21); он же запрещает шаг 1 и пластилин, когда измерить нечем (`podtyazhka.nelzya_dvigat`, `try_etazhi.dopusk_mesta`, `tools/floorplan/etazhi/mesto_plana.py`).
- **Подгонка общих вершин** `tools/floorplan/etazhi/podgonka_vershin.py` (least_squares, защита уверенных стен, статусы) — в main **ВЫКЛ**. Новый путь 14n (`vybor_ab.py`) — ВЫКЛ, в /try не встроен (детали — план).
- Реестр: `tools/scout/rules/rule-registry.json` (R-TRY-*).

## Второй проход и подтяжка нового плана (ВКЛ с 06.12, ADR-0536)
- `tools/scout/rules/try-vtoroj-prohod.json` (`enabled`, `podtyazhka_novogo`): плохой по В3 → второй проход → `tools/floorplan/try_podtyazhka_novogo.py` (защита `tools/floorplan/etazhi/podtyazhka_posle.py`, привязка `plan_ruki.fit_posle_pravok`) → замена `tools/floorplan/etazhi/zamena.py:reshit` (ключи совета 264 в `zamena.json` ВКЛ с `375176651`). Детали — ADR-0536.

## Правила владельца
- На листе всегда наша квартира (TG 3507); похожесть — по фигуре в целом (3402/3503).
- Вывод по листу — только глазом по кадру «лист | сайт | новый»; шаг — если глазом не хуже ни на одном (3730, 3769–3774; урок 1204).
- Только общие правила, мерка на 4 прочтениях + чужих листах (3629/3631); через проём — одна прямая (3647); без полосы — статус, не удаление (3644).
- Новое правило — выключатель + синтетика + «отпало 0»; тесты `tests/floorplan/test_podtyazhka.py`, `test_plastilin.py`, `test_podgonka_vershin*.py`.
