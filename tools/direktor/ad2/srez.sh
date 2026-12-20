#!/bin/bash
# AD2: снять срез живых файлов директора в папку (только чтение источников; T-20261217-ai-director-2).
# Машина директора (по kto.py — строка «Директор:»): реестр, главные, /plan, показанные ✅.
# Журналы владельца (20.12, два бота — номера пересекаются, import_tekushchee.ZHURNALY): journal.jsonl — ВСЕГДА журнал бота algor
# по ssh (бот algor работает всегда, база помнит его позицию); journal-pakardev.jsonl — журнал бота pakardev (эта машина), если есть.
# pakardev: plan-zadach.md, последние 300 строк журнала обходов, блокнот. Плюс SHA256SUMS.
# Запуск (на pakardev): srez.sh <корень> → печатает путь папки <корень>/vhod/<ГГГГММДДTЧЧММZ>
set -euo pipefail
KOREN="$1"
REPO="${REMLAB_REPO:-$HOME/igor/remlab}"
# kto.py — из той же копии кода, что и этот срез (выпуск ad2-zhivoy), строка «Директор:» — из плана рабочей копии, как раньше
KTO="$(cd "$(dirname "$0")/.." && pwd)/kto.py"
DIREKTOR=$(python3 "$KTO" --plan "$REPO/.memory_bank/plan-zadach.md" --ssh)
ALGOR=$(python3 "$KTO" --ssh-mashiny algor)
ZHURNAL=.local/state/remlab/owner-journal/journal.jsonl
S=$(date -u +%Y%m%dT%H%MZ)
D="$KOREN/vhod/$S"
mkdir -p "$D"
# зависший ssh не держит обход (Codex d1c57f5d6): соединение ≤ 15 с, связь пропала — обрыв через 30 с, весь файл ≤ AD2_SCP_TIMEOUT (120 с);
# сбой scp — срез падает, выпуска нет, позиции базы не трогаются
SCP_TIMEOUT="${AD2_SCP_TIMEOUT:-120}"
vzyat() {   # $1 — путь от домашней папки; $2 — ssh-адрес машины (пусто — эта); $3 — имя в срезе (без — то же)
  local HOST="$2" IMYA="${3:-$(basename "$1")}"
  if [ -n "$HOST" ]; then
    timeout -k 5 "$SCP_TIMEOUT" scp -q -p -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=10 -o ServerAliveCountMax=3 "$HOST:$1" "$D/$IMYA"
  else cp -p "$HOME/$1" "$D/$IMYA"; fi
}
vzyat .local/share/remlab/zadachi.tsv "$DIREKTOR"
vzyat .local/share/remlab/glavnye-zadachi.txt "$DIREKTOR"
vzyat .local/state/remlab/svodka-obhoda.md "$DIREKTOR"
vzyat .local/share/remlab/zadachi-pokazano.txt "$DIREKTOR"
vzyat "$ZHURNAL" "$ALGOR"
if [ -f "$HOME/$ZHURNAL" ]; then vzyat "$ZHURNAL" "" journal-pakardev.jsonl; fi
cp -p "$REPO/.memory_bank/plan-zadach.md" "$D/"
tail -300 "$HOME/.local/state/remlab/obhod-direktora.log" > "$D/obhod-direktora-posl-300.log"
cp -p "$REPO/.memory_bank/_intake/session-scratch.md" "$D/"
(cd "$D" && sha256sum -- * > SHA256SUMS)
echo "$D"
