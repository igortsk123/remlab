#!/bin/bash
# Ежедневный цикл каталога: фид → база → статусы → обогащение новинок → индекс → комплекты.
#
# Раньше цикл обрывался на загрузке и молча оставался лежать: 2026-08-05 в 09:40 `load3 FAIL`,
# потому что контейнер БД был погашен, — фиды скачались, в базу не попали, и никто не узнал
# (замечание владельца). Теперь: контейнер поднимаем сами, шаги идут дальше по цепочке, результат
# каждого шага пишется в refresh-status.json — по нему видно, что сломалось и когда.
#
# Guard: не чаще раза в сутки (метка .last-refresh). Принудительно — `bash refresh_daily.sh --force`.
set -u
cd "$(dirname "$0")"
PY="$HOME/venvs/scout/bin/python"
STAMP=.last-refresh
LOG=refresh.log
# РУБИЛЬНИК платных OpenAI-шагов (владелец 17.08: продукт не запущен, занимаемся расстановкой —
# обогащение/эскалация/судьи отключены). Файл-флаг: `touch openai.off` — выключено; `rm openai.off` — включено.
# Бесплатные шаги (фиды, load3, capabilities, индексы, heal, страницы) идут как прежде.
OPENAI_OFF=0; [ -f openai.off ] && OPENAI_OFF=1
paid_step() { if [ "$OPENAI_OFF" = "1" ]; then echo "openai.off: платный шаг «$1» пропущен" >> "$LOG"; RES[$1]=skipped; else step "$@"; fi; }
# Дневной лимит $ на все модели — rules/openai_prices.json daily_cap_usd (5.0, владелец 17.08); гейт внутри
# enrich/judge (openai_budget.allow) перед каждой отправкой; отчёт: `openai_budget.py --report 7`
STATUS=refresh-status.json
DEMAND_READY="${DEMAND_READY-$HOME/scout-scenes/mesh-demand-ready}"   # метка «спрос мешей готов» (mesh_demand_ready ниже)
today=$(date +%F)
if [ "${1:-}" != "--force" ] && [ -f "$STAMP" ] && [ "$(cat $STAMP)" = "$today" ]; then exit 0; fi
# ПАУЗА ОБСЛУЖИВАНИЯ (onb-12): миграция БД / подмена банка — `tools/ops/cron-pause.sh on`; на паузе — строка в лог и владельцу,
# выход. Метка дня не пишется: следующий запуск (крон завтра, @reboot, `--force`) пройдёт, как только пауза снята или истекла
. ../ops/maintenance.sh
maint_gate refresh_daily "$LOG" alert
# ОДИН ПРОГОН ЗА РАЗ (31.08). Метка `.last-refresh` пишется в САМОМ КОНЦЕ, поэтому cron, @reboot
# и ручной `--force` могли пойти внахлёст: две загрузки фидов и две проверки карточек в одну БД —
# это и лишние запросы к магазинам, и «подтверждение» смерти товара собственным вторым прогоном.
exec 9>"$HOME/.remlab-refresh.lock"
if ! flock -n 9; then echo "$(date '+%F %T') другой прогон уже идёт — выходим" >> "$LOG"; exit 0; fi
# ВРЕМЕННОЕ ВСЕГО ПРОГОНА — НА ДИСК (T-20261107-02): ночью 07.11 демо не опубликовалось — шаг demo_rt упал на квоте /tmp
# (tmpfs ~788 МБ на пользователя, забит чужим: EDQUOT). TMPDIR → REMLAB_TMP, чтобы python (tempfile), node (os.tmpdir),
# Chromium/Playwright и mktemp без пути тоже писали не в /tmp; строка в лог — чтобы причина «нет места» была видна сразу.
. ../ops/remlab-tmp.sh
export TMPDIR="$REMLAB_TMP"
# МЕТКА НОЧНОГО ПРОГОНА (T-20261112-92/11): `publish_demo.sh` принимает PUB_REISSUE=0 (перевыпуск туров — своим шагом ниже) только
# при живом прогоне с этим pid; ручная выкладка, списавшая ночную строку публикации, метки не несёт — туры перевыпускаются всё равно
export REFRESH_DAILY_RUN=$$
echo "$(date '+%F %T') старт: свободно в /tmp $(remlab_tmp_free /tmp) МБ, в REMLAB_TMP ($REMLAB_TMP) $(remlab_tmp_free "$REMLAB_TMP") МБ" >> "$LOG"

