#!/usr/bin/env python3
"""ПРОБА/ПАКЕТ SALAD «МАСКА СТЕН» (T-20261205-18): ОБЩИЙ пул заданий «лист × сеть × вариант», машины берут из него вперемешку (владелец TG 5370: машины поровну между гипотезами).
Деньги, потолок, ворота предела машин, гашение и «0 нод» — общий набор `kit_driver.run_probe`; здесь только пул и «что отправить / как забрать».

Пул — папка `--out`:  pool.jsonl (задания), claims/ (кто взял), failed/, <сеть>-<вариант>/t050/<лист>.png (маска 0/255 размером листа, формат podstavka.py), …/prob/<лист>.png, …/meta/<лист>.json.
Готовое повторно не считается; пул можно ДОПОЛНЯТЬ, пока машины работают (новая гипотеза получает машины сразу). Ничего не удаляет.

  бесплатно:  steny_trial.py --out D --add sheets.tsv --nets mitunet,openbim --variants full,t512,g1024 [--thr 0.35,0.5,0.65]     (sheets.tsv: «имя<TAB>путь к png/jpg»)
              steny_trial.py --out D --status
              steny_trial.py --out D --local --weights DIR --python /venv/bin/python [--limit N]     (тот же воркер на этой машине, на CPU)
  платно:     heavy-slot.sh t18-steny --prio 2 -- python steny_trial.py --out D --image ghcr.io/…@sha256:… --machines 3 --cap 3 --apply
  стоп:       steny_trial.py --stop-only --suffix X      (гасит группу X и её ступени тарифа выше; при --machines N группы X-1 … X-N — звать по КАЖДОЙ: --suffix X-1 …)
Без --apply — только разбор: тело группы без секретов и проверка образа (группа НЕ создаётся)."""
from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import hashlib
import io
import json
import math
import os
import socket
import subprocess
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SALAD = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, SALAD)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', 'render_gpu')))       # bench_run (group_state/instances/stop_and_verify)
import kit_driver as KD  # noqa: E402
import kit_worker as KW  # noqa: E402
from kit_driver import Gateway, say  # noqa: E402

WORK_TYPE = 'steny_maska'                                          # профиль ресурсов: rules/salad-resources.json
PORT = 8000
PREFIX = 'trial-steny'
WORKER = os.path.join(HERE, 'worker_steny.py')
SETI = os.path.join(HERE, 'seti.py')
NAMED_VARIANTS = ('full', 't512', 'g1024', 'L768', 'L1024')        # те же имена, что seti.VARIANTS (сторож — tests_steny.py)
NETS = ('mitunet', 'openbim', 'cubicasa')
LONG_VARIANTS = ('L768', 'L1024')                                  # только cubicasa; остальные — только mitunet/openbim
ARGMAX_NETS = ('openbim', 'cubicasa')


def fits(net: str, variant: str) -> bool:
    return (net == 'cubicasa') == (variant in LONG_VARIANTS)


def thr_name(t) -> str:
    return 'argmax' if t == 'argmax' else 't%03d' % round(float(t) * 100)


def worker_bundle() -> tuple[list[str], str]:
    return KW.bundle(WORKER, {'kit_worker': os.path.join(SALAD, 'kit_worker.py'), 'seti': SETI})


