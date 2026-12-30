#!/usr/bin/env bash
# Z177-q56 · «стенд пустой» виден сторожу: включить STEND_SOSTOYANIE=1 в окружении тест-сайта (приложение отдаёт в GET /api/health блок `stend` с двумя числами: карточек приёмки мешей и магазинов Каталога;
# без имён и ключей) и откатить. На ПРОДЕ не включается никогда: скрипт трогает только stend.env стенда, прод-compose и прод-env не читает. Запускает ДИРЕКТОР:
#   sudo bash infra/test-env/stend-sostoyanie-sudo.sh <режим>   (из учётки pakar)
# Режимы:
#   proba    — по умолчанию; ничего не меняет и ничего не пишет, кроме журнала: задано ли имя в stend.env (значение — только «1»/«пусто»/«другое»), есть ли строка в compose стенда (/opt),
#              есть ли код сигнала в применённом выпуске (lib/health.ts), что /api/health отдаёт СЕЙЧАС (блок stend есть/нет, числа), и что сделает vypolnit.
#   vypolnit — 0) без строки `STEND_SOSTOYANIE=${STEND_SOSTOYANIE:-}` в compose стенда или без кода в выпуске — ОТКАЗ (иначе имя до приложения не дойдёт; лечится листом Г1 `sudo-g1-ustanovka.sh`
#              и выпуском стенда на свежий main); 1) бэкап stend.env в $BAK (700); 2) STEND_SOSTOYANIE=1: нет строки — дописать, есть пустая или другая — заменить; прочие строки не трогаем;
#              3) `stend.sh obnovit app`, ждёт здоровья; 4) проверка: /api/health отдаёт блок stend, печатает ЧИСЛА (карточек, магазинов). Повтор безопасен.
#   otkat    — значение пустое (строку не удаляем — так же, как у LAB_OPEN_FOR_ADMIN), бэкап, `obnovit app`; проверка: блока stend в /api/health больше нет (сторож снова скажет «нет сигнала»).
# Секретов на экране и в журнале нет (stend.env целиком не печатается). Ничего не удаляет (rm нет), процессов не убивает; бэкап — в $BAK (root, 700).
set -euo pipefail
cd /

MODE="${1:-proba}"
TS=$(date +%Y%m%d-%H%M%S)-$$
IMYA=STEND_SOSTOYANIE
KOD_FILE=lib/health.ts               # где приложение читает имя: проверка по содержимому применённого выпуска, не по хешу коммита

if [ "${SOST_TEST:-0}" = 1 ]; then K="${SOST_KOREN:?SOST_TEST=1 без SOST_KOREN}"; else K=""; fi
REPO=$K/home/pakar/igor/remlab
LOGDIR=$K/home/pakar/remlab-logs/T-20261230-z177/q56
LOG=$LOGDIR/stend-sostoyanie-sudo.log
STEND=$K/mnt/test-sreda/stend
ENVF=$STEND/stend.env
APPLIED=$STEND/state/applied.json
OPT=$K/opt/remlab-test/infra/test-env
STEND_SH=$OPT/stend.sh
COMPOSE=$OPT/compose.yml
BAK=$K/opt/remlab-test/bak-stend-sostoyanie-$TS
ST_USER=remlab-test

if [ "${SOST_TEST:-0}" != 1 ]; then
  [ "$(id -u)" -eq 0 ] || { echo "ОТКАЗ: через sudo"; exit 1; }
  WHO="${SUDO_USER:-}"
  { [ -z "$WHO" ] || [ "$WHO" = root ]; } && { echo "ОТКАЗ: нужен SUDO_USER (sudo bash <файл> <режим> из учётки pakar)"; exit 1; }
else
  WHO=$(id -un)
fi
case "$MODE" in proba|vypolnit|otkat) ;; *) echo "ОТКАЗ: режим proba | vypolnit | otkat"; exit 1;; esac

mkdir -p "$LOGDIR"
exec > >(tee -a "$LOG") 2>&1
trap 'chown "$WHO" "$LOG" 2>/dev/null || true' EXIT
log() { printf '%s %s\n' "$(date '+%F %T')" "$*"; }
fail() { log "ОТКАЗ: $*"; exit 1; }
ok() { log "  ок: $*"; }

