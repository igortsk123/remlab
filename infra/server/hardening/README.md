# Z101 · Б2 · защита входа и журнала на проде Hetzner (exit-fi)

Два файла конфигурации + проверка. **Выкладки здесь нет** — на сервер ставит директор сам, по одному шагу, в окне без деплоя
(CI ходит по 22, `backup-pull.sh` 04:15, `restore-drill.sh` вс 04:30, `update_geodat` 04:00, `acme.sh` 04:48).

| Файл в репо | Куда на сервере | Зачем |
|---|---|---|
| `fail2ban/jail.d/remlab-sshd.local` | `/etc/fail2ban/jail.d/remlab-sshd.local` | бан за 3 неудачных входа теперь и на порту 22 (раньше только 22222; 59 232 неудачных входа за год), повторного нарушителя — на дольше |
| `journald/50-remlab-limit.conf` | `/etc/systemd/journald.conf.d/50-remlab-limit.conf` | журнал systemd не больше 400 МБ и не съедает последние 2 ГБ диска (`/` занят на 81 %) |
| `proverka-servera.sh` | не ставится — запускается из репо (`bash`) | только чтение: «до» и «после», белый список fail2ban не изменился |

Проверка до выкладки (в репо, без сервера): `python3 tools/ops/hardening_conf_check.py` и `python3 -m pytest tools/ops/tests/test_hardening_conf_check.py`.

## Белый список (главное, чтобы не забанить своих)
В файле `ignoreip` **нет нарочно** — список наших адресов (ноды, панель VPN, pakardev 82.14.20.216) живёт в существующем конфиге сервера.
Наш файл меняет только ключи, которые в нём написаны, поэтому список остаётся. Это проверяется: `snimok` до, `posle` после — сверка списка слово в слово.

## Порядок (root, вторая ssh-сессия открыта; ничего не рвётся: `reload`, не `restart` ssh)
1. **До:** `bash proverka-servera.sh snimok /root/f2b-do.txt` — сохранить белый список и текущие значения; в выводе должен быть непустой `ignoreip`.
2. **fail2ban:**
   `cp -a /etc/fail2ban /root/fail2ban.bak-z101` → положить `remlab-sshd.local` в `/etc/fail2ban/jail.d/` →
   `fail2ban-client -t` (должно ответить `OK`) → **авто-откат на 5 минут:** `systemd-run --on-active=5m --unit=z101-f2b-revert sh -c 'rm -f /etc/fail2ban/jail.d/remlab-sshd.local && systemctl reload fail2ban'` →
   `systemctl reload fail2ban` → `bash proverka-servera.sh posle /root/f2b-do.txt` (всё `ok`, `ОШИБКА` нет).
3. **Независимая проверка входа:** новый вход по 22 и по 22222 ключом директора и ключом CI (`remlab-ci-deploy` — тестовый прогон CI) проходят. После этого — `systemctl stop z101-f2b-revert.timer` (иначе через 5 минут файл уберётся сам).
4. **Журнал:** `cp -a /etc/systemd/journald.conf.d /root/journald.d.bak-z101 2>/dev/null` (каталога может не быть — это нормально) → положить `50-remlab-limit.conf` в `/etc/systemd/journald.conf.d/` →
   `systemctl restart systemd-journald` (запись не теряется; сам старый журнал не удаляется) → `bash proverka-servera.sh pokaz` — строки `SystemMaxUse=400M…` есть, `journalctl --disk-usage` и `df -h /`.
   Разовая чистка уже накопленного — отдельным решением владельца: `journalctl --vacuum-size=400M` (удаляет старые записи, откатить нельзя).
5. **Наблюдение сутки:** `fail2ban-client status sshd` (бан на 22 растёт: `Total banned`), CI-выкладки проходят, `journalctl --disk-usage` не растёт выше потолка.

## Откат
- fail2ban: `rm /etc/fail2ban/jail.d/remlab-sshd.local && systemctl reload fail2ban` → jail снова только на 22222; `fail2ban-client status sshd`.
- Журнал: `rm /etc/systemd/journald.conf.d/50-remlab-limit.conf && systemctl restart systemd-journald`.
- Если CI вдруг забанен (его адрес — случайный GitHub-раннер, при ошибке ключа 3 раза подряд): `fail2ban-client set sshd unbanip <адрес>` — по слову директора, вручную; ключ CI не менять.

## Что здесь НЕ делается (отдельные шаги плана Б2/Б4)
Запрет паролей и `KbdInteractiveAuthentication no`, `MaxAuthTries 3`, `X11Forwarding no` — drop-in sshd (отдельный шаг Б2; для порта 22 учесть `ssh.socket`), с авто-откатом Б5; они не в этом наборе.
Фильтр IPv6 на входе — следующий раздел (Б4). Бан у fail2ban на сервере делается через **nftables** (jail `sshd` — действие `nftables`, опись Б0–Б1), поэтому `posle` смотрит `nft list ruleset`
(порты 22 и 22222 в правиле бана, набор `addr6-set-sshd` для IPv6-адресов), а не `iptables`.

---

# Б4 · фильтр IPv6 на входе (`firewall/ip6-input.sh`)

