#!/usr/bin/env bash
# Z148 · бот кабинета на закрытом стенде: код входа приходит в Telegram. Запускает ДИРЕКТОР: sudo bash infra/test-env/stend-lk-bot-sudo.sh <режим> (из учётки pakar).
# Контейнеры стенда без выхода наружу, поэтому токен бота в контейнер НЕ кладём: сервер пишет исходящие в файл (LK_TG_OUTBOX), а мост
# `lk-tg-most.py` (служба remlab-stend-lk-most на машине; токен — только в /etc/remlab-lk-most/token) шлёт их в Telegram и приносит /start и контакты (getUpdates).
# Режимы:
#   proba    — по умолчанию; ничего не меняет: что уже есть (имена в stend.env, токен, юнит), есть ли в выпуске стенда код ящика (LK_TG_OUTBOX в $OUTBOX_FILE применённого выпуска).
#   vypolnit — 0) выпуск стенда содержит код ящика (LK_TG_OUTBOX в $OUTBOX_FILE), иначе ОТКАЗ (без него переменные бесполезны); 1) бэкап stend.env; 2) дописать только отсутствующие
#              LK_TG_OUTBOX, LK_TG_BOT, LK_TG_WEBHOOK_SECRET (случайный; LK_TG_TOKEN в stend.env не кладём); 3) токен в /etc/remlab-lk-most/token (640 root:remlab-test);
#              4) мост в /opt/remlab-test/infra/test-env/ и юнит remlab-stend-lk-most (на 240 мин, сам выходит); 5) `stend.sh obnovit app`, ждёт здоровья;
#              6) проверка: имена переменных в app есть (значения не печатаем), LK_TG_TOKEN в app нет, мост в журнале назвал бота. Повтор безопасен.
#   avtostart — (Z177, слово директора 29.12) мост живёт 1200 мин и сам поднимается вместе со стендом: юнит моста с `--minutes 1200`, в /etc/systemd/system — `remlab-test-start.service` (после подъёма стенда
#              05:15 стартует мост) и `remlab-test-stop.service` (в 01:05 мост останавливается) из этой папки репо (старые — в $BAK); работающий мост перезапускается (1200 мин с этого момента).
#              stend.env и токен не трогает; нужен установленный мост (vypolnit раньше). Повтор безопасен.
#   otkat    — остановить мост; из stend.env убрать ТОЛЬКО строки, которые добавил vypolnit (список — $DOBAVLENO); токен и юнит — mv в бэкап; `obnovit app`.
# Секретов на экране и в журнале нет: только имена, длины, «есть/нет». Ничего не удаляет (rm нет), процессов не убивает; убранное лежит в $BAK (root, 700).
set -euo pipefail
cd /

MODE="${1:-proba}"
TS=$(date +%Y%m%d-%H%M%S)-$$
OUTBOX_FILE=lib/lk/tg-bot.ts              # код «ящика исходящих»: без LK_TG_OUTBOX в этом файле выпуска app переменную не читает (проверка по содержимому, не по хешу коммита)
OUTBOX_PUT=/app/data/trial/lk-tg-outbox.jsonl
BOT_NAME=Remlabenter_bot
IMYA=(LK_TG_OUTBOX LK_TG_BOT LK_TG_WEBHOOK_SECRET)

if [ "${LKBOT_TEST:-0}" = 1 ]; then K="${LKBOT_KOREN:?LKBOT_TEST=1 без LKBOT_KOREN}"; else K=""; fi
REPO=$K/home/pakar/igor/remlab
SRC_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
LOGDIR=$K/home/pakar/remlab-logs/T-20261225-proverka/z148
LOG=$LOGDIR/stend-lk-bot-sudo.log
TOKSRC=$K/home/pakar/.config/remlab-kabinet-bot/token
STEND=$K/mnt/test-sreda/stend
ENVF=$STEND/stend.env
APPLIED=$STEND/state/applied.json
OPT=$K/opt/remlab-test/infra/test-env
STEND_SH=$OPT/stend.sh
ETC=$K/etc/remlab-lk-most
TOKF=$ETC/token
SYSD=$K/etc/systemd/system
UNIT=remlab-stend-lk-most
BAK=$K/opt/remlab-test/bak-lk-bot-$TS
DOBAVLENO=$K/opt/remlab-test/lk-bot-dobavleno.txt
ST_USER=remlab-test
MOST_MIN=1200                              # мост живёт 20 ч: подъём 05:15 (remlab-test-start) → 01:05 (remlab-test-stop гасит) с запасом

