-- Редактор плана /try: вид «проём» (арка, проход без полотна) в правках окон и дверей агента (план try-redaktor-plana-01, S2; владелец
-- TG 2372 «окно / дверь / проём выбираются»). Таблица `trial_opening_edits` (029) знала только door|window; контракт `trialOpeningOpIn.kind`
-- (`contracts/trial.ts`) и воркер (`tools/floorplan/opening_edits.py:KINDS`) — теперь door|window|opening. Только расширяет проверку.
-- Номер 054: 052 (trial-zadaniya) и 053 (trial-komnaty-pause) заняты в main (vlit6).
-- Файл применяется на КАЖДОМ деплое — идемпотентно (снять и поставить ту же проверку).
-- Перед применением на проде — pg_dump. Откат (только руками, после pg_dump; строк вида opening быть не должно — иначе сперва их снять):
--   alter table trial_opening_edits drop constraint if exists trial_opening_edits_kind_chk;
--   alter table trial_opening_edits add constraint trial_opening_edits_kind_chk check (kind in ('door', 'window'));

alter table trial_opening_edits drop constraint if exists trial_opening_edits_kind_chk;
alter table trial_opening_edits add constraint trial_opening_edits_kind_chk check (kind in ('door', 'window', 'opening'));
