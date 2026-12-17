-- «Поправить рамкой» на /try (Z44, план `T-20261217-z44-plan/plan.md` v3 § 6–7, кусок К4): одна строка = один запрос агента «На доработку»
-- (рамки + комментарий поверх показанной версии). Лимит правок на задание — `lib/trial/dorabotka.json`, считает `lib/trial/dorabotka-limit.ts`.
-- Ход запроса берётся из строки очереди `trial_rebuilds` (`rebuild_id`, вид `oblast`): queued → «ждёт», running → «система правит», done → «готово»
-- (ждёт «Принять / Вернуть»), failed → «сбой» (его `error_code`; `pozzhe` и сбой правку не тратят). Здесь хранится только решение человека
-- (`reshenie`): отменил / принял / вернул; пока `reshenie is null` — запрос в работе или ждёт решения. Номер правки `nomer` — тот же, что у папки
-- журнала К3 (`dorabotka/<NN>`); сбойные запросы тоже получают номер.
-- Вид `oblast` добавлен в проверку `trial_rebuilds_kind_chk`; тот же набор — в `025`, `028`, `031`: файлы применяются по порядку на КАЖДОМ деплое,
-- и проверка без `oblast` там упала бы на первой же такой строке. Идемпотентно (`if not exists`, проверка снимается и ставится ту же).
-- Перед применением на проде/DEV — pg_dump. Откат (только руками, после pg_dump; сперва убрать строки вида):
--   delete from trial_rebuilds where kind = 'oblast';
--   drop table if exists trial_dorabotki;
--   alter table trial_rebuilds drop constraint if exists trial_rebuilds_kind_chk;
--   alter table trial_rebuilds add constraint trial_rebuilds_kind_chk check (kind in ('furnish', 'listing', 'edit', 'reparse'));
--   и вернуть тот же набор (без 'oblast') в 025/028/031.

alter table trial_rebuilds drop constraint if exists trial_rebuilds_kind_chk;
alter table trial_rebuilds add constraint trial_rebuilds_kind_chk check (kind in ('furnish', 'listing', 'edit', 'reparse', 'oblast'));

create table if not exists trial_dorabotki (
  id text primary key,                                 -- lib/token.ts:randomToken
  job_id text not null references trial_jobs (id) on delete cascade,
  nomer integer not null,                              -- № правки на задание (1, 2, …): папка журнала `dorabotka/<NN>`; сбойные тоже нумеруются
  request_id text not null,                            -- от клиента: повтор нажатия → та же строка, без второй работы
  oblasti jsonb not null,                              -- рамки запроса как пришли (`trialDorabotkaIn.oblasti`)
  tekst text not null,                                 -- комментарий агента дословно (может быть пустым)
  baza_version integer not null,                       -- показанная версия задания, поверх которой правим
  rebuild_id text references trial_rebuilds (id) on delete set null,   -- строка очереди (вид `oblast`): ход и версия результата
  reshenie text,                                       -- null — в работе / ждёт решения; иначе решение человека
  result_version integer,                              -- версия после «Вернуть» (копия байтов базы новым номером); у «Принять» — версия результата
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  constraint trial_dorabotki_nomer_pos check (nomer >= 1),
  constraint trial_dorabotki_request_len check (char_length(request_id) between 8 and 64),
  constraint trial_dorabotki_tekst_len check (char_length(tekst) <= 1000),
  constraint trial_dorabotki_reshenie_chk check (reshenie is null or reshenie in ('otmeneno', 'prinyato', 'vernuto')),
  constraint trial_dorabotki_request_uq unique (job_id, request_id),
  constraint trial_dorabotki_nomer_uq unique (job_id, nomer)
);
create index if not exists trial_dorabotki_job_idx on trial_dorabotki (job_id, nomer);
