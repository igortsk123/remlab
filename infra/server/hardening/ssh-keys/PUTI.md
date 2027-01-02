# Z101 · Б3 — опись путей ssh на прод (из кода)

Прод — Hetzner exit-fi `89.167.127.0`; sshd слушает 22 и 22222 (только root по ключам, четыре строки `authorized_keys`, три ключа). Опись собрана
чтением кода (`git grep 89.167.127.0`), на сервер не ходили, ключей не создавали и не открывали. **Сверка с кодом — тест `test_ssh_keys.py`:** любой файл
репо с адресом прода, которого нет в таблицах ниже, роняет проверку (новый путь ssh попадает в опись сразу).

Ключи на сервере (по отпечаткам из журнала sshd, 21.12): `v4KZ…C9gU` — **pakardev** (бэкап, туннель, проверки, публикации, ручные входы; ~8700 входов в сутки);
`SWRW…17qM` — **remlab-ci-deploy** (раннеры GitHub; ~320 в сутки); `tLhq…ibwc` — **amnezia-panel@212.147.243.40** (панель VPN, ~96 в сутки; не наш, не трогать).
Из этого видно главное: **один ключ pakardev обслуживает все пути, кроме CI**, поэтому разводить надо по путям (шаблон — `authorized_keys.template`).

Колонка «ключ хоста» — как скрипт проверяет, что на том конце именно наш сервер. Закреплённый файл — `known_hosts` в этой папке (отпечатки в README).


`ssh`, `scp`, `rsync --delete` (db/init), удалённые скрипты `deploy-remote.sh`, `cleanup.sh`, `docker login/logout`, smoke и откат. Нужен целиком — `command=` не ставим.

Ключ: секрет `DEPLOY_SSH_KEY` (ключ `remlab-ci-deploy`, пишется в `~/.ssh/id_ed25519` раннера).

| файл | порт | ключ хоста |
|---|---|---|
| `.github/workflows/deploy.yml` | 22 | ⚠ `ssh-keyscan` (слепое доверие) — заменить, см. README § 3 |

### Б. Бэкап-pull (pakardev → прод, порт 22222)

Только `rsync` (`--list-only` и забор) под пользователем `remlab-backup` (не системный `backup` Debian — его не трогаем); на сервере ключ с `rrsync -ro /opt/remlab/backups`. Удалённых команд нет.

Ключ: сегодня в кроне (`15 4 * * *`) `SSH_KEY` НЕ задан — берётся ключ по умолчанию pakardev; после Б3 — `SSH_KEY=~/.ssh/remlab-backup-pull` (файл уже лежит на pakardev) + `IdentitiesOnly`.

| файл | порт | ключ хоста |
|---|---|---|
| `tools/ops/backup-pull.sh` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |

### В. Туннель рендера 8601 и его проверка

Юнит держит `-R 172.18.0.1:8601:127.0.0.1:8600` под root; `dev-checks.sh` раз в проверку ходит `ssh … root@… 'curl …/health; docker logs …'` — остаётся root-ключом (команда нужна).

Ключ: ключ по умолчанию pakardev (`id_ed25519`); юнит туннеля без агента (`UnsetEnvironment=SSH_AUTH_SOCK`).

| файл | порт | ключ хоста |
|---|---|---|
| `tools/ops/dev-checks.sh` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/systemd/remlab-render-tunnel.service` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/systemd/remlab-render.service` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |

### Г. Публикация страниц /test и /demo (pakardev → `/opt/remlab/test/…`, root)

`ssh mkdir/tar/mv/rm`, `scp`, `rsync` — смесь; под `rrsync` не встанет без переписывания. Переводить на пользователя `publish` после единой точки входа (ворота Г2).

Ключ: ключ по умолчанию pakardev (`id_ed25519`, `~/.ssh/config`: `Host 89.167.127.0 → User root`).

