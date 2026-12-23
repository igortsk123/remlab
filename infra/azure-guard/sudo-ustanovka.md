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
# без временных файлов (Codex r4-2 №5): из git прямо в sudo install; любая ошибка — СТОП всей установки (exit 1 в подоболочке),
# daemon-reload — только если все 6 файлов поставлены и совпали (Codex r5)
( for f in tools/azure/bot/klyuch_bot.py:/opt/remlab-guard/klyuch_bot.py tools/azure/bot/chto_zapushcheno.py:/opt/remlab-guard/chto_zapushcheno.py \
         tools/azure/storozh/remlab_guard.py:/opt/remlab-guard/remlab_guard.py \
         infra/azure-guard/remlab-guard-bot.service:/etc/systemd/system/remlab-guard-bot.service \
         infra/azure-guard/remlab-guard-klyuch.path:/etc/systemd/system/remlab-guard-klyuch.path \
         infra/azure-guard/remlab-guard-klyuch.service:/etc/systemd/system/remlab-guard-klyuch.service; do
    git -C ~/igor/remlab cat-file -e "$C:${f%%:*}" || { echo "нет ${f%%:*} в $C — СТОП"; exit 1; }
    git -C ~/igor/remlab show "$C:${f%%:*}" | sudo install -o root -g root -m 644 /dev/stdin "${f#*:}" || { echo "не поставил ${f#*:} — СТОП"; exit 1; }
    [ "$(git -C ~/igor/remlab show "$C:${f%%:*}" | sha256sum)" = "$(sudo cat "${f#*:}" | sha256sum)" ] && echo "ok ${f#*:}" || { echo "НЕ СОВПАЛ ${f#*:} — СТОП"; exit 1; }
  done ) && sudo systemctl daemon-reload && echo "все 6 файлов на месте"
```
Зачем: код и юниты ровно из коммита (сверка sha256 — строка «ok» на каждый из 6 файлов), без временных файлов в `/tmp`; `remlab_guard.py` — права роли сторожа (бот берёт их оттуда, один источник со сторожем). Ждём: `systemd-analyze verify /etc/systemd/system/remlab-guard-*` без ошибок;
`systemd-analyze security remlab-guard-bot.service` — оценка ниже 2,0 («OK»). Откат: файлы в `~/remlab-logs/_k-ubore/` + daemon-reload.

```bash
KTL=<object ID входа remlab-controller>   # см. ❓ 2 ниже — не по имени из Graph
TEN=<Directory (tenant) ID>
APP=<Application (client) ID приложения remlab-guard>   # закрепляет, какое приложение бот сужает на месте (Codex r5)
sudo install -d -o root -g root -m 755 /etc/remlab-guard.d
printf '# id входа remlab-controller (Codex r3): только root пишет\nAZURE_TENANT_ID=%s\nKONTROLLER_OBJECT_ID=%s\nGUARD_CLIENT_ID=%s\n' "$TEN" "$KTL" "$APP" \
  | sudo install -o root -g root -m 644 /dev/stdin /etc/remlab-guard.d/kontroller.conf   # без временного файла в /tmp (Codex r4 №9)
```
Зачем: условие на роли сторожа («снимать только Contributor у контроллера») ставится на этот id; бот берёт его ТОЛЬКО отсюда — по имени
в каталоге его мог бы подменить кто угодно (Codex r3 [критично]); `GUARD_CLIENT_ID` — какое приложение бот вправе сузить на месте
(другое приложение с теми же ролями не сузит). Папка и файл — root, без записи для других: `remlab-guard` и `pakar`
их не поменяют; служба видит их только на чтение (`ProtectSystem=strict`). Не секрет — id и tenant. Ждём:
`stat -c '%U %a' /etc/remlab-guard.d /etc/remlab-guard.d/kontroller.conf` → `root 755`, `root 644`. Откат: `sudo mv` в `_k-ubore`.

**Токен — ротация без попадания в историю агента** (директор и агенты токен НЕ видят). Владелец в @BotFather: `/revoke` → бот
@RemLab_Azure_bot → получает НОВЫЙ токен. Дальше — владелец САМ, в своём терминале (не в сессии агента), по ssh на эту машину:
```bash
read -rs T && printf %s "$T" | sudo install -o remlab-guard -g remlab-guard -m 400 /dev/stdin /etc/remlab-guard/bot.token; unset T
```
Зачем: `read -s` не показывает ввод и не кладёт токен в аргументы команды и в историю; токен попадает сразу в файл `remlab-guard` 400. Старый
токен после `/revoke` мёртв; его файл у `pakar` убирает сам `pakar`: `shred -u /home/pakar/.config/remlab-azure-bot/token`. Ждём:
`sudo stat -c '%U %a %s' /etc/remlab-guard/bot.token` → `remlab-guard 400 46…47` (размер, не содержимое). Откат: `sudo mv` файла в `_k-ubore`.
Копировать старый токен (`install … /home/pakar/.config/…`) больше не нужно — он считается скомпрометированным (лежал у `pakar`).

```bash
git -C ~/igor/remlab show "$C:tools/azure/bot/proverka_dostupa.py" | python3 -I -; echo "код выхода: $?"
sudo -u remlab-guard env GUARD_BOT_TOKEN=/etc/remlab-guard/bot.token GUARD_ENV=/etc/remlab-guard/guard.env \
  GUARD_STATE=/var/lib/remlab-guard python3 -I -B /opt/remlab-guard/klyuch_bot.py --proba
```
Зачем: проверка владельца (TG 4624) — без чтения секретов (никаких `cat` токена и ключа, никаких копий в `/tmp`). Первая команда — скрипт из
коммита `proverka_dostupa.py` под учёткой, доступ которой проверяем, БЕЗ sudo: он только спрашивает систему «могу ли я прочитать» (os.access,
список папки) и разбирает `sudo -n -l`; содержимое файлов не открывается. Ждём: `закрыто: …` и код выхода 0 (`echo $?`); если `sudo` у учётки без
ограничений (`ALL`) — скрипт скажет «ДОСТУП НЕ ЗАКРЫТ» (см. блок 3). Вторая — проба бота под `remlab-guard`: `проба: всё закрыто и на месте`,
без сети (проверяет и `kontroller.conf`: root, без записи для других). Откат: не нужен.

## Блок 2 — запуск (фаза 2, только после слова директора/владельца)
Перед запуском: токен никто другой не опрашивает (Telegram отдаёт сообщения одному получателю); сторож k6 умеет снимать роль
(`remlab_guard.py` не в `REZHIM=proba`) — иначе ключ сузится, а снять Contributor у контроллера будет некому (Codex r3, блокер k6).
```bash
sudo systemctl enable --now remlab-guard-klyuch.path remlab-guard-bot.service
systemctl is-active remlab-guard-bot.service remlab-guard-klyuch.path
sudo -u remlab-guard tail -3 /var/lib/remlab-guard/bot.log
```
Зачем: бот ставит меню команд и по `/start` показывает кнопки («🔑 Вставить данные Azure», «📊 Состояние», «🟢 Что запущено»,
«⛔ Остановить всё», «ℹ️ Помощь»); новый ключ → path-юнит перезапускает сторожа. Ждём: `active active`; в журнале строки без текста
сообщений. Откат: `sudo systemctl disable --now remlab-guard-bot.service remlab-guard-klyuch.path`.
Дальше — тест владельца по `plan-testa-vladelcu.md` (папка задачи Z113), потом блок 3.

## Блок 3 — директор теряет доступ (после теста владельца, по его слову)
Цель владельца (TG 4741/4742): директор и агенты не читают токен и ключ сторожа. Файлы и так 400/600 у `remlab-guard`; остаётся одно —
**широкий `sudo` у учёток директора**: с `(ALL) ALL` любой файл читается через `sudo cat`, и никакие права файлов этого не закрывают
(запрет путей внутри `ALL` в sudoers обходится). Поэтому «закрыть» = убрать широкий sudo у учётки директора и оставить перечень.
1. Директор до: `python3 -I proverka_dostupa.py` (как в блоке 1) — покажет «ДОСТУП НЕ ЗАКРЫТ: sudo БЕЗ ОГРАНИЧЕНИЙ» — это ожидаемо.
2. Владелец (его слово) заменяет у учётки директора `ALL` на перечень: установка и откат по этому списку, `systemctl status|restart
   remlab-guard-bot.service remlab-guard-klyuch.path`, `journalctl -u remlab-guard-bot.service` (журнал бота без ключей, `skryt`).
   Без `cat`, `cp`, `tee`, `sh`, `bash`, `python*`, `env`, `su`, любых редакторов и `-u remlab-guard`. Файл sudoers правит владелец
   через `visudo -f` (не агент).
3. Проверка: под учёткой директора, БЕЗ sudo — `git -C ~/igor/remlab show "$C:tools/azure/bot/proverka_dostupa.py" | python3 -I -`
   → `закрыто: …`, код 0; `sudo -n -l` печатает только перечень. Скрипт ловит `ALL`, пути сторожа в командах, `-u remlab-guard` и
   читающие программы с любыми аргументами (`cat *`, `bash` и т. п.).
4. Так же проверяют `pakar` и учётки агентов (скрипт универсален). Остаточное: `root` и владелец виртуалки читают всё — это их машина.
Откат блока 3: владелец возвращает прежний sudoers (копия в `_k-ubore` до правки).

## ❓ директору (владельцу)
1. Старый токен лежал у `pakar` (`~/.config/remlab-azure-bot/token`, 600) — его могли читать сессии `pakar`. Полная гарантия «агенты не
читают» — только новый токен: владелец в @BotFather `/revoke` и кладёт новый в `/etc/remlab-guard/bot.token` сам (`read -rs`, см. блок 1) —
токен не проходит через сессию агента. Старый файл у `pakar` — `shred -u` самим `pakar` после `/revoke`. Советую: `/revoke` перед запуском бота.
2. Object ID `remlab-controller` для `kontroller.conf` — откуда (не по имени в Graph). Советую: k6 печатает поле `oid` из токена своего входа
   (код контроллера читает `azure.env` сам, ключ не печатается: только `oid` и `tid`); запасной — владелец в портале: **Microsoft Entra ID** →
   **Enterprise applications** → `remlab-controller` → **Object ID** (не Application ID).
