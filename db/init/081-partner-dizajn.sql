-- Кабинет и «Админ» по макетам r7 (Z134 «Дизайн», владелец TG 5610): оплата с датой и № платёжки, остановка доступа с причиной.
--  • partner_topup_requests.paid_on / pay_no — когда и по какой платёжке пришли деньги (пишет «Оплата пришла» в «Админ → Счета»);
--  • partners.stop_reason / stopped_at — почему и когда остановлен доступ (сам признак `stopped` есть с 067; «Остановить доступ» / «Вернуть» в «Админ → Партнёры»).
-- Вид строки журнала `adjust` («Корректировка») разрешён в 079 (проверки журнала снимаются там по имени). Файл идемпотентный, данных не удаляет.
-- Откат (только руками, после pg_dump):
--   alter table partner_topup_requests drop column if exists paid_on, drop column if exists pay_no;
--   alter table partners drop column if exists stop_reason, drop column if exists stopped_at;

alter table partner_topup_requests add column if not exists paid_on date;
alter table partner_topup_requests add column if not exists pay_no text;
alter table partners add column if not exists stop_reason text;
alter table partners add column if not exists stopped_at timestamptz;
