# Ворота выкладки на прод (Z101 Г2) — код и черновики служб, НЕ УСТАНОВЛЕНО

Правило владельца (TG 3880): сайт сначала на тест, на прод — только кнопкой владельца «сейчас» или «ночью 02:00 МСК».
План — `~/remlab-logs/T-20261221-test-sreda/plan-FINAL-1221.md`, раздел Г.

## Кто что делает

| Часть | Где | Пользователь | Может | Не может |
|---|---|---|---|---|
| `vorota_bot.py` — бот @remlabpush_bot | Hetzner | `remlab-vorota` | Telegram, ключ ворот (подпись решений), своё состояние | Docker, sudo, прод |
| `vorota_exec.py` — исполнитель | Hetzner | `remlab-vorota-exec` | Docker, `deploy-remote.sh` под `/opt/remlab/.deploy.lock` | подписать решение (ключа нет), Telegram |
| `vorota_storozh.py` — сторож и окна (Г2/Г3) | Hetzner | `remlab-vorota-exec` | раз в минуту под тем же замком: образ app = действующему, возврат одобренного; объявить окно, команда остановки — только в окне | возвращать провалившуюся версию; молчать о недоступности вне окна |
| `tools/ops/zhivoy_prinyat.py` — приёмщик /try | pakardev | `remlab-zhivoy` | указатель ZHIVOY через `zhivoy_set --zapis` | выбрать снимок (только из подписанного решения), откат дальше предшественника |

Цепочка: стенд пишет «тест зелёный» (`infra/test-env/zelenyj.py`, ключ стенда) → бот показывает владельцу,
что уйдёт → «Да» → решение с подписью ключа ворот → исполнитель (сайт) / приёмщик (/try) проверяют подписи сами и выкладывают.
Бот выкладывать не умеет, исполнитель не умеет решать.

## Состояние (`/var/lib/remlab-vorota`, владелец remlab-vorota, группа remlab-vorota, 0750)

- `vhod/zelenyj/<digest>.json(.sig)`: записи «тест зелёный» сайта со стенда. `vhod/try/<sha снимка>.json(.sig)`: записи /try.
- `predlozheniya/`, `ispolzovano/`: показанные и погашенные кнопки. `offset`, `zhurnal.log`.
- `resheniya/sajt/<nonce>.json(.sig)`: решения для исполнителя (пространство `remlab-vyklad`).
- `resheniya/zhivoy/`, `resheniya/zhivoy-noch/`: решения /try для приёмщика (пространство `remlab-zhivoy`, вид Г5).
- `uvedomleniya/` (группа пишет: 0770): уведомления исполнителя и приёмщика, бот шлёт их владельцу.
- `vypuski/` (группа пишет: 0770): `sajt.json` (действующий релиз, пишет исполнитель), `*-soglasie.json` (пишет бот).
- Свои файлы исполнителя — `/var/lib/remlab-vorota-exec` (0700): `nonce.log`, `provalennye.txt`, `dejstvuyushchij.json`, `noch/`,
  `storozh.json` (беда, о которой сказано, и была ли попытка возврата), `okna.json` (объявленные окна выключения прода).

## Лист установки для владельца (sudo; здесь не выполнялся)

1. Пользователи `remlab-vorota` и `remlab-vorota-exec` (без входа). exec — в группах `docker` и `remlab-vorota`.
2. Код — копия ветки в `/opt/remlab-vorota` (root:root 0755): `infra/vorota/`, `infra/test-env/zelenyj.py`.
3. Ключ ворот: `ssh-keygen -t ed25519 -N '' -f /etc/remlab-vorota/vorota_ed25519` (remlab-vorota, 0600). Открытый ключ —
   в `/etc/remlab-vorota/vorota_allowed_signers` (`remlab-vorota namespaces="remlab-vyklad" …`, 0644, для исполнителя)
   и на pakardev в `/etc/remlab-zhivoy/allowed_signers` (`remlab-vorota namespaces="remlab-zhivoy" …`).
4. Токен бота — в `/etc/remlab-vorota/bot-token` (remlab-vorota, 0400). Его кладёт владелец сам, никто не читает и не печатает.
   Сейчас он лежит на common в `~/.config/remlab-push-bot/token`; переносит его владелец.
5. Конфиги `/etc/remlab-vorota/bot.json`, `exec.json` (root, 0644). Поля описаны в `konfig_chitat` каждого файла.
   В `obrazy` указать репозиторий образа приложения.
6. Первая запись действующего релиза: `/var/lib/remlab-vorota-exec/dejstvuyushchij.json`, в ней sha, digest и image того, что
   сейчас на проде. Без неё первый провал откатить не на что: только ❗ владельцу.
7. Службы — из `systemd/` в `/etc/systemd/system/`, затем `daemon-reload` и `enable --now` для бота и таймеров.
   Сторож — `remlab-vorota-storozh.timer`; включать после первой записи действующего релиза (п. 6) и только при коде 0 у `vorota_storozh.py proba` (что сделал бы сторож сейчас — без выкладки и сообщений).
   Проверка без действий: `vorota_bot.py proba`, `vorota_exec.py proba`, `zhivoy_prinyat.py --proba`.
8. pakardev: пользователь `remlab-zhivoy`, копия кода в `/opt/remlab-zhivoy`, `/etc/remlab-zhivoy/{allowed_signers,chat_id,prinyat.json}`,
   защищённая история (владелец remlab-zhivoy, 0644), таймер `remlab-zhivoy-prinyat`.

## Чего здесь ещё нет (отдельные шаги плана)

- Доставка между машинами: записи стенда → `vhod/` ворот, решения /try → pakardev, уведомления приёмщика → ворота.
  Rsync через ограниченных пользователей (после Б3). В конфиге приёмщика есть место под команду `zabrat`.
- Полный манифест выпуска (app, draft, mesh-receiver, worker, db/init, compose, Caddyfile, static). Сейчас решение закрепляет
  образ приложения и хеш db/init. Если db/init на сервере не совпадает, исполнитель откажет.
- Окна (Г3): `vorota_storozh.py okno obyavit --nachalo "ГГГГ-ММ-ДД ЧЧ:ММ" (МСК) --minut N --zachem … --ne-rabotaet … --otkat …`
  (за 24 ч, аварийное — `--avariya причина`; не поверх 02:00 МСК, 03:30, update_geodat 04:00, backup-pull 04:15 Лондон, acme.sh 04:48,
  вс 04:30); остановка/перезапуск прода для настройки — `vorota_storozh.py okno idti -- <команда>`: без действующего окна отказ (код 3);
  берёт замок выкладки (ждёт ≤ 5 мин, иначе отказ «идёт выкладка»), окно кончилось раньше команды — она остановлена, код 4.
  Внутри `idti` не запускать `deploy-remote.sh`: он ждёт тот же замок. Сейчас это дисциплина:
  у директора root, пока нет Б3.
- Проверка `/try`, которая пишет записи «тест /try зелёный», — `infra/test-env/try_zelenyj.py`
  (ветка z101-try-zelenyj; доставка её записей в `vhod/try/` — вместе с записями сайта).
- Кнопки `/vylozhit_seychas` и `/vylozhit_nochyu` в ботах проекта (`tg-patch-limit` на pakardev, вне репозитория).
