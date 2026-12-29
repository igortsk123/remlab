-- КАТАЛОЖНАЯ миграция дев-БД `remlab-devdb` (применяет `tools/scout/db_migrate.py`; обычный путь — `tools/ops/db-migrate-safe.sh tools/scout/021-mesh-owner-review.sql`: пауза, копия, откат).
-- Z177-n59и (директор: «Проверен» / «Не брак» владельца по мешам; проект a5w2 `T-20261229-z259/otmetki-proekt.md` §2, §4).
-- «Принял» — НЕ отказ: вердикт `owner_verdict` и его потребители (`mesh_bind`, `room_bindings`, `mesh_family`, `mesh_decisions`) читают любое непустое значение как «меш отвергнут»
-- и отвязывают модель — поэтому итог человека лежит в ОТДЕЛЬНЫХ колонках. Только добавление, идемпотентно, прежний код колонок не видит.
-- pg_dump перед применением — в `db-migrate-safe.sh`. Откат (руками, после дампа):
--   drop view if exists v_mesh_owner_status;
--   alter table mesh_generations drop column if exists owner_review, drop column if exists owner_review_at, drop column if exists owner_review_mark_id;
alter table mesh_generations add column if not exists owner_review text check (owner_review in ('accepted', 'not_defect'));
alter table mesh_generations add column if not exists owner_review_at timestamptz;
alter table mesh_generations add column if not exists owner_review_mark_id bigint;   -- id строки журнала отметок прода (mesh_audit_marks): повтор применения безвреден

-- Итог владельца по ТЕКУЩЕМУ поколению товара (то же правило «текущее», что `mesh_bind.current_generations`).
create or replace view v_mesh_owner_status as
select sku, generation_key,
       case when owner_verdict in ('redo', 'replace_needed') then 'brak'
            when owner_review = 'not_defect' then 'ne_brak'
            when owner_review = 'accepted' then 'proveren'
            else 'ozhidaet' end as status
  from (select distinct on (sku) * from mesh_generations order by sku, generated_at desc, generation_key desc) g;
