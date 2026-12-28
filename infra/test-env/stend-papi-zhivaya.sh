#!/bin/bash
# Z120 · живая проверка API партнёра на стенде (лист `~/remlab-logs/T-20261223-partner-api/stend-proverka-api.md`, шаги 1–3 и изоляция).
# Без браузера и без владельца: кабинет — его же ручками. Цепочка: ключ владельца стенда → «Партнёры» (два тестовых: А и Б) →
# постоянный код → вход в кабинет → ключ сайта → адрес сообщений → заказ POST /plans → ожидание ответа воркера papi-stend → чертёж.
# Запуск (директор): sudo -u remlab-test bash /tmp/papi-zhivaya/stend-papi-zhivaya.sh /tmp/papi-zhivaya/plan.jpg [/tmp/papi-zhivaya/ne-plan.png]
#   (файлы — в /tmp: remlab-test не читает /home/pakar). Второй файл — картинка не планировки: проверка 422 и отказа; нет его — эти шаги пропущены.
# Ключ владельца, кука стенда, код входа, ключ сайта и секрет подписи читаются из stend.env / ответов и НЕ печатаются (в argv их тоже нет:
# адрес входа и заголовок ключа — в файлах -K в закрытой временной папке; в конце файлы с ними обнуляются).
# Деньги: чтение листа воркером — по API Vercel (около 0,06 долл. за лист, как у stend-tur-proba.sh); два листа — около 0,12 долл. Больше ничего платного.
# Следы: два тестовых партнёра «Проверка API А/Б <время>» (пакеты 5 и 1, режим test) и их задания — остаются на стенде (база стенда, не прод).
# Код выхода: 0 — все проверки зелёные; 1 — есть красные (строка «ПЛОХО»); 2 — не запустилось.
set -u
PLAN="${1:?лист планировки: jpg, png или pdf}"
NEPLAN="${2:-}"
U="${STEND_URL:-https://192.168.0.44:8443}"
ENVF="${STEND_ENV:-/mnt/test-sreda/stend/stend.env}"
STEND_SH="${STEND_SH:-/opt/remlab-test/infra/test-env/stend.sh}"
ZHDAT_MIN="${ZHDAT_MIN:-20}"
OPROS_S="${OPROS_S:-30}"
TS=$(date +%m%d-%H%M%S)
OUT="${KADRY_DIR:-/tmp/papi-zhivaya-$TS}"
[ -r "$PLAN" ] || { echo "нет файла $PLAN"; exit 2; }
[ -z "$NEPLAN" ] || [ -r "$NEPLAN" ] || { echo "нет файла $NEPLAN"; exit 2; }
set -a; . "$ENVF" || exit 2; set +a
[ -n "${TEST_ACCESS_TOKEN:-}" ] || { echo "нет TEST_ACCESS_TOKEN в $ENVF"; exit 2; }
[ "${#TRIAL_OWN_KEY}" -ge 32 ] 2>/dev/null || { echo "нет TRIAL_OWN_KEY (≥ 32 знаков) в $ENVF"; exit 2; }
umask 077
W=$(mktemp -d) || exit 2
umask 022
mkdir -p "$OUT" || exit 2
HOST=$(python3 -c 'import sys,urllib.parse;print(urllib.parse.urlparse(sys.argv[1]).hostname)' "$U")
PLOHO=0
ok()    { echo "  ок: $*"; }
ploho() { echo "  ПЛОХО: $*"; PLOHO=$((PLOHO + 1)); }
shag()  { echo "== $*"; }
zatrut() { for f in "$W"/*; do [ -f "$f" ] && : > "$f"; done; }
trap zatrut EXIT
J() { python3 -c 'import sys,json
try:
    d=json.load(sys.stdin)
except Exception:
    d={}
v=d
for k in sys.argv[1].split("."):
    v=v[int(k)] if isinstance(v,list) and k.isdigit() and int(k)<len(v) else (v.get(k) if isinstance(v,dict) else None)
print("" if v is None else (json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v))' "$1"; }
banka() { printf '%s\tFALSE\t/\tTRUE\t0\trt_k\t%s\n' "$HOST" "$TEST_ACCESS_TOKEN" > "$W/$1"; }   # своя «банка» кук на роль, с кукой стенда
# zapros <банка> <доп. аргументы curl…> → KOD, TELO
zapros() { local b="$1"; shift; local r; r=$(curl -sk -m 90 -b "$W/$b" -c "$W/$b" -w '\n%{http_code}' "$@"); KOD=${r##*$'\n'}; TELO=${r%$'\n'*}; }
zhdu() { local nado="$1" chto="$2"; if [ "$KOD" = "$nado" ]; then ok "$chto — $KOD"; else ploho "$chto — код $KOD, ждали $nado ($(printf '%s' "$TELO" | J error))"; fi; }
klyuch_cfg() { printf 'header = "Authorization: Bearer %s"\n' "$2" > "$W/$1"; }
kuka() { awk -v n="$2" '$6 == n {v = $7} END {print v}' "$W/$1"; }

shag "0. вход владельца стенда (/admin/enter)"
banka adm
printf 'url = "%s/admin/enter?o=%s"\n' "$U" "$TRIAL_OWN_KEY" > "$W/vhod.cfg"
zapros adm -K "$W/vhod.cfg" -o /dev/null
: > "$W/vhod.cfg"
zhdu 303 "вход владельца"
[ -n "$(kuka adm lk_admin)" ] || { ploho "нет куки lk_admin — дальше не иду"; exit 1; }

# partner <буква> <пакет> → PID_<буква>, KEY в файл ключа key-<буква>.cfg, банка lk-<буква>
partner() {
  local b="$1" razmer="$2" tel pid kod
  tel="+7900$(date +%H%M%S)$((RANDOM % 10))"
  shag "1. партнёр $b: «Партнёры» → новый (пакет $razmer)"
  zapros adm -H 'Content-Type: application/json' -d "{\"name\":\"Проверка API $b $TS\",\"email\":\"papi-$b-$TS@example.com\",\"size\":$razmer,\"lowMail\":false}" "$U/api/admin/partners"
  zhdu 201 "партнёр создан"
  pid=$(printf '%s' "$TELO" | J id); printf -v "PID_$b" '%s' "$pid"
  echo "  партнёр: $pid, осталось $(printf '%s' "$TELO" | J remaining)"
  [[ "$pid" =~ ^[A-Za-z0-9_-]+$ ]] || { ploho "странный id партнёра"; return 1; }
  zapros adm -H 'Content-Type: application/json' -d "{\"action\":\"phone\",\"phone\":\"$tel\"}" "$U/api/admin/partners/$pid/access"
  zhdu 200 "телефон входа задан"
  zapros adm -H 'Content-Type: application/json' -d '{"action":"code"}' "$U/api/admin/partners/$pid/access"
  zhdu 200 "постоянный код выдан"
  kod=$(printf '%s' "$TELO" | J code); TELO=""
  [ "${#kod}" = 6 ] && ok "код из 6 цифр (не печатаю)" || { ploho "код не из 6 цифр"; return 1; }
  banka "lk-$b"
  zapros "lk-$b" -H 'Content-Type: application/json' -d "{\"phone\":\"$tel\",\"code\":\"$kod\",\"kind\":\"perm\"}" "$U/api/lk/login/verify"
  kod=""
  zhdu 200 "вход в кабинет постоянным кодом"
  zapros "lk-$b" -H 'Content-Type: application/json' -d '{"label":"stend"}' "$U/api/lk/keys"
  zhdu 200 "«Ключи» → «Создать ключ»"
  local k; k=$(printf '%s' "$TELO" | J key); TELO=""
  case "$k" in rl_test_*) ok "ключ вида rl_test_… (не печатаю)";; *) ploho "ключ не rl_test_… (вид: ${k:0:3}…)";; esac
  klyuch_cfg "key-$b.cfg" "$k"; k=""
}
partner A 5 || { echo "партнёр А не заведён — дальше не иду"; exit 1; }
partner B 1 || { echo "партнёр Б не заведён — дальше не иду"; exit 1; }

shag "1.6–1.7 адрес для сообщений (партнёр А)"
zapros lk-A -X PUT -H 'Content-Type: application/json' -d '{"url":"https://192.168.0.10/hook"}' "$U/api/lk/webhook"
zhdu 400 "внутренний адрес — отказ"
[ "$(printf '%s' "$TELO" | J error)" = bad_url ] && ok "ошибка bad_url" || ploho "ошибка не bad_url"
zapros lk-A -X PUT -H 'Content-Type: application/json' -d '{"url":"https://example.com/hook"}' "$U/api/lk/webhook"
zhdu 200 "адрес https://example.com/hook сохранён"
[ -n "$(printf '%s' "$TELO" | J secret)" ] && ok "секрет подписи выдан (не печатаю)" || ploho "секрета подписи нет"
TELO=""

API="$U/api/partner/v1"
limit() { zapros lk-A -K "$W/key-A.cfg" "$API/limit"; echo "  лимит: код $KOD $(printf '%s' "$TELO" | python3 -c 'import sys,json
try: d=json.load(sys.stdin)
except Exception: d={}
print({k:d.get(k) for k in ("mode","remaining","total","reserved")})')"; }
shag "1.8 / 2.6 лимит до заказа"
limit

shag "2. заказ POST /plans (партнёр А)"
zapros lk-A -K "$W/key-A.cfg" -F externalRef=stend-001 -F "file=@$PLAN" "$API/plans"
zhdu 201 "2.1 заказ stend-001 принят"
ID=$(printf '%s' "$TELO" | J id)
echo "  задание: $ID, статус $(printf '%s' "$TELO" | J status), осталось $(printf '%s' "$TELO" | J remaining)"
[ -n "$ID" ] || { ploho "нет id задания — дальше не иду"; exit 1; }
zapros lk-A -K "$W/key-A.cfg" "$API/plans/$ID/vector"
case "$KOD" in 409) ok "3.2 чертёж до готовности — 409 $(printf '%s' "$TELO" | J error)";; 200) echo "  3.2 не проверен: задание успело стать готовым";; *) ploho "3.2 чертёж до готовности — код $KOD";; esac
zapros lk-A -K "$W/key-A.cfg" -F externalRef=stend-001 -F "file=@$PLAN" "$API/plans"
zhdu 200 "2.2 повтор того же заказа"
[ "$(printf '%s' "$TELO" | J id)" = "$ID" ] && ok "повтор — тот же id" || ploho "повтор дал другой id"
if [ -n "$NEPLAN" ]; then
  zapros lk-A -K "$W/key-A.cfg" -F externalRef=stend-001 -F "file=@$NEPLAN" "$API/plans"
  zhdu 422 "2.3 тот же номер, другой файл"
fi
zapros lk-A -K "$W/key-A.cfg" -F 'externalRef=+79001234567' -F "file=@$PLAN" "$API/plans"
zhdu 400 "2.4 номер с телефоном"
zapros lk-A -F externalRef=stend-009 -F "file=@$PLAN" "$API/plans"
zhdu 401 "2.5 без ключа"
klyuch_cfg plohoj.cfg "rl_test_$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
zapros lk-A -K "$W/plohoj.cfg" "$API/limit"
zhdu 401 "2.5 неверный ключ"

shag "изоляция: партнёр Б не видит задание А"
zapros lk-B -K "$W/key-B.cfg" "$API/plans/$ID"
zhdu 404 "Б: GET /plans/<А>"
zapros lk-B -K "$W/key-B.cfg" "$API/plans/$ID/vector"
zhdu 404 "Б: GET /plans/<А>/vector"
zapros lk-B "$U/api/lk/plans"
zhdu 200 "Б в кабинете: список заданий"
case "$TELO" in *"$ID"*) ploho "в кабинете Б виден номер задания А";; *) ok "в кабинете Б задания А нет";; esac

# zhdat <id> → итоговый статус в ST
zhdat() {
  local id="$1" prezhnij="" konec=$(( $(date +%s) + ZHDAT_MIN * 60 ))
  ST=""
  while [ "$(date +%s)" -lt "$konec" ]; do
    zapros lk-A -K "$W/key-A.cfg" "$API/plans/$id"
    ST=$(printf '%s' "$TELO" | J status)
    [ "$ST" != "$prezhnij" ] && echo "  $(date +%T) $id: $ST"
    prezhnij="$ST"
    case "$ST" in ready|failed|expired) break;; esac
    sleep "$OPROS_S"
  done
  POSL="$TELO"
}
shag "3.1 ожидание ответа воркера (до $ZHDAT_MIN мин, опрос раз в $OPROS_S с)"
zhdat "$ID"
if [ "$ST" = ready ]; then
  ok "stend-001 готово: finishedAt=$(printf '%s' "$POSL" | J finishedAt) expiresAt=$(printf '%s' "$POSL" | J expiresAt)"
  zapros lk-A -K "$W/key-A.cfg" "$API/plans/$ID/vector"
  zhdu 200 "3.3 чертёж JSON"
  printf '%s' "$TELO" | python3 -c 'import sys,json
try: d=json.load(sys.stdin)
except Exception: d={}
f=(d.get("floors") or [{}])[0]
r=f.get("rooms") or []
print("  чертёж: units=%s, стен %d, проёмов %d, комнат %d: %s" % (d.get("units"), len(f.get("walls") or []), len(f.get("openings") or []), len(r),
      ", ".join("%s %s м²" % (x.get("type"), x.get("areaM2")) for x in r[:12])))'
  printf '%s' "$TELO" > "$OUT/stend-001-vector.json"
  zapros lk-A -K "$W/key-A.cfg" -o "$OUT/stend-001.svg" -D "$W/svg.h" "$API/plans/$ID/vector?format=svg"
  zhdu 200 "3.3 чертёж SVG"
  grep -qi '^content-type: image/svg+xml' "$W/svg.h" && ok "тип image/svg+xml, $(wc -c < "$OUT/stend-001.svg") байт" || ploho "тип SVG не image/svg+xml"
  zapros lk-A -K "$W/key-A.cfg" "$API/plans/$ID/vector?format=png"
  zhdu 400 "3.4 format=png"
else
  ploho "stend-001 не готово за $ZHDAT_MIN мин: статус «$ST» $(printf '%s' "$POSL" | J error) $(printf '%s' "$POSL" | J message)"
fi
shag "3.6 лимит после готового"
limit

if [ -n "$NEPLAN" ]; then
  shag "3.7 отказ: картинка не планировки (stend-002)"
  zapros lk-A -K "$W/key-A.cfg" -F externalRef=stend-002 -F "file=@$NEPLAN" "$API/plans"
  zhdu 201 "заказ stend-002 принят"
  ID2=$(printf '%s' "$TELO" | J id)
  if [ -n "$ID2" ]; then
    zhdat "$ID2"
    [ "$ST" = failed ] && ok "stend-002 отказ: error=$(printf '%s' "$POSL" | J error) — $(printf '%s' "$POSL" | J message)" \
                       || ploho "stend-002 не отказ: статус «$ST»"
  fi
  shag "3.8 лимит после отказа (генерация должна вернуться)"
  limit
fi

shag "3.11–3.12 связь"
zapros lk-A -K "$W/key-A.cfg" -X POST "$API/ping"
zhdu 202 "ping: type=$(printf '%s' "$TELO" | J type)"
zapros lk-A -K "$W/key-A.cfg" -o "$W/proba.bin" -D "$W/proba.h" "$API/proba?mb=1"
zhdu 200 "proba 1 МБ"
NADO=$(awk -F': *' 'tolower($1) == "x-proba-sha256" {gsub(/\r/, "", $2); print $2}' "$W/proba.h")
EST=$(sha256sum "$W/proba.bin" | cut -d' ' -f1)
[ -n "$NADO" ] && [ "$NADO" = "$EST" ] && ok "sha256 тела = X-Proba-Sha256" || ploho "sha256 тела не сошёлся с заголовком"

shag "3.10 сообщения партнёру (база стенда; наружу стенд не ходит — ошибка сети ожидаема)"
TEST_ENV_DIR="$(dirname "$ENVF")" bash "$STEND_SH" psql -At -F ' | ' -c "select type, status, attempts, left(coalesce(last_error, ''), 80), payload->>'externalRef' from partner_webhook_outbox where partner_id = '$PID_A' order by id" 2>&1 | sed 's/^/  /'

shag "кадры кабинета (ПК 1440×900 и телефон 375×667)"
JS="${KADRY_JS:-$(cd "$(dirname "$0")" && pwd)/stend-papi-kadry.cjs}"
if [ ! -f "$JS" ]; then echo "  кадры: нет $JS"
elif [ -z "${G1_NODE_MODULES:-}" ]; then echo "  кадры: в stend.env нет G1_NODE_MODULES — не сняты"
else
  STEND_BASE_URL="${TEST_PUBLIC_URL:-$U}" STEND_KUKA="$TEST_ACCESS_TOKEN" LK_KUKA="$(kuka lk-A lk_partner)" ADMIN_KUKA="$(kuka adm lk_admin)" \
    timeout 300 node "$JS" "$OUT" 2>&1 | sed "s#$TEST_ACCESS_TOKEN#***#g; s/^/  /" || true
  chmod -R a+rX "$OUT" 2>/dev/null || true
fi
echo "папка кадров и чертежа: $OUT ($(ls "$OUT" 2>/dev/null | wc -l) файлов)"
echo "партнёры пробы: А=$PID_A Б=$PID_B (остаются на стенде)"
if [ "$PLOHO" = 0 ]; then echo "ИТОГ: всё зелёное"; exit 0; fi
echo "ИТОГ: красных $PLOHO"
exit 1
