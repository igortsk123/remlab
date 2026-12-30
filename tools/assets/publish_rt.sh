#!/usr/bin/env bash
# Публикация лёгких runtime-моделей конфигуратора на прод (план apartment-3d-configurator).
#
# Почему отдельным скриптом, а не деплоем: модели — не код, они весят десятки мегабайт и
# меняются реже; деплой их не возит (как и Caddyfile, `.memory_bank/deployment.md`).
# Маршрут `/rt/*` отдаёт Caddy из /opt/remlab/test/rt с `immutable`-кэшем.
set -Eeuo pipefail
# НЕ МОЛЧАТЬ (T-20261112-50): 12.11 12:55 скрипт умер после rsync без единой строки — `demo_rt.sh` увидел только «выкладка не
# прошла». Любой сбой под `set -e` печатает строку, команду и код (ловушка ERR; `set -E` — и внутри подстановок/функций)
trap 'echo "publish_rt.sh: сбой в строке $LINENO (код $?): $BASH_COMMAND" >&2' ERR
SRC="${1:-${RT_OUT:-$HOME/scout-scenes/flat3d-rt}}"
# RT_ADD_ONLY=1 — только добавить новые файлы, уже лежащие на /rt/ не переписывать (сборка рядом, T-20261106-77: копии
# гостиной на проде не меняются); ночь — без него: пересобранная из нового исходника копия должна уехать.
ADD_ONLY=(); [ "${RT_ADD_ONLY:-}" = 1 ] && ADD_ONLY=(--ignore-existing)
[ -d "$SRC" ] || { echo "нет каталога $SRC — сперва tools/assets/runtime_mesh.py"; exit 1; }
COUNT=$(find "$SRC" -name '*.glb' | wc -l)
[ "$COUNT" -gt 0 ] || { echo "в $SRC нет моделей"; exit 1; }
# П-4 (владелец TG 2671, план painted-to-rt-01): тяжелее порога `rules/rt-weight.json` на /rt/ не едет — сторож веса, до rsync.
# Порог читает `runtime_mesh.py --heavy-in` из правила: литерала в скрипте нет; список тяжёлых — в журнал (stdout) и отказ
PY=${PY:-$HOME/venvs/scout/bin/python}; [ -x "$PY" ] || PY=python3
if ! HEAVY=$("$PY" "$(dirname "$0")/runtime_mesh.py" --heavy-in "$SRC" 2>&1); then
  echo "$HEAVY"; echo "WARN:rt_weight: выкладка на /rt/ остановлена — в $SRC есть копии тяжелее порога (убрать или пересобрать по лестнице веса)"; exit 1
fi
echo "$HEAVY" | tail -1
echo "выкладываю $COUNT моделей ($(du -sh "$SRC" | cut -f1))"
# Модель на сайте без файла у рендера = «Сделать фото» отвечает 409 inputs_missing (T-20261218-mesh-bez-fajla): оригинал каждой выкладываемой модели —
# в галерею рендера, только добавление, сверка sha256; сбой — остановка ДО rsync (ERR-ловушка), на сайт без файла у рендера не едет
"$PY" "$(dirname "$0")/galereya_dobavit.py" "$SRC"
# БЕЗ --delete: на проде могут лежать модели прошлых партий, которые ещё открыты по ссылкам
# ОБРЫВ СЕТИ — НЕ СБОЙ ВЫКЛАДКИ (T-20261218-vorota-priced3d): 19.12 в 10:11 rsync упал «connection unexpectedly closed (0 bytes)», и ночь
# пересчитала это как «не хватает 114 моделей». До RT_RSYNC_TRIES попыток (по умолчанию 3) с паузой RT_RSYNC_PAUSE с (по умолчанию 20);
# rsync без --delete и с -a докачивает только недостающее, повтор безопасен. Все попытки неудачны — код rsync и строка в журнал.
TRIES=${RT_RSYNC_TRIES:-3}; PAUSE=${RT_RSYNC_PAUSE:-20}; n=1
# Ключ хоста закреплён файлом в репо (Z101 Б3): StrictHostKeyChecking=yes, без «приму любой». Другой файл — REMLAB_KNOWN_HOSTS (тест).
KH=${REMLAB_KNOWN_HOSTS:-$(cd "$(dirname "$0")/../.." && pwd)/infra/server/hardening/ssh-keys/known_hosts}
[ -s "$KH" ] || { echo "нет закреплённого ключа хоста: $KH"; exit 2; }
# значения из окружения ограничиваем ДО выкладки: мусор или огромное число в `[ "$n" -ge "$TRIES" ]` — ошибка внутри `if`, `set -e` её
# не видит, и цикл не кончался бы (9999999999999999999 переполняет арифметику bash). Только цифры: число попыток 1–10, пауза 0–999 с;
# иначе берём 3 / 20 и говорим об этом в журнал — выкладка не должна падать из-за опечатки в окружении
case "$TRIES" in [1-9]|10) ;; *) echo "RT_RSYNC_TRIES=«$TRIES» не годится (нужно целое 1–10) — беру 3"; TRIES=3;; esac
case "$PAUSE" in [0-9]|[0-9][0-9]|[0-9][0-9][0-9]) ;; *) echo "RT_RSYNC_PAUSE=«$PAUSE» не годится (нужно целое 0–999 с) — беру 20"; PAUSE=20;; esac
while :; do
  rsync -a "${ADD_ONLY[@]}" --info=stats1 --exclude runtime-meshes.json -e "ssh -p 22222 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$KH -o GlobalKnownHostsFile=/dev/null" "$SRC/" root@89.167.127.0:/opt/remlab/test/rt/ && break
  rc=$?                                           # код rsync (в `if …; then` он терялся бы: статус пустого `if` — 0)
  if [ "$n" -ge "$TRIES" ]; then echo "rsync на /rt/: $n из $TRIES попыток неудачны (код $rc) — выкладка не прошла"; exit "$rc"; fi
  echo "rsync на /rt/: попытка $n из $TRIES неудачна (код $rc), повтор через $PAUSE с"
  sleep "$PAUSE"; n=$((n + 1))