if [ "${LKBOT_TEST:-0}" != 1 ]; then
  [ "$(id -u)" -eq 0 ] || { echo "ОТКАЗ: через sudo"; exit 1; }
  WHO="${SUDO_USER:-}"
  { [ -z "$WHO" ] || [ "$WHO" = root ]; } && { echo "ОТКАЗ: нужен SUDO_USER (sudo bash <файл> <режим> из учётки pakar)"; exit 1; }
else
  WHO=$(id -un)
fi
case "$MODE" in proba|vypolnit|avtostart|otkat) ;; *) echo "ОТКАЗ: режим proba | vypolnit | avtostart | otkat"; exit 1;; esac

mkdir -p "$LOGDIR"
exec > >(tee -a "$LOG") 2>&1
trap 'chown "$WHO" "$LOG" 2>/dev/null || true' EXIT
log() { printf '%s %s\n' "$(date '+%F %T')" "$*"; }
fail() { log "ОТКАЗ: $*"; exit 1; }
ok() { log "  ок: $*"; }

own() { [ "${LKBOT_TEST:-0}" = 1 ] || chown "$@"; }
as_who() { if [ "${LKBOT_TEST:-0}" = 1 ]; then "$@"; else sudo -n -u "$WHO" "$@"; fi; }
as_stend() {
  if [ "${LKBOT_TEST:-0}" = 1 ]; then env TEST_ENV_DIR="$STEND" "$@"; return; fi
  sudo -n -u "$ST_USER" env -i HOME=/mnt/test-sreda/home TMPDIR=/mnt/test-sreda/tmp TEST_ENV_DIR="$STEND" DOCKER_HOST=unix:///mnt/test-sreda/run/docker.sock \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin "$@"
}
est() { local n=0; [ -f "$ENVF" ] && n=$(grep -c "^$1=." "$ENVF" || true); echo "${n:-0}"; }   # 1 — имя задано непустым (значение не читаем)
primenen() { python3 -I -B -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["sha"])' "$APPLIED" 2>/dev/null || true; }
vypusk_s_yashchikom() { local t src; t=$(primenen); [ -n "$t" ] || return 1; src=$(as_who git -C "$REPO" show "$t:$OUTBOX_FILE" 2>/dev/null) || return 1; [[ "$src" == *LK_TG_OUTBOX* ]]; }
app_zdorov() { as_stend "$STEND_SH" zdorove </dev/null >/dev/null 2>&1; }
zhdat_zdorovya() { local i; for i in $(seq 1 24); do app_zdorov && return 0; sleep "${LKBOT_PAUZA_S:-5}"; done; return 1; }
v_app() { as_stend "$STEND_SH" exec app sh -c "$1" </dev/null 2>/dev/null; }   # печатает только то, что просит команда (имена, «есть/нет»)

proverit() {
  log "== что есть сейчас (секреты не печатаются)"
  local n
  for n in "${IMYA[@]}"; do log "  stend.env: $n задан: $(est "$n")"; done
  log "  stend.env: LK_TG_TOKEN задан: $(est LK_TG_TOKEN) (должно быть 0: токен в контейнере не нужен)"
  log "  stend.env: ADMIN_PHONES задан: $(est ADMIN_PHONES), ADMIN_CODES задан: $(est ADMIN_CODES)"
  log "  токен-источник $TOKSRC: $([ -s "$TOKSRC" ] && echo "есть, $(wc -c < "$TOKSRC") знаков" || echo нет)"
  log "  токен моста $TOKF: $([ -s "$TOKF" ] && echo есть || echo нет)"
  log "  мост в /opt: $([ -f "$OPT/lk-tg-most.py" ] && echo есть || echo нет); юнит: $([ -f "$SYSD/$UNIT.service" ] && echo есть || echo нет); активен: $(systemctl is-active "$UNIT" 2>/dev/null || true)"
  if vypusk_s_yashchikom; then log "  выпуск стенда $(primenen | cut -c1-9): код ящика (LK_TG_OUTBOX в $OUTBOX_FILE) внутри"
  else log "  выпуск стенда ($(primenen | cut -c1-9)): кода ящика (LK_TG_OUTBOX в $OUTBOX_FILE) НЕТ — сперва влить в main и выпустить стенд, иначе vypolnit откажет"; fi
  app_zdorov && log "  app стенда здоров" || log "  app стенда НЕ здоров"
}

