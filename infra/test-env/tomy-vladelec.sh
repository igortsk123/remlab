#!/usr/bin/env bash
# Z130 (26.12): проверка томов стенда ДО `compose up` — нет ли в них файлов не того владельца.
# Зачем: traces-init делает `chown -R 1001:65533 /data /trial`. Файл, созданный root хоста (например `sudo cp` в том), в rootless-Docker
# не имеет соответствия внутри контейнера, chown на нём падает, traces-init завершается ошибкой, app и весь стенд не поднимаются
# (26.12 05:15: remlab-test-start упал на release.bak-z112, бэкап через sudo cp). Вместо тихого падения — понятный отказ с готовой командой.
#
# Как смотрим: одноразовый контейнер того же образа (ALPINE_IMAGE), тома только на чтение, без сети. Файл, чей владелец или группа не
# отображаются в пользовательское пространство контейнера (root хоста и любой чужой), виден там как 65534 — их и ищем.
# Правильный владелец на хосте — 166536:231068 (uid 1001 / gid 65533 контейнера при подпорядке remlab-test 165536).
#   tomy-vladelec.sh        код 0 — всё в порядке (или том ещё не создан, или проверить не вышло — тогда строка «ПРЕДУПРЕЖДЕНИЕ»); код 1 — есть чужие файлы
# Окружение: DOCKER_HOST (сокет стенда, задаёт stend.sh), ALPINE_IMAGE, TEST_SREDA; для проб: DOCKER_BIN, TEST_TOMA_DIR.
set -uo pipefail

TEST_SREDA="${TEST_SREDA:-/mnt/test-sreda}"
DOCKER="${DOCKER_BIN:-docker}"
IMG="${ALPINE_IMAGE:-alpine:3.20}"
TOMA="${TEST_TOMA_DIR:-$TEST_SREDA/docker/volumes}"
PROJ=remlab-test
MAX=20

plokho=0
# без сокета стенда docker — это Docker pakardev, где томов стенда нет: проверка была бы пустой (stend.sh сокет задаёт всегда)
if [ -z "${DOCKER_BIN:-}" ] && [ -z "${DOCKER_HOST:-}" ]; then
  echo "ПРЕДУПРЕЖДЕНИЕ: DOCKER_HOST не задан — это не демон стенда, проверка томов бессмысленна; запускать через stend.sh tomy" >&2
fi
for vol in remlab-traces remlab-trial; do
  name="${PROJ}_${vol}"
  # тома ещё нет (первый запуск) — проверять нечего; не создаём его сами: compose пометит свой том иначе.
  # Но если каталог тома на диске стенда ЕСТЬ, а docker его не видит — это не «первый запуск», а не тот демон (не сокет стенда): молчать нельзя
  # (приёмка r4, 26.12: запуск мимо stend.sh давал rc=0 без слова).
  if ! "$DOCKER" volume inspect "$name" >/dev/null 2>&1; then
    if [ -d "$TOMA/$name" ]; then
      echo "ПРЕДУПРЕЖДЕНИЕ: том $name есть на диске стенда ($TOMA/$name), но docker его не видит — запущено не с сокетом стенда? (DOCKER_HOST=${DOCKER_HOST:-не задан}) — том НЕ проверен" >&2
    fi
    continue
  fi
  if ! out=$("$DOCKER" run --rm --network none --pull never -v "$name:/t:ro" "$IMG" \
        find /t -xdev \( -user 65534 -o -group 65534 \) -print 2>/dev/null); then
    # find вернул ошибку (например, каталог без доступа) — выведенное всё равно читаем; пустой вывод при ошибке docker — не знаем
    [ -n "$out" ] || { echo "ПРЕДУПРЕЖДЕНИЕ: том $name не удалось проверить (docker run не отработал, образ $IMG на месте?) — продолжаю без проверки" >&2; continue; }
  fi
  [ -n "$out" ] || continue
  n=$(printf '%s\n' "$out" | wc -l)
  echo "ОТКАЗ: в томе $name файлов не того владельца: $n (владелец root хоста или чужой, в контейнере виден как 65534) — traces-init упал бы на chown." >&2
  i=0
  while IFS= read -r p; do
    i=$((i + 1)); [ "$i" -le "$MAX" ] || { echo "  … и ещё $((n - MAX)) (весь список: тот же find внутри тома)" >&2; break; }
    rel="${p#/t}"; host="$TOMA/$name/_data$rel"
    echo "  файл $host владельца root: chown -h 166536:231068 '$host'" >&2
  done <<<"$out"
  plokho=1
done
[ "$plokho" = 0 ] || { echo "Правило: в тома стенда ничего не копировать от root; копию делать вне тома (/mnt/test-sreda/bak) или потом chown -h 166536:231068." >&2; exit 1; }
exit 0
