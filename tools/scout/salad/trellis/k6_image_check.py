#!/usr/bin/env python3
"""Проверка образа конвейера 6 ВНУТРИ самого образа, без видеокарты и без сети (Z99, T-20261221-k6-3dprint).

Запускается сборкой (build-k6-trial.yml):
  1) pymeshfix так, как его зовёт CleanMesh пакета автора (PyTMesh → fill_small_boundaries): коробка без крышки становится замкнутой;
  2) веса (образ v2, рецепт Р2/Р3): в кэше образа лежат ровно 12 файлов графа (`k6_vesa`) нужных ревизий, каждый целый (длина = заголовок safetensors + данные),
     лишних файлов весов нет; HF_HUB_OFFLINE=1;
  3) `ComfyK6Backend().load()` воркера поднимает ComfyUI образа (`--cpu`) с пакетом узлов и настоящими весами из образа — без сети (docker --network none):
     если бы старт что-то качал, он бы упал;
  4) граф задания к6 (`k6_graph`) отправляется в ComfyUI: он проверяет имена узлов и входов, типы связей и имена файлов весов. Расчёт не нужен.
Код 0 — всё принято."""
import io
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.update({'PIXTEX_COMFY_FLAGS': '--cpu', 'PIXTEX_COMFY_ROOT': '/tmp/k6-check'})   # HF_HUB_OFFLINE=1 — из образа; сеть закрывает docker --network none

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


def celyj(path: str) -> int:
    """Длина файла safetensors по его заголовку (8 байт длины + JSON + данные до последнего смещения); 0 — заголовок не читается."""
    try:
        with open(path, 'rb') as fh:
            n = int.from_bytes(fh.read(8), 'little')
            head = json.loads(fh.read(n))
        return 8 + n + max((t['data_offsets'][1] for k, t in head.items() if k != '__metadata__'), default=0)
    except Exception:  # noqa: BLE001 — любой сбой чтения = файл не цел
        return 0


def vesa() -> None:
    """Все веса графа — в образе, нужных ревизий, целые; лишних файлов весов в кэше нет (основа похудела)."""
    from huggingface_hub import hf_hub_download
    ok('HF_HUB_OFFLINE=1 в образе', os.environ.get('HF_HUB_OFFLINE') == '1', repr(os.environ.get('HF_HUB_OFFLINE')))
    nado = W.k6_vesa()
    vsego = 0
    for repo, fn, rev in nado:
        try:
            p = hf_hub_download(repo, fn, revision=rev)
        except Exception as e:  # noqa: BLE001
            ok(f'вес {fn}', False, f'нет в образе ({type(e).__name__}: {str(e)[:160]})')
            continue
        size, dlina = os.path.getsize(p), celyj(p)
        vsego += size
        ok(f'вес {fn} @{rev[:8]}: {size / 2 ** 30:.2f} ГиБ, целый', size > 0 and size == dlina, f'длина {size}, по заголовку {dlina}')
    hf = os.environ.get('HF_HOME', '/data/hf')
    est = {f for _, _, fs in os.walk(hf) for f in fs if f.endswith('.safetensors')}
    lishnie = est - {os.path.basename(f) for _, f, _ in nado}
    ok(f'весов графа {len(nado)}, всего {vsego / 2 ** 30:.2f} ГиБ; лишних файлов весов в {hf} нет', not lishnie, ', '.join(sorted(lishnie)))


def main() -> int:
    meshfix()
    mark = os.path.join(os.path.dirname(W.K6_NODES_SRC), 'REF')
    ok('пакет узлов в образе — коммит воркера', os.path.isfile(mark) and open(mark).read().strip() == W.K6_NODES_REF and os.path.isfile(os.path.join(W.K6_NODES_SRC, 'clean_mesh.py')))
    vesa()
    be = W.ComfyK6Backend()
    print('запуск ComfyUI образа (без сети):', json.dumps(be.load(), ensure_ascii=False))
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
