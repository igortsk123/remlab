#!/usr/bin/env python3
"""Конвейер показа: генерим пачками по N, после каждой — свежая галерея владельцу.

Просьба владельца 30.08: «показывай пачками по 5, я проверяю и говорю правки по ходу —
тогда сразу берём все 500». Поэтому цикл: 5 заданий → стащить с exit-fi → пересобрать
галерею (свежие СВЕРХУ) → опубликовать на тот же адрес. Владелец просто обновляет страницу.
Правки между пачками — меняем параметры/код и продолжаем с места: сделанное не перегоняется
(идемпотентность по complete.json).

  SALAD_API_KEY=... ~/venvs/scout/bin/python batch_show.py --batch 5          # весь план
  SALAD_API_KEY=... ~/venvs/scout/bin/python batch_show.py --batch 5 --max 50 # первые 50
  SALAD_API_KEY=... ~/venvs/scout/bin/python batch_show.py --batch 5 --transport ssh  # всем по SSH (по умолчанию auto: группе
                                                                                     # с очередью в rules — очередь, mesh-18)
"""
import concurrent.futures as cf
import datetime
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.environ.get('MESH_SAMPLE') or os.path.join(HERE, '..', 'mesh-pilot-sample.json')
# КУРСОР — ПО ИМЕНИ СНИМКА (05.09, план mesh-owner-audit). Позиционный `done` осмыслен только для
# того файла, по которому шёл: общий `mesh-batch-progress.json` после пересборки очереди указывал
# бы в другой порядок и повторно гнал бы уже сделанное (регламент rules/mesh-priority.json
# §identity). Старый общий файл читается один раз — для снимка v1, по которому он и был набит.
DONE = SAMPLE + '.progress.json'
LEGACY_DONE = os.path.join(HERE, '..', 'mesh-batch-progress.json')


def load_cursor() -> int:
    if os.path.exists(DONE):
        return int(json.load(open(DONE)).get('done', 0))
    if os.path.basename(SAMPLE) == 'mesh-queue-v1.json' and os.path.exists(LEGACY_DONE):
        return int(json.load(open(LEGACY_DONE)).get('done', 0))
    return 0
PY = os.path.expanduser('~/venvs/scout/bin/python')
NO_CAPACITY = 75   # код ssh_run «нет тёплых нод» — ждём и повторяем, это не авария
# 75 = EX_TEMPFAIL: «сейчас не смог, повтори позже». Тот же смысл у drain.sh, когда замок
# занят другим процессом: работа НЕ сделана, но это не поломка (маркер DRAIN_BUSY).
BUSY = 75

# Сборка и публикация галереи — по флагу (владелец 31.08: ночью не нужна, соберу утром руками).
# Данные при этом копятся как обычно: стаскивание, реестр, ремонт, ориентация, топ-вью работают.
SHOW_GALLERY = os.environ.get('MESH_SHOW_GALLERY', '0') == '1'
SHOW_STEPS = ((
    ('галерея', f'GALLERY_SRC=$HOME/scout-scenes/meshes-hunyuan/meshes/hunyuan21/v2 {PY} {HERE}/gallery_build.py'),
    # ПУБЛИКУЕМ ТОЛЬКО НОВОЕ (01.09). `scp -r ...gallery/*` гнал ВЕСЬ каталог заново — 1.6 ГБ и
    # многие минуты на каждую пачку, при том что меняются единицы моделей. rsync есть на обеих
    # машинах; он сверяет размер и время и льёт только изменившееся.
    ('публикую', 'rsync -a --info=stats1 -e "ssh -p 22222 -o BatchMode=yes" '
                 '$HOME/scout-scenes/mesh-pilot-gallery/ '
                 'root@89.167.127.0:/opt/remlab/test/mesh-pilot10/'),
    # каталог мешей — НАКОПИТЕЛЬНЫЙ: scp выше уже положил локальный index поверх
    # прода, поэтому сразу за ним доливаем то, что там было (см. publish_merge.py).
    ('индекс-слияние', f'{PY} {HERE}/publish_merge.py $HOME/scout-scenes/mesh-pilot-gallery/mesh-index.json https://remont-lab.online/test/mesh-pilot10/mesh-index.json root@89.167.127.0:/opt/remlab/test/mesh-pilot10/mesh-index.json'),
) if SHOW_GALLERY else ())


def sh(cmd, timeout=3600):
    """Шаг оболочки. Таймаут не роняет конвейер исключением (иначе `finale()` не отработает и
    группа останется тарифицироваться) и НЕ оставляет сирот — вся механика в `proc_run`."""
    return PR.run_step(cmd, timeout)


def run_summary(out: str) -> dict | None:
    """Машинно-читаемый итог прогона (ssh_run печатает RUN_SUMMARY {...}).

    По нему двигаем курсор `done`. Раньше он рос на ВЕСЬ размер пачки независимо от того,
    сколько заданий реально закрыто, — провалившиеся терялись молча (31.08)."""
    for line in reversed(out.splitlines()):
        if line.startswith('RUN_SUMMARY '):
            try:
                return json.loads(line[len('RUN_SUMMARY '):])
            except json.JSONDecodeError:
                return None
    return None


# Состояния Salad, при которых группа УЖЕ поднята и /start ей не нужен. Список положительный:
# наблюдались `running`, `deploying`, `stopped`; остальные взяты из документации Salad. Всё, чего
# тут нет (включая None «не смогли узнать»), считается поводом попробовать поднять — молча
# записывать незнакомое состояние в живые нельзя, иначе группу не поднимет никто.
GROUP_UP = ('running', 'deploying', 'pending', 'allocating', 'starting', 'downloading')


def group_states() -> dict:
    """Состояние КАЖДОЙ группы: {имя: 'running'|'stopped'|...|None}. None — не смогли узнать.

    ЧЕРЕЗ CURL, А НЕ urllib: WAF Salad режет python-UA, и запрос молча падал в None
    (ADR-0137). На этом 04.09 погорела проверка состояния после старта — она показала
    «состояние None» у живой группы. А ещё от неё зависит распознавание «кончился баланс»,
    то есть молчание тут стоит денег.
    """
    import json as _j
    out = {}
    for grp in SG.groups_from_env():
        try:
            r = subprocess.run(
                ['curl', '-sS', '--max-time', '30', '-H', f'Salad-Api-Key: {os.environ["SALAD_API_KEY"]}',
                 f'https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers/{grp}'],
                capture_output=True, text=True, timeout=45)
            if r.returncode != 0:   # молчаливый curl оставлял состояние None без причины
                print(f'группа {grp}: curl rc={r.returncode} {r.stderr.strip()[:80]}', flush=True)
            out[grp] = (_j.loads(r.stdout).get('current_state') or {}).get('status')
        except Exception as e:  # noqa: BLE001 — но НЕ молча: None здесь маскирует и «нет денег»
            print(f'группа {grp}: состояние не узнать ({type(e).__name__})', flush=True)
            out[grp] = None
    return out


def group_status(states: dict | None = None) -> str | None:
    """'stopped' только если ВСЕ группы остановлены (мультигруппы через запятую)."""
    sts = list((group_states() if states is None else states).values())
    if sts and all(s == 'stopped' for s in sts):
        return 'stopped'
    # 04.09: раньше возвращался `sts[0]` — статус ПЕРВОЙ группы. Первой в SALAD_GROUP стояла
    # mesh-batch-1, которую крон гасит в 15:00 UTC, и любое «нет тёплых нод» после этого читалось
    # как «пул остановлен» → повторный /start ВСЕМ группам, включая погашенную намеренно. Итог
    # вечера 03.09: 57 машин дешёвого тарифа прогрелись, 0 мешей, 134 ₽. Смешанное состояние —
    # это состояние ЖИВОЙ части пула.
    live = [s for s in sts if s and s != 'stopped']
    return live[0] if live else (sts[0] if sts else None)


HALT = os.path.expanduser('~/scout-scenes/mesh-group-halt.json')
# ГОРЯЧИЙ ПЕРЕЗАПУСК (04.09, Codex №3). Любой перезапуск конвейера через finale() гасил группы, а
# `kill -9` оставлял сироту ssh_run, и новый конвейер раздал бы те же задания второй раз. Теперь:
# файл DRAINING = «доделай текущую пачку и выйди, группы НЕ гаси»; замок LOCK = конвейер один.
DRAINING = os.path.expanduser('~/scout-scenes/mesh-draining')
LOCK = os.path.expanduser('~/scout-scenes/.batch_show.lock')
_lock_fh = None
_STARTED = False          # finale() гасит группы только у конвейера, который их реально вёл


