#!/usr/bin/env bash
# Дайджест прода (план b2b-09, ADR-0266; remlab-prod-digest.timer 06:00 UTC): одно сообщение в Telegram; без тревог — по понедельникам (Z102)
# — сайт и база, диск, возраст витрины демо и последнего дампа, ссылки менеджеров и сигналы за сутки, ошибки 5xx
# по журналу Caddy. Проверка без отправки: DRY=1 prod-digest.sh
set -uo pipefail
ENVF=/opt/remlab/catalog-watchdog/.env
SITE=${SITE:-https://remont-lab.online}
psqlq() { docker exec -i remlab-db psql -U remlab -d remlab -qtA -c "$1" 2>/dev/null; }
access_5xx() { grep '"logger":"http.log.access' | grep '"status":5[0-9][0-9]' || true; }
top_uris() { sed -n 's/.*"uri":"\([^"?]*\).*/\1/p' | sort | uniq -c | sort -rn | head -3 | awk '{printf "%s%s ×%s", (NR>1?", ":""), $2, $1}'; }

# Самопроверка счёта 5xx на образце журнала Caddy (CI): bash prod-digest.sh --selftest
if [ "${1:-}" = "--selftest" ]; then
  sample='{"level":"error","logger":"http.log.error.log0","msg":"dial tcp: lookup remlab-app","request":{"uri":"/api/lab/mesh-audit/batch"},"status":502}
{"level":"error","logger":"http.log.access.log0","msg":"handled request","request":{"uri":"/api/lab/mesh-audit/batch"},"status":502}
{"level":"error","logger":"http.log.access.log0","msg":"handled request","request":{"uri":"/api/health?x=1"},"status":503}
{"level":"info","logger":"http.log.access.log0","msg":"handled request","request":{"uri":"/api/health"},"status":200}'
  got=$(printf '%s\n' "$sample" | access_5xx)
  n=$(printf '%s' "$got" | grep -c . || true); t=$(printf '%s' "$got" | top_uris)
  none=$(printf '' | access_5xx); n0=$(printf '%s' "$none" | grep -c . || true)
  [ "$n" = 2 ] && [ "$n0" = 0 ] && case "$t" in *"/api/lab/mesh-audit/batch ×1"*"/api/health ×1"*|*"/api/health ×1"*"/api/lab/mesh-audit/batch ×1"*) true;; *) false;; esac \
    && { echo "prod-digest selftest ok (5xx=$n; $t)"; exit 0; }
  echo "prod-digest selftest FAIL: 5xx=$n (ждали 2), пусто=$n0, top='$t'" >&2; exit 1
fi

h=$(curl -s --max-time 15 "$SITE/api/health" || true)
ok=$(printf '%s' "$h" | grep -q '"ok":true' && echo "работает" || echo "НЕ ОТВЕЧАЕТ")
checks=$(printf '%s' "$h" | sed -n 's/.*"checks":{\([^}]*\)}.*/\1/p' | tr -d '"')
ver=$(printf '%s' "$h" | sed -n 's/.*"version":"\([0-9a-f]\{7\}\).*/\1/p')
disk=$(df --output=pcent / | tail -1 | tr -dc '0-9')
demo_age=$(( ( $(date +%s) - $(stat -c %Y /opt/remlab/demo/demo-data.json 2>/dev/null || echo 0) ) / 3600 ))
dump=$(ls -t /opt/remlab/backups/db-*.sql.gz 2>/dev/null | head -1)
dump_age=$([ -n "$dump" ] && echo $(( ( $(date +%s) - $(stat -c %Y "$dump") ) / 3600 )) || echo "нет")
sends=$(psqlq "select count(*) from sends where created_at > now() - interval '1 day'")
opened=$(psqlq "select count(*) from sends where opened_at > now() - interval '1 day'")
sig=$(psqlq "select coalesce(string_agg(status || ' ' || n, ', '), 'нет') from (select status, count(*) n from signal_outbox where created_at > now() - interval '1 day' group by 1) x")
cols=$(psqlq "select count(*) from collections where created_at > now() - interval '1 day'")
# 5xx — только строки журнала доступа: на каждый 502 Caddy пишет ещё строку в журнал ошибок с тем же
# "status":502, и прежний счёт по всему журналу удваивал число (T-20261106-66: 72 строки = 36 запросов).
caddy5=$(docker logs --since 24h remlab-caddy 2>&1 | access_5xx)
e5=$(printf '%s' "$caddy5" | grep -c . || true)
top5=$(printf '%s' "$caddy5" | top_uris)

warn=""; urgent=0
[ "$ok" = "работает" ] || { warn+="⚠ Сайт не отвечает.
"; urgent=1; }
[ "${disk:-0}" -ge 80 ] && warn+="⚠ Диск сервера занят на ${disk}% — про это пишу отдельным сообщением раз в сутки.
"
[ "$demo_age" -gt 48 ] && { warn+="⚠ Витрина демо не обновлялась ${demo_age} ч.
"; urgent=1; }
if [ "$dump_age" = "нет" ] || [ "$dump_age" -gt 30 ]; then warn+="⚠ Ночной копии базы нет или она старая.
"; urgent=1; fi
[ "${e5:-0}" -gt 20 ] && { warn+="⚠ Много ошибок на сайте за сутки.
"; urgent=1; }

# Z102 (владелец TG 3856/3857: «сделай читаемым»): простыми словами, без адресов и версий; без тревоги — раз в неделю (по понедельникам),
# с тревогой по сайту/витрине/копии/ошибкам — каждый день. Диск сюда не считается — он идёт своим сообщением.
site="работает"; [ "$ok" = "работает" ] || site="не отвечает${checks:+ ($checks)}"
if [ "$dump_age" = "нет" ]; then dump_txt="не найдена"; else dump_txt="свежая (${dump_age} ч назад)"; fi
extra=""; { [ -n "$sig" ] && [ "$sig" != "нет" ]; } && extra=" · уведомления менеджерам: ${sig}"
msg="📋 Сайт за сутки
${warn}Сайт $site, ошибок за сутки: ${e5:-0}${top5:+ (каких именно — в журнале сервера)}
Диск сервера занят на ${disk}% · витрина демо обновлялась ${demo_age} ч назад · копия базы $dump_txt
Ссылок менеджерам отправлено ${sends:-?}, открыто ${opened:-?} · сохранённых коллекций: ${cols:-?}${extra}"

quiet=0; [ "$urgent" = 0 ] && [ "${DIGEST_DOW:-$(date -u +%u)}" != 1 ] && quiet=1
if [ -n "${DRY:-}" ]; then echo "$msg"; [ "$quiet" = 1 ] && echo "DRY QUIET"; exit 0; fi
[ "$quiet" = 1 ] && { logger -t remlab-digest "digest quiet"; exit 0; }
logger -t remlab-digest "digest sent"
[ -f "$ENVF" ] || exit 0
# shellcheck disable=SC1091
. "$ENVF"
[ -n "${TG_BOT_TOKEN:-}" ] && [ -n "${TG_CHAT_ID:-}" ] || exit 0
curl -sf --max-time 20 "https://api.telegram.org/bot${TG_BOT_TOKEN}/sendMessage" -d chat_id="${TG_CHAT_ID}" --data-urlencode text="$msg" >/dev/null \
  || logger -t remlab-digest "TG FAIL"
