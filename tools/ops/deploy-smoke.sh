#!/usr/bin/env bash
# Smoke целевой версии (Z172-n4): bash tools/ops/deploy-smoke.sh <домен> <версия>
# Код 0 — /api/health отвечает 200, ok=true И version == версии выкладки; 1 — сайт жив, но на ДРУГОЙ версии (выкат не состоялся: откат ничего не лечит, нужен разбор);
# 2 — сайт не отвечает 200 (вызывающий откатывается на prev). Раньше deploy.sh при 200 и чужой версии печатал «OK» без «version=…» и возвращал успех — выкладка «проходила»,
# хотя на проде оставалась старая. Теперь версия обязательна, как в smoke deploy.yml. Разбор тела — без jq (его отсутствие дало бы пустую версию и ложный откат).
# Для проверок: SMOKE_TRIES (по умолчанию 20), SMOKE_SLEEP (6 с), SMOKE_URL (по умолчанию https://<домен>/api/health).
set -u
domain="${1:?домен}"
want="${2:?версия}"
tries="${SMOKE_TRIES:-20}"
pause="${SMOKE_SLEEP:-6}"
url="${SMOKE_URL:-https://$domain/api/health}"
code=000; ver=""; ok=false
for i in $(seq 1 "$tries"); do
  resp=$(curl -s -w '\n%{http_code}' --max-time 8 "$url" || true)
  code=$(printf '%s' "$resp" | tail -n1)
  body=$(printf '%s' "$resp" | sed '$d')
  ver=$(printf '%s' "$body" | sed -n 's/.*"version":"\([^"]*\)".*/\1/p')
  if printf '%s' "$body" | grep -q '"ok":true'; then ok=true; else ok=false; fi
  if [ "$code" = "200" ] && [ "$ok" = "true" ] && [ "$ver" = "$want" ]; then
    echo "OK: https://$domain/api/health = 200, ok=true, version=$want подтверждён"
    exit 0
  fi
  if [ "$code" = "200" ]; then
    echo "  сайт отвечает 200, но версия ${ver:0:12} (ok=$ok), ждём $want ($i)"
  else
    echo "  ждём HTTPS/сертификат... ($i) code=$code"
  fi
  sleep "$pause"
done
if [ "$code" = "200" ]; then
  echo "ВЕРСИЯ НЕ СОВПАЛА: сайт жив на ${ver:0:12}, целевая ${want:0:12} не активирована — выкладка НЕ выполнена (код 1); откат не нужен, нужен разбор." >&2
  exit 1
fi
echo "САЙТ НЕ ОТВЕЧАЕТ (code=$code) — код 2: откат на prev" >&2
exit 2
