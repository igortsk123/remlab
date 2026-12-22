#!/usr/bin/env bash
# Ночной дамп БД remlab -> /opt/remlab/backups/db-<ts>.sql.gz + СПРАВКА db-<ts>.counts. Ротацию (7 шт) делает cleanup.sh.
#
# Z101 Б6: справка — точные числа строк по всем таблицам, снятые ДО и ПОСЛЕ дампа (строки `B|таблица|n` и `A|таблица|n`, в конце `# end rows=N`).
# Её забирает `tools/ops/backup-pull.sh`, а репетиция восстановления на pakardev (`tools/ops/restore-drill.sh`) сверяет с ней восстановленную базу: «таблица
# восстановилась с недостачей строк против ПРОДА» ловится сразу, а не по сравнению с прошлой репетицией. До/после — потому что ночью база живая: дамп видит снимок между ними.
# Только числа и имена таблиц, данных в справке нет. Справка не снимается — дамп всё равно делается (справка вспомогательная).
# ПОРЯДОК: дамп пишется в `.part`, справка — в `.part`, и ТОЛЬКО потом `mv` (сперва справка, дамп — последним): `db-*.sql.gz` на сервере всегда целый (раньше
# упавший pg_dump оставлял недописанный файл с валидным gzip, и его забирали как «свежую копию»); недописанное убирается при любом выходе.
# Проверка без сервера: BACKUP_DIR=<папка>, docker — подмена в PATH (tools/ops/tests/test_db_counts.py).
set -euo pipefail
BK=${BACKUP_DIR:-/opt/remlab/backups}
TS=$(date +%Y%m%d-%H%M%S)
OUT=$BK/db-$TS.sql.gz
CNT=$BK/db-$TS.counts
mkdir -p "$BK"
# тот же запрос, что в tools/ops/restore-drill.sh (тест следит, чтобы они не разошлись): «таблица|строк» по таблицам схемы public
COUNTS_SQL="select table_name || '|' || (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by 1"
counts() { docker exec remlab-db psql -U remlab -d remlab -tA -c "$COUNTS_SQL" 2>/dev/null; }
if docker ps --format '{{.Names}}' | grep -q '^remlab-db$'; then
  trap 'rm -f "$OUT.part" "$CNT.part"' EXIT
  before=$(counts) || before=""
  docker exec remlab-db pg_dump -U remlab -d remlab | gzip > "$OUT.part"
  after=$(counts) || after=""
  if [ -n "$before" ] && [ -n "$after" ]; then
    nb=$(printf '%s\n' "$before" | wc -l); na=$(printf '%s\n' "$after" | wc -l)
    { echo "# remlab db counts v1 $TS"; printf '%s\n' "$before" | sed 's/^/B|/'; printf '%s\n' "$after" | sed 's/^/A|/'; echo "# end rows=$((nb + na))"; } > "$CNT.part"
    mv "$CNT.part" "$CNT"
    note="справка $(basename "$CNT") ($nb таблиц)"
  else
    note="справка НЕ снята (запрос чисел строк не ответил)"
  fi
  mv "$OUT.part" "$OUT"
  echo "$(date '+%F %T') backup -> $OUT ($(du -h "$OUT" | cut -f1)); $note" >> "$BK/backup.log"
else
  echo "$(date '+%F %T') remlab-db не запущен — пропуск" >> "$BK/backup.log"
fi
