# Воркер /try на стенде в режиме «повтор записи» — шаги с sudo (Z101, ❓11 (А) + ❓12)

Ставит владелец, у консоли, по слову, вместе с директором. План: `plan-voker-try-stend.md` § 5. Здесь — только то, что нужно сверх него для повтора записи.
Режим: `TRIAL_POVTOR_ZAPISI` = папка записей. Ответы сотни v17 берутся по sha256 листа байт в байт; нет записи — отказ «нет записанного ответа»;
нейросеть, Vercel, учётки claude и Salad не зовутся; денег 0. На проде переменной нет — там код идёт как сейчас.

## Без sudo (директор, до шагов владельца)
1. Собрать записи из v17 (pakar, читает только `~/remlab-logs`, пишет одну папку):
   `cd <копия на SHA выпуска> && python3 tools/floorplan/povtor_zapisi.py sobrat --itog ~/remlab-logs/T-20261217-z47-sotnya-v17/run/itog.jsonl --trial ~/remlab-logs/trial --out ~/remlab-logs/T-20261221-test-sreda/zapisi-v17`
   Итог печатает: сколько записано, сколько пропущено и почему (неполная попытка, разные ответы двух попыток).
   Проба 22.12 (в `~/remlab-scratch/z101-zapisi-v17`): 100 листов из 100, 6 МБ; 3 пропуска — повторные строки неудачных попыток тех же листов.
2. `APP_VERSION` стенда содержит коммит Z101 «повтор записи» (иначе в `/opt` не будет `povtor_zapisi.py`).

## С sudo (владелец)
Порядок пунктов 1–6 плана § 5 не меняется; добавляются строки ниже.

1. Пользователь (п. 1 плана): `sudo useradd --system --no-create-home --shell /usr/sbin/nologin remlab-stend-worker`
2. Код (п. 2 плана, ❓12 да) — из `git archive`, не из рабочей копии:
   `sudo install -d -o root -g root -m 755 /opt/remlab-stend-worker/<APP_VERSION>`
   `git -C ~/igor/remlab archive <APP_VERSION> tools/floorplan tools/scout tools/ops services/planner-solver public/vendor/planwalk public/scene data/demo data/partners data/flat3d lib/etazhi/dorabotka.json lib/trial/dorabotka.json | sudo tar -x -C /opt/remlab-stend-worker/<APP_VERSION> --no-same-owner`
   Лишние папки кроме `tools/*` нужны сборке 3D и «Поправить рамкой»: без них задание закрывается «готово без тура» (экран «Не получилось собрать тур», 24.12), а в журнале воркера — `FileNotFoundError`.
   Список держит тест `tools/ops/tests/test_stend_worker_kod.py`: `python3 tools/ops/stend_worker_skan.py` печатает всё, что код воркера читает вне `tools/*`; новая папка в коде — красный тест, строку `archive` дополнить здесь.
   `sudo ln -sfn /opt/remlab-stend-worker/<APP_VERSION> /opt/remlab-stend-worker/current`
   Проверка: `test -x /opt/remlab-stend-worker/current/tools/floorplan/povtor_zapisi.py` — бит исполнения нужен (агент снимка зовёт её как программу claude).
3. Записи — только чтение для службы, писать может только root:
   `sudo install -d -o root -g remlab-stend-worker -m 750 /mnt/test-sreda/stend/zapisi`
   `sudo cp -r --no-preserve=ownership ~/remlab-logs/T-20261221-test-sreda/zapisi-v17/. /mnt/test-sreda/stend/zapisi/`
   `sudo chown -R root:remlab-stend-worker /mnt/test-sreda/stend/zapisi && sudo chmod -R u=rwX,g=rX,o= /mnt/test-sreda/stend/zapisi`
4. Окружение `/etc/remlab-stend-worker/env` (п. 3 плана; 0640 root:remlab-stend-worker) — к строкам плана добавить:
   ```
   TRIAL_POVTOR_ZAPISI=/mnt/test-sreda/stend/zapisi
   TRIAL_READER=etazhi
   TRIAL_ETAZHI_FURNISH=0
   TRIAL_TOUR_WARM=0
   TRIAL_ULUCHSH=off
   TRIAL_POOL_MAX=1
   ```
   Ключей Vercel, Salad, ssh — нет. `OPUS_AGENT_CLAUDE` и `OPUS_AGENT_LIMIT_CMD` не задавать: воркер в режиме повтора ставит заглушку сам —
   всем своим процессам (чтение, комментарии, доработка): спросят claude — получат «нет записанного ответа». Агент фоном (`TRIAL_AGENT_FON`) в повторе выключен кодом.
   На сервере стенда (`stend.env`, директор): `TRIAL_DORABOTKA` не включать — доработке записанных ответов нет.
   Если `TRIAL_POVTOR_ZAPISI` задана, а `TRIAL_READER` не `etazhi` — воркер не запустится (защита от старого платного пути).
5. Юнит (п. 5 плана) — к `ReadWritePaths=/mnt/test-sreda/stend/worker` добавить `ReadOnlyPaths=/mnt/test-sreda/stend/zapisi`; сеть — как в плане
   (`IPAddressDeny=any`, `IPAddressAllow=192.168.0.44/32 127.0.0.0/8`). `Environment=PATH=/usr/local/bin:/usr/bin:/bin` — снимок разбирает ответ агента
   через `node` (`/usr/local/bin/node`); без него задание падает «Opus: сбой разбора: node» (нашла живая проба 22.12).
6. `sudo systemctl daemon-reload`. Не включать до слова директора «пуск».

## Живая проба кода 22.12 (без sudo, на pakardev, без сети и ключей)
`env -i` + прокси в никуда, лист z47-002 из v17, настоящий снимок `20261221-1345-z82b-835ce96`: rc 0, план 5 комнат 34,9 м², масштаб по площади,
вердикт «готово» — как в v17; ответ агента байт в байт тот же; потрачено 0 (в v17 — 0,0095 долл.). Папка `~/remlab-scratch/z101-e2e3`.

## Проверка после «пуск» (директор, без sudo)
- В журнале задания строка «повтор записи стенда: лист …, задание v17 …; положено N файлов байт в байт; нейросеть не зовётся, денег 0».
- Лист не из v17 → задание падает с «нет записанного ответа», вызовов нет.
- `systemctl show remlab-stend-worker -p IPEgressBytes` — байты только к стенду.

## Откат
`sudo systemctl disable --now remlab-stend-worker`; `/mnt/test-sreda/stend/zapisi`, `/opt/remlab-stend-worker` — `mv` в `~/remlab-logs/_k-ubore/` (владелец).
