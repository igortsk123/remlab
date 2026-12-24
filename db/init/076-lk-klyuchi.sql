-- Экран «Ключи и секрет подписи» (правки дизайнера d1, круг 1): по чему различать ключи и секрет в списке.
-- Храним только начало и конец (ключ — 12 + 4 знака, секрет — 10 + 4): середина остаётся известна лишь партнёру.
alter table partner_keys add column if not exists hint text;
alter table partners add column if not exists webhook_secret_hint text;
alter table partners add column if not exists webhook_secret_at timestamptz;
