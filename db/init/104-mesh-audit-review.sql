-- Z177-n59и (директор: «Проверен» / «Не брак» владельца по мешам; проект a5w2 `T-20261229-z259/otmetki-proekt.md` §2).
-- Один бит «до этого была отметка брак»: «ок» после «брак» = «Не брак» (отдельный итог), «ок» с нуля = «Проверен». Ни ledger решений
-- (mesh_audit_decisions), ни проверки mark ok|bad не трогаем. Журнал нажатий получает тот же бит — DEV по нему различает accepted / not_defect.
-- Только добавление колонок, идемпотентно (прод применяет все init-файлы на каждом деплое); старая версия приложения их не видит и не ломается.
-- Перед первым применением на проде — pg_dump. Откат (только руками, после pg_dump):
--   alter table mesh_audit_items drop column if exists mark_was_bad; alter table mesh_audit_marks drop column if exists was_bad;
alter table mesh_audit_items add column if not exists mark_was_bad boolean not null default false;
alter table mesh_audit_marks add column if not exists was_bad boolean not null default false;
