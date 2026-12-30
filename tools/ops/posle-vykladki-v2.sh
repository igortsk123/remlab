#!/usr/bin/env bash
# v2 (Z177-q69): + раздел 1б «вход настроен» (имена в контейнере, пусто = не готово); остальное — как у v1.
# Z177-n87: проверка ПОСЛЕ выкладки пакета на прод (кабинет, Админ, вход через бота). Только чтение и безвредные запросы; ничего не пишет в базу и не шлёт сообщений.
# НЕ запускать до слова директора. Секретов в файле нет: куки Админа берётся из окружения (ADMIN_COOKIE=значение куки lk_admin, скопированное директором из браузера после входа) и в вывод не попадает.
#   tools/ops/posle-vykladki.sh [BASE] [TARGET_SHA]
#   BASE        — основное имя сайта (по умолчанию https://rem-lab.online)
#   TARGET_SHA  — коммит выпуска (нет — версию только показываем)
#   Необязательно в окружении: PSQL_CMD (проверка миграций), ADMIN_COOKIE_OWNER и ADMIN_COOKIE_STAFF («Наш канал» только владельцу), MIRROR_BASE (зеркало/api./ruapi. — должны отдавать 404 на кабинет), ADMIN_COOKIE, PARTNER_API_EXPECT=on|off (по умолчанию off — первый день)
set -uo pipefail
BASE=${1:-https://rem-lab.online}
SHA=${2:-}
fail=0
ok()   { echo "OK   $1 ($2)"; }
bad()  { echo "FAIL $1: ждали $2, получили $3"; fail=1; }
check() { case " $2 " in *" $3 "*) ok "$1" "$3";; *) bad "$1" "$2" "$3";; esac; }   # $2 — допустимые коды через пробел
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$@"; }

echo "== 1. здоровье и версия"
h=$(curl -s --max-time 20 "$BASE/api/health")
check "/api/health отвечает 200" "200" "$(code "$BASE/api/health")"
echo "$h" | grep -q '"ok":true' && ok "health ok=true" "ok" || bad "health ok=true" "ok" "нет"
ver=$(echo "$h" | sed -n 's/.*"version":"\([^"]*\)".*/\1/p' | head -1)
if [ -n "$SHA" ]; then [ "$ver" = "$SHA" ] && ok "версия = целевой SHA" "$ver" || bad "версия = целевой SHA" "$SHA" "${ver:-пусто}"; else echo "INFO версия на проде: ${ver:-не видна}"; fi
check "главная" "200 301 302" "$(code "$BASE/")"

echo "== 1б. вход настроен: переменные кабинета и бота заданы (непусты) в контейнере app — печатаем ТОЛЬКО «задана/пусто» по имени (Z177-q69)"
# APP_EXEC — команда, выполняющая строку в контейнере app, на сервере: APP_EXEC='docker compose exec -T app' tools/ops/posle-vykladki-v2.sh
# Значения не читаются и не печатаются. Пусто или не проверено — выкладка НЕ готова (fail=1). Лист, который это чинит: bot-vhoda-na-prod.sh (режим proba покажет то же).
VHOD_IMENA="LK_TG_TOKEN LK_TG_BOT LK_TG_WEBHOOK_SECRET LK_CODE_KEY ADMIN_PHONES ADMIN_OWNER_PHONES"
if [ -n "${APP_EXEC:-}" ]; then
  for n in $VHOD_IMENA; do
    z=$($APP_EXEC sh -c "[ -n \"\$(printenv $n)\" ] && echo zadana || echo pusto" </dev/null 2>/dev/null | tr -d '\r\n ')
    case "$z" in
      zadana) ok "вход настроен: $n" "задана";;
      pusto)  bad "вход настроен: $n" "задана" "пусто — выкладка не готова (bot-vhoda-na-prod.sh vypolnit)";;
      *)      bad "вход настроен: $n" "задана" "не проверено (APP_EXEC не отработал)";;
    esac
  done
else
  bad "вход настроен: имена в контейнере" "проверка выполнена" "НЕ ПРОВЕРЕНО — задайте APP_EXEC='docker compose exec -T app' и запустите на сервере (пропуск = не готово)"
fi

