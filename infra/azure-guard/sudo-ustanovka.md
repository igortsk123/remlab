# Z113 · установка бота @RemLab_Azure_bot под `remlab-guard` — sudo директору (по слову владельца), рабочий 7, 22.12

Цель (владелец TG 4624): бот и сторож — под системным пользователем `remlab-guard`, не `pakar`. Токен бота и узкий ключ —
`remlab-guard`, 400/600, папка 700: `pakar`, агенты и контроллер их не читают. Код — `/opt/remlab-guard/` (root, только чтение).
Служба — `NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, писать только в свою папку. Журнал — без ключей.
Ни одного вызова Azure этот список не делает.
**Порядок — по слову владельца 23.12 (TG 4920), подробно — лист `list-ustanovki-v2-poryadok-vladelca.md`:** 1) блок 1 — раскладка кода БЕЗ
токена и БЕЗ ключа Azure; 2) токен (копия прежнего) и запуск бота, владелец САМ вписывает в бота секрет `remlab-guard` и жмёт кнопки;
3) только по его слову блок 3 — директор теряет доступ, проверка скриптом даёт код 0; 4) после блока 3 токен бота ОБЯЗАТЕЛЬНО меняют
(директор знал прежний), а владелец подменяет ключ своим. Прежний порядок (Codex r6) «1 → 3 → 2» — самый строгий, он оставлен в блоках
ниже: при нём директор не видит ни токена, ни ключа вообще; шаги 2 и 4 нужны только пока владелец хочет проверить бота до закрытия доступа.
`C` — SHA коммита бота в main (директор подставляет при пуше).

## Блок 1 — установка (без запуска и БЕЗ токена)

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
# через временный файл в своей папке (24.12: установка из трубы на pakardev не работает — «No such file or directory»);
# любая ошибка — СТОП всей установки (exit 1 в подоболочке),
# daemon-reload — только если все 12 файлов поставлены и совпали (Codex r5)
TMP=$(mktemp -d ~/remlab-scratch/ustanovka-XXXXXX) && ( set -o pipefail; for f in tools/azure/bot/klyuch_bot.py:/opt/remlab-guard/klyuch_bot.py tools/azure/bot/chto_zapushcheno.py:/opt/remlab-guard/chto_zapushcheno.py tools/azure/bot/servisy_ekran.py:/opt/remlab-guard/servisy_ekran.py tools/azure/bot/trevogi_ekran.py:/opt/remlab-guard/trevogi_ekran.py \
         tools/azure/kontroller/porogi.py:/opt/remlab-guard/porogi.py tools/azure/storozh/remlab_guard.py:/opt/remlab-guard/remlab_guard.py tools/azure/storozh/azure_storozh.py:/opt/remlab-guard/azure_storozh.py \
         infra/azure-guard/remlab-guard-bot.service:/etc/systemd/system/remlab-guard-bot.service \
         infra/azure-guard/remlab-guard-klyuch.path:/etc/systemd/system/remlab-guard-klyuch.path \
         infra/azure-guard/remlab-guard-klyuch.service:/etc/systemd/system/remlab-guard-klyuch.service \
         infra/azure-guard/remlab-guard.service:/etc/systemd/system/remlab-guard.service infra/azure-guard/remlab-guard.timer:/etc/systemd/system/remlab-guard.timer; do
    git -C ~/igor/remlab cat-file -e "$C:${f%%:*}" || { echo "нет ${f%%:*} в $C — СТОП"; exit 1; }
    git -C ~/igor/remlab show "$C:${f%%:*}" > "$TMP/f" && sudo install -o root -g root -m 644 "$TMP/f" "${f#*:}" || { echo "не поставил ${f#*:} — СТОП"; exit 1; }
    [ "$(git -C ~/igor/remlab show "$C:${f%%:*}" | sha256sum)" = "$(sudo cat "${f#*:}" | sha256sum)" ] && echo "ok ${f#*:}" || { echo "НЕ СОВПАЛ ${f#*:} — СТОП"; exit 1; }
  done ) && sudo systemctl daemon-reload && echo "все 12 файлов на месте"
```
Зачем: код и юниты ровно из коммита (сверка sha256 — строка «ok» на каждый из 12 файлов); временный файл — в `~/remlab-scratch`, не в `/tmp` (после шага папку `$TMP` уберите: `mv "$TMP" ~/remlab-logs/_k-ubore/`); `remlab_guard.py` — права роли сторожа (бот берёт их оттуда, один источник со сторожем); `azure_storozh.py` — чтение и действия в Azure, лежит рядом и в пробе не загружается (сети и ключа в пробе нет; боевой режим — отдельным шагом по слову владельца, drop-in `remlab-guard.service.d/chtenie.conf`). Ждём: `systemd-analyze verify /etc/systemd/system/remlab-guard-*` без ошибок;
`systemd-analyze security remlab-guard-bot.service` — оценка ниже 2,0 («OK»). Откат: файлы в `~/remlab-logs/_k-ubore/` + daemon-reload.

