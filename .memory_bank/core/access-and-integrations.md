---
tier: 1
topic: access-and-integrations
scope: Интеграции, доступы
tier2: "../domain/integrations.md"
updated: 2026-12-29
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-24
review_after: 2027-01-09
---

# Access & Integrations — Tier 1 сводка

> Секретов тут НЕТ — только где они. Детали — Tier 2.

**Ключи скриптов scout** — резолвер `tools/scout/env_keys.py` (`--where`, `--ping`; из worktree — основная копия) → Tier 2 § env_keys.
**Чужие ключи** (sib, sing, sup2-repo) — не наши; прежде чем сказать «нет доступа» — `node tools/access-inventory.mjs` (урок 57).

## Ключевые факты
- **Gemini:** приложение — через шлюз Vercel (`AI_PROVIDER=gateway` по умолчанию, `lib/providers/gateway.ts`, ADR-0277); прямой ключ отключён 14.10.
- **OpenAI:** прямой ключ не пополняем (ADR-0325); дочитка — через шлюз (`lib/providers/index.ts:getExtractProvider`); `gpt-4o-mini` под картинки НЕ брать (ADR-0067).
- **Яндекс:** Метрика `110599064`; кампанию `708745261` не трогать. [[marketing-acquisition]].

**Tier 2:** `../domain/integrations.md` — эндпоинты, форматы, env, фиды, § Codex (Астра = `gpt-6.3-astra` medium), § Azure (заявки — владелец). Решения — ADR-0007/0011/0012/0013/0045.

- **Vercel AI Gateway:** основной путь к LLM; «нет денег» — `tools/scout/llm_gateway.py:NoCredits`; баланс — `GET /v1/credits`
  ключом `VERCEL_AI_GATEWAY_KEY` (0 → 402 у фото и у Codex `vercel-sol`), тревога `gateway_no_credits` (`tools/ops/dev-checks.sh`).
- **fal.ai:** `tools/scout/falmini.py`; меши — Salad (ADR-0131); 403 «locked» = баланс пуст (`tools/scout/cutout_sync.py:fal_fatal`).

## Прочие доступы (детали — `../domain/integrations.md`)
- **SaladCloud + GHCR (31.08):** GPU под меши; орг `prodstore`/`dmodel`, образ только digest'ом; события — `log-entries` ([[mesh-pool]]); грабли — ADR-0137.
  GHCR — единственная копия образа (ADR-0232); `GHCR_TOKEN`, `HF_TOKEN` — Tier 2 § env_keys.
- **Clore.ai**, **RunPod**, **GitHub CI** (ключ Actions до ≈17.02.2027), мост мешей, divan.ru MCP — Tier 2.
- **Гдеслон (03.09):** фиды первичны, API — комиссия; связь по `article` (id округлён) — ADR-0171.
- **Telegram `@remlabservice_bot`:** токен в `tools/scout/.env.alert` (+ сторож каталога на сервере); клиентский бот, UptimeRobot — Tier 2.
- **Hetzner API, бот выкладки, DNS (21.12, ADR-0571)** — ключи на common → Tier 2 § Прод. DNS с 23.12 — Taucloud; запись русского имени — только через замок `tools/ops/rf_whitelist.py zapis` → Tier 2 § Taucloud.
- **Azure (cpu1, Blob), стенд, GitHub (ADR-0575…0577)** — Tier 2.
- **Tectly** — не покупать; **etagi.com** — Tier 2.
