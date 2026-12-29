#!/usr/bin/env bash
# Репетиция восстановления (план b2b-09, ADR-0266; Z101 Б6): самая свежая копия из ~/remlab-backups поднимается во ВРЕМЕННОЙ базе (тот же образ-тег,
# что на проде, без сети) и проверяется. Боевую базу и dev-базу не трогает; контейнер удаляется при любом выходе. Крон DEV: 30 4 * * 0 (воскресенье).
# Результат — строка в ~/remlab-backups/drill.log; провал — тревога. Сам прод и его дампы здесь не читаются: работаем с копией, что уже лежит на DEV.
#
# ЧТО ПРОВЕРЯЕТСЯ (Б6; подробно — infra/server/hardening/B6-restore-drill.md):
#   1. копия свежая (имя db-ГГГГММДД-ЧЧММСС, не старше DRILL_MAX_AGE_H = 36 ч): иначе «ok» по месячной давности копии;
#   2. gzip целый и дамп ДОПИСАН до конца (последняя строка pg_dump «dump complete»): pg_dump мог упасть посреди — gzip при этом валиден;
#   3. поток gunzip | psql завершился без сбоя, в разборе нет ERROR;
#   4. расширения vector и pg_trgm на месте и РАБОТАЮТ (запрос по вектору и по триграммам);
#   5. точные числа строк по всем таблицам сверяются с базовой линией прошлой удачной репетиции (restore_drill_check.py):
#      пропавшая таблица, пустая вместо наполненной, пустая база целиком — провал; сильное сокращение — предупреждение в журнале и дайджесте.
#   5а. если рядом с копией лежит справка db-<ts>.counts (числа строк ПРОДА до/после дампа) — восстановленные числа сверяются с ней: недостача строк,
#      пропавшая таблица, справка от другого дампа — провал; нет справки — «справка=нет» в журнале, репетиция идёт.
#   6. (Б6б, только с флагом `--migracii` или DRILL_MIGRATE=1; недельный крон его НЕ ставит) на ТОЙ ЖЕ восстановленной копии, пока контейнер жив, прогоняются миграции
#      `db/init` (`tools/apply-db-init.sh`) дважды — как их катит каждая выкладка (второй проход = идемпотентность); main на pakardev впереди прода, значит это репетиция
#      ближайшей выкладки на данных прода. Провал: миграция упала (в тревоге — файл и первая ERROR), таблица пропала или строк стало меньше. Прод не трогается.
#      Результат — `drill-migracii.log` (отдельно от drill.log: недельный дайджест не путается), вывод — `drill-migracii.out`. DRILL_DB_INIT — другая папка миграций,
#      DRILL_MIGRATE_WARN_S (120) — порог «миграции идут долго» (на проде это простой при выкладке).
#   DRILL_RESET=1 — принять пропажу таблиц (так задумано) и записать новую базовую линию.
#   Тесты подменяют: DOCKER, ALERT, DST, DRILL_NAME, DRILL_IMAGE.
set -uo pipefail
# Обрезка сообщений по числу ЗНАКОВ без поломки русской буквы: GNU cut режет по байтам (cpu1, образ CI), uutils — по символам (pakardev);
# iconv -c отбрасывает недописанный хвост буквы (иначе тест читает drill.log и падает UnicodeDecodeError).
cutc() { cut -c"$1" | iconv -c -f UTF-8 -t UTF-8; }
headc() { head -c "$1" "$2" | iconv -c -f UTF-8 -t UTF-8; }
HERE=$(cd "$(dirname "$0")" && pwd)
DST=${DST:-$HOME/remlab-backups}
ALERT=${ALERT:-$HERE/../scout/alert.sh}
DOCKER=${DOCKER:-docker}
NAME=${DRILL_NAME:-remlab-restore-drill}
IMG=${DRILL_IMAGE:-pgvector/pgvector:pg17}
MAX_AGE_H=${DRILL_MAX_AGE_H:-36}
BASE="$DST/drill-baseline.tsv"
MIGRATE=${DRILL_MIGRATE:-0}
for arg in "$@"; do case "$arg" in --migracii) MIGRATE=1;; *) echo "неизвестный аргумент: $arg (есть только --migracii)" >&2; exit 2;; esac; done
mkdir -p "$DST"
# `-v`: образ pgvector/postgres объявляет VOLUME каталога данных — без своего `-v` Docker создаёт безымянный том на каждый запуск, и `docker rm -f` его не убирает
# (23.12: на диске остались такие тома по 226 МБ после репетиций; общий «хвост» безымянных томов без контейнера — 10,9 ГБ). `rm -f -v` убирает контейнер вместе с его безымянным томом.
cleanup() { "$DOCKER" rm -f -v "$NAME" >/dev/null 2>&1; }
trap cleanup EXIT
fail() { echo "$(date -u +%FT%TZ) FAIL $1" >> "$DST/drill.log"; bash "$ALERT" "🔴 репетиция восстановления базы не прошла: $1" || true; exit 1; }

