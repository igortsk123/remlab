#!/bin/bash
# Пуш директора из merge-worktree: пушит ТОЛЬКО при чистом prepush (упало 0, не успел 0).
# Защита после 14.12 10:10: в однострочнике «prepush | tail && push» код возврата брал tail — пуш ушёл поверх «упало 1».
# Запуск: push-direktora.sh /mnt/hdd/remlab-logs/merge-wt-NN
# Проба без пуша: PUSH_SUHO=1 push-direktora.sh <папка> — проходит проверки метки и CI, дальше не идёт.
set -o pipefail
# Защита 18.12 19:00: prepush упал 14 ERROR «Disk quota exceeded» — /tmp (tmpfs 1,7 ГБ с квотой) забит, тесты ни при чём. Временные файлы тестов — в домашней папке.
export TMPDIR="${TMPDIR_PUSH:-$HOME/.tmp-prepush}"; mkdir -p "$TMPDIR"
wt="$1"
cd "$wt" || { echo "нет папки $wt"; exit 2; }
# Защита 18.12 08:36 (TG 7776): пуш висел 17+ мин при load 48 (du/find по /mnt/hdd часами, стресс-тест p7, своп 8 ГБ). Перед prepush — нагрузка; выше 24 — список тяжёлых и отказ (обойти: PUSH_NAGRUZKA_OK=1).
la=$(cut -d" " -f1 /proc/loadavg); if [ "${PUSH_NAGRUZKA_OK:-0}" != 1 ] && awk -v l="$la" "BEGIN{exit !(l>24)}"; then echo "НАГРУЗКА $la > 24 — пуш будет идти часами; сними лишнее:"; ps -eo pid,stat,etime,pcpu,cmd --sort=-pcpu | head -8 | cut -c1-150; ps -eo pid,stat,etime,cmd | awk "\$2 ~ /^D/" | cut -c1-150 | head -8; exit 4; fi
if git grep -nE "^(<{7}|\|{7}|>{7})( |$)" -- . >/dev/null; then echo "МЕТКИ КОНФЛИКТА — стоп"; exit 3; fi
# Защита 17.12 00:35: 1e18d6feb ушёл поверх красного CI (821faf95b, e2e). Поверх красного — только починка CI:
# такой пуш запускать с CHINKA_CI=1.
# Защита 18.12: 19eea4c37 — пуш ушёл, пока CI предыдущего коммита ещё шёл, но e2e в нём уже упал (последний ЗАВЕРШЁННЫЙ
# был зелёным). Теперь смотрит ci-pered-pushem.py: последний прогон «CI gate» на main — завершён красным, ИЛИ идёт и в нём
# уже упал джоб, ИЛИ идёт после красного → отказ; «не узнал» тоже отказ (раньше пускал). Один запрос к API (+ джобы, пока идёт).
# Z172-n5 (шаг 7 плана Astra): целевая ветка — REMLAB_VETKA (по умолчанию main). С test сдача уходит в test (стенд), main не трогается. Ветку test скрипт НЕ создаёт: нет её в origin — fetch/push ответят сами.
VETKA=${REMLAB_VETKA:-main}
case "$VETKA" in *..*|*' '*|-*|*/|*.lock) echo "REMLAB_VETKA=$VETKA — недопустимое имя ветки"; exit 2;; esac
[[ "$VETKA" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]{0,60}$ ]] || { echo "REMLAB_VETKA=$VETKA — недопустимое имя ветки"; exit 2; }
export CI_VETKA="$VETKA"   # ci-pered-pushem.py (вне репо, у директора) может читать: какую ветку проверять; без чтения — смотрит main, как раньше
main_sha=$(git rev-parse "origin/$VETKA" 2>/dev/null)
ci=$(python3 "$HOME/remlab-logs/ci-pered-pushem.py" "$main_sha" 2>&1)
circ=$?
case "$circ" in
  0) echo "$ci";;
  *) if [ "${CHINKA_CI:-0}" != 1 ]; then
       if [ "$circ" = 7 ]; then echo "CI красный на ${main_sha:0:9} — пуш только починки: CHINKA_CI=1 $0 $wt ($ci)"
       else echo "CI: состояние не узнал ($ci) — пуш не делаю; проверь CI руками и запусти с CHINKA_CI=1 $0 $wt"; fi
       exit 7
     fi
     echo "CI: $ci — пуск по CHINKA_CI=1 (починка)";;
esac
if [ "${PUSH_SUHO:-0}" = 1 ]; then echo "сухая проба: проверки метки и CI пройдены, prepush и push не запускаю"; exit 0; fi
# 17.12 00:05: в новой копии нет node_modules → prepush «НЕ ЗАПУЩЕНО 3». Ссылка на основную копию.
[ -e node_modules ] || ln -s "$HOME/igor/remlab/node_modules" node_modules
log=/mnt/hdd/remlab-logs/prepush-$(git rev-parse --short HEAD).log
B=${PREPUSH_BUDGET:-1200}  # 23.12 21:30: набор vitest страницы демо (117–150 файлов) при нагрузке >1200 с — поднимать PREPUSH_BUDGET, не обходить
timeout $((B + 300)) python3 tools/ops/prepush_check.py --base "origin/$VETKA" --budget $B >"$log" 2>&1
rc=$?
tail -3 "$log"
if [ "$rc" -ne 0 ] || ! grep -qE "упало 0, не успел 0" "$log"; then
  echo "PREPUSH НЕ ЧИСТ (rc=$rc) — ПУШ НЕ ДЕЛАЮ. Лог: $log"
  exit 4
fi
# 23.12 22:40: крюк git push сам перегоняет prepush (vitest 16–20 мин) — бюджет крюка и timeout пуша от B; было timeout 900 → «пуш не прошёл» (разбор рабочего 2)
GIT_SSH_COMMAND="ssh -i $HOME/.ssh/remlab_deploy_ed25519 -o IdentitiesOnly=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=60" \
  PREPUSH_ALWAYS_BUDGET=$((B + 300)) timeout $((B + 1800)) git push origin "HEAD:$VETKA" 2>&1 | tail -3 || { echo "ПУШ НЕ ПРОШЁЛ"; exit 5; }
# --- ff основной копии (Z161б) ---
# 25.12 21:49–27.12: ff молчал (мешали несохранённые правки памяти) — основная копия отстала на 221 коммит, кроны шли со старым кодом.
# Теперь отказ — строка ❗ в hod и в вывод. Код возврата ПРЕЖНИЙ (0): пуш уже ушёл, а push_ochered.py любой код кроме 0/3/4/7 читает как «push не прошёл» и повторяет.
OSN="${OSN_KOPIYA:-$HOME/igor/remlab}"
HOD_FF="${HOD_FF:-$HOME/remlab-logs/hod.txt}"
cd "$OSN" || exit 6
ff_err=$(git fetch -q 2>&1 && git merge --ff-only -q origin/main 2>&1)
ff_rc=$?
if [ "$ff_rc" -ne 0 ]; then
  otstaet=$(git rev-list --count HEAD..origin/main 2>/dev/null)
  msg="❗ основная копия $OSN не обновилась до origin/main (код $ff_rc), позади на ${otstaet:-?} коммитов — кроны идут со старым кодом. Причина: $(printf '%s' "$ff_err" | tr '\n\t' '  ' | cut -c1-300)"
  echo "$msg" >&2
  printf '%s push-direktora: %s\n' "$(TZ=Europe/London date '+%a %d.%m %H:%M')" "$msg" >> "$HOD_FF" 2>/dev/null || true
  exit 0
fi
git log --oneline -1
# --- конец ff основной копии ---
