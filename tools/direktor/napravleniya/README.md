# napravleniya — карточки и память семи направлений (Z166, этап 3; 7 — Z180-n2)

Один общий директор + семь менеджеров (план Astra `~/remlab-logs/T-20261227-astra-direktor/otvet.md` §5–7, §14 «Этап 3»). Здесь — то, что даёт менеджеру короткое состояние вместо чтения всего реестра.

| Файл | Что |
|---|---|
| `napr_kartochka.py N` / `--vse` | собирает `~/.local/share/remlab/napravleniya/N.md` (≤150 строк) и `obshchij.md` (карточка общего директора, раздел «Без направления») из реестра `zadachi.tsv` (9-е поле), `hod.txt`, `fakty-vladeltsa.tsv`, `voprosy-otkrytye.tsv` (необязательный: `N<TAB>направление<TAB>текст`) и хвоста `N-pamyat.md` |
| `menedzher-shablon.txt` → `menedzher-N.txt` | стартовый промпт менеджера (роль, границы, где карточка, как отвечать, как писать в память); `napr_prompty.py` собирает, `--proverit` сверяет |
| `N-pamyat.md` (в папке данных, не в git) | память менеджера: он только дописывает; код её показывает хвостом и не меняет |

## Связь директор ↔ ведущие (Z180-n2)
| Команда | Что |
|---|---|
| `napr-otpravit N файл [--queue]` | директор → ведущий N; сообщение кончается командой `napr-prinyal N k`; ждёт отметку приёма `NAPR_ACK_WAIT` с (180), нет отметки — код 17 |
| `napr-prinyal N k` | ведущий отмечает приём сообщения №k (пишет на СВОЕЙ машине) |
| `napr-neprinyatye [N]` | доставленные, но не отмеченные сообщения |
| `napr-marshrut --thread T --msg ID [--chat C] [--ot КТО] [--vlozhenie П] файл` | сообщение владельца из темы группы → направление по `gruppa-temy.tsv`; запись до доставки, без дублей; `--povtor` — очередь, `--spisok` — не принято; не направление (General, чужой чат, lichka) → код 3 |
| `napr-otvet N файл` | ведущий → владелец, в ТЕМУ направления (`napr-bot-send --tema N`) |
| `napr-nanyat [--proba] N машина имя бриф.md` | ведущий нанимает рабочего: ≤ 2 живых на направление, ОЗУ ≥ 1 ГБ, окно 5 ч < 80 %, неделя < 97 % |
| `napr-puti [--git ДИАПАЗОН] [--napr N] [--pokrytie ВЕТКА] [путь…]` | направление файла по маскам `puti.tsv` (самая конкретная маска; одинаковая у двух — «спор»; нет маски — «ничьё», код 3); `--napr N` показывает в диапазоне чужое для №N (приёмка ведущего) |
Машины: `sessii.tsv` (common — 1/3/5/7, algor — 2/4/6). Тесты: `test_napravleniya.py`, `test_napr_bot_send_tema.py`, `test_napr_nanyat.py`, `test_napr_prinyal.py`, `test_napr_marshrut.py`, `test_napr_puti.py`, `test_napravleniya_kartochki.py`.

Ключи: `--baza` (где zadachi.tsv, по умолчанию `~/.local/share/remlab`), `--logs` (`~/remlab-logs`), `--out`. Модель не вызывается, сети нет, запись атомарная.
Тест: `python3 tools/ops/tests/test_napravleniya_kartochki.py` (19 мутантов красные).
Граница: «поручение без рабочего» определяется по полю «кто» реестра (r8, c6, a1, rab2…); настоящий состав рабочих и ❓ — в AD2 (этап 1), сюда подключится позже.
