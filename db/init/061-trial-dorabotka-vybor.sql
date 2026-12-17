-- «Поправить рамкой» на /try (Z44, К4б): журнал выбора версии плана («листалка» К7в, `delo: "vybrat"`, и «Вернуть» как выбор прежней). Одна строка = одно
-- переключение: выбранная версия лежит под НОВЫМ номером тура (`versiya_tura`, байты копируются вперёд, прежние номера целы). Из журнала и строк
-- `trial_dorabotki` выводятся версии плана (`lib/trial/dorabotka-versii.ts`): какая сейчас текущая, какой номер тура у каждой, правили ли её руками.
-- `iz_nomer` / `iz_versiya` — версия, которую покинули, и её последний номер тура на тот момент (после ручных правок он новее исходного).
-- Идемпотентно (`if not exists`): файлы применяются по порядку на каждой выкладке. Перед применением на проде/DEV — pg_dump.
-- Откат (только руками, после pg_dump): `drop table if exists trial_dorabotka_vybor;` (версии тогда выводятся без выборов — листалка теряет переходы).

create table if not exists trial_dorabotka_vybor (
  id text primary key,                                    -- lib/token.ts:randomToken
  job_id text not null references trial_jobs (id) on delete cascade,
  seq integer not null,                                   -- порядок выборов в задании (1, 2, …)
  request_id text not null,                               -- от клиента (у «Вернуть» — `v:<request_id запроса>`): повтор — тот же ответ
  nomer integer not null,                                 -- выбранная версия плана: 0 исходная, 1 и 2 — правки
  versiya_tura integer not null,                          -- под каким номером тура она теперь лежит
  iz_nomer integer,                                       -- покинутая версия плана (null — не было правок)
  iz_versiya integer,                                     -- её последний номер тура на момент ухода
  ruchnaya boolean not null default false,                -- у выбранной версии были ручные правки («Сохранить», К9) — признак переходит на новый номер
  created_at timestamptz not null default now(),
  constraint trial_dorabotka_vybor_nomer_chk check (nomer between 0 and 2),
  constraint trial_dorabotka_vybor_iz_chk check (iz_nomer is null or iz_nomer between 0 and 2),
  constraint trial_dorabotka_vybor_request_uq unique (job_id, request_id),
  constraint trial_dorabotka_vybor_seq_uq unique (job_id, seq)
);
create index if not exists trial_dorabotka_vybor_job_idx on trial_dorabotka_vybor (job_id, seq);