```bash
KTL=<object ID входа remlab-controller>   # см. ❓ 2 ниже — не по имени из Graph
TEN=<Directory (tenant) ID>
APP=<Application (client) ID приложения remlab-guard>   # закрепляет, какое приложение бот сужает на месте (Codex r5)
sudo install -d -o root -g root -m 755 /etc/remlab-guard.d
TMP=$(mktemp -d ~/remlab-scratch/ustanovka-XXXXXX)
printf '# id входа remlab-controller (Codex r3): только root пишет\nAZURE_TENANT_ID=%s\nKONTROLLER_OBJECT_ID=%s\nGUARD_CLIENT_ID=%s\n' "$TEN" "$KTL" "$APP" > "$TMP/k.conf" \
  && sudo install -o root -g root -m 644 "$TMP/k.conf" /etc/remlab-guard.d/kontroller.conf   # временный файл — в своей папке (не из трубы: так на pakardev не работает)
```
Зачем: условие на роли сторожа («снимать только Contributor у контроллера») ставится на этот id; бот берёт его ТОЛЬКО отсюда — по имени
в каталоге его мог бы подменить кто угодно (Codex r3 [критично]); `GUARD_CLIENT_ID` (ОБЯЗАТЕЛЕН: без строки бот не принимает ключ) — какое приложение бот вправе принимать и сузить
(другое приложение с теми же ролями не сузит). Папка и файл — root, без записи для других: `remlab-guard` и `pakar`
их не поменяют; служба видит их только на чтение (`ProtectSystem=strict`). Не секрет — id и tenant. Ждём:
`stat -c '%U %a' /etc/remlab-guard.d /etc/remlab-guard.d/kontroller.conf` → `root 755`, `root 644`. Откат: `sudo mv` в `_k-ubore`.

**Пороги и пробный сторож (круг 9) — тоже ДО блока 3, потом у директора `install` и `enable` нет.** Сторож без файла порогов не стартует, поэтому порядок такой: пороги → проверка юнитов → один тик → таймер. Каждый следующий шаг идёт только после «ok» предыдущего (`&&`):
```bash
sudo install -d -o remlab-guard -g remlab-guard -m 755 /etc/remlab-guard-porogi \
  && TMP=$(mktemp -d ~/remlab-scratch/ustanovka-XXXXXX) && S=$(git -C ~/igor/remlab show "$C:tools/azure/kontroller/porogi.py") && [ -n "$S" ] && python3 -I -c 'import json,sys,types; m=types.ModuleType("p"); exec(sys.argv[1], m.__dict__); print(json.dumps(m.zagruzit(), ensure_ascii=False, sort_keys=True))' "$S" > "$TMP/porogi.json" \
  && sudo install -o remlab-guard -g remlab-guard -m 644 "$TMP/porogi.json" /etc/remlab-guard-porogi/porogi.json \
  && sudo ln -sfn /etc/remlab-guard-porogi/porogi.json /etc/remlab-guard.d/porogi.json \
  && systemd-analyze verify /etc/systemd/system/remlab-guard.service /etc/systemd/system/remlab-guard.timer \
  && sudo systemctl start remlab-guard.service && ls -l /run/remlab-guard/heartbeat \
  && sudo systemctl enable --now remlab-guard.timer && echo "сторож (проба) запущен"
```
Зачем: файл порогов один на сторож и контроллер (их отпечаток должен совпасть); лежит в папке бота `/etc/remlab-guard-porogi` (755, файл 644, хозяин `remlab-guard`): менять пороги может только владелец кнопкой «✅ Подтвердить» в боте (TG 4440), директор и контроллер файл только читают; старый путь `/etc/remlab-guard.d/porogi.json` — ссылка на него, юниты и контроллер не меняются; проверка юнитов и один пробный тик — до включения таймера; таймер включается только если все шаги прошли.
Ждём: `сторож (проба) запущен`; `/run/remlab-guard/heartbeat` с правами `-rw-r--r--`; через 2–3 минуты время файла обновляется. Пульс покажет `azure_ok=false` (снимка Azure нет — сторож пока в пробе; контроллер при этом отказывает в новых заявках, так и надо). Откат: `sudo systemctl disable --now remlab-guard.timer`, затем файл порогов `sudo mv` в `_k-ubore`. Подробности и проверки — `~/remlab-logs/T-20261222-azure/list-ustanovki-remlab-guard.md`.