declare -A RES; declare -A WARNS; declare -A WARNN
STARTED="$(date -u '+%FT%TZ')"
# значения по умолчанию для finish(): при выходе ДО цикла скачивания (например, база не поднялась,
# шаг 0) переменные фидов ещё не заданы, и `set -u` ронял бы сам finish — статус и тревога терялись
ok=1; dl_ok=0; dl_total=0; dead=""
# ВЫВОД ШАГА — НА ДИСК, НЕ В /tmp (T-20261106-87): /tmp на DEV — tmpfs ~788 МБ, его забивают чужие папки и снимки
# сессий. 06.11 при /tmp ≈ 77 % публикация упала `tar` (код 2), а её сообщение «No space left» не записалось в этот же
# файл в /tmp — в логе осталась одна строка `flat215_publish FAIL (rc=2)` без причины.
mkdir -p "$HOME/.cache/remlab-refresh"
STEP_TMP="$(mktemp -p "$HOME/.cache/remlab-refresh" remlab-step.XXXXXX)"
# Три состояния шага (план catalog-load-hardening П1.2): ok | warn | FAIL (+ skipped у платных).
# Контракт предупреждения: строка вывода шага `WARN:<код>: текст` (код — латиница/цифры/подчёркивание,
# необязателен); шаг вернул 0. В статус идут число таких строк и первая; в дайджест — первая.
# Вывод шага пишется во временный файл без pipeline (tee съел бы код возврата: `set -o pipefail`
# в скрипте нет) и ДОПИСЫВАЕТСЯ в общий лог. step() ВОЗВРАЩАЕТ код команды — раньше возвращал 0
# всегда (последним был echo), и цепочки `step a && step b` шли дальше после падения (Codex 03.09).
# ВРЕМЯ И ПРОЦЕССОР ШАГА (T-20261112-56, план refresh-split-01): после вывода шага — строка
#   STEPTIME name=<шаг> start=<ГГГГ-ММ-ДДTЧЧ:ММ:СС> end=<…> sec=<с> rc=<код> res=<ok|warn|FAIL> cpu=<с>
# cpu — user+sys всех дочерних процессов шага, которых он дождался (cutime+cstime из /proc/$$/stat; работа базы в контейнере и
# фоновые хвосты сюда не входят; нет /proc — «-»). Без внешних программ: время — встроенными EPOCHSECONDS и printf, процессор —
# чтением /proc, поэтому замер не попадает в сам себя. Таблицу «шаг → минуты по дням» считает `refresh_step_times.py`.
# ЖДАТЬ БАЗУ ПЕРЕД ШАГОМ (T-20261112-56/5, план stock-check-fix-01): `STEP_DB_WAIT=<секунд> step <имя> …` — перед командой шага
# ждём, пока база примет запрос (`select 1` тем же путём, каким ходят скрипты: docker exec psql). Зачем: после обвала postgres
# (нехватка памяти контейнера) база поднимается несколько секунд, и следующий шаг падал за компанию строкой «FATAL: the database system
# is not yet accepting connections» (price_truth 13, 17, 18.11). Не дождались — шаг НЕ запускается, в его выводе понятная причина.
db_ping() { docker exec -i remlab-devdb psql -U remlab -d remlab -tAc 'select 1' >/dev/null 2>&1; }
db_wait() {                    # db_wait <секунд> <шаг> → 0 база отвечает (если ждали — строка WARN), 1 не дождались (причина — в вывод)
  local lim="${1:-60}" name="${2:-?}" poll="${DB_WAIT_POLL:-2}" t0=${EPOCHSECONDS:-0} now waited=0
  db_ping && return 0
  while :; do
    sleep "$poll"; waited=$(( waited + poll )); now=${EPOCHSECONDS:-0}
    [ $(( now - t0 )) -gt "$waited" ] && waited=$(( now - t0 ))     # часы точнее счётчика (сам опрос тоже время); нет EPOCHSECONDS — считает счётчик
    if db_ping; then echo "WARN:db_wait: база не отвечала ~$waited с перед шагом $name (перезапуск postgres? см. docker logs remlab-devdb); дождались"; return 0; fi
    [ "$waited" -ge "$lim" ] && break
  done
  echo "$name: база remlab-devdb не приняла запрос за $lim с (идёт восстановление после обрыва postgres или контейнер недоступен; см. docker logs remlab-devdb) — шаг не запускался"
  return 1
}
step() {                       # step <имя> <команда...>
  local name="$1"; shift
  local t0=${EPOCHSECONDS:-0} t1 c0=- c1=- st f rc
  { read -r st < "/proc/$$/stat"; } 2>/dev/null && { st="${st##*) }"; read -r -a f <<< "$st"; c0=$(( ${f[13]:-0} + ${f[14]:-0} )); }
  : > "$STEP_TMP"
  if [ -n "${STEP_DB_WAIT:-}" ] && ! db_wait "$STEP_DB_WAIT" "$name" > "$STEP_TMP" 2>&1; then
    rc=75                      # EX_TEMPFAIL: база не поднялась — шаг не запускали, причина уже в выводе
  else
    "$@" >> "$STEP_TMP" 2>&1; rc=$?
  fi
  t1=${EPOCHSECONDS:-0}
  { read -r st < "/proc/$$/stat"; } 2>/dev/null && { st="${st##*) }"; read -r -a f <<< "$st"; c1=$(( ${f[13]:-0} + ${f[14]:-0} )); }
  if [ "$rc" -eq 0 ]; then
    local n; n=$(grep -c '^WARN:' "$STEP_TMP" || true)
    if [ "${n:-0}" -gt 0 ]; then
      RES[$name]=warn; WARNN[$name]=$n; WARNS[$name]="$(grep -m1 '^WARN:' "$STEP_TMP" | sed 's/^WARN:[[:space:]]*//' | cut -c1-200)"
    else RES[$name]=ok; fi
  else
    # упал молча — подсказка с местом во временной папке (частая немая причина: забитый /tmp, T-20261106-87)
    [ -s "$STEP_TMP" ] || echo "$name: вывода нет; свободно в /tmp $(remlab_tmp_free /tmp) МБ, в REMLAB_TMP $(remlab_tmp_free "$REMLAB_TMP") МБ" >> "$STEP_TMP"
    RES[$name]=FAIL; echo "$name FAIL (rc=$rc)" >> "$STEP_TMP"
  fi
  cat "$STEP_TMP" >> "$LOG"
  local a b cpu=- tk=${CLK_TCK:-100}
  printf -v a '%(%FT%T)T' "$t0"; printf -v b '%(%FT%T)T' "$t1"
  [ "$c0" != - ] && [ "$c1" != - ] && cpu="$(( (c1 - c0) / tk )).$(( (c1 - c0) % tk * 10 / tk ))"
  echo "STEPTIME name=$name start=$a end=$b sec=$(( t1 - t0 )) rc=$rc res=${RES[$name]:-} cpu=$cpu" >> "$LOG"
  return "$rc"
}
# МЕТКА «СПРОС МЕШЕЙ ГОТОВ» (T-20261112-56, план refresh-split-01): пишется сразу за `demo_band` — к этому месту сегодняшние ВСЕ
# входы, из которых сторож волн считает очередь (`salad/wave_guard.py:86` → `mesh_wave_start.sh:137` → `mesh_priority.py:demo_rank`):
# каталог, наличие и фото в БД (`demo_band.py:load`), семейства и привязка, ожидание ячеек банка (`bank_pending.queue_skus`), банки и
# привязка комнат (`demo_band.py:room_jobs`). Файл — одна строка `ГГГГ-ММ-ДД ЧЧ:ММ:СС шаг=итог …`. Пока его никто не читает (сторож
# волн по метке — следующий шаг плана). Путь — DEMAND_READY (пусто — не писать)
mesh_demand_ready() {          # mesh_demand_ready <шаг…> — итоги перечисленных шагов в метку
  local s="" k now
  for k in "$@"; do s+=" $k=${RES[$k]:-нет}"; done
  printf -v now '%(%F %T)T' -1
  mkdir -p "$(dirname "$DEMAND_READY")" && echo "$now$s" > "$DEMAND_READY.tmp" && mv -f "$DEMAND_READY.tmp" "$DEMAND_READY"
}
publish_status() {             # publish_status [файл] (по умолчанию $STATUS); атомарно: на прод — во временный файл и mv
  local src="${1:-$STATUS}" target="${STATUS_PUBLISH:-root@89.167.127.0:/opt/remlab/test/status/refresh-status.json}"
  if [[ "$target" == *:* ]]; then
    local host="${target%%:*}" path="${target#*:}"
    timeout 60 scp -q "$src" "$host:$path.tmp" && timeout 30 ssh "$host" "mv -f '$path.tmp' '$path'"
  else
    cp "$src" "$target.tmp" && mv -f "$target.tmp" "$target"
  fi
}
# СТАТУС «ИДЁТ» — НА ПРОД СРАЗУ ПОСЛЕ СТАРТА (T-20261112-56/2): прогон кончается после 15:30, а прод-сторож
# (`infra/server/scripts/catalog-watchdog.sh`, таймер 15:30 UTC) видел только вчерашний статус и каждый день слал ложное «НЕ
# СОСТОЯЛСЯ». Теперь он видит `overall: running` с сегодняшней датой и ждёт конца прогона (его статус пишет finish()). Локальный
# refresh-status.json не трогаем (его читают `pipeline_snapshot.py` и др. — там последний ЗАКОНЧЕННЫЙ прогон); файл «идёт» —
# отдельный, перезаписывается каждый день. Не опубликовался — строка в лог, прогон идёт дальше.
status_running() {
  local f="$HOME/.cache/remlab-refresh/status-running.json"
  printf '{"date": "%s", "started_at": "%s", "overall": "running", "host": "%s", "pid": %d}\n' \
    "$today" "$STARTED" "${HOSTNAME:-?}" "$$" > "$f.tmp" && mv -f "$f.tmp" "$f" && publish_status "$f"
}
finish() {                     # статус пишем ВСЕГДА, даже если шаг упал; JSON собирает python, не printf
  local rc=$?
  local res="$STEP_TMP.res"; : > "$res"
  for k in "${!RES[@]}"; do printf '%s\t%s\t%s\t%s\n' "$k" "${RES[$k]}" "${WARNN[$k]:-0}" "${WARNS[$k]:-}" >> "$res"; done
  local digest_text err="$STEP_TMP.err" loud=0
  # статус и текст сводки — refresh_digest.py (до 04.11 heredoc здесь же, молча падал на порванной букве WARN —
  # пустые сводки 14.10 и с 18.10, T-20261104-11). Сбой сборки — громкий текст из самого python; не запустился
  # вовсе (stdout пуст) — громкий текст отсюда: первая строка ошибки + FAIL-шаги, не «алерт без текста».
  digest_text="$(REFRESH_RC="$rc" STATUS_FILE="$STATUS" RES_FILE="$res" TODAY="$today" STARTED="$STARTED" FEEDS_OK="${ok:-0}" \
    DL_OK="${dl_ok:-0}" DL_TOTAL="${dl_total:-0}" DEAD="${dead:-}" PRODUCTS="$(products_count)" LOG_FILE="$LOG" \
    "$PY" refresh_digest.py 2> "$err")"
  [ -s "$err" ] && { echo "refresh_digest: stderr сборки сводки:"; cat "$err"; } >> "$LOG"
  if [ -z "${digest_text//[[:space:]]/}" ]; then
    local fl="" k first
    for k in "${!RES[@]}"; do [ "${RES[$k]}" = FAIL ] && fl="$fl $k"; done
    first="$(grep -v '^[[:space:]]*$' "$err" 2>/dev/null | tail -1 | cut -c1-300 | iconv -c -f UTF-8 -t UTF-8 2>/dev/null)"
    digest_text="remlab каталог $today: СВОДКА НЕ СОБРАЛАСЬ — ${first:-refresh_digest.py ничего не вывел}
FAIL шагов:${fl:- нет}
подробности — tools/scout/refresh.log на DEV"
    echo "WARN:digest: сводка не собралась — ушёл аварийный текст" >> "$LOG"; loud=1
  fi
  echo "=== $(date '+%F %T') готово (фиды ok=${ok:-0}) ===" >> "$LOG"
  # статус — на прод, чтобы сторож на ДРУГОЙ машине увидел «прогон не состоялся» / overall=FAIL (П1.3)
  publish_status >> "$LOG" 2>&1 || echo "WARN:status_publish: статус не опубликован на прод" >> "$LOG"
  # дайджест — одно сообщение в день; успех можно заглушить (DIGEST_QUIET_OK=1 в .env.alert), сбои и
  # предупреждения уходят всегда. Отсутствие прогона ловит прод-сторож, не дайджест.
  local quiet_ok=0; [ -f .env.alert ] && quiet_ok="$(sed -n 's/^DIGEST_QUIET_OK=//p' .env.alert | head -1)"
  if [ "$loud" = 0 ] && [ "${quiet_ok:-0}" = "1" ] && [ "$(sed -n 's/.*"overall": *"\([a-zA-Z]*\)".*/\1/p' "$STATUS")" = "ok" ]; then
    echo "дайджест: прогон ok, тихий режим" >> "$LOG"
  else
    bash alert.sh "$digest_text"
  fi
  # Z4677 (Z493/Z511): сторож «обогащение за ночь» — не шло / обогатило 0 / меньше порога доли порции. Читает журнал ЭТОГО прогона
  # (строка «готово» уже записана выше). Рубильник rules/enrich-nochi-storozh.json (ВЫКЛ → ничего не печатает и не шлёт, код 0;
  # env ENRICH_NOCHI_STOROZH=1/0 перекрывает файл). Включает директор по слову владельца. Сбой сторожа прогон не трогает.
  python3 -B enrich_nochi_storozh.py --log "$LOG" --alert >> "$LOG" 2>&1 || true
  rm -f "$STEP_TMP" "$res" "$err"
}
products_count() {
  docker exec -i remlab-devdb psql -U remlab -d remlab -tAc \
    "select count(*) from products where in_stock" 2>/dev/null || echo 0
}
trap finish EXIT

echo "=== $(date '+%F %T') старт ===" >> "$LOG"
status_running >> "$LOG" 2>&1 || echo "WARN:status_running: статус «идёт» не опубликован на прод (сторож в 15:30 может прислать «не состоялся»)" >> "$LOG"

# 0. База должна быть жива — иначе весь прогон бессмыслен
if ! docker exec remlab-devdb pg_isready -U remlab >/dev/null 2>&1; then
  echo "контейнер remlab-devdb не отвечает — поднимаю" >> "$LOG"
  docker start remlab-devdb >> "$LOG" 2>&1
  for i in 1 2 3 4 5 6 7 8 9 10; do
    docker exec remlab-devdb pg_isready -U remlab >/dev/null 2>&1 && break
    sleep 3
  done
fi
if ! docker exec remlab-devdb pg_isready -U remlab >/dev/null 2>&1; then
  RES[db]=FAIL; echo "БД не поднялась — прогон отменён" >> "$LOG"; exit 1
fi
RES[db]=ok

# 1. Фиды (постоянные ссылки). Не скачался — работаем на прежнем файле, но помечаем.
mkdir -p feeds2
# 777e580d удалён (29.08): это выгрузка nonton — магазин закрыл партнёрку, товары удалены
# из каталога (бэкап graveyard_nonton_*). Вернётся программа — ссылка будет НОВАЯ из кабинета.
# 5794c672… — Орматек (mid 93965), добавлен 11.10 по ссылке владельца: 743 оффера, диваны и
# кресла гостиной плюс спальня; комиссия 4.5% при медианном чеке 74 755 ₽ — самый дорогой чек пула.
# ВсеИнструменты (mid 100237, ссылка 7b4d2698…) СОЗНАТЕЛЬНО НЕ ПОДКЛЮЧЕН: фид 70 МБ и 245 511
# офферов, из них у 194 160 нет категории вообще, остальное — инструмент; комиссия 1.4% при чеке
# 14 367 ₽ (~196 ₽ с покупки). Обработка (фото, стили, меши) съест больше, чем принесут покупки.
# Понадобится — добавить хеш сюда и разметить его категории; решение за владельцем.
FEEDS="f7633bdd943d41c718c12dc88e7a61f2b88b55c6 c0021e3fe460caf057f3d7823043b14adf6acb0c a5906abd53d7d2efaff63c5021bd1cd4fb337a45 a5bb9dc9178031fc6c3b165c3df9c20bfcc55e18 bb618f0e32cb08ab8d5a247cd15d494516ba3523 4255a3608faf6a4bd3b7007f2f0a9977b1f0c89c ec02cfec770831e51450542cf9e6fc0ee53657e4 1b9f77d20e11b89864c73ac9551ff57be0bff818 e2fccbea464497bf6273f6a714ceada976dd4cfe 5794c67294065084b001f25543ee6368803c1553"
ok=1; dl_ok=0; dl_total=0; dead=""
feeds_t0=${EPOCHSECONDS:-0}    # скачивание фидов — не step(), время пишем той же строкой STEPTIME (T-20261112-56)
for h in $FEEDS; do
  dl_total=$((dl_total+1)); got=0
  for try in 1 2; do
    # ответ обязан быть zip (magic PK): 16.08 Гдеслон отдал 404-HTML по 777e580d, curl сохранил его как
    # .xml.zip поверх прежнего архива → load3 упал на BadZipFile и ВЕСЬ конвейер остановился (урок).
    curl -sfL --max-time 300 -o "feeds2/$h.xml.zip.new" "https://export.gdeslon.ru/uploads/exports/$h.xml.zip" \
      && [ -s "feeds2/$h.xml.zip.new" ] && "$PY" -c "import zipfile,sys;sys.exit(0 if zipfile.is_zipfile('feeds2/$h.xml.zip.new') and zipfile.ZipFile('feeds2/$h.xml.zip.new').testzip() is None else 1)" \
      && mv "feeds2/$h.xml.zip.new" "feeds2/$h.xml.zip" && got=1 && break
    rm -f "feeds2/$h.xml.zip.new"
    [ "$try" = 2 ] && { echo "фид $h НЕ скачался — оставлен прежний" >> "$LOG"; ok=0; } || sleep 20
  done
  # ССЫЛКА ВЫГРУЗКИ МОЖЕТ ПРОСТО УМЕРЕТЬ (26.08: nonton 404 с 11.08 — 11 595 товаров, треть
  # каталога, замерли на две недели и никто не заметил). Ведём журнал по каждой ссылке и
  # поднимаем тревогу, если она не отдаётся 2 дня подряд.
  if [ "$got" = 1 ]; then dl_ok=$((dl_ok+1)); "$PY" - "$h" <<'PYEOF' || true
