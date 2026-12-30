#!/usr/bin/env bash
# Z177-q69 · бот входа @Remlabenter_bot на ПРОД: LK_TG_* и LK_CODE_KEY в /opt/remlab/.env, обновить app, setWebhook, проверить. Запускает ДИРЕКТОР.
# Запуск (с pakardev, из учётки pakar, БЕЗ sudo — ключ ssh к прод-серверу и токен бота читает pakar):
#   bash bot-vhoda-na-prod.sh proba       # по умолчанию; ничего не меняет
#   bash bot-vhoda-na-prod.sh vypolnit
#   bash bot-vhoda-na-prod.sh otkat
# Описание, порядок и что сломается на стенде — bot-vhoda-na-prod.md рядом.
# Режимы:
#   proba    — ничего не меняет: где сейчас вебхук бота (ТОЛЬКО хост адреса; путь с секретом и токен не печатаются), какие имена заданы в .env прода и в контейнере app («задана/пусто»),
#              как отвечает адрес вебхука без секрета (ждём 403 — приложение с ботом живо и путь открыт; 404 — бота в app нет или Caddy путь не пускает), здоров ли прод.
#   vypolnit — 0) бот стенда (мост) остановлен, иначе ОТКАЗ — иначе Telegram 409 (подтверждение: BOT_MOST_OSTANOVLEN=1); 1) бэкап .env (600) рядом с ним; 2) дописать ТОЛЬКО пустые имена:
#              LK_TG_TOKEN (из токена pakardev, через stdin ssh, в argv и журнал не попадает), LK_TG_BOT=Remlabenter_bot, LK_TG_WEBHOOK_SECRET (openssl rand на СЕРВЕРЕ),
#              LK_CODE_KEY (по умолчанию = текущий TRIAL_OWN_KEY: коды партнёров остаются рабочими; BOT_LK_CODE_KEY=novyj — новый случайный, прежние коды партнёров перестанут действовать),
#              ADMIN_PHONES / ADMIN_OWNER_PHONES — только если переданы в BOT_ADMIN_PHONES / BOT_OWNER_PHONES и в .env пусты; 3) `docker compose up -d --no-deps app` под замком выкладки;
#              4) ждёт здоровья; 5) запоминает прежний вебхук бота (файл 600 на сервере) и ставит новый setWebhook (с секретом, только message); 6) проверка: имена в контейнере, /api/health,
#              адрес вебхука без секрета → 403, getWebhookInfo: хост вебхука = прод и ошибки нет, вход админа постоянным кодом из .env создаёт сессию (если ADMIN_CODES задан). Секретов на экране нет.
#   otkat    — убрать из .env ТОЛЬКО добавленные vypolnit имена (список в .bot-vhoda-dobavleno), вернуть прежний вебхук (был пуст — deleteWebhook; был адрес — setWebhook на него, секрет прежнего
#              не хранится), `up -d --no-deps app`, здоровье. Бэкап .env остаётся. Токен и другие значения не печатаются; файлы не удаляются.
set -euo pipefail

MODE="${1:-proba}"
case "$MODE" in proba|vypolnit|otkat) ;; *) echo "ОТКАЗ: режим proba | vypolnit | otkat"; exit 1;; esac

SERVER="${REMLAB_SERVER:-root@89.167.127.0}"
SSH="${BOT_SSH:-ssh -o BatchMode=yes -o ConnectTimeout=15 $SERVER}"
REMDIR="${BOT_REMDIR:-/opt/remlab}"
HOOK_HOST="${BOT_HOOK_HOST:-remont-lab.online}"      # приёмное имя: на основном rem-lab.online вебхук бота закрыт Caddy (раздел Е); зеркало пускает
HEALTH_HOST="${BOT_HEALTH_HOST:-rem-lab.online}"   # основное имя: здесь и /api/health, и вход админа /admin/enter (на зеркале кабинета нет)
BOT_NAME=Remlabenter_bot
TOKSRC="${BOT_TOKEN_FILE:-$HOME/.config/remlab-kabinet-bot/token}"
LOGDIR="${BOT_LOGDIR:-$HOME/remlab-logs/T-20261230-z177}"
TS=$(date +%Y%m%d-%H%M%S)
LOG="$LOGDIR/bot-vhoda-na-prod-$TS.log"
mkdir -p "$LOGDIR"
exec > >(tee -a "$LOG") 2>&1
log() { printf '%s %s\n' "$(date '+%F %T')" "$*"; }
fail() { log "ОТКАЗ: $*"; exit 1; }

