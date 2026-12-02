---
tier: 1
topic: data-model
scope: Схема БД, миграции, pgvector
tier2: "../../docs/tech-spec-ts-stack.md"
updated: 2026-12-02
importance: high
source: manual
status: working
source_of_truth: supporting
last_verified: 2026-11-26
review_after: 2026-12-05
---

# Data Model — Tier 1 сводка

Истина — код: `db/schema.ts` (Drizzle) + `db/init/*.sql`; агрегаты — `contracts/*` (Zod).

## Реализовано (прод-БД)
- **projects** (ADR-0008) — комната jsonb `data` + `session_id`.
- **generation_runs / steps / assets** (ADR-0013) — трейс: прогон → шаг → ассеты (TRACE_DIR); `generation_seq`.
- **estimates / link_clicks / link_routes** (ADR-0016) — смета jsonb + лог кликов `/go/` + маршруты реф (домен→шаблон).
- **leads / lead_messages** (К6) — лиды «найти дешевле» + переписка; согласие с версией (`consent_version`), срок — `LEADS_RETENTION_DAYS` (`modules/retention/run.ts`); не задан — без удаления.
- **style_results** (ADR-0038) — итог квиза: `session_id` PK → `style`; `/lab`.
- **mesh_review_* / mesh_audit_*** (`007`, `010`, `021`, `035`) — проверка мешей; **cutout_check_*** (`039`) — вырезки.
- **rate_limits / share_requests** (`013`, ADR-0256); **managers / sends / send_events / signal_outbox /
  dedup_marks / tg_updates** (`014`, ADR-0257); **flat_configs** (`011` создаёт; `012` placements; `015` base_variant,
  base_snapshot; `020` hidden, collection_id); **collections** (`016`); **page_counters / partner_keys** (`017`); **retention_runs** (`018`); **owner_reviews** (`019`).
- **Проба агента** ([[agent-trial]], `022`–`041`, `050`–`055`): **trial_jobs** (+komnaty/uluchsh/zadaniya) **/ workers / rebuilds / photos / room_edits / opening_edits / photo_* / trial_owner_marks**;
  в `db/schema.ts` — jobs/workers/rebuilds, остальные — raw SQL `lib/trial/repo-*.ts`.

## Изоляция и доступ
- **RLS НЕТ** (одна роль remlab). Изоляция — фильтр `session_id` в коде (`listBySession`).
- **Риск:** `PgRepository.get(id)` (`modules/store/pg-repository.ts`) — без проверки сессии.

## Расширения и миграции
- pgvector есть, не в деле (`001-extensions.sql`).
- Миграции = идемпотентный SQL `db/init/NNN-*.sql`; CI и оба деплоя гонят их одним
  `tools/apply-db-init.sh`. Тут — прод-схема; каталожные — `tools/scout/NNN-*.sql`, `bootstrap.sql` и
  DDL в скриптах (`mesh_queue.py`, `load3.py`) → дев-БД (ADR-0179). drizzle-kit и down-миграций НЕТ.

## Дев-БД каталога (`remlab-devdb`, `tools/scout/`)
`products` (+ `availability_state/page_state/basis`, ADR-0186), `asset_revisions`, `orientation_state`,
`product_photo_current`, `image_url_hd` (ADR-0182), `mesh_generations` (008), `mesh_quarantine` (012, ADR-0276),
`room_catalog`/`room_catalog_runs` (013, 015 `kids`, 017 `photo_alive`), `upholstery` (015), `offer_asset_binding` (016) — [[catalog]],
[[stock-and-dims]], [[mesh-pipeline]].

**Tier 2:** `../../docs/tech-spec-ts-stack.md` §4.