shag_env() {
  log "== 1–2. stend.env: бэкап и только недостающее"
  [ -f "$ENVF" ] || fail "нет $ENVF"
  mkdir -p "$BAK"; chmod 700 "$BAK"; cp -p "$ENVF" "$BAK/stend.env"
  ok "бэкап: $BAK/stend.env"
  local n dob="" znach
  for n in "${IMYA[@]}"; do
    if [ "$(est "$n")" -ge 1 ]; then log "  $n уже задан — не трогаю"; continue; fi
    case "$n" in
      LK_TG_OUTBOX) znach=$OUTBOX_PUT;;
      LK_TG_BOT) znach=$BOT_NAME;;
      LK_TG_WEBHOOK_SECRET) znach=$(openssl rand -hex 24);;
    esac
    [ -z "$(tail -c1 "$ENVF")" ] || printf '\n' >> "$ENVF"
    printf '%s=%s\n' "$n" "$znach" >> "$ENVF"
    dob="$dob $n"
    ok "добавлено имя $n (значение не печатаю)"
  done
  [ -f "$DOBAVLENO" ] && dob="$dob $(cat "$DOBAVLENO")"
  [ -z "${dob// /}" ] || { printf '%s\n' "$dob" | tr ' ' '\n' | grep -v '^$' | sort -u > "$DOBAVLENO"; chmod 600 "$DOBAVLENO"; }
  [ "$(est LK_TG_TOKEN)" = 0 ] || log "  ВНИМАНИЕ: LK_TG_TOKEN уже есть в stend.env — ящик главнее токена, но токену в контейнере лучше не быть; не трогаю"
}

shag_most() {
  log "== 3–4. токен моста, код моста и юнит"
  [ -s "$TOKSRC" ] || fail "нет токена бота ($TOKSRC)"
  mkdir -p "$ETC"; chmod 750 "$ETC"; own root:"$ST_USER" "$ETC"
  ( umask 027; cat "$TOKSRC" > "$TOKF" ); own root:"$ST_USER" "$TOKF"; chmod 640 "$TOKF"
  ok "токен моста: $(wc -c < "$TOKF") знаков, права $(stat -c '%a' "$TOKF")"
  [ -d "$OPT" ] || fail "нет $OPT (стенд не установлен)"
  install -m 755 "$SRC_DIR/lk-tg-most.py" "$OPT/lk-tg-most.py"
  own root:root "$OPT/lk-tg-most.py"
  ok "мост: $OPT/lk-tg-most.py"
  zapisat_yunit
  ok "юнит $UNIT.service записан (автозапуска нет)"
}

zapisat_yunit() {
  {
    echo "[Unit]"
    echo "Description=remlab-stend-lk-most: мост бота кабинета для стенда (Z148; сам выходит через $MOST_MIN минут)"
    echo "After=network-online.target"
    echo ""
    echo "[Service]"
    echo "User=$ST_USER"
    echo "Environment=HOME=/mnt/test-sreda/home TMPDIR=/mnt/test-sreda/tmp TEST_ENV_DIR=/mnt/test-sreda/stend STEND_SH=$STEND_SH"
    echo "Environment=DOCKER_HOST=unix:///mnt/test-sreda/run/docker.sock LK_MOST_TOKEN_FILE=/etc/remlab-lk-most/token"
    echo "ExecStart=/usr/bin/python3 -u $OPT/lk-tg-most.py --minutes $MOST_MIN"
    echo "Restart=no"
    echo "NoNewPrivileges=yes"
  } > "$SYSD/$UNIT.service"
  chmod 644 "$SYSD/$UNIT.service"
  systemctl daemon-reload
}

shag_app() {
  log "== 5. stend.sh obnovit app"
  as_stend "$STEND_SH" obnovit app </dev/null || fail "obnovit app не прошёл (бэкап stend.env: $BAK/stend.env; откат: sudo bash $0 otkat)"
  zhdat_zdorovya || fail "app не стал здоров за 2 минуты — stend.sh status; откат: sudo bash $0 otkat"
  ok "app здоров"
}

shag_proverka() {
  log "== 6. проверка"
  local n bad=0 r
  for n in "${IMYA[@]}"; do
    r=$(v_app "[ -n \"\$(printenv $n)\" ] && echo est || echo net" | tr -d '\r\n')
    [ "$r" = est ] && ok "в app задано имя $n" || { log "  ОШИБКА: в app нет $n"; bad=1; }
  done
  r=$(v_app '[ -n "$(printenv LK_TG_TOKEN)" ] && echo est || echo net' | tr -d '\r\n')
  [ "$r" = net ] && ok "токена бота в app нет" || { log "  ОШИБКА: токен бота попал в app"; bad=1; }
  systemctl start "$UNIT"
  sleep "${LKBOT_ZHDAT_S:-4}"
  systemctl is-active --quiet "$UNIT" && ok "мост $UNIT запущен" || { log "  ОШИБКА: мост не active"; bad=1; }
  if journalctl -u "$UNIT" --no-pager -n 20 2>/dev/null | grep -q 'бот: @'; then ok "мост назвал бота (getMe прошёл)"; else log "  ОШИБКА: в журнале моста нет «бот: @» (токен, сеть?)"; bad=1; fi
  [ "$bad" = 0 ] || fail "проверка красная — откат: sudo bash $0 otkat"
  log "ГОТОВО. Открыть @$BOT_NAME → Start → «Поделиться номером» → на /admin/vhod «Получить код». Мост живёт $MOST_MIN минут; чтобы он сам поднимался со стендом в 05:15 и гас в 01:05: sudo bash $0 avtostart."
}

