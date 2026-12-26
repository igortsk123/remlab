# Свои раннеры GitHub на spot-машинах Azure — `infra/ci-runner/` (Z117)

Зачем: проверки GitHub после закрытия репозитория — на своих машинах Azure spot (решение владельца 22.12, план r3
`~/remlab-logs/T-20261222-ci-svoi-rannery/plan.md`, § 5, 6а). Здесь — только код машины и правила перезапуска; Azure-ресурсов, ключей и трат нет.
Создание и удаление машин, токен GitHub, потолок денег — контроллер Z113. `ci.yml` (переключение `runs-on`) — отдельно, r3.

**Файлы**

- `ustanovka.sh` — ставит на Ubuntu 24.04 x64: Docker, клиент postgres, `gh` (CLI GitHub: его зовут job `changes` и отмена лишних прогонов), git, python3-venv, системные пакеты Chromium для e2e (список
  `playwright install-deps` версии из `package.json`), гасит автообновления apt (их замок ронял бы install-deps), раннер GitHub (версия и sha256 закреплены),
  пользователя `runner` (в группе docker, **без sudo** — решение 26.12; Chromium-пакеты уже стоят, `install-deps` в job не нужен), кэш
  инструментов `/opt/hostedtoolcache` с Python 3.12 и Node 20 (`kesh_instrumentov.py`), образ `mirror.gcr.io/pgvector/pgvector:pg17` для
  `services: postgres` (предзагружен), допустимые метки в `/etc/ci-runner/metki`, две службы.
- `kesh_instrumentov.py` — кладёт в кэш инструментов те же сборки, что `actions/setup-python` и `actions/setup-node` (манифесты
  `actions/python-versions`, `actions/node-versions`; версия — самая свежая стабильная с началом «3.12» / «20»). Каждый архив сверяется с sha256, которую GitHub
  опубликовал у файла релиза (API `releases/tags/<тег>` → `assets[].digest`; адрес — только релизы этих двух репозиториев); не совпала или не опубликована — образ не собирается.
- `obraz-inventar.txt` — снимок «что нужно job'ам» из `ci.yml` (22.12); тест сверяет с ним и с текущим `ci.yml` список пакетов `ustanovka.sh`.
- `ci-runner.sh` + `ci-runner.service` — одноразовый раннер: JIT-настройка из userData машины → `run.sh --jitconfig` → одна задача →
  раннер выходит → машина выключается. После перезагрузки второе задание не берёт (метка `/var/lib/ci-runner/vzyato`).
- `storozh_vytesneniya.py` + `ci-runner-storozh.service` — сторож: раз в секунду Azure Scheduled Events. `Preempt`/`Terminate`/`Reboot`/
  `Redeploy` этой машины → задаче даём работать до `NotBefore − 15 с`, затем раннер снят (задача упала — контроллер перезапускает);
  задачи нет → снят сразу. `SpotRebalanceRecommendation` без задачи → машина сдаётся. 10 минут без задачи → машина сдаётся.
  Причина — `/var/lib/ci-runner/uhodit.json` и `journalctl -u ci-runner-storozh`.
- `perezapusk.py` — правила контроллера: какие задачи потеряны из-за вытеснения, на spot или обычную машину их перезапускать
  (второе вытеснение подряд → обычная; больше 3 за час по парку → все на обычные).
- `cloud-init.yaml` — собран `sobrat_cloud_init.py` из файлов выше (руками не править; тест сверяет).
- Тесты: `tools/ops/tests/test_ci_runner_azure.py` (разбор ответа Scheduled Events на примерах из документации Microsoft, решения сторожа,
  простой, перезапуск, свежесть cloud-init, `bash -n`); `tools/ops/tests/test_ci_runner_signaly.py` — остановка как у systemd
  (`KillMode=mixed`: SIGINT/SIGTERM только главному процессу) на настоящих `run.sh` и `run-helper.sh.template` выпуска
  (`tools/ops/tests/fixtures/actions-runner-<версия>/`) с подставным `Runner.Listener`: сигнал доходит до раннера только с
  `RUNNER_MANUALLY_TRAP_SIG=1` — его ставит `ci-runner.sh zapusk`.

