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
#   SRV       пользователь@сервер (по умолчанию remlab-backup@89.167.127.0 — свой пользователь для ключа, НЕ root и НЕ системный backup Debian)
#   SSH_PORT  порт ssh (22222)         SSH_KEY  файл ключа (если нужен)
#   RSYNC_RSH полная команда транспорта вместо ssh (тесты: подмена на локальный rrsync)
#   ALERT     скрипт тревоги (по умолчанию tools/scout/alert.sh)
#   FRESH=1   приёмка Б3: DST должен быть без дампов, иначе отказ; после забора в pull.log стоит «скачан» (не «сверен»). Восстановление — из этого файла.
# Файл уже в DST не пропускается: сверяется с серверным (`rsync --checksum`) — «сверен»; нет — «скачан».
set -uo pipefail
SRV=${SRV:-remlab-backup@89.167.127.0}
DST=${DST:-$HOME/remlab-backups}
SSH_PORT=${SSH_PORT:-22222}
ALERT=${ALERT:-"$(dirname "$0")/../scout/alert.sh"}
if [ -n "${RSYNC_RSH:-}" ]; then RSH=$RSYNC_RSH
else RSH="ssh -p $SSH_PORT -o ConnectTimeout=20 -o BatchMode=yes${SSH_KEY:+ -i $SSH_KEY -o IdentitiesOnly=yes}"; fi
mkdir -p "$DST"
# Z102 (директор 22.12): разовая осечка — строкой директору (ALERT_TO=director, не в Telegram); вторая и дальше — владельцу, простыми словами.
# «Подряд» = разные сутки с провалом без успеха между ними (файл fail-streak: «дата N»; тот же день не прибавляет; успех — файл удаляется).
STREAK="$DST/fail-streak"
fail() {
  echo "$(date -u +%FT%TZ) FAIL $1" >> "$DST/pull.log"
  local today sd="" sn=0 n; today=$(date -u +%F)
  [ -f "$STREAK" ] && read -r sd sn < "$STREAK"
  if [ "$sd" = "$today" ]; then n=${sn:-1}; else n=$(( ${sn:-0} + 1 )); fi
  # Z102 (26.12): счёт и по самому журналу — разные сутки с FAIL после последнего «ok». Файл fail-streak заводится только с первой осечки НОВОГО кода:
  # 22.12 04:15 сбой был при прежнем скрипте, файла не было, и «4 дн.» на 26.12 при пяти ночах. Берём большее из двух — журнал ночь не теряет.
  nlog=$(awk '$2 == "ok" {delete seen; c = 0} $2 == "FAIL" {d = substr($1, 1, 10); if (!(d in seen)) {seen[d] = 1; c++}} END {print c + 0}' "$DST/pull.log" 2>/dev/null)
  [ "${nlog:-0}" -gt "$n" ] && n=$nlog
  echo "$today $n" > "$STREAK"
  if [ "$n" -ge 2 ]; then
    bash "$ALERT" "🔴 Копия базы сайта вне сервера не обновлялась $n дн. подряд — причина: $1. Это страховка на случай потери сервера; разбирает директор." || true
    # Z102 (26.12): директор узнавал о второй ночи и дальше только от владельца (его строка в журнале была лишь при первой осечке) — теперь каждая ночь и ему
    ALERT_TO=director bash "$ALERT" "🔴 бэкап прод-базы не скопирован на DEV уже $n дн. подряд: $1 (владельцу в Telegram ушло; разобрать: tools/ops/backup-pull.sh, pull.log)" || true
  else
    ALERT_TO=director bash "$ALERT" "🔴 бэкап прод-базы не скопирован на DEV: $1 (первая осечка; владельцу напишу, если повторится на следующие сутки)" || true
  fi
  exit 1
}
# FRESH=1 — приёмка Б3 «новым ключом в пустой каталог»: в DST не должно быть дампов (иначе «успех» мог бы быть чужим старым файлом), качает всегда.
if [ "${FRESH:-0}" = 1 ] && compgen -G "$DST/db-*.sql.gz" >/dev/null; then fail "FRESH=1: в $DST уже есть дампы — нужен пустой каталог (DST=<новый>)"; fi

