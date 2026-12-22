#!/bin/bash
# Одноразовый раннер GitHub на spot-машине Azure (Z117): одна задача — машина сдаётся. Вызывает systemd (ci-runner.service):
#   podgotovka (root)   — JIT-настройку раннера (одноразовую, её кладёт контроллер в userData машины при создании) — в файл для runner;
#                         метка «задание взято»: после перезагрузки машина второй раз не берёт, а сдаётся.
#   zapusk (runner)     — run.sh --jitconfig: раннер одноразовый, GitHub отдаёт ему ровно одну задачу, после неё раннер выходит сам.
#   sdatsya (root)      — раннер вышел по любой причине (задача кончилась, сторож снял, простой, сбой подготовки) → журнал и выключение;
#                         контроллер видит выключенную машину (или пропавший раннер) и удаляет её вместе с диском.
# Ключей на машине нет: только JIT-настройка этого раннера и GITHUB_TOKEN самой задачи.
set -euo pipefail
M=${CI_RUNNER_METKI:-/var/lib/ci-runner}       # переменные — только для теста test_ci_runner_signaly.py
JIT=${CI_RUNNER_JIT:-/run/ci-runner/jit}
R=${CI_RUNNER_DIR:-/opt/actions-runner}
USERDATA="http://169.254.169.254/metadata/instance/compute/userData?api-version=2021-01-01&format=text"

case "${1:-}" in
podgotovka)
  if [ -e "$M/vzyato" ]; then
    echo "ci-runner: задание уже бралось ($(cat "$M/vzyato")) — второе не беру, машина сдаётся"
    exit 1
  fi
  mkdir -p "$M"
  date -u +%FT%TZ > "$M/vzyato"
  install -d -m 700 -o runner -g runner /run/ci-runner
  if ! tekst=$(curl -sf -m 20 --retry 5 --retry-delay 2 --noproxy '*' -H Metadata:true "$USERDATA" | base64 -d); then
    echo "ci-runner: userData машины не прочитан — JIT-настройки нет"
    exit 1
  fi
  if [ -z "$tekst" ]; then
    echo "ci-runner: userData пуст — контроллер не положил JIT-настройку"
    exit 1
  fi
  (umask 077 && printf '%s' "$tekst" > "$JIT")
  chown runner:runner "$JIT"
  ;;
zapusk)
  cfg=$(cat "$JIT")
  rm -f "$JIT"
  cd "$R"
  # Без этой переменной run.sh (2.339.1) сигнал НЕ ловит: ждёт run-helper.sh на переднем плане, а systemd (KillMode=mixed) шлёт SIGINT
  # только ему — Runner.Listener сигнала не видит, через TimeoutStopSec всех убивает SIGKILL, и GitHub узнаёт о потере задачи лишь по
  # обрыву связи (минуты). С ней run.sh пересылает INT/TERM всей группе раннера (kill -INT -PID): раннер снимает задачу и выходит сам.
  export RUNNER_MANUALLY_TRAP_SIG=1
  exec ./run.sh --jitconfig "$cfg"
  ;;
sdatsya)
  prichina=$(cat "$M/uhodit.json" 2>/dev/null || echo "задача закончена или раннер вышел сам")
  echo "ci-runner: раннер вышел (служба: ${SERVICE_RESULT:-?}, код: ${EXIT_STATUS:-?}); причина: $prichina"
  if [ -e "$M/ne-vyklyuchat" ]; then
    echo "ci-runner: есть $M/ne-vyklyuchat — машину не выключаю (отладка)"
    exit 0
  fi
  systemctl poweroff --no-block
  ;;
*)
  echo "ci-runner.sh podgotovka | zapusk | sdatsya" >&2
  exit 2
  ;;
esac