**Ключ `sutki_gpu` (Z151, предел видеокарт за сутки, 30 долл.) НЕОБЯЗАТЕЛЕН:** живой файл порогов без него годен — контроллер, сторож и бот берут 30 по умолчанию; файл при выкладке перекладывать НЕ нужно, код выкладывается в любом порядке. Ключ появится в файле, когда владелец поменяет «Видеокарты за сутки» кнопкой бота. Вручную ключ раньше выкладки нового кода в файл не вносить: старые бот и сторож в /opt файл с ним не примут («лишние ключи»). (приёмка a16 31.12)

**Пороги правятся ТОЛЬКО в /etc/remlab-guard-porogi/porogi.json или ботом (кнопка «✅ Подтвердить»); `sed -i` по ссылке `/etc/remlab-guard.d/porogi.json` ломает её (Z181, 28.12).**
`sed -i` (и любая правка «заменой файла») превращает ссылку в обычный файл: бот пишет в одну копию, сторож, контроллер, ворота GPT и сводка читают другую
(28.12 15:26 так и вышло: «из 30» при 100, cpu 600 против 800). Правка вручную — `sudo` на файл в `/etc/remlab-guard-porogi/` (не на ссылку), потом `ls -l /etc/remlab-guard.d/porogi.json`
должен показать `->`. Сторож (`remlab_guard.py`, `ssylka_porogov_stroki`) сам проверяет это каждый проход и шлёт владельцу ❗ (К3) раз в 6 часов, пока ссылка не цела.
Вернуть ссылку: сверить содержимое двух файлов, нужное положить в `/etc/remlab-guard-porogi/porogi.json`, затем `sudo ln -sfn /etc/remlab-guard-porogi/porogi.json /etc/remlab-guard.d/porogi.json`.

## Блок Z172 — данные для «Что запущено» и «Статистика» (до блока 3, либо тем, у кого ещё есть sudo; рабочий 7, 28.12)
Зачем: у бота `ProtectHome=yes`, а дом `pakar` закрыт для `remlab-guard` (750) — файлы `~/.local/state/remlab-stupen/den_servis.json` (расход по дням для «Статистики» и прогноза)
и `~/remlab-logs/T-20261222-azure/rashod-azure.tsv` (GPT за сегодня) бот не видит. Решение без ослабления защиты: папка-«почтовый ящик» `/var/lib/remlab-dannye`
(хозяин `pakar`, 755) и служба `pakar`, раз в минуту кладущая туда копии: `den_servis.json` как есть и журнал GPT только первых 7 колонок (без текста вопросов и ответов). Бот читает их через `REMLAB_STUPEN_DIR`
и `GUARD_ZHURNAL_RASHODA` из юнита. Кэш «последнего удачного чтения» бот пишет сам в `/var/lib/remlab-guard/zapushcheno-kesh.json` (`GUARD_STATE`, уже в `ReadWritePaths`, хозяин `remlab-guard`, 0600) — отдельных прав не нужно.
Ни одного вызова Azure этот блок не делает. `C` — SHA коммита в main.

```bash
sudo install -d -o pakar -g pakar -m 755 /var/lib/remlab-dannye
mkdir -p ~/.config/systemd/user && ( set -e; for f in remlab-dannye-bota.service remlab-dannye-bota.timer; do git -C ~/igor/remlab show "$C:infra/azure-guard/$f" > ~/.config/systemd/user/$f; done ) && echo "юниты скопированы"
systemctl --user daemon-reload && systemctl --user enable --now remlab-dannye-bota.timer && systemctl --user start remlab-dannye-bota.service && ls -l /var/lib/remlab-dannye
```
Ждём: два файла `den_servis.json` и `rashod-azure.tsv`, права `-rw-r--r--`, хозяин `pakar`; `systemctl --user list-timers remlab-dannye-bota.timer` — следующий запуск через ≤1 мин.
Откат: `systemctl --user disable --now remlab-dannye-bota.timer`, файлы юнитов в `~/remlab-logs/_k-ubore/`, `sudo rmdir /var/lib/remlab-dannye` после очистки.

