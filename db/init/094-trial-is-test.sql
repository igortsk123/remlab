-- Z144 (владелец TG 6333, п.3): метка «тест» у заданий, которые создали мы (проверка API, проверка кабинета), а не человек.
-- Признак ставит админ кнопкой в карточке загрузки; кроме него «тестом» считаются задания тестового партнёра и задания с номером объявления
-- вида z130-…, test-…, proba-… (так подписывают наши проверки). Откат: alter table trial_jobs drop column if exists is_test;
alter table trial_jobs add column if not exists is_test boolean not null default false;