[ -s "$TOKSRC" ] || fail "нет токена бота ($TOKSRC)"
log "=== бот входа на прод, режим $MODE (сервер $SERVER; токен — $(wc -c < "$TOKSRC") знаков, не печатается)"

tg_local() {   # метод Telegram с локальным токеном; токен — только в конфиге curl со stdin (не в argv)
  local tok; tok=$(tr -d '\r\n ' < "$TOKSRC")
  printf 'url = "https://api.telegram.org/bot%s/%s"\n' "$tok" "$1" | "${BOT_CURL:-curl}" -sS --max-time 20 -K -
}
razbor_vebkhuka() {   # JSON getWebhookInfo со stdin → строки без секретов: хост адреса, ожидающих, есть ли ошибка
  python3 -I -B -c '
import json, sys, urllib.parse
try:
    d = json.load(sys.stdin)
except ValueError:
    print("ответ Telegram не разобран"); sys.exit(0)
if not d.get("ok"):
    print("Telegram отказал: ", str(d.get("description", ""))[:60]); sys.exit(0)
r = d.get("result", {})
u = r.get("url") or ""
print("хост вебхука:", urllib.parse.urlsplit(u).netloc if u else "— (вебхука нет: бот отдаёт сообщения через getUpdates, так сейчас живёт мост стенда)")
print("ожидают доставки:", r.get("pending_update_count", 0))
e = r.get("last_error_message") or ""
print("последняя ошибка:", ("есть, " + e[:70]) if e and "http" not in e.lower() else ("есть (текст скрыт)" if e else "нет"))
'
}

read -r -d '' UDALENNYJ <<'REMOTE' || true
set -eu
cd "$BV_DIR"
ENVF="$BV_DIR/.env"
LISTA="$BV_DIR/.bot-vhoda-dobavleno"
STATE="$BV_DIR/.bot-vhoda-sostoyanie"
est() { n=0; [ -f "$ENVF" ] && n=$(grep -c "^$1=." "$ENVF" || true); echo "${n:-0}"; }
zadana() { [ "$(est "$1")" -ge 1 ] && echo "задана" || echo "пусто"; }
v_app() { docker compose exec -T app sh -c "[ -n \"\$(printenv $1)\" ] && echo задана || echo пусто" </dev/null 2>/dev/null | tr -d '\r\n'; }
zdorov() { curl -fsS --max-time 15 "https://$BV_HEALTH_HOST/api/health" 2>/dev/null | grep -q '"ok":[ ]*true'; }
zhdat() { i=0; while [ "$i" -lt 24 ]; do zdorov && return 0; i=$((i+1)); sleep "${BV_PAUZA:-5}"; done; return 1; }
hook_kod() { curl -s -o /dev/null -w '%{http_code}' --max-time 15 -X POST -H 'Content-Type: application/json' -d '{}' "https://$BV_HOOK_HOST/api/lk/tg/webhook" 2>/dev/null || echo 000; }
tg() {   # метод Telegram с токеном из .env; токен и значения полей — в конфиге curl со stdin (в argv и ps их нет); поля — аргументы «имя=значение»
  m="$1"; shift
  tok=$(grep '^LK_TG_TOKEN=' "$ENVF" | tail -n1 | cut -d= -f2-)
  { printf 'url = "https://api.telegram.org/bot%s/%s"\n' "$tok" "$m"
    for a in "$@"; do printf 'data-urlencode = "%s"\n' "$(printf '%s' "$a" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')"; done
  } | curl -sS --max-time 20 -K -
}
okjson() { python3 -I -B -c 'import json,sys
try: d=json.load(sys.stdin)
except ValueError: sys.exit(2)
print("ok" if d.get("ok") else "отказ: "+str(d.get("description",""))[:60]); sys.exit(0 if d.get("ok") else 1)'; }

pokazat() {
  echo "  .env прода (имя: задана/пусто) | контейнер app (задана/пусто)"
  for n in LK_TG_TOKEN LK_TG_BOT LK_TG_WEBHOOK_SECRET LK_CODE_KEY ADMIN_PHONES ADMIN_OWNER_PHONES ADMIN_CODES TRIAL_OWN_KEY; do
    echo "  $n: $(zadana $n) | $(v_app $n)"
  done
  zdorov && echo "  /api/health: ок" || echo "  /api/health: НЕ ок"
  echo "  адрес вебхука без секрета (POST https://$BV_HOOK_HOST/api/lk/tg/webhook): HTTP $(hook_kod) (403 — приложение с ботом живо, путь открыт; 404 — бота в app нет или имя не пускает Caddy)"
}

case "$BV_MODE" in
proba)
  [ -f "$ENVF" ] || { echo "ОТКАЗ: нет $ENVF"; exit 1; }
  pokazat
  [ -f "$STATE" ] && echo "  прошлый vypolnit: $(stat -c '%y' "$STATE" | cut -c1-16), добавлено: $(paste -sd' ' "$LISTA" 2>/dev/null || echo —)" || echo "  vypolnit на прод ещё не запускали"
  ;;