```bash
# новый код бота + юнит (из этого же коммита), с той же сверкой sha256, что в блоке 1; daemon-reload и перезапуск — только если всё совпало
TMP=$(mktemp -d ~/remlab-scratch/ustanovka-XXXXXX) && ( set -o pipefail; for f in tools/azure/bot/klyuch_bot.py:/opt/remlab-guard/klyuch_bot.py tools/azure/bot/chto_zapushcheno.py:/opt/remlab-guard/chto_zapushcheno.py \
         infra/azure-guard/remlab-guard-bot.service:/etc/systemd/system/remlab-guard-bot.service; do
    git -C ~/igor/remlab cat-file -e "$C:${f%%:*}" || { echo "нет ${f%%:*} в $C — ОСТАНОВКА"; exit 1; }
    git -C ~/igor/remlab show "$C:${f%%:*}" > "$TMP/f" && sudo install -o root -g root -m 644 "$TMP/f" "${f#*:}" || { echo "не поставил ${f#*:} — ОСТАНОВКА"; exit 1; }
    [ "$(git -C ~/igor/remlab show "$C:${f%%:*}" | sha256sum)" = "$(sudo cat "${f#*:}" | sha256sum)" ] && echo "ok ${f#*:}" || { echo "НЕ СОВПАЛ ${f#*:} — ОСТАНОВКА"; exit 1; }
  done ) && sudo systemctl daemon-reload && sudo systemctl restart remlab-guard-bot.service && echo "бот перезапущен"
```
Проверка (бот увидит данные — под `remlab-guard`, не под `pakar`): `sudo -u remlab-guard head -c 60 /var/lib/remlab-dannye/den_servis.json; echo` — начало JSON (`{"2026-12-…`);
`sudo systemctl show remlab-guard-bot.service -p Environment --value | tr ' ' '\n' | grep -c 'dannye'` → 2; в боте «📊 Статистика» показывает недели и порог по дням (не «Статистики пока нет»);
«Что запущено» → «🔄 Обновить» — строка прогноза; `sudo ls -l /var/lib/remlab-guard/zapushcheno-kesh.json` появляется после первого удачного чтения, права `-rw-------`, хозяин `remlab-guard`.
Откат: прежние файлы из `~/remlab-logs/_k-ubore/` + `sudo systemctl daemon-reload && sudo systemctl restart remlab-guard-bot.service`; без этих двух строк в юните экран «Что запущено» продолжит работать, «Статистика» скажет, что данных нет.

## Блок Z182 — «📊 Статистика» из часового снимка + новое меню бота (рабочий c3, 28.12; ставит директор, sudo; после Z172, до блока 3 или тем, у кого ещё есть sudo)
Зачем: владелец (тема №6, 28.12) просит экран «какие сервисы работают, сколько сегодня / вчера / за 7 дней, расчёт, обновление раз в час, по состоянию на …».
Чтобы не ловить 429 от Azure, читает Azure ОДНА служба раз в час (два запроса: список ресурсов + счёт по сервисам), результат — файл `/var/lib/remlab-guard/raskhod-snimok.json`;
бот при нажатии кнопок в Azure не ходит, только читает файл (папка `/var/lib/remlab-guard` бота уже в `ReadWritePaths`, юнит бота менять НЕ нужно).
Платного нет, права Azure прежние (ключ сторожа, только чтение). `C` — SHA коммита в main (после приёмки). Нужен блок Z172 (копия журнала GPT в `/var/lib/remlab-dannye`).