# ---------------------------------------------------------------- общий пул
class Pool:
    def __init__(self, root: str, alive=lambda pid: os.path.isdir(f'/proc/{pid}')):
        self.root, self.alive = root, alive
        for d in ('claims', 'failed'):
            os.makedirs(os.path.join(root, d), exist_ok=True)

    @contextlib.contextmanager
    def lock(self):
        with open(os.path.join(self.root, 'pool.lock'), 'a') as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def tasks(self) -> list[dict]:
        p = os.path.join(self.root, 'pool.jsonl')
        if not os.path.isfile(p):
            return []
        with open(p, encoding='utf-8') as f:
            return list({t['task']: t for t in (json.loads(s) for s in f if s.strip())}.values())

    def add(self, sheets: list[tuple[str, str]], nets: list[str], variants: list[str], thr: list) -> int:
        have = {t['task'] for t in self.tasks()}
        new = []
        for name, path in sheets:
            with open(path, 'rb') as f:
                data = f.read()
            for net in nets:
                ths = [t for t in thr if t != 'argmax' or net in ARGMAX_NETS]
                for v in (x for x in variants if fits(net, x) and ths):
                    h = hashlib.sha256(data + json.dumps([net, v, ths]).encode()).hexdigest()[:10]
                    tid = f'{net}-{v}-{name}-{h}'
                    if tid not in have:
                        have.add(tid)
                        new.append({'task': tid, 'name': name, 'path': os.path.abspath(path), 'net': net, 'variant': v, 'thr': ths})
        with self.lock(), open(os.path.join(self.root, 'pool.jsonl'), 'a', encoding='utf-8') as f:
            f.writelines(json.dumps(t, ensure_ascii=False) + '\n' for t in new)
        return len(new)

    def out_dir(self, t: dict) -> str:
        return os.path.join(self.root, f"{t['net']}-{t['variant']}")

    @staticmethod
    def _read(path: str) -> dict:
        try:
            with open(path, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _write(path: str, obj: dict) -> None:
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(path + '.tmp', path)

    def state(self, t: dict) -> str:
        """done | claimed | failed (два отказа) | pending"""
        if self._read(os.path.join(self.out_dir(t), 'meta', t['name'] + '.json')).get('task') == t['task']:
            return 'done'
        c = self._read(os.path.join(self.root, 'claims', t['task'] + '.json'))
        if c and not c.get('released') and self.alive(c.get('pid')):
            return 'claimed'
        return 'failed' if self._read(os.path.join(self.root, 'failed', t['task'] + '.json')).get('n', 0) >= 2 else 'pending'

    def counts(self) -> dict:
        out: dict = {}
        for t in self.tasks():
            row = out.setdefault(f"{t['net']}-{t['variant']}", {'done': 0, 'claimed': 0, 'failed': 0, 'pending': 0})
            row[self.state(t)] += 1
        return out

    def pending(self) -> int:
        return sum(r['pending'] for r in self.counts().values())

    def claim(self, pid: int, n: int) -> list[dict]:
        """До n заданий ПОРОВНУ между гипотезами: сперва сеть с наименьшим числом взятых/готовых, внутри неё — такой же вариант."""
        with self.lock():
            queue: dict = {}
            by_net: dict = {}
            by_var: dict = {}
            for t in self.tasks():
                s = self.state(t)
                k = (t['net'], t['variant'])
                by_net.setdefault(t['net'], 0)
                by_var.setdefault(k, 0)
                if s in ('done', 'claimed'):
                    by_net[t['net']] += 1
                    by_var[k] += 1
                elif s == 'pending':
                    queue.setdefault(k, []).append(t)
            got = []
            while len(got) < n and queue:
                k = min(queue, key=lambda x: (by_net[x[0]], by_var[x], x))
                t = queue[k].pop(0)
                if not queue[k]:
                    del queue[k]
                by_net[k[0]] += 1
                by_var[k] += 1
                self._write(os.path.join(self.root, 'claims', t['task'] + '.json'), {'pid': pid, 'host': socket.gethostname(), 'ts': time.time()})
                got.append(t)
            return got

    def release(self, tasks: list[dict]) -> None:
        for t in tasks:
            self._write(os.path.join(self.root, 'claims', t['task'] + '.json'), {'released': True, 'ts': time.time()})

    def fail(self, t: dict, error: str) -> None:
        p = os.path.join(self.root, 'failed', t['task'] + '.json')
        self._write(p, {'n': self._read(p).get('n', 0) + 1, 'error': str(error)[:300]})
        self.release([t])

    def save(self, t: dict, data: bytes, extra: dict) -> dict:
        """zip воркера → маски, вероятность, meta (meta — последней: по ней задание считается готовым). Имена файлов — только свои, из задания."""
        z = zipfile.ZipFile(io.BytesIO(data))
        meta = json.loads(z.read('meta.json'))
        want = [(f'mask-{thr_name(x)}.png', thr_name(x), '.png') for x in t['thr']] + [('prob.png', 'prob', '.png')]
        if 'prob.npz' in z.namelist():
            want.append(('prob.npz', 'prob', '.npz'))
        blobs = [(sub, ext, z.read(member)) for member, sub, ext in want]               # нет файла в архиве — KeyError ДО записи
        for sub, ext, blob in blobs:
            d = os.path.join(self.out_dir(t), sub)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, t['name'] + ext), 'wb') as f:
                f.write(blob)
        meta.update(task=t['task'], sheet=t['path'], **extra)
        os.makedirs(os.path.join(self.out_dir(t), 'meta'), exist_ok=True)
        self._write(os.path.join(self.out_dir(t), 'meta', t['name'] + '.json'), meta)
        return meta


