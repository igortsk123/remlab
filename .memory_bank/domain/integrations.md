---
tier: 2
topic: integrations-details
scope: Детали внешних интеграций — эндпоинты, форматы запросов/ответов, env-переменные, конфиги, цены
tier1: ../core/access-and-integrations.md
updated: 2026-12-31
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-01
---

# Интеграции — детали (Tier 2)

> Значения секретов тут НЕ хранятся — только ГДЕ они лежат и КАК устроен доступ.
> Сводка-реестр: `../core/access-and-integrations.md` (tier1).


## Содержание
1. Google Gemini — через шлюз Vercel по умолчанию (ADR-0277), прямой ключ — запасной путь
2. OpenAI — ключ есть ✅ (автопилот рекламы + ИИ-фолбэк разбора ссылок в приложении)
3. Observability — PostHog (ADR-0012)
4. Affiliate-сеть и фиды (М0/v0.4 — КЛЮЧЕВАЯ; доступ есть, в приложении кода нет, фиды — `tools/scout/`)
5. Трейсинг пайплайна + imagor (ADR-0013)
6. Деплой / CI-доступы (ADR-0011)
7. Яндекс: Wordstat / Директ / Метрика — доступ есть ✅ (проверен 2026-07-11)
8. Цены (ориентир, 2026)
9. Гдеслон: свежесть фидов и наличие (2026-08-02, ADR-0045)
10. UI-иконки (перенос из Tier1-сводки, 2026-08-02)
11. fal.ai — inference-API (добавлено 2026-08-04)
12. Реестр
13. Codex (OpenAI CLI) — постоянная сессия-советник (16.08.2026)
14. Sketchfab — модели-заглушки для сцены (01.09.2026)
15. Vercel AI Gateway (26.08)
16. fal.ai (2026-08-05 → 28.08)
17. Рендер-сервис: фоновые задания, реестр кадров, миниатюры (02.09)
18. Гдеслон — фиды vs API (сверено 03.09, ADR-0171)

## Google Gemini — через шлюз Vercel по умолчанию (ADR-0277, 14.10)
- **Сейчас (сверено 18.10):** `AI_PROVIDER` по умолчанию `gateway` (`docker-compose.yml`) → клиент
  `lib/providers/gateway.ts` (OpenAI-совместимый `chat/completions` шлюза, ключ `VERCEL_AI_GATEWAY_KEY`, модели
  `google/gemini-3.1-flash-image` и `google/gemini-2.5-flash`). Прямой `lib/providers/gemini.ts` — только при
  `AI_PROVIDER=gemini` (`lib/providers/index.ts:realProvider`); прямой ключ Google отключён 14.10. `GEMINI_API_KEY`
  всё равно обязателен в `/opt/remlab/.env`: без него деплой падает (`infra/server/deploy-remote.sh`).
- Ниже — прямой путь (запасной):
- **Задачи:** генерация картинок И анализ фото/текст (одним ключом закрыты обе).
- **Модели:** картинки — `gemini-3.1-flash-image` (Nano Banana 2); текст/зрение — `gemini-flash-latest`.
- **Эндпоинт:** `https://generativelanguage.googleapis.com/v1beta/models/<model>:generateContent`,
  заголовок `X-goog-api-key`. Картинка: `generationConfig.responseModalities:["IMAGE"]`, ответ —
  `candidates[0].content.parts[].inlineData{mimeType,data(base64)}`.
- **Ключ:** `GEMINI_API_KEY` — только в `.env`/`.env.local` (gitignore), на сервере `/opt/remlab/.env`.
  Значение НЕ в git/памяти. Проверен рабочим 2026-07-01.
- **Клиент в коде:** `lib/providers/gemini.ts` / `lib/providers/gateway.ts` (fetch, без SDK) за интерфейсами `lib/providers/types.ts`.
  Фабрики — `lib/providers/index.ts` (`getImageProvider` / `getVisionProvider`). Ошибки — `Result<T,E>`.
- **Смоук:** `pnpm smoke:providers` (реальный вызов, не в CI). Юнит на моках — `tests/unit/providers.test.ts`.

## OpenAI — ключ есть ✅ (автопилот рекламы + ИИ-фолбэк разбора ссылок)
- Ключ соседей (`v0-health-card/backend/.env`) жив (проверено 2026-07-11: биллинг ок, доступ
  gpt-4.1/gpt-5/5.1) — прежняя запись «ключа НЕТ» от 2026-07-01 неверна. Значение —
  `_secrets/ACCESS.md`; на сервере — `/opt/remlab/ads-watchdog/.env`.
- Используется: ads-watchdog `infra/server/ads-watchdog/common.py:llm_for_ads` — тексты объявлений на `gpt-5.1-chat-latest`
  (`OPENAI_AD_MODEL` меняет; бенч 2026-07-11: RU лучше Gemini), нет `OPENAI_API_KEY` или ошибка → Gemini `gemini-flash-latest`. Приложение: ИИ-фолбэк разбора ссылок
  `lib/calc/link-parse-ai.ts` — модель OpenAI через шлюз Vercel (`lib/providers/index.ts:getExtractProvider`, ключ
  `VERCEL_AI_GATEWAY_KEY`, модель `EXTRACT_MODEL`, по умолчанию `openai/gpt-4o-mini`, ответ строго JSON, срок 12 с; ADR-0026).
  Прямого ключа OpenAI у приложения нет.
- Гоча GPT-5.x: reasoning-токены съедают `max_completion_tokens` — ставить с запасом (≥2000).

## Observability — PostHog (ADR-0012)
- **Что:** аналитика + ошибки. Клиент `lib/analytics.ts` (`track`/`captureError`), REST `POST {host}/capture/`.
- **Ключ:** `POSTHOG_KEY` (+ `POSTHOG_HOST`, дефолт `https://eu.i.posthog.com`) в env. Без ключа — no-op.
- ⚠️ Одним ключом на проде НЕ включить: compose передаёт в app явный `environment:`-список без
  `POSTHOG_*` — нужна правка compose.
- **События (сверено 18.10):** 17 объявлено в `lib/analytics.ts` (`EventName`), 12 эмитится (11 `track(...)` и `app_error`; сверено 18.11); `brief_completed`/`style_selected`/`paywall_viewed`/`cost_fake_door_viewed`
  и `estimate_saved` объявлены, но в PostHog НЕ уходят (`estimate_saved` идёт в Метрику через `trackGoal`, `components/calc/ResultView.tsx:63`).
- Бесплатный тариф PostHog: 1M событий/мес. Sentry не заводим (покрыто PostHog).

## Affiliate-сеть и фиды (М0/v0.4 — КЛЮЧЕВАЯ; доступ есть, в приложении кода нет, фиды — `tools/scout/`)
- **Статус 2026-08-01 (ADR-0042):** аккаунт Гдеслон есть, **доступ одобрен к 14 магазинам**.
  Merchant ID (mid = `_id` магазина в фиде Гдеслона; файла `shops.json` в репо нет): divan.ru 112923, sanok.ru 109882, petrovich.ru 94804,
  ormatek.com 93965, nonton.ru 116933, askona.ru 111950, tvoydom.ru 99272, lemanapro.ru 95644,
  mnogomebeli.com 114667, maxidom.ru 117043, lazurit.com 102708, gipfel.ru 112098,
  divanboss.ru 114082, h-f-l.ru 110353. План интеграции — `archive/plans/gdeslon-catalog.md`.
- **Гдеслон API (подтверждено ресёрчем 2026-08-01, доки = FAQ gdeslon.ru/faq/17,20,21,23,24,26):**
  - **Товарные фиды**: создаются владельцем в кабинете `/export_files/` (выбор магазинов/категорий →
    постоянная ссылка; URL содержит ключ = секрет). Формат **YML (Яндекс.Маркет XML) в ZIP** с одним
    .xml; партнёрские ссылки УЖЕ вшиты в `<url>` (f.gdeslon.ru/cf/…); характеристики — `<param name="…">`
    (габариты «Ширина/Глубина/Высота» — состав зависит от магазина, полноту мерить). Обновление —
    по расписанию магазина. Эталон парсинга — офиц. плагин github.com/GdeSlon/wp-affiliate-shop.
  - **Deeplink (подтверждено живьём 2026-08-01)**: официальный шаблон
    `https://sf.gdeslon.ru/cf/<ПОЛНЫЙ_API_TOKEN>?mid={mid}&goto={encoded_url}`; в фидах ссылки
    `af.gdeslon.ru/cm/{hash10}` (hash10 = первые 10 симв. токена), erid per-merchant — в
    `tagging_ads` оффера. Сид `link_routes` возможен БЕЗ ручного `/deeplinks/`.
    ⚠️ Шаблон содержит токен → строки link_routes не светить в логах.

  - **XML API поиска**: `GET https://api.gdeslon.ru/api/search.xml?q=…&m=<mid>&l=100&p=N&_gs_at=<TOKEN>`
    (токен из `/api_settings/xml`; лимит 100/запрос). Категории: `api.gdeslon.ru/gdeslon-categories.json`
    (публично; мебель = корень 41: 42 детская, 613 кухня, 615 спальня, 617 столы, 619 стулья, 621 корпусная).
  - **Продажи**: `POST https://www.gdeslon.ru/api/orders/` (Basic `ID:key`); state 3=подтверждён, 4=оплачен.
    Постбэки — faq/24 (`GDESLON_POSTBACK_SECRET`). Sub ID: sub_id…sub_id5.
- UK-аналоги позже: Awin/CJ.
- **Пайплайн фидов (Stage 1):** загрузка → нормализация (категории/размеры/цвета/материалы/style_tags) →
  embeddings (image+text) → векторный индекс (pgvector) → ресинк цен/наличия/статуса; фильтр мусора.
- **Атрибуция:** click_id при переходе → постбэк сети «оформлен»/«выкуплен» → атрибутированная покупка
  (события `affiliate_*`). Блокер к проверке: атрибуция web→app МП, cookie duration, реальные ставки.
- **locale-agnostic:** источник фидов/сеть/валюта/rates — через абстракции (РФ→UK без хардкода рубля).
- Значения ключей API сети — только в `.env` (когда появятся), не в память. Детали: `../../docs/master-brief-v0.3.md` §4.4.

## Трейсинг пайплайна + imagor (ADR-0013)
- **imagor** (сжатие картинок, Go+libvips) — сервис `remlab-imagor` на `remlab-net`, **internal-only**
  (без публичного порта), `IMAGOR_UNSAFE=1`, `FILE_LOADER_BASE_DIR=/mnt/data` (том `remlab-traces` ro).
  Клиент — `lib/images/compress.ts`, вызов `${IMAGOR_BASE_URL}/unsafe/fit-in/1536x1536/filters:format(webp):quality(80):strip_exif()/<key>`.
- **Env:** `TRACE_DIR=/app/data/traces` и `IMAGOR_BASE_URL=http://remlab-imagor:8000` прописаны прямо в
  `docker-compose.yml`; из `/opt/remlab/.env` — `TRACE_ADMIN_TOKEN` (гард admin-роутов разбора, только заголовком
  `x-trace-token`; не задан → в production закрыто, открыто только вне production — `lib/trace/admin.ts`) и
  `TRACE_RETENTION_DAYS` (дефолт 90).
- **Данные:** фото-ассеты — на named-томе `remlab-traces` (Docker-managed, bind-пути на хосте НЕТ); трейс — в Postgres
  (`generation_runs/steps/assets`). Разбор: `/api/trace/<N>`, `/api/trace/asset/<id>`, скилл `/trace`, `pnpm trace <N>`.
- Детали архитектуры: `../core/observability-tracing.md`.

## Деплой / CI-доступы (ADR-0011)
- **Реестр образов:** `ghcr.io/igortsk123/remlab-app` (GHCR). Пуш из GitHub Actions встроенным `GITHUB_TOKEN`;
  сервер логинится в GHCR тем же токеном (передаётся в раннере) и делает `docker compose pull` (инкрементально).
- **Сервер:** `/opt/remlab/.env` содержит `POSTGRES_PASSWORD`, `GEMINI_API_KEY` (добавлен 2026-07-01).
  Compose образ = `${REMLAB_IMAGE:-remlab-app:latest}`.
