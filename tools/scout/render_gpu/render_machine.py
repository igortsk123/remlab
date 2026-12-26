#!/usr/bin/env python3
"""КОНТРОЛЛЕР МАШИНЫ РЕНДЕРА (T-20261117-24/1, план render-machine-01 § «Решение» п.1, 4, 5). Один держатель желаемого состояния.

    render_machine.py on     [--by <кто>] [--lang ru|en]   # включить (идемпотентно: живую не перезапускает, второй группы не создаёт)
    render_machine.py off    [--by <кто>] [--lang ru|en]   # выключить: /stop и проверка `stopped`
    render_machine.py status [--lang ru|en] [--json]        # одна строка: выключена / включается / прогрелась / расход
    render_machine.py pulse  [--by <кто>]                   # «работа идёт»: воркер/маршрутизатор зовёт при старте и конце КАЖДОЙ пары (сбрасывает автостоп)
    render_machine.py tick                                  # раз в минуту по крону: прогрелась? автостоп? потолок $? сообщения; отметка для сторожа

ГДЕ ЖИВЁТ: на DEV (pakardev) — там ключ Salad (`migrate_groups.api`), `alert.sh` с настроенным TG и доступ ssh к серверу. Боты на других машинах
зовут его через `r '<команда>'` (README). Состояние — `~/remlab-logs/render-machine/state.json` (вне репо), все команды под одной блокировкой
(`flock`): двойное нажатие кнопки не плодит групп.

ЧТО РЕШАЕТ ЧИСТАЯ ФУНКЦИЯ `plan(state, obs, rules, now)` → (новое состояние, действия) — без сети, под тестами (`tests_render_machine.py`).
Действия: start / stop(причина) / notify(ключ). Исполнитель `execute()` делает их через Salad API и `alert.sh`.

ПРЕДОХРАНИТЕЛИ (независимые, числа — в `rules/salad-groups.json` → `render_machine`):
  • автостоп `idle_stop_min` после последней отметки работы (`pulse`) или после `on` без заказов;
  • максимум непрерывной работы `max_run_min`;
  • дневной потолок `day_cap_usd` (по Лондону): превысили = стоп + сообщение; пока потолок исчерпан, `on` отказывает;
  • не прогрелась за `warmup_max_min` = стоп + сообщение;
  • сторож на сервере (`infra/server/render-guard.py`): контроллер не отмечался > `guard_stale_min` → гасит ТОЛЬКО `render-*`.

СООБЩЕНИЯ владельцу (через готовый `tools/scout/alert.sh`, токены не читаем): «прогрелась» — ОДНО за запуск; деградация — отдельное, одно на
эпизод (без спама); стоп по предохранителю — одно. Каждая надпись — пара RU/EN (`T`)."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'salad'))

# статусы ГРУППЫ в Salad: pending (создаётся, /start даёт 400), deploying (машина выделяется/качает образ), running, stopping, stopped, failed
LIVE = ('deploying', 'running')
PAID = LIVE + ('stopping',)
STATE_DIR = os.path.expanduser(os.environ.get('RENDER_MACHINE_DIR', '~/remlab-logs/render-machine'))
RULES = os.environ.get('MESH_GROUPS_RULES') or os.path.join(HERE, '..', 'rules', 'salad-groups.json')
SERVER = ['ssh', '-o', 'ConnectTimeout=10', '-o', 'BatchMode=yes', '-p', '22222', 'root@89.167.127.0']
SINK_ROOT = '/opt/remlab/meshes'

# ───────────────────────── надписи: пара RU/EN ─────────────────────────
T = {
    'on_started': ('Включаю машину рендера — прогреется за 2–4 минуты, я напишу.', 'Starting the render machine — about 2–4 minutes, I will message you.'),
    'on_already': ('Машина уже включена ({st}) — второй не запускаю.', 'The machine is already on ({st}) — not starting another.'),
    'on_refused_cap': ('Не включаю: дневной потолок ${cap:.2f} исчерпан (потрачено ${spent:.2f}). Завтра — или поднять потолок в правилах.',
                       'Not starting: the daily ${cap:.2f} cap is used up (spent ${spent:.2f}).'),
    'on_refused_image': ('Не включаю: в Salad группа «{g}» с другим образом, чем в правилах. Для нового образа — новая группа (имя в правилах).',
                         'Not starting: Salad group "{g}" has a different image than the rules. A new image needs a new group name.'),
    'group_switched': ('Группа машины рендера в правилах сменилась: прежняя «{old}» была включена — погасил (остановка подтверждена). Дальше веду «{new}».',
                       'The render machine group in the rules changed: the previous "{old}" was on — stopped (confirmed). Now managing "{new}".'),
    'group_switch_unconfirmed': ('❗ Группа в правилах сменилась, прежнюю «{old}» гашу, но Salad остановку пока не подтвердил — повторю на ближайшей отметке; новую не включаю, пока не остановится.',
                                 '❗ The rules group changed; stopping the previous "{old}" but Salad has not confirmed yet — will retry; not starting the new one until it stops.'),
    'on_error': ('Не получилось включить: {why}.', 'Could not start: {why}.'),
    'off_done': ('Машина рендера выключена (остановка подтверждена). Сегодня потрачено ${spent:.2f}.', 'Render machine is off (stop confirmed). Spent today ${spent:.2f}.'),
    'off_already': ('Машина рендера уже выключена. Сегодня потрачено ${spent:.2f}.', 'Render machine is already off. Spent today ${spent:.2f}.'),
    'off_unconfirmed': ('❗ Выключаю, но остановку Salad пока не подтвердил — проверю на ближайшей отметке.', '❗ Stopping, but Salad has not confirmed yet — will re-check.'),
    'st_off': ('Машина рендера выключена. Сегодня потрачено ${spent:.2f} из ${cap:.2f}. Включить — /render_on.',
               'Render machine is off. Spent today ${spent:.2f} of ${cap:.2f}. Turn on: /render_on.'),
    'st_starting': ('Машина включается ({st}), уже {age} мин. Потрачено сегодня ${spent:.2f}.', 'Machine is starting ({st}), {age} min so far. Spent today ${spent:.2f}.'),
    'st_ready': ('Машина прогрелась и работает ({age} мин), фото считается ~15–30 с. До автостопа {left} мин простоя. Сегодня ${spent:.2f} из ${cap:.2f}. Выключить — /render_off.',
                 'Machine is ready ({age} min), a photo takes ~15–30 s. {left} min of idle left before auto-stop. Today ${spent:.2f} of ${cap:.2f}. Turn off: /render_off.'),
    'st_stray': ('Машина по команде выключена, но на Salad она ещё «{st}» (не наша команда на этой группе или остановка идёт). Ближайший tick её погасит. Сегодня ${spent:.2f}.',
                 'The machine is switched off by command, but Salad still shows it as "{st}" (not started by this controller, or stopping). The next tick will stop it. Spent today ${spent:.2f}.'),
    'st_hot': ('Машина включена, подтягивает ассеты витрины ({age} мин) — пока фото считает запасной CPU. Потрачено сегодня ${spent:.2f}.',
               'Machine is on, pulling the showcase assets ({age} min) — photos still go to the fallback CPU. Spent today ${spent:.2f}.'),
    'slow_note': (' ⚠ Узел медленный: проба {p} с (норма до {thr} с) — фото на нём в 2–4 раза дольше.',
                  ' ⚠ Slow node: probe {p} s (normal up to {thr} s) — photos take 2–4× longer here.'),
    'st_degraded': ('❗ Машина включена, но не отвечает ({age} мин). Сегодня ${spent:.2f}.', '❗ Machine is on but not responding ({age} min). Spent today ${spent:.2f}.'),
    'warm': ('✅ Машина рендера готова, фото считается ~15–30 с (запуск занял {min} мин). Выключить — /render_off.',
             '✅ Render machine is ready, a photo takes ~15–30 s (started in {min} min). Turn off: /render_off.'),
    'degraded': ('❗ Машина рендера перестала отвечать ({why}). Рендер идёт на запасном CPU. Жду до {min} мин, потом выключу.',
                 '❗ Render machine stopped responding ({why}). Rendering falls back to CPU. Waiting up to {min} min, then stopping.'),
    'recovered_stop': ('Машина рендера не ожила за {min} мин — выключаю.', 'Render machine did not recover in {min} min — stopping.'),
    'lost': ('❗ Машина рендера пропала (статус Salad: {st}). Пробую включить заново ({n} из {max}).', '❗ Render machine disappeared (Salad status: {st}). Restarting ({n} of {max}).'),
    'gave_up': ('❗ Машина рендера пропала и не поднялась за {max} попытки — выключаю, рендер идёт на запасном CPU.',
                '❗ Render machine disappeared and did not come back after {max} tries — switching off, CPU fallback.'),
    'stop_idle': ('Машина рендера выключена: {min} мин без заказов (автостоп). Сегодня потрачено ${spent:.2f}.', 'Render machine stopped: {min} min idle (auto-stop). Spent today ${spent:.2f}.'),
    'stop_maxrun': ('Машина рендера выключена: проработала подряд {min} мин (предел). Включить снова — /render_on.', 'Render machine stopped: {min} min of continuous run (limit).'),
    'stop_cap': ('❗ Машина рендера выключена: дневной потолок ${cap:.2f} (потрачено ${spent:.2f}).', '❗ Render machine stopped: daily cap ${cap:.2f} reached (spent ${spent:.2f}).'),
    'stop_warmup': ('❗ Машина рендера не прогрелась за {min} мин — выключаю, чтобы не платить зря. Рендер идёт на CPU. Причина: {why}.',
                    '❗ Render machine did not warm up in {min} min — stopping to avoid cost. CPU fallback. Reason: {why}.'),
    'stop_sink': ('❗ Машина рендера запущена, но не может отметиться: на сервере приёмника свободно {free:.1f} ГБ, нужно не меньше {need:.1f} ГБ. Выключаю, чтобы не платить зря; рендер идёт на CPU. Освободить место на сервере (exit-fi).',
                  '❗ The render machine is up but cannot report ready: the receiver server has {free:.1f} GB free, needs at least {need:.1f} GB. Stopping to avoid cost; CPU fallback. Free space on the server (exit-fi).'),
    'on_refused_sink': ('Не включаю машину: на сервере приёмника свободно {free:.1f} ГБ (нужно не меньше {need:.1f} ГБ) — она не сможет отметиться, фото идёт на CPU. Освободить место на сервере (exit-fi).',
                        'Not starting the machine: the receiver server has {free:.1f} GB free (needs at least {need:.1f} GB) — it could not report ready; photos go to the CPU. Free space on the server (exit-fi).'),
}


def tr(key: str, lang: str = 'ru', **kw) -> str:
    ru, en = T[key]
    return (en if lang == 'en' else ru).format(**kw)


# ───────────────────────── правила ─────────────────────────
DEFAULT_RULES = {
    'group': 'render-4090', 'card': '4090', 'idle_stop_min': 20, 'max_run_min': 240, 'day_cap_usd': 2.0, 'warmup_max_min': 15,
    'ready_stale_s': 120, 'slow_probe_sec': 1.2, 'hot_wait_max_min': 6, 'degraded_stop_min': 10, 'guard_stale_min': 10, 'restart_max': 2, 'start_retry_s': 45, 'sink_prefix': 'rendermachine',
    'cpu': 8, 'memory_mb': 16384, 'storage_gb': 10, 'price_class': 'RTX 4090 (24 GB)', 'tier': 'high',
    'gpu_class_id': 'ed563892-aacd-40f5-80b7-90c9be6c759b', 'controller_stale_s': 300,
    # T-20261210-p-demofoto/2: машина отмечается готовностью ТОЛЬКО через приёмник на сервере (PUT ready.json). Мало места там = машина не сможет отметиться,
    # сколько ни жди: `sink_min_free_gb` — тот же резерв, что у приёмника для малых файлов (salad/receiver.py MIN_FREE_RENDER_GB; тест сверяет оба);
    # `silent_min` — через сколько минут «running без готовности» разбираем причину (и гасим, если причина — место)
    'sink_min_free_gb': 1.5, 'silent_min': 3,
    # исполнитель (render_exec.SaladGpuExecutor): ждать взятия задания, потолок пары, опрос результата, «занято» на время ожидания
    'executor': {'pickup_s': 90, 'pair_max_s': 900, 'poll_s': 3, 'busy_s': 90, 'bundle_max_mb': 95},
    'alert_sh': '/home/pakar/igor/remlab/tools/scout/alert.sh', 'donor_group': 'mesh-q-low-1',
    # заготовка кадров всех комнат (render_prewarm.py, T-20261118-07): доля дневного потолка на заготовку (остальное — покупателям), проверка раз в interval_s,
    # старт через start_delay_s после перезапуска сервиса, не больше batch заготовок в очереди, туры — не больше tours_max за проход (0 — только витрина /demo),
    # off_idle_s — если машину включила заготовка и людей не было столько секунд после конца прохода, выключить сразу (0 — только автостоп)
    'prewarm': {'day_share': 0.6, 'interval_s': 300, 'start_delay_s': 90, 'batch': 4, 'tours_max': 0, 'fail_max': 2, 'off_idle_s': 120},
}


def load_rules() -> dict:
    r = dict(DEFAULT_RULES)
    try:
        r.update(json.load(open(RULES, encoding='utf-8')).get('render_machine') or {})
    except (OSError, ValueError):
        pass
    if os.environ.get('RENDER_MACHINE_OVERRIDE'):         # только для проверок вживую: '{"idle_stop_min": 3}'
        r.update(json.loads(os.environ['RENDER_MACHINE_OVERRIDE']))
    return r


def price_usd_h(rules: dict) -> float:
    try:
        d = json.load(open(RULES, encoding='utf-8'))
        return float(d['prices_by_class_usd_h'][rules['price_class']][rules['tier']])
    except (OSError, ValueError, KeyError):
        return 0.17


def london_date(now: float) -> str:
    os.environ.setdefault('TZ', 'UTC')
    import datetime
    import zoneinfo
    return datetime.datetime.fromtimestamp(now, zoneinfo.ZoneInfo('Europe/London')).strftime('%Y-%m-%d')


# ───────────────────────── состояние ─────────────────────────
def new_state() -> dict:
    return {'desired': 'off', 'gen': 0, 'by': None, 'at': 0, 'on_at': 0, 'running_since': 0, 'last_activity': 0, 'busy_until': 0, 'last_tick': 0, 'last_start_try': 0,
            'accrued_ts': 0, 'spent_date': '', 'spent_usd': 0.0, 'spent_by': {}, 'warm_gen': 0, 'degraded_since': 0, 'restarts': 0, 'stop_reason': '', 'stop_notified_gen': 0,
            'ready_since': 0, 'probe_sec': None, 'slow': False, 'frames': ['png'], 'masks': False, 'group': ''}


BY_CLASSES = ('prewarm', 'order', 'tour', 'bot', 'probe')


def by_class(by) -> str:
    """Кто тратит → класс расхода дня (`spent_by`): `prewarm` (заготовка кадров), `order` (заказ человека разбудил машину), `tour` (прогрев под создание тура),
    `bot` (кнопка бота `tg-…`), всё прочее (рабочие, пробы, `cli`, пусто) — `probe`. Метка `--by` — одна во всех путях включения (T-20261118-20/12)."""
    b = str(by or '').strip().lower()
    if b in ('prewarm', 'order', 'tour'):
        return b
    if b.startswith('tour'):
        return 'tour'
    if b.startswith('tg-') or b.startswith('bot'):
        return 'bot'
    return 'probe'


def _acc(s: dict, now: float, paying: bool, price: float) -> None:
    """Расход: время между отметками, пока машина оплачивается (deploying/running/stopping — Salad берёт деньги за running, но
    выделение считаем с запасом: потолок честнее), × цена класса. Сутки — по Лондону; новые сутки — счёт с нуля.
    Тот же прирост пишется в `spent_by[класс]` того, кто держит машину (`s['by']`, см. `by_class`) — заготовка сверяет с потолком только СВОЙ расход
    (`render_prewarm.spent_prewarm`); сумма `spent_by` = `spent_usd` с даты появления поля (до неё — только общий)."""
    d = london_date(now)
    if s['spent_date'] != d:
        s['spent_date'], s['spent_usd'], s['spent_by'] = d, 0.0, {}
    if paying and s['accrued_ts'] and now > s['accrued_ts']:
        inc = (min(now, s['accrued_ts'] + 600) - s['accrued_ts']) / 3600 * price
        s['spent_usd'] = round(s['spent_usd'] + inc, 5)
        sb = s.get('spent_by')
        if not isinstance(sb, dict):
            sb = s['spent_by'] = {}
        k = by_class(s.get('by'))
        sb[k] = round(float(sb.get(k) or 0) + inc, 5)
    s['accrued_ts'] = now if paying else 0


def caps_frames(ready: dict) -> list:
    """Форматы кадров, которые воркер заявил в ready.json (`caps.frames`); нет поля или мусор — ['png'] (образ до T-24/11)."""
    fr = (ready.get('caps') or {}).get('frames') if isinstance(ready.get('caps'), dict) else None
    ok = [f for f in fr if f in ('png', 'jpg')] if isinstance(fr, list) else []
    return ok or ['png']


def caps_masks(ready: dict) -> bool:
    """Воркер умеет маски поверхностей (`caps.masks` в ready.json, T-20261118-05/3); нет поля — старый образ, False."""
    c = ready.get('caps')
    return bool(isinstance(c, dict) and c.get('masks') == 1)


def probe_sec_of(ready: dict) -> float | None:
    """Время малого прохода Cycles на узле (проба готовности) — из строки `PROBE_SEC x` в `ready.json: note`; нет — None."""
    import re
    m = re.search(r'PROBE_SEC\s+([0-9]+(?:\.[0-9]+)?)', str(ready.get('note') or ''))
    return float(m.group(1)) if m else None


def hot_pending(ready: dict) -> bool:
    """Воркер сообщил, что горячий список ещё не пройден (`hot.done` ложно). Нет поля (образ без T-24/10) — не ждём."""
    h = ready.get('hot')
    return isinstance(h, dict) and not h.get('done')


def why_silent(ready: dict | None, free_gb: float | None, rules: dict, now: float) -> tuple[str, str]:
    """Почему машина «running», а готовности нет (T-20261210-p-demofoto/2: 10.12 она работала 12 мин, приёмник отвечал 507 «нет места» на её ready.json,
    контроллер молчал о причине и платил до стопа). → (код, слова): sink — на сервере приёмника мало места; nofile — файла нет; stale — устарел;
    gpu — отметилась, но проба/GPU не готовы. Чистая: без сети."""
    need = float(rules.get('sink_min_free_gb', 1.5))
    if free_gb is not None and free_gb < need:
        return 'sink', f'на сервере приёмника свободно {free_gb:.1f} ГБ — меньше резерва {need:.1f} ГБ, машина не может отметиться'
    if not ready:
        return 'nofile', 'машина не прислала ready.json (ещё грузится или не доходит до приёмника)'
    if now - float(ready.get('ts', 0)) > rules['ready_stale_s']:
        return 'stale', 'отметка машины устарела (давно не обновлялась)'
    if not ready.get('ready'):
        return 'gpu', 'машина отметилась, но проба GPU не прошла' + (f": {ready.get('note')}" if ready.get('note') else '')
    return 'ok', 'готова'


def plan(state: dict, obs: dict, rules: dict, now: float) -> tuple[dict, list]:
    """obs: {'status': str|None (статус группы Salad; None — группы нет), 'running': int, 'ready': dict|None (ready.json), 'price': float}.
    Возвращает (новое состояние, [(действие, аргументы)]). Действия: ('start',), ('stop', причина), ('notify', ключ, {поля})."""
    s = json.loads(json.dumps(state))
    acts: list = []
    st = obs.get('status')
    live = st in LIVE
    _acc(s, now, st in PAID, obs['price'])
    s['last_tick'] = now

    if s['desired'] != 'on':
        if live:
            acts.append(('stop', 'desired-off'))        # желаемое «выключено», а машина жива (ручной /start мимо контроллера, сбой стопа)
        return s, acts

    # ── желаемое «включено» ──
    age_min = (now - s['on_at']) / 60
    if st == 'running' and not s['running_since']:
        s['running_since'] = now
    ready = obs.get('ready') or {}
    fresh = bool(ready) and now - float(ready.get('ts', 0)) <= rules['ready_stale_s'] and float(ready.get('ts', 0)) >= s['on_at'] - 5
    is_ready = st == 'running' and fresh and bool(ready.get('ready'))
    # T-24/10: машина «прогрелась» для заказов только после первого прохода по горячему списку (поле `hot` в ready.json — с образа, где воркер его ставит;
    # нет поля — как раньше), но не дольше hot_wait_max_min с первой готовности; узел с медленной пробой помечаем (строка статуса и журнала)
    if is_ready and not s.get('ready_since'):
        s['ready_since'] = now
        p = probe_sec_of(ready)
        s['probe_sec'] = p
        s['slow'] = p is not None and p > rules['slow_probe_sec']
        s['masks'] = caps_masks(ready)         # T-20261118-05/3: воркер умеет маски поверхностей
        s['frames'] = caps_frames(ready)       # T-24/11: какие форматы кадров умеет воркер машины (нет поля — старый образ, только png)
        acts.append(('say', f"узел: проба {p} с — " + (f"МЕДЛЕННЫЙ (порог {rules['slow_probe_sec']} с)" if s['slow'] else 'норма')))
    hot_wait = is_ready and hot_pending(ready) and (now - s['ready_since']) / 60 < rules['hot_wait_max_min']

    # предохранители — по порядку важности
    if s['spent_usd'] >= rules['day_cap_usd']:
        return _stop(s, acts, 'cap', 'stop_cap', cap=rules['day_cap_usd'], spent=s['spent_usd'])
    if s['running_since'] and (now - s['running_since']) / 60 >= rules['max_run_min']:
        return _stop(s, acts, 'maxrun', 'stop_maxrun', min=rules['max_run_min'])
    # автостоп — от ПОСЛЕДНЕГО события (заказ в очередь ИЛИ готовая пара: оба зовут pulse), и НИКОГДА, пока есть задание в очереди/в работе:
    # исполнитель, ждущий пару, продлевает `busy_until` (pulse --busy) каждые ~15 с; умер исполнитель — метка истекает сама, остаются потолки
    idle_ref = max(s['last_activity'], s['on_at'])
    if is_ready and now >= s.get('busy_until', 0) and (now - idle_ref) / 60 >= rules['idle_stop_min']:
        return _stop(s, acts, 'idle', 'stop_idle', min=rules['idle_stop_min'], spent=s['spent_usd'])
    # running, а готовности нет: через silent_min минут — причина в журнал (одна строка на запуск); если причина — место на приёмнике, ждать бессмысленно
    # (машина не сможет ни отметиться, ни отдать кадр) — гасим сразу, а не через warmup_max_min; заказы уходят на CPU (T-20261210-p-demofoto/2)
    why_code, why_text = ('ok', '')
    if st == 'running' and not is_ready:
        why_code, why_text = why_silent(ready or None, obs.get('sink_free_gb'), rules, now)
        quiet_min = (now - s['running_since']) / 60 if s['running_since'] else 0
        if quiet_min >= rules.get('silent_min', 3) and s['warm_gen'] != s['gen']:      # только «так и не стала готовой»; пропавшая после готовности — путь «деградация» ниже
            if s.get('silent_gen') != s['gen']:
                s['silent_gen'] = s['gen']
                acts.append(('say', f'running {quiet_min:.0f} мин без готовности: {why_text}'))
            if why_code == 'sink':
                return _stop(s, acts, 'sink', 'stop_sink', free=float(obs.get('sink_free_gb') or 0), need=float(rules.get('sink_min_free_gb', 1.5)))
    if s['warm_gen'] != s['gen'] and age_min >= rules['warmup_max_min'] and not is_ready:      # готова, но ждёт подогрев — срок у него свой (hot_wait_max_min)
        return _stop(s, acts, 'warmup', 'stop_warmup', min=rules['warmup_max_min'], why=why_text or 'машина не дошла до готовности (статус Salad: ' + str(st) + ')')

    # потеря машины: группа остановлена/упала, а мы хотим «включено»
    if st in ('stopped', 'failed') and now - s['on_at'] > 20:
        if now - s['last_start_try'] >= rules['start_retry_s']:
            if s['running_since'] or s['restarts']:      # была запущена (или уже перезапускали) и снова остановилась — это потеря, не «ещё создаётся»
                if s['restarts'] >= rules['restart_max']:
                    return _stop(s, acts, 'lost', 'gave_up', max=rules['restart_max'])
                s['restarts'] += 1
                acts.append(('notify', 'lost', {'st': st, 'n': s['restarts'], 'max': rules['restart_max']}))
                s['running_since'] = 0
            s['last_start_try'] = now
            acts.append(('start',))
        return s, acts
    if st is None and now - s['last_start_try'] >= rules['start_retry_s']:
        s['last_start_try'] = now
        acts.append(('start',))                          # группы ещё нет (создаётся) — исполнитель создаст/запустит

    # прогрелась / деградация
    if is_ready:
        s['degraded_since'] = 0
        if s['warm_gen'] != s['gen'] and not hot_wait:
            s['warm_gen'] = s['gen']
            acts.append(('notify', 'warm', {'min': max(1, round(age_min))}))
    elif s['warm_gen'] == s['gen'] and st == 'running':  # была готова, теперь нет свежего ready.json или он ready:false
        if not s['degraded_since']:
            s['degraded_since'] = now
            why = 'GPU не виден' if ready and not ready.get('ready') else 'нет свежей отметки от машины'
            acts.append(('notify', 'degraded', {'why': why, 'min': rules['degraded_stop_min']}))
        elif (now - s['degraded_since']) / 60 >= rules['degraded_stop_min']:
            return _stop(s, acts, 'degraded', 'recovered_stop', min=rules['degraded_stop_min'])
    return s, acts


def _stop(s: dict, acts: list, reason: str, key: str, **kw) -> tuple[dict, list]:
    s['desired'] = 'off'
    s['stop_reason'] = reason
    s['running_since'] = 0
    acts.append(('stop', reason))
    if s['stop_notified_gen'] != s['gen']:               # одно сообщение о стопе на запуск
        s['stop_notified_gen'] = s['gen']
        acts.append(('notify', key, kw))
    return s, acts


# ───────────────────────── ввод-вывод ─────────────────────────
def say(*a):
    print(time.strftime('%H:%M:%S', time.gmtime()), *a, file=sys.stderr, flush=True)


def journal(what: str, by: str, where: str) -> None:
    """Строка в `tick.log` контроллера: КТО и ГДЕ включил/выключил машину (T-20261118-20/5: 18.11 в 10:10 машину погасил неизвестный — поле `by` в `state.json`
    перезаписывается последним вызовом). `where` — место в коде; в строке ещё родительский процесс вызова (кто запустил `render_machine.py`: драйвер, заготовка,
    бот, cron) и номер процесса. Сбой записи не мешает команде."""
    try:
        try:
            with open(f'/proc/{os.getppid()}/cmdline', 'rb') as f:
                parent = f.read().replace(b'\0', b' ').decode('utf-8', 'replace').strip()[:90]
        except OSError:
            parent = '?'
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(os.path.join(STATE_DIR, 'tick.log'), 'a', encoding='utf-8') as f:
            f.write(f"{time.strftime('%H:%M:%S', time.gmtime())} {what} by={by} where={where} pid={os.getpid()} parent=[{parent}]\n")
    except Exception:  # noqa: BLE001
        pass


class Box:
    """Блокировка + чтение/запись состояния. Всё под одним flock: два нажатия кнопки идут по очереди."""

    def __enter__(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        self.lock = open(os.path.join(STATE_DIR, 'lock'), 'w')
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.path = os.path.join(STATE_DIR, 'state.json')
        try:
            self.state = json.load(open(self.path, encoding='utf-8'))
        except (OSError, ValueError):
            self.state = new_state()
        for k, v in new_state().items():
            self.state.setdefault(k, v)
        return self

    def save(self):
        tmp = self.path + '.tmp'
        json.dump(self.state, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def __exit__(self, *a):
        fcntl.flock(self.lock, fcntl.LOCK_UN)
        self.lock.close()


class Salad:
    def __init__(self, rules: dict):
        import migrate_groups as MG
        MG.env_from_file()
        self.MG, self.r = MG, rules
        self.counters: dict = {}                        # retries_create / retries_start / adopted_after_504 — для журнала сбоя

    def group(self):
        code, g = self.MG.api(f"/{self.r['group']}")
        if code == 404:
            return None, None, {}
        if code != 200:
            raise RuntimeError(f'Salad GET HTTP {code}')
        cs = g.get('current_state') or {}
        return g, cs.get('status'), cs.get('instance_status_counts') or {}

    def running_count(self, cnt) -> int:
        return int(cnt.get('running_count', 0) or 0)

    def sink_env(self) -> dict:
        """Адрес и токен приёмника — из группы-образца (их же получает машина Clore по ssh)."""
        code, donor = self.MG.api(f"/{self.r['donor_group']}")
        if code != 200:
            raise RuntimeError(f"образец {self.r['donor_group']}: HTTP {code}")
        denv = (donor.get('container') or {}).get('environment_variables') or {}
        return {k: denv[k] for k in ('MESH_SINK_URL', 'MESH_SINK_TOKEN')}

    def create(self, image: str) -> None:
        import kit_driver as KD                         # общий вход Salad: 504 → ищем группу по имени, 503 → повтор, счётчики (T-20261123-03/1)
        ok_img, why_img, _gib = KD.check_image(image, self.MG.ghcr_auth())   # digest, размер и метка рецепта — ДО группы (Z103, владелец TG 3914)
        if not ok_img:
            raise RuntimeError(f'образ не прошёл проверку рецепта: {why_img} — группу не создаю')
        denv = self.sink_env()
        body = {
            'name': self.r['group'], 'display_name': self.r['group'],
            'container': {
                'image': image,
                'resources': {'cpu': self.r['cpu'], 'memory': self.r['memory_mb'], 'gpu_classes': [self.r['gpu_class_id']],
                              'storage_amount': self.r['storage_gb'] * 2 ** 30, 'shm_size': 256},
                'priority': self.r['tier'],
                'environment_variables': {'MESH_SINK_URL': denv['MESH_SINK_URL'], 'MESH_SINK_TOKEN': denv['MESH_SINK_TOKEN'],
                                          'AGENT_PREFIX': self.r['sink_prefix'], 'NVIDIA_DRIVER_CAPABILITIES': 'all',
                                          'DEPLOYMENT_EPOCH': time.strftime('%Y%m%d', time.gmtime())},
                'image_caching': True,
                'registry_authentication': self.MG.ghcr_auth(),
            },
            'autostart_policy': False, 'restart_policy': 'never', 'replicas': 1, 'priority': self.r['tier'],
        }
        code, d, _n = KD.api_retry(self.MG, '', 'POST', body, self.r['group'], say, time.sleep, None, self.counters)
        if code not in (200, 201):
            raise RuntimeError(f'создание группы HTTP {code} {str(d)[:120]} (счётчики {self.counters})')

    def start(self) -> int:
        import kit_driver as KD
        code, resp, _n = KD.api_retry(self.MG, f"/{self.r['group']}/start", 'POST', None, self.r['group'], say, time.sleep, None, self.counters)
        self.last_start_body = resp                    # тело ответа — для журнала при отказе (Z87: «start HTTP 400» без причины сутками)
        return code

    def stop(self) -> int:
        return self.MG.api(f"/{self.r['group']}/stop", 'POST')[0]


def read_ready(rules: dict, name: str = 'ready.json') -> dict | None:
    """ready.json от машины. Свежесть — по времени файла НА СЕРВЕРЕ (`ts` кладём из mtime): часы контейнера не участвуют."""
    p = f"{SINK_ROOT}/{rules['sink_prefix']}/.staging/{name}"
    try:
        r = subprocess.run(SERVER + [f'stat -c %Y {p} 2>/dev/null && cat {p}'], capture_output=True, text=True, timeout=40)
        first, _, body = r.stdout.partition('\n')
        d = json.loads(body)
        d['ts'] = float(first)
        return d
    except (subprocess.SubprocessError, ValueError):
        return None


def read_sink_free(rules: dict, timeout: int = 15) -> float | None:
    """Свободно ГБ на разделе приёмника (exit-fi). None — не узнали (ssh/разбор не удались; тесты — DRY): тогда решений по месту не принимаем."""
    if os.environ.get('RENDER_MACHINE_DRY'):
        return None
    try:
        r = subprocess.run(SERVER + [f'df -B1M --output=avail {SINK_ROOT} | tail -1'], capture_output=True, text=True, timeout=timeout)
        return int(r.stdout.strip().split()[-1]) / 1024 if r.returncode == 0 else None
    except (subprocess.SubprocessError, ValueError, IndexError):
        return None


def sink_refusal(rules: dict) -> tuple[float, float] | None:
    """Приёмник не примет отметку машины (мало места)? → (свободно, нужно) или None (места хватает или не узнали)."""
    free, need = read_sink_free(rules), float(rules.get('sink_min_free_gb', 1.5))
    return (free, need) if free is not None and free < need else None


def beat_server(rules: dict, now: float) -> bool:
    """Отметка для сторожа на сервере: файл `controller.json` (время — по mtime)."""
    d = f"{SINK_ROOT}/{rules['sink_prefix']}/.staging"
    try:
        g = rules['group']
        body = f'{{\"ts\": {now:.0f}, \"group\": \"{g}\"}}'
        # controller.json — общая отметка «контроллер жив» (как раньше); controller-<группа>.json — «эту группу веду я»: по ней сторож отличает группу без хозяина (T-09/6)
        r = subprocess.run(SERVER + [f"mkdir -p {d} && echo '{body}' > {d}/controller.json && echo '{body}' > {d}/controller-{g}.json"], capture_output=True, text=True, timeout=40)
        return r.returncode == 0
    except subprocess.SubprocessError:
        return False


def alert(rules: dict, text: str) -> bool:
    if os.environ.get('RENDER_MACHINE_DRY'):
        print('[сухо, сообщение владельцу]', text, flush=True)
        return True
    try:
        return subprocess.run(['bash', rules['alert_sh'], text], timeout=300).returncode == 0
    except subprocess.SubprocessError:
        return False


def stop_and_verify(sal: Salad, timeout_s: int = 240) -> bool:
    code = sal.stop()
    say('stop HTTP', code)
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        try:
            _, st, cnt = sal.group()
        except RuntimeError:
            st, cnt = None, {}
        n = sum(int(cnt.get(k, 0) or 0) for k in ('allocating_count', 'creating_count', 'running_count', 'stopping_count'))
        if st in ('stopped', None) and n == 0:
            return True
        time.sleep(8)
    return False


def retire_previous(rules: dict, s: dict, now: float, price: float, lang: str = 'ru') -> bool:
    """СМЕНА ГРУППЫ В ПРАВИЛАХ (T-20261118-09/6): контроллер помнит в состоянии, какую группу он вёл (`s['group']`). Правила теперь называют другую, а прежняя жива —
    сначала гасим её (остановка проверяется), и только потом ведём новую: иначе прежняя остаётся работать без хозяина (18.11: m7 при переходе на m11).
    Расход прежней до остановки идёт в тот же дневной счёт. Если машина вёлась как «включена» — новая группа начинает заново (новый запуск, счётчики прогрева с нуля).
    Состояние без поля (старое) = группа не менялась: берём текущую. → True, если можно продолжать с новой группой; False — остановка прежней не подтверждена (повтор на следующей отметке)."""
    prev = s.get('group') or ''
    if not prev:
        s['group'] = rules['group']
        return True
    if prev == rules['group']:
        return True
    psal = Salad(dict(rules, group=prev))
    try:
        g, st, cnt = psal.group()
    except RuntimeError as e:
        say('смена группы: прежняя', prev, 'не прочиталась:', e)
        return False
    n = psal.running_count(cnt) if g else 0
    if g is not None and (st in PAID or n > 0):
        _acc(s, now, True, price)
        ok = stop_and_verify(psal)
        _acc(s, time.time(), False, price)
        if not ok:
            alert(rules, tr('group_switch_unconfirmed', lang, old=prev))
            say('смена группы: остановка', prev, 'НЕ подтверждена')
            return False
        alert(rules, tr('group_switched', lang, old=prev, new=rules['group']))
        say('смена группы:', prev, 'погашена; веду', rules['group'])
    s['group'] = rules['group']
    if s['desired'] == 'on':
        s.update(gen=s['gen'] + 1, on_at=now, last_activity=now, running_since=0, busy_until=0, warm_gen=0, ready_since=0, probe_sec=None, slow=False, frames=['png'], masks=False,
                 degraded_since=0, restarts=0, last_start_try=0, stop_reason='')
    return True


def observe(sal: Salad, rules: dict, with_ready: bool = True) -> dict:
    g, st, cnt = sal.group()
    ready = read_ready(rules) if (with_ready and st == 'running') else None
    fresh = bool(ready and ready.get('ready') and time.time() - float(ready.get('ts', 0)) <= rules['ready_stale_s'])
    # место на приёмнике читаем только когда готовности нет (разбор причины): на готовой машине лишний ssh не нужен
    free = read_sink_free(rules) if (with_ready and st == 'running' and not fresh) else None
    return {'status': st if g else None, 'running': sal.running_count(cnt), 'exists': g is not None, 'group': g,
            'ready': ready, 'sink_free_gb': free, 'price': price_usd_h(rules)}


def image_of(rules: dict) -> str:
    img = rules.get('image') or ''
    if not img:
        raise RuntimeError('в rules/salad-groups.json → render_machine.image не задан образ (digest)')
    return img


SALAD_REFUSED: dict = {}                               # ответ Salad на /start В ЭТОЙ отметке (процесс живёт одну минуту): {'code', 'body'}; «нет кредитов» — окончательный отказ (страница не ждёт зря)
SALAD_INFO: dict = {}                                  # Salad готов в этой отметке: {'seen': когда впервые увидели готовым, 'mark': отметка готовности} — для победителя гонки


def otvet_tekst(body, n: int = 300) -> str:
    """Тело отказа Salad одной строкой для журнала (до n знаков): сказано, что не так (группа создаётся, нет места, квота…), а не только код."""
    if body in (None, '', {}, []):
        return 'тело ответа пустое'
    try:
        t = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    except (TypeError, ValueError):
        t = repr(body)
    return ' '.join(t.split())[:n]


def start_or_create(sal: Salad, rules: dict, obs: dict) -> str:
    """Возвращает пустую строку при успехе или причину отказа. Образ существующей группы должен совпадать с правилами."""
    img = image_of(rules)
    if not obs['exists']:
        sal.create(img)
        return ''                                         # создаётся (бывает pending до 10 мин) — /start доберёт tick
    cur = (obs['group'].get('container') or {}).get('image')
    if cur and cur != img:
        return 'image'
    if obs['status'] in ('stopped', 'failed', None):
        code = sal.start()
        say('start HTTP', code, *(['—', otvet_tekst(getattr(sal, 'last_start_body', None))] if code >= 400 else []))
        SALAD_REFUSED.update(code=code, body=otvet_tekst(getattr(sal, 'last_start_body', None)) if code >= 400 else '')
        if code >= 400:
            return ''                                     # создаётся — повтор на ближайшей отметке
    return ''


def note_salad_refusal(state: dict, refused: dict, now: float) -> None:
    """Ответ Salad на старт → отметка в состоянии: «нет кредитов» — окончательный отказ (деньги), не «группа создаётся»; исполнитель читает её вместе с отказом Clore.
    Старт прошёл или отказ не про деньги — отметку снимаем; не было попытки старта в этой отметке — не трогаем."""
    if refused.get('code', 0) >= 400 and 'no_credits' in str(refused.get('body')):
        state['salad_refused'] = {'at': now, 'why': 'no_credits'}
    elif refused:
        state.pop('salad_refused', None)


def execute(sal: Salad, rules: dict, acts: list, lang: str, spent: float) -> list:
    out = []
    for a in acts:
        if a[0] == 'notify':
            txt = tr(a[1], lang, **{'spent': spent, 'cap': rules['day_cap_usd'], **a[2]})
            alert(rules, txt)
            out.append(txt)
        elif a[0] == 'say':
            say(a[1])
        elif a[0] == 'stop':
            ok = stop_and_verify(sal)
            say('остановка', a[1], 'подтверждена' if ok else 'НЕ подтверждена')
        elif a[0] == 'start':
            try:
                start_or_create(sal, rules, observe(sal, rules, with_ready=False))
            except Exception as e:  # noqa: BLE001 — не роняем отметку; повтор на следующей минуте
                say('start ОШИБКА', type(e).__name__, str(e)[:160])
    return out


# ───────────────────────── команды ─────────────────────────
def cmd_on(a, rules) -> str:
    journal('on', a.by, 'cmd_on')
    if by_class(a.by) == 'order':                           # до всех отказов Salad: их и должен закрыть Clore
        with Box() as b:
            _mark_order(b.state, time.time(), float((rules.get('executor') or {}).get('wake_max_s', 360)))
            b.save()
    sal = Salad(rules)
    with Box() as b:
        s = b.state
        now = time.time()
        obs = observe(sal, rules, with_ready=False)
        if not retire_previous(rules, s, now, obs['price'], a.lang):
            b.save()
            return tr('on_error', a.lang, why='прежняя группа ещё не остановилась')
        _acc(s, now, obs['status'] in PAID, obs['price'])
        if s['spent_usd'] >= rules['day_cap_usd']:
            b.save()
            return tr('on_refused_cap', a.lang, cap=rules['day_cap_usd'], spent=s['spent_usd'])
        if s['desired'] == 'on' and obs['status'] in PAID:
            if by_class(s.get('by')) == 'prewarm' and by_class(a.by) != 'prewarm':
                s['by'] = a.by                              # машину включила заготовка, а нужна уже заказу/туру/пробе: дальнейший расход — на того, кому нужна (заготовка по `by` сама не выключит)
            b.save()
            return tr('on_already', a.lang, st=obs['status'])
        if obs['status'] in LIVE:                         # жива мимо контроллера — берём под управление без перезапуска
            s.update(desired='on', gen=s['gen'] + 1, by=a.by, at=now, on_at=now, last_activity=now, running_since=0, warm_gen=0, ready_since=0, probe_sec=None, slow=False, frames=['png'],
                     degraded_since=0, restarts=0, stop_reason='')
            b.save()
            return tr('on_already', a.lang, st=obs['status'])
        no_room = sink_refusal(rules)
        if no_room:                                       # приёмнику некуда принять отметку машины — не включаем, заказ сразу идёт на CPU (исполнитель видит желаемое «выключено»)
            b.save()
            return tr('on_refused_sink', a.lang, free=no_room[0], need=no_room[1])
        try:
            why = start_or_create(sal, rules, obs)
        except Exception as e:  # noqa: BLE001
            return tr('on_error', a.lang, why=f'{type(e).__name__}: {str(e)[:120]}')
        if why == 'image':
            return tr('on_refused_image', a.lang, g=rules['group'])
        s.update(desired='on', gen=s['gen'] + 1, by=a.by, at=now, on_at=now, last_activity=now, running_since=0, warm_gen=0, ready_since=0, probe_sec=None, slow=False, frames=['png'], degraded_since=0,
                 restarts=0, stop_reason='', last_start_try=now, accrued_ts=now, group=rules['group'])
        b.save()
        beat_server(rules, now)
        return tr('on_started', a.lang)


def cmd_off(a, rules) -> str:
    journal('off', a.by, 'cmd_off')
    with Box() as b:                                        # выключили руками — ждущий заказ не должен тут же заказать Clore снова
        _mark_order(b.state, time.time(), 0)
        b.save()
    try:
        clore_step(rules, off=True)                         # первым: Clore снимаем, даже если Salad не отвечает
    except Exception as e:  # noqa: BLE001 — Salad всё равно гасим
        say('clore off ОШИБКА', type(e).__name__, str(e)[:160])
        alert(rules, '❗ Clore: выключение не прошло — проверь заказы на clore.ai')
    sal = Salad(rules)
    with Box() as b:
        s = b.state
        now = time.time()
        obs = observe(sal, rules, with_ready=False)
        retire_previous(rules, s, now, obs['price'], a.lang)            # выключаем всё, что вели: и прежнюю группу, если правила успели сменить
        _acc(s, now, obs['status'] in PAID, obs['price'])
        was_live = obs['status'] in PAID
        s.update(desired='off', by=a.by, at=now, running_since=0)
        if was_live:
            s['stop_reason'] = 'manual'
        if not was_live:
            b.save()
            return tr('off_already', a.lang, spent=s['spent_usd'])
        ok = stop_and_verify(sal)
        _, st, _ = sal.group()
        _acc(s, time.time(), False, obs['price'])
        b.save()
        return tr('off_done' if ok else 'off_unconfirmed', a.lang, spent=s['spent_usd'])


def _cmd_status(a, rules) -> str:
    sal = Salad(rules)
    with Box() as b:
        s = b.state
        now = time.time()
        obs = observe(sal, rules)
        d = london_date(now)
        spent = s['spent_usd'] if s['spent_date'] == d else 0.0
        if a.json:
            return json.dumps({'desired': s['desired'], 'gen': s['gen'], 'status': obs['status'], 'spent_usd': spent, 'spent_by': (s.get('spent_by') or {}) if s['spent_date'] == d else {}, 'by': s['by'], 'probe_sec': s.get('probe_sec'), 'slow': bool(s.get('slow'))}, ensure_ascii=False)
        if s['desired'] != 'on':
            # желаемое «выключено»: пока Salad её не остановил (или её запустил кто-то мимо контроллера) — это не «не отвечает»: возраст `on_at` тут ни при чём
            if obs['status'] not in PAID:
                return tr('st_off', a.lang, spent=spent, cap=rules['day_cap_usd'])
            return tr('st_stray', a.lang, st=obs['status'], spent=spent)
        age = round((now - s['on_at']) / 60)
        slow = tr('slow_note', a.lang, p=s.get('probe_sec'), thr=rules['slow_probe_sec']) if s.get('slow') else ''
        ready = obs.get('ready') or {}
        fresh = bool(ready) and now - float(ready.get('ts', 0)) <= rules['ready_stale_s']
        if s['warm_gen'] == s['gen'] and obs['status'] == 'running' and fresh and ready.get('ready'):
            left = max(0, round(rules['idle_stop_min'] - (now - max(s['last_activity'], s['on_at'])) / 60))
            return tr('st_ready', a.lang, age=age, left=left, spent=spent, cap=rules['day_cap_usd']) + slow
        if s['warm_gen'] == s['gen']:
            return tr('st_degraded', a.lang, age=age, spent=spent) + slow
        if obs['status'] == 'running' and fresh and ready.get('ready') and hot_pending(ready):
            return tr('st_hot', a.lang, age=age, spent=spent) + slow
        return tr('st_starting', a.lang, st=obs['status'] or 'создаётся', age=age, spent=spent)


def _mark_order(s: dict, now: float, busy_s: float) -> None:
    """Заказ ЧЕЛОВЕКА — по этим полям Clore вступает в гонку и продлевает аренду (clore_rules.lease)."""
    if busy_s > 0:
        s['order_at'] = now
    s['order_busy_until'] = now + busy_s if busy_s > 0 else 0


def pulse(busy_s: float = 0.0, now: float | None = None, kind: str | None = None) -> None:
    """Событие по заказу: последняя активность = сейчас. busy_s>0 — «задание в работе»: автостоп не сработает, пока не истекут busy_s секунд
    (ждущий исполнитель обновляет метку); busy_s=0 — задание кончилось, метка сброшена, отсчёт простоя идёт с этого момента."""
    now = time.time() if now is None else now
    with Box() as b:
        b.state['last_activity'] = now
        b.state['busy_until'] = now + busy_s if busy_s > 0 else 0
        if kind == 'order':
            _mark_order(b.state, now, busy_s)
        b.save()


def cmd_status(a, rules) -> str:
    """Статус машины + строка заготовки кадров (`set_note`), если она свежая (≤ 6 ч)."""
    out = _cmd_status(a, rules)
    try:
        st = json.load(open(os.path.join(STATE_DIR, 'state.json'), encoding='utf-8'))
    except (OSError, ValueError):
        return out
    note = st.get('note') if time.time() - float(st.get('note_at') or 0) <= 6 * 3600 else ''
    if not note:
        return out
    if a.json:
        try:
            d = json.loads(out)
            d['note'] = note
            return json.dumps(d, ensure_ascii=False)
        except ValueError:
            return out
    return out + '\n' + note


def set_note(text: str) -> None:
    """Строка статуса заготовки кадров (пишет `render_prewarm.py`): видна в `status`, ничего в работе машины не меняет."""
    with Box() as b:
        b.state['note'] = str(text)[:300]
        b.state['note_at'] = time.time()
        b.save()


def cmd_pulse(a, rules) -> str:
    pulse(a.busy)
    return 'ok'


def clore_step(rules: dict, salad_ready: bool = False, off: bool = False) -> str:
    """Вторая площадка (clore_render). Выключатель выкл и заказов нет — ничего не трогаем. Сеть и ssh — вне замка состояния (пульс исполнителя не
    ждёт), от второй отметки поверх первой — свой замок `clore.lock`."""
    cr = rules.get('clore') or {}
    with Box() as b:
        had = b.state.get('clore') or {}
    if cr.get('enabled') is not True and not (had.get('orders') or had.get('stuck')):
        return ''
    import clore_render as CR

    with open(os.path.join(STATE_DIR, 'clore.lock'), 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if off else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return ' clore=занято прошлой отметкой'
        with Box() as b:
            box = dict(b.state)
        now = time.time()
        if not off and not CR.needed(cr, box, now):
            return ''
        sal = Salad(rules)

        def save(s: dict) -> None:
            with Box() as b:
                b.state['clore'] = s
                b.save()

        def stop_salad() -> None:
            journal('stop', 'tick', 'clore_step race')
            with Box() as b:
                b.state.update(desired='off', stop_reason='clore', running_since=0)
                b.save()
            say('гонку выиграл Clore — остановка Salad', 'подтверждена' if stop_and_verify(sal) else 'НЕ подтверждена')

        def env(tag: str) -> dict:
            return {**sal.sink_env(), 'AGENT_PREFIX': rules['sink_prefix'], 'NVIDIA_DRIVER_CAPABILITIES': 'all',
                    'SSL_CERT_FILE': '/etc/ssl/certs/ca-certificates.crt', 'JOB_FILE': CR.R.JOB_FILES['clore'], 'READY_NAME': CR.ready_name(tag)}

        io = {'salad_ready': salad_ready, 'salad_seen': SALAD_INFO.get('seen'), 'salad_mark': SALAD_INFO.get('mark'), 'image': cr['image'], 'env': env, 'ready': lambda tag: read_ready(rules, CR.ready_name(tag)),
              'ready_stale_s': rules['ready_stale_s'], 'silent_s': rules['silent_min'] * 60, 'stop_salad': stop_salad, 'save': save,
              'say': say, 'alert': lambda text: alert(rules, text), 'day_of': london_date}
        try:
            s = (CR.off if off else CR.tick)(CR.Hands(STATE_DIR), box, cr, now, io)
        except Exception as e:  # noqa: BLE001 — сбой второй площадки не должен ронять отметку Salad
            say('clore ОШИБКА', type(e).__name__, str(e)[:200])
            return f' clore=ошибка {type(e).__name__}'
        save(s)
    return f" clore={[o.get('order_id') for o in s.get('orders', [])]}"


def cmd_tick(a, rules) -> str:
    said, salad_ready = _salad_tick(rules)
    return said + clore_step(rules, salad_ready)


def _salad_tick(rules: dict) -> tuple[str, bool]:
    """→ (строка отметки, готова ли машина Salad — тогда Clore в гонке проиграл)."""
    with Box() as b:
        now = time.time()
        beat_server(rules, now)                           # отметка для сторожа — первой: контроллер жив, даже если Salad не ответил
        try:
            sal = Salad(rules)
            obs = observe(sal, rules)
        except Exception as e:  # noqa: BLE001
            return f'tick: Salad недоступен ({type(e).__name__}) — состояние не менял', False
        if not retire_previous(rules, b.state, now, obs['price']):
            b.save()
            return 'tick: смена группы — прежняя ещё не остановилась, новую не веду; повтор на следующей отметке', False
        s, acts = plan(b.state, obs, rules, now)
        b.state = s
        b.save()
        execute(sal, rules, acts, 'ru', s['spent_usd'])
        if any(x[0] == 'stop' for x in acts):
            journal('stop', 'tick', 'cmd_tick reason=' + ','.join(str(x[1]) for x in acts if x[0] == 'stop' and len(x) > 1))      # автостоп контроллера (простой, прогрев, потеря…)
            _, st, _ = sal.group()
            if st in ('stopped', None):                   # подтверждённый стоп закрывает расход
                _acc(b.state, time.time(), False, obs['price'])
        note_salad_refusal(b.state, SALAD_REFUSED, now)
        b.save()
        ready = obs.get('ready') or {}
        salad_ready = (s['desired'] == 'on' and obs['status'] == 'running' and bool(ready.get('ready'))
                       and now - float(ready.get('ts', 0)) <= rules['ready_stale_s'])
        if salad_ready:
            SALAD_INFO.update(seen=s.get('ready_since') or now, mark=float(ready.get('ts', 0)))
        return f"tick: желаемое={s['desired']} статус={obs['status']} действия={[x[0] for x in acts]} потрачено=${s['spent_usd']:.3f}", salad_ready


def main() -> int:
    ap = argparse.ArgumentParser(description='Контроллер машины рендера на Salad (см. docstring)')
    ap.add_argument('cmd', choices=['on', 'off', 'status', 'pulse', 'tick'])
    ap.add_argument('--by', default='cli')
    ap.add_argument('--lang', default='ru', choices=['ru', 'en'])
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--busy', type=float, default=0.0, help='pulse: секунд «задание в работе» (автостоп не сработает)')
    a = ap.parse_args()
    a.by = (a.by or '').strip() or 'cli'                     # метка обязательна во всех путях: пустая = `cli` (класс `probe`), в журнале видно
    rules = load_rules()
    try:
        print({'on': cmd_on, 'off': cmd_off, 'status': cmd_status, 'pulse': cmd_pulse, 'tick': cmd_tick}[a.cmd](a, rules))
    except Exception as e:  # noqa: BLE001 — кнопке бота нужна одна понятная строка, а не трассировка
        print(tr('on_error', a.lang, why=f'{type(e).__name__}: {str(e)[:160]}'))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
