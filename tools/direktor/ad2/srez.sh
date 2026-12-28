#!/bin/bash
# AD2: снять срез живых файлов директора в папку (только чтение источников; T-20261217-ai-director-2).
# Машина директора (по kto.py — строка «Директор:»): реестр, главные, /plan, показанные ✅.
# Журналы владельца (20.12, два бота; 21.12 — три, с common; номера пересекаются, import_tekushchee.ZHURNALY): journal.jsonl — ВСЕГДА журнал бота algor
# по ssh (бот algor работает всегда, база помнит его позицию); journal-pakardev.jsonl — журнал бота pakardev (эта машина), если есть.
# pakardev: plan-zadach.md, последние 300 строк журнала обходов, блокнот. Плюс SHA256SUMS.
# Запуск (на pakardev): srez.sh <корень> → печатает путь папки <корень>/vhod/<ГГГГММДДTЧЧММZ>; минута занята другим срезом —
# своя папка с «-2», «-3»… (аудит 16 п. 3: два запуска 20.12 в 14:40 писали в одну). SHA256SUMS пишется последним: нет его — срез не закончен.
set -euo pipefail
KOREN="$1"
REPO="${REMLAB_REPO:-$HOME/igor/remlab}"
# kto.py — из той же копии кода, что и этот срез (выпуск ad2-zhivoy), строка «Директор:» — из плана рабочей копии, как раньше
KTO="$(cd "$(dirname "$0")/.." && pwd)/kto.py"
DIREKTOR=$(python3 "$KTO" --plan "$REPO/.memory_bank/plan-zadach.md" --ssh)
ALGOR=$(python3 "$KTO" --ssh-mashiny algor)
ZHURNAL=.local/state/remlab/owner-journal/journal.jsonl
S=$(date -u +%Y%m%dT%H%MZ)
# время СНЯТИЯ среза — в файл внутри папки (аудит-3 В1): он входит в SHA256SUMS, копирование не меняет его, а проверка свежести берёт время отсюда, не из mtime/имени
T_SNYATO=$(date -u +%Y-%m-%dT%H:%M:%SZ)
mkdir -p "$KOREN/vhod"
# занять папку может только один: os.mkdir, а не команда mkdir — на pakardev она из uutils и изредка отвечает «создал» двоим сразу (20.12)
D=$(python3 -c 'import os, sys
for n in range(1, 21):
    d = sys.argv[1] + ("" if n == 1 else f"-{n}")
    try:
        os.mkdir(d)
    except FileExistsError:
        continue
    print(d)
    break
else:
    sys.exit("срез: за эту минуту уже 20 папок")' "$KOREN/vhod/$S")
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
# показанные ✅ (аудит 16 п. 3): без файла сводка объявила бы старые завершения заново — не молчать и не подставлять пустой
if ! vzyat .local/share/remlab/zadachi-pokazano.txt "$DIREKTOR"; then
  P=$(ls -1d "$KOREN"/vhod/*/zadachi-pokazano.txt 2>/dev/null | tail -1 || true)
  echo "СРЕЗ ОСТАНОВЛЕН: ~/.local/share/remlab/zadachi-pokazano.txt на машине директора (${DIREKTOR:-эта}) не взят. Пустой не создавать:" \
       "вернуть из последнего среза (${P:-срезов с ним нет}) или с машины прежнего директора" >&2
  exit 3
fi
vzyat "$ZHURNAL" "$ALGOR"
if [ -f "$HOME/$ZHURNAL" ]; then vzyat "$ZHURNAL" "" journal-pakardev.jsonl; fi
# журнал бота common (аудит 17 п. 1; 21.12: бот common принимал слова владельца, а база их не читала). Необязательный: не достали —
# срез идёт дальше, а рядом ложится journal-common.jsonl.nedostupen с причиной (dozapis считает «nedostupen_D05c», сводка пишет «журнал common не прочитан»).
# Достали пустой — это «пуст», не «недоступен». Позиция в базе держится: следующий срез дочитает пропущенное.
COMMON=$(python3 "$KTO" --ssh-mashiny common)
if ! vzyat "$ZHURNAL" "$COMMON" journal-common.jsonl 2> "$D/journal-common.jsonl.nedostupen"; then
  rm -f "$D/journal-common.jsonl"
  [ -s "$D/journal-common.jsonl.nedostupen" ] || echo "журнал common не взят: копирование не удалось" > "$D/journal-common.jsonl.nedostupen"
else
  rm -f "$D/journal-common.jsonl.nedostupen"
fi
# журнал бота router (Z166 п. 3, Astra 27.12 ошибка №4: директор с 26.12 говорит с владельцем через router) — так же, как common: не достали — .nedostupen с причиной.
# Пока бот router журнал ни разу не писал, это статус net_u_bota (dozapis.kontrol): виден, но платное и передачу не останавливает.
ROUTER=$(python3 "$KTO" --ssh-mashiny router)
if ! vzyat "$ZHURNAL" "$ROUTER" journal-router.jsonl 2> "$D/journal-router.jsonl.nedostupen"; then
  rm -f "$D/journal-router.jsonl"
  [ -s "$D/journal-router.jsonl.nedostupen" ] || echo "журнал router не взят: копирование не удалось" > "$D/journal-router.jsonl.nedostupen"
else
  rm -f "$D/journal-router.jsonl.nedostupen"
fi
# слова владельца (Z165-n3): файл учёта директора — ответ на ❓ («461 ок») закрывает вопрос в сводке (otvety.py). Необязательный: берётся так же, как остальное (vzyat — только чтение,
# с машины в папку среза), а читает AD2 копию в своём состоянии (~/.local/state/remlab/ad2/slova-uchet-direktora.txt, заменяется целиком). Не достали — прежняя копия остаётся, срез идёт дальше.
SLOVA="$HOME/.local/state/remlab/ad2/slova-uchet-direktora.txt"
if [ -n "$DIREKTOR" ] && vzyat .local/state/remlab/slova-uchet.txt "$DIREKTOR" slova-uchet.txt 2>/dev/null; then
  cp -p "$D/slova-uchet.txt" "$SLOVA.tmp" && mv -f "$SLOVA.tmp" "$SLOVA"
else echo "слова владельца не взяты — ответы на ❓ не закроют вопросы до следующего среза" >&2; fi
cp -p "$REPO/.memory_bank/plan-zadach.md" "$D/"
tail -300 "$HOME/.local/state/remlab/obhod-direktora.log" > "$D/obhod-direktora-posl-300.log"
cp -p "$REPO/.memory_bank/_intake/session-scratch.md" "$D/"
printf '%s\n' "$T_SNYATO" > "$D/SNYATO"
(cd "$D" && sha256sum -- * > SHA256SUMS)
echo "$D"
