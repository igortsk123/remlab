-- Z195-Э4 (план vyzyvalshchik-01 п. 6, 8, 9): рубильник платного чтения НА СЕРВЕРЕ и память отправленных тревог по общему учёту вызовов (`read_calls`, миграция 101).
-- read_switch — одна строка: платное чтение (path = 'api') выключено. Сервер учёта (`lib/trial/read-calls.ts: openCall`) тогда отвечает `api_off` и платный вызов не уходит —
-- и у воркера дома, и у запасного исполнителя вне дома. Подписка не затрагивается. Меняет директор/владелец одной настройкой (`tools/ops/chtenie_rubilnik.py`), кто и почему — в строке.
-- read_alarm_sent — когда тревога с таким кодом уходила в последний раз: не чаще срока из `tools/floorplan/rules/read-alarms.json` (`lib/trial/read-alarms.ts`).
-- Деньги и ключи тут не хранятся. Откат (только руками, после pg_dump): drop table if exists read_alarm_sent, read_switch;

create table if not exists read_switch (
  id smallint primary key default 1 check (id = 1),
  paid_off boolean not null default false,
  reason text not null default '',
  changed_by text not null default '',
  changed_at timestamptz not null default now()
);
insert into read_switch (id) values (1) on conflict (id) do nothing;

create table if not exists read_alarm_sent (
  code text primary key,
  sent_at timestamptz not null default now()
);
