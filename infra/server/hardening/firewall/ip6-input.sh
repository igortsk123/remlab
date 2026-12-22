#!/usr/bin/env bash
# Z101 · Б4 · фильтр IPv6 на INPUT прод-сервера Hetzner (exit-fi). Было (опись Б0–Б1): по IPv4 `INPUT policy DROP`, по IPv6 — `policy ACCEPT` без единого правила,
# при том что снаружи по v6 слушают [::]:22, [::]:22222, [::]:80, *:8444, *:9443, *:2222 (панель VPN, по v4 пускается только 212.147.243.40).
# Принцип: ничего из того, что сейчас работает по v6 и нужно (ssh, VPN), не меняется; закрывается только то, у чего нет хозяина по v6 — :80 (заглушка) и :2222 (панель по v6 не ходит).
# Правила — ТОЛЬКО ДОБАВЛЕНИЕМ в INPUT (с меткой), чужие цепочки (DOCKER*, fail2ban, remnanode) не трогаются, `ip6tables -F`/`-X`/`restore` на живой системе не используются.
# `policy DROP` ставится ПОСЛЕДНИМ, когда все разрешающие правила уже стоят и проверены; до этого запускается авто-откат на 5 минут.
#
#   ip6-input.sh plan        печатает команды, ничего не делает (без root)
#   ip6-input.sh proverka    ТОЛЬКО ЧТЕНИЕ: политика, наши правила, v6-слушатели «открыт/закрыт»; выход ≠ 0 — риск потерять вход (policy DROP без правила ssh)
#   ip6-input.sh apply       (root) 1) авто-откат на 5 мин `systemd-run`, 2) добавить правила, 3) проверить, 4) `-P INPUT DROP`; не вышло — сам откатывает
#   ip6-input.sh otkat       (root) убрать ТОЛЬКО свои правила (по метке) и вернуть `-P INPUT ACCEPT`
#   ip6-input.sh sohranit    (root) записать /etc/iptables/rules.v6 из ЭТОГО списка (не из живого `ip6tables-save`: там цепочки Docker); копия прежнего файла — рядом, не перезаписывается
# Порядок, проверки и откат — README.md этой папки. Тесты: tools/ops/tests/test_ip6_input.py (с подставным ip6tables).
set -u

TAG="remlab-z101-b4"
IP6T="${IP6T:-ip6tables}"
SYSRUN="${SYSRUN:-systemd-run}"
RULES_V6="${RULES_V6:-/etc/iptables/rules.v6}"
BAK_V6="${BAK_V6:-/root/rules.v6.bak-z101-b4}"
SELF="$(readlink -f "$0")"
TIMER_UNIT="z101-b4-revert"
TIMER_MIN=5

# Разрешающие правила INPUT (в таком порядке). Последнее слово — только `-j ACCEPT`; остальное закрывает политика DROP.
RULES=(
  "-i lo"                                                                  # свой компьютер
  "-m conntrack --ctstate RELATED,ESTABLISHED"                             # ответы на наши же исходящие соединения (apt, DNS, GitHub, WARP)
  "-p ipv6-icmp --icmpv6-type destination-unreachable"                     # без ICMPv6 IPv6 не живёт: ошибки пути, размер пакета,
  "-p ipv6-icmp --icmpv6-type packet-too-big"
  "-p ipv6-icmp --icmpv6-type time-exceeded"
  "-p ipv6-icmp --icmpv6-type parameter-problem"
  "-p ipv6-icmp --icmpv6-type router-advertisement"                        # …соседи и маршрутизатор (NDP): без них пропадёт fe80::1 и связь
  "-p ipv6-icmp --icmpv6-type neighbour-solicitation"
  "-p ipv6-icmp --icmpv6-type neighbour-advertisement"
  "-p ipv6-icmp --icmpv6-type echo-request -m limit --limit 10/second --limit-burst 20"   # ping, как по v4 (там разрешён), но с потолком
  "-p tcp -m multiport --dports 22,22222"                                  # ssh: CI (22) и pakardev/панель (22222) — как по v4; бан за неудачи — fail2ban (Б2)
  "-p tcp -m multiport --dports 8444,9443"                                 # VPN (rw-core: XHTTP и Reality) — слушает *, клиенты по v6 возможны
  "-p tcp --dport 8443"                                                    # участок соседей по VPN (v4 разрешён; «правило 8443 не закрывать») — по v6 не меняем
  "-p tcp --dport 443"                                                     # сайт (Caddy) — как по v4; по v6 пока никто не слушает
  "-p udp --dport 443"
)
# Порты, открытые по v6 после apply (для `proverka`); 80 и 2222 закрыты намеренно: 80 — заглушка nginx без хозяина, 2222 — панель по v6 не ходит (пускается лишь 212.147.243.40 по v4).
PORTS_OPEN=" 22 22222 8444 9443 8443 443 "
PORTS_CLOSED_ON_PURPOSE=" 80 2222 "

