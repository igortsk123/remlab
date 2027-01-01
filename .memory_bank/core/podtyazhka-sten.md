---
tier: 1
topic: podtyazhka-sten
scope: Подтяжка стен /try — шаги 0–1, мерка
tier2: ../plans/try-podtyazhka-sten-01.md
last_verified: 2026-12-11
updated: 2027-01-01
importance: high
source: manual
status: working
review_after: "2027-01-15"
---

# Подтяжка стен на /try — Tier 1

**С 07.12 на /try ВСЁ ниже ВЫКЛючено** (TG 4404, ADR-0542/0543: план = ответ нейросети). Код цел, включается флагами; план — partial, пауза П1.228/229 (01.01).

Замысел: стены плана садятся на линии листа. Решения — ADR-0525, 0527–0529, 0532; план — `plans/try-podtyazhka-sten-01.md` (путь — § 22).

## Шаги (`tools/floorplan/try_etazhi.py`, числа — `etazhi/rules/*.json`)
- **Подтяжка** `tools/floorplan/etazhi/podtyazhka.py`: Б (`vkl_b`), полоса (`polosa.py`, `vkl_b_polosa`) и шаг 0 (`vkl_shag0`) — ВЫКЛ; стражи `forma_iskazh`, `forma_fasad` — true, но внутри неё.
- **Поиск формы** `vypryamlenie.py:poisk_formy` — ВЫКЛ, `vkl_poisk_formy` (пороги — `tools/floorplan/etazhi/rules/vypryamlenie.json`).
- **Пластилин** `tools/floorplan/etazhi/plastilin.py` — ВЫКЛ, `vkl_plastilin`; числа — план § 24. «План мимо листа» — `vkl_plastilin_ne_pri_mimo` (`podtyazhka.json`) **ВЫКЛ**; нечем измерить — без шага 1 и пластилина (`podtyazhka.nelzya_dvigat`, `tools/floorplan/etazhi/mesto_plana.py`).
- **Подгонка общих вершин** `tools/floorplan/etazhi/podgonka_vershin.py` — **ВЫКЛ**; путь 14n (`vybor_ab.py`) — ВЫКЛ (план).
- Реестр: `tools/scout/rules/rule-registry.json` (R-TRY-*).

## Второй проход и подтяжка нового плана (ADR-0536; ВЫКЛ с 07.12)
- `tools/scout/rules/try-vtoroj-prohod.json` (`enabled` — false; `podtyazhka_novogo` — true, но без `enabled` не действует): плохой по В3 → второй проход → `tools/floorplan/try_podtyazhka_novogo.py` → замена `tools/floorplan/etazhi/zamena.py:reshit` (ключи — `zamena.json`).

## Правила владельца
- На листе всегда наша квартира (TG 3507); похожесть — по фигуре в целом (3402/3503).
- Вывод — только глазом по кадру «лист | сайт | новый», не хуже ни на одном (3730, 3769–3774; урок 1204).
- Только общие правила, мерка на 4 прочтениях + чужих листах (3629/3631); через проём — одна прямая (3647); без полосы — статус, не удаление (3644).
- **Прямая Claude остаётся прямой, стыки не рвём** (TG 3877/3910, совет 273): угол разошёлся → пересечение прямых, не «по чернилам»; лист под план не крутить. T-20261207-04.
- Новое правило — выключатель + синтетика + «отпало 0»; тесты `tests/floorplan/test_podtyazhka.py`, `test_plastilin.py`, `test_podgonka_vershin*.py`.
