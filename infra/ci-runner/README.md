# Свои раннеры GitHub на spot-машинах Azure — `infra/ci-runner/` (Z117)

Зачем: проверки GitHub после закрытия репозитория — на своих машинах Azure spot (решение владельца 22.12, план r3
`~/remlab-logs/T-20261222-ci-svoi-rannery/plan.md`, § 5, 6а). Здесь — только код машины и правила перезапуска; Azure-ресурсов, ключей и трат нет.
Создание и удаление машин, токен GitHub, потолок денег — контроллер Z113. `ci.yml` (переключение `runs-on`) — отдельно, r3.

**Файлы**

- `ustanovka.sh` — ставит на Ubuntu 24.04 x64: Docker, клиент postgres, git, python3-venv, системные пакеты Chromium для e2e (список
  `playwright install-deps` версии из `package.json`), гасит автообновления apt (их замок ронял бы install-deps), раннер GitHub (версия и sha256 закреплены),
  пользователя `runner` (docker, sudo без пароля — как у раннеров GitHub; машина одноразовая и без ключей), две службы.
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