- **CI-деплой-ключ:** `~/.ssh/remlab_ci_deploy` (создан 2026-07-01) — публичная часть в `authorized_keys`
  сервера (вход проверен). Приватную часть нужно положить в GitHub-секрет `DEPLOY_SSH_KEY`, чтобы раннер
  заходил на сервер. Секрет задан — авто-деплой идёт после зелёного «CI gate» на `main` (`.github/workflows/deploy.yml`: `workflow_run`,
  `conclusion == 'success'`); шаги пропускаются, если секрета нет ИЛИ шаг «Нужна ли выкладка» (`tools/ops/deploy-need.sh`) решил, что
  менялись только память/доки или цель — предок уже выкатанной версии). [История: до заведения секрета деплой шаги пропускал.]
  Значения секретов в память НЕ пишем.
- **GitHub PAT (наблюдение CI):** владелец выдал fine-grained токен (у Клода локально, вне репо;
  read-only Actions на 2026-07-01) — хватает читать логи/прогоны, не хватает писать секреты/запускать workflow.

## Яндекс: Wordstat / Директ / Метрика — доступ есть ✅ (проверен 2026-07-11)
- **Откуда:** общий Яндекс-аккаунт владельца с проектом `v0-health-card`; значения токенов —
  `.memory_bank/_secrets/ACCESS.md` (вне git), первоисточник — `v0-health-card/backend/.env`.
  Подробный мануал соседей — `v0-health-card/.memory_bank/yandex_credentials.md`.
- **Wordstat (семантика):** Yandex Cloud search-api, `POST https://searchapi.api.cloud.yandex.net/v2/wordstat/<ep>`,
  заголовки `Authorization: Api-Key <YANDEX_CLOUD_API_KEY>` + `Content-Type: application/json`.
  Эндпоинты (имена проверены живыми вызовами 2026-07-11; в доке health-card два названы неверно):
  `topRequests` (топ фраз+ассоциации, посл. 30 дней), `dynamics` (требует `period:"PERIOD_MONTHLY"`
  и даты RFC3339: `fromDate:"2024-07-01T00:00:00Z"`), `regions` (НЕ `getRegionsDistribution` — тот 404;
  отдаёт count+share+affinityIndex), `getRegionsTree` (справочник id→label).
  Body topRequests: `{"phrase","numPhrases"(1-2000),"regions":["225"=РФ,"213"=Мск,"2"=СПб],"devices":["DEVICE_ALL"]}`.
  `folderId` НЕ обязателен ни для одного из 4 (проверено; в доке соседей помечен блокером — неактуально).
  Счётчики = показы/мес. Скрипт сбора-образец: scratchpad сессии 2026-07-11 `wordstat_collect.sh`.
- **Директ (реклама):** `POST https://api.direct.yandex.com/json/v5/<resource>`, заголовки
  `Authorization: Bearer <YANDEX_DIRECT_TOKEN>`, `Accept-Language: ru`, `Content-Type: application/json; charset=utf-8`;
  body `{"method":"get","params":{...}}`. Токен до ≈2027-04-05, refresh-flow — в ACCESS.md.
  ⚠️ В аккаунте чужие кампании v0-health-card: `708745261` (SUSPENDED) + 26 архивных — НЕ трогать.
  Кампании remlab — 4 (`712721026`, `712722343…345`), роли — `infra/server/ads-watchdog/common.py:CAMPAIGNS`;
  снимок — `../advertising/campaign_state.md`.
  Грабли: autotargeting не удаляется (ставка-минимум при ручной стратегии); минусовка скрупулёзно;
  РСЯ выключена до валидации Поиска.
- **Метрика (аналитика):** наш счётчик **`110599064`** (remont-lab.online; создан 2026-07-11 через
  `POST api-metrika.yandex.net/management/v1/counters`, OAuth тот же; гоча: `code_options`-флаги —
  ЧИСЛА 0/1, не bool). Цели: AI-воронка 01–06 (id 581463533…540) — legacy; отчёт ads-watchdog считает воронку сметы
  (4 цели 581529922…581530035, `infra/server/ads-watchdog/common.py:GOALS`). Код: `lib/metrika.ts`
  (`trackGoal`) + `components/MetrikaPageviews.tsx` (SPA-hit). Чужой счётчик health-card — 108400985.
- **Семантика ниши remlab** (Wordstat-исследование 2026-07-11): `wordstat-semantics.md` (Tier 2).

## Цены (ориентир, 2026)
- Картинка Gemini 3.1 Flash Image: ~$0.045 (512px) / ~$0.067 (1K) / batch −50% (~$0.034 за 1K).
- Анализ фото (vision-вход): доли цента у всех (~$0.0002–0.001/фото) — не лимитирующий фактор.
- Вывод: главный денежный рычаг Stage 1 — стоимость **генерации** картинки; резолюция под free/paid — рычаг.

**Tier 1:** `../core/access-and-integrations.md` — сводка-реестр. Решение по провайдерам — `decisions.md` (ADR-0007).


## Гдеслон: свежесть фидов и наличие (2026-08-02, ADR-0045)
- Выгрузки: ПОСТОЯННЫЕ ссылки export.gdeslon.ru/uploads/exports/<hash>.xml.zip — все 7 в
  `_secrets/ACCESS.md`; фид регенерится на стороне Гдеслона (~ежесуточно, `yml_catalog date`).
- ⚠️ `available` в выгрузках НЕ проставляется (все true) — наличие определять ТОЛЬКО по
  карточкам магазинов: tvoydom — `"quantity":N` в инлайн-JSON (страница ~4 МБ, читать целиком;
  текстовый маркер «нет в наличии» там ЛОЖНЫЙ — из шаблона); nonton/gipfel/sanok — текстовый
  маркер честный; mnogomebeli/divanboss — SPA, карточки для прямого захода 404 → живость =
  модель упоминается на странице серии.
- `products.direct_url` = полный unquote goto= (для SPA-пары — обрезка до серии); реф-переход
  строить deeplink'ом `sf.gdeslon.ru/cf/<токен>?mid=&goto=<direct_url>` — комиссия сохраняется.
- Автоцикл: `tools/scout/refresh_daily.sh` (cron 10:40 — `infra/dev/crontab`; защита от повторного запуска в самом скрипте) → load3.py (upsert,
  снятие исчезнувших) → health.py (только отчёт о живости товаров комплектов `health-report.json`, без записи; карточки — `stock_check.py`, замены — `sets_incremental.py --heal --apply`) → sync_metrics.py (цены/размеры/
  площади/перцентили тиров). XML API search — точечная перепроверка.

## UI-иконки (перенос из Tier1-сводки, 2026-08-02)
PNG 512 от владельца (Drive `1l2j65g8…`) → `public/icons/`; вставлять только `<img>` (sharp в проде нет).

## fal.ai — inference-API (добавлено 2026-08-04)
- Ключ `FAL_KEY`, значение в `_secrets/ACCESS.md`; лежит в `tools/scout/.env` основной копии (исторически найден в `.env` соседнего проекта mltest — с 05.11 он только последний запасной с WARN, `tools/scout/env_keys.py`).
- Баланс: `GET https://rest.alpha.fal.ai/billing/user_balance`, заголовок `Authorization: Key <FAL_KEY>`
  (на 2026-08-04 — $9.03). Баланс исчерпан → ответ **403 «locked»**, не 429: 06.11 22:55 `mask_fal` повторял его как rate-limit 7 ч
  без хода в логе (T-20261106-46); пополнен владельцем 06.11 (TG 258). Вырезку комнат при пустом балансе отключает `CUTOUT_ROOMS_MAX=0`
  (`tools/scout/cutout_sync.py`, ночью обычно 300; T-84), добивает бесплатный local (T-46/3).
- Цены (замер 2026-08-04): SDXL 1024² ≈ $0.0023 · Trellis image-to-3D $0.02/модель ·
  FLUX.2-dev ≈ $0.012 · своя GPU per-second: A100 40G $0.99/час, H100 $1.89/час.
- Расчёт под наш объём: 637 уникальных товаров в 126 комплектах → 3D-ассеты ≈ $13 разово;
  кадр «базовый рендер + 6–10 пообъектных врисовок» ≈ $0.03–0.06. Аренда своей GPU
  ($95–409/мес) окупается от ~5000 кадров в месяц — сейчас не нужна.
- Где применяется: LaMa-стирание в `services/room-measure/run_viz.py`; планируется
  depth-ControlNet + пообъектный инпейнт для мебельного трека (`archive/plans/llm-layout-planner.md`).


## Реестр
| Интеграция | Статус | Задача | Ключи (где) | Код |
|---|---|---|---|---|
| Google Gemini | через шлюз Vercel по умолчанию (ADR-0277); прямой ключ отключён 14.10 | картинки+анализ | `VERCEL_AI_GATEWAY_KEY`; `GEMINI_API_KEY` (обязателен для деплоя) | `lib/providers/gateway.ts`, `lib/providers/gemini.ts` (`AI_PROVIDER=gemini`) |
| OpenAI | ✅ соседский | GPT-5.1 тексты; gpt-image-2 витрина; фолбэк разбора ссылок | `_secrets/ACCESS.md`; `OPENAI_API_KEY` (ads-watchdog, scout); фолбэк ссылок — `VERCEL_AI_GATEWAY_KEY` | ads-watchdog; scout; `lib/calc/link-parse-ai.ts` (через шлюз) |
| PostHog | код есть, прод no-op (ADR-0012) | аналитика+ошибки | `POSTHOG_KEY` не задан | `lib/analytics.ts` |
| Гдеслон | доступ ✅ 14 магазинов (ADR-0042) | фиды→каталог, /go/ реф | `GDESLON_*` в `.env` | app-интеграции нет; scout-разведка живёт (`tools/scout/*`); план `gdeslon-catalog` |
| imagor | активен (ADR-0013) | сжатие картинок, internal | ключей НЕТ (unsafe) | `lib/images/compress.ts` |
| GHCR/CI | авто-деплой ✅ (arm64) | образы + деплой | `GITHUB_TOKEN`; SSH `remlab_ci_deploy` | GitHub Actions |
| Яндекс (WS/Директ/Метрика) | доступ ✅ | реклама/аналитика | `_secrets/ACCESS.md` (вне git) | Директ/Метрика — `infra/server/ads-watchdog/common.py`; счётчик — `lib/metrika.ts`; Wordstat — curl |
| Лид-канал П7 | скелет до токенов | заявки+диалог | `LEADS_*` в `/opt/remlab/.env` — `[[leads]]` | `lib/leads/*` |
| YooKassa | код-скелет, БЕЗ ключей (К5) | оплата 60₽ визуализации; вебхук — только IP ЮKassa + перезапрос статуса, без ключей 403 (ADR-0256) | ключи не заданы (и не проброшены в compose) | `lib/payments/yookassa.ts`, `lib/payments/yookassa-ip.ts` |
| fal.ai | активен ✅ | NB2/Seedream/Flux/SAM2/LaMa per-request | `FAL_KEY` (`tools/scout/.env`, резолвер `env_keys.py`) | scout/mltest |
| РФ-прокси | ✅ ADR-0031 | фолбэк parse-link; квота 1 ГБ | `PARSE_PROXY_URLS`; креды — VPN `_secrets/` | `lib/calc/fetch-page.ts` |

## Codex (OpenAI CLI) — постоянная сессия-советник (16.08.2026)
> **Скоуп правила (20.08.2026):** владелец убрал правило из глобального `~/.claude/CLAUDE.md` —
> оно действует ТОЛЬКО в remlab и sup2; в remlab полный текст — правило P-075 (реестр) (`CLAUDE.md` ссылается на него).
> Два `resume` одной сессии параллельно не запускать: вызовы конфликтуют.
- **Сессия проекта:** `01a00a62-33e2-7051-93c6-37bff5c6937e` (онбординг 16.08: прочитал CLAUDE.md, INDEX, ADR-0099…0106,
  MASTER-zones-v7, свои аудиты, карту кода; конспект — `archive/evidence/codex-onboarding-notes.md`).
