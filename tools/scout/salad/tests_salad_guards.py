#!/usr/bin/env python3
"""Сторожа Salad во всех драйверах (T-20261212-17, совет 301, владелец TG 5195/5220). БЕЗ сети, Salad и ключа.

Проверяет: сбой связи в опросе → повтор 10/30/60/120 с, 5 мин без связи → `net_lost`, группа гасится до подтверждения (тест п.1); повтор API только для GET и /start|/stop, прочий POST — один вызов
(п.4); потеря ноды у прогретой группы → задание в начало очереди, перезапуск (п.3); зависшее задание → `job_stuck`; потолок задания от нормы модели; `deploying` без ноды → стоп и новый /start;
сводка `stopped_by` одной строкой (п.5); отметка «веду я» на приёмник не уходит из тестов.
Запуск: python3 tools/scout/salad/tests_salad_guards.py"""
import json
import os
import sys
import tempfile
import types
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'trellis'))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..')))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', 'ops')))
os.environ['TRIAL_GUARD_BEAT'] = '0'
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_salad_guards')
import kit_driver as KD  # noqa: E402
import trellis_trial as T  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def quiet(*a):
    pass


class Clock:
    def __init__(self):
        self.t = 0.0
        self.slept = []

    def sleep(self, s):
        self.t += s
        self.slept.append(s)

    def now(self):
        return self.t


UE = urllib.error.URLError('[Errno -3] Temporary failure in name resolution')

print('[1] net_retry: сбой связи переживается, 5 минут без связи — net_lost')
c = Clock()
calls = []


def flaky():
    calls.append(1)
    if len(calls) <= 3:
        raise UE
    return 'ответ'


ok('3 сбоя, потом ответ → ответ; паузы 10, 30, 60', KD.net_retry(flaky, say_fn=quiet, sleep=c.sleep, clock=c.now) == 'ответ' and c.slept == [10, 30, 60], str(c.slept))
c = Clock()
n = []


def dead():
    n.append(1)
    raise UE


try:
    KD.net_retry(dead, say_fn=quiet, sleep=c.sleep, clock=c.now)
    ok('связь не вернулась → NetLost', False)
except KD.NetLost as e:
    ok('связь не вернулась → NetLost после ≥ 300 с; паузы 10/30/60/120/…', c.t >= 300 and c.slept[:4] == [10, 30, 60, 120] and 'связи нет' in str(e), f'{c.t} {c.slept}')
try:
    KD.net_retry(lambda: (_ for _ in ()).throw(urllib.error.HTTPError('u', 502, 'bad', {}, None)), say_fn=quiet, sleep=c.sleep, clock=c.now)
    ok('HTTPError (ответ Salad) не повторяется', False)
except urllib.error.HTTPError:
    ok('HTTPError (ответ Salad) не повторяется — идёт наверх сразу', True)
try:
    KD.net_retry(lambda: (_ for _ in ()).throw(ValueError('баг')), say_fn=quiet, sleep=c.sleep, clock=c.now)
    ok('чужая ошибка не глотается', False)
except ValueError:
    ok('чужая ошибка (баг кода) не повторяется и не глотается', True)

print('[2] stop_until_verified: гашение повторяется до подтверждения')
c = Clock()
seq = [UE, UE, True]


def stop1():
    x = seq.pop(0)
    if x is True:
        return True
    raise x


ok('два сбоя сети при гашении, потом подтверждено → True', KD.stop_until_verified(stop1, 'g', quiet, c.sleep, c.now) is True and len(seq) == 0 and c.slept == [30.0, 30.0], str(c.slept))
c = Clock()
k = []
ok('«не подтверждено» без сбоя: 1 + 2 повтора, затем False и ❗', KD.stop_until_verified(lambda: k.append(1) or False, 'g', quiet, c.sleep, c.now) is False and len(k) == 3, str(len(k)))
c = Clock()
k = []


def never():
    k.append(1)
    raise UE


ok('сети нет вовсе: повторяет до 30 мин, затем False (группа возможно жива — ❗)', KD.stop_until_verified(never, 'g', quiet, c.sleep, c.now) is False and c.t >= 1800 and len(k) > 30, f'{c.t} {len(k)}')
af = os.path.join(tempfile.mkdtemp(prefix='sg-'), 'hod.txt')
os.environ['SALAD_ALERT_FILE'] = af
KD.alert('проверка', quiet)
ok('alert пишет ❗ строкой в файл hod', '❗ проверка' in open(af, encoding='utf-8').read())
del os.environ['SALAD_ALERT_FILE']

