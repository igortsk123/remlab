#!/bin/bash
# AD2: снять срез живых файлов директора в папку (только чтение источников; T-20261217-ai-director-2).
# algor (директор, по kto.py — машина из строки «Директор:»): реестр, главные, /plan, журнал, показанные ✅;
# pakardev: plan-zadach.md, последние 300 строк журнала обходов, блокнот. Плюс SHA256SUMS.
# Запуск: srez.sh <корень> → печатает путь папки <корень>/vhod/<ГГГГММДДTЧЧММZ>
set -euo pipefail
KOREN="$1"
REPO="${REMLAB_REPO:-$HOME/igor/remlab}"
HOST=$(python3 "$REPO/tools/direktor/kto.py" --ssh)
S=$(date -u +%Y%m%dT%H%MZ)
D="$KOREN/vhod/$S"
mkdir -p "$D"
vzyat() {   # $1 — путь от домашней папки директора
  if [ -n "$HOST" ]; then scp -q -p -o BatchMode=yes "$HOST:$1" "$D/"; else cp -p "$HOME/$1" "$D/"; fi
}
vzyat .local/share/remlab/zadachi.tsv
vzyat .local/share/remlab/glavnye-zadachi.txt
vzyat .local/state/remlab/svodka-obhoda.md
vzyat .local/state/remlab/owner-journal/journal.jsonl
vzyat .local/share/remlab/zadachi-pokazano.txt
cp -p "$REPO/.memory_bank/plan-zadach.md" "$D/"
tail -300 "$HOME/.local/state/remlab/obhod-direktora.log" > "$D/obhod-direktora-posl-300.log"
cp -p "$REPO/.memory_bank/_intake/session-scratch.md" "$D/"
(cd "$D" && sha256sum -- * > SHA256SUMS)
echo "$D"
