"""Стоп группы Salad в `bench_run.stop_and_verify` — без сети и денег (T-20261213-noch-k1).

20:47 13.12 драйвер mv упал на `AttributeError: 'NoneType' object has no attribute 'get'`: группа не создалась (отказ образа),
стоп дал HTTP 404, `group_state` вернул (404, None, None) и сумма счётчиков споткнулась о None — остановка «не подтверждена»,
хотя гасить было нечего. Правило: группы нет (404) = остановлено; другой не-200 (сеть, 5xx) — состояния нет, ждём следующего опроса и
по сроку честно говорим «не подтверждено» (False), без падения.
    python tools/scout/render_gpu/tests_bench_run_stop.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
fails = 0


def check(name, cond):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name)
    fails += 0 if cond else 1


import bench_run as B  # noqa: E402

B.say = lambda *a, **k: None
B.time.sleep = lambda s: None


def api_stub(posts, gets):
    """MG.api: POST …/stop — первый ответ из posts; GET — по очереди из gets (последний повторяется)."""
    seq = list(gets)

    def api(path, method='GET', *a, **k):
        if method == 'POST':
            return posts, {}
        return seq.pop(0) if len(seq) > 1 else seq[0]
    return api


ok_counts = {'allocating_count': 0, 'creating_count': 0, 'running_count': 0, 'stopping_count': 0}
stopped = (200, {'current_state': {'status': 'stopped', 'instance_status_counts': ok_counts}})
running = (200, {'current_state': {'status': 'running', 'instance_status_counts': dict(ok_counts, running_count=1)}})

B.MG.api = api_stub(404, [(404, {})])
check('группы нет (stop 404, состояние 404) — остановлено, без падения', B.stop_and_verify('g1') is True)

B.MG.api = api_stub(200, [stopped])
check('группа остановлена, нод 0 — подтверждено', B.stop_and_verify('g2') is True)

B.MG.api = api_stub(200, [running, stopped])
check('сперва ещё идёт, потом остановлена — подтверждено после ожидания', B.stop_and_verify('g3') is True)

B.MG.api = api_stub(200, [(503, {}), stopped])
check('ответ 503 без состояния — ждём, не падаем, потом подтверждено', B.stop_and_verify('g4') is True)

B.MG.api = api_stub(200, [running])
t = [0]
B.now = lambda: t.__setitem__(0, t[0] + 100) or t[0]
check('группа так и идёт — по сроку «не подтверждено» (False), группа 404 не маскирует это', B.stop_and_verify('g5', timeout_s=300) is False)

B.MG.api = api_stub(200, [(503, {})])
t[0] = 0
check('только 503 до срока — «не подтверждено» (False), без падения', B.stop_and_verify('g6', timeout_s=300) is False)

print('итог:', 'OK' if not fails else f'{fails} FAIL')
sys.exit(1 if fails else 0)