done
# проба — первая полная модель БЕЗ пайпа: `find | head -1` под pipefail ронял скрипт молча — head закрывал канал, find получал
# SIGPIPE (код 141), подстановка падала под `set -e` (замер T-50: 12 из 100 запусков на ~400 моделях)
PROBE=$(find "$SRC" -name '*.glb' ! -name '*-lite.glb' -print -quit)
[ -n "$PROBE" ] || { echo "в $SRC нет полной модели (только -lite) — проверять /rt/ нечем"; exit 1; }
PROBE=${PROBE##*/}
# curl с ошибкой (таймаут -m 25 — код 28, нет сети — 6/7) не роняет скрипт до сообщения: код HTTP 000 и код curl — в строку отказа
code=$(curl -s -o /dev/null -m 25 -w '%{http_code}' "https://remont-lab.online/rt/$PROBE") || code="000 (curl код $?)"
[ "$code" = 200 ] || { echo "проверка не прошла: HTTP $code на /rt/$PROBE"; exit 1; }
echo "готово: https://remont-lab.online/rt/$PROBE отдаётся (HTTP 200)"
# ТАБЛИЦА КОПИЙ ДЛЯ ДЕМО (план demo-01 п.5): движок сцены демо подставляет её сам (`/demo/rt-meshes.json`, без долгого
# кэша — уедет со следующей публикацией демо); приложение `/flat` берёт свою из сборки. Свежесть копии в браузере держит
# `?v=<отпечаток>` в ссылке (`lib/configurator/mesh-url.ts`): маршрут `/rt/` — immutable на неделю.
# таблица ночной сборки (вне репо, `tools/assets/demo_rt.sh`), а если её нет — та, что в репо
M="${RT_MANIFEST:-$HOME/scout-scenes/flat3d-rt/runtime-meshes.json}"
[ -f "$M" ] || M="$(dirname "$0")/../../data/flat3d/runtime-meshes.json"
# куда — папка сборки (RT_TABLE_OUT; ночь — витрина ~/scout-scenes/flat215-demo, сборка рядом — своя папка, T-20261106-77)
T="${RT_TABLE_OUT:-$HOME/scout-scenes/flat215-demo/rt-meshes.json}"
cp "$M" "$T"
echo "таблица копий → $T"
# Z183-sinhr: после выкладки на прод — запрос досинхронизации тестового стенда (только добавление; писать на стенд может не это окно, а служба
# remlab-stend-dosinhr, её ловит .path по файлу-запросу). Один общий вызов с mesh_publish.py; сбой запроса выкладку не роняет.
"$PY" "$(dirname "$0")/stend_dosinhr.py" --zapros || echo "WARN:stend_dosinhr: запрос досинхронизации стенда не записан — стенд догонит таймер"
