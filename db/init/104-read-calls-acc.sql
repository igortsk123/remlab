-- Z177-n82 (владелец TG 695): какая из НАШИХ подписок Claude читала — имя учётки из перебора `uchetki` (pak/alg/com/rou… как в rules/uchetki.json). Только для владельца в «Админ → Загрузки».
-- Имя — не секрет и не ключ; пусто — вызов по API или имя не пришло. Пишет воркер при закрытии вызова подписки (`uchetki.vyzov_s_uchetom`).
alter table read_calls add column if not exists acc text check (acc is null or length(acc) between 1 and 40);
