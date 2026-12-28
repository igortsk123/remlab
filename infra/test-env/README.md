# Тестовый сайт на pakardev (Z101, план А) — `infra/test-env/`

Зачем: каждый выпуск сначала проверяется на копии сайта, и только зелёный выпуск ворота (раздел Г) пускают на прод. Ничего здесь не касается прода,
Docker самого pakardev (`/var/lib/docker`) и общих портов.

**Что есть в репозитории (код, без диска и sudo):**

| файл | зачем (пункт плана) |
|---|---|
| `compose.yml` | проект `remlab-test`: caddy, app, db (pg17+pgvector), imagor, traces-init; сеть `internal` без выхода наружу; образ app только по digest; лимиты ≤ 3,5 ГБ; журналы `local` (А1, А2, А4, А5) |
| `render_caddyfile.py` | тестовый Caddyfile из боевого `caddy/Caddyfile.rem-lab`: те же обработчики основного имени; пять ручек кадров — записанные заглушки; ворота личной ссылки; CSP `'self'` (А4, А6); чужой `Host` на порту стенда — 421 «Не тот адрес», а не пустой 200 (Z130 №13) |
| `gen-cert.sh` | свой УЦ стенда (2 года, владелец доверяет `certs/ca.pem` ОДИН раз) + сертификат сайта на 30 дн., SAN = `192.168.0.44` (главный, LAN) и `10.129.102.85`; `--proba` — выпуск со сверкой без замены, `--obnovit` — замена при < 20 дн., `--srok` (А6, А11) |
| `remlab-test-cert.{service,timer}` | раз в сутки 06:20 Лондон: проба без замены → `stend.sh sertifikat` (замена по сроку и перезапуск caddy); УЦ < 60 дн. — юнит failed (А11, TG 4525) |
| `check-mount.sh` | «диск `/mnt/test-sreda` на месте»: точка монтирования, ext4, метка `test-sreda`, не только чтение (А5) |
| `tomy-vladelec.sh` | перед подъёмом (`stend.sh zapusk`, отдельно — `stend.sh tomy`): в томах `remlab-traces` и `remlab-trial` нет файлов не того владельца (root хоста, чужие). Иначе `traces-init` падает на `chown -R` и стенд не встаёт (26.12 05:15, `release.bak-z112` от `sudo cp`). Отказ печатает файл и готовую команду `chown -h 166536:231068 <файл>`. **В тома стенда ничего не копировать от root**: бэкап — вне тома (`/mnt/test-sreda/bak`) |
| `remlab-test-docker.service` | rootless-Docker под `remlab-test`: `RequiresMountsFor`, проверка диска до запуска, всё на диске, шина менеджера пользователя для runc, 3,5 ГБ и 2 ядра на демон (А5) |
| `remlab-test-slice.conf` | потолок контейнеров 3,5 ГБ / 2 ядра на `user-1001.slice`: с драйвером cgroup systemd контейнеры живут там, вне юнита демона (А5) |
| `stend.sh` | `zapusk` (после health app 200 поднимает воркеры стенда `remlab-stend-worker` и `-papi`, если юниты есть — Z87 27.12; от не-root печатает ❗ с командой для root), `stop` (гасит воркеры, затем контейнеры), `status` (+ строка «воркеры стенда: …»), `ssylka` (личная ссылка); отказывает без диска, без своего сокета, при теге вместо digest (А2, А8) |
| `test_env_update.py` + `remlab-test-update.{service,timer}` | автообновление раз в 5 мин после зелёного `ci.yml` main (А7) |
| `g1_proverki.py` + `g1-isklyucheniya.json`, `playwright.stend.config.ts`, `e2e/stend/` | автопроверки Г1 до подписи: env прод↔тест, схема ↔ db/init, браузер (тесты — `tools/ops/tests/test_g1_proverki.py`) |
| `try_zelenyj.py` | проверка /try на стенде → запись «тест /try зелёный» (Z101, v3.5 п. 2.3/2.6; тесты — `tools/ops/tests/test_try_zelenyj.py`) |
| `remlab-test-stop.{service,timer}` | остановка стенда в 01:05 Лондон — перед ночными работами 01:10–05:10 (А8) |
| `remlab-test-start.{service,timer}` | подъём стенда в 05:15 Лондон — сразу после окна 01:10–05:10 (`stend.sh zapusk`; в окне он отказывает сам); без него остановленный в 01:05 стенд не поднимает никто (25.12) |
| `egress-check.sh` | репетиция закрытого контура: из каждого контейнера наружу не выйти (А4 б, А10) |
| `tools/ops/tests/test_test_env.py` | проверки А10 тестами (60 штук; настоящий Caddy, compose, юниты, обновление) |