# 1. самая свежая копия — по ИМЕНИ (время дампа на сервере), не по mtime: touch или повторный забор mtime не должны делать старую копию «новой»
dump=$(ls "$DST"/db-*.sql.gz 2>/dev/null | sort | tail -1)
[ -n "$dump" ] || fail "нет дампов в $DST"
stamp=$(basename "$dump" | sed -n 's/^db-\([0-9]\{8\}\)-\([0-9]\{2\}\)\([0-9]\{2\}\)\([0-9]\{2\}\)\.sql\.gz$/\1 \2:\3:\4/p')
[ -n "$stamp" ] || fail "имя копии не по форме db-ГГГГММДД-ЧЧММСС.sql.gz: $(basename "$dump")"
dump_s=$(date -u -d "$stamp" +%s 2>/dev/null) || fail "не разобрал время в имени копии: $(basename "$dump")"
age_h=$(( ($(date +%s) - dump_s) / 3600 ))
[ "$age_h" -le "$MAX_AGE_H" ] || fail "свежей копии нет: самой новой $age_h ч (порог $MAX_AGE_H); ночной забор не идёт?"

# 2. целостность: gzip целиком + дамп дописан (хвост pg_dump)
gzip -t "$dump" 2>/dev/null || fail "копия $(basename "$dump") повреждена (gzip -t)"
tail_txt=$(gunzip -c "$dump" 2>/dev/null | tail -c 2000)
case "$tail_txt" in *"PostgreSQL database dump complete"*) ;; *) fail "копия $(basename "$dump") оборвана: в конце нет «dump complete» (pg_dump упал посреди?)";; esac

# 3. восстановление во временной базе
cleanup
"$DOCKER" run -d --name "$NAME" --network none --memory 1g -e POSTGRES_USER=remlab -e POSTGRES_PASSWORD=drill -e POSTGRES_DB=remlab "$IMG" >/dev/null || fail "не запустился контейнер"
for _ in $(seq 1 60); do "$DOCKER" exec "$NAME" pg_isready -U remlab -d remlab >/dev/null 2>&1 && break; sleep "${DRILL_WAIT:-2}"; done
"$DOCKER" exec "$NAME" pg_isready -U remlab -d remlab >/dev/null 2>&1 || fail "база не поднялась"
t0=$(date +%s)
gunzip -c "$dump" | "$DOCKER" exec -i "$NAME" psql -U remlab -d remlab -q -v ON_ERROR_STOP=0 >/dev/null 2>"$DST/drill-errors.log"
rc=("${PIPESTATUS[@]}")
[ "${rc[0]}" -eq 0 ] || fail "gunzip упал при подаче копии (код ${rc[0]})"
[ "${rc[1]}" -eq 0 ] || fail "psql завершился с кодом ${rc[1]} при восстановлении (см. $DST/drill-errors.log)"
errs=$(grep -c "ERROR" "$DST/drill-errors.log" || true)
[ "${errs:-0}" -eq 0 ] || fail "ошибок при восстановлении: $errs (см. $DST/drill-errors.log)"
took=$(( $(date +%s) - t0 ))

# 4. расширения: не только «есть в списке», а работают (несовпадение версии образа и дампа ловится здесь)
exts=$("$DOCKER" exec "$NAME" psql -U remlab -d remlab -tA -c "select coalesce(string_agg(extname, ',' order by extname), '') from pg_extension" 2>&1) || fail "список расширений: $exts"
for e in vector pg_trgm; do case ",$exts," in *",$e,"*) ;; *) fail "после восстановления нет расширения $e (есть: $exts)";; esac; done
probe=$("$DOCKER" exec "$NAME" psql -U remlab -d remlab -tA -c "select ('[1,2,3]'::vector <-> '[1,2,4]'::vector)::text || ',' || similarity('abc','abc')::text" 2>&1) || fail "проверка vector/pg_trgm: $probe"
[ "$probe" = "1,1" ] || fail "vector/pg_trgm отвечают не так: «$probe» (ждали «1,1»)"

