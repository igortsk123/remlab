#!/usr/bin/env python3
"""Проверка образа пробы Direct3D-V3 ВНУТРИ самого образа, без видеокарты и без сети (T-20261212-12).

Запускается сборкой (build-pixal3d-d3d-trial.yml): `ComfyD3DBackend().load()` воркера поднимает ComfyUI образа (`--cpu`), веса берутся из кэша образа;
затем три графа пробы (A+B+C+D, каскад автора с 512, E вырезка вместо нормалей) отправляются в ComfyUI, и он проверяет имена узлов и входов, типы связей и файлы весов.
Расчёт не нужен: ответ на постановку в очередь уже содержит все ошибки графа. Код 0 — все графы приняты."""
import io
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.update({'PIXTEX_COMFY_FLAGS': '--cpu', 'PIXTEX_COMFY_ROOT': '/tmp/d3d-check'})   # HF_HUB_OFFLINE=1 — из самого образа (совет 299); сеть закрывает docker --network none (ADR-0168)

import worker_trellis as W  # noqa: E402
from PIL import Image  # noqa: E402


class Accepted(Exception):
    """Ответ /prompt получен — дальше не ждём расчёт."""


def main() -> int:
    be = W.ComfyD3DBackend()
    print('запуск ComfyUI образа:', json.dumps(be.load(), ensure_ascii=False))
    real = urllib.request.urlopen
    bad = 0
    img = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
    img.paste((180, 140, 90, 255), (60, 40, 200, 220))
    try:
        for name, d3d in (('A+B+C+D 1536', {'res': 1536, 'b': [0, 3]}), ('C с 512', {'res': 1024, 'from512': True}), ('E вырезка', {'res': 1024, 'rgb': True})):
            answer = {}

            def post(req, timeout=None, _answer=answer):
                if not isinstance(req, urllib.request.Request):
                    return real(req, timeout=timeout)
                try:
                    _answer['body'] = real(req, timeout=timeout).read()
                except urllib.error.HTTPError as e:                                  # 400 — граф не принят, причина в теле
                    _answer['body'] = e.read()
                raise Accepted()

            urllib.request.urlopen = post
            try:
                be.generate(img, {'job_id': 'check', 'd3d': d3d}, '/tmp/d3d-check/out.glb')
            except Accepted:
                pass
            finally:
                urllib.request.urlopen = real
            r = json.load(io.BytesIO(answer.get('body') or b'{}'))
            ok = bool(r.get('prompt_id')) and not r.get('node_errors') and not r.get('error')
            bad += 0 if ok else 1
            print(('  ✓ ' if ok else '  ✗ ') + f'граф {name}' + ('' if ok else ': ' + json.dumps(r, ensure_ascii=False)[:3000]))
    finally:
        be.proc.terminate()
    print('ИТОГО: ' + ('все графы приняты ComfyUI образа' if not bad else f'не приняты: {bad}'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