- **Сейчас (сверено с P-075 (реестр) 18.10):** сессия 01a00a62 сломана 15.10 (см. ниже) — до нового
  онбординга звать `codex exec --ephemeral --sandbox read-only -C /home/pakar/igor/remlab -o answer.md - < prompt.md`
  (подписка ChatGPT). **Модель (TG 5992/5993, 26.12):** «Астра» владельца = Astra medium и в Codex, и в Azure; «Астра хай» — его словом.
  **С 27.12 (TG 6693):** разночтения, совет, тупик — сразу Astra high через Azure (§ Azure «Советник через Azure»), Codex по подписке — не первым. Умолчание pakardev `~/.codex/config.toml`: `gpt-6.3-astra`, `model_reasoning_effort =
  "medium"` (было `gpt-5.6-sol` high — ответ sol выдали за совет Астры); в ssh без логина codex не в PATH — `/home/pakar/.local/bin/codex`.
  В отчёте советника — строка «модель: …». **Профили `vercel*` ЗАПРЕЩЕНЫ (ADR-0301, 17.10):** деньги шлюза — только для продукта. **Исключение (ADR-0327, 23.10):**
  подписка исчерпана → экономно `--profile vercel-sol` (gpt-6-sol) как запасной; `vercel` (astra) не звать.
  Запуск с router/`r`-оболочки (21.11, лимит подписки до 25.11 15:25): в оболочке нет `VERCEL_AI_GATEWAY_KEY` («Missing environment
  variable») — как `tools/book-check.sh`: `set -a; . tools/scout/.env; set +a; codex exec --profile vercel-sol --ephemeral --sandbox read-only …`
  (файл ключей не читать и не печатать).
  Обёртка `codex-sol` (20.12) сама вызывает `codex exec --profile vercel-sol` — «codex-sol --search exec …» падает rc=2; поиск — флагами
  `-c tools.web_search=true -c web_search="live"` после `codex-sol`. Astra через API — только с «да» владельца на каждый раз; планы — Astra по
  подписке Codex (ADR-0570).
- **Как звали до 15.10:** `codex exec --sandbox read-only -C /home/pakar/igor/remlab -o answer.md resume 01a00a62-33e2-7051-93c6-37bff5c6937e - < prompt.md   (флаги — ДО resume)`
- **[История] Через шлюз Vercel (13.10, ADR-0253; отменено ADR-0301):** когда у подписки ChatGPT кончился лимит или нужна gpt-6-astra —
  `set -a; . tools/scout/.env; set +a; codex exec --profile vercel --sandbox read-only -C … -o answer.md resume <ID> - < prompt.md`.
  Профиль `vercel` — `~/.codex/vercel.config.toml` (model_provider=vercel, `openai/gpt-6-astra`, reasoning medium),
  поставщик `[model_providers.vercel]` — `~/.codex/config.toml` (base_url `https://ai-gateway.vercel.sh/v1`,
  env_key `VERCEL_AI_GATEWAY_KEY`, wire_api `responses`). Проба 13.10: читает код, отвечает верно; счёт — токены шлюза
  (сверка книги ≈ $1–2 на astra). ~~Та же сессия `resume` работает с обоими поставщиками.~~ **Не так (15.10):** после
  вызова сессии через `vercel` её `resume` на подписке падает (`Invalid 'input[N].id': 'fc_…' Expected an ID that begins
  with 'ws'` при сжатии) — сессию 01a00a62 15.10 так и сломали. Подписку и шлюз в одной сессии не смешивать; сломалась —
  `--ephemeral` или новый онбординг. **Кредиты шлюза 15.10 кончились** (402 Payment Required) — профили `vercel*` не
  работают до пополнения Vercel (в списке владельца).
- **[История] Два профиля через шлюз (владелец 13.10; запрещены ADR-0301):** `vercel-sol` (`~/.codex/vercel-sol.config.toml`, gpt-6-sol) — регулярные
  перепроверки, узкие вопросы, повтор своих правок; `vercel` (gpt-6-astra) — большие сквозные сверки, архитектура,
  гипотезы. Цена: sol ≈ впятеро дешевле astra.
  (промпт короткий: «что изменилось с прошлого раза (коммиты/файлы) + вопрос»). Для НЕЗАВИСИМОГО second opinion
  (когда нельзя показывать нашу гипотезу) — по-прежнему `codex exec --ephemeral`.
- Раз в несколько сводов — новый онбординг (сессия распухает/устаревает), старую архивировать (`codex archive <id>`).
- **✅ 02.09.2026 — СОВЕТНИК СНОВА РАБОТАЕТ.** Постоянная сессия ответила по вопросу про пул
  Salad: 14.7 КБ, со ссылками на код репозитория и документацию Salad, за ~9 минут
  (`archive/evidence/q-salad-mesh-pool.answer.md`). Что делали иначе: длинный
  структурированный промпт с замерами и явными вопросами, `-o` в файл, таймаут 900 с.
  Две находки проверены по коду и подтвердились (ADR-0170). Правило `codex-adviser.md`
  снова исполнимо. История отказов ниже оставлена — рецидив возможен.
- **⚠️ 01.09.2026 — СОВЕТНИК НЕ РАБОТАЛ.** Три вызова подряд (постоянная сессия и два
  `--ephemeral`) завершились с кодом 0, но БЕЗ финального ответа: постоянная сессия вернула пустой
  файл `-o`, свежие обрывались после первой реплики (в логе — только план работ и вывод
  инструментов, 936 КБ). Практическое следствие: правило `codex-adviser.md` (случай 5 — план на
  критику до показа владельцу) сейчас не исполняется. Планы `demo-ux-audit` и
  `demo-collection-flow` показаны БЕЗ независимого разбора, это отмечено в самих планах.
  Гипотезы к проверке: распухшая сессия (нужен новый онбординг), вендорный bwrap
  (`warning: Codex could not find bubblewrap on PATH`), лимит вывода.
- Песочница: `/etc/apparmor.d/codex-bwrap-userns` (профиль для vendored bwrap); классификатор auto-mode — правило в
  `.claude/settings.local.json` autoMode.allow.

## Sketchfab — модели-заглушки для сцены (01.09.2026)
> Tier 1: `../core/access-and-integrations.md`
Нужны нейтральные меши вместо крашеных прямоугольников: телевизор, окно, дверь. Отобраны
(все **CC-BY**: коммерческое использование разрешено, ОБЯЗАТЕЛЕН кредит автору — значит нужна
строка с авторами на странице):
- окно ПВХ `7151f52364c24177abbaca26b7451cdb` (Annelida, 11 820 граней) — белый профиль, две створки;
- дверь `25c899e4a6494bf483c081c1f6b2caf9` (ESINDESIGN, 1 760) или набор из пяти
  `6c23d87651ea4559bda349fcda77d22b` (FreeMeshBase, 5 178);
- ТВ на ножках `f90d4fb91dd34b6791e8d66d00f96591` (HippoStance, 2 706);
- ТВ настенный `c91f9ac4de274b5aad362e0f19c3f16b` (abdillaamy, 2 880).

**РЕШЕНО ИНАЧЕ (02.09):** модели взяты из набора **Kenney Furniture Pack**, который УЖЕ лежал на
машине — `~/scout-scenes/kits/kenney` (120 моделей, используется `schema_make.py`/`schema3d.py`).
Лицензия **CC0**: коммерческое использование без ограничений и БЕЗ обязательной ссылки
(`License.txt`), то есть строка с авторами на странице не нужна. Готовы к встройке:
`televisionModern` (72 грани), `doorway`/`doorwayFront` (188/156 — отдельная дверь с коробкой).
Окно `wallWindow`/`wallWindowSlide` и `wallDoorway` идут КУСКОМ СТЕНЫ 10×12.9 — поверх нашей
стены такую панель не поставить, нужен обрез до рамы или своя параметрическая рама.
Встроена дверь: `tools/scout/kit_fixtures.py` печёт цвет материала в грани и выкладывает GLB в галерею
мешей (/test/mesh-pilot10/kit-door/), сцена достаёт его обычным `_scene3d_glb`; соответствие роли и разворот —
`draft_render.FIXTURE_MESH` (только «дверь»). Телевизор из набора снят: собирается по размеру (`draft_render._tv_parts`) —
у готовой модели стойка пересекала экран.

**БЛОКЕР (историческое):** скачивание со Sketchfab требует входа в аккаунт — у агента его нет. Дверь, выбранная
владельцем (`4fc22c8c214444bd84be13c52bbdb538`, «Door 001»), НЕ СКАЧИВАЕТСЯ вовсе: лицензия
Standard, `isDownloadable:false`, платная модель магазина.
**Проверено, что НЕ подходит:** Poly Haven (чистый CC0, скачивание без регистрации) — из 521
модели телевизоры только ламповые винтажные, дверей и окон для квартиры нет вовсе.
Альтернатива без лицензии — сделать свои меши нашим конвейером по фото.
Поиск через открытый API: `https://api.sketchfab.com/v3/search?type=models&q=…&downloadable=true`.


## Vercel AI Gateway (26.08)
> **01.09 — ГРАБЛЯ: у ключа свой лимит расходов.** Отказ приходит как `HTTP 402 Payment Required`
> с телом «API key budget exceeded. Current spend: $10.04, limit: $10.00», при этом на счету
> команды деньги ЕСТЬ (`GET /v1/credits` показывал balance $10.63). Лимит снимается в кабинете
> Vercel (AI Gateway → API Keys → бюджет ключа). Баланс счёта и лимит ключа — РАЗНЫЕ вещи,
> проверять надо оба. Наш `openai_budget` расходы на картинки не считает, поэтому упор в лимит
> приходит без предупреждения.
`https://ai-gateway.vercel.sh/v1`: `/images/edits` (`image[]`, `mask`) для `gpt-image-*`;
`/chat/completions` + `modalities:['image','text']` для Google-картинок — `draft_render._chat_edit`.
Ключ `VERCEL_AI_GATEWAY_KEY`: `_secrets/ACCESS.md` и `/opt/remlab/.env`; клиент `gw_key()`.
Прямые ключи OpenAI без кредитов — рабочий путь только шлюз.
Запасной путь в `tools/scout/llm_gateway.py:chat` — прямой OpenAI (перенесено из Tier 1 12.11).
**Баланс (12.11):** `GET https://ai-gateway.vercel.sh/v1/credits` с заголовком `Authorization: Bearer $VERCEL_AI_GATEWAY_KEY` (ключ — из
`tools/scout/.env`, значение не копировать); `AI_GATEWAY_API_KEY` там же даёт `authentication_error` — не тот ключ. При балансе ≤ 0 отвечают
402 сразу два потребителя: фото на сайте (`AI_PROVIDER=gateway`) и запасной Codex `--profile vercel-sol`. 12.11 в 20:19 баланс −0,0001 $
(total_used 226) → владелец пополнил на 20 $ (TG 1242, 20:51). Тревога «нет денег» — `gateway_no_credits` в дайджесте DEV.
**/try по API (14–15.12, ADR-0565):** Opus 5.5 high через шлюз вместо подписки — `tools/floorplan/api_opus.py`, настройки `tools/floorplan/rules/api-opus.json`; рубильник — файл `~/.config/remlab/trial-opus-put` (`api` | `podpiska`, по умолчанию подписка, без перезапуска); `bez_uchetok: true` — нет свободной учётки подписки → сам на API, сообщение владельцу раз в час; расход после КАЖДОГО запроса — `@remlabmoney_bot` (`tools/floorplan/tg_money.py`: токены, цена, накопительно, баланс шлюза; токен бота — `_secrets/remlabmoney-bot.env`).


## fal.ai (2026-08-05 → 28.08)
Клиент `tools/scout/falmini.py`; на мешах заменён Salad (ADR-0131). Клиент и модели — § «fal.ai — inference-API» выше.

## Рендер-сервис: фоновые задания, реестр кадров, миниатюры (02.09)
- **Фоновые задания.** `POST /api/render` с `async:1` возвращает `{job:<id>}` сразу; состояние —
  `GET /api/job?id=<id>`. Причина: мобильный браузер рвёт минутный запрос («Load failed»), сервер
  при этом досчитывает и отдаёт 200 — деньги потрачены, человек видит ошибку. Воркер ходит ЧЕРЕЗ
  СЕБЯ ЖЕ (`http://127.0.0.1:$DRAFT_PORT/render`), чтобы не дублировать маршрутизацию (прокси на
  DEV + локальный фолбэк). Требует МАРШРУТА `/api/job*` в `/opt/remlab/caddy/Caddyfile` — без
  него опрос даёт 404 (маршрут есть в `caddy/Caddyfile`, едет деплоем). Сервис кадров — сервис compose `draft`
  (`docker-compose.yml`), образ `ghcr.io/<владелец>/remlab-draft:<sha>` собирает CI (`.github/workflows/deploy.yml`), поднимает
  `infra/server/deploy-remote.sh` (ждёт `/health` с версией, при сбое — прежний образ); `docker cp` в штатном пути нет,
  `infra/server/draft-run.sh` — только аварийный (ADR-0278).
