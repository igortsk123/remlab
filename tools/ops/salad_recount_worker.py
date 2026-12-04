#!/usr/bin/env python3
"""ВОРКЕР ПЕРЕСЧЁТОВ НА SALAD (T-20261204-24, план uskorenie-01 Ш2). Работает внутри контейнера; драйвер — `tools/ops/salad_recount.py`.

Скелет (сервер на `::`, `/health`, автостоп) — `tools/scout/salad/kit_worker.py`; код едет в env группы (`kit_worker.bundle`), образ — только зависимости.
Задание не знает, что считает: драйвер присылает код репозитория по SHA, общие файлы, команду и входы; воркер запускает команду и отдаёт назад объявленные папки выхода.

POST /code   {sha, code_z, code_dir, common_z, cmd, env, timeout_s}   — один раз на процесс воркера
POST /job    {id, files_z, data, args, outputs}                       — ответ сразу, счёт в пуле PROCS
GET  /jobs   → {boot, sha, jobs: {id: {status, sek, note}}, procs, cpu, load}   (`boot` меняется при перезапуске — драйвер заново прогоняет контрольное задание)
GET  /result/<id> → tgz папок выхода (имена — пути от корня без ведущей «/»)

Пути в контейнере те же, что на нашей машине (`RECOUNT_ROOT` пуст), поэтому файлы выхода сравнимы побайтно; тесты задают свой `RECOUNT_ROOT`."""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import kit_worker as KW

log = logging.getLogger('recount')
MAX_BODY = 120_000_000


def unpack(b64: str, dest: str) -> None:
    """tgz из base64 в `dest`. Имена только относительные и без `..`; filter='data' не даёт выйти за `dest` ссылками."""
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(b64)), mode='r:gz') as t:
        for m in t.getmembers():
            if m.name.startswith('/') or '..' in m.name.split('/'):
                raise ValueError(f'чужой путь в архиве: {m.name}')
        os.makedirs(dest, exist_ok=True)
        t.extractall(dest, filter='data')


def cpu_name() -> str:
    try:
        with open('/proc/cpuinfo', encoding='utf-8') as f:
            for line in f:
                if line.startswith('model name'):
                    return line.split(':', 1)[1].strip()
    except OSError:
        pass
    return '?'


