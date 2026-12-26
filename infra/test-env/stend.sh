#!/usr/bin/env bash
# Z101 · план А: управление стендом `remlab-test` (запуск по требованию, А8). Всё — через rootless-Docker стенда, НЕ через Docker pakardev.
#   stend.sh zapusk       поднять стенд (диск → образ по digest → Caddyfile и db-init → compose up)
#   stend.sh stop         остановить (контейнеры; тома и диск остаются)
#   stend.sh status       что запущено и какая версия
#   stend.sh ssylka       личная ссылка владельцу на 30 дней (новая; прежняя перестаёт действовать после перезапуска Caddy)
#   stend.sh env-app      имена и значения env app из конфигурации контейнера (docker inspect .Config.Env — как снимок прода для Г1)
#   stend.sh tomy         проверка томов стенда на файлы не того владельца (то же делает zapusk перед подъёмом; tomy-vladelec.sh)
#   stend.sh sertifikat   сертификат по сроку: проба без замены, при < 20 дн. — замена и перезапуск caddy (таймер remlab-test-cert.timer, А11)
# Окружение стенда — файл `$TEST_ENV_DIR/stend.env` (600, на диске стенда, не в репозитории): REMLAB_IMAGE (…@sha256:…), APP_VERSION, POSTGRES_PASSWORD, TEST_ACCESS_TOKEN, TEST_ACCESS_EXPIRES …
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEST_SREDA="${TEST_SREDA:-/mnt/test-sreda}"
TEST_ENV_DIR="${TEST_ENV_DIR:-$TEST_SREDA/stend}"
export TEST_ENV_DIR
SOCK="${TEST_DOCKER_SOCK:-$TEST_SREDA/run/docker.sock}"
cmd="${1:-status}"

fail() { echo "ОТКАЗ: $*" >&2; exit 1; }

