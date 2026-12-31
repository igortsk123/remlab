#!/usr/bin/env bash
# Z177-r19 · поставить сторож стенда (stend_storozh_s_mashiny.py + таймер раз в 10 мин) на ДРУГУЮ машину — systemd пользователя, без sudo.
# Запуск — из корня репо на машине, откуда есть ssh до целевой (pakardev):
#   bash infra/test-env/storozh-stenda/ustanovit.sh proba    <машина: user@host> <ХОД по ssh с машины: user@host> <путь файла ХОД>
#   bash infra/test-env/storozh-stenda/ustanovit.sh vypolnit <те же три>
#   bash infra/test-env/storozh-stenda/ustanovit.sh otkat    <машина>
# proba    — ничего не пишет: есть ли ssh, python3 ≥ 3.9, systemd пользователя, linger; доходит ли машина обратно до ХОД по ssh; что сделает vypolnit.
# vypolnit — копирует 2 файла кода и 2 юнита в ~/.local/lib/remlab-stend-storozh и ~/.config/systemd/user, пишет env (прежний — в env.bak-<время>),
#            daemon-reload, включает таймер, запускает один замер и печатает последние строки журнала. Повтор безопасен.
# otkat    — выключает таймер (disable --now); файлы и журнал остаются (ничего не удаляется).
# Ключей и паролей лист не видит и не печатает: ssh — по ключам машины (BatchMode). rm, kill, sudo нет.
set -euo pipefail
REZHIM="${1:-}"; M="${2:-}"; HOD_SSH="${3:-}"; HOD_PUT="${4:-}"
TU=$(cd "$(dirname "$0")" && pwd)
KOD=$(cd "$TU/../../../tools/ops" && pwd)
LIB='.local/lib/remlab-stend-storozh'; CFG='.config/remlab-stend-storozh'; UNITS='.config/systemd/user'
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=8)
otkaz() { echo "ОТКАЗ: $*"; exit 1; }
adres_ok() { [[ "$1" =~ ^[a-z_][a-z0-9_-]*@[A-Za-z0-9.-]+$ ]]; }
case "$REZHIM" in proba|vypolnit|otkat) ;; *) otkaz "режим proba | vypolnit | otkat";; esac
adres_ok "$M" || otkaz "машина — user@host (буквы, цифры, точки), а не «$M»"
if [ "$REZHIM" != otkat ]; then
  adres_ok "$HOD_SSH" || otkaz "ХОД по ssh — user@host, а не «$HOD_SSH»"
  [[ "$HOD_PUT" =~ ^/[A-Za-z0-9._/-]+$ ]] || otkaz "путь ХОД — абсолютный, без пробелов и особых знаков"
  for f in "$KOD/stend_storozh_s_mashiny.py" "$KOD/stend_dostupnost.py" "$TU/remlab-stend-storozh.service" "$TU/remlab-stend-storozh.timer"; do [ -f "$f" ] || otkaz "нет $f"; done
fi

proverit() {
  echo "== $M"
  "${SSH[@]}" "$M" true || otkaz "нет ssh до $M"
  "${SSH[@]}" "$M" 'python3 -c "import sys; assert sys.version_info >= (3, 9); print(\"  ок: python\", sys.version.split()[0])"' || otkaz "на $M нет python3 ≥ 3.9"
  "${SSH[@]}" "$M" 'systemctl --user is-system-running >/dev/null 2>&1 || [ "$(systemctl --user is-system-running 2>/dev/null)" = degraded ]' || otkaz "на $M нет systemd пользователя"
  L=$("${SSH[@]}" "$M" 'loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null' || true)
  [ "$L" = yes ] || otkaz "на $M linger не включён — без входа таймер не идёт (включает владелец машины: loginctl enable-linger)"
  echo "  ок: systemd пользователя и linger"
  "${SSH[@]}" "$M" "ssh -o BatchMode=yes -o ConnectTimeout=8 $(printf %q "$HOD_SSH") test -w $(printf %q "$HOD_PUT")" || otkaz "с $M нет записи в ХОД ($HOD_SSH: $HOD_PUT)"
  echo "  ок: с $M до ХОД по ssh доходит, файл доступен на запись"
}

case "$REZHIM" in
  proba)
    proverit
    echo "== vypolnit сделает: код → ~/$LIB, юниты → ~/$UNITS, env → ~/$CFG/env, включит remlab-stend-storozh.timer (раз в 10 мин), один замер сразу"
    ;;
  vypolnit)
    proverit
    TS=$(date +%Y%m%d-%H%M%S)
    "${SSH[@]}" "$M" "mkdir -p ~/$LIB ~/$CFG ~/$UNITS && chmod 700 ~/$CFG && { [ ! -f ~/$CFG/env ] || cp -p ~/$CFG/env ~/$CFG/env.bak-$TS; }"
    scp -q -o BatchMode=yes "$KOD/stend_storozh_s_mashiny.py" "$KOD/stend_dostupnost.py" "$M:$LIB/"
    scp -q -o BatchMode=yes "$TU/remlab-stend-storozh.service" "$TU/remlab-stend-storozh.timer" "$M:$UNITS/"
    printf 'STOROZH_HOD_SSH=%s\nSTOROZH_HOD_PUT=%s\nSTOROZH_PLAN_OKNO=%s\n' "$HOD_SSH" "$HOD_PUT" "${STOROZH_PLAN_OKNO:-01:05-05:30}" \
      | "${SSH[@]}" "$M" "umask 077 && cat > ~/$CFG/env"
    "${SSH[@]}" "$M" 'systemctl --user daemon-reload && systemctl --user enable --now remlab-stend-storozh.timer && systemctl --user start remlab-stend-storozh.service' \
      || otkaz "служба не запустилась — смотреть: ssh $M journalctl --user -u remlab-stend-storozh -n 30; откат: bash $0 otkat $M"
    echo "== таймер:"; "${SSH[@]}" "$M" 'systemctl --user list-timers remlab-stend-storozh.timer --no-pager | head -3'
    echo "== журнал сторожа:"; "${SSH[@]}" "$M" 'tail -n 3 ~/.local/state/remlab-stend-storozh/zhurnal.log 2>/dev/null || echo "  (пока пусто)"'
    echo "готово. Откат: bash $0 otkat $M"
    ;;
  otkat)
    "${SSH[@]}" "$M" 'systemctl --user disable --now remlab-stend-storozh.timer' || otkaz "таймер на $M не выключился"
    echo "таймер выключен на $M; код, env и журнал оставлены (~/$LIB, ~/$CFG, ~/.local/state/remlab-stend-storozh)"
    ;;
esac