import json,os,sys,datetime
p='feed-links.json'; d=json.load(open(p)) if os.path.exists(p) else {}
d.setdefault(sys.argv[1],{})['last_ok']=datetime.date.today().isoformat()
d[sys.argv[1]]['fails']=0
json.dump(d,open(p,'w'),ensure_ascii=False,indent=1)
PYEOF
  else
    dead="$dead $h"
    "$PY" - "$h" <<'PYEOF' || true
import json,os,sys,datetime
p='feed-links.json'; d=json.load(open(p)) if os.path.exists(p) else {}
r=d.setdefault(sys.argv[1],{}); r['fails']=int(r.get('fails') or 0)+1
r['last_fail']=datetime.date.today().isoformat()
json.dump(d,open(p,'w'),ensure_ascii=False,indent=1)
print(f"ССЫЛКА ВЫГРУЗКИ МЕРТВА {sys.argv[1][:12]}: неудач подряд {r['fails']}, последний успех {r.get('last_ok','неизвестно')}")
PYEOF
  fi
done
echo "фиды: скачано $dl_ok из $dl_total; мёртвые ссылки:${dead:- нет}" >> "$LOG"
feeds_t1=${EPOCHSECONDS:-0}; printf -v feeds_a '%(%FT%T)T' "$feeds_t0"; printf -v feeds_b '%(%FT%T)T' "$feeds_t1"
feeds_res=ok; [ "$ok" = 1 ] || feeds_res=warn
echo "STEPTIME name=feeds start=$feeds_a end=$feeds_b sec=$(( feeds_t1 - feeds_t0 )) rc=0 res=$feeds_res cpu=-" >> "$LOG"
# 2 дня подряд без выгрузки — это не «моргнуло», это ссылка сменилась в кабинете партнёрки
STALE_LINKS=$("$PY" -c "
import json,os
d=json.load(open('feed-links.json')) if os.path.exists('feed-links.json') else {}
print(' '.join(k[:12] for k,v in d.items() if int(v.get('fails') or 0)>=2))" 2>/dev/null)
# Z102 (директор 22.12): владельцу про ссылку/протухший фид — ОДНО сообщение раз в сутки от feed_guard.py (notify_stale); здесь — только директору с хешами
[ -n "$STALE_LINKS" ] && ALERT_TO=director bash alert.sh "remlab: ссылки выгрузок не отдаются 2+ дня:$STALE_LINKS — нужна новая ссылка в кабинете Гдеслона" || true

# hoff — партнёрка advcake, не Гдеслон (TG 3157): качаем и переводим в тот же вид; ссылка и регион — feed-sources.json.
# Сбой или вдвое похудевший фид — прежний файл остаётся
step hoff_feed "$PY" hoff_feed.py

# 1b. Предохранитель фидов (T0 truth-first): пустой исторически-непустой фид и протухший
# yml_date алертятся ДО загрузки — «скачался успешно» не значит «данные живые» (урок 203)
# DEV: диск и копия прод-базы вне сервера (b2b-09, ADR-0266) — только предупреждения в дайджест
step tmp_sweep bash ../ops/tmp-sweep.sh       # /tmp DEV — свои временные файлы старше суток (план b2b-09, 16.10)
# место на / DEV (T-20261107-48): рабочие папки задач по белому списку rules/dev-disk.json (черновики, выводы, снимки старше
# недели; хранилище мешей и всё, что называет код, — нет). До сборки — место нужно ей. DIGEST «свободно N, убрано M»; < 30 ГБ — WARN
step disk_keeper "$PY" ../ops/disk-keeper.py --apply --digest
# второй круг (T-20261110-30): влитые рабочие копии, кэши стенда планов, старые поколения мешей, тома/контейнеры стендов БД —
# удаляет ТОЛЬКО по правилам, одобренным владельцем (rules/dev-disk-clean.json → approved; все 5 — 10.11 TG 841, ночной --apply — TG 847),
# каждый кандидат перепроверяется перед удалением; в дайджест — «убрано N ГБ», темп «за сутки −M ГБ» и прогноз (раньше 3 сут — WARN:disk_forecast)
step disk_clean "$PY" ../ops/disk_clean.py --apply --digest
step dev_checks bash ../ops/dev-checks.sh
step feed_guard "$PY" feed_guard.py

# 1b. ДОСТУПНОСТЬ ПАРТНЁРОК (26.08). Ссылка выгрузки может 404-ить не потому, что «моргнуло», а
# потому что программы магазина у нас больше нет: так nonton (11 595 товаров) две недели висел
# в каталоге мёртвым грузом. Список рекламодателей в API — источник правды. С 31.08 шаг пишет
# СОСТОЯНИЕ ПРОГРАММЫ в `shop_status`, а не `in_stock` напрямую: прямую запись стирал следующий
# load3 (шаг идёт до загрузки фидов), и товары закрытых программ воскресали.
step shops_check "$PY" gdeslon_api.py --retire


# 1c. ГЛУБИНА С ЧЕРТЕЖА (conv-15): сверка «адрес чертежа → sha» диванов mnogomebeli/divanboss для загрузчика — ТОЛЬКО кэш,
# без вызовов модели (новый чертёж — pending, без глубины). Платное дочитывание (`--paid --max-calls N`) здесь выключено.
# Сбой шага — FAIL, load3 идёт: держит последние подтверждённые глубины и пишет WARN:drawing_index_old. Кэш битый/пустой
# или доля подмешанных ниже порога — load3 стоит ДО записи в БД (DRAWING_OVERLAY=0 — выключить оверлей явно)
step drawing_dims "$PY" drawing_dims.py --cache-only

# 2. База: upsert, хеши дельты, статусы жизненного цикла (ADR-0068)
L3_START=${EPOCHSECONDS:-0}
step load3 "$PY" load3.py
# Z231: карантин магазина — не остановка цепочки. Гейт решает ТОЛЬКО при включённом рубильнике (rules/karantin-pravila.json#vklyucheno);
# выключен (по умолчанию) или любое сомнение/сбой гейта — как раньше: не ok → стоп. Причину и строки «⚠ карантин» гейт пишет в $LOG.
[ "${RES[load3]}" = ok ] || "$PY" karantin.py gate "${RES[load3]:-FAIL}" --log "$STEP_TMP" --start "$L3_START" >> "$LOG" 2>&1 || { echo "загрузка упала — дальше по цепочке не идём" >> "$LOG"; exit 1; }
# 2-к. КАТАЛОГИ КОМНАТ — В ГОЛОВЕ НОЧИ (план room-conveyor-02 К1, T-20261106-84; b2b-10 этап 2, ADR-0279): спальня и
# прихожая — отдельная таблица `room_catalog`, гостиная её не видит. Сразу за загрузкой фидов: новинки ночи доходят до
# живости фото, стиля, хешей и вырезки комнат (шаги рядом с такими же шагами гостиной ниже) и до `demo_band`
# (T-20261106-82/2: места комнат берут кандидатов из свежего каталога). Сбой каталога — FAIL шага, ночь идёт дальше
# (строка комнаты в дайджесте), последующие шаги комнат читают вчерашний каталог.
step room_catalog "$PY" room_catalog.py --run
step hall_catalog "$PY" hall_catalog.py --run
# 2a. ДЕТСКИЕ КОВРЫ ПО КАРТИНКЕ (demo-05, 17.10): новые ковры — вопрос нейросети-зрителю, детским роль снимается сразу;
# загрузчик читает решения из кэша (`rug_kids.py`). Копейки (ковров ~80, проверяются только новые); отказ сети — WARN, не отсев
paid_step rug_kids "$PY" rug_kids.py --scan --limit 200
# 2b. КАТАЛОГ ЧЕРЕЗ API (29.08). Ссылки выгрузок умирают молча — 777e580d не отдалась ни разу,
# до неё nonton 404-ил две недели. API от статичных ссылок не зависит и даёт то, чего в фиде
# нет вовсе: `original_picture` (CDN магазина, 800×600 против 450×338 — прямо снимает потолок
# по тонким деталям) и `description`. Цену и наличие не переписываем: за них отвечает load3,
# два писателя одного поля дают расхождение, которого никто не заметит.
# ПОСЛЕ load3 (Codex P2-13): раньше API писал HD-фото ДО загрузки фидов — новинки этой ночи
# оставались без HD до завтра, а описание затиралось upsert-ом load3. Идентификаторы API испорчены округлением, связь с каталогом — по картинке и названию.
# ЕЖЕДНЕВНО с 11.10 (владелец: «полная картина должна собираться ежедневно»). До этого шаг ходил
# по понедельникам: 03.09 решили, что 26 минут в день не окупаются, раз крупное фото и описание
# читает из фида сам load3. Что изменилось: обход стал сплошным (пустой запрос вместо 30 слов —
# по Орматеку 667 товаров против 371), то есть тех же данных набирается больше за меньшее время.
# Что он реально добавляет к фиду (замер 11.10): комиссию (в фиде её нет — сейчас известна у 65%
# товаров) и описания там, где фид их не дал (описание есть у 56%). Крупное фото фид даёт у
# 17 879 из 17 881 — за ним ходить незачем.
step catalog_api "$PY" catalog_api_sync.py

# 2b-bis. ГЛУБИНА, КОТОРУЮ МАГАЗИН НЕ ПРИСЛАЛ (11.10, ярус 3 плана dims-round-objects).
# Два крупных магазина (114667, 114082) не дают глубину НИ В КАКОМ поле — только «Высота» и
# «Ширина». Без неё меш сделать можно, а честно расставить нельзя: солвер считает вылет в комнату.
# Приор по роли и форме достраивает её из 5 883 товаров, где глубину прислал магазин; замер на
# тех же 38 диванах, где провалилась калибровка меша: приор попадает в ±10 % у 71 % против 37 % у
# меша. Группы с большим разбросом (диван без пометки формы, пуф, столик, свет) приор отвергает
# сам — там в одну роль свалены разные предметы, и лучше дыра, чем ложь.
# СТОИТ ЗДЕСЬ: после load3 (роли и габариты из фида уже на месте) и ДО candidates/cutout/sets_*,
# иначе снимки пула и очередь мешей соберутся по вчерашней картине глубин.
# `--calibrate` каждый прогон: выборка растёт с каталогом, и группы, которым не хватало 30
# наблюдений, со временем проходят гейт сами.
# КАТЕГОРИЯ БЕЗ РАЗМЕРОВ (catalog-holes-bank Н1, 23.10): n ≥ 5 товаров и ни одного с измеренными Ш и В — роль остаётся,
# но приор глубины, спрос мешей и автоподбор её не берут (`dimless.py`, правило в одном месте). Строка `WARN:` на магазин —
# в дайджест, чтобы новый магазин без размеров не выпал из подбора молча (так было с фурнитурой mdm: 821 «шкаф»).
step dimless "$PY" dimless.py --warn
# ЗАЩИТА ОТ КОМПЛЕКТУЮЩИХ (T-20261124-08/2, правило Г): категория в карантине без размеров, чья роль дана предком при неподтверждённом
# листе или чьи названия — слова-комплектующие, теряет роль мебели (`product_kind='component'`, строка не уходит в архив). Стоит после
# dimless и ДО dim_prior/capabilities/candidates; load3 и category_map --apply роль у таких строк не возвращают (липкость). Пока
# `rules/component-guard.json:enabled=false` (до слова директора и миграции 019) шаг ничего не читает и не пишет.
step component_guard "$PY" component_guard.py --nightly
step dim_prior_cal "$PY" dim_prior.py --calibrate
step dim_prior "$PY" dim_prior.py --apply

# 2b-ter. СТОРОЖ РАЗМЕРОВ: кто молча выпадает из работы. Подключили Орматек — часть его товаров
# загрузчик не понял и выбросил; заметили случайно, через демо. Сторож считает по магазину и роли,
# тревожит только там, где данных хватает (n≥20) и где размеры нужны по способу отрисовки.
# ПОСЛЕ приора (иначе отчитывался бы о дырах, которые только что закрыли) и ДО платных шагов.
step dim_audit "$PY" dim_audit.py --warn

# 2c. КАРТОЧКИ ТОВАРОВ: наличие по свидетельству, а не по факту «есть в фиде» (31.08).
# Стоит ЗДЕСЬ, до capabilities/candidates/cutout/sets_*: иначе снимки пула и очередь мешей
# соберутся с товарами, которых уже нет в продаже, и лечение опоздает на сутки.
# Внутри: обход по бюджету → наблюдения → гейты магазинов → подтверждение → reconcile наличия.
step stock_check "$PY" stock_check.py --limit "${STOCK_CHECK_LIMIT:-3500}"
# ПРАВДИВАЯ ЦЕНА (conv-10): после свежих наблюдений страниц — что показывать, фид или страницу, по правилу магазина
STEP_DB_WAIT=60 step price_truth "$PY" price_truth.py
# ФОТО ВСЕГО ПУЛА — обход по кругу с бюджетом времени (владелец 26.08: «чтоб всегда были актуальные
# ссылки и фотки»). ДО оценки стиля, обогащения и очереди моделей (conv-05): они читают
# `products.photo_alive`, который пишет этот шаг (`--sync-db` в конце обхода). 16 потоков ≈ 14 ссылок/с.
STEP_DB_WAIT=60 step pool_photos "$PY" img_alive.py --pool --minutes "${PHOTO_SWEEP_MIN:-25}"
# фото товаров комнат — то же правило и кэш, писатель `room_catalog.photo_alive` (T-20261106-84); показ комнат его читает
# мёртвый адрес фида в room_catalog → живой из products (Z60 22.12): загрузка комнат каждую ночь пишет адрес фида заново, и товар с готовой
# моделью и живым фото выпадал из показа; строго ДО проверки фото комнат — она тут же проверит новые адреса
step rooms_photo_heal "$PY" room_photo_heal.py
step rooms_alive "$PY" img_alive.py --rooms --minutes "${ROOMS_ALIVE_MIN:-10}"
# доля мёртвых фото по магазину — тревога в сводку (совет 299: у «Твоего дома» 95,7 % висели 10 дней молча)
step photo_dead_watch "$PY" photo_dead_watch.py

# 3. Отпечатки картинок по кэшу — бесплатно, ловит «URL сменился, картинка та же»
step phash "$PY" phash.py --from-cache

# 4. Обогащение НОВИНОК и тех, у кого сменился смысл. Дельта, обычно единицы процентов пула.
# --vision: стиль по тексту совпадает с фото лишь в 16% — фото обязательно (картинки дельты
# качаются в кэш перед отправкой, со счётчиком и стоп-предохранителем).
# ОПТИМИЗАЦИЯ 17.08 (владелец принял): дельта новинок — с дневным лимитом (ENRICH_DAILY_LIMIT, по умолчанию
# 200 карточек = ≤400 запросов luna+фото); эскалация — ТОЛЬКО вручную (`enrich.py --escalate --limit N`);
# судья сетов — по команде; дрифт-судья — раз в неделю (enrich_wait). Расход — `enrich.py --spend 7`
# --batch снят (29.08): Batch API живёт только на прямом OpenAI, а кредиты там кончились.
# Синхронный путь идёт через Vercel-шлюз (ADR-0181); вернуть --batch — когда владелец пополнит
# OpenAI и захочет половинную цену на больших партиях.
paid_step enrich "$PY" enrich.py --pool --vision --limit "${ENRICH_DAILY_LIMIT:-200}"
# 4b. ТОЧНЫЙ стиль-скоринг новинок (владелец 29.08): правила паспортов → CLIP → gpt-6-luna,
# балл 0–10 по 6 стилям + universal. Кэш по mid-eid — скорится только дельта, обычно единицы.
# ОБЫЧНЫЙ шаг, не за openai.off: канал — Vercel AI Gateway (ADR-0181), рубильник OpenAI его
# не касается, а дневной предел и кэш держат расход в копейках.
# Потолок 1000/день (владелец 11.10): после перехода на gpt-6-luna тысяча товаров стоит ~$0.024,
# то есть дневной максимум — около двух рублей; прежние 300 задерживали бы разбор завала новинок.
step style_score "$PY" style_score.py --limit "${STYLE_DAILY_LIMIT:-1000}"
# стиль комнат (T-20261106-84) — тот же скорер, дневной потолок шлюза общий, платим только за новые модели. Спальня — файл
# `style-scores-bedroom.json` (его читают сборщики), прихожая — `--db` (её стиль читают из `product_style_scores`)
paid_step style_bedroom "$PY" style_score.py --source room_catalog --limit "${STYLE_ROOMS_LIMIT:-200}"
paid_step style_hall "$PY" style_score.py --source hall --db --limit "${STYLE_ROOMS_LIMIT:-200}"
# 4c. СКОЛЬКО ПРЕДМЕТОВ В ОДНОЙ ПОКУПКЕ (владелец 01.09): стулья продаются комплектами по 2/4/6,
# и в фиде этого нет — число берётся из названия, описания или с фото. Считается ОФЛАЙН и
# ложится в `product_pack`; прод и демо читают готовое, модели на проде нет. Дельта: только
# новые товары ролей, где комплекты бывают, — обычно единицы в день.
step pack_qty "$PY" pack_qty.py --roles "${PACK_ROLES:-стул,табурет,пуф}" --limit "${PACK_DAILY_LIMIT:-150}"

# 4b. Отправили — обязаны забрать (ADR-0073): ожидание фоновое (пакет считается до 24 ч),
# успех = id-файл заархивирован; после забора enrich_wait сам пересоберёт индекс и комплекты.
if [ -s enrich-batch-id.txt ]; then
  nohup bash enrich_wait.sh >> "$LOG" 2>&1 &
  echo "пакет отправлен — enrich_wait.sh ждёт и заберёт в фоне (pid $!)" >> "$LOG"
fi

# 5. Индекс кандидатов и здоровье комплектов (по текущим данным; после забора батча
# enrich_wait обновит индекс ещё раз — уже с новинками)
# 4c. Q6a свода №13: capability-проекция каталога (product_capabilities) — детерминированно из
# params/габаритов/актуального обогащения; второй пересчёт — в enrich_wait.sh после забора батча
step capabilities "$PY" capabilities.py --build --export
# 5a-1. ССЫЛКИ: форма — по ВСЕМУ каталогу (секунды). Живость карточек — не здесь, а в
# stock_check (шаг 2c): прежний `--probe` писал вердикт прямо в in_stock, и его стирал load3.
step link_shape "$PY" linkcheck.py --shape
step candidates "$PY" candidates.py --build
# ЭТАП ОБРЕЗКИ ФОТО (порядок владельца 29.08). Стоит ПОСЛЕ отбора и ДО очереди мешей.
# СЕЙЧАС — только разметка (решение владельца 29.08): хеши фото считаются каждую ночь (смена
# картинки ловится сразу и бесплатно), а САМИ МАСКИ не режутся — их посчитает нода Salad
# (MODE=mask_only), когда освободится от пилота мешей. CUTOUT_DAILY_MAX=0 и есть этот режим;
# включение масок = убрать переопределение и выбрать CUTOUT_BACKEND=salad.
step cutout env CUTOUT_DAILY_MAX=0 CUTOUT_SHA_MAX=1000 "$PY" cutout_sync.py
# хеши и вырезка товаров комнат (T-20261106-84) — своим лимитом, гостиную не трогает. Вырезка платная (fal ≈ $0.0008/фото):
# потолок `CUTOUT_ROOMS_MAX` — 300 фото за ночь (≈ $0.24; ведущий 06.11, T-20261105-46/3), 0 — только хеши (бесплатно).
# Стоп при блокировке fal и после 10 отказов подряд — T-20261105-46/3 (WARN в сводку).
# Дальше — строка на комнату в дайджест: статусы её шагов одной строкой.
step rooms_cutout env PHOTO_ROOMS_LIMIT="${PHOTO_ROOMS_LIMIT:-500}" CUTOUT_ROOMS_MAX="${CUTOUT_ROOMS_MAX:-300}" "$PY" cutout_sync.py --rooms-only
room_digest() {                 # room_digest <комната> <метка=шаг…> — строка дайджеста: статусы шагов комнаты одной строкой
  local room="$1"; shift; local s="" p
  for p in "$@"; do s+="${s:+ · }${p%%=*} ${RES[${p#*=}]:-нет}"; done
  echo "DIGEST:$room: $s" >> "$LOG"
}
room_digest спальня каталог=room_catalog адрес=rooms_photo_heal фото=rooms_alive стиль=style_bedroom вырезка=rooms_cutout
room_digest прихожая каталог=hall_catalog адрес=rooms_photo_heal фото=rooms_alive стиль=style_hall вырезка=rooms_cutout
# МИНИАТЮРЫ ТОВАРОВ ДЛЯ ЛК «Магазины → Товары» (Z344, план Z341, ответ a5 ❓39): ночной шаг — новые и сменившиеся фото, неоткрывшиеся по сроку, ≤ `limit` за ночь, 2 соединения на магазин.
# Стоит после вырезки (свежий `source_sha`) и до тяжёлого shadow_backfill; лёгкий (внешний потолок 15 мин, без heavy-slot), 0 долл., базу и сайт не пишет, файлы не удаляет.
# РУБИЛЬНИК `rules/lk-thumbs.json:nochnoj_tick` — ВЫКЛ по умолчанию: шаг остаётся в цепочке, пишет «выключен» и выходит с 0. Включает директор (слово) после первого полного прохода и манифеста на pakardev;
# без манифеста (< `min_ok_dlya_tika` готовых) шаг сам не стартует (WARN lk_thumbs_net_manifesta): полный проход ночью на pakardev не допускаем. Сбой не останавливает цепочку. Выкладка на сайт (`--publish`) в ночи НЕ участвует.
step lk_thumbs timeout -k 20 900 "$PY" lk_thumbs.py --nochnoj --out "$HOME/scout-scenes/lk-thumbs"
# ТЕНЬ ПАСПОРТОВ ТИПОВ, фаза 1 (T-20261120-151/6–7, план mesh-type-passports-01): проход по УЖЕ вырезанным фото (кровать К1, подушка К3) — вердикты сторожей в таблицу
# `passport_shadow`, ничего не блокирует и не платное (нового запроса к fal/Salad нет; скачивается только исходник кровати). Квота: ≤400 строк и ≤1800 с (SHADOW_BACKFILL_*),
# внешний потолок `timeout` 2400 с; один проход за раз (замок), `attempts` — не чаще раза в сутки. Без миграции 018 — одна WARN и пропуск. Выключатель PASSPORT_SHADOW=0.
# Сбой шага (в т.ч. FAIL от timeout) вырезку и очередь мешей не останавливает: стоит после вырезки и не влияет на спрос.
step shadow_backfill timeout -k 20 2400 env SHADOW_BACKFILL_MAX="${SHADOW_BACKFILL_MAX:-400}" SHADOW_BACKFILL_BUDGET_S="${SHADOW_BACKFILL_BUDGET_S:-1800}" "$PY" cutout_sync.py --shadow-backfill
step sets_index "$PY" sets_incremental.py --index
step sets_check "$PY" sets_incremental.py --check
# 6→5b. Отчёт по комплектам: что из показываемого пользователю мертво/ждёт подтверждения
# (данные — из product_page_status, шаг 2c). Проверок и записей здесь больше нет.
# ПРОВЕРКИ ЦЕПОЧКИ ПО БИЗНЕС-ПРАВИЛАМ (владелец 13.10). Чистые правила живут в CI
# (`tests_chain.py --selftest`), а здесь — инварианты по ЖИВЫМ данным: роль витрины равна канону,
# прошедший все условия помечен «нужен меш», при спросе очередь не пуста, сторожа стоят в
# расписании. Расхождение печатает `WARN:` и уезжает в дайджест: все поломки 11–12.10 месяцами
# прятались именно потому, что шаг молчал и выглядел здоровым.
step chain_checks "$PY" tests_chain.py --live
step health "$PY" health.py
step metrics "$PY" sync_metrics.py
# СТОРОЖ НАЛИЧИЯ (31.08): in_stock обязан совпадать с формулой «фид И программа И карточка».
# Расхождение = кто-то снова пишет наличие мимо reconcile — ловим в ту же ночь, а не через месяц.
step stock_audit "$PY" stock_truth.py --audit
# 5b. АВТОЗАМЕНА выбывших (владелец 2026-08-07: «товар заменяться должен автоматом, если
# наличия нет»): запасной той же роли, в наличии, ±30% цены, с перепроверкой пропорций;
# без замены — комплект честно помечается. Бэкап sets3.json пишет сам heal.
# ЕДИНСТВЕННЫЙ ПИСАТЕЛЬ БАНКА (conv-14 шаги 4–5, Codex 22.10 § 2): при `rules/bank-candidate.json:write_enabled=true` живой
# sets3.json пишет только `bank_refresh` (сразу за bank_promote, со снимком-поколением и откатом); прежние --apply-писатели
# (sets_heal, sets_pairs, sets_contracts, недельные sets_refresh/sets_pairs_w) не идут, медиа — сухим прогоном (в банк их кладёт
# писатель), а sets_reindex/set_ids/resolve_affected и страницы changes/reserve/layout — после писателя. Флаг — ОДИН раз за ночь; false или ошибка
# чтения — ночь ровно как прежде (порядок сверяет `tests_refresh_order.py`)
BANK_WRITE=$("$PY" bank_refresh.py --enabled 2>/dev/null || echo 0)
MEDIA_APPLY=--apply; [ "$BANK_WRITE" = 1 ] && MEDIA_APPLY=
# ЗАМОК экзамена (17.08): банки под бегущими воркерами не менять — heal/refresh/сборка отложены до завтра
if [ -f exam.lock ]; then echo "exam.lock: идёт экзамен — sets_heal/sets_refresh пропущены" >> "$LOG"; else
# 5b-0. МЕДИА БАНКА = КАТАЛОГ (26.08). Фото и ссылка — производные данные: держать их в банке
# замороженными означает показывать чужую картинку и мёртвую реф-ссылку (найдено 1490 позиций
# с фото ДРУГОГО товара). Сверяем перед лечением, чтобы лечение решало по актуальным данным.
step bank_media "$PY" catalog_media.py $MEDIA_APPLY
# ФОТО ПРОВЕРЯЕМ КАЖДЫЙ ДЕНЬ, А НЕ РАЗ В 14 ДНЕЙ (владелец 26.08: «чтоб всегда были актуальные
# ссылки и фотки»): ссылок в банке ~750, это минуты; TTL кэша остаётся для пула замен.
step bank_photos "$PY" img_alive.py --scan --force
# Лечение и контракты — только на СВЕЖИХ данных (Codex P1-9): при упавших candidates или
# sets_index они правили бы банк по вчерашнему снимку.
if [ "$BANK_WRITE" = 1 ]; then
  echo "write_enabled: живой банк пишет только bank_refresh — sets_heal/sets_pairs/sets_contracts не идут" >> "$LOG"
elif [ "${RES[candidates]:-FAIL}" = ok ] && [ "${RES[sets_index]:-FAIL}" = ok ]; then
step sets_heal "$PY" sets_incremental.py --heal --apply
# 5b-0b. ПАРА КРЕСЕЛ — ОДНА МОДЕЛЬ (conv-12 п.2, владелец 20.10): heal меняет основное кресло — экземпляр пары следом.
# Раньше синхронизация жила только внутри contracts, а тот стоял на предохранителе (27 сетов с разными креслами).
step sets_pairs "$PY" sets_incremental.py --sync-pairs --apply
# 5b-1. КОНТРАКТ СЛОТА И ЖИВОЕ ФОТО (владелец 26.08: «товар без фото не должен участвовать —
# пересчитывать надо на этапе сетов»): позиция вне конверта слота или с мёртвой картинкой
# ЗАМЕНЯЕТСЯ, и только если замены нет — снимается с записью coverage_gap.
step sets_contracts "$PY" sets_incremental.py --enforce-contracts --apply
else
  echo "candidates/sets_index не прошли — heal и contracts пропущены" >> "$LOG"
fi
# после замен индекс и медиа обязаны сойтись с банком СЕГОДНЯ
step bank_media2 "$PY" catalog_media.py $MEDIA_APPLY
# один товар — одно название во всех копиях (T-20261119-07/5 п.5): только отчёт, ничего не чинит; WARN — в сводку дня
step names_drift "$PY" names_drift.py
fi
bank_index_steps() {
# W5: после замен индекс обязан сойтись с sets3 СЕГОДНЯ, а не завтра
step sets_reindex "$PY" sets_incremental.py --index
# Стабильный set_id новым комплектам + карта «номер → id». Сцены и отчёты пока живут на НОМЕРАХ
# (`setN-base`), поэтому шаг ещё и кричит, если номера уехали относительно вчерашней карты:
# иначе точечная пересборка честно пересчитает не те сеты.
step set_ids "$PY" set_identity.py --apply
# Пересчитываем солвером ТОЛЬКО сцены изменившихся комплектов: полный экзамен после одной
# замены — трата часов, а «пересчитать что-нибудь» даёт отчёт-франкенштейн (часть сцен старым
# составом). Шаг сам останавливается, если карта «номер → id» уехала.
step resolve_affected "$PY" resolve_affected.py --run
# Что именно поменялось за две недели — человеку, на хаб /test/
step changes_page "$PY" set_changes_page.py --publish
# Покрытие резерва: у скольких занятых слотов есть готовая подмена. Пока метрика теневая —
# по ней владелец и решит, когда включать жёсткий гейт «сеты только с мешами».
step reserve_cov "$PY" reserve.py
# W5: терра-эскалация слабых карточек — в кроне с дневным капом (разовая добивка новичков
# трёх свежих фидов ~3.2k, дальше капли; владелец 10.08 подтвердил)
# paid_step escalate — снято из ежедневного цикла (17.08): эскалация до 400/день была главным постоянным расходом; вручную партиями

# 7. Страница расстановок владельцу — пересобирается и публикуется КОНВЕЙЕРОМ ежедневно
# (требование владельца 2026-08-07: никаких ручных сборок). Набор сетов — референсная десятка.
step layout_page env LAYOUT10_PUBLISH=1 "$PY" layout10_page.py 1 14 21 29 55 59 66 84 113 117
}
# при включённом писателе банк меняется позже (bank_refresh) — индекс, set_id, пересчёт сцен и страницы по банку (изменения,
# резерв, расстановки) идут за ним, иначе показывали бы банк прошлой ночи (T-20261022-25/1)
[ "$BANK_WRITE" = 1 ] || bank_index_steps

# 7b. ДЕМО ИНТЕРАКТИВНОГО ПЛАНИРОВЩИКА — тоже ежедневно (26.08): банк меняется каждый день,
# и страница с вчерашними товарами показывает мёртвые карточки.
# ПУБЛИКАЦИЯ МЕШЕЙ НА ПРОД — ПЕРЕД пересборкой витрины (13.10). Меши доезжали до базы и там
# стояли: в базе 4 222 готовых модели, а витрина решала «есть ли меш» по индексу прода, где с
# пилота лежало 590 и не прибавлялось. Публикация жила внутри волны за флагом MESH_SHOW_GALLERY=0
# (решение 31.08 «соберу утром руками») и руками не собиралась — волна 12.10 сделала 986 мешей,
# и ни один не появился в демо. Шаг обязан идти ДО `flat215_demo`, иначе страница соберётся по
# вчерашнему индексу.
# НЕДОБОР ЛЕНТЫ ЗАМЕН ПО ПОЛОСЕ (план demo-20 В1, владелец 22.10 TG 793): готовность мешей — свежая (ранние идемпотентные
# семейства и привязка, как в mesh_wave_start.sh; поздняя привязка в мешевом блоке остаётся), затем `demo_band` считает
# недобор, `mesh_publish` выкладывает готовые под него — в ту же ночь, без лага в сутки (Codex 22.10)
# ПОРЯДОК КАНДИДАТА (T-20261023-08, Codex 23.10 `_intake/codex/bank-candidate-stability-2026-10-23-answer.md`, план conv-14b):
# обогащение/журнал → семейства → привязка → сборка кандидата (чёрный список строит САМА в начале из ТЕКУЩИХ решений журнала и
# failed_terminal с семейством, `compose_gates._blocked`) → ожидание ячеек → promote. Ночь 23.10: ожидание считалось внутри
# bank_prepare ДО привязки — меш, привязанный этой ночью, promote видел бы только завтра, а обогащённый этой ночью товар сборка и
# ожидание считали «не мешепригоден» ещё сутки (27 товаров divan.ru, 31 ячейка). Отступление от Codex (привязка ПЕРЕД сборкой, а не
# между сборкой и ожиданием): сборка берёт в мешевую роль только мешепригодное (`compose_gates.mesh_unfit` по `mesh_required`),
# ей нужна свежая пометка; семейства и привязка идемпотентны и меняют только каталог, кандидат их не читает и не пишет.
step mesh_family_early "$PY" mesh_family.py --fill
step mesh_bind_early "$PY" mesh_bind.py
# КАНДИДАТ БАНКА (conv-14 шаг 2.2): сборка `sets3.next.json` (сырая сборка → медиа из каталога → только файл кандидата,
# `set_identity.write_bank`; ~11 мин), инварианты против живого (идентичность — фатально). За флагом
# `rules/bank-candidate.json:prepare_enabled` (выключен — ok «выключено»); сбой — FAIL в дайджест, прежний кандидат цел
# ОЖИДАНИЕ ЯЧЕЕК (`bank_pending --night`): только если bank_prepare этой ночи довёл кандидат до суда (`pending_due` в отчёте) —
# после привязки, перед promote; чёрный список состояния и спрос мешей кандидата — отсюда
# ПОДМЕНА ГОТОВЫХ ЯЧЕЕК — ПОКА ТОЛЬКО ОТЧЁТ (conv-14 шаг 3): ready-ячейки кандидата ∩ строгая чистота, предел 25 %, смешанный
# банк (номера и set_id на месте, связки крупной мебели, тиры), экзамен по сценам продвигаемых → manifest
# ~/scout-scenes/bank-promote.json. sets3.json не пишет (писатель — bank_refresh ниже; тогда же reindex/set_ids — после него).
# За флагом rules/bank-candidate.json:promote_enabled (выключен — ok «выключено»); сбой — FAIL в дайджест
# ЦЕПОЧКА НОЧИ (room-bank-01 этап А, Codex 06.11 § 4–5): один номер ночи `BANK_RUN_ID` на prepare → pending → promote → refresh;
# каждый шаг принимает только свой номер и кандидата этой ночи (`bank_run.py`); шаги — через `&&`: упал один — следующие шаги
# банка в эту ночь НЕ идут (строка в дайджест, живой банк не тронут), остальная ночь — как прежде.
BANK_RUN_ID="night-$(date +%Y%m%dT%H%M%S)-$$"
bank_chain_ok=0
if step bank_prepare "$PY" bank_prepare.py --run-id "$BANK_RUN_ID" \
   && step bank_pending "$PY" bank_pending.py --night --run-id "$BANK_RUN_ID" \
   && step bank_promote "$PY" bank_promote.py --run-id "$BANK_RUN_ID"; then
  bank_chain_ok=1
else
  echo "DIGEST:банк: цепочка ночи $BANK_RUN_ID остановлена на сбое (prepare → pending → promote → refresh) — дальше шаги банка не шли, живой банк не тронут" >> "$LOG"
fi
# ПИСАТЕЛЬ ЖИВОГО БАНКА (conv-14 шаг 4) — только при write_enabled и целой цепочке этой ночи: manifest этой ночи (тот же номер) →
# снимок-поколение → намерение → атомарная запись → журнал; прерванная запись доводится/возвращается при следующем старте;
# строки DIGEST: (снято / добавлено / ждёт меш) — в дайджест; откат — `bank_refresh.py rollback <поколение>`
if [ "$BANK_WRITE" = 1 ]; then
  [ "$bank_chain_ok" = 1 ] && step bank_refresh "$PY" bank_refresh.py --run-id "$BANK_RUN_ID"
  bank_index_steps
fi
# БАНКИ КОМНАТ НОЧЬЮ (room-bank-nightly-04 = К4 room-conveyor-02, T-20261106-89). Спальня и прихожая — свой кандидат каждую ночь:
#   свежая привязка товар→меш (`room_bindings --build`: готовность мешей для сборщиков) → сборщик комнаты (`sets-<комната>.next.json`
#   атомарно и ПОСЛЕ проверки; жёсткое нарушение — FAIL, прежний кандидат цел) → сухой суд `room_bootstrap check --night` (полнота
#   матрицы, id от ячейки, происхождение, раскладка; не годен — WARN в сводку, живой банк не тронут) → цепочка банка комнаты
#   prepare → pending → promote → refresh со своим номером ночи — только при `rooms.<комната>.prepare_enabled` (по умолчанию
#   выключено; у спальни шаги настоящие с этапа Ж — `room_bank_chain.py`, новые ячейки писатель кладёт в хвост; прихожая — каркас
#   и откажет). Сборщик — при `rooms.<комната>.enabled`
#   (флаг БАНКА комнаты, не показа: `rooms[].enabled` витрины на сборку не влияет, room-bank-01 этап Д). Сбой комнаты гостиную,
#   публикацию и витрину не трогает: шаги — `step`, строка комнаты — в дайджест. Живой банк комнаты — по слову ведущего
#   (`room_bootstrap.py run --confirm-lead`).
# ПОРЯДОК НОЧИ КОМНАТЫ (room-bank-01 этап Д, T-20261107-04): блок гостиной (выше) → room_catalog (голова ночи) → привязка →
#   ПОДГОТОВКА (сборщик + сухой суд) → [prepare_enabled] bank_prepare → меши КАНДИДАТА на прод (`mesh_publish --rooms-only`,
#   ROOM_PUBLISH=<комната>=next: модели новых ячеек выложены ДО суда, иначе суд видит «меш не опубликован») → снова привязка
#   (`published_3d` по выложенному) → bank_pending → [promote_enabled] bank_promote → [write_enabled] bank_refresh → ПРОВЕРКА
#   СОСТОЯНИЯ → демо → публикация. Шаги цепочки — через `&&` (`room_chain`): упал один — дальше по комнате не идёт, живой банк
#   комнаты остаётся последним годным (писатель не дошёл или вернул снимок), гостиная, публикация мешей и витрина идут.
#   ПРОВЕРКА СОСТОЯНИЯ `bank_refresh --room X state` — у КАЖДОЙ комнаты и при выключенных флагах (витрина читает живой банк
#   независимо от флагов банка): живой = журнал, незавершённой записи нет. Не определено (FAIL) — витрина в эту ночь не
#   собирается и не публикуется (на проде остаётся вчерашняя), строка в дайджест.
room_flag() { local v; v=$("$PY" room_bank_spec.py --room "$1" --flag "$2" 2>/dev/null) || v=0; [ "$v" = 1 ] && echo 1 || echo 0; }
res_okw() { case "${RES[$1]:-}" in ok|warn) return 0 ;; esac; return 1; }   # шаг прошёл (ok или warn)
room_chain() {                  # room_chain <комната> — цепочка банка комнаты за её флагами; 0 — дошла, докуда разрешено; 1 — сбой
  local room="$1" rid="$BANK_RUN_ID-$1"
  step bank_prepare_$room "$PY" bank_prepare.py --room "$room" --run-id "$rid" || return 1
  step mesh_cand_$room env ROOM_PUBLISH="$room=next" "$PY" mesh_publish.py --rooms-only || return 1
  step room_bindings_$room "$PY" room_bindings.py --build || return 1
  step bank_pending_$room "$PY" bank_pending.py --room "$room" --night --run-id "$rid" || return 1
  if [ "$(room_flag "$room" promote_enabled)" != 1 ]; then RES[bank_promote_$room]=выключено; return 0; fi
  step bank_promote_$room "$PY" bank_promote.py --room "$room" --run-id "$rid" || return 1
  if [ "$(room_flag "$room" write_enabled)" != 1 ]; then RES[bank_refresh_$room]=выключено; return 0; fi
  step bank_refresh_$room "$PY" bank_refresh.py --room "$room" --run-id "$rid"
}
rooms_on=""; rooms_undef=""
for room in bedroom hall; do [ "$(room_flag "$room" enabled)" = 1 ] && rooms_on+="$room "; done
# СТОРОЖ ИЗГОЛОВЬЯ КРОВАТЕЙ (T-20261110-20/3) — ДО привязки, чтобы блок действовал в ту же ночь: все решения «кровать»
# сверяются с геометрией (спинка — самый высокий торец). Боком у авто-решения, подтверждено формой → доворот тем же путём
# (orientation_state; прод orient.json — со следующей волной мешей, «ориент-паблиш»); без ясного торца или разворот 180° →
# headboard_sideways/headboard_flip = `orientation_mismatch` в привязке. Решения человека не трогает; неизменённые — по кэшу.
# Новые кровати ночного каскада (`orient_worker --run` ниже) свидетель проверяет сам внутри `decide`. Только когда привязку
# пересобирают (блок действует через неё), как сторож цвета ниже — шаги банка комнат (`tests_refresh_order.ROOM_BANK`)
[ -n "$rooms_on" ] && step orient_bed_guard "$PY" orient_worker.py --bed-guard --apply --out bed-guard-last.json
# СТОРОЖ «МЕШ НЕ ТОГО ЦВЕТА» (T-20261107-14/2): видимый цвет модели (× подкраска сцены) против фото товара по вчерашней
# привязке → таблица вердиктов; следующая сборка привязки отмечает вариант семьи `mesh_color_mismatch` (не в ленту и не в
# вариант, кандидат на свой меш). Строка DIGEST «отмечено N, из них в ленте было M; свои меши с расхождением: K» (свои — только
# числом, без WARN: К8 отложен, T-14/3; список own-mismatch.tsv рядом с таблицей). Сбой — FAIL
# шага, привязка идёт без отметок (fail-open). Только когда привязку пересобирают (иначе таблицу никто не прочтёт)
[ -n "$rooms_on" ] && step mesh_color_guard "$PY" mesh_color_check.py guard
# СЕРАЯ КРЫШКА — МЯГКИЙ КАРАНТИН (T-20261119-101/3, Codex 19.11): по ВСЕМ мешам детектора (`current.json` сторожа: owner + glb_sha, варианты семьи
# наследуют owner), а не по списку осей; строка только с причиной grey_top статус ревизии НЕ меняет (модель в индексе, замену ищут, роль не пустеет —
# `room_bindings.soft_sql`), прежние quarantine «только из-за grey_top» возвращаются в prev_status общим правилом; автоснятие auto_release_* решением не
# считается; пишет список удержания болванок (читает прополка `salad/prune_shapes.py`). Сразу после сторожа, ДО первой привязки — её индекс читает мягкий набор
[ -n "$rooms_on" ] && step grey_sync "$PY" mesh_quarantine.py --sync-grey
[ -n "$rooms_on" ] && step room_bindings "$PY" room_bindings.py --build --digest   # DIGEST правил роли и запасного пути (T-25/5)
for room in bedroom hall; do
  if [[ " $rooms_on " != *" $room "* ]]; then
    RES[compose_$room]=выключено
  else
    if step compose_$room "$PY" compose_$room.py; then
      step room_check_$room "$PY" room_bootstrap.py --room "$room" check --night
    fi
    # warn сборки (стиль пропущен по правилу ядра, T-89/2) — кандидат записан, цепочка идёт; FAIL — кандидата нет;
    # суд упал (не WARN «не годен», а сбой самого суда) — цепочку не начинаем
    if [ "$(room_flag "$room" prepare_enabled)" != 1 ]; then RES[chain_$room]=выключено
    elif ! res_okw compose_$room; then RES[chain_$room]="нет кандидата"
    elif ! res_okw room_check_$room; then RES[chain_$room]="суд не прошёл"
    elif room_chain "$room"; then RES[chain_$room]=ok
    else RES[chain_$room]=FAIL; fi
    # ТЕНЬ (этап Е): настоящий писатель — в КОПИЮ живого банка, откат по SHA, копия = живой «до»; живое, прод и сеть не трогает;
    # сбой — WARN (код 0), ночь идёт. Нужен кандидат этой ночи (сборка ok|warn)
    if [ "$(room_flag "$room" rehearse_enabled)" != 1 ]; then RES[bank_rehearse_$room]=выключено
    elif ! res_okw compose_$room; then RES[bank_rehearse_$room]="нет кандидата"
    else step bank_rehearse_$room "$PY" bank_rehearsal.py --room "$room"; fi
  fi
  step bank_state_$room "$PY" bank_refresh.py --room "$room" state || rooms_undef+="$room "
