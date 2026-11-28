# remlab (remont-lab)

**С 28.11 (ADR-0496):** бесплатная платформа «планировка → 3D с реальной мебелью», доход — комиссия
с продаж. «Смета-first» (ADR-0016, `plans/MASTER-cost-first.md`) — история. Рынок РФ → UK.
Стек: TS strict + Next.js + Drizzle + Zod + self-host postgres/pgvector + Gemini +
YooKassa + PostHog (`core/architecture.md`).
Стадия: **ядро сметы М1–М3 в проде** (`remont-lab.online`), Директ (автопилот dry-run).
**Фокус — М5 «мебельный трек»** (каталог → меши на Salad → демо для партнёра) по решению
владельца 05.09 (ADR-0187): до принятия демо, затем М2–М4. Снимок — `project-state.md`.
Владелец не пишет код → приоритет самопроверяемости (тесты/CI/observability/гардрейлы).
**Говорить с владельцем просто:** без терминов, кратко, каждый пункт — с «зачем» (правило 05.09).

## Память и старт
Tier 0 = этот файл + INDEX + `.claude/rules/*.md`; Tier 2 = `.memory_bank/**` + `docs/*`.
@.memory_bank/INDEX.md
Сначала: `source-of-truth.md` (истина при конфликте) → `project-state.md` (где проект).
При компакции сохранить: активный план (slug+статус), изменённые файлы, next steps, блокнот.

## Критично
Правила — реестр `.memory_bank/rules/` (свод 23.11: P-069…P-075 + правила продукта); индекс и гейты — `.claude/rules/`.

## Команды
`pnpm test` · `pnpm e2e` · `pnpm typecheck` · `pnpm lint` · `pnpm build` · `./deploy.sh`
Схема БД — канон `db/init/` + `tools/apply-db-init.sh`; `pnpm db:migrate` (лишь 14 таблиц) неполная — не для новых БД.

## Решения человека (не Claude)
Партнёрки/Гдеслон; кэшбек; цены paid-ступеней; модель после бенча; источники прайсов; дизайн экранов; юр. вопросы.

По путям (.claude/rules/): `code-standards` (ts/tsx) · `ui-rules` (app/components) · `pipeline-tracing`.