# ---------------------------------------------------------------- отправка и приём
def job_body(t: dict, npz: bool) -> dict:
    with open(t['path'], 'rb') as f:
        img = base64.b64encode(f.read()).decode()
    return {'job_id': t['task'], 'img_b64': img, 'net': t['net'], 'variant': t['variant'], 'thr': t['thr'], 'npz': npz}


class Chunks:
    """Порция заданий = одно «задание» драйвера. Взятое держим до результата; прерванная порция (пропала нода) отправляется заново теми же заданиями."""

    def __init__(self, pool: Pool, size: int, npz: bool = False, pid: int | None = None):
        self.pool, self.size, self.npz, self.pid = pool, size, npz, pid or os.getpid()
        self.held: dict[str, list[dict]] = {}

    def submit(self, gw, key: str, t: float) -> tuple[dict | None, dict]:
        tasks = [x for x in self.held.get(key, []) if self.pool.state(x) != 'done'] or self.pool.claim(self.pid, self.size)
        self.held[key] = tasks
        if not tasks:
            return None, {'nothing_to_send': True}
        for x in tasks:
            body = job_body(x, self.npz)
            c, r, _i = KD.post_job(gw, '/jobs', body, f"/jobs/{x['task']}", say_fn=say)
            if c == -1:                                                        # воркер задания не видит; job_id идемпотентен — один повтор
                c, r, _i = KD.post_job(gw, '/jobs', body, f"/jobs/{x['task']}", say_fn=say)
            if c != 202:
                say(f"задание {x['task']}: POST → {c}", str(r)[:200])
                self.pool.release(tasks)
                self.held.pop(key, None)
                return None, {'http': c, 'detail': r, 'task': x['task']}
        say(f'порция {key}: отправлено {len(tasks)} —', ', '.join(sorted({f"{x['net']}-{x['variant']}" for x in tasks})))
        return {'key': key, 'id': f'{key}-{int(t)}', 't0': t, 'tasks': tasks, 'ok': 0, 'bad': {}, 'seen': set()}, {}

    def poll(self, gw, cur: dict, t: float) -> tuple[str, dict]:
        c, r = gw.call('GET', '/jobs', timeout=60)
        if c != 200:
            return 'running', {}                                               # шлюз моргнул — не провал; зависание ловят потолок денег и сторож хода
        views = {j['job_id']: j for j in (r or {}).get('jobs', []) if j}
        for x in cur['tasks']:
            tid = x['task']
            v = views.get(tid)
            if tid in cur['seen'] or v is None or v['status'] in ('queued', 'running'):
                continue
            if v['status'] == 'failed':
                self.pool.fail(x, v.get('error'))
                cur['bad'][tid] = v.get('error')
                cur['seen'].add(tid)
                continue
            c2, data = gw.call('GET', f'/jobs/{tid}/result', timeout=300, raw=True)
            if c2 != 200 or not data:
                continue
            if hashlib.sha256(data).hexdigest() != v.get('sha256'):
                self.pool.fail(x, 'sha256 результата не сошёлся')
                cur['bad'][tid] = 'sha256'
            else:
                self.pool.save(x, data, {'wall_s': v.get('wall_s')})
                cur['ok'] += 1
            cur['seen'].add(tid)
        if len(cur['seen']) < len(cur['tasks']):
            return 'running', {}
        info = {'ok': cur['ok'], 'total': len(cur['tasks']), 'metrics': {'ok': cur['ok'], 'total': len(cur['tasks']), 'failed': cur['bad']}}
        self.held.pop(cur['key'], None)
        if cur['ok'] == 0:
            return 'failed', {'status': 'failed', 'error': f'ни одно задание порции не вышло: {list(cur["bad"].values())[:3]}', **info}
        return 'done', info

    def release_all(self) -> None:
        for tasks in self.held.values():
            self.pool.release([x for x in tasks if self.pool.state(x) != 'done'])
        self.held.clear()