done
room_digest "спальня (банк)" привязка=room_bindings сборка=compose_bedroom суд=room_check_bedroom цепочка=chain_bedroom репетиция=bank_rehearse_bedroom состояние=bank_state_bedroom
room_digest "прихожая (банк)" привязка=room_bindings сборка=compose_hall суд=room_check_hall цепочка=chain_hall репетиция=bank_rehearse_hall состояние=bank_state_hall
step demo_band "$PY" demo_band.py --report
[ -n "${DEMAND_READY:-}" ] && mesh_demand_ready load3 stock_check pool_photos capabilities mesh_family_early mesh_bind_early \
  bank_pending room_bindings demo_band
# деньги мешей комнат (владелец 12.11, TG 1167): ≥ 80 % потолка → WARN в сводку и тревога alert.sh раз в сутки (room_mesh_demand.budget_warn)
step room_mesh_budget "$PY" room_mesh_demand.py --ledger
# меши комнат — на прод вместе с гостиной (`room_publish.py`), только комнаты с `rooms.<комната>.publish` (live|next); пусто — как прежде
ROOM_PUB=$("$PY" room_bank_spec.py --publish 2>/dev/null || true)
if [ -n "$ROOM_PUB" ]; then step mesh_publish env ROOM_PUBLISH="$ROOM_PUB" "$PY" mesh_publish.py
else step mesh_publish "$PY" mesh_publish.py; fi
# комментарии владельца к браку мешей за неделю (план mesh-audit-comments) — строкой DIGEST в утреннюю сводку; разбор — --comments
step mesh_comments "$PY" mesh_decisions.py --comments --since 7d --digest
# решения владельца по развороту моделей (/test/orient-review/) → orient.json прода слиянием (flat3d-sims-ux A1)
step orient_pull "$PY" orient_review.py --pull
# записи разворота, которые ничего не меняют на экране (решение = текущий вид, симметричные) — на прод слиянием
step orient_sync "$PY" orient_review.py --sync
# банк комнаты в неопределённом состоянии (room-bank-01 этап Д) — витрину не собираем и не публикуем: на проде вчерашняя
if [ -n "$rooms_undef" ]; then
  RES[flat215_demo]=FAIL; RES[flat215_publish]=FAIL
  echo "flat215_demo и flat215_publish пропущены: состояние банка комнат не определено (${rooms_undef% })" >> "$LOG"
  echo "DIGEST:!демо не собрано и не опубликовано: состояние банка комнат не определено (${rooms_undef% }) — на проде вчерашнее; разбор — bank_refresh.py --room <комната> state, затем recover" >> "$LOG"
