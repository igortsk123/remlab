---
tier: 1
topic: user-flow
scope: Stage 1 UX-flow, аналитика
tier2: ../domain/user-flow-details.md
updated: 2026-11-18
importance: high
source: manual
status: working
source_of_truth: supporting
last_verified: 2026-12-07
review_after: 2027-01-07
---

> ⚠️ ADR-0016: **v0.4 «Смета-first»** — `plans/MASTER-cost-first.md`; v0.3-детали ниже — историч.

# User Flow — Tier 1

## Навигация (v0.4, сквозная шапка — ADR-0017)
Одна шапка `SiteHeader.tsx`: логотип + «Моя лаборатория»; ряд материалы · ремонт · Дизайн ·
Стили · Советы; адаптив ≤700/≤480 (урок 7 [[lessons]]); активный раздел — заливка (кнопки расчёта) или жирный (остальные).
Главная = ХАБ из шести плиток и два CTA.
- `/styles` (игра-карточки, `components/StyleQuiz.tsx`), `/sovety`, `/start`, `/calc/remont` — за заглушкой `ComingSoon`
  (без `NEXT_PUBLIC_SHOW_WIP=1`; с флагом — прежнее содержимое); `/lab` — центр сохранений (ADR-0038, вкладки `?tab=`, «Мой стиль» → `style_results`).
Детали — `completed_plans/site-nav-and-scenarios.md`.

## AI-флоу (Stage 1 → ступень М5; сверено 2026-08-06) — детали Tier 2
Экраны `/start` →
`/p/[id]/{brief→select→preview→paywall}`, `/rooms`, `/soon` (fake-door, событие не эмитится). Выбор
управляет генерацией: `/select` — `runAnalyze` + keep/change/remove (`objectChoices`) + стиль + `wish`;
«Сгенерировать» → `runGenerate` (restyle+ideas). Превью бесплатно, полный план 490 ₽
(`app/p/[id]/paywall/page.tsx:PRICE`) — «Открыть полный план» на `/preview` ведёт на `/paywall`. ⚠️ Код-долг: товары seed (`modules/ideas:buildCatalog`),
«Освежить» и вар.2/3 нет, оплата — заглушка (`app/actions.ts:unlockPack`; кнопка YooKassa — лишь у виз., `app/viz-actions.ts`; вебхук `app/api/pay/yookassa/webhook/route.ts` пишет `pack_unlocked`).

**Избранное (18.10, ADR-0306/0307):** ♡ → коллекция «<Комната> #N» с секретом (`modules/collections/repository.ts`; v3 `roomId/styleId` — `contracts/collection.ts`);
корзина сертификата по комнатам (`lib/basket/basket.ts`); главная — стили и назначенные комнаты (home-mix-01, `tools/scout/flat215-demo/index.html:homeModel`), липкая шапка, «назад» через `history.state`.
Карта 1.1, 1.5, 2.13–2.15, 2.33–2.36.

## Аналитика
`lib/analytics.ts` (PostHog, no-op без ключа), сверка 18.11: 17 событий объявлено (`EventName`), 12 эмитится (перечень — Tier 2); цель Метрики `calc_started` — `lib/calc/started-goal.ts`.

**Отчёт застройщику (ADR-0265):** `/partner/report#<ключ>` — воронка по ссылкам менеджеров
(`modules/partner-report/report.ts:buildReport`) + анонимные счётчики `/api/events`; детали — Tier 2.

**Tier 2:** `../domain/user-flow-details.md`; полный CJM — `../../docs/cjm-ux-v0.2.md`.
