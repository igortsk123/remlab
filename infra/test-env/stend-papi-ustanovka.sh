#!/usr/bin/env bash
# Z120 · второй воркер стенда `papi-stend` (задания партнёров API) — одной командой по листу `infra/test-env/stend-papi-sudo.md`.
# Запускает ДИРЕКТОР: sudo bash infra/test-env/stend-papi-ustanovka.sh <режим>   (из учётки pakar). Журнал: $LOG (ниже).
# Режимы:
#   proverka — по умолчанию; ничего не меняет. Раздел «Без sudo» листа (п. 1–3): выпуск app стенда и код воркера не старее ЦЕЛИ,
#              первый воркер поставлен (юнит, env, drop-in, код), а также что уже сделано из шагов 1–5 и что сделает vkl.
#   vkl      — 0) если app стенда или код воркера старее ЦЕЛИ — пересборка теми же листами, которыми ставили стенд
#              (`sudo-stend-primenit-g1.sh vypolnit <ЦЕЛЬ>`, затем `sudo-stend-worker-kod.sh postavit <применённый SHA>`);
#              0в) файлы Г1 в /opt (compose — из него app берёт TRIAL_OWN_KEY и PARTNER_API) ≠ применённому выпуску → лист Г1
#              `sudo-g1-ustanovka.sh ustanovit` (копия infra/test-env/stend-g1-ustanovka.sh; 25.12: без этого app остался без обоих имён);
#              1) токен papi-stend; 2) env-papi; 3) папка; 4) stend.env: TRIAL_WORKER_TOKENS += papi-stend, TRIAL_OWN_KEY, PARTNER_API=1 →
#              `stend.sh obnovit app`; 5) юнит remlab-stend-papi + копии drop-in первого воркера, daemon-reload. После каждого шага — проверка.
#              Повторный запуск безопасен: сделанное не переделывает, ключи не меняет. Воркер НЕ запускает.
#   pusk     — запустить remlab-stend-papi и проверить журнал (нет 401/403/409, служба active).
#   otkat    — остановить remlab-stend-papi; из stend.env убрать papi-stend и строки, которые добавил vkl (бэкап — до правки);
#              юнит, drop-in, env-papi, токен и папку — mv в $BAK (root, 700). Первый воркер, app-выпуск, базу не трогает.
# Секреты (токен, TRIAL_OWN_KEY, ключ шлюза из env первого воркера) на экран и в журнал не выводятся: только имена, длины и отпечаток
# токена `papi-stend=<sha256>` (то же, что лежит в TRIAL_WORKER_TOKENS). Ничего не удаляет (rm нет), процессов не убивает.
# Временные файлы — в $STAVKA (root, 700), не из трубы: `install` из /dev/stdin на pakardev не работает.
set -euo pipefail
cd /

MODE="${1:-proverka}"
TS=$(date +%Y%m%d-%H%M%S)-$$   # с номером процесса: vkl и otkat в одну секунду не пишут в одну папку бэкапа
TSEL=7032cec40b85e0e952a3f7a9b244947871747612   # main: TRIAL_OWN_KEY в compose стенда (c13370b5c), отказ партнёру timeout, «за сутки» 24 ч
POTOLOK=ad81f5b996af2b6649077dbe1bdf5ada8d97441c # main: потолок ожидания в воркере (тревога директору)