- **Кеш результата** по `src_id`: `SRC_DIR/<id>/result.json`; повтор с тем же исходником отдаёт
  готовое и не платит второй раз (`draft_render._improve_cache`).
- **Реестр кадров** — `/opt/remlab/test/share/shots.json` (в контейнере `/app/share/shots.json`),
  пишет `draft_service._registry_add()`: стиль, вариант, ссылки на ракурсы и миниатюры, состав
  товаров (`_group_items` схлопывает слоты одного товара и считает количество по упаковке),
  ссылка на исходник. Страница читает его при загрузке — до этого связь «кадр ↔ стиль» жила
  только в localStorage, и с другого устройства коллекция была пуста.
- **Миниатюры** пишет `draft_render._publish_frame` рядом с кадром по правилу имени
  (`кадр.jpg` → `кадр.t.jpg`, ширина 640). Карточки грузили полноразмерные кадры по 0,5–0,9 МБ;
  после правки коллекция весит ~140 КБ вместо 2,6 МБ.

### Долги рендер-сервиса (с 08.09; первый закрыт ADR-0278)
- **[Закрыт ADR-0278] Нет воспроизводимой выкатки `draft`.** Тогда код сервиса правился `docker cp` +
  `docker restart` (вне compose, вне CI). Именно отсюда 08.09 в контейнере оказалась СМЕСЬ версий:
  свежий `draft_service.py` звал `DR.thumb_name()`, старый `draft_render.py` её не имел →
  `_registry_add` падал, `shots.json` не пополнялся (4 записи против 584 снятых кадров).
  Теперь выкатка — образ из CI (см. выше).
- **150 съёмок 01–08.09 в реестр не вернуть.** В исходниках `/test/share/src/<id>/` нет номера
  варианта (есть модель, размер, качество, стиль). Восстановление возможно только сопоставлением
  состава `legend.json` с вариантами `demo-data.json` — решение владельца, нужно ли вообще.
- **Реестр кадров** (`draft_service._group_items`) сохраняет `role, name, price, url, img, sid, msid, qty`; полей
  `name_en`/`price_gbp` нет — для английской истории кадров реестр придётся расширить (см. `archive/plans/demo-en-gbp.md`).
- **Реестр черновиков запросов** — `https://remont-lab.online/test/share/src/` (оглавление
  собирает `draft_render._src_index`): стиль каждого запроса берётся ИЗ ПРОМПТА, рядом отпечаток
  отправленного листа — по нему видно, разные ли сцены ушли в модель.

## Гдеслон — фиды vs API (сверено 03.09, ADR-0171)
- Фиды (10 хешей в `FEEDS` — `tools/scout/refresh_daily.sh`, сверено 18.11; nonton `777e580d` удалён 29.08; `e2fccbea` пуст): у каждого оффера
  атрибуты `merchant_id`, `id` (точный), `article`, `gs_category_id`; поля `picture` 450×338,
  `original_picture` 800×600 с CDN магазина (100 %), `description` (43 %), `params`. Гдеслон пересобирает
  выгрузки ежедневно ≈12:35–12:39 МСК (штамп `yml_catalog date` по МСК).
- Поисковый API `api.gdeslon.ru/api/search.xml` (≤100/страница, обход по словам-ролям, ≈1100 на запрос):
  `id` = double(feed id) у 100/100 пар (JS-печать float64), коллизий среди 86 772 id нет; `article` совпадает
  с фидом; отдаёт `charge` (комиссия ₽) и `available`, который не совпадает с правдой карточек
  (precision 0 % на 1 486 false; 829/829 мёртвых = true). Покрывает 63 % каталога.
- **Кому что (Z102, 21.12, владелец TG 3856/3857: бот «бесполезен» — 68 из 90 сообщений в сутки были один и тот же «приёмник красный»):** владельцу — только то, что он решает сам (сайт, деньги Salad, каталог, диск сервера сайта, заявки); внутреннее (CI вместе с «всё ещё красный», диск pakardev, перевыпуск туров, правила, окна и пульс мешей, «автостоп» и промежуточное «пропала (попытка N из M)» машины рендера, ночные тесты этажей; 26.12) — строкой в `~/.local/state/remlab/trevogi-direktora.log` (маршруты — `tools/scout/alert-routes.txt`, новое внутреннее — строка туда; тест `tools/scout/tests/test_alert_routes.py`). `sink_keeper` — одно при переходе в красное + раз в сутки (`sink_health.keeper_alert`); диск сервера — раз в сутки (95 % и больше — раз в 6 ч); дайджест прода без тревог — по понедельникам. Бот ещё и бот заявок (`LEADS_ADMIN/CLIENT_TG_TOKEN` = тот же) — заявки не трогали.
- Служебный Telegram-бот `@remlabservice_bot` (владелец, 03.09): значения — `tools/scout/.env.alert` (DEV,
  `TG_BOT_TOKEN/TG_CHAT_ID/DIGEST_QUIET_OK`) и `/opt/remlab/catalog-watchdog/.env` (прод); chat_id получен 03.09
  (`getUpdates`), тесты с DEV и прода дошли. Отправка с DEV — только `tools/scout/alert.sh`: до 3 попыток с паузами 15/45 с, текст > 4 000 знаков частями,
  4xx кроме 429 — без повтора (связь DEV → Telegram рвётся, урок 551); сторожа денег и приёмника шлют в фоне (`tools/scout/salad/sink_health.py:alert_detached`). Документация Гдеслона: gdeslon.ru/faq/20 и /faq/21 (формат id не описан).


## Мост DEV ↔ прод для мешей: `/lab/mesh-review` и `/lab/mesh-audit` (2026-09-05)
- Два секрета в `/opt/remlab/.env` прода (значения — только `_secrets/ACCESS.md`):
  `MESH_REVIEW_SECRET` — вход владельца (кука HMAC, закладка `/api/lab/mesh-review/session?key=…`,
  кука общая для обеих страниц), `MESH_REVIEW_MACHINE_TOKEN` — Bearer конвейера. Fail-closed (`lib/mesh-review/auth.ts`):
  нет `MESH_REVIEW_SECRET` → вход `/session` отвечает 503; ручки без годной куки/токена — 401 (`app/api/lab/mesh-audit/decisions/route.ts`).
- На DEV токен и URL — `~/.config/remlab/env` (`MESH_REVIEW_MACHINE_TOKEN`, `MESH_REVIEW_URL`);
  читают `tools/scout/mesh_audit_sync.py --tick` (крон раз в минуту, `infra/dev/crontab`) и `tools/scout/mesh_review_sync.py`
  (шаги `review_push`/`review_pull` в `tools/scout/refresh_daily.sh` — раз в сутки).
- Ручки: `/api/lab/mesh-review/{tasks,decisions,session}`, `/api/lab/mesh-audit/{items,decisions,
  batch,seen,cancellations,marks,notes}` (`marks` — «ок/брак» с `/lab/mesh-check`, T-20261112-118) — решения append-only, конвейер забирает курсором `after_id` (у `cancellations` — свой). Статика приёмки —
  `/test/mesh-audit/*` (Caddy, кэш immutable; каталог `/opt/remlab/test/mesh-audit/`).

## OpenAI — реестры цен и запрет mini под картинки (ротационная сверка 11.10)
**Реестров цен два, и код читает НЕ тот, на который раньше указывала сводка.** Операционный —
`tools/scout/rules/openai_prices.json`, его читает гейт бюджета (`tools/scout/openai_budget.py:31`),
там же `daily_cap_usd`. Второй — таблица, сверенная человеком по официальной странице
(`catalog-enrichment.md`, ADR-0067). Состав моделей у них разный, взаимных ссылок нет: перед
платным прогоном смотреть ОБА, иначе «сверено» относится не к тому файлу, который влияет на деньги.

**`gpt-4o-mini` под картинки — запрет ADR-0067 без оговорок** (изображение ~33× дороже в токенах:
base 2833 против 85 у `gpt-4o`, то есть в долларах как флагман; дешёвый vision — `gpt-5.6-luna`).
**Нарушение в коде:** `services/room-measure/openai_vision_name.py:5` — `MODEL="gpt-4o-mini"`
с комментарием «vision, дёшево», то есть ровно то заблуждение, против которого написан ADR.
Модуль на 11.10 НИОТКУДА не вызывается (грепом нет потребителей), поэтому утечка потенциальная;
при подключении — переставить модель, а не «он же дешёвый».

**«Vercel AI Gateway — единственный путь к платным картинкам» верно как намерение, не как факт
кода.** Шлюз по умолчанию — `tools/scout/llm_gateway.py:24-80`, картинки через него —
`tools/scout/draft_render.py` (константа `GATEWAY` — `/images/edits` для gpt-image; Google-модели — `_chat_edit`; сверено 18.10). Но прямые вызовы `api.openai.com/v1/images/edits` живы и
достижимы: `tools/scout/pipeline2.py:396` (зовётся из `tools/scout/set_report.py:88`),
`tools/scout/viz_frame.py:217`, `tools/scout/viz_plan.py:202`, а также ранние A/B-рецепты
(`tools/scout/viz11.py` и соседние). «Единственный» в коде не закреплено.

## Лид-боты и почта заявок (перенесено из `core/leads.md` 14.10)
Токены в `/opt/remlab/.env`: `LEADS_ADMIN_TG_TOKEN` + `LEADS_ADMIN_TG_CHAT_ID`, `LEADS_CLIENT_TG_TOKEN`,
`LEADS_TG_WEBHOOK_SECRET`, `LEADS_MAX_TOKEN`, `LEADS_SMTP_USER/PASS` (palmarius.ru@yandex.ru временно; с Z177-n68 вход — OAuth2 Яндекса, важнее пароля: `LEADS_SMTP_OAUTH_USER` + `_ACCESS_TOKEN` либо `_CLIENT_ID`+`_CLIENT_SECRET`+`_REFRESH_TOKEN`, `lib/leads/mailer.ts`; доступ — sup2
`_secrets/ACCESS.md`) + setWebhook обоих ботов на `/api/leads/tg-{admin,client}`.
**Письмо агенту (К9, владелец 09.11 TG 493) — пока Gmail владельца** (SMTP `smtp.gmail.com`, пароль приложения): ключи `GMAIL_USER` /
`GMAIL_APP_PASSWORD`, значения — `/home/pakar/igor/work/.memory_bank/_secrets/ACCESS.md` (проект work); на прод — только в `.env` сервера,
в git и банк не копировать. Позже — Resend. В коде remlab на 10.11 ещё не подключено (`git grep GMAIL_USER` пусто).

## Перенесено из `core/access-and-integrations.md` (14.10)
- OpenAI: `EXTRACT_MODEL` (деф. `openai/gpt-4o-mini`, через шлюз Vercel) — фолбэк парсинга ссылок; реестров цен ДВА и не связаны; в коде
  есть нарушение ADR-0067 (§ OpenAI выше).
- Sketchfab (01.09): заглушки ТВ/окно/дверь отобраны, все CC-BY (нужен кредит); блокер — скачивание требует аккаунта,
  которого у агента нет.

## UptimeRobot и клиентский бот (14.10)
- **UptimeRobot:** аккаунт владельца (igortsk12345@gmail.com), ключ API — `_secrets/ACCESS.md`; мониторы: главная, `/api/health` (ключевое слово `"ok":true`, тревога при отсутствии), `/demo/`; интервал 5 мин (лимит бесплатного: 50 мониторов, 5 мин; только некоммерческое использование с конца 2024); тревога — письмом, Telegram подключается в интерфейсе.
- **@remlabservice_bot как клиентский бот:** вебхук `https://remont-lab.online/api/leads/tg-client` с секретом `LEADS_TG_WEBHOOK_SECRET`; `/start sh_<10 hex>` → ссылка на подборку `/test/share/<id>/` (`app/api/leads/tg-client/route.ts`); сервис кадров отдаёт `tg_link` при `SHARE_TG_BOT` в /opt/remlab/draft/.env и только для канала `telegram` (`tools/scout/draft_service.py:35,1139`). Тот же бот шлёт алерты DEV/сервера (sendMessage, без getUpdates — вебхук им не мешает).