rule_line() { printf '%s -A INPUT %s -m comment --comment %s -j ACCEPT' "$IP6T" "$1" "$TAG"; }

cmd_plan() {
  echo "# $IP6T — порядок команд; policy DROP последним"
  local r
  for r in "${RULES[@]}"; do rule_line "$r"; echo; done
  echo "$IP6T -P INPUT DROP"
}

need_root() { [ "${B4_NO_ROOT_CHECK:-}" = "1" ] || [ "$(id -u)" = "0" ] || { echo "нужен root"; exit 2; }; }

have_rule() { $IP6T -C INPUT $1 -m comment --comment "$TAG" -j ACCEPT >/dev/null 2>&1; }

policy() { $IP6T -S INPUT 2>/dev/null | sed -n 's/^-P INPUT //p' | head -1; }

cmd_otkat() {
  need_root
  $IP6T -P INPUT ACCEPT || { echo "ОШИБКА: не смог вернуть policy ACCEPT"; exit 1; }
  local n i=0
  while n="$($IP6T -L INPUT --line-numbers -n 2>/dev/null | awk -v t="$TAG" '$0 ~ t {print $1; exit}')"; [ -n "$n" ]; do
    $IP6T -D INPUT "$n" || { echo "ОШИБКА: не смог удалить правило №$n"; exit 1; }
    i=$((i + 1)); [ "$i" -le 100 ] || { echo "ОШИБКА: больше 100 правил с меткой — стоп"; exit 1; }
  done
  echo "откат: policy $(policy), наших правил убрано: $i"
}

cmd_apply() {
  need_root
  # 1) страховка ДО любого изменения: не запустилась — ничего не делаем
  $SYSRUN --on-active="${TIMER_MIN}m" --unit="$TIMER_UNIT" "$SELF" otkat >/dev/null 2>&1 \
    || { echo "ОШИБКА: не удалось поставить авто-откат ($TIMER_UNIT) — правил не добавлял. Уже стоит прежний таймер? systemctl list-timers | grep $TIMER_UNIT"; exit 1; }
  echo "авто-откат через ${TIMER_MIN} мин поставлен ($TIMER_UNIT) — снять ТОЛЬКО после независимой проверки входа: systemctl stop $TIMER_UNIT.timer"
  # 2) разрешающие правила (идемпотентно: уже стоящее не дублируем)
  local r
  for r in "${RULES[@]}"; do
    have_rule "$r" || $IP6T -A INPUT $r -m comment --comment "$TAG" -j ACCEPT \
      || { echo "ОШИБКА: не добавилось «$r» — откатываю"; "$SELF" otkat; exit 1; }
  done
  # 3) всё ли стоит (ssh-правило — условие: без него policy DROP заперла бы сервер)
  for r in "${RULES[@]}"; do
    have_rule "$r" || { echo "ОШИБКА: правила «$r» нет после добавления — откатываю"; "$SELF" otkat; exit 1; }
  done
  # 4) политика — последней
  $IP6T -P INPUT DROP || { echo "ОШИБКА: policy DROP не встала — откатываю"; "$SELF" otkat; exit 1; }
  [ "$(policy)" = "DROP" ] || { echo "ОШИБКА: policy не DROP — откатываю"; "$SELF" otkat; exit 1; }
  echo "готово: policy DROP, наших правил: ${#RULES[@]}. Дальше — новый вход по 22 и 22222, VPN-клиент, сайт; потом снять таймер (см. выше). Не снимешь — через ${TIMER_MIN} мин всё вернётся."
}