vypolnit)
  [ -f "$ENVF" ] || { echo "ОТКАЗ: нет $ENVF"; exit 1; }
  docker compose ps -q app </dev/null >/dev/null 2>&1 || { echo "ОТКАЗ: docker compose не видит app в $BV_DIR"; exit 1; }
  zdorov || { echo "ОТКАЗ: прод не здоров до начала — ничего не менял"; exit 1; }
  cp -p "$ENVF" "$ENVF.bak-bot-$BV_TS"; chmod 600 "$ENVF.bak-bot-$BV_TS"
  echo "  бэкап .env: $ENVF.bak-bot-$BV_TS"
  dob=""
  dopisat() { [ -z "$(tail -c1 "$ENVF")" ] || printf '\n' >> "$ENVF"; printf '%s=%s\n' "$1" "$2" >> "$ENVF"; dob="$dob $1"; echo "  добавлено имя $1 (значение не печатаю)"; }
  # токен: пришёл файлом-посылкой (600) через stdin ssh; перекладываем строку в .env и обнуляем посылку
  if [ "$(est LK_TG_TOKEN)" -ge 1 ]; then echo "  LK_TG_TOKEN уже задан — не трогаю"
  else
    [ -s "$BV_DIR/.bot-vhoda-token.tmp" ] || { echo "ОТКАЗ: токен не доехал (посылка пуста)"; exit 1; }
    dopisat LK_TG_TOKEN "$(tr -d '\r\n ' < "$BV_DIR/.bot-vhoda-token.tmp")"
  fi
  : > "$BV_DIR/.bot-vhoda-token.tmp"
  [ "$(est LK_TG_BOT)" -ge 1 ] && echo "  LK_TG_BOT уже задан — не трогаю" || dopisat LK_TG_BOT "$BV_BOT"
  [ "$(est LK_TG_WEBHOOK_SECRET)" -ge 1 ] && echo "  LK_TG_WEBHOOK_SECRET уже задан — не трогаю" || dopisat LK_TG_WEBHOOK_SECRET "$(openssl rand -hex 24)"
  if [ "$(est LK_CODE_KEY)" -ge 1 ]; then echo "  LK_CODE_KEY уже задан — не трогаю"
  elif [ "$BV_CODE_KEY" = novyj ]; then dopisat LK_CODE_KEY "$(openssl rand -hex 24)"; echo "  ВНИМАНИЕ: ключ кодов НОВЫЙ — выданные раньше постоянные коды партнёров и сотрудников перестали действовать; перевыдать постоянные коды в Админе"
  else
    own=$(grep '^TRIAL_OWN_KEY=' "$ENVF" | tail -n1 | cut -d= -f2-)
    [ "${#own}" -ge 32 ] || { echo "ОТКАЗ: TRIAL_OWN_KEY в .env короче 32 знаков или пуст — копировать в LK_CODE_KEY нечего (или BOT_LK_CODE_KEY=novyj, но тогда коды партнёров перевыдавать)"; exit 1; }
    dopisat LK_CODE_KEY "$own"; echo "  LK_CODE_KEY = текущий ключ владельца (как и было до правки): выданные коды партнёров продолжают действовать"
  fi
  if [ -n "${BV_ADMIN_PHONES:-}" ]; then [ "$(est ADMIN_PHONES)" -ge 1 ] && echo "  ADMIN_PHONES уже задан — не трогаю" || dopisat ADMIN_PHONES "$BV_ADMIN_PHONES"; fi
  if [ -n "${BV_OWNER_PHONES:-}" ]; then [ "$(est ADMIN_OWNER_PHONES)" -ge 1 ] && echo "  ADMIN_OWNER_PHONES уже задан — не трогаю" || dopisat ADMIN_OWNER_PHONES "$BV_OWNER_PHONES"; fi
  if [ -n "$(printf %s "$dob" | tr -d " ")" ]; then
    [ -f "$LISTA" ] && dob="$dob $(cat "$LISTA")"
    printf '%s\n' "$dob" | tr ' ' '\n' | grep -v '^$' | sort -u > "$LISTA"; chmod 600 "$LISTA"
  fi
  # прежний вебхук бота — на случай отката (файл 600; не печатаем)
  prev=$(tg getWebhookInfo | python3 -I -B -c 'import json,sys; print((json.load(sys.stdin).get("result") or {}).get("url") or "")' 2>/dev/null || true)
  printf '%s\n' "$prev" > "$STATE"; chmod 600 "$STATE"
  echo "  прежний вебхук записан в $STATE (хост: $(printf '%s' "$prev" | sed -e 's#^[a-z]*://##' -e 's#/.*##' | grep . || echo "—, вебхука не было"))"
  echo "  обновляю app: docker compose up -d --no-deps app (под замком выкладки)"
  flock -w 600 "$BV_DIR/.deploy.lock" docker compose up -d --no-deps app </dev/null >/dev/null 2>&1 || { echo "ОТКАЗ: up -d app не прошёл — откат: bot-vhoda-na-prod.sh otkat"; exit 1; }
  zhdat || { echo "ОТКАЗ: app не стал здоров за 2 минуты — откат: bot-vhoda-na-prod.sh otkat"; exit 1; }
  echo "  app здоров"
  k=$(hook_kod)
  [ "$k" = 403 ] || { echo "ОТКАЗ: адрес вебхука без секрета ответил HTTP $k, а не 403 — вебхук Telegram сюда не дойдёт (404: имя $BV_HOOK_HOST не пускает /api/lk/tg/* — см. Caddy; 000: сети нет). Вебхук НЕ ставил; .env обновлён — откат: otkat"; exit 1; }
  sec=$(grep '^LK_TG_WEBHOOK_SECRET=' "$ENVF" | tail -n1 | cut -d= -f2-)
  r=$(tg setWebhook "url=https://$BV_HOOK_HOST/api/lk/tg/webhook" "secret_token=$sec" 'allowed_updates=["message"]' | okjson) || { echo "ОТКАЗ: setWebhook: $r — откат: otkat"; exit 1; }
  echo "  setWebhook: $r"
  echo "== проверка"
  bad=0
  for n in LK_TG_TOKEN LK_TG_BOT LK_TG_WEBHOOK_SECRET LK_CODE_KEY ADMIN_PHONES; do
    a=$(v_app $n); echo "  в app $n: $a"; [ "$a" = задана ] || bad=1
  done
  [ "$(v_app ADMIN_OWNER_PHONES)" = задана ] && echo "  в app ADMIN_OWNER_PHONES: задана" || echo "  ВНИМАНИЕ: ADMIN_OWNER_PHONES пуст — владелец не увидит колонку «Наш канал» (задать: BOT_OWNER_PHONES=7… и повторить vypolnit)"
  zdorov && echo "  /api/health: ок" || { echo "  ОШИБКА: /api/health не ок"; bad=1; }
  w=$(tg getWebhookInfo | python3 -I -B -c 'import json,sys,urllib.parse; r=json.load(sys.stdin).get("result") or {}; print(urllib.parse.urlsplit(r.get("url") or "").netloc, "ERR" if r.get("last_error_message") else "ok")' 2>/dev/null || echo "? ERR")
  echo "  вебхук Telegram: хост и состояние: $w"
  [ "$w" = "$BV_HOOK_HOST ok" ] || bad=1
  ph=$(grep '^ADMIN_PHONES=' "$ENVF" | tail -n1 | cut -d= -f2- | cut -d, -f1)
  kd=$(grep '^ADMIN_CODES=' "$ENVF" | tail -n1 | cut -d= -f2- | tr ',' '\n' | grep "^$ph:" | head -n1 | cut -d: -f2- || true)
  if [ -n "$ph" ] && [ -n "$kd" ]; then
    printf '{"action":"verify","phone":"%s","code":"%s","kind":"perm"}' "$ph" "$kd" > "$BV_DIR/.bot-vhoda-vhod.tmp"; chmod 600 "$BV_DIR/.bot-vhoda-vhod.tmp"
    j=$(curl -s --max-time 15 -X POST -H 'Content-Type: application/json' -H "Origin: https://$BV_HEALTH_HOST" --data-binary @"$BV_DIR/.bot-vhoda-vhod.tmp" -c /dev/null "https://$BV_HEALTH_HOST/admin/enter" 2>/dev/null || true)
    : > "$BV_DIR/.bot-vhoda-vhod.tmp"
    printf '%s' "$j" | grep -q '"ok":[ ]*true' && echo "  вход админа постоянным кодом: сессия создана (код не печатается)" || { echo "  ОШИБКА: вход админа постоянным кодом не прошёл"; bad=1; }
  else echo "  вход постоянным кодом не проверен: в .env нет ADMIN_CODES для первого телефона из ADMIN_PHONES (проверьте вручную: /admin/vhod → «Получить код» → бот)"; fi
  [ "$bad" = 0 ] || { echo "ПРОВЕРКА КРАСНАЯ — откат: bot-vhoda-na-prod.sh otkat"; exit 1; }
  echo "ГОТОВО. Открыть @$BV_BOT → Start → «Поделиться номером» → на /admin/vhod «Получить код». Мост стенда не включать (иначе 409)."
  ;;
