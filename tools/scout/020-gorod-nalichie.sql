-- КАТАЛОЖНАЯ миграция дев-БД `remlab-devdb` (Z189, направление №7, Astra 28.12). НЕ ПРИМЕНЕНА: применять — только по слову директора/ведущего №7.
-- Наличие по городам: одна строка на (товар, город). Нет строки для города = «город неизвестен», НЕ «в наличии» (все старые карточки).
-- Писатель: `tools/scout/city_availability.py` (решение «подтверждено» — там же, `decide`; TTL — `rules/cities.json`).
--   state        in_stock | out_of_stock | unknown
--   basis        page | feed       — на чём держится свидетельство (страница магазина / свежий фид города)
--   evidence_at  время последнего принятого свидетельства (а не попытки); старше TTL = просрочено
-- Откат: drop table if exists product_city_availability;   (ничего другого миграция не трогает: products не меняется)
create table if not exists product_city_availability (
    shop_mid     int         not null,
    external_id  text        not null,
    city         text        not null,
    state        text        not null check (state in ('in_stock', 'out_of_stock', 'unknown')),
    basis        text        check (basis in ('page', 'feed')),
    evidence_at  timestamptz,
    updated_at   timestamptz not null default now(),
    primary key (shop_mid, external_id, city)
);
create index if not exists product_city_availability_city_idx on product_city_availability (city, state);