# Пути. В проде скрипта (sudo) переопределить нельзя: sudo чистит окружение, а без PAPI_TEST=1 переменные ниже не читаются.
if [ "${PAPI_TEST:-0}" = 1 ]; then K="${PAPI_KOREN:?PAPI_TEST=1 без PAPI_KOREN}"; else K=""; fi
REPO=$K/home/pakar/igor/remlab
LOGDIR=$K/home/pakar/remlab-logs/T-20261223-partner-api
LOG=$LOGDIR/stend-papi-ustanovka.log
STAVKA=$LOGDIR/stavka
Z101=$K/home/pakar/remlab-logs/T-20261222-z101-stend
PRIMENIT=$Z101/sudo-stend-primenit-g1.sh
WKOD=$Z101/sudo-stend-worker-kod.sh
USTG1=$Z101/sudo-g1-ustanovka.sh                 # лист Г1: proba — код 0 «/opt = выпуск», 3 «есть что ставить»
STEND=$K/mnt/test-sreda/stend
ENVF=$STEND/stend.env
APPLIED=$STEND/state/applied.json
STEND_SH=$K/opt/remlab-test/infra/test-env/stend.sh
ETC=$K/etc/remlab-stend-worker
WENV=$ETC/env
PENV=$ETC/env-papi
PTOK=$ETC/token-papi
SYSD=$K/etc/systemd/system
U1=remlab-stend-worker
U2=remlab-stend-papi
WOPT=$K/opt/remlab-stend-worker
W=$STEND/worker
PS=/mnt/test-sreda/stend/worker/papi             # папка второго воркера, как её видит служба (пишется в env-papi)
P=$K$PS
TOKEN_NEW=$REPO/tools/ops/worker-token-new.sh
BAK=$K/opt/remlab-test/bak-papi-$TS
BAK_P=$K/mnt/test-sreda/bak-papi-$TS             # otkat: папка papi (может быть большой) — на тот же диск /mnt/test-sreda, не на корень
DOBAVLENO=$K/opt/remlab-test/papi-dobavleno.txt   # какие строки stend.env добавил vkl (для otkat); root, 600
SVC_USER=remlab-stend-worker
ST_USER=remlab-test

if [ "${PAPI_TEST:-0}" != 1 ]; then
  [ "$(id -u)" -eq 0 ] || { echo "ОТКАЗ: через sudo"; exit 1; }
  WHO="${SUDO_USER:-}"
  if [ -z "$WHO" ] || [ "$WHO" = root ]; then echo "ОТКАЗ: нужен SUDO_USER (sudo bash <файл> <режим> из учётки pakar)"; exit 1; fi
else
  WHO=$(id -un)
fi
case "$MODE" in proverka|vkl|pusk|otkat) ;; *) echo "ОТКАЗ: режим proverka | vkl | pusk | otkat"; exit 1;; esac

mkdir -p "$LOGDIR"
exec > >(tee -a "$LOG") 2>&1
trap 'chown "$WHO" "$LOG" 2>/dev/null || true' EXIT
log() { printf '%s %s\n' "$(date '+%F %T')" "$*"; }
fail() { log "ОТКАЗ: $*"; exit 1; }
ok() { log "  ок: $*"; }
plokho=0
ploho() { log "  ОШИБКА: $*"; plokho=1; }
krasno_stop() { [ "$plokho" = 0 ] || fail "$1 красный — дальше не иду (сделанное до него: sudo bash $0 otkat; бэкап stend.env — $BAK)"; }

# в тесте владельцев не меняем и чужим пользователем не ходим (заглушки systemctl/journalctl/git — в PATH теста)
own()  { [ "${PAPI_TEST:-0}" = 1 ] || chown "$@"; }
inst() { if [ "${PAPI_TEST:-0}" = 1 ]; then local a=() s=0; for x in "$@"; do if [ $s = 1 ]; then s=0; continue; fi; case $x in -o|-g) s=1;; *) a+=("$x");; esac; done; install "${a[@]}"; else install "$@"; fi; }
as_who() { if [ "${PAPI_TEST:-0}" = 1 ]; then "$@"; else sudo -n -u "$WHO" "$@"; fi; }
as_stend() {
  if [ "${PAPI_TEST:-0}" = 1 ]; then env TEST_ENV_DIR="$STEND" "$@"; return; fi
  sudo -n -u "$ST_USER" env -i HOME=/mnt/test-sreda/home TMPDIR=/mnt/test-sreda/tmp TEST_ENV_DIR="$STEND" \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin "$@"
}
predok() { as_who git -C "$REPO" merge-base --is-ancestor "$1" "$2" 2>/dev/null; }   # $1 — предок (или равен) $2
primenen() { python3 -I -B -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["sha"])' "$APPLIED" 2>/dev/null || true; }
kod_vorkera() { basename "$(readlink -f "$WOPT/current" 2>/dev/null || echo net)"; }
est()  { local n=0; [ -f "$2" ] && n=$(grep -c "^$1=." "$2" || true); echo "${n:-0}"; }   # 1 — имя задано непустым (значение не читаем)
imena() { cut -d= -f1 "$1" | grep -v '^#' | grep -v '^$' || true; }
zadanie_idet() { ps -u "$SVC_USER" -o args= 2>/dev/null | grep -E 'try_etazhi\.py|run_sb100|agent-fon' | grep -v grep | wc -l; }
otpechatok() { printf 'papi-stend=%s' "$(sha256sum < "$PTOK" | cut -d' ' -f1)"; }   # как печатает worker-token-new.sh: sha256 токена без перевода строки
stend_zapushchen() { as_stend "$STEND_SH" rabotaet >/dev/null 2>&1; }
opt_g1() { OPT_RC=0; OPT_TXT=$(bash "$USTG1" proba 2>&1) || OPT_RC=$?; }   # лист Г1 сам печатает только имена файлов, секретов в нём нет
# в env app (значения не печатаем) есть всё, что дал шаг 4: ключ владельца, API включён, токен papi-stend
# есть_в ТЕКСТ РЕГУЛЯРКА — строки текста окружены переводами строки, регулярка начинается с \n (вместо `printf | grep -q`: при `set -o pipefail` ранний выход grep -q
# давал printf SIGPIPE и «нет» — гонка под нагрузкой, на большом тексте всегда; here-string запрещён сторожем границ)
est_v() { [[ $'\n'"$1"$'\n' =~ $2 ]]; }
RE_KEY=$'\nTRIAL_OWN_KEY=[^\n]'; RE_API=$'\nPARTNER_API=1\n'; RE_TOK=$'\nTRIAL_WORKER_TOKENS=[^\n]*papi-stend='
app_gotov() { est_v "$1" "$RE_KEY" && est_v "$1" "$RE_API" && est_v "$1" "$RE_TOK"; }

