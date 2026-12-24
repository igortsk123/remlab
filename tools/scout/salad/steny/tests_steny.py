#!/usr/bin/env python3
"""Тесты «МАСКА СТЕН» (T-20261205-18) без сети, денег и видеокарты. Запуск: python3 tools/scout/salad/steny/tests_steny.py
Часть про пул и отправку — только стандартная библиотека. Часть про сети и воркер — там, где есть torch/cv2/smp (образ: проверка сборки; иначе «ПРОПУСК» строкой).
С весами (`STENY_WEIGHTS`, образ) — настоящий проход обеих сетей через воркер по HTTP на CPU."""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..')))
sys.path.append(os.path.abspath(os.path.join(HERE, '..', '..')))
import remlab_tmp  # noqa: E402  временное теста — на диске, папка убирается при выходе (T-20261107-13)
remlab_tmp.use('tests_steny')
import steny_trial as ST  # noqa: E402

FAILS: list[str] = []


def ok(cond, msg):
    print(('ok   ' if cond else 'FAIL ') + msg)
    if not cond:
        FAILS.append(msg)


T = tempfile.mkdtemp(prefix='steny-test-')
sheets = []
for n in ('a', 'b', 'c'):
    p = os.path.join(T, n + '.png')
    open(p, 'wb').write(b'\x89PNG\r\n\x1a\n' + n.encode())
    sheets.append((n, p))

# ---------------- пул
alive = {1, 2}
pool = ST.Pool(os.path.join(T, 'pool'), alive=lambda pid: pid in alive)
ok(pool.add(sheets, ['mitunet', 'openbim'], ['full', 't512'], [0.5, 'argmax']) == 12, 'пул: 3 листа × 2 сети × 2 варианта = 12 заданий')
ok(pool.add(sheets, ['mitunet'], ['full'], [0.5, 'argmax']) == 0, 'пул: повторное добавление дублей не плодит')
ok(all('argmax' not in t['thr'] for t in pool.tasks() if t['net'] == 'mitunet'), 'пул: argmax только у openbim')
first = pool.claim(1, 4)
ok(sorted({(t['net'], t['variant']) for t in first}) == [('mitunet', 'full'), ('mitunet', 't512'), ('openbim', 'full'), ('openbim', 't512')], 'пул: порция берёт все гипотезы поровну')
second = pool.claim(2, 4)
ok(not {t['task'] for t in first} & {t['task'] for t in second}, 'пул: вторая машина берёт другие задания')
ok(pool.pending() == 4, 'пул: свободных 12 − 8 = 4')
alive.discard(1)
ok(pool.pending() == 8, 'пул: процесс-держатель умер — его задания снова свободны')
pool.release(second)
ok(pool.pending() == 12, 'пул: отпущенные задания свободны')
pool.add(sheets, ['mitunet'], ['g1024'], [0.5])
one = pool.claim(2, 3)
ok(sum(t['net'] == 'mitunet' for t in one) in (1, 2) and any(t['variant'] == 'g1024' for t in one), 'пул: добавленная на ходу гипотеза получает машину сразу; сети — поровну')
pool.release(pool.tasks())
cc = ST.Pool(os.path.join(T, 'pool-cc'))
ok(cc.add(sheets, ['mitunet', 'cubicasa'], ['full', 'L1024'], [0.5, 'argmax']) == 6 and sorted({(t['net'], t['variant']) for t in cc.tasks()}) == [('cubicasa', 'L1024'), ('mitunet', 'full')],
   'пул: варианты своей сети (cubicasa — L…, остальные — окна), чужие пары не создаются')
ok(all('argmax' in t['thr'] for t in cc.tasks() if t['net'] == 'cubicasa'), 'пул: argmax у cubicasa')
t0 = pool.tasks()[0]
pool.fail(t0, 'x')
ok(pool.state(t0) == 'pending', 'пул: один отказ — ещё повтор')
pool.fail(t0, 'x')
ok(pool.state(t0) == 'failed', 'пул: два отказа — больше не берём')


# ---------------- отправка и приём на поддельном шлюзе
def result_zip(thr, drop=''):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for x in thr:
            if ST.thr_name(x) != drop:
                z.writestr(f'mask-{ST.thr_name(x)}.png', b'M')
        z.writestr('prob.png', b'P')
        z.writestr('meta.json', json.dumps({'infer_s': 0.1}))
    return buf.getvalue()