as_who() { if [ "${SOST_TEST:-0}" = 1 ]; then "$@"; else sudo -n -u "$WHO" "$@"; fi; }
as_stend() {
  if [ "${SOST_TEST:-0}" = 1 ]; then env TEST_ENV_DIR="$STEND" "$@"; return; fi
  sudo -n -u "$ST_USER" env -i HOME=/mnt/test-sreda/home TMPDIR=/mnt/test-sreda/tmp TEST_ENV_DIR="$STEND" DOCKER_HOST=unix:///mnt/test-sreda/run/docker.sock \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin "$@"
}

znachenie() {   # что стоит в stend.env: «1» / «пусто» / «другое» / «нет строки» — самого значения не читаем дальше этих четырёх слов
  [ -f "$ENVF" ] || { echo "нет файла"; return; }
  local v
  if ! grep -q "^$IMYA=" "$ENVF"; then echo "нет строки"; return; fi
  v=$(grep "^$IMYA=" "$ENVF" | tail -n1 | cut -d= -f2-)
  case "$v" in 1) echo "1";; "") echo "пусто";; *) echo "другое";; esac
}
primenen() { python3 -I -B -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["sha"])' "$APPLIED" 2>/dev/null || true; }
vypusk_s_signalom() { local t src; t=$(primenen); [ -n "$t" ] || return 1; src=$(as_who git -C "$REPO" show "$t:$KOD_FILE" 2>/dev/null) || return 1; [[ "$src" == *STEND_SOSTOYANIE* ]]; }
compose_est() { [ -f "$COMPOSE" ] && grep -qF -- "      - $IMYA=\${$IMYA:-}" "$COMPOSE"; }
app_zdorov() { as_stend "$STEND_SH" zdorove </dev/null >/dev/null 2>&1; }
zhdat_zdorovya() { local i; for i in $(seq 1 24); do app_zdorov && return 0; sleep "${SOST_PAUZA_S:-5}"; done; return 1; }
signal_seychas() {   # → «labItems=N shops=M» | «блока stend нет» | «не читается»; тело /api/health изнутри app, без ключа и ссылки
  local body
  body=$(as_stend "$STEND_SH" zdorove </dev/null 2>/dev/null) || { echo "не читается"; return 0; }
  printf '%s' "$body" | python3 -I -B -c '
import json, sys
try:
    d = json.loads(sys.stdin.read())
except ValueError:
    print("не читается"); sys.exit(0)
s = d.get("stend") if isinstance(d, dict) else None
if not isinstance(s, dict):
    print("блока stend нет")
else:
    print("labItems=%s shops=%s" % (s.get("labItems"), s.get("shops")))
'
}
zapisat() {   # $1 = 1 | пусто; stend.env: заменить или дописать (с переводом строки, если файл кончается без него); прочее не трогаем
  local v="$1"
  if grep -q "^$IMYA=" "$ENVF"; then
    as_stend sed -i "s/^$IMYA=.*/$IMYA=$v/" "$ENVF"
  else
    [ -z "$(tail -c1 "$ENVF")" ] || as_stend sh -c 'echo >> "$1"' _ "$ENVF"
    as_stend sh -c 'echo "$1=$2" >> "$3"' _ "$IMYA" "$v" "$ENVF"
  fi
}
bekap() { mkdir -p "$BAK"; chmod 700 "$BAK"; cp -p "$ENVF" "$BAK/stend.env"; ok "бэкап stend.env: $BAK/stend.env (root, 700; не печатать)"; }

proverit() {
  log "== что есть сейчас (stend.env целиком не печатается)"
  log "  stend.env: $IMYA = $(znachenie)"
  if compose_est; then log "  compose стенда в /opt: строка $IMYA есть"; else log "  compose стенда в /opt: строки $IMYA НЕТ — сначала лист Г1: sudo bash ~/remlab-logs/T-20261222-z101-stend/sudo-g1-ustanovka.sh proba, затем ustanovit"; fi
  if vypusk_s_signalom; then log "  выпуск стенда $(primenen | cut -c1-9): код сигнала ($KOD_FILE) внутри"; else log "  выпуск стенда $(primenen | cut -c1-9): кода сигнала нет — выпустить стенд на свежий main"; fi
  if app_zdorov; then log "  /api/health изнутри app сейчас: $(signal_seychas)"; else log "  app не отвечает здоровьем (stend.sh zdorove)"; fi
}