log "=== воркер партнёров стенда papi-stend, режим $MODE, пользователь $WHO (секреты не печатаются)"
log "цель: $TSEL ($(as_who git -C "$REPO" log -1 --format='%cd %s' --date=format:'%d.%m %H:%M' "$TSEL" 2>/dev/null | cut -c1-90))"

# ---------- раздел «Без sudo» листа (п. 1–3) ----------
proverit_osnovu() {
  log "== основа (лист «Без sudo», п. 1–3)"
  TEK=$(primenen)
  if [ -z "$TEK" ]; then APP_OK=0; ploho "не прочитан $APPLIED — какой выпуск на стенде, неизвестно"
  elif predok "$TSEL" "$TEK"; then APP_OK=1; ok "1. app стенда: $TEK — не старее цели"
  else APP_OK=0; log "  1. app стенда: $TEK — СТАРЕЕ цели (нужна пересборка: $PRIMENIT vypolnit $TSEL)"; fi
  if [ ! -f "$USTG1" ]; then OPT_OK=0; ploho "1б. нет $USTG1 — файлы Г1 в /opt (compose) проверить и поставить нечем"
  else
    opt_g1
    case "$OPT_RC" in
      0) OPT_OK=1; ok "1б. файлы Г1 в /opt (compose тоже) = применённому выпуску";;
      3) OPT_OK=0; log "  1б. файлы Г1 в /opt не от применённого выпуска ($(printf '%s\n' "$OPT_TXT" | grep -o 'отличаются от выпуска.*' | cut -c1-220)) — vkl поставит: $USTG1 ustanovit";;
      *) OPT_OK=0; if [ "$APP_OK" = 1 ]; then ploho "1б. лист Г1 proba rc=$OPT_RC: $(printf '%s\n' "$OPT_TXT" | grep 'ОТКАЗ' | tail -n 1 | cut -c1-220)"
         else log "  1б. лист Г1 proba rc=$OPT_RC (app старее цели — проверю после пересборки)"; fi;;
    esac
  fi
  local f; for f in "$SYSD/$U1.service" "$WENV"; do [ -f "$f" ] && ok "2. есть $f" || ploho "2. нет $f — сперва первый воркер (stend-worker-povtor-sudo.md)"; done
  [ -d "$SYSD/$U1.service.d" ] && ok "2. drop-in первого воркера: $(ls "$SYSD/$U1.service.d" | grep -c '\.conf$') шт." || log "  2. у первого воркера нет drop-in — копировать нечего"
  [ -d "$STEND/zapisi" ] && ok "2. записи v17 на месте" || log "  2. нет $STEND/zapisi (нужны только в режиме повтора записи)"
  KOD=$(kod_vorkera)
  if [ "$KOD" = net ]; then KOD_OK=0; ploho "3. нет $WOPT/current"
  elif predok "$POTOLOK" "$KOD" && predok "$TSEL" "$KOD"; then KOD_OK=1; ok "3. код воркеров: $KOD — не старее цели"
  else KOD_OK=0; log "  3. код воркеров: $KOD — СТАРЕЕ цели (нет тревоги потолка ожидания): нужен $WKOD postavit <применённый SHA>"; fi
  log "  чтение листа у первого воркера: TRIAL_OPUS_PUT_FILE задан: $(est TRIAL_OPUS_PUT_FILE "$WENV"), ключ шлюза задан: $(est VERCEL_AI_GATEWAY_KEY "$WENV"), повтор записи: $(est TRIAL_POVTOR_ZAPISI "$WENV") — второй воркер возьмёт то же"
  log "  задания у воркеров сейчас: $(zadanie_idet) процессов чтения"
}