# `rsync --list-only` печатает «права размер ГГГГ/ММ/ДД ЧЧ:ММ:СС имя»; время — в поясе этой машины. Берём самый свежий db-*.sql.gz по времени.
listing=$(rsync --list-only --no-h -e "$RSH" "$SRV:./") || fail "сервер не ответил (rsync --list-only)"
latest=$(printf '%s\n' "$listing" | awk '$NF ~ /^db-[^\/]*\.sql\.gz$/ && $1 ~ /^-/ {print $3" "$4" "$2" "$NF}' | sort | tail -1)
[ -n "$latest" ] || fail "на сервере нет дампов"
name=${latest##* }; rest=${latest% *}; rsize=${rest##* }
mtime_s=$(date -d "${rest% *}" +%s 2>/dev/null) || fail "не разобрал время дампа: $latest"
age_h=$(( ($(date +%s) - mtime_s) / 3600 ))
[ "$age_h" -le 30 ] || fail "свежему дампу на сервере $age_h ч (ночной бэкап не идёт?)"
# Z101 (Astra v3.6 § 2): существующий файл НЕ пропускается молча — иначе успешный повторный запуск не доказывает, что копию отдал именно этот ключ.
# Файл уже есть → его сверяют с серверным (`rsync --checksum`, атомарная замена, если разошёлся); нет → качают через `.part`. Размер потом сверяется со списком.
if [ -s "$DST/$name" ]; then
  rsync -t --checksum --no-h -e "$RSH" "$SRV:$name" "$DST/$name" || fail "rsync (сверка) $name"
  how=сверен
else
  rsync -t --partial --no-h -e "$RSH" "$SRV:$name" "$DST/$name.part" || fail "rsync $name"
  mv "$DST/$name.part" "$DST/$name"
  how=скачан
fi
[ "$(stat -c %s "$DST/$name")" = "$rsize" ] || { rm -f "$DST/$name"; fail "$name: размер у нас не равен серверному ($rsize)"; }
gzip -t "$DST/$name" 2>/dev/null || { rm -f "$DST/$name"; fail "$name битый (gzip -t)"; }
# Z101 Б6: справка чисел строк ПРОДА db-<ts>.counts (её снимает infra/server/db-backup.sh) — забираем вместе с дампом: по ней репетиция восстановления сверяет базу с продом.
# Сервер на прежнем скрипте (справки нет) — не сбой: «справка=нет» в pull.log. Справка есть, но не докачалась/обрезана — удаляем и пишем «битая» (репетиция пойдёт без неё).
cname=${name%.sql.gz}.counts
csn=нет
if printf '%s\n' "$listing" | awk -v n="$cname" '$NF == n {f = 1} END {exit !f}'; then
  csn=битая
  if rsync -t --no-h -e "$RSH" "$SRV:$cname" "$DST/$cname.part" && tail -n 1 "$DST/$cname.part" | grep -q '^# end rows='; then
    mv "$DST/$cname.part" "$DST/$cname" && csn=есть
  fi
  [ "$csn" = есть ] || rm -f "$DST/$cname.part" "$DST/$cname"
fi
prev=$(ls -t "$DST"/db-*.sql.gz | sed -n 2p)
if [ -n "$prev" ]; then
  a=$(stat -c %s "$DST/$name"); b=$(stat -c %s "$prev")
  [ $(( a * 2 )) -ge "$b" ] || fail "$name вдвое меньше прошлого ($a против $b байт)"
fi
ls -t "$DST"/db-*.sql.gz | tail -n +15 | xargs -r rm -f
for c in "$DST"/db-*.counts; do [ -e "$c" ] && [ ! -e "${c%.counts}.sql.gz" ] && rm -f "$c"; done
rm -f "$STREAK"
echo "$(date -u +%FT%TZ) ok $name $(du -h "$DST/$name" | cut -f1) справка=$csn $how" >> "$DST/pull.log"