avtostart() {
  log "== автозапуск моста: $MOST_MIN минут; подъём с remlab-test-start (05:15), остановка с remlab-test-stop (01:05)"
  [ -f "$SYSD/$UNIT.service" ] || fail "юнит моста не установлен — сперва: sudo bash $0 vypolnit"
  local f
  for f in remlab-test-start.service remlab-test-stop.service; do
    [ -f "$SRC_DIR/$f" ] || fail "нет $SRC_DIR/$f (обновить основную копию репо до main)"
  done
  grep -q 'ExecStartPost=.*systemctl start remlab-stend-lk-most' "$SRC_DIR/remlab-test-start.service" || fail "в $SRC_DIR/remlab-test-start.service нет запуска моста — копия репо без этой правки"
  grep -q 'ExecStartPost=.*systemctl stop remlab-stend-lk-most' "$SRC_DIR/remlab-test-stop.service" || fail "в $SRC_DIR/remlab-test-stop.service нет остановки моста — копия репо без этой правки"
  mkdir -p "$BAK"; chmod 700 "$BAK"
  cp -p "$SYSD/$UNIT.service" "$BAK/$UNIT.service"
  zapisat_yunit
  ok "юнит $UNIT.service: --minutes $MOST_MIN (старый — в $BAK)"
  for f in remlab-test-start.service remlab-test-stop.service; do
    [ -f "$SYSD/$f" ] && cp -p "$SYSD/$f" "$BAK/$f"
    install -m 644 "$SRC_DIR/$f" "$SYSD/$f"
    ok "$f установлен (старый — в $BAK)"
  done
  systemctl daemon-reload
  if systemctl is-active --quiet "$UNIT"; then systemctl restart "$UNIT"; ok "мост перезапущен: ещё $MOST_MIN минут"; else log "  мост не запущен — сам поднимется в 05:15; сейчас: sudo systemctl start $UNIT"; fi
  log "ГОТОВО. Завтра 05:15 мост поднимется со стендом, в 01:05 погаснет. Откат: вернуть файлы из $BAK в $SYSD и systemctl daemon-reload."
}

otkat() {
  log "== откат: мост, юнит, токен, добавленные строки stend.env"
  mkdir -p "$BAK"; chmod 700 "$BAK"
  systemctl stop "$UNIT" 2>/dev/null || log "  мост не был запущен"
  [ -f "$SYSD/$UNIT.service" ] && { mv "$SYSD/$UNIT.service" "$BAK/"; systemctl daemon-reload; ok "юнит убран в $BAK"; }
  [ -d "$ETC" ] && { mv "$ETC" "$BAK/remlab-lk-most"; ok "токен моста убран в $BAK"; }
  if [ -f "$DOBAVLENO" ] && [ -f "$ENVF" ]; then
    cp -p "$ENVF" "$BAK/stend.env.do-otkata"
    local rx; rx=$(paste -sd'|' "$DOBAVLENO")
    grep -v -E "^($rx)=" "$ENVF" > "$ENVF.novyj" || true
    own --reference="$ENVF" "$ENVF.novyj" 2>/dev/null || true
    chmod --reference="$ENVF" "$ENVF.novyj"
    mv "$ENVF.novyj" "$ENVF"
    mv "$DOBAVLENO" "$BAK/lk-bot-dobavleno.txt"
    ok "из stend.env убраны только добавленные имена: $(paste -sd' ' "$BAK/lk-bot-dobavleno.txt")"
    as_stend "$STEND_SH" obnovit app </dev/null || fail "obnovit app не прошёл"
    zhdat_zdorovya && ok "app здоров" || fail "app не стал здоров за 2 минуты"
  else
    log "  добавленных строк нет ($DOBAVLENO) — stend.env не трогаю"
  fi
}

log "=== бот кабинета на стенде (Z148), режим $MODE, пользователь $WHO"
case "$MODE" in
  proba) proverit;;
  vypolnit)
    proverit
    vypusk_s_yashchikom || fail "выпуск стенда без кода ящика (LK_TG_OUTBOX в $OUTBOX_FILE) — влить в main и выпустить стенд, потом повторить"
    app_zdorov || fail "app стенда не здоров"
    [ -s "$TOKSRC" ] || fail "нет токена бота ($TOKSRC) — stend.env не менял"
    shag_env; shag_most; shag_app; shag_proverka;;
  avtostart) avtostart;;
  otkat) otkat;;
esac