```bash
# код (5 файлов; nagruzka_mashin.py — Z182-n4, без него снимок не стартует) + юниты службы и таймера; сверка sha256 как в блоке Z172; daemon-reload и перезапуск — только если всё совпало
TMP=$(mktemp -d ~/remlab-scratch/ustanovka-XXXXXX) && ( set -o pipefail; for f in tools/azure/bot/klyuch_bot.py:/opt/remlab-guard/klyuch_bot.py tools/azure/bot/chto_zapushcheno.py:/opt/remlab-guard/chto_zapushcheno.py \
         tools/azure/bot/snimok_raskhoda.py:/opt/remlab-guard/snimok_raskhoda.py tools/azure/bot/statistika_ekran.py:/opt/remlab-guard/statistika_ekran.py \
         tools/azure/bot/nagruzka_mashin.py:/opt/remlab-guard/nagruzka_mashin.py \
         infra/azure-guard/remlab-snimok-raskhoda.service:/etc/systemd/system/remlab-snimok-raskhoda.service infra/azure-guard/remlab-snimok-raskhoda.timer:/etc/systemd/system/remlab-snimok-raskhoda.timer; do
    git -C ~/igor/remlab cat-file -e "$C:${f%%:*}" || { echo "нет ${f%%:*} в $C — ОСТАНОВКА"; exit 1; }
    git -C ~/igor/remlab show "$C:${f%%:*}" > "$TMP/f" && sudo install -o root -g root -m 644 "$TMP/f" "${f#*:}" || { echo "не поставил ${f#*:} — ОСТАНОВКА"; exit 1; }
    [ "$(git -C ~/igor/remlab show "$C:${f%%:*}" | sha256sum)" = "$(sudo cat "${f#*:}" | sha256sum)" ] && echo "ok ${f#*:}" || { echo "НЕ СОВПАЛ ${f#*:} — ОСТАНОВКА"; exit 1; }
  done ) && sudo systemctl daemon-reload && sudo systemctl start remlab-snimok-raskhoda.service && sudo systemctl enable --now remlab-snimok-raskhoda.timer && sudo systemctl restart remlab-guard-bot.service && echo "снимок и бот запущены"
```
Проверка:
`sudo journalctl -u remlab-snimok-raskhoda.service -n 3 --no-pager` — строка `snimok: sobrano=… popytka=… zaprosov=2 r429=0 oshibka=-` (запросов к Azure за обход — 2, 429 — 0);
`sudo ls -l /var/lib/remlab-guard/raskhod-snimok.json` — `-rw-------`, хозяин `remlab-guard`; `systemctl list-timers remlab-snimok-raskhoda.timer` — следующий запуск в :02 ближайшего часа;
в боте «/start» → три кнопки «📊 Статистика / 💰 Пороги денег / ⛔ Остановить сервис» и «⋯ Ещё»; «📊 Статистика» → «по состоянию на ЧЧ:ММ (Лондон)», сервисы с «сегодня · вчера · 7 дней».
Z182-n4: в обходе добавляется по ОДНОМУ чтению метрик на каждую работающую машину (`zaprosov=3` вместо 2 при одной машине; в экране — блок «⚙️ Машины по нагрузке» и строка «N из 7 ≥ 1 долл. за вчера»); права те же (чтение метрик у ключа сторожа есть; живьём не проверено — если метрик нет, на экране «метрик нет», остальное не страдает).
Нет файла — экран честно пишет «данных ещё нет» (не ноль). Ошибка Azure в обходе — на экране прежние данные и причина, не молчание.
Откат: `sudo systemctl disable --now remlab-snimok-raskhoda.timer`, прежний код из `~/remlab-logs/_k-ubore/` + `sudo systemctl restart remlab-guard-bot.service`; без снимка «Статистика» скажет, что данных нет.

## Блок Z182-n3 — боевая остановка сервисов по кнопке «⛔ Остановить сервис» (рабочий c3, 28.12; ставит директор, sudo; слово владельца ❓472 «да»; после блока Z182)
Зачем: владелец сказал «да» боевому режиму: остановка в боте должна ВЫКЛЮЧАТЬ, а не только закрывать новые заказы. Файл режима `/etc/remlab-guard.d/rezhim` остаётся `chitat` (его владелец/директор не трогает) —
вместо этого новый флаг `boevoj_ostanovka` в файле порогов включает «узкий боевой» режим: сторож останавливает ТОЛЬКО выключенное кнопкой (сервисы плана №4–12 и CPU-машину; освободить, не удалять).
Видеокарты, GPT, лестницу тревог и роль контроллера этот флаг НЕ трогает. Не гасит никогда: ресурс с меткой `remlab-zashchita` (поставить на прод-сайт, если он в этой группе) и CPU-машину во время прогона без кнопки «Всё равно остановить»; Salad — не Azure.
Откат: флаг `false` в боте (кнопка «↩️ Выключить боевую остановку») или удалить ключ из файла порогов. Каждая остановка — строка в `/var/log/remlab-guard/ostanovki.log`, сообщение владельцу и строка в ХОД директору.
Порядок важен: СНАЧАЛА код (старый `porogi.py` считает неизвестный ключ ошибкой файла), ПОТОМ флаг. `C` — SHA в main после приёмки.

