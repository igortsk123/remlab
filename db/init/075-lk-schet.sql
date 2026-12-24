-- Пополнение по месячной сетке и счёт на оплату (Z120, правки 5 и 6 владельца, TG 5225):
--   partners.legal_name / inn / kpp — данные покупателя для счёта (партнёр вводит один раз в окне пополнения, дальше подставляются);
--   partner_invoice_seq            — счётчик номеров счетов (первый номер и вид номера — lib/partner/schet/nastrojki.json);
--   partner_topup_requests         — у заявки теперь есть счёт: номер, дата (по Москве), покупатель и сам PDF (хранится готовый:
--                                    выставленный счёт не должен «меняться» от правки реквизитов позже); статус 'cancelled' —
--                                    партнёр выставил новый счёт, прежний неоплаченный снят.
-- Только добавление, данные не меняются; повтор безопасен. Откат: drop колонок и sequence.
alter table partners add column if not exists legal_name text;
alter table partners add column if not exists inn text;
alter table partners add column if not exists kpp text;

create sequence if not exists partner_invoice_seq;

alter table partner_topup_requests add column if not exists invoice_no text;
alter table partner_topup_requests add column if not exists invoice_date date;
alter table partner_topup_requests add column if not exists buyer jsonb;
alter table partner_topup_requests add column if not exists invoice_pdf bytea;

alter table partner_topup_requests drop constraint if exists partner_topup_requests_status_check;
alter table partner_topup_requests add constraint partner_topup_requests_status_check check (status in ('open', 'done', 'cancelled'));

-- Скачать счёт: свой партнёр, по номеру заявки.
create index if not exists partner_topup_requests_partner_idx on partner_topup_requests (partner_id, id desc);
