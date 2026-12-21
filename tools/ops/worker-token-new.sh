#!/usr/bin/env bash
# Новый именной токен воркера (Z101, `lib/trial/auth.ts`): кладёт случайный токен в ФАЙЛ (права 600, существующий НЕ перезаписывает — запись атомарная,
# создание с O_EXCL) и печатает ТОЛЬКО строку для сервера `имя=sha256` — её вписывают в TRIAL_WORKER_TOKENS (через запятую). Сам токен на экран не выводится.
#   tools/ops/worker-token-new.sh dev-pakardev ~/.config/remlab/worker-token-dev-pakardev
# Третий аргумент `photos` — токен съёмщика автофото (свой секрет, Astra v3.6): строка идёт в TRIAL_PHOTO_TOKENS, имя = постоянный id съёмщика
# (`dev-<машина>-photos`, TRIAL_PHOTO_WORKER_ID):
#   tools/ops/worker-token-new.sh dev-pakardev-photos ~/.config/remlab/photo-token photos
# Имя = workerId службы (TRIAL_WORKER_ID у воркера, по умолчанию dev-<имя машины>). Токен служба берёт из файла как TRIAL_WORKER_TOKEN / TRIAL_PHOTO_TOKEN.
set -euo pipefail
name=${1:-}; file=${2:-}; scope=${3:-worker}
[[ "$name" =~ ^[A-Za-z0-9_.:-]{1,64}$ ]] || { echo "использование: $0 <имя-службы> <файл-токена> [photos]   (имя: буквы, цифры, _ . : -)" >&2; exit 2; }
[ -n "$file" ] || { echo "нужен путь к файлу токена" >&2; exit 2; }
case "$scope" in worker|photos) ;; *) echo "третий аргумент — только photos (или пусто)" >&2; exit 2;; esac
umask 077
tok=$(head -c 32 /dev/urandom | base64 -w0 | tr '+/' '-_' | tr -d '=')
# Проверка «нет файла» и запись — ОДНА операция: `set -C` (noclobber) открывает файл с O_EXCL, поэтому гонка «проверили — другой создал — перезаписали»
# и запись поверх существующего файла или ссылки невозможны. Не вышло — токен нигде не остался, на экран ничего, кроме отказа, не идёт.
if ! ( set -C; printf '%s' "$tok" > "$file" ) 2>/dev/null; then
  echo "файл уже есть или не создаётся: $file — не перезаписываю" >&2; exit 1
fi
printf '%s=%s\n' "$name" "$(printf '%s' "$tok" | sha256sum | cut -d' ' -f1)"
[ "$scope" = photos ] && echo "→ эту строку — в TRIAL_PHOTO_TOKENS на сервере; токен — в файле $file (TRIAL_PHOTO_TOKEN у съёмщика)" >&2
exit 0
