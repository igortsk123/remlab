# Воркер партнёров API на стенде `papi-stend` — шаги с sudo (Z120, лист проверки п. 0.6)

Ставит владелец, у консоли, по слову, вместе с директором. Образец — `stend-worker-povtor-sudo.md` (воркер /try `dev-stend`). Этот лист только
добавляет **второй** юнит рядом с первым. Код, venv, записи v17 и УЦ стенда — те же. Свои у второго юнита только имя, токен, окружение и папка.

Зачем. При `PARTNER_API=1` сервер отдаёт воркеру /try (`dev-stend`) только задания людей. Задания партнёров получает только воркер
`TRIAL_WORKER_LANE=partner` с именем `papi-…` (`lib/partner-api/lane.ts`). Без него задание партнёра на стенде навсегда остаётся «В очереди».
Режим тот же — повтор записи: ответы сотни v17, денег 0, сеть только к стенду.

Ничего не удаляется и не останавливается: работающий `remlab-stend-worker` лист не трогает.

## Без sudo (директор, до шагов владельца)
1. Стенд поставлен с выпуском, в котором есть ветка `z120-stend-potolok`. Без неё у сервера нет `TRIAL_OWN_KEY` (вход в «Админ» и кабинет), отказ партнёру по
   потолку будет `internal`, а потолок 30 мин будет закрывать и задания «за сутки».
2. Первый воркер (`stend-worker-povtor-sudo.md`) уже поставлен: есть `/opt/remlab-stend-worker/current`, venv, `/etc/remlab-stend-worker/env`,
   `/etc/systemd/system/remlab-stend-worker.service`, `/mnt/test-sreda/stend/zapisi`. Проверка: `systemctl cat remlab-stend-worker >/dev/null && echo есть`.
3. Код воркера (`/opt/remlab-stend-worker/current`) — не старее `8c16bb10e`: иначе потолок ожидания закроет задание, но тревоги директору не будет.

## С sudo (владелец)

### 1. Токен `papi-stend` (значение на экран не выводится)
```
sudo /home/pakar/igor/remlab/tools/ops/worker-token-new.sh papi-stend /etc/remlab-stend-worker/token-papi
sudo chown root:remlab-stend-worker /etc/remlab-stend-worker/token-papi && sudo chmod 640 /etc/remlab-stend-worker/token-papi
```
Скрипт печатает одну строку `papi-stend=<sha256>`: это отпечаток токена, а не сам токен. Её — директору, для шага 4. Если файл уже есть, скрипт откажет
и ничего не перезапишет.

### 2. Окружение `/etc/remlab-stend-worker/env-papi` — копия окружения первого воркера, у которой заменены имя, токен и папки
```
sudo install -m 640 -o root -g remlab-stend-worker /dev/null /etc/remlab-stend-worker/env-papi
sudo sh -c 'grep -v -E "^(TRIAL_WORKER_ID|TRIAL_WORKER_TOKEN|TRIAL_WORKER_LANE|TRIAL_WORK_DIR|TRIAL_FAKTURA_DIR|UCHETKI_LOG|TMPDIR|TRIAL_TREVOGA_FILE)=" /etc/remlab-stend-worker/env > /etc/remlab-stend-worker/env-papi'
sudo sh -c 'P=/mnt/test-sreda/stend/worker/papi; { echo TRIAL_WORKER_ID=papi-stend; echo TRIAL_WORKER_LANE=partner; printf "TRIAL_WORKER_TOKEN=%s\n" "$(cat /etc/remlab-stend-worker/token-papi)"; echo TRIAL_WORK_DIR=$P/trial; echo TRIAL_FAKTURA_DIR=$P/faktura; echo UCHETKI_LOG=$P/uchetki.jsonl; echo TMPDIR=$P/tmp; echo TRIAL_TREVOGA_FILE=$P/trevogi-direktora.log; } >> /etc/remlab-stend-worker/env-papi'
```
Проверка (значения не печатаются, только имена): `sudo cut -d= -f1 /etc/remlab-stend-worker/env-papi | sort | uniq -d` — пусто (имя не задано дважды);
`sudo grep -c -E "^(TRIAL_WORKER_ID=papi-stend|TRIAL_WORKER_LANE=partner|TRIAL_WORKER_TOKEN=.)" /etc/remlab-stend-worker/env-papi` → `3`;
`stat -c '%a %U:%G' /etc/remlab-stend-worker/env-papi` → `640 root:remlab-stend-worker`.
Без `TRIAL_WORKER_LANE=partner` или с именем не `papi-…` воркер не запустится: в коде есть защита от опечатки (`worker.py`).

### 3. Своя папка (внутри уже разрешённой юниту `/mnt/test-sreda/stend/worker`)
```
sudo install -d -o remlab-stend-worker -g remlab-stend-worker -m 700 /mnt/test-sreda/stend/worker/papi /mnt/test-sreda/stend/worker/papi/trial /mnt/test-sreda/stend/worker/papi/faktura /mnt/test-sreda/stend/worker/papi/tmp
```
Зачем своя. Счётчик прогонов `etazhi-runs.jsonl` и задания лежат в `TRIAL_WORK_DIR`, и два воркера не должны делить один счётчик и одни папки заданий.
Журнал тревог `TRIAL_TREVOGA_FILE` — тоже здесь: директор читает строку «ТРЕВОГА /try» в нём или в `journalctl -u remlab-stend-papi`.

