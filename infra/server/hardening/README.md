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
Запрет паролей и `KbdInteractiveAuthentication no`, `MaxAuthTries 3`, `X11Forwarding no` (drop-in sshd + `ssh.socket` для порта 22), фильтр IPv6 (`ip6tables`, сейчас INPUT ACCEPT) — это
правки sshd и файрвола с авто-откатом Б5, они не в этом наборе. Бан IPv6-адресов fail2ban выставит сам при первом бане v6 (в `ip6tables`); `posle` показывает число цепочек `f2b-` для IPv4 и IPv6.
