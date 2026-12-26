-- Z139 (владелец TG 5708, 26.12): пределы API партнёра меняет только админ («Админ» → партнёр → «Пределы API»).
-- Пусто (null) = «по умолчанию» (`lib/partner-api/predely.json`: 40 одновременных запросов, 10 действующих ключей, порог «за 10 минут» выключен).
-- Идемпотентно (`if not exists`), данные не удаляются; откат — `alter table partners drop column api_*` (значения вернутся к умолчанию).

alter table partners add column if not exists api_concurrent int check (api_concurrent is null or (api_concurrent >= 1 and api_concurrent <= 1000));
alter table partners add column if not exists api_keys_max int check (api_keys_max is null or (api_keys_max >= 1 and api_keys_max <= 1000));
-- порог «запросов за 10 минут» по рабочему ключу партнёра: null = выключен (по умолчанию), число = включён
alter table partners add column if not exists api_rate10 int check (api_rate10 is null or (api_rate10 >= 1 and api_rate10 <= 1000000));