sostoyanie() {
  log "== что уже сделано (шаги 1–5)"
  log "  1. токен $PTOK: $([ -f "$PTOK" ] && echo есть || echo нет)"
  log "  2. env-papi: $([ -f "$PENV" ] && echo есть || echo нет)"
  log "  3. папка $P: $([ -d "$P" ] && echo есть || echo нет)"
  if [ -f "$ENVF" ]; then
    log "  4. stend.env: papi-stend в TRIAL_WORKER_TOKENS: $(grep -c '^TRIAL_WORKER_TOKENS=.*papi-stend=' "$ENVF" || true), dev-stend: $(grep -c '^TRIAL_WORKER_TOKENS=.*dev-stend=' "$ENVF" || true), TRIAL_OWN_KEY задан: $(est TRIAL_OWN_KEY "$ENVF"), PARTNER_API=1: $(grep -c '^PARTNER_API=1$' "$ENVF" || true)"
  else ploho "4. нет $ENVF"; fi
  log "  5. юнит $U2: $([ -f "$SYSD/$U2.service" ] && echo есть || echo нет); активен: $(systemctl is-active "$U2" 2>/dev/null || true)"
}

# ---------- шаг 0: пересборка теми же листами ----------
shag0() {
  if [ "$APP_OK" = 0 ]; then
    [ -f "$PRIMENIT" ] || fail "0. нет $PRIMENIT — пересобрать стенд нечем"
    log "== 0а. app стенда старее цели → $PRIMENIT vypolnit $TSEL (ждёт применения до 25 мин; ночью 01:10–05:10 по Лондону откажет)"
    bash "$PRIMENIT" vypolnit "$TSEL" || log "  лист применения rc=$? (красный Г1 по env прода — не помеха; ниже проверяю сам выпуск)"
    TEK=$(primenen)
    predok "$TSEL" "$TEK" && ok "0а. app стенда теперь $TEK" || fail "0а. app стенда всё ещё $TEK — дальше не иду"
    opt_g1; [ "$OPT_RC" = 0 ] && OPT_OK=1 || OPT_OK=0
  fi
  if [ "$OPT_OK" = 0 ]; then
    log "== 0в. файлы Г1 в /opt не от применённого выпуска $TEK → $USTG1 ustanovit (compose, из которого app берёт имена шага 4)"
    bash "$USTG1" ustanovit || log "  лист Г1 rc=$? (красный Г1 по другой проверке, например env прода, — не помеха; ниже сверяю сами файлы)"
    opt_g1
    [ "$OPT_RC" = 0 ] && { OPT_OK=1; ok "0в. файлы Г1 в /opt = выпуску $TEK"; } || fail "0в. файлы Г1 в /opt всё ещё не от выпуска (proba rc=$OPT_RC) — дальше не иду, app не трогаю"
  fi
  if [ "$KOD_OK" = 0 ]; then
    [ -f "$WKOD" ] || fail "0. нет $WKOD"
    log "== 0б. код воркеров старее цели → $WKOD postavit $TEK (перезапустит первый воркер; при задании в работе откажет)"
    bash "$WKOD" postavit "$TEK" || fail "0б. лист кода воркера rc=$? — дальше не иду"
    KOD=$(kod_vorkera)
    predok "$TSEL" "$KOD" && ok "0б. код воркеров: $KOD" || fail "0б. код воркеров всё ещё $KOD"
  fi
}

# ---------- шаг 1: токен ----------
shag1() {
  log "== 1. токен papi-stend"
  if [ -f "$PTOK" ]; then log "  токен уже есть — не меняю"
  else
    [ -f "$TOKEN_NEW" ] || fail "1. нет $TOKEN_NEW"
    ( umask 077; bash "$TOKEN_NEW" papi-stend "$PTOK" >/dev/null ) || fail "1. токен не создан"
  fi
  own root:"$SVC_USER" "$PTOK"; chmod 640 "$PTOK"
  [ "$(wc -c < "$PTOK")" -ge 40 ] && ok "1. токен: $(wc -c < "$PTOK") знаков, права $(stat -c '%a' "$PTOK"); отпечаток: $(otpechatok)" || ploho "1. токен короче 40 знаков"
}