def acquire_singleton() -> None:
    """Второй конвейер рядом с первым — двойная раздача одних и тех же заданий. Замок держится
    до конца процесса; занят — выходим сразу с понятным текстом."""
    global _lock_fh
    import fcntl
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    _lock_fh = open(LOCK, 'w')
    try:
        fcntl.flock(_lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit(f'конвейер уже работает (замок {LOCK}) — для перезапуска: touch {DRAINING}, '
                         f'дождись выхода старого, запусти новый')
    _lock_fh.write(str(os.getpid()))
    _lock_fh.flush()
    global _STARTED
    _STARTED = True


def wait_orphans(timeout_s: float = 1500) -> None:
    """Сироты прошлого конвейера (ssh_run, drain, шаги разбора) должны доработать: их результаты
    лягут в журнал, курсор они не двигают, пачка повторится как `cached`. Ждём, а не убиваем."""
    pat = r'[s]sh_run\.py|[d]rain\.sh|[t]opview_render|[a]pply_repairs|[o]rient_worker|[r]eceiver_purge'
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        r = subprocess.run(['pgrep', '-fa', pat], capture_output=True, text=True)
        alive = [ln for ln in r.stdout.splitlines() if str(os.getpid()) not in ln.split()[:1]]
        if not alive:
            return
        print(f'жду сирот прошлого конвейера ({len(alive)}): {alive[0][:90]}', flush=True)
        time.sleep(30)
    print('сироты не завершились за отведённое время — продолжаю; повторы вернутся как cached', flush=True)


def save_cursor(done: int) -> None:
    """Курсор пачек — атомарно: прямой `json.dump(open(..., 'w'))` при падении посреди записи
    оставлял пустой файл, и конвейер начинал с нуля."""
    tmp = DONE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'done': done, 'at': time.time()}, f)
    os.replace(tmp, DONE)


def halt_reason() -> str:
    """Почему группу запрещено поднимать. Пусто — запрета нет.

    СТОП-ФАЙЛ СИЛЬНЕЕ АВТОСТАРТА (03.09). Ночью сторож денег честно погасил группу на 125
    нодо-минутах молчания — а через минуту `ensure_group_started` поднял её обратно, потому что
    «остановлена» он трактует как «надо стартовать». Дальше сторож (одноразовый) уже вышел, и
    семь часов ноды крутились без единого меша за наши деньги. Два процесса с противоположными
    целями обязаны иметь старшинство: намеренная остановка — это решение, а не сбой.
    Снимает запрет ЧЕЛОВЕК (удалить файл) — после того, как разобрался, почему не было мешей.
    """
    try:
        with open(HALT, encoding='utf-8') as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001 — нет файла или битый: запрета нет
        return ''
    return str(d.get('why') or 'без причины')


def halt_kind() -> str:
    """Вид запрета из стоп-файла (`money_guard`: budget / silence / shared_infra); '' — нет файла или битый."""
    try:
        with open(HALT, encoding='utf-8') as f:
            return str(json.load(f).get('kind') or '')
    except Exception:  # noqa: BLE001
        return ''


NO_CREDITS_FILE = os.path.expanduser('~/scout-scenes/mesh-no-credits.json')
_NO_CREDITS = False   # в этом процессе Salad ответил no_credits_available (conv-11)


def _no_credits_alert() -> None:
    """Одно сообщение в час: пул не поднимется, пока владелец не пополнит баланс."""
    import sink_health as SH
    SH.alert_throttled('Меши: на Salad КОНЧИЛСЯ БАЛАНС (no_credits_available) — группы не '
                       'поднимаются, мешей нет. Пополни баланс; конвейер поднимет группы сам.')


def ensure_group_started():
    """Группа на Salad может СОЗДАТЬСЯ остановленной (ловили дважды: pool5, mesh-run3) —
    и ожидание тёплой ноды у выключенной группы длится вечно. Стартуем явно; 400 = уже
    стартует, это не ошибка."""
    import urllib.error
    import urllib.request
    why = halt_reason()
    if why:
        print(f'!! группу поднимать ЗАПРЕЩЕНО: {why}\n'
              f'   снять запрет: rm {HALT} (сперва разберись, почему не было мешей)', flush=True)
        return False
    ok = False
    # ГРУППУ ВНЕ ОКНА НЕ ПОДНИМАЕТ НИКТО (04.09, свод правил стопоров). Окно живёт в
    # rules/salad-groups.json; у low-групп окна нет — они круглосуточные. Пропущенные печатаем,
    # чтобы в логе было видно, что это решение, а не сбой.
    skipped = [g for g in SG.groups_from_env() if not SG.allowed_now(g)]
    if skipped:
        # запрет цены (план mesh-15) — та же ветка: группу, у которой меш дороже потолка, не поднимает никто
        print('группы вне окна или под запретом цены, не поднимаю: '
              + ', '.join(f'{g} ({SG.price_halted(g) or ("выключена в rules" if SG.info(g).get("disabled") else "вне окна")})' for g in skipped), flush=True)
    # УЖЕ ПОДНЯТУЮ ГРУППУ НЕ СТАРТУЕМ ПОВТОРНО (05.09). Salad на /start живой группы отвечает
    # `400 replicas_quota_exceeded` (квота 50 реплик уже разобрана ею же). Это не отказ, но в
    # логе он неотличим от настоящей беды — а `no_credits_available` приходит тем же кодом 400
    # (урок 404). Спрашиваем состояние и трогаем только то, что реально лежит.
    # Список УЖЕ ПОДНЯТЫХ — положительный (`GROUP_UP`), а не «всё, кроме stopped/failed»: при
    # отрицательном списке незнакомое терминальное состояние молча считалось бы живым, и группу
    # не поднял бы никто (замечание Codex 05.09). Незнакомое и нечитаемое состояние — повод
    # ПОПРОБОВАТЬ поднять и сказать об этом в лог: пул, стоящий из-за сбоя API, дороже лишней
    # строки 400 в логе.
    states = group_states()
    allowed = [g for g in SG.groups_from_env() if SG.allowed_now(g)]
    up = [g for g in allowed if states.get(g) in GROUP_UP]
    odd = [g for g in allowed if g not in up and states.get(g) not in ('stopped', 'failed')]
    if up:
        print(f'уже подняты, старт не нужен: {", ".join(f"{g} ({states[g]})" for g in up)}', flush=True)
        for g in up:
            holder_do('adopt', g, 'batch_show')                    # подхват: держатель — этот конвейер, если живого держателя нет
        ok = True
    if odd:
        print('состояние не пойму, всё равно пробую поднять: '
              f'{", ".join(f"{g} ({states.get(g)})" for g in odd)}', flush=True)
    started = []
    for grp in [g for g in allowed if g not in up]:
      try:
        okc, why = SC.admit_start(grp)                              # предел живых машин Salad — перед КАЖДЫМ /start (T-20261124-58/2)
        print(why, flush=True)
        if not okc:
            continue
        req = urllib.request.Request(
            f"https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers/{grp}/start",
            data=b'', method='POST',
            headers={'Salad-Api-Key': os.environ['SALAD_API_KEY'],
                     'User-Agent': 'remlab-mesh/1.0'})
        urllib.request.urlopen(req, timeout=60).read()
        print(f'группа {grp}: start отправлен', flush=True)
        holder_do('write', grp, 'batch_show')
        started.append(grp)
        ok = True
      except urllib.error.HTTPError as e:
        body = e.read()[:300].decode(errors='replace')
        if 'no_credits_available' in body:
            # КОНЧИЛСЯ БАЛАНС (04.09): раньше это выглядело как «start → HTTP Error 400» и
            # догадка «похоже, кончился баланс». Теперь — прямым текстом и в телеграм (раз в час),
            # потому что без пополнения ничего не поднимется, а конвейер молча ждал бы вечно.
            print(f'группа {grp}: НЕТ КРЕДИТОВ на Salad (no_credits_available) — нужно пополнение', flush=True)
            global _NO_CREDITS
            _NO_CREDITS = True
            _no_credits_alert()
        else:
            print(f'группа {grp}: start → HTTP {e.code} {body[:80]}', flush=True)
      except Exception as e:  # noqa: BLE001 — сеть не должна валить конвейер
        print(f'группа {grp}: start → {str(e)[:80]}', flush=True)
    # ПРОВЕРЯЕМ, А НЕ ПРЕДПОЛАГАЕМ. Раньше 400 трактовался как «уже запущена», но он же
    # приходит, когда группа ещё СОЗДАЁТСЯ и стартовать нечего: 01.09 новая группа так и
    # осталась stopped, конвейер час ждал тёплых нод, а заметил это владелец в портале.
    after = group_states()
    st = group_status(after)
    if st in ('stopped', 'failed'):
        print(f'!! группа в состоянии {st} — ПОВТОРЯЮ запуск', flush=True)
        # ПОВТОРЯЕМ ТОЛЬКО ПО ЛЕЖАЩИМ И ТОЛЬКО ПО НЕТРОНУТЫМ. Живой группе повторный /start
        # вернёт то же `400 replicas_quota_exceeded`; а группа, которой мы только что послали
        # start, ещё не успела сменить состояние — API согласуется не мгновенно, и повтор здесь
        # был бы гонкой с самим собой (замечание Codex 05.09).
        for grp in [g for g in SG.groups_from_env()
                    if SG.allowed_now(g) and g not in started
                    and after.get(grp) in ('stopped', 'failed', None)]:
            try:
                okc, why = SC.admit_start(grp)                      # повторный старт — тоже под воротами предела (T-20261124-58/2)
                print(why, flush=True)
                if not okc:
                    continue
                import urllib.request as _u
                _u.urlopen(_u.Request(
                    f'https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers/{grp}/start',
                    data=b'', method='POST',
                    headers={'Salad-Api-Key': os.environ['SALAD_API_KEY'],
                             'User-Agent': 'remlab-mesh/1.0'}), timeout=60).read()
                ok = True
            except Exception as e2:  # noqa: BLE001
                print(f'группа {grp}: повторный start → {str(e2)[:80]}', flush=True)
        st = group_status()
    print(f'группа: состояние {st}', flush=True)
    return ok