else
  # ВИТРИНА: СБОРКА → ВОРОТА → ФОТО НЕЙРОСЕТИ → ПУБЛИКАЦИЯ (план photo-before-publish-01, T-20261107-34; владелец 07.11 TG 341, 356, 378)
  DEMO_OUT=${FLAT215_DEMO_OUT:-$HOME/scout-scenes/flat215-demo}   # папка сборки (`flat215_demo.py:OUT`) = что публикует publish_demo.sh
  step flat215_demo "$PY" flat215_demo.py
  # СОБРАННАЯ СТРАНИЦА — В БРАУЗЕРЕ (T-20261112-90): в витрину она едет сжатой (`page_build.mjs`), тесты читают исходник; здесь —
  # ошибки консоли, поток ракурсов (`lib/camfit.*.js`), функции прогрева, плашка `?perf=1`. Не прошла — в витрину кладётся исходник
  # как есть (работает, только тяжелее), шаг FAIL в дайджесте; публикация идёт дальше
  step page_check bash -c '. ../ops/node-env.sh && node ../ops/demo-walk/page-check.mjs --stage "$0" --src flat215-demo/index.html' "$DEMO_OUT"
  # ФОТО ТОВАРОВ ПРОБЫ АГЕНТА (T-20261110-25/2): плитки всех товаров банков пробы (гостиная `sets3.json`, спальня `sets-bedroom.json`)
  # тем же кодом витрины в её же папку `img/` — уезжают на прод с публикацией ниже (тур берёт `img/*` у /demo); уже скачанные не
  # перекачиваются, адрес без фото в банке — из каталога; отказы — счётчиком в журнал, больше четверти — WARN
  step trial_images "$PY" trial_bundle.py --cache-images
  # ПЛИТКИ — НА ПРОД НЕЗАВИСИМО ОТ ВОРОТ ВИТРИНЫ (T-20261218-siteno-404): тур отдаёт `img/*` 302 на /demo/img/, а полная выкладка ниже
  # могла не пройти (ворота priced_3d с 16.12) — скачанные плитки оставались только у нас, у товаров туров был 404. Довозим только
  # недостающие файлы, ничего не заменяя и не удаляя (`publish_demo.sh --plitki`); витрина и туры не меняются
  step trial_tiles_publish bash publish_demo.sh --plitki
  # лёгкие копии моделей демо — ворота публикации (demo-01): нет копий у моделей вариантов — демо не публикуется
  # БЕЗ РАКУРСОВ НЕ ВЫКЛАДЫВАЕМ (T-20261113-17/2, П1.59): шаг ракурсов сборки (`flat215_demo.py:demo_cams`) не уложился в срок —
  # у вариантов нет `v.cams`, телефон считал бы их сам с зависанием на десятки секунд. Проверка — ДО платной досъёмки фото (не платим
  # за сборку, которая не уедет); отказ — шаг FAIL, строка `DIGEST:!` в сводку, на проде прежняя витрина (`cams_gate.py`). Те же
  # ворота стоят в `publish_demo.sh` (ручная выкладка) и в перевыпуске туров (`tools/floorplan/reissue.py:one`)
  # В ЦЕНЕ — ЗНАЧИТ В 3D (T-20261113-23, П1.62; владелец TG 1619/1623): строка списка с ценой без места в сцене — отказ тем же
  # кодом сцены, что у страницы (`priced_vs_3d.py --guard`); во всех комнатах, спальни тоже (`REPORT_ONLY_KINDS` пуст после T-22)
  if step demo_rt bash ../assets/demo_rt.sh && step cams_gate "$PY" cams_gate.py --check "$DEMO_OUT/demo-data.json" \
     && step priced_3d "$PY" priced_vs_3d.py --guard "$DEMO_OUT/demo-data.json"; then
    # ДОСЪЁМКА ФОТО НЕЙРОСЕТИ — ДО ПУБЛИКАЦИИ, НА НОВОЙ СБОРКЕ (демо-29 → photo-before-publish-01): у вариантов без фото своей
    # расстановки «Сделать реалистичнее» страницей ИЗ ЛОКАЛЬНОЙ СБОРКИ (`DEMO_LOCAL`; номер состояния тот же, что увидит покупатель),
    # потолок трат — rules/demo-realistic.json (200 ₽, WARN в дайджест выше 100 ₽), трата — по счётчику шлюза; «сервер обновлялся» —
    # один повтор через 5 мин. Раньше снимали ПОСЛЕ публикации — до утра главная показывала новую расстановку без фото.
    # Публикация идёт ВСЕГДА (TG 378: «оставлять прежнее» — только про фото): не досняли — страница держит прежнее фото варианта
    # (`index.html:realisticPublishedShot`), их число — строкой проверки ниже. Платный шаг — под openai.off; итог — DIGEST, сбой —
    # WARN:demo_real (шаг warn, не FAIL). `PUB_PHOTOS_DONE=1` — фото этой сборки уже сняты, обёртка публикации их не повторяет
    paid_step demo_real env DEMO_LOCAL="$DEMO_OUT" bash ../ops/demo-real.sh
    [ "${OPENAI_OFF:-0}" = "1" ] && echo "DIGEST:фото нейросети: пропущено — платные шаги выключены (openai.off)" >> "$LOG"
    # АВТОПЕРЕВЫПУСК ТУРОВ (T-20261112-92, TG 873: «поправил тумбу — это должно везде автоматически работать»): сразу за
    # публикацией все живые туры агентов пересобираются «как есть» на новую витрину (`tools/ops/tour-reissue.sh`). ФОНОМ (`--bg`,
    # свой юнит): ночь не держит свой замок, пока проход ждёт очередь тяжёлых прогонов (до 2 ч) и идёт, — шаги ниже не ждут; шаг
    # пишет «запущен». Итог прохода и «демо = туры» — `~/remlab-logs/trial/reissue.log`, в сводку следующей ночи (`refresh_digest.py:
    # tour_passes`). Публикация зовётся с PUB_REISSUE=0 — свой хук `publish_demo.sh` не запускает второй проход. Публикация не
    # прошла — туры остаются на прежней витрине, шаг пропущен.
    if step flat215_publish env PUB_PHOTOS_DONE=1 PUB_REISSUE=0 bash publish_demo.sh; then
      step tour_reissue env TOUR_REISSUE_NIGHT=1 bash ../ops/tour-reissue.sh --bg --why ночь
    else
      echo "tour_reissue пропущен: демо не опубликовано — туры остаются на прежней витрине" >> "$LOG"
    fi
  else
    RES[flat215_publish]=FAIL; echo "flat215_publish пропущен: ворота demo_rt / cams_gate / priced_3d — на проде прежняя витрина" >> "$LOG"
    echo "DIGEST:фото нейросети: пропущено — демо не опубликовано (ворота demo_rt / cams_gate / priced_3d)" >> "$LOG"
  fi