## env_keys — откуда скрипты scout берут ключи (T-52, 05.11)
Резолвер `tools/scout/env_keys.py`: окружение → своё дерево → основная копия (из worktree, через git common-dir) → mltest последним с WARN; `--where` — откуда возьмётся (только путь), `--ping` — бесплатная проверка; журнал трат `openai-spend.jsonl` — всегда основной копии (`openai_budget.SPEND_LOG`). 12 старых скриптов (fixone.py, judge.py, pipeline.py, pipeline2.py, viz5/7/8/9/10/11.py, viz_frame.py, viz_plan.py; у pipeline2 и viz_frame сперва свой `.env`) ещё берут OpenAI-ключ из `v0-health-card/backend/.env` — вопрос владельцу.
- GHCR (02.10): в CI вход на сервере — `GHCR_TOKEN` = `secrets.GITHUB_TOKEN` (`.github/workflows/deploy.yml:142`, `docker login ghcr.io` — :148); ручной вход — `GHCR_TOKEN` из `_secrets/`, не `gh auth token`: токену под пакеты `gh` требует ещё `read:org` (ADR-0232).
- Hugging Face (18.11, аккаунт владельца): `HF_TOKEN` в `~/scout-scenes/salad.env` на DEV (chmod 600, только там: не в git, не в банке).
  Нужен для закрытых весов DINOv3 (`facebook/dinov3-vitl16-pretrain-lvd1689m`, доступ выдаёт Meta по заявке), которые требуют
  TRELLIS.2 и Pixal3D (план `plans/mesh-models-trial-01.md`). Доступ проверять HEAD-запросом до любой платной сборки: 403 значит «заявку ещё не одобрили».

## Вырезка фона: BiRefNet local и fal (свод недели 06–12.11 по журналам, T-20261112-85)
- Веса и код BiRefNet закреплены ревизией (`tools/scout/cutout_sync.py:BIREFNET_REVISION`, T-46/3): модель грузится с
  `trust_remote_code=True`, без ревизии transformers сам скачивал новый `birefnet.py`. На ноде Salad (`tools/scout/salad/preprocess.py`) ревизия НЕ закреплена.
- `CUTOUT_BACKEND` по умолчанию `fal` (`tools/scout/cutout_sync.py:61`; у fal веса Light, не те, что в образе Salad — `:17`); `local` — CPU
  ≈14 с на фото на 12 ядрах (`:20`), до `DAILY_MAX=400` за ночь (`:65`); вызова `heavy-slot` в коде вырезки нет. fal ≈ $0,0008 за фото, по
  умолчанию 2 потока (`:64`; на 6 потоках — 376 отказов из 508).
- Цепочка после маски (19.11, T-99/T-107): 8-связность в `components.clean` (`tools/scout/salad/components.py`, тросы люстр целы);
  в `clean_edges` — ореол, крошки и `clean_islands.clean_bg_like_specks` (крупинка на кромке, похожая на фон, `tools/scout/salad/preprocess.py:clean_edges`);
  затем `refine_foreground` (blur fusion у кромки). `cutout_sync.chain` — та же цепочка, но без `components.prune_attached` (есть только в `_cut_chain`).

## Clore.ai — аренда GPU, запас к Salad (13.12.2026, владелец TG 5865)
- Ключ и пополнение — `_secrets/ACCESS.md`; ssh-ключ `~/.ssh/clore_ed25519` (pakardev); скрипты пробы — `~/remlab-logs/T-20261211-konveyer/os/clore/`.
- Логика: машина гаснет сама, когда для неё нет работы (TG 6241, 13.12; прежнее «арендовал — держишь», TG 5910, снято); новый заказ = 0,10 долл. комиссии + заново образ 31 ГБ. Списание поминутно. Номер заказа — из `my_orders` (create_order даёт только code 0). Образ GHCR открыт без логина. Урок 1349.
- Код в main: `tools/scout/clore/{clore_api.py,clore_driver.py,clore_proba.py}`, переходник к4 `konveyer/clore_v_pasporta.py --potok`; площадка по умолчанию к3/к4 — `ploshchadka: clore` (`shagi-k3.json`, `shagi-k4.json`).
- Образ: Clore берёт только публичные образы (закрытый Hunyuan не пойдёт); sshd в любой образ — `autossh_entrypoint=true` (свой слой sshd → `false`); env ≤1536 знаков на значение → код и env по ssh; порт 8000 не объявлять (прокси открыт всем). Деньги идут и пока качается образ (Salad — нет).
- `my_orders`: `mon_container=0` — образ ещё качается (в доках не описано; в кабинете — Logs и чат с хозяином); поля `cuda_version`, `online`, `reliability`, `rating`, `spend`. Заявленная сеть хозяина врёт: скорость = меньшее из медианы и свежего замера; сбой машины — с 20.12 (TG 5717): в чёрный только не поднявшаяся за общий предел `zagruzka_max_min` и по слову директора/владельца, остальное — в карантин (берём лишь без чистых; повтор — в чёрный), правило — `tools/scout/rules/clore.json` `chernyj_prichiny`. Списки по id сервера (TG 2546–2553, 13.12): чёрный — все серверы отменённых заказов (76065 108433 114647 99027 105639 120888 121990 113178 122263 85137 106805), белые — в приоритете (TG 2653, `tolko_belye=false`).
- Замер к4 (13.12, 100450 US 727 Мбит, 0,50 долл./ч): образ 23,6 ГБ — 5,6 мин, прогрев WanGP 1,8 мин, товар 1,4 мин, ≈0,012 долл./товар. Образ к3 22 ГБ на машинах Европы 365–411 Мбит — >26 мин (13.12). Размер образа под предел ожидания считать до заказа.
- Малые образы (13.12, r5): **к4** — `cuda 12.8.1-runtime` + sshd + `python3-venv`, torch и веса ставит `boot_wangp.py` при прогреве: 2,4 ГБ вместо 23,6, тег `clore-k4-1213`, digest в `tools/scout/rules/clore.json` → `obrazy.wangp`; выбор образа по площадке — `shag_gen.obraz_ploshchadki` (образ не входит в ключ шага `gen` — готовые товары не пересчитываются; Salad — на прежнем). **к3 «Б»** — прежний образ `3d554a2a` без трёх слоёв весов Comfy-Org (веса с HF при старте, 8,15 ГБ + DINOv3 ≈1,2 ГБ; ComfyUI ставит воркер ≈7 мин): 10,07 ГБ, тег `clore-k3-1213`, digest `sha256:47217b23…` (TG 6018 «урезай, если ТОЧНО уверен» — вариант «runtime + перенесённые pip-слои» отвергнут как непроверенный). Без карты NVIDIA до готовности воркер не проверить (`flex_gemm`, `o_voxel`) — проба только на живой машине. `autossh_entrypoint=true` (решение директора по совету 333; свой sshd — запасной). Ключи в слоях проверять до push (находки в `scipy`/`transformers` — штатные файлы пакетов).
- **Отбор и запуск (26–27.12, Z116):** переменные `CLORE_VHOD_MIN` (понижает порог входа от образа; не число → ValueError до заказа), `CLORE_NE_BRAT` (не брать машины), `CLORE_BEZ_KARANTINA` — по умолчанию не заданы = прежнее поведение; снятая по потолку денег машина, не скачавшая образ за ≥ `POTOLOK_UCHET_DOLYA` предела, → карантин. Свой предел загрузки `CLORE_ZAGRUZKA_MAX_MIN=75` главнее общего (ee2e26404, в main 6588111df). Платный запуск Clore — только из main (ворота `partiya.py`, TG 5677). Открытый (анонимный) реестр образов — нельзя без слова владельца: это публикация образа. Ночь 26→27.12: 0 из 5 машин стартовали (заказы пропадают на стороне Clore через 53–59 мин, образ к6 по журналу драйвера 32,75 ГиБ); урок 1392.
- **Заказы не отменять (TG 6462–6466, 26.12):** живой заказ Clore рабочий не снимает без слова директора, даже при ошибке настройки — её правят следующим опытом на той же машине; покрасившая машина держится 12 ч под опыты (TG 6455); не поднявшуюся за предел гасит код драйвера, не рука. Строка — в каждый бриф на заказ Clore.
- **Только белый список (TG 6732/6733, 27.12):** нет белой машины — Clore не брать, одна Salad (+10 долл., TG 6730); перебор чужих машин снят. **Файл защиты заказов** pakardev `~/.local/state/remlab/clore-zashchishcheno` (строки «номер до_UTC», замок в `Clore.cancel_order` — a6 Z163-n9; владелец TG 6851/6852 «видеокарты не терять») — главнее слова директора, рабочий его не правит.
- **Ночь 27→28.12 (Z167, r13):** auto_renew через API не включается (`invalid_auto_renew`) — продление = новый заказ на ту же машину (124009, тот же образ Docker Hub) сразу после конца прежнего (скрипт `perezakaz-2304.sh`); три заказа ≈ 9,9 долл. при потолке 10. Среда покраски 1.1 восстанавливается ≈10 мин из `~/remlab-logs/T-20261227-z116-n8/karta-malye.tar` (+ `dobor-install.sh`); копия окружения между машинами — только с проверкой sha256 до старта (урок 1393).
- **Фото комнат (TG 5721/5724, 26.12):** Clore — запасной путь к Salad; аренда 1 ч, каждый заказ продлевает до «заказ + 1 ч» (Z87, r9). Clore для фото выключен с 14.12 (`salad-groups.json`, d5ea82f06) — включение по Z87.
- Правила владельца (отбор, предел ожидания, деньги) — `rules/P-072.md` § Платные машины.

## RunPod — карты ≥40 ГБ (19.11.2026, владелец TG 2178–2182)
- Ключ `RUNPOD_API_KEY` — в `_secrets/ACCESS.md`. Скопирован из архивного проекта julia по слову владельца. В коде remlab клиента пока нет.
- Проверка ключа 19.11: GraphQL `https://api.runpod.io/graphql`, запрос `myself`, заголовок `Authorization: Bearer`. Аккаунт живой, баланс ≈$0, подов 0. Перед запуском — попросить владельца пополнить.
- Цены community на 19.11:
  - 48 ГБ: A6000 $0,33/ч, A40 $0,35/ч;
  - 80 ГБ: A100 PCIe $1,19/ч, H100 PCIe $1,99/ч.
  - Для сравнения, в Salad самая большая карта — 5090 32 ГБ, $0,60/ч.
- **Обновление 19.11 вечер (T-90/2):** ключ живой, баланс пополнен владельцем ($10, TG 1823); копия для драйверов — `~/scout-scenes/salad.env`
  (chmod 600, вне git). Клиент — runpod/ultratex/runpod_trial.py в ветке trial/trellis2-ultratex (пока не в main). По живому каталогу
  дешевле всего подходит A100 PCIe 80 ГБ SECURE **$2,09/ч** (community $1,19 — нет в наличии). Прокси `https://<pod>-8000.proxy.runpod.net`
  отвечает 403 на User-Agent Python-urllib — нужен UA как у curl (урок 748). Веса UltraTex (~50 ГБ) качаются ~13 мин при каждом новом поде.
- Когда звать: метод не влезает в 32 ГБ (кандидат — MVPainter, «от 40 ГБ» у авторов). Сначала проба на 5090 в Salad.

## GitHub — логи CI (19.11.2026, владелец TG 2117/2118)
- Fine-grained ключ `GITHUB_ACTIONS_READ_TOKEN`: только репо remlab, Actions — Read-only, 90 дней (истекает ≈17.02.2027); значение — `_secrets/ACCESS.md`.
- `gh` на pakardev вошёл этим ключом: `gh run view <id> -R igortsk123/remlab --log-failed` — строки ошибки упавшего шага.
- Напоминание владельцу обновить ключ — user-таймер systemd `github-token-remind.timer` (10.02.2027 10:00 Лондон, `tools/scout/alert.sh`).
- Без ключа видны только аннотации `::error::` (`.github/workflows/ci.yml`: шаги test_mesh_photo и memory-project-audit) — публичны через API check-runs.
- Дальше: сигнал «CI красный» сам прикладывает строки ошибки (план задач П1.100).