**Что ждёт от контроллера (договор)**

1. Под задачу из очереди — JIT-настройка: `POST /repos/{owner}/{repo}/actions/runners/generate-jitconfig`
   (`name` = имя машины, `runner_group_id` = 1, `labels` = метка `runs-on` задачи) → `encoded_jit_config` кладётся в **userData** машины.
2. Машина: образ из `ustanovka.sh` (или чистая Ubuntu 24.04 + `cloud-init.yaml` как custom data), `--priority Spot`,
   `--eviction-policy Delete`, без управляемой идентичности, временный диск ОС, своя сеть без входящих.
3. Машина в состоянии «остановлена» (раннер отработал или сдался) — **удалить** (остановленная, но не освобождённая машина Azure
   продолжает стоить денег); раннер, которого GitHub не видит дольше 15 минут, — удалить машину тоже.
4. Задача кончилась `failure` на раннере ушедшей машины (`perezapusk.poteryannye`) → перезапуск **только её**:
   `POST /repos/{owner}/{repo}/actions/jobs/{job_id}/rerun` (`perezapusk.puti_perezapuska`, `gh run rerun --job <id>`), не `--failed` —
   тот повторит и настоящие красные задачи. Тип новой машины — `perezapusk.tip_mashiny`, метка `runs-on` та же.
   GitHub, насколько известно, повторяет задачу только после конца всего запуска — проверить на пробе; если так, `main` — на обычных.
5. Размер машины — под одну задачу (4 vCPU, D4s_v5): машина берёт одну задачу и сдаётся. Чтобы задача не ждала загрузки (1,5–2 мин),
   контроллер держит 1–3 машины с готовым JIT-раннером заранее (без задачи машина сдаётся сама через 10 мин). Диск ОС — от 64 ГиБ.
6. Живёт машина не больше часа (`RuntimeMaxSec=1h` в `ci-runner.service`, тест сверяет с `timeout-minutes` в `ci.yml`).

**Проверка без Azure:** `python -m pytest tools/ops/tests/test_ci_runner_azure.py` (папку `tools/ops/tests` CI берёт сам).
**Проба в Azure** (после ключа и квот, план § 6а): `az vm simulate-eviction` → в журнале сторожа `Preempt` и «снимаю раннер» до `NotBefore`.
**Версия раннера:** GitHub перестаёт давать задачи раннеру, отставшему от свежего выпуска больше чем на 30 дней, — образ пересобирать
раз в месяц (поднять `VERSIYA` и `SHA256` в `ustanovka.sh` с релиза `actions/runner` и положить `run.sh`, `run-helper.sh.template`
этого выпуска в `tools/ops/tests/fixtures/actions-runner-<версия>/` — тест сверяет версию и прогоняет остановку на них).

## Границы: свои раннеры — только для push в main

Репозиторий открытый: чужой запрос на слияние (`pull_request`, форк) не должен запускать код на нашей машине. Поэтому в `ci.yml` каждая переменная
`RUNNER_*` стоит под условием `contains(fromJSON('["push","workflow_dispatch"]'), github.event_name) && fromJSON(vars.RUNNER_X …) || '<раннер GitHub>'`:
на `pull_request` job всегда идёт на раннере GitHub, даже если переменная задана; `ci.yml` по `push` — только в `main`. Нового `self-hosted` в
workflow с `pull_request`/`pull_request_target` быть не может — `tools/ops/tests/test_ci_runner_obraz.py` (а) падает. Без переменных поведение прежнее.

## Токен и метки

- Токена GitHub и JIT-настройки в скриптах нет и быть не должно (тест (б) ищет значения). JIT-настройку создаёт контроллер (`generate-jitconfig`)
  и кладёт в userData машины; ключ владельца (fine-grained токен, `~/.config/remlab-ci/github-runners.token`) — только у контроллера на pakardev.
- Метки: `self-hosted`, `linux`, `x64` + `azure-spot` (spot-машина) или `azure-regular` (обычная, для `main`). Их задаёт контроллер при `generate-jitconfig`;
  в `runs-on` переменной — `["self-hosted","azure-spot"]` (или `…"azure-regular"]`). Допустимый набор — `METKI` в `ustanovka.sh`, тест сверяет.