# 5. точные числа строк по всем таблицам → сверка с базовой линией
counts_sql="select table_name || '|' || (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by 1"
"$DOCKER" exec "$NAME" psql -U remlab -d remlab -tA -c "$counts_sql" > "$DST/drill-counts.tsv" 2>"$DST/drill-counts.err" || fail "подсчёт строк: $(headc 200 "$DST/drill-counts.err")"
[ "$MIGRATE" = 1 ] || cleanup      # с --migracii контейнер нужен ещё для шага 6; trap уберёт его при любом выходе
# 5а. сверка с ПРОДОМ по справке ночного дампа (db-<ts>.counts рядом с копией; её снимает infra/server/db-backup.sh, забирает backup-pull.sh).
#     Справки нет (сервер ещё на прежнем db-backup.sh или забор не донёс) — репетиция идёт без неё и пишет «справка=нет»; справка есть, но не сходится — провал.
side="${dump%.sql.gz}.counts"
prod_note="справка=нет"
if [ -s "$side" ]; then
  pverdict=$(python3 "$HERE/restore_drill_check.py" prod --counts "$DST/drill-counts.tsv" --sidecar "$side" --dump "$dump"); prc=$?
  if [ "$prc" -ne 0 ]; then
    fail "не сходится с продом: $(printf '%s\n' "$pverdict" | sed -n 's/^FAIL //p' | paste -sd';' - | cutc 1-600)"
  fi
  prod_note="справка=сверена с продом ($(printf '%s\n' "$pverdict" | sed -n 's/^INFO сверено с продом: //p'))"
  pwarns=$(printf '%s\n' "$pverdict" | sed -n 's/^WARN //p' | paste -sd';' - | cutc 1-400)
fi
reset=(); [ "${DRILL_RESET:-0}" = 1 ] && reset=(--reset)
verdict=$(python3 "$HERE/restore_drill_check.py" compare --counts "$DST/drill-counts.tsv" --baseline "$BASE" --update ${reset[@]+"${reset[@]}"}); vrc=$?
if [ "$vrc" -ne 0 ]; then
  fail "$(printf '%s\n' "$verdict" | sed -n 's/^FAIL //p' | paste -sd';' - | cutc 1-600)"
fi
warns=$(printf '%s\n' "$verdict" | sed -n 's/^WARN //p' | paste -sd';' - | cutc 1-400)
[ -z "${pwarns:-}" ] || warns="${warns:+$warns;}$pwarns"
info=$(printf '%s\n' "$verdict" | sed -n 's/^INFO //p')
line="$(date -u +%FT%TZ) ok $(basename "$dump") за $took с: $info; $prod_note"
[ -z "$warns" ] || line="$line warn=$warns"
echo "$line" >> "$DST/drill.log"
[ -z "$warns" ] || bash "$ALERT" "🟡 репетиция восстановления прошла, но: $warns" || true
echo "ok: $info; $prod_note${warns:+ (warn: $warns)}"

# 6. миграции db/init на восстановленной копии (только --migracii)
[ "$MIGRATE" = 1 ] || exit 0
MLOG="$DST/drill-migracii.log"; MOUT="$DST/drill-migracii.out"
mfail() { echo "$(date -u +%FT%TZ) FAIL $1" >> "$MLOG"; bash "$ALERT" "🔴 репетиция миграций db/init на копии прода не прошла: $1" || true; echo "FAIL миграции: $1"; exit 1; }
INIT=${DRILL_DB_INIT:-$HERE/../../db/init}
[ -d "$INIT" ] || mfail "нет папки миграций $INIT"
m0=$(date +%s)
for pass in 1 2; do
  PSQL_CMD="$DOCKER exec -i $NAME psql -U remlab -d remlab -q -v ON_ERROR_STOP=1" DB_INIT_DIR="$INIT" bash "$HERE/../apply-db-init.sh" >"$MOUT" 2>&1
  mrc=$?
  if [ "$mrc" -ne 0 ]; then
    mfile=$(sed -n 's/^-- //p' "$MOUT" | tail -1)
    merr=$(grep -m1 -E 'ERROR|FATAL' "$MOUT" | cutc 1-300)
    mfail "проход $pass из 2 упал на ${mfile:-?}: ${merr:-код $mrc} (полный вывод — $MOUT)"
  fi
done
mtook=$(( $(date +%s) - m0 ))
"$DOCKER" exec "$NAME" psql -U remlab -d remlab -tA -c "$counts_sql" > "$DST/drill-counts-migracii.tsv" 2>"$DST/drill-counts.err" || mfail "подсчёт строк после миграций: $(headc 200 "$DST/drill-counts.err")"
mverdict=$(python3 "$HERE/restore_drill_check.py" migrated --before "$DST/drill-counts.tsv" --after "$DST/drill-counts-migracii.tsv"); mvrc=$?
[ "$mvrc" -eq 0 ] || mfail "$(printf '%s\n' "$mverdict" | sed -n 's/^FAIL //p' | paste -sd';' - | cutc 1-600)"
minfo=$(printf '%s\n' "$mverdict" | sed -n 's/^INFO //p')
mline="$(date -u +%FT%TZ) ok $(basename "$dump") за $mtook с (2 прохода): $minfo"
if [ "$mtook" -gt "${DRILL_MIGRATE_WARN_S:-120}" ]; then
  mline="$mline warn=миграции идут $mtook с (порог ${DRILL_MIGRATE_WARN_S:-120}) — на проде это простой при выкладке"
  bash "$ALERT" "🟡 миграции db/init на копии прошли, но долго: $mtook с (порог ${DRILL_MIGRATE_WARN_S:-120})" || true
fi
echo "$mline" >> "$MLOG"
echo "ok миграции: $minfo, за $mtook с"