print('[3] api_retry: повтор только GET и /start|/stop; прочий POST — один вызов')


class MG1:
    def __init__(self, code):
        self.code, self.calls = code, []

    def api(self, path, method='GET', body=None):
        self.calls.append((method, path))
        return self.code, {}


mg = MG1(503)
r = KD.api_retry(mg, '/trial-x/generate', 'POST', {'a': 1}, 'trial-x', quiet, lambda s: None, None, {})
ok('POST задания (/generate) при 503 — РОВНО один вызов, повторов нет', len(mg.calls) == 1 and r[0] == 503 and r[2] == 0, str(mg.calls))
mg = MG1(503)
r = KD.api_retry(mg, '/trial-x/jobs', 'POST', {'a': 1}, 'trial-x', quiet, lambda s: None, None, {})
ok('любой другой POST (не create, не start/stop) — один вызов', len(mg.calls) == 1)
mg = MG1(503)
mg.api = lambda path, method='GET', body=None: (mg.calls.append((method, path)) or (503, {}))
r = KD.api_retry(mg, '/trial-x', 'GET', None, 'trial-x', quiet, lambda s: None, None, {})
ok('GET при 503 — повторяется как раньше', len(mg.calls) > 1, str(mg.calls))
ok('сводка stopped_by: фиксированные причины всегда, прочие — если были',
   KD.stopped_by_line(['pull_slow', 'pull_slow', 'net_lost', 'done', 'money']).startswith('pull_slow ×2, no_machine ×0, net_lost ×1, money ×1') and 'done ×1' in KD.stopped_by_line(['done']))
ok('server_beat из тестов не уходит по ssh', KD.server_beat('trial-x', run=lambda *a, **k: (_ for _ in ()).throw(AssertionError('ssh!'))) is False)


# ——— драйвер trellis_trial с подменами ———
class FakeMG:
    def __init__(self):
        self.calls, self.created = [], []

    def env_from_file(self):
        os.environ.setdefault('SALAD_API_KEY', 'k')
        os.environ.setdefault('HF_TOKEN', 'hf_x')

    def ghcr_auth(self):
        return {'basic': {'username': 'u', 'password': 'p'}}

    def api(self, path, method='GET', body=None):
        self.calls.append((method, path))
        if path == '' and method == 'GET':
            return 200, {'items': []}
        if method == 'GET' and path.startswith('/trial-'):
            return (404, {}) if path[1:] not in self.created else (200, {'networking': {'dns': 'trial.example'}})
        if method == 'POST' and path == '':
            self.created.append((body or {}).get('name'))
            return 200, {}
        return 200, {}


class BR0:
    """Состояние по сценарию: state(clock) / inst(clock) / stop() задаются тестом."""

    def __init__(self, clock, mg, state=None, inst=None, stop=None):
        self.clock, self.mg, self.stops = clock, mg, []
        self._state = state or (lambda t, starts: 'stopped' if starts == 0 else 'running')
        self._inst = inst or (lambda t, starts: [{'state': 'running'}])
        self._stop = stop or (lambda n: True)

    def starts(self):
        return sum(1 for c in self.mg.calls if c[0] == 'POST' and c[1].endswith('/start'))

    def group_state(self, name):
        return 200, self._state(self.clock.t, self.starts()), {}

    def instances(self, name):
        return 200, self._inst(self.clock.t, self.starts())

    def stop_and_verify(self, name, timeout_s=300):
        self.stops.append(name)
        return self._stop(len(self.stops))


