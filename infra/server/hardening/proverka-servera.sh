#!/usr/bin/env bash
# Z101 · Б2 · ТОЛЬКО ЧТЕНИЕ на сервере (root): состояние fail2ban и журнала до и после правки. Ничего не меняет, кроме файла снимка (путь даёте сами).
#   proverka-servera.sh snimok /root/f2b-do.txt    — до правки: сохранить белый список (ignoreip) и текущие значения
#   proverka-servera.sh posle  /root/f2b-do.txt    — после: конфиг цел, jail на обоих портах, белый список НЕ изменился, потолок журнала действует
#   proverka-servera.sh pokaz                      — просто показать (без сравнения)
# Выход ≠ 0 — что-то не так (строки «ОШИБКА:»). Откат — README.md.
set -u
mode="${1:-pokaz}"
snap="${2:-}"
bad=0
fail() { echo "ОШИБКА: $*"; bad=1; }
ok()   { echo "ok: $*"; }

f2b_get() { fail2ban-client get sshd "$1" 2>&1; }

pokaz() {
  echo "== fail2ban =="
  fail2ban-client -t >/dev/null 2>&1 && ok "конфиг fail2ban читается (-t)" || fail "fail2ban-client -t: конфиг не читается"
  echo "ignoreip: $(f2b_get ignoreip | tr '\n' ' ')"
  echo "maxretry: $(f2b_get maxretry)  findtime: $(f2b_get findtime)  bantime: $(f2b_get bantime)"
  echo "порты jail: $(fail2ban-client get sshd actionproperties "$(fail2ban-client get sshd actions | head -1)" 2>/dev/null | tr '\n' ' ')"
  fail2ban-client status sshd 2>&1 | sed -n 1,10p
  echo "цепочки бана IPv4: $(iptables -S 2>/dev/null | grep -c 'f2b-')  IPv6: $(ip6tables -S 2>/dev/null | grep -c 'f2b-')"
  echo "== журнал systemd =="
  journalctl --disk-usage 2>&1
  systemd-analyze cat-config systemd/journald.conf 2>/dev/null | grep -E '^(SystemMaxUse|SystemKeepFree|SystemMaxFileSize|MaxRetentionSec|RuntimeMaxUse)=' | sort -u
  df -h / | tail -1
}

case "$mode" in
  pokaz) pokaz ;;
  snimok)
    [ -n "$snap" ] || { echo "нужен путь файла снимка"; exit 2; }
    [ -e "$snap" ] && { echo "файл $snap уже есть — другой путь"; exit 2; }
    { echo "ignoreip=$(f2b_get ignoreip | tr '\n' ' ')"; echo "maxretry=$(f2b_get maxretry)"; echo "bantime=$(f2b_get bantime)"; } > "$snap"
    chmod 600 "$snap"; cat "$snap"
    grep -q '^ignoreip=[^ ]' "$snap" || fail "белый список пуст или не прочитан — до правки это нужно понять"
    ;;
  posle)
    [ -r "$snap" ] || { echo "нужен снимок «до»: $snap"; exit 2; }
    pokaz
    now="ignoreip=$(f2b_get ignoreip | tr '\n' ' ')"
    was="$(grep '^ignoreip=' "$snap")"
    [ "$now" = "$was" ] && ok "белый список не изменился" || fail "белый список изменился: было «$was», стало «$now»"
    for p in 22 22222; do
      iptables -S INPUT 2>/dev/null | grep -- '-j f2b-sshd' | grep -Eq "[ ,]$p([, ]|\$)" && ok "бан на порту $p (IPv4)" || fail "в iptables нет бана на порту $p (цепочка f2b-sshd)"
    done
    [ "$(f2b_get maxretry)" = "3" ] || fail "maxretry не 3"
    jd="$(journalctl --disk-usage 2>&1 | grep -oE '[0-9.]+[KMGT]' | head -1)"
    echo "журнал занимает: ${jd:-?}"
    ;;
  *) echo "режимы: snimok <файл> | posle <файл> | pokaz"; exit 2 ;;
esac
exit "$bad"