fi
# ОТЧЁТ ОБ АРТЕФАКТАХ СЦЕНЫ ПО ОПУБЛИКОВАННОМУ (demo-05 п.1, 18.10): данные — с прода (то, что видит покупатель, даже если
# сегодняшняя публикация не прошла), лёгкие копии — то, что выложено на /rt/. Наезд > 2 см, модель без текстуры, нет ковра/вазы —
# одна строка `WARN:scene_artifacts:` с названиями вариантов (в дайджест); чисто — строка `scene_artifacts: OK — …` с числами
step scene_artifacts "$PY" scene_artifacts.py --data "https://remont-lab.online/demo/demo-data.json?v=$(date +%s)"
# прогрев кадров (b2b-08 п.4): у каждого стиля — черновой кадр свежего набора, без чьего-то нажатия «снять»
step demo_warm bash ../ops/demo-warm.sh
# ПРОВЕРКА ФОТО ПО ОПУБЛИКОВАННОМУ — КАЖДУЮ НОЧЬ, БЕСПЛАТНО (room-photos-07 п.5, T-20261106-88; T-20261107-20, -34): после прогрева
# кадров `--dry` по тому, что видит покупатель: строка «пустые пары комната × стиль» и «фото новой расстановки нет у N: показывают
# прежнее фото M» (+ WARN со списком). Идёт и при упавшей публикации, и при openai.off — сводка о фото не молчит
step demo_real_check bash ../ops/demo-real.sh --dry
# скорость фото нейросети за сутки (photo-speed-monitor-01, T-20261107-37): по журналу DEV-рендера, без сети и денег —
# строка DIGEST «заданий, ждал покупатель медиана / 90 %, модель, отказы» + WARN по rules/photo-speed.json (шаг warn, не FAIL)
step photo_speed "$PY" ../ops/photo-speed.py --digest
# CI на main (T-20261107-41, владелец TG 439 «на гитхаб опять ошибки сыпятся»): строка DIGEST «CI на main: зелёный / красный N ч ·
# шаг · коммит» по публичному API GitHub; красный — WARN:ci_status (шаг warn, не FAIL); API не ответил — «неизвестно», без WARN
step ci_status bash ../ops/ci-status.sh --digest
# живая проверка демо на проде после публикации (b2b-12): стили, кадры, замена, ссылка, английский
# ПОД ОЧЕРЕДЬЮ ТЯЖЁЛЫХ ПРОГОНОВ (T-20261127-175/demo-live-slot): playwright-браузер (headless_shell 10+ мин, замер ≈2,7 ядра) шёл МИМО heavy-slot —
# на pakardev нагрузка 27 на 16 ядер. Заявка: 3 ГБ, 3 ядра (без `--cores` вывелось бы 6 — «Playwright рисует 3D процессором»; здесь живая проверка
# страниц, замер 2,7), ждать очередь до часа — у самого шага своего таймаута нет (менеджер 27.11). Не дождался (код 124) — шаг FAIL и строка ERROR с причиной
# «очередь heavy-slot занята больше N мин», не молча; число секунд одно — последним аргументом (`$0`). Сторож `tools/ops/heavy_slot_guard.py` держит это в CI
step demo_live bash -c 'bash ../ops/heavy-slot.sh demo-live --min-gb 3 --cores 3 --timeout "$0" -- bash ../ops/demo-live.sh; rc=$?; [ "$rc" -eq 124 ] && echo "ERROR:demo_live: очередь heavy-slot занята больше $(($0 / 60)) мин — живая проверка демо не запускалась"; exit "$rc"' 3600

