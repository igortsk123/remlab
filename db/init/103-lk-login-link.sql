-- Z177-n76 (владелец, TG 680/681/682): вход через бота — код копируется + кнопка-ссылка «Войти в кабинет», бот не просит номер снова.
-- Идемпотентно (`if not exists`); номер 103: 100–101 заняты Э2, 102 — a11 (read-ops).
--
-- 1) Ссылка входа живёт В ТОЙ ЖЕ строке, что и код из бота: `link_hash` — подпись случайного токена ссылки (HMAC на ключе кодов, самого токена в базе нет).
--    Срок, «использована» и вытеснение сверх трёх живых — общие с кодом: использовали код — ссылка мертва, использовали ссылку — мёртв код.
alter table lk_login_codes add column if not exists link_hash text;
create unique index if not exists lk_login_codes_link_idx on lk_login_codes (link_hash) where link_hash is not null;
alter table admin_login_codes add column if not exists link_hash text;
create unique index if not exists admin_login_codes_link_idx on admin_login_codes (link_hash) where link_hash is not null;

-- 2) Бот знает человека по ЧАТУ: раньше ключом был номер (`phone primary key`), и второй чат того же номера стирал первый — первый чат снова просили поделиться номером.
--    Теперь пара «номер + чат»; `created_at` — когда чат последний раз подтверждали (контакт или /start): код с сайта уходит в самый свежий.
alter table lk_tg_contacts drop constraint if exists lk_tg_contacts_pkey;
create unique index if not exists lk_tg_contacts_phone_chat_key on lk_tg_contacts (phone, chat_id);
create index if not exists lk_tg_contacts_phone_idx on lk_tg_contacts (phone, created_at desc);
create index if not exists lk_tg_contacts_chat_idx on lk_tg_contacts (chat_id, created_at desc);