### 4. Сервер стенда принимает токен (директор с владельцем; `stend.env` — 600 remlab-test)
К строке `TRIAL_WORKER_TOKENS` дописать через запятую строку из шага 1 (старая `dev-stend=…` остаётся):
```
sudo -u remlab-test sed -i 's/^TRIAL_WORKER_TOKENS=.*/&,papi-stend=<sha256 из шага 1>/' /mnt/test-sreda/stend/stend.env
sudo -u remlab-test grep -o -E '(dev|papi)-stend=' /mnt/test-sreda/stend/stend.env
```
Вторая команда должна вывести обе строки: `dev-stend=` и `papi-stend=`. Там же должна стоять `PARTNER_API=1` (лист проверки, п. 0.3).

Ключ владельца стенда (`TRIAL_OWN_KEY`; на нём подписаны входы в «Админ» и кабинет): свой, не прода, ≥ 32 знаков. Его значение не печатается:
```
sudo -u remlab-test sh -c 'grep -q "^TRIAL_OWN_KEY=." /mnt/test-sreda/stend/stend.env || printf "TRIAL_OWN_KEY=%s\n" "$(openssl rand -hex 24)" >> /mnt/test-sreda/stend/stend.env'
```
Если ключ уже задан, команда его не меняет. Ссылку входа в «Админ» владелец собирает сам:
`https://192.168.0.44:8443/admin/enter?o=<значение>`. Значение он смотрит у себя (`sudo -u remlab-test grep ^TRIAL_OWN_KEY= …/stend.env`),
в Telegram и в журналы его не отправлять. После изменения `stend.env`: `sudo -u remlab-test env TEST_ENV_DIR=/mnt/test-sreda/stend /opt/remlab-test/infra/test-env/stend.sh obnovit app`.

### 5. Юнит `remlab-stend-papi` — копия первого с другим окружением и папкой
```
sudo sh -c 'sed -e "s|^Description=.*|Description=remlab-stend-papi: воркер партнёров API стенда (повтор записи, сеть только к стенду)|" -e "s|^EnvironmentFile=.*|EnvironmentFile=/etc/remlab-stend-worker/env-papi|" -e "s|^Environment=HOME=.*|Environment=HOME=/mnt/test-sreda/stend/worker/papi|" -e "s|^WorkingDirectory=.*|WorkingDirectory=/mnt/test-sreda/stend/worker/papi|" /etc/systemd/system/remlab-stend-worker.service > /etc/systemd/system/remlab-stend-papi.service'
sudo chmod 644 /etc/systemd/system/remlab-stend-papi.service
diff /etc/systemd/system/remlab-stend-worker.service /etc/systemd/system/remlab-stend-papi.service
sudo systemctl daemon-reload
```
`diff` должен показать ровно 4 строки: Description, EnvironmentFile, HOME, WorkingDirectory. Сеть (`IPAddressDeny=any`, `IPAddressAllow=192.168.0.44/32 127.0.0.0/8`),
`ProtectHome`, `ReadOnlyPaths` с записями, `MemoryMax=4G` остаются как у первого. В юните нет `[Install]`, поэтому сам он после перезагрузки не стартует.
Пока юнит не включать: запуск — по слову директора «пуск».

### 6. Пуск (по слову директора)
`sudo systemctl start remlab-stend-papi`

## Проверка после «пуск» (директор, без sudo)
- `journalctl -u remlab-stend-papi -n 30` — воркер `papi-stend` опрашивает сервер, нет `401/403` (токен не принят) и `409 worker_instance_conflict`.
- Задание партнёра (`POST /plans` с листом из v17, лист проверки п. 2.1) идёт «В очереди» → «Читается» → «Готово». Задание человека на /try
  этот воркер не берёт (берёт `dev-stend`).
- В журнале задания строка «повтор записи стенда: лист …; нейросеть не зовётся, денег 0».
- `systemctl show remlab-stend-papi -p IPEgressBytes` — байты идут только к стенду.
- Потолок ожидания (лист проверки п. 4): при перезапуске этого юнита во время чтения (`sudo systemctl restart remlab-stend-papi`) задание вернётся «в очередь»
  (`waiting_capacity`, «worker stopping»).

## Откат (без rm и без kill)
- `sudo systemctl stop remlab-stend-papi`. Юнит без `[Install]`, выключать автозапуск не нужно.
- Директор убирает `,papi-stend=…` из `TRIAL_WORKER_TOKENS` в `stend.env` и делает `stend.sh obnovit app`. После этого токен не действует (401).
- Файлы владелец переносит в `~/remlab-logs/_k-ubore/`, не удаляя:
  - `/etc/systemd/system/remlab-stend-papi.service`
  - `/etc/remlab-stend-worker/env-papi`
  - `/etc/remlab-stend-worker/token-papi`
  - `/mnt/test-sreda/stend/worker/papi`

  Затем `sudo systemctl daemon-reload`.
- Первый воркер `remlab-stend-worker`, записи и код откат не затрагивает.