# ---------- шаг 2: env-papi ----------
PEREOPR='^(TRIAL_WORKER_ID|TRIAL_WORKER_TOKEN|TRIAL_WORKER_LANE|TRIAL_WORK_DIR|TRIAL_FAKTURA_DIR|UCHETKI_LOG|TMPDIR|TRIAL_TREVOGA_FILE)='
shag2() {
  log "== 2. окружение $PENV (копия $WENV; свои имя, токен, папки)"
  if [ -f "$PENV" ]; then log "  env-papi уже есть — пересобираю из env первого воркера (токен тот же)"; cp -p "$PENV" "$BAK/env-papi.do" 2>/dev/null || true; fi
  # пишем прямо в /etc (перенаправление root, не install из трубы); права — до записи значения
  ( umask 027; : > "$PENV.novyj" )
  own root:"$SVC_USER" "$PENV.novyj"; chmod 640 "$PENV.novyj"
  grep -v -E "$PEREOPR" "$WENV" > "$PENV.novyj" || true
  {
    echo "TRIAL_WORKER_ID=papi-stend"
    echo "TRIAL_WORKER_LANE=partner"
    printf 'TRIAL_WORKER_TOKEN=%s\n' "$(cat "$PTOK")"
    echo "TRIAL_WORK_DIR=$PS/trial"
    echo "TRIAL_FAKTURA_DIR=$PS/faktura"
    echo "UCHETKI_LOG=$PS/uchetki.jsonl"
    echo "TMPDIR=$PS/tmp"
    echo "TRIAL_TREVOGA_FILE=$PS/trevogi-direktora.log"
  } >> "$PENV.novyj"
  mv -f "$PENV.novyj" "$PENV"
  local dubli; dubli=$(imena "$PENV" | sort | uniq -d | tr '\n' ' ')
  [ -z "$dubli" ] && ok "2. имя не задано дважды" || ploho "2. имена дважды: $dubli"
  [ "$(grep -c -E '^(TRIAL_WORKER_ID=papi-stend|TRIAL_WORKER_LANE=partner|TRIAL_WORKER_TOKEN=.)' "$PENV")" = 3 ] && ok "2. papi-stend, partner, токен — на месте" || ploho "2. нет одной из строк papi-stend / partner / токен"
  [ "$(stat -c '%a' "$PENV")" = 640 ] && ok "2. права 640" || ploho "2. права $(stat -c '%a' "$PENV")"
  local lish; lish=$(comm -3 <(imena "$WENV" | grep -v -E "${PEREOPR%=}" | sort -u) <(imena "$PENV" | grep -v -E "${PEREOPR%=}" | sort -u) | tr -d '\t' | tr '\n' ' ')
  [ -z "$lish" ] && ok "2. прочие имена — как у первого воркера ($(imena "$PENV" | wc -l) имён)" || ploho "2. расходятся с первым воркером: $lish"
}

# ---------- шаг 3: папка ----------
shag3() {
  log "== 3. папка $P"
  local d; for d in "$P" "$P/trial" "$P/faktura" "$P/tmp"; do inst -d -o "$SVC_USER" -g "$SVC_USER" -m 700 "$d"; done
  [ "$(stat -c '%a' "$P")" = 700 ] && [ -d "$P/trial" ] && [ -d "$P/tmp" ] && [ -d "$P/faktura" ] && ok "3. папки на месте, 700" || ploho "3. папки или права не те"
}

