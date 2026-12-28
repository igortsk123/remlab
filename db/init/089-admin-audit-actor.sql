-- Журнал «Админ»: кто сделал действие (Z130, находка 2, директор 28.12). Маска телефона входа из подписанной cookie («+7 900 ***-**-67»), для сотрудника кабинета — «кабинет: сотрудник N».
-- Только новая колонка: прежние строки не трогаем (у них actor пуст — «до Z130»), данные не удаляются. Идемпотентно (`if not exists`).
alter table admin_audit_log add column if not exists actor text;
create index if not exists admin_audit_log_actor_idx on admin_audit_log (actor, at desc);
