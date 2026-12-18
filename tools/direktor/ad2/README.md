# AD2 — AI Director 2.0 поверх действующего директора (T-20261217-ai-director-2)

Комплект: `~/remlab-logs/T-20261217-ai-director-2/kit/` (вне git). Здесь — его код, перенесённый на наши живые данные. Действующий путь
(приём Telegram, план, пуш, выкладка) не меняется: AD2 читает копии файлов и пишет только в свою теневую SQLite. Переключение —
по `kit/MIGRATION.md` и слову владельца, после G (E01–E24 + репетиция отката).

| Файл | Откуда | Что |
|---|---|---|
| `db/001.sql` | `kit/stage03/db/001.sql` без изменений | единственная схема (сверяется по SHA при каждом открытии) |
| `db/store.py` | `kit/stage03/db/store.py` без изменений | границы транзакций |
| `sqlite_vybor.py` | — | SQLite ниже 3.51.3 (CI) → `sqlean`; импортировать до store |
| `d_repeticiya.py` | адаптер D | копия базы штатным backup → активна только копия → выпуск на имитаторе: 6 сценариев, журнал имитатора |
| `import_tekushchee.py` | перенос `import_snapshot.py` | срез сегодняшних файлов (D02–D08 + блокнот) → теневая база, одна транзакция |
| `verify_tekushchee.py` | перенос `verify_import.py` | без потерь построчно, повтор, откат битой строки, отказ чужому срезу |
| `director.py`, `bulletin.py`, `profile.json` | `kit/stage04`, `kit/stage13-14` без изменений | директор этапа 4 (route/plan/validate), сводка 13–14 |
| `dispatcher.py` | `kit/stage10` + `stage13-14/dispatcher.patch` один раз | слоты обходов, выпуск, квитанции, передача роли |
| `nablyudeniya.py` | адаптер D | ход (hod.txt), к5, окна рабочих, цикл этапа 10 в тени (без auth: только mode=shadow) |
| `svodka_iz_bazy.py` | адаптер D | сводка владельцу в формате svodka-zadachi только из базы + построчное сравнение |
| `srez.sh` | — | снять срез живых файлов директора (машина — по kto.py) |
| `e_znaniya.py` | адаптер E (stage08) | блокнот и недоставленное из копий → knowledge (I08), исход только с коммитом и якорем, репетиция E21/E22 на сегодняшнем блокноте |
| `resources.py` | `kit/stage11` без изменений | пулы, разрешения, заказ, счёт, хозяин ресурса |
| `f_ispolnenie.py` | адаптер F | назначения по «кто» против окон, держатели Salad (локальный реестр, без сети), репетиция на копии: двойная выдача, бюджет, счёт, один редактор, старая сессия |
| `g_otkat.py` | G (MIGRATION «Возврат») | резерв → переключённая копия → заморозка → дельта → сверка эффекта по получателю → восстановление с новым instance → recovery |
| `dostavka.py` | §2 п. 3 | выпуск → файл → отправляет действующий директор своим ботом → квитанция номером сообщения (dispatcher.receipt); второго приёмника нет |
| `dozapis.py` | §2 п. 4 (MIGRATION п. 4) | новый срез в ту же базу: журнал по смещению (начало переписано — отказ), реестр — новые задачи и %, файлы — новой версией; сверка без потерь |
| `razbor.py`, `prognoz.py`, `nablyudatel.py`, `sovetnik.py` | §2 п. 1 | routing (E01–E03), прогнозы decisions + compare (E08/E18), dispatcher.watch (E11), ответ советника без прав (E14) |
| `scenarii.py`, `check_z44.py` | §2 п. 1; check_z44 — kit/stage05-06 без изменений | E01–E03, E08, E11, E14–E18 на копии базы |
| `scenarii2.py` | §2 п. 1 | E05 источник реестра и готовность только по приёмке, E06 источник хода (относительный T-ID, нет файла, узел недоступен), E07 база сравнения, E10 состав выпусков, E12 вход во время задержки узла, E19 версия промпта по ZHIVOY |
| `stend.py` | §2 п. 1 | стенд на одном SHA: каждый сценарий на свежей копии настоящего среза, трассы, verdict.js |
| `peresmotr.py` | §2 п. 2 | предложение статусов legacy-задач по реестру; применение утверждённой директором таблицы (store.move) |
| `ishodnoe.py` | MIGRATION п. 1 | исходное состояние до переключения (только чтение) |
| `ten_obhod.py` | MIGRATION п. 5 | теневой обход: срез → дозапись → предложения → сверка со сводкой директора → тестовый журнал |
| `pereklyuchenie.py`, `ad2-obhod.sh` | MIGRATION «Порядок переключения»/«Возврат» | проверка условий, включение с основанием, заморозка, recovery; рабочий обход после переключения |
| `c_obhod.py` | адаптер C | база (только чтение) → сигналы → `director.plan` → `bulletin.render` → сверка с `svodka-obhoda.md` и реестром |

Вход — папка копий с именами: `glavnye-zadachi.txt`, `zadachi.tsv`, `svodka-obhoda.md`, `journal.jsonl` (algor),
`plan-zadach.md`, `obhod-direktora-posl-300.log` (последние 300 строк), `session-scratch.md` (pakardev). Теневые базы и копии
входа — вне git: `~/remlab-logs/T-20261217-ai-director-2/ten/`.

    ~/venvs/ci-ops/bin/python -B tools/direktor/ad2/import_tekushchee.py ten/ad2.sqlite ten/vhod/<срез>
    ~/venvs/ci-ops/bin/python -B tools/direktor/ad2/verify_tekushchee.py ten/vhod/<срез> --baza ten/ad2.sqlite

SQLite: нужна ≥ 3.51.3 (системный python3 3.46 не годится; venv `ci-ops` — 3.54). Тест — `tools/ops/tests/test_ad2_import.py`.

Хеши файлов комплекта закреплены тестом `tools/ops/tests/test_ad2_kak_komplekt.py`.
