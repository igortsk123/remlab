-- Z195-Э2, допол. TG 611 (владелец: «если настоящего чтения нет — не списывать»): источник ответа у задания. Воркер шлёт его вместе с результатом.
-- subscription | api | api_home_down («дом не отвечает → API») — настоящее чтение, пакет партнёра списывается; record (повтор записи стенда) | cache (тот же лист из кэша) — НЕ чтение:
-- резерв возвращается тем же refund, в журнале причина (partner_limit_ledger.note). null — старый воркер или воркер /try: расчёт как раньше.
alter table trial_jobs add column if not exists read_source text;
do $$ begin
  if not exists (select 1 from pg_constraint where conname = 'trial_jobs_read_source_chk') then
    alter table trial_jobs add constraint trial_jobs_read_source_chk check (read_source is null or read_source in ('subscription', 'api', 'api_home_down', 'record', 'cache'));
  end if;
end $$;
