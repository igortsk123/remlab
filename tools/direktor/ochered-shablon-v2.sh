#!/bin/bash
# Очередь пуша директора, версия 2 (Z150-n6; старая ochered-shablon.sh рядом, не тронута).
# Запуск: ochered-shablon-v2.sh [--suho] "копия:sha" ["!копия:sha" ...]      «!» — починка красного CI (красный не стоп, идущий — ждём)
#
# Что исправлено против v1 (Z144 «Админ» потеряли именно так):
#  1. «В main» — ТОЛЬКО git merge-base --is-ancestor <sha_posle> origin/main. sha_posle = HEAD копии ПОСЛЕ push-chain (он делает rebase, SHA меняется).
#     Заголовок коммита больше не доказательство (v1 «находил» чужой коммит с таким же заголовком).
#  2. Ворота CI — строго по HEAD main: gh run list --workflow ci.yml --commit <HEAD origin/main>. Нет прогона на этом HEAD — ждём его появления (до 15 мин), а не «sleep 90».
#     Идёт — ждём; completed success — пуск; иное — стоп (код 4), кроме «!» починки.
#  3. Отказ API, конфликт, красный CI, «не в main» — СТОП с кодом и строкой в журнал доставки (dostavka_storozh.py stop → dostavka.json → тревога директору),
#     а не «очередь готова». Коды: 3 не в main/пуш не прошёл, 4 CI красный, 5 API/сеть не ответили, 6 копия не готова.
#  4. Запись sha → sha_posle → итог — в очередь пушей (push_ochered.py zapis).
# --suho: ничего не меняет — без checkout, без пуша, без ожидания CI (одно чтение состояния); печатает, что сделал бы. Код 0, если не было отказа API.
# Переменные для проб: OCHERED_REPO, OCHERED_WT_ROOT, OCHERED_PUSH_CHAIN, OCHERED_KOD, OCHERED_GH (по умолчанию gh).
SUHO=0
[ "$1" = "--suho" ] && { SUHO=1; shift; }
REPO=${OCHERED_REPO:-/home/pakar/igor/remlab}
WTROOT=${OCHERED_WT_ROOT:-/home/pakar/remlab-wt}
CHAIN=${OCHERED_PUSH_CHAIN:-/home/pakar/remlab-logs/push-chain.sh}
KOD=${OCHERED_KOD:-$REPO/tools/direktor}
GH=${OCHERED_GH:-gh}
cd "$REPO" || exit 1
cur=""
stop() { # $1 код, $2 текст
  echo "=== $(date -u +%T) ❗ СТОП (код $1): $2"
  if [ "$SUHO" = 0 ]; then
    python3 "$KOD/dostavka_storozh.py" stop "${cur:-?}" "$2" >/dev/null 2>&1 || echo "=== ❗ строка в журнал доставки не записана"
    [ -n "$wt" ] && python3 "$KOD/push_ochered.py" zapis "$wt" --status "$3" --prichina "$2" >/dev/null 2>&1
  fi
  exit "$1"
}
vorota() { # $1=1 — починка
  local i head st
  git fetch -q origin || stop 5 "git fetch origin не прошёл (сеть)" ne_proshel
  head=$(git rev-parse origin/main)
  for i in $(seq 1 150); do
    st=$($GH run list --workflow ci.yml --commit "$head" -L 5 --json status,conclusion --jq 'if length==0 then "net" else .[0]|.status+" "+(.conclusion//"") end' 2>/dev/null) \
      || stop 5 "gh run list не ответил (API)" ne_proshel
    case "$st" in
      "completed success") echo "=== ворота: CI на ${head:0:9} зелёный"; return 0;;
      completed*) [ "$1" = 1 ] && return 0
                  [ "$SUHO" = 1 ] && { echo "=== (--suho) ворота: CI на ${head:0:9}: $st — было бы СТОП, код 4"; return 0; }
                  stop 4 "CI на main ${head:0:9}: $st — пушить только починку («!копия:sha»)" zhdet_ci;;
      net) [ "$SUHO" = 1 ] && { echo "=== (--suho) ворота: на ${head:0:9} прогона CI ещё нет — было бы ожидание до 15 мин"; return 0; }
           [ "$i" -gt 15 ] && stop 5 "на HEAD main ${head:0:9} прогон CI не появился за 15 мин" zhdet_ci;;
      *) [ "$SUHO" = 1 ] && { echo "=== (--suho) ворота: CI на ${head:0:9} идёт ($st) — было бы ожидание"; return 0; };;
    esac
    sleep 60
  done
  stop 5 "ворота CI не открылись за 150 мин" zhdet_ci
}
for pair in "$@"; do
  fix=0; case "$pair" in !*) fix=1; pair=${pair#!};; esac
  wt=$WTROOT/${pair%%:*}
  cur=$(git rev-parse "${pair##*:}" 2>/dev/null) || { cur=""; stop 6 "нет коммита ${pair##*:}" ne_proshel; }
  sha=$cur
  [ -d "$wt" ] || { [ "$SUHO" = 1 ] && { echo "=== (--suho) $wt нет — было бы git worktree add --detach"; continue; }; git worktree add --detach "$wt" "$sha" || stop 6 "worktree $wt не создан" ne_proshel; }
  head=$(git -C "$wt" rev-parse HEAD)
  if [ "$head" != "$sha" ]; then
    if [ "$SUHO" = 1 ]; then echo "=== (--suho) в $wt HEAD ${head:0:9}, ждали ${sha:0:9} — было бы переключение/пропуск"
    elif [ -z "$(git -C "$wt" status --porcelain)" ]; then git -C "$wt" checkout -q --detach "$sha" || stop 6 "не переключить $wt на ${sha:0:9}" ne_proshel
    else stop 6 "в $wt HEAD ${head:0:9} и грязно — не трогаю" ne_proshel; fi
  fi
  vorota "$fix"
  if [ "$SUHO" = 1 ]; then
    posle=$sha
    echo "=== (--suho) пуша нет; проверка «в main» по SHA ${posle:0:9}:"
  else
    python3 "$KOD/push_ochered.py" zapis "$wt" >/dev/null 2>&1                    # запись: sha копии
    echo "=== $(date -u +%T) пуш ${sha:0:9} из $wt"
    PUSH_NAGRUZKA_OK=1 PREPUSH_BUDGET=2700 "$CHAIN" 0 "$wt"
    rc=$?
    posle=$(git -C "$wt" rev-parse HEAD)                                           # после rebase SHA другой — доказательство только по нему
    python3 "$KOD/push_ochered.py" zapis "$wt" --posle "$posle" >/dev/null 2>&1
    echo "=== $(date -u +%T) ${sha:0:9} → ${posle:0:9} rc=$rc"
    [ "$rc" -eq 0 ] || stop 3 "push-chain rc=$rc (${sha:0:9}): конфликт/пропуск — смотри push-chain.log" konflikt
  fi
  git fetch -q origin || stop 5 "git fetch origin после пуша не прошёл" ne_proshel
  if git merge-base --is-ancestor "$posle" origin/main; then
    echo "=== ${posle:0:9} В MAIN ($(git rev-parse --short=9 origin/main)) — по SHA"
    [ "$SUHO" = 1 ] || python3 "$KOD/push_ochered.py" zapis "$wt" --status ushlo --prichina "в main по SHA ${posle:0:9}" >/dev/null 2>&1
  elif [ "$SUHO" = 1 ]; then echo "=== (--suho) ${posle:0:9} пока НЕ в main — после реального пуша была бы проверка"
  else stop 3 "${posle:0:9} (сдан ${sha:0:9}) НЕ В MAIN после пуша — не доставлено" ne_proshel; fi
done
if [ "$SUHO" = 1 ]; then echo "=== $(date -u +%T) --suho: проба закончена (ничего не менялось)"; else echo "=== $(date -u +%T) очередь готова — все SHA в origin/main"; fi