## Как работает обновление (А7)
Раз в 5 минут: берётся последний **успешный** запуск `ci.yml` на main (событие push), строго впереди применённого по порядку коммитов (GitHub compare);
digest = sha256 манифеста образа `ghcr.io/…/remlab-app:<SHA>`, в нём обязан быть `linux/amd64` (А2). Дальше: файлы того же выпуска (`db/init`, Caddyfile) →
`db/init` на живой базе → перезапуск `app` → три проверки: `/api/health` `ok`, версия == SHA, `checks.showcase` == `ok`. Красный → `app` возвращается на прежний
digest (базу назад не откатываем), итог — строкой «Тест зелёный/красный: версия …» в журнал и `state/last_result.json`. Не работает с 01:10 до 05:10 по Лондону
и не поднимает остановленный стенд. Один проход за раз (замок).

### Ветка `test` и образ для теста (Z172-n3, шаги 7–8 плана Astra) — по умолчанию всё как было (main)
- **Переключатель ветки** (включает директор отдельно, вместе с защитой веток и переводом рабочих): стенд — переменная `TEST_ENV_BRANCH=test` или файл `<env_dir>/vetka` с одним словом `test`;
  очередь пушей (`tools/direktor/push_ochered.py`) — `REMLAB_PUSH_VETKA=test` или файл `~/.local/state/remlab/push-vetka`; `push-direktora.sh` (вне репо) получает ту же переменную. Любое иное значение — `main`.
  `ci.yml` идёт на push в `main` и в `test` (до переключения в `test` никто не пушит).
- **Образ для теста собирается всегда**, независимо от того, что сейчас на проде: `deploy-need.sh --obraz <предыдущая вершина ветки> <SHA>` → `build` (нет предка, нулевой SHA, изменён код) или `reuse`
  (между вершинами только пути белого списка — доки/память): тогда `obraz-predka.sh --sozdat` ставит образу предка тег `<SHA>` без пересборки (обе платформы проверены, digest совпал), иначе — обычная сборка.
- У такого выпуска `/api/health` показывает версию **предка**, а не `<SHA>`: стенд принимает её, только если `deploy-need.sh --obraz <версия> <SHA>` даёт `reuse` (на зеркале репозитория стенда); иначе «версия» красная, как прежде.
  Решение о ПРОДЕ — отдельно (бот ворот, `deploy.yml`); ворота и бот сверяют `version == sha` у себя — см. `puti-na-prod.md`.

## Подпись «тест зелёный» (Г1) — `zelenyj.py`
Зелёный итог (и только он) — запись `state/zelenyj/<hex digest>.json` (версия, digest, образ, sha256 состава `db/init` выпуска, три проверки, время) и подпись
`.json.sig` (`ssh-keygen -Y sign`, пространство имён `remlab-test-zelenyj`). Ключ — `stend/podpis/zelenyj_ed25519` (папка 0700, файл 0600, владелец `remlab-test`;
ключ с правами шире или ссылкой — не подписывает). Нет ключа или `db/init` — итог зелёный, но «подпись НЕ поставлена», и ворота этот digest не примут.
Ворота: `zelenyj.py proverit --zapis <digest>.json --allowed-signers <файл> --digest sha256:… --sha <SHA>` — код 0 только при верной подписи ключом стенда,
том же digest и версии, «зелёный», всех трёх проверках ok и хеше `db/init` (сверку хеша с манифестом релиза делают ворота). allowed_signers — обычный файл,
не ссылка, на запись только владельцу; строку для него печатает `zelenyj.py klyuch` под `remlab-test` (создаёт ключ, если его нет; открытый ключ — не секрет).
**Слабое место:** рабочие сессии ходят на стенд как `remlab-test` (`ssh remlab-test@localhost`) и ключ им доступен — настоящая изоляция подписи требует,
чтобы подписывал пользователь, которым рабочие войти не могут (Г4, проверка 8 — после Б3).

