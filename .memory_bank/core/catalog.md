---
tier: 1
topic: catalog
scope: Каталог — фиды, свежесть, сторожа
tier2: "../domain/catalog-enrichment.md"
updated: 2026-12-30
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-31
review_after: 2027-01-09
---

# Каталог — Tier 1 сводка

**Состав (02.12):** 17 153 в наличии из 24 149, 7 магазинов (ВсеИнструменты НЕ подключён — ADR-0240); БД `remlab-devdb`.
**Цикл:** crontab `40 10 * * *` UTC (старт 10:40, идёт 6–9 ч, конец 16:00–19:35 UTC; ночью не идёт, Z2693) + `@reboot`; солвер — крон по пн; `refresh_daily.sh` — шаги
`ok|warn|FAIL|skipped`, статус на прод, дайджест `alert.sh`, прод-сторож (ADR-0172, [[deployment]]).

**Источник истины (ADR-0171, `tools/scout/load3.py`):** ФИД — ключ `(merchant_id, id)`, название, ссылка,
фото, `original_picture → image_url_hd` (без HD и ревизии меша; иначе `hd_backfill.py`), `article`, цена, категория, params, описание (пустое не затирает).
API (`catalog_api_sync.py`, ежедневно, ADR-0239) — `charge`, пустые HD и описание; каноном состава НЕ является;
комиссия — `article` (иначе картинка, API ≤14 дн), HD — картинка → название, описание — картинка. Вычисляем: размеры (`dim_resolver.py`; глубина с чертежа — [[stock-and-dims]]),
роль (`category_map.py` → `products.cat_role` → витрина `lr_roles`, ADR-0236), `in_stock` (`stock_truth.reconcile()`).

**hoff — фид не Гдеслона** (14.12): только Москва, наличие по фиду, адрес фида с ключом — лишь в `.env` (`HOFF_FEED_URL`); Tier 2 § «14.12».

**Дельта (`load3.py:HASH_VERSION` = 10; смена правил `dim_resolver` — подъём, сторож `RULES_FINGERPRINT`):** text/geometry/image/attrs → `stale`
(commercial и image_hd — счётчики), смена контракта → baseline. Исчез → `missing`; 3 дня подряд (`missing_runs`, второй прогон за день пропуск не добавляет) → `archived`.
Порог «< 70 %» — по магазину против последнего успеха (`catalog_import_runs`).
Карантин фидов — `feed_guard.py`; обогащение — `enrich.py --vision` ежедневно, если нет `tools/scout/openai.off` (Tier 2).

**Мёртвые фото** — `tools/scout/page_photo.py`, `tools/scout/photo_proof.py`; Tier 2 § «10.12».

**Наличие и размеры** — [[stock-and-dims]] (без размеров — карантин, ADR-0309, `dimless.py`).

**Стили и готовность к мешам (ADR-0237/0238).** `style_score.py` (правила → CLIP → `gpt-6-luna`) пишет в `product_style_scores`;
витрина `catalog_ready` (`bootstrap.sql`). **Сторож «слот ↔ роль»** — `bank_invariants.py:slot_catalog_compatible`.
**Tier 2:** `../domain/catalog-enrichment.md` · `integrations.md`.
