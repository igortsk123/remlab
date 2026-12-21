#!/usr/bin/env python3
"""РЕЕСТР ДЕРЖАТЕЛЕЙ ГРУПП SALAD (T-20261124-42/1, урок 929).

ЗАЧЕМ. 24.11 группа Salad жила после конца работы: скрипт, который её поднял («держатель»), умер, а машина продолжала стоить денег.
Обход видел только «ЖИВО машин N» и не знал, чья группа и жив ли её держатель. Теперь тот, кто поднимает группу, записывает себя сюда;
`tools/ops/salad_live.py` сопоставляет группы Salad с этими записями и поднимает ❗ на группу без живого держателя.

ЗАПИСЬ — файл `<папка>/<группа>.json` (папка: `$SALAD_HOLDERS_DIR` или `~/.local/state/remlab/salad-holders`; реестр локален для машины, `host` в записи):
  {group, host, pid, pid_start, task, started_at, heartbeat_at[, warm_until]}
  • `pid_start` — время старта процесса из /proc/<pid>/stat: pid мог достаться другому процессу, запись про мёртвого не должна выглядеть живой.
  • `warm_until` — тёплая нода оставлена намеренно (kit_driver, keep-warm): до этого момента группу держит «тёплая метка», гасит её sweep.
КТО ПИШЕТ: `kit_driver.create_and_start` (после /start), `batch_show.ensure_group_started` (подняли или подхватили поднятую). Пульс — `beat` там, где драйвер уже
пишет строку журнала раз в минуту. Стирает — `clear` после подтверждённого «0 нод».
НИ ОДНА ФУНКЦИЯ НЕ БРОСАЕТ ИСКЛЮЧЕНИЙ: ошибка реестра — строка в журнал и False; платный драйвер из-за неё не падает.
Сети нет вообще. Ключ Salad сюда не попадает.

АРЕНДА (рецепт Р11, советник otvet-309 / otvet-common-3 §2, владелец TG 3910 «важно чтоб машина сама гасилась»). Запись держателя И ЕСТЬ аренда — один источник,
второго реестра нет. Папка — `~/remlab-logs/salad-arenda` (прежняя `~/.local/state/remlab/salad-holders` читается как запасная, пока в ней есть записи).
Поля аренды (пишет `write`, сохраняет при повторной записи тем же процессом):
  drajver, run_id, zhit_do (предел жизни группы), zhdat_mashinu_do (до каких пор ждать машину; новый digest — 3 ч), digest, obnovleno (раз в минуту),
  zadanie_at (последнее обращение к ноде с заданием — по нему сторож видит простой; пишет `kit_driver.Gateway.call`).
Пульс `obnovleno` — нить процесса-держателя раз в минуту (`_pulse`): драйвер умер — аренда за 10 мин протухает, группу гасит `tools/ops/salad_storozh_grupp.py`.
Числа — константы ниже; предел жизни драйвер может задать сам (`zhit_s` или `SALAD_ZHIT_CH`).
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time

DEFAULT_DIR = '~/remlab-logs/salad-arenda'                 # Р11: аренда — здесь
LEGACY_DIR = '~/.local/state/remlab/salad-holders'           # до печати 2: только чтение (записи живых до перехода драйверов)
SEEN_FILE = '_zapuskalis.json'                               # digest, что уже давал машину (пишет сторож групп); не *.json-группа — имя с «_»
ZHIT_S = 24 * 3600                                           # предел жизни группы по умолчанию (драйвер задаёт свой: zhit_s / SALAD_ZHIT_CH)
ZHDAT_S = 30 * 60                                            # ждать машину — знакомый образ
ZHDAT_NOVYJ_S = 3 * 3600                                     # ждать машину — digest ни разу не запускался (Salad тянет новый образ около 1,5 ч)
PULSE_S = 60                                                 # obnovleno — раз в минуту
LEASE_KEYS = ('drajver', 'run_id', 'zhit_do', 'zhdat_mashinu_do', 'digest', 'zadanie_at')


def holders_dir(d: str | None = None) -> str:
    return os.path.expanduser(d or os.environ.get('SALAD_HOLDERS_DIR') or DEFAULT_DIR)


def _legacy_dir(d: str | None) -> str | None:
    """Запасная папка — только для настоящего реестра машины (папка не задана явно)."""
    if d or os.environ.get('SALAD_HOLDERS_DIR'):
        return None
    return os.path.expanduser(LEGACY_DIR)


def _test_process(d: str | None) -> bool:
    """Тесты репозитория (скрипт tests_*/test_*) гоняют драйвер на подставных группах — в настоящий реестр машины они писать не должны
    (имя «g» или «trial-x» стояло бы там мусором). Папка задана явно (`d` или SALAD_HOLDERS_DIR) — пишем, это тест самого реестра."""
    if d or os.environ.get('SALAD_HOLDERS_DIR'):
        return False
    base = os.path.basename(sys.argv[0] or '')
    return base.startswith(('tests_', 'test_')) or bool(os.environ.get('PYTEST_CURRENT_TEST'))   # pytest: argv[0] — сам pytest; печать 2 пишет аренду из api_retry каждого теста


def _say(msg: str) -> None:
    try:
        print(f'!! реестр держателей: {msg}', flush=True)
    except Exception:  # noqa: BLE001 — даже печать не должна ронять драйвер
        pass


def pid_start(pid: int) -> str | None:
    """Время старта процесса (22-е поле /proc/<pid>/stat, тики с загрузки) как строка; нет процесса/нет /proc → None."""
    try:
        with open(f'/proc/{int(pid)}/stat', encoding='utf-8', errors='replace') as f:
            s = f.read()
        return s[s.rindex(')') + 2:].split()[19]              # после «(comm)»: state — поле 3, starttime — поле 22
    except (OSError, ValueError, IndexError):
        return None


def _path(group: str, d: str | None = None) -> str:
    safe = ''.join(c if (c.isalnum() or c in '-_.') else '_' for c in str(group))
    return os.path.join(holders_dir(d), safe + '.json')


def _atomic_write(path: str, rec: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(rec, f, ensure_ascii=False)
    os.replace(tmp, path)


def default_task() -> str:
    return os.environ.get('REMLAB_TASK') or os.path.basename(sys.argv[0] or '') or 'неизвестно'


def _read_file(path: str) -> dict | None:
    try:
        with open(path, encoding='utf-8') as f:
            r = json.load(f)
        return r if isinstance(r, dict) else None
    except (OSError, ValueError):
        return None


def read(group: str, d: str | None = None) -> dict | None:
    r = _read_file(_path(group, d))
    if r is None and _legacy_dir(d):
        r = _read_file(_path(group, _legacy_dir(d)))
    return r


def _read_dir(folder: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for fn in names:
        if not fn.endswith('.json') or fn.startswith('_'):
            continue
        r = _read_file(os.path.join(folder, fn))
        if r and r.get('group'):
            out[str(r['group'])] = r
    return out


def read_all(d: str | None = None) -> dict[str, dict]:
    """{группа: запись}; битый или чужой по форме файл пропускаем. Запись новой папки важнее запасной."""
    out = _read_dir(_legacy_dir(d)) if _legacy_dir(d) else {}
    out.update(_read_dir(holders_dir(d)))
    return out


def seen_digests(d: str | None = None) -> set[str]:
    r = _read_file(os.path.join(holders_dir(d), SEEN_FILE)) or {}
    return {str(x) for x in (r.get('digest') or [])}


def mark_seen(digests, d: str | None = None) -> bool:
    """Сторож групп: эти digest дали машину — новый образ больше не новый (ждать 30 мин, не 3 ч). Не бросает."""
    try:
        have = seen_digests(d)
        new = {str(x) for x in digests if x} - have
        if new:
            _atomic_write(os.path.join(holders_dir(d), SEEN_FILE), {'digest': sorted(have | new)})
        return True
    except Exception as e:  # noqa: BLE001
        _say(f'список запускавшихся образов не записан ({type(e).__name__}: {str(e)[:80]})')
        return False


def digest_of(image: str | None) -> str:
    s = str(image or '')
    return s.split('@', 1)[1] if '@' in s else s


def lease_fields(prev: dict | None, t: float, task: str, digest: str | None = None, zhit_s: float | None = None, d: str | None = None,
                 zhdat_snova: bool = False) -> dict:
    """Поля аренды: свои прежние (тот же процесс записал раньше) сохраняются, недостающие — по умолчанию."""
    keep = {k: prev[k] for k in LEASE_KEYS if prev and prev.get(k) is not None}
    if zhit_s is None and 'zhit_do' not in keep:
        try:
            zhit_s = float(os.environ['SALAD_ZHIT_CH']) * 3600 if os.environ.get('SALAD_ZHIT_CH') else ZHIT_S
        except ValueError:
            zhit_s = ZHIT_S
    out = {'drajver': task, 'run_id': os.environ.get('REMLAB_RUN_ID') or f'{task}-{os.getpid()}-{int(t)}'}
    out.update(keep)
    if zhit_s is not None:
        out['zhit_do'] = t + float(zhit_s)
    dg = digest_of(digest) if digest else out.get('digest')
    if dg:
        out['digest'] = dg
    if digest or zhdat_snova or 'zhdat_mashinu_do' not in out:
        out['zhdat_mashinu_do'] = t + (ZHDAT_NOVYJ_S if dg and dg not in seen_digests(d) else ZHDAT_S)
    return out


def write(group: str, task: str | None = None, pid: int | None = None, now: float | None = None, d: str | None = None, warm_until: float | None = None,
          digest: str | None = None, zhit_s: float | None = None, pulse: bool = True, zhdat_snova: bool = False) -> bool:
    """Записать себя держателем группы (= аренда Р11). Повторная запись тем же процессом сохраняет поля аренды. Не бросает: ошибка — строка в журнал и False."""
    if _test_process(d):
        return False
    try:
        t = time.time() if now is None else now
        p = os.getpid() if pid is None else int(pid)
        prev = read(group, d)
        mine = prev if prev and prev.get('pid') == p and prev.get('host') == socket.gethostname() else None
        tk = task or (mine or {}).get('task') or default_task()
        rec = {'group': group, 'host': socket.gethostname(), 'pid': p, 'pid_start': pid_start(p), 'task': tk,
               'started_at': (mine or {}).get('started_at', t), 'heartbeat_at': t, 'obnovleno': t}
        rec.update(lease_fields(mine, t, tk, digest, zhit_s, d, zhdat_snova))
        if warm_until is not None:
            rec['warm_until'] = warm_until
        _atomic_write(_path(group, d), rec)
        if pulse and p == os.getpid() and not d:
            _start_pulse(group)
        return True
    except Exception as e:  # noqa: BLE001 — реестр не должен ронять платный драйвер
        _say(f'не записан держатель {group} ({type(e).__name__}: {str(e)[:80]})')
        return False


def refresh(group: str, now: float | None = None, d: str | None = None, pid: int | None = None) -> bool:
    """Пульс аренды: только `obnovleno` (тёплую метку и прочее не трогает); запись не наша или стёрта → False. Не бросает."""
    try:
        r = read(group, d)
        p = os.getpid() if pid is None else int(pid)
        if not r or r.get('pid') != p:
            return False
        r['obnovleno'] = time.time() if now is None else now
        _atomic_write(_path(group, d), r)
        return True
    except Exception as e:  # noqa: BLE001
        _say(f'аренда {group} не обновлена ({type(e).__name__}: {str(e)[:80]})')
        return False


_PULSES: dict[str, threading.Thread] = {}


def _pulse_loop(group: str, pid: int, every_s: float) -> None:
    ev = threading.Event()
    while not ev.wait(every_s):
        if os.getpid() != pid or not refresh(group, pid=pid):       # запись стёрта, перешла другому, процесс раздвоился — пульс кончается
            break
    _PULSES.pop(group, None)


def _start_pulse(group: str, every_s: float = PULSE_S) -> None:
    th = _PULSES.get(group)
    if th is not None and th.is_alive():
        return
    th = threading.Thread(target=_pulse_loop, args=(group, os.getpid(), every_s), name=f'arenda-{group}', daemon=True)
    _PULSES[group] = th
    th.start()


def zadanie(group: str | None = None, now: float | None = None, d: str | None = None, pid: int | None = None) -> int:
    """Отметка «нода работает с заданием» (`zadanie_at`) — группе или всем группам этого процесса. → сколько отмечено. Не бросает."""
    n = 0
    try:
        p = os.getpid() if pid is None else int(pid)
        t = time.time() if now is None else now
        recs = {group: read(group, d)} if group else read_all(d)
        for g, r in recs.items():
            if r and r.get('pid') == p:
                r['zadanie_at'] = t
                _atomic_write(_path(g, d), r)
                n += 1
    except Exception as e:  # noqa: BLE001
        _say(f'отметка задания не записана ({type(e).__name__}: {str(e)[:80]})')
    return n


def adopt(group: str, task: str | None = None, now: float | None = None, d: str | None = None) -> bool:
    """Группа уже поднята кем-то (подхват): запись пишем, только если живого держателя на этой машине нет. Не бросает."""
    if _test_process(d):
        return False
    try:
        r = read(group, d)
        if r and holder_state(r) == 'alive':
            return True
        return write(group, task, now=now, d=d)
    except Exception as e:  # noqa: BLE001
        _say(f'подхват {group} не записан ({type(e).__name__}: {str(e)[:80]})')
        return False


def beat(group: str, now: float | None = None, d: str | None = None, pid: int | None = None) -> bool:
    """Пульс: обновить heartbeat_at, только если запись — наша (тот же pid). Нет записи или чужая → False, ничего не пишем. Не бросает."""
    try:
        r = read(group, d)
        p = os.getpid() if pid is None else int(pid)
        if not r or r.get('pid') != p:
            return False
        r['heartbeat_at'] = r['obnovleno'] = time.time() if now is None else now
        r.pop('warm_until', None)
        _atomic_write(_path(group, d), r)
        return True
    except Exception as e:  # noqa: BLE001
        _say(f'пульс {group} не записан ({type(e).__name__}: {str(e)[:80]})')
        return False


def beat_all(now: float | None = None, d: str | None = None, pid: int | None = None) -> int:
    """Пульс всем группам этого процесса (конвейер держит пачку групп). → сколько обновлено. Не бросает."""
    n = 0
    try:
        p = os.getpid() if pid is None else int(pid)
        for g, r in read_all(d).items():
            if r.get('pid') == p and beat(g, now, d, p):
                n += 1
    except Exception as e:  # noqa: BLE001
        _say(f'пульс не записан ({type(e).__name__}: {str(e)[:80]})')
    return n


def mark_warm(group: str, until: float, now: float | None = None, d: str | None = None) -> bool:
    """Тёплая нода оставлена намеренно до `until`: держатель — «тёплая метка», процесс может умереть. Не бросает."""
    if _test_process(d):
        return False
    try:
        r = read(group, d) or {}
        t = time.time() if now is None else now
        r.update({'group': group, 'warm_until': float(until), 'heartbeat_at': t, 'obnovleno': t})
        r.setdefault('host', socket.gethostname())
        r.setdefault('pid', os.getpid())
        r.setdefault('pid_start', pid_start(os.getpid()))
        r.setdefault('task', default_task())
        r.setdefault('started_at', t)
        _atomic_write(_path(group, d), r)
        return True
    except Exception as e:  # noqa: BLE001
        _say(f'тёплая метка {group} не записана ({type(e).__name__}: {str(e)[:80]})')
        return False


def clear(group: str, d: str | None = None) -> bool:
    """Стереть запись после подтверждённого «0 нод». Нет записи — тоже True. Не бросает."""
    if _test_process(d):
        return True
    try:
        for folder in [d] + ([_legacy_dir(d)] if _legacy_dir(d) else []):
            try:
                os.unlink(_path(group, folder))
            except FileNotFoundError:
                pass
        return True
    except Exception as e:  # noqa: BLE001
        _say(f'запись {group} не стёрта ({type(e).__name__}: {str(e)[:80]})')
        return False


def holder_state(rec: dict, host: str | None = None, alive_fn=None) -> str:
    """'alive' — процесс на этой машине есть и это тот же процесс; 'dead' — нет / pid переиспользован; 'foreign' — запись другой машины (проверить нельзя).
    `alive_fn(pid) -> pid_start|None` подменяется в тестах."""
    if (rec.get('host') or '') != (host if host is not None else socket.gethostname()):
        return 'foreign'
    start = (alive_fn or pid_start)(rec.get('pid') or -1)
    if start is None:
        return 'dead'
    want = rec.get('pid_start')
    return 'alive' if (want is None or str(want) == str(start)) else 'dead'