_PULL_HIST: dict = {}     # instance_id → наблюдения за закачкой образа
# Бюджет пересадок и счётчик сбоев нод переехали в `node_health` — ОДИН файл на все процессы
# прогона. Раньше журнал жил в памяти, а пересадку зовут двое (этот супервизор и `ssh_run`
# каждой пачки): два независимых бюджета вдвоём могли выкосить весь пул (Codex 01.09).

# ПРАВИЛО СНЯТИЯ МЕДЛЕННОЙ НОДЫ (владелец 31.08, переформулировано после разбора).
# Считаем не «скорость за окно», а ВОЗРАСТ и ОСТАТОК. Прошлая формула («<15% за 5 мин»)
# брала базовую точку один раз и не обновляла её, поэтому средняя скорость с ростом возраста
# падала и правило снимало ноды на 83% и 90% — замена начинала с нуля (поймано 31.08).
# Здоровая машина забирает наш образ за 25–35 мин, отсюда ступени.
# Пороги ужаты вдвое (владелец 31.08: «зарежь вдвое все эти минуты»).
# ПОРОГИ ПО ЗАМЕРУ, А НЕ ПО ПАМЯТИ О ПРОШЛОМ ОБРАЗЕ (02.09).
# Прежние ступени (5 мин→5%, 10→25%, 20→60%) считались от «здоровая машина берёт образ за
# 25-35 мин». Замер 01-02.09 на боевом образе 20.7 ГБ: реальная скорость 0.25-1% в минуту,
# то есть полная закачка 100-400 минут. При старых ступенях здоровая машина к пятой минуте
# имеет 1-5% и объявляется браком — так мы трижды за сутки выкосили пул, в том числе ноду
# на 70%. Ступени растянуты вчетверо и проверены по наблюдаемой скорости.
STAGES = [(1200.0, 0.05), (2400.0, 0.25), (4800.0, 0.60)]  # 20 мин→5%, 40 мин→25%, 80 мин→60%
# БЕЗ ДВИЖЕНИЯ — 15 МИНУТ, НЕ 5 (02.09). Прежние пять минут сняли за час две ноды
# («нет движения 5 мин», «нет движения 8 мин»), а каждая уносила уже скачанные гигабайты:
# замена начинала 26 ГБ с нуля, и пул не мог наполниться. `pulling_progress` у Salad
# приблизителен и на распаковке крупного слоя честно стоит на месте — это не поломка.
STALL_S = float(os.environ.get('MESH_PULL_STALL_S', '900'))           # без движения 15 мин
STALL_MIN = float(os.environ.get('MESH_PULL_STALL_MIN', '0.01'))      # прирост <1% = стоит
FINISH_GUARD = float(os.environ.get('MESH_FINISH_GUARD', '0.80'))     # выше — судим по ОСТАТКУ
# В зоне финиша не «терпим бесконечно», а требуем уложиться в бюджет, пропорциональный
# остатку (владелец: «терпение к скорости повысить, динамически смотря сколько осталось»).
# Ступени задают норму ~3%/мин; у почти доехавшей требуем хотя бы половину этого темпа.
FINISH_RATE_MIN = float(os.environ.get('MESH_FINISH_RATE', '0.015'))  # доля образа в минуту
# Сколько нод должно РАБОТАТЬ, чтобы пересадка отстающего вообще имела смысл.
MIN_WORKING_TO_CULL = int(os.environ.get('MESH_MIN_WORKING_TO_CULL', '2'))
sys.path.insert(0, HERE)
import node_health as NH  # noqa: E402 — общий бюджет пересадок и здоровье нод
import proc_run as PR     # noqa: E402 — запуск шага без сирот (ОДИН на batch_show и ssh_run)
import ssh_run as SR      # noqa: E402 — канонический плоский список заданий (`plan_jobs`)
import salad_groups as SG  # noqa: E402 — тариф/окно группы: ОДИН источник (rules/salad-groups.json)
import salad_ceiling as SC  # noqa: E402 — предел живых машин Salad перед /start (T-20261124-58/2)


def holder_do(fn: str, *args) -> None:
    """Реестр держателей групп (holder_registry.py, T-20261124-42/1, урок 929): любая ошибка — строка в журнал, конвейер идёт дальше."""
    try:
        import holder_registry as HR
        getattr(HR, fn)(*args)
    except Exception as e:  # noqa: BLE001
        print(f'!! реестр держателей: {fn} не удалось ({type(e).__name__}: {str(e)[:80]})', flush=True)

# ОРИЕНТАЦИЯ МИКРОПАЧКАМИ (01.09). Один заход на `--limit 200` вырастал до 8.6 ГБ и его
# убивал earlyoom — шаг не «тормозил», а НЕ ДОДЕЛЫВАЛ работу, и пачка оставалась без
# разметки. Гоняем несколько коротких заходов: память возвращается ОС между процессами.
ORIENT_LIMIT = int(os.environ.get('MESH_ORIENT_LIMIT', '20'))
ORIENT_PASSES = int(os.environ.get('MESH_ORIENT_PASSES', '4'))
ORIENT_CMD = (f'for i in $(seq {ORIENT_PASSES}); do '
              f'{PY} {os.path.join(HERE, "..", "orient_worker.py")} '
              f'--run --limit {ORIENT_LIMIT} --vlm || exit $?; done')

# ТОП-ВЬЮ — ПРОХОДАМИ «ПОКА ЕСТЬ НОВЫЕ» (04.09). Прежние шесть проходов по TOPVIEW_LIMIT=120
# со сдвигом считали ПРОСМОТРЕННЫЕ, а память растёт от НОВЫХ: 120 новых в одном процессе — это
# ~10 ГБ (trimesh +100 МБ/меш) и earlyoom каждый цикл, виды сверху не строились вовсе. К тому же
# `|| exit $?` обрывал остальные проходы на первом же упавшем, а сдвиг с нуля при каждом запуске
# не давал очереди дойти до хвоста каталога. Теперь каждый проход — отдельный процесс, берёт не
# больше TOPVIEW_NEW_CAP новых (печатает `TOPVIEW_NEW N`), обёртка повторяет, пока N>0, до
# общего дедлайна; упавший проход считается, но не останавливает остальные.
POST_EVERY_S = float(os.environ.get('MESH_POST_EVERY_S', '900'))   # разбор каждые 15 мин
TOPVIEW_NEW_CAP = int(os.environ.get('MESH_TOPVIEW_NEW_CAP', '20'))
# ДВА ПРЕДЕЛА ВРЕМЕНИ (20.10, T-20261020-15). Разбор идёт строго по одному (`start_post`), а реестр
# поколений — его второй шаг: пока топ-вью держит разбор, следующий заход по таймеру пропускается, и
# `mesh_generations` отстаёт. 20.10 один проход завис дольше своего бюджета 420 с; общий дедлайн
# проверяется только МЕЖДУ проходами, поэтому шаг снял лишь таймаут 2700 с — разбор шёл 51 минуту.
#   * проход — не дольше TOPVIEW_PASS_S: `timeout` гасит ВСЮ его группу процессов (без --foreground
#     сигнал идёт группе, вместе с потомками рендера; не pkill -f), через TOPVIEW_KILL_S — KILL;
#   * новый проход не начинаем после TOPVIEW_DEADLINE_S (прежний дедлайн 1800 с не работал вовсе —
#     см. `topview_cmd`, часы оболочки).
# Худший шаг: дедлайн + проход + KILL = 420 + 480 + 30 ≈ 15.5 мин. Недоделанное — у следующего
# разбора: проход берёт «ещё не сделанные», ничего не теряется.
# Таймаут — ЧЕСТНЫЙ СБОЙ ШАГА, даже если до него были удачные проходы: иначе `_run_post` напечатал бы
# «ok», и зависание повторялось бы молча каждые 15 минут.
TOPVIEW_DEADLINE_S = int(os.environ.get('MESH_TOPVIEW_DEADLINE_S', '420'))
TOPVIEW_PASS_S = int(os.environ.get('MESH_TOPVIEW_PASS_S', '480'))     # бюджет прохода 420 + запас на выход
TOPVIEW_KILL_S = int(os.environ.get('MESH_TOPVIEW_KILL_S', '30'))