**Что не так сейчас:** по IPv4 `INPUT policy DROP`, по IPv6 `policy ACCEPT` без правил. Снаружи по IPv6 слушают `:22`, `:22222`, `:80` (заглушка nginx), `:8444` и `:9443` (VPN), `:2222` (панель VPN — по v4 её пускает только 212.147.243.40).
**Что делаем:** по v6 разрешаем то же, что нужно и по v4 (ssh 22 и 22222, VPN 8444 и 9443, 8443 — «соседи, не закрывать», 443, ICMPv6 для связи и соседей, ping с потолком, `lo`, ответы на свои соединения), всё остальное закрывает `policy DROP`.
**Закрывается по v6 только:** `:80` (заглушка без хозяина) и `:2222` (панель по v6 не ходит). **Не трогается:** всё, что слушает и нужно; цепочки Docker, правила fail2ban (nftables) и `remnanode6`; IPv4; FORWARD; NAT.
**Как безопасно:** правила только добавляются (с меткой `remlab-z101-b4`), `policy DROP` — последней командой, до всего этого ставится авто-откат на 5 минут, `ip6tables -F`/`restore` на живой системе не используются.

Проверка до выкладки (в репо, без сервера): `bash infra/server/hardening/firewall/ip6-input.sh plan` (список команд) · `python3 tools/ops/hardening_conf_check.py` · `python3 -m pytest tools/ops/tests/test_ip6_input.py`.

## Порядок (root; вторая и третья ssh-сессии открыты; окно — не в 03:30, 04:00, 04:15 и 04:48, не при деплое)
0. **Условия (владельцу/директору):** (а) консоль Hetzner открыта и пароль root есть (Б0) — иначе авто-откат единственная страховка; (б) в панели Hetzner посмотреть вкладку «Firewalls» (облачный файрвол может уже закрывать v6); (в) панель VPN по IPv6 не ходит (в журнале `remnanode` нет входов с v6-адресов на 2222) — иначе добавить её адрес по v6 отдельным правилом до apply.
1. **До:** `bash firewall/ip6-input.sh proverka` (должно: `policy INPUT: ACCEPT`, 0 из 15 правил) + `ip6tables -S INPUT > /root/ip6-input-do.txt` + `ss -6 -ltn > /root/ip6-listen-do.txt`.
2. **Применить:** `bash firewall/ip6-input.sh apply` — скрипт сам ставит авто-откат (`z101-b4-revert`, 5 минут), добавляет правила, проверяет их все, и только потом `-P INPUT DROP`; любая ошибка — сам откатывает.
3. **Независимая проверка (в течение 5 минут):** новый вход по 22 и по 22222 (v4) ключом директора и ключом CI (тестовый прогон CI); `bash firewall/ip6-input.sh proverka` — `policy DROP`, 15 из 15, `80` и `2222` закрыты, остальные открыты, ни одного «ЗАКРЫТ, не из списка»; VPN-клиент подключается и гонит трафик; сайт открывается; `curl -s -m5 http://172.18.0.1:8601/health` с сервера (туннель рендера). С любого хоста с IPv6 (у pakardev v6 нет): `nc -6 -zv -w3 2a01:4f9:c014:536b::1 22` — открыт, `… 80` и `… 2222` — закрыты.
4. **Снять авто-откат — только когда пункт 3 весь зелёный:** `systemctl stop z101-b4-revert.timer` (иначе через 5 минут правила уберутся сами).
5. **Наблюдение сутки** (счётчики `ip6tables -L INPUT -v -n`: у правил растёт, `policy DROP` не должен быстро расти пакетами с наших адресов; журнал `remnanode`, CI-выкладки, бэкап-pull 04:15).
6. **После суток — чтобы пережило перезагрузку:** `bash firewall/ip6-input.sh sohranit` — пишет `/etc/iptables/rules.v6` ИЗ СПИСКА (не из живых правил: в них цепочки Docker), прежний файл — в `/root/rules.v6.bak-z101-b4`. Перед этим посмотреть порядок загрузки (`proverka` печатает его: `netfilter-persistent` Before/After): правила v6 не должны загружаться ПОСЛЕ Docker — иначе стёрлись бы его пустые v6-цепочки (v6 у Docker не используется, но проверить).
   Перезагрузка прода — решение владельца (аптайм 298 дней, `reboot-required`); проверка сохранения — при ближайшей плановой.

## Откат
- Сразу (любая стадия): `bash firewall/ip6-input.sh otkat` — убирает **только свои** правила (по метке) и возвращает `policy ACCEPT`. Это то же, что сделает таймер.
- Если сохраняли в файл: `cp -a /root/rules.v6.bak-z101-b4 /etc/iptables/rules.v6` (прежний файл — 835 байт от 30.03; на живую систему не влияет до перезагрузки, поэтому выполнить `otkat` тоже).
- Если вход пропал вообще: консоль Hetzner → `bash …/ip6-input.sh otkat` (или `ip6tables -P INPUT ACCEPT`). Авто-откат вернёт сам через 5 минут.

## Что здесь не делается
Фильтр v6 `FORWARD` (нет v6-пересылки у Docker; отдельно), закрытие 80 по IPv4 (там уже DROP), правило для панели по v6 (если понадобится — добавить строку в `RULES` с адресом панели), облачный файрвол Hetzner (панель владельца), перенос VPN и 8443/10445 (соседи, вне стенда).