## Автопроверки Г1 — `g1_proverki.py` (после трёх проверок А7, до подписи)
Зовёт `test_env_update.py`, только если три проверки А7 зелёные. Подпись «тест зелёный» — только если зелёные все семь (ворота требуют те же семь,
`zelenyj.OBYAZATELNYE`). Г1 красный — стенд остаётся на новой версии (сайт работает), подписи нет, строка «Тест красный (Г1)»; отката нет, иначе петля раз в 5 мин.
- `g1_ustanovka` (Я7, 24.12) — файлы стенда в `/opt/remlab-test/` (`FAJLY_USTANOVKI`: код `infra/test-env`, исключения, compose, конфиг браузера,
  `apply-db-init.sh`) = те же файлы этой версии в распаковке выпуска, по sha256. Выпуск app их не ставит (ставит директор листом) — разошлись:
  красный «файлы Г1 в /opt не от этой версии: …», а не проверка старым кодом. Файла нет в выпуске (старый выпуск) — пропуск. Руками, без sudo:
  `python3 -I /opt/remlab-test/infra/test-env/g1_proverki.py ustanovka <выпуск> [/opt/remlab-test]` (код 0 — совпало).
  Ставит лист `stend-g1-ustanovka.sh proba|ustanovit` (sudo, директор; копия — `~/remlab-logs/T-20261222-z101-stend/sudo-g1-ustanovka.sh`): набор — только `FAJLY_USTANOVKI` выпуска, своего списка в листе нет (25.12: зашитый список из 13 устарел, compose в /opt остался старым, app без `TRIAL_OWN_KEY`/`PARTNER_API`). proba: код 0 — совпало, 3 — есть что ставить.
- `g1_env` — имена env app стенда (`stend.sh env-app` = `docker inspect .Config.Env` — тот же способ, что у снимка прода; в памяти) ↔ снимок имён прода `state/g1/prod-env.json` (не старше 30 дн. по полю `at` снимка, не по времени файла — Я6а). Значения
  сравниваются только у флагов (0/1/true/false/on/off/yes/no) с несекретным именем или с именем из `flag_otkrytye` исключений (Я6б: `ENABLE_TOKEN_AUTH` и т. п.); остальное — только имя. Разрешённые расхождения — `g1-isklyucheniya.json` РЯДОМ с установленным `g1_proverki.py` (Я1: список из выпуска под проверкой не читается — кандидат не оправдает сам себя; менять — коммитом и переустановкой). Временный допуск — ключ `vremennye` (список, точные имена, причина, даты `s` и `do`, окно ≤ 7 дней): пока прод без выкладки Taucloud, 4 имени `TAUCLOUD_*` допущены «только на стенде» до `do`; после — красный «срок временного исключения вышел», пока допуск не снят или не продлён новым коммитом.
  Снимок прода (кладёт директор): `ssh <прод> 'docker inspect -f "{{range .Config.Env}}{{println .}}{{end}}" remlab-app | python3 -I <код>/g1_proverki.py imena'`.
