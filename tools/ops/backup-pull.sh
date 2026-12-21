#!/usr/bin/env bash
# Копия ночного дампа прод-базы ВНЕ сервера (план b2b-09, ADR-0266): DEV забирает свежий дамп
# /opt/remlab/backups/db-*.sql.gz и держит 14 последних в ~/remlab-backups. Сервер умрёт целиком — база
# не потеряна. Проверка: дамп не старше 30 ч, gzip целый, размер не меньше половины прошлого.
# Крон DEV: 15 4 * * *  (дамп на сервере — 03:30 UTC). Сбой — тревога через tools/scout/alert.sh.
#
# Z101 (блокер Astra Б3): ходит ТОЛЬКО через rsync под ограниченным ключом. На сервере ключ стоит в authorized_keys так:
#   restrict,command="rrsync -ro /opt/remlab/backups" ssh-ed25519 AAAA… backup-pull
# `rrsync -ro` пускает один rsync на чтение каталога бэкапов — ни ls, ни stat, ни date, ни scp, ни root-оболочки.
# Поэтому список и свежесть — `rsync --list-only` (имя и время из ответа), забор — `rsync` того же ключа. Удалённых команд нет.
#   SRV       пользователь@сервер (по умолчанию backup@89.167.127.0 — свой пользователь для ключа, НЕ root)
#   SSH_PORT  порт ssh (22222)         SSH_KEY  файл ключа (если нужен)
#   RSYNC_RSH полная команда транспорта вместо ssh (тесты: подмена на локальный rrsync)
#   ALERT     скрипт тревоги (по умолчанию tools/scout/alert.sh)
set -uo pipefail
SRV=${SRV:-backup@89.167.127.0}
DST=${DST:-$HOME/remlab-backups}
SSH_PORT=${SSH_PORT:-22222}
ALERT=${ALERT:-"$(dirname "$0")/../scout/alert.sh"}
if [ -n "${RSYNC_RSH:-}" ]; then RSH=$RSYNC_RSH
else RSH="ssh -p $SSH_PORT -o ConnectTimeout=20 -o BatchMode=yes${SSH_KEY:+ -i $SSH_KEY -o IdentitiesOnly=yes}"; fi
mkdir -p "$DST"
fail() { echo "$(date -u +%FT%TZ) FAIL $1" >> "$DST/pull.log"; bash "$ALERT" "🔴 бэкап прод-базы не скопирован на DEV: $1" || true; exit 1; }

# `rsync --list-only` печатает «права размер ГГГГ/ММ/ДД ЧЧ:ММ:СС имя»; время — в поясе этой машины. Берём самый свежий db-*.sql.gz по времени.
listing=$(rsync --list-only --no-h -e "$RSH" "$SRV:./") || fail "сервер не ответил (rsync --list-only)"
latest=$(printf '%s\n' "$listing" | awk '$NF ~ /^db-[^\/]*\.sql\.gz$/ && $1 ~ /^-/ {print $3" "$4" "$NF}' | sort | tail -1)
[ -n "$latest" ] || fail "на сервере нет дампов"
name=${latest##* }
mtime_s=$(date -d "${latest% *}" +%s 2>/dev/null) || fail "не разобрал время дампа: $latest"
age_h=$(( ($(date +%s) - mtime_s) / 3600 ))
[ "$age_h" -le 30 ] || fail "свежему дампу на сервере $age_h ч (ночной бэкап не идёт?)"
if [ ! -s "$DST/$name" ]; then
  rsync -t --partial --no-h -e "$RSH" "$SRV:$name" "$DST/$name.part" || fail "rsync $name"
  mv "$DST/$name.part" "$DST/$name"
fi
gzip -t "$DST/$name" 2>/dev/null || { rm -f "$DST/$name"; fail "$name битый (gzip -t)"; }
prev=$(ls -t "$DST"/db-*.sql.gz | sed -n 2p)
if [ -n "$prev" ]; then
  a=$(stat -c %s "$DST/$name"); b=$(stat -c %s "$prev")
  [ $(( a * 2 )) -ge "$b" ] || fail "$name вдвое меньше прошлого ($a против $b байт)"
fi
ls -t "$DST"/db-*.sql.gz | tail -n +15 | xargs -r rm -f
echo "$(date -u +%FT%TZ) ok $name $(du -h "$DST/$name" | cut -f1)" >> "$DST/pull.log"
