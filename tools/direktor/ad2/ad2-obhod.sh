#!/bin/bash
# AD2: один рабочий обход ПОСЛЕ переключения (запускает директор на pakardev, с algor — через r).
# срез живых файлов → дозапись по смещению со сверкой → выпуск сводки (dostavka vydat: наблюдение слота, freeze, claim) → файл текста.
# Дальше директор: reply в Telegram этим текстом без правок (markdownv2) → квитанция:
#   ad2-obhod.sh kvitanciya <база> <выпуск> <номер|-> <бот/чат>   — номер берётся из ответа бота, переданный только сверяется (аудит 16 п. 5)
# Использование: ad2-obhod.sh <база> <папка> <сессия> <бот/чат> [--vopros «❓ …»]… [--po-prosbe <номер TG>]   (выпуск: fayl — владельцу, fayl_plan — в /plan)
#   --po-prosbe — сводка по просьбе владельца в любое время, в тихие часы тоже (Z76); номер TG пишется в журнал основанием. Обычный обход ночью — по-прежнему без выпуска.
set -uo pipefail   # AD2-5 п. 4: шаги — по отдельности (ниже), срез и дозапись по-прежнему останавливают выпуск
AD2="$(cd "$(dirname "$0")" && pwd -P)"   # Z140: настоящий каталог выпуска, не указатель current — переключение посреди обхода не смешает код двух выпусков
PY="${AD2_PY:-$HOME/venvs/ci-ops/bin/python}"
if [ "${1:-}" = kvitanciya ]; then
  exec "$PY" -B "$AD2/dostavka.py" kvitanciya "$2" "$3" "$4" --poluchatel "$5" ${6:+--transport "$6"}   # «auto» вместо бот/чат dostavka.py разворачивает сам (gruppa.py)
fi
if [ "${1:-}" = temy ]; then   # ad2-obhod.sh temy <манифест из ответа vydat: gruppa.manifest> [файл transport]  — Z165-n4: сверка сообщений в темы группы
  exec "$PY" -B "$AD2/dostavka.py" temy-kvitanciya "$2" ${3:+--transport "$3"}
fi
if [ "${1:-}" = plan ]; then   # ad2-obhod.sh plan <база> <выпуск> <fayl_plan> <файл кнопки /plan>
  exec "$PY" -B "$AD2/dostavka.py" plan-zapisan "$2" "$3" "$4" "$5"
