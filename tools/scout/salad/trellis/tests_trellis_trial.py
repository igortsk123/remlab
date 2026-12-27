#!/usr/bin/env python3
"""Тесты драйвера замера (`trellis_trial.py`) и воркера пробы (`worker_trellis.py`) — на подмене Salad, без сети, ключей и видеокарты (T-20261118-91).

Главное, что проверяется: (1) закрытые веса недоступны → группа НЕ создаётся, денег 0; (2) потолок денег, провал прогрева, два упавших задания подряд, исключение
посреди замера — во всех случаях группа гасится С ПРОВЕРКОЙ `stopped` ровно один раз; (3) тело группы: только 4090, без приёмника на проде, токен в печати скрыт;
(4) воркер по HTTP: 503 до прогрева, задание → GLB, повтор job_id не запускает второй раз.

  python3 tools/scout/salad/trellis/tests_trellis_trial.py
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
import types
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', '..')))
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_trellis_trial')
import trellis_trial as T  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


# ——— чистые функции ———
print('[1] план, задания, деньги')
# --- папка результатов у каждой модели своя; чужой файл не затирается (19.11: Hunyuan затёр 12 GLB TRELLIS.2) ---
ok('папка по умолчанию — по модели', T.default_out('pixal3d').endswith('/mesh-models-1118/pixal3d') and T.default_out('trellis2').endswith('/trellis2') and T.default_out('hunyuan21') != T.default_out('trellis2'))
with tempfile.TemporaryDirectory() as _d:
    _old = os.path.join(_d, 'trellis'); os.makedirs(_old)
    open(os.path.join(_old, 'k-1024-42-0.glb'), 'wb').write(b'x')
    ok('старая общая папка: файл без метки — чужой для любой модели', T.owner_conflicts(_old, ['k-1024-42-0'], 'pixal3d') == ['k-1024-42-0'] and T.owner_conflicts(_old, ['k-1024-42-0'], 'trellis2') == ['k-1024-42-0'])
    _own = os.path.join(_d, 'pixal3d'); os.makedirs(_own)
    ok('своя пустая папка — писать можно', T.owner_conflicts(_own, ['k-1024-42-0'], 'pixal3d') == [])
    open(os.path.join(_own, 'k-1024-42-0.glb'), 'wb').write(b'x'); open(os.path.join(_own, 'k-1024-42-0.model'), 'w').write('pixal3d')
    ok('метка своей модели — повтор можно, чужой моделью — отказ', T.owner_conflicts(_own, ['k-1024-42-0'], 'pixal3d') == [] and T.owner_conflicts(_own, ['k-1024-42-0'], 'hunyuan21') == ['k-1024-42-0'])
ok('план 1024:1,1536:2 разбирается', T.parse_plan('1024:1,1536:2') == [{'res': 1024, 'n': 1}, {'res': 1536, 'n': 2}])
try:
    T.parse_plan('2048:1')
    ok('разрешение 2048 — отказ', False)
except ValueError:
    ok('разрешение 2048 — отказ', True)
ok('типы цепочки TRELLIS.2', [T.pipeline_type(r) for r in (512, 1024, 1536)] == ['512', '1024_cascade', '1536_cascade'])
INP = {'a:1': {'input_png_sha256': 'x', 'origin': T.CORIGIN.example()}, 'b:2': {'input_png_sha256': 'y', 'origin': T.CORIGIN.example()}}
js = T.build_jobs(['a:1', 'b:2'], T.parse_plan('1024:1,1536:1'), INP, 7)
ok('4 задания, id без «:», seed в id', len(js) == 4 and js[0]['job_id'] == 'a_1-1024-7-0' and all(':' not in j['job_id'] for j in js))
try:
    T.build_jobs(['zz:9'], T.parse_plan('1024:1'), INP)
    ok('товар без вырезки — отказ', False)
except ValueError:
    ok('товар без вырезки — отказ', True)
ok('цена 4090 есть по тарифам', all((T.price_usd_h(t) or 0) > 0 for t in ('batch', 'low', 'medium', 'high')))
ok('деньги: 0 с running — 0; 1 ч по $0,33 = $0,33 + запас 60 с', T.cost_usd(0, 0.33) == 0 and abs(T.cost_usd(3600, 0.33) - 0.33 * 3660 / 3600) < 1e-9)
LIVE = [{'name': 'RTX 4090 (24 GB)', 'prices': [{'priority': 'high', 'price': '0.44'}, {'priority': 'low', 'price': '0.253'}]},
        {'name': 'RTX 4060 Ti (16 GB)', 'prices': [{'priority': 'high', 'price': '0.14'}]}]
ok('живая цена из ответа Salad: 4090 high = 0,44 (снимок 0,33 занижал на треть)', T.parse_live_price(LIVE, 'RTX 4090 (24 GB)', 'high') == 0.44 and T.price_usd_h('high') != 0.44)
ok('живая цена: другой класс и тариф; нет класса/тарифа/мусор — None',
   T.parse_live_price(LIVE, 'RTX 4060 Ti (16 GB)', 'high') == 0.14 and T.parse_live_price(LIVE, 'RTX 4090 (24 GB)', 'medium') is None
   and T.parse_live_price(LIVE, 'нет такой', 'high') is None and T.parse_live_price([{'name': 'RTX 4090 (24 GB)', 'prices': [{'priority': 'high', 'price': 'x'}]}], 'RTX 4090 (24 GB)', 'high') is None
   and T.parse_live_price(None, 'a', 'high') is None)
ok('нет связи с Salad — живая цена None (запасной путь — снимок)', T.live_price_usd_h(object(), 'RTX 4090 (24 GB)', 'high') is None)

print('[2] тело группы')
body = T.build_body('trial-trellis2-x', 'ghcr.io/x/y:t', 'low', 'trellis2', 'hf_SECRET', 'note', {'basic': {'username': 'u', 'password': 'PW'}})
env = body['container']['environment_variables']
ok('карта — только RTX 4090', body['container']['resources']['gpu_classes'] == [T.CARD['class_id']])
ok('приёмника на проде нет (ни MESH_SINK_URL, ни токена приёмника)', not any(k.startswith('MESH_SINK') for k in env))
ok('шлюз с ключом Salad, порт 8000, проба готовности /health (не /ready: до её прохождения шлюз 503 на любой путь), перезапуска нет', body['networking']['auth'] is True and body['networking']['port'] == 8000
   and body['readiness_probe']['http']['path'] == '/health' and body['restart_policy'] == 'never' and body['replicas'] == 1 and body['autostart_policy'] is False)
ok('пороги проб в пределах API Salad (failure_threshold ≤ 20 — иначе 400 при создании, поймано 18.11)', body['startup_probe']['failure_threshold'] <= 20 and body['readiness_probe']['failure_threshold'] <= 20)
donor = {'container': {'image': 'ghcr.io/igortsk123/mesh-hunyuan@sha256:' + 'a' * 64, 'resources': {'cpu': 4, 'memory': 24576, 'storage_amount': 64424509440, 'shm_size': 64, 'gpu_classes': ['x', 'y']},
                       'environment_variables': {'STAGED': '1', 'PIPELINE_VERSION': 'v2', 'MESH_SINK_URL': 'https://sink', 'MESH_SINK_TOKEN': 'SINKSECRET',
                                                 'STORAGE_BACKEND': 'http', 'TQDM_DISABLE': '1'}}}
# «только форма» Hunyuan (T-20261212-18): параметры — по рецепту владельца
import worker_trellis as _WT
ok('hunyuan21 только форма: 50 шагов, guidance 5, octree 384', _WT.Hunyuan21Backend.SHAPE_ONLY == {'num_inference_steps': 50, 'guidance_scale': 5.0, 'octree_resolution': 384})
hb = T.build_body('trial-hunyuan21-x', donor['container']['image'], 'low', 'hunyuan21', '', 'note', {'basic': {}}, donor)
henv = hb['container']['environment_variables']
ok('контроль: приёмник и очередь боевой группы НЕ попадают в пробную (ни URL, ни токен)', not any(k.startswith('MESH_SINK') for k in henv) and 'SINKSECRET' not in json.dumps(hb))
ok('контроль: боевые ручки образца (STAGED, PIPELINE_VERSION) сохранены, GPU — только 4090, ресурсы образца', henv.get('STAGED') == '1' and henv.get('PIPELINE_VERSION') == 'v2'
   and hb['container']['resources']['gpu_classes'] == [T.CARD['class_id']] and hb['container']['resources']['memory'] == 24576)
ok('контроль: код воркера едет в command + env TRIAL_WORKER_Z0…ZN и распаковывается обратно в тот же файл',
   hb['container']['command'][:3] == ['python', '-u', '-c'] and T.worker_iz_env(henv) == open(os.path.join(HERE, 'worker_trellis.py'), 'rb').read())
_src = T.worker_iz_env(T.worker_command()[1]).decode()
try:                                # как на сервере: код идёт через `python -c`, `__file__` там нет (13.12: NameError через 2 с после запуска, 4 группы впустую)
    exec(compile(_src, '<string>', 'exec'), {'__name__': 'worker_kak_python_c'}); _oshibka = ''
except Exception as _e:
    _oshibka = f'{type(_e).__name__}: {_e}'
ok('воркер грузится без __file__ (как python -c на сервере)', not _oshibka, _oshibka)

def _bandl(mv):                     # бандл «как на сервере»: без `__file__`; список весов mv едет только с кодом (совет 323)
    g = {'__name__': 'worker_kak_python_c'}
    exec(compile(T.worker_iz_env(T.worker_command(mv=mv)[1]).decode(), '<string>', 'exec'), g)
    return g


_json_mv = json.load(open(os.path.join(HERE, 'mv_weights.json'), encoding='utf-8'))
_g_mv, _g_bez = _bandl(True), _bandl(False)
ok('mv под `python -c`: список весов приехал с кодом — 7 точек, repo, revision и DINOv3 как в mv_weights.json',
   len(_g_mv['MV_CKPTS']) == 7 and list(_g_mv['MV_CKPTS']) == _json_mv['ckpts'] and _g_mv['MV_REPO'] == _json_mv['repo']
   and _g_mv['MV_REV'] == _json_mv['revision'] and _g_mv['MV_DINO'] == _json_mv['dino'])
ok('контроль: без mv список не едет (путь mv на таких группах не выбирается)', _g_bez['MV_CKPTS'] == ())
_hbm = T.build_body('trial-pixal3d-mv-x', 'img', 'low', 'pixal3d', 'hf', 'n', {}, mv=True)
_gm = {'__name__': 'worker_kak_python_c'}
exec(compile(T.worker_iz_env(_hbm["container"]["environment_variables"]).decode(), '<string>', 'exec'), _gm)
ok('тело группы mv (build_body mv=True) несёт код со списком весов', len(_gm['MV_CKPTS']) == 7 and _hbm['container']['environment_variables']['PIXAL3D_MV'] == '1')
ok('TRELLIS.2: воркер едет через command (bash: pip-пин transformers с повторами → exec python3) без пересборки образа',
   body['container']['command'][:2] == ['bash', '-c'] and 'transformers==4.56' in body['container']['command'][2] and 'exec python3 -u -c' in body['container']['command'][2] and T.worker_iz_env(env) == open(os.path.join(HERE, 'worker_trellis.py'), 'rb').read())
pb = T.build_body('trial-pixal3d-x', 'ghcr.io/x/y@sha256:' + 'b' * 64, 'low', 'pixal3d', 'hf_SECRET', 'n', {'basic': {}})
ok('Pixal3D: MODEL=pixal3d, воркер через command (python3), при старте пин huggingface_hub==0.35.3, пина transformers TRELLIS.2 НЕТ (образ с 4.57.3), карта 4090, диск 80 ГиБ',
   pb['container']['environment_variables']['MODEL'] == 'pixal3d' and pb['container']['command'][-1] is not None and 'huggingface_hub==0.35.3' in json.dumps(pb['container']['command']) and T.TRELLIS_PIP_PIN not in json.dumps(pb['container']['command'])
   and pb['container']['resources']['gpu_classes'] == [T.CARD['class_id']] and pb['container']['resources']['storage_amount'] == 80 * 2 ** 30)
lb = T.build_body('trial-localmesh-x', 'ghcr.io/x/y@sha256:' + 'c' * 64, 'low', 'localmesh', 'hf_SECRET', 'n', {'basic': {}})
ok('LocalMesh: MODEL=localmesh, воркер через command (python3), без pip-пина TRELLIS.2, HF_TOKEN только в env',
   lb['container']['environment_variables']['MODEL'] == 'localmesh' and lb['container']['command'][:3] == ['python3', '-u', '-c'] and 'pip' not in json.dumps(lb['container']['command'])
   and lb['container']['environment_variables']['HF_TOKEN'] == 'hf_SECRET' and 'hf_SECRET' not in json.dumps(lb['container']['command']))
buf = io.StringIO()
real = sys.stdout
sys.stdout = buf
T.safe_print(body)
sys.stdout = real
ok('печать скрывает HF_TOKEN и пароль реестра', 'hf_SECRET' not in buf.getvalue() and 'PW' not in buf.getvalue() and '<скрыто>' in buf.getvalue())


# ——— подмены Salad ———
class FakeMG:
    def __init__(self, groups=None, create_code=200):
        self.calls, self.groups, self.create_code = [], groups or [], create_code
        self.created = []                                           # имена созданных групп: GET отвечает 200 только про них (повторная группа ≠ основная)

    def env_from_file(self):
        os.environ.setdefault('SALAD_API_KEY', 'k')
        os.environ.setdefault('HF_TOKEN', 'hf_x')

    def ghcr_auth(self):
        return {'basic': {'username': 'u', 'password': 'p'}}

    def api(self, path, method='GET', body=None):
        self.calls.append((method, path))
        if path == '' and method == 'GET':
            return 200, {'items': self.groups}
        if method == 'GET' and path.startswith('/trial-'):
            return (404, {}) if path[1:] not in self.created else (200, {'networking': {'dns': 'trial.example'}})
        if method == 'POST' and path == '':
            if self.create_code < 300:                              # отвергнутое создание группу не создаёт (иначе драйвер увидит «сироту» и погасит)
                self.created.append((body or {}).get('name'))
            return self.create_code, {}
        return 200, {}


class FakeBR:
    def __init__(self, running_after=1, pull=None):
        self.stops, self.n, self.chitali = [], 0, set()
        self.running_after = running_after
        self.pull = pull                                              # n → доля скачанного образа (None — сразу running); экземпляр i1 в состоянии downloading

    def group_state(self, name):
        pervoe = name not in self.chitali                              # до /start группа stopped, после — настоящий Salad её так не отдаёт
        self.chitali.add(name)
        return 200, ('stopped' if pervoe or self.n == 0 else 'deploying'), {}

    def instances(self, name):
        self.n += 1
        if self.pull is not None and self.n < self.running_after:
            return 200, [{'id': 'i1', 'state': 'downloading', 'pulling_progress': self.pull(self.n)}]
        return 200, ([{'state': 'running'}] if self.n >= self.running_after else [])

    def stop_and_verify(self, name, timeout_s=300):
        self.stops.append(name)
        return True


class FakeGW:
    """Шлюз ноды: прогрет сразу; задания — по сценарию `fail_jobs` (сколько первых упадут)."""
    script = {'warm': True, 'fail_jobs': 0, 'health_error': None, 'raise_on': None, 'phase': None, 'no_health': False, 'hf_gb': None, 'disk_free': 50.0, 'fatal_jobs': False, 'broken': None, 'job_hangs': False}

    n_inst = 0

    def __init__(self, base, key):
        self.jobs, self.k = {}, 0
        FakeGW.n_inst += 1
        self.idx = FakeGW.n_inst

    def call(self, method, path, body=None, timeout=60, raw=False):
        s = FakeGW.script
        if s['raise_on'] and path.startswith(s['raise_on']):
            raise RuntimeError('сбой посреди замера')
        if path == '/health':
            if s['no_health']:
                return 503, {}
            return 200, {'ok': s['broken'] is None, 'broken': s['broken'], 'warm': s['warm'], 'phase': s['phase'] or ('ready' if s['warm'] else 'loading'), 'error': s['health_error'], 'timings': {'weights_s': 5},
                         'progress': {'hf_gb': s['hf_gb']} if s['hf_gb'] is not None else None, 'child': {'alive': True}, 'cgroup_gb': {'current': 1.0, 'max': 24.0}, 'disk_gb': {'hf': {'free': s['disk_free'], 'total': 60.0}}}
        if path == '/info':
            return 200, {'gpu': {'name': 'RTX 4090'}}
        if path == '/generate':
            self.k += 1
            if self.k <= s.get('post_timeouts', 0):                    # клиент не дождался ответа (-1); воркер мог при этом принять задание
                if s.get('accepted_on_timeout'):
                    self.jobs[body['job_id']] = 'done'
                return s.get('post_code', -1), {}
            self.jobs[body['job_id']] = 'failed' if (self.k <= s['fail_jobs'] and (not s.get('only_group') or self.idx == s['only_group'])) else 'done'
            return 202, {'status': 'queued'}
        if path.startswith('/job/'):
            st = self.jobs.get(path[5:])
            if st is None:
                return 404, {}
            if s['job_hangs']:
                return 200, {'status': 'running'}
            if st == 'failed' and s['fatal_jobs']:
                return 200, {'status': 'failed', 'error': 'RuntimeError: CUDA driver error: device not ready', 'trace': 't', 'diag': {'kind': 'fatal', 'fatal': True}}
            return 200, ({'status': 'done', 'metrics': {'peak_vram_gb': 19.0, 'glb': {'triangles': 10}}} if st == 'done'
                         else {'status': 'failed', 'error': s.get('fail_error', 'OOM'), 'trace': 't', 'diag': {'kind': 'oom', 'fatal': False}})
        if path.startswith('/glb/'):
            return 200, b'GLBDATA'
        return 404, {}


_REAL_PROF = T.KD.resource_profile      # сценарии драйвера идут на карте 4090 (снимок цен в rules/salad-groups.json); ресурсы и тариф — по-прежнему из профиля
_bez_poroga = lambda p: {k: v for k, v in p.items() if k != 'min_vram_gb'}        # сценарии идут на подставной 4090 (24 ГБ); порог видеопамяти покраски (Z116) проверяет отдельный блок на настоящем профиле
T.KD.resource_profile = lambda wt, path=None: _bez_poroga({**_REAL_PROF(wt, path), 'card': T.CARD['class_name']})


def args(tmp, **kw):
    d = dict(donor='mesh-q-low-1', set=None, fail_streak=2, model='trellis2', image='ghcr.io/x/y:t', inputs=tmp, skus=['a:1'], plan='1024:1', seed=42, decimation=500000, texture=2048, tier='low',
             cap=3.0, max_min=90, ready_min=40, health_min=20, stall_min=10, disk_min_gb=3.0, job_timeout=15, suffix='t1', out=os.path.join(tmp, 'out'), apply=True, stop_only=False)
    d.update(kw)
    return types.SimpleNamespace(**d)


def make_inputs(tmp, skus=('a:1',)):
    inp = {}
    for s in skus:
        png = T.CORIGIN.placeholder_png(T.CORIGIN.example())
        open(os.path.join(tmp, s.replace(':', '_') + '.rgba.png'), 'wb').write(png)
        inp[s] = {'input_png_sha256': __import__('hashlib').sha256(png).hexdigest(), 'origin': T.CORIGIN.example(), 'role': 'диван'}
    json.dump(inp, open(os.path.join(tmp, 'inputs.json'), 'w'))


def go(tmp, mg=None, br=None, hf=200, script=None, gw=None, run_kw=None, **kw):
    FakeGW.script = {'warm': True, 'fail_jobs': 0, 'health_error': None, 'raise_on': None, 'phase': None, 'no_health': False, 'hf_gb': None, 'disk_free': 50.0,
                     'fatal_jobs': False, 'broken': None, 'job_hangs': False, **(script or {})}
    clock = [0.0]

    def sleep(s):
        clock[0] += s
    mg, br = mg or FakeMG(), br or FakeBR()
    try:
        rc = T.run(args(tmp, **kw), mg, br, gw_factory=gw or FakeGW, sleep=sleep, clock=lambda: clock[0], hf_head=lambda p, t: hf, **({'image_gib': 22.46} | (run_kw or {})))
    except RuntimeError as e:
        rc = f'exc:{e}'
    summ = None
    sp = os.path.join(tmp, 'out', f'summary-trial-trellis2-{kw.get("suffix", "t1")}.json')      # сводка именно этого прогона
    if os.path.exists(sp):
        summ = json.load(open(sp))
    return rc, mg, br, summ


print('[3] драйвер: закрытые веса, чужие группы, повтор')
d = tempfile.mkdtemp(prefix='tt-')
make_inputs(d)
rc, mg, br, _ = go(d, apply=False)
ok('без --apply — ничего не создаёт и не запускает', rc == 0 and not [c for c in mg.calls if c[0] in ('POST', 'PATCH')] and br.stops == [])
rc, mg, br, _ = go(d, hf=403)
ok('DINOv3 отдаёт 403 → группа НЕ создаётся, остановка не нужна, код 3', rc == 3 and ('POST', '') not in mg.calls and br.stops == [])
rc, mg, br, _ = go(d, mg=FakeMG(groups=[{'name': 'other-live', 'current_state': {'status': 'running'}}]))
ok('чужая живая группа → отказ, группа не создаётся', rc == 2 and ('POST', '') not in mg.calls)
rc, mg, br, _ = go(d, mg=FakeMG(groups=[{'name': 'mesh-q-low-1', 'current_state': {'status': 'running'}}]))
ok('боевая mesh-группа живая — не помеха (её не трогаем)', rc == 0 and all('mesh-q-low-1' not in c[1] for c in mg.calls))
print('[drv] ворота драйвера ноды (mv): негодную пересаживаем до заданий')


class NodeBR(FakeBR):
    """Одна машина running; после пересадки — следующая (machine_id m1, m2, …)."""
    n_realloc = 0

    def instances(self, name):
        return 200, [{'id': 'i1', 'machine_id': f'm{self.n_realloc + 1}', 'state': 'running'}]


def drv_run(drivers, **gate_kw):
    br, log, moved = NodeBR(), [], []

    class DrvGW(FakeGW):
        def call(self, method, path, body=None, timeout=60, raw=False):
            log.append((path, br.n_realloc))
            if path == '/info':
                return 200, {'gpu': {'name': 'RTX 5090', 'driver': drivers[min(br.n_realloc, len(drivers) - 1)]}}
            return super().call(method, path, body, timeout, raw)

    def realloc(group, iid, why):
        moved.append(iid)
        br.n_realloc += 1
        return True

    gate = lambda group, bad: T.KD.DriverGate(group, bad, take_slot=lambda: 1, realloc=realloc, **gate_kw)
    old = (T.BAD_DRIVERS_KEY, T.KD.resource_profile)
    T.BAD_DRIVERS_KEY = 'bad_drivers_mv'
    T.KD.resource_profile = lambda wt, path=None: {**old[1](wt, path), 'bad_drivers_mv': ['621.14']}
    try:
        d = tempfile.mkdtemp(prefix='tt-drv-')
        make_inputs(d)
        rc, mg, br, summ = go(d, br=br, gw=DrvGW, run_kw={'driver_gate': gate})
    finally:
        T.BAD_DRIVERS_KEY, T.KD.resource_profile = old
    return rc, br, summ, log, moved


rc, br, summ, log, moved = drv_run(['621.14', '621.47'])
ok('негодный драйвер → одна пересадка, задание только на новой ноде', rc == 0 and moved == ['i1'] and [n for p, n in log if p == '/generate'] == [1], f'{rc} {moved} {log[:6]}')
ok('в сводке — id машин и драйверы обеих нод', [(n['machine_id'], n['driver']) for n in summ['nodes']] == [('m1', '621.14'), ('m2', '621.47')] and summ['driver_culls'] == 1, str(summ.get('nodes')))
rc, br, summ, log, moved = drv_run(['621.14'], max_culls=2)
ok('все ноды негодные → стоп bad_driver, заданий не было, группа погашена',
   summ['stopped_by'] == 'bad_driver' and len(moved) == 2 and not [p for p, _ in log if p == '/generate'] and br.stops, f'{summ["stopped_by"]} {moved} {br.stops}')
rc, br, summ, log, moved = drv_run(['621.47'])
ok('годный драйвер — пересадок нет', rc == 0 and moved == [] and summ['nodes'][0]['driver'] == '621.47')
_g = T.KD.DriverGate('g', ['621.14'], take_slot=lambda: 0, realloc=lambda *a: True, say_fn=lambda *a: None)
ok('бюджет пересадок исчерпан → стоп, не шлём на негодную', _g.check(0, [{'id': 'i1', 'state': 'running'}], {'gpu': {'driver': '621.14'}}) == 'stop' and not _g.passed)
print('[chern] чёрный список машин Salad (rules/salad-mashiny.json, директор 21.12 ❓8): машину из списка пересаживаем в любом состоянии, с пределом')
_sp, _mx = T.KD.salad_chernyj()
ok('в файле правил — cf135367… с датой 21.12.2026 и причиной; предел пересадок ≥ 1',
   '21.12.2026' in _sp.get('cf135367-d641-245a-890d-240eb317f11b', '') and 'Start Failure' in _sp['cf135367-d641-245a-890d-240eb317f11b'] and _mx >= 1, f'{_sp} {_mx}')
ok('номера машины в коде драйвера нет — только в файле правил',
   'cf135367' not in open(T.KD.__file__, encoding='utf-8').read() and 'cf135367' not in open(T.__file__, encoding='utf-8').read())


def chern_gate(moved, said=None, slot=1, **kw):
    def realloc(group, iid, why):
        moved.append((iid, why))
        return True
    return T.KD.ChernyjGate('g', spisok={'mbad': '21.12.2026 — проба'}, take_slot=lambda: slot, realloc=realloc,
                            say_fn=(said.append if said is not None else (lambda *a: None)), **({'max_culls': 3} | kw))


_moved, _said = [], []
_g = chern_gate(_moved, _said)
_left = _g.step(0, [{'id': 'i1', 'machine_id': 'MBAD', 'state': 'creating'}, {'id': 'i2', 'machine_id': 'mgood', 'state': 'downloading'}])
ok('машина из списка (ещё до running) → пересадка; другая — нет и остаётся в списке экземпляров',
   _moved == [('i1', 'машина в чёрном списке')] and [i['id'] for i in _left] == ['i2'] and _g.culls == 1 and not _g.give_up, f'{_moved} {_left}')
ok('строка в лог «машина в чёрном списке — пересадка»', any('машина в чёрном списке — пересадка' in s for s in _said), str(_said))
_moved = []
_g = chern_gate(_moved, max_culls=2)
for _k in range(4):
    _g.step(_k * 200.0, [{'id': f'i{_k}', 'machine_id': 'mbad', 'state': 'creating'}])
ok('предел соблюдён: 2 пересадки из 4 выдач, дальше — give_up (гасить)', len(_moved) == 2 and _g.culls == 2 and 'чёрного списка' in _g.give_up, f'{_moved} {_g.give_up}')
_moved = []
_g = chern_gate(_moved, slot=0)
_left = _g.step(0, [{'id': 'i1', 'machine_id': 'mbad', 'state': 'creating'}])
ok('общий бюджет пересадок исчерпан → не пересаживаем, ждём (не гасим)', _moved == [] and len(_left) == 1 and not _g.give_up)


class ChernBR(FakeBR):
    """Salad выдаёт машину mbad (срывается на старте), после пересадки — m2 running; `vsegda` — Salad всё время даёт mbad."""
    def __init__(self, vsegda=False):
        super().__init__()
        self.moved, self.vsegda = [], vsegda

    def instances(self, name):
        self.n += 1
        if self.vsegda or not self.moved:
            return 200, [{'id': f'i{len(self.moved) + 1}', 'machine_id': 'mbad', 'state': 'creating'}]
        return 200, [{'id': 'i9', 'machine_id': 'm2', 'state': 'running'}]


def chern_run(vsegda=False):
    br = ChernBR(vsegda)
    gate = lambda group, say_fn=None: T.KD.ChernyjGate(group, spisok={'mbad': 'проба'}, max_culls=2, take_slot=lambda: 1,
                                                       realloc=lambda g, iid, why: br.moved.append(iid) or True, say_fn=say_fn or (lambda *a: None))
    d = tempfile.mkdtemp(prefix='tt-chern-')
    make_inputs(d)
    return go(d, br=br, run_kw={'chernyj_gate': gate})


rc, mg, br, summ = chern_run()
ok('драйвер: машина из чёрного списка пересажена, задания — на новой; в сводке chernyj_culls',
   rc == 0 and br.moved == ['i1'] and summ.get('chernyj_culls') == 1 and summ['stopped_by'] != 'chernyj_spisok' and br.stops, f'{rc} {br.moved} {summ and summ.get("stopped_by")}')
rc, mg, br, summ = chern_run(vsegda=True)
ok('драйвер: Salad снова и снова даёт машину из списка → 2 пересадки, стоп chernyj_spisok, группа погашена',
   summ['stopped_by'] == 'chernyj_spisok' and len(br.moved) == 2 and br.stops, f'{summ.get("stopped_by")} {br.moved} {br.stops}')

print('[oom-нода] нехватка памяти на свободной карте → пересадка и один повтор задания (совет 326)')
_E = 'OutOfMemoryError: CUDA out of memory. Tried to allocate 24.00 MiB. GPU 0 has a total capacity of 31.82 GiB of which 26.47 GiB is free.'
ok('симптом: свободно в разы больше запрошенного — да; честная нехватка и прочие ошибки — нет',
   T.KD.oom_na_svobodnoj(_E) and T.KD.oom_na_svobodnoj(_E.replace('24.00 MiB', '1024.00 MiB'))
   and not T.KD.oom_na_svobodnoj(_E.replace('24.00 MiB', '8.00 GiB').replace('26.47 GiB', '1.10 GiB'))
   and not T.KD.oom_na_svobodnoj('RuntimeError: shape') and not T.KD.oom_na_svobodnoj(None))


def oom_run(bad_nodes, slot=1):
    br, log, moved = NodeBR(), [], []

    class OomGW(FakeGW):
        def call(self, method, path, body=None, timeout=60, raw=False):
            log.append((path, br.n_realloc))
            code, r = super().call(method, path, body, timeout, raw)
            if path.startswith('/job/') and br.n_realloc < bad_nodes and isinstance(r, dict):
                r = {**r, 'status': 'failed', 'error': _E}
            return code, r

    def realloc(group, iid, why):
        moved.append(why)
        br.n_realloc += 1
        return True

    d = tempfile.mkdtemp(prefix='tt-oom-')
    make_inputs(d)
    gate = lambda group, say_fn: T.KD.BadNodeGate(group, take_slot=lambda: slot, realloc=realloc, say_fn=say_fn)
    rc, mg, br, summ = go(d, br=br, gw=OomGW, run_kw={'oom_gate': gate})
    return rc, br, summ, log, moved


rc, br, summ, log, moved = oom_run(1)
ok('одна плохая нода → пересадка, то же задание повторено на новой и готово', moved == ['bad_node_oom'] and summ['oom_culls'] == 1 and summ['failed'] == 0
   and all(j['status'] == 'done' for j in summ['jobs']) and summ['bad_node_oom'][0]['error'] == _E and [n for p, n in log if p == '/generate'][:2] == [0, 1],
   f'{moved} {summ.get("failed")} {summ.get("stopped_by")} {[j["status"] for j in summ["jobs"]]}')
rc, br, summ, log, moved = oom_run(9)
ok('повтор тоже упал по памяти на свободной карте → стоп, не жжём деньги', summ['stopped_by'] == 'bad_node_oom' and len(moved) == 1 and br.stops
   and len([p for p, _ in log if p == '/generate']) == 2, f'{summ.get("stopped_by")} {moved} {log[-4:]}')
rc, br, summ, log, moved = oom_run(9, slot=0)
ok('бюджет пересадок исчерпан → стоп с первым же случаем', summ['stopped_by'] == 'bad_node_oom' and moved == [] and br.stops)

ok('профиль пути называет негодный драйвер, mv_driver включает проверку',
   '621.14' in _REAL_PROF('mesh_pixal3d')['bad_drivers_mv'] and "TT.BAD_DRIVERS_KEY = 'bad_drivers_mv'" in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mv_driver.py'), encoding='utf-8').read())

# --- рецепт образа (T-20261212-14): отказ проверки образа → до группы; тег → отказ в main; main передаёт KD.check_image
rc, mg, br, _ = go(d, run_kw={'image_check': lambda image, auth: (False, 'рецепт образа: нет метки', 6.0)}, suffix='r1')
ok('проверка образа отказала → группа НЕ создаётся, код 3', rc == 3 and ('POST', '') not in mg.calls and br.stops == [])
rc, mg, br, _ = go(d, run_kw={'image_check': lambda image, auth: (True, 'ok', 6.0)}, suffix='r2')
ok('проверка образа прошла → замер идёт как обычно', rc == 0 and ('POST', '') in mg.calls)
_saved = (sys.argv, T.run_auto, sys.modules.get('bench_run'), sys.modules.get('migrate_groups'))
_passed = {}
T.run_auto = lambda a, MG, BR, **kw: _passed.update(kw) or 0
sys.modules['bench_run'], sys.modules['migrate_groups'] = types.ModuleType('bench_run'), types.ModuleType('migrate_groups')
try:
    sys.argv = ['trellis_trial.py', '--image', 'ghcr.io/o/n:pixal3d-bw']
    try:
        T.main()
        _why = ''
    except SystemExit as e:
        _why = str(e.code)
    ok('образ по тегу — отказ до любого запроса к Salad', 'только по digest' in _why and not _passed, _why)
    sys.argv = ['trellis_trial.py', '--image', 'ghcr.io/o/n@sha256:' + 'a' * 64]
    ok('по digest — дальше, с проверкой образа KD.check_image', T.main() == 0 and _passed.get('image_check') is T.KD.check_image)
finally:
    sys.argv, T.run_auto = _saved[:2]
    for _name, _mod in zip(('bench_run', 'migrate_groups'), _saved[2:]):
        if _mod is None:
            sys.modules.pop(_name, None)
        else:
            sys.modules[_name] = _mod

print('[3б] метка происхождения входа (T-175/9): без актуальной метки — отказ ДО группы и денег')
import copy  # noqa: E402
_good = T.CORIGIN.example()
try:
    T.build_jobs(['a:1'], T.parse_plan('1024:1'), {'a:1': {'input_png_sha256': 'x'}}, 42)
    ok('build_jobs: вход без метки — отказ', False)
except ValueError as e:
    ok('build_jobs: вход без метки — отказ с причиной', 'метки происхождения' in str(e) and 'make_inputs.py' in str(e), str(e)[:120])
try:
    T.build_jobs(['a:1'], T.parse_plan('1024:1'), {'a:1': {'input_png_sha256': 'x', 'origin': dict(_good, chain_version='c0')}}, 42)
    ok('build_jobs: старая версия цепочки — отказ', False)
except ValueError as e:
    ok('build_jobs: старая версия цепочки — отказ с причиной', 'версия цепочки' in str(e), str(e)[:120])
ok('build_jobs: актуальная метка — задания есть', len(T.build_jobs(['a:1'], T.parse_plan('1024:1'), {'a:1': {'input_png_sha256': 'x', 'origin': _good}}, 42)) == 1)
_dg = 'ghcr.io/o/n@sha256:' + 'a' * 64
for _sf in ('k6', 'comfy-d3d'):   # «образ только по digest»: digest с переводом строки в конце — отказ, как тег
    ok(f'{_sf}: digest — можно, digest+перевод строки — отказ',
       T.d3d_flags_error([{'align': 'fit'}], {'PIXTEX_SHAPE_FROM': _sf}, _dg) is None
       and 'digest' in (T.d3d_flags_error([{'align': 'fit'}], {'PIXTEX_SHAPE_FROM': _sf}, _dg + '\n') or ''))
for what, mut in (('нет origin (как у старых входов)', lambda e: e.pop('origin')), ('старая версия цепочки', lambda e: e['origin'].update(chain_version='c0')),
                  ('чужой способ', lambda e: e['origin'].update(method='cutout_sync')), ('чужие веса маски', lambda e: e['origin']['mask'].update(revision='0' * 40))):
    d = tempfile.mkdtemp(prefix='tt-')
    make_inputs(d)
    jp = os.path.join(d, 'inputs.json')
    inp = json.load(open(jp))
    mut(inp['a:1'])
    json.dump(inp, open(jp, 'w'))
    rc, mg, br, _ = go(d, apply=True)
    ok(f'сухой запуск с --apply: {what} → отказ 2, группа НЕ создаётся, деньги не тратятся', rc == 2 and ('POST', '') not in mg.calls and br.stops == [])
d = tempfile.mkdtemp(prefix='tt-')
make_inputs(d)
open(os.path.join(d, 'a_1.rgba.png'), 'wb').write(T.CORIGIN.placeholder_png(dict(_good, chain_version='c0')))
rc, mg, br, _ = go(d, apply=True)
ok('метка внутри PNG устарела (в inputs.json — актуальна) → отказ, группы нет', rc == 2 and ('POST', '') not in mg.calls)
# проверка не молчит: код ≠ 0 И строка с причиной (урок дня 27.11) — и когда метки нет, и когда проверить нечем (файла вырезки нет)


def _drop_origin(d):
    jp = os.path.join(d, 'inputs.json')
    inp = json.load(open(jp))
    inp['a:1'].pop('origin')
    json.dump(inp, open(jp, 'w'))


for what, prep in (('метки нет в inputs.json', _drop_origin), ('файла вырезки нет рядом', lambda d: os.remove(os.path.join(d, 'a_1.rgba.png')))):
    d = tempfile.mkdtemp(prefix='tt-')
    make_inputs(d)
    prep(d)
    _buf = io.StringIO()
    with __import__('contextlib').redirect_stdout(_buf):
        rc, mg, br, _ = go(d, apply=True)
    ok(f'{what}: код 2, в выводе «ОТКАЗ» с причиной и указанием make_inputs.py, группы нет',
       rc == 2 and 'ОТКАЗ' in _buf.getvalue() and 'make_inputs.py' in _buf.getvalue() and ('POST', '') not in mg.calls, _buf.getvalue()[-200:])
d = tempfile.mkdtemp(prefix='tt-')
make_inputs(d)
open(os.path.join(d, 'a_1.rgba.png'), 'ab').write(b'\0')
rc, mg, br, _ = go(d, apply=True)
ok('файл вырезки подменён после записи (sha не сходится) → отказ, группы нет', rc == 2 and ('POST', '') not in mg.calls)

print('[4] драйвер: нормальный ход и предохранители (стоп с проверкой — всегда)')
d = tempfile.mkdtemp(prefix='tt-')
make_inputs(d, ('a:1', 'b:2'))
rc, mg, br, s = go(d, skus=['a:1', 'b:2'], plan='1024:1,1536:1')
ok('успех: 4 задания, GLB скачаны, stopped_by=done, стоп подтверждён один раз', rc == 0 and s and len(s['jobs']) == 4 and s['stopped_by'] == 'done'
   and s['stop_verified'] and br.stops == ['trial-trellis2-t1'])
ok('GLB лежат файлами, метрики и тайминги в сводке', all(os.path.exists(j['glb_path']) and j['glb_bytes'] == 7 for j in s['jobs']) and s['timings'] == {'weights_s': 5} and s['info']['gpu']['name'] == 'RTX 4090')
ok('деньги посчитаны и не больше потолка', 0 < s['cost_usd_est'] < 3.0 and s['to_first_running_s'] is not None)
d = tempfile.mkdtemp(prefix='tt-')
make_inputs(d)
rc, mg, br, s = go(d, cap=0.001)
ok('потолок денег → stopped_by=money, стоп подтверждён', rc == 1 and s['stopped_by'] == 'money' and br.stops == ['trial-trellis2-t1'])
rc, mg, br, s = go(d, suffix='t2', script={'warm': False, 'health_error': 'OSError: 403 gated'})
ok('прогрев упал (например, закрытые веса) → гашу сразу, причина в сводке', s['stopped_by'] == 'warm_failed' and br.stops == ['trial-trellis2-t2'])
rc, mg, br, s = go(d, suffix='t3', script={'warm': False}, ready_min=1)
ok('нода не прогрелась за ready_min → гашу', s['stopped_by'] == 'not_ready' and br.stops == ['trial-trellis2-t3'])
rc, mg, br, s = go(d, suffix='t7', script={'no_health': True}, health_min=2)
ok('воркер не ответил на /health ни разу за health_min → гашу (мёртвый процесс не жжёт деньги до 75 мин)', s['stopped_by'] == 'no_health' and br.stops == ['trial-trellis2-t7'])
rc, mg, br, s = go(d, suffix='t8', script={'warm': False, 'phase': 'weights', 'hf_gb': 3.5}, stall_min=1, ready_min=30)
ok('докачка весов не растёт stall_min → гашу (причина — download_stalled)', s['stopped_by'] == 'download_stalled' and br.stops == ['trial-trellis2-t8'])
rc, mg, br, s = go(d, suffix='t10', script={'warm': False, 'phase': 'weights', 'hf_gb': 20.0, 'disk_free': 1.0})
ok('на диске контейнера < 3 ГиБ → гашу (disk_low), минимум свободного места в сводке', s['stopped_by'] == 'disk_low' and s['disk_free_gb_min'] == 1.0 and br.stops == ['trial-trellis2-t10'])
rc, mg, br, s = go(d, suffix='t9', script={'warm': False, 'phase': 'child_dead', 'health_error': 'дочерний процесс завершился, код -9'})
ok('ребёнок убит (−9) → гашу сразу, причина в сводке', s['stopped_by'] == 'warm_failed' and br.stops == ['trial-trellis2-t9'] and '-9' in str(s['health']['error']))
d2 = tempfile.mkdtemp(prefix='tt-')
make_inputs(d2, ('a:1', 'b:2', 'c:3'))
rc, mg, br, s = go(d2, skus=['a:1', 'b:2', 'c:3'], plan='1024:1', script={'fail_jobs': 5})
ok('два упавших задания подряд → гашу, счётчик отказов в сводке', s['stopped_by'] == 'failures' and s['failed'] == 2 and br.stops == ['trial-trellis2-t1'])
rc, mg, br, s = go(d2, suffix='t11', skus=['a:1', 'b:2', 'c:3'], script={'fail_jobs': 5, 'fatal_jobs': True})
ok('фатальная ошибка CUDA в задании (diag.fatal) → гашу сразу после ПЕРВОГО, не ждём серию отказов; стоп подтверждён', s['stopped_by'] == 'worker_broken' and s['failed'] == 1
   and len(s['jobs']) == 1 and 'device not ready' in str(s['broken']) and br.stops == ['trial-trellis2-t11'])
rc, mg, br, s = go(d2, suffix='t12', skus=['a:1', 'b:2', 'c:3'], script={'fail_jobs': 5})
ok('обычная нехватка памяти (diag.fatal=false) — прежнее правило: гасит только серия отказов', s['stopped_by'] == 'failures' and s['failed'] == 2 and 'broken' not in s)
rc, mg, br, s = go(d, suffix='t13', script={'job_hangs': True, 'broken': 'RuntimeError: !handles_.at(i) INTERNAL ASSERT'}, job_timeout=60)
ok('/health «сломан» во время задания → гашу сразу (до таймаута задания), причина и задание в сводке', s['stopped_by'] == 'worker_broken' and 'INTERNAL ASSERT' in str(s['broken'])
   and s['failed'] == 1 and s['jobs'][0]['status'] == 'failed' and br.stops == ['trial-trellis2-t13'])
rc, mg, br, s = go(d, suffix='t14', script={'job_hangs': True, 'hf_gb': 80.7}, cap=0.05, job_timeout=600)
ok('потолок денег посреди задания → в сводке снимок: /health (фаза, ГБ весов) и последний ответ /job, секунды задания (19.11: r2/r3 молчали без следа)',
   s['stopped_by'] == 'money' and s.get('unfinished', {}).get('job_id') and s['unfinished']['seconds'] > 0
   and s['unfinished']['health']['phase'] == 'ready' and s['unfinished']['warmup']['progress'] == {'hf_gb': 80.7}
   and s['unfinished']['job'] == {'status': 'running'} and br.stops == ['trial-trellis2-t14'])
rc, mg, br, s = go(d, suffix='t15', script={'job_hangs': True}, job_timeout=1, fail_streak=5)
ok('таймаут задания → последний ответ /job сохранён в самом задании (last_job), стоп подтверждён',
   s['jobs'] and s['jobs'][0]['status'] == 'failed' and s['jobs'][0]['last_job'] == {'status': 'running'} and 'unfinished' not in s and br.stops == ['trial-trellis2-t15'])
rc, mg, br, s = go(d, suffix='t16')
ok('нормальный ход — снимка нет (задание закончено), стоп один раз', s['stopped_by'] == 'done' and 'unfinished' not in s and br.stops == ['trial-trellis2-t16'])
ok('slim_job: длинные строки и тяжёлые поля не раздувают сводку', len(json.dumps(T.slim_job({'status': 'running', 'trace': 'x' * 5000, 'm': {'views': 'y' * 9000}, 'n': 3}))) < 700
   and T.slim_job('мусор') == {'raw': 'мусор'})
rc, mg, br, s = go(d, suffix='t4', script={'raise_on': '/generate'})
ok('исключение посреди замера → стоп с проверкой всё равно сделан', isinstance(rc, str) and rc.startswith('exc:') and br.stops == ['trial-trellis2-t4'])
d3 = tempfile.mkdtemp(prefix='tt-')
make_inputs(d3, ('a:1', 'b:2'))
rc, mg, br, s = go(d3, suffix='p1', skus=['a:1', 'b:2'], plan='1024:1', script={'post_timeouts': 1})
ok('POST без ответа (-1), воркер задание НЕ видит → не отказ: один повтор в конец очереди, оба готовы, failed=0, stopped_by=done',
   rc == 0 and s['failed'] == 0 and s['stopped_by'] == 'done' and len(s['jobs']) == 2 and [j['status'] for j in s['jobs']] == ['done', 'done']
   and s['jobs'][-1].get('retried') is True and s['jobs'][-1]['job_id'].startswith('a') and s['post_timeouts'][0]['worker_saw_job'] is False)
rc, mg, br, s = go(d3, suffix='p2', skus=['a:1', 'b:2'], plan='1024:1', script={'post_timeouts': 1, 'accepted_on_timeout': True})
ok('POST без ответа, но воркер задание принял (/job 200) → без повтора, продолжаем то же задание, failed=0',
   rc == 0 and s['failed'] == 0 and len(s['jobs']) == 2 and not any(j.get('retried') for j in s['jobs']) and s['post_timeouts'][0]['worker_saw_job'] is True)
rc, mg, br, s = go(d3, suffix='p3', skus=['a:1'], plan='1024:1', script={'post_timeouts': 9})
ok('повтор тоже без ответа → тогда failed с причиной «POST -1» (повтор один, не бесконечный), стоп с проверкой',
   s['failed'] == 1 and 'POST -1' in str(s['jobs'][0]['error']) and s['jobs'][0].get('retried') is True and len(s['post_timeouts']) == 2 and br.stops == ['trial-trellis2-p3'])
rc, mg, br, s = go(d3, suffix='p4', skus=['a:1', 'b:2'], plan='1024:1', script={'post_timeouts': 1, 'post_code': 503})
ok('POST → 503 (шлюз ещё не принял ноду, T-20261123-04/1): пауза → /health → повтор POST внутри post_job, оба готовы, failed=0, retries_post=1 в итоге, без повтора в конец очереди',
   s['failed'] == 0 and len(s['jobs']) == 2 and not any(j.get('retried') for j in s['jobs']) and s.get('retries_post') == 1 and s['post_timeouts'][0]['worker_saw_job'] is True)
rc, mg, br, s = go(d3, suffix='p5', skus=['a:1'], plan='1024:1', script={'post_timeouts': 99, 'post_code': 503})
ok('503 на всех повторах при живом /health → failed этого задания с причиной «gateway_503», один повтор в конец очереди, retries_post в итоге, стоп с проверкой',
   s['failed'] == 1 and 'gateway_503 503' in str(s['jobs'][0]['error']) and s['jobs'][0].get('retried') is True and len(s['post_timeouts']) == 2
   and s.get('retries_post') == 2 * len(T.KD.gateway_post_rules()["gateway_wait"]["pauses_s"]) and br.stops == ['trial-trellis2-p5'])
# T-178/2 (22.11): сторож докачки образа до running — общий, из kit_driver; медленная докачка → пересадка экземпляра, не ждать 60 мин
_rl, _sl = [], []
brs = FakeBR(running_after=10 ** 6, pull=lambda n: 0.01 + n * 10 / 60.0 * 0.001)                # 1 % → ≈2 % за 15 мин (≈0,1 %/мин), как 22.11
def _mkg(max_culls=3):
    def _f(name):
        return T.KD.PullGuard(name, max_culls=max_culls, take_slot=lambda: (_sl.append(1) or 1), realloc=lambda g, i, w: (_rl.append((g, i)) or setattr(brs, 'running_after', brs.n + 2) or True), say_fn=lambda *a: None)
    return _f
rc, mg, br, s = go(d3, suffix='g1', skus=['a:1'], plan='1024:1', br=brs, run_kw={'pull_guard': _mkg()})
ok('образ качается ≈0,1 %/мин → экземпляр пересажен (без новой группы), после пересадки нода пошла, задание готово, стоп с проверкой',
   _rl == [('trial-trellis2-g1', 'i1')] and s['stopped_by'] == 'done' and s['pull_culls'] == 1 and s['failed'] == 0 and br.stops == ['trial-trellis2-g1'])
brs = FakeBR(running_after=10 ** 6, pull=lambda n: 0.01 + n * 10 / 60.0 * 0.001)
_rl.clear()
def _mkg2(name):
    return T.KD.PullGuard(name, max_culls=1, take_slot=lambda: 1, realloc=lambda g, i, w: (_rl.append(i) or True), say_fn=lambda *a: None)
rc, mg, br, s = go(d3, suffix='g2', skus=['a:1'], plan='1024:1', br=brs, run_kw={'pull_guard': _mkg2})
ok('и после пересадки всё медленно (образ или сеть) → pull_slow: гашу, $0, стоп подтверждён, пересадка одна', s['stopped_by'] == 'pull_slow' and len(_rl) == 1 and s['cost_usd_est'] == 0.0 and br.stops == ['trial-trellis2-g2'])
brs = FakeBR(running_after=60, pull=lambda n: 0.01 + n * 10 / 60.0 * 0.001)
_rl.clear()
rc, mg, br, s = go(d3, suffix='g3', skus=['a:1'], plan='1024:1', br=brs, pull_guard=False, run_kw={'pull_guard': _mkg2})
ok('--no-pull-guard выключает сторож: медленная докачка никого не пересаживает, пока нода сама не поднялась', _rl == [] and s['stopped_by'] == 'done' and 'pull_culls' not in s)
# T-178/4 (22.11): seed — ключ СТУПЕНИ лесенки (правило «брак → до 2 новых seed»: seed на задание, не на запуск); одна группа — разные seed
_lp = os.path.join(d3, 'lad-seed.json')
open(_lp, 'w').write(json.dumps([{'name': 'A', 'input': 'hd', 'res': 1024}, {'name': 'S7', 'input': 'hd', 'res': 1024, 'seed': 7}]))
_lad = T.parse_ladder(_lp)
_jj = T.expand_ladder_jobs(T.build_jobs(['a:1'], T.parse_plan('1024:1'), {'a:1': {'input_png_sha256': 'x', 'origin': T.CORIGIN.example()}}, 42), _lad)
ok('лесенка: seed ступени доходит до задания и до payload воркера (7), у ступени без seed — запуск (42)',
   [(j['job_id'], j['seed'], (j.get('worker_params') or {}).get('seed')) for j in _jj] == [('a_1-A', 42, None), ('a_1-S7', 7, 7)])
for _bad in (-1, 2 ** 31, 1.5, '7', True):
    open(_lp, 'w').write(json.dumps([{'name': 'X', 'input': 'hd', 'res': 1024, 'seed': _bad}]))
    try:
        T.parse_ladder(_lp)
        ok(f'seed {_bad!r} отклонён до группы', False)
    except ValueError:
        ok(f'seed {_bad!r} отклонён до группы', True)
ok('драйвер зовёт ОБЩУЮ функцию kit_driver: таймаут POST растёт с телом, ограничен max_s, --post-timeout > 0 перекрывает',
   T.KD.post_timeout_s(0) == 90 and 120 <= T.KD.post_timeout_s(1 * 2 ** 20) <= 130 and T.KD.post_timeout_s(2 * 2 ** 20) > T.KD.post_timeout_s(1 * 2 ** 20)
   and T.KD.post_timeout_s(500 * 2 ** 20) == 300 and T.KD.post_timeout_s(10 ** 9, 45) == 45)

print('[4б] драйвер: пауза «проба → разрешение → партия» на тёплой ноде (T-20261121-172)')
d3 = tempfile.mkdtemp(prefix='tt-')
make_inputs(d3, ('a:1', 'b:2', 'c:3'))
gate = os.path.join(d3, 'go')
rc, mg, br, s = go(d3, suffix='h1', skus=['a:1', 'b:2', 'c:3'], hold_after=1, hold_file=gate, hold_max_min=2)
ok('нет файла-разрешения → после пробы (1 задание) пауза, по сроку hold_timeout, стоп подтверждён, дальше пробы не пошли',
   s['stopped_by'] == 'hold_timeout' and len(s['jobs']) == 1 and br.stops == ['trial-trellis2-h1'] and rc == 1)
open(gate, 'w').write('ok')
rc, mg, br, s = go(d3, suffix='h2', skus=['a:1', 'b:2', 'c:3'], hold_after=1, hold_file=gate, hold_max_min=2)
ok('файл-разрешение есть → пауза не мешает: все 3 задания, stopped_by=done', s['stopped_by'] == 'done' and len(s['jobs']) == 3 and rc == 0)
rc, mg, br, s = go(d3, suffix='h3', skus=['a:1', 'b:2', 'c:3'], hold_after=0, hold_file=None)
ok('без --hold-after поведение прежнее', s['stopped_by'] == 'done' and len(s['jobs']) == 3)
rc, mg, br, s = go(d3, suffix='h4', hold_after=1, hold_file=None, hold_max_min=5)
ok('--hold-after без --hold-file → отказ до группы (код 2, денег 0)', rc == 2 and ('POST', '') not in mg.calls and br.stops == [])
rc, mg, br, s = go(d, suffix='t5', br=FakeBR(running_after=10 ** 6))
ok('нода не вышла в running за час → стоп (платили 0)', s['stopped_by'] == 'no_machine' and s['cost_usd_est'] == 0.0)
print('[Z116] предел «нода не вышла в running» — Clore: свой предел заказа, Salad: час')
ok('Salad (площадка не отдаёт предел) — 3600 с', T.predel_do_running_s(FakeMG()) == 3600.0 and T.predel_do_running_s() == 3600.0)


class FakeCloreMG(FakeMG):
    svoy_predel = True

    def __init__(self, predel_s):
        super().__init__()
        self.predel_do_running_s = max(3600.0, predel_s + 600.0)


ok('Clore с пределом 75 мин → 5100 с; с пределом 45 → не меньше часа', T.predel_do_running_s(FakeCloreMG(4500.0)) == 5100.0 and T.predel_do_running_s(FakeCloreMG(2700.0)) == 3600.0)
ok('мусор вместо числа → час', T.predel_do_running_s(type('X', (), {'predel_do_running_s': 'abc'})()) == 3600.0)
rc, mg, br60, s60 = go(d, suffix='t5y', br=FakeBR(running_after=10 ** 6, pull=lambda n: 0.5))                     # Salad: экземпляр качает образ, running нет → стоп за час
n_chas = br60.n
ok('Salad: образ качается, running нет → стоп на 60-й минуте, причина прежняя no_machine', s60['stopped_by'] == 'no_machine')
rc, mg, br75, s75 = go(d, suffix='t5z', mg=FakeCloreMG(4500.0), br=FakeBR(running_after=10 ** 6, pull=lambda n: 0.5))
ok('Clore с пределом 75: на 61-й минуте НЕ гасится (опросов больше, чем у Salad на часе), гасится позже', br75.n > n_chas * 1.3, f'{br75.n} против {n_chas}')
ok('Clore: причина — честная pull_slow (образ не скачан), не «Salad не выдал машину» (no_machine)', s75['stopped_by'] == 'pull_slow')
polls = br.n
rc, mg, br, s = go(d, suffix='t5b', br=FakeBR(running_after=10 ** 6), node_wait_min=30)
ok('--node-wait-min 30, машины нет → стоп вдвое раньше часа (платили 0)', s['stopped_by'] == 'no_machine' and s['cost_usd_est'] == 0.0 and br.n < 0.6 * polls)
ok('…и своя группа погашена с подтверждением (СТОП ПОДТВЕРЖДЁН)', s['stop_verified'] is True and br.stops != [])
rc, mg, br, s = go(d, suffix='t5c', br=FakeBR(running_after=10 ** 6, pull=lambda n: 0.5))
kontrol = br.n
rc, mg, br, s = go(d, suffix='t5d', br=FakeBR(running_after=10 ** 6, pull=lambda n: 0.5), node_wait_min=30)
ok('--node-wait-min 30, машина есть и качает образ → на 30-й минуте не гасим: опросов столько же, сколько без ключа', s['stopped_by'] == 'no_machine' and br.n == kontrol)


class OutsideBR(FakeBR):
    """Машины нет; группа 5 опросов в deploying, дальше погашена снаружи (`off=False` — не гасили)."""
    off = True

    def group_state(self, name):
        return 200, ('stopped' if self.n == 0 or (self.off and self.n >= 5) else 'deploying'), {}      # до старта — stopped


rc, mg, br, s = go(d, suffix='t5e', br=OutsideBR(running_after=10 ** 6))
ok('группу погасили снаружи → выходим сразу, не ждём час', s['stopped_by'] == 'stopped_outside' and rc == 1 and br.n < 0.2 * polls, (s['stopped_by'], br.n, polls))
class GoneBR(FakeBR):
    """Как OutsideBR, но с 5-го опроса чтение отвечает `kod` без состояния: 404 — группу удалили, 500 — сбой API."""
    kod = 404

    def group_state(self, name):
        if self.n >= 5:
            return self.kod, None, None
        return 200, ('stopped' if self.n == 0 else 'deploying'), {}


rc, mg, br, s = go(d, suffix='t5g', br=GoneBR(running_after=10 ** 6))
ok('группу удалили снаружи (404) → выходим сразу', s['stopped_by'] == 'stopped_outside' and rc == 1 and br.n < 0.2 * polls, (s['stopped_by'], br.n, polls))
sboy = GoneBR(running_after=10 ** 6)
sboy.kod = 500
rc, mg, br, s = go(d, suffix='t5h', br=sboy)
ok('чтение группы отвечает 500 — не гашение, ждём машину', s['stopped_by'] != 'stopped_outside' and br.n > 0.9 * polls, (s['stopped_by'], br.n, polls))
zhivaya = OutsideBR(running_after=10 ** 6)
zhivaya.off = False
rc, mg, br, s = go(d, suffix='t5f', br=zhivaya)
ok('группу не гасили (и свои перезапуски deploy_guard) → ждём машину как раньше', s['stopped_by'] == 'no_machine' and br.n >= polls, (s['stopped_by'], br.n, polls))


class NeverUpBR(FakeBR):
    """/start принят, а группа так и читается только «stopped»."""

    def group_state(self, name):
        return 200, 'stopped', {}


rc, mg, br, s = go(d, suffix='t5n', br=NeverUpBR(running_after=10 ** 6))
ok('первый /start молча не сработал → выходим через 10 мин, не ждём час', s['stopped_by'] == 'stopped_outside' and rc == 1 and br.n < 0.5 * polls, (s['stopped_by'], br.n, polls))
rc, mg, br, s = go(d, suffix='t6', mg=FakeMG(create_code=400))
ok('создание группы отвергнуто → код 1, гасить нечего', rc == 1 and br.stops == [])

print('[5] воркер по HTTP (бэкенд fake)')
os.environ['MODEL'] = 'fake'
os.environ['OUT_DIR'] = tempfile.mkdtemp(prefix='wk-')
try:
    import trimesh  # noqa: F401
    import PIL  # noqa: F401
    have = True
except ImportError:
    have = False
    print('  · SKIP: нет trimesh/PIL в этом окружении (проверяется на pakardev)')
if have:
    import base64
    import socket
    import subprocess
    sk = socket.socket()
    sk.bind(('127.0.0.1', 0))
    port = sk.getsockname()[1]
    sk.close()
    tmp = tempfile.mkdtemp(prefix='wk2-')
    env = dict(os.environ, MODEL='fake', PORT=str(port), OUT_DIR=os.path.join(tmp, 'out'), TRIAL_STATE=os.path.join(tmp, 'state.json'),
               TRIAL_JOBS=os.path.join(tmp, 'jobs'), HF_HOME=os.path.join(tmp, 'hf'), HF_TOKEN='hf_SECRETVALUE0123456789')
    env.pop('TRIAL_CHILD', None)
    proc = subprocess.Popen([sys.executable, '-u', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'worker_trellis.py')], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    import threading
    log_buf: list = []

    def _drain() -> None:                        # журнал воркера читаем всё время: не теряется при таймауте и не забивает трубу на занятом раннере
        for ln in iter(proc.stdout.readline, b''):
            log_buf.append(ln)
    drain = threading.Thread(target=_drain, daemon=True)
    drain.start()

    def log_text() -> str:
        return b''.join(log_buf).decode('utf-8', 'replace')

    def wait_for(cond, timeout: float = 120.0) -> bool:      # ждём условие по сроку, а не по числу тактов: на загруженном ядре такт растягивается
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                if cond():
                    return True
            except (ValueError, KeyError):
                pass
            time.sleep(0.1)
        try:
            return bool(cond())
        except (ValueError, KeyError):
            return False

    def call(method, path, body=None):
        req = urllib.request.Request(f'http://127.0.0.1:{port}{path}', method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except OSError:
            return 0, b''
    try:
        wait_for(lambda: call('GET', '/health')[0] == 200, 60)      # главный процесс поднялся и отвечает на /health
        h0 = json.loads(call('GET', '/health')[1])
        ok('/health отвечает сразу (двухпроцессный воркер), в ответе ребёнок и память группы', h0['ok'] is True and h0['child']['started'] is True and 'cgroup_gb' in h0, str(h0)[:200])
        ok('/health: поля профиля ресурсов (peak_rss_gb, peak_vram_gb, disk_free_gb, disk_mb_s) на месте', all(k in h0 for k in ('peak_rss_gb', 'peak_vram_gb', 'peak_reserved_gb', 'disk_free_gb', 'disk_mb_s', 'disk_read_mb_s', 'weights_gb_min')), str(h0)[:300])
        from PIL import Image
        png = io.BytesIO()
        Image.new('RGBA', (8, 8), (255, 0, 0, 255)).save(png, 'PNG')
        payload = {'job_id': 'j1', 'image_b64': base64.b64encode(png.getvalue()).decode(), 'pipeline_type': '1024_cascade'}
        wait_for(lambda: call('GET', '/ready')[0] == 200)      # ждём прогрева ребёнка (fake — мгновенно)
        ok('после прогрева /ready — 200, в /health тайминги и размер кэша HF', call('GET', '/ready')[0] == 200
           and 'container_to_ready_s' in json.loads(call('GET', '/health')[1])['timings'] and json.loads(call('GET', '/health')[1])['progress'] is not None)
        ok('кривой запрос — 400, нет такого пути — 404', call('POST', '/generate', {'x': 1})[0] == 400 and call('GET', '/net')[0] == 404)
        c, r = call('POST', '/generate', payload)
        ok('/generate → 202', c == 202 and json.loads(r)['status'] == 'queued')
        c2, _r2 = call('POST', '/generate', payload)
        ok('повтор job_id — 409 (второй раз GPU не жжём)', c2 == 409)
        wait_for(lambda: json.loads(call('GET', '/job/j1')[1]).get('status') in ('done', 'failed'))
        j = json.loads(call('GET', '/job/j1')[1])
        ok('задание done, замеры: стадии, пик VRAM, треугольники куба, размер файла', j.get('status') == 'done' and j['metrics']['glb']['triangles'] == 12
           and 'stage_s' in j['metrics'] and j['metrics']['glb']['size_mb'] >= 0, str(j)[:200])
        cg, rg = call('GET', '/glb/j1')
        ok('GLB отдаётся байтами (заголовок glTF)', cg == 200 and rg[:4] == b'glTF')
        pm = dict(payload, job_id='j2', texture_mesh_b64=base64.b64encode(rg).decode())
        c3, _r3 = call('POST', '/generate', pm)
        wait_for(lambda: json.loads(call('GET', '/job/j2')[1]).get('status') in ('done', 'failed'))
        j2 = json.loads(call('GET', '/job/j2')[1])
        ok('контроль перекраски: форма уходит файлом, в задании только флаг (base64 в ответ не попадает), ?v=ai без второго GLB — 404',
           c3 == 202 and j2.get('params', {}).get('texture_mesh') is True and 'texture_mesh_b64' not in json.dumps(j2) and call('GET', '/glb/j2?v=ai')[0] == 404, str(j2)[:200])
        ok('чужой job — 404', call('GET', '/job/net')[0] == 404 and call('GET', '/glb/net')[0] == 404)
        if socket.has_ipv6:                       # шлюз Salad ходит по IPv6: сервер обязан слушать `::` (поймано 18.11: на 0.0.0.0 /health не отвечал ни разу)
            try:
                s6 = socket.create_connection(('::1', port), timeout=5)
                s6.sendall(b'GET /health HTTP/1.0\r\n\r\n')
                ok('сервер отвечает и по IPv6 (::1), и по IPv4', s6.recv(20).startswith(b'HTTP/1.0 200') and call('GET', '/health')[0] == 200)
                s6.close()
            except OSError as e:
                print('  · SKIP IPv6: в окружении теста нет ::1', e)
        h1 = json.loads(call('GET', '/health')[1])['child']
        ok('в /health у ребёнка есть состояние процесса и CPU-секунды (стоит или считает)', 'cpu_s' in h1 and h1.get('state') in ('R', 'S', 'D'), str(h1))
        ok('путь с ../ не выходит из каталога заданий', call('GET', '/job/..%2f..%2fetc%2fpasswd')[0] == 404)
    finally:
        wait_for(lambda: '[child]' in log_text() and '[watch]' in log_text(), 60)      # строки пишут два процесса и поток; даём срок, а не момент
        proc.terminate()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        drain.join(timeout=60)                     # ребёнок-сирота выходит сам (тикер раз в 5 с), труба закрывается
        out = log_text()
        ok('журнал воркера: «[child] … HF_TOKEN: …» без значения токена и строки [watch]', '[child]' in out and 'HF_TOKEN: есть' in out and '[watch]' in out and 'SECRETVALUE' not in out, out[:200])

print('[6] страница сверки (make_page): кадры → webp ≤1600, миниатюры, страницы товаров, подписи моделей')
try:
    from PIL import Image as PI
    have_pil = True
except ImportError:
    have_pil = False
    print('  · SKIP: нет PIL')
if have_pil:
    import make_page as MP
    tp = tempfile.mkdtemp(prefix='mp-')
    fr, inp, out = os.path.join(tp, 'frames'), os.path.join(tp, 'inputs'), os.path.join(tp, 'site')
    os.makedirs(inp)
    for sku in ('a:1', 'b:2'):
        PI.new('RGBA', (60, 40), (200, 100, 50, 255)).save(os.path.join(inp, sku.replace(':', '_') + '.cut-preview.png'))
    json.dump({'a:1': {'image_url': ''}, 'b:2': {}}, open(os.path.join(inp, 'inputs.json'), 'w'))
    sf = os.path.join(tp, 'set.json')
    json.dump([{'sku': 'a:1', 'name': 'Диван <тест>', 'role': 'диван', 'dims_cm': [200.0, 90.0, 80.0], 'hard': ['ткань']},
               {'sku': 'b:2', 'name': 'Стул', 'role': 'стул', 'dims_cm': [40.0, 40.0, 90.0], 'hard': []}], open(sf, 'w'))
    d1 = os.path.join(fr, 'trellis2', 'a_1')
    os.makedirs(d1)
    for k in range(3):
        PI.new('RGB', (2400 if k == 0 else 800, 1200), (k * 50, 90, 90)).save(os.path.join(d1, f'v{k:02d}_tex.png'))
    os.makedirs(os.path.join(fr, 'hunyuan21'))
    json.dump({'b:2': {'status': 'no_mesh', 'reason': 'нет меша: вход не подошёл'}}, open(os.path.join(fr, 'hunyuan21', 'results.json'), 'w'))
    json.dump({'a:1': {'total_s': 91.5, 'triangles': 480000, 'size_mb': 12.3}}, open(os.path.join(fr, 'trellis2', 'results.json'), 'w'))
    r = MP.build(fr, sf, inp, out, 50, fetch=lambda u, d: False)
    ix = open(os.path.join(out, 'index.html'), encoding='utf-8').read()
    pg = open(os.path.join(out, 'p', 'a_1.html'), encoding='utf-8').read()
    ok('страница: 2 товара, 3 кадра, модели подписаны открыто', r['products'] == 2 and r['frames'] == 3 and 'TRELLIS.2' in ix and 'Hunyuan3D-2.1' in ix)
    big = PI.open(os.path.join(out, 'img', 'trellis2', 'a_1', '00.webp'))
    th = PI.open(os.path.join(out, 'img', 'trellis2', 'a_1', '00.t.webp'))
    ok('кадр ≤1600 по большей стороне, миниатюра ≤480', max(big.size) == 1600 and max(th.size) == 480, f'{big.size} {th.size}')
    ok('страница товара: миниатюра ведёт на полный кадр, подпись кадра и замеры есть, HTML экранирован',
       'href="../img/trellis2/a_1/00.webp"' in pg and 'v00_tex' in pg and '480 000' in pg and '&lt;тест&gt;' in pg and '<тест>' not in pg)
    ok('нет меша — причина открыто в таблице', 'нет меша: вход не подошёл' in ix)
    try:
        MP.build(fr, sf, inp, out, 0.0001, fetch=lambda u, d: False)
        ok('предел веса картинок срабатывает', False)
    except SystemExit:
        ok('предел веса картинок срабатывает', True)

print('[4б] драйвер: долгое создание группы и отказ /start (живая группа MV-Adapter 19.11: stopped позже 10 минут, /start → HTTP 400)')


class SlowCreateBR(FakeBR):
    """Группа создаётся `slow_s` секунд (по часам теста), потом становится stopped; `stuck` — не станет никогда."""
    def __init__(self, clock_box, slow_s=0, stuck=False, **kw):
        super().__init__(**kw)
        self.cb, self.slow_s, self.stuck, self.state_calls = clock_box, slow_s, stuck, 0

    def group_state(self, name):
        self.state_calls += 1
        if self.stuck or self.cb[0] < self.slow_s:
            return 200, 'creating', {}
        return 200, 'stopped', {}


class StartCodesMG(FakeMG):
    def __init__(self, codes, **kw):
        super().__init__(**kw)
        self.codes, self.starts = list(codes), []

    def api(self, path, method='GET', body=None):
        if method == 'POST' and path.endswith('/start'):
            self.calls.append((method, path))
            self.starts.append(1)
            return (self.codes.pop(0) if self.codes else 202), {}
        return super().api(path, method, body)


def go2(tmp, mg, mkbr, **kw):
    FakeGW.script = {'warm': True, 'fail_jobs': 0, 'health_error': None, 'raise_on': None, 'phase': None, 'no_health': False, 'hf_gb': None, 'disk_free': 50.0, 'fatal_jobs': False, 'broken': None, 'job_hangs': False}
    clock = [0.0]
    br = mkbr(clock)
    naps = []

    def sleep(sec):
        naps.append(sec)
        clock[0] += sec
    rc = T.run(args(tmp, **kw), mg, br, gw_factory=FakeGW, sleep=sleep, clock=lambda: clock[0], hf_head=lambda p, t: 200)
    sp = os.path.join(tmp, 'out', f'summary-trial-trellis2-{kw.get("suffix", "t1")}.json')
    return rc, br, naps, (json.load(open(sp)) if os.path.exists(sp) else None)


d = tempfile.mkdtemp(prefix='tt-')
make_inputs(d)
mg = StartCodesMG([400, 202])
rc, br, naps, s = go2(d, mg, lambda c: SlowCreateBR(c, slow_s=15 * 60), suffix='c1')
ok('группа создаётся 15 мин (старое окно было 10): ждём stopped, /start идёт только после него — первый HTTP 400, второй 202, прогон идёт до конца', rc == 0 and s['stopped_by'] == 'done' and len(mg.starts) == 2
   and sum(x for x in naps[:200] if x == 5) >= 15 * 60 - 5 and 30 in naps, str((rc, mg.starts, s and s['stopped_by'])))
ok('при повторе /start пауза 30 с, стоп с проверкой — один раз', br.stops == ['trial-trellis2-c1'] and naps.count(30) == 1, str(naps[:5]))
mg = StartCodesMG([400] * 10)
rc, br, naps, s = go2(d, mg, lambda c: SlowCreateBR(c), suffix='c2')
ok('/start не принят ни разу: 1+5 попыток с паузой 30 с, потом стоп с проверкой и stopped_by=start_failed (а не тихое ожидание у остановленной группы)', rc == 1 and len(mg.starts) == 6 and naps.count(30) == 5
   and s['stopped_by'] == 'start_failed' and s['stop_verified'] and br.stops == ['trial-trellis2-c2'] and s['running_s'] == 0.0, str((rc, len(mg.starts), s and s['stopped_by'])))
mg = StartCodesMG([202])
rc, br, naps, s = go2(d, mg, lambda c: SlowCreateBR(c, stuck=True), suffix='c3', create_wait_min=2)
ok('группа так и не стала stopped за --create-wait-min → /start не шлём, стоп с проверкой, stopped_by=create_timeout', rc == 1 and mg.starts == [] and s['stopped_by'] == 'create_timeout' and br.stops == ['trial-trellis2-c3'], str((rc, mg.starts, s and s['stopped_by'])))
ok('по умолчанию ждём stopped 30 минут', T.CREATE_WAIT_MIN == 30 and T.START_RETRIES == 5 and T.START_RETRY_S == 30)


class PullBR(SlowCreateBR):
    """Группа `pending`, пока Salad грузит образ (до `slow_s`), потом stopped."""
    def group_state(self, name):
        self.state_calls += 1
        return 200, ('pending' if self.stuck or self.cb[0] < self.slow_s else 'stopped'), {}


class PullMG(StartCodesMG):
    """GET группы отдаёт описание «Pulling N% complete»: N = pct(секунды теста); None — без процента."""
    def __init__(self, cb, pct, **kw):
        super().__init__([202], **kw)
        self.cb, self.pct, self.reads = cb, pct, 0

    def api(self, path, method='GET', body=None):
        code, d = super().api(path, method, body)
        if method == 'GET' and path.startswith('/trial-') and code == 200:
            self.reads += 1
            p = self.pct(self.cb[0])
            d = {**d, 'current_state': {'status': 'pending', 'description': '' if p is None else f'Pulling {p}% complete'}}
        return code, d


def go_pull(suffix, slow_s, pct, stuck=False):
    box = {}

    def mkbr(c):
        box['mg'].cb = c
        return PullBR(c, slow_s=slow_s, stuck=stuck)
    box['mg'] = PullMG(None, pct)
    rc, br, naps, s = go2(d, box['mg'], mkbr, suffix=suffix)
    return rc, box['mg'], br, s


rc, mg, br, s = go_pull('p1', 75 * 60, lambda t: min(99, int(t / 60)))
ok('Salad грузит образ 75 мин (pending, процент растёт) → не гасим на 30-й мин, ждём stopped, /start и прогон до конца; минуты загрузки — в итог',
   rc == 0 and s['stopped_by'] == 'done' and mg.starts and 74.5 <= (s.get('obraz_v_salad_min') or 0) <= 75.5, str((rc, s and s['stopped_by'], s and s.get('obraz_v_salad_min'))))
ok('процент читаем не чаще раза в минуту', 0 < mg.reads <= (75 - 30) + 5, mg.reads)
rc, mg, br, s = go_pull('p2', 10 ** 9, lambda t: min(40, int(t / 60)), stuck=True)
ok('процент застыл (40 %) → гасим через 20 мин без роста, stopped_by=create_timeout, процент — в итог', rc == 1 and s['stopped_by'] == 'create_timeout' and s.get('obraz_v_salad_pct') == 40
   and br.stops == ['trial-trellis2-p2'] and not mg.starts, str((rc, s and s['stopped_by'], s and s.get('obraz_v_salad_pct'))))
rc, mg, br, s = go_pull('p3', 10 ** 9, lambda t: int(t / 600), stuck=True)
ok('процент растёт, но загрузка дольше 240 мин → гасим', rc == 1 and s['stopped_by'] == 'create_timeout' and not mg.starts and s.get('obraz_v_salad_pct') >= 23, str((rc, s and s.get('obraz_v_salad_pct'))))
rc, mg, br, s = go_pull('p4', 10 ** 9, lambda t: None, stuck=True)
ok('pending без процента загрузки → как раньше: гасим на 30-й мин', rc == 1 and s['stopped_by'] == 'create_timeout' and not mg.starts, str((rc, s and s['stopped_by'])))


class SosediMG:
    """Свой GET группы — без процента; список групп — соседи (имя, образ, статус, описание). 21.12: Salad пишет процент только у одной группы образа."""
    def __init__(self, sosedi, obraz='img@sha256:a'):
        self.sosedi, self.obraz, self.calls = sosedi, obraz, []

    def api(self, path, method='GET', body=None):
        self.calls.append(path)
        if path == '':
            return 200, {'items': [{'name': n, 'container': {'image': im}, 'current_state': {'status': st, 'description': ds}} for n, im, st, ds in self.sosedi]}
        return 200, {'name': path[1:], 'container': {'image': self.obraz}, 'current_state': {'status': 'pending', 'description': ''}}


ok('свой процент пуст, сосед с тем же образом «Pulling 73%» → 73', T.obraz_pct(SosediMG([('g2', 'img@sha256:a', 'pending', 'Pulling, 73% complete')]), 'g1') == 73)
ok('сосед с тем же образом уже deploying → образ в Salad: 100', T.obraz_pct(SosediMG([('g2', 'img@sha256:a', 'deploying', '')]), 'g1') == 100)
ok('сосед с ДРУГИМ образом грузит — не считается: None', T.obraz_pct(SosediMG([('g2', 'img@sha256:b', 'pending', 'Pulling, 50% complete')]), 'g1') is None)
ok('соседей нет — None (дальше правило «нет процента»)', T.obraz_pct(SosediMG([('g1', 'img@sha256:a', 'pending', '')]), 'g1') is None)
_t = {'v': 0.0}
_mg = SosediMG([('g2', 'img@sha256:a', 'pending', 'Pulling, 5% complete')])
_pull = {'pct': None, 't': None, 'read': None}
_why = []
for _m in range(0, 50):                                    # 30-я … 80-я минута: процент соседа растёт 5 → 100 (deploying)
    _mg.sosedi = [('g2', 'img@sha256:a', 'deploying' if _m >= 40 else 'pending', f'Pulling, {5 + 2 * _m}% complete')]
    _why.append(T.zagruzka_obraza_idet(_mg, 'g1', 'pending', _pull, 1800 + _m * 60, 0, say_fn=lambda *_: None))
ok('случай 21.12 (p860946): свой процент пуст, у соседа растёт → ждём, не гасим на 30-й мин', all(w is None for w in _why[:45]), str(_why[:5]))


print('[warm] тёплая машина к6 (--keep-warm, TG 4144/4145): не гасим после «done», следующий прогон берёт живую группу, хранитель гасит простой')


class WarmBR(FakeBR):
    """Группы из `warm` — уже running с живым экземпляром (тёплые); прочие — как FakeBR."""
    def __init__(self, warm=()):
        super().__init__()
        self.warm = set(warm)

    def group_state(self, name):
        if name in self.warm:
            return 200, 'running', {}
        return super().group_state(name)

    def instances(self, name):
        if name in self.warm:
            return 200, [{'id': 'i1', 'machine_id': 'm1', 'state': 'running', 'started': True}]
        return super().instances(name)


wd = tempfile.mkdtemp(prefix='tt-warm-')
d = tempfile.mkdtemp(prefix='tt-')
make_inputs(d)
spawned = []
keeper_ok = lambda n, w: spawned.append((n, w)) or True
rc, mg, br, s = go(d, suffix='w1', keep_warm=10, warm_dir=wd, warm_life_min=120, run_kw={'keeper_spawn': keeper_ok})
wst = json.load(open(os.path.join(wd, 'trial-trellis2-w1.json')))
ok('(а) keep_warm: прогон «done» — группу НЕ гасим, запись тёплой группы (last_used, idle_min, expires_at, образ, подпись тела), хранитель запущен, код 0',
   rc == 0 and br.stops == [] and s['stopped_by'] == 'done' and s['kept_warm'] and not s['stop_verified'] and spawned == [('trial-trellis2-w1', wd)]
   and wst['idle_min'] == 10 and wst['last_used'] > 0 and wst['expires_at'] >= 7200 and wst['image'] == 'ghcr.io/x/y:t' and wst['sig'], str((rc, br.stops, s and s.get('kept_warm'), wst)))
_fh = T.KD.warm_lock(os.path.join(wd, 'trial-trellis2-w1.lock'))
ok('(а) замок тёплой группы после прогона снят (хранитель и следующий прогон могут взять)', _fh is not None)
_fh.close()

mg = FakeMG()
mg.created.append('trial-trellis2-w1')                    # тёплая группа есть в Salad (GET отдаёт адрес шлюза)
spawned.clear()
rc, mg, br, s = go(d, mg=mg, br=WarmBR(['trial-trellis2-w1']), suffix='w2', keep_warm=10, warm_dir=wd, run_kw={'keeper_spawn': keeper_ok})
ok('(б) второй прогон берёт живую тёплую группу: без создания и /start, задания на ней, снова оставлена тёплой',
   rc == 0 and ('POST', '') not in mg.calls and not [c for c in mg.calls if c[1].endswith('/start')] and s['warm_adopted'] and s['group'] == 'trial-trellis2-w1'
   and s['stopped_by'] == 'done' and br.stops == [] and spawned == [('trial-trellis2-w1', wd)] and len(s['jobs']) == 1, str((rc, mg.calls[:6], s and s.get('group'), br.stops)))
ok('(б) владелец записи — этот прогон', json.load(open(os.path.join(wd, 'trial-trellis2-w1.json'))).get('owner') == 'trial-trellis2-w2')

mg = FakeMG()
mg.created.append('trial-trellis2-w1')
spawned.clear()
rc, mg, br, s = go(d, mg=mg, br=WarmBR(['trial-trellis2-w1']), suffix='w3', keep_warm=10, warm_dir=wd, cap=0.0001, run_kw={'keeper_spawn': keeper_ok})
ok('(в) потолок денег при keep_warm — группу ГАСИМ с проверкой, запись тёплой группы убрана, хранителя нет',
   s['stopped_by'] == 'money' and br.stops == ['trial-trellis2-w1'] and not s.get('kept_warm') and spawned == [] and not os.path.exists(os.path.join(wd, 'trial-trellis2-w1.json')),
   str((s and s['stopped_by'], br.stops, spawned)))

rc, mg, br, s = go(d, suffix='w4', keep_warm=10, warm_dir=wd, run_kw={'keeper_spawn': keeper_ok})        # снова тёплая w4 с образом y
mg = FakeMG()
mg.created.append('trial-trellis2-w4')
rc, mg, br, s = go(d, mg=mg, br=WarmBR(['trial-trellis2-w4']), suffix='w5', keep_warm=10, warm_dir=wd, image='ghcr.io/x/z:t', run_kw={'keeper_spawn': keeper_ok})
ok('(г) другой образ — тёплую НЕ берём, создаём свою группу', ('POST', '') in mg.calls and not s.get('warm_adopted') and s['group'] == 'trial-trellis2-w5', str((mg.calls[:4], s and s.get('group'))))
_b1 = T.build_body('trial-trellis2-a', 'img', 'low', 'trellis2', 'hf', 'n1', {})
_b2 = T.build_body('trial-trellis2-b', 'img', 'low', 'trellis2', 'hf', 'n2', {})
_b3 = json.loads(json.dumps(_b1))
_b3['container']['resources']['memory'] += 1024
ok('(г) подпись тела: имя группы не влияет, другие ресурсы — другая подпись', T.warm_sig(_b1) == T.warm_sig(_b2) and T.warm_sig(_b1) != T.warm_sig(_b3))

_held = T.KD.warm_lock(os.path.join(wd, 'trial-trellis2-w4.lock'))   # w4 занята другим прогоном
mg = FakeMG()
mg.created.append('trial-trellis2-w4')
rc, mg, br, s = go(d, mg=mg, br=WarmBR(['trial-trellis2-w4']), suffix='w6', keep_warm=10, warm_dir=wd, run_kw={'keeper_spawn': keeper_ok})
_held.close()
ok('(д) занятую тёплую группу (замок у другого прогона) не берём — создаём свою', ('POST', '') in mg.calls and not s.get('warm_adopted') and s['group'] == 'trial-trellis2-w6', str((mg.calls[:4], s and s.get('group'))))

rc, mg, br, s = go(d, suffix='w7', keep_warm=10, warm_dir=wd, run_kw={'keeper_spawn': lambda n, w: False})
ok('хранитель не запустился → тёплой НЕ оставляем: гасим с проверкой, запись убрана', br.stops == ['trial-trellis2-w7'] and s['stop_verified'] and not s.get('kept_warm')
   and not os.path.exists(os.path.join(wd, 'trial-trellis2-w7.json')), str((br.stops, s and s.get('kept_warm'))))
_plain = os.path.join(wd, 'fajl')
open(_plain, 'w').write('x')
rc, mg, br, s = go(d, suffix='w8', keep_warm=10, warm_dir=os.path.join(_plain, 'pod'), run_kw={'keeper_spawn': keeper_ok})
ok('папка записей недоступна → keep_warm не включается, группа гасится как раньше', br.stops == ['trial-trellis2-w8'] and s['keep_warm_min'] == 0 and not s.get('kept_warm'), str((br.stops, s and s.get('keep_warm_min'))))
rc, mg, br, s = go(d, suffix='w9', warm_dir=wd)
ok('без --keep-warm — как раньше: гасим, записи нет', br.stops == ['trial-trellis2-w9'] and not os.path.exists(os.path.join(wd, 'trial-trellis2-w9.json')) and s['keep_warm_min'] == 0)

# хранитель: отметка «веду я» раз в минуту, простой > N мин → гасит с проверкой
_kd = tempfile.mkdtemp(prefix='tt-keep-')
json.dump({'name': 'trial-trellis2-k1', 'last_used': 1.0, 'idle_min': 10, 'expires_at': 7200, 'price_usd_h': 0.3}, open(os.path.join(_kd, 'trial-trellis2-k1.json'), 'w'))
_c, _beats, _kbr = [0.0], [], FakeBR()
_res = T.warm_keeper('trial-trellis2-k1', _kd, _kbr, sleep=lambda x: _c.__setitem__(0, _c[0] + x), clock=lambda: _c[0], beat=_beats.append, say_fn=lambda *a: None)
ok('хранитель: простой 10 мин (+запас) → гасит с проверкой, запись убрана; до того — отметка «веду я» каждую минуту',
   _res == 'stopped' and _kbr.stops == ['trial-trellis2-k1'] and not os.path.exists(os.path.join(_kd, 'trial-trellis2-k1.json')) and len(_beats) == 12 and _c[0] == 720, str((_res, _kbr.stops, len(_beats), _c[0])))
json.dump({'name': 'trial-trellis2-k2', 'last_used': 0.0, 'idle_min': 600, 'expires_at': 300, 'price_usd_h': 0.3}, open(os.path.join(_kd, 'trial-trellis2-k2.json'), 'w'))
_c, _kbr = [0.0], FakeBR()
_res = T.warm_keeper('trial-trellis2-k2', _kd, _kbr, sleep=lambda x: _c.__setitem__(0, _c[0] + x), clock=lambda: _c[0], beat=lambda n: None, say_fn=lambda *a: None)
ok('хранитель: срок жизни вышел — гасит, даже если простоя мало', _res == 'stopped' and _kbr.stops == ['trial-trellis2-k2'] and _c[0] <= 360)
json.dump({'name': 'trial-trellis2-k3', 'last_used': 0.0, 'idle_min': 10, 'expires_at': 7200, 'owner': 'x', 'claimed_at': 50.0}, open(os.path.join(_kd, 'trial-trellis2-k3.json'), 'w'))
_held = T.KD.warm_lock(os.path.join(_kd, 'trial-trellis2-k3.lock'))
_c, _kbr = [0.0], FakeBR()
_res = T.warm_keeper('trial-trellis2-k3', _kd, _kbr, sleep=lambda x: _c.__setitem__(0, _c[0] + x), clock=lambda: _c[0], beat=lambda n: None, say_fn=lambda *a: None)
_held.close()
ok('хранитель: группу взял новый прогон (замок занят, claimed_at позже старта) — выходит, не гасит', _res == 'busy' and _kbr.stops == [], str((_res, _kbr.stops)))
json.dump({'name': 'trial-trellis2-k4', 'last_used': 1.0, 'idle_min': 10, 'expires_at': 7200, 'claimed_at': 0.0}, open(os.path.join(_kd, 'trial-trellis2-k4.json'), 'w'))
_held = [T.KD.warm_lock(os.path.join(_kd, 'trial-trellis2-k4.lock'))]
_c, _kbr = [1.0], FakeBR()


def _sl(x):
    _c[0] += x
    if _held[0] is not None:                               # драйвер, запустивший хранителя, снимает замок чуть позже
        _held[0].close()
        _held[0] = None


_res = T.warm_keeper('trial-trellis2-k4', _kd, _kbr, sleep=_sl, clock=lambda: _c[0], beat=lambda n: None, say_fn=lambda *a: None)
ok('хранитель: замок ещё у своего драйвера — ждёт, потом сторожит и гасит по простою', _res == 'stopped' and _kbr.stops == ['trial-trellis2-k4'] and _c[0] < 7200, str((_res, _kbr.stops)))
os.remove(os.path.join(_kd, 'trial-trellis2-k3.json'))
ok('хранитель: записи нет — выходит', T.warm_keeper('trial-trellis2-k3', _kd, FakeBR(), sleep=lambda x: None, say_fn=lambda *a: None) == 'gone')
ok('без хранителя тёплой не бывает: запуск хранителя — отдельный процесс своей сессией (переживёт драйвер)',
   'start_new_session=True' in __import__('inspect').getsource(T.spawn_warm_keeper) and "'--warm-keeper'" in __import__('inspect').getsource(T.spawn_warm_keeper))


print('[5] текстурные модели: несколько товаров в одной группе, у каждого своя форма (T-20261119-06/5/2)')
import base64  # noqa: E402
cat = tempfile.mkdtemp(prefix='shp-')
for fn, data in (('a_1-1024-42-0.clean2.glb', b'glTF-A2'), ('a_1-1024-42-0.clean.glb', b'glTF-A1'), ('b_2-1024-42-0.clean.glb', b'glTF-B1')):
    open(os.path.join(cat, fn), 'wb').write(data)
ok('форма из каталога: clean2, если есть, иначе clean; нет ни той ни другой — None', T.find_shape(cat, 'a:1')[0].endswith('a_1-1024-42-0.clean2.glb') and T.find_shape(cat, 'b:2')[0].endswith('b_2-1024-42-0.clean.glb')
   and 'clean2' in T.find_shape(cat, 'a:1')[1] and T.find_shape(cat, 'c:3') is None)
NSx = types.SimpleNamespace
r_ok, why = T.resolve_shapes(NSx(model='supratex', texture_mesh=None, shape_dir=cat), ['a:1', 'b:2'])
ok('resolve_shapes: два товара — у каждого своя форма', why == '' and list(r_ok) == ['a:1', 'b:2'] and r_ok['a:1'].endswith('.clean2.glb') and r_ok['b:2'].endswith('.clean.glb'), str((r_ok, why)))
r_no, why = T.resolve_shapes(NSx(model='supratex', texture_mesh=None, shape_dir=cat), ['a:1', 'c:3', 'd:4'])
ok('resolve_shapes: формы нет у двух из трёх — отказ, названы ВСЕ без формы', r_no is None and 'c:3' in why and 'd:4' in why and 'a:1' not in why.split('у товаров:')[1], why)
ok('resolve_shapes: нет ни --shape-dir, ни --texture-mesh / оба сразу / --texture-mesh при двух товарах / файла нет — отказ',
   all(T.resolve_shapes(NSx(model='mvpainter', **kw), sk)[0] is None for kw, sk in (
       ({'texture_mesh': None, 'shape_dir': None}, ['a:1']), ({'texture_mesh': os.path.join(cat, 'a_1-1024-42-0.clean.glb'), 'shape_dir': cat}, ['a:1']),
       ({'texture_mesh': os.path.join(cat, 'a_1-1024-42-0.clean.glb'), 'shape_dir': None}, ['a:1', 'b:2']), ({'texture_mesh': '/нет/такого.glb', 'shape_dir': None}, ['a:1']),
       ({'texture_mesh': None, 'shape_dir': cat}, []))))
one_ok, _ = T.resolve_shapes(NSx(model='mvpainter', texture_mesh=os.path.join(cat, 'a_1-1024-42-0.clean.glb'), shape_dir=None), ['a:1'])
ok('прежний способ: --texture-mesh при одном товаре работает', one_ok == {'a:1': os.path.join(cat, 'a_1-1024-42-0.clean.glb')})


class RecGW(FakeGW):
    """Шлюз, запоминающий тело каждого задания: какая форма (`texture_mesh_b64`) уехала с каким job_id."""
    bodies: list = []

    def call(self, method, path, body=None, timeout=60, raw=False):
        if path == '/generate':
            RecGW.bodies.append((body['job_id'], body.get('texture_mesh_b64')))
        return super().call(method, path, body, timeout, raw)


d = tempfile.mkdtemp(prefix='tt-')
make_inputs(d, ('a:1', 'b:2', 'c:3'))
mg0 = FakeMG()
for model in ('supratex', 'mvpainter', 'mvadapter-i2tex', 'pixal3d-tex'):
    mg0 = FakeMG()
    buf_o = io.StringIO()
    with __import__('contextlib').redirect_stdout(buf_o):
        rc, mg0, br0, _ = go(d, mg=mg0, model=model, skus=['a:1', 'c:3'], shape_dir=cat, texture_mesh=None, tex_align='fit', suffix='r-' + model)
    ok(f'{model}: формы нет у c:3 — отказ ОДНОГО товара с причиной, пачка не отвергается целиком (не код 2): a:1 идёт дальше (отказ одного не роняет остальных)',
       rc != 2 and 'ОТКАЗ ТОВАРА c:3: нет формы' in buf_o.getvalue() and 'остальные товары идут' in buf_o.getvalue(), str((rc, buf_o.getvalue()[-200:])))
    mg0 = FakeMG()
    with __import__('contextlib').redirect_stdout(io.StringIO()):
        rc, mg0, br0, _ = go(d, mg=mg0, model=model, skus=['c:3'], shape_dir=cat, texture_mesh=None, tex_align='fit', suffix='r0-' + model)
    ok(f'{model}: формы нет ни у одного товара пачки — отказ (код 2) ДО группы: к Salad ни одного обращения, остановка не нужна', rc == 2 and mg0.calls == [] and br0.stops == [], str((rc, mg0.calls)))
for model in ('supratex', 'mvpainter', 'mvadapter-i2tex'):                        # профиль ресурсов (P-066): без строки в salad-resources.json способ не запускается — отказ до группы
    mgx = FakeMG()
    rc, mgx, brx, _ = go(d, mg=mgx, model=model, skus=['a:1', 'b:2'], shape_dir=cat, texture_mesh=None, apply=False, suffix='np-' + model)
    ok(f'{model}: нет профиля ресурсов — отказ (код 3) до группы, к Salad ни одного обращения', rc == 3 and mgx.calls == [] and brx.stops == [], str((rc, mgx.calls)))
T.WORK_TYPES.update({m: 'trellis_shape' for m in ('supratex', 'mvpainter', 'mvadapter-i2tex')})      # ТОЛЬКО в этом тесте: проверяем логику способов на ресурсах профиля trellis_shape; в боевом коде строк у них нет
_PM = T.KD.resource_profile('trellis_shape')['memory_mb']          # память группы — из профиля (замер T-186/1: 40960), числа в тестах не зашиты
mg1 = FakeMG()
rc, mg1, br1, _ = go(d, mg=mg1, model='supratex', skus=['a:1', 'b:2'], shape_dir=cat, texture_mesh=None, apply=False, suffix='dry')
ok('сухой прогон двух товаров: код 0, ничего не создано', rc == 0 and not [c for c in mg1.calls if c[0] in ('POST', 'PATCH')])
buf5 = io.StringIO()
with __import__('contextlib').redirect_stdout(buf5):
    go(d, model='supratex', skus=['a:1', 'b:2'], shape_dir=cat, texture_mesh=None, apply=False, mem_mb=None, suffix='dry2')
ok('сухой прогон: два задания (по товару), общая группа trial-supratex-dry2, память группы из профиля', buf5.getvalue().count('  задание ') == 2 and 'a_1-1024-42-0-supra' in buf5.getvalue()
   and 'b_2-1024-42-0-supra' in buf5.getvalue() and 'trial-supratex-dry2' in buf5.getvalue() and f'"memory": {_PM}' in buf5.getvalue(), buf5.getvalue()[:300])
buf6 = io.StringIO()
with __import__('contextlib').redirect_stdout(buf6):
    rc, *_ = go(d, model='pixal3d-tex', skus=['a:1', 'b:2'], shape_dir=cat, texture_mesh=None, tex_align='fit,official', apply=False, suffix='dry3')
ok('pixal3d-tex: два товара × два варианта кадрирования = четыре задания в одной группе', rc == 0 and buf6.getvalue().count('  задание ') == 4, buf6.getvalue()[-300:])
# Z116 (владелец TG 6547): покраска просит видеопамять от 32 ГБ ПО ОТВЕТУ gpu-classes. Блок идёт на НАСТОЯЩЕМ профиле mesh_pixal3d_tex (с порогом) и карте 5090; сценарии выше — на подставной 4090 без порога
_prof_bak, _card_bak = T.KD.resource_profile, dict(T.CARD)
T.KD.resource_profile = _REAL_PROF
T.CARD.update(class_name='RTX 5090 (32 GB)', class_id='id0')
_names32 = ('RTX 5090 (32 GB)', 'RTX 5090 D (32 GB)', 'RTX PRO 5000 (48 GB)')
_itemsf = lambda names: (lambda: [{'id': f'id{i}', 'name': n, 'prices': [{'priority': 'low', 'price': '0.4'}]} for i, n in enumerate(names)])


def _vram_run(suffix, **kw):
    buf = io.StringIO()
    with __import__('contextlib').redirect_stdout(buf):
        rc_, *_ = go(d, model='pixal3d-tex', skus=['a:1'], shape_dir=cat, texture_mesh=None, tex_align='fit', apply=False, suffix=suffix, **kw)
    return rc_, buf.getvalue()


_rc_ok, _out_ok = _vram_run('vr1', gpu_fetch=_itemsf(_names32))
ok('покраска: ответ gpu-classes с картами 32 ГБ и больше — группа собирается (код 0)', _rc_ok == 0 and 'ОТКАЗ по видеопамяти' not in _out_ok, _out_ok[-300:])
_rc_no, _out_no = _vram_run('vr2')
ok('покраска: нет ответа gpu-classes (память неизвестна) — отказ по видеопамяти, код 3, не «взять»', _rc_no == 3 and 'ОТКАЗ по видеопамяти' in _out_no, _out_no[-300:])
_rc_nm, _out_nm = _vram_run('vr3', gpu_fetch=_itemsf(('RTX 5090', 'RTX 5090 D', 'RTX PRO 5000')))
ok('покраска: в ответе у классов нет памяти в имени — отказ, код 3', _rc_nm == 3 and 'ОТКАЗ по видеопамяти' in _out_nm, _out_nm[-300:])
_mal = lambda: [{'id': 'id0', 'name': 'RTX 5090 (32 GB)', 'prices': [{'priority': 'low', 'price': '0.4'}]}, {'id': 'id1', 'name': 'RTX 5090 D (32 GB)', 'vram_gb': 16, 'prices': [{'priority': 'low', 'price': '0.4'}]},
                {'id': 'id2', 'name': 'RTX PRO 5000 (48 GB)', 'prices': [{'priority': 'low', 'price': '0.4'}]}]       # запасной класс группы с памятью 16 ГБ по полю API (поле важнее имени)
_rc_zp, _out_zp = _vram_run('vr4', gpu_fetch=_mal)
ok('покраска: ЗАПАСНОЙ класс группы с памятью меньше порога — отказ, код 3 (проверяются все классы группы)', _rc_zp == 3 and 'ОТКАЗ по видеопамяти' in _out_zp and '5090 D' in _out_zp, _out_zp[-300:])
T.KD.resource_profile = _prof_bak
T.CARD.clear()
T.CARD.update(_card_bak)

RecGW.bodies = []
rc, mg2, br2, _ = go(d, model='supratex', skus=['a:1', 'b:2'], shape_dir=cat, texture_mesh=None, gw=RecGW, suffix='m1')
sm = json.load(open(os.path.join(d, 'out', 'summary-trial-supratex-m1.json')))
got = dict(RecGW.bodies)
ok('боевой ход, два товара в ОДНОЙ группе: группа создана и остановлена с проверкой ровно один раз, оба задания выполнены', rc == 0 and [c for c in mg2.calls if c == ('POST', '')] == [('POST', '')] and br2.stops == ['trial-supratex-m1']
   and sm['stopped_by'] == 'done' and sm['stop_verified'] and len(sm['jobs']) == 2, str((rc, br2.stops, sm['stopped_by'])))
ok('в каждое задание уехала СВОЯ форма: a:1 — clean2 (A2), b:2 — clean (B1); тела разные',
   got.get('a_1-1024-42-0-supra') == base64.b64encode(b'glTF-A2').decode() and got.get('b_2-1024-42-0-supra') == base64.b64encode(b'glTF-B1').decode() and len(set(got.values())) == 2, str(got))
ok('итог по товару (by_sku): статус, id задания, файл результата; результаты — по товару', set(sm['by_sku']) == {'a:1', 'b:2'} and all(v['status'] == 'done' and v['glb'] for v in sm['by_sku'].values())
   and os.path.exists(os.path.join(d, 'out', 'trial-supratex', 'x')) is False and sm['by_sku']['a:1']['job_id'] == 'a_1-1024-42-0-supra', str(sm['by_sku']))
RecGW.bodies = []
rc, mg3, br3, _ = go(d, model='supratex', skus=['a:1', 'b:2'], shape_dir=cat, texture_mesh=None, gw=RecGW, script={'fail_jobs': 1}, suffix='m2')
sm = json.load(open(os.path.join(d, 'out', 'summary-trial-supratex-m2.json')))
ok('первый товар упал, второй всё равно идёт: итог по товару — failed с причиной и done; один стоп с проверкой', sm['by_sku']['a:1']['status'] == 'failed' and sm['by_sku']['a:1']['error'] and sm['by_sku']['b:2']['status'] == 'done'
   and br3.stops == ['trial-supratex-m2'], str(sm['by_sku']))
RecGW.bodies = []
rc, mg4, br4, _ = go(d, model='supratex', skus=['a:1', 'b:2'], shape_dir=cat, texture_mesh=None, gw=RecGW, script={'fail_jobs': 1, 'fatal_jobs': True}, suffix='m3')
sm = json.load(open(os.path.join(d, 'out', 'summary-trial-supratex-m3.json')))
ok('фатальная ошибка CUDA на первом товаре: группа гасится сразу, второй — not_run (в итоге по товару это видно), а не «пропал»', sm['stopped_by'] == 'worker_broken' and sm['by_sku']['a:1']['status'] == 'failed'
   and sm['by_sku']['b:2']['status'] == 'not_run' and br4.stops == ['trial-supratex-m3'], str(sm['by_sku']))
RecGW.bodies = []
rc, mg5, br5, _ = go(d, model='supratex', skus=['a:1'], texture_mesh=os.path.join(cat, 'b_2-1024-42-0.clean.glb'), gw=RecGW, suffix='m4')
ok('прежний способ (--texture-mesh, один товар) по-прежнему едет формой в задании', rc == 0 and dict(RecGW.bodies).get('a_1-1024-42-0-supra') == base64.b64encode(b'glTF-B1').decode(), str(RecGW.bodies)[:200])


print('[6] отказы по категориям и память по товару (T-20261119-06/6/1)')
cf = T.classify_failure
ok('категории: UVAtlas (в любом регистре и записи), контейнер убит (код -9/137, Killed), нехватка видеопамяти, форма/развёртка изменились, CUDA, прочее',
   cf('RuntimeError: UVAtlasPack failed') == 'uvatlas' and cf('uvatlas: bad') == 'uvatlas' and cf('дочерний процесс завершился, код -9 (−9 = убит ядром)') == 'oom_ram' and cf('exit code 137') == 'oom_ram'
   and cf('Killed') == 'oom_ram' and cf('CUDA out of memory.', {'kind': 'oom'}) == 'oom_gpu' and cf('x', {'kind': 'oom'}) == 'oom_gpu' and cf('ShapeChanged: развёртка изменилась: 3e-2') == 'shape_changed'
   and cf('RuntimeError: CUDA driver error', {'fatal': True}) == 'cuda' and cf('ValueError: форма: нет мешей') == 'other' and cf(None) == 'other')
ok('приоритеты: UVAtlas важнее прочего, убитый контейнер важнее «CUDA» в том же тексте', cf('CUDA out of memory in UVAtlas') == 'uvatlas' and cf('CUDA context lost; код -9') == 'oom_ram')
jm = T.job_mem({'metrics': {'peak_vram_gb': 18.5, 'peak_rss_gb': 21.0, 'peak_cgroup_gb': 27.5}}, 32.0)
ok('пики из метрик done: видео, процесс, группа и лимит группы', jm == {'peak_vram_gb': 18.5, 'peak_rss_gb': 21.0, 'peak_cgroup_gb': 27.5, 'mem_limit_gb': 32.0, 'karta_gb': None}, str(jm))
jf = T.job_mem({'diag': {'peak_rss_gb': 30.5, 'stage_mem': {'start': {'peak_allocated_gb': 1.0, 'cgroup_gb': 12.0}, 'views': {'peak_allocated_gb': 14.0, 'cgroup_gb': 29.0}}, 'mem': {'peak_allocated_gb': 2.0, 'cgroup_gb': 30.5}}}, 32.0)
ok('пики упавшего задания — из диагностики воркера (стадии до падения + текущий замер)', jf == {'peak_vram_gb': 14.0, 'peak_rss_gb': 30.5, 'peak_cgroup_gb': 30.5, 'mem_limit_gb': 32.0, 'karta_gb': None}, str(jf))
ok('нет данных — None, а не ноль', T.job_mem({}, 32.0) == {'peak_vram_gb': None, 'peak_rss_gb': None, 'peak_cgroup_gb': None, 'mem_limit_gb': 32.0, 'karta_gb': None})   # карта — None: ни nvidia-smi, ни total_gb


class MemGW(FakeGW):
    """Метрики задания с памятью; второй товар падает «убит ядром» (код −9)."""
    def call(self, method, path, body=None, timeout=60, raw=False):
        c, r = super().call(method, path, body, timeout, raw)
        if path.startswith('/job/') and r.get('status') == 'done':
            r = {**r, 'metrics': {**r['metrics'], 'peak_vram_gb': 17.0, 'peak_rss_gb': 22.5, 'peak_cgroup_gb': 26.0}}
        if path.startswith('/job/') and r.get('status') == 'failed':
            r = {**r, 'error': 'дочерний процесс завершился, код -9 (−9 = убит ядром, почти наверняка нехватка памяти)', 'diag': {'kind': 'other', 'fatal': False, 'peak_rss_gb': 31.2,
                                                                                                                            'stage_mem': {'views': {'peak_allocated_gb': 15.0, 'cgroup_gb': 31.9}}}}
        return c, r


d = tempfile.mkdtemp(prefix='tt-')
make_inputs(d, ('a:1', 'b:2', 'c:3'))
cat2 = tempfile.mkdtemp(prefix='shp-')
for k in ('a_1', 'b_2', 'c_3'):
    open(os.path.join(cat2, k + '-1024-42-0.clean2.glb'), 'wb').write(b'glTF')
buf7 = io.StringIO()
with __import__('contextlib').redirect_stdout(buf7):
    rc, mg7, br7, _ = go(d, model='mvadapter-i2tex', skus=['a:1', 'b:2', 'c:3'], shape_dir=cat2, texture_mesh=None, gw=MemGW, script={'fail_jobs': 0}, mem_mb=None, fail_streak=9, suffix='q1')
sm7 = json.load(open(os.path.join(d, 'out', 'summary-trial-mvadapter-i2tex-q1.json')))
ok('итог по товару: пики видео/процесса/группы и лимит группы (из профиля) у каждого товара', all(sm7['by_sku'][k]['peak_rss_gb'] == 22.5 and sm7['by_sku'][k]['peak_cgroup_gb'] == 26.0 and sm7['by_sku'][k]['peak_vram_gb'] == 17.0
                                                                                      and sm7['by_sku'][k]['mem_limit_gb'] == _PM / 1024 for k in ('a:1', 'b:2', 'c:3')), str(sm7['by_sku']))
ok('счётчик отказов в summary: все категории и not_run есть, при успехе — нули', sm7['fail_classes'] == {'uvatlas': 0, 'oom_gpu': 0, 'oom_ram': 0, 'shape_changed': 0, 'cuda': 0, 'other': 0, 'not_run': 0}, str(sm7['fail_classes']))
ok('в строке «товар …» память видна: видео из карты (нет данных — «?»), процесс, группа из лимита профиля',
   'видео 17.0 из ? ГБ карты, процесс 22.5 ГБ, группа 26.0 из ' + f'{_PM / 1024:.1f} ГБ профиля' in buf7.getvalue() and '"fail_classes"' in buf7.getvalue())
_jm = T.job_mem({'metrics': {'peak_vram_gb': 24.24, 'gpu_after': {'name': 'NVIDIA GeForce RTX 5090', 'memory_total_mib': 32607}}}, 24.0)
ok('Z116: «из N ГБ» у видео — настоящая карта по nvidia-smi узла (RTX 5090 → 31.8), не лимит профиля 24.0',
   _jm['karta_gb'] == 31.8 and T.stroka_pamyati(_jm).startswith('видео 24.24 из 31.8 ГБ карты,') and 'группа None из 24.0 ГБ профиля' in T.stroka_pamyati(_jm), T.stroka_pamyati(_jm))
ok('Z116: нет nvidia-smi — карта из драйвера по стадиям (total_gb), нет и его — «из ?»',
   T.job_mem({'diag': {'stage_mem': {'a': {'peak_allocated_gb': 9.0, 'total_gb': 23.99}}}}, 24.0)['karta_gb'] == 24.0
   and T.stroka_pamyati(T.job_mem({}, 24.0)).startswith('видео None из ? ГБ карты,'))
buf8 = io.StringIO()
with __import__('contextlib').redirect_stdout(buf8):
    rc, mg8, br8, _ = go(d, model='mvadapter-i2tex', skus=['a:1', 'b:2', 'c:3'], shape_dir=cat2, texture_mesh=None, gw=MemGW, script={'fail_jobs': 2}, mem_mb=None, fail_streak=9, suffix='q2')
sm8 = json.load(open(os.path.join(d, 'out', 'summary-trial-mvadapter-i2tex-q2.json')))
ok('два отказа «убит ядром»: oom_ram = 2, остальные 0; у упавших пик процесса 31,2 ГБ и группы 31,9 ГБ из 32; у третьего done', sm8['fail_classes']['oom_ram'] == 2 and sum(sm8['fail_classes'].values()) == 2
   and sm8['by_sku']['a:1']['fail_class'] == 'oom_ram' and sm8['by_sku']['a:1']['peak_rss_gb'] == 31.2 and sm8['by_sku']['a:1']['peak_cgroup_gb'] == 31.9 and sm8['by_sku']['c:3']['status'] == 'done' and sm8['by_sku']['c:3']['fail_class'] is None, str(sm8['by_sku']['a:1']))
rc, mg9, br9, _ = go(d, model='mvadapter-i2tex', skus=['a:1', 'b:2', 'c:3'], shape_dir=cat2, texture_mesh=None, script={'fail_jobs': 3, 'fatal_jobs': True}, mem_mb=None, suffix='q3')
sm9 = json.load(open(os.path.join(d, 'out', 'summary-trial-mvadapter-i2tex-q3.json')))
ok('фатальный отказ на первом: failed 1 по своей категории, остальные два — not_run = 2', sm9['fail_classes']['not_run'] == 2 and sm9['fail_classes']['cuda'] == 1 and sum(v for k, v in sm9['fail_classes'].items() if k != 'not_run') == 1, str(sm9['fail_classes']))

print('[7] А0: --mv-keep-stages — архив стадий скачивается и раскладывается (T-20261119-47/1)')
import zipfile  # noqa: E402


def stages_zip_bytes(extra=None):
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, 'w', zipfile.ZIP_STORED) as z:
        z.writestr('manifest.json', '{"error": null}')
        z.writestr('views_768/v0.png', b'PNG0')
        z.writestr('render_view0/r2048.png', b'PNG1')
        for name in (extra or []):
            z.writestr(name, b'x')
    return bio.getvalue()


class StagesGW(FakeGW):
    """Шлюз: задание отдаёт метрики с `stages` (как воркер при mv_keep_stages), `?v=stages` — архив; запоминает тела заданий и все запросы архива."""
    bodies: list = []
    zip_calls: list = []
    zip_data = b''
    zip_code = 200
    with_stages = True

    def call(self, method, path, body=None, timeout=60, raw=False):
        if path == '/generate':
            StagesGW.bodies.append(dict(body))
        if path.startswith('/glb/') and '?v=stages' in path:
            StagesGW.zip_calls.append((path, timeout))
            return StagesGW.zip_code, (StagesGW.zip_data if StagesGW.zip_code == 200 else {})
        c, r = super().call(method, path, body, timeout, raw)
        if path.startswith('/job/') and r.get('status') == 'done' and StagesGW.with_stages:
            r = {**r, 'metrics': {**r['metrics'], 'stages': {'zip': 'x.stages.zip', 'bytes': len(StagesGW.zip_data), 'files': 3}}}
        return c, r


ok('mv_options: без флага тело задания прежнее (ключа mv_keep_stages нет); с флагом — mv_keep_stages=1',
   'mv_keep_stages' not in T.mv_options(types.SimpleNamespace()) and T.mv_options(types.SimpleNamespace(mv_keep_stages=False)) == T.mv_options(types.SimpleNamespace())
   and T.mv_options(types.SimpleNamespace(mv_keep_stages=True))['mv_keep_stages'] == 1)
d7 = tempfile.mkdtemp(prefix='tt-')
make_inputs(d7, ('a:1',))
cat7 = tempfile.mkdtemp(prefix='shp-')
open(os.path.join(cat7, 'a_1-1024-42-0.clean2.glb'), 'wb').write(b'glTF')
StagesGW.bodies, StagesGW.zip_calls, StagesGW.zip_data = [], [], stages_zip_bytes()
rc, _mg, _br, _ = go(d7, model='mvadapter-i2tex', skus=['a:1'], shape_dir=cat7, texture_mesh=None, gw=StagesGW, mv_keep_stages=True, mem_mb=None, suffix='k1')
sk = json.load(open(os.path.join(d7, 'out', 'summary-trial-mvadapter-i2tex-k1.json')))
st = sk['jobs'][0].get('stages') or {}
dest = os.path.join(d7, 'out', 'a_1', 'stages')
ok('с флагом: в задание уехал mv_keep_stages=1; архив запрошен ОДИН раз тем же шлюзом (?v=stages, долгий таймаут)', rc == 0 and StagesGW.bodies[0].get('mv_keep_stages') == 1 and len(StagesGW.zip_calls) == 1
   and StagesGW.zip_calls[0][0] == '/glb/a_1-1024-42-0-mvtex?v=stages' and StagesGW.zip_calls[0][1] >= 600, str((StagesGW.bodies, StagesGW.zip_calls)))
ok('архив лёг в OUT/<ключ>/stages/ с подпапками; сам zip — рядом с GLB; в сводке — число файлов и размер', os.path.exists(os.path.join(dest, 'manifest.json')) and open(os.path.join(dest, 'views_768', 'v0.png'), 'rb').read() == b'PNG0'
   and os.path.exists(os.path.join(dest, 'render_view0', 'r2048.png')) and os.path.exists(os.path.join(d7, 'out', 'a_1-1024-42-0-mvtex.stages.zip')) and st.get('files') == 3 and st.get('bytes') == len(StagesGW.zip_data)
   and st.get('dir') == dest, str(st))
StagesGW.bodies, StagesGW.zip_calls = [], []
d8 = tempfile.mkdtemp(prefix='tt-')
make_inputs(d8, ('a:1',))
StagesGW.with_stages = False                                   # без флага воркер блока stages в метрики не кладёт
rc, _mg, _br, _ = go(d8, model='mvadapter-i2tex', skus=['a:1'], shape_dir=cat7, texture_mesh=None, gw=StagesGW, mem_mb=None, suffix='k2')
ok('без флага: ключа mv_keep_stages в теле задания нет, архив не запрашивается, папки stages нет', rc == 0 and 'mv_keep_stages' not in StagesGW.bodies[0] and StagesGW.zip_calls == [] and not os.path.exists(os.path.join(d8, 'out', 'a_1', 'stages')))
StagesGW.with_stages = True
StagesGW.zip_code, StagesGW.zip_calls = 404, []
d9 = tempfile.mkdtemp(prefix='tt-')
make_inputs(d9, ('a:1',))
rc, _mg, _br, _ = go(d9, model='mvadapter-i2tex', skus=['a:1'], shape_dir=cat7, texture_mesh=None, gw=StagesGW, mv_keep_stages=True, mem_mb=None, suffix='k3')
sk3 = json.load(open(os.path.join(d9, 'out', 'summary-trial-mvadapter-i2tex-k3.json')))
ok('архив не скачался (404): задание остаётся done, GLB на месте, причина — в сводке; группа остановлена', sk3['jobs'][0]['status'] == 'done' and os.path.exists(sk3['jobs'][0]['glb_path']) and 'HTTP 404' in str(sk3['jobs'][0].get('stages')) and sk3['stop_verified'])
StagesGW.zip_code = 200
evil = tempfile.mkdtemp(prefix='ev-')
try:
    T.save_stages(evil, 'a:1', 'j', stages_zip_bytes(['../../evil.txt']))
    ok('архив с путём вне папки — отказ, файл снаружи не создан', False)
except ValueError:
    ok('архив с путём вне папки — отказ, файл снаружи не создан', not os.path.exists(os.path.join(evil, 'evil.txt')) and not os.path.exists(os.path.join(os.path.dirname(evil), 'evil.txt')))

print('[7] автоповтор упавших по памяти заданий на большой карте (T-186/2): один повтор, счётчик отдельно от отказов')
import recreate_group as _RG  # noqa: E402
_SAVE_PROF, _SAVE_CARD, _SAVE_PRICE = T.KD.resource_profile, dict(T.CARD), T.live_price_usd_h
_SAVE_PICK, _SAVE_GPUC = _RG.pick_gpu_exact, _RG.gpu_classes
_BIG = 'RTX 5090 (32 GB)'
T.KD.resource_profile = lambda wt, path=None: _bez_poroga({**_REAL_PROF(wt, path), 'card': _SAVE_CARD['class_name'], 'card_fallbacks': [_BIG],
                                               'card_rule': {'small': _SAVE_CARD['class_name'], 'large': [_BIG], 'small_max_gb': 10}})
T.live_price_usd_h = lambda MG, name, tier, items=None: 0.4
_RG.gpu_classes = lambda: []
_RG.pick_gpu_exact = lambda classes, names: ['big-class-id']


def go_auto(tmp, script=None, **kw):
    FakeGW.n_inst = 0
    FakeGW.script = {'warm': True, 'fail_jobs': 0, 'health_error': None, 'raise_on': None, 'phase': None, 'no_health': False, 'hf_gb': None, 'disk_free': 50.0,
                     'fatal_jobs': False, 'broken': None, 'job_hangs': False, **(script or {})}
    clock = [0.0]

    def sleep(s):
        clock[0] += s
    mg, br = FakeMG(), FakeBR()
    rc = T.run_auto(args(tmp, **kw), mg, br, gw_factory=FakeGW, sleep=sleep, clock=lambda: clock[0], hf_head=lambda p, t: 200, image_gib=22.46)
    sp = os.path.join(tmp, 'out', f'summary-trial-trellis2-{kw.get("suffix", "t1")}.json')
    return rc, mg, br, json.load(open(sp)) if os.path.exists(sp) else None


try:
    d7 = tempfile.mkdtemp(prefix='tt-')
    make_inputs(d7, ('a:1', 'b:2'))
    rc, mg, br, s7 = go_auto(d7, script={'fail_jobs': 1, 'only_group': 1, 'fail_error': 'RuntimeError: CUDA driver error: out of memory'}, skus=['a:1', 'b:2'], suffix='o1', apply=True)
    ro = (s7 or {}).get('retries_oom') or {}
    ok('подделанный OOM: упавшее задание повторено ОДНОЙ группой на большой карте, итог в retries_oom', rc == 0 and ro.get('card') == _BIG and ro.get('done') == 1 and ro.get('failed') == 0 and len(ro.get('jobs') or []) == 1, str(ro))
    ok('счётчик повторов отдельно от отказов: failed=1 (исходный отказ) и failed_oom=1, retries_oom.limit=1', (s7 or {}).get('failed') == 1 and (s7 or {}).get('failed_oom') == 1 and ro.get('limit') == 1)
    ok('создано и остановлено ровно 2 группы (основная и повторная), обе с проверкой остановки', [c for c in mg.calls if c == ('POST', '')].__len__() == 2 and len(br.stops) == 2, f'{mg.calls} {br.stops}')
    ok('повтор не цепляется: у повторной группы нет своего retries_oom, повторная сводка есть', not json.load(open(os.path.join(d7, 'out', 'summary-trial-trellis2-o1r.json'))).get('retries_oom'))
    d8 = tempfile.mkdtemp(prefix='tt-')
    make_inputs(d8, ('a:1',))
    rc, mg, br, s8 = go_auto(d8, script={'fail_jobs': 1, 'only_group': 1, 'fail_error': 'RuntimeError: нет входа'}, skus=['a:1'], suffix='o2', apply=True)
    ok('отказ НЕ по памяти — повтора нет (одна группа, retries_oom нет)', [c for c in mg.calls if c == ('POST', '')].__len__() == 1 and 'retries_oom' not in (s8 or {}) and (s8 or {}).get('failed_oom') == 0)
    d9 = tempfile.mkdtemp(prefix='tt-')
    make_inputs(d9, ('a:1',))
    rc, mg, br, s9 = go_auto(d9, script={'fail_jobs': 99, 'fail_error': 'CUDA out of memory'}, skus=['a:1'], suffix='o3', apply=True)
    s9r = json.load(open(os.path.join(d9, 'out', 'summary-trial-trellis2-o3r.json')))
    ok('повтор тоже упал по памяти — второго повтора НЕТ (потолок 1), оба отказа видны', [c for c in mg.calls if c == ('POST', '')].__len__() == 2 and s9['retries_oom']['failed'] == 1 and not s9r.get('retries_oom'))
    d10 = tempfile.mkdtemp(prefix='tt-')
    make_inputs(d10, ('a:1',))
    rc, mg, br, s10 = go_auto(d10, script={'fail_jobs': 1, 'only_group': 1, 'fail_error': 'CUDA out of memory'}, skus=['a:1'], suffix='o4', apply=True, oom_retry=False)
    ok('--no-oom-retry выключает повтор', [c for c in mg.calls if c == ('POST', '')].__len__() == 1 and 'retries_oom' not in (s10 or {}))
finally:
    T.KD.resource_profile, T.live_price_usd_h = _SAVE_PROF, _SAVE_PRICE
    T.CARD.update(_SAVE_CARD)
    _RG.pick_gpu_exact, _RG.gpu_classes = _SAVE_PICK, _SAVE_GPUC

# ——— готовая группа вместо новой (--reuse, group_reuse): замок, отбор, PATCH, без delete ———
import tempfile as _tf
import group_reuse as GR

os.environ['SALAD_REUSE_LOCKS'] = _tf.mkdtemp(prefix='reuse-locks-')
_NOW = GR._ts('2026-12-12T17:00:00')


def _grp(name, image='img@sha256:a', status='stopped', pc=False, made='2026-12-12T10:00:00', started='2026-12-12T10:05:00', env=None, mem=32768):
    return {'name': name, 'create_time': made, 'pending_change': pc, 'current_state': {'status': status, 'start_time': started},
            'container': {'image': image, 'resources': {'cpu': 8, 'memory': mem, 'gpu_classes': ['g'], 'storage_amount': 1}, 'environment_variables': env or {'OLD': '1', 'MODEL': 'x'}, 'command': ['old']}}


def _body(name='trial-new'):
    return {'name': name, 'display_name': name, 'priority': 'low',
            'container': {'image': 'img@sha256:a', 'priority': 'low', 'command': ['new'], 'resources': {'cpu': 8, 'memory': 32768, 'gpu_classes': ['g'], 'storage_amount': 1},
                          'environment_variables': {'MODEL': 'x', 'DEPLOYMENT_EPOCH': f'20261118-{name}'}}}


class _Salad:
    def __init__(self, groups):
        self.groups, self.calls, self.patches = {g['name']: g for g in groups}, [], []

    def api(self, path, method='GET', body=None):
        self.calls.append((method, path))
        if path == '':
            return 200, {'items': list(self.groups.values())}
        return 200, self.groups[path[1:]]

    def patch(self, MG, name, doc):
        self.patches.append((name, doc))
        c, d = self.groups[name]['container'], doc['container']
        env = dict(c['environment_variables'], **d['environment_variables'])
        c['environment_variables'] = {k: v for k, v in env.items() if v is not None}
        if 'command' in d:
            c['command'] = d['command']
        return 200, ''


def _pick(mg, body, explicit=None):
    return GR.pick(mg, body, explicit, say_fn=lambda *a: None, now=_NOW, patch=mg.patch, sleep=lambda s: None)


mg = _Salad([_grp('trial-a', made='2026-12-12T11:00:00', started='2026-12-12T11:05:00'), _grp('trial-b')])
b1, b2, b3 = _body('trial-n1'), _body('trial-n2'), _body('trial-n3')
first, second, third = _pick(mg, b1), _pick(mg, b2), _pick(mg, b3)
ok('reuse: двое не берут одну группу, третьему не хватает', first[0] == 'trial-a' and second[0] == 'trial-b' and third[0] is None)
ok('reuse: окружение переписано, лишний ключ убран null, команда новая, эпоха с именем взятой группы',
   mg.patches[0][1]['container']['environment_variables']['OLD'] is None and mg.groups['trial-a']['container']['command'] == ['new']
   and mg.groups['trial-a']['container']['environment_variables'] == {'MODEL': 'x', 'DEPLOYMENT_EPOCH': '20261118-trial-a'} and b1['name'] == 'trial-a')
ok('reuse: ни создания, ни удаления групп', all(m == 'GET' for m, _ in mg.calls))
GR.release('trial-a')
GR.release('trial-b')
negodnye = [_grp('mesh-q'), _grp('trial-img', image='img@sha256:b'), _grp('trial-pend', status='pending', pc=True), _grp('trial-mem', mem=16384),
       _grp('trial-young', made='2026-12-12T16:00:00', started='2026-12-12T16:00:01'), _grp('trial-warm', started='2026-12-12T16:55:00')]
mg = _Salad(negodnye)
ok('reuse: боевую, чужой образ, pending, другие ресурсы, свежую не стартовавшую и только что остановленную не берёт', _pick(mg, _body())[0] is None and not mg.patches)
ok('reuse: по имени — только она', _pick(_Salad([_grp('trial-a'), _grp('trial-b')]), _body(), 'trial-b')[0] == 'trial-b')
GR.release('trial-b')
ok('reuse: названную по имени свежую берёт, чужой образ и по имени нет', _pick(_Salad(negodnye), _body(), 'trial-young')[0] == 'trial-young' and _pick(_Salad(negodnye), _body(), 'trial-img')[0] is None)
GR.release('trial-young')
chuzhaya_karta = _grp('trial-card')
chuzhaya_karta['container']['resources']['gpu_classes'] = ['h']
ok('reuse: другой класс карты не берёт', _pick(_Salad([chuzhaya_karta]), _body(), 'trial-card')[0] is None)
mg = _Salad([_grp('trial-a')])
mg.patch = lambda MG, name, doc: (400, 'нет')
ok('reuse: PATCH отказан — причина и замок снят', _pick(mg, _body())[0] is None and GR.claim('trial-a'))
GR.release('trial-a')


# ---- Pixal3D «несколько фото» (mv) в репозитории (T-20261212-09): без pip и докачки на машине, веса — в образе, драйвер без зашитых путей ----
import re as _re
import worker_trellis as _WT
import mv_weights_fetch as _FETCH
mvb = T.build_body('trial-pixal3d-mv', 'ghcr.io/x/y@sha256:' + 'd' * 64, 'low', 'pixal3d', 'hf_SECRET', 'n', {'basic': {}}, mv=True)
mvc, mve = mvb['container']['command'], mvb['container']['environment_variables']
ok('mv: воркер через command без pip/докачки (ни pip, ни huggingface_hub-пина на машине), бэкенд по PIXAL3D_MV=1, MODEL=pixal3d',
   mve['MODEL'] == 'pixal3d' and mve['PIXAL3D_MV'] == '1' and 'pip' not in json.dumps(mvc) and 'MV_ALLOW_DOWNLOAD' not in mve and mvc[:3] == ['python3', '-u', '-c'])
ok('контроль: без mv прежний Pixal3D ставит пин hub при старте и не выбирает бэкенд mv', 'PIXAL3D_MV' not in pb['container']['environment_variables'] and 'huggingface_hub==0.35.3' in json.dumps(pb['container']['command']))
os.environ['PIXAL3D_MV'] = '1'
os.environ['MODEL'] = 'pixal3d'
ok('backend(): MODEL=pixal3d + PIXAL3D_MV=1 → Pixal3DMVBackend', type(_WT.backend()).__name__ == 'Pixal3DMVBackend')
del os.environ['PIXAL3D_MV']
ok('backend(): без PIXAL3D_MV — не mv', type(_WT.backend()).__name__ == 'Pixal3DBackend')
os.environ.pop('MODEL', None)
# mv без expandable_segments (13.12: на ноде OOM при 26,6 ГиБ свободных, счётчик «17179869184 GiB in use»): ни в окружении группы, ни в воркере — даже когда апстрим пишет True при импорте
ok('mv: окружение группы — без расширяемых сегментов', mve.get('PYTORCH_CUDA_ALLOC_CONF') == 'expandable_segments:False', mve.get('PYTORCH_CUDA_ALLOC_CONF'))
_bylo_env, _bylo_path, _bylo_mod = dict(os.environ), list(sys.path), dict(sys.modules)
_alloc_vyzovy, _alloc_pri_vesah = [], []
_torch = types.ModuleType('torch')
_torch.hub = types.SimpleNamespace(load=lambda *a, **k: None)
_torch.cuda = types.SimpleNamespace(empty_cache=lambda: None, memory=types.SimpleNamespace(
    _set_allocator_settings=_alloc_vyzovy.append, _snapshot=lambda: {'allocator_settings': {'expandable_segments': False}}))
_pipelines = types.ModuleType('pixal3d.pipelines')
_pipelines.rembg = types.SimpleNamespace()
_zapis = types.ModuleType('zapis_alloc')
_zapis.pri_vesah = lambda: _alloc_pri_vesah.append((os.environ.get('PYTORCH_CUDA_ALLOC_CONF'), list(_alloc_vyzovy)))
try:
    with tempfile.TemporaryDirectory() as _d:
        with open(os.path.join(_d, 'inference_mv.py'), 'w', encoding='utf-8') as _f:          # как апстрим: при импорте БЕЗУСЛОВНО пишет True
            _f.write("import os, types, zapis_alloc\nos.environ['PYTORCH_CUDA_ALLOC_CONF'] = 'expandable_segments:True'\n"
                     "def init_pipeline(**k):\n    zapis_alloc.pri_vesah()\n    return types.SimpleNamespace()\n")
        sys.modules.update({'torch': _torch, 'einops': types.ModuleType('einops'), 'pixal3d': types.ModuleType('pixal3d'), 'pixal3d.pipelines': _pipelines, 'zapis_alloc': _zapis})
        sys.modules.pop('inference_mv', None)
        os.environ.update(PIXAL3D_DIR=_d, MV_ALLOW_DOWNLOAD='1', PYTORCH_CUDA_ALLOC_CONF='expandable_segments:True')
        os.environ.pop('PIXTEX_ALLOC_CONF', None)
        _WT.Pixal3DMVBackend().load()
finally:
    os.environ.clear()
    os.environ.update(_bylo_env)
    sys.path[:] = _bylo_path
    for _k in ('torch', 'einops', 'pixal3d', 'pixal3d.pipelines', 'zapis_alloc', 'inference_mv'):
        sys.modules.pop(_k, None)
        if _k in _bylo_mod:
            sys.modules[_k] = _bylo_mod[_k]
ok('mv: воркер к загрузке весов выключил расширяемые сегменты (env и аллокатор), хотя апстрим при импорте включил',
   _alloc_pri_vesah == [('expandable_segments:False', ['expandable_segments:False'])], _alloc_pri_vesah)
_dock = open(os.path.join(HERE, 'Dockerfile.pixal3d-mv'), encoding='utf-8').read()
ok('Dockerfile.pixal3d-mv: einops закреплён, веса — по группам из единого списка, проверка комплекта без сети, токен только секретом сборки',
   'einops==0.8.1' in _dock and 'huggingface_hub==0.35.3' in _dock and _dock.count('--mount=type=secret,id=hf_token') == len(_WT.MV_CKPTS) + 1 and 'python3 /mvw/mv_weights_fetch.py --check' in _dock
   and 'ARG BASE=' in _dock and 'sha256:' in _dock.split('ARG BASE=')[1].split('\n')[0] and 'ARG HF_TOKEN' not in _dock and 'ENV HF_TOKEN' not in _dock)
ok('группы Dockerfile (0…N) = группы скрипта: каждая группа есть в Dockerfile и вместе они покрывают MV_WEIGHTS',
   sorted(int(g) for g in _re.findall(r'mv_weights_fetch\.py --group (\d+)', _dock)) == list(range(len(_WT.MV_CKPTS) + 1)) and _FETCH.all_groups_cover_list() and len(_WT.MV_WEIGHTS) == 1 + 2 * len(_WT.MV_CKPTS) + 2)
ok('MV_WEIGHTS: каждая контрольная точка — и json, и safetensors; 7 точек; DINOv3 и pipeline_mv.json на месте', len(_WT.MV_CKPTS) == 7 and (_WT.MV_REPO, 'pipeline_mv.json') in _WT.MV_WEIGHTS
   and all((_WT.MV_REPO, f'ckpts/{c}.{e}') in _WT.MV_WEIGHTS for c in _WT.MV_CKPTS for e in ('json', 'safetensors')) and (_WT.MV_DINO, 'model.safetensors') in _WT.MV_WEIGHTS)
_lines = _dock.splitlines()
_last_w = max(i for i, l in enumerate(_lines) if l.startswith('RUN') and 'mv_weights_fetch.py --group' in l)
_copies = [i for i, l in enumerate(_lines) if l.startswith('COPY')]
ok('Dockerfile mv (совет 302, 4.4): код — ПОСЛЕДНИМ слоем: ни одного COPY до слоёв весов, воркер и список копируются после них; скрипт скачивания — bind-монтированием',
   _copies and min(_copies) > _last_w and any('COPY worker_trellis.py' in _lines[i] for i in _copies) and any('COPY mv_weights.json' in _lines[i] for i in _copies)
   and 'type=bind,source=mv_weights_fetch.py' in _dock and not any('mv_weights_fetch.py /app' in l for l in _lines if l.startswith('COPY')))
_off = [i for i, l in enumerate(_lines) if l.startswith('ENV') and 'HF_HUB_OFFLINE=1' in l]
ok('Dockerfile mv (совет 302, 4.2): ENV HF_HUB_OFFLINE=1 есть и стоит ПОСЛЕ скачивания весов (до этого сети нужна), до запуска', _off and min(_off) > _last_w)
ok('единый список: mv_weights_fetch.WEIGHTS == worker_trellis.MV_WEIGHTS (оба из mv_weights.json)', _FETCH.WEIGHTS == _WT.MV_WEIGHTS and len(_WT.MV_WEIGHTS) > 0)
import ast as _ast
# совет 305, 4.3: КАЖДЫЙ hf_hub_download с revision (коммит из mv_weights.json); в Dockerfile сеть закрыта после весов, образ воспроизводим
_calls = []
for _fn_name in ('mv_weights_fetch.py', 'worker_trellis.py'):
    _tree = _ast.parse(open(os.path.join(HERE, _fn_name), encoding='utf-8').read())
    # в worker_trellis — только mv_weights_missing (прочие вызовы — другие пути, не mv)
    _scope = [_tree] if _fn_name == 'mv_weights_fetch.py' else [_n for _n in _ast.walk(_tree) if isinstance(_n, _ast.FunctionDef) and _n.name == 'mv_weights_missing']
    for _s in _scope:
        for _n in _ast.walk(_s):
            if isinstance(_n, _ast.Call) and getattr(_n.func, 'id', getattr(_n.func, 'attr', '')) == 'hf_hub_download':
                _calls.append((_fn_name, _n.lineno, 'revision' in [k.arg for k in _n.keywords]))
_mv_calls = _calls
ok('revision (4.3): все вызовы hf_hub_download в mv_weights_fetch.py и в mv_weights_missing воркера — с revision', len(_mv_calls) >= 3 and all(c[2] for c in _mv_calls))
ok('revision (4.3): в mv_weights.json коммиты (40 hex) для Pixal3D и DINOv3; воркер и скрипт читают один и тот же словарь',
   set(_WT.MV_REV) == {_WT.MV_REPO, _WT.MV_DINO} and all(_re.fullmatch(r'[0-9a-f]{40}', v) for v in _WT.MV_REV.values()) and _FETCH.REV == _WT.MV_REV)
ok('bf16 (305): каждая bf16-точка — из списка ckpts, у каждой закреплён sha256 исходника (64 hex), точек четыре (все DiT)',
   len(_FETCH.BF16) == 4 and set(_FETCH.BF16) <= set(_WT.MV_CKPTS) and all(_re.fullmatch(r'[0-9a-f]{64}', _FETCH.SRC_SHA256.get(c, '')) for c in _FETCH.BF16) and all('_dit_' in c for c in _FETCH.BF16))
ok('bf16 (305): CAST_RE — линейные слои блоков (веса и смещения); нормы, modulation, вход/выход, t_embedder и adaLN остаются fp32',
   all(_FETCH.CAST_RE.fullmatch(k) for k in ('blocks.3.self_attn.to_qkv.weight', 'blocks.29.cross_attn.cross_attn_block.to_kv.bias', 'blocks.0.cross_attn.proj_linear.weight', 'blocks.7.mlp.mlp.2.bias'))
   and not any(_FETCH.CAST_RE.fullmatch(k) for k in ('blocks.3.modulation', 'blocks.3.norm2.weight', 'blocks.3.self_attn.q_rms_norm.gamma', 'input_layer.weight', 'out_layer.bias', 't_embedder.mlp.0.weight', 'adaLN_modulation.1.weight', 'rope_phases')))
try:
    import torch as _torch
    from safetensors.torch import save_file as _save
    with tempfile.TemporaryDirectory() as _d:
        _p = os.path.join(_d, 'a.safetensors')
        _t = {'blocks.0.self_attn.to_qkv.weight': _torch.randn(4, 4), 'blocks.0.self_attn.to_qkv.bias': _torch.randn(4), 'blocks.0.modulation': _torch.randn(4), 'input_layer.weight': _torch.randn(2, 2)}
        _save(_t, _p, metadata={'format': 'pt'})
        _q = os.path.join(_d, 'x', 'b.safetensors')
        _st = _FETCH.convert_file(_p, _q)
        _dt = _FETCH.header_dtypes(_q)
        ok('bf16 (305): convert_file приводит ровно линейные слои блоков, остальное fp32 без изменений (байты), значение = исходное.to(bf16)',
           _st == {'cast': 2, 'total': 4} and _dt['blocks.0.self_attn.to_qkv.weight'] == 'BF16' and _dt['blocks.0.self_attn.to_qkv.bias'] == 'BF16' and _dt['blocks.0.modulation'] == 'F32' and _dt['input_layer.weight'] == 'F32'
           and _FETCH.blocks_in_bf16(_q) and not _FETCH.blocks_in_bf16(_p))
        from safetensors.torch import load_file as _load
        _l = _load(_q)
        ok('bf16 (305): преобразованный файл читается как state_dict: bf16 == fp32.to(bf16) побайтно, fp32-тензоры равны', all(_torch.equal(_l[k], _t[k].to(_l[k].dtype)) for k in _t))
except ImportError:
    ok('bf16: пропуск — нет torch/safetensors (проверка на CPU — bf16_proverka.py на реальных файлах)', True)
try:
    from huggingface_hub import constants as _hc
    with tempfile.TemporaryDirectory() as _hf:
        _old_c = _hc.HF_HUB_CACHE
        _hc.HF_HUB_CACHE = _hf
        try:
            _rv = _WT.MV_REV[_WT.MV_REPO]
            _snap = _FETCH.snapshot_dir(_WT.MV_REPO, _rv)
            os.makedirs(os.path.join(_snap, 'ckpts'), exist_ok=True)
            open(os.path.join(_snap, 'pipeline_mv.json'), 'w').write('{}')
            _FETCH.pin_main_ref(_WT.MV_REPO, _rv)
            from huggingface_hub import hf_hub_download as _hd
            ok('revision (4.3): файл в снимке коммита находится офлайн и по revision, и по «main» (refs/main закреплён на тот же коммит) — как ищет воркер и код Pixal3D',
               _hd(_WT.MV_REPO, 'pipeline_mv.json', revision=_rv, local_files_only=True) == _hd(_WT.MV_REPO, 'pipeline_mv.json', local_files_only=True))
        finally:
            _hc.HF_HUB_CACHE = _old_c
except ImportError:
    ok('revision: пропуск — нет huggingface_hub (проверится в образе: --check)', True)
_old_ck = _WT.MV_CKPTS
_WT.MV_CKPTS = ()
ok('воркер без mv_weights.json: mv_weights_missing отказывает (список не найден), а не считает комплект полным', bool(_WT.mv_weights_missing()) and 'не найден' in _WT.mv_weights_missing()[0])
_WT.MV_CKPTS = _old_ck
# отказ без весов в кэше: пустой HF_HOME → воркер перечисляет недостающее, а не качает
with tempfile.TemporaryDirectory() as _hf:
    _old = os.environ.get('HF_HOME'), os.environ.get('HF_HUB_CACHE'), os.environ.get('HUGGINGFACE_HUB_CACHE')
    os.environ['HF_HOME'] = _hf
    os.environ.pop('HF_HUB_CACHE', None)
    os.environ.pop('HUGGINGFACE_HUB_CACHE', None)
    try:
        from huggingface_hub import constants as _hc2
        _old_c2 = _hc2.HF_HUB_CACHE
        _hc2.HF_HUB_CACHE = os.path.join(_hf, 'hub')         # env после импорта кэш не меняет — подменяем константу (иначе тест видел бы реальный кэш машины)
        try:
            _miss = _WT.mv_weights_missing()
            _miss2 = _FETCH.missing()
        finally:
            _hc2.HF_HUB_CACHE = _old_c2
        ok('пустой кэш HF → mv_weights_missing (воркер) и mv_weights_fetch.missing() (--check сборки) называют ВСЕ файлы (без сети)', len(_miss) == len(_WT.MV_WEIGHTS) and len(_miss2) == len(_WT.MV_WEIGHTS))
    except ImportError:
        ok('пустой кэш HF: пропуск — нет huggingface_hub (проверится в образе: --check)', True)
    finally:
        for _k, _v in zip(('HF_HOME', 'HF_HUB_CACHE', 'HUGGINGFACE_HUB_CACHE'), _old):
            if _v is None:
                os.environ.pop(_k, None)
            else:
                os.environ[_k] = _v
import mv_driver as _MVD
_src = open(os.path.join(HERE, 'mv_driver.py'), encoding='utf-8').read()
ok('mv_driver: без путей к remlab-logs и рабочим копиям, без pip', 'remlab-logs' not in _src and '/home/' not in _src and 'pip install' not in _src and hasattr(_MVD, 'main') and hasattr(_MVD, '_patch'))

class _SaladNull(_Salad):
    """Как настоящий Salad: ключ, удалённый merge-patch null, остаётся в окружении группы со значением null."""
    def patch(self, MG, name, doc):
        self.patches.append((name, doc))
        c, d = self.groups[name]['container'], doc['container']
        c['environment_variables'] = dict(c['environment_variables'], **d['environment_variables'])
        if 'command' in d:
            c['command'] = d['command']
        return 200, ''


mg = _SaladNull([_grp('trial-nul', env={'OLD': '1', 'MODEL': 'x'})])
ok('reuse: удалённый ключ остался в группе как null — это не расхождение, группа взята',
   _pick(mg, _body('trial-nn'))[0] == 'trial-nul' and mg.groups['trial-nul']['container']['environment_variables'].get('OLD', 'нет') is None)

_gx = _grp('trial-gpu')
_gx['container']['resources']['gpu_classes'] = ['g', 'h']                    # у группы классов больше, чем просит тело (['g'])
_gy = _grp('trial-gpu2')
_gy['container']['resources']['gpu_classes'] = ['h']                         # другой класс, а не надмножество
_avto = _pick(_Salad([_gx]), _body('trial-gq'))[0]                                                    # без имени — как раньше: строго
_nazv = _pick(_Salad([_gx]), _body('trial-gp'), 'trial-gpu')[0]
GR.release('trial-gpu')
_chuzh = _pick(_Salad([_gy]), _body('trial-gr'), 'trial-gpu2')[0]
ok('reuse: названная группа с БОЛЬШИМ набором классов карты — берём; без имени — нет; чужой класс — нет', _nazv == 'trial-gpu' and _avto is None and _chuzh is None)
GR.release('trial-nul')


print('ИТОГО: ' + ('всё в норме' if not bad else f'провалов {bad}'))
sys.exit(1 if bad else 0)