echo "== 2. кабинет и вход (без входа)"
check "страница входа /lk/vhod открыта" "200" "$(code "$BASE/lk/vhod")"
check "страница «Эта ссылка уже использована или устарела» открыта" "200" "$(code "$BASE/lk/vhod/ustarela")"
check "страница ссылки из бота открывается и ничего не гасит (GET мусорного токена)" "200" "$(code "$BASE/lk/vhod/t/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")"
check "вход по ссылке: GET не принимается" "404 405" "$(code "$BASE/api/lk/login/link")"
check "вход по ссылке: мусорный токен → на «Ссылка устарела» (303), не 200" "303" "$(code -X POST -H 'content-type: application/x-www-form-urlencoded' -H "Origin: $BASE" -d 'token=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA' "$BASE/api/lk/login/link")"
check "Админ без входа закрыт" "404 307 302 303" "$(code "$BASE/admin/partners")"
check "кабинет без входа ведёт на вход" "307 302 303 404" "$(code "$BASE/lk/limit")"
check "ручка Админа без входа" "401 403 404" "$(code "$BASE/api/admin/partners")"
check "вебхук бота без секрета" "401 403 404" "$(code -X POST -H 'content-type: application/json' -d '{}' "$BASE/api/lk/tg/webhook")"

echo "== 3. API партнёров (рубильник)"
want=${PARTNER_API_EXPECT:-off}
c=$(code -X POST -H 'content-type: application/json' -d '{}' "$BASE/api/partner/v1/plans")   # POST: у ручки нет GET → GET всегда 405 при любом переключателе (c1 30.12: прод 405 на GET, 404 на POST при PARTNER_API пусто)
if [ "$want" = "off" ]; then check "API партнёров выключено — 404" "404" "$c"; else check "API партнёров включено — без ключа 401" "401" "$c"; fi

echo "== 4. зеркало и api. не отдают кабинет"
if [ -n "${MIRROR_BASE:-}" ]; then
  check "зеркало: /lk/vhod" "404" "$(code "$MIRROR_BASE/lk/vhod")"
  check "зеркало: /admin/partners" "404" "$(code "$MIRROR_BASE/admin/partners")"
  check "зеркало: вход по ссылке" "404" "$(code -X POST -d 'token=x' "$MIRROR_BASE/api/lk/login/link")"
else echo "INFO MIRROR_BASE не задан — пропуск"; fi

echo "== 5. Админ с куки (по желанию)"
if [ -n "${ADMIN_COOKIE:-}" ]; then
  check "Админ → Партнёры открывается" "200" "$(code -H "Cookie: lk_admin=$ADMIN_COOKIE" "$BASE/admin/partners")"
  check "Админ → Журнал открывается" "200" "$(code -H "Cookie: lk_admin=$ADMIN_COOKIE" "$BASE/admin/journal")"
else echo "INFO ADMIN_COOKIE не задан — пропуск (вход админа проверяют руками, пункт A ниже)"; fi

echo "== 5а. колонка «Наш канал» (Админ → Все загрузки) — только владельцу (n78–n83, едет с Вызывальщиком)"
# Нужны две куки из окружения (значения не печатаются): ADMIN_COOKIE_OWNER — вошёл владелец (телефон из ADMIN_OWNER_PHONES), ADMIN_COOKIE_STAFF — сотрудник «Админ» без владельца.
if [ -n "${ADMIN_COOKIE_OWNER:-}" ] && [ -n "${ADMIN_COOKIE_STAFF:-}" ]; then
  n_own=$(curl -s --max-time 25 -H "Cookie: lk_admin=$ADMIN_COOKIE_OWNER" "$BASE/admin/uploads" | grep -c 'Наш канал')
  n_stf=$(curl -s --max-time 25 -H "Cookie: lk_admin=$ADMIN_COOKIE_STAFF" "$BASE/admin/uploads" | grep -c 'Наш канал')
  [ "$n_stf" = "0" ] && ok "сотрудник без владельца: «Наш канал» не виден" "0" || bad "сотрудник без владельца: «Наш канал» не виден" "0" "$n_stf"
  [ "$n_own" -ge 1 ] && ok "владелец: «Наш канал» виден" "$n_own" || echo "WARN у владельца «Наш канал» в HTML не найден — таблица может рисоваться в браузере; проверить глазами (пункт D ниже)"
