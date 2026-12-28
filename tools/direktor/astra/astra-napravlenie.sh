#!/bin/bash
# Z180-n1 (TG 7616/7617): вопрос советнику Astra по НАПРАВЛЕНИЮ N — у каждого направления своя постоянная сессия «napr<N>» (помнит только своё).
# Использование:  astra-napravlenie.sh [--proba] <N 0..7; 0 — общая сессия директора> <файл-вопроса.md> [папка-результата]
#   сессия:   napr<N> — id в <codex-azure>/sessii/napr<N>.id (astra-codex.py: первый вызов создаёт, дальше `codex exec resume`)
#   замок:    свой на направление — <codex-azure>/.zamok-napr<N>; разные N идут одновременно, второй вопрос того же N — «СТОП» (не ждёт).
#             Общий замок .zamok (sprosit-astra.sh) НЕ берётся и не мешает. Деньги — прежние: общий суточный/месячный потолок и ворота GPT
#             (astra-rashod.py pered/posle, tools/azure/storozh) — без изменений.
#   контекст: пока нет sessii/napr<N>.id, перед вопросом вставляется kontekst/kontekst-napr<N>.md (нет файла — собирается kontekst_napravleniya.py:
#             что за направление, задачи из реестра, слова владельца по ним, правила ответа 🟢/🟠/🔴 по-русски). Дальше сессия контекст помнит.
#   папка:    по умолчанию ~/remlab-logs/astra-napr<N>/<ДДММ-ЧЧММ по Лондону>/ ; в ней vopros.md (что ушло), otvet.md, sobytiya.jsonl, oshibki.txt
#   --proba:  Astra НЕ вызывается, папка ответа и сессия не создаются (кроме пустого файла замка) — только показ: какая сессия, будет ли вставлен контекст, какой замок, куда ляжет ответ.
# Ключ Azure читает astra-codex.py внутри (через azure.env) — здесь и в выводе его нет. Режим Astra — только чтение.
# Подмена для тестов (без сети): ASTRA_D — папка с astra-codex.py и astra-rashod.py (заглушки), ASTRA_ENVF, ASTRA_KONTEKST, ASTRA_PAPKI, ASTRA_PY.
set -u
HERE="$(cd "$(dirname "$0")" && pwd -P)"
D=${ASTRA_D:-/home/pakar/remlab-logs/T-20261224-ad2-astra/codex-azure}
ENVF=${ASTRA_ENVF:-/home/pakar/.config/remlab-azure/azure.env}
KONT=${ASTRA_KONTEKST:-$D/kontekst}
PY=${ASTRA_PY:-python3}
usage() { echo "использование: astra-napravlenie.sh [--proba] <N 0..7; 0 — общая сессия директора> <файл-вопроса.md> [папка-результата]" >&2; exit 1; }
PROBA=0
[ "${1:-}" = --proba ] && { PROBA=1; shift; }
N=${1:-}; V=${2:-}
[[ "$N" =~ ^[0-7]$ ]] || usage             # 0 — общая сессия директора, 1..7 — направления; 8 и 9 сессий не имеют (приёмка Astra 28.12)
[ -n "$V" ] && [ -f "$V" ] || { echo "нет файла вопроса: ${V:-<не указан>}" >&2; usage; }
V=$(readlink -f "$V")
SESS=napr$N
IDF=$D/sessii/$SESS.id
ZAM=$D/.zamok-napr$N
KF=$KONT/kontekst-napr$N.md
OUT=${3:-${ASTRA_PAPKI:-$HOME/remlab-logs}/astra-napr$N/$(TZ=Europe/London date +%d%m-%H%M%S)-$$}     # секунды и номер процесса: два вопроса за минуту — две папки
RID=napr$N-$(date +%s)-$$                                  # номер запроса для резерва денег (ворота GPT): параллельные вопросы резервируют каждый свой
MARK=$D/sessii/$SESS.kontekst-sha                           # отпечаток контекста, который сессия УЖЕ получила (нет файла — не получала)
PERVYJ=1; [ -s "$IDF" ] && PERVYJ=0
OBNOVIT=0                                                   # сессия уже есть, а контекст в файле новее полученного → отправить заново, целиком
if [ "$PERVYJ" = 0 ] && [ -s "$KF" ] && [ "$(cat "$MARK" 2>/dev/null)" != "$(sha1sum "$KF" | cut -c1-40)" ]; then OBNOVIT=1; fi