# Только чтение. Выход 1 — опасно: policy DROP, а нужных правил нет.
cmd_proverka() {
  local bad=0 r miss=0
  echo "policy INPUT: $(policy)"
  for r in "${RULES[@]}"; do have_rule "$r" || miss=$((miss + 1)); done
  echo "наших правил: $(( ${#RULES[@]} - miss )) из ${#RULES[@]}"
  if [ "$(policy)" = "DROP" ] && [ "$miss" -gt 0 ]; then
    echo "ОШИБКА: policy DROP, а недостаёт $miss правил — риск потерять вход (otkat)"; bad=1
  fi
  echo "== слушатели по IPv6 (ss -6) =="
  local line port
  while read -r line; do
    port="${line##*:}"
    case "$port" in ''|*[!0-9]*) continue ;; esac
    case "$line" in '[::1]:'*) continue ;; esac   # свой компьютер — пускает правило lo
    if [ "$(policy)" != "DROP" ]; then echo "$port: сейчас открыт всем (policy не DROP)"
    elif [[ "$PORTS_OPEN" == *" $port "* ]]; then echo "$port: открыт (правило есть)"
    elif [[ "$PORTS_CLOSED_ON_PURPOSE" == *" $port "* ]]; then echo "$port: закрыт намеренно"
    else echo "$port: ЗАКРЫТ, не из списка — проверить, нужен ли (кто слушает)"; fi
  done < <(ss -H -6 -ltn 2>/dev/null | awk '{print $4}' | sort -u)
  echo "== сохранение правил после перезагрузки =="
  echo "файл $RULES_V6: $([ -e "$RULES_V6" ] && grep -c -- "$TAG" "$RULES_V6" || echo 'нет') строк с меткой"
  systemctl show netfilter-persistent -p ActiveState -p Before -p After 2>/dev/null | tr '\n' ' '; echo
  return "$bad"
}

cmd_sohranit() {
  need_root
  [ "$(policy)" = "DROP" ] || { echo "ОШИБКА: сначала apply (policy сейчас «$(policy)»)"; exit 1; }
  cmd_proverka >/dev/null || { echo "ОШИБКА: proverka красная — не сохраняю"; exit 1; }
  [ ! -e "$BAK_V6" ] || { echo "ОШИБКА: $BAK_V6 уже есть — другой путь (BAK_V6=…) или разбор"; exit 1; }
  if [ -e "$RULES_V6" ]; then cp -a "$RULES_V6" "$BAK_V6" || { echo "ОШИБКА: копия прежнего файла не сделана"; exit 1; }; fi
  local tmp; tmp="$(mktemp "${RULES_V6}.new.XXXXXX")" || exit 1
  {
    echo "# Z101 Б4: фильтр IPv6 INPUT (создан ip6-input.sh sohranit; копия прежнего — $BAK_V6). Цепочки Docker сюда не пишутся — Docker создаёт свои при старте."
    echo "*filter"; echo ":INPUT DROP [0:0]"; echo ":FORWARD ACCEPT [0:0]"; echo ":OUTPUT ACCEPT [0:0]"
    local r
    for r in "${RULES[@]}"; do printf -- '-A INPUT %s -m comment --comment %s -j ACCEPT\n' "$r" "$TAG"; done
    echo "COMMIT"
  } > "$tmp"
  if command -v ip6tables-restore >/dev/null 2>&1 && [ "$IP6T" = "ip6tables" ]; then
    ip6tables-restore --test < "$tmp" || { echo "ОШИБКА: ip6tables-restore --test отверг файл — не заменяю"; exit 1; }
  fi
  chmod 640 "$tmp" && mv -f "$tmp" "$RULES_V6" && echo "записан $RULES_V6 (прежний — $BAK_V6). Откат: cp -a $BAK_V6 $RULES_V6"
}

case "${1:-}" in
  plan) cmd_plan ;;
  proverka) cmd_proverka ;;
  apply) cmd_apply ;;
  otkat) cmd_otkat ;;
  sohranit) cmd_sohranit ;;
  *) echo "режимы: plan | proverka | apply | otkat | sohranit"; exit 2 ;;
esac
