# Пульс директора remlab (pakardev, systemd --user) — вместо CronCreate в сессии

Четыре таймера → служба `remlab-direktor-puls@<вид>` → `tools/direktor/puls.py <вид>` → окно tmux директора (машина — строка «Директор:» шапки плана).

| Вид | Когда (Лондон) | Текст |
|---|---|---|
| obhod | 07–20, :02/:17/:32/:47 | `tools/direktor/obhod-prompt.txt` |
| noch | 21–06, :04/:19/:34/:49 | `tools/direktor/noch-prompt.txt` |
| utro | 07:04 | `tools/direktor/utro-prompt.txt` |
| pamyat | 08:27, 12:27, 16:27, 20:27 | `tools/direktor/pamyat-prompt.txt` |

## Включает ТОЛЬКО директор (после вливания в main)

На pakardev, из `~/igor/remlab`:

    python3 tools/direktor/puls.py obhod --proba        # окно директора найдено и свободно; ничего не печатает
    cp infra/server/direktor/remlab-direktor-puls* ~/.config/systemd/user/
    systemctl --user daemon-reload
    systemctl --user enable --now remlab-direktor-puls-{obhod,noch,utro,pamyat}.timer
    systemctl --user list-timers 'remlab-direktor-puls*'

Тем же ходом убрать прежние будильники, иначе обходы пойдут дважды:
- в сессии директора `CronList` → `CronDelete`: обход дневной и ночной, утренняя сводка, свод памяти;
- algor: `systemctl --user disable --now obhod-strazh-remlab.timer` (страж старого расписания);
- памятка `.memory_bank/guides/pamyatka-obhoda.md` § «Будильники», «Расписание» — заменить ссылкой сюда.

Проверка: за час без CronCreate в журнале `~/.local/state/remlab/obhod-direktora.log` 4 строки `obhod ·`, двойных нет.
Первый дневной пульс посмотреть на экране директора: текст вставился целиком и ушёл; где стоит хук `obhod-napominanie` — пришёл ли шаблон сводки.
Не ушло — `journalctl --user -u 'remlab-direktor-puls@*' --since -1h`.
Выключить: `systemctl --user disable --now remlab-direktor-puls-{obhod,noch,utro,pamyat}.timer`.

# Внешний сторож директора (аудит 16 п. 4)

pakardev раз в 5 минут шлёт отметку (`tools/direktor/ad2/otmetka.py`: последний обход, последняя доставленная сводка) на сервер сайта;
там `infra/server/direktor-deadman.py` сверяет её с расписанием и сам пишет владельцу в Telegram. Дома пропали свет, сеть, машина или
сессия — сторож работает. Что и когда он считает бедой — в шапке скрипта.

## Ставит ТОЛЬКО директор

1. Скрипт попадает на сервер обычной выкладкой (`/opt/remlab/scripts/`). Таймер — один раз, из `~/igor/remlab`:

       scp -P 22222 infra/server/systemd/remlab-direktor-deadman.* root@89.167.127.0:/etc/systemd/system/
       ssh -p 22222 root@89.167.127.0 'systemctl daemon-reload'

2. pakardev — сначала отметки, и только потом сторож (иначе первая же проверка скажет «связи нет»):

       cp infra/server/direktor/remlab-ad2-otmetka.* ~/.config/systemd/user/
       systemctl --user daemon-reload && systemctl --user enable --now remlab-ad2-otmetka.timer
       ssh -p 22222 root@89.167.127.0 'cat /opt/remlab/ad2/otmetka.json && DRY=1 python3 /opt/remlab/scripts/direktor-deadman.py'
       ssh -p 22222 root@89.167.127.0 'systemctl enable --now remlab-direktor-deadman.timer'

3. Проверка: на сервере растёт `/opt/remlab/ad2/zhurnal.jsonl`, вердикт `ok`; на pakardev `~/.local/state/remlab/ad2/vneshnij.json` — `ok: true`.
   Учебная тревога (одно сообщение владельцу, предупредить его): остановить таймер отметок на 35 минут, потом включить — придёт «снова на связи».

Плановая перезагрузка: `otmetka.py pauza --do <время ISO>` до неё, `--snyat` после. Выключить: `disable --now` обоих таймеров.