# 1. диск на месте — до любого действия (А5)
"$here/check-mount.sh" "$TEST_SREDA" >/dev/null || fail "диск стенда не смонтирован — ничего не делаю"
# сертификат по сроку (А11; таймер remlab-test-cert.timer раз в сутки): проба → замена только при < 20 дн. Демон для файлов не нужен;
# заменили и Caddy стенда запущен — перезапуск caddy (в тестовом Caddyfile `admin off`, reload нельзя; токен ссылки — из stend.env, остаётся тем же)
if [ "$cmd" = sertifikat ]; then
  rc=0; res=$("$here/gen-cert.sh" --obnovit "$TEST_ENV_DIR/certs") || rc=$?
  [ -z "$res" ] || echo "$res"
  case "$res" in *обновлён*)
    if [ -S "$SOCK" ] && [ -r "$TEST_ENV_DIR/stend.env" ]; then
      case "$SOCK" in /var/run/*|/run/docker.sock|/var/lib/docker*) fail "сокет $SOCK — не стенда";; esac
      export DOCKER_HOST="unix://$SOCK"; unset DOCKER_CONTEXT
      dcs() { docker compose -p remlab-test -f "$here/compose.yml" --env-file "$TEST_ENV_DIR/stend.env" "$@"; }
      if [ -n "$(dcs ps --status running -q caddy)" ]; then dcs restart caddy >/dev/null && echo "caddy стенда перезапущен с новым сертификатом"; fi
    fi;;
  esac
  exit "$rc"
fi
# 2. только свой демон: Docker pakardev (/var/run/docker.sock, /var/lib/docker) стенд не использует никогда
[ -S "$SOCK" ] || fail "нет сокета стенда $SOCK — запущен ли remlab-test-docker.service?"
case "$SOCK" in /var/run/*|/run/docker.sock|/var/lib/docker*) fail "сокет $SOCK — не стенда";; esac
export DOCKER_HOST="unix://$SOCK"
unset DOCKER_CONTEXT
dc() { docker compose -p remlab-test -f "$here/compose.yml" --env-file "$TEST_ENV_DIR/stend.env" "$@"; }

case "$cmd" in
  zapusk)
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    set -a; . "$TEST_ENV_DIR/stend.env"; set +a
    case "${REMLAB_IMAGE:-}" in *@sha256:????????????????????????????????????????????????????????????????) ;; *) fail "REMLAB_IMAGE — только по digest …@sha256:<64 hex> (А2), тег не принимаю";; esac
    case "${REMLAB_IMAGE}" in *remlab-app@sha256:*) ;; *) fail "REMLAB_IMAGE — не образ remlab-app";; esac
    [ -s "$TEST_ENV_DIR/certs/cert.pem" ] || fail "нет сертификата: $here/gen-cert.sh $TEST_ENV_DIR/certs"
    # окно ночных работ (А8): с 01:10 до 05:10 по Лондону стенд не запускаем
    if [ "${TEST_ENV_IGNORE_WINDOW:-}" != 1 ] && python3 "$here/test_env_update.py" --v-okne; then fail "сейчас окно ночных работ 01:10–05:10 по Лондону — стенд не запускаю"; fi
    dc config -q
    # Z130: тома стенда — нет ли файлов не того владельца (root хоста): иначе traces-init падает на chown -R и стенд не встаёт (26.12 05:15)
    "$here/tomy-vladelec.sh" || fail "в томах стенда файлы не того владельца (список и команды chown выше) — стенд не запускаю"
    dc up -d --remove-orphans
    echo "стенд запущен: ${TEST_PUBLIC_URL:-https://192.168.0.44:8443} (версия $APP_VERSION)"
    ;;
  tomy)       # только проверка томов, стенд не трогаем
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    set -a; . "$TEST_ENV_DIR/stend.env"; set +a
    "$here/tomy-vladelec.sh" && echo "тома стенда: файлов не того владельца нет"
    ;;
  stop)
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    dc stop
    ;;
  status)
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    dc ps
    ;;
  rabotaet)   # код 0 — app стенда запущен (для таймера обновления: остановленный стенд он не поднимает)
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    [ -n "$(dc ps --status running -q app)" ]
    ;;
  obnovit)    # пересоздать указанные сервисы по текущему stend.env (без зависимостей), только запущенные
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    shift
    [ $# -gt 0 ] || fail "какие сервисы: app | caddy"
    set -a; . "$TEST_ENV_DIR/stend.env"; set +a
    case "${REMLAB_IMAGE:-}" in *remlab-app@sha256:*) ;; *) fail "REMLAB_IMAGE — только по digest (А2)";; esac
    # caddy — всегда пересоздать: Caddyfile смонтирован файлом, и compose при смене ТОЛЬКО его содержимого контейнер не трогает — правка ворот
    # из выпуска молча не действовала (Z101 23.12: test_env_update перерисовал Caddyfile, caddy работал на старом). admin off — reload нельзя.
    for s in "$@"; do
      case "$s" in caddy) dc up -d --no-deps --force-recreate caddy;; *) dc up -d --no-deps "$s";; esac
    done
    ;;
  zdorove)    # тело /api/health изнутри app (снаружи — за личной ссылкой)
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    dc exec -T app node -e "fetch('http://127.0.0.1:3000/api/health').then(r=>r.text()).then(t=>process.stdout.write(t)).catch(()=>process.exit(1))"
    ;;
  psql)       # psql в базе стенда: SQL со stdin (для apply-db-init.sh)
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    shift
    dc exec -T db psql -U remlab -d remlab "$@"
    ;;
  exec)       # команда внутри контейнера стенда (для egress-check.sh)
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    shift
    dc exec -T "$@"
    ;;
  env-app)    # env app как его задали контейнеру (Config.Env), а не как видит процесс (тот добавляет HOME и т. п.): тот же способ, что у снимка прода (Г1)
    [ -r "$TEST_ENV_DIR/stend.env" ] || fail "нет $TEST_ENV_DIR/stend.env"
    cid="$(dc ps -q app)"
    [ -n "$cid" ] || fail "контейнер app стенда не создан"
    docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$cid"
    ;;
  ssylka)
    set -a; . "$TEST_ENV_DIR/stend.env"; set +a
    [ -n "${TEST_ACCESS_TOKEN:-}" ] || fail "в stend.env нет TEST_ACCESS_TOKEN"
    exp="${TEST_ACCESS_EXPIRES:-0}"
    [ "$exp" -gt "$(date +%s)" ] || fail "срок ссылки вышел — выпустить новую (test_env_update.py --novaya-ssylka)"
    echo "${TEST_PUBLIC_URL:-https://192.168.0.44:8443}/?k=$TEST_ACCESS_TOKEN  (до $(date -d "@$exp" '+%Y-%m-%d %H:%M %Z'))"
    ;;
  *) fail "команды: zapusk | tomy | stop | status | rabotaet | obnovit | zdorove | psql | exec | env-app | ssylka | sertifikat";;
esac
