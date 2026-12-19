-- Кем поставлено задание пробы (владелец TG 8095, ❓152): true — наша машина (верный x-trial-own-key: сотня, замерщик, тесты),
-- false — человек (в т.ч. владелец из браузера по адресу TRIAL_OWN_IPS). Воркер заказывает автофото комнат после расстановки
-- только у заданий человека (`tools/floorplan/worker.py`: `tour_foto`). Старые строки получают false: включать фото — при пустой очереди.
-- Только добавление: данные не удаляются. Файл применяется на КАЖДОМ деплое — всё идемпотентно. Перед применением на проде — pg_dump.
-- Откат (только руками, после pg_dump):
--   alter table trial_jobs drop column if exists by_machine;

alter table trial_jobs add column if not exists by_machine boolean not null default false;