else echo "INFO ADMIN_COOKIE_OWNER / ADMIN_COOKIE_STAFF не заданы — пропуск (пункт D ниже)"; fi
check "партнёр без входа не видит загрузки Админа" "404 307 302 303 401" "$(code "$BASE/admin/uploads")"

echo "== 5б. миграции 065–105 применены (только чтение базы)"
# PSQL_CMD — команда psql, читающая SQL со stdin (как у tools/apply-db-init.sh), например:
#   PSQL_CMD='docker compose exec -T db psql -U remlab -d remlab -Atq' tools/ops/posle-vykladki.sh
if [ -n "${PSQL_CMD:-}" ]; then
  q() { echo "$1" | $PSQL_CMD 2>/dev/null | tr -d '[:space:]'; }
  # 25 таблиц и 2 вида, которые добавляют миграции 065–103 (репетиция на cpu1 29.12: 48 → 75 объектов в public)
  miss=""
  for t in admin_audit_log admin_login_codes admin_revoked_sessions lk_login_codes lk_login_fails lk_login_links lk_tg_contacts partner_advance partner_bank_payments partner_contract_files partner_limit_ledger partner_limit_notice partner_staff partner_sub_invoices partner_subscription_changes partner_subscriptions partner_topup_requests partner_tour_notice partner_upd_exports partner_webhook_outbox partners trial_access_log trial_room_foto usage_daily usage_events usage_jobs_v usage_money_v; do
    [ "$(q "select count(*) from information_schema.tables where table_schema='public' and table_name='$t'")" = "1" ] || miss="$miss $t"
  done
  [ -z "$miss" ] && ok "27 объектов миграций на месте" "27" || bad "все объекты миграций на месте" "нет пропусков" "нет:$miss"
  for c in "trial_jobs is_test" "trial_jobs created_by_staff_id" "trial_jobs partner_ref" "partner_keys staff_id" "lk_login_codes link_hash" "admin_login_codes link_hash" "trial_photo_tasks frame_key" "mesh_audit_items mark_was_bad" "mesh_audit_marks was_bad" "read_calls acc" "trial_jobs read_source" "read_calls acc" "trial_jobs read_source"; do
    set -- $c
    [ "$(q "select count(*) from information_schema.columns where table_schema='public' and table_name='$1' and column_name='$2'")" = "1" ] && ok "колонка $1.$2" "1" || bad "колонка $1.$2" "1" "нет"
  done
  echo "INFO объектов в public: $(q "select count(*) from information_schema.tables where table_schema='public'") (репетиция №5, 001–105: 79)"
else echo "INFO PSQL_CMD не задан — пропуск проверки миграций (запустить на сервере с командой psql)"; fi

echo "== 6. общая безопасность"
[ -x "$(dirname "$0")/../security-smoke.sh" ] && "$(dirname "$0")/../security-smoke.sh" "$BASE" || echo "INFO tools/security-smoke.sh не найден рядом — запустить отдельно"

cat <<'TXT'

РУКАМИ (скрипт этого не делает — нужен телефон владельца и учёт без денег):
 A. Вход админа: на /lk/vhod ввести телефон из ADMIN_PHONES → в боте приходит «Код для входа в «Админ»: <код>» с кнопкой «Войти в Админ» → кнопка ведёт на основное имя сайта и входит; повторное нажатие той же кнопки — «Ссылка устарела»; код в поле на сайте тоже входит.
 B. Пробный партнёр без денег: Админ → Партнёры → создать «ТЕСТ …» (метка is_test), пакет «test» 1–2 планировки, один сотрудник с телефоном владельца; войти в кабинет по коду, увидеть остаток; создать одно задание /try (тест) — остаток уменьшился на 1; «Счета» → сформировать счёт PDF — файл открывается, оплата НЕ вносится; «Журнал» — записи admin.login и создания партнёра.
 D. «Наш канал» (после выкладки Э2/a11 и ADMIN_OWNER_PHONES): владельцем зайти в Админ → Все загрузки — колонка и фильтр «Наш канал» есть; сотрудником «Админ» без владельца и партнёром — нет нигде (таблица, Excel, карточка). Без ADMIN_OWNER_PHONES не видит никто.
 C. Через 15 минут: логи app без новых ошибок, память контейнера app < 1 ГБ (лимит), remnanode Up.
Ничего из A–C не делать от имени настоящего партнёра.
TXT
exit $fail