def topview_cmd(render: str, deadline_s: int = TOPVIEW_DEADLINE_S, pass_s: int = TOPVIEW_PASS_S,
                kill_s: int = TOPVIEW_KILL_S) -> str:
    """Шаг топ-вью: проходы `render`, пока он печатает `TOPVIEW_NEW N>0`, с двумя пределами времени.
    Код 124 (TERM) / 137 (KILL) от `timeout` — проход снят по времени. Стенд — `tests_topview_step.py`."""
    # Часы — `date +%s`, НЕ `$SECONDS`: шаг исполняет /bin/sh (`proc_run`: shell=True), на DEV это dash,
    # где `$SECONDS` пуст, `$((SECONDS - t0))` всегда 0 — и дедлайн 1800 с с 04.09 не срабатывал ни разу.
    return (f'fails=0; passes=0; tmo=0; t0=$(date +%s); '
            f'while [ $(( $(date +%s) - t0 )) -lt {deadline_s} ]; do '
            f'  out=$(timeout -k {kill_s} {pass_s} {render} 2>&1); rc=$?; '
            f'  echo "$out" | tail -4; passes=$((passes+1)); '
            f'  if [ $rc -eq 124 ] || [ $rc -eq 137 ]; then tmo=$((tmo+1)); fails=$((fails+1)); '
            f'    echo "топ-вью: проход снят по таймауту {pass_s} с (код $rc)"; break; fi; '
            f'  [ $rc -ne 0 ] && fails=$((fails+1)); '
            f'  n=$(echo "$out" | sed -n "s/^TOPVIEW_NEW //p" | tail -1); '
            f'  [ "${{n:-0}}" -gt 0 ] || break; '
            f'  [ $fails -ge 3 ] && break; '
            f'done; echo "топ-вью: проходов $passes, с ошибкой $fails, по таймауту $tmo"; '
            f'[ $tmo -eq 0 ] && {{ [ $fails -lt $passes ] || [ $passes -eq 0 ]; }}')


TOPVIEW_CMD = topview_cmd(f'env TOPVIEW_NEW_CAP={TOPVIEW_NEW_CAP} TOPVIEW_BUDGET_S=420 {PY} {HERE}/topview_render.py')


def iso_age_s(ts: str | None, now: float) -> float | None:
    """Возраст состояния по часам платформы (`update_time` инстанса).

    Нужен потому, что наш собственный отсчёт обнуляется при каждом перезапуске конвейера:
    31.08 нода качала 22 минуты на 4%, а правило считало её «только что увиденной» и ждало
    свою десятую минуту заново. Часы Salad переживают наши перезапуски."""
    if not ts:
        return None
    try:
        head, tz = (ts[:-6], ts[-6:]) if ('+' in ts[10:] or ts.endswith('Z')) else (ts, '')
        head = head[:26]                      # у Salad 7 знаков после точки — datetime берёт 6
        age = now - datetime.datetime.fromisoformat(
            head + ('+00:00' if tz in ('', 'Z') else tz)).timestamp()
    except Exception:  # noqa: BLE001 — формат времени не должен ломать конвейер
        return None
    return age if 0 <= age < 86400 else None


def _rate_per_min(obs: list) -> float | None:
    """Скорость закачки по наблюдениям последних минут (доля образа в минуту).

    Меньше трёх минут наблюдений — None: судить не по чему, ноду не трогаем."""
    if len(obs) < 2:
        return None
    (t0, p0), (t1, p1) = obs[0], obs[-1]
    return (p1 - p0) / ((t1 - t0) / 60) if t1 - t0 >= 180 else None


def cull_verdict(age_s: float, progress: float, since_move_s: float,
                 rate_per_min: float | None = None) -> str | None:
    """Снимать ли ноду. Чистая функция — её и проверяет стенд.

    `rate_per_min` — измеренная скорость закачки (доля образа в минуту); нужна только в зоне
    финиша, где решает не возраст, а успеет ли нода доехать. Возвращает причину или None."""
    # ДОКАЧАВШУЮ НОДУ НЕ СНИМАЕМ НИКОГДА (05.09). Правило судило по ТЕМПУ, не спросив, осталось
    # ли что качать: в логе `нода 674e0d46: 100%, темп 0.9%/мин → ещё 0 мин — ПЕРЕСАЖИВАЮ` и
    # `100%, темп 0.0%/мин → ещё 999 мин`. У готовой машины прогресс стоит по определению —
    # значит и «нет движения», и «темп ниже нормы» срабатывают на ней всегда. Цена ошибки: мы
    # выбрасываем машину, которая только что бесплатно скачала 26 ГБ, и ставим на её место
    # холодную — то есть платим за прогрев дважды и теряем 30–40 минут ёмкости.
    # Зависшую на 100 % машину (докачала, но не работает) снимают ДРУГИЕ правила — по здоровью
    # (`cull_dead_warmups`, `ssh_run.silent_fault`), а не по прогрессу закачки.
    if progress >= 0.999:
        return None
    if since_move_s >= STALL_S:
        return f'нет движения {int(since_move_s / 60)} мин'
    if progress >= FINISH_GUARD:
        # Осталось немного: считаем ETA по факту. Замена стартует с нуля, поэтому терпим,
        # пока нода держит хотя бы половину нормального темпа.
        if rate_per_min is not None and 0 <= rate_per_min < FINISH_RATE_MIN:
            eta = (1 - progress) / rate_per_min if rate_per_min > 0 else 999
            return f'{progress:.0%}, темп {rate_per_min:.1%}/мин → ещё {min(eta, 999):.0f} мин'
        return None
    for stage_s, need in STAGES:
        if age_s >= stage_s and progress < need:
            return f'{progress:.0%} к {int(stage_s / 60)}-й минуте (норма {need:.0%})'
    return None


def cull_slow_pulls() -> None:
    """АВТО-ПЕРЕСАДКА МЕДЛЕННЫХ НОД (владелец 31.08: «автоматом отрубай машины, если
    скорость оч низкая»). Решение — `cull_verdict`; здесь опрос API, история наблюдений
    и предохранители от бесконечной чехарды."""
    import json as _j
    import urllib.request as _u
    now = time.time()
    seen = set()
    for grp in SG.groups_from_env():
        base = f'https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers/{grp}'
        try:
            req = _u.Request(base + '/instances',
                             headers={'Salad-Api-Key': os.environ['SALAD_API_KEY'],
                                      'User-Agent': 'remlab-mesh/1.0'})
            with _u.urlopen(req, timeout=30) as r:
                ins = _j.load(r).get('instances') or []
        except Exception:  # noqa: BLE001 — сеть не валит конвейер И не стирает историю
            return
        cands = []
        for i in ins:
            iid = i.get('id')
            raw = i.get('pulling_progress')
            if not iid or i.get('state') != 'downloading' or raw is None:
                continue             # прогресс неизвестен — не судим
            seen.add(iid)
            prog = float(raw)
            h = _PULL_HIST.setdefault(iid, {'first': now, 'best': prog, 'moved': now,
                                            'obs': [(now, prog)]})
            if prog < h['best'] - 0.10:          # откат >10 п.п. = загрузка началась заново
                h.update(first=now, best=prog, moved=now, obs=[(now, prog)])
            else:
                if prog > h['best'] + STALL_MIN:
                    h.update(best=prog, moved=now)
                h['obs'] = [(t, p) for t, p in h['obs'] + [(now, prog)] if now - t <= 900]
            age = max(now - h['first'], iso_age_s(i.get('update_time'), now) or 0)
            why = cull_verdict(age, h['best'], now - h['moved'], _rate_per_min(h['obs']))
            if why:
                cands.append((h['best'], iid, why))
        # ПОКА НИКТО НЕ РАБОТАЕТ — НЕ ТРОГАЕМ НИКОГО (01.09, дважды за день).
        # Пересадка имеет смысл, только если есть кем работать, пока замена качает. Если
        # работающих нод НЕТ, замена отстающего — чистый убыток: он качал полчаса, новый
        # начнёт с нуля, а на тарифе batch машину могут и не дать. Так мы убили ноду на 70%
        # («58% к 20-й минуте при норме 60%») и остались с пустым пулом.
        running = sum(1 for i in ins if i.get('state') == 'running')
        if running < MIN_WORKING_TO_CULL:
            if cands:
                print(f'  работающих нод {running} — отстающих не трогаю, заменять некем '
                      f'(кандидатов было {len(cands)})', flush=True)
            continue
        # ЕСЛИ НИЖЕ НОРМЫ ПОЧТИ ВЕСЬ ПУЛ — НЕВЕРНА НОРМА, А НЕ МАШИНЫ (01.09).
        # Пороги настраивались, когда образ был разослан по сети Salad и качался за 25-35 мин.
        # После смены образа кэш холодный: машина на 1-2% к пятой минуте — это норма, а не
        # брак. Мы же пересаживали таких, замена начинала с нуля, и круг повторялся — 8 слотов
        # из 10 застряли в «выделении». Тот же принцип уже стоит на отказах заданий
        # (`node_health.fleet_wide`): общая беда лечится не заменой машин.
        pulling = [i for i in ins if i.get('state') == 'downloading']
        if pulling and len(cands) >= max(2, len(pulling) * 0.5):
            print(f'  медленно качают {len(cands)} из {len(pulling)} — это образ или сеть, '
                  f'а не машины: пересадку пропускаю', flush=True)
            continue
        for prog, iid, why in sorted(cands):            # сперва самые безнадёжные
            # Слот берём ПОШТУЧНО и прямо перед пересадкой: бюджет общий с предохранителем
            # битой ноды (файл `node_health`), и резервировать его впрок значит отнимать
            # пересадки у того, кому они нужнее. Пусто — на этом тике больше не пересаживаем.
            if not NH.take_cull_slot():
                break
            print(f'нода {iid[:8]} ({grp}): {why} — ПЕРЕСАЖИВАЮ (reallocate)', flush=True)
            NH.reallocate(grp, iid, why)
            _PULL_HIST.pop(iid, None)
    for iid in [k for k in _PULL_HIST if k not in seen]:
        _PULL_HIST.pop(iid, None)


