#!/usr/bin/env bash
# ЛЁГКИЕ КОПИИ МОДЕЛЕЙ ДЕМО — ВОРОТА ПУБЛИКАЦИИ (план demo-01 п.5, шаг `demo_rt` ночного прогона между сборкой витрины
# и публикацией). Модели вариантов, декора и первых 6 кандидатов каждой ленты: собрать недостающие и устаревшие
# (отпечаток = исходник + рецепт), выложить на /rt/, проверить. У модели варианта нет свежей копии → код 1 и WARN:
# публикация демо в эту ночь не идёт (живая сцена тянула бы исходник 4–10 МБ вместо копии 0,2–0,4 МБ).
# Таблица копий ночной сборки — вне репо (`~/scout-scenes/flat3d-rt/runtime-meshes.json`): ночь не правит git.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
PY=${PY:-$HOME/venvs/scout/bin/python}
DATA=${DEMO_DATA:-$HOME/scout-scenes/flat215-demo/demo-data.json}
M=${RT_MANIFEST:-$HOME/scout-scenes/flat3d-rt/runtime-meshes.json}
OUT=${RT_OUT:-$HOME/scout-scenes/flat3d-rt}
# ВСЕ КОМНАТЫ ВИТРИНЫ (T-20261106-77): модели вариантов каждой комнаты из DEMO_DATA и кандидаты лент по типу комнаты
# (`rules/demo-swap.json:rt_feed_top`). Сборка рядом (/test/<папка>): DEMO_DATA, RT_MANIFEST — копия таблицы, RT_ADD_ONLY=1;
# таблица копий ложится рядом с её demo-data.json (RT_TABLE_OUT), витрина /demo не трогается.
export RT_TABLE_OUT=${RT_TABLE_OUT:-$(dirname "$DATA")/rt-meshes.json}
[ -f "$M" ] || cp data/flat3d/runtime-meshes.json "$M"
# итог и строки WARN сторожа текстур (T-20261107-15: битая копия не пишется, без KTX2 — запасная JPEG) — в сводку ночи
SUM='^(WARN:|готово:|вес:)'
# ОЧЕРЕДЬ ТУРОВ (T-20261111-23): модели мебели туров без копии (`trial_bundle.rt_watch` пишет их при сборке тура) — собрать здесь же,
# их копии уедут на /rt/ той же выкладкой, а таблица витрины даст их и турам, закреплённым раньше (`lib/trial/tour.ts:withNewCopies`).
# Очередь забираем переименованием (сборка тура в это время пишет уже в новый файл); ворота публикации демо от неё не зависят
Q=${RT_QUEUE:-$HOME/scout-scenes/rt-queue/trial.txt}
if [ -s "$Q" ] && mv -f "$Q" "$Q.taking"; then
  QIDS=()
  while read -r m; do QIDS+=(--id "$m"); done < <(grep -E '^[0-9]+_[0-9]+$' "$Q.taking" | sort -u | head -200)
  if [ ${#QIDS[@]} -gt 0 ]; then
    echo "очередь туров: моделей $(( ${#QIDS[@]} / 2 ))"
    "$PY" tools/assets/runtime_mesh.py "${QIDS[@]}" --manifest "$M" --out "$OUT" 2>&1 | grep -E "$SUM" | sed 's/^/туры: /'
    "$PY" tools/assets/runtime_mesh.py "${QIDS[@]}" --manifest "$M" --out "$OUT" --size 512 --suffix=-lite 2>&1 | grep -E "$SUM" | sed 's/^/туры: /'
  fi
fi
"$PY" tools/assets/runtime_mesh.py --ids-from-demo "$DATA" --manifest "$M" --out "$OUT" 2>&1 | grep -E "$SUM"
"$PY" tools/assets/runtime_mesh.py --ids-from-demo "$DATA" --manifest "$M" --out "$OUT" --size 512 --suffix=-lite 2>&1 | grep -E "$SUM"
bad=0
# П-4: сводка веса по таблице копий — в отчёт ночи (WARN:rt_weight; ворота публикации — `--check` ниже, он тоже считает вес)
"$PY" tools/assets/runtime_mesh.py --check-weight --manifest "$M" 2>&1 | grep -E "$SUM|^вес копий"
# вывод выкладки — в REMLAB_TMP на диске, не в /tmp (T-20261107-02: ночью 07.11 запись сюда упала на квоте tmpfs — EDQUOT,
# и демо не опубликовалось); свой файл убираем при любом выходе
. tools/ops/remlab-tmp.sh
PUB_LOG=$(mktemp -p "$REMLAB_TMP" demo_rt_pub.XXXXXX) || { echo "WARN:demo_rt_missing: нет места под временный файл в $REMLAB_TMP"; exit 1; }
trap 'rm -f "$PUB_LOG"' EXIT
# ВЫКЛАДКА + СВЕРКА С ПРОДОМ одним блоком, чтобы при обрыве сети его можно было повторить целиком (T-20261218-vorota-priced3d):
# 19.12 в 10:11 сеть оборвалась — rsync «connection unexpectedly closed», не ответили все HEAD, и ночь написала «не хватает 114»
# вместо двух настоящих. `rt_na_prode.py` перед списком и после него шлёт один HEAD на заведомо живой адрес /rt/: не ответил —
# код 75 «нет связи с продом» (не «не хватает N»); тогда блок повторяется один раз через RT_NET_PAUSE с (по умолчанию 300 = 5 мин)
vyklad_i_sverka() {
  bad=0
  if ! RT_MANIFEST="$M" bash tools/assets/publish_rt.sh "$OUT" > "$PUB_LOG" 2>&1; then
    tail -3 "$PUB_LOG"; bad=1; echo "выкладка копий на /rt/ не прошла"
  else tail -2 "$PUB_LOG"; fi
  # копии моделей вариантов — НА ПРОДЕ, обе (verify 14.10: локальная проверка не видела сбой выкладки)
  miss=$("$PY" tools/assets/rt_na_prode.py "$DATA"); rc=$?
  [ "$rc" = 75 ] && return 75
  echo "копии моделей вариантов на проде: не хватает ${miss:-?}"
  case "$miss" in 0*) ;; *) bad=1;; esac
  return 0
}
vyklad_i_sverka; net=$?
if [ "$net" = 75 ]; then
  echo "нет связи с продом — повторю выкладку и сверку через ${RT_NET_PAUSE:-300} с"
  sleep "${RT_NET_PAUSE:-300}"
  vyklad_i_sverka; net=$?
fi
if [ "$net" = 75 ]; then
  echo "WARN:demo_rt_net: нет связи с продом, повторить — наличие моделей не проверялось; демо этой ночью не публикуется (вчерашнее остаётся)"
  exit 75
fi
"$PY" tools/assets/runtime_mesh.py --ids-from-demo "$DATA" --manifest "$M" --out "$OUT" --check || bad=1
"$PY" tools/assets/runtime_mesh.py --ids-from-demo "$DATA" --manifest "$M" --out "$OUT" --size 512 --suffix=-lite --check || bad=1
if [ "$bad" = 1 ]; then
  echo "WARN:demo_rt_missing: у моделей вариантов демо нет свежих лёгких копий — демо этой ночью не публикуется (вчерашнее остаётся)"
  exit 1
fi
