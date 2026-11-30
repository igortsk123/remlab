---
tier: 1
topic: agent-trial
scope: Проба агента (UK) — воркер, стадии, тур /try
tier2: "../plans/MASTER-agent-trial.md"
updated: 2026-11-30
importance: high
source: _intake/session-scratch.md
status: working
source_of_truth: canonical
last_verified: 2026-11-19
review_after: 2026-12-10
---

# Проба агента — Tier 1

План → стены → комнаты → мебель → фото; итог — `/demo` под план (ADR-0372).

С 29.11 — план `plans/try-skvoznoy-02.md` (ADR-0503); выкаты ADR-0504; правила владельца вечера — ADR-0507; факты сборок — ADR-0509; 30.11 — ADR-0518. Таблицу комнат жмёт сервер (`lib/trial/komnaty-auto.ts`).

## По коду
- **Задание:** `app/try/page.tsx` → `POST /api/trial` → `trial_jobs` (`db/init/022-trial-jobs.sql` … 038); лимиты — ADR-0371
  (`lib/trial/upload-limits.ts`, `own-key.ts`), хранение 30 дн (`lib/trial/config.ts:trialFileHours`).
- **Воркер DEV:** `tools/floorplan/worker.py`, юнит `remlab-trial-worker`, аренда `lib/trial/repo-worker.ts`; не берёт при < 3 ГБ,
  ≥ 2 тяжёлых (`worker.py:heavy_waiting`), прод не 200; правка — после перезапуска. Исходник покупателю — нет (0418).
- **Стены:** `tools/floorplan/pipeline.py`, лист `tools/floorplan/bench.py:dev_sheet` (ADR-0374), балкон `outdoor` (ADR-0375),
  регресс `tools/floorplan/regress.py`. Площадь ↔ подпись — `tools/floorplan/area_checks.py`.
- **Стадии:** `tools/floorplan/conveyor.py` → гостиная `tools/scout/trial_demo.py` → спальни `tools/scout/trial_bedroom.py`
  (стиль — ≤ 16 вызовов решателя, `STYLE_SOLVES`, ADR-0414); данные `tools/scout/trial_bundle.py`; нет масштаба — `awaiting_check`
  (`trial_bundle.py:size_check`); «Обустроить» на /try снято (`tools/scout/flat215-demo/index.html:TR_FURNISH_OFF`).
- **Тур:** `app/try/[id]/tour/[[...path]]/route.ts`; витрина закреплена (`lib/trial/tour-bundle.ts:ensureJobRelease`), обновляют
  `tools/floorplan/reissue.py` и «Обустроить»/«Перечитать» (`lib/trial/tour-bundle.ts:repinCurrentRelease`). Ссылка покупателя
  закрыта до «Подтвердить планировку» (`lib/trial/buyer-gate.ts`, ADR-0386); проёмы (ADR-0399); исходник —
  агенту по `?k=` (`lib/trial/tour-source.ts`).
- **Товары:** `trial_bundle.py:catalog_goods`, £ — `trial_bundle.py:uk_money`.
- **Правка агентом (ADR-0373):** `tools/floorplan/room_edits.py`, `tools/floorplan/opening_edits.py`; черновики
  `lib/trial/repo-draft.ts`, пересчёт `lib/trial/repo-confirm.ts`. **Перечитать (ADR-0377):** `conveyor.py:Reparse`.
- **Фото:** `trial_bundle.py:photo_ok`; ≤ 10 за 24 ч (`lib/trial/repo-photo.ts`), у тура (034). **Автофото (ADR-0416):**
  подтверждение → партия ≤ 5 комнат × C1/C2 (`lib/trial/auto-photos-queue.ts`, `tools/scout/rules/tour-auto-photos.json`, 036–037),
  съёмщик `tools/ops/tour-auto-photos.mjs` (таймер `remlab-tour-photos`).

Детали — Tier 2; уроки — `lessons/floorplan-trial.md`.
