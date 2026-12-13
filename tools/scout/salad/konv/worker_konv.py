#!/usr/bin/env python3
"""ВОРКЕР SALAD «ШАГ КОНВЕЙЕРА» (T-20261213-salad-prov): бесплатный шаг конвейера (форма, цвет, упаковка, лист) на машине Salad, когда ядра pakardev заняты.
Образ — только среда (python, node, Chromium, gltfpack); КОД ЕДЕТ В ЗАДАНИИ (`kod.zip` внутри zip задания) и считает `tools/scout/konveyer/na_uzle.py` из него.
Воркер едет в env группы (`kit_worker.bundle`).

HTTP (порт $PORT, 8000):
  GET  /health             → фаза, что стоит в образе, счётчики заданий
  POST /jobs               {"job_id", "zadanie" (base64 zip), "sha256"} → 202; повтор того же job_id не дублирует
  GET  /jobs/<id>          → {"status": queued|running|done|failed, "error", "bytes", "sha256", "run_s", "queue_s", "tail"}
  GET  /jobs/<id>/result   → otvet.zip (rezultat.json + новые/изменённые файлы товара)
Одновременно KONV_PROCS заданий (2: каждый шаг берёт 2 ядра из 4). Автостоп: MAX_LIFETIME_S / IDLE_S."""
from __future__ import annotations

import base64
import hashlib
import io
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile

if __name__ == '__main__' and not sys.modules.get('kit_worker'):
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')))
import kit_worker as KW  # noqa: E402  (на Salad модуль набора зарегистрирован в sys.modules: KW.bundle)

log = logging.getLogger('konv')
VERSION = 'konv-1'
JOB_RE = re.compile(r'^[A-Za-z0-9._\-]{1,150}$')
MAX_BODY = 160 * 2 ** 20
NA_UZLE = 'tools/scout/konveyer/na_uzle.py'


def cfg() -> dict:
    return {'procs': max(1, int(os.environ.get('KONV_PROCS', '2'))), 'timeout_s': int(os.environ.get('KONV_TIMEOUT_S', '900')),
            'work': os.environ.get('KONV_WORK', '/tmp/konv')}


def razlozhit_kod(data: bytes, jdir: str) -> str:
    """`kod.zip` из задания → `jdir/kod`. Путь наружу — отказ."""
    kod = os.path.join(jdir, 'kod')
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(io.BytesIO(z.read('kod.zip'))) as k:
        for i in k.infolist():
            if os.path.isabs(i.filename) or '..' in i.filename.split('/'):
                raise ValueError(f'плохой путь в коде: {i.filename!r}')
        k.extractall(kod)
    if not os.path.isfile(os.path.join(kod, NA_UZLE)):
        raise ValueError(f'в коде задания нет {NA_UZLE}')
    return kod


class Pool:
    def __init__(self, state, c: dict, run=subprocess.run):
        self.state, self.c, self.run = state, c, run
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.sem = threading.Semaphore(c['procs'])
        self.opened = False

    def counts(self) -> dict:
        with self.lock:
            v = [j['status'] for j in self.jobs.values()]
        return {'total': len(v), 'queued': v.count('queued'), 'running': v.count('running'), 'done': v.count('done'), 'failed': v.count('failed')}

    def _hod(self) -> None:
        n = self.counts()
        busy = n['queued'] + n['running'] > 0
        self.state.busy = busy
        if busy and not self.opened:
            self.state.begin_job('konv')
            self.opened = True
        if self.opened:
            self.state.step(f"считаю {n['running']}, в очереди {n['queued']}, готово {n['done']}, отказов {n['failed']} из {n['total']}")
        if not busy and self.opened:
            self.state.end_job()
            self.opened = False

    def submit(self, jid: str, data: bytes) -> dict:
        jdir = os.path.join(self.c['work'], jid)
        shutil.rmtree(jdir, ignore_errors=True)
        os.makedirs(os.path.join(jdir, 'tmp'))
        kod = razlozhit_kod(data, jdir)
        zad = os.path.join(jdir, 'zadanie.zip')
        with open(zad, 'wb') as f:
            f.write(data)
        j = {'status': 'queued', 'dir': jdir, 'kod': kod, 'zadanie': zad, 't_post': time.time(), 'error': '', 'tail': ''}
        with self.lock:
            self.jobs[jid] = j
        self._hod()
        threading.Thread(target=self._schitat, args=(jid,), daemon=True).start()
        return j

    def _schitat(self, jid: str) -> None:
        j = self.jobs[jid]
        with self.sem:
            j['status'], t0 = 'running', time.time()
            j['queue_s'] = round(t0 - j['t_post'], 1)
            self._hod()
            env = {**os.environ, 'KONVEYER_PAMYAT': '0', 'TMPDIR': os.path.join(j['dir'], 'tmp'), 'PYTHONDONTWRITEBYTECODE': '1'}
            env.pop('PYTHONPATH', None)
            try:
                p = self.run([sys.executable, '-u', os.path.join(j['kod'], NA_UZLE), j['dir'], j['zadanie']], cwd=j['kod'], env=env,
                             capture_output=True, text=True, timeout=self.c['timeout_s'])
                j['tail'] = (p.stdout + p.stderr)[-1500:]
                otvet = os.path.join(j['dir'], 'otvet.zip')
                if p.returncode != 0 or not os.path.isfile(otvet):
                    j['status'], j['error'] = 'failed', f'шаг на узле: код {p.returncode}: {j["tail"][-300:]}'
                else:
                    with open(otvet, 'rb') as f:
                        b = f.read()
                    j.update(status='done', otvet=otvet, bytes=len(b), sha256=hashlib.sha256(b).hexdigest())
            except subprocess.TimeoutExpired:
                j['status'], j['error'] = 'failed', f'шаг на узле не уложился в {self.c["timeout_s"]} с'
            except Exception as e:  # noqa: BLE001
                j['status'], j['error'] = 'failed', f'{type(e).__name__}: {str(e)[:200]}'
            j['run_s'] = round(time.time() - t0, 1)
            for sub in ('kod', 'progon', 'tmp', 'zadanie.zip'):
                p_ = os.path.join(j['dir'], sub)
                shutil.rmtree(p_, ignore_errors=True) if os.path.isdir(p_) else (os.path.isfile(p_) and os.remove(p_))
        log.info('задание %s: %s %s', jid, j['status'], j.get('error', ''))
        self._hod()

    def view(self, jid: str) -> dict | None:
        j = self.jobs.get(jid)
        if j is None:
            return None
        return {'job_id': jid, **{k: j.get(k) for k in ('status', 'error', 'bytes', 'sha256', 'run_s', 'queue_s', 'tail')}}