```bash
# 1) код сторожа и бота (4 файла) — сверка sha256 как в блоке Z172; перезапуск бота; сторож подхватит на ближайшем тике (раз в минуту)
TMP=$(mktemp -d ~/remlab-scratch/ustanovka-XXXXXX) && ( set -o pipefail; for f in tools/azure/kontroller/porogi.py:/opt/remlab-guard/porogi.py tools/azure/storozh/remlab_guard.py:/opt/remlab-guard/remlab_guard.py \
         tools/azure/storozh/azure_storozh.py:/opt/remlab-guard/azure_storozh.py tools/azure/bot/klyuch_bot.py:/opt/remlab-guard/klyuch_bot.py; do
    git -C ~/igor/remlab cat-file -e "$C:${f%%:*}" || { echo "нет ${f%%:*} в $C — ОСТАНОВКА"; exit 1; }
    git -C ~/igor/remlab show "$C:${f%%:*}" > "$TMP/f" && sudo install -o root -g root -m 644 "$TMP/f" "${f#*:}" || { echo "не поставил ${f#*:} — ОСТАНОВКА"; exit 1; }
    [ "$(git -C ~/igor/remlab show "$C:${f%%:*}" | sha256sum)" = "$(sudo cat "${f#*:}" | sha256sum)" ] && echo "ok ${f#*:}" || { echo "НЕ СОВПАЛ ${f#*:} — ОСТАНОВКА"; exit 1; }
  done ) && sudo systemctl restart remlab-guard-bot.service && echo "код поставлен; флаг ещё НЕ включён"
```
```bash
# 2) мост «остановка → ХОД» (под учёткой pakar, БЕЗ sudo; читает только журнал остановок и дописывает строку в ХОД)
cp ~/remlab-wt/c3-z182-run/infra/azure-guard/remlab-ostanovki-v-hod.service ~/remlab-wt/c3-z182-run/infra/azure-guard/remlab-ostanovki-v-hod.timer ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now remlab-ostanovki-v-hod.timer
```
Проверка кода: `sudo -u remlab-guard python3 -I -B -c "import sys; sys.path.insert(0,'/opt/remlab-guard'); import porogi as P; print(P.BOEVOJ_OSTANOVKA, P.CPU_VO_PROGON)"` → `boevoj_ostanovka cpu_vo_progon`;
пульс сторожа `cat /run/remlab-guard/heartbeat` → поле `"ostanovki": "net"` (флага нет). Бот: «⛔ Остановить сервис» → внизу «🛡 Включить боевую остановку».
**Включение — только со слова директора (проба на одном недорогом сервисе):** владелец в боте нажимает «🛡 Включить боевую остановку» → «✅ Подтвердить» (вступает сразу); в пульсе станет `"ostanovki": "boevye"`.
Проба: остановить в боте ОДИН недорогой сервис из тех, что сторож умеет выключать (База Postgres, Функции, Blob Hot/Cool; Key Vault, реестр образов, очередь — только ❗, не годятся для пробы) → сообщение «⛔ Остановка по вашей кнопке …», строка в `ostanovki.log` и в ХОД;
вернуть: «▶️ сервис» (вступит через 15 минут) и, если нужно, поднять ресурс вручную — сторож ресурсы НЕ запускает. CPU-машина после остановки включается вручную (Azure → remlab-cpu1 → Start); «▶️ Обычные машины» только снова разрешает заказы.
Откат: «↩️ Выключить боевую остановку» в боте (сразу) → сторож снова только читает; `systemctl --user disable --now remlab-ostanovki-v-hod.timer`; прежний код из `~/remlab-logs/_k-ubore/`.

