#!/usr/bin/env bash
# Установка образа k6-clore на машине Clore (Z99, 22.12; ответ советника 310 п. 5 и 6б). Запускает драйвер по ssh в фоне ДО воркера (`ustanovka.sh`); кончилась без ошибки — драйвер
# запускает воркер, упала или не уложилась в предел (ustanovka_max_min = 15 мин, rules/clore.json → k6_clore) — машина в карантин, товар «не проверено: нет весов» (не брак).
#  1) скрипт скачки: 12 файлов весов из Hugging Face по закреплённым ревизиям, сверка sha256 (сеть — только он);
#  2) ПОЛНАЯ проверка образа `k6_image_check.py` с HF_HUB_OFFLINE=1 — та же, что в сборке образа Salad: воркер грузится без сети, граф принимается ComfyUI. Не прошла — как п. 1.
# Файлы в /opt/w (скрипт, vesa.json, k6_image_check.py, worker_trellis.py) привёз драйвер по ssh; в образе их нет.
set -eu -o pipefail
cd /opt/w
# переменные образа (PATH, HF_HOME…) есть у процесса 1 контейнера, а не у сессии ssh
while IFS= read -r -d '' kv; do case "$kv" in HOME=*|HOSTNAME=*|PWD=*|SHLVL=*|TERM=*|_=*) ;; *=*) export "$kv" ;; esac; done < /proc/1/environ
export HF_HOME="${HF_HOME:-/data/hf}" PYTHONDONTWRITEBYTECODE=1
zamer() { echo "ZAMER $* ($(date +%H:%M:%S))"; }
mkdir -p "$HF_HOME"
zamer "диск: $(df -BG --output=avail "$HF_HOME" | tail -1 | tr -d ' ') свободно в $HF_HOME"
v0=$(date +%s)
python3 /opt/w/k6_vesa_pri_starte.py < /opt/w/vesa.json
zamer "веса скачаны, sha256 сошлись: $(( $(date +%s) - v0 )) с"
v1=$(date +%s)
# режим задания (k6 или k6t, Z116) — файлом от драйвера: проверка образа сверяет веса и граф этого режима
export PIXTEX_SHAPE_FROM="$(cat /opt/w/k6_rezhim 2>/dev/null || echo k6)"
HF_HUB_OFFLINE=1 python3 /opt/w/k6_image_check.py
zamer "полная проверка образа без сети прошла: $(( $(date +%s) - v1 )) с"
touch /opt/w/ustanovka.ok