ZOMBIE_MIN_MIN = float(os.environ.get('MESH_ZOMBIE_MIN_MIN', '10'))


def cull_dead_warmups() -> None:
    """ПЕРЕСАДКА «ЖИВЫХ ЗОМБИ» — нод, которые платно висят с намертво упавшим прогревом.

    ЗАЧЕМ (02.09). Воркер выставляет `warm=true` в `finally`, то есть и после провала прогрева
    (`worker.py`). Платформа видит такую ноду как Running и держит её часами, мы её справедливо
    не берём (`ssh_run.probe_warm`) — и слот стоит пустым за наши деньги. В тот день две ноды
    провисели 279 и 76 минут с `done: 0` и `gpu_seconds: 0.0`; за смену 81 отказ прогрева.
    Старая пересадка сюда не смотрела: она судила только тех, кто ещё качает образ.

    ПРЕДОХРАНИТЕЛЬ (совет Codex 02.09, принят): одинаковая ошибка на половине пула — это наша
    беда, а не машин (так было и с DINOv2: пересаживать бесполезно, заменят таким же). Тогда
    только пишем в лог. Тот же принцип уже стоит на отказах заданий (`node_health.fleet_wide`)
    и на медленной закачке.
    """
    import json as _j
    import urllib.request as _u
    for grp in SG.groups_from_env():
        if os.environ.get('MESH_TRANSPORT', 'auto') != 'ssh' and SG.queue_of(grp):
            # задания группе везёт очередь Salad (mesh-18): молчание по SSH здесь не порок машины, судить по нему нельзя
            continue
        base = f'https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers/{grp}'
        try:
            req = _u.Request(base + '/instances',
                             headers={'Salad-Api-Key': os.environ['SALAD_API_KEY'],
                                      'User-Agent': 'remlab-mesh/1.0'})
            with _u.urlopen(req, timeout=30) as r:
                ins = _j.load(r).get('instances') or []
        except Exception:  # noqa: BLE001 — сеть не валит конвейер
            return
        now = time.time()
        live = [i for i in ins if i.get('state') == 'running' and i.get('id') and i.get('ssh_port')
                # молодую ноду не судим: она может быть в середине прогрева
                and (iso_age_s(i.get('update_time'), now) or 0) >= ZOMBIE_MIN_MIN * 60]
        if not live:
            return
        # адрес шлюза — из того же ответа API, что и порт (`ssh_ip`, T-20261024-01), иначе проба идёт не туда
        ports = [SR.Addr(i['ssh_port'], i.get('ssh_ip')) for i in live]
        with cf.ThreadPoolExecutor(max_workers=min(6, len(ports))) as ex:
            health = dict(zip(ports, ex.map(SR.probe_health, ports)))

        def _fault(inst) -> str:
            h = health.get(SR.Addr(inst['ssh_port'], inst.get('ssh_ip')))
            # НЕМАЯ НОДА — ТОЖЕ МЁРТВАЯ (03.09). В ночь на 03.09 одна нода семь часов была
            # `running` и не отвечала на пробу (`TimeoutExpired`, 51 с): конвейер 71 раз написал
            # «нет тёплых нод — жду 3 мин», а мы за неё платили. Прежняя проверка ловила только
            # тех, кто ОТВЕЧАЕТ и признаётся в ошибке прогрева; молчащая проходила мимо.
            # Ложного срабатывания на молодой ноде нет: uvicorn поднимается ДО прогрева, то есть
            # исправная нода отвечает на `/health` уже через полминуты после старта.
            if not h:
                return 'нет ответа по SSH'
            return SR.warmup_fault(h)

        dead = [(i, _fault(i)) for i in live]
        dead = [(i, why) for i, why in dead if why]
        if not dead:
            return
        kinds = {why for _, why in dead}
        # МОЛЧАЩИЕ — СВОИМ ПРАВИЛОМ (mesh-17, как в супервизоре `ssh_run`): если хоть одна нода ответила, шлюз жив —
        # молчание это свойство машины, а не наша беда; уходят по своему бюджету, machine_id — в список на сутки.
        if kinds == {'нет ответа по SSH'} and any(health.values()):
            for i, _why in dead:
                SR.ML.mark_silent(i.get('machine_id'), i['id'])
                if not NH.take_silent_slot():
                    break
                print(f'нода {i["id"][:8]} ({grp}): молчит по SSH, другие отвечают — ПЕРЕСАЖИВАЮ', flush=True)
                NH.reallocate(grp, i['id'], 'нет ответа по SSH')
            continue
        if len(dead) >= max(2, len(live) * 0.5) and len(kinds) == 1:
            print(f'  прогрев упал у {len(dead)} из {len(live)} нод одинаково — это наша беда, '
                  f'не машины: {next(iter(kinds))[:120]}', flush=True)
            continue
        for i, why in dead:
            if not NH.take_cull_slot():
                break
            iid = i['id']
            print(f'нода {iid[:8]} ({grp}): прогрев мёртв — ПЕРЕСАЖИВАЮ: {why[:120]}', flush=True)
            NH.reallocate(grp, iid, f'warmup: {why[:80]}')


def post_steps() -> tuple:
    """Локальный разбор сделанного: стащить, учесть, принять, разметить, показать.

    Все шаги идут ОТ СОСТОЯНИЯ («что ещё не сделано»), а не от списка конкретной пачки —
    поэтому пропущенный запуск не теряет работу: следующий заберёт и её.
    """
    return (('стаскиваю', f'bash {HERE}/drain.sh --keep'),
            ('реестр', f'{PY} {HERE}/ingest_registry.py'),
            ('приёмка', f'{PY} {HERE}/apply_repairs.py'),
            # ПАЙПЛАЙН САМ ПИШЕТ В КАРТОЧКУ ТОВАРА (владелец 01.09): «требуется меш» —
            # когда пройдены все гейты, «вклейка» — коврам/пледам, и ссылка на готовую
            # модель с датой изготовления. Никто больше не выводит это правило у себя.
            ('пометка в базе', f'{PY} {os.path.join(HERE, "..", "mesh_bind.py")}'),
            # ОЧИСТКА ПРИЁМНИКА — СТРОГО ПОСЛЕ ЗАПИСИ В БАЗУ (владелец 01.09: «периодически
            # триггером запускать копирование, запись в базу, сверку и очистку»). exit-fi
            # транзитный: 38 ГБ на весь сервер, там же сайт и база. Раньше чистилось только
            # в самом конце прогона, и 01.09 свободного места осталось 4.7 ГБ.
            ('чистка приёмника', f'{PY} {HERE}/receiver_purge.py --apply'),
            # ПРОПОЛКА БОЛВАНОК — СТРОГО ПОСЛЕ ЧИСТКИ ПРИЁМНИКА, И ЭТО НЕ КОСМЕТИКА ПОРЯДКА.
            # `shape.glb` — промежуточная форма без текстур, в три раза тяжелее готового меша;
            # к 02.10 болванки заняли 32,6 ГБ против 9,3 ГБ у самих мешей. Но и откачка, и
            # чистка приёмника сравнивают ОБЪЁМ локальной копии с серверной: пропали байты —
            # `receiver_purge.decide` («объём меньше») больше никогда не уберёт комплект с приёмника (тот
            # дорастёт до 507 и ноды встанут оплаченными, ADR-0199), а `drain.sh:65-74` сочтёт
            # серверную копию «полнее» и перекачает болванку обратно. Поэтому полем только то,
            # что с приёмника уже уехало: сам скрипт переписывает приёмник одной ssh-сессией и
            # при недоступном приёмнике не делает НИЧЕГО.
            # С 07.12 (владелец TG 4086: вывод Hunyuan не удаляется) — только ПОКАЗ, без --apply.
            ('показ болванок', f'{PY} {HERE}/prune_shapes.py'),
            # ОРИЕНТАЦИЯ КАЖДОМУ НОВОМУ МЕШУ (владелец 31.08: «вся разметка должна быть
            # корректная»): боевой каскад по pending, затем виды сверху и публикация
            # orient.json для 3D-сцены — ТОЛЬКО решённые (`--only-resolved`, T-20261105-56: прежде весь манифест
            # вида сверху, и yaw vlm_pending/review_pending/фасада по глубине уходил в прод)
            ('ориентация', ORIENT_CMD),
            ('топ-вью', TOPVIEW_CMD),
            *SHOW_STEPS,
            ('ориент-паблиш', f'{PY} {HERE}/publish_merge.py $HOME/scout-scenes/mesh-topview/topview.json https://remont-lab.online/test/mesh-pilot10/orient.json root@89.167.127.0:/opt/remlab/test/mesh-pilot10/orient.json --only-resolved && scp -P 22222 -o BatchMode=yes $HOME/scout-scenes/mesh-topview/*.png root@89.167.127.0:/opt/remlab/demo/topsprites/ 2>/dev/null || true'))