## Блок 3 — директор теряет доступ (сразу после блока 1, ДО токена и ключа Azure; слово владельца)
Цель владельца (TG 4741/4742): директор и агенты не читают токен и ключ сторожа. Файлы и так 400/600 у `remlab-guard`; остаётся одно —
**широкий `sudo` у учёток директора**: с `(ALL) ALL` любой файл читается через `sudo cat`, и никакие права файлов этого не закрывают
(запрет путей внутри `ALL` в sudoers обходится). Поэтому «закрыть» = убрать широкий sudo у учётки директора и оставить короткий перечень.
1. Директор до — под своей учёткой, БЕЗ sudo (покажет «ДОСТУП НЕ ЗАКРЫТ: sudo БЕЗ ОГРАНИЧЕНИЙ», код 1: это ожидаемо):
```bash
S=$(git -C ~/igor/remlab show "$C:tools/azure/bot/proverka_dostupa.py") && [ -n "$S" ] && python3 -I -c "$S"; echo "код: $?"
```
   Код принимается ТОЛЬКО вместе с одной из строк скрипта («закрыто…» / «ДОСТУП НЕ ЗАКРЫТ» / «ПРОВЕРКА НЕ ЗАВЕРШЕНА»): если строки нет, `git show`
   не сработал и скрипт не запускался — результата нет, не принимать.
2. Владелец (его слово) сам заменяет у учётки директора `ALL` на перечень из ТРЁХ точных строк (скрипт принимает только их):
```
/usr/bin/systemctl status --no-pager remlab-guard-bot.service remlab-guard-klyuch.path remlab-guard.service remlab-guard.timer
/usr/bin/systemctl restart remlab-guard-bot.service remlab-guard-klyuch.path remlab-guard.service remlab-guard.timer
/usr/bin/journalctl -u remlab-guard-bot.service -u remlab-guard.service --no-pager
```
   (журнал бота — без ключей, `skryt`). **Права установки в перечень НЕ
   входят** (ни `install` в `/opt/remlab-guard`, `/etc/systemd/system`, `/etc/remlab-guard.d`, ни `useradd`, ни `enable`): тот, кто может
   подменить код или юнит службы, получает её секреты косвенно (Codex r6 §3.1). Обновление кода/юнитов после этого — владелец сам (блок 1
   с новым `C`) или временным sudo по его слову. Без `cat`, `cp`, `tee`, `sh`, `bash`, `python*`, `env`, `su`, `systemd-run`, редакторов,
   шаблонов `*` и `-u remlab-guard`. Файл sudoers правит владелец через `visudo -f` (не агент); копия прежнего — в `_k-ubore`.
3. Проверка тем же скриптом под учёткой директора, БЕЗ sudo. Три исхода: **код 0 «закрыто»** — принимается; **код 1 «ДОСТУП НЕ ЗАКРЫТ»** —
   список находок; **код 2 «ПРОВЕРКА НЕ ЗАВЕРШЕНА»** (sudo просит пароль, ошибка, вывод не распознан) — НЕ принимается, смотреть `sudo -l` вручную.
   Скрипт ловит `ALL`, шаблоны и каталоги программ, пути сторожа, `-u remlab-guard`, читающие программы без аргументов; печатает категорию
   и имя программы, не аргументы.
4. Так же проверяют `pakar` и учётки агентов (скрипт универсален). **Чего скрипт НЕ проверяет** (владелец решает сам): другие учётки с
   административными правами, членство в группах `docker`/`lxd`, root-крон и таймеры, чтение памяти процесса службы (`ptrace`, `/proc`
   под тем же UID — у бота и сторожа k6 одна учётка `remlab-guard`), резервные копии, историю терминалов и записи сессий. Остаточное:
   `root` и владелец виртуалки читают всё — это их машина.
Откат блока 3: владелец возвращает прежний sudoers (копия в `_k-ubore` до правки). ❗ **Возврат широкого `sudo` снова открывает директору всё,
что лежит на машине: токен и ключ сторожа.** До отката решите: либо сперва `sudo shred -u /etc/remlab-guard/bot.token
/etc/remlab-guard/guard.env`, в Telegram `/revoke` и новый секрет в Azure (старые считать скомпрометированными), либо осознанно принять, что
директор их увидит. Доверие к установке: после блока 3 директор уже не может сам доказать, что код и юниты в `/opt/remlab-guard` и
`/etc/systemd/system` — те, что из `$C`: владелец сверяет их сам (`sha256sum` с `git show "$C:…" | sha256sum`), проверяет реальные `sudoers`,
группы администраторов, другие службы с правами root и работающие привилегированные процессы.

