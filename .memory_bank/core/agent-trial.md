---
tier: 1
topic: agent-trial
scope: Проба агента (UK) — воркер, стадии, тур /try
tier2: "../plans/MASTER-agent-trial.md"
updated: 2026-12-11
importance: high
source: _intake/session-scratch.md
status: working
source_of_truth: canonical
last_verified: 2026-12-11
review_after: 2026-12-24
---

# Проба агента — Tier 1

План → стены → комнаты → мебель → фото; итог — `/demo` под план (ADR-0372). С 29.11 — `plans/try-skvoznoy-02.md`; ADR-0503…0526.

## По коду (подробно — Tier 2, § «Справка по коду»)
- **Задание:** `app/try/page.tsx` → `POST /api/trial` → `trial_jobs` (`db/init/022-trial-jobs.sql` … 056; 056 — стадии verify/redraw второго прохода); лимиты ADR-0371.
- **Воркер DEV:** `tools/floorplan/worker.py`, юнит `remlab-trial-worker`; не берёт при < 3 ГБ, ≥ 2 ждущих в heavy-slot, прод не 200, сбоях подряд; чтение — стоп с 97 % недели, служба может ставить ниже (`OPUS_AGENT_WEEK_HARD`) (TG 6251, P-072).
  **Пул** (с 02.12): N заданий сразу, N = min((своб. ОЗУ − `TRIAL_MEM_MIN_GB`)/`TRIAL_POOL_MB_NA_LIST`,
  запас учёток по `TRIAL_POOL_PCT_NA_CHTENIE`); `TRIAL_POOL_MAX=1` — аварийно по одному.
- **Стены:** `TRIAL_READER` (ADR-0498): `legacy` (умолч. в коде) — `pipeline.py`; `etazhi` — `try_etazhi.py`; **живой воркер — `etazhi`**.
- **Стадии, тур, правка агентом, фото:** `conveyor.py` → `trial_demo.py` → `trial_bedroom.py`; тур `app/try/[id]/tour/`.

## Путь Этажей по шагам (живое, 02.12)
- Задание = два процесса `try_etazhi.py job` подряд: **komnaty** (до таблицы), затем **build**. Внутри задания шаги по очереди;
  параллельны читатели подписей `labels5 ‖ labels6` (до таблицы 7–42 с) и замеры полос подтяжки — 4 процесса (`polosa_potokov`). Разные задания идут вместе — пул.
- «Далее» жмёт сервер сам (`lib/trial/komnaty-auto.ts`; `TRIAL_KOMNATY_SHOW=1` вернёт таблицу): build берётся через 0–2 с.
- build: агент Opus (`agent_step`, `heavy_slot`, срок 600 с) → подтяжка, поиск формы, пластилин → `result.json` (второй проход для плохих по В3 — ВЫКЛ с 07.12, `tools/scout/rules/try-vtoroj-prohod.json`, ADR-0543); 3D (v1-walls) — только
  после ответа агента: чтение листа и 3D не параллельны.
- Честное число «хороших» — по В3, не по сырому «на линии» (ADR-0539).
- Вызов агента: повтор при переустановке claude (`tools/floorplan/uchetki.py:zapustit`); потолок выхода по усилию — `opus_agent.py:potolok` (`tools/floorplan/rules/opus_agent.json`).
- ВЫКЛ на живом: второй проход, улучшатель, агент фоном, приписка, проверка GPT (выключатели — Tier 2).

Детали — Tier 2; уроки — `lessons/floorplan-trial.md`.