class FakeGW:
    counters = None

    def __init__(self):
        self.jobs = {}

    def call(self, method, path, body=None, timeout=60, raw=False):
        import hashlib
        if method == 'POST':
            self.jobs[body['job_id']] = result_zip(body['thr'])
            return 202, {'job_id': body['job_id']}
        if path == '/jobs':
            return 200, {'jobs': [{'job_id': k, 'status': 'done', 'sha256': hashlib.sha256(v).hexdigest(), 'wall_s': 1} for k, v in self.jobs.items()]}
        if path.endswith('/result'):
            return 200, self.jobs[path.split('/')[2]]
        return 404, {}


pool2 = ST.Pool(os.path.join(T, 'pool2'))
pool2.add(sheets, ['mitunet'], ['full'], [0.5])
chunks = ST.Chunks(pool2, 2)
posted = []
ST.KD.post_job = lambda gw, path, body, check, **kw: (*gw.call('POST', path, body), {})       # свой шлюз теста: настоящий post_job проверен в tests_kit
gw = FakeGW()
cur, _ = chunks.submit(gw, 'p000', 0.0)
st, info = chunks.poll(gw, cur, 1.0)
ok(st == 'done' and info['ok'] == 2 and pool2.counts()['mitunet-full'] == {'done': 2, 'claimed': 0, 'failed': 0, 'pending': 1}, 'порция: отправлена, забрана, 2 из 3 готовы')
m = os.path.join(pool2.root, 'mitunet-full', 't050', 'a.png')
ok(os.path.isfile(m) and open(m, 'rb').read() == b'M', 'результат: маска лежит в <сеть>-<вариант>/t050/<лист>.png')
cur, _ = chunks.submit(gw, 'p001', 2.0)
chunks.release_all()
ok(pool2.counts()['mitunet-full']['pending'] == 1, 'конец прогона: неготовое отпущено')
bad = pool2.claim(os.getpid(), 1)[0]
try:
    pool2.save(bad, result_zip(bad['thr'], drop='t050'), {})
    ok(False, 'результат без маски — отказ')
except KeyError:
    ok(pool2.state(bad) != 'done', 'результат без маски — отказ, задание не считается готовым')
ok(ST.machine_argv(['--cap', '3'], 2, 'S', 1.0, 0.3)[-8:] == ['--machines', '1', '--suffix', 'S-2', '--cap', '1.000', '--probe-cap', '0.300'], 'несколько машин: своя метка и доля потолка')

# ---------------- --stop-only гасит и ступени тарифа выше (совет 252): драйвер, убитый после подъёма на medium/high, оставил бы дорогую группу живой
import contextlib  # noqa: E402
import types  # noqa: E402


class StopBR(types.ModuleType):
    def __init__(self, alive):
        super().__init__('bench_run')
        self.alive, self.stops = set(alive), []

    def group_state(self, name):
        return (200, 'stopped', {}) if name in self.alive else (404, None, None)

    def stop_and_verify(self, name):
        self.stops.append(name)
        return True


br = StopBR({f'{ST.PREFIX}-s', f'{ST.PREFIX}-sm', f'{ST.PREFIX}-sh'})
mg = types.ModuleType('migrate_groups')
mg.env_from_file = lambda: None
was_mod = {n: sys.modules.get(n) for n in ('bench_run', 'migrate_groups')}
was_fn = ST.KD.holder_do, ST.KD.ceiling_release
sys.modules.update(bench_run=br, migrate_groups=mg)
ST.KD.holder_do = ST.KD.ceiling_release = lambda *a, **k: None                     # настоящие реестры держателей и предела тест не трогает
try:
    with contextlib.redirect_stdout(io.StringIO()):
        rc = ST.main(['--stop-only', '--suffix', 's'])
finally:
    ST.KD.holder_do, ST.KD.ceiling_release = was_fn
    for n, m in was_mod.items():
        if m is None:
            sys.modules.pop(n, None)
        else:
            sys.modules[n] = m
ok(rc == 0 and sorted(br.stops) == sorted(br.alive), f'--stop-only гасит группу и обе ступени выше ({br.stops})')

# ---------------- job_id задания — целиком (первая проверка parse_job, сети не нужны: эта часть идёт и без torch)
import worker_steny as WS0  # noqa: E402
for jid in ('j1\n', '../a', ''):
    try:
        WS0.parse_job({'job_id': jid}, None)
        ok(False, f'job_id {jid!r}: задание принято')
    except Exception as exc:  # noqa: BLE001  не ValueError (дошло до сетей) — значит job_id пропущен
        ok(isinstance(exc, ValueError) and 'job_id' in str(exc), f'job_id {jid!r} — отказ ({type(exc).__name__}: {exc})')

# ---------------- сети и воркер
try:
    import cv2
    import numpy as np
    import segmentation_models_pytorch  # noqa: F401
    import seti
    import worker_steny as WS
