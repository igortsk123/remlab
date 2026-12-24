# Memory Bank — Index (Tier 0)

remlab — бесплатная платформа «планировка → 3D с реальной мебелью», доход — комиссия (ADR-0496, с 28.11). Один факт — в одном месте;
банк = канон, авто-память харнесса = per-user, мост — `/memory-check`.

## Decision tree — что читать (Tier 1 `core/*` → Tier 2 по `tier2:`)

<!-- GENERATED:decision-tree START -->
<!-- Таблицу регенерирует tools/memory-audit.mjs из frontmatter. Не редактируй вручную. -->

| Задача (scope) | Tier 1 | Tier 2 |
|----------------|--------|--------|
| Интеграции, доступы | `core/access-and-integrations.md` | `domain/integrations.md` |
| Проба агента (UK) — воркер, стадии, тур /try | `core/agent-trial.md` | `plans/MASTER-agent-trial.md` |
| 3D-конфигуратор квартиры | `core/apartment-configurator.md` | `domain/flat3d-configurator.md` |
| Стек, модули, деплой | `core/architecture.md` | `../docs/tech-spec-ts-stack.md` |
| Каталог — фиды, свежесть, сторожа | `core/catalog.md` | `domain/catalog-enrichment.md` |
| Схема БД, миграции, pgvector | `core/data-model.md` | `../docs/tech-spec-ts-stack.md` |
| Демо для партнёра | `core/demo-planner.md` | `domain/demo-planner-ui.md` |
| Сценарии /demo | `core/demo-scenarios.md` | `domain/demo-scenario-map.md` |
| Деплой/откат/сервер exit-fi | `deployment.md` | `domain/deployment-details.md` |
| Смета — калькуляторы, /go/ реф | `core/estimate.md` | `domain/pricing-works-ru.md` |
| Этажи — РФ-планы → 3D | `core/etazhi-plans.md` | `domain/etazhi-vneshnee-issledovanie-2026-11-26.md` |
| Мебель — сеты, визуализация | `core/furniture.md` | `domain/viz-fidelity-playbook.md` |
| Цели v0.4 — сценарий, монетизация, порядок ступеней | `core/goals.md` | `plans/MASTER-cost-first.md` |
| Source-KB из книг — спека, KB0–KB9 | `core/knowledge-db.md` | `../remlab_knowledge_db_v1/spec/SPEC_source_kb_v1.md` |
| Расстановка: правила, зоны, прод-ядро | `core/layout.md` | `domain/occupancy-rules.md` |
| Лид-канал — заявка, TG-бот | `core/leads.md` | — |
| Уроки перед планированием — что НЕ сработало | `core/lessons.md` | `lessons/README.md` |
| Композиция гостиной — доли | `core/lr-composition.md` | `domain/lr-composition-guide.md` |
| Ссылка менеджера покупателю — сигналы, страница, бот | `core/manager-links.md` | `domain/manager-links.md` |
| Рынок RU/UK — спрос, монетизация | `core/market.md` | `domain/market-research.md` |
| Реклама — Яндекс, семантика | `core/marketing-acquisition.md` | `domain/wordstat-semantics.md` |
| Цвет мешей — диагноз, мерка, рычаги | `core/mesh-color.md` | `domain/viz-fidelity-playbook.md` |
| Приёмка мешей владельцем — /lab/mesh-audit | `core/mesh-owner-audit.md` | `completed_plans/mesh-owner-audit.md` |
| 3D-меши — генерация, учёт, приёмка | `core/mesh-pipeline.md` | `domain/viz-fidelity-playbook.md` |
| Пул нод Salad — тарифы, деньги | `core/mesh-pool.md` | `domain/mesh-pool-ops.md` |
| Прогон мешей — РАБОЧИЙ вариант, старт, остановка | `core/mesh-run.md` | `domain/mesh-run-playbook.md` |
| Трейсинг AI-пайплайна — лог, разбор | `core/observability-tracing.md` | `domain/observability.md` |
| Застройщик, ЖК, квартира, цена — данные | `core/partners.md` | `completed_plans/b2b-06-apartment-as-data.md` |
| Фото по кнопке — рендер | `core/photo-render.md` | `domain/viz-fidelity-playbook.md` |
| Порядок конвейера — от фида до расстановки | `core/pipeline-order.md` | `domain/pipeline-order-details.md` |
| Подтяжка стен /try — шаги 0–1, мерка | `core/podtyazhka-sten.md` | `plans/try-podtyazhka-sten-01.md` |
| Бизнес-контекст — кто, зачем, как зарабатываем | `product_brief.md` | `domain/brief-details.md` |
| Регресс-защита — тесты, CI, гардрейлы | `core/regression-net.md` | `../docs/tech-spec-ts-stack.md` |
| Замер комнаты по фото | `core/room-measurement.md` | `domain/room-measurement.md` |
| Шаблоны комнат — порядок, паспорт, листы | `core/room-templates.md` | `domain/room-templates.md` |
| Покраска мешей v3 — этапы, код, статус | `core/stablegen-paint.md` | `plans/paint-photo-fill-01.md` |
| Размеры: наличие, честность, парсер, footprint | `core/stock-and-dims.md` | `domain/stock-and-dims.md` |
| Стили — паспорта, скоринг, сеты | `core/styles.md` | `domain/interior-styles.md` |
| Правка рамкой /try (Z44) | `core/trial-ramka.md` | `plans/etazhi-dorabotka-01.md` |
| Исключения /try | `core/try-isklyucheniya.md` | `domain/try-isklyucheniya.md` |
| Stage 1 UX-flow, аналитика | `core/user-flow.md` | `domain/user-flow-details.md` |
| Спальня — каталог, наборы, показ, детская | `core/bedroom.md` | `domain/pipeline-order-details.md` |
| Дизайн демо в Фигме | `core/design-figma.md` | `completed_plans/design-01-figma-export.md` |
| Состав гостиной — роли и пригодность | `core/lr-checklist.md` | `domain/living-room-checklist.md` |
| Опрос на /demo | `core/onboarding-quiz.md` | `domain/onboarding-quiz.md` |
| UI/UX экранов remlab — что проверять при рисовании и приёмке (сводка; правила с кодами и ссылками — в tier2) | `core/ux-baza.md` | `domain/ux-baza.md` |
<!-- GENERATED:decision-tree END -->

## Always-on и «что сейчас»
`source-of-truth.md` · `project-state.md` · `decisions.md` (индекс; тексты — `decisions/`) · `deployment.md` · уроки — `core/lessons.md` → `lessons/` ·
правила — `rules/INDEX.md` (индекс — `.claude/rules/00-operating-index.md`) · сейчас делаем — `plan-zadach.md` · как будет — `guides/product-book.md` ·
роли и токены — `guides/orchestration.md` · гайды — `guides/README.md` · планы — `plans/MASTER-cost-first.md`, `plans/README.md` § «Сейчас в работе», архив `archive/plans/` ·
обслуживание — `/memory-check`, `/memory-cleanup`, `METADATA_SCHEMA.md`, `changelog/memory-log.md`.