# ---------- шаг 4: stend.env ----------
dobavleno() { printf '%s\n' "$1" >> "$DOBAVLENO"; chmod 600 "$DOBAVLENO"; }
shag4() {
  log "== 4. stend.env: токен на сервере, ключ владельца стенда, API включён"
  [ -f "$ENVF" ] || fail "4. нет $ENVF"
  inst -d -m 700 -o root -g root "$BAK"
  inst -m 600 -o root -g root "$ENVF" "$BAK/stend.env"
  log "  бэкап stend.env: $BAK/stend.env"
  local izm=0 str; str=$(otpechatok)
  if [ "$(grep -c '^TRIAL_WORKER_TOKENS=' "$ENVF" || true)" != 1 ]; then fail "4. в stend.env не одна строка TRIAL_WORKER_TOKENS — правлю только одну, не угадываю"; fi
  if grep -q '^TRIAL_WORKER_TOKENS=.*papi-stend=' "$ENVF"; then
    grep -q "^TRIAL_WORKER_TOKENS=.*$str\(,\|$\)" "$ENVF" && log "  papi-stend уже в TRIAL_WORKER_TOKENS (тот же отпечаток)" || fail "4. в TRIAL_WORKER_TOKENS другой papi-stend (токен меняли?) — разобрать руками"
  else
    as_stend sed -i "s/^TRIAL_WORKER_TOKENS=.*/&,$str/" "$ENVF"; izm=1; log "  TRIAL_WORKER_TOKENS += $str"
  fi
  if [ "$(est TRIAL_OWN_KEY "$ENVF")" -ge 1 ]; then log "  TRIAL_OWN_KEY уже задан — не меняю"
  else
    as_stend sed -i '/^TRIAL_OWN_KEY=$/d' "$ENVF"
    # свой ключ стенда: 48 знаков hex; значение — только в файл, в журнал не попадает
    as_stend sh -c 'printf "TRIAL_OWN_KEY=%s\n" "$(openssl rand -hex 24)" >> "$1"' sh "$ENVF"; izm=1; dobavleno TRIAL_OWN_KEY; log "  TRIAL_OWN_KEY добавлен (свой ключ стенда, 48 знаков)"
  fi
  if grep -q '^PARTNER_API=1$' "$ENVF"; then log "  PARTNER_API=1 уже стоит"
  else
    as_stend sed -i '/^PARTNER_API=/d' "$ENVF"; as_stend sh -c 'printf "PARTNER_API=1\n" >> "$1"' sh "$ENVF"; izm=1; dobavleno PARTNER_API; log "  PARTNER_API=1 добавлен"
  fi
  [ "$(grep -c '^TRIAL_WORKER_TOKENS=.*dev-stend=' "$ENVF" || true)" = 1 ] && ok "4. dev-stend в TRIAL_WORKER_TOKENS на месте" || ploho "4. dev-stend нет в TRIAL_WORKER_TOKENS (первый воркер получит 401)"
  [ "$(grep -c '^TRIAL_WORKER_TOKENS=.*papi-stend=' "$ENVF")" = 1 ] && ok "4. papi-stend в TRIAL_WORKER_TOKENS" || ploho "4. papi-stend нет в TRIAL_WORKER_TOKENS"
  [ "$(grep '^TRIAL_OWN_KEY=' "$ENVF" | tail -n 1 | cut -d= -f2- | tr -d '\n' | wc -c)" -ge 32 ] && ok "4. TRIAL_OWN_KEY ≥ 32 знаков" || ploho "4. TRIAL_OWN_KEY короче 32 знаков"
  [ "$(stat -c '%a' "$ENVF")" = 600 ] && ok "4. stend.env 600" || ploho "4. stend.env права $(stat -c '%a' "$ENVF")"
  krasno_stop "шаг 4 (stend.env; app не перезапускаю)"
  if stend_zapushchen; then
    # app пересоздаю, если stend.env менял ИЛИ app ещё без имён шага 4 (25.12: первый vkl пересоздал app со старым compose —
    # повтор с готовым stend.env без этой проверки app бы не тронул)
    local vals nado="$izm"; vals=$(as_stend "$STEND_SH" env-app 2>/dev/null || true)
    if [ "$nado" = 0 ] && ! app_gotov "$vals"; then nado=1; log "  stend.env уже готов, но в app нет TRIAL_OWN_KEY, PARTNER_API=1 или papi-stend — пересоздаю app"; fi
    if [ "$nado" = 1 ]; then
      local rc=0; as_stend "$STEND_SH" obnovit app || rc=$?
      [ "$rc" = 0 ] && ok "4. stend.sh obnovit app" || ploho "4. stend.sh obnovit app rc=$rc"
      vals=$(as_stend "$STEND_SH" env-app 2>/dev/null || true)
    fi
    est_v "$vals" "$RE_KEY" && ok "4. в app есть TRIAL_OWN_KEY" || ploho "4. в app нет TRIAL_OWN_KEY (compose в /opt без этого имени? ставит $USTG1 ustanovit)"
    est_v "$vals" "$RE_TOK" && ok "4. в app TRIAL_WORKER_TOKENS с papi-stend" || ploho "4. в app TRIAL_WORKER_TOKENS без papi-stend"
    est_v "$vals" "$RE_API" && ok "4. в app PARTNER_API=1" || ploho "4. в app нет PARTNER_API=1 (compose в /opt без этого имени? ставит $USTG1 ustanovit)"
    unset vals
  else log "  стенд остановлен — app подхватит stend.env при запуске"; fi
}

