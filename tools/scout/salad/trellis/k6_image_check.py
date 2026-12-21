#!/usr/bin/env python3
"""Проверка образа конвейера 6 ВНУТРИ самого образа, без видеокарты и без сети (Z99, T-20261221-k6-3dprint).

Запускается сборкой (build-k6-trial.yml):
  1) pymeshfix так, как его зовёт CleanMesh пакета автора (PyTMesh → fill_small_boundaries): коробка без крышки становится замкнутой;
  2) `ComfyK6Backend().load()` воркера поднимает ComfyUI образа (`--cpu`) с пакетом узлов из образа (файл REF), веса — из кэша образа;
     веса UltraTex в образ не входят (их качает нода по PIXTEX_K6_FETCH=1) — здесь на их место кладутся пустышки с теми же именами;
  3) граф задания к6 (`k6_graph`) отправляется в ComfyUI: он проверяет имена узлов и входов, типы связей и имена файлов весов. Расчёт не нужен.
Код 0 — всё принято."""
import io
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.update({'PIXTEX_COMFY_FLAGS': '--cpu', 'PIXTEX_COMFY_ROOT': '/tmp/k6-check'})   # HF_HUB_OFFLINE=1 — из образа; сеть закрывает docker --network none
os.environ.pop('PIXTEX_K6_FETCH', None)

import worker_trellis as W  # noqa: E402
from PIL import Image  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + ('' if cond or not extra else ': ' + extra))
    bad += 0 if cond else 1


class Accepted(Exception):
    """Ответ /prompt получен — дальше не ждём расчёт."""


def meshfix() -> None:
    import numpy as np
    import pymeshfix
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.float64)
    f = np.array([[0, 2, 1], [0, 3, 2], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]], dtype=np.int32)   # без крышки
    m = pymeshfix.PyTMesh()
    m.set_quiet(True)
    m.load_array(v, f)
    m.fill_small_boundaries(0, True)
    _, f2 = m.return_arrays()
    e = np.sort(np.asarray(f2)[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    _, cnt = np.unique(e, axis=0, return_counts=True)
    ok(f'pymeshfix {pymeshfix.__version__}: дыра закрыта (граней {len(f)} → {len(f2)}, рёбер не по 2: {int((cnt != 2).sum())})', len(f2) > len(f) and (cnt == 2).all())


def main() -> int:
    meshfix()
    mark = os.path.join(os.path.dirname(W.K6_NODES_SRC), 'REF')
    ok('пакет узлов в образе — коммит воркера', os.path.isfile(mark) and open(mark).read().strip() == W.K6_NODES_REF and os.path.isfile(os.path.join(W.K6_NODES_SRC, 'clean_mesh.py')))
    be = W.ComfyK6Backend()
    pust = '/tmp/k6-check/pustyshki'
    os.makedirs(pust, exist_ok=True)
    real_dl = be._download

    def dl(repo, fn, rev):
        if repo != W.K6_UT_REPO:
            return real_dl(repo, fn, rev)
        p = os.path.join(pust, os.path.basename(fn))
        open(p, 'wb').close()
        return p

    be._download = dl
    print('запуск ComfyUI образа:', json.dumps(be.load(), ensure_ascii=False))
    real = urllib.request.urlopen
    img = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
    img.paste((180, 140, 90, 255), (60, 40, 200, 220))
    answer = {}

    def post(req, timeout=None):
        if not isinstance(req, urllib.request.Request):
            return real(req, timeout=timeout)
        try:
            answer['body'] = real(req, timeout=timeout).read()
        except urllib.error.HTTPError as e:                                      # 400 — граф не принят, причина в теле
            answer['body'] = e.read()
        raise Accepted()

    try:
        info = json.loads(real(f'http://127.0.0.1:{be.port}/object_info', timeout=60).read())
        need = {n['class_type'] for n in W.k6_graph('x.png', 'check').values()}
        ok(f'все {len(need)} классов узлов графа есть в ComfyUI образа', need <= set(info), ', '.join(sorted(need - set(info))))
        urllib.request.urlopen = post
        try:
            be.generate(img, {'job_id': 'check'}, '/tmp/k6-check/out.glb')
        except Accepted:
            pass
        finally:
            urllib.request.urlopen = real
        r = json.load(io.BytesIO(answer.get('body') or b'{}'))
        ok('граф задания к6 принят ComfyUI образа', bool(r.get('prompt_id')) and not r.get('node_errors') and not r.get('error'), json.dumps(r, ensure_ascii=False)[:3000])
    finally:
        be.proc.terminate()
    print('ИТОГО: ' + ('образ к6 готов' if not bad else f'ошибок {bad}'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