class KonvHandler(KW.KitHandler):
    pool: Pool = None

    def handle_get(self, path: str) -> bool:
        m = re.match(r'^/jobs/([A-Za-z0-9._\-]+)(/result)?$', path)
        if not m:
            return False
        v = self.pool.view(m.group(1))
        if v is None:
            self.send_json(404, {'error': 'нет такого задания'})
        elif not m.group(2):
            self.send_json(200, v)
        elif v['status'] != 'done':
            self.send_json(409, {'error': f"результата нет: статус {v['status']}"})
        else:
            with open(self.pool.jobs[m.group(1)]['otvet'], 'rb') as f:
                self.send_bytes(200, f.read(), 'application/zip')
        return True

    def handle_post(self, path: str) -> bool:
        if path != '/jobs':
            return False
        if self.state.phase != 'ready':
            self.send_json(503, {'error': f'нода не готова: фаза {self.state.phase}', 'detail': self.state.error})
            return True
        b = self.read_json(MAX_BODY)
        if b is None:
            return True
        jid = str(b.get('job_id') or '')
        if not JOB_RE.match(jid):
            self.send_json(400, {'error': 'job_id: буквы, цифры, . _ -, до 150 знаков'})
            return True
        if jid in self.pool.jobs:
            self.send_json(202, {'job_id': jid, 'status': self.pool.jobs[jid]['status'], 'repeat': True})
            return True
        try:
            data = base64.b64decode(b['zadanie'], validate=True)
            if hashlib.sha256(data).hexdigest() != b.get('sha256'):
                raise ValueError('sha256 задания не совпал')
            j = self.pool.submit(jid, data)
        except (KeyError, ValueError, TypeError, zipfile.BadZipFile) as exc:
            self.send_json(400, {'error': f'плохое задание: {str(exc)[:200]}'})
            return True
        self.send_json(202, {'job_id': jid, 'status': j['status']})
        return True


def selfcheck(run=subprocess.run) -> dict:
    """Прогрев: библиотеки, node + Chromium и gltfpack на месте — иначе нода не годится (деньги не жжём)."""
    import importlib
    info: dict = {'python': sys.version.split()[0]}
    for mod in ('numpy', 'scipy', 'trimesh', 'PIL', 'cv2', 'shapely'):
        try:
            info[mod] = getattr(importlib.import_module(mod), '__version__', 'ok')
        except ImportError as exc:
            raise RuntimeError(f'образ не годится: нет библиотеки {mod}: {exc}') from exc
    probe = "require('playwright').chromium.launch().then(async b=>{console.log(b.version()); await b.close()})"
    for name, cmd in (('chromium', ['node', '-e', probe]), ('gltfpack', ['gltfpack', '-v'])):
        p = run(cmd, capture_output=True, text=True, timeout=180)
        if p.returncode != 0:
            raise RuntimeError(f'образ не годится: {name}: {(p.stdout + p.stderr)[-200:]}')
        info[name] = p.stdout.strip()[:40]
    return info


def main() -> int:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s %(message)s')
    c = cfg()
    os.makedirs(c['work'], exist_ok=True)
    state = KW.State()
    wd = KW.Watchdog(float(os.environ.get('MAX_LIFETIME_S', '3600')), float(os.environ.get('IDLE_S', '600')))
    stop = threading.Event()
    pool = Pool(state, c)
    info: dict = {}

    def warm():
        info.update(selfcheck())
        state.weights = {'note': 'веса не нужны', 'code': 'в задании (kod.zip)'}

    handler = KonvHandler.bind(state, wd, stop, VERSION, health_extra=lambda: {'libs': info, 'pool': pool.counts(), 'procs': pool.c['procs']}, pool=pool)
    log.info('воркер %s: заданий одновременно %s', VERSION, c['procs'])
    return KW.serve(handler, state, wd, stop, [('loading', warm)], log=log)


if __name__ == '__main__':
    sys.exit(main())