# ---------- шаг 5: юнит и drop-in ----------
shag5() {
  log "== 5. юнит $U2 — копия $U1 (своё окружение и рабочая папка) + копии drop-in"
  mkdir -p "$STAVKA"; chmod 700 "$STAVKA"; own root:root "$STAVKA"
  sed -e "s|^Description=.*|Description=$U2: воркер партнёров API стенда (копия $U1)|" \
      -e "s|^EnvironmentFile=.*|EnvironmentFile=/etc/remlab-stend-worker/env-papi|" \
      -e "s|^WorkingDirectory=.*|WorkingDirectory=/mnt/test-sreda/stend/worker/papi|" \
      "$SYSD/$U1.service" > "$STAVKA/$U2.service"
  inst -m 644 -o root -g root "$STAVKA/$U2.service" "$SYSD/$U2.service"
  local n; n=$(diff "$SYSD/$U1.service" "$SYSD/$U2.service" | grep -c '^>' || true)
  [ "$n" = 3 ] && ok "5. юнит отличается ровно 3 строками (Description, EnvironmentFile, WorkingDirectory)" || ploho "5. юнит отличается $n строками (ждали 3)"
  grep -q '^\[Install\]' "$SYSD/$U2.service" && ploho "5. в юните есть [Install] — включился бы сам" || ok "5. без [Install]: сам не стартует"
  if [ -d "$SYSD/$U1.service.d" ]; then
    inst -d -m 755 -o root -g root "$SYSD/$U2.service.d"
    local f; for f in "$SYSD/$U1.service.d"/*.conf; do [ -f "$f" ] && inst -m 644 -o root -g root "$f" "$SYSD/$U2.service.d/$(basename "$f")"; done
    local raz; raz=$(diff -r "$SYSD/$U1.service.d" "$SYSD/$U2.service.d" 2>&1 | head -3 | tr '\n' ' ')
    [ -z "$raz" ] && ok "5. drop-in как у первого воркера: $(ls "$SYSD/$U2.service.d" | grep -c '\.conf$') шт. (снимок чтения, сеть к шлюзу)" || ploho "5. drop-in расходятся: $raz"
  fi
  systemctl daemon-reload && ok "5. daemon-reload" || ploho "5. daemon-reload"
  log "  юнит НЕ запущен: sudo bash $0 pusk"
}

# ---------- режимы ----------
case "$MODE" in
proverka)
  proverit_osnovu; sostoyanie
  log "что сделает vkl: $([ "$APP_OK" = 0 ] && echo "пересборка app; ")$([ "$OPT_OK" = 0 ] && echo "файлы Г1 в /opt; ")$([ "$KOD_OK" = 0 ] && echo "код воркеров; ")шаги 1–5 (сделанное не переделывает, ключи не меняет)"
  log "=== proverka: ничего не менял"
  ;;
vkl)
  proverit_osnovu
  [ -f "$SYSD/$U1.service" ] && [ -f "$WENV" ] || fail "нет первого воркера — дальше не иду"
  [ "$(systemctl is-active "$U2" 2>/dev/null || true)" = active ] && fail "$U2 уже работает — сперва otkat или stop"
  inst -d -m 700 -o root -g root "$BAK"
  krasno_stop "основа"
  shag0; krasno_stop "шаг 0"
  shag1; krasno_stop "шаг 1"
  shag2; krasno_stop "шаг 2"
  shag3; krasno_stop "шаг 3"
  shag4; krasno_stop "шаг 4"
  shag5; krasno_stop "шаг 5"
  sostoyanie
  [ "$plokho" = 0 ] && log "=== vkl: шаги 1–5 зелёные. Запуск: sudo bash $0 pusk" || { log "=== vkl: есть ОШИБКИ выше — не запускать, разобрать"; exit 1; }
  ;;
pusk)
  [ -f "$SYSD/$U2.service" ] || fail "нет юнита $U2 — сперва vkl"
  systemctl start "$U2" || fail "$U2 не стартовал"
  sleep "${PAPI_ZHDAT_S:-20}"
  [ "$(systemctl is-active "$U2" 2>/dev/null || true)" = active ] && ok "$U2 active" || ploho "$U2 не active"
  # строки, где может стоять секрет, в вывод не берём (токен, ключ, Bearer, пароль, секрет)
  zh=$(journalctl -u "$U2" -n 40 --no-pager -o cat 2>/dev/null | grep -v -i -E 'token|key|bearer|authorization|passw|secret|sekret' || true)
  est_v "$zh" $'[^0-9A-Za-z_](401|403)[^0-9A-Za-z_]' && ploho "в журнале 401/403 — токен не принят (TRIAL_WORKER_TOKENS в app?)" || ok "нет 401/403"
  est_v "$zh" 'worker_instance_conflict' && ploho "409 worker_instance_conflict — второй экземпляр papi-stend?" || ok "нет 409"
  log "последние строки журнала: $(printf '%s\n' "$zh" | tail -n 4 | cut -c1-200 | tr '\n' '|')"
  [ "$plokho" = 0 ] && log "=== pusk: $U2 работает" || { log "=== pusk: есть ОШИБКИ — откат: sudo bash $0 otkat"; exit 1; }
  ;;
otkat)
  inst -d -m 700 -o root -g root "$BAK"
  if [ "$(systemctl is-active "$U2" 2>/dev/null || true)" = active ]; then
    systemctl stop "$U2" || fail "$U2 не остановился — файлы под работающей службой не трогаю"
    [ "$(systemctl is-active "$U2" 2>/dev/null || true)" = active ] && fail "$U2 всё ещё active — файлы не трогаю"
    ok "$U2 остановлен"
  fi
  if [ -f "$ENVF" ]; then
    inst -m 600 -o root -g root "$ENVF" "$BAK/stend.env"
    log "  бэкап stend.env: $BAK/stend.env"
    izm=0
    if grep -q '^TRIAL_WORKER_TOKENS=.*papi-stend=' "$ENVF"; then
      as_stend sed -i -E '/^TRIAL_WORKER_TOKENS=/{s/,papi-stend=[0-9a-f]{64}//g; s/=papi-stend=[0-9a-f]{64},?/=/}' "$ENVF"; izm=1
    fi
    if [ -f "$DOBAVLENO" ]; then
      for n in $(sort -u "$DOBAVLENO"); do as_stend sed -i "/^$n=/d" "$ENVF"; izm=1; log "  убрана строка $n (добавлял vkl)"; done
      mv -f "$DOBAVLENO" "$BAK/papi-dobavleno.txt"
    fi
    [ "$(grep -c 'papi-stend=' "$ENVF" || true)" = 0 ] && ok "papi-stend в stend.env нет" || ploho "papi-stend остался в stend.env"
    [ "$(grep -c '^TRIAL_WORKER_TOKENS=.*dev-stend=' "$ENVF" || true)" = 1 ] && ok "dev-stend на месте" || ploho "dev-stend пропал"
    if [ "$izm" = 1 ] && stend_zapushchen; then rc=0; as_stend "$STEND_SH" obnovit app || rc=$?; [ "$rc" = 0 ] && ok "stend.sh obnovit app" || ploho "obnovit app rc=$rc"; fi
  fi
  for f in "$SYSD/$U2.service" "$SYSD/$U2.service.d" "$PENV" "$PTOK"; do
    [ -e "$f" ] && { mv "$f" "$BAK/" && log "  $f → $BAK/"; }
  done
  if [ -e "$P" ]; then inst -d -m 700 -o root -g root "$BAK_P"; mv "$P" "$BAK_P/" && log "  $P → $BAK_P/ (тот же диск)"; fi
  systemctl daemon-reload || true
  [ ! -e "$SYSD/$U2.service" ] && [ ! -e "$PTOK" ] && ok "юнит и токен убраны (в $BAK)" || ploho "юнит или токен остались"
  [ -f "$SYSD/$U1.service" ] && [ -f "$WENV" ] && ok "первый воркер не тронут" || ploho "первого воркера нет!"
  [ "$plokho" = 0 ] && log "=== otkat готов; файлы — в $BAK и $BAK_P (root, 700)" || { log "=== otkat: есть ОШИБКИ выше"; exit 1; }
  ;;
esac
