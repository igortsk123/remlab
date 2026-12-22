#!/usr/bin/env bash
# Проверки DEV для дайджеста (план b2b-09, ADR-0266): шаг `dev_checks` в tools/scout/refresh_daily.sh.
# Печатает `WARN:<код>: текст` — дайджест покажет. Ничего не чистит: что можно чистить — в
# .memory_bank/domain/deployment-details.md § «DEV: диск».
set -uo pipefail
LIMIT=${DEV_DISK_WARN:-85}
use=$(df --output=pcent / | tail -1 | tr -dc '0-9')
echo "диск DEV: ${use}% (порог ${LIMIT}%)"
[ "${use:-0}" -ge "$LIMIT" ] && echo "WARN:dev_disk: диск DEV занят на ${use}% — ночной прогон и волна мешей встанут на 100% (что чистить — deployment-details § DEV: диск)"
# /tmp — tmpfs с квотой (план b2b-09, 16.10): забитый, он роняет браузер живых проверок и шелл агента. Порог — rules/dev-tmp.json
TW=${DEV_TMP_WARN:-}; [ -n "$TW" ] || TW=$(python3 -c "import json,sys;print(int(json.load(open(sys.argv[1])).get('warn_pct',70)))" "$(dirname "$0")/../scout/rules/dev-tmp.json" 2>/dev/null || echo 70)
tuse=$(df --output=pcent /tmp | tail -1 | tr -dc '0-9')
echo "/tmp DEV: ${tuse}% (порог ${TW}%)"
if [ "${tuse:-0}" -ge "$TW" ]; then
  top=$(du -sk /tmp/* /tmp/.[!.]* 2>/dev/null | sort -rn | head -3 | awk '{printf "%s %d МБ; ", $2, $1/1024}')
  echo "WARN:tmp_full: /tmp DEV занят на ${tuse}% — живые проверки упадут «Target crashed». Больше всего: ${top}(чистка — tools/ops/tmp-sweep.sh)"
fi
B=$HOME/remlab-backups
last=$(grep ' ok ' "$B/pull.log" 2>/dev/null | tail -1 | cut -d' ' -f1)
if [ -z "$last" ]; then
  echo "WARN:backup_offsite: копии прод-базы на DEV нет (tools/ops/backup-pull.sh)"
else
  age_h=$(( ( $(date +%s) - $(date -d "$last" +%s) ) / 3600 ))
  echo "копия прод-базы на DEV: $age_h ч назад"
  [ "$age_h" -le 48 ] || echo "WARN:backup_offsite: последняя копия прод-базы на DEV — $age_h ч назад"
fi
drill=$(tail -1 "$B/drill.log" 2>/dev/null)
case "$drill" in
  *" ok "*)
    # Б6: «ok» месячной давности — не «ok»: репетиция по воскресеньям, значит старше 9 суток = крон не идёт (раньше последняя строка оставалась «ok» навсегда)
    dts=$(date -d "${drill%% *}" +%s 2>/dev/null || echo 0)
    drill_d=$(( ( $(date +%s) - dts ) / 86400 ))
    if [ "$dts" -eq 0 ] || [ "$drill_d" -gt "${DRILL_STALE_DAYS:-9}" ]; then echo "WARN:restore_drill: последняя удачная репетиция восстановления — ${drill%% *} (старше ${DRILL_STALE_DAYS:-9} дн.; по воскресеньям — крон не идёт?)"
    else echo "репетиция восстановления: ${drill%% *}"; fi
    case "$drill" in *" warn="*) echo "WARN:restore_drill_warn: репетиция прошла с замечанием: ${drill#* warn=}";; esac;;
  *) echo "WARN:restore_drill: последняя репетиция восстановления не прошла или не было (${drill:0:120})";;
esac
# Б6б: последний прогон миграций db/init на копии (`restore-drill.sh --migracii`, запускают руками перед выкладкой; нет файла — не прогоняли, молчим): провал или «долго» — в дайджест
mig=$(tail -1 "$B/drill-migracii.log" 2>/dev/null)
case "$mig" in
  "") ;;
  *" ok "*) case "$mig" in *" warn="*) echo "WARN:restore_drill_migracii: миграции на копии прошли с замечанием (${mig%% *}): ${mig#* warn=}";; *) echo "миграции db/init на копии прода: ${mig%% *} ok";; esac;;
  *) echo "WARN:restore_drill_migracii: последний прогон миграций db/init на копии прода не прошёл (${mig:0:200})";;
esac
# каналы LLM (13.10: все три оказались без денег, заметили случайно): крошечный запрос, ответ «нет денег» → WARN
ENVS="$(dirname "$0")/../scout/.env"
if [ -f "$ENVS" ]; then
  # shellcheck disable=SC1090
  set -a; . "$ENVS"; set +a
  # без денег: $5 — строка дайджеста (`WARN:<код>: …` — жёлтый; без `WARN:` — справка). Владелец 23.10 (T-20261023-12): прямой
  # ключ OpenAI пуст и пополняться не будет, всё идёт через шлюз — его «нет денег» больше не тревога, тревога — пустой ШЛЮЗ
  # ответ пробы — в REMLAB_TMP на диске, не в /tmp (T-20261107-02/2: /tmp DEV — tmpfs с квотой, ночью 07.11 он ронял шаги EDQUOT)
  . "$(dirname "$0")/remlab-tmp.sh"
  probe() {  # $1 имя, $2 url, $3 ключ, $4 модель, $5 строка «нет денег»
    [ -n "$3" ] || return 0
    local f; f=$(mktemp -p "$REMLAB_TMP" llm-probe.XXXXXX) || { echo "канал LLM $1: нет места под ответ пробы в $REMLAB_TMP"; return 0; }
    c=$(curl -s -o "$f" -w '%{http_code}' --max-time 30 "$2" -H "Authorization: Bearer $3" \
        -H 'content-type: application/json' -d "{\"model\":\"$4\",\"messages\":[{\"role\":\"user\",\"content\":\"1\"}],\"max_completion_tokens\":16}")
    if [ "$c" = 402 ] || grep -q 'insufficient_quota\|credit_balance' "$f" 2>/dev/null; then
      echo "$5 (HTTP $c)"
    else echo "канал LLM $1: HTTP $c"; fi
    rm -f "$f"
  }
  probe "шлюз Vercel" https://ai-gateway.vercel.sh/v1/chat/completions "${VERCEL_AI_GATEWAY_KEY:-}" openai/gpt-6-luna \
    "WARN:gateway_no_credits: шлюз Vercel — нет денег: фото «Сделать реалистичнее», дочитка ссылок, оценка стиля и обогащение стоят"
  probe "OpenAI (прямой ключ)" https://api.openai.com/v1/chat/completions "${OPENAI_API_KEY:-}" gpt-6-luna \
    "канал LLM OpenAI (прямой ключ): без денег — не используется, всё через шлюз Vercel"
  # баланс шлюза числом (GET /v1/credits — бесплатно): видно, сколько осталось, до того как кончится
  if [ -n "${VERCEL_AI_GATEWAY_KEY:-}" ]; then
    cr=$(curl -s --max-time 20 https://ai-gateway.vercel.sh/v1/credits -H "Authorization: Bearer $VERCEL_AI_GATEWAY_KEY")
    bal=$(printf '%s' "$cr" | python3 -c 'import json,sys
try: d=json.load(sys.stdin); print("$%.2f (потрачено всего $%.2f)" % (float(d["balance"]), float(d.get("total_used") or 0)))
except Exception: pass' 2>/dev/null)
    if [ -n "$bal" ]; then echo "баланс шлюза Vercel: $bal"; else echo "баланс шлюза Vercel: не прочитан (${cr:0:80})"; fi
  fi
fi
# DEV-РЕНДЕР ДЕМО (план demo-03, 14.10): 13.10 его убил earlyoom, и прод сутки молча рисовал запасным путём с
# упрощёнными мешами — дайджест не сказал ни слова. Теперь: жив ли он сам, виден ли проду через туннель, сколько
# раз за сутки поднимался заново (крон раз в 10 минут, dev_render_backend.sh) и сколько кадров прод снял без него.
if curl -s -m 5 http://127.0.0.1:8600/health | grep -q '"ok": true'; then echo "DEV-рендер: жив"
else echo "WARN:dev_render_down: DEV-рендер (порт 8600) не отвечает — кадры демо снимаются запасным путём (tools/scout/dev_render_backend.sh)"; fi
tun=$(ssh -o BatchMode=yes -o ConnectTimeout=8 root@89.167.127.0 'curl -s -m 5 http://172.18.0.1:8601/health; echo; docker logs --since 24h remlab-draft 2>&1 | grep -c "DEV-бэкенд молчит"' 2>/dev/null)
case "$tun" in *'"ok": true'*) echo "туннель прод→DEV-рендер: жив";; *) echo "WARN:dev_render_tunnel: прод не видит DEV-рендер через туннель — кадры демо идут запасным путём";; esac
fb=$(printf '%s\n' "$tun" | tail -1 | tr -dc '0-9')
[ "${fb:-0}" -gt 0 ] && echo "WARN:dev_render_fallback: за сутки прод $fb раз рисовал кадр запасным путём (DEV молчал)"
since=$(date -d '24 hours ago' '+%F %T')
rs=$(awk -v s="$since" '/сервис запущен/ && ($1" "$2)>=s' "$HOME/scout-scenes/dev-render.log" 2>/dev/null | wc -l)
[ "${rs:-0}" -gt 0 ] && echo "WARN:dev_render_restart: DEV-рендер поднимался заново $rs раз за сутки (падал — см. ~/scout-scenes/dev-render.log, earlyoom)"
# карта сценариев демо ↔ живые проверки (demo-03 п.3): строка карты без проверки — жёлтый
. "$(dirname "$0")/node-env.sh" 2>/dev/null; node "$(dirname "$0")/demo-map-check.mjs" 2>&1 | tail -2
exit 0