## Сборка образа в Azure Compute Gallery (описание; командами управляет директор, рабочий их не запускает)

Образ — «золотая» машина, настроенная `ustanovka.sh`, снятая в Compute Gallery; новые машины парка берутся из версии образа (холодный старт без установки,
без скачивания Python/Node/postgres). Названия групп, галереи и подписки — из Z113 (группа `RemLab-CI`); параметры команд сверить по Microsoft Learn («Create an image version»).

1. Временная машина: Ubuntu 24.04 x64 (`Canonical:ubuntu-24_04-lts:server`), D4s_v5, диск ОС 64 ГиБ, без управляемой идентичности, группа `RemLab-CI`.
2. Положить на неё `infra/ci-runner/*` в `/usr/local/lib/ci-runner/` (или custom data = `cloud-init.yaml`, он делает то же) и запустить
   `bash /usr/local/lib/ci-runner/ustanovka.sh` от root (10–15 минут: раннер, Docker, Python 3.12, Node 20, образ pgvector).
3. Проверить на машине: `id runner` (нет в группе `sudo`), `sudo -l -U runner` («not allowed»), `ls /opt/hostedtoolcache/Python /opt/hostedtoolcache/node`,
   `docker image ls mirror.gcr.io/pgvector/pgvector`, `cat /etc/ci-runner/metki`, `systemctl is-enabled ci-runner ci-runner-storozh`.
4. **Перед снимком машину не перезагружать** и убедиться, что `/var/lib/ci-runner/` пуст: службы раннера включены и при загрузке «берут задание» — метка `vzyato`
   попала бы в образ, и каждая машина из него сдавалась бы со словами «задание уже бралось». Если перезагружали — удалить `/var/lib/ci-runner/vzyato`.
5. Обобщить и снять: `waagent -deprovision+user -force` → `az vm deallocate` → `az vm generalize` → (один раз) `az sig image-definition create`
   (Linux, Generalized, V2, `remlab-ci-runner`) → `az sig image-version create` с версией вида `2026.12.1` и регионом `uksouth`.
   Временную машину удалить. Хранение образа — около 2–5 долл./мес.
6. Контроллеру — id версии образа (или `latest`). Образ обновлять раз в месяц (новый выпуск раннера, п. «Версия раннера») и при смене `PYTHON_V`/`NODE_V`/пакетов.

## Откат

- **Свои раннеры вообще:** удалить переменные репозитория `RUNNER_*` (или поставить `"ubuntu-24.04"`) — все job сразу на GitHub, правка файла не нужна.
- **Плохой образ:** контроллеру указать предыдущую версию галереи; плохую версию исключить из `latest` (`--exclude-from-latest true`) и потом удалить.
- **Машины:** контроллер удаляет все машины группы `RemLab-CI`; остановленная, но не освобождённая машина продолжает стоить денег.
- **Скрипт:** `git revert` коммита, затем `python3 infra/ci-runner/sobrat_cloud_init.py` (тест требует свежий `cloud-init.yaml`).

## Что остаётся до пробы (проверить на первой машине)

- Версия системы под `ubuntu-latest` у GitHub сегодня и дрейф неявных инструментов; лимиты `mirror.gcr.io` и `ghcr.io` с адресов Azure; время холодного старта из галереи.
- `setup-python`/`setup-node` должны брать версию из кэша (в журнале шага: «Found in cache @ /opt/hostedtoolcache/…»); нет — сверить структуру кэша.
- Без sudo шаг «Playwright — системные пакеты» (`install-deps`) падает, а `ci.yml` его терпит: две попытки и `sleep 20` — около 40 с на каждый из 5 e2e job. Если
  подтвердится — условие `if: runner.environment == 'github-hosted'` на этом шаге (правка `ci.yml` — по слову «да» директора).
- Что условие `contains(…)` в `runs-on` даёт ожидаемое: на `push` в `main` job идёт на метку из переменной, на `pull_request` из ветки — на GitHub (проба с тестовым запросом).
- Квоты vCPU, сеть без входящих, ephemeral-диск ОС (план § 6) — вне этого скрипта.