class GW:
    """Шлюз: задания обрабатываются по сценарию; сценарий — класс-атрибуты."""
    n = 0
    job = 'done'          # 'done' | 'hang' | 'hang_first'
    health_job = None     # что отдать в /health.job
    posts = 0

    def __init__(self, base, key):
        GW.n += 1
        self.idx = GW.n
        self.jobs = {}

    def call(self, method, path, body=None, timeout=60, raw=False):
        if path == '/health':
            return 200, {'ok': True, 'warm': True, 'phase': 'ready', 'timings': {}, 'child': {'alive': True}, 'cgroup_gb': {'current': 1.0, 'max': 24.0}, 'disk_gb': {'hf': {'free': 50.0}},
                         'job': GW.health_job}
        if path == '/info':
            return 200, {'gpu': {'name': 'RTX 4090'}}
        if path == '/generate':
            GW.posts += 1
            self.jobs[body['job_id']] = 1
            return 202, {'status': 'queued'}
        if path.startswith('/job/'):
            if path[5:] not in self.jobs:
                return 404, {}
            if GW.job == 'hang' or (GW.job == 'hang_first' and self.idx == 1):
                return 200, {'status': 'running'}
            return 200, {'status': 'done', 'metrics': {'peak_vram_gb': 19.0, 'glb': {'triangles': 10}}}
        if path.startswith('/glb/'):
            return 200, b'GLBDATA'
        return 404, {}


_REAL_PROF = T.KD.resource_profile
T.KD.resource_profile = lambda wt, path=None: {**_REAL_PROF(wt, path), 'card': T.CARD['class_name']}


def make_inputs(tmp):
    png = T.CORIGIN.placeholder_png(T.CORIGIN.example())
    open(os.path.join(tmp, 'a_1.rgba.png'), 'wb').write(png)
    json.dump({'a:1': {'input_png_sha256': __import__('hashlib').sha256(png).hexdigest(), 'origin': T.CORIGIN.example(), 'role': 'диван'}}, open(os.path.join(tmp, 'inputs.json'), 'w'))


def go(mk_br, **kw):
    tmp = tempfile.mkdtemp(prefix='sg-')
    make_inputs(tmp)
    GW.n, GW.job, GW.health_job, GW.posts = 0, 'done', None, 0
    c = Clock()
    mg = FakeMG()
    br = mk_br(c, mg)
    d = dict(donor='mesh-q-low-1', set=None, fail_streak=2, model='trellis2', image='ghcr.io/x/y:t', inputs=tmp, skus=['a:1'], plan='1024:1', seed=42, decimation=500000, texture=2048, tier='low',
             cap=3.0, max_min=90, ready_min=40, health_min=20, stall_min=10, disk_min_gb=3.0, job_timeout=15, suffix='t1', out=os.path.join(tmp, 'out'), apply=True, stop_only=False)
    d.update(kw)
    rc = T.run(types.SimpleNamespace(**d), mg, br, gw_factory=GW, sleep=c.sleep, clock=c.now, hf_head=lambda p, t: 200, image_gib=22.46)
    sp = os.path.join(tmp, 'out', 'summary-trial-trellis2-t1.json')
    return rc, mg, br, (json.load(open(sp)) if os.path.exists(sp) else None), c


print('[4] драйвер: связь пропала насовсем → net_lost, гашение повторяется до подтверждения')
def mk_netlost(c, mg):
    br = BR0(c, mg)
    real, real_i = br.group_state, br.instances

    def gs(name):
        if br.starts() >= 1:                             # после старта связь пропала и не вернулась
            raise UE
        return real(name)

    def ins(name):
        if br.starts() >= 1:
            raise UE
        return real_i(name)
    br.group_state, br.instances = gs, ins
    br._stop = lambda n: True if n >= 3 else (_ for _ in ()).throw(UE)       # гашение: два сбоя сети, на третий раз подтверждено
    return br


rc, mg, br, summ, c = go(mk_netlost)
ok('stopped_by = net_lost, код 1', rc == 1 and summ and summ['stopped_by'] == 'net_lost', str(summ and summ['stopped_by']))
ok('гашение повторялось до подтверждения (3 вызова), stop_verified', len(br.stops) == 3 and summ['stop_verified'] is True, f'{br.stops}')
ok('итог записан в файл (исключение не бросило группу без итога)', summ is not None and summ.get('running_s') is not None)

print('[5] драйвер: зависшее задание (шаг не меняется, GPU 0) → job_stuck')


def mk_plain(c, mg):
    return BR0(c, mg)


GW_STUCK = {'id': 'a_1-1024-42-0', 'step': 'sampling', 'gpu_util': 0.0}