# pending — разбор просили, пока шёл предыдущий, и он пропущен («подберёт следующий заход»). В середине волны его
# подберёт таймер, а в КОНЦЕ следующего захода нет — хвост волны (wave_tail) обязан разобрать сам (T-20261105-36).
_post: dict = {'thread': None, 'pending': False}


def _run_post(tag) -> None:
    t0 = time.time()
    for step, cmd in post_steps():
        c, o = sh(cmd, timeout=2700)
        if c == BUSY:
            # Не авария и не «сделано»: шаг вообще не начался, потому что его инструмент
            # занят другим процессом. Следующий заход подберёт — шаги идут от состояния.
            print(f'  [разбор {tag}] {step}: занято другим процессом, подберу следующим заходом',
                  flush=True)
            continue
        print(f'  [разбор {tag}] {step}: {"ok" if c == 0 else "СБОЙ " + o[-200:]}', flush=True)
    print(f'== разбор {tag} закончен за {(time.time() - t0) / 60:.0f} мин ==', flush=True)


def start_post(tag) -> None:
    """Запустить разбор фоном. Одновременно — НЕ БОЛЬШЕ ОДНОГО.

    Если предыдущий ещё идёт, новый не ставим и в очередь не копим: шаги работают от
    состояния, поэтому следующий запуск подберёт и эту пачку. Две параллельные постобработки
    подрались бы за память (их и так убивал OOM) и за ориентационный flock.
    """
    th = _post['thread']
    if th is not None and th.is_alive():
        print(f'  разбор предыдущей пачки ещё идёт — {tag} подберёт следующий заход', flush=True)
        _post['pending'] = True
        return
    _post['pending'] = False          # новый разбор идёт от состояния — пропущенное он и подберёт
    th = threading.Thread(target=_run_post, args=(tag,), daemon=True)
    _post['thread'] = th
    th.start()


def post_ticker(stop: threading.Event, every_s: float) -> None:
    """Разбор ПО ТАЙМЕРУ, а не на границах пачек.

    Раньше он запускался только когда пачка закрыта целиком, поэтому размер пачки был
    компромиссом: маленькая — частые простои на ожидании последнего задания, большая —
    результат виден поздно. С таймером одно перестало зависеть от другого: задания идут
    непрерывным потоком, а сделанное разбирается каждые `every_s` независимо от того,
    где сейчас граница. Шаги работают от состояния, поэтому «поймать полпачки» безопасно.
    """
    while not stop.wait(every_s):
        start_post('по таймеру')


def wait_post() -> None:
    """Дождаться фонового разбора. Без этого демон-поток умрёт вместе с процессом, и пачка
    осталась бы стащенной, но не размеченной."""
    th = _post['thread']
    if th is not None and th.is_alive():
        print('жду, пока фоновый разбор доработает', flush=True)
        th.join()


def drain_retry_spool() -> None:
    """Прогнать спул повторов — задания, которые курсор уже пропустил, но которые НЕ виноваты.

    Без этого шага спул только копится: курсор ушёл вперёд, и сам по себе эти задания никто
    не запросит — ровно так 01.09 молча пропали товары с битой ноды. Исчерпавшие попытки
    `ssh_run.jobs_from_file` отфильтрует сам, GPU на них больше не тратится.
    """
    spool = SR.RETRY_SPOOL
    if not os.path.exists(spool):
        return
    try:
        todo = SR.jobs_from_file(spool)
    except SystemExit:                       # предохранитель размера — разбираем руками
        print('!! спул повторов больше предохранителя — не трогаю, нужен разбор', flush=True)
        return
    if not todo:
        return
    inflight = spool + '.inflight'
    # Спул забираем целиком: всё, что снова не получится, `ssh_run` допишет заново со
    # счётчиком +1. Иначе одна и та же запись росла бы в файле бесконечно.
    os.replace(spool, inflight)
    print(f'== спул повторов: {len(todo)} заданий ==', flush=True)
    code, out = sh(f'{PY} {HERE}/ssh_run.py --jobs-file {inflight} --keep-alive',
                   timeout=len(todo) * 420 + 600)
    print(out, flush=True)
    if code == NO_CAPACITY or (code != 0 and 'нет прогретых' in out):
        # Нод не было — это не ответ по заданиям: возвращаем спул на место, иначе повторы
        # растворятся в «уже разобранном» файле.
        if not os.path.exists(spool):
            os.replace(inflight, spool)
        print('спул повторов: нет тёплых нод — вернул очередь на место', flush=True)


def main():
    """Конвейер показа. finale() (гашение групп) — в finally: любая ошибка внутри цикла
    раньше оставляла ноды включёнными, а тарифицируется состояние, а не работа."""
    try:
        _main()
    finally:
        finale()


def _main():
    if '--transport' in sys.argv:
        # Подмена транспорта (план mesh-18; по умолчанию auto — по правилам группы) — переменной окружения: её наследуют ВСЕ
        # вызовы `ssh_run` (пачки, перегон, спул)
        tr = sys.argv[sys.argv.index('--transport') + 1]
        if tr not in ('auto', 'ssh', 'queue'):
            sys.exit(f'транспорт {tr!r}: только auto, ssh или queue')
        os.environ['MESH_TRANSPORT'] = tr
        print(f'транспорт заданий: {tr}', flush=True)
    acquire_singleton()
    wait_orphans()
    ensure_group_started()
    batch = int(sys.argv[sys.argv.index('--batch') + 1]) if '--batch' in sys.argv else 5
    mx = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else None
    # План — из ТОГО ЖЕ плоского списка, по которому режет пачки `ssh_run`. Раньше здесь
    # считались SKU из файла (1465), а прогон работал с развёрнутыми seeds без не-мешевых
    # ролей (1503): конвейер останавливался на 1465 и последние 38 заданий не запрашивал.
    jobs = SR.plan_jobs()
    total = len(jobs) if mx is None else min(mx, len(jobs))
    done = load_cursor()
    print(f'план {total}, уже пройдено {done}, пачка {batch}', flush=True)
    # ПОТРЕБНОСТЬ СЧИТАЕТСЯ, А НЕ ХРАНИТСЯ (владелец 01.09: «конвейер чётко должен работать,
    # надо исключалось и помечалось верно»): ковры/пледы/шторы/зеркала/картины идут плоскостью
    # и в потребность не входят — `mesh_demand.py` берёт это из политики ролей.
    try:
        _d = json.loads(subprocess.run([PY, os.path.join(HERE, 'mesh_demand.py'), '--json'],
                                       capture_output=True, text=True, timeout=180).stdout)
        print(f"потребность: {_d['need_slot_roles']} мешей в ролях слотов "
              f"(всего по каталогу {_d['need_with_dims']} с габаритами; "
              f"исключено плоскостями {_d['excluded_total']}) · готово {_d['have']} · "
              f"осталось {_d['left_slot_roles']}", flush=True)
    except Exception as _e:  # noqa: BLE001 — счётчик не должен мешать прогону
        print(f'потребность не посчитана: {type(_e).__name__}', flush=True)

    # Разбор по таймеру: с ним размер пачки перестаёт быть компромиссом между простоем и
    # свежестью результата. Замер 01.09: загрузка пула 30%, и основная потеря — ожидание
    # последнего задания пачки (видели задание на 585 с при медиане 205 с).
    _post_stop = threading.Event()
    threading.Thread(target=post_ticker, args=(_post_stop, POST_EVERY_S), daemon=True).start()

    PAUSE = os.path.expanduser('~/scout-scenes/mesh-batch.PAUSE')
    if os.environ.get('WAVE_FIRST') == '1':
        heal_wave(PAUSE, post=False)   # разбор перегона подберёт таймер — машины не ждут его до основной очереди
    while done < total:
        if os.path.exists(DRAINING):
            # Горячий перезапуск: пачка закончена, выходим на границе. Группы НЕ гасим (finale
            # увидит флаг), новый конвейер продолжит с курсора. Флаг снимает finale.
            print('ПЕРЕЗАПУСК (файл mesh-draining) — выхожу на границе пачки, группы не гашу', flush=True)
            return
        if os.path.exists(PAUSE):
            # Пауза владельца: глушим группу (деньги!) и выходим. Продолжение — удалить файл
            # и перезапустить: курсор и `<снимок>.done` пропустят сделанное, перегона не будет.
            # Группу гасит finale(), и гасит ПЕРВЫМ делом — фоновый разбор доделывается уже
            # без нод, бесплатно. Ждать его здесь значило бы платить за простой.
            print('ПАУЗА (файл mesh-batch.PAUSE) — гашу группу и выхожу', flush=True)
            return
        done, nxt = run_batch(done, min(batch, total - done), total)
        if nxt == 'exit':
            return
        if nxt == 'stop':
            break

    _post_stop.set()
    wave_tail(PAUSE, guard_done=(done >= total))


