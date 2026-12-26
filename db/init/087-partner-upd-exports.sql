-- Журнал выгрузок УПД (Z139, п. 5; владелец TG 5708, ❓353: «понимать, что отправлять в ЭДО»). Идемпотентно (`if not exists`), данные не удаляются.
-- Одна строка = один раз, когда администратор скачал XML (формат ФНС 5.03) или PDF по оплаченному счёту: номер и дата УПД, имя файла, когда. Метка «выгружен 21 дек»
-- в «Админ → Счета → Оплачены» — последняя такая строка. В ЭДО мы ничего не отправляем, поэтому «выгружен» = «скачан», не «принят оператором».
-- Откат (только руками, после pg_dump): drop table if exists partner_upd_exports;
create table if not exists partner_upd_exports (
  id          bigserial primary key,
  topup_id    bigint not null references partner_topup_requests (id),
  partner_id  text not null references partners (id),
  upd_no      text not null check (char_length(upd_no) between 1 and 40),
  upd_date    date not null,
  format      text not null check (format in ('xml', 'pdf')),
  file_name   text not null,
  exported_at timestamptz not null default now()
);
create index if not exists partner_upd_exports_topup_idx on partner_upd_exports (topup_id, id desc);