# 8. ЕЖЕНЕДЕЛЬНО (понедельник): полный перегон размещаемости всех сетов — решение владельца
# 2026-08-07 («прогон по остаткам раз в неделю достаточно»). Отчёт: solver-check-report.json.
# С 18.11 (T-20261112-56/3, refresh-split-01 вариант А, директор) сам `solver_full` (57 мин, 64 CPU-мин) здесь НЕ идёт: его запускает отдельный
# крон `solver_weekly.sh` ночью в понедельник (30 5 * * 1; свои замки, срок до 10:10, под heavy-slot). Тут — только итог в сводку дня.
if [ "$(date +%u)" = "1" ]; then
  # сверка книги о продукте с кодом советником (book-memory-sync п.4), отчёт в _intake/codex/
  step book_check bash ../book-check.sh
  step solver_weekly_last "$PY" solver_weekly_status.py --digest
  # В3 (владелец 07.08): точечное освежение сетов новинками — лучшая ступень стиля, ≤2 замен/сет
  # при включённом писателе (write_enabled) новинки приходят кандидатом банка — прямая запись не идёт (conv-14 шаг 5)
  [ -f exam.lock ] || [ "$BANK_WRITE" = 1 ] || step sets_refresh "$PY" sets_incremental.py --refresh --apply
  # refresh меняет основное кресло — пара следом (conv-12 п.2)
  [ -f exam.lock ] || [ "$BANK_WRITE" = 1 ] || step sets_pairs_w "$PY" sets_incremental.py --sync-pairs --apply
  # W5: после недельных замен — переиндекс и судья сетов (вернулся в цикл: баланс OpenAI есть,
  # владелец 10.08); судья смотрит коллажи и отмечает выбивающиеся предметы
  step sets_reindex_w "$PY" sets_incremental.py --index
  # paid_step sets_judge — снято из еженедельного цикла (17.08): судья сетов только по команде владельца
  # W5: еженедельный бэкап каталога (dev-БД существует в единственном экземпляре)
  step db_backup bash -c 'mkdir -p ~/backups && docker exec remlab-devdb pg_dump -U remlab remlab | gzip > ~/backups/remlab-devdb-$(date +%Y%m%d).sql.gz && ls -t ~/backups/remlab-devdb-*.sql.gz | tail -n +5 | xargs -r rm'