def run_with(job, health_job, mk=mk_plain, **kw):
    orig = GW.__init__

    def init(self, base, key):
        orig(self, base, key)
        GW.job, GW.health_job = job, health_job
    GW.__init__ = init
    try:
        return go(mk, **kw)
    finally:
        GW.__init__ = orig


rc, mg, br, summ, c = run_with('hang', GW_STUCK, stuck_min=2)
ok('GPU 0 % и шаг тот же > 2 мин → stopped_by job_stuck, задание failed с причиной', summ and summ['stopped_by'] == 'job_stuck' and summ['failed'] == 1 and 'зависло' in (summ['jobs'][0].get('error') or ''),
   str(summ and (summ['stopped_by'], summ['jobs'])))
ok('группа погашена и подтверждена', br.stops and summ['stop_verified'] is True)

print('[6] драйвер: потолок задания — 2,5 × норма модели (--normal-job-s), а не ручные 15 мин')
rc, mg, br, summ, c = run_with('hang', None, normal_job_s=60.0, stuck_min=0)
j = summ['jobs'][0] if summ and summ['jobs'] else {}
ok('норма 60 с → задание снято примерно на 150 с (а не на 900 с)', 'не закончилось за' in (j.get('error') or '') and 140 <= (j.get('seconds') or 0) <= 200, str(j.get('seconds')) + ' ' + str(j.get('error')))

print('[7] драйвер: нода пропала у прогретой группы → задание в начало очереди, перезапуск, задание доделано на новой ноде')


def mk_lost(c, mg):
    def inst(t, starts):
        return [] if 100 <= t < 140 else [{'state': 'running'}]
    return BR0(c, mg, inst=inst)


rc, mg, br, summ, c = run_with('hang_first', None, mk=mk_lost, stuck_min=0)
ok('нода потеряна и вернулась: node_restarts=1, задание выполнено на второй ноде, итог done', summ and summ.get('node_restarts') == 1 and summ['stopped_by'] == 'done' and summ['failed'] == 0 and GW.posts == 2,
   str(summ and (summ.get('node_restarts'), summ['stopped_by'], summ['failed'], GW.posts)))
ok('деньги прежней ноды учтены (running_s больше времени последней ноды)', summ and summ['running_s'] > 100, str(summ and summ['running_s']))


def mk_lost_forever(c, mg):
    return BR0(c, mg, inst=lambda t, starts: [] if t >= 100 else [{'state': 'running'}])


rc, mg, br, summ, c = run_with('hang_first', None, mk=mk_lost_forever, stuck_min=0, max_node_restarts=0)
ok('ноды нет, перезапусков 0 → stopped_by node_lost', summ and summ['stopped_by'] == 'node_lost', str(summ and summ['stopped_by']))

print('[8] драйвер: группа в deploying без единой ноды дольше N мин → стоп с проверкой и новый /start')


def mk_deploy(c, mg):
    return BR0(c, mg, state=lambda t, starts: 'stopped' if starts == 0 else ('deploying' if starts == 1 else 'running'),
               inst=lambda t, starts: [] if starts < 2 else [{'state': 'running'}])


rc, mg, br, summ, c = run_with('done', None, mk=mk_deploy, stuck_min=0)
ok('deploy_restarts=1, второй /start, группа гасилась между ними, итог done', summ and summ.get('deploy_restarts') == 1 and br.starts() == 2 and summ['stopped_by'] == 'done', str(summ and (summ.get('deploy_restarts'), br.starts(), summ['stopped_by'])))

# --- совет 305 п.5: отметка идёт потоком, пока главный цикл занят ---
import time as _t
_calls = []
_b = KD.ServerBeater('trial-x', every_s=0.05, beat=lambda n: _calls.append(n)).start()
_t.sleep(0.4)
_b.stop()
_n = len(_calls)
_t.sleep(0.2)
assert _n >= 3, f'поток отметил мало раз: {_n}'
assert len(_calls) <= _n + 1, 'после stop() отметки не прекратились'
_b2 = KD.ServerBeater('trial-y', every_s=0.05, beat=lambda n: 1 / 0).start()
_t.sleep(0.2)
assert _b2.t.is_alive(), 'ошибка отметки уронила поток'
_b2.stop()
print('[5] поток отметки: ок')

print('ИТОГО:', 'всё в норме' if not bad else f'ПРОВАЛЕНО {bad}')
sys.exit(1 if bad else 0)

