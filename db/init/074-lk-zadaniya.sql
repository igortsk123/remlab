-- Экран «Задания» кабинета партнёра (Z120, правки 2 и 3 владельца, TG 5225):
--   partner_label       — «Ваш номер», который партнёр задаёт и правит в кабинете сам (необязательно; пусто — на экране берётся externalRef из API);
--   partner_revoked_at  — партнёр нажал «Снять»: результат и тур закрыты сразу (на экране — «Снято», отличается от «Истёк срок»).
-- Только добавление колонок, данные не меняются; повтор безопасен. Откат: alter table trial_jobs drop column partner_label, drop column partner_revoked_at.
alter table trial_jobs add column if not exists partner_label text;
alter table trial_jobs add column if not exists partner_revoked_at timestamptz;

-- Список заданий партнёра: свой партнёр, свежие сверху (раньше шёл только уникальный индекс по номеру партнёра).
create index if not exists trial_jobs_partner_created_idx on trial_jobs (partner_id, created_at desc) where partner_id is not null;