fi

# метка дня писалась ДО мешевого блока (Codex P1-9): его падение не давало перезапуститься
# в тот же день. Теперь — в самом конце.

# --- Меши товаров (план mesh-queue-orientation, ADR-0131): control plane в dev-Postgres,
# файл — только экспорт батча для Salad. Включается MESH_QUEUE=1; генераций здесь нет.
# Прежний инлайн-скрипт был неисправен (q25): $VENV не определён при set -u, путь строился
# относительно уже выполненного cd, «стол обеденный» резался в «стол».
# ВКЛЮЧЕНО ПО УМОЛЧАНИЮ (29.08): флаг MESH_QUEUE=1 никто не выставлял — cron его не передаёт,
# и весь мешевый блок (спрос, планировщик, покрытие, метрики) молча не срабатывал ни одной ночи.
# Триггер «новый товар → очередь мешей» обязан жить сам; выключение — MESH_QUEUE=0 явно.
if [ "${MESH_QUEUE:-1}" = "1" ]; then
  { step mesh_queue "$PY" mesh_queue.py --run &&
    # ПЛАНИРОВЩИК: задания создаются только на дневную партию, отобранную по приросту готовых
    # комплектов. Без него очередь в 13 000 бралась по алфавиту SKU, и меши появлялись
    # равномерно по каталогу — ни один сет не становился показываемым (критика Codex 29.08).
    step mesh_quarantine "$PY" mesh_quarantine.py --apply &&      # conv-04, ADR-0276: кривые по осям → карантин
    step mesh_quarantine_pull "$PY" mesh_quarantine.py --pull &&   # решения владельца со страницы /test/mesh-quarantine/
    step mesh_quarantine_page "$PY" mesh_quarantine.py --page --publish &&
    step mesh_bind "$PY" mesh_bind.py &&
    step mesh_schedule "$PY" mesh_scheduler.py &&
    step mesh_queue_export "$PY" mesh_queue.py --export mesh-queue-batch.json
  } || echo "[refresh] очередь мешей: ошибка (не блокирует конвейер)"
  # shadow-отчёт правила «сеты только с мешами» (фазы A..D — ADR-0131)
  step mesh_coverage "$PY" mesh_ready.py --coverage || true
  # Метрики конвейера: мерим ГОТОВЫЕ КОМПЛЕКТЫ и покрытие ячеек, а не число мешей.
  step pipeline_metrics "$PY" pipeline_metrics.py || true
  # каскад ориентации новых мешей + мост со страницей проверки (не блокируют конвейер). --recheck-roles (T-20261105-56/6):
  # и решения, устаревшие по смене роли товара (в общей квоте --limit); смена уже опубликованного yaw — review_pending
  # (`orient_worker.yaw_guard`), молча на прод не уходит
  step orient_worker "$PY" orient_worker.py --run --limit 100 --vlm --recheck-roles || true
  { step review_push "$PY" mesh_review_sync.py --push &&
    step review_pull "$PY" mesh_review_sync.py --pull
  } || echo "[refresh] мост review: нет токена или прод недоступен (не блокирует)"
fi

# СТЫКИ КОНВЕЙЕРА (conv-06, ADR-0272): числа на каждом стыке, сравнение с прошлым успешным прогоном, тревога только
# при смене состояния; страница /test/pipeline/. Последним — после мешевого блока, когда все числа дня готовы.
step pipeline_map "$PY" pipeline_map.py --publish || true
# книга о продукте → /test/book/ (book-memory-sync п.5): владелец читает свежую версию
step book_page python3 ../book-build.py --publish
# интеграционный тест конвейера на одноразовой базе (conv-06): мини-фид → схема → загрузка → подбор → стыки
step chain_dbtest "$PY" tests/pipeline_chain_dbtest.py

echo "$today" > "$STAMP"
