# Скрипты директора remlab — копии живых (T-20261217-ai-director-2, п. 9 инвентаризации A)

Зачем: до 17.12 эти скрипты жили только в `~/.local/bin` машин и расходились между ними; сборку директора нельзя было
воспроизвести по SHA. Здесь — побайтные копии живых на 17.12 21:38 (Лондон). Живые файлы этим коммитом НЕ подменены:
ставит директор, после приёмки, копированием отсюда (`cp -p`, бит исполнения сохранить).

| Скрипт | Где живёт | Версия (mtime) | Что делает |
|---|---|---|---|
| `svodka-zadachi` | algor `~/.local/bin/` | 17.12 15:43 | сводка обхода из реестра `~/.local/share/remlab/zadachi.tsv` + шапка с pakardev |
| `zhurnal-strazh` | algor `~/.local/bin/`, таймер `zhurnal-strazh.timer` (10 мин) | 17.12 15:46 | тревога и дозапись журнала слов владельца из записей разговора |
| `obhod-strazh-remlab` | algor `~/.local/bin/`, таймер `obhod-strazh-remlab.timer` (:09/:24/:39/:54, 07–20) | 17.12 11:54 | толчок обхода в окно директора, если `/plan` старше 20 мин |
| `obhod-rabochie-remlab` | algor `~/.local/bin/` (зовёт хук `obhod-napominanie`) | 10.12 20:34 | таблица всех рабочих по окнам tmux |
| `ochered-rabochih` | router `~/.local/bin/` (с других машин — `ssh -o BatchMode=yes common@192.168.0.195 /home/common/.local/bin/ochered-rabochih …`) | 29.12 | очередь задач рабочим (Z180-n33): готова → взята → на приёмке → принята/возвращена, SQLite на router вне репо, неделимый захват; `metriki-vse` — строка на направление для часовой сводки |
| `push-direktora.sh` | pakardev `~/remlab-logs/` | 17.12 00:35 | пуш директора: метки конфликта → CI → prepush → push → ff основной копии (27.12, Z161б: отказ — ❗ в hod, код возврата прежний 0) |
| `push-ochered.py` (в `tools/direktor/`, в репозитории) | — | 23.12 | очередь пушей в файле: CI красный → ветка ждёт, не выпадает; конфликт — свой статус; переживает перезапуск; не ждёт себя и предков; нагрузка по памяти/диску (Z76 п.6) |
| `obhod-shablon` | pakardev `~/.local/bin/` (через `r`) | 14.12 10:49 | шаблон обхода: числа конвейеров, Salad, рабочие |
| `obhod-problema` | pakardev `~/.local/bin/` (через `r`) | 14.12 10:33 | прогнозы задач, журнал `problemy.jsonl` |
| `hod-zapis` | pakardev `tools/direktor/bin/` (с других машин — через `r`), код — `tools/direktor/hod_vremya.py` | 29.12 (Z180-n34) | запись в ХОД: метку [ЧЧ:ММ] по Лондону ставит инструмент, время в тексте агента срезается; `hod_vremya.py storozh` — метка впереди часов > 2 мин → пометка в ХОД раз в час; `schet` — счёт за день |
| `limity-plan-chas` | pakardev `~/.local/bin/`, таймер `limity-plan.timer` (ЧЧ:02) | 29.11 15:23 | тревоги счёта лимитов (`limity_plan.py --trevoga`) — в окно директора |
| `zadacha-ustanovka` (в репозитории) | — | 24.12 | установщик команды `zadacha` на common/algor/router: проба без действий, `--da` ставит `~/.local/bin/zadacha` (обёртка сама уходит на pakardev по ssh); ставит директор |
| `pamyat-noch` | pakardev `~/.local/bin/` (источник; algor — копия), таймер `pamyat-noch.timer` | 17.11 14:21 | ночной свод памяти проектов машины |
| `sbor-storozh` | pakardev `~/.local/bin/`, таймер `sbor-storozh.timer` (5 мин) | 30.11 12:31 | сторож сбора объявлений — в окно директора |
| `zadacha` (в репозитории, обёртка над `../zhurnal_zadach.py`) | — | 23.12 | журнал задач (план советника v2.2): единственный писатель журнала `~/.local/state/remlab/zhurnal-zadach/zhurnal.jsonl`; flock, ID, --ver, fsync, права директора (--dt) и работника (--nz), цепочка хешей; ставит директор копированием в `~/.local/bin/` (копия берёт код из репозитория: `REMLAB_REPO` или `~/igor/remlab`) |
| `tg-patch-gruppa` (в репозитории) | — | 28.12 | Z165-n4: патч плагина Telegram для групп с темами — `message_thread_id` во входящем `<channel>` и в `reply` (текст/фото/документы в тему; `edit_message` принимает и игнорирует). `--proba` на копии во временной папке, `--primenit` с копией `.bak-gruppa-<время>`, `--otkat`; идемпотентен. Применяется после перезапуска сервера плагина; подключить к `start-tg` строкой после `tg-patch-limit`. |
| `zalivka-zamok` | pakardev `tools/direktor/bin/` (замок — файл pakardev `~/.local/state/remlab/zalivka.lock`; пул на router берёт его по ssh, адрес в router `~/.local/state/remlab/zalivka-host.txt`, Z180-f3-zamok-c1) | 30.12 (Z180-f3-pravki-naznacheniya) | единая блокировка заливки: `zalivka-zamok [-w СЕК] команда…` — замок занят → код 75, команда не запускается; тот же замок берёт выдача пула |
| `vydacha-vkl` | pakardev `tools/direktor/bin/` (на router `~/.local/bin/vydacha-vkl` — ссылка/обёртка на этот файл), код — `tools/direktor/vydacha_vkl.py` | 30.12 (Z180-f2-vkl-pravki) | включение и откат выдачи задач кодом; `off` печатает освобождённые окна |

Отличаются от живых (ставит директор после приёмки): `limity-plan-chas` и `sbor-storozh` — адресат тревог по `kto.py` через
`tools/direktor/stroka.py` / `puls.stroka_direktoru`, а не жёстко router (п. 7; тест `tools/ops/tests/test_trevogi_kto.py`).
`pamyat-noch` — блок `svod-direktor`: свод remlab только на машине директора по `kto.py` (§2 п. 7; тест `tools/ops/tests/test_svod_direktor.py`).
Им нужна рабочая копия `~/igor/remlab` (или `REMLAB_REPO`), где строка «Директор:» плана — верная.

Ключи скрипты читают при запуске из своих файлов окружения, в копиях секретов нет (gitleaks: no leaks).
Правка: сперва здесь (ветка → приёмка → main), потом директор ставит на машину; правка только на машине — расхождение.
Проверка синтаксиса — `tools/ops/tests/test_direktor_bin.py`.
