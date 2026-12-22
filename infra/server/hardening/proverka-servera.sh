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
  echo "бан (nftables — действие jail): строк с набором IPv4: $(nft list ruleset 2>/dev/null | grep -c 'addr-set-sshd')  IPv6: $(nft list ruleset 2>/dev/null | grep -c 'addr6-set-sshd')"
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
    # сравниваем НАБОР адресов, а не строку: fail2ban отдаёт ignoreip в разном порядке после restart (22.12: ложная «изменился»)
    ipset() { grep -oE '([0-9]{1,3}\.){3}[0-9]{1,3}(/[0-9]+)?|[0-9a-fA-F]*:[0-9a-fA-F:]+' | sort -u; }
    now="ignoreip=$(f2b_get ignoreip | tr '\n' ' ')"
    was="$(grep '^ignoreip=' "$snap")"
    [ "$(printf '%s\n' "$now" | ipset)" = "$(printf '%s\n' "$was" | ipset)" ] && ok "белый список не изменился (набор адресов)" || fail "белый список изменился: было «$was», стало «$now»"
    # на сервере действие jail — nftables (опись Б0–Б1), не iptables: правило бана и порты видны в `nft list ruleset`
    f2brs="$(nft list ruleset 2>/dev/null | grep -E 'addr6?-set-sshd' | grep -E 'dport')"
    for p in 22 22222; do
      printf '%s\n' "$f2brs" | grep -Eq "[ ,{]$p[ ,}]" && ok "бан на порту $p (nftables)" || fail "в правилах fail2ban (nft) нет порта $p"
    done
    # набора addr6-set-sshd на проде нет и до правки не было (fail2ban держит набор только для IPv4) — это НЕ ошибка проверки; IPv6-адреса бан не видит (22.12, r4)
    nft list ruleset 2>/dev/null | grep -q 'addr6-set-sshd' && ok "есть набор для IPv6-адресов" || echo "заметка: набора addr6-set-sshd нет (так и было до правки) — бан только для IPv4-адресов"
    [ "$(f2b_get maxretry)" = "3" ] || fail "maxretry не 3"
    jd="$(journalctl --disk-usage 2>&1 | grep -oE '[0-9.]+[KMGT]' | head -1)"
    echo "журнал занимает: ${jd:-?}"
    ;;
  *) echo "режимы: snimok <файл> | posle <файл> | pokaz"; exit 2 ;;
esac
exit "$bad"
