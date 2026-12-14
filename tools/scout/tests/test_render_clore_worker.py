#!/usr/bin/env python3
"""Захват задания между площадками (план render-salad-clore-01): воркер берёт только файл своей площадки. Без сети, GPU и денег."""
import json
import os
import sys
import tempfile
import time

SCOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_render_clore_worker')

tmp = tempfile.TemporaryDirectory()
os.environ['WORK'] = tmp.name
os.environ['JOB_FILE'] = 'job-clore.json'
os.environ['READY_NAME'] = 'ready-clore.json'
sys.path.insert(0, os.path.join(SCOUT, 'render_gpu'))
import jobs_proto as JP  # noqa: E402
import render_worker as RW  # noqa: E402


class Sink:
    """Каталоги заданий в памяти: {номер: {файл: содержимое}}."""

    def __init__(self, dirs):
        self.dirs = dirs

    def ls(self, rel):
        if rel == JP.PREFIX:
            return {'dirs': [{'name': n, 'mtime': time.time() - age} for n, (age, _) in self.dirs.items()]}
        return {'files': [{'name': f} for f in self.dirs[rel.rsplit('/', 1)[-1]][1]]}

    def get_json(self, rel):
        jid, name = rel.split('/')[-2:]
        return json.loads(self.dirs[jid][1][name])


# старшее задание — для Salad (`job.json`), моложе — для Clore: воркер Clore берёт только своё
salad, clore = {'job.json': '{"job_id": "s"}'}, {'job-clore.json': '{"job_id": "c"}'}
w = RW.Worker(Sink({'salad-job': (300, salad), 'clore-job': (10, clore)}))
assert w.pick() == 'clore-job' and w.pre['clore-job'] == {'job_id': 'c'}
assert RW.Worker(Sink({'salad-job': (5, salad)})).pick() is None

# без переменной — как раньше: задание Clore запечённому воркеру не видно
RW.JOB_FILE = 'job.json'
assert RW.Worker(Sink({'clore-job': (300, clore), 'salad-job': (10, salad)})).pick() == 'salad-job'
assert RW.Worker(Sink({'clore-job': (10, clore)})).pick() is None

# отметка готовности у площадки своя
sent = []
RW.MA.put = lambda name, data: sent.append(name) or True
RW.MA.beat()
assert sent == ['ready-clore.json']
tmp.cleanup()
print('passed: захват задания по площадкам')
