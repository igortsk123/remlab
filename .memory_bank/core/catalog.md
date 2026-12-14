---
tier: 1
topic: catalog
scope: Каталог — фиды, свежесть, сторожа
tier2: "../domain/catalog-enrichment.md"
updated: 2026-12-14
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-09
review_after: 2027-01-09
---

# Каталог — Tier 1 сводка

**Состав (02.12):** 17 153 в наличии из 24 149, 7 магазинов (ВсеИнструменты НЕ подключён — ADR-0240); БД `remlab-devdb`.
**Цикл:** crontab `40 10 * * *` UTC + `@reboot`; солвер — крон по пн; `refresh_daily.sh` — шаги
`ok|warn|FAIL|skipped`, статус на прод, дайджест `alert.sh`, прод-сторож (ADR-0172, [[deployment]]).

**Источник истины (ADR-0171, `tools/scout/load3.py`):** ФИД — ключ `(merchant_id, id)`, название, ссылка,
фото, `original_picture → image_url_hd` (без HD и ревизии меша; иначе `hd_backfill.py`), `article`, цена, категория, params, описание (пустое не затирает).
API (`catalog_api_sync.py`, ежедневно, ADR-0239) — `charge`, пустые HD и описание; каноном состава НЕ является;
комиссия — `article` (иначе картинка, API ≤14 дн), HD — картинка → название, описание — картинка. Вычисляем: размеры (`dim_resolver.py`; глубина с чертежа — [[stock-and-dims]]),
роль (`category_map.py` → `products.cat_role` → витрина `lr_roles`, ADR-0236; детское — `rug_kids.py`, `category_map.py:soft_kids`; свет —
`category_map.py:light_role`; диван/кресло/пуф — первое слово-тип в названии, `category_map.py:seat_role`; `component` — без роли, `component_guard.py`; защита ВЫКЛ — `tools/scout/rules/component-guard.json`, ждёт миграции 019),
`in_stock` (`stock_truth.reconcile()`).

**Фид не Гдеслона — hoff (14.12, TG 3157/3160):** партнёрка advcake, **только Москва** (`region=moskva`). Источник — `tools/scout/feed-sources.json`
(магазин, номер, регион, сеть; адрес фида с ключом вебмастера — только в `.env` под именем `HOFF_FEED_URL`, в git не класть); `hoff_feed.py` (шаг `hoff_feed`) переводит YML в вид выгрузок Гдеслона; роль — по разделу
(`category_map.py:hoff_role`); проверки Гдеслона (снятие программы, API) и обход страниц (hoff.ru отвечает 401) его пропускают —
наличие по фиду.

**Дельта (`load3.py:HASH_VERSION` = 10; смена правил `dim_resolver` — подъём, сторож `RULES_FINGERPRINT`):** text/geometry/image/attrs → `stale`
(commercial и image_hd — счётчики), смена контракта → baseline. Исчез → `missing`; 3 прогона подряд (`missing_runs`) → `archived`.
Порог «< 70 %» — по магазину против последнего успеха (`catalog_import_runs`).
Карантин фидов — `feed_guard.py`; обогащение — `enrich.py --vision` ежедневно (Tier 2).

**Мёртвые фото** — `tools/scout/page_photo.py`, `tools/scout/photo_proof.py`; Tier 2 § «10.12».

**Наличие и размеры** — [[stock-and-dims]] (без размеров — карантин, ADR-0309, `dimless.py`).

**Стили и готовность к мешам (ADR-0237/0238).** `style_score.py` (правила → CLIP → `gpt-6-luna`) пишет в `product_style_scores`;
витрина `catalog_ready` (`bootstrap.sql`). **Сторож «слот ↔ роль»** — `bank_invariants.py:slot_catalog_compatible`.
**Tier 2:** `../domain/catalog-enrichment.md` · `integrations.md`.
