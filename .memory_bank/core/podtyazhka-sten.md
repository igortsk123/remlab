---
tier: 1
topic: podtyazhka-sten
scope: Подтяжка стен /try — шаги 0–1, мерка
tier2: ../plans/try-podtyazhka-sten-01.md
updated: 2026-12-01
importance: high
source: manual
status: working
review_after: 2026-12-15
---

# Подтяжка стен на /try — Tier 1

Что делает: после чтения листа нейросетью стены её плана подтягиваются к настоящим линиям листа. Решения — ADR-0525, 0527, 0528, 0529; план и журнал проб — `plans/try-podtyazhka-sten-01.md` § 14–15.

## Устройство
- Модуль `tools/floorplan/etazhi/podtyazhka.py` (`podtyanut`), вызов из `tools/floorplan/try_etazhi.py`; все числа и выключатели — `tools/floorplan/etazhi/rules/podtyazhka.json`, правила — реестр `tools/scout/rules/rule-registry.json` (R-TRY-PODTYAZHKA-*).
- **Б** (`vkl_b`, ВКЛ на /try с 01.12) — прежняя подтяжка по полосе вида, порог 0,8.
- **Б-полоса** (`vkl_b_polosa`, ВЫКЛ) — замер полосы стены на листе: `tools/floorplan/etazhi/polosa.py` (куски, окна, по частям длины, лесенка допусков, поворот по полосе). Толщина сравнивается после привязки: Tpx = T·s, допуск 0,6·T·s.
- **Шаг 0** (`vkl_shag0`, ВЫКЛ) — весь план одним совмещением: `tools/floorplan/etazhi/sovmeshchenie.py`, сторож «согласие стартов» (4 сбитых старта, ≤ 2 см).
- Без полосы правила шага 1 (конец за стыком, ломаная, толщины попутчика, изгиб) принудительно выключены — `BEZ_POLOSY` в podtyazhka.py; /try как main.
- Признак листа «изгиб» → `etazhi.izgib` в итоге /try (`contracts/trial.ts`), служебно.

## Как сейчас (01.12 вечер)
- Отрабатываем один лист — Воронеж a1-211010 (владелец TG 3124/3142): на своей линии 24 из 31; остались w26, w27 (повёрнутый рисунок), w28, w30, w5, w6, w31.
- Мерка владельцу — только «на своей линии» (своей полосой/цепочкой), не «сдвинуто».
- Включение на /try — после Воронежа и стенда 150 (порча ≤ 2 %), каждое правило — выключатель + синтетика + «отпало 0».
- Изгиб листа не исправляем (TG 3149); отклонённое — ADR-0529, план § 15.
- Тесты: `tests/floorplan/test_podtyazhka.py`; стенд порчи — `tools/floorplan/etazhi/stend_v2/`.
