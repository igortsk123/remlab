-- Z3996 (план Астры №943, связи 943–990, «Схема и роли»; бриф ~/remlab-logs/T-20261231-astra-plan-lk/otvet.md § 4.4): роль «менеджер по продажам» в кабинете партнёра
-- и признак «видит отдел» (видит ссылки и воронку всех менеджеров компании, а не только свои). Связь с записью менеджера (`managers`) — ОТДЕЛЬНО, 947.
-- Идемпотентно (применяется на каждом деплое): повторное применение ничего не трогает и не теряет. Права ролей — НЕ здесь, а одной таблицей в коде (`lib/access/roles.ts`, 944).
-- Номер файла — следующий свободный в main на 01.01.2027 (последний был 106); параллельные задачи с <N> берут свои номера у координатора схемы.
--
-- Откат (вручную; ОДНОЙ транзакцией — psql -1 или begin/commit вокруг трёх команд, иначе при ошибке таблица останется без проверки роли;
-- сперва менеджеров переведите в другую роль — иначе проверка с тремя ролями не встанет и вся транзакция откатится; значения can_view_dept при откате ПРОПАДАЮТ;
-- и уберите файл 107 из db/init — иначе следующий деплой применит его снова):
--   alter table partner_staff drop constraint if exists partner_staff_role_check;
--   alter table partner_staff add constraint partner_staff_role_check check (role in ('admin', 'accountant', 'agent'));
--   alter table partner_staff drop column if exists can_view_dept;

-- Роль менеджера. Имя проверки — то, что Postgres дал проверке из 071 (`<таблица>_<колонка>_check`); 095 ставит её, только если в ней ещё нет «agent»
-- (иначе на каждом деплое 095 возвращала бы три роли и падала бы на первой же строке менеджера).
do $$ begin
  if not exists (select 1 from pg_constraint where conrelid = 'partner_staff'::regclass and conname = 'partner_staff_role_check' and pg_get_constraintdef(oid) like '%''manager''%') then
    alter table partner_staff drop constraint if exists partner_staff_role_check;
    alter table partner_staff add constraint partner_staff_role_check check (role in ('admin', 'accountant', 'agent', 'manager'));
  end if;
end $$;

-- Признак «видит отдел»: менеджеру — ссылки и воронка всех менеджеров своей компании. По умолчанию нет (только свои). У admin/accountant/agent флаг ничего не значит.
alter table partner_staff add column if not exists can_view_dept boolean not null default false;
