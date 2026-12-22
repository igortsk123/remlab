# Z113 · установка бота @RemLab_Azure_bot под `remlab-guard` — sudo директору (по слову владельца), рабочий 7, 22.12

Цель (владелец TG 4624): бот и сторож — под системным пользователем `remlab-guard`, не `pakar`. Токен бота и узкий ключ —
`remlab-guard`, 400/600, папка 700: `pakar`, агенты и контроллер их не читают. Код — `/opt/remlab-guard/` (root, только чтение).
Служба — `NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, писать только в свою папку. Журнал — без ключей.
Ни одного вызова Azure этот список не делает. Блок 1 — установка (бот НЕ запускается). Блок 2 — запуск, только после слова (фаза 2).
`C` — SHA коммита бота в main (директор подставляет при пуше).

## Блок 1 — установка (без запуска)

```bash
C=<SHA в main>
sudo useradd --system --user-group --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin remlab-guard
id remlab-guard
```
Зачем: своя учётка без входа; общая с будущим сторожем k6 (`remlab-guard.service`, план azure-01 §3а). Ждём: `uid=… gid=…`, групп
кроме своей нет (не `sudo`, не `docker`). Откат: `sudo userdel remlab-guard`.

```bash
sudo install -d -o remlab-guard -g remlab-guard -m 700 /etc/remlab-guard /var/lib/remlab-guard
sudo install -d -o root -g root -m 755 /opt/remlab-guard
```
Зачем: папка ключа и токена, папка состояния (журнал `bot.log`, `bot-state.json`) — только `remlab-guard`; код — только root пишет.
Ждём: `stat -c '%U %a' /etc/remlab-guard /var/lib/remlab-guard /opt/remlab-guard` → `remlab-guard 700`, `remlab-guard 700`, `root 755`.
Откат: `sudo rmdir` пустых папок.

```bash
# без временных файлов (Codex r4-2 №5): из git прямо в sudo install; нет файла в коммите — стоп ДО установки (пустой не ставим)
for f in tools/azure/bot/klyuch_bot.py:/opt/remlab-guard/klyuch_bot.py tools/azure/bot/chto_zapushcheno.py:/opt/remlab-guard/chto_zapushcheno.py \
         tools/azure/storozh/remlab_guard.py:/opt/remlab-guard/remlab_guard.py \
         infra/azure-guard/remlab-guard-bot.service:/etc/systemd/system/remlab-guard-bot.service \
         infra/azure-guard/remlab-guard-klyuch.path:/etc/systemd/system/remlab-guard-klyuch.path \
         infra/azure-guard/remlab-guard-klyuch.service:/etc/systemd/system/remlab-guard-klyuch.service; do
  git -C ~/igor/remlab cat-file -e "$C:${f%%:*}" || { echo "нет ${f%%:*} в $C — стоп"; break; }
  git -C ~/igor/remlab show "$C:${f%%:*}" | sudo install -o root -g root -m 644 /dev/stdin "${f#*:}" || { echo "не поставил ${f#*:} — стоп"; break; }
  [ "$(git -C ~/igor/remlab show "$C:${f%%:*}" | sha256sum)" = "$(sudo cat "${f#*:}" | sha256sum)" ] && echo "ok ${f#*:}" || echo "НЕ СОВПАЛ ${f#*:}"
done
sudo systemctl daemon-reload
```
Зачем: код и юниты ровно из коммита (сверка sha256 — строка «ok» на каждый из 6 файлов), без временных файлов в `/tmp`; `remlab_guard.py` — права роли сторожа (бот берёт их оттуда, один источник со сторожем). Ждём: `systemd-analyze verify /etc/systemd/system/remlab-guard-*` без ошибок;
`systemd-analyze security remlab-guard-bot.service` — оценка ниже 2,0 («OK»). Откат: файлы в `~/remlab-logs/_k-ubore/` + daemon-reload.

```bash
KTL=<object ID входа remlab-controller>   # см. ❓ 2 ниже — не по имени из Graph
TEN=<Directory (tenant) ID>
sudo install -d -o root -g root -m 755 /etc/remlab-guard.d
printf '# id входа remlab-controller (Codex r3): только root пишет\nAZURE_TENANT_ID=%s\nKONTROLLER_OBJECT_ID=%s\n' "$TEN" "$KTL" \
  | sudo install -o root -g root -m 644 /dev/stdin /etc/remlab-guard.d/kontroller.conf   # без временного файла в /tmp (Codex r4 №9)
```
Зачем: условие на роли сторожа («снимать только Contributor у контроллера») ставится на этот id; бот берёт его ТОЛЬКО отсюда — по имени
в каталоге его мог бы подменить кто угодно (Codex r3 [критично]). Папка и файл — root, без записи для других: `remlab-guard` и `pakar`
их не поменяют; служба видит их только на чтение (`ProtectSystem=strict`). Не секрет — id и tenant. Ждём:
`stat -c '%U %a' /etc/remlab-guard.d /etc/remlab-guard.d/kontroller.conf` → `root 755`, `root 644`. Откат: `sudo mv` в `_k-ubore`.

```bash
sudo install -o remlab-guard -g remlab-guard -m 400 /home/pakar/.config/remlab-azure-bot/token /etc/remlab-guard/bot.token
```
Зачем: токен бота — к `remlab-guard`; содержимое не печатается. Ждём: `sudo stat -c '%U %a %s' /etc/remlab-guard/bot.token` →
`remlab-guard 400 47`. Откат: `sudo mv` файла в `_k-ubore`. Старый файл у `pakar` — см. ❓ ниже, до ответа не трогать.

```bash
cat /etc/remlab-guard/bot.token; cat /etc/remlab-guard/guard.env; ls /etc/remlab-guard
ls /var/lib/remlab-guard; cat /var/lib/remlab-guard/bot.log; cp /etc/remlab-guard/guard.env /tmp/x
sudo -u remlab-guard env GUARD_BOT_TOKEN=/etc/remlab-guard/bot.token GUARD_ENV=/etc/remlab-guard/guard.env \
  GUARD_STATE=/var/lib/remlab-guard python3 -I -B /opt/remlab-guard/klyuch_bot.py --proba
```
Зачем: проверка владельца (TG 4624) — под `pakar` всё закрыто, под `remlab-guard` бот видит своё. Ждём: шесть раз
`Permission denied`; проба — `проба: всё закрыто и на месте`, без сети (проба проверяет и `kontroller.conf`: root, без записи для других).
Откат: не нужен.

## Блок 2 — запуск (фаза 2, только после слова директора/владельца)
Перед запуском: токен никто другой не опрашивает (Telegram отдаёт сообщения одному получателю); сторож k6 умеет снимать роль
(`remlab_guard.py` не в `REZHIM=proba`) — иначе ключ сузится, а снять Contributor у контроллера будет некому (Codex r3, блокер k6).
```bash
sudo systemctl enable --now remlab-guard-klyuch.path remlab-guard-bot.service
systemctl is-active remlab-guard-bot.service remlab-guard-klyuch.path
sudo -u remlab-guard tail -3 /var/lib/remlab-guard/bot.log
```
Зачем: бот ставит меню («🟢 Что запущено», «🔑 Ключ Azure», /status) и ждёт владельца; новый ключ → path-юнит перезапускает сторожа.
Ждём: `active active`; в журнале строки без текста сообщений. Откат: `sudo systemctl disable --now remlab-guard-bot.service remlab-guard-klyuch.path`.

## ❓ директору (владельцу)
1. Старый токен лежал у `pakar` (`~/.config/remlab-azure-bot/token`, 600) — его могли читать сессии `pakar`. Полная гарантия «агенты не
читают» — только новый токен: владелец в @BotFather `/revoke` → новый токен кладёт на pakardev в `/etc/remlab-guard/bot.token` сам (один шаг)
или старый остаётся, а старый файл у `pakar` удаляем словом владельца (`sudo shred -u`). Советую: удалить старый файл сейчас, `/revoke` — когда
владельцу удобно.
2. Object ID `remlab-controller` для `kontroller.conf` — откуда (не по имени в Graph). Советую: k6 печатает поле `oid` из токена своего входа
   (код контроллера читает `azure.env` сам, ключ не печатается: только `oid` и `tid`); запасной — владелец в портале: **Microsoft Entra ID** →
   **Enterprise applications** → `remlab-controller` → **Object ID** (не Application ID).
