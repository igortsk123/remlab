#!/bin/bash
# AD2: один рабочий обход ПОСЛЕ переключения (запускает директор на pakardev, с algor — через r).
# срез живых файлов → дозапись по смещению со сверкой → выпуск сводки (dostavka vydat: наблюдение слота, freeze, claim) → файл текста.
# Дальше директор: reply в Telegram этим текстом (markdownv2) → квитанция номером сообщения:
#   ad2-obhod.sh kvitanciya <выпуск> <номер_сообщения>
# Использование: ad2-obhod.sh <база> <папка> <сессия> <бот/чат> [--vopros «❓ …»]…   (выпуск: fayl — владельцу, fayl_plan — в /plan)
#                ad2-obhod.sh kvitanciya <база> <выпуск> <номер> <бот/чат>
set -euo pipefail
AD2="$(cd "$(dirname "$0")" && pwd)"
PY="${AD2_PY:-$HOME/venvs/ci-ops/bin/python}"
if [ "${1:-}" = kvitanciya ]; then
  "$PY" -B "$AD2/dostavka.py" kvitanciya "$2" "$3" "$4" --poluchatel "$5"
  exit 0
fi
BAZA="$1"; PAPKA="$2"; SESSIYA="$3"; POLUCHATEL="$4"; shift 4
V=$("$AD2/srez.sh" "$PAPKA")
"$PY" -B "$AD2/dozapis.py" "$BAZA" "$V" > "$V/dozapis.json"
"$PY" -B "$AD2/dostavka.py" vydat "$BAZA" --sessiya "$SESSIYA" --poluchatel "$POLUCHATEL" --papka "$PAPKA/vypuski" "$@"