def make_spec(a, chunks: Chunks) -> KD.Spec:
    pool = chunks.pool
    command, z = worker_bundle()
    card = KD.resource_profile(WORK_TYPE)['card']

    def build(name, class_id, auth):
        env = {'PORT': str(PORT), 'MAX_LIFETIME_S': str(a.max_min * 60 + 600), 'IDLE_S': str(a.idle_s), 'KIT_WORKER_Z': z, 'DEPLOYMENT_EPOCH': f'20261205-{name}'}
        return KD.group_body(name, a.image, a.tier, class_id, PORT, env, auth, command, work_type=WORK_TYPE, card=card)

    def preflight():
        todo = [t for t in pool.tasks() if pool.state(t) == 'pending']
        miss = [t['path'] for t in todo if not os.path.isfile(t['path'])]
        if miss or not todo:
            return False, f'нет входных файлов: {miss[:3]}' if miss else 'в пуле нет заданий (--add)'
        return True, f'заданий в очереди: {len(todo)}'

    def before_job(key, cost, cap):
        return None if chunks.held.get(key) or pool.pending() else 'очередь пуста'

    n = math.ceil(max(pool.pending(), 1) / a.chunk) + 20
    return KD.Spec(prefix=PREFIX, card=card, model='steny-maska', jobs=[f'p{i:03d}' for i in range(n)], build_body=build, work_type=WORK_TYPE, submit=chunks.submit, poll=chunks.poll,
                   preflight=preflight, before_job=before_job, ready_keys=('version', 'libs', 'device'), z_keys=('KIT_WORKER_Z',), worker_file=WORKER)


# ---------------------------------------------------------------- несколько машин: по процессу-драйверу на машину, общий пул, общий потолок делится поровну
def machine_argv(argv: list[str], i: int, suffix: str, cap: float, probe_cap: float) -> list[str]:
    return argv + ['--machines', '1', '--suffix', f'{suffix}-{i}', '--cap', f'{cap:.3f}', '--probe-cap', f'{probe_cap:.3f}']      # argparse берёт последнее значение


def run_many(a, argv: list[str], popen=subprocess.Popen, sleep=time.sleep) -> int:
    cap = a.cap / a.machines
    probe_cap = min(a.probe_cap, cap)
    procs = []
    for i in range(1, a.machines + 1):
        log = os.path.join(a.out, f'driver-{a.suffix}-{i}.log')
        cmd = [sys.executable, '-u', os.path.abspath(__file__)] + machine_argv(argv, i, a.suffix, cap, probe_cap)
        procs.append((i, popen(cmd, stdout=open(log, 'ab'), stderr=subprocess.STDOUT), log))
        say(f'машина {i}: группа {PREFIX}-{a.suffix}-{i}, потолок ${cap:.3f}, журнал {log}')
        sleep(5)
    rc = 0
    for i, p, log in procs:
        code = p.wait()
        say(f'машина {i}: конец, код {code} ({log})')
        rc = rc or code
    return rc


# ---------------------------------------------------------------- бесплатная сверка на этой машине
def run_local(a, pool: Pool) -> int:
    """Тот же код доставки (bundle → env), тот же воркер и те же submit/poll; веса из --weights, расчёт на CPU. Ничего не платит."""
    command, z = worker_bundle()
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    env = dict(os.environ, PORT=str(port), KIT_WORKER_Z=z, STENY_WEIGHTS=os.path.abspath(a.weights), STENY_DEVICE='cpu', MAX_LIFETIME_S=str(a.max_min * 60), IDLE_S='900',
               KIT_DISK_TEST_DIR=a.out)
    env.pop('PYTHONPATH', None)
    logf = open(os.path.join(a.out, 'worker-local.log'), 'ab')
    p = subprocess.Popen([a.python, '-I', '-B'] + command[1:], env=env, stdout=logf, stderr=subprocess.STDOUT, cwd=a.out)
    gw = Gateway(f'http://127.0.0.1:{port}', '')
    chunks = Chunks(pool, a.chunk, a.npz)
    t0, rc, taken = time.time(), 1, 0
    try:
        while True:
            c, h = gw.call('GET', '/health', timeout=10)
            if c == 200 and h.get('phase') == 'ready':
                say('воркер готов:', {k: h.get(k) for k in ('version', 'libs', 'device')})
                break
            if (c == 200 and h.get('phase') == 'broken') or p.poll() is not None or time.time() - t0 > 300:
                say('воркер не поднялся:', (h or {}).get('error') if c == 200 else c)
                return 3
            time.sleep(1)
        for i in range(10 ** 6):
            if a.limit and taken >= a.limit:
                break
            chunks.size = min(a.chunk, a.limit - taken) if a.limit else a.chunk
            cur, info = chunks.submit(gw, f'p{i:03d}', time.time())
            if cur is None:
                rc = 0 if info.get('nothing_to_send') else 2
                break
            taken += len(cur['tasks'])
            while True:
                status, res = chunks.poll(gw, cur, time.time())
                if status != 'running':
                    say('порция', status, json.dumps(res.get('metrics'), ensure_ascii=False)[:300])
                    break
                time.sleep(2)
        else:
            rc = 0
        rc = 0 if a.limit and taken >= a.limit else rc
    finally:
        chunks.release_all()
        gw.call('POST', '/shutdown', {}, timeout=10)
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()                                                           # свой дочерний процесс
    return rc