if [ "$PROBA" = 1 ]; then
  echo "ПРОБА (Astra не вызывается; пишется только пустой файл замка, если его ещё не было)"
  echo "направление $N · сессия $SESS"
  if [ "$PERVYJ" = 0 ] && [ "$OBNOVIT" = 1 ]; then echo "id сессии: есть ($(head -c 40 "$IDF")) — вопрос пойдёт в эту сессию (resume); контекст в файле НОВЕЕ полученного — будет ОБНОВЛЁН ($KF)"
  elif [ "$PERVYJ" = 0 ]; then echo "id сессии: есть ($(head -c 40 "$IDF")) — вопрос пойдёт в эту сессию (resume), контекст НЕ вставляется"
  else echo "id сессии: нет — сессия создастся этим вопросом; контекст БУДЕТ вставлен перед вопросом"; fi
  if [ "$PERVYJ" = 1 ]; then
    if [ -s "$KF" ]; then echo "контекст: $KF ($(wc -c < "$KF") байт)"
    else echo "контекст: файла $KF нет — перед вопросом соберётся из реестра задач ($HERE/kontekst_napravleniya.py $N --vyhod $KF)"; fi
  fi
  if ( exec 8>>"$ZAM" && flock -n 8 ); then echo "замок: $ZAM — свободен (общий $D/.zamok не используется)"
  else echo "замок: $ZAM — ЗАНЯТ: по этому направлению уже идёт запрос, новый ответил бы «СТОП»"; fi
  [ -r "$ENVF" ] && echo "ключ Azure: файл входа на месте (значение не читается)" || echo "❗ нет файла входа Azure ($ENVF) — запрос не пойдёт"
  echo "вопрос: $V ($(wc -c < "$V") байт)"
  echo "папка ответа: $OUT"
  echo "резерв денег: номер $RID (потолок суток — из порогов сторожа, gpt_sutki)"
  exit 0
fi

[ -r "$ENVF" ] || { echo "СТОП: нет файла входа Azure ($ENVF)"; exit 1; }
mkdir -p "$(dirname "$ZAM")" || exit 1
exec 9>>"$ZAM"
flock -n 9 || { echo "СТОП: по направлению $N уже идёт запрос к Astra ($ZAM) — второй не запускаю"; exit 1; }
mkdir -p "$OUT" || exit 1
Q=$OUT/vopros.md
if [ "$PERVYJ" = 1 ]; then
  if [ ! -s "$KF" ]; then
    DEL=${ASTRA_DELENIE-$HERE/delenie-astra-1228.tsv}; DELARG=(); [ -n "$DEL" ] && DELARG=(--delenie "$DEL")
    ASTRA_KARTOCHKI=${ASTRA_KARTOCHKI:-$HOME/.local/share/remlab/napravleniya} $PY -I "$HERE/kontekst_napravleniya.py" "$N" "${DELARG[@]}" --vyhod "$KF" || { echo "СТОП: контекст направления $N не собран"; exit 1; }
  fi
  { cat "$KF"; printf '\n\n---\n## Вопрос\n\n'; cat "$V"; } > "$Q" || exit 1
  echo "первый вопрос направления $N: контекст вставлен из $KF"
elif [ "$OBNOVIT" = 1 ]; then
  { printf '## ОБНОВЛЕНИЕ КОНТЕКСТА направления %s\n\nНиже — новое полное описание направления (раскладка 28.12: семь направлений, границы, задачи, слова владельца). Оно ЗАМЕНЯЕТ всё, что ты помнил о составе направлений и границах; при расхождении верь ему. Подтверди в начале ответа одной строкой: «контекст обновлён».\n\n' "$N"; cat "$KF"; printf '\n\n---\n## Вопрос\n\n'; cat "$V"; } > "$Q" || exit 1
  echo "контекст направления $N обновлён в открытой сессии (файл новее полученного): $KF"
else
  cp "$V" "$Q" || exit 1
fi
OCENKA_VHOD=$(( $(wc -c < "$Q") / 3 + ${ASTRA_VHOD_ISTORIYA:-60000} )); OCENKA_VYHOD=${ASTRA_VYHOD_OCENKA:-16000}      # верхняя оценка: вопрос + история сессии; резерв держится под своим номером до posle
$PY -I "$D/astra-rashod.py" pered "$RID" "$OCENKA_VHOD" "$OCENKA_VYHOD" || exit 1
set -a
. "$ENVF"
set +a
ASTRA_SESSIYA=$SESS ASTRA_EFFORT=${ASTRA_EFFORT:-medium} ASTRA_TIMEOUT=${ASTRA_TIMEOUT:-800} $PY -I "$D/astra-codex.py" "$Q" "$OUT"
RC=$?
$PY -I "$D/astra-rashod.py" posle "$OUT" "$Q" "$RID"
[ -s "$OUT/otvet.md" ] && [ -s "$IDF" ] && [ -s "$KF" ] && { [ "$PERVYJ" = 1 ] || [ "$OBNOVIT" = 1 ]; } && sha1sum "$KF" | cut -c1-40 > "$MARK"      # контекст дошёл — запоминаем, повторно не шлём
[ -s "$IDF" ] || echo "❗ id сессии $SESS не сохранён — следующий вопрос снова пойдёт с контекстом"
[ -s "$OUT/otvet.md" ] && echo "ответ: $OUT/otvet.md" || { echo "ответа нет (rc=$RC); ошибка:"; grep -E '"(error|turn.failed)"|message' "$OUT/sobytiya.jsonl" 2>/dev/null | tail -2 | cut -c1-400; exit 2; }