| файл | порт | ключ хоста |
|---|---|---|
| `tools/assets/publish_rt.sh` | 22222 | **закреплён файлом репо** (`yes`) |
| `tools/book-build.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/etazhi-stranica/sotnya-try/obnovlyalka.py` | 22222 | known_hosts pakardev (`yes`) |
| `tools/ops/bench-refs.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/ops/cams-compare.mjs` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/ops/compare_paint_page.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/ops/demo-warm.mjs` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/ops/demo_modeli_page.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/ops/style-guides-page.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/publish-test-dir.sh` | 22222 | known_hosts pakardev (`yes`) |
| `tools/scout/canon_gallery.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/cutout_check_sync.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/flat215_page.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/hub_page.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/layout10_page.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/mesh_audit_posters.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/mesh_audit_publish.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/mesh_audit_sync.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/mesh_quarantine.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/nightly_exam.sh` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/orient_review.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/pipeline_map.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/priors_extract.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/publish_demo.sh` | 22222 | **закреплён файлом репо** (`yes`) |
| `tools/scout/refresh_daily.sh` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/rug_kids.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/rules_page.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/set_changes_page.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/sets_preview_page.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/template_coverage.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/templates_page.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |

### Д. Выкладка и служебное с pakardev (root)

`deploy.sh` (образ → прод), `deploy-watchdog.sh`, отметка рекламы `otmetka.py`, `publish-test.sh`. Ходят по root-ключу pakardev.

Ключ: ключ по умолчанию pakardev (`id_ed25519`, `~/.ssh/config`: `Host 89.167.127.0 → User root`).

| файл | порт | ключ хоста |
|---|---|---|
| `deploy.sh` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `infra/server/ads-watchdog/deploy-watchdog.sh` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/direktor/ad2/otmetka.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/publish-test.sh` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/ops/bot-vhoda-na-prod.sh` | 22 | known_hosts pakardev (`BatchMode`, без `ask`); лист директора proba/vypolnit/otkat: правит `.env` прода и вебхук бота входа (Z177-q69), по умолчанию proba ничего не меняет |
| `tools/ops/prod_disk_storozh.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`); только чтение: `df` по ssh, сторож диска сайта 85/90/95 % (Z172-n16) |

### Е. Меши и рендер: приёмник мешей, пул Salad, рендер-GPU (pakardev → прод, порт 22222, root)

Чтение/запись в `/opt/remlab/test/mesh-*`, сердцебиение и контроллер рендера, чистка приёмника. Ключ тот же, что у публикации.

Ключ: ключ по умолчанию pakardev (`id_ed25519`, `~/.ssh/config`: `Host 89.167.127.0 → User root`).

| файл | порт | ключ хоста |
|---|---|---|
| `tools/scout/kit_fixtures.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/mesh_publish.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/priced_vs_3d.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/render_gpu/bench_run.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/render_gpu/render_machine.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/room_bindings.py` | 22 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/batch_show.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/drain.sh` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/exposure_run.sh` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/exposure_run2.sh` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/heartbeat.sh` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/kit_driver.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/prune_shapes.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/receiver_purge.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/recolor_rollback.sh` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/scout/salad/recolor_window.py` | 22222 | known_hosts pakardev (`ask` + `BatchMode`) |
| `tools/ops/stend_lab_modeli.py` | 22222 | только чтение: `ssh -p 22222 -o BatchMode=yes` с фиксированным набором команд (psql read-only, du, find, cat, tar -cf -) — копия моделей /lab с прода на стенд (Z177-q10); от SUDO_USER листа sudo; строка добавлена c1 механически 30.12 (a10: сверь описание) |
| `tools/ops/stend_lab_dannye.py` | 22222 | только чтение: `ssh -p 22222 -o BatchMode=yes`, белый список (psql read-only с явными колонками по sku активной партии, du, tar -cf - -T - по списку имён постеров) — данные /lab для стенда (Z177-n88л); от SUDO_USER листа sudo; использует ssh-код stend_lab_modeli.py

### Ж. Не ssh: чтение по https и адрес прода как данные (Z101 Д5; T-20261223-taucloud)

Живая сверка нового `Caddyfile` с таблицей `caddy/rem-lab-matrix.json`: `rem-lab-matrix-check.py` шлёт обычные запросы по https на адрес стенда или прода
(`--bez-post` — без POST, прод не меняется), ничего не пишет и не заходит по ssh. Ключей нет. Там же — `taucloud.py` (перенос DNS и включение входа через Taucloud): адрес прода в нём только как значение записи DNS/origin, прод он не открывает. Стенд `rem_lab_stand.py` (Caddy в Docker + заглушки на 127.0.0.1) адреса прода в коде не содержит и в опись не входит.

| файл | порт | ключ хоста |
|---|---|---|
| `tools/ops/rem-lab-matrix-check.py` | 443 (https, не ssh) | не ssh: проверка сертификата только флагом по умолчанию; `--tls-bez-proverki` — лишь для адреса без имени (по IP), только чтение |
| `tools/ops/taucloud.py` | — (на прод не ходит) | не ходит на прод вовсе: адрес `89.167.127.0` — ДАННЫЕ (A-запись и origin для входа Taucloud), которые скрипт шлёт в API Taucloud (https `www.taucloud.ru`, ключ из файла на pakardev); ни ssh, ни соединений с нашим сервером |
| `infra/vorota/ustanovka_hetzner.py` | — (сам на прод не ходит) | не ходит: только `--proba`, который ПЕЧАТАЕТ команды установки ворот выкладки (шаги 4–10: `ssh root@89.167.127.0 …`, `scp`) для ручного запуска владельцем/директором с pakardev и проверяет входные файлы локально; адрес — данные для печати. Печатаемые команды — обычный `ssh` без своих флагов: ключ и проверка ключа хоста — из `~/.ssh/config` и `known_hosts` pakardev (как группа Д); **при переводе группы Д на ключ `remlab-ops` перевести и эти команды** |

## Не прод-сервер (в опись не входят, но для полноты)

- `tools/direktor/bin/push-direktora.sh` — `git push` в GitHub ключом `~/.ssh/remlab_deploy_ed25519` (ключ репозитория, не сервера).
- `tools/scout/clore/*`, `tools/scout/salad/ssh_run.py`, `tools/scout/render_gpu/clore_render.py` — арендованные машины (Clore/Salad): у каждой аренды свой адрес и ключ хоста,
  `accept-new` / `known_hosts` на заказ там по делу (другой хост при каждой аренде).
- Панель VPN (`amnezia-panel@212.147.243.40`) ходит на прод своим ключом — не наш код и не наш ключ.

## Ключи на pakardev (имена файлов в `~/.ssh`, содержимое не читали)

`id_ed25519` (по умолчанию, обслуживает все пути «В–Е»), `remlab-backup-pull`, `remlab-tunnel`, `remlab-publish`, `remlab-ops`, `remlab-director`, `remlab_ci_deploy`
(копия CI-ключа), `remlab_deploy_ed25519` (GitHub), `id_rsa_2`, ключи Clore/Salad/leaf. Стоят ли заготовки (`remlab-backup-pull`, `remlab-tunnel`, `remlab-publish`,
`remlab-ops`, `remlab-director`) на сервере в `authorized_keys` — неизвестно: отпечатки сверяет директор (`ssh-keygen -lf ~/.ssh/<имя>.pub` на pakardev против строк
на сервере); кто какой путь обслуживает — README § «Что куда».