proverit_posle() {   # $1 = vkl | otkl
  local s; s=$(signal_seychas)
  if [ "$1" = vkl ]; then
    case "$s" in
      labItems=*)
        ok "/api/health отдаёт блок stend: $s"
        case "$s" in
          *labItems=0*|*shops=0*|*labItems=-1*|*shops=-1*) log "  внимание: ноль или -1 — это правда о данных стенда, а не поломка включения: сторож напишет ❗ «пусто / не читается»";;
        esac;;
      *) fail "после включения /api/health без числовых полей stend ($s) — смотреть compose/выпуск; откат: sudo bash $0 otkat";;
    esac
  else
    case "$s" in
      "блока stend нет") ok "блока stend в /api/health нет (сигнал выключен)";;
      *) fail "после отката /api/health всё ещё отвечает: $s";;
    esac
  fi
}

case "$MODE" in
  proba)
    proverit
    log "== vypolnit сделает: ${IMYA}=1 в stend.env (бэкап рядом) → stend.sh obnovit app → проверит, что сторож увидит числа; otkat вернёт пустое значение"
    ;;
  vypolnit)
    log "== 0. условия"
    compose_est || fail "в compose стенда (/opt) нет строки $IMYA — без неё имя до приложения не дойдёт: лист Г1 (sudo-g1-ustanovka.sh proba → ustanovit) и повторить"
    vypusk_s_signalom || fail "применённый выпуск стенда без кода сигнала ($KOD_FILE) — влить в main и выпустить стенд, потом повторить"
    [ -f "$ENVF" ] || fail "нет $ENVF"
    app_zdorov || fail "app стенда не отвечает здоровьем — сперва поднять стенд (stend.sh zapusk)"
    ok "строка в compose есть, код в выпуске есть, app здоров"
    log "== 1. бэкап"
    bekap
    log "== 2. $IMYA=1 в stend.env (было: $(znachenie))"
    zapisat 1
    [ "$(znachenie)" = 1 ] || fail "запись не удалась (стало: $(znachenie)); бэкап: $BAK/stend.env"
    ok "в stend.env: $IMYA = 1"
    log "== 3. stend.sh obnovit app"
    as_stend "$STEND_SH" obnovit app </dev/null || fail "obnovit app не прошёл (бэкап: $BAK/stend.env; откат: sudo bash $0 otkat)"
    zhdat_zdorovya || fail "app не стал здоровым после obnovit (откат: sudo bash $0 otkat)"
    log "== 4. проверка"
    proverit_posle vkl
    log "готово. Сторож (stend_dostupnost.py) на очередном замере напишет в ХОД числа; откат: sudo bash $0 otkat"
    ;;
  otkat)
    log "== откат: $IMYA пусто (было: $(znachenie))"
    [ -f "$ENVF" ] || fail "нет $ENVF"
    if grep -q "^$IMYA=" "$ENVF"; then
      bekap
      zapisat ""
      [ "$(znachenie)" = "пусто" ] || fail "запись не удалась (стало: $(znachenie)); бэкап: $BAK/stend.env"
      ok "в stend.env: $IMYA пусто (строку не удаляем)"
    else
      ok "строки $IMYA в stend.env и не было — менять нечего"
    fi
    log "== obnovit app"
    as_stend "$STEND_SH" obnovit app </dev/null || fail "obnovit app не прошёл (бэкап: $BAK/stend.env)"
    zhdat_zdorovya || fail "app не стал здоровым после obnovit"
    proverit_posle otkl
    log "откат сделан: сторож на очередном замере напишет «нет сигнала о данных (STEND_SOSTOYANIE выключен)»"
    ;;
esac
