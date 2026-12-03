# Core — Tier 1 короткие сводки

> Файлы по 2–3 KB. Читаются как первый drill-down из `INDEX.md`. Каждый имеет frontmatter
> (`topic`/`tier:1`/`scope`/`tier2`/`updated`) и финальную строку `Tier 2:` для расширения.
> Шаблон новой сводки — `_template.md`. Типовые темы: `product`, `architecture`, `data-models`,
> `flows`, `access-and-integrations` (+ домен-специфичные).

## Реестр сводок

<!-- GENERATED:core-registry START -->
<!-- Таблицу регенерирует tools/memory-audit.mjs из frontmatter. Не редактируй вручную. -->

| Файл | topic | Когда читать (scope) | Tier 2 | updated |
|------|-------|----------------------|--------|---------|
| `access-and-integrations.md` | access-and-integrations | Интеграции/доступы — ключи, клиенты | `../domain/integrations.md` | 2026-11-30 |
| `agent-trial.md` | agent-trial | Проба агента (UK) — воркер, стадии, тур /try | `../plans/MASTER-agent-trial.md` | 2026-12-02 |
| `apartment-configurator.md` | apartment-configurator | 3D-конфигуратор квартиры — устройство | `../domain/flat3d-configurator.md` | 2026-11-24 |
| `architecture.md` | architecture | Стек, модули, генерация, деплой — по коду | `../../docs/tech-spec-ts-stack.md` | 2026-11-21 |
| `catalog.md` | catalog | Каталог — загрузка из фидов/API, свежесть, сторожа | `../domain/catalog-enrichment.md` | 2026-12-02 |
| `data-model.md` | data-model | Схема БД, миграции, pgvector | `../../docs/tech-spec-ts-stack.md` | 2026-12-02 |
| `demo-planner.md` | demo-planner | Демо-планировщик для партнёра — расстановка и кадр | `../domain/demo-planner-ui.md` | 2026-11-18 |
| `demo-scenarios.md` | demo-scenarios | Сценарии /demo — кнопки, проверки, дефекты | `../domain/demo-scenario-map.md` | 2026-12-02 |
| `estimate.md` | estimate | Смета — калькуляторы, /go/ реф | `../domain/pricing-works-ru.md` | 2026-11-18 |
| `etazhi-plans.md` | etazhi-plans | Этажи — РФ-планы → 3D: чтение нейросетью, проверки, набор | `../domain/etazhi-vneshnee-issledovanie-2026-11-26.md` | 2026-12-02 |
| `furniture.md` | furniture | Мебель — сеты, визуализация | `../domain/viz-fidelity-playbook.md` | 2026-11-19 |
| `goals.md` | goals | Цели v0.4 — сценарий, монетизация, порядок ступеней | `../plans/MASTER-cost-first.md` | 2026-11-28 |
| `knowledge-db.md` | knowledge-db | Source-KB из книг — спека, KB0–KB9 | `../../remlab_knowledge_db_v1/spec/SPEC_source_kb_v1.md` | 2026-11-06 |
| `layout.md` | layout | Расстановка: правила, зоны, прод-ядро | `../domain/occupancy-rules.md` | 2026-11-26 |
| `leads.md` | leads | Лид-канал — заявка, TG-бот | — | 2026-10-18 |
| `lessons.md` | lessons | Уроки перед планированием — что НЕ сработало | `../lessons/README.md` | 2026-11-30 |
| `lr-composition.md` | lr-composition | Композиция гостиной — доли | `../domain/lr-composition-guide.md` | 2026-11-18 |
| `manager-links.md` | manager-links | Ссылка менеджера покупателю — сигналы, страница, бот | `../domain/manager-links.md` | 2026-11-18 |
| `market.md` | market | Рынок RU/UK — спрос, монетизация | `../domain/market-research.md` | 2026-11-18 |
| `marketing-acquisition.md` | marketing-acquisition | Реклама — Яндекс, семантика | `../domain/wordstat-semantics.md` | 2026-11-18 |
| `mesh-color.md` | mesh-color | Цвет мешей — диагноз, мерка, рычаги | `../domain/viz-fidelity-playbook.md` | 2026-11-19 |
| `mesh-owner-audit.md` | mesh-owner-audit | Приёмка мешей владельцем — /lab/mesh-audit | `../completed_plans/mesh-owner-audit.md` | 2026-11-20 |
| `mesh-pipeline.md` | mesh-pipeline | 3D-меши — генерация, учёт, приёмка | `../domain/viz-fidelity-playbook.md` | 2026-12-02 |
| `mesh-pool.md` | mesh-pool | Пул нод Salad — группы, тарифы, деньги, стопоры | `../domain/mesh-pool-ops.md` | 2026-11-28 |
| `mesh-run.md` | mesh-run | Прогон мешей — РАБОЧИЙ вариант, старт, остановка | `../domain/mesh-run-playbook.md` | 2026-12-02 |
| `observability-tracing.md` | observability-tracing | Трейсинг AI-пайплайна — лог, разбор | `../domain/observability.md` | 2026-11-18 |
| `partners.md` | partners | Застройщик, ЖК, квартира, цена — данные | `../completed_plans/b2b-06-apartment-as-data.md` | 2026-11-18 |
| `photo-render.md` | photo-render | Фото по кнопке — рендер, «Улучшить», машина Salad | `../domain/viz-fidelity-playbook.md` | 2026-11-19 |
| `pipeline-order.md` | pipeline-order | Порядок конвейера — от фида до расстановки | `../domain/pipeline-order-details.md` | 2026-11-19 |
| `podtyazhka-sten.md` | podtyazhka-sten | Подтяжка стен /try — шаги 0–1, мерка | `../plans/try-podtyazhka-sten-01.md` | 2026-12-03 |
| `regression-net.md` | regression-net | Регресс-защита — тесты, CI, гардрейлы | `../../docs/tech-spec-ts-stack.md` | 2026-12-02 |
| `room-measurement.md` | room-measurement | Замер комнаты по фото | `../domain/room-measurement.md` | 2026-11-18 |
| `room-templates.md` | room-templates | Шаблоны комнат — порядок, паспорт, листы | `../domain/room-templates.md` | 2026-11-18 |
| `stablegen-paint.md` | stablegen-paint | Покраска мешей v3 — этапы, код, статус | `../plans/paint-photo-fill-01.md` | 2026-11-23 |
| `stock-and-dims.md` | stock-and-dims | Размеры: наличие, честность, парсер, footprint | `../domain/stock-and-dims.md` | 2026-11-18 |
| `styles.md` | styles | Стили — паспорта, скоринг, сеты | `../domain/interior-styles.md` | 2026-11-18 |
| `user-flow.md` | user-flow | Stage 1 UX-flow, аналитика | `../domain/user-flow-details.md` | 2026-11-18 |
| `bedroom.md` | bedroom | Спальня — каталог, наборы, показ, детская | `../domain/pipeline-order-details.md` | 2026-11-24 |
| `design-figma.md` | design-figma | Дизайн демо в Фигме — книги, пересборка | `../completed_plans/design-01-figma-export.md` | 2026-11-10 |
| `lr-checklist.md` | lr-checklist | Состав гостиной — роли и пригодность | `../domain/living-room-checklist.md` | 2026-11-13 |
| `onboarding-quiz.md` | onboarding-quiz | Опрос-знакомство на /demo — показ, стили, приёмка | `../domain/onboarding-quiz.md` | 2026-11-18 |
<!-- GENERATED:core-registry END -->

> Реестр и decision tree в INDEX регенерирует `tools/memory-audit.mjs` (или `/memory-check`
> вручную, без Node). Создал сводку — проставь frontmatter и запусти аудит: он сам впишет её
> и в реестр, и в decision tree. Руками таблицы не правим.
