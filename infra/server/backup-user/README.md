# Z138 · пользователь `remlab-backup` на проде (ночная копия базы)

Зачем: `tools/ops/backup-pull.sh` на pakardev ходит на прод как `remlab-backup@…:22222` и читает дампы `rsync`-ом. Пользователя на сервере не было → копия базы вне сервера не обновлялась с 22.12.
Слово владельца: ❓385 «да, заведи» (TG 5707, 26.12). Запускает **директор от root на проде**; из репо скрипт сам не выполняется.

| что | как |
|---|---|
| проверка без изменений | `ustanovit.sh proverit --klyuch <файл.pub>` — печатает, что сделает; код 1 и «НЕЛЬЗЯ: …», если что-то не так |
| установка | `ustanovit.sh vypolnit --klyuch <файл.pub>` — повтор безопасен |
| откат | `ustanovit.sh otkat` — права дампов по снимку, пользователь и группа удаляются, состояние откладывается рядом |
| ключ | публичный `~/.ssh/remlab-backup-pull.pub` с pakardev (одна строка; приватный не нужен и не принимается) |

Ставится: группа `remlab-backups`; `/opt/remlab/backups` — эта группа, `g+rx` и setgid, `db-*` — `g+r`; пользователь `remlab-backup` (системный, пароль `*`, оболочка `/bin/sh` — только чтобы sshd
запустил `command=`; с `nologin` rrsync не запустится); `authorized_keys` — одна строка `restrict,command="rrsync -ro /opt/remlab/backups" <ключ> remlab-backup-pull`.
**Имя `remlab-backup`, не `backup`:** в Debian уже есть системный `backup` (uid 34, `/var/backups`) — его не трогаем никогда (`proverit` на проде 26.12 это поймал). Любое уже существующее имя из системного диапазона (uid < 1000), заведённое не этим скриптом, — «НЕЛЬЗЯ».
Не трогает: Caddy, docker, службы, настройки sshd, чужие ключи. Если в sshd задан `AllowUsers` без `remlab-backup` — `proverit` предупредит (добавить вручную).

После установки: на pakardev `tools/ops/backup-pull.sh` вручную (в `~/remlab-backups/pull.log` — «скачан» или «сверен»), затем `gzip -t` на дампе.
Тест: `tools/ops/tests/test_backup_user_ustanovit.py` (подмена системных команд, песочница); CI — шаг `shellcheck` в job ops.
