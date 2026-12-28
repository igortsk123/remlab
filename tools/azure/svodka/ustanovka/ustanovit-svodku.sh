#!/bin/bash
# Z141: установка утренней сводки расхода Azure. Запускает директор (нужен sudo).
#   bash ustanovit-svodku.sh proba      — ничего не меняет: проверки и пробный расчёт/текст (sudo не нужен)
#   sudo bash ustanovit-svodku.sh vypolnit  — ставит папку, скрипты, юниты, включает два таймера (07:50 расчёт, 08:00 отправка, Лондон)
#   sudo bash ustanovit-svodku.sh otkat     — выключает таймеры и переносит юниты и скрипты в /var/lib/remlab-svodka-otkat/<время>/ (папка с готовыми сводками остаётся)
# Режим сторожа и его файлы не трогаются; ключи и токен нигде не печатаются.
set -u
ODIN=$(cd "$(dirname "$0")" && pwd)
SVODKA=$(cd "$ODIN/.." && pwd)
OPT=/opt/remlab-guard
DANNYE=/var/lib/remlab-svodka
UNITY="remlab-svodka-raschet.service remlab-svodka-raschet.timer remlab-svodka-otpravit.service remlab-svodka-otpravit.timer"
SKRIPTY="svodka_sutki.py svodka_otpravit.py"
rezhim=${1:-}

stop() { echo "СТОП: $*"; exit 1; }

case "$rezhim" in
proba)
  echo "== проба (ничего не меняю) =="
  id remlab-guard >/dev/null 2>&1 && echo "ok пользователь remlab-guard есть" || stop "нет пользователя remlab-guard"
  [ -d "$OPT" ] && echo "ok папка $OPT есть" || stop "нет $OPT"
  [ -f "$OPT/azure_storozh.py" ] && echo "ok $OPT/azure_storozh.py есть" || stop "нет azure_storozh.py в $OPT"
  [ -f /etc/remlab-guard/bot.token ] && echo "ok файл токена бота есть (содержимое не читаю)" || echo "заметка: файл токена бота отсюда не виден (папка закрыта для pakar) — проверит запуск под remlab-guard"
  [ -f /etc/remlab-guard.d/porogi.json ] && echo "ok porogi.json есть" || echo "ВНИМАНИЕ: нет porogi.json"
  for s in $SKRIPTY; do [ -f "$SVODKA/$s" ] || stop "нет $s рядом"; python3 -I -B -m py_compile "$SVODKA/$s" && echo "ok $s компилируется"; done
  for u in $UNITY; do [ -f "$ODIN/$u" ] || stop "нет $u"; done
  command -v systemd-analyze >/dev/null && systemd-analyze calendar "*-*-* 08:00:00 Europe/London" 2>&1 | sed -n '1,6p'
  echo "== пробный расчёт за вчера (в /tmp, без записи в $DANNYE) =="
  T=$(mktemp -d); python3 -I -B "$SVODKA/svodka_sutki.py" --out "$T" | head -12; ls "$T"
  echo "== пробный текст отправки (ничего не шлёт и у Azure не спрашивает) =="
  python3 -I -B "$SVODKA/svodka_otpravit.py" --proba --papka "$T" --state "$T" | head -12
  echo "готово: проба"
  ;;
vypolnit)
  [ "$(id -u)" = 0 ] || stop "нужен sudo"
  id remlab-guard >/dev/null 2>&1 || stop "нет пользователя remlab-guard"
  [ -f "$OPT/azure_storozh.py" ] || stop "нет $OPT/azure_storozh.py"
  install -d -m 2750 -o pakar -g remlab-guard "$DANNYE" || stop "не создалась $DANNYE"
  for s in $SKRIPTY; do install -m 0644 -o root -g root "$SVODKA/$s" "$OPT/$s" || stop "не скопировался $s"; done
  for u in $UNITY; do install -m 0644 -o root -g root "$ODIN/$u" "/etc/systemd/system/$u" || stop "не скопировался $u"; done
  systemctl daemon-reload || stop "daemon-reload"
  systemctl enable --now remlab-svodka-raschet.timer remlab-svodka-otpravit.timer || stop "enable"
  echo "готово: поставлено"; systemctl list-timers 'remlab-svodka-*' --no-pager
  echo "проверить руками: sudo systemctl start remlab-svodka-raschet.service; затем sudo -u remlab-guard python3 -I -B $OPT/svodka_otpravit.py --proba"
  ;;
otkat)
  [ "$(id -u)" = 0 ] || stop "нужен sudo"
  systemctl disable --now remlab-svodka-raschet.timer remlab-svodka-otpravit.timer 2>/dev/null
  KORZINA=/var/lib/remlab-svodka-otkat/$(date +%Y%m%d-%H%M%S); mkdir -p "$KORZINA" || stop "не создалась $KORZINA"
  for u in $UNITY; do [ -f "/etc/systemd/system/$u" ] && mv "/etc/systemd/system/$u" "$KORZINA/"; done
  for s in $SKRIPTY; do [ -f "$OPT/$s" ] && mv "$OPT/$s" "$KORZINA/"; done
  systemctl daemon-reload
  echo "готово: откат; файлы лежат в $KORZINA, папка $DANNYE и метки отправки оставлены"
  ;;
*)
  echo "использование: ustanovit-svodku.sh proba | vypolnit | otkat"; exit 2 ;;
esac
