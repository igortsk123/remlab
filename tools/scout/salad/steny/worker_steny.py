#!/usr/bin/env python3
"""ВОРКЕР SALAD «МАСКА СТЕН» (T-20261205-18). Общий набор — `kit_worker`; сети — модуль `seti` (оба едут в env группы). В образе только библиотеки и веса (`STENY_WEIGHTS`).

Одно задание = один лист × сеть × вариант (очередь на ноде — один поток на видеокарту).
  POST /jobs  {job_id, img_b64 (PNG/JPEG), net: mitunet|openbim|cubicasa, variant: имя из seti.VARIANTS или словарь, thr: [0.5, …, 'argmax'], npz: bool} → 202
  GET  /jobs  → {jobs: [{job_id, status, error, wall_s, infer_s, peak_vram_mb, size, bytes, sha256}], total, queued, running, done, failed}
  GET  /jobs/<id>/result → zip: mask-<порог>.png (0/255, размер листа), prob.png (вероятность стены ×255), meta.json, [prob.npz]"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import queue
import re
import sys
import threading
import time
import traceback
import zipfile

import kit_worker as KW

VERSION = 'steny-1'
JOB_RE = re.compile(r'^[A-Za-z0-9._\-]{1,150}$')
MAX_BODY = 40 * 2 ** 20
MAX_SIDE = 8000
log = logging.getLogger('steny')


def parse_job(b: dict, seti) -> dict:
    """Проверка тела задания; плохое — ValueError с причиной (400, задание не берём)."""
    jid, net = str(b.get('job_id') or ''), str(b.get('net') or '')
    if not JOB_RE.fullmatch(jid):
        raise ValueError('job_id: буквы, цифры, . _ -, до 150 знаков')
    if net not in seti.WEIGHTS:
        raise ValueError(f'net: один из {sorted(seti.WEIGHTS)}')
    v = b.get('variant')
    v = seti.VARIANTS.get(v) if isinstance(v, str) else v
    if not isinstance(v, dict) or v.get('mode') not in seti.MODES[net]:
        raise ValueError(f'variant: имя из {sorted(seti.VARIANTS)} или словарь; для {net} режимы {seti.MODES[net]}')
    if v['mode'] == 'tile' and not (64 <= int(v.get('win', 0)) <= 4096 and 0 <= int(v.get('overlap', -1)) < int(v['win'])):
        raise ValueError('tile: win 64…4096, overlap 0…win-1')
    if v['mode'] == 'long' and not 256 <= int(v.get('L', 0)) <= 2048:
        raise ValueError('long: L 256…2048')
    thr = b.get('thr') or [0.5]
    if not (isinstance(thr, list) and 1 <= len(thr) <= 8 and all((t == 'argmax' and net in seti.ARGMAX_NETS) or (isinstance(t, (int, float)) and 0 < t < 1) for t in thr)):
        raise ValueError('thr: список порогов 0…1 (для openbim и cubicasa ещё "argmax")')
    img = base64.b64decode(str(b.get('img_b64') or ''), validate=True)
    if not (img[:8] == b'\x89PNG\r\n\x1a\n' or img[:3] == b'\xff\xd8\xff'):
        raise ValueError('img_b64: PNG или JPEG')
    return {'job_id': jid, 'net': net, 'variant': v, 'thr': thr, 'npz': bool(b.get('npz')), 'img': img}


def run_one(job: dict, seti, model, device: str, on_tile=None) -> tuple[bytes, dict]:
    """Лист → zip результата и мета. Чистая работа без HTTP — её же гоняет проверка в образе."""
    import cv2
    import numpy as np
    rgb = seti.decode(job['img'], job['net'])
    if rgb is None:
        raise ValueError('картинка не читается')
    h, w = rgb.shape[:2]
    if max(h, w) > MAX_SIDE:
        raise ValueError(f'лист {w}×{h} больше {MAX_SIDE}')
    cuda = device.startswith('cuda')
    if cuda:
        import torch
        torch.cuda.reset_peak_memory_stats()
    t0 = time.time()
    p = seti.predict(model, job['net'], rgb, job['variant'], device, on_tile=on_tile)
    infer = time.time() - t0
    meta = {'net': job['net'], 'variant': job['variant'], 'thr': job['thr'], 'size': [w, h], 'infer_s': round(infer, 3), 'device': device, 'share': {}}
    if cuda:
        meta['peak_vram_mb'] = round(torch.cuda.max_memory_allocated() / 2 ** 20)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as z:
        for t in job['thr']:
            m = seti.mask(p, job['net'], t)
            meta['share'][seti.thr_name(t)] = round(float((m > 0).mean()), 4)
            z.writestr(f'mask-{seti.thr_name(t)}.png', cv2.imencode('.png', m)[1].tobytes())
        wall = seti.wall_prob(p, job['net'])
        z.writestr('prob.png', cv2.imencode('.png', np.clip(wall * 255, 0, 255).astype(np.uint8))[1].tobytes())
        if job['npz']:
            a = io.BytesIO()
            np.savez_compressed(a, wall=wall.astype(np.float16))
            z.writestr('prob.npz', a.getvalue())
        z.writestr('meta.json', json.dumps(meta, ensure_ascii=False))
    return buf.getvalue(), meta


class Pool:
    """Очередь ноды: один поток считает по порядку. Один job_id — одна работа (повтор POST возвращает то же задание)."""

    def __init__(self, state, compute):
        self.state, self.compute = state, compute
        self.jobs: dict[str, dict] = {}
        self.q: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    def submit(self, job: dict) -> dict:
        with self.lock:
            old = self.jobs.get(job['job_id'])
            if old is not None:
                return old
            j = self.jobs[job['job_id']] = {'job_id': job['job_id'], 'status': 'queued', 'error': None, 't_in': time.time()}
            self.state.busy = True
        self.q.put((j, job))
        return j

    def counts(self) -> dict:
        with self.lock:
            v = [j['status'] for j in self.jobs.values()]
        return {'total': len(v), 'queued': v.count('queued'), 'running': v.count('running'), 'done': v.count('done'), 'failed': v.count('failed')}

    def view(self, jid: str) -> dict | None:
        j = self.jobs.get(jid)
        return None if j is None else {k: v for k, v in j.items() if k not in ('zip', 't_in')}

    def _loop(self) -> None:
        while True:
            j, job = self.q.get()
            self.state.begin_job(j['job_id'])
            self.state.step(f"{job['net']}: считаю")
            j['status'] = 'running'
            try:
                data, meta = self.compute(job, lambda i, n: self.state.step(f"{job['net']}: окно {i}/{n}"))
                j.update(zip=data, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), **{k: meta[k] for k in ('infer_s', 'size', 'share', 'peak_vram_mb') if k in meta})
                j['status'] = 'done'
            except Exception as exc:                           # noqa: BLE001 — причина всегда в error
                j['status'], j['error'] = 'failed', f'{type(exc).__name__}: {str(exc)[:300]}'
                log.error('задание %s: %s', j['job_id'], traceback.format_exc())
                if KW.fatal_cuda(exc):                         # урок 744: процесс после фатальной ошибки CUDA новых заданий не берёт — драйвер гасит ноду
                    self.state.phase, self.state.error = 'broken', j['error']
            j['wall_s'] = round(time.time() - j['t_in'], 3)
            self.state.end_job()
            with self.lock:
                self.state.busy = any(x['status'] in ('queued', 'running') for x in self.jobs.values())


class Handler(KW.KitHandler):
    pool: Pool = None
    seti = None

    def handle_get(self, path: str) -> bool:
        if path == '/jobs':
            self.send_json(200, {'jobs': [self.pool.view(k) for k in list(self.pool.jobs)], **self.pool.counts()})
            return True
        m = re.fullmatch(r'^/jobs/([A-Za-z0-9._\-]+)(/result)?$', path)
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
            self.send_bytes(200, self.pool.jobs[m.group(1)]['zip'], 'application/zip')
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
        try:
            job = parse_job(b, self.seti)
        except (ValueError, TypeError, KeyError) as exc:
            self.send_json(400, {'error': str(exc)[:200]})
            return True
        j = self.pool.submit(job)
        self.send_json(202, {'job_id': job['job_id'], 'status': j['status']})
        return True


def main() -> int:
    import seti
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s %(message)s')
    root = os.environ.get('STENY_WEIGHTS', '/opt/weights')
    state = KW.State()
    wd = KW.Watchdog(float(os.environ.get('MAX_LIFETIME_S', '3600')), float(os.environ.get('IDLE_S', '600')))
    stop = threading.Event()
    models: dict = {}
    info: dict = {}

    def warm():
        import torch
        import segmentation_models_pytorch as smp
        dev = os.environ.get('STENY_DEVICE') or ('cuda' if torch.cuda.is_available() else 'cpu')
        if dev == 'cpu' and not os.environ.get('STENY_DEVICE'):
            raise RuntimeError('видеокарты не видно (cuda недоступна) — на CPU платную ноду не гоняю')
        for net, fname in seti.WEIGHTS.items():
            models[net] = seti.load(net, os.path.join(root, fname), dev)
            state.weights[net] = 'загружена'
        info.update(device=dev, libs={'torch': torch.__version__, 'smp': smp.__version__})

    def compute(job, on_tile):
        return run_one(job, seti, models[job['net']], info['device'], on_tile)

    pool = Pool(state, compute)
    handler = Handler.bind(state, wd, stop, VERSION, health_extra=lambda: {**info, 'pool': pool.counts()}, pool=pool, seti=seti)
    log.info('воркер %s: веса %s', VERSION, root)
    return KW.serve(handler, state, wd, stop, [('loading', warm)], log=log)


if __name__ == '__main__':
    sys.exit(main())