## Tectly — распознавание планов (27.11.2026, владелец TG 3546–3580)
- **Tectly (27.11):** распознавание планов по API (вход Basic → токен 12 ч, проект → документ → план → этаж); ключи — `_secrets/ACCESS.md` § Tectly и `~/.config/remlab/tectly.env`; бесплатные попытки израсходованы (3 листа, 0/3 пригодны) — не покупать; скрипт `~/remlab-logs/tectly/tectly_run3.py`.
- API: OpenAPI `https://platform.tectly.com/api/v1/api-docs/spec/service`; `POST /issue-authentication-token` (Basic KEY:SECRET) → JWT 12 ч; `POST /projects` → `POST /projects/{id}/documents` (multipart `document`) → `GET /documents/{id}` → `/document-pages/{id}` → `/plans/{id}` → `/floors/{id}/walls|rooms|wall-openings|scale-lines`; координаты — доли внутри `pageSection`. Кадры наложения — `~/remlab-logs/tectly/kadry/`, `overlay.py`.
- Gemini Flash-Lite в шлюзе Vercel — `google/gemini-3.5-flash-lite` (проба разбора текста Flash vs Flash-Lite, 20 подсказок, $0,059 — 29.11).

## Этажи (etagi.com) — поддомены городов для сбора планов (30.11.2026, менеджер algor)
- Список поддоменов: `GET https://msk.etagi.com/rest/plugin.etagi?protName=citySelectionData&module=citySelectionData&domainId=155&domainZoneId=1&…`, заголовок `Content-Type: application/json` обязателен (без него 415); ответ — `sitePrefix` + entity + region, 306 поддоменов (271 РФ). Копия — `~/remlab-logs/svezhie2-test/goroda-etagi.txt` (pakardev/algor).
- Проба по ключу: крупные города дают мало новых (tver 3/6, bryansk 4/6, прочие 0–2), годны малые (salavat, orsk, cheboksary — 68 новых за 25 мин); 11 «крупных» имён без выдачи — неверное имя поддомена (брать из списка). «Новостройки» сбор пропускает при полном пуле.
- Сторож сбора — на pakardev: таймер `sbor-storozh.timer` (пользовательский systemd, раз в 5 мин) → `~/.local/bin/sbor-storozh`; шлёт строки директору remlab (с 30.11 12:17 — router). «Процесс сбора ЗАВЕРШИЛСЯ» он пишет и при намеренной остановке менеджером (проба городов) — не сбой. Признак сбоя кэша кругов — «запросов 0» в строке круга.
- Скорость (30.11 15:25): мало новых — от городов, не от блоков: свежий город 70–90/ч без блоков, выработанный 3–10/ч. Проба 25 городов подряд на одном сервере (~10 запросов на город) выбивает «Security check» с середины — пробовать по 5–8 городов на паузу и на разных серверах.
- Сборщики — ВНЕ репо, без git: `~/remlab-logs/etazhi-walls/ru_collect_svezhie2h.py`, `~/remlab-logs/ru-brauzer-sbor/ru_collect_svezhie2h_brauzer.py`; кэш выдачи `_raw/list-<город>-r<к>-p<с>-g<N>.html` — на HDD через ссылку (30.11, TG 2684). Правка 16:51: для кругов ≥ 2 файл кэша годен, только если новее старта процесса (`svezhe_posle=START`), тест `~/remlab-logs/sbor-kesh-kruga/test_kesh_kruga.py`, прежние версии `.bak-1700` (урок 1176).
- **Серверы d и e остановлены 02.12 08:58 директором algor** (после возврата 07:15 за 1,5 ч новых планов 0: «Security check», паузы «3 отказа»); b и c идут. Вернуть: `cd ~/remlab-logs/etazhi-walls && ~/venvs/scout/bin/python -u ru_collect_svezhie2h.py --server d|e --need-new 33 --step-on-block 18` (фоном). Сервер a — стоп по диску 01.12 04:35, не перезапущен.

## divan.ru MCP (10.12, TG 4793–4796)

- `https://mcp.divan.ru/mcp`, JSON-RPC без ключа; `regionId` обязателен (Москва 1). `divan_get_category_products {slug, regionId, page}` — 24 товара/стр.; `divan_get_product {slug, regionId}` — ракурсы RGBA 2400 px (`cdn.servicecdn.ru`), размеры, наличие.

- Дополнение к Гдеслону; основным — после прямого реф-кода (переключатель в плане). Разбор страниц сайта — нет, только MCP. План — `plans/divan-mcp-01.md`.

## Прод: Hetzner API, бот выкладки, DNS (21.12, ADR-0571)
- Hetzner cax11 hel1; ключ API (пишущий) — только на common `~/.config/hetzner-rescale/token` (600, не копировать, не печатать); сторож расширения `hetzner-rescale-storozh` + `hetzner-rescale.timer` (08:05/20:05 Лондон), расширять только словом владельца.
- Бот-ключ выкладки @remlabpush_bot — токен на common `~/.config/remlab-push-bot/token` (600). С 30.12 16:48 бот НЕ используется (ADR-0592: команда `/vylozhit` в нашем боте); ворота на Hetzner сняты, копия на сервере стёрта.
- DNS `rem-lab.online`, `api.`, `ruapi.`, `remont-lab.online` — у владельца (GoDaddy), сами не правим; api → 89.167.127.0, ruapi → русский вход 193.187.96.6.

## Azure (22.12, Z113, ADR-0575)
- Подписка Sponsorship (кредиты), группа ресурсов **RemLab**, регион UK South. Приложение `remlab-controller` (Contributor на RemLab + Cost Management Reader на подписке) — pakardev `~/.config/remlab-azure/azure.env` (600, папка 700: tenant/client/secret, группа, регион); только `source`, не печатать. Секрет действует 6 мес. — **продлить до ~22.06.2027**. Вход client_credentials и Cost Management query (ActualCost MonthToDate) проверены 200. Ключ создавать группы не может (403) — всё внутри RemLab.
- `remlab-guard` — второе приложение (Contributor + UAA с условием на RemLab), сужается до роли с ABAC по слову владельца; Cost Management Reader у guard на 22.12 нет.
- **Что сторож умеет (сверено с кодом 25.12, `tools/azure/storozh/remlab_guard.py:24` `VYCHISLITELNYE`):** останавливает по отдельности только VM (и наборы VM), App jobs и развёртывания OpenAI; диски удаляет лишь вместе с VM на денежном пределе; публичный IP только видит (тревога ❗, удалить не может); Storage, Key Vault, Service Bus, ACR, Log Analytics, PostgreSQL, Functions, Document Intelligence — только в общей сумме, «не трогать, ❗». Живые потолки gpt — `/etc/remlab-guard.d/porogi.json`: было 30 долл./сутки → 28.12 утром 50 (TG 7393) → с 28.12 15:41 **100 долл./сутки** (`gpt_sutki` 100, `potolki.gpt` 1000/мес; сверено чтением r13), в коде по умолчанию 20/450 (`tools/azure/kontroller/porogi.py:37`). **Грабля 28.12:** `/etc/remlab-guard.d/porogi.json` — ССЫЛКА на `/etc/remlab-guard-porogi/porogi.json` (туда пишет бот кабинета-ключницы); `sed -i` по ссылке превращает её в файл → бот и ворота читают разные пороги («из 30» при 100). Править только настоящий файл (восстановлено 17:50 UTC; «один файл» Z181 4c0ab8fc0 откатан d525b4a93). **Квота Azure OpenAI** Tier 1 → Tier 2 автоматически (письмо 28.12, ❓488 «да», TG 7672): выше только лимиты запросов, цена та же, ничего не нажимаем; команда `vernut-gpt` (директор, sudo) ставит суточный порог на паузу, чтобы возвращённые развёртывания не сняли, месячный паузой не снимается. 24.12 Spot отказан для подписки (`SpotVMNotAllowedForPayGCustomer`) → CPU VM обычная D8as_v5. OpenAI — учётка `remlab-openai-sc` (Sweden Central), развёртывания `gpt-6.3-astra` (GlobalStandard, 60 → **250 тыс. TPM** с 27.12 17:41 по ❓439, TG 6981; откат — `otkat-astra.sh` в z163-tmp) и `gpt-6-luna` (1); создаёт `~/remlab-logs/T-20261222-azure/sozdat-openai.sh`.
- **Советник через Azure (TG 5308):** вопрос Astra — `~/remlab-logs/T-20261224-ad2-astra/codex-azure/sprosit-astra.sh <вопрос>` → ответ.md + строка расхода в общий журнал; с 27.12 (TG 6693) — основной путь советника, Astra high, по решению директора при разночтениях (было: только с «да» владельца на круг (25.12 ночь: AD2 ≤10, бот ≤5, покраска ≤5 запросов, TG 5671/5676/5677)). Счёт за круг 1 сторож переоценил (13,21 против 2,68 по счёту): не делил кэш и брал цену длинного контекста; по 4 ценам — 2,75, длинную ступень советник отменил.
- **Грабли охранника:** у NAT-шлюза, его публичного IP и VM — одна метка job, иначе ❗ и ложное срабатывание; после прогона удалить шлюз+IP+VM с диском и проверить пустую группу. 12 сервисов — только то, что охранник видит и снимает (❓95/❓97); пробная CPU VM D8as_v5 — Sweden Central (❓98).
- Бот ключей @RemLab_Azure_bot — токен pakardev `~/.config/remlab-azure-bot/token` (600, папка 700); не запущен до установки (sudo по слову владельца).
- ssh-ключ для машин Azure — pakardev `~/.ssh/remlab_azure` (ed25519; открытая часть у владельца).
- Квоты UK South (22.12): Spot 3 vCPU (заявка на 40 в поддержке), D-семейства 65, видеокарт 0; Microsoft.Network зарегистрирован.
- **Поддержка (24.12):** тариф Developer (около 29 долл./мес; с 02.2025 — форум Q&A) не даёт создавать обращения через Support API (`InvalidSupportPlan`); API — только Professional Direct/Premier/Unified (около 1000 долл./мес). Роль Support Request Contributor у приложения не помогает. Квота из портала бесплатна при любом тарифе.
- **Заявки квот и поддержки подаёт ТОЛЬКО владелец из портала (TG 5942/5943, 26.12):** мы их создать не можем (Developer → `InvalidSupportPlan`, API квоты на RTX → `ContactSupport`; Spot нашему типу запрещён — 2 обращения отказаны). Все нужные заявки — одним MD-файлом владельцу (26.12: `~/remlab-logs/T-20261222-azure/vse-zayavki-dlya-vladelca.md`), статус — кодом раз в сутки (сторож квот c3, Z113). Поданное 26.12: Sweden Central `NC A100 v4` = 24 (обычные), запасной France Central 24, Ramp 24; UK South «0 of 0» — A100 нам там нет, не просить; Regional vCPUs 65 хватает. GPU-квоты 0 в 12 регионах до одобрения.
- **Ступени кредита стартапа (TG 5964/5983, страница MS):** 5000 долл. за проверку бизнеса; за 180 дней надо выйти на ступень 25 000 (5 разных сервисов, каждый ≥1 долл./день 60 дней подряд), иначе подписка становится pay-as-you-go; 50 000 — 7 сервисов. Расчёт и кандидаты — `~/remlab-logs/T-20261222-azure/c3-stupen-25000.md` (c3). Расход с 21.12 по 26.12 — 8,69 долл.
- **Владелец 24.12 (TG 5267):** не сужать Azure до заявок на квоты — сперва то, что работает без заявок (обычные машины, не Spot), цены, 12 сервисов (создан / лимит / как используем), меню бота «Сервисы» с расходом. Каждая заявка — около 20 мин его времени: без нужды не просить.
- **TG 4924–4927 (23.12), ❓56 «да»:** spot-раннеры можно создавать и в регионах вне UK South (3 ядра есть в других зонах), только в группе RemLab; проба — 1 spot D2as_v5, ephemeral-раннер, ручной `workflow_dispatch`, потолок 1 долл.; правки `ci.yml` — только словом владельца.
- **Document Intelligence (TG 5399, ❓361 «да», 24.12):** доп. подсказка системе этажей; проба на 20 листах (r4, Z113); правка промпта — только словом владельца «было → стало».
- **Бот охранника (TG 5240, 5355):** @RemLab_Azure_bot довести целиком (все кнопки и переходы — с дизайнером d1); до проверки — на ключе контроллера (все службы, чтение лимитов). Проверка с владельцем: временный тестовый ключ → вставить через бот → отозвать права → охранник замечает; после «ок» — закрыть директору/рабочим чтение ключа, владелец вставит настоящий и урежет доступ. План — `plans/azure-bot-klyuch-01.md`.
- **Что сторож умеет и что бот пишет владельцу (25.12, Z113, TG 5575–5580):** гасит по правилам (срок, простой, не из заказов, размер, предохранитель час 10 / сутки 75 и 110 по ценам Azure, потолок сервиса по счёту, выключенный переключателем); **«нет цены» не повод гасить и не пишет в чат**; машину на денежном пределе **только выключает (deallocate), не удаляет** (владелец 26.12, TG 5924, 402), данные хранилищ, баз и сейфа не трогает. Владельцу — только К1–К6 (выключил/удалил, снял права, защита не работает ≥ 30 мин с правкой того же сообщения, не смог, срок ключа/кредита, сторож умер — пишет внешний страж); остальное — «История». Подробно — `plans/azure-01.md` § 5б.
- **Реестр образов ACR (27.12, Z162):** `remlabacrz162.azurecr.io` (Basic) создан a2 по слову директора; оба образа покраски (к6 и к6т) перелиты по digest; токен только pull — pakardev `~/scout-scenes/acr.env` (значения не печатать). Загрузка на Salad с ACR ≈ ghcr (один замер). В группе RemLab есть пустой Standard `remlabacr1eb8ad` (около 0,67 долл./день, от Z154) — оставить или удалить решает директор/владелец.
- **CPU-машина `remlab-cpu1`** (D8as_v5, создана 26.12, TG 6351/6380; TG 6418–6422, ❓421): работает ПОСТОЯННО (самоостановку и гашение простоя не делать), потолок 10 долл./день, всё тяжёлое — туда; неделя пробы 26.12→02.01, итог владельцу 03.01 (расход `~/remlab-logs/T-20261222-azure/cpu-z154.sh nedelya`, загрузка — `/home/remlab/zagruzka.tsv` на машине); строка недели — в сводку Azure.
  **27.12 (Z165, r12):** машина в **Sweden Central** (не UK South); размер D8 → D16 → **D32as_v5** (12:38 UTC, 32 ядра, 125 ГБ; адрес, диск 200 ГБ, venv — те же; смена ≈1 мин с остановкой); квота DASv5 там 65 ядер (D64 не влезает); потолок сторожа cpu 40 долл./день (`porogi.json` 800), цена 1,472 долл./ч в `azure_z154_cpu.py` (после возврата на D16 — 20). **Только мерки** (маски, силуэты, рёбра, карты видимости) и кадры model-viewer для просмотра; фото-рендер и запекание на CPU — нет (EGL llvmpipe поставлен для мерок). **prepush на cpu1:** очередь пуша с `PREPUSH_NA=cpu1` (26 проверок, selftest 330 с), нужны `FROZEN_LISTS_DIR=/home/remlab/zamorozheno-spiski` и pyright в `/home/remlab/venvs/pyright` (урок 1394).
  **28.12:** размер снова **D16as_v5** (16 ядер, 62 ГБ, диск 193 ГБ; нет docker и gh, есть git и node, рабочие копии без `.git` — тесты, зовущие git, там падают); вход `remlab@<адрес>` ключом `~/.ssh/remlab_azure` с pakardev. Под CI — 3 слота под `nice`, пока нет парка раннеров (❓16 «да», директор 28.12 16:56). **Azure всегда в приоритете** (владелец, тема №4, 28.12 19:52 — ADR-0585): стенды next, playwright, большой pytest/vitest, prepush — на cpu1, не через `r` на pakardev (19:00 pakardev утонул от стенда a6 и dev-серверов мимо heavy-slot: подкачка 13/14 ГБ, cpu1 стоял).
  **29.12 (TG 824, ❓535/536):** снова **32 ядра** до 03.01, потолок 40 долл./день, ❗ при 80; решение об уменьшении до 16 — c3 днём (3 ч ниже 40 % загрузки), ночью не трогать. Пропуск тест-сайта на cpu1 разрешён (❓498: только чтение, удалить после прогона). Удаления на cpu1 — директор по слову хозяина копии, журнал `/home/remlab/udaleno-direktor-*.txt` (30.12: 13 `.next-old-*`, 34 копии d1, 4 сборки a10, ≈40 ГБ).
  **Диск прода 94 % (28.12 19:38):** приёмник 3D — на Azure Blob (владелец, план c1 принят, шаг 0 «да»); список чистки прод-диска — владельцу, удалять только по его «да» на список.