## Блок 2 — токен, запуск и ключ Azure (фаза 2, ТОЛЬКО после блока 3, владелец сам; слово владельца)
Перед запуском: токен никто другой не опрашивает (Telegram отдаёт сообщения одному получателю); сторож k6 умеет снимать роль
(`remlab_guard.py` не в `REZHIM=proba`) — иначе ключ сузится, а снять Contributor у контроллера будет некому (Codex r3, блокер k6);
и `remlab-guard.service` (сторож) установлен — его перезапускает `remlab-guard-klyuch.service`.

**Токен — ротация без попадания в историю агента** (директор и агенты токен НЕ видят). Владелец в @BotFather: `/revoke` → бот
@RemLab_Azure_bot → получает НОВЫЙ токен. Дальше — владелец САМ, в своём терминале (не в сессии агента), по ssh на эту машину:
```bash
read -rs T; umask 077; TMP=$(mktemp -d ~/remlab-scratch/ustanovka-XXXXXX); [ -n "$T" ] && printf %s "$T" > "$TMP/t" && sudo install -o remlab-guard -g remlab-guard -m 400 "$TMP/t" /etc/remlab-guard/bot.token; rc=$?; unset T; shred -u "$TMP/t" 2>/dev/null; echo "код: $rc"
```
Зачем: `read -s` не показывает ввод и не кладёт токен в аргументы и историю; пустое значение не принимается; токен попадает сразу в файл
`remlab-guard` 400. Ждём `код: 0`. Старый токен после `/revoke` мёртв; его файл у `pakar` убирает сам `pakar`:
`shred -u /home/pakar/.config/remlab-azure-bot/token` (на дисках со снимками и в копиях «стирание» не гарантировано — главное
это `/revoke`). Проверка: `sudo stat -c '%U %a %s' /etc/remlab-guard/bot.token` → `remlab-guard 400 46…47` (размер, не содержимое).
Откат: `sudo shred -u /etc/remlab-guard/bot.token` (секрет в `_k-ubore` не кладём).

```bash
sudo -u remlab-guard env GUARD_BOT_TOKEN=/etc/remlab-guard/bot.token GUARD_ENV=/etc/remlab-guard/guard.env \
  GUARD_STATE=/var/lib/remlab-guard python3 -I -B /opt/remlab-guard/klyuch_bot.py --proba \
  && sudo systemctl enable --now remlab-guard-klyuch.path remlab-guard-bot.service
systemctl is-active remlab-guard-bot.service remlab-guard-klyuch.path
sudo -u remlab-guard tail -3 /var/lib/remlab-guard/bot.log
```
Зачем: первая команда — проба бота под `remlab-guard`: `проба: всё закрыто и на месте`, без сети (проверяет и `kontroller.conf`: root,
без записи для других, и что в нём есть `GUARD_CLIENT_ID` — GUID приложения `remlab-guard`; без него ключ не примется). Бот и путь ключа включаются
только если проба прошла (`&&`): упавшая проба останавливает запуск. Остальное содержимое файла она не проверяет — смотрите, что в нём три строки с вашими ID. Дальше бот ставит меню
команд и по `/start` показывает кнопки («🔑 Вставить данные Azure», «📊 Состояние», «🟢 Что запущено», «⛔ Остановить всё», «ℹ️ Помощь»);
новый ключ → path-юнит перезапускает сторожа. Ждём: `active active`; в журнале строки без текста сообщений. Откат:
`sudo systemctl disable --now remlab-guard-bot.service remlab-guard-klyuch.path`.
Дальше — тест владельца по `plan-testa-vladelcu.md` (папка задачи Z113).

## ❓ директору (владельцу)
1. Старый токен лежал у `pakar` (`~/.config/remlab-azure-bot/token`, 600) — его могли читать сессии `pakar`. Полная гарантия «агенты не
читают» — только новый токен: владелец в @BotFather `/revoke` и кладёт новый в `/etc/remlab-guard/bot.token` сам (`read -rs`, см. блок 2, ПОСЛЕ
блока 3) — токен не проходит через сессию агента. Старый файл у `pakar` — `shred -u` самим `pakar` после `/revoke`. Советую: `/revoke` перед
запуском бота.
2. Object ID `remlab-controller` для `kontroller.conf` — откуда (не по имени в Graph). Советую: k6 печатает поле `oid` из токена своего входа
   (код контроллера читает `azure.env` сам, ключ не печатается: только `oid` и `tid`); запасной — владелец в портале: **Microsoft Entra ID** →
   **Enterprise applications** → `remlab-controller` → **Object ID** (не Application ID).
