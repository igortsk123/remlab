#!/bin/bash
# Пуш директора из merge-worktree: пушит ТОЛЬКО при чистом prepush (упало 0, не успел 0).
# Защита после 14.12 10:10: в однострочнике «prepush | tail && push» код возврата брал tail — пуш ушёл поверх «упало 1».
# Запуск: push-direktora.sh /mnt/hdd/remlab-logs/merge-wt-NN
set -o pipefail
wt="$1"
cd "$wt" || { echo "нет папки $wt"; exit 2; }
if git grep -nE "^(<{7}|\|{7}|>{7})( |$)" -- . >/dev/null; then echo "МЕТКИ КОНФЛИКТА — стоп"; exit 3; fi
# Защита 17.12 00:35: 1e18d6feb ушёл поверх красного CI (821faf95b, e2e). Поверх красного — только починка CI:
# такой пуш запускать с CHINKA_CI=1. Состояние — последний ЗАВЕРШЁННЫЙ «CI gate» на main.
ci=$(cd "$HOME/igor/remlab" && timeout 60 gh run list --branch main --workflow "CI gate" --status completed --limit 1 --json conclusion,headSha -q '.[0].conclusion + " " + .[0].headSha[0:9]' 2>/dev/null)
case "$ci" in
  success*) ;;
  "") echo "CI: состояние не узнал (gh) — пушу, проверь руками";;
  *) if [ "${CHINKA_CI:-0}" != 1 ]; then echo "CI КРАСНЫЙ ($ci) — пуш только починки CI: CHINKA_CI=1 $0 $wt"; exit 7; fi
     echo "CI красный ($ci), пуш починки (CHINKA_CI=1)";;
esac
# 17.12 00:05: в новой копии нет node_modules → prepush «НЕ ЗАПУЩЕНО 3». Ссылка на основную копию.
[ -e node_modules ] || ln -s "$HOME/igor/remlab/node_modules" node_modules
log=/mnt/hdd/remlab-logs/prepush-$(git rev-parse --short HEAD).log
timeout 1500 python3 tools/ops/prepush_check.py --base origin/main --budget 1200 >"$log" 2>&1
rc=$?
tail -3 "$log"
if [ "$rc" -ne 0 ] || ! grep -qE "упало 0, не успел 0" "$log"; then
  echo "PREPUSH НЕ ЧИСТ (rc=$rc) — ПУШ НЕ ДЕЛАЮ. Лог: $log"
  exit 4
fi
GIT_SSH_COMMAND="ssh -i $HOME/.ssh/remlab_deploy_ed25519 -o IdentitiesOnly=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=60" \
  timeout 900 git push origin HEAD:main 2>&1 | tail -3 || { echo "ПУШ НЕ ПРОШЁЛ"; exit 5; }
cd "$HOME/igor/remlab" || exit 6
git fetch -q && git merge --ff-only -q origin/main && git log --oneline -1