- **Astra — постоянная сессия (TG 7136, 27.12):** `astra-codex.py` с `ASTRA_SESSIYA=<имя>` — первый вызов без `--ephemeral`, thread_id → `codex-azure/sessii/<имя>.id`, дальше `codex exec resume <id>` (`-c sandbox_mode=read-only`); бэкап обёртки `.bak-1227b`. Ночь 67 — сессии `noch67*` (`~/remlab-logs/T-20261227-astra-salad/sessiya-noch67*/otvet.md`).
- **Сервисы под ступень кредита (Z171, 27.12 18:05; владелец «срочно 7 сервисов», TG 6634/6991):** созданы в Sweden Central, группа RemLab — PostgreSQL `remlabpg1eb8ad` (D2ds_v5; B2ms — RegionalAllocationFailed), ACR `remlabacr1eb8ad` → Premium, диск `remlabdisk-p15-1eb8ad` P15, App Service `remlabapp1eb8ad` B3; Redis ждёт регистрации Microsoft.Cache владельцем (❓440). Учёт «сервис ≥ 1 долл. за вчера» — `den_servis.py` (a2, fd4302035; таймер `remlab-den-servis.timer` 06:20, порог 1,3), строка в каждом обходе. Решения директора 19:15: Functions EP1 → Flex 1 узел 4 ГБ (≈1,38/сут; сперва создать, потом удалить EP1), Front Door — 2-е правило WAF, P15 → диск данных cpu1, D4 к CI — ❓448 (ci.yml). Ступени MS for Startups (learn, 03.11.2026): 5k — юрлицо, 25k — 5 сервисов > 1 долл. 60 дней, 50k — 7, 150k — 10+ и ≈3k/мес; повышение автоматом.
- **Ночные проверки в облаке и журналы (Z195, ❓509 «да» 29.12):** среда Container Apps `remlab-ci-env-1eb8ad` пишет журналы в Log Analytics `remlab-log-1eb8ad` (таблица `ContainerAppConsoleLogs_CL`, Log_s; читать токеном `https://api.loganalytics.io/.default`; сразу после смены назначения среда «Updating» — задание создавать только после `Succeeded`, иначе 400 `ManagedEnvironmentNotProvisioned`). Задание `remlab-ci-nochnoj` — cron `0 2 * * *` UTC, профиль `ci-d4`, 3 CPU/12 ГиБ, replicaTimeout 12600, код — публичный клон `main` (ключ GitHub не нужен), скрипт и создатель — `~/remlab-logs/T-20261229-z195/nochnoj.sh`, `z195_nochnoj.py`. Проба 29.12 (13:14→14:45 UTC, 84 мин, ≈0,5 долл. по расчёту, счёт Azure завтра): solver 700 passed за 164 с; floorplan упёрся в timeout 4500 с на ≈95 % (`-n 3`); ops 6211 passed, 9 failed (нужны папки и база pakardev). Правка из пробы — время floorplan и список «в облаке не гоняем» (нужны слово ведущей и `da-NNN`). Цены `ca_job` у сторожа нет: в `chitat` он писал «расход выше нормы: час 10,17» при реальных ≈0,34 долл./ч — добавить цену в `porogi` до боевого режима.
- **Сторож в режиме `chitat` считается живым для `azure_sozdat` (Z195, 29.12):** `storozh()` помощника создания читает `/run/remlab-guard/heartbeat` (живой = возраст ≤ 300 с, режим ≠ `proba`) — он извещает, но не гасит; слово `da-NNN` (`DA_VLADELCA`) при создании обязательно. Помощник лежит вне репозитория (`~/remlab-logs/T-20261222-azure/azure_sozdat.py`, бэкап `.bak-1229`); скрипты a2 теперь видят сторожа живым даже в `chitat`.
- **Blob — бэкапы и архив (Z154/Z165, 27.12):** контейнер `kopii` — бэкапы `/mnt/hdd` (backups, db-dumps, scout-backups): живая сверка 808/808 (md5 против Content-MD5, r12) → по слову владельца (TG 6906) с `/mnt/hdd` удалено 745 файлов, 54,5 ГБ (журнал `~/remlab-logs/udaleno-hdd-1227.tsv`). Контейнер `arhiv` — Cold LRS Sweden Central (≈0,0036 долл./ГиБ·мес), tar по папке нашим `azure_z154_kopiya.py`/`~/remlab-logs/T-20261227-z165/azure_z165_blob.py` (ключ только в памяти, managed identity и роли не трогать), каждая папка: tar → md5 → заливка → сверка → `sverka-blob.tsv`: А — `arhiv-pakardev` с cpu1 (139 единиц, 55,7 ГиБ, 27.12 19:20, расхождений 0); Б — `/mnt/hdd/remlab-logs-arhiv` (~390 ГБ) круглосуточно 3 МБ/с, nice/ionice, докачка, сторож `~/remlab-logs/T-20261227-z165/blob-storozh.sh` (строка в hod раз в 2 ч). Старые прогоны основного диска pakardev перенесены на cpu1 `/home/remlab/arhiv-pakardev` (57 ГБ, TG 6858); удаляет директор по живому списку сверки `uborka-osnovnoj-udalit-1227.tsv` (md5 на обеих сторонах), журнал `udaleno-osnovnoj-1227.tsv` (к 16:55 свободно 12 → 31 ГБ, проход 18:33 — ещё +15); после удаления копия на cpu1 единственная — судьба cpu1 решается 03.01. `trial/<id>` и `demo-modeli` не переносить (их читает /try). Удалять ничего, кроме сверенного по списку, нельзя.
- **astra-codex.py** (Astra через Azure, read-only, видит код) берёт аргумент-ФАЙЛ вопроса и env из `~/.config/remlab-azure/azure.env` (`set -a; . …`), без него KeyError `AZURE_SUBSCRIPTION_ID`; первым — Codex по подписке, Azure — когда подписка на лимите (TG 5721).
- **Пакет обогащения каталога через Azure OpenAI (Z1671/Z1685, 30–31.12):** запускатель v2 `~/remlab-logs/T-20261230-z1685/zapusk/zapusk-paketa-azure.sh`, журнал `~/remlab-logs/T-20261230-z1671/zapusk-paketa.log`, стоп — `touch ~/remlab-logs/T-20261230-z1671/STOP`; пачки по 250, отказ 429 — один автоповтор пачки, без фото — пропуск (не ошибка); бэкап перед перезапуском `~/backups/enrich/product_enrichment-*.sql.gz`. Потолок запускателя календарный 40 долл./сутки; на 31.12 директор поднял до 55 (остаток ≈50 долл., ≈1 255 ответов/ч, ≈3,4 долл./ч), с 01.01 снова 40. Сторож `/etc/remlab-guard.d/porogi.json` — GPT 100 долл./сутки, режим «читать» (пакет не гасит). Качество на 1000 ответах (a12, Z1698): класс у 202 переобогащённых не изменился ни разу, ошибок после автоповтора 0. Емкость деплоймента c3 подняла 100 → 250 (31.12 01:27).
- Бот кабинета партнёра @Remlabenter_bot — токен pakardev `~/.config/remlab-kabinet-bot/token` (600; TG 5243). 24.12 токены этого бота и @RemLab_Azure_bot попали в строку журнала владельца — обезличено, нужен перевыпуск (❓362).

