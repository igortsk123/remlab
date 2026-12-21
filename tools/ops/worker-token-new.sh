#!/usr/bin/env bash
# Новый именной токен воркера (Z101, `lib/trial/auth.ts`): кладёт случайный токен в ФАЙЛ (права 600, существующий не трогает)
# и печатает ТОЛЬКО строку для сервера `имя=sha256` — её вписывают в TRIAL_WORKER_TOKENS (через запятую). Сам токен на экран не выводится.
#   tools/ops/worker-token-new.sh dev-pakardev ~/.config/remlab/worker-token-dev-pakardev
# Имя = workerId службы (TRIAL_WORKER_ID у воркера, по умолчанию dev-<имя машины>). Токен служба берёт из файла как TRIAL_WORKER_TOKEN.
set -euo pipefail
name=${1:-}; file=${2:-}
[[ "$name" =~ ^[A-Za-z0-9_.:-]{1,64}$ ]] || { echo "использование: $0 <имя-службы> <файл-токена>   (имя: буквы, цифры, _ . : -)" >&2; exit 2; }
[ -n "$file" ] || { echo "нужен путь к файлу токена" >&2; exit 2; }
[ ! -e "$file" ] || { echo "файл уже есть: $file — не перезаписываю" >&2; exit 1; }
umask 077
tok=$(head -c 32 /dev/urandom | base64 -w0 | tr '+/' '-_' | tr -d '=')
printf '%s' "$tok" > "$file"
printf '%s=%s\n' "$name" "$(printf '%s' "$tok" | sha256sum | cut -d' ' -f1)"