except ImportError as exc:
    print(f'ПРОПУСК части «сети и воркер»: нет библиотеки ({exc.name})')
else:
    import torch
    torch.backends.cudnn.allow_tf32 = torch.backends.cuda.matmul.allow_tf32 = True
    seti.exact_math()
    ok(not torch.backends.cudnn.allow_tf32 and not torch.backends.cuda.matmul.allow_tf32, 'на видеокарте полная точность: TF32 выключен (иначе маска CubiCasa расходится с CPU)')
    ok(tuple(seti.VARIANTS) == ST.NAMED_VARIANTS and tuple(seti.WEIGHTS) == ST.NETS, 'имена вариантов и сетей у драйвера и воркера одни')
    rgb = np.random.default_rng(1).integers(0, 255, (700, 1300, 3), np.uint8)
    one_fn = lambda model, net, crop, device: np.full((1, 512, 512), 0.7, np.float32)  # noqa: E731
    ok(all((v['mode'] in seti.MODES[n]) == ST.fits(n, name) for name, v in seti.VARIANTS.items() for n in seti.WEIGHTS), 'какой вариант какой сети — одинаково у драйвера и воркера')
    for name, v in ((k, x) for k, x in seti.VARIANTS.items() if x['mode'] != 'long'):
        p = seti.predict(None, 'mitunet', rgb, v, 'cpu', fn=one_fn)
        ok(p.shape == (1, 700, 1300) and np.allclose(p, 0.7, atol=1e-4), f'сборка «{name}»: размер листа, постоянная вероятность не меняется на швах')
    probs = np.zeros((4, 2, 2), np.float32)
    probs[1] = 0.4
    probs[0, 0, 0] = 0.5
    ok(seti.mask(probs, 'openbim', 'argmax').tolist() == [[0, 255], [255, 255]] and seti.mask(probs, 'openbim', 0.5).max() == 0, 'маска: argmax и порог по probs[1]')
    png = base64.b64encode(cv2.imencode('.png', rgb)[1].tobytes()).decode()
    good = {'job_id': 'j1', 'img_b64': png, 'net': 'mitunet', 'variant': 'g1024', 'thr': [0.35, 0.65]}
    ok(WS.parse_job(good, seti)['variant'] == seti.VARIANTS['g1024'], 'задание: имя варианта раскрывается')
    for patch in ({'net': 'x'}, {'variant': 'x'}, {'thr': ['argmax']}, {'variant': {'mode': 'tile', 'win': 512, 'overlap': 512}}, {'img_b64': base64.b64encode(b'zzzz').decode()}, {'job_id': '../a'}, {'job_id': 'j1\n'}):
        try:
            WS.parse_job({**good, **patch}, seti)
            ok(False, f'плохое задание принято: {list(patch)}')
        except ValueError:
            ok(True, f'плохое задание отклонено: {list(patch)}')
    weights = os.environ.get('STENY_WEIGHTS', '')
    if not all(os.path.isfile(os.path.join(weights, f)) for f in seti.WEIGHTS.values()):
        print('ПРОПУСК прохода настоящими весами: нет STENY_WEIGHTS')
    else:
        live = ST.Pool(os.path.join(T, 'live'))
        p = os.path.join(T, 'live.png')
        cv2.imwrite(p, rgb)
        live.add([('live', p)], ['mitunet', 'openbim'], ['full', 'g1024'], [0.5])
        live.add([('live', p)], ['cubicasa'], ['L768'], [0.5, 'argmax'])
        a = ST.parser().parse_args(['--out', live.root, '--local', '--weights', weights, '--max-min', '15'])
        rc = ST.run_local(a, live)
        ok(rc == 0 and len(live.counts()) == 5 and all(r['done'] == 1 for r in live.counts().values()), f'воркер по HTTP с настоящими весами (CPU): 5 заданий из 5 готовы {live.counts()}')
        am = cv2.imread(os.path.join(live.root, 'cubicasa-L768', 'argmax', 'live.png'), cv2.IMREAD_GRAYSCALE)
        ok(am is not None and am.shape == (700, 1300) and set(np.unique(am)) <= {0, 255}, 'cubicasa: маска argmax 0/255 размером листа')
        mk = cv2.imread(os.path.join(live.root, 'openbim-full', 't050', 'live.png'), cv2.IMREAD_GRAYSCALE)
        ok(mk is not None and mk.shape == (700, 1300) and set(np.unique(mk)) <= {0, 255}, 'маска 0/255 размером листа')

print('ИТОГ: отказов', len(FAILS))
sys.exit(1 if FAILS else 0)
