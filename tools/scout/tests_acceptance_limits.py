#!/usr/bin/env python3
"""Предел solver_run по процессору (acceptance_limits.py, T-20261211-snimok-238/3–4, приёмка 75 Б). Без сети и БД, секунды.
Запуск: python tools/scout/tests_acceptance_limits.py"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import acceptance_limits as AL  # noqa: E402

PY = sys.executable
bad = []


def check(cond, msg, got=None):
    print(('OK   ' if cond else 'FAIL ') + msg + ('' if cond else '  → %r' % (got,)))
    if not cond:
        bad.append(msg)


def prog(code):
    return [PY, '-I', '-c', code]


def main():
    env = dict(os.environ)
    # 1. занятая машина: решатель ЖДЁТ (часы идут, процессор нет) дольше предела по процессору — это НЕ TIMEOUT; процессорное время ≈ 0
    t = time.time()
    r, why, cpu = AL.run(prog('import time; time.sleep(3); print("готово")'), env, 1, 30)
    check(r is not None and why is None and r.returncode == 0 and 'готово' in r.stdout and time.time() - t >= 3 and cpu < 1,
          'ждал 3 с стены при пределе 1 с процессора — не TIMEOUT (занятая машина), процессорное время мало', (r, why, cpu))
    # 2. настоящий долгий: жжёт процессор — снят по пределу, быстро (≈ 1–3 с, не 30); timeout = cpu; процессорное время записано (≥ предела)
    t = time.time()
    r, why, cpu = AL.run(prog('while True: pass'), env, 1, 30)
    check(r is None and why == 'cpu' and time.time() - t < 15 and cpu >= 1, 'жжёт процессор сверх предела — TIMEOUT по процессору (cpu), cpu_s записан', (r, why, cpu))
    # 3. страховка по часам: завис (спит), стена вышла → why=wall (в отчёте timeout=wall → INFRA_CRASH)
    t = time.time()
    r, why, cpu = AL.run(prog('import time; time.sleep(60)'), env, 30, 2)
    check(r is None and why == 'wall' and time.time() - t < 15, 'завис дольше страховки по часам — timeout=wall (не cpu)', (r, why))
    # 4. обычный отказ решателя: код возврата и вывод доходят как раньше; SIGKILL не от предела (OOM и т.п.) — не TIMEOUT
    r, why, cpu = AL.run(prog('import sys; print("FAIL x"); sys.exit(3)'), env, 5, 30)
    check(r is not None and r.returncode == 3 and 'FAIL x' in r.stdout, 'обычный отказ решателя: код возврата и вывод целы', (r, why))
    r, why, cpu = AL.run(prog('import os, signal; os.kill(os.getpid(), signal.SIGKILL)'), env, 5, 30)
    check(r is not None and r.returncode == -9 and why is None, 'SIGKILL не от предела — не TIMEOUT (ошибка решателя, как раньше)', (r, why))
    # 5. потоки считаются вместе: 3 потока жгут — суммарное процессорное время процесса >1 с → снят
    code = ('import threading, time\n'
            'def f():\n'
            '    t=time.process_time()\n'
            '    while time.process_time()-t < 3: pass\n'
            'ts=[threading.Thread(target=f) for _ in range(3)]\n'
            '[x.start() for x in ts]; [x.join() for x in ts]\n')
    r, why, cpu = AL.run(prog(code), env, 1, 30)
    check(r is None and why == 'cpu', 'потоки процесса считаются вместе (предел 1 с процессора, потоки жгут)', (r, why))
    # 6. ДЕТИ: каждый ребёнок получает свой предел, сумма по дереву не считается — известное ограничение; солвер детей не создаёт
    child = 'import time; t=time.process_time()\nwhile time.process_time()-t < 0.6: pass'
    code = ('import subprocess, sys\n'
            'for _ in range(3): subprocess.run([sys.executable, "-I", "-c", %r], check=True)\n'
            'print("дети отработали")\n' % child)
    r, why, cpu = AL.run(prog(code), env, 1, 60)
    check(r is not None and r.returncode == 0 and 'дети отработали' in r.stdout,
          'дети не суммируются: 3×0,6 с процессора детей при пределе 1 с — не сняты (ограничение, сверх — страховка по часам)', (r, why))
    # 7. процессорное время успешной сцены — рядом с её результатом (cpu_s): жжёт 1,5 с → ≈1,5
    r, why, cpu = AL.run(prog('import time\nt=time.process_time()\nwhile time.process_time()-t < 1.5: pass\nprint("ok")'), env, 30, 60)
    check(r is not None and 1.4 <= cpu <= 3.5, 'cpu_s завершённой сцены ≈ её процессорному времени (1,5 с)', cpu)
    # 8. RLIMIT_CORE=0: снятая сцена не оставляет снимок памяти; предел ставится сразу после старта
    r, why, cpu = AL.run(prog('import resource, time\ntime.sleep(0.5)\nprint(resource.getrlimit(resource.RLIMIT_CORE), resource.getrlimit(resource.RLIMIT_CPU))'), env, 7, 30)
    check(r is not None and '(0, 0)' in r.stdout and '(7, 12)' in r.stdout, 'у решателя RLIMIT_CORE (0, 0) и RLIMIT_CPU (7, 12)', r.stdout if r else r)
    # 9. env решателя: по одному потоку у BLAS/OpenMP/MKL; чужие переменные целы; число — из rules
    e = AL.thread_env({'A': '1', 'OMP_NUM_THREADS': '16'})
    check(e['OMP_NUM_THREADS'] == e['OPENBLAS_NUM_THREADS'] == e['MKL_NUM_THREADS'] == '1' and e['A'] == '1', 'thread_env: OMP/OPENBLAS/MKL_NUM_THREADS=1, чужое не тронуто', e)
    r, why, cpu = AL.run(prog('import os; print(os.environ.get("OMP_NUM_THREADS"), os.environ.get("OPENBLAS_NUM_THREADS"), os.environ.get("MKL_NUM_THREADS"))'), AL.thread_env(env), 5, 30)
    check(r is not None and r.stdout.split() == ['1', '1', '1'], 'решатель видит по одному потоку в окружении', r.stdout if r else r)
    # 10. числа — в rules, не в коде; страховка 2× предела; бюджет шага не короче одной сцены
    cpu_s, wall_s = AL.limits()
    check((cpu_s, wall_s) == (900, 1800) and wall_s == 2 * cpu_s, 'rules/acceptance-limits.json: 900 с процессора, 1800 с по часам (2×)', (cpu_s, wall_s))
    check(AL.step_budget() == 7200 and AL.step_budget() >= wall_s, 'бюджет шага resolve_affected — из rules, не короче одной сцены', AL.step_budget())
    good = {'cpu_seconds': 900, 'wall_seconds': 1800, 'step_budget_seconds': 7200, 'solver_threads': 1}
    for plohoj in (dict(good, cpu_seconds=0), dict(good, wall_seconds=100), dict(good, step_budget_seconds=1000), dict(good, solver_threads=0),
                   {k: v for k, v in good.items() if k != 'step_budget_seconds'}):
        try:
            AL.razobrat(plohoj)
            ok = False
        except (ValueError, KeyError):
            ok = True
        check(ok, 'битые пределы отвергаются: %s' % plohoj)
    # 11. бюджет шага вышел → новая сцена SKIPPED, а не запуск; без бюджета (ручной прогон) — пропусков нет
    check(AL.budget_exceeded(100.0, 50, now=151.0) and not AL.budget_exceeded(100.0, 50, now=149.0) and not AL.budget_exceeded(100.0, 0, now=9999.0),
          'budget_exceeded: после срока — да, до срока — нет, бюджета нет (0) — никогда')
    # 12. подключение: acceptance_run берёт предел и бюджет отсюда; resolve_affected ставит бюджет; classify различает wall; зашитых 900/600 нет
    src = open(os.path.join(HERE, 'acceptance_run.py'), encoding='utf-8').read()
    check('timeout=900' not in src and '_AL.run(args, env, *_AL.limits())' in src and "'SKIPPED_BUDGET'" in src and 'timeout=_why, cpu_s=_cpu' in src
          and '_AL.budget_exceeded(' in src and '_AL.thread_env(env)' in src, 'acceptance_run: пределы, бюджет, SKIPPED_BUDGET, timeout=cpu|wall, cpu_s, потоки — из acceptance_limits')
    ra = open(os.path.join(HERE, 'resolve_affected.py'), encoding='utf-8').read()
    check("'ACC_BUDGET_S': str(AL.step_budget())" in ra, 'resolve_affected кладёт бюджет шага в ACC_BUDGET_S')
    an = open(os.path.join(HERE, 'acceptance_analyze.py'), encoding='utf-8').read()
    check("rec.get('timeout') == 'wall'" in an and "return 'INFRA_CRASH'" in an, 'acceptance_analyze.classify: timeout=wall → INFRA_CRASH')
    print('ИТОГ: %s' % ('все прошли' if not bad else 'FAIL %d' % len(bad)))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
