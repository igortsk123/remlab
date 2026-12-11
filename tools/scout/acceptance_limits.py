"""Пределы одного solver_run приёмочного прогона: по ПРОЦЕССОРУ, а не по часам (T-20261211-snimok-238/3–4, директор 11.12 16:12–16:56; приёмка 75 Б).

Раньше `acceptance_run._one` ставил `timeout=900` по часам стены: на занятой машине (нагрузка 40+ на 15 ядер) решатель ждал очереди,
часы шли, и лёгкая сцена получала ложный `TIMEOUT` (11.12 — 11 из 96 сцен в шаге resolve_affected при обычных 2–4 в день).
Теперь: `cpu_seconds` — предел по времени процессора решателя (ядро шлёт SIGXCPU, когда набралось; все потоки процесса суммируются),
`wall_seconds` — страховка от зависания по часам (1800 = 2× процессора; выход по часам почти всегда ЗАВИСАНИЕ, не медленный поиск: поле `timeout: "wall"`
→ `acceptance_analyze.classify` = INFRA_CRASH), `step_budget_seconds` — общий бюджет шага resolve_affected: после него новые сцены не берём (SKIPPED,
не TIMEOUT, в jsonl не пишутся — завтра досчитаются). Числа — `rules/acceptance-limits.json`.

Ещё: RLIMIT_CORE=0 (SIGXCPU по умолчанию делает снимок памяти — на каждой снятой сцене остался бы файл); процессорное время сцены (`os.wait4`:
ru_utime+ru_stime) пишется в запись сцены `cpu_s` рядом с `duration_s` — первая ночь покажет, у кого процессорное время больше часового (пулы BLAS).

ДЕТИ. Предел действует на процесс решателя и его потоки. Дочерние процессы наследуют тот же предел, но КАЖДЫЙ свой — сумма по дереву не считается
(тест «дети не суммируются»). `solver_run.py` детей не создаёт (внутренний ProcessPool убран, см. его строку про render6.sh; живые решатели —
0 детей, ≈29 потоков); появятся дети — их работу ограничит только wall_seconds. `cpu_s` считает завершённого ребёнка и его ожидаемых потомков.

Модуль без побочных эффектов при импорте — его проверяет tools/scout/tests_acceptance_limits.py."""
import json
import os
import resource
import signal
import subprocess
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules', 'acceptance-limits.json')
GRACE_S = 5          # от SIGXCPU (мягкий предел) до SIGKILL (жёсткий) — на случай, если процесс сигнал перехватил
POLL_S = 0.2         # как часто смотрим, не завершился ли решатель (wait4 без блокировки — чтобы держать часовую страховку)
THREAD_VARS = ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS')


def _rules(path=None):
    return json.load(open(path or RULES, encoding='utf-8'))


def limits(path=None):
    """→ (cpu_seconds, wall_seconds) из rules/acceptance-limits.json; нет файла/ключа — ошибка (чисел в коде нет)."""
    return razobrat(_rules(path))


def razobrat(d):
    cpu, wall = int(d['cpu_seconds']), int(d['wall_seconds'])
    if cpu <= 0 or wall < cpu:
        raise ValueError('acceptance-limits.json: нужно 0 < cpu_seconds <= wall_seconds (cpu %s, wall %s)' % (cpu, wall))
    budget = int(d['step_budget_seconds'])
    if budget < wall:
        raise ValueError('acceptance-limits.json: step_budget_seconds (%s) меньше wall_seconds (%s) — бюджет шага не может быть короче одной сцены' % (budget, wall))
    if int(d['solver_threads']) < 1:
        raise ValueError('acceptance-limits.json: solver_threads >= 1')
    return cpu, wall


def step_budget(path=None):
    """Общий бюджет шага resolve_affected, с (его кладёт в ACC_BUDGET_S сам resolve_affected)."""
    d = _rules(path)
    razobrat(d)
    return int(d['step_budget_seconds'])


def budget_exceeded(t_start, budget_s, now=None):
    """Бюджет шага вышел? budget_s == 0 — бюджета нет (ручной полный прогон): никогда."""
    return bool(budget_s) and (time.time() if now is None else now) - t_start > budget_s


def thread_env(env, path=None):
    """env решателя: по одному потоку у пулов numpy/BLAS/OpenMP — ≈29 потоков спинятся и жгут процессорное время впустую, а при нагрузке 40+ толкаются."""
    d = _rules(path)
    razobrat(d)
    n = str(int(d['solver_threads']))
    return dict(env, **{k: n for k in THREAD_VARS})


def run(args, env, cpu_s, wall_s):
    """Запуск с пределом по процессору. → (CompletedProcess | None, причина, cpu_с):
    (r, None, cpu) — завершился сам; (None, 'cpu', cpu) — снят по пределу процессора; (None, 'wall', cpu) — снят страховкой по часам (завис).
    Предел ставится на уже запущенный процесс (`prlimit`), без preexec_fn — вызывается из потоков ThreadPoolExecutor."""
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    try:
        resource.prlimit(p.pid, resource.RLIMIT_CPU, (cpu_s, cpu_s + GRACE_S))
        resource.prlimit(p.pid, resource.RLIMIT_CORE, (0, 0))
    except (OSError, ProcessLookupError):
        pass                                    # успел завершиться — предел уже не нужен
    bufs = {}

    def drain(name, f):
        bufs[name] = f.read()
    ths = [threading.Thread(target=drain, args=(n, f), daemon=True) for n, f in (('out', p.stdout), ('err', p.stderr))]
    for t in ths:
        t.start()
    deadline = time.monotonic() + wall_s
    why = None
    while True:
        pid, status, ru = os.wait4(p.pid, os.WNOHANG)
        if pid:
            break
        if time.monotonic() > deadline:
            p.kill()
            pid, status, ru = os.wait4(p.pid, 0)
            why = 'wall'
            break
        time.sleep(POLL_S)
    p.returncode = os.waitstatus_to_exitcode(status)       # Popen больше не ждёт: wait4 уже забрал
    for t in ths:
        t.join(5)
    cpu = round(ru.ru_utime + ru.ru_stime, 1)
    for f in (p.stdout, p.stderr):
        try:
            f.close()
        except OSError:
            pass
    if why:
        return None, 'wall', cpu
    if p.returncode == -signal.SIGXCPU:         # только он: SIGKILL может быть и от OOM — это не TIMEOUT
        return None, 'cpu', cpu
    return subprocess.CompletedProcess(args, p.returncode, bufs.get('out', ''), bufs.get('err', '')), None, cpu
