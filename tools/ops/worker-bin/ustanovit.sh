#!/usr/bin/env bash
# Z2265: ставит обёртки уровня 1 в ~/.local/lib/remlab-worker-bin (или в каталог из первого аргумента). Только копирует файлы; PATH не трогает
# (PATH получают рабочие окна из start-rabochie-pakardev-v2.sh). Системные python/pnpm/venv не меняются. Повторный запуск безопасен.
set -eu
kuda="${1:-$HOME/.local/lib/remlab-worker-bin}"
otsyuda=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$kuda"
for n in na-azure python python3 pytest pnpm npx vitest playwright next; do
  cp "$otsyuda/_obertka" "$kuda/$n"
  chmod 755 "$kuda/$n"
done
echo "обёртки поставлены: $kuda"