def wave_tail(PAUSE: str, guard_done: bool) -> None:
    """КОНЕЦ ВОЛНЫ: GPU-работа → гашение групп → разбор без машин (план mesh-18 этап 4, T-20261027-02).

    Раньше здесь шло `wait_post()` → `heal_wave()` → `finale()`: конвейер ждал фоновый разбор (топ-вью, ориентация —
    22–46 мин) при поднятых группах, а платим за `running`, не за работу. Проба 27.10: последний меш в 11:05, группа
    погашена в 11:34 — ≈ 38 ₽ из ≈ 95 (40 %) за простой. Разбору машины не нужны (`post_steps` — локальные шаги и exit-fi).
    Машины нужны только ВОЛНЕ ЛЕЧЕНИЯ (перегон по `mesh-reseed.json`), поэтому она идёт ДО гашения и только по тому, что
    приёмка уже записала; что приёмка забракует в этом последнем разборе — остаётся в `mesh-reseed.json` и уйдёт
    следующей волной (`WAVE_FIRST=1` или её же конец; и то и другое — только по слову `MESH_HEAL=1`). Держать все
    машины ради разбора нельзя.
    `finale()` гасит ещё раз с проверкой `stopped` и тревогой — страховка, а не основной путь.
    ПРОПУЩЕННЫЙ РАЗБОР (T-20261105-36): если разбор последней пачки не поставлен, потому что шёл разбор по таймеру
    (`start_post` → pending), следующего захода в конце волны нет — разбираем здесь, после `wait_post`. 05.11 волна 2
    спальни: «45 подберёт следующий заход», конвейер вышел, 17 мешей не попали в реестр до ручного разбора."""
    healed = heal_wave(PAUSE, guard_done=guard_done, post=False)
    stop_groups()
    wait_post()
    missed = _post.get('pending', False)
    _post['pending'] = False
    if missed and not healed:
        print('разбор последней пачки был пропущен (шёл разбор по таймеру) — разбираю хвост сейчас', flush=True)
    if healed or missed:   # разбор перегона и/или пропущенной пачки — тот же список шагов, уже без машин
        for step, cmd in post_steps():
            c, o = sh(cmd, timeout=2700)
            print(f'  {step}: {"ok" if c == 0 else "СБОЙ " + o[-200:]}', flush=True)


def run_batch(done: int, n: int, total: int) -> tuple[int, str]:
    """Одна пачка: `ssh_run` по срезу [done, done+n), сдвиг курсора по итогу, решение, что дальше.
    → (новый done, 'next' | 'wait' | 'stop' | 'exit').

    ИТОГ ПАЧКИ ЧИТАЕМ ДО ВЕТКИ ОЖИДАНИЯ (план mesh-13, 21.10). При «нет живых нод 30 мин» `ssh_run` печатает
    `RUN_SUMMARY` и выходит с 75; раньше 75 уводил в ожидание ДО чтения итога, курсор не двигался, и следующая
    пачка шла снова с `--skip` прежнего места. С пачкой 2000 машины пропадают почти в каждой — ночь 20→21.10 пять
    вызовов подряд начинались с нуля, 04–05.09 окно 680–880 прогнано пять раз: 25 % всех денег пула. Сделанное
    при этом НЕ возвращается как cached: кэш приёмника вычищает разбор по таймеру. Внутри среза сделанное
    отсекает файл `<снимок>.done` (`ssh_run.done_keys`), а не кэш."""
    code, out = sh(f'{PY} {HERE}/ssh_run.py --skip {done} --limit {n} --keep-alive', timeout=n * 420 + 600)
    print(out, flush=True)
    s = run_summary(out)
    # Курсор двигаем ТОЛЬКО на подряд закрытые задания: дырка от транспортного сбоя
    # останется в начале следующей пачки и будет перегенерирована, а не потеряна.
    step_done = (s or {}).get('terminal_prefix', 0)
    if s and s.get('unresolved'):
        print(f'   нерешённых по транспорту: {s["unresolved"]} — курсор двигаю на {step_done} из {n}', flush=True)
    if step_done > 0:
        done += step_done
        save_cursor(done)
        drain_retry_spool()
        # Постобработка уходит В ФОН: пока она разбирает эту пачку, следующая уже считается
        # на нодах. Раньше 7 шагов шли последовательно с генерацией, и всё это время ноды
        # были тёплые, оплачиваемые и без заданий — 38 минут × ~9 нод ≈ 5,7 GPU-часов
        # вхолостую за одну паузу (замер 01.09). Плюс таймер (см. post_ticker) разбирает
        # сделанное и ВНУТРИ длинной пачки, поэтому пачку можно брать большой.
        start_post(done)
        print(f'== {done}/{total} очереди сгенерировано, разбор идёт фоном ==', flush=True)
    if code == NO_CAPACITY or (code != 0 and 'нет прогретых' in out):
        # ноды переезжают (бытовые ПК) — это не авария: ждём и пробуем снова.
        # НО: группа stopped + отказ старта = похоже, КОНЧИЛСЯ БАЛАНС (30.08 владелец
        # заметил раньше конвейера) — говорим прямо, монитор донесёт.
        st = group_status()
        if st == 'stopped' and not ensure_group_started():
            print('группа остановлена и не стартует — см. причину выше (кредиты / запрет / окно)', flush=True)
            if halt_kind() == 'budget':
                # ПОТОЛОК ВОЛНЫ ВЫБРАН (T-20261027-02): сторож денег погасил пул по деньгам волны — это конец волны, а не
                # перебой. Раньше конвейер ждал тёплых нод под стоп-файлом бесконечно и не закрывал волну.
                print('ПОТОЛОК ДЕНЕГ ВОЛНЫ ВЫБРАН — конвейер завершается', flush=True)
                return done, 'exit'
            if _NO_CREDITS:
                # НЕТ ДЕНЕГ — ВЫХОДИМ (conv-11, разбор Codex 13.10): раньше конвейер повторял /start каждые
                # 3 минуты вечно. Отметку читает сторож автозапуска (`wave_guard.py`): следующая попытка —
                # не раньше чем через 2 часа. Группы гасит finale() с проверкой stopped.
                json.dump({'at': time.time(), 'why': 'no_credits_available'}, open(NO_CREDITS_FILE, 'w'))
                print('НЕТ ДЕНЕГ НА SALAD — конвейер завершается; автозапуск попробует снова через 2 ч', flush=True)
                return done, 'exit'
        elif 'ПРИЁМНИК' in out:
            # 75 от ssh_run из-за приёмника (нет места / канарейка не прошла): не ждём фонового
            # тика разбора — стаскиваем и чистим СЕЙЧАС, иначе ноды простаивают до 15 минут,
            # пока место уже можно было освободить (04.09).
            print('приёмник не принимает — стаскиваю и чищу немедленно', flush=True)
            for step, cmd in SR.SINK_RELIEF_CHAIN:
                c, o = sh(cmd, timeout=1800)
                # ПЕЧАТАЕМ ИТОГ ШАГА, А НЕ «ok» (05.09): чистка отвечала `ok`, удаляя НОЛЬ
                # комплектов, и по логу это было неотличимо от успешной уборки — пул стоял
                # оплаченным, а лог выглядел здоровым. Успех шага уборки — это цифра.
                last = (o.strip().splitlines() or [''])[-1][:150]
                print(f'  [приёмник] {step}: {"ok " + last if c == 0 else "СБОЙ " + o[-200:]}',
                      flush=True)
        else:
            print('нет тёплых нод — жду 3 мин и пробую снова', flush=True)
        cull_slow_pulls()
        cull_dead_warmups()   # ноды «Running» с мёртвым прогревом — самый дорогой простой
        holder_do('beat_all')                                      # пульс держателя: конвейер жив
        time.sleep(180)
        return done, 'wait'
    if s is None:
        print(f'!! пачка без итога (код {code}) — стоп, разбор руками', flush=True)
        return done, 'stop'
    if step_done == 0:
        print('   ни одного закрытого задания — жду 3 мин и пробую снова', flush=True)
        cull_slow_pulls()
        cull_dead_warmups()   # ноды «Running» с мёртвым прогревом — самый дорогой простой
        holder_do('beat_all')                                      # пульс держателя: конвейер жив
        time.sleep(180)
        return done, 'wait'
    return done, 'next'


RESEED = os.path.join(HERE, '..', 'mesh-reseed.json')