fi
BAZA="$1"; PAPKA="$2"; SESSIYA="$3"; POLUCHATEL="$4"; shift 4
case "$POLUCHATEL" in auto|gruppa) POLUCHATEL=$("$PY" -B "$AD2/gruppa.py" adresat) || { echo "адрес «auto»: gruppa.py adresat не ответил" >&2; exit 2; } ;; esac   # Z165-n4: группа или запасной адрес — по настройке
E="$PAPKA/ad2-5"; mkdir -p "$E"
sboj() {  # AD2-5 п. 4: строка о сбое шага → ❗ в сводке следующего выпуска (vosstanovlenie.stroki_svodki)
  "$PY" -B "$AD2/vosstanovlenie.py" sboj "$1" "$2" --hvost "$(tail -c 300 "$E/$1.err" 2>/dev/null)" > /dev/null 2>&1 || true
}
# один обход за раз (аудит 16 п. 3): второй запуск той же папки уходит сразу, не дожидаясь и ничего не записав
# замок — по БАЗЕ, а не по папке (Astra 4.2): два запуска с разными папками одной базы идут по очереди; запись в базу и так сериализует BEGIN IMMEDIATE,
# но срез, дозапись и выпуск одного обхода не должны перемешиваться с другим
exec 9> "$BAZA.obhod.lock"
flock -n 9 || { echo "ОБХОД НЕ НАЧАТ: идёт другой обход этой базы ($BAZA.obhod.lock)" >&2; exit 75; }
# Z140: отпечаток кода, которым идёт этот обход (выпуск, путь, PID этого скрипта) — сверка ad2-version-check сравнит его с эталоном; не записался — обход идёт, пропажу увидит сверка
[ -f "$AD2/otpechatok.py" ] && { "$PY" -B "$AD2/otpechatok.py" zapisat svodka --pid $$ 2>> "$E/otpechatok.err" || true; }
# один исполнитель (аудит 16 п. 1): не та сессия, машина не по плану, нет места или база не пишется — обход не начинается, база не тронута
rc=0; "$PY" -B "$AD2/pereklyuchenie.py" sverka "$BAZA" --sessiya "$SESSIYA" --poluchatel "$POLUCHATEL" --papka "$PAPKA" > "$E/sverka.json" 2> "$E/sverka.err" || rc=$?
cat "$E/sverka.err" >&2
if [ "$rc" -ne 0 ]; then sboj sverka "$rc"; exit "$rc"; fi
# срез и дозапись — как раньше: упали или «РАСХОЖДЕНИЙ» — выпуска нет (обход директора: сводку не слать), но сбой записан
# весь срез — не дольше AD2_SREZ_TIMEOUT (300 с; каждый scp внутри — свой предел): зависший ssh к algor не держит обход (Codex d1c57f5d6)
rc=0; V=$(timeout -k 10 "${AD2_SREZ_TIMEOUT:-300}" "$AD2/srez.sh" "$PAPKA" 2> "$E/srez.err") || rc=$?
if [ "$rc" -ne 0 ]; then sboj srez "$rc"; cat "$E/srez.err" >&2; exit "$rc"; fi
rc=0; "$PY" -B "$AD2/dozapis.py" "$BAZA" "$V" > "$V/dozapis.json" 2> "$E/dozapis.err" || rc=$?
if [ "$rc" -ne 0 ]; then sboj dozapis "$rc"; cat "$E/dozapis.err" >&2; exit "$rc"; fi
# AD2-5 пп. 1–4 — каждый шаг отдельно (режимы rezhimy.json, по умолчанию тень): упал — строка о сбое, обход идёт дальше
SLOT=$(date -u +%Y-%m-%dT%H:%MZ)
for shag in progress zavisshie vosstanovlenie vykladka rabochie sverka_ucheta; do   # vykladka — Z85: этап выкладки → строка сводки (vykladka.py); rabochie — Z76 этап 1: окна рабочих и «владелец ждёт» (свой файл, тень)
  case $shag in
    sverka_ucheta) cmd=("$PY" -B "$AD2/sverka_ucheta.py" obhod "$BAZA" --srez "$V" --esli-staree 60) ;;   # Z166 п. 4 и 6: реестр ↔ журнал задач раз в час, только чтение
    vykladka) cmd=("$PY" -B "$AD2/vykladka.py" obhod --slot "$SLOT") ;;
    rabochie) cmd=("$PY" -B "$AD2/rabochie.py" obhod "$BAZA" --slot "$SLOT" --esli-staree 3) ;;   # сторож раз в минуту уже опросил — второй раз не опрашивать
    progress) cmd=("$PY" -B "$AD2/progress.py" "$BAZA" --slot "$SLOT") ;;
    zavisshie) cmd=("$PY" -B "$AD2/zavisshie.py" obhod "$BAZA" --slot "$SLOT") ;;
    vosstanovlenie) cmd=("$PY" -B "$AD2/vosstanovlenie.py" obhod "$BAZA" ${AD2_SCHET_OT:+--schet-ot "$AD2_SCHET_OT"}) ;;
  esac
  rc=0; timeout 240 "${cmd[@]}" > "$E/$shag.json" 2> "$E/$shag.err" || rc=$?
  [ "$rc" -ne 0 ] && sboj "$shag" "$rc"
done
"$PY" -B -c 'import json,sys
try: d = json.load(open(sys.argv[1]))
except Exception: d = {}
for x in d.get("stroki", []): print(sys.argv[2], x, file=sys.stderr)' "$E/zavisshie.json" "ДИРЕКТОРУ (AD2-5):" || true   # строки директору — не в сводку владельцу
"$PY" -B -c 'import json,sys
try: d = json.load(open(sys.argv[1]))
except Exception: d = {}
for x in d.get("stroki", []): print(sys.argv[2], x, file=sys.stderr)' "$E/rabochie.json" "ДИРЕКТОРУ (Z76 рабочие):" || true   # тень: только строки директору, владельцу ничего
"$PY" -B -c 'import json,sys
try: d = json.load(open(sys.argv[1]))
except Exception: d = {}
for x in d.get("stroki", []): print(sys.argv[2], x, file=sys.stderr)' "$E/sverka_ucheta.json" "ДИРЕКТОРУ (сверка учёта):" || true   # Z166: раз в час, свежая сверка строк не повторяет
OUT=$("$PY" -B "$AD2/dostavka.py" vydat "$BAZA" --sessiya "$SESSIYA" --poluchatel "$POLUCHATEL" --papka "$PAPKA/vypuski" "$@"); rc=$?
printf '%s\n' "$OUT"
# Z140: отпечаток кода — строкой в файл рядом с выпуском сводки (<fayl>.otpechatok); владельцу уходит только сам fayl, эту строку не показывать
FAYL=$(printf '%s\n' "$OUT" | tail -n 1 | "$PY" -B -c 'import json,sys
try: print(json.loads(sys.stdin.read()).get("fayl", ""))
except Exception: print("")' 2>/dev/null)
[ -n "$FAYL" ] && [ -f "$AD2/otpechatok.py" ] && { "$PY" -B "$AD2/otpechatok.py" k-vypusku "$FAYL" 2>> "$E/otpechatok.err" || true; }
exit "$rc"