def read_sheets(path: str) -> list[tuple[str, str]]:
    with open(path, encoding='utf-8') as f:
        rows = [s.rstrip('\n').split('\t') for s in f if s.strip() and not s.startswith('#')]
    return [(r[0], r[1]) for r in rows]


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', default='', help='папка пула и результатов')
    ap.add_argument('--add', default='', help='добавить в пул листы из tsv «имя<TAB>путь»')
    ap.add_argument('--nets', default=','.join(NETS))
    ap.add_argument('--variants', default='full', help=f'из {",".join(NAMED_VARIANTS)}')
    ap.add_argument('--thr', default='0.5', help='пороги через запятую; argmax — только openbim и cubicasa (у cubicasa это и есть маска r5)')
    ap.add_argument('--status', action='store_true')
    ap.add_argument('--chunk', type=int, default=12, help='заданий в порции одной машины')
    ap.add_argument('--npz', action='store_true', help='класть ещё и prob.npz (float16)')
    ap.add_argument('--machines', type=int, default=1)
    ap.add_argument('--image', default='', help='образ группы: имя@sha256:digest')
    ap.add_argument('--tier', default='low', type=KD.tier_arg, help='только low (владелец TG 5947)')
    ap.add_argument('--cap', type=float, default=1.0, help='общий потолок на ВСЕ машины, $')
    ap.add_argument('--probe-cap', type=float, default=0.3, help='потолок машины, пока не готова первая порция, $')
    ap.add_argument('--max-min', type=int, default=60)
    ap.add_argument('--running-min', type=int, default=30)
    ap.add_argument('--health-min', type=int, default=8)
    ap.add_argument('--start-min', type=int, default=20)
    ap.add_argument('--ready-min', type=int, default=15)
    ap.add_argument('--stall-min', type=int, default=5)
    ap.add_argument('--stall-gb', type=float, default=0.05)
    ap.add_argument('--job-min', type=int, default=0)
    ap.add_argument('--idle-s', type=int, default=600)
    ap.add_argument('--suffix', default=KD.new_suffix())
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--stop-only', action='store_true')
    ap.add_argument('--local', action='store_true')
    ap.add_argument('--weights', default='', help='--local: папка с mitunet.pth и openbim.pt (prepare_weights.py)')
    ap.add_argument('--python', default=sys.executable, help='--local: интерпретатор с torch и segmentation-models-pytorch')
    ap.add_argument('--limit', type=int, default=0, help='--local: не больше N заданий')
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    a = parser().parse_args(argv)
    if a.stop_only:
        import bench_run as BR
        import migrate_groups as MG
        MG.env_from_file()
        return 0 if KD.stop_ladder(BR, f'{PREFIX}-{a.suffix}') else 1          # и ступени выше (…m, …h): убитый после подъёма тарифа драйвер сам их не погасит
    if not a.out:
        sys.exit('нужен --out')
    os.makedirs(a.out, exist_ok=True)
    pool = Pool(os.path.abspath(a.out))
    if a.add:
        nets, variants = a.nets.split(','), a.variants.split(',')
        if set(nets) - set(NETS) or set(variants) - set(NAMED_VARIANTS):
            sys.exit(f'сети из {NETS}, варианты из {NAMED_VARIANTS}')
        thr = [t if t == 'argmax' else float(t) for t in a.thr.split(',')]
        print('добавлено заданий:', pool.add(read_sheets(a.add), nets, variants, thr))
    if a.add or a.status:
        print(json.dumps(pool.counts(), ensure_ascii=False))
        return 0
    if a.local:
        if not a.weights:
            sys.exit('--local: нужен --weights')
        return run_local(a, pool)
    if not a.image:
        sys.exit('нужен --image')
    if a.machines > 1:
        return run_many(a, argv)
    import bench_run as BR
    import migrate_groups as MG
    chunks = Chunks(pool, a.chunk, a.npz)
    try:
        return KD.run_probe(a, MG, BR, make_spec(a, chunks))
    finally:
        chunks.release_all()
        print(json.dumps(pool.counts(), ensure_ascii=False))


if __name__ == '__main__':
    sys.exit(main())
