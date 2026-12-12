#!/usr/bin/env python3
"""Проверка образа Pixal3D Comfy ВНУТРИ самого образа, без видеокарты и без сети (T-20261212-14, рецепт образа п. 4.2).

Запускается сборкой (build-pixal3d-comfy-trial.yml) с `docker run --network none`: `ComfyBackend().load()` воркера поднимает ComfyUI образа (`--cpu`), веса берутся
из кэша образа; затем граф шаблона в обоих вариантах (Pixal3D и TRELLIS.2) отправляется в ComfyUI, и он проверяет имена узлов и входов, типы связей и файлы весов.
Расчёт не нужен: ответ на постановку в очередь уже содержит все ошибки графа. Код 0 — оба графа приняты."""
import io
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.update({'PIXTEX_COMFY_FLAGS': '--cpu', 'PIXTEX_COMFY_ROOT': '/tmp/comfy-check'})   # HF_HUB_OFFLINE=1 — из самого образа; сеть закрывает docker --network none

import worker_trellis as W  # noqa: E402
from PIL import Image  # noqa: E402


class Accepted(Exception):
    """Ответ /prompt получен — дальше не ждём расчёт."""


def main() -> int:
    be = W.ComfyBackend()
    print('запуск ComfyUI образа:', json.dumps(be.load(), ensure_ascii=False))
    if be.src != W.COMFY_SRC:
        print(f'✗ воркер взял не ComfyUI образа, а {be.src}')
        be.proc.terminate()
        return 1
    real = urllib.request.urlopen
    bad = 0
    img = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
    img.paste((180, 140, 90, 255), (60, 40, 200, 220))
    try:
        for name, params in (('Pixal3D', {}), ('TRELLIS.2', {'align': 'official'})):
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
                be.generate(img, {'job_id': 'check', **params}, '/tmp/comfy-check/out.glb')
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
    print('ИТОГО: ' + ('оба графа приняты ComfyUI образа' if not bad else f'не приняты: {bad}'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