otkat)
  [ -f "$ENVF" ] || { echo "ОТКАЗ: нет $ENVF"; exit 1; }
  [ -f "$LISTA" ] || { echo "  добавленных строк нет ($LISTA) — .env не трогаю"; exit 0; }
  prev=""; [ -f "$STATE" ] && prev=$(cat "$STATE")
  sec_old=$(grep '^LK_TG_WEBHOOK_SECRET=' "$ENVF" | tail -n1 | cut -d= -f2- || true)
  # вебхук возвращаем, пока токен ещё в .env
  if grep -q '^LK_TG_TOKEN=.' "$ENVF"; then
    if [ -z "$prev" ]; then r=$(tg deleteWebhook | okjson) && echo "  deleteWebhook: $r (вебхука раньше не было — мост стенда снова может опрашивать)" || echo "  deleteWebhook: $r"
    else r=$(tg setWebhook "url=$prev" | okjson) && echo "  вебхук возвращён на прежний хост (секрет прежнего не хранится): $r" || echo "  setWebhook: $r"; fi
  fi
  cp -p "$ENVF" "$ENVF.bak-bot-do-otkata-$BV_TS"; chmod 600 "$ENVF.bak-bot-do-otkata-$BV_TS"
  rx=$(paste -sd'|' "$LISTA")
  grep -v -E "^($rx)=" "$ENVF" > "$ENVF.novyj" || true
  chmod --reference="$ENVF" "$ENVF.novyj"; mv "$ENVF.novyj" "$ENVF"
  mv "$LISTA" "$LISTA.$BV_TS"
  echo "  из .env убраны только добавленные имена: $(paste -sd' ' "$LISTA.$BV_TS")"
  flock -w 600 "$BV_DIR/.deploy.lock" docker compose up -d --no-deps app </dev/null >/dev/null 2>&1 || { echo "ОТКАЗ: up -d app не прошёл"; exit 1; }
  zhdat && echo "  app здоров" || { echo "ОТКАЗ: app не здоров за 2 минуты"; exit 1; }
  echo "ГОТОВО (откат). Если LK_CODE_KEY был новым и за это время выдавали коды — они не действуют."
  ;;
