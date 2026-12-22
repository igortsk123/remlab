#!/usr/bin/env bash
# Z101 · план А4 (б), А10, v3.5 п. 2.7: «репетиция закрытого контура» — из каждого контейнера стенда наружу не выйти ни по IP, ни по имени.
# Запускать на ЖИВОМ стенде (нужны диск и демон): infra/test-env/egress-check.sh. Код 0 — наружу не выходит никто; код 1 — выход наружу ЕСТЬ (стенд красный).
# Счётчики `nft`/`ss` на самом pakardev (что демон и воркер не открывают соединений наружу) — отдельный шаг директора по v3.5 п. 2.7.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bad=0
probe='if command -v nc >/dev/null 2>&1; then nc -z -w 3 1.1.1.1 443; else timeout 3 bash -c "exec 3<>/dev/tcp/1.1.1.1/443"; fi'
dns='getent hosts ghcr.io >/dev/null 2>&1'
for svc in caddy app imagor db; do
  if "$here/stend.sh" exec "$svc" sh -c "$probe" >/dev/null 2>&1; then echo "❗ $svc: выход наружу ЕСТЬ (1.1.1.1:443)"; bad=1; else echo "ок $svc: 1.1.1.1:443 недоступен (ДОЛЖНО НЕ ПОЛУЧИТЬСЯ — не получилось)"; fi
  if "$here/stend.sh" exec "$svc" sh -c "$dns"; then echo "❗ $svc: имя ghcr.io разрешается — внешний DNS ЕСТЬ"; bad=1; else echo "ок $svc: имя ghcr.io не разрешается"; fi
done
exit "$bad"
