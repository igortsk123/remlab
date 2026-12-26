---
tier: 1
topic: deployment
scope: Деплой/откат/сервер exit-fi
tier2: "domain/deployment-details.md"
updated: 2026-12-22
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-07
review_after: 2027-01-07
---

# Deployment — playbook

> ⚠️ Хост делит боевую VPN-ноду (remnanode/rw-core/warp) — НЕ ломать. Сервер aarch64 (`linux/arm64`).

## Production (LIVE)
- https://remont-lab.online (A → 89.167.127.0, без CF); LE TLS-ALPN-01 :443, Caddy (ADR-0003).
- Контейнеры: `app`, `caddy`, `db`, `imagor`, `traces-init`, `mesh-receiver`, `draft` (рендер демо, образ из CI —
  ADR-0278) — `docker-compose.yml`, сеть `remlab-net`, ADR-0004; Caddy — `/api/{draft,warm,render,job,share}*`.
- Статика: `/test/*`, `/demo` (ADR-0201), `/rt/*` immutable (ADR-0194, 0212); без парного `redir /x /x/` — 404 без слэша.
- **Caddyfile едет деплоем** (`infra/server/caddy-sync.sh`, ADR-0256), руками не править. **Один сервис — `up -d --no-deps`**.
  Образ `app` — из `/opt/remlab/.env`; нет там — `remlab-app:latest` = откат прода (ADR-0202).

## Сервер
exit-fi (2 vCPU/3.7G/38G), `/opt/remlab`, swap 4G; SSH root@ :22222 (деплой — по умолчанию). Соседей НЕ трогать: remnanode, rw-core,
nginx :80. Секреты — `/opt/remlab/.env`.

## Деплой (ADR-0179; с 21.12 — ADR-0571)
**С 21.12:** `deploy.yml` выключен; правка → тест → прод ТОЛЬКО кнопкой владельца в ботах (@remlabpush_bot); домены `rem-lab.online`, `api.`, `ruapi.`;
шаги на сервере — директор по одному с откатом (ADR-0571, урок 1382). Прежний путь (до замка): сервер — `infra/server/deploy-remote.sh` под
`.deploy.lock`; `tools/ops/deploy-need.sh --status` (ADR-0360); образ — `tools/ops/ci-status.sh` (урок 713).
**Выкладка с новыми именами env (26.12, Z134/Z130/Z120):** `PARTNER_API`, `PARTNER_LIMIT_COPY_TO`, `PARTNER_QUEUE_MAX`, `PARTNER_QUEUE_PER_PARTNER`, `PARTNER_SECRET_KEY`, `PARTNER_SECRET_KEY_PREV`,
`TRIAL_ACCESS_LOG`, `TRIAL_ACCESS_LOG_DAYS`, `TRIAL_ADMIN_KEY_HASH`, `TRIAL_KEY_SECRET`, `TRIAL_KEY_SECRET_PREV`, `TRIAL_WORKER_LEGACY` — в `docker-compose.yml` прода уже есть (`${ИМЯ:-}`, пусто = выключено), в app прода
появятся при выкладке сами; значения в `/opt/remlab/.env` — только для включаемого и по слову владельца (`PARTNER_API=1`, ключи). До выкладки Г1 допускает их строкой `vremennye` в `infra/test-env/g1-isklyucheniya.json` (до 02.01.2027);
после кнопки: снять свежий снимок env прода (README стенда), убрать строку из `vremennye`, переустановить файл Г1 в `/opt/remlab-test` (лист `stend-g1-ustanovka.sh`).

## Откат / smoke
- smoke = `ok=true` И `version == TARGET_SHA`; не 200 → откат на `prev`. Вручную: `/`=200, `/api/health` ok, remnanode Up.
- Демо: `tools/scout/publish_demo.sh --rollback <метка>` (копии `demo.prev-*`); вне ночи всегда перевыпускает туры (придержать — Tier 2).

## Безопасность (ADR-0207, ADR-0256)
Патчи с публичным RCE — сразу. Заслон `@nextrce` в Caddy не снимать.
ПДн только в базе; после деплоя `tools/security-smoke.sh`; `remlab-draft` выкатывает деплой (ADR-0278).

## Сторожа
Каталог (ADR-0172), диск `cleanup.sh` (ADR-0005), `disk-watchdog.sh`, доступность `health-watch.sh` → Telegram. Правка сервера = бэкап + rollback.
Правило для web-образа — исключением в `.dockerignore`, сторож `tools/ops/docker_context.py` (урок 674).
**Tier 2:** `domain/deployment-details.md` — конвейер, базы, Caddy, сторожа, DEV, защита `/test/` (`DERZHAT.txt`).