- `g1_shema` — временная база `remlab_g1_sverka` в postgres стенда ← `db/init` выпуска; таблицы, колонки, типы (`format_type`: `vector(1536)`, enum по имени), NULL, умолчания, индексы, ограничения (`pg_get_constraintdef`), последовательности, значения enum ↔ база стенда (Я5); временная — удаляется.
- `g1_brauzer` — `playwright.stend.config.ts` по адресу стенда: `e2e/stend/*.stend.ts` (страницы `/ /try /demo/ /privacy` на ПК и 375×667: код < 400, без ошибок
  страницы, без запросов на чужие хосты — кроме счётчика Метрики `mc.yandex.ru|com` там, где он есть по продукту (вне `noMetrikaPath`,
  `lib/metrika.ts`: из набора — `/privacy`), без прокрутки вбок) + `e2e/stend/zakryto.pk.ts` на ПК; полный вывод последнего прогона (ключ — `***`) —
  `state/g1/brauzer.txt`; ≤ 10 мин; зелёный — только код 0, прошло ≥ `BRAUZER_MIN` (15, число в установленной копии) и ни одного skipped/flaky/failed/did not run (Я2). Кука `rt_k` — через окружение, в итоге маскируется.
  Я3: конфиг браузера и `tools/apply-db-init.sh` — из УСТАНОВЛЕННОЙ копии (`/opt/remlab-test/`), в выпуск кладётся копия `playwright.g1.config.ts`; из выпуска — только `db/init` и спеки `e2e/`. Спеки выпуска (TS = код) исполняются под `remlab-test`, у которого и ключ подписи `podpis/`: отдельный пользователь для браузера — шаг владельцу (sudo), пока не сделан. `node_modules` выпуска — только ссылка на `G1_NODE_MODULES` (чужая ссылка заменяется, папка — отказ).
  Нужно в `stend.env`: `G1_NODE_MODULES=<абсолютный путь к node_modules с @playwright/test>` (браузеры — `PLAYWRIGHT_BROWSERS_PATH`), читаемые `remlab-test`.
Нет снимка, исключений, Playwright — «не проверено» = красный: непроверенное не подписываем.
Я4: красный только по Г1 выпуск остаётся применённым и сам больше не берётся — после настройки: `test_env_update.py --povtor-g1` (А7 + Г1 на той же распаковке, подпись при зелёном; app и база не трогаются; код 0 — зелёный).

## Проверка /try (Z101) — `try_zelenyj.py`
Кандидат-снимок /try сначала включается на стенде (указатель `stend/voronka/ZHIVOY`, копия в `stend/voronka/versii-kandidat/`). Потом под `remlab-test`:
`try_zelenyj.py proverit --sha <sha256 SHA256SUMS кандидата> --menyayu <файлы, отличные от живого> [--prompt-sha …] [--prezhnij <sha живого>] [--menyaetsya <листы>]`.
По порядку, первое красное — стоп, записи нет:
1. **Воркер — тот, что пойдёт в бой:** `/opt/remlab-stend-worker/current` — ссылка root на `<40 hex>`, папка не пишется другим; служба `remlab-stend-worker`
   работает, запускает `current/tools/floorplan/worker.py` и запущена после смены ссылки (`--sha-vorkera` — потребовать конкретный).
2. **Закрытый контур:** служба под `remlab-stend-worker`, `IPAddressDeny` закрывает всё, `IPAddressAllow` — только адрес стенда и 127.0.0.0/8.
3. **Снимок:** указатель стенда на `--sha`; служба видит копию из `versii-kandidat/` по пути указателя (`BindReadOnlyPaths`); копия сверена с SHA256SUMS целиком.
4. **Набор** `stend/try-etalon/` (`ETALON.json` + листы, ≤ 8 и один контроль; собирает `try_zelenyj.py etalon` на pakardev из записей ответов и итогов прод-заданий):
   каждый лист — через `/api/trial` стенда, как браузер с личной ссылкой; каждый должен закончиться «готово» на кандидате (`result.etazhi.snapshot.sha256` = `--sha`)
   с 0 долл.; план (комнаты, площади, стены, проёмы) — как у прежнего снимка (`state/try-itogi/<прежний>.json`, первый раз — итоги прода из набора), кроме
   заявленных `--menyaetsya`. Контроль (лист без записи) — честный отказ `pipeline_error` до чтения (`queued`/`raster`). Загрузок ≤ 9 (лимит сайта 10 в час).
5. В конце — тот же воркер (PID, время запуска) и тот же указатель. Зелёное → `state/try-itogi/<sha>.json` (основа следующей сверки) и запись
   `state/try-zelenyj/<sha>.json(.sig)` ключом стенда (пространство `remlab-test-try-zelenyj`); `--bez-podpisi` — прогнать без записи. Отчёт каждого прогона —
   `state/try-proverka/`. Кука стенда и ключи правки заданий не печатаются и на диск не пишутся.