class Engine:
    def __init__(self, root: str = '', procs: int = 0, state=None, work: str | None = None):
        self.root = root.rstrip('/')
        self.procs = procs or os.cpu_count() or 4
        self.state = state
        self.boot = uuid.uuid4().hex[:12]
        self.code: dict = {}
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(self.procs)
        self.work = work or tempfile.mkdtemp(prefix='recount-')

    def at(self, path: str) -> str:
        """Путь задания (абсолютный) → путь на этой машине."""
        return self.root + path

    def _busy(self) -> None:
        if self.state is not None:
            self.state.busy = any(j['status'] in ('queued', 'running') for j in self.jobs.values())

    def set_code(self, body: dict) -> tuple[int, dict]:
        with self.lock:
            if self.code.get('sha') != body['sha']:
                unpack(body['code_z'], self.at(body['code_dir']))
                unpack(body['common_z'], self.root or '/')
                self.code = {k: body[k] for k in ('sha', 'cmd', 'env', 'timeout_s')}
        return 200, {'ok': True, 'sha': self.code['sha']}

    def add(self, body: dict) -> tuple[int, dict]:
        with self.lock:
            if not self.code:
                return 409, {'error': 'нет кода'}
            jid = body['id']
            if jid not in self.jobs or self.jobs[jid]['status'] == 'failed':      # повтор упавшего — считаем заново
                unpack(body['files_z'], self.root or '/')
                self.jobs[jid] = {'status': 'queued', 'sek': 0, 'note': '', 'outputs': body['outputs']}
                self._busy()
                self.pool.submit(self._run, jid, body)
        return 202, {'ok': True}

    def _command(self, jid: str, body: dict) -> list[str]:
        data = os.path.join(self.work, f'{len(self.jobs)}-{uuid.uuid4().hex[:8]}.json')
        with open(data, 'w', encoding='utf-8') as f:
            json.dump(body.get('data'), f, ensure_ascii=False)
        sub = {'{root}': self.root, '{data}': data, **{'{%s}' % k: str(v) for k, v in (body.get('args') or {}).items()}}
        out = []
        for i, tok in enumerate(self.code['cmd']):
            if i == 0 and tok == 'python':
                tok = sys.executable
            for k, v in sub.items():
                tok = tok.replace(k, v)
            out.append(tok)
        return out

    def _run(self, jid: str, body: dict) -> None:
        j = self.jobs[jid]
        j['status'], t0 = 'running', time.time()
        try:
            for p in body['outputs']:                              # прежний выход (контроль, повтор) — в сторону: расчёт не должен видеть свои старые файлы
                if os.path.exists(self.at(p)):
                    os.rename(self.at(p), f'{self.at(p).rstrip("/")}.prev-{uuid.uuid4().hex[:8]}')
            r = subprocess.run(self._command(jid, body), capture_output=True, text=True, timeout=self.code['timeout_s'],
                               env={**os.environ, **{k: str(v) for k, v in (self.code['env'] or {}).items()}})
            missing = [p for p in body['outputs'] if not os.path.exists(self.at(p))]
            if r.returncode != 0:
                j.update(status='failed', note=f'код выхода {r.returncode}: {(r.stderr or r.stdout)[-800:]}')
            elif missing:
                j.update(status='failed', note=f'нет выхода: {missing[:3]}')
            else:
                j.update(status='done', note=(r.stdout or '')[-300:])
        except Exception as exc:                                   # noqa: BLE001 — задание не должно ронять воркер
            j.update(status='failed', note=f'{type(exc).__name__}: {str(exc)[:300]}')
        j['sek'] = round(time.time() - t0, 1)
        log.info('задание %s %s %.0f с', jid, j['status'], j['sek'])
        self._busy()

    def view(self) -> dict:
        return {'boot': self.boot, 'sha': self.code.get('sha'), 'procs': self.procs, 'cpus': os.cpu_count(), 'cpu': cpu_name(), 'load': os.getloadavg()[0],
                'jobs': {k: {x: v[x] for x in ('status', 'sek', 'note')} for k, v in self.jobs.items()}}

    def result(self, jid: str) -> bytes | None:
        j = self.jobs.get(jid)
        if not j or j['status'] != 'done':
            return None
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as t:
            for p in j['outputs']:
                t.add(self.at(p), arcname=p.lstrip('/'))
        return buf.getvalue()

    def handle(self, method: str, path: str, body: dict | None):
        """Один вход для HTTP и тестов: → (код, словарь | байты | None если пути нет)."""
        try:
            if method == 'POST' and path == '/code':
                return self.set_code(body)
            if method == 'POST' and path == '/job':
                return self.add(body)
            if method == 'GET' and path == '/jobs':
                return 200, self.view()
            if method == 'GET' and path.startswith('/result/'):
                raw = self.result(path.split('/', 2)[2])
                return (200, raw) if raw is not None else (404, {'error': 'нет результата'})
        except Exception as exc:                                   # noqa: BLE001
            log.exception('%s %s', method, path)
            return 500, {'error': f'{type(exc).__name__}: {str(exc)[:300]}'}
        return None


class Handler(KW.KitHandler):
    engine: Engine = None

    def _answer(self, res) -> bool:
        if res is None:
            return False
        code, obj = res
        if isinstance(obj, bytes):
            self.send_bytes(code, obj, 'application/gzip')
        else:
            self.send_json(code, obj)
        return True

    def handle_get(self, path):
        return self._answer(self.engine.handle('GET', path, None))

    def handle_post(self, path):
        body = self.read_json(MAX_BODY)
        if body is None:
            return True
        return self._answer(self.engine.handle('POST', path, body))


def bound_handler(engine: Engine, state, watchdog, stop):
    return Handler.bind(state, watchdog, stop, 'recount-1', health_extra=lambda: {'procs': engine.procs, 'boot': engine.boot}, engine=engine)


def main() -> int:
    logging.basicConfig(stream=sys.stdout, level=logging.INFO, format='%(asctime)s %(message)s')
    if not (os.environ.get('KIT_WORKER_Z') or os.environ.get('RECOUNT_ROOT')):
        # без своего корня пути заданий настоящие: на нашей машине воркер отодвинул бы готовые выходы
        log.error('запускать только в контейнере (command из kit_worker.bundle) или с RECOUNT_ROOT')
        return 2
    state = KW.State()
    engine = Engine(os.environ.get('RECOUNT_ROOT', ''), int(os.environ.get('PROCS') or 0), state)
    wd = KW.Watchdog(float(os.environ.get('MAX_LIFETIME_S') or 3600), float(os.environ.get('IDLE_S') or 600))
    stop = threading.Event()
    return KW.serve(bound_handler(engine, state, wd, stop), state, wd, stop, [('loading', lambda: None)], log=log)


if __name__ == '__main__':
    sys.exit(main())