## Тестовый стенд (Z101, 22.12, ADR-0577)
- pakardev: диск `/mnt/test-sreda` (sdc1, fstab nofail), пользователь `remlab-test`, `/opt/remlab-test`, `remlab-test-docker`; порт 8443 открыт ufw только для 192.168.0.10 (компьютер владельца, LAN, главный путь) и 10.129.102.1 (его ZeroTier). Ссылка: `https://192.168.0.44:8443` (запасная `https://10.129.102.85:8443`). Пароли `stend.env` не печатать.
- **Владелец 24.12 (TG 5209–5215, 5194, 5237):** тест идентичен будущему проду; прод — только после его «тест ок»; /try не ломать, пока всё не отработано. На проде доступ любому без входа (TG 5194). Отдельного ключа нейросети для стенда не заводим — «кластер единый», стенд берёт ключ прода (общий баланс, TG 5237).
- **Чтение листов на стенде:** до 24.12 11:02 — повтор записи (`tools/floorplan/povtor_zapisi.py`, `api_opus.py:67`: нейросеть не зовётся, spent 0, нового листа без записи нет → «нет записанного ответа»). С 24.12 11:02 — настоящее чтение Opus (`sudo-stend-nastoyashchee-chtenie.sh vkl`, ключ прода, `TRIAL_DAILY_CAP` 10, стоп 8 долл./сутки UTC таймером `remlab-stend-potolok`; откат — тот же лист, `otkat`).
- **Воркер стенда** (`/opt/remlab-stend-worker`, рецепт `infra/test-env/stend-worker-povtor-sudo.md`) должен ставить не только `tools/`, но и `services/planner-solver`, `public/vendor/planwalk`, `public/scene`, `data/demo`, `data/partners` — без них bundleVersion 0 → «Не получилось собрать тур» (24.12; рецепт и тест — р2). Перед обновлением стенда — нет ли активных `trial_jobs` (24.12 08:57 обновление шло во время задания владельца).
- **Вход на стенде (26.12, Z144/Z148):** постоянный код владельца — вход «Админ» (`ADMIN_CODES`/`ADMIN_PHONES` в `stend.env`, значения не печатать): «Войти в кабинет» → /lk/vhod (вход партнёра) → внизу «Вход для администратора» → «Войти постоянным кодом»; на входе партнёра тот же код — «неверный» (TG 5995; r7 делает переход номера админа в «Админ»). Бот кода — @Remlabenter_bot, один на тест и прод (TG 5962); при выкладке кабинета на прод мост стенда выключить (два опроса отнимают сообщения). «Ссылка покупателя не активирована» = агент ещё не нажал «Подтвердить планировку» (`lib/trial/buyer-gate.ts`). Админка (TG 5999/6004): меню закреплено на всех /admin/*, админ видит все прогоны всех партнёров (тестовые — с меткой), кнопка «Ссылка» копирует ссылку агента с ключом, строка → детали со ссылкой покупателя.
- **Службы стенда (26–27.12):** ночная остановка `remlab-test-stop.timer` 01:05 Лондон; подъём — `remlab-test-start.{service,timer}` 05:15 (05aa347c8; `remlab-test-update` остановленный стенд не поднимает, `stend.sh zapusk` отказывает в окне 01:10–05:10). `systemctl stop remlab-test-docker` гасит и `remlab-stend-worker`, `remlab-stend-papi` (PartOf) — `stend.sh zapusk/stop/status` управляет всеми (ffe55c723). Таймеры start/stop идут от `remlab-test`, прав на systemctl у него нет — нужна строка sudoers/polkit (вопрос владельцу). `traces-init` делает `chown -R /trial`: файлы в томах стенда — только владельца 166536:231068 (`cp -p`/`install -o`), иначе подъём падает (урок 1391). Тур стенда не стартует при `/` pakardev < 15 ГБ (heavy-slot DiskLow); адреса `/try/<id>/check` нет (404).
- **Подпись «тест зелёный» (Г1) не ставилась (28.12, Z175-n1 r13):** код проверок Г1 запускается из `/opt/remlab-test` (пишет только root), а обновление стенда идёт под `remlab-test` — файлы `g1_proverki.py`, `g1-isklyucheniya.json`, `stend.sh`, `compose.yml` в `/opt` ставил только ручной лист директора (`~/remlab-logs/T-20261222-z101-stend/sudo-g1-ustanovka.sh proba|ustanovit`), и после выпусков с их правкой его не запускали → «файлы Г1 не от этой версии» и ворота выкладки выпуск не берут. Пять переменных `ADMIN_PHONES`, `ADMIN_CODES`, `LK_TG_*` — ожидаемые «только на стенде». Общее исправление — ветка `r13/z175-stend` (на 29.12 не в main); до неё после таких выпусков — лист Г1 вручную. **30.12 07:07** лист поставил 4 файла от 86b08fb9b (бэкап `/opt/remlab-test/bak-g1ust-*`), `--povtor-g1` rc=0 → «тест зелёный»; временный допуск `LK_CODE_KEY`/`PARTNER_*` в `g1-isklyucheniya.json` — до 31.12 (снятие — коммит a15 6f87fdd40).
- **Ссылки со стенда (Z177-n24, 28.12):** без `APP_URL`/`TOUR_PUBLIC_BASE_URL` `tourOrigin` (`lib/http/origin.ts`) отдаёт `rem-lab.online` — 9 GET со стенда ушли на прод. Стенд поднимать с `APP_URL` = адрес стенда; скрипт прохода сверяет origin ссылки от сервера со стендом до перехода.
- **«Построить 3D» встал на стенде cpu1 (29.12, a4):** кончился пакет тестовой компании в тестовой БД — долить в тестовой БД, правило лимита не трогать. 403 на `/api/trial/<id>/result` со страницы агента при 200 у `curl` — защита страницы тура (`lib/trial/tour-page.ts`), не дефект.
- **Тесты работников — строго на cpu1 (ADR-0595, владелец TG 1512/1515, 31.12):** 12:45 cpu1 load 0,35 при pakardev 21–31 — работники гоняли pytest/мутанты/сборки на pakardev, на cpu1 шёл только prepush (`~/remlab-logs/push-na-cpu1-v2.sh`). Нужна одна команда работника «на Azure» (перенос копии → изолированная папка cpu1 → вывод и код) и отказ тяжёлого запуска на pakardev кодом; план — Астра `~/remlab-logs/T-20261231-testy-azure/astra-1/` (исполнитель №6 c3). Мерка: ≥ 90 % прогонов тестов за час на cpu1, load pakardev < 12.
- Витрина стенда — `/mnt/test-sreda/stend/demo`; листы этажей владельца Samples.zip (100 листов, TG 6517) — `~/remlab-logs/vladelec-fajly/Samples.zip`, распакованы в `/mnt/hdd/remlab-logs/etazhi-samples-20261217/Samples`.
- **Стенд без ключа и страницы /lab (30.12, директор router):** Caddyfile стенда рисует `infra/test-env/render_caddyfile.py` из БОЕВОГО блока `caddy/Caddyfile.rem-lab` (читает его из корня выпуска — запуск из `/opt/remlab-test` падает FileNotFoundError; рисовать из распаковки `/mnt/test-sreda/stend/release/<sha>` или `git archive`). Поэтому всё, чего нет на проде, на стенде даёт 404, пока для него нет явной дороги: `/lab/{mesh-audit,mesh-check,cutout-check,z44-nekorrektnye}` и `/api/lab/*` — d34d60b5b (a14); `/api/lab/count`, `/vendor/*` (model-viewer), `/lab` и `/calc` с `?_rsc` — правка a10 (ef0728bef, в работе). Флаг в `stend.env` ≠ страница открыта: «готово» — только по кадру с входом. **TEST_GATE=off** (владелец TG 999/1000: ключ `?k=` не нужен) + `LAB_OPEN_FOR_ADMIN=1` включены 30.12 12:36 листом `~/remlab-logs/T-20261230-n87/sudo-stend-bez-klyucha.sh proba|vypolnit|otkat` (сам проверяет: /lk/vhod 200, X-Test-Gate off, чужой Host 421, /admin без входа не 200; откат тем же листом). При TEST_GATE=on запрос с самого pakardev (192.168.0.44) получает 403 — это ворота, не поломка. Кадры с входом админа — `~/remlab-logs/T-20261230-z177/kadry-stend/kadry-stend-admin.mjs` (PHONE_FILE/CODE_FILE из `vhod.json` во временные файлы 600, значения не печатать; рабочим коды не давать — снимает директор), `NODE_TLS_REJECT_UNAUTHORIZED=0` (свой сертификат). На 30.12 13:00 страницы открываются, но пустые: данных (модели mesh_audit — файлы + строка `mesh_audit_batches`, вырезки) на стенде нет — копия с прода листом c2.

## GitHub (22.12, ADR-0576)
- Репозиторий публичный, запись только у владельца; в контрибуторах чужой аккаунт remlab (REM AGENCY, 4 коммита 21.11). Закрытие — после своих раннеров Azure (Z117); образы ghcr — вместе с репо (потребителям ключ read:packages).
- **Закрытие репо (Z176, ❓478 «да» 28.12; закрывает владелец последним; это сам репо remlab, а не отдельный закрытый репо для промптов — его не заводить, TG 5518):** зеркало 150 МБ, `main` совпал, пробное восстановление сошлось; gitleaks по всей истории — 39 303 срабатывания, живых ключей нет (39 282 — хеши в данных, остальное — заглушки в тестах); отчёт pakardev `~/remlab-logs/T-20261228-z176/otchet.md`, план раннеров — `plan-n2.md` там же (контроллера раннеров в коде нет; cpu1 может взять 6 job без Docker).
- Тариф GitHub Free; Actions 1–23.12 — 391,10 долл. gross (около 49 тыс. минут Linux), покрыто как публичному репо, платим 0 (владелец TG 4920); после закрытия репо это станет нашими деньгами. **24.12 (TG 5351, ❓359 закрыт):** CI пока остаётся на бесплатных раннерах GitHub, ключ раннеров не делаем.
- 23.12 21:21 (Z113 блок 1): сторож `remlab-guard` поставлен из main e65f4574f (проба, таймер вкл, бот ждёт токен; лог `~/remlab-logs/T-20261222-azure/guard-blok1.log`). Сторож — только код, без нейросети: ресурс создаёт контроллер своим ключом с автовыключением, рабочий лишь просит; пробы в группе RemLab с меткой zadacha=, таймер удаления — до создания. Блок 3 (снять sudo директора) — словом владельца (❓343), потом блок 2 — владелец сам.

## Taucloud и доступ из РФ (23.12)
- Оба домена (remont-lab.online, rem-lab.online) с 23.12 на NS Taucloud. Адрес посетителя за узлом — выключатель `TAUCLOUD_REAL_IP` (по умолчанию выкл; в main 817f60259/e7ff1ecbe/f68366391), скрипт `tools/ops/taucloud.py`: чтение + с dc6b7f229 запись `proxy-vkl`/`proxy-vykl --imya ИМЯ [--da]` (модуль `taucloud_zapis.py`; одно имя за вызов, по умолчанию сухо, `--da` — только словом директора, «было → стало» и откат в `hod.txt`). `ruapi.rem-lab.online → 193.187.96.6` — явное исключение замка DNS `rf_whitelist.py` (партнёрам не выдавать, пока не проверены дороги).
- Причина отказов из РФ (друг владельца, TG 4853–4885): не белые списки, а ТСПУ — 4-я TLS-сессия к одному SNI за 60 с и большой ClientHello iOS 26; лечат HTTP/2 (одно соединение) и MTU около 900. Ветка rf-try-kartochka — карточка «страница не открылась» и одно соединение h2.
- **Замок DNS русского входа** (`tools/ops/rf_whitelist.py`, T-20261223-rf-dostup, в main с 24.12): перед ЛЮБОЙ записью A русского имени — `rf_whitelist.py zapis ИМЯ IP` (0 — можно, 2 — отказ, 3 — сбой). Адрес должен входить в белый список мобильного интернета РФ (`hxehex/russia-mobile-internet-whitelist`, `obnovit` раз в сутки, папка `~/.local/state/rf-whitelist`); отказ, если список старше 36 ч, пуст, адрес не публичный или сеть шире /8 (IPv6 /16). Исключения — только строкой `ISKLYUCHENIYA` по слову директора (тест сверяет таблицу целиком). Сторож `tools/ops/tests/test_dns_zapis_zamok_storozh.py`: код записи DNS в `tools/` без вызова замка — красный. Список — подсказка, не правда (secrep.ru работает и вне списка).
- Переменные (24.12, ночной свод pakardev): `TAUCLOUD_IP_HEADER` = `xff` | `real-ip` | `auto` — откуда брать адрес человека за узлом (`lib/ratelimit/taucloud.ts:85`); `TAUCLOUD_NODES`/`TAUCLOUD_NODE_FACTOR` — узел без адреса человека → лимит ×N. Включение = `TAUCLOUD_NODES` в `/opt/remlab/.env` + `up -d caddy` + `TAUCLOUD_REAL_IP=1` (по кнопке владельца, `caddy/Caddyfile:8`). Журнал Caddy вырезает ключи `?s=` `?k=` `?o=` (2598371e2); стенд `infra/test-env` — с `TAUCLOUD_*` и `trusted_proxies` (1bb14d475).
- Проба «домены на Taucloud и сайт отвечает» — `tools/ops/taucloud_proba.py` (только чтение: `dig NS` через 1.1.1.1 и 77.88.8.8 + `curl -sI`; 0 — всё переключилось).
