#!/usr/bin/env python3
"""ОБЩАЯ ОЧЕРЕДЬ ТЯЖЁЛЫХ ПРОГОНОВ DEV (T-20261105-57): одно тяжёлое за раз на машину + порог свободной памяти.

ЗАЧЕМ. Ночью 05.11 тяжёлые прогоны (VLM T-36, обход моделей T-51, паритет T-53/T-54, compose2) ждали памяти каждый своим
циклом с разными порогами (6 и 7 ГБ): при 5,5 ГБ стояли все, а освободилось — стартовали вдвоём, и earlyoom снимал
`remlab-render` (живое демо). Здесь — одна очередь: замок `flock` (держит процесс; умер — ядро отпускает само), взявший
очередь ждёт порога памяти и только потом стартует; кто держит и кто ждёт — `--status`, журнал — `~/remlab-logs/heavy-slot.log`.

  tools/ops/heavy-slot.sh <метка> [--min-gb N] [--cores N] [--long|--short] [--timeout S] [--prio 0|1|2|3] [--no-slot] \
      -- <команда…>                                                                       # rc команды наружу
  tools/ops/heavy-slot.sh --status                                                       # кто держит, кто ждёт, память
  tools/ops/heavy-slot.sh --cancel <метка|pid|номер билета>                              # снять СВОЙ билет (T-20261125-74)
  tools/ops/heavy-slot.sh --rebook [--apply]                                             # держатели перезаявляют бронь по живому пику (T-20261125-76)
  from heavy_slot import heavy_slot                                                       # из питона — на ОДИН шаг:
  with heavy_slot('t51-look', min_gb=6):                                                  #   длинный цикл берёт слот на
      обработать_одну_модель()                                                            #   шаг, другие встают между

Правила очереди:
  * одна реализация (этот файл); `heavy-slot.sh` — обёртка над ним, замок и файлы состояния общие;
  * команда обёртки наследует открытый замок: обёртку убили, а команда работает — очередь занята, пока жива команда;
  * вложенный вызов (команда под слотом сама зовёт слот) не ждёт сам себя: `HEAVY_SLOT_HELD` = pid держателя, и он — предок;
  * обойти очередь — только явный `--no-slot` / `no_slot=True` (для отладки; строка в журнал);
  * ожидание сверх `--timeout` — код 124 (как у `timeout`), команда не запускается;
  * СТРОГИЙ ПОРЯДОК ПРИХОДА (T-57/2): каждый ожидающий берёт билет (номер под отдельным замком `queue.lock`), слот берёт
    только первый ЖИВОЙ билет; умерший ожидающий выбывает сам (pid + время старта процесса); отпустивший и тут же
    вернувшийся (длинный цикл по шагам) получает новый билет в конец — ждущих не обгоняет;
  * УСТУПКА ПО ПАМЯТИ: держатель, ждущий память дольше HEAVY_SLOT_YIELD (с, 600), отпускает слот и встаёт в конец, если в
    очереди есть тот, кому памяти хватает уже сейчас (меньший порог); не больше HEAVY_SLOT_MAX_YIELDS (3) раз — дальше ждёт
    память, держа очередь (защита большой задачи от голодания: её обгоняют не больше K раз);
  * ОЖИДАЮЩИЙ БЕЗ БИЛЕТА (T-57/3; процесс старой версии, `wait/<pid>`, билетов не знает и ловит замок опросом раз в 1 с):
    при первом же разборе очереди новым ожидающим получает билет-заместитель в КОНЕЦ очереди (`proxy=1`); пока он не первый,
    новые его не пропускают — первый живой билет опрашивает замки часто (HEAVY_SLOT_HEAD_POLL, 0,02 с) и забирает
    освободившийся слот раньше секундного опроса старого; дошла очередь до заместителя — новые ждут, старый берёт сам;
    взял / ушёл / вернулся заново — заместитель снимается (вернувшийся — снова в конец). Голодания нет: билет у него есть;
  * ДО ПЯТИ СЛОТОВ (T-57/3 → T-74 → T-20261111-07, владелец 11.11: 5 вместо 3; HEAVY_SLOT_SLOTS, по умолчанию 5; `1` — один
    слот, как до T-57/3; допуск по памяти тот же, меняется только потолок числа держателей): первый слот
    (`slot.lock`, `holder` — общие со старой версией) берёт первый в очереди и ждёт в нём память. Слоты 2…N (`slot<k>.lock`,
    `holder<k>`) — только пока занят другой слот и только если память есть ПО ФАКТУ сейчас: стартует сразу, ждать память в
    дополнительном слоте нельзя. Не хватает — строго по одному, как прежде.
  * ДОПУСК ПО ПАМЯТИ (T-74, без двойного счёта); параллельно с другими держателями:
        MemAvailable ≥ Σ по другим держателям max(порог_h − память_h, 0) + свой порог + запас
    одиночный (других нет) — как до T-74: MemAvailable ≥ свой порог, без запаса (ведущий 06.11);
    память_h — PSS всего дерева процессов держателя сейчас (она уже вычтена из MemAvailable, поэтому из порога держателя
    вычитается — до T-74 порог держателя вычитался целиком второй раз); запас — HEAVY_SLOT_RESERVE_GB (1 ГБ), но не меньше
    10 % MemTotal (earlyoom `-m 10,5` на 10 % шлёт SIGTERM, render первым). СТОРОЖ: MemAvailable < запаса — новых не пускать,
    идущих не трогать (earlyoom остаётся). Держатель первого слота, пока ждёт память, считается целиком (дерево ещё пустое).
  * ЗАМЕР (T-74): пока держит — раз в HEAVY_SLOT_SAMPLE с (5) замер памяти дерева процессов держателя (PSS — доля общих
    страниц: хром из 10 процессов по сумме RSS вышел бы в 2–3 раза больше; RSS пишется рядом); при отпускании — пик и время
    держания в журнал и в `<HEAVY_SLOT_DIR>/peaks.tsv`; сводка — `--stats` (по типу задачи: build, live, cutout, exam,
    parity, иначе метка без номера задачи). Держание дольше HEAVY_SLOT_LONG_S (2700 с = 45 мин) — WARN в журнал.
    Чего замер НЕ видит: память чужих процессов, которые команда только просит (docker exec → postgres в контейнере).
  * ПОРОГ ПО ЗАМЕРУ (T-74; с 1 замера — T-91): есть хоть один засчитанный замер типа (держание ≥ HEAVY_SLOT_MEASURE_MIN_S,
    30 с; последние 10) — эффективный порог = min(объявленный, max(k × наибольший пик, HEAVY_SLOT_EFF_FLOOR_GB 0,5)),
    k = 2,0 при 1–2 замерах (запас на разброс: следующий прогон типа доходил до 1,8× первого пика), 1,5 при 3+; замеров
    нет — объявленный. Им же считается и своё ожидание, и доля держателя у следующих (`eff_gb` в записи держателя).
    ПРЕВЫШЕНИЕ (T-91): держатель в этом прогоне превысил свой порог (замер пишет `peak_gb` в запись держателя) — его доля
    у следующих = max(объявленный, пик прогона) − память сейчас: оценка не сработала, не верим ей до конца прогона.
  * ОБГОН (backfill, T-79): голова очереди не проходит по памяти в свободный дополнительный слот — его берёт СЛЕДУЮЩИЙ ПО
    ПОРЯДКУ, кто проходит сейчас (тот же допуск, что у дополнительного слота: по факту, стартует сразу). Только слоты 2…N и
    только пока слот 1 занят: свободный слот 1 берёт голова, как прежде (у старых версий общий только слот 1 — их не задевает).
    Впереди проходящий (голова любой версии или ожидающий этой версии, `bf=1`) — его очередь, не моя; ожидающий старой версии не
    в голове сам не обгоняет — его не ждём. ЗАЩИТА ГОЛОВЫ: обгон закрыт, пока голова ждёт дольше HEAVY_SLOT_BACKFILL_MIN (мин,
    20; 0 — обгона нет): новые не стартуют, слоты стекают к ней. Ожидание головы — с момента, как она стала первой (метка
    `head` под `queue.lock`; считать от прихода нельзя — задача, простоявшая в хвосте, закрывала бы обгон сразу, ровно в
    заторе 06.11), а у держателя слота 1, ждущего память, — с начала ожидания памяти. Голова ждёт не дольше
    HEAVY_SLOT_BACKFILL_MIN + оставшееся держание тех, кто уже идёт.
  * ГОЛОВА СТАРШЕГО КЛАССА И ЗАКАЗ ПОКУПАТЕЛЯ (T-20261125-90; `rules/heavy-slot.json` → `priority`): 25.11 заказы «Фото по кнопке» (класс 1, 8 ГБ) ждали 20+ мин: голова не проходила по памяти,
    а обгон (T-79) пускал за неё обычных по 1–3 ГБ — освободившаяся память уходила им. Теперь голова класса ≥ hold_min_prio (1) младшими классами не обгоняется (обгон и уступка слота 1),
    пока она по замерам пройдёт в окно и ждёт ≤ hold_max_wait_min (30); тот же класс обгоняет как прежде. Заказ покупателя — класс order_class (3, `heavy_slot.order_class()`, ставит `render_exec`),
    выше «Обустроить» (2); старение поднимает только до 2. `--status`: строка ГОЛОВА СТАРШЕГО КЛАССА и ДРАЙВЕР С ТЯЖЁЛОЙ БРОНЬЮ (ядер ≤ 1, факт ≤ 1 ГБ при заявке > 1 ГБ, держит ≥ driver_warn_s) → `--rebook`.
  * ПРИОРИТЕТ ИНТЕРАКТИВНЫХ (T-20261109-31): у билета класс `prio` — `--prio N` / `heavy_slot(prio=N)` / переменная
    HEAVY_SLOT_PRIO (её ставит воркер пробы стадиям): 0 — обычный (тесты, меши, сборки), 1 — загрузка тура (человек ждёт
    страницу), 2 — «Обустроить» (агент нажал и смотрит на «подбираем…»). Порядок выдачи — по классу, внутри класса — по
    номеру билета (приходу): голова, обгон, уступка — всё по этому порядку. ПРИОРИТЕТ ОБХОДИТ ТОЛЬКО ОЧЕРЕДЬ: порог памяти,
    допуск в дополнительный слот и сторож — те же; идущих не снимает. Держатель слота 1, который ещё ЖДЁТ ПАМЯТЬ (не
    стартовал), отдаёт слот пришедшему старшего класса сразу (опрос раз в ≤ 1 с) и встаёт в очередь со своим прежним билетом —
    место среди равных за ним; старший ждёт память в слоте так же. ЗАЩИТА ОТ ГОЛОДАНИЯ: билет, ждущий дольше
    HEAVY_SLOT_PRIO_AGE_MIN (мин, 30; 0 — без старения), считается старшим классом — дальше идёт по приходу; поток
    приоритетных не держит обычную задачу больше этого срока (плюс текущие держания). Ожидающий старой версии (без билета)
    и заместитель — класс 0; процесс старой версии классов не знает и сверяет порог только по номерам — до своего
    перезапуска может взять слот раньше приоритетного (переходный период).
  * РЕЗЕРВ ПРОБЫ (T-20261110-29): приоритет обходит только очередь, а 10.11 все три слота по 10 мин держали наши прогоны
    (VLM-тесты T-27/T-26, пик 0,5 ГБ каждый, свободно 15–16 ГБ) — проба агента (11 с, пик 0,15 ГБ) 8 мин падала по таймауту 60 с.
    Поэтому сверх HEAVY_SLOT_SLOTS есть HEAVY_SLOT_PRIO_SLOTS (1) слот(ов) `slot<k>.lock`, которые берут ТОЛЬКО билеты класса ≥ 1;
    допуск — как в дополнительный слот (по памяти по факту, с долями всех держателей и запасом), долю держателя резерва считают все.
    Свободен только резерв — обычные впереди не мешают обгону (он не их), защита головы его не закрывает.
  * УДАЛЁННЫЙ ПЛАТНЫЙ ДРАЙВЕР (T-116/доп, урок 703): билет класса ≥ HEAVY_SLOT_REMOTE_PRIO (2) с малой заявкой — порог ≤
    HEAVY_SLOT_REMOTE_GB (1 ГБ), ядер ≤ HEAVY_SLOT_REMOTE_CORES (1) — это драйвер платной машины на стороне (Salad/RunPod,
    `kit_driver`, `trial-*`): локально он почти ничего не ест, а машина владельца простаивает за деньги, пока он стоит в нашей
    очереди. Допуск — по ФАКТУ свободной памяти: свободно ≥ свой порог + запас, БЕЗ вычета неизрасходованных заявок держателей
    (при `t182-whole` 6 ГБ заявлено / 1 по факту драйвер ждал 8 мин); защита головы его не закрывает. Остальные — как прежде
    (класс 1 и большие заявки доли держателей вычитают).
    T-20261124-19 (24.11: 8 платных драйверов Salad — заявка 0,3 ГБ / 1 ядро, по факту 0 ядер / 0,5 ГБ — заняли все 8 обычных
    слотов, и локальные задачи стояли 20–35 мин при 15 ГБ и 13 ядрах свободно): ЛЁГКИЙ ДЕРЖАТЕЛЬ (тот же признак `remote_small`) слот
    НЕ занимает — берёт собственный замок `slot<k>.lock` ЗА обычными слотами и резервом (номера all_slots()+1 …, до
    HEAVY_SLOT_LIGHT_SLOTS, 24), идёт мимо очереди и допуска по заявкам. Обычные слоты, доли памяти и заявки ядер его не видят —
    нагрузку, которую он создаёт на самом деле, показывают MemAvailable и /proc/stat (факт), а не заявка. Условие входа одно —
    по факту памяти: свободно ≥ свой порог + запас (одиночный — свой порог), сторож «свободно < запаса» ждёт и его. Старая версия
    лёгких замков не знает — на неё они не влияют.
  * ЯДРА (T-20261111-17, владелец TG 1488: 11.11 в 13:55 нагрузка 24 на 15 ядрах — 3D в Playwright ~7 ядер, три регресса
    по -j 3 и ещё два прогона; память была, процессора нет). `--cores N` / `heavy_slot(cores=N)` — сколько ядер займёт задача;
    без ключа обёртка ВЫВОДИТ ядра из команды (T-17/2, `cores_hint`, строка журнала «ядра выведены: N (по …)»), не узнала —
    CORES_DEFAULT = 2 (прочие старые вызовы: 5 слотов + резерв × 2 = 12 ≤ 15 — пускаются, как раньше); в питоне без
    `cores` — 2. ОГРАНИЧЕНИЕ САМИХ ПРОЦЕССОВ (T-17/2): на время тела `HEAVY_SLOT_CORES` = целое ≤ N (≥ 1) в окружении —
    команда наследует; `vitest.config.ts` берёт из неё maxWorkers/minWorkers (без переменной — как прежде: CI и сборка
    не меняются); `regress.py -j` задаёт сама команда; pytest-xdist на DEV не стоит (`-n` нет). Бюджет —
    HEAVY_SLOT_CORES_BUDGET, иначе `nproc`. Допуск — ДОПОЛНИТЕЛЬНОЕ условие к памяти, везде, где проверяется память (слот 1,
    дополнительный слот, обгон, уступка): Σ ядер других держателей + свои ≤ бюджета. Держатель слота 1, ждущий память/ядра,
    считается целиком — его ядра забронированы, обгоняющие их не займут. ШИРЕ БЮДЖЕТА (N > бюджета) — только одна: в
    дополнительный слот не идёт никогда, ждёт слот 1 и в нём — ухода всех держателей; бронь шире бюджета закрывает старт новым,
    слоты стекают — не ждёт вечно. Класс ≥ 1 (проба агента) бюджет ядер не ждёт (как резерв обходит потолок слотов), его ядра
    другие считают. ОБГОН с ядрами: голова может не проходить по ядрам (7 при занятых 10 из 15) — следующий, кто проходит и по
    памяти, и по ядрам, берёт дополнительный слот; впереди проходящий (по обоим) — его очередь. Голова НЕ держатель слота 1
    ядра не бронирует — мелкие могут обгонять её, пока работает защита 20 мин (как с памятью); стала держателем слота 1 —
    бронь, и обгон уже не отнимает её ядра. `--status` — ядра у каждого держателя и ожидающего, строка ЯДРА (сумма из бюджета,
    нагрузка за 1 мин). Вывод ядер из команды (`cores_hint`; --cores перекрывает):
        регресс разбора `regress.py run … -j K` → K (без -j — 4, умолчание regress.py);
        pnpm test / vitest → 3 (замер 11.11: 2,6 ядра в среднем; без HEAVY_SLOT_CORES vitest пускал до nproc − 1);
        pytest → 1 (замер 12.11, T-75/2: без xdist 1,0 ядра), `pytest -n K` → K;
        pnpm typecheck и прочее → 2 (typecheck — замер 1,75);
        Playwright (`playwright`, `pnpm e2e`, скрипт с playwright) → 6 (3D без видеокарты рисует процессор); без 3D — укажи 2.
  * ДОЛГИЕ (T-20261111-17, владелец TG 1490/1491: «работай с тем, что дали, оптимизируй»): `--long` — обёртка после
    взятия слота ставит себе nice +HEAVY_SLOT_LONG_NICE (10), команда наследует: вливания и короткие тесты получают
    процессор первыми. Без ключа долгая — по признаку в команде (`long_auto`): `regress.py`, `playwright`, `pnpm e2e`, скрипт
    js/cjs/mjs/ts/py из команды, который подключает playwright; `--short` — признак не брать. Очередь и допуск долгая не меняет.
    В питоне (`heavy_slot(long=True)`) — только метка: свой процесс обратно не повысить. `--status`: «· долгая, nice 10» —
    nice фактический, из /proc держателя.
  * ЯДРА ПО ФАКТУ (T-20261112-75, владелец TG 1031: «если задача в очереди — перераспределяй по ядрам, чтоб не ждали»; 12.11
    в 15:41 пять слотов заняты, заявлено 14 из 15 ядер, ждут 15, а по /proc/stat за 15 с занято 9,6, держатели — 7,5: pytest с
    заявкой 3 берёт 1,0 ядра — xdist на DEV нет). Допуск по ядрам при других держателях — по ФАКТУ, а не по сумме заявок:
        место = min(бюджет − занято машиной за окно − «в разгоне» − запас, перебор × бюджет − Σ заявок держателей)
    занято — /proc/stat (простой idle+iowait) за скользящее окно HEAVY_SLOT_CPU_WINDOW (с, 20), не мгновенный снимок: своё окно
    процесса (ожидающий замеряет, пока ждёт), а пока своё короче окна — свежий замер держателя (его замер раз в
    HEAVY_SLOT_SAMPLE пишет `fbusy` в запись); окна нет нигде — по заявкам, как до T-75. «В разгоне» — держатель, чей CPU окно ещё
    не видит: ждёт в слоте 1 — заявка целиком; стартовал меньше HEAVY_SLOT_CPU_WARM с назад (окно + 10) — заявка минус уже
    видимое (факт дерева × доля окна); замок без записи — 2 (иначе всплеск допуска: двое подряд по одному и тому же простою).
    Запас — HEAVY_SLOT_CPU_MARGIN (2 ядра); перебор — HEAVY_SLOT_CORES_OVERCOMMIT (1,5: заявки всех держателей вместе не
    больше 1,5 × бюджета — если все разом разгонятся, нагрузка не выше 1,5 на ядро; числа — по совету Codex до замеров пиков).
    Окно после паузы замеров дольше 2 окон — заново (среднее за паузу не годится); `fbusy` — только у слота, который держат.
    Допуск головы в дополнительный слот — под `queue.lock` вместе с записью держателя, как обгон (двое по одному простою не
    проходят). Свободно по факту ≥ заявки — пускаю (память —
    как прежде, сторож не ослаблен), иначе жду, даже если заявки малы (ядра заняты чужим). Без изменений: одиночный (других
    держателей нет) и шире бюджета — по заявке, класс ≥ 1 бюджет не ждёт, защита головы 20 мин (обгон закрыт — слоты стекают
    к большой голове, дальше она одиночная). Слотов — сколько пройдёт по ядрам и памяти, но не больше HEAVY_SLOT_MAX_SLOTS
    (8 обычных; номера сверх резерва пробы — `slot7.lock`…; 1…6 те же, что у старой версии) + резерв пробы. Факт CPU дерева
    держателя за окно (`fcpu`) — тот же замер, что память. HEAVY_SLOT_CPU_FACT=0 — как до T-75 (по заявкам, слотов slots()).
    `--status`: у держателя «ядер N · факт X», строка «ЯДРА ПО ФАКТУ» — занято за окно, свободно по факту, в разгоне, сколько
    войдёт. Переходный период: ожидающий старой версии держателей слотов 7+ не видит (их память и ядра не считает) — пока
    есть его билет (без `v`) или он ждёт память в слоте 1, слоты 7+ не выдаются (`_legacy_waiting`), 1…6 — как прежде.
  * ОТМЕНА СВОЕГО БИЛЕТА И СИРОТЫ (T-20261125-74, урок 875: билет, чей процесс остался жить без хозяина, 35–45 мин стоял головой, обгон
    был закрыт, 8 ждущих стояли, а снять билет можно было только убив процесс). `--cancel <метка|pid|номер билета>` — билет СВОЕГО
    пользователя снимается сразу (голова идёт дальше), на его процесс кладётся метка `cancel/<pid>`: ожидающий сам видит её (опрос
    ≤ 1 с), чисто выходит (rc 125, команда не запускалась; для питона — SlotCancelled, наследник SlotTimeout) и убирает свои записи —
    без kill. Держатель слота 1, который ещё ЖДЁТ ПАМЯТЬ (команду не стартовал), снимается так же; тот, кто уже ВЫПОЛНЯЕТ команду, —
    нет (отказ с пояснением: остановка — своей командой). Чужой процесс (другой uid) и ожидающий старой версии без билета не снимаются.
    АВТОСНЯТИЕ: ожидающий этой версии раз в HEAVY_SLOT_BEAT (с, 10) обновляет время файла билета (`beat=1`); билет с pid, который
    жив, но НЕ бьётся дольше HEAVY_SLOT_BEAT_STALE (с, 120; 0 — не снимать) — процесс завис или остановлен, — для очереди мёртв и
    убирается сам при первом разборе (умерший pid и подмена pid — как прежде, по pid + времени старта). Процесс, очнувшийся позже,
    видит, что билета нет, и встаёт в конец заново (не вечно ждёт несуществующий билет). Старая версия без биения — по pid, как прежде.
  * ДОЛЯ ДОЛГОГО ДЕРЖАТЕЛЯ ПО ЖИВОМУ ПИКУ (T-20261125-74, А; `rules/heavy-slot.json` → `live_share`): 25.11 четыре шарда заявили по 3 ГБ, держали
    0,3–0,65 — «неизрасходованная заявка» 10,7 ГБ держала голову (порог 4) 47 мин при 13 ГБ свободных; порог по замеру пишется при отпускании слота, а
    шарды не отпускались. Теперь замер пишет живой пик в запись держателя (`lpeak`), а держащий ≥ min_s (600 с) считается у других как
    max(factor (2) × живой пик, floor_gb (0,5)) − память сейчас, если это ниже его порога. Рост пика — доля растёт сама (пик обновляется);
    перебор (пик выше порога) — как прежде, по факту. HEAVY_SLOT_LIVE_MIN_S перебивает min_s (≤ 0 — выключено).
  * ОБГОН ГОЛОВЫ ПО ПРОГНОЗУ (T-20261125-74, Б; `head_guard`): защита головы (HEAVY_SLOT_BACKFILL_MIN) закрывает обгон, только если голова ПРОЙДЁТ по
    памяти и ядрам (T-20261204-29: уход держателя освобождает его CPU, чужая нагрузка вне очереди остаётся) в ближайшие eta_max_min (20) мин, когда держатели уйдут в срок: у кого есть замеры типа — медиана держания минус уже держит; без замеров —
    «в окне», пока держит меньше окна, иначе неизвестно. Не пройдёт (все долгие/просрочены) — обгон открыт, мелкие, проходящие по факту, идут (строка
    журнала «обгон открыт …»); голова не голодает — слот, который освободится, и так берёт она первой. HEAVY_SLOT_HEAD_ETA=0 — как до T-74.
  * ФОНОВАЯ ГОЛОВА (T-20261204-28; `rules/heavy-slot.json` → `background`): тип из списка (подогрев `warm-prep` — результата никто не ждёт) закрывает обгон только пока ждёт меньше
    close_max_min (30); дальше мелкие идут мимо, как при «не пройдёт в окно». 04.12 такой подогрев (8 ГБ) стоял головой, а старение сделало его «старшим классом».
    `--status` показывает то же решение, что и обгон (`bypass_state`): раньше строка «закрыт» считалась по одним минутам ожидания и врала при открытом по прогнозу обгоне.
    Такая задача и сама не стоит в очереди дольше timeout_min (30; `background_timeout_s`, T-20261204-29).
Переменные (для самопроверки и особых случаев): HEAVY_SLOT_DIR (замок и состояние, по умолчанию ~/.cache/remlab-heavy-slot —
одинаково в кроне и в сессии, не в репо), HEAVY_SLOT_LOG, HEAVY_SLOT_MEMINFO (подмена /proc/meminfo), HEAVY_SLOT_POLL (с, 30),
HEAVY_SLOT_REPORT (строка «ждёт» в журнал раз в N с, 300), HEAVY_SLOT_YIELD, HEAVY_SLOT_MAX_YIELDS, HEAVY_SLOT_SLOTS,
HEAVY_SLOT_RESERVE_GB, HEAVY_SLOT_HEAD_POLL, HEAVY_SLOT_SAMPLE, HEAVY_SLOT_LONG_S, HEAVY_SLOT_MEASURE_MIN_S,
HEAVY_SLOT_EFF_FLOOR_GB, HEAVY_SLOT_MEM_STUB (файл «метка ГБ» — подмена замера памяти дерева для самопроверки),
HEAVY_SLOT_BACKFILL_MIN, HEAVY_SLOT_PRIO, HEAVY_SLOT_PRIO_AGE_MIN, HEAVY_SLOT_PRIO_SLOTS, HEAVY_SLOT_CORES_BUDGET,
HEAVY_SLOT_LONG_NICE, HEAVY_SLOT_CPU_FACT, HEAVY_SLOT_CPU_WINDOW, HEAVY_SLOT_CPU_WARM, HEAVY_SLOT_CPU_MARGIN,
HEAVY_SLOT_BEAT, HEAVY_SLOT_BEAT_STALE, HEAVY_SLOT_LIVE_MIN_S, HEAVY_SLOT_HEAD_ETA, HEAVY_SLOT_HEAD_ETA_MIN, HEAVY_SLOT_CORES_OVERCOMMIT, HEAVY_SLOT_MAX_SLOTS, HEAVY_SLOT_PROCSTAT (подмена /proc/stat), HEAVY_SLOT_CPU_STUB (файл «метка
ядер» — подмена факта CPU дерева), HEAVY_SLOT_STATUS_CPU_S (своё окно `--status`, когда держатели замер ещё не написали; 0 — не ждать, по умолчанию).
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time

TIMEOUT_RC = 124


class SlotTimeout(Exception):
    pass


class SlotCancelled(SlotTimeout):
    """Ожидающего штатно отменили (`--cancel`, T-20261125-74): команда не запускалась. Наследник SlotTimeout — прежние вызывающие
    читают это как «слот не получен»."""


CANCEL_RC = 125                                 # как у `timeout`-семейства: 124 — не дождался, 125 — отменён


DISK_LOW_RC = 3                                   # T-20261123-35: свободно на / меньше порога (rules/dev-disk.json start_min_free_gb) — тяжёлое не стартует


def _disk_guard(label: str):
    """Сторож места перед слотом (`disk_guard.check`: ❗ в журнал и в Telegram, порог — правила). Нет модуля рядом (урезанная копия) — не мешаем.
    Отказ → DiskLow (в `run` — rc 3). `DISK_GUARD=0` в окружении выключает осознанно (уборка/перенос на HDD — сами освобождают место)."""
    try:
        import disk_guard as DG
    except ImportError:
        return
    DG.require(f'heavy-slot «{label}»')


def slot_dir() -> str:
    return os.path.expanduser(os.environ.get('HEAVY_SLOT_DIR') or '~/.cache/remlab-heavy-slot')


def log_path() -> str:
    return os.path.expanduser(os.environ.get('HEAVY_SLOT_LOG') or '~/remlab-logs/heavy-slot.log')


def _env_f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _meminfo(key: str) -> float:
    with open(os.environ.get('HEAVY_SLOT_MEMINFO') or '/proc/meminfo', encoding='ascii') as f:
        for ln in f:
            if ln.startswith(key + ':'):
                return int(ln.split()[1]) / 1048576
    raise RuntimeError(f'нет {key}')


def mem_available_gb() -> float:
    return _meminfo('MemAvailable')


def slots() -> int:
    """Число слотов (HEAVY_SLOT_SLOTS, по умолчанию 5 — владелец 11.11, T-20261111-07; меньше 1 — 1)."""
    return max(1, int(_env_f('HEAVY_SLOT_SLOTS', 5)))


def prio_slots() -> int:
    """РЕЗЕРВ ПРОБЫ (T-20261110-29): сколько слотов сверх `slots()` берут только билеты класса ≥ 1 (загрузка тура, «Обустроить») —
    HEAVY_SLOT_PRIO_SLOTS, по умолчанию 1; 0 — резерва нет. Допуск в резерв — как в дополнительный слот (по памяти по факту)."""
    return max(0, int(_env_f('HEAVY_SLOT_PRIO_SLOTS', 1)))


def remote_small(prio: int, own: float, cores: float) -> bool:
    """УДАЛЁННЫЙ ПЛАТНЫЙ ДРАЙВЕР (T-116/доп): билет класса ≥ HEAVY_SLOT_REMOTE_PRIO (2) с малой заявкой — порог ≤ HEAVY_SLOT_REMOTE_GB
    (1 ГБ) и ядер ≤ HEAVY_SLOT_REMOTE_CORES (1). Платит владелец за машину на стороне (Salad/RunPod), а локально драйвер почти ничего не
    ест: стоять ему в нашей очереди дольше, чем нужно по факту, — деньги и время зря (урок 703)."""
    return (prio >= int(_env_f('HEAVY_SLOT_REMOTE_PRIO', 2)) and own <= _env_f('HEAVY_SLOT_REMOTE_GB', 1.0)
            and cores <= _env_f('HEAVY_SLOT_REMOTE_CORES', 1.0))


def light_slots() -> int:
    """ЛЁГКИЕ ДЕРЖАТЕЛИ (T-20261124-19): сколько замков за обычными слотами и резервом — HEAVY_SLOT_LIGHT_SLOTS, по умолчанию 24."""
    return max(0, int(_env_f('HEAVY_SLOT_LIGHT_SLOTS', 24)))


def light_ids() -> list:
    """Номера замков лёгких держателей: сразу за all_slots() (обычные и резерв пробы их не считают)."""
    return list(range(all_slots() + 1, all_slots() + light_slots() + 1))


def fact_on() -> bool:
    """ЯДРА ПО ФАКТУ (T-20261112-75): HEAVY_SLOT_CPU_FACT (1); 0 — только по заявкам и не больше slots() слотов, как до T-75."""
    return _env_f('HEAVY_SLOT_CPU_FACT', 1) > 0


def max_slots() -> int:
    """Жёсткий верх обычных держателей (T-75): с допуском по факту — HEAVY_SLOT_MAX_SLOTS (8: на 3 больше прежних пяти; не
    30 мелких сразу; Codex советовал 6–7 до замеров), не меньше slots(); без него — slots(), как прежде."""
    if not fact_on():
        return slots()
    return max(slots(), int(_env_f('HEAVY_SLOT_MAX_SLOTS', 8)))


def all_slots() -> int:
    """Все слоты: обычные + резерв пробы (его держателей считают все — их доля памяти)."""
    return max_slots() + prio_slots()


def reserve_ids() -> list:
    """Номера слотов резерва пробы: сразу за slots() (как до T-75 — старая версия видит те же номера)."""
    return list(range(slots() + 1, slots() + prio_slots() + 1))


def regular_ids() -> list:
    """Номера обычных слотов: 1…slots(), а сверх них (T-75) — после резерва пробы, до all_slots()."""
    return list(range(1, slots() + 1)) + list(range(slots() + prio_slots() + 1, all_slots() + 1))


CORES_DEFAULT = 2.0                              # T-20261111-17: столько ядер считает задача без --cores (старые вызовы)


def cores_budget() -> float:
    """Бюджет ядер (T-20261111-17): HEAVY_SLOT_CORES_BUDGET, иначе ядер, доступных процессу (= `nproc`)."""
    v = os.environ.get('HEAVY_SLOT_CORES_BUDGET')
    if v:
        with contextlib.suppress(ValueError):
            return max(float(v), 0.0)
    try:
        return float(len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return float(os.cpu_count() or 1)


def cores_of(kv: dict) -> float:
    """Ядра из записи держателя/билета; нет поля (процесс старой версии) или мусор — CORES_DEFAULT."""
    try:
        return max(float(kv.get('cores') or CORES_DEFAULT), 0.0)
    except (TypeError, ValueError):
        return CORES_DEFAULT


def cores_env(cores: float) -> str:
    """Значение HEAVY_SLOT_CORES для команды (T-17/2): целое, не больше объявленного, не меньше 1 (воркеров 0 не бывает)."""
    return str(max(1, int(cores)))


def long_nice() -> int:
    """На сколько понижать приоритет долгой задачи (HEAVY_SLOT_LONG_NICE, 10)."""
    return int(_env_f('HEAVY_SLOT_LONG_NICE', 10))


def _nice_of(pid: int) -> int | None:
    """Фактический nice процесса (поле 19 /proc/pid/stat); нет процесса — None."""
    try:
        with open(f'/proc/{pid}/stat', encoding='utf-8', errors='replace') as f:
            return int(f.read().rsplit(')', 1)[1].split()[16])
    except (OSError, IndexError, ValueError):
        return None


_LONG_RE = re.compile(r'regress\.py|playwright|pnpm\s+(?:run\s+)?e2e')
_SCRIPT_EXT = ('.js', '.cjs', '.mjs', '.ts', '.py')


def _uses_playwright(cmd: list) -> str:
    """Скрипт из команды (первые 8 аргументов с расширением js/cjs/mjs/ts/py) подключает playwright → его имя, иначе ''."""
    for a in cmd[:8]:
        if a.endswith(_SCRIPT_EXT) and os.path.isfile(a):
            with contextlib.suppress(OSError):
                with open(a, encoding='utf-8', errors='replace') as f:
                    if 'playwright' in f.read(262144):
                        return a
    return ''


def long_auto(cmd: list) -> str:
    """Признак долгой задачи по команде (T-20261111-17) → пояснение или '': регресс разбора (`regress.py`), Playwright
    (`playwright`, `pnpm e2e`, скрипт, который подключает playwright)."""
    m = _LONG_RE.search(' '.join(cmd))
    if m:
        return f'в команде «{m.group(0)}»'
    s = _uses_playwright(cmd)
    return f'скрипт {os.path.basename(s)} подключает playwright' if s else ''


def cores_hint(cmd: list) -> tuple[float, str]:
    """Сколько ядер обычно берёт такая команда (T-17/2: без --cores обёртка берёт это значение) → (ядер, по чему);
    не знаю — (0, ''), тогда CORES_DEFAULT."""
    s = ' '.join(cmd)
    if 'regress.py' in s:
        m = re.search(r'(?:^|\s)(?:-j\s*|--jobs[\s=])(\d+)', s)
        k = int(m.group(1)) if m else 4
        return float(k), f'регрессу разбора -j {k}' + ('' if m else ', умолчание regress.py')
    if re.search(r'playwright|pnpm\s+(?:run\s+)?e2e', s) or _uses_playwright(cmd):
        return 6.0, 'Playwright: 3D без видеокарты рисует процессор, 6–7 ядер на страницу'
    if re.search(r'pytest', s) and not re.search(r'pnpm\s+(?:run\s+)?test\b|vitest', s):
        # замер 12.11 (T-75/2): pytest без xdist — 1,0 ядра (заявка 3 держала 2 ядра простоя); с `-n K` — K
        m = re.search(r'(?:^|\s)-n\s*(\d+)(?=\s|$)', s)
        if m:
            return float(m.group(1)), f'pytest -n {m.group(1)} (xdist)'
        return 1.0, 'pytest без xdist: замер 12.11 — 1,0 ядра'
    if re.search(r'pnpm\s+(?:run\s+)?test\b|vitest', s):
        # замер 11.11 (нагрузка 10–15): pnpm test — 638 с процессора за 245 с = 2,6 ядра в среднем, но vitest 2 пускает
        # до nproc − 1 = 14 процессов сразу (пик в начале) — поэтому vitest.config.ts берёт число воркеров из HEAVY_SLOT_CORES;
        # typecheck — 1,75 ядра (по умолчанию 2 хватает)
        return 3.0, 'pnpm test / vitest: замер 2,6 ядра в среднем, воркеры vitest — по HEAVY_SLOT_CORES'
    return 0.0, ''


def reserve_gb() -> float:
    """Запас при любом допуске: HEAVY_SLOT_RESERVE_GB (1 ГБ), но не меньше 10 % памяти (порог SIGTERM earlyoom)."""
    try:
        floor = 0.10 * _meminfo('MemTotal')
    except (OSError, RuntimeError):
        floor = 0.0
    return max(_env_f('HEAVY_SLOT_RESERVE_GB', 1.0), floor)


# ---------------------------------------------------------------- ядра по факту (T-20261112-75)

_HZ = os.sysconf('SC_CLK_TCK')


def cpu_window() -> float:
    """Окно замера занятости машины (HEAVY_SLOT_CPU_WINDOW, с, 20): не мгновенный снимок — всплеск в секунду не решает допуск."""
    return max(_env_f('HEAVY_SLOT_CPU_WINDOW', 20), 0.05)


def cpu_warm_s() -> float:
    """Сколько секунд после старта держатель «в разгоне» — считается по заявке (HEAVY_SLOT_CPU_WARM, по умолчанию окно + 10)."""
    return _env_f('HEAVY_SLOT_CPU_WARM', cpu_window() + 10)


def cpu_margin() -> float:
    """Запас ядер при допуске по факту (HEAVY_SLOT_CPU_MARGIN, 2 — совет Codex 12.11: чужая нагрузка вне очереди 2–5 ядер
    скачет)."""
    return max(_env_f('HEAVY_SLOT_CPU_MARGIN', 2), 0.0)


def cores_overcommit() -> float:
    """Верх суммы заявок держателей при допуске по факту — во столько раз больше бюджета (HEAVY_SLOT_CORES_OVERCOMMIT, 1,5;
    ≥ 1): 12.11 заявлено 14 при факте 7,5 (×1,9) — 1,5 берёт большую часть простоя, но если допущенные по простою разом
    разгонятся, нагрузка не выше 1,5 на ядро (совет Codex: 1,25–1,5 до замеров)."""
    return max(_env_f('HEAVY_SLOT_CORES_OVERCOMMIT', 1.5), 1.0)


def legacy_top() -> int:
    """Последний номер слота, который видит версия до T-75 (обычные + резерв пробы); дальше — новые слоты."""
    return slots() + prio_slots()


def _holders_sig(d: str, n: int) -> tuple:
    """Снимок записей держателей (слот, pid, стадия, старт) — дёшево: голова сверяет его под `queue.lock` перед записью
    своей (T-75/2), чтобы не пройти по состоянию, которое сменил одновременный обгон."""
    out = []
    for j in range(1, n + 1):
        h = _read_kv(_holder_file(d, j)) or {}
        out.append((j, h.get('pid'), h.get('stage'), h.get('run_t') or h.get('since')))
    return tuple(out)


def _legacy_waiting(d: str, live: list) -> bool:
    """ПЕРЕХОД (T-75, совет Codex): ждёт ли процесс версии до T-75 — билет без `v` (заместитель старой версии — тоже) или
    держатель слота 1 без `v`, ещё ждущий память. Он держателей слотов сверх `legacy_top()` не видит ни по памяти, ни по
    ядрам — пока он ждёт, новые слоты не выдаются (слоты 1…6 — как прежде)."""
    if any(not kv.get('v') for _, _, kv in live):
        return True
    h = _read_kv(_holder_file(d, 1)) or {}
    return bool(h) and not h.get('v') and h.get('stage') == 'память' and is_held(1)


def _procstat() -> tuple[int, int, int] | None:
    """(всего тиков, простоя тиков — idle+iowait, ядер) из /proc/stat (HEAVY_SLOT_PROCSTAT — подмена); не прочитать — None."""
    try:
        with open(os.environ.get('HEAVY_SLOT_PROCSTAT') or '/proc/stat', encoding='ascii') as f:
            lines = f.read().splitlines()
        a = lines[0].split()
        if a[0] != 'cpu':
            return None
        v = [int(x) for x in a[1:9]]                # user nice system idle iowait irq softirq steal (guest — уже в user)
        return sum(v), v[3] + v[4], sum(1 for ln in lines if re.match(r'cpu\d', ln)) or 1
    except (OSError, IndexError, ValueError):
        return None


class _CpuWin:
    """Скользящее окно занятости машины: замер /proc/stat не чаще раза в 0,2 с; занято = ядер × (1 − Δпростоя / Δвсего) между
    самым свежим замером и самым старым, что не моложе окна. История короче окна — None (тогда допуск по заявкам)."""

    def __init__(self):
        self.s: list = []
        self.lock = threading.Lock()                # замер держателя (поток) и допуск (основной поток) — в одном процессе

    def sample(self) -> None:
        now = time.time()
        with self.lock:
            if self.s and now - self.s[-1][0] < 0.2:
                return
            v = _procstat()
            if v is None:
                return
            w = cpu_window()
            if self.s and (v[0] < self.s[-1][1] or now - self.s[-1][0] > 2 * w):
                self.s.clear()                      # счётчики сброшены (подмена) или долгая пауза без замеров (питон звал
                #                                     слот снова после тела) — среднее за паузу не годится, окно заново
            self.s.append((now, *v))
            while len(self.s) > 2 and now - self.s[1][0] >= w:
                self.s.pop(0)

    def busy(self, win: float | None = None) -> tuple[float, float] | None:
        """→ (занято ядер, окно с) или None. `win` — своё окно короче обычного (только для `--status`)."""
        self.sample()
        w = cpu_window() if win is None else win
        with self.lock:
            if len(self.s) < 2:
                return None
            t0, a0, i0, _ = self.s[0]
            t1, a1, i1, nc = self.s[-1]
            if t1 - t0 < w * 0.95 or a1 <= a0:
                return None
            return nc * (1 - (i1 - i0) / (a1 - a0)), t1 - t0


_CPU = _CpuWin()


def log(label: str, msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {label} pid={os.getpid()} {msg}\n"
    try:                                          # журнал не должен ронять прогон (стенд паритета запрещает запись вне себя)
        p = log_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'a', encoding='utf-8') as f:
            f.write(line)
    except OSError as e:
        sys.stderr.write(f'heavy-slot: журнал недоступен ({e.__class__.__name__}): {line}')


def _write_kv(path: str, d: dict) -> None:
    tmp = f'{path}.tmp-{os.getpid()}-{threading.get_ident()}'     # поток замера и основной — не в один файл (T-75)
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(''.join(f'{k}={str(v).replace(chr(10), " ")}\n' for k, v in d.items()))
    os.replace(tmp, path)


def _read_kv(path: str) -> dict | None:
    try:
        with open(path, encoding='utf-8') as f:
            return dict(ln.rstrip('\n').split('=', 1) for ln in f if '=' in ln)
    except OSError:
        return None


def _num(x) -> str:
    """Число из записи «как есть» без лишних нулей (6.0 → 6); не число — как есть."""
    try:
        return f'{float(x):g}'
    except (TypeError, ValueError):
        return str(x)


def _sec(x: float) -> str:
    return f'{x:.1f}' if x < 10 else str(round(x))


def _unlink(path: str) -> None:
    with contextlib.suppress(OSError):
        os.unlink(path)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _ppid(pid: int) -> int:
    try:
        with open(f'/proc/{pid}/stat', encoding='utf-8', errors='replace') as f:
            return int(f.read().rsplit(')', 1)[1].split()[1])      # имя процесса может быть с пробелами и скобками
    except (OSError, IndexError, ValueError):
        return 0


def _ancestors(pid: int | None = None) -> list:
    out, p = [], pid or os.getpid()
    while p > 1 and p not in out:
        out.append(p)
        p = _ppid(p)
    return out


def _related(me: int | None, pid: int) -> bool:
    """Тот же процесс, его предок или потомок (T-20261125-90/2: служба держит warm-prep и сама же ждёт заказ — одна память; её собственная бронь не считается против неё)."""
    if not me or not pid:
        return False
    return me == pid or pid in _ancestors(me) or me in _ancestors(pid)


def _starttime(pid: int) -> str:
    """Время старта процесса (поле 22 /proc/pid/stat) — чтобы чужой процесс с тем же pid не «оживил» умерший билет."""
    try:
        with open(f'/proc/{pid}/stat', encoding='utf-8', errors='replace') as f:
            return f.read().rsplit(')', 1)[1].split()[19]
    except (OSError, IndexError):
        return ''


@contextlib.contextmanager
def _qlock(d: str):
    """Отдельный короткий замок на выдачу и разбор билетов (слот — `slot.lock`, его держат долго)."""
    fd = os.open(os.path.join(d, 'queue.lock'), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _next_seq(d: str) -> int:
    """Следующий номер билета (вызывать под `_qlock`)."""
    try:
        with open(os.path.join(d, 'seq'), encoding='ascii') as f:
            n = int(f.read().strip() or 0) + 1
    except (OSError, ValueError):
        n = 1
    with open(os.path.join(d, 'seq.tmp'), 'w', encoding='ascii') as f:
        f.write(str(n))
    os.replace(os.path.join(d, 'seq.tmp'), os.path.join(d, 'seq'))
    return n


def _take_ticket(d: str, me: dict, keep: int | None = None) -> str:
    """Билет в конец очереди: следующий номер из `seq`, файл `wait/<номер>-<pid>`. `keep` — вернуться со СВОИМ прежним номером
    (держатель отдал слот старшему классу, не дождавшись памяти: место среди равных за ним)."""
    with _qlock(d):
        _tickets(d, clean=True)                   # пришедшие раньше без билета — получают его до меня
        n = keep if keep else _next_seq(d)
        p = os.path.join(d, 'wait', f'{n:08d}-{os.getpid()}')
        _write_kv(p, dict(me, ticket=n, start=_starttime(os.getpid()), stage='очередь', beat=1))
    return p


def _old_waiters(w: str, files: list) -> dict:
    """Живые ожидающие старой версии (`wait/<pid>` без номера): {pid: запись}."""
    out = {}
    for f in files:
        if not f.isdigit():
            continue
        kv = _read_kv(os.path.join(w, f))
        if kv and _alive(int(f)):
            out[int(f)] = kv
    return out


def _is_ticket(f: str) -> bool:
    """Имя билета: `<номер>-<pid>`, заместитель — `<номер>_<pid>` (версия T-57/2 имена без «-» пропускает, поэтому
    заместитель её ожидающих не держит: снять устаревший заместитель она не умеет)."""
    return '.tmp' not in f and f[:8].isdigit() and f[8:9] in ('-', '_')


def beat_s() -> float:
    """Как часто ожидающий обновляет время файла своего билета (HEAVY_SLOT_BEAT, с, 10)."""
    return _env_f('HEAVY_SLOT_BEAT', 10)


def beat_stale_s() -> float:
    """Живой по pid, но не бьющийся дольше этого (HEAVY_SLOT_BEAT_STALE, с, 120) билет — мёртвый; ≤ 0 — не снимать."""
    return _env_f('HEAVY_SLOT_BEAT_STALE', 120)


def _beat_stale(path: str) -> bool:
    lim = beat_stale_s()
    if lim <= 0:
        return False
    try:
        return time.time() - os.stat(path).st_mtime > lim
    except OSError:
        return False


def _cancel_mark(d: str, pid) -> str:
    return os.path.join(d, 'cancel', str(pid))


def _cancelled(d: str, pid: int | None = None) -> bool:
    """Меня отменили (`--cancel`)? Метка несёт время старта процесса — метка на прежнего владельца того же pid не считается."""
    pid = pid or os.getpid()
    kv = _read_kv(_cancel_mark(d, pid))
    return bool(kv) and kv.get('start', '') in ('', _starttime(pid))


def _mark_cancel(d: str, pid: int) -> None:
    os.makedirs(os.path.join(d, 'cancel'), exist_ok=True)
    _write_kv(_cancel_mark(d, pid), {'pid': pid, 'start': _starttime(pid), 'by': os.getpid(), 'at': int(time.time())})


PRIO_MAX = 3                                     # 0 обычный · 1 загрузка тура · 2 «Обустроить» (T-20261109-31) · 3 заказ покупателя «Фото по кнопке» (T-20261125-90)
AGE_CLASS = 2                                    # старение (защита от голодания) поднимает до 2, как до T-90: заказ покупателя (3) старением не становится


def prio_clamp(x) -> int:
    """Класс приоритета в границах 0…PRIO_MAX; не число — 0 (обычный)."""
    try:
        return min(max(int(x), 0), PRIO_MAX)
    except (TypeError, ValueError):
        return 0


def prio_env() -> int:
    """Класс по умолчанию — из HEAVY_SLOT_PRIO (ставит воркер пробы своим стадиям); нет — 0."""
    return prio_clamp(os.environ.get('HEAVY_SLOT_PRIO') or 0)


def prio_age_s() -> float:
    """Старение (защита от голодания): ждущий дольше HEAVY_SLOT_PRIO_AGE_MIN (мин, 30) — старший класс; ≤ 0 — без старения."""
    return _env_f('HEAVY_SLOT_PRIO_AGE_MIN', 30) * 60


def _cls(kv: dict, now: float, age: float) -> int:
    """Действующий класс записи: `prio`; ждёт дольше `age` — старший (по `since` — начало ожидания всего вызова: уступка
    и новый билет срок не обнуляют)."""
    p = prio_clamp(kv.get('prio') or 0)
    if age > 0 and p < AGE_CLASS:
        with contextlib.suppress(TypeError, ValueError):
            if now - float(kv.get('since') or now) >= age:
                p = AGE_CLASS
    return p


def _rank(kv: dict, n: int, now: float, age: float) -> tuple:
    """Ключ порядка выдачи: (−класс, номер билета)."""
    return -_cls(kv, now, age), n


def _outranked(d: str, me: dict) -> dict | None:
    """Ожидающий СТАРШЕГО класса, чем мой (держатель слота 1, ещё ждущий память), — ему слот отдаётся сразу (T-20261109-31)."""
    now, age = time.time(), prio_age_s()
    mine = _cls(me, now, age)
    if mine >= PRIO_MAX:
        return None
    for _, _, kv in _tickets(d):
        if str(kv.get('pid')) != str(me.get('pid')) and _cls(kv, now, age) > mine:
            return kv
    return None


def _tickets(d: str, clean: bool = False) -> list:
    """Живые билеты по порядку: [(номер, путь, запись)]. clean (вызывать под `_qlock`) — убрать билеты умерших и выдать
    билет-заместитель в конец ожидающим без билета (старая версия, `wait/<pid>`). Заместитель жив, пока лежит тот же
    `wait/<pid>` (то же `since`): старый взял слот / ушёл / вернулся заново — заместитель снимается."""
    out = []
    w = os.path.join(d, 'wait')
    files = sorted(os.listdir(w))
    old = _old_waiters(w, files)
    covered = set()
    for f in files:
        if not _is_ticket(f):
            continue
        p = os.path.join(w, f)
        kv = _read_kv(p)
        try:
            pid = int((kv or {}).get('pid', ''))
        except ValueError:
            pid = 0
        alive = bool(kv and pid and _alive(pid) and kv.get('start', '') == _starttime(pid))
        if alive and kv.get('beat') == '1' and _beat_stale(p):
            alive = False                         # жив по pid, но не бьётся (завис/остановлен) — для очереди мёртв (T-20261125-74)
        if alive and kv.get('proxy') == '1':
            alive = pid in old and old[pid].get('since') == kv.get('since_old') and pid not in covered
        if alive:
            out.append((int(f[:8]), p, kv))
            if kv.get('proxy') == '1':
                covered.add(pid)
        elif clean and kv is not None:
            _unlink(p)
    if clean:
        for pid, kv in sorted(old.items(), key=lambda x: x[1].get('since', '')):
            st = _starttime(pid)
            if pid in covered or not st:
                continue
            n = _next_seq(d)
            p = os.path.join(w, f'{n:08d}_{pid}')
            rec = {k: str(v) for k, v in dict(kv, ticket=n, start=st, proxy=1, since_old=kv.get('since', ''),
                                             stage='очередь').items()}
            _write_kv(p, rec)
            out.append((n, p, rec))
    now, age = time.time(), prio_age_s()
    out.sort(key=lambda x: _rank(x[2], x[0], now, age))   # порядок выдачи: класс, потом приход (T-20261109-31)
    if clean:
        _mark_head(d, out)
    return out


def _head_path(d: str) -> str:
    return os.path.join(d, 'head')


def _mark_head(d: str, live: list) -> None:
    """Метка «кто первый и с какого момента» (T-79; вызывать под `_qlock`): сменился первый билет — новое время."""
    hp = _head_path(d)
    first = os.path.basename(live[0][1]) if live else ''
    cur = _read_kv(hp) or {}
    if cur.get('ticket') == first:
        return
    if first:
        _write_kv(hp, {'ticket': first, 'since': f'{time.time():.3f}', 'label': live[0][2].get('label', '?')})
    else:
        _unlink(hp)


def backfill_s() -> float:
    """Сколько голова может ждать, пока её обгоняют (HEAVY_SLOT_BACKFILL_MIN, мин, 20) → с; ≤ 0 — обгона нет."""
    return _env_f('HEAVY_SLOT_BACKFILL_MIN', 20) * 60


def _head_wait(d: str, live: list, now: float | None = None) -> tuple[str, float]:
    """Голова и сколько она ждёт головой → (метка, с); головы нет — ('', 0). Голова — первый живой билет (с момента, как
    стал первым: метка `head`) и держатель слота 1, ждущий память (с начала ожидания памяти); из двух — кто ждёт дольше."""
    now = time.time() if now is None else now
    best = ('', 0.0)
    h = _read_kv(_holder_file(d, 1)) or {}
    if h.get('stage') == 'память' and is_held(1):
        with contextlib.suppress(KeyError, ValueError):
            best = (h.get('label', '?'), now - float(h['since']))
    if live:
        m = _read_kv(_head_path(d)) or {}
        t = 0.0
        if m.get('ticket') == os.path.basename(live[0][1]):
            with contextlib.suppress(KeyError, ValueError):
                t = max(now - float(m['since']), 0.0)
        # T-162: отсчёт — от ПРИХОДА процесса в очередь (`since` билета не меняется ни уступкой, ни новым билетом), а не от момента, как билет
        # стал первым: метка `head` обнуляется при каждой смене первого (пришёл старший класс, обогнал и ушёл — прежняя голова снова первая
        # «с нуля»), и при потоке мелких окно обгона не закрывалось никогда — большая задача (порог 8,5) стояла 94 мин при «ждёт 11 мин из 20»
        with contextlib.suppress(KeyError, ValueError, TypeError):
            t = max(t, now - float(live[0][2]['since']))
        if not best[0] or t > best[1]:
            best = (live[0][2].get('label', '?'), t)
    return best


def _my_turn(d: str, ticket: str) -> bool:
    with _qlock(d):
        live = _tickets(d, clean=True)
    return bool(live) and live[0][1] == ticket


def _fits_now(d: str, ticket_pid: int, room: float, croom: float = float('inf'), min_cls: int = 0) -> dict | None:
    """Ожидающий (не я), которому памяти хватает уже сейчас (его порог ≤ room — свободно минус доля других держателей и
    запас, без других — просто свободно; я — держатель слота 1 — уступаю и не считаюсь), — ради него держатель уступает.
    Ядра (T-20261111-17): его ядра ≤ croom (бюджет минус ядра других держателей), класс ≥ 1 бюджет ядер не ждёт.
    min_cls (T-20261125-90): ожидающий класса ниже — не в счёт (держатель старшего класса не уступает младшему)."""
    now, age = time.time(), prio_age_s()
    for _, _, kv in _tickets(d):
        try:
            if _cls(kv, now, age) < min_cls:
                continue
            if (int(kv['pid']) != ticket_pid and float(kv.get('eff_gb') or kv.get('min_gb', 1e9)) <= room
                    and (cores_of(kv) <= croom or prio_clamp(kv.get('prio') or 0) >= 1)):
                return kv
        except (KeyError, ValueError):
            continue
    return None


def _lock_file(k: int = 1) -> str:
    """Замок слота k: первый — `slot.lock` (общий со старой версией), дальше `slot<k>.lock`."""
    d = slot_dir()
    os.makedirs(os.path.join(d, 'wait'), exist_ok=True)
    return os.path.join(d, 'slot.lock' if k == 1 else f'slot{k}.lock')


def _holder_file(d: str, k: int) -> str:
    return os.path.join(d, 'holder' if k == 1 else f'holder{k}')


def is_held(k: int = 1) -> bool:
    """Занят ли замок слота k сейчас (пробная попытка взять и сразу отпустить)."""
    fd = os.open(_lock_file(k), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def _nested() -> int | None:
    """Слот уже у предка (команда под слотом сама зовёт слот) — не ждать самого себя."""
    try:
        pid = int(os.environ.get('HEAVY_SLOT_HELD', ''))
    except ValueError:
        return None
    return pid if pid in _ancestors() and any(is_held(k) for k in range(1, all_slots() + light_slots() + 1)) else None


def _noslot_parent() -> int | None:
    """Предок пущен с `--no-slot` (исключение по слову ведущего, T-20261106-97) — вложенные шаги его команды тоже без очереди.
    Признак — `HEAVY_SLOT_NOSLOT` = pid обхода; чужой процесс с тем же env, но не потомок, — ждёт как обычно."""
    try:
        pid = int(os.environ.get('HEAVY_SLOT_NOSLOT', ''))
    except ValueError:
        return None
    return pid if pid in _ancestors() else None


# ---------------------------------------------------------------- замер памяти дерева процессов и порог по замеру (T-74)

_PAGE = os.sysconf('SC_PAGE_SIZE')
_TYPES = ('build', 'live', 'cutout', 'exam', 'parity')      # порядок важен: «parity-hall-exam» — экзамен


def task_type(label: str) -> str:
    """Тип задачи по метке: build / live / cutout / exam / parity; иначе метка без номера задачи (`t51-look` → `look`)."""
    s = label.lower()
    for t in _TYPES:
        if t in s:
            return t
    s2 = re.sub(r'^t\d+(-\d+)?[-_]', '', s)
    h2 = re.sub(r'[-_](?=[0-9a-f]*\d)[0-9a-f]{6,}$', '', s2)         # T-20261125-90/2: хеш заказа (`photo-render-abfc0fd5`) — не часть типа, иначе замеры типа не копятся (у каждого заказа свой «тип»)
    s2 = h2 if h2 != s2 else re.sub(r'[-_]?\d+$', '', s2)             # хвост снимается ОДИН раз: хеш или цифры (`t2487-C5-06-455399389` → `c5-06`, как до правки)
    return s2 or s


def _mem_stub(label: str, env: str = 'HEAVY_SLOT_MEM_STUB') -> float | None:
    """Самопроверка: HEAVY_SLOT_MEM_STUB — файл строк «метка ГБ» (последняя строка метки побеждает); HEAVY_SLOT_CPU_STUB —
    так же «метка ядер» (факт CPU дерева, T-75)."""
    p = os.environ.get(env)
    if not p:
        return None
    v = None
    with contextlib.suppress(OSError):
        for ln in open(p, encoding='utf-8'):
            a = ln.split()
            if len(a) == 2 and a[0] == label:
                with contextlib.suppress(ValueError):
                    v = float(a[1])
    return v


def _proc_mem(pid: int) -> tuple[int, int]:
    """(PSS, RSS) процесса в байтах; PSS не прочитать — RSS за обе; процесса нет — (0, 0)."""
    try:
        with open(f'/proc/{pid}/statm', encoding='ascii') as f:
            rss = int(f.read().split()[1]) * _PAGE
    except (OSError, IndexError, ValueError):
        return 0, 0
    try:
        with open(f'/proc/{pid}/smaps_rollup', encoding='ascii') as f:
            for ln in f:
                if ln.startswith('Pss:'):
                    return int(ln.split()[1]) * 1024, rss
    except (OSError, IndexError, ValueError):
        pass
    return rss, rss


def tree_mem(pid: int, label: str = '') -> tuple[float, float]:
    """Память всего дерева процессов pid сейчас → (PSS ГБ, RSS ГБ). Процесса нет — (0, 0)."""
    stub = _mem_stub(label)
    if stub is not None:
        return stub, stub
    if not pid or not _alive(pid):
        return 0.0, 0.0
    pss, rss = 0, 0
    for p in _tree_pids(pid):
        a, b = _proc_mem(p)
        pss, rss = pss + a, rss + b
    return pss / 2**30, rss / 2**30


_KIDS: list = [0.0, {}]                          # (время, {родитель: [дети]}) — один обход /proc на все деревья за 0,5 с


def _tree_pids(pid: int) -> set:
    """pid и все его потомки сейчас (карта родителей — общая на 0,5 с: допуск считает деревья всех держателей подряд, с T-75
    держателей до 8 — обход /proc на каждого стоил бы процессора самой очереди)."""
    now = time.time()
    if now - _KIDS[0] > 0.5:
        kids: dict = {}
        for p in os.listdir('/proc'):
            if p.isdigit():
                kids.setdefault(_ppid(int(p)), []).append(int(p))
        _KIDS[:] = [now, kids]
    kids = _KIDS[1]
    todo, seen = [pid], set()
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        todo.extend(kids.get(p, ()))
    return seen


def tree_cpu_ticks(pid: int) -> int:
    """CPU дерева процессов pid в тиках: utime+stime+cutime+cstime живых (умерший потомок, которого дождался родитель из дерева,
    уходит в cutime родителя — разность между замерами остаётся честной). Процесса нет — 0."""
    tot = 0
    for p in _tree_pids(pid):
        try:
            with open(f'/proc/{p}/stat', encoding='utf-8', errors='replace') as f:
                tot += sum(int(x) for x in f.read().rsplit(')', 1)[1].split()[11:15])
        except (OSError, IndexError, ValueError):
            continue
    return tot


def _peaks_path(d: str) -> str:
    return os.path.join(d, 'peaks.tsv')


_PEAK_COLS = ('ts', 'type', 'label', 'peak_gb', 'peak_rss_gb', 'hold_s', 'min_gb', 'eff_gb')


def _peaks(d: str) -> list:
    """Замеры из `peaks.tsv` → [{ts, type, label, peak_gb, peak_rss_gb, hold_s, min_gb, eff_gb}] (числа — float)."""
    out = []
    with contextlib.suppress(OSError):
        for ln in open(_peaks_path(d), encoding='utf-8'):
            a = ln.rstrip('\n').split('\t')
            if len(a) != len(_PEAK_COLS) or a[0] == 'ts':
                continue
            r = dict(zip(_PEAK_COLS, a))
            try:
                for k in _PEAK_COLS[3:]:
                    r[k] = float(r[k])
            except ValueError:
                continue
            out.append(r)
    return out


def _counted(rows: list, typ: str) -> list:
    """Засчитанные замеры типа: держание ≥ HEAVY_SLOT_MEASURE_MIN_S (упавший за секунды прогон пика не показал), последние 10."""
    min_s = _env_f('HEAVY_SLOT_MEASURE_MIN_S', 30)
    mc = measure_cfg()
    if typ in mc['short_types']:
        min_s = min(min_s, mc['short_min_s'])      # T-20261125-90/2: короткие по природе шаги (заказ «Фото по кнопке» держит слот 1–2 с) — пик виден и за секунду
    return [r for r in rows if r['type'] == typ and r['hold_s'] >= min_s][-10:]


def eff_mult(n: int) -> float:
    """Множитель к наибольшему пику по числу засчитанных замеров (T-91): 0 — нет замера; 1–2 — 2,0 (запас на разброс:
    по peaks.tsv 06.11 следующий прогон типа доходил до 1,80× первого пика — gates, 1,53× — build); 3+ — 1,5."""
    return 0.0 if n < 1 else (2.0 if n < 3 else 1.5)


def eff_threshold(d: str, typ: str, declared: float, rows: list | None = None) -> tuple[float, str]:
    """Эффективный порог (T-91: с 1 засчитанного замера типа): min(объявленный, max(k × наибольший пик, пол)), k — `eff_mult`
    (1–2 замера — 2,0; 3+ — 1,5); замеров нет — объявленный. → (ГБ, пояснение — пусто, если порог не изменился)."""
    c = _counted(_peaks(d) if rows is None else rows, typ)
    k = eff_mult(len(c))
    if not k:
        return declared, ''
    peak = max(r['peak_gb'] for r in c)
    eff = min(declared, max(k * peak, _env_f('HEAVY_SLOT_EFF_FLOOR_GB', 0.5)))
    if eff >= declared:
        return declared, ''
    return eff, (f'порог по замеру: объявлен {declared:g}, тип {typ}, замеров {len(c)}, наибольший пик {peak:.2f} ГБ × {k:g} '
                 f'→ {eff:.2f}')


def _record(d: str, typ: str, label: str, peak: float, peak_rss: float, hold: float, declared: float, eff: float) -> None:
    p = _peaks_path(d)
    try:
        new = not os.path.exists(p)
        with open(p, 'a', encoding='utf-8') as f:
            if new:
                f.write('\t'.join(_PEAK_COLS) + '\n')
            f.write('\t'.join([time.strftime('%Y-%m-%d %H:%M:%S'), typ, label, f'{peak:.3f}', f'{peak_rss:.3f}',
                               f'{hold:.1f}', f'{declared:g}', f'{eff:.3f}']) + '\n')
    except OSError as e:
        sys.stderr.write(f'heavy-slot: замер не записан ({e.__class__.__name__})\n')


# ---------------------------------------------------------------- ПЕРЕБОР: держатель взял сильно больше заявки (T-20261124-14)

OVERRUN_DEFAULTS = {'factor': 2.0, 'min_excess_gb': 1.0, 'declared_floor_gb': 0.5, 'rec_margin': 1.15, 'repeat_x': 1.5}
RULES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scout', 'rules', 'heavy-slot.json')


LIVE_DEFAULTS = {'min_s': 600.0, 'factor': 2.0, 'floor_gb': 0.5}
HEAD_DEFAULTS = {'by_eta': 1.0, 'eta_max_min': 20.0}
PRIO_DEFAULTS = {'order_class': 3.0, 'hold_min_prio': 1.0, 'hold_max_wait_min': 30.0, 'driver_warn_s': 60.0}


def _rules_section(name: str, defaults: dict) -> dict:
    cfg = dict(defaults)
    try:
        with open(os.environ.get('HEAVY_SLOT_RULES') or RULES_FILE, encoding='utf-8') as f:
            cfg.update({k: float(v) for k, v in (json.load(f).get(name) or {}).items() if k in cfg})
    except (OSError, ValueError, AttributeError):
        pass
    return cfg


MEASURE_DEFAULTS = {'short_min_s': 1.0}


def measure_cfg() -> dict:
    """ЗАМЕР КОРОТКИХ ШАГОВ (T-20261125-90/2) — `rules/heavy-slot.json` → `measure`: types — типы, чей замер засчитывается от short_min_s секунд (а не от HEAVY_SLOT_MEASURE_MIN_S, 30 с);
    у них держание по природе секунды (заказ покупателя `photo-render`: 1–2 с при пике 1,3–1,5 ГБ, а заявка 8 ГБ). Без этого порог по замеру (T-91) для них не включался никогда."""
    cfg = _rules_section('measure', MEASURE_DEFAULTS)
    types = ['photo-render']
    try:
        with open(os.environ.get('HEAVY_SLOT_RULES') or RULES_FILE, encoding='utf-8') as f:
            t = (json.load(f).get('measure') or {}).get('types')
        if isinstance(t, list):
            types = [str(x) for x in t]
    except (OSError, ValueError, AttributeError):
        pass
    cfg['short_types'] = set(types)
    cfg['short_min_s'] = _env_f('HEAVY_SLOT_MEASURE_SHORT_S', cfg['short_min_s'])
    return cfg


def live_cfg() -> dict:
    """ДОЛЯ ДОЛГОГО ДЕРЖАТЕЛЯ ПО ЖИВОМУ ПИКУ (T-20261125-74, А) — `rules/heavy-slot.json` → `live_share`: держит ≥ min_s секунд (HEAVY_SLOT_LIVE_MIN_S
    перебивает; ≤ 0 — выключено) — его доля у других = max(factor × живой пик, floor_gb) − память сейчас, а не заявка `--min-gb`."""
    cfg = _rules_section('live_share', LIVE_DEFAULTS)
    cfg['min_s'] = _env_f('HEAVY_SLOT_LIVE_MIN_S', cfg['min_s'])
    return cfg


def head_cfg() -> dict:
    """ОБГОН ГОЛОВЫ ПО ПРОГНОЗУ (T-20261125-74, Б) — `rules/heavy-slot.json` → `head_guard`: by_eta ≥ 1 — защита головы закрывает обгон, только если голова
    по замерам пройдёт в ближайшие eta_max_min минут (HEAVY_SLOT_HEAD_ETA_MIN перебивает; HEAVY_SLOT_HEAD_ETA=0 — как до T-74: закрыт всегда)."""
    cfg = _rules_section('head_guard', HEAD_DEFAULTS)
    cfg['by_eta'] = _env_f('HEAVY_SLOT_HEAD_ETA', cfg['by_eta'])
    cfg['eta_max_min'] = _env_f('HEAVY_SLOT_HEAD_ETA_MIN', cfg['eta_max_min'])
    return cfg


BACKGROUND_DEFAULTS = {'close_max_min': 30.0, 'timeout_min': 30.0}


def background_cfg() -> dict:
    """ФОНОВАЯ ГОЛОВА (T-20261204-28) — `rules/heavy-slot.json` → `background`: types — типы задач, результата которых прямо сейчас никто не ждёт (подогрев `warm-prep`);
    close_max_min — дольше стольких минут ожидания такая голова обгон не закрывает (0 — не закрывает никогда). HEAVY_SLOT_BG_CLOSE_MAX_MIN перебивает.
    timeout_min — дольше стольких минут такая задача в очереди не стоит (`background_timeout_s`; HEAVY_SLOT_BG_TIMEOUT_MIN перебивает)."""
    cfg = _rules_section('background', BACKGROUND_DEFAULTS)
    types = ['warm-prep']
    try:
        with open(os.environ.get('HEAVY_SLOT_RULES') or RULES_FILE, encoding='utf-8') as f:
            t = (json.load(f).get('background') or {}).get('types')
        if isinstance(t, list):
            types = [str(x) for x in t]
    except (OSError, ValueError, AttributeError):
        pass
    cfg['types'] = set(types)
    cfg['close_max_min'] = _env_f('HEAVY_SLOT_BG_CLOSE_MAX_MIN', cfg['close_max_min'])
    cfg['timeout_min'] = _env_f('HEAVY_SLOT_BG_TIMEOUT_MIN', cfg['timeout_min'])
    return cfg


def background_timeout_s(label: str) -> float | None:
    """Сколько фоновой задаче (тип метки из `background.types`) стоять в очереди → секунды; не фоновая или предел ≤ 0 — None (ждать без срока)."""
    cfg = background_cfg()
    return cfg['timeout_min'] * 60 if task_type(label) in cfg['types'] and cfg['timeout_min'] > 0 else None


def prio_cfg() -> dict:
    """ПРИОРИТЕТ ЗАКАЗА И ГОЛОВА СТАРШЕГО КЛАССА (T-20261125-90) — `rules/heavy-slot.json` → `priority`: order_class — класс заказа покупателя («Фото по кнопке»);
    hold_min_prio — голова этого класса и выше не обгоняется младшими (0 — выключено); hold_max_wait_min — сколько держим обгон закрытым; driver_warn_s — с какого держания
    предупреждать о драйвере с тяжёлой бронью. Перебивают: HEAVY_SLOT_ORDER_CLASS, HEAVY_SLOT_HOLD_PRIO, HEAVY_SLOT_HOLD_MAX_MIN, HEAVY_SLOT_DRIVER_WARN_S."""
    cfg = _rules_section('priority', PRIO_DEFAULTS)
    for key, env in (('order_class', 'HEAVY_SLOT_ORDER_CLASS'), ('hold_min_prio', 'HEAVY_SLOT_HOLD_PRIO'),
                     ('hold_max_wait_min', 'HEAVY_SLOT_HOLD_MAX_MIN'), ('driver_warn_s', 'HEAVY_SLOT_DRIVER_WARN_S')):
        cfg[key] = _env_f(env, cfg[key])
    return cfg


def order_class() -> int:
    """Класс заказа покупателя (`rules/heavy-slot.json` → `priority.order_class`, 3): его ставит `render_exec` вместо литерала — число живёт в правилах."""
    return prio_clamp(int(prio_cfg()['order_class']))


def _head_kv(d: str, live: list, who: str) -> dict:
    """Запись головы: держатель слота 1, ждущий память (метка `who`), иначе первый живой билет."""
    h1 = _read_kv(_holder_file(d, 1)) or {}
    if h1.get('stage') == 'память' and h1.get('label') == who and is_held(1):
        return h1
    return live[0][2] if live else {}


def bypass_state(d: str, n: int, live: list, who: str, waited: float, mcls: int, res_only: bool = False) -> tuple[str, str]:
    """ОДНО решение обгона — для `backfill()` и для `--status` (T-20261204-28: `--status` писал «обгон закрыт» по одним минутам ожидания, а настоящий обгон по прогнозу был открыт).
    Для ожидающего класса mcls при голове `who`, ждущей `waited` секунд → (код, пояснение):
    senior — закрыт для младших: голова старшего класса копит память; closed — закрыт защитой головы; open — окно HEAVY_SLOT_BACKFILL_MIN не вышло (или свободен только резерв пробы);
    open_eta — открыт: голова по замерам не пройдёт в окно; open_bg — открыт: фоновая голова ждёт дольше своего предела."""
    hkv = _head_kv(d, live, who)
    bg = background_cfg()
    typ = hkv.get('type') or task_type(who)
    if typ in bg['types'] and waited >= bg['close_max_min'] * 60:
        return 'open_bg', f"фоновая задача «{typ}» (результата никто не ждёт) закрывает обгон не дольше {bg['close_max_min']:g} мин"
    lim, pc = backfill_s(), prio_cfg()
    hcls = _cls(hkv, time.time(), prio_age_s())
    if (pc['hold_min_prio'] > 0 and hcls >= pc['hold_min_prio'] and mcls < hcls and waited < pc['hold_max_wait_min'] * 60
            and _head_eta(d, n, live, who)[0] is not None):
        return 'senior', f"класс {hcls} старше {mcls}, ждёт {waited / 60:.0f} мин из {pc['hold_max_wait_min']:g}"
    if waited < lim or res_only:
        return 'open', ''
    eta, why = _head_eta(d, n, live, who)
    return ('open_eta', why) if eta is None else ('closed', '')


def overrun_cfg() -> dict:
    """Порог ПЕРЕБОРА — `rules/heavy-slot.json` → `overrun` (нет файла рядом — умолчания выше; `HEAVY_SLOT_RULES` — другой файл; `HEAVY_SLOT_OVERRUN_X` перебивает `factor`, ≤ 0 — сторож выключен).
    factor — во сколько раз пик дерева выше заявки `--min-gb`; min_excess_gb — и не меньше стольких ГБ сверх заявки (мелочь не шумит); declared_floor_gb — заявка 0 считается как этот пол;
    rec_margin — запас к пику в рекомендации `--min-gb`; repeat_x — повторное предупреждение, когда пик вырос ещё в столько раз."""
    cfg = dict(OVERRUN_DEFAULTS)
    try:
        with open(os.environ.get('HEAVY_SLOT_RULES') or RULES_FILE, encoding='utf-8') as f:
            cfg.update({k: float(v) for k, v in (json.load(f).get('overrun') or {}).items() if k in cfg})
    except (OSError, ValueError, AttributeError):
        pass
    cfg['factor'] = _env_f('HEAVY_SLOT_OVERRUN_X', cfg['factor'])
    return cfg


def overrun_of(declared: float, peak: float, cfg: dict | None = None) -> tuple[float, float] | None:
    """(кратность пика к заявке, рекомендуемый `--min-gb` = пик × rec_margin вверх до 0,5 ГБ) — если пик ≥ factor × заявки и больше заявки не меньше чем на min_excess_gb; иначе None."""
    c = cfg or overrun_cfg()
    if c['factor'] <= 0:
        return None
    base = max(declared, c['declared_floor_gb'])
    if peak < c['factor'] * base or peak - declared < c['min_excess_gb']:
        return None
    return peak / base, math.ceil(peak * c['rec_margin'] * 2) / 2


class _Meter(threading.Thread):
    """Замер памяти дерева держателя раз в `every` с; WARN в журнал при держании дольше `long_s`."""

    def __init__(self, label: str, pid: int, every: float, long_s: float, holder: str = '', eff: float = 0.0, declared: float | None = None):
        super().__init__(daemon=True)
        self.declared, self.over_told = declared, 0.0                # заявка `--min-gb` (для ПЕРЕБОРА; None — сторож не нужен), пик, о котором уже сказано
        self.label, self.pid, self.every, self.long_s = label, pid, every, long_s
        self.peak, self.peak_rss, self.t0, self.warned = 0.0, 0.0, time.time(), False
        self.holder, self.eff, self.told = holder, eff, 0.0
        self.lw = 0.0                                 # живой пик, уже записанный в запись держателя (`lpeak`, T-20261125-74)
        self.cpu_s: list = []                         # (время, тики CPU дерева) за окно — факт держателя (T-75)
        self._stop_ev = threading.Event()

    def sample(self) -> None:
        with contextlib.suppress(Exception):          # замер не должен ронять прогон
            a, b = tree_mem(self.pid, self.label)
            self.peak, self.peak_rss = max(self.peak, a), max(self.peak_rss, b)
            self.tell()
            self.live()
            self.overrun()

    def publish(self) -> None:
        """ЯДРА ПО ФАКТУ (T-75): в запись держателя — CPU своего дерева за окно (`fcpu`, ядер) и занятость машины за окно
        (`fbusy`, `fwin`, время `ft`): новый ожидающий, чьё окно ещё короче, допускается по ним, `--status` — показывает."""
        if not fact_on() or not self.holder:
            return
        now = time.time()
        rate = _mem_stub(self.label, 'HEAVY_SLOT_CPU_STUB')
        if rate is None:
            self.cpu_s.append((now, tree_cpu_ticks(self.pid)))
            w = cpu_window()
            while len(self.cpu_s) > 2 and now - self.cpu_s[1][0] >= w:
                self.cpu_s.pop(0)
            (t0, j0), (t1, j1) = self.cpu_s[0], self.cpu_s[-1]
            rate = max(j1 - j0, 0) / _HZ / (t1 - t0) if t1 - t0 >= min(1.0, w) else None
        m = _CPU.busy()
        if rate is None and m is None:
            return
        h = _read_kv(self.holder) or {}
        if h.get('pid') != str(os.getpid()):
            return
        if rate is not None:
            h['fcpu'] = f'{rate:.2f}'
        if m:
            h['fbusy'], h['fwin'], h['ft'] = f'{m[0]:.2f}', f'{m[1]:.1f}', f'{now:.2f}'
        _write_kv(self.holder, h)

    def live(self) -> None:
        """ЖИВОЙ ПИК (T-20261125-74): пик дерева за этот прогон — в запись держателя (`lpeak`), когда вырос на ≥ 0,02 ГБ: другие считают мою долю по нему,
        а не по заявке, когда держу дольше live_share.min_s (`_holder_rows`). Запись редкая — пик растёт, а не мигает."""
        if not self.holder or self.peak < self.lw + 0.02:
            return
        h = _read_kv(self.holder) or {}
        if h.get('pid') != str(os.getpid()):
            return
        h['lpeak'] = f'{self.peak:.3f}'
        _write_kv(self.holder, h)
        self.lw = self.peak

    def tell(self) -> None:
        """ПРЕВЫШЕНИЕ (T-91): пик прогона выше своего порога — пишу его в запись держателя (`peak_gb`), чтобы другие считали
        мою долю по факту (`_holders_need`). Пишу только при превышении и росте на ≥ 0,05 ГБ — запись редкая."""
        if not self.holder or not self.eff or self.peak <= self.eff or self.peak < self.told + 0.05:
            return
        h = _read_kv(self.holder) or {}
        if h.get('pid') != str(os.getpid()):
            return
        h['peak_gb'] = f'{self.peak:.3f}'
        _write_kv(self.holder, h)
        if not self.told:
            log(self.label, f'WARN: превысил свой порог {self.eff:.2f} ГБ (пик {self.peak:.2f}) — другие считают мою долю '
                            f'по факту, не ниже объявленного')
        self.told = self.peak

    def overrun(self) -> None:
        """ПЕРЕБОР (T-20261124-14): пик дерева ≥ factor × заявки (`overrun_cfg`) — предупреждение держателю в его вывод (stderr обёртки) и в журнал с рекомендацией `--min-gb` по факту, пик — в запись
        держателя (`over_peak`: `--status` покажет строку). Повтор — только когда пик вырос ещё в repeat_x раз; запись держателя — только своя (по pid)."""
        if self.declared is None:
            return
        cfg = overrun_cfg()
        o = overrun_of(self.declared, self.peak, cfg)
        if not o or (self.over_told and self.peak < self.over_told * cfg['repeat_x']):
            return
        x, rec = o
        msg = (f'ПЕРЕБОР ×{x:.1f}: заявил {self.declared:g} ГБ, дерево взяло {self.peak:.1f} ГБ (порог ×{cfg["factor"]:g} — rules/heavy-slot.json); '
               f'другие считают мою долю по факту и ждут — рекомендую --min-gb {rec:g}')
        log(self.label, 'WARN: ' + msg)
        sys.stderr.write(f'heavy-slot: {self.label}: {msg}\n')
        self.over_told = self.peak
        if self.holder:
            h = _read_kv(self.holder) or {}
            if h.get('pid') == str(os.getpid()):
                h['over_peak'] = f'{self.peak:.3f}'
                _write_kv(self.holder, h)

    def run(self) -> None:
        while True:
            self.sample()
            with contextlib.suppress(Exception):      # замер не должен ронять прогон
                self.publish()
            held = time.time() - self.t0
            if not self.warned and held > self.long_s:
                self.warned = True
                log(self.label, f'WARN: держит слот дольше {self.long_s / 60:g} мин ({_sec(held)} с), '
                                f'пик памяти дерева пока {self.peak:.2f} ГБ')
            if self._stop_ev.wait(self.every):
                return

    def stop(self) -> tuple[float, float]:
        self._stop_ev.set()
        self.join(timeout=5)
        if self.is_alive():                           # поток замера не вышел за 5 с — в запись держателя рядом с ним не пишу
            with contextlib.suppress(Exception):      # (T-75, совет Codex: две записи одной записи наперегонки)
                a, b = tree_mem(self.pid, self.label)
                self.peak, self.peak_rss = max(self.peak, a), max(self.peak_rss, b)
        else:
            self.sample()
        return self.peak, self.peak_rss


# ---------------------------------------------------------------- допуск по памяти (T-74: без двойного счёта)

def _holder_rows(d: str, k: int, n: int, me: int | None = None) -> tuple[list, int | None]:
    """Другие держатели (кроме слота k и СВЯЗАННЫХ с `me` — тот же процесс/предок/потомок; me=None — этот процесс, T-20261125-90/2) → ([{label, type, stage, th, used, share, back, held_s, text}], номер слота с нечитаемым порогом | None).
    th — эффективный порог (`eff_gb`, у старой версии — `min_gb`); used — PSS дерева сейчас (уже вычтена из MemAvailable); share = max(th − used, 0);
    back = used + share — сколько вернётся в «место» после ухода держателя. ПРЕВЫШЕНИЕ (T-91): пик (`peak_gb`) или память сейчас выше порога —
    доля по факту, не ниже объявленного. ЖИВОЙ ПИК (T-20261125-74): держит ≥ live_share.min_s и живой пик (`lpeak` из записи — пишет замер) в
    factor раз ниже порога — порог = max(factor × пик, floor_gb): заявка в разы выше факта не бронирует память зря (4 шарда по 3 ГБ при 0,3–0,65 —
    10,7 ГБ «брони» 25.11 держали голову 47 мин)."""
    rows, now, cfg = [], time.time(), live_cfg()
    me = os.getpid() if me is None else me
    for j in range(1, n + 1):
        if j == k or not is_held(j):
            continue
        h = _read_kv(_holder_file(d, j)) or {}
        try:
            th = float(h.get('eff_gb') or h['min_gb'])
        except (KeyError, ValueError):
            return rows, j
        try:
            pid = int(h.get('pid', 0))
        except ValueError:
            pid = 0
        if _related(me, pid):
            continue                                  # бронь своего же процесса (или его дерева) — его же память, против себя не считается
        used = tree_mem(pid, h.get('label', ''))[0] if h.get('stage') == 'работает' else 0.0
        try:
            held = now - float(h.get('run_t') or h.get('since') or now)
        except ValueError:
            held = 0.0
        live = ''
        try:
            lp = max(float(h.get('lpeak') or 0), used)
        except ValueError:
            lp = used
        if h.get('stage') == 'работает' and cfg['min_s'] > 0 and held >= cfg['min_s'] and lp > 0:
            lth = max(cfg['factor'] * lp, cfg['floor_gb'])
            if lth < th:
                th, live = lth, f' (по живому пику {lp:.2f})'
        try:
            peak = max(float(h.get('peak_gb') or 0), used)
        except ValueError:
            peak = used
        over = ''
        if peak > th:
            try:
                decl = float(h.get('min_gb') or th)
            except ValueError:
                decl = th
            th, over = max(decl, peak), f'(превысил: пик {peak:.1f})'
        part = max(th - used, 0.0)
        rows.append({'label': h.get('label', '?'), 'type': h.get('type', ''), 'stage': h.get('stage', ''), 'th': th, 'used': used,
                     'share': part, 'back': used + part, 'held_s': held, 'cores': cores_of(h), 'fcpu': _num_or_0(h.get('fcpu')), 'warm': _warm_part(h, now),
                     'text': f"{h.get('label', '?')}{over}{live} {th:g}−{used:.1f}={part:.1f}"})
    return rows, None


def _holders_need(d: str, k: int, n: int) -> tuple[float, str, bool]:
    """Сколько ещё памяти могут взять ДРУГИЕ держатели (кроме слота k): Σ max(порог_h − память_h, 0) → (ГБ, пояснение,
    есть ли держатели). Разбор каждого — `_holder_rows` (порог эффективный, память — PSS дерева сейчас: она уже вычтена из
    MemAvailable, второй раз не считается; превышение T-91; живой пик T-20261125-74). Порог не прочитан — бесконечность (ждать тот слот)."""
    rows, bad = _holder_rows(d, k, n)
    if bad:
        return float('inf'), f'порог держателя слота {bad} не прочитан', True
    return (sum(r['share'] for r in rows), ('держатели ' + ' + '.join(r['text'] for r in rows)) if rows else '', bool(rows))


def _eta_from(rows: list, room: float, th_head: float, win_s: float, cores_fit=None) -> float | None:
    """Через сколько секунд голова (порог th_head) пройдёт, если держатели уйдут в срок: у кого есть замеры типа — по медиане их
    держания минус сколько уже держит; без замеров — «уложится в окно», пока держит меньше окна, иначе неизвестно (долгий — не обещаем).
    → секунды (0 — уже проходит) или None — не в обозримом окне win_s. room — свободно минус доли держателей минус запас.
    cores_fit(ушедшие) → проходит ли голова по ядрам без этих держателей (T-20261204-29; None — ядра голову не держат)."""
    fits = cores_fit or (lambda gone: True)
    if th_head <= room and fits([]):
        return 0.0
    cum, gone = 0.0, []
    for r in sorted((r for r in rows if r.get('rem') is not None), key=lambda r: (r['rem'], r['back'])):
        cum += r['back']
        gone.append(r)
        if th_head <= room + cum and fits(gone):
            return r['rem'] if r['rem'] <= win_s else None
    return None


def _head_cores_fit(d: str, k: int, n: int, hd: dict, hpid: int, rows: list) -> tuple:
    """ЯДРА В ПРОГНОЗЕ ГОЛОВЫ (T-20261204-29, совет 201) → (функция «ушедшие → проходит ли голова по ядрам», пояснение «сейчас не проходит» или '').
    Те же числа, что в допуске (`_core_room`): по факту уход держателя освобождает его CPU (`fcpu`) и «разгон», чужая нагрузка вне очереди остаётся;
    по заявкам — его заявку. Ушли все — голова одиночная и ядра не держат (как в допуске). Класс ≥ 1 бюджет ядер не ждёт."""
    if prio_clamp(hd.get('prio') or 0) >= 1:
        return None, ''
    cores, budget = cores_of(hd), cores_budget()
    used, any_h = _holders_cores(d, k, n, strict=False, me=hpid)
    if not any_h:
        return None, ''
    f = cpu_fact(d, n) if fact_on() else None
    warm = _warm_reserve(d, k, n, strict=False, me=hpid)[0] if f else 0.0
    mg, cap = cpu_margin(), cores_overcommit() * budget

    def room(gone: list) -> float:
        left = used - sum(r['cores'] for r in gone)
        if f is None:
            return budget - left
        busy = max(f[0] - sum(r['fcpu'] for r in gone), 0.0)
        return min(budget - busy - max(warm - sum(r['warm'] for r in gone), 0.0) - mg, cap - left)

    def fits(gone: list) -> bool:
        return len(gone) >= len(rows) or (cores <= budget and cores <= room(gone))

    now_note = '' if fits([]) else (f'ядра: свои {cores:g}, свободно {max(room([]), 0):.1f}'
                                    + (f' (занято {f[0]:.1f} из {budget:g} по факту)' if f else f' (заявки {used:g} из {budget:g})'))
    return fits, now_note

def _head_eta(d: str, n: int, live: list, who: str) -> tuple[float | None, str]:
    """Защита головы по прогнозу (T-20261125-74, Б): → (секунды до прохода головы или None, пояснение). Выключено (by_eta 0) или голова
    не читается — 0 (как прежде: закрыт). Считает память и ядра (T-20261204-29)."""
    cfg = head_cfg()
    if cfg['by_eta'] < 1:
        return 0.0, ''
    win = cfg['eta_max_min'] * 60
    h1 = _read_kv(_holder_file(d, 1)) or {}
    is_h1 = h1.get('stage') == 'память' and is_held(1) and h1.get('label') == who
    hd = h1 if is_h1 else (live[0][2] if live else {})
    try:
        th_head = float(hd.get('eff_gb') or hd['min_gb'])
    except (KeyError, ValueError):
        return 0.0, ''
    try:
        hpid = int(hd.get('pid') or 0)
    except ValueError:
        hpid = 0
    rows, bad = _holder_rows(d, 1 if is_h1 else 0, n, me=hpid)       # T-20261125-90/2: держатели того же процесса, что и голова, не мешают голове — иначе защита открывалась из-за её же брони
    if bad:
        return 0.0, ''
    room = mem_available_gb() - sum(r['share'] for r in rows) - reserve_gb()
    prk = _peaks(d)
    for r in rows:
        r['rem'] = None
        if r['stage'] != 'работает':
            continue
        c = _counted(prk, r['type'])
        if c:
            med = sorted(x['hold_s'] for x in c)[len(c) // 2]
            r['rem'] = med - r['held_s'] if med > r['held_s'] else None
        elif r['held_s'] < win:
            r['rem'] = win - r['held_s']
    cfit, cnote = _head_cores_fit(d, 1 if is_h1 else 0, n, hd, hpid, rows)
    eta = _eta_from(rows, room, th_head, win, cfit)
    why = (f'голова {who} (порог {th_head:g}) при месте {room:.1f} ГБ' + (f', {cnote}' if cnote else '') + f' по замерам не пройдёт в ближайшие {cfg["eta_max_min"]:g} мин: '
           + ('держатели ' + ', '.join(f"{r['label']} {_sec(r['held_s'])} с" for r in rows if r['stage'] == 'работает') if rows else 'держателей нет'))
    return eta, why


def _holders_cores(d: str, k: int, n: int, strict: bool = True, me: int | None = None) -> tuple[float, bool]:
    """Ядра ДРУГИХ держателей (кроме слота k) → (сумма, есть ли держатели). Запись без `cores` (старая версия) —
    CORES_DEFAULT. Замок без записи — чужая ПРОБА слота (ожидающий взял замок на время допуска и отпустит) или новый держатель
    до записи: для допуска (strict) — CORES_DEFAULT, осторожно, как память считает его бесконечным (иначе двое,
    проверяющие одновременно, не видят друг друга); для `--status` (strict=False) — не считается: проба мгновенная, сумма
    показывает только держателей. Держатель слота 1, ещё ждущий память/ядра, считается целиком: его ядра забронированы,
    обгоняющие их не займут (T-20261111-17)."""
    total, any_h = 0.0, False
    me = os.getpid() if me is None else me
    for j in range(1, n + 1):
        if j == k or not is_held(j):
            continue
        h = _read_kv(_holder_file(d, j))
        if h is None and not strict:
            continue
        if h is not None and _related(me, int(h.get('pid') or 0) if str(h.get('pid') or '0').isdigit() else 0):
            continue                                  # ядра своего же процесса (T-20261125-90/2) не считаются против него
        total += cores_of(h or {})
        any_h = True
    return total, any_h


def cpu_fact(d: str, n: int) -> tuple[float, float, str] | None:
    """Занятость машины за окно (T-75) → (занято ядер, окно с, откуда) или None: своё окно процесса (`_CPU`); пока оно короче
    окна — самый свежий замер держателя (`fbusy` в записи; свежий — не старше 3 замеров + 5 с)."""
    m = _CPU.busy()
    if m:
        return m[0], m[1], 'своё окно'
    best, now = None, time.time()
    fresh = 3 * max(0.05, _env_f('HEAVY_SLOT_SAMPLE', 5)) + 5
    for j in range(1, n + 1):
        h = _read_kv(_holder_file(d, j)) or {}
        try:
            t, b, w = float(h['ft']), float(h['fbusy']), float(h.get('fwin') or 0)
        except (KeyError, ValueError):
            continue
        if not is_held(j):
            continue                                  # запись осталась после аварии — слот никто не держит
        if now - t <= fresh and (best is None or t > best[3]):
            best = (b, w, f"замер {h.get('label', '?')}", t)
    return best[:3] if best else None


def _num_or_0(v) -> float:
    try:
        return float(v or 0)
    except ValueError:
        return 0.0


def _warm_part(h: dict, now: float) -> float:
    """Ядра одного держателя, которых окно занятости ещё не видит (T-75), — для `_warm_reserve` и прогноза головы."""
    c = cores_of(h)
    if h.get('stage') != 'работает':
        return c
    try:                                          # run_t — точное время старта (since — целые секунды; старая версия — его нет)
        age = max(now - float(h.get('run_t') or h.get('since') or 0), 0.0)
    except ValueError:
        age = 0.0
    if age >= cpu_warm_s():
        return 0.0
    w = cpu_window()
    return max(c - _num_or_0(h.get('fcpu')) * min(age, w) / w, 0.0)

def _warm_reserve(d: str, k: int, n: int, strict: bool = True, me: int | None = None) -> tuple[float, list]:
    """«В разгоне» (T-75) — ядра держателей (кроме слота k), которых окно ещё не видит, по заявке → (ядер, [пояснения]):
    держатель слота 1, ещё ждущий память/ядра, — заявка целиком (бронь, как в T-17); стартовал меньше HEAVY_SLOT_CPU_WARM с
    назад — заявка минус уже видимое окном (факт дерева × доля окна, которую он работает); замок без записи — CORES_DEFAULT
    (strict; новый держатель до записи или чужая проба — двое подряд иначе прошли бы по одному простою)."""
    now = time.time()
    total, parts = 0.0, []
    me = os.getpid() if me is None else me
    for j in range(1, n + 1):
        if j == k or not is_held(j):
            continue
        h = _read_kv(_holder_file(d, j))
        if h is None:
            if strict:
                total += CORES_DEFAULT
                parts.append(f'слот {j} без записи {CORES_DEFAULT:g}')
            continue
        if _related(me, int(h.get('pid') or 0) if str(h.get('pid') or '0').isdigit() else 0):
            continue
        part = _warm_part(h, now)
        if h.get('stage') != 'работает':
            total += part
            parts.append(f"{h.get('label', '?')} {part:g} ждёт в слоте")
        elif part >= 0.05:
            total += part
            parts.append(f"{h.get('label', '?')} {part:.1f}")
    return total, parts


def _core_room(d: str, k: int, n: int, strict: bool = True) -> tuple[float, str, float, bool, bool]:
    """Сколько ядер может заявить новый (держатели — кроме слота k) → (место, пояснение по факту, Σ заявок держателей, есть ли
    держатели, по факту ли). По заявкам (как T-17: допуск по факту выключен, держателей нет или окна нет нигде): бюджет −
    Σ заявок. ПО ФАКТУ (T-75): min(бюджет − занято за окно − в разгоне − запас, перебор × бюджет − Σ заявок)."""
    budget = cores_budget()
    used, any_h = _holders_cores(d, k, n, strict)
    f = cpu_fact(d, n) if fact_on() and any_h else None
    if f is None:
        return budget - used, '', used, any_h, False
    busy, win, src = f
    warm, wparts = _warm_reserve(d, k, n, strict)
    mg, cap = cpu_margin(), cores_overcommit() * budget
    rf = budget - busy - warm - mg
    why = (f'ядра по факту: занято {busy:.1f} из {budget:g} за {win:.0f} с ({src})'
           + (f' + в разгоне {warm:.1f} ({", ".join(wparts)})' if wparts else '')
           + f' + запас {mg:g} → свободно {rf:.1f}; заявки {used:g} + свои ≤ {cap:g}')
    return min(rf, cap - used), why, used, any_h, True


def _cores_ok(d: str, k: int, n: int, cores: float, prio: int) -> tuple[bool, str]:
    """Допуск по ядрам (T-20261111-17), дополнительное условие к памяти: свои ≤ места (`_core_room`: по факту — T-75, иначе
    Σ ядер других держателей + свои ≤ бюджета). Шире бюджета (свои > бюджета) — только одна: других держателей нет. Класс ≥ 1
    (проба агента: секунды, человек ждёт) бюджет не ждёт — как резерв пробы обходит потолок слотов; его ядра другие считают.
    → (да/нет, пояснение)."""
    budget = cores_budget()
    room, fwhy, used, any_h, fact = _core_room(d, k, n)
    if prio >= 1:
        return True, f'ядра {used:g} + свои {cores:g} из {budget:g} (приоритет {prio} — бюджет ядер не ждёт)'
    if cores > budget:
        return (not any_h), (f'ядра: свои {cores:g} > бюджета {budget:g} — только одна, '
                             + ('других нет' if not any_h else f'жду, пока уйдут держатели (у них {used:g})'))
    ok = cores <= room
    if fact:
        return ok, f"{fwhy}: свои {cores:g} {'≤' if ok else '>'} {max(room, 0):.1f}"
    return ok, f"ядра {used:g} + свои {cores:g} {'≤' if ok else '>'} {budget:g}"


def _need(d: str, k: int, own: float, n: int, cores: float = CORES_DEFAULT, prio: int = 0) -> tuple[bool, str, float, str]:
    """Допуск держателя слота k. Параллельно с другими: MemAvailable ≥ Σ по другим max(порог_h − память_h, 0) + свой порог
    + запас. Одиночный (других держателей нет) — как до T-74: MemAvailable ≥ свой порог, без запаса (ведущий 06.11: иначе
    порог 7 при свободных 8 встаёт навсегда). Сторож для всех: MemAvailable < запаса — нового нет при любом пороге
    (идущих не трогаем). И ядра (`_cores_ok`, T-20261111-17). → (да/нет, пояснение, свободно ГБ, чего ждёт: память|ядра).
    Ядра — ПЕРВЫМИ (T-75): их проверка читает только записи и /proc/stat, а доля памяти держателей — PSS их деревьев (замер
    12.11: ~0,1 с процессора на пятерых держателей); с 10 слотами свободный слот есть чаще, и каждый ожидающий раз в секунду
    платил бы его зря — ядра не проходят, память не считаю."""
    free, res = mem_available_gb(), reserve_gb()
    if free < res:
        return False, f'сторож: свободно {free:.1f} ГБ < запаса {res:.1f} — новых не пускаю', free, 'память'
    cok, cwhy = _cores_ok(d, k, n, cores, prio)
    if not cok:
        return False, f'память не считал; {cwhy}', free, 'ядра'
    others, why, any_h = _holders_need(d, k, n)
    mok = free >= (others + own + res if any_h else own)
    return mok and cok, (f"свободно {free:.1f} ГБ {'≥' if mok else '<'} свой {own:g}"
                         + (f' + {why} + запас {res:.1f}' if any_h else ' (одиночный — без запаса)')
                         + f'; {cwhy}'), free, ('память' if not mok else 'ядра')


def _admit(d: str, k: int, own: float, n: int, cores: float = CORES_DEFAULT,
           prio: int = 0) -> tuple[bool, str, float, str]:
    """Можно ли занять только что взятый слот k ≥ 2: только при занятом другом слоте и по допуску `_need` ПО ФАКТУ сейчас
    (ждать память и ядра в дополнительном слоте нельзя — стартует сразу). → (да/нет, пояснение, свободно ГБ, чего ждёт)."""
    if not any(is_held(j) for j in range(1, n + 1) if j != k):
        return False, 'другие слоты свободны', 0.0, 'слот 1'
    return _need(d, k, own, n, cores, prio)


@contextlib.contextmanager
def _light_hold(label: str, min_gb: float, cores: float, pr: int, info: dict, poll: float, timeout, note, cmd: str, long: bool, typ: str):
    """ЛЁГКИЙ ДЕРЖАТЕЛЬ (T-20261124-19): удалённый платный драйвер (`remote_small`) — отдельный замок за обычными слотами и резервом, мимо
    очереди и заявок. Ждёт только факт памяти: сторож (свободно < запаса) и свободно ≥ свой порог + запас (одиночный — свой порог);
    нет свободного лёгкого замка — тоже ждёт. Его заявки ядер и память в долях обычных держателей не считаются (`n = all_slots()`)."""
    d = os.path.dirname(_lock_file())
    n, ids, res = all_slots(), light_ids(), reserve_gb()
    step = min(1.0, poll) if poll > 0 else 0.05
    t0, last, why = time.time(), -1e9, ''
    fd, slot = None, 0
    me = {'label': label, 'pid': os.getpid(), 'since': int(t0), 'min_gb': min_gb, 'eff_gb': round(min_gb, 3), 'type': typ, 'bf': 1, 'cmd': cmd[:300],
          'prio': pr, 'cores': f'{cores:g}', 'long': int(bool(long)), 'v': 75, 'light': 1}
    fds = {k: os.open(_lock_file(k), os.O_RDWR | os.O_CREAT, 0o644) for k in ids}
    holder_p = ''
    try:
        while True:
            free = mem_available_gb()
            alone = not any(is_held(j) for j in range(1, n + 1))
            need = min_gb if alone else min_gb + res
            if free < res:
                why = f'сторож: свободно {free:.1f} ГБ < запаса {res:.1f}'
            elif free < need:
                why = f'свободно {free:.1f} ГБ < свой {min_gb:g}' + ('' if alone else f' + запас {res:.1f}')
            else:
                why = ''
                for k in ids:
                    try:
                        fcntl.flock(fds[k], fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    fd, slot = fds[k], k
                    break
                if fd is not None:
                    break
                why = f'все {len(ids)} лёгких замков заняты'
            if time.time() - last >= 300 or last < 0:
                note(f'лёгкий держатель ждёт: {why}')
                last = time.time()
            if timeout is not None and time.time() - t0 >= timeout:
                note(f'не дождался лёгкого замка за {round(time.time() - t0)} с (--timeout {timeout:g}) — не запускаю')
                raise SlotTimeout(label)
            time.sleep(step)
        holder_p = _holder_file(d, slot)
        free = mem_available_gb()
        _write_kv(holder_p, dict(me, since=int(time.time()), stage='работает', free_gb=round(free, 1), slot=slot, run_t=f'{time.time():.2f}'))
        waited = time.time() - t0
        note(f'взял ЛЁГКИЙ замок {slot} (мимо очереди и заявок): ждал {_sec(waited)} с, свободно {free:.1f} ГБ ≥ свой {min_gb:g}'
             + ('' if alone else f' + запас {res:.1f}') + f' — удалённый платный драйвер (приоритет {pr}, ядер {cores:g}); заявки обычных держателей не вычитаю'
             + (', долгая' if long else ''))
        info.update(waited_s=round(waited, 1), free_gb=free, fd=fd, yields=0, eff_gb=min_gb, slot=slot, light=True)
        old = os.environ.get('HEAVY_SLOT_HELD')
        os.environ['HEAVY_SLOT_HELD'] = str(os.getpid())
        old_c = os.environ.get('HEAVY_SLOT_CORES')
        os.environ['HEAVY_SLOT_CORES'] = cores_env(cores)
        long_s = _env_f('HEAVY_SLOT_LONG_S', 2700)
        meter = _Meter(label, os.getpid(), max(0.05, _env_f('HEAVY_SLOT_SAMPLE', 5)), long_s, holder_p, min_gb, declared=None)
        meter.start()
        t_run = time.time()
        try:
            yield info
        finally:
            for k_, v_ in (('HEAVY_SLOT_HELD', old), ('HEAVY_SLOT_CORES', old_c)):
                if v_ is None:
                    os.environ.pop(k_, None)
                else:
                    os.environ[k_] = v_
            peak, peak_rss = meter.stop()
            log(label, f'отпустил лёгкий замок {slot}: держал {_sec(time.time() - t_run)} с; пик памяти дерева {peak:.2f} ГБ (RSS {peak_rss:.2f}), тип {typ}')
    finally:
        if fd is not None:
            h = _read_kv(holder_p) or {}
            if h.get('pid') == str(os.getpid()):
                _unlink(holder_p)
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)        # как у обычного слота (T-20261120-162): осиротевший потомок замок не держит
        for f in fds.values():
            os.close(f)


@contextlib.contextmanager
def heavy_slot(label: str, min_gb: float = 6.0, timeout: float | None = None, no_slot: bool = False,
               poll: float | None = None, report: float | None = None, say=None, cmd: str = '',
               yield_after: float | None = None, max_yields: int | None = None, prio: int | None = None,
               cores: float | None = None, long: bool = False):
    """Взять общую очередь, дождаться памяти по допуску (`_need`: свой порог + доля других держателей + запас) и ядер
    (`_cores_ok`: Σ ядер держателей + свои ≤ бюджета), выполнить тело, отпустить (пик памяти дерева и время — в журнал и
    `peaks.tsv`). → info: waited_s, free_gb, fd, eff_gb, prio, cores, long. Таймаут (очередь + память) — SlotTimeout.
    `say(msg)` — дублировать строки ожидания в свой журнал. `prio` — класс приоритета 0…2 (None — из HEAVY_SLOT_PRIO):
    меняет только место в очереди, не порог памяти. `cores` — сколько ядер займёт тело (None — CORES_DEFAULT, 2).
    `long` — метка «долгая» в записи держателя; nice ставит только обёртка (`run`): в питоне понизить свой процесс
    обратно нельзя, поэтому `with` приоритет не трогает."""
    poll = _env_f('HEAVY_SLOT_POLL', 30) if poll is None else poll
    report = _env_f('HEAVY_SLOT_REPORT', 300) if report is None else report

    def note(msg):
        log(label, msg)
        if say:
            say(msg)
    _disk_guard(label)
    pr = prio_env() if prio is None else prio_clamp(prio)
    cores = CORES_DEFAULT if cores is None else max(float(cores), 0.0)
    info = {'label': label, 'waited_s': 0.0, 'free_gb': None, 'fd': None, 'nested': None, 'no_slot': no_slot, 'yields': 0,
            'prio': pr, 'cores': cores, 'long': bool(long)}
    said_starve = False
    free_by = None if no_slot else _noslot_parent()
    if no_slot or free_by:
        if no_slot:
            note('БЕЗ ОЧЕРЕДИ (--no-slot): слот не берётся, порог памяти не ждётся')
        else:
            info['no_slot_parent'] = free_by
            note(f'без очереди по предку pid={free_by} (--no-slot)')
        # признак потомкам: их вложенные вызовы слота тоже идут мимо очереди (иначе шаги команды под --no-slot встают в очередь)
        old = os.environ.get('HEAVY_SLOT_NOSLOT')
        old_c = os.environ.get('HEAVY_SLOT_CORES')
        os.environ['HEAVY_SLOT_NOSLOT'] = str(free_by or os.getpid())
        os.environ['HEAVY_SLOT_CORES'] = cores_env(cores)   # мимо очереди — но процессы ограничены так же (T-17/2)
        try:
            yield info
        finally:
            for k_, v_ in (('HEAVY_SLOT_NOSLOT', old), ('HEAVY_SLOT_CORES', old_c)):
                if v_ is None:
                    os.environ.pop(k_, None)
                else:
                    os.environ[k_] = v_
        return
    parent = _nested()
    if parent:
        info['nested'] = parent
        log(label, f'вложенный вызов: слот уже у предка pid={parent} — не ждём')
        yield info
        return
    if remote_small(pr, min_gb, cores):               # T-20261124-19: удалённый платный драйвер слот не занимает — лёгкий замок мимо очереди
        with _light_hold(label, min_gb, cores, pr, info, poll, timeout, note, cmd, long, task_type(label)) as li:
            yield li
        return
    # n — все слоты (обычные + резерв пробы): доли памяти держателей и «занят ли другой слот» — по всем; ids — какие слоты
    # могу брать я: класс ≥ 1 — и резерв (T-20261110-29), обычный — только обычные (с T-75 — до max_slots(), номера сверх
    # резерва идут после него)
    n = all_slots()
    ids = list(range(1, n + 1)) if pr >= 1 else regular_ids()
    res_ids = set(reserve_ids())
    top = len(ids)
    d = os.path.dirname(_lock_file())
    holder_p = os.path.join(d, 'holder')
    yield_s = _env_f('HEAVY_SLOT_YIELD', 600) if yield_after is None else yield_after
    max_y = int(_env_f('HEAVY_SLOT_MAX_YIELDS', 3)) if max_yields is None else max_yields
    step = min(1.0, poll) if poll > 0 else 0.05
    head_step = min(step, _env_f('HEAVY_SLOT_HEAD_POLL', 0.02))
    fds = {k: os.open(_lock_file(k), os.O_RDWR | os.O_CREAT, 0o644) for k in range(1, n + 1)}
    fd, slot = fds[1], 1
    t0 = time.time()
    typ = task_type(label)
    own, eff_why = eff_threshold(d, typ, min_gb)
    if eff_why:
        note(eff_why)
    me = {'label': label, 'pid': os.getpid(), 'since': int(t0), 'min_gb': min_gb, 'eff_gb': round(own, 3), 'type': typ,
          'bf': 1, 'cmd': cmd[:300], 'prio': pr, 'cores': f'{cores:g}', 'long': int(bool(long)),
          'v': 75, 'beat': 1}                         # v — видит слоты сверх legacy_top() (T-75); beat — понимает --cancel и бьёт билет (T-20261125-74)
    got, ticket, yields, t_lock, extra_why, said_closed, said_open, said_hold = False, None, 0, 0.0, '', False, False, False
    keep = None                                       # номер билета, с которым вернуться после уступки старшему классу
    refused = ['', 0.0]                               # чего ждал при последнем отказе в дополнительном слоте и когда писал

    def grab(try_extra: bool) -> int:
        """Первый в очереди: занять слот 1, иначе (раз в step) — второй по памяти. → номер слота, 0 — нет, −1 — я уже не первый.
        «Первый» сверяется раз в step, а старший класс встаёт впереди в любой момент (T-20261109-31): взяв замок, сверяю
        ещё раз под `queue.lock` — не первый → замок назад. Отказ в дополнительном слоте — один на круг (для других свободных
        допуск тот же) и строка в журнал, когда сменилось, чего жду (T-75)."""
        nonlocal extra_why
        for k in ids:
            if k > 1 and not try_extra:
                break
            if k == 1:
                try:
                    fcntl.flock(fds[k], fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                if not _my_turn(d, ticket):
                    fcntl.flock(fds[k], fcntl.LOCK_UN)
                    return -1
                return 1
            if is_held(k):
                continue
            # дополнительный слот (T-75, совет Codex: голова и обгоняющий не должны пройти по одному окну простоя, не видя
            # друг друга). Допуск — дорогой (PSS деревьев), и ни `queue.lock`, ни замок слота на это время не держу
            # (T-75/2: под нагрузкой ~35 голова держала `queue.lock` каждый шаг — новые ждали билет до 1,7 с, порядок
            # прихода путался; замок слота на время допуска — обгоняющий видел слот занятым без записи и брал следующий).
            # Вместо этого — проверка «держатели не сменились»: снимок записей до допуска; после — замок слота и под
            # `queue.lock` сверка снимка и запись своей. Обгоняющий решает и пишет под тем же `queue.lock` — значит, его
            # запись либо видна в снимке, либо снимок с ней не совпадёт (тогда заново на следующем шаге)
            with _qlock(d):
                live = _tickets(d, clean=True)
                if not live or live[0][1] != ticket:
                    return -1
                legacy = k > legacy_top() and _legacy_waiting(d, live)
                sig = _holders_sig(d, n)
            if legacy:
                ok, free_k = False, 0.0
                what, why = f'слоты сверх {legacy_top()}', 'ждёт процесс старой версии — он их не видит'
            else:
                ok, why, free_k, what = _admit(d, k, own, n, cores, pr)
            if ok:
                try:
                    fcntl.flock(fds[k], fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return 0                          # слот взяли, пока я считал допуск — заново на следующем шаге
                with _qlock(d):
                    if _holders_sig(d, n) == sig:
                        extra_why = why
                        _write_kv(_holder_file(d, k), dict(me, since=int(time.time()), stage='работает',
                                                           free_gb=round(free_k, 1), yields=yields, slot=k,
                                                           run_t=f'{time.time():.2f}'))
                        return k
                fcntl.flock(fds[k], fcntl.LOCK_UN)     # держатели сменились во время допуска — заново на следующем шаге
                return 0
            if what != 'слот 1' and (what != refused[0] or (report > 0 and time.time() - refused[1] >= report)):
                note(f'дополнительный слот не даю — жду {what}: {why}')
                refused[:] = [what, time.time()]
            break
        return 0

    def backfill(tk: str) -> int:
        """ОБГОН (T-79): я не первый; все впереди, кто может взять дополнительный слот, не проходят по памяти, я — проходит:
        беру свободный слот 2…N сразу (как `grab`, ждать память в нём нельзя). Закрыт, пока голова ждёт дольше
        HEAVY_SLOT_BACKFILL_MIN, и пока свободен слот 1 (его берёт голова). РЕЗЕРВ ПРОБЫ (T-20261110-29): свободен только резерв —
        он не слот впереди стоящих обычных (их не ждём, защита головы его не закрывает); ждём только впереди стоящих класса ≥ 1.
        → номер слота или 0."""
        nonlocal extra_why, said_closed, said_open, said_hold
        lim = backfill_s()
        if not is_held(1):
            return 0
        free_k = [k for k in ids[1:] if not is_held(k)]
        res_only = bool(free_k) and all(k in res_ids for k in free_k)
        if lim <= 0 and not res_only:
            return 0
        res = reserve_gb()
        if not free_k or mem_available_gb() - res < own:      # дешёвые отсечки до разбора держателей
            return 0
        if pr < 1 and cores > _core_room(d, 0, n)[0]:      # и по ядрам (T-75: дешевле доли памяти — записи и /proc/stat)
            return 0
        with _qlock(d):                               # решение и запись держателя — одним шагом против других обгоняющих
            live = _tickets(d)
            pos = next((i for i, x in enumerate(live) if x[1] == tk), -1)
            if pos <= 0:
                return 0
            if any(k > legacy_top() for k in free_k) and _legacy_waiting(d, live):
                free_k = [k for k in free_k if k <= legacy_top()]   # переход (T-75): старая версия слоты сверх не видит
                if not free_k:
                    return 0
                res_only = all(k in res_ids for k in free_k)
            who, waited = _head_wait(d, live)
            # T-20261125-90 (25.11 заказы «Фото по кнопке» стояли 20+ мин — мелкие обычные их обгоняли, освобождённая память уходила им): голова класса ≥ hold_min_prio
            # не обгоняется младшими, пока по замерам пройдёт в окно (_head_eta не None) и ждёт не дольше hold_max_wait_min; память копится под неё. Тот же класс — как прежде.
            mcls = _cls(me, time.time(), prio_age_s())
            state, swhy = bypass_state(d, n, live, who, waited, mcls, res_only)
            if state == 'senior':
                if not said_hold:
                    note(f'не обгоняю голову {who} ({swhy}): память копится под неё')
                    said_hold = True
                return 0
            if state == 'closed':
                if not said_closed:
                    note(f'обгон закрыт: голова {who} ждёт {waited / 60:.0f} мин (≥ {lim / 60:g}) — новые не стартуют, '
                         f'слоты стекают к ней; жду по очереди')
                    said_closed = True
                return 0
            if state in ('open_eta', 'open_bg') and waited >= lim and not said_open:   # Б (T-20261125-74): закрывать нечем или незачем — мелкие идут
                note(f'обгон открыт, хотя голова {who} ждёт {waited / 60:.0f} мин (≥ {lim / 60:g}): {swhy}')
                said_open = True
            # ядра (T-20261111-17): обгоняет только тот, кто проходит и по ядрам; впереди проходящий — и по памяти, и по
            # ядрам (класс ≥ 1 бюджет ядер не ждёт; шире бюджета при держателях не проходит никогда — ждёт слот 1).
            # Ядра — до памяти (T-75): доля памяти держателей — PSS их деревьев, дорого
            croom = _core_room(d, 0, n)[0]            # по факту (T-75) или по заявкам — как в допуске
            if pr < 1 and cores > croom:
                return 0
            others = _holders_need(d, 0, n)[0]
            room = mem_available_gb() - others - res
            if own > room:
                return 0
            for i, (_, _, kv) in enumerate(live[:pos]):
                if kv.get('proxy') == '1' or (i > 0 and kv.get('bf') != '1'):
                    continue                          # старая версия не в голове сама не обгоняет — её не ждём
                if res_only and prio_clamp(kv.get('prio') or 0) < 1:
                    continue                          # резерв пробы обычному не достанется — его не ждём
                try:
                    th = float(kv.get('eff_gb') or kv['min_gb'])
                except (KeyError, ValueError):
                    continue
                if th <= room and (cores_of(kv) <= croom or prio_clamp(kv.get('prio') or 0) >= 1):
                    return 0                          # впереди тот, кто проходит, — его очередь
            hd = live[0][2]
            for k in free_k:
                try:
                    fcntl.flock(fds[k], fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                ok, why, free_k_gb, _ = _admit(d, k, own, n, cores, pr)
                if ok:
                    h_th = _num(hd.get('eff_gb') or hd.get('min_gb'))
                    try:
                        h_mem = float(hd.get('eff_gb') or hd.get('min_gb')) <= room
                    except (TypeError, ValueError):
                        h_mem = False
                    blk = (f'ядер {cores_of(hd):g} не проходит: свободно ядер {round(croom, 1):g} из {cores_budget():g}, '
                           f'место {room:.1f} ГБ' if h_mem else f'порог {h_th} не проходит: место {room:.1f} ГБ')
                    extra_why = (f"обогнал голову {hd.get('label', '?')} ({blk}; "
                                 f"голова ждёт {waited / 60:.0f} мин из {lim / 60:g}); {why}")
                    _write_kv(_holder_file(d, k), dict(me, since=int(time.time()), stage='работает',
                                                       free_gb=round(free_k_gb, 1), yields=yields, slot=k, backfill=1,
                                                       over=hd.get('label', '?'), run_t=f'{time.time():.2f}'))
                    return k
                fcntl.flock(fds[k], fcntl.LOCK_UN)
        return 0
    try:
        while True:                                   # круг: билет → очередь → слот → память (или уступка → новый билет)
            ticket = _take_ticket(d, dict(me, yields=yields), keep)
            my_n, keep = int(os.path.basename(ticket)[:8]), None
            said, head, t_chk, t_extra, t_bf = False, False, -1e9, -1e9, -1e9
            t_cx, t_ut = -1e9, time.time()
            fact = fact_on()
            while True:
                now = time.time()
                if fact:
                    _CPU.sample()                     # своё окно занятости, пока жду (T-75; не чаще раза в 0,2 с)
                if now - t_cx >= min(step, 0.5):  # T-20261125-74: отмена, биение билета, билет снят сторожем
                    t_cx = now
                    if _cancelled(d):
                        note('отменён (--cancel): билет снят, команда не запускалась')
                        raise SlotCancelled(label) from None
                    if not os.path.exists(ticket):
                        note('билет снят (нет биения дольше HEAVY_SLOT_BEAT_STALE) — встаю в конец очереди заново')
                        ticket = _take_ticket(d, dict(me, yields=yields))
                        my_n, said, head, t_chk = int(os.path.basename(ticket)[:8]), False, False, -1e9
                    elif now - t_ut >= beat_s():
                        t_ut = now
                        with contextlib.suppress(OSError):
                            os.utime(ticket, None)
                if now - t_chk >= step:               # первого не сдвинуть (новые — в конец): сверка раз в step
                    head, t_chk = _my_turn(d, ticket), now
                k = 0
                if head:
                    k = grab(top > 1 and now - t_extra >= step)
                    if top > 1 and now - t_extra >= step:
                        t_extra = now
                    if k < 0:                         # впереди встал старший класс — я больше не первый
                        head, k = False, 0
                elif top > 1 and now - t_bf >= step:  # не первый — обгон в свободный дополнительный слот (T-79)
                    t_bf = now
                    k = backfill(ticket)
                if k:
                    break
                if not said:
                    h = _read_kv(holder_p) or {}
                    note(f"ждёт очередь: держит {h.get('label', '?')} pid={h.get('pid', '?')}, билет {os.path.basename(ticket)}"
                         + (f', приоритет {pr}' if pr else ''))
                    said = True
                if timeout is not None and time.time() - t0 >= timeout:
                    note(f'не дождался очереди за {round(time.time() - t0)} с (--timeout {timeout:g}) — не запускаю')
                    raise SlotTimeout(label) from None
                time.sleep(head_step if head else step)  # первый опрашивает часто — старый (раз в 1 с) не обгонит
            got, slot, fd = True, k, fds[k]
            t_lock = time.time() - t0
            if slot > 1:                              # второй слот: память проверена при допуске, стартует сразу
                _unlink(ticket)
                ticket = None
                free = mem_available_gb()
                holder_p = _holder_file(d, slot)
                break
            t_mem = time.time()
            _write_kv(holder_p, dict(me, since=int(t_mem), stage='память', yields=yields))
            _unlink(ticket)                           # после записи держателя: следующий первый уже видит мой порог
            ticket = None
            last, yielded, what0 = -1e9, False, ''
            ok, why, free, what = _need(d, 1, own, n, cores, pr)
            while not ok:
                if _cancelled(d):                     # T-20261125-74: слот возвращает finally (запись и замок), команда не стартовала
                    note('отменён (--cancel) во время ожидания памяти: слот возвращаю, команда не запускалась')
                    raise SlotCancelled(label)
                if time.time() - last >= report or what != what0:
                    note(f'держит очередь, ждёт {what}: {why} (опрос раз в {poll:g} с; '
                         + ('живое демо важнее)' if what == 'память' else 'без толкучки на процессоре)'))
                    last, what0 = time.time(), what
                if timeout is not None and time.time() - t0 >= timeout:
                    note(f'не дождался памяти за {round(time.time() - t0)} с (--timeout {timeout:g}) — не запускаю')
                    raise SlotTimeout(label)
                if time.time() - t_mem >= yield_s:
                    oth, _, any_h = _holders_need(d, 1, n)
                    croom = _core_room(d, 1, n)[0]
                    hold_p = prio_cfg()['hold_min_prio']
                    my_c = _cls(me, time.time(), prio_age_s())
                    w = (_fits_now(d, os.getpid(), free - oth - reserve_gb() if any_h else free, croom,
                                   my_c if hold_p > 0 and my_c >= hold_p else 0)
                         if yields < max_y else None)
                    if w:
                        yields += 1
                        note(f"уступил очередь: ждал память {_sec(time.time() - t_mem)} с, {why}; "
                             f"{w.get('label')} pid={w.get('pid')} (порог {w.get('min_gb')}) проходит — встаю в конец "
                             f"(уступка {yields} из {max_y})")
                        h = _read_kv(holder_p) or {}
                        if h.get('pid') == str(os.getpid()):
                            _unlink(holder_p)
                        fcntl.flock(fd, fcntl.LOCK_UN)
                        got, yielded = False, True
                        break
                    if yields >= max_y and yields > 0 and not said_starve:
                        note(f'уступок {yields} из {max_y} — дальше жду память, держа очередь (защита от голодания)')
                        said_starve = True
                # пока жду память — слот не мой по праву: пришёл ожидающий старшего класса — отдаю сразу, встаю на своё место
                # (опрос раз в step, память — раз в poll; порог памяти он ждёт так же — обходится только очередь; T-20261109-31)
                t_end, w = time.time() + poll, None
                while True:
                    w = _outranked(d, me)
                    if fact_on():
                        _CPU.sample()                 # окно занятости — и пока держу слот 1 в ожидании (T-75)
                    if w or time.time() >= t_end:
                        break
                    time.sleep(min(step, max(t_end - time.time(), 0.0)))
                if w:
                    note(f"отдал слот старшему классу: {w.get('label')} pid={w.get('pid')} (приоритет "
                         f"{_cls(w, time.time(), prio_age_s())}) — сам ждал память {_sec(time.time() - t_mem)} с, {why}; "
                         f"встаю в очередь со своим билетом {my_n}")
                    h = _read_kv(holder_p) or {}
                    if h.get('pid') == str(os.getpid()):
                        _unlink(holder_p)
                    fcntl.flock(fd, fcntl.LOCK_UN)
                    got, yielded, keep = False, True, my_n
                    break
                ok, why, free, what = _need(d, 1, own, n, cores, pr)
            if not yielded:
                break
        waited = time.time() - t0
        if slot == 1:
            _write_kv(holder_p, dict(me, since=int(time.time()), stage='работает', free_gb=round(free, 1), yields=yields,
                                     run_t=f'{time.time():.2f}'))
        note(f'взял: ждал {_sec(waited)} с (очередь {_sec(t_lock)}, память {_sec(waited - t_lock)}), свободно {free:.1f} ГБ'
             + (f', уступок {yields}' if yields else '') + f', ядер {cores:g}' + (', долгая' if long else '')
             + (f', приоритет {pr}' if pr else '')
             + (f'; слот {slot}: {extra_why}' if slot > 1 else ''))
        info.update(waited_s=round(waited, 1), free_gb=free, fd=fd, yields=yields, eff_gb=own, slot=slot)
        old = os.environ.get('HEAVY_SLOT_HELD')
        os.environ['HEAVY_SLOT_HELD'] = str(os.getpid())
        old_c = os.environ.get('HEAVY_SLOT_CORES')
        os.environ['HEAVY_SLOT_CORES'] = cores_env(cores)   # T-17/2: ребёнок ограничивает себя (vitest — maxWorkers)
        long_s = _env_f('HEAVY_SLOT_LONG_S', 2700)
        meter = _Meter(label, os.getpid(), max(0.05, _env_f('HEAVY_SLOT_SAMPLE', 5)), long_s, holder_p, own, declared=min_gb)
        meter.start()
        t_run = time.time()
        try:
            yield info
        finally:
            if old is None:
                os.environ.pop('HEAVY_SLOT_HELD', None)
            else:
                os.environ['HEAVY_SLOT_HELD'] = old
            if old_c is None:
                os.environ.pop('HEAVY_SLOT_CORES', None)
            else:
                os.environ['HEAVY_SLOT_CORES'] = old_c
            peak, peak_rss = meter.stop()
            hold = time.time() - t_run
            log(label, f'отпустил: держал {_sec(hold)} с; пик памяти дерева {peak:.2f} ГБ (RSS {peak_rss:.2f}), тип {typ}, '
                       f'порог {min_gb:g}' + (f' (по замеру {own:.2f})' if own < min_gb else '')
                + (f'; WARN: держание дольше {long_s / 60:g} мин' if hold > long_s else '')
                + ((lambda o: f'; ПЕРЕБОР ×{o[0]:.1f} (заявил {min_gb:g}, пик {peak:.1f}) — в следующий раз --min-gb {o[1]:g}' if o else '')(overrun_of(min_gb, peak))))
            _record(d, typ, label, peak, peak_rss, hold, min_gb, own)
    finally:
        if ticket:
            _unlink(ticket)
        _unlink(_cancel_mark(d, os.getpid()))
        if got:
            h = _read_kv(holder_p) or {}
            if h.get('pid') == str(os.getpid()):
                _unlink(holder_p)                 # под замком: новый держатель свой файл ещё не пишет
        if got:
            # T-20261120-162: flock привязан к ОТКРЫТОМУ ФАЙЛУ, а не к fd — пока у какого-нибудь потомка команды (осиротевший Xvfb после
            # xvfb-run: `pass_fds` отдаёт fd всему дереву) осталась копия, одного close мало и слот висит занятым без записи (фантом в 2 ядра,
            # голова очереди ждёт ядра). Явный LOCK_UN отпускает замок для всех копий. Только при НОРМАЛЬНОМ уходе держателя: если
            # обёртку убили (SIGKILL), finally не идёт и слот держит живая команда — как и задумано.
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)
        for f in fds.values():
            os.close(f)                           # закрытие отпускает замок, если копий нет; с копиями — уже снят LOCK_UN выше


# ---------------------------------------------------------------- обёртка и статус

def _lock_fd_pids(lock: str) -> list:
    """Процессы (свои), у которых открыт файл замка: держатель и его потомки с унаследованным замком, ожидающие."""
    st = os.stat(lock)
    out = []
    for p in os.listdir('/proc'):
        if not p.isdigit():
            continue
        fdd = f'/proc/{p}/fd'
        try:
            for f in os.listdir(fdd):
                try:
                    s = os.stat(os.path.join(fdd, f))
                except OSError:
                    continue
                if (s.st_dev, s.st_ino) == (st.st_dev, st.st_ino):
                    out.append(int(p))
                    break
        except OSError:
            continue
    return out


def _proc(pid: int) -> str:
    try:
        cmd = open(f'/proc/{pid}/cmdline', 'rb').read().replace(b'\0', b' ').decode(errors='replace').strip()
        state = open(f'/proc/{pid}/stat', encoding='utf-8', errors='replace').read().rsplit(')', 1)[1].split()[0]
    except OSError:
        return 'нет процесса'
    return f'состояние {state} · {cmd[:120]}'


def _ago(since: str | None) -> str:
    try:
        s = int(time.time() - int(since or 0))
    except ValueError:
        return '?'
    return f"с {time.strftime('%H:%M:%S', time.localtime(int(since)))} ({s // 60} мин {s % 60} с)"


def waiting(min_prio: int = 0) -> int:
    """Сколько живых билетов ждут с объявленным классом ≥ min_prio (T-20261110-29: предохранитель воркера пробы считает только
    свой класс — обычные его не задерживают, задание идёт впереди них и в резерв). min_prio 0 — все, со старой версией без билета."""
    d = os.path.dirname(_lock_file())
    live = _tickets(d)
    if min_prio <= 0:
        proxied = {kv.get('pid') for _, _, kv in live if kv.get('proxy') == '1'}
        w = os.path.join(d, 'wait')
        old = sum(1 for f in os.listdir(w) if f.isdigit() and str(f) not in proxied and _alive(int(f)))
        return len(live) + old
    return sum(1 for _, _, kv in live if kv.get('proxy') != '1' and prio_clamp(kv.get('prio') or 0) >= min_prio)


def _own_pid(pid: int) -> bool:
    """Процесс принадлежит тому же пользователю, что и я (чужой билет не снимаем)."""
    try:
        return os.stat(f'/proc/{pid}').st_uid == os.getuid()
    except OSError:
        return False


def cancel(target: str, out=sys.stdout) -> int:
    """`--cancel <метка|pid|номер билета>` (T-20261125-74): снять СВОЙ билет без kill. Билет убирается сразу (голова идёт дальше), на
    процесс кладётся метка `cancel/<pid>` — ожидающий сам выходит (rc 125). Держатель слота 1, ждущий память, — только метка. Идущий
    с командой, чужой (другой uid) и ожидающий старой версии (заместитель) — отказ с причиной. → 0 снято, 1 не найдено, 3 отказ."""
    pr = lambda s: print(s, file=out)  # noqa: E731
    d = os.path.dirname(_lock_file())
    target = str(target).strip()
    if not target:
        pr('heavy-slot: --cancel <метка|pid|номер билета>')
        return 2
    os.makedirs(os.path.join(d, 'wait'), exist_ok=True)

    def hit(kv: dict, name: str = '') -> bool:
        t = str(kv.get('ticket') or '')
        return target in (kv.get('label'), str(kv.get('pid')), name, t, t.lstrip('0'), name[:8].lstrip('0'))
    done, refused, marked = [], [], []
    with _qlock(d):
        live = _tickets(d, clean=True)                 # умершие и не бьющиеся уже убраны разбором
        for _, path, kv in live:
            if not hit(kv, os.path.basename(path)):
                continue
            who = f"{kv.get('label', '?')} pid={kv.get('pid')} билет {os.path.basename(path)}"
            try:
                pid = int(kv.get('pid', ''))
            except ValueError:
                continue
            if kv.get('proxy') == '1':
                refused.append(f'{who}: процесс старой версии без билета — отмену не понимает, снять нельзя')
            elif kv.get('beat') != '1':
                refused.append(f'{who}: процесс старой версии (билет без биения) — отмену не понимает, снять нельзя')
            elif not _own_pid(pid):
                refused.append(f'{who}: чужой процесс (не мой пользователь) — не снимаю')
            else:
                _mark_cancel(d, pid)                    # метка раньше билета: ожидающий, не найдя билет, видит отмену, а не «снят сторожем»
                _unlink(path)
                done.append(f'{who} — снят, ожидающий выйдет сам (rc {CANCEL_RC})')
                marked.append(pid)
        for k in range(1, all_slots() + 1):
            h = _read_kv(_holder_file(d, k))
            if not h or not is_held(k) or not hit(h):
                continue
            who = f"{h.get('label', '?')} pid={h.get('pid')} слот {k}"
            try:
                pid = int(h.get('pid', ''))
            except ValueError:
                continue
            if pid in marked:
                continue
            if h.get('stage') != 'память':
                refused.append(f'{who}: уже ВЫПОЛНЯЕТ команду — отмена только у ожидающих; остановка — своей командой')
            elif h.get('beat') != '1':
                refused.append(f'{who}: процесс старой версии — отмену не понимает, снять нельзя')
            elif not _own_pid(pid):
                refused.append(f'{who}: чужой процесс (не мой пользователь) — не снимаю')
            else:
                _mark_cancel(d, pid)
                done.append(f'{who} (ждёт память) — отмена передана, слот вернётся сам (rc {CANCEL_RC})')
    for ln in done:
        pr('ОТМЕНЕНО: ' + ln)
    for ln in refused:
        pr('НЕ СНЯТО: ' + ln)
    if not done and not refused:
        pr(f'heavy-slot: «{target}» среди билетов и ждущих память не найден (метка, pid или номер билета; --status)')
    for f in os.listdir(os.path.join(d, 'cancel')) if os.path.isdir(os.path.join(d, 'cancel')) else []:
        if f.isdigit() and not _alive(int(f)):
            _unlink(os.path.join(d, 'cancel', f))       # метки умерших процессов — прочь
    log('cancel', f'--cancel {target}: снято {len(done)}, отказ {len(refused)}')
    return 0 if done else (3 if refused else 1)


def rebook(apply: bool = False, out=sys.stdout) -> int:
    """`--rebook [--apply]` (T-20261125-76): держатели ПЕРЕЗАЯВЛЯЮТ бронь по живому пику — штатно, без kill и без ручной правки файлов. ЗАЧЕМ: ожидающие ОЧЕРЕДИ СТАРОГО КОДА (до T-74)
    считают долю держателя по заявке (`eff_gb` его записи) и не знают про живой пик (`live_share`): 25.11 четыре шарда по 3 ГБ держали 0,3–0,65, «бронь» 10,8 ГБ стояла против головы 88 мин,
    хотя новый код (`--status`) видел место. Команда пишет в запись такого держателя ту же эффективную заявку, что считает новый код: max(factor × живой пик, floor_gb) — но только держателю,
    который держит ≥ live_share.min_s, ЖДЁТ НЕ память (`работает`) и чья новая заявка ниже прежней; повышать не умеет. Живой пик — максимум из `lpeak`/`peak_gb` записи и нескольких замеров
    PSS дерева подряд (HEAVY_SLOT_REBOOK_SAMPLES, шаг HEAVY_SLOT_REBOOK_GAP, с). Без `--apply` — сухо: что и кому было бы записано. С `--apply` — под замком очереди, атомарно (`rename`),
    в записи остаётся `rebook=<прежняя заявка>`; держатель время от времени перезаписывает свою запись (замер) и мог стереть правку — после записи проверяю через
    HEAVY_SLOT_REBOOK_VERIFY_S (с) и при необходимости пишу снова (до 3 раз). Если держатель потом вырастет — старое правило «превышение» (T-91: пик или память сейчас выше заявки) возвращает
    долю к max(объявленное, пик) само, повторять не надо. → 0."""
    pr = lambda s: print(s, file=out)  # noqa: E731
    d = os.path.dirname(_lock_file())
    cfg = live_cfg()
    now = time.time()
    rows, cand = [], []
    for k in range(1, all_slots() + 1):
        if not is_held(k):
            continue
        h = _read_kv(_holder_file(d, k)) or {}
        label = h.get('label', '?')
        try:
            cur = float(h.get('eff_gb') or h['min_gb'])
            pid = int(h.get('pid', ''))
        except (KeyError, ValueError):
            rows.append(f'  слот {k} · {label}: оставлен — заявка или pid в записи не читаются')
            continue
        if h.get('stage') != 'работает':
            rows.append(f'  слот {k} · {label}: оставлен — ждёт {h.get("stage", "?")}, не выполняет команду')
            continue
        try:
            held = now - float(h.get('run_t') or h.get('since') or now)
        except ValueError:
            held = 0.0
        if cfg['min_s'] <= 0:
            rows.append(f'  слот {k} · {label}: оставлен — живой пик выключен (live_share.min_s ≤ 0)')
            continue
        if held < cfg['min_s']:
            rows.append(f'  слот {k} · {label}: оставлен — держит {held:.0f} с < {cfg["min_s"]:g} с (live_share.min_s)')
            continue
        cand.append((k, h, label, cur, pid, held))
    peak: dict = {}
    for k, h, label, cur, pid, held in cand:
        p = 0.0
        for key in ('lpeak', 'peak_gb'):
            with contextlib.suppress(ValueError):
                p = max(p, float(h.get(key) or 0))
        peak[k] = p
    samples, gap = max(int(_env_f('HEAVY_SLOT_REBOOK_SAMPLES', 3)), 1), _env_f('HEAVY_SLOT_REBOOK_GAP', 1.0)
    for i in range(samples):
        for k, h, label, cur, pid, held in cand:
            peak[k] = max(peak[k], tree_mem(pid, label)[0])
        if i < samples - 1 and cand:
            time.sleep(gap)
    plan = []
    for k, h, label, cur, pid, held in cand:
        new = round(max(cfg['factor'] * peak[k], cfg['floor_gb']), 3)
        if new >= cur - 0.05:
            rows.append(f'  слот {k} · {label}: оставлен — заявка {cur:g} ГБ не выше, чем по живому пику ({peak[k]:.2f} → {new:g})')
        else:
            plan.append((k, label, cur, new, pid, peak[k], held))
    tag = 'ЗАПИСАНО' if apply else 'БЫЛО БЫ ЗАПИСАНО (сухо; `--apply` — записать)'
    for k, label, cur, new, pid, pk, held in plan:
        rows.insert(0, f'  слот {k} · {label}: заявка {cur:g} → {new:g} ГБ (живой пик {pk:.2f}, держит {held / 60:.0f} мин)')
    pr(f'REBOOK: держателей {len([k for k in range(1, all_slots() + 1) if is_held(k)])}, перезаявить {len(plan)} — {tag if plan else "нечего менять"}')
    for ln in rows:
        pr(ln)
    if not apply or not plan:
        return 0
    wrote = {}
    for attempt in range(3):
        with _qlock(d):
            for k, label, cur, new, pid, pk, held in plan:
                h = _read_kv(_holder_file(d, k))
                if not h or h.get('pid') != str(pid) or not is_held(k):
                    wrote[k] = 'ушёл или сменился'
                    continue
                try:
                    if abs(float(h.get('eff_gb') or h['min_gb']) - new) < 0.0005:
                        wrote.setdefault(k, 'записано')
                        continue
                except (KeyError, ValueError):
                    continue
                h['rebook'] = f'{cur:g}'
                h['eff_gb'] = f'{new:.3f}'
                _write_kv(_holder_file(d, k), h)
                wrote[k] = f'записано (попытка {attempt + 1})'
        time.sleep(_env_f('HEAVY_SLOT_REBOOK_VERIFY_S', 1.0))
    for k, label, cur, new, pid, pk, held in plan:
        h = _read_kv(_holder_file(d, k)) or {}
        okk = h.get('pid') == str(pid) and abs(float(h.get('eff_gb') or 0) - new) < 0.0005
        pr(f'  итог слот {k} · {label}: ' + (f'eff_gb={new:g} закреплено' if okk else wrote.get(k) or '❗ держатель перезаписал запись — повторить --rebook --apply'))
        log(label, f'--rebook: заявка {cur:g} → {new:g} ГБ по живому пику {pk:.2f} ({"ok" if okk else wrote.get(k, "не закреплено")})')
    return 0


def status(out=sys.stdout) -> int:
    n = all_slots()
    d = os.path.dirname(_lock_file())
    live = _tickets(d)
    waiters = [dict(kv, ticket=f"{kv.get('ticket')} (за старую версию без билета)") if kv.get('proxy') == '1' else kv
               for _, _, kv in live]                               # по порядку билетов: первый — следующий
    proxied = {w['pid'] for w in waiters if w.get('proxy') == '1'}
    names = [f for f in os.listdir(os.path.join(d, 'wait')) if '.tmp' not in f]
    dead = sum(1 for f in names if _is_ticket(f)) - len(waiters)
    for f in sorted(f for f in names if f.isdigit()):             # старая версия, заместителя ещё не выдали
        w = _read_kv(os.path.join(d, 'wait', f))
        if w and w.get('pid', '').isdigit() and _alive(int(w['pid'])) and w['pid'] not in proxied:
            waiters.append(dict(w, ticket='без билета'))
    pr = lambda s: print(s, file=out)  # noqa: E731
    any_held, stale = False, False
    for k in range(1, n + 1):
        lock = _lock_file(k)
        held = is_held(k)
        h = _read_kv(_holder_file(d, k))
        tag = (f' · слот {k}' if k > 1 else '') + (' (резерв пробы)' if k in reserve_ids() else '')
        if held and h and _alive(int(h.get('pid', 0) or 0)):
            eff = h.get('eff_gb')
            eff_s = f" (по замеру {float(eff):.2f})" if eff and float(eff) < float(h.get('min_gb') or 0) else ''
            if h.get('peak_gb'):
                with contextlib.suppress(ValueError):
                    eff_s += f" · превысил порог: пик {float(h['peak_gb']):.2f} ГБ — доля по факту"
            fact_s = ''
            if fact_on() and h.get('fcpu'):
                with contextlib.suppress(ValueError):
                    fact_s = f" · факт {float(h['fcpu']):.1f}"   # CPU дерева за окно (T-75)
            cpu_s = (f" · ядер {cores_of(h):g}" + (' (старая версия — по умолчанию)' if 'cores' not in h else '') + fact_s
                     + (f" · долгая, nice {_nice_of(int(h['pid']))}" if h.get('long') == '1' else ''))
            pr(f"ДЕРЖИТ: {h['label']} · pid {h['pid']} · {h.get('stage', '?')} {_ago(h.get('since'))} · порог {h.get('min_gb')} ГБ"
               + eff_s + cpu_s + (f" · уступок {h['yields']}" if h.get('yields') not in (None, '0') else '')
               + (f" · обогнал голову {h.get('over', '?')}" if h.get('backfill') == '1' else '') + tag)
            a, b = tree_mem(int(h['pid']), h['label'])
            pr(f"  процесс: {_proc(int(h['pid']))}")
            pr(f"  память дерева сейчас: {a:.2f} ГБ (RSS {b:.2f})")
            with contextlib.suppress(ValueError):
                decl = float(h.get('min_gb') or 0)
                ov = overrun_of(decl, max(float(h.get('over_peak') or 0), a))
                if ov:
                    pr(f"  ПЕРЕБОР ×{ov[0]:.1f}: заявил {decl:g} ГБ, пик {max(float(h.get('over_peak') or 0), a):.1f} ГБ — рекомендую --min-gb {ov[1]:g}"
                       + (f" · из-за доли по факту ждут: {len(waiters)}" if waiters else ''))
            with contextlib.suppress(ValueError):
                # T-20261125-90: удалённый драйвер платной машины (ядер ≤ 1, факт памяти ≤ порога лёгкого) с заявкой выше порога лёгкого — бронь против головы очереди
                rgb, decl2 = _env_f('HEAVY_SLOT_REMOTE_GB', 1.0), float(h.get('eff_gb') or h.get('min_gb') or 0)
                held_s = time.time() - float(h.get('run_t') or h.get('since') or time.time())
                if (h.get('stage') == 'работает' and decl2 > rgb and a <= rgb and cores_of(h) <= _env_f('HEAVY_SLOT_REMOTE_CORES', 1.0)
                        and held_s >= prio_cfg()['driver_warn_s']):
                    pr(f"  ДРАЙВЕР С ТЯЖЁЛОЙ БРОНЬЮ: заявка {decl2:g} ГБ при факте {a:.2f} ГБ, ядер {cores_of(h):g} — место держит впустую; "
                       f"`--rebook --apply` перезаявит по живому пику (после live_share.min_s), в следующий раз `--min-gb 1` (лёгкий держатель)")
            if h.get('cmd'):
                pr(f"  команда: {h['cmd']}")
        elif held:
            wp = {int(w['pid']) for w in waiters}
            owners = [p for p in _lock_fd_pids(lock) if p not in wp]
            who = f"{h['label']} pid {h['pid']} — процесса уже нет" if h else 'файла держателя нет'
            pr(f'ДЕРЖИТ{f" (слот {k})" if k > 1 else ""}: замок занят, держатель по записи: {who}; '
               'замок держат (унаследовали): '
               + ('; '.join(f'pid {p} {_proc(p)}' for p in owners) or 'не видно (чужой пользователь?)'))
        any_held = any_held or held
        stale = stale or bool(h and not held)
    lights = []
    for k in light_ids():
        if is_held(k):
            h = _read_kv(_holder_file(d, k)) or {}
            if h and _alive(int(h.get('pid', 0) or 0)):
                lights.append(h)
    for h in lights:
        pr(f"ЛЁГКИЙ: {h.get('label')} · pid {h.get('pid')} · {h.get('stage', '?')} {_ago(h.get('since'))} · заявка {h.get('min_gb')} ГБ, ядер {cores_of(h):g}"
           f" · слот {h.get('slot')} (за обычными, очередь и заявки не занимает)")
    if not any_held:
        pr('СВОБОДНО: очередь никто не держит' + (' (запись держателя устарела — процесс умер)' if stale else ''))
    anyp = any(prio_clamp(w.get('prio') or 0) for w in waiters)
    pr(f'ЖДУТ: {len(waiters)}' + ((' (по порядку выдачи: приоритет, потом приход)' if anyp else ' (по порядку прихода)')
                                  if waiters else '')
       + ''.join(f"\n  {k}. {w['label']} · pid {w['pid']} · {w.get('stage')} {_ago(w.get('since'))}"
                 f" · порог {w.get('min_gb')} ГБ · ядер {cores_of(w):g}" + (' · долгая' if w.get('long') == '1' else '')
                 + f" · билет {w.get('ticket')}"
                 + (f" · приоритет {w['prio']}" if prio_clamp(w.get('prio') or 0) else '')
                 + (f" · уступок {w['yields']}" if w.get('yields') not in (None, '0') else '')
                 for k, w in enumerate(waiters, 1))
       + (f'\n  (записей умерших ожидающих: {dead} — не считаются)' if dead else ''))
    if slots() > 1:
        lim, (who, w) = backfill_s(), _head_wait(d, live)
        if lim <= 0:
            pr('ОБГОН: выключен (HEAVY_SLOT_BACKFILL_MIN ≤ 0) — строго по порядку прихода')
        elif who:
            hcl = _cls(_head_kv(d, live, who), time.time(), prio_age_s())
            try:                       # то же решение, что у backfill: для равного по классу (общая строка) и для обычного (класс 0)
                state, swhy = bypass_state(d, n, live, who, w, hcl)
                junior = bypass_state(d, n, live, who, w, 0)[0] if hcl > 0 else state
            except (OSError, RuntimeError) as e:
                state, swhy, junior = '', f'{e}', ''
            if state == 'closed':
                pr(f'ОБГОН: обгон закрыт: голова {who} ждёт {w / 60:.0f} мин (≥ {lim / 60:g}) — новые не стартуют, слоты стекают к ней')
            elif state in ('open_eta', 'open_bg') and w >= lim:
                pr(f'ОБГОН: открыт, хотя голова {who} ждёт {w / 60:.0f} мин (≥ {lim / 60:g}): {swhy}')
            elif state:
                pr(f'ОБГОН: открыт — голова {who} ждёт {w / 60:.0f} мин из {lim / 60:g}; не проходит по памяти или ядрам — свободный '
                   'дополнительный слот берёт следующий, кто проходит')
            else:
                pr(f'ОБГОН: не посчитать ({swhy})')
            if junior == 'senior':
                pr(f'ГОЛОВА СТАРШЕГО КЛАССА: {who} (класс {hcl}) — младшие её не обгоняют до {prio_cfg()["hold_max_wait_min"]:g} мин ожидания, память копится под неё '
                   '(`rules/heavy-slot.json` → priority)')
    try:
        pr(f'ПАМЯТЬ: свободно {mem_available_gb():.1f} ГБ')
    except (OSError, RuntimeError) as e:
        pr(f'ПАМЯТЬ: не прочитать ({e})')
    used, _ = _holders_cores(d, 0, n, strict=False)
    budget = cores_budget()
    try:
        with open('/proc/loadavg', encoding='ascii') as f:
            la = f.read().split()[0]
    except (OSError, IndexError):
        la = '?'
    src = 'HEAVY_SLOT_CORES_BUDGET' if os.environ.get('HEAVY_SLOT_CORES_BUDGET') else 'nproc'
    rule = ('при других держателях допуск по факту — строка ниже' if fact_on()
            else f'новый ждёт, если держатели + свои > {budget:g}')
    pr(f'ЯДРА: держатели {used:g} из {budget:g} ({src}; {rule}; долгие — nice {long_nice()}) · нагрузка за 1 мин {la}')
    if fact_on():
        f = cpu_fact(d, n)
        s_win = _env_f('HEAVY_SLOT_STATUS_CPU_S', 0)
        if f is None and s_win > 0:              # держатели замер ещё не написали — своё короткое окно, только по просьбе:
            #                                      --status не ждёт (T-75/2: его зовут в циклах и самопроверке)
            _CPU.sample()
            time.sleep(s_win)
            m = _CPU.busy(win=s_win)
            f = (m[0], m[1], f'своё окно {s_win:g} с — грубо') if m else None
        if f is None:
            pr('ЯДРА ПО ФАКТУ: свежего замера держателей нет — допуск по заявкам, пока окно не наберётся '
               '(своё окно --status — HEAVY_SLOT_STATUS_CPU_S=1)')
        else:
            busy, win, fsrc = f
            warm, wparts = _warm_reserve(d, 0, n, strict=False)
            mg, cap = cpu_margin(), cores_overcommit() * budget
            room = min(budget - busy - warm - mg, cap - used)
            pr(f'ЯДРА ПО ФАКТУ: занято {busy:.1f} из {budget:g} за {win:.0f} с ({fsrc}) → свободно по факту '
               f'{budget - busy:.1f} ядер'
               + (f'; в разгоне {warm:.1f} ({", ".join(wparts)})' if wparts else '')
               + f'; запас {mg:g}, заявки держателей ≤ {cap:g} → войдёт задача до {max(room, 0):.1f} ядер'
               + ('' if used else ' (сейчас одиночная — по заявке)'))
    if slots() > 1:
        res = reserve_gb()
        line = (f'СЛОТОВ: {slots()} (дополнительный — только пока занят другой и свободно ≥ Σ держателей max(порог − память, 0)'
                f' + свой + запас {res:.1f} ГБ; иначе по одному)'
                + (f'; по факту ядер — до {max_slots()} обычных (HEAVY_SLOT_MAX_SLOTS)' if max_slots() > slots() else '')
                + (f' + резерв пробы {prio_slots()} (только приоритет ≥ 1, допуск тот же)' if prio_slots() else ''))
        with contextlib.suppress(OSError, RuntimeError):
            others = _holders_need(d, 0, n)[0]
            if any_held and others != float('inf'):
                line += f'\n  сейчас: держатели могут взять ещё {others:.1f} ГБ → войдёт задача с порогом до ' \
                        f'{max(mem_available_gb() - others - res, 0):.1f} ГБ'
                line += (f'\n  удалённый платный драйвер = лёгкий держатель, слота не занимает (до {light_slots()} замков за обычными; приоритет ≥ {int(_env_f("HEAVY_SLOT_REMOTE_PRIO", 2))}, порог ≤ '
                         f'{_env_f("HEAVY_SLOT_REMOTE_GB", 1.0):g} ГБ, ядер ≤ {_env_f("HEAVY_SLOT_REMOTE_CORES", 1.0):g}): по факту — '
                         f'войдёт, если свободно ≥ свой порог + запас {res:.1f} ГБ (сейчас свободно {mem_available_gb():.1f}), '
                         f'заявки держателей не вычитаются')
        pr(line)
    pr(f'журнал: {log_path()} · замеры: {_peaks_path(d)} (сводка — --stats)')
    return 0


def stats(out=sys.stdout) -> int:
    """Сводка замеров по типу задачи: сколько, пик памяти дерева, держание, объявленный и эффективный порог."""
    d = os.path.dirname(_lock_file())
    rows = _peaks(d)
    pr = lambda s: print(s, file=out)  # noqa: E731
    if not rows:
        pr(f'замеров нет: {_peaks_path(d)} (пишутся при отпускании слота)')
        return 0
    long_s = _env_f('HEAVY_SLOT_LONG_S', 2700)
    pr(f'ЗАМЕРЫ: {len(rows)} ({rows[0]["ts"]} … {rows[-1]["ts"]}) · {_peaks_path(d)}')
    pr('тип        замеров(засч.)  пик ГБ  RSS ГБ  держание сред/макс, мин  порог объявл. → эфф. (множитель)  метки')
    for typ in sorted({r['type'] for r in rows}):
        rs = [r for r in rows if r['type'] == typ]
        c = _counted(rows, typ)
        holds = sorted(r['hold_s'] for r in rs)
        decl = rs[-1]['min_gb']
        eff, _ = eff_threshold(d, typ, decl, rows)
        k = eff_mult(len(c))
        how = ('нет засчитанных' if not k else f'× {k:g}' + (' — 1–2 замера' if k == 2.0 else '')
               + (' ≥ объявл.' if eff >= decl else ''))
        labels = sorted({r['label'] for r in rs})
        pr(f"{typ:<10} {len(rs):>4} ({len(c):>2})     {max(r['peak_gb'] for r in rs):>6.2f}  "
           f"{max(r['peak_rss_gb'] for r in rs):>6.2f}  {holds[len(holds) // 2] / 60:>8.1f} / {holds[-1] / 60:<6.1f}"
           f"        {decl:>5g} → {eff:<5.2f} ({how})  "
           f"{', '.join(labels[:4])}{' …' if len(labels) > 4 else ''}")
    lg = [r for r in rows if r['hold_s'] > long_s]
    if lg:
        pr(f'ДОЛГИЕ (> {long_s / 60:g} мин): ' + '; '.join(f"{r['label']} {r['hold_s'] / 60:.0f} мин ({r['ts']})" for r in lg[-10:]))
    return 0


def child_env() -> dict:
    """Окружение команды: TMPDIR — временная папка на диске, если не задан (T-20261107-13). Тяжёлое (тесты, Playwright/Chromium,
    сборки) писало временное в /tmp — tmpfs с квотой, общий с соседями, и падало EDQUOT. Правило одно —
    `tools/scout/remlab_tmp.py` (REMLAB_TMP → ~/remlab-scratch/tmp → в CI системная); нет помощника — окружение как есть."""
    scout = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scout')
    if scout not in sys.path:
        sys.path.append(scout)                 # в конец: свои модули heavy_slot не подменяются
    try:
        import remlab_tmp
    except ImportError:
        return dict(os.environ)
    return remlab_tmp.child_env()


THREAD_VARS = ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS')


def thread_env(env: dict, cores) -> dict:
    """T-20261124-40 (урок 930): numpy/BLAS/OpenMP по умолчанию берут ВСЕ ядра машины — прогон с заявкой N ядер брал в 2–4 раза
    больше, очередь стояла. Потоки математики команды = заявке билета (целое ≥ 1, как HEAVY_SLOT_CORES); явно заданное
    вызывающим не перетираем. Возвращает копию."""
    out = dict(env)
    n = cores_env(cores if cores is not None else CORES_DEFAULT)
    for k in THREAD_VARS:
        if not out.get(k):
            out[k] = n
    return out


def run(argv: list) -> int:
    """`<метка> [--min-gb N] [--cores N] [--long|--short] [--timeout S] [--prio 0|1|2|3] [--no-slot] -- <команда…>` → rc
    команды (124 — не дождался). Долгая (`--long` или по признаку в команде — `long_auto`; `--short` — признак не брать)
    запускается с nice +HEAVY_SLOT_LONG_NICE (10): обёртка понижает себя после взятия слота, команда наследует."""
    use = ('<метка> [--min-gb N] [--cores N] [--long|--short] [--timeout S] [--prio 0|1|2|3] [--no-slot] -- <команда…> '
           '| --status | --stats | --cancel <метка|pid|билет>')
    if '--' not in argv or argv.index('--') < 1 or argv.index('--') == len(argv) - 1:
        print(f'heavy-slot: {use}', file=sys.stderr)
        return 2
    i = argv.index('--')
    opts, cmd = argv[:i], argv[i + 1:]
    label, opts = opts[0], opts[1:]
    min_gb, timeout, no_slot, prio, cores, long_flag = 6.0, None, False, None, None, None
    k = 0
    while k < len(opts):
        o = opts[k]
        if o == '--prio' and k + 1 < len(opts):
            if opts[k + 1] not in [str(x) for x in range(PRIO_MAX + 1)]:
                print(f'heavy-slot: --prio {opts[k + 1]!r} — нужно 0…{PRIO_MAX}', file=sys.stderr)
                return 2
            prio, k = int(opts[k + 1]), k + 2
        elif o in ('--min-gb', '--timeout', '--cores') and k + 1 < len(opts):
            try:
                v = float(opts[k + 1])
                if o == '--cores' and not 0 <= v < 1e6:
                    raise ValueError
            except ValueError:
                print(f'heavy-slot: {o} {opts[k + 1]!r} — нужно число' + (' ≥ 0' if o == '--cores' else ''), file=sys.stderr)
                return 2
            if o == '--min-gb':
                min_gb = v
            elif o == '--timeout':
                timeout = v
            else:
                cores = v
            k += 2
        elif o in ('--long', '--short'):
            long_flag, k = o == '--long', k + 1
        elif o == '--no-slot':
            no_slot, k = True, k + 1
        else:
            print(f'heavy-slot: неизвестный ключ {o}', file=sys.stderr)
            return 2
    auto = long_auto(cmd) if long_flag is None else ''
    is_long = bool(auto) if long_flag is None else long_flag
    if auto:
        log(label, f'долгая по признаку ({auto}) — пойдёт с nice {long_nice()}; не так — ключ --short')
    if cores is None:                             # T-17/2: без ключа — выведенное из команды, не 2 (помощники не помнят)
        hk, hwhy = cores_hint(cmd)
        if hk > 0:
            cores = hk
            log(label, f'ядра выведены: {hk:g} (по {hwhy}); не так — ключ --cores N')

    def _term(sig, _frm):
        raise SystemExit(128 + sig)               # чтобы finally убрал записи держателя/ожидающего
    for s in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, _term)
    try:
        with heavy_slot(label, min_gb=min_gb, timeout=timeout, no_slot=no_slot, cmd=' '.join(cmd), prio=prio,
                        cores=cores, long=is_long) as info:
            if is_long and long_nice() > 0:
                try:                              # себя (команда унаследует при запуске): вливания и короткие тесты — первыми
                    os.nice(long_nice())
                except OSError as e:
                    log(label, f'nice не поставился ({e.__class__.__name__}) — иду с обычным приоритетом')
            p = subprocess.Popen(cmd, pass_fds=(info['fd'],) if info['fd'] is not None else (), env=thread_env(child_env(), info.get('cores')))

            def _fwd(sig, _frm):
                p.send_signal(sig)
            for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                signal.signal(s, _fwd)
            rc = p.wait()
            log(label, f'команда завершилась rc={rc}')
            return 128 - rc if rc < 0 else rc
    except SlotCancelled:
        print(f'heavy-slot: {label} отменён (--cancel) — команда не запущена', file=sys.stderr)
        return CANCEL_RC
    except SlotTimeout:
        print(f'heavy-slot: {label} не дождался очереди/памяти (--timeout) — команда не запущена', file=sys.stderr)
        return TIMEOUT_RC
    except RuntimeError as e:
        if e.__class__.__name__ != 'DiskLow':
            raise
        log(label, str(e))
        print(f'heavy-slot: {e}', file=sys.stderr)
        return DISK_LOW_RC
    except FileNotFoundError as e:
        print(f'heavy-slot: команда не найдена: {e}', file=sys.stderr)
        return 127


def main(argv: list) -> int:
    if argv[:1] == ['--status']:
        return status()
    if argv[:1] == ['--stats']:
        return stats()
    if argv[:1] == ['--cancel']:
        if len(argv) != 2:
            print('heavy-slot: --cancel <метка|pid|номер билета>', file=sys.stderr)
            return 2
        return cancel(argv[1])
    if argv[:1] == ['--rebook']:
        if any(a != '--apply' for a in argv[1:]):
            print('heavy-slot: --rebook [--apply]', file=sys.stderr)
            return 2
        return rebook('--apply' in argv)
    return run(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