Оговорка плана (v3.5 п. 2.6): правку самого промпта или модели чтения записи не проверяют — у такого кандидата записей нет, набор красный.

## Подготовка (делает директор, sudo; в репозитории этого нет)
1. Диск `/dev/sdc`: раздел, `mkfs.ext4 -L test-sreda`, `chattr +i /mnt/test-sreda` на пустом каталоге до монтирования, fstab `UUID=… /mnt/test-sreda ext4 defaults,nofail,noatime 0 2`.
2. Пользователь `remlab-test` (home `/mnt/test-sreda/home`), `loginctl enable-linger remlab-test`, `apt install uidmap slirp4netns`, subuid/subgid.
3. Каталоги на диске: `home run tmp cache docker stend` (владелец `remlab-test`, `run` — 700). Скопировать `infra/test-env/` в `/opt/remlab-test/infra/test-env/`, `tools/apply-db-init.sh` в `/opt/remlab-test/tools/` и `playwright.stend.config.ts` в `/opt/remlab-test/` (root, не писать другим; Я3).
4. Юниты из этой папки — в `/etc/systemd/system/`, `remlab-test-slice.conf` — в `/etc/systemd/system/user-1001.slice.d/10-remlab-test.conf` (uid `remlab-test` = 1001; другой uid — поправить и его, и шину в юните), `systemctl enable --now remlab-test-docker.service`, потом `remlab-test-update.timer`, `remlab-test-stop.timer`, `remlab-test-start.timer` (парный к stop: без него стенд после 01:05 лежит до ручного запуска) и `remlab-test-cert.timer`.
   Сторож срока всех сертификатов (прод, новый прод, тест) — `tools/ops/srok_sertifikatov.py`, пользовательский таймер директора `infra/server/direktor/remlab-srok-sertifikatov.timer` (< 14 дн. → строка директору).
5. Под `remlab-test`: `dockerd-rootless-setuptool.sh install` не нужен (демон ведёт системный юнит); `gen-cert.sh /mnt/test-sreda/stend/certs` (создаёт УЦ; `certs/ca.pem` — владельцу поставить в доверенные один раз); `stend.env` (600) — `REMLAB_IMAGE`, `APP_VERSION`, `POSTGRES_PASSWORD`, `TEST_ACCESS_TOKEN`, `TEST_ACCESS_EXPIRES`, `TRIAL_WORKER_TOKENS=dev-stend=<sha256 токена воркера>`; `test_env_update.py --novaya-ssylka` выпускает ссылку.
6. ufw: порт 8443 только с компьютера владельца (LAN 192.168.0.10; адрес стенда — 192.168.0.44, владелец TG 4690). Воркер /try стенда — служба на pakardev с `IPAddressDeny=any` (v3.5 п. 2.3).
7. Заглушки пяти ручек кадров — один раз снять с готового публичного тура в `/mnt/test-sreda/stend/stubs/<МЕТОД>/<путь>.json`. Нет записи → 404.

## Сеть
Контейнеры живут только в `internal` (`internal: true`). Caddy дополнительно стоит в `front` ради публикации порта на двух адресах; сеть `front` без маскарада.
Демону выход нужен только для скачивания образов по digest. **Проверка на живом стенде обязательна:** `egress-check.sh` (наружу не выходит ни один контейнер) и счётчики `nft`/`ss` (v3.5 п. 2.7).
Если Docker этой версии не публикует порт из `front` без маскарада — править сеть, но не открывать `internal`.

## Что не сделано здесь (по границам задачи)
Мультиархитектурный образ в `ci.yml` (А2) — сделан: jobs `image` (arm64) + `image-amd64` + `image-manifest` (общий тег = SHA), сторож `test_ci_image_multiarch.py`. Автопроверки Г1 — `g1_proverki.py` (ветка z101-g1-proverki); ворота и бот — `infra/vorota/` (Г2). Сторож «стенд без диска».
Проверки, которым нужен живой стенд (А10: пробная выкладка и откат, `egress-check.sh`, репетиция «нет чужих хостов»), запускаются после подготовки диска.