def heal_wave(PAUSE: str, guard_done: bool = True, post: bool = True) -> bool:
    """ВОЛНА ЛЕЧЕНИЯ: перегон того, что приёмка завернула (слой 4 системы).
    При WAVE_FIRST=1 конвейер зовёт её ДО основной очереди (владелец 30.08: тестовый
    сет — приоритет), с ожиданием тёплых нод, как у пачек. `post=False` — разбор делает вызывающий
    уже без машин (`wave_tail`). → был ли перегон.

    ПЕРЕГОН — ПО СНИМКУ (T-20261027-02): в конце волны лечение идёт, пока фоновый разбор ещё работает, а его приёмка
    (`apply_repairs`) переписывает `mesh-reseed.json` не атомарно. Читаем файл один раз (не читается — перегон в
    следующую волну) и отдаём `ssh_run` копию.

    ТОЛЬКО ПО ЯВНОМУ СЛОВУ `MESH_HEAL=1` (T-20261027-02/2): список никто не чистит (27.10 — 2540 записей), а `ssh_run
    --jobs-file` сделанное не предзакрывает — хвост любой волны перегонял бы всё (≈ 2,5–3 тыс. ₽) до потолка. Слово даёт
    ручной старт (`mesh_wave_start.sh --heal`) или разрешение автоволн (`"heal": true`, `wave_guard`)."""
    if not (guard_done and os.path.exists(RESEED) and not os.path.exists(PAUSE)):
        return False
    try:
        todo = list(json.load(open(RESEED, encoding='utf-8')))
    except (OSError, ValueError) as e:
        print(f'волна лечения: {os.path.basename(RESEED)} сейчас не читается ({type(e).__name__}) — '
              f'перегон уйдёт следующей волной', flush=True)
        return False
    if not todo:
        return False
    if os.environ.get('MESH_HEAL') != '1':
        print(f'лечение пропущено: {len(todo)} в списке, нужен --heal', flush=True)
        return False
    snap = RESEED + '.heal'
    with open(snap + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(todo, f, ensure_ascii=False)
    os.replace(snap + '.tmp', snap)
    print(f'== волна лечения: {len(todo)} перегонов ==', flush=True)
    for _try in range(40):
        c, o = sh(f'{PY} {HERE}/ssh_run.py --jobs-file {snap} --keep-alive',
                  timeout=len(todo) * 420 + 600)
        print(o, flush=True)
        if c == NO_CAPACITY or (c != 0 and 'нет прогретых' in o):
            print('волна: нет тёплых нод — жду 3 мин', flush=True)
            ensure_group_started()
            cull_slow_pulls()
            holder_do('beat_all')                                      # пульс держателя: конвейер жив
            time.sleep(180)
            continue
        if c != 0:
            # Нерешённые по транспорту остаются в mesh-reseed.json и уйдут в следующую
            # волну — но молчать об этом нельзя (раньше волна просто «заканчивалась»).
            s = run_summary(o) or {}
            print(f'!! волна закончилась с кодом {c}: закрыто '
                  f'{s.get("terminal", "?")}/{s.get("requested", len(todo))}, '
                  f'нерешённых {s.get("unresolved", "?")}', flush=True)
        break
    if post:
        # Разбор волны — тот же список шагов, что и у пачек (`post_steps`), одно место.
        for step, cmd in post_steps():
            c, o = sh(cmd, timeout=2700)
            print(f'  {step}: {"ok" if c == 0 else "СБОЙ " + o[-200:]}', flush=True)
    return True


def finale() -> None:
    """Финал прогона — НЕ часть волны: чистка кэша и гашение групп только в самом конце."""
    if not _STARTED:
        # второй экземпляр, не получивший замок, НЕ должен гасить группы работающего первого
        print('финал: этот процесс конвейер не вёл — группы не трогаю', flush=True)
        return
    if os.path.exists(DRAINING):
        # горячий перезапуск: группы остаются работать, финальный drain — не наш (новый конвейер
        # сделает свой); флаг снимаем, чтобы новый не вышел тут же
        try:
            os.remove(DRAINING)
        except OSError:
            pass
        print('финал при перезапуске: группы НЕ гашу, флаг mesh-draining снят', flush=True)
        wait_post()
        return
    # ГРУППУ ГАСИМ ПЕРВЫМ ДЕЛОМ (деньги): тарифицируется состояние, а финальный drain —
    # работа чисто локальная, комплекты уже лежат на exit-fi. Раньше ноды ждали конца
    # drain'а и жгли деньги за это время. Гасим и при падении — это `finally` в main().
    stopped = stop_groups()
    close_manual_cap()
    mark_lease_end(stopped)
    # Фоновый разбор мог ещё идти — два drain'а разом полезли бы в один каталог.
    wait_post()
    # сервер чистим ОДИН раз в конце: в цикле drain --keep, иначе умирает кэш «уже сделано»
    sh(f'bash {HERE}/drain.sh', timeout=1200)


def close_manual_cap() -> None:
    """Ручная волна закрывается вместе с конвейером: факт денег в `wave-manual.json`, свой стоп-файл потолка снят
    (T-20261027-02). Ошибка учёта не должна мешать финалу — только строка в лог."""
    try:
        import money_guard as MG  # noqa: PLC0415 — книга расходов сторожа (один источник)
        import wave_cap as WC  # noqa: PLC0415
        w = WC.close('конвейер завершился', MG.paid_usd(MG.load()), SG.usd_rub())
        if w:
            print(f'ручная волна закрыта: ≈ {w["spent_rub"]} ₽ из потолка {w.get("rub_cap")} ₽', flush=True)
        if WC.clear_budget_halt(HALT):
            print('стоп-файл потолка ручной волны снят — своё отработал', flush=True)
    except Exception as e:  # noqa: BLE001
        print(f'!! ручная волна не закрыта ({type(e).__name__}: {e}) — закрой: salad/wave_cap.py --close', flush=True)


def mark_lease_end(stopped: bool) -> None:
    """Волна автозапуска (`MESH_WAVE_LEASE=1` от `wave_guard`) кончается вместе с конвейером: отметка книги и время конца —
    в её запись разрешения (`wave_guard.mark_end`, T-20261113-55/2). Без неё лиз ждал свободных замков, а их могла занять
    уже следующая (ручная) волна, и её расход шёл в чужой потолок. Ручную волну закрывает `close_manual_cap`.
    Только если группы ПОДТВЕРЖДЁННО погашены (`stop_groups()` → True, T-20261113-55/3): отметка снимает с волны потолок,
    а ноды, оставшиеся поднятыми, тратят дальше — пусть их держит потолок волны, как до правки."""
    if os.environ.get('MESH_WAVE_LEASE') != '1':
        return
    if not stopped:
        print('!! группы не погашены — конец волны автозапуска НЕ отмечаю: потолок волны судится дальше', flush=True)
        return
    try:
        import money_guard as MG  # noqa: PLC0415 — книга расходов сторожа (один источник)
        import wave_guard as WG  # noqa: PLC0415
        w = WG.mark_end(MG.paid_usd(MG.load()))
        if w:
            print(f'волна автозапуска: конвейер вышел, отметка книги ${w["usd_end"]} — итог подведёт wave_guard', flush=True)
    except Exception as e:  # noqa: BLE001 — учёт не мешает финалу; без отметки волну закроет старт следующей или замки
        print(f'!! конец волны автозапуска не отмечен ({type(e).__name__}: {e})', flush=True)


def stop_groups() -> bool:
    """Погасить группы с проверкой `stopped` (ssh_run.stop_group, conv-11): мимо — повтор, снова мимо — тревога.
    Зовут конец волны (`wave_tail`, по концу генерации) и `finale()` (страховка). → погашены ли."""
    stop = f'{PY} - <<P\nimport sys; sys.path.insert(0,"{HERE}")\nimport ssh_run; sys.exit(0 if ssh_run.stop_group() else 1)\nP'
    c, o = sh(stop, timeout=400)
    print(o, flush=True)
    if c == 0:
        try:
            for _g in SG.groups_from_env():                        # ssh_run.stop_group проверил «остановлены» — держателей больше нет
                holder_do('clear', _g)
        except (Exception, SystemExit) as e:  # noqa: BLE001 — нет SALAD_GROUP: groups_from_env() выходит через sys.exit; учёт не должен обрывать гашение и тревогу ниже
            print(f'!! реестр держателей: не стёрт ({type(e).__name__})', flush=True)
    if c != 0:
        # НЕУДАЧНОЕ ГАШЕНИЕ — ЭТО ДЕНЬГИ (замечание Codex 05.09): раньше ненулевой код просто
        # печатался, конвейер шёл дальше и выходил, а группы оставались тарифицироваться до
        # следующего сторожа. Повторяем один раз и, если снова мимо, кричим в телеграм.
        print(f'!! группы НЕ погашены (код {c}) — повторяю', flush=True)
        c, o = sh(stop, timeout=400)
        print(o, flush=True)
        if c != 0:
            print('!! ГРУППЫ ОСТАЛИСЬ ПОДНЯТЫМИ — гасить руками, идёт тарификация', flush=True)
            subprocess.run(['bash', os.path.join(HERE, '..', 'alert.sh'),
                            'меши: конвейер завершился, а группы Salad НЕ погашены — '
                            'идёт оплата, погасите вручную'], check=False, timeout=180)
    return c == 0


if __name__ == '__main__':
    main()