esac
REMOTE

udalennyj() {
  printf '%s\n' "$UDALENNYJ" | $SSH "env BV_MODE=$MODE BV_DIR=$REMDIR BV_TS=$TS BV_BOT=$BOT_NAME BV_HOOK_HOST=$HOOK_HOST BV_HEALTH_HOST=$HEALTH_HOST BV_CODE_KEY=${BOT_LK_CODE_KEY:-vladelec} BV_ADMIN_PHONES='${BOT_ADMIN_PHONES:-}' BV_OWNER_PHONES='${BOT_OWNER_PHONES:-}' ${BOT_PAUZA:+BV_PAUZA=$BOT_PAUZA} sh -s"
}

log "== где сейчас вебхук бота (только хост; путь и токен не печатаются)"
tg_local getWebhookInfo | razbor_vebkhuka || log "  getWebhookInfo не прочитан"

if [ "$MODE" = vypolnit ]; then
  [ "${BOT_MOST_OSTANOVLEN:-0}" = 1 ] || fail "мост стенда не подтверждён остановленным. Бот один: вебхук на проде отнимет сообщения у моста (Telegram 409). Сперва: sudo systemctl stop remlab-stend-lk-most (на pakardev), потом BOT_MOST_OSTANOVLEN=1 bash $0 vypolnit"
  if systemctl is-active --quiet remlab-stend-lk-most 2>/dev/null; then fail "служба remlab-stend-lk-most ещё активна — остановить: sudo systemctl stop remlab-stend-lk-most"; fi
  log "== посылка токена на сервер (через stdin ssh, файл 600, после переноса в .env обнуляется)"
  tr -d '\r\n ' < "$TOKSRC" | $SSH "umask 077; cat > $REMDIR/.bot-vhoda-token.tmp; chmod 600 $REMDIR/.bot-vhoda-token.tmp" || fail "токен не доехал"
fi

log "== прод ($REMDIR на сервере)"
udalennyj
log "=== конец, журнал: $LOG"
