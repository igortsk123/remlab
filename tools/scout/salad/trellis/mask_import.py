#!/usr/bin/env python3
"""ИМПОРТ МАСОК SALAD В ХРАНИЛИЩЕ МАСОК С ВИДЕОКАРТЫ (T-20261208-42, совет 290).

Маски считает `cutout_redo.py masks --precision fp32` (нода Salad, float32, TF32 выключен) и кладёт в папку прогона (`masks/<sha фото>.png`, `photos/<sha>.img`, `masks.jsonl`
с ответом ноды: устройство, torch, sha256 файлов весов). Здесь они переносятся в СВОЁ хранилище (`rules/cutout-mask-gpu.json`, ключ `mask_cache.env_tag_gpu`) — оттуда их берёт
`cutout_one.mask_net`. (Ядерный кэш масок на ЦП убран 17.12.2026, Z26 п.36.)

СВЕРКА ВЕСОВ. В образе Salad веса скачаны без закрепления ревизии. Поэтому маска принимается ТОЛЬКО если отпечаток весов и кода модели, присланный нодой (sha256 файлов
`weights_files` из правил), равен ожидаемому — посчитанному ЗДЕСЬ по снимку закреплённой ревизии (`--expected`), а не по ответу ноды. Не равен — вся пачка отказана.

  ~/venvs/scout/bin/python mask_import.py --expected                       # отпечаток закреплённой ревизии по снимку в кэше Hugging Face (его вписать в rules/cutout-mask-gpu.json)
  ~/venvs/scout/bin/python mask_import.py --run ~/remlab-logs/t104-1119/<метка> [--weights <отпечаток>]   # импорт (без --weights — из правил)
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SALAD = os.path.dirname(HERE)
sys.path.insert(0, SALAD)
import cutout_origin as CO  # noqa: E402
import mask_cache as MC  # noqa: E402

WEIGHTS_FILES = ('model.safetensors', 'config.json', 'birefnet.py', 'BiRefNet_config.py')     # то, что определяет вычисление; README и картинки репозитория — нет


def sha_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 22), b''):
            h.update(chunk)
    return h.hexdigest()


def expected_fingerprint(hub: str | None = None) -> str:
    """Отпечаток закреплённой ревизии (`CO.BIREFNET_REVISION`) по снимку в кэше Hugging Face этой машины."""
    root = os.path.expanduser(hub or os.environ.get('HF_HUB_CACHE') or '~/.cache/huggingface/hub')
    snap = os.path.join(root, 'models--' + CO.BIREFNET_REPO.replace('/', '--'), 'snapshots', CO.BIREFNET_REVISION)
    return CO.weights_fingerprint({n: sha_file(os.path.join(snap, n)) for n in WEIGHTS_FILES})


def node_fingerprint(weights: dict | None) -> str | None:
    """Отпечаток по ответу ноды; нет какого-то из файлов — None (сверка не пройдена)."""
    if not isinstance(weights, dict) or any(n not in weights for n in WEIGHTS_FILES):
        return None
    return CO.weights_fingerprint({n: weights[n] for n in WEIGHTS_FILES})


def import_run(run: str, expected: str, cfg: dict | None = None) -> dict:
    """Перенос масок прогона в хранилище. → счётчики. Отказ всей пачки при несовпадении весов, битый файл/размер — отказ строки."""
    from PIL import Image
    cfg = cfg or MC.gpu_rules()
    tag = MC.env_tag_gpu(CO.BIREFNET_REPO, CO.BIREFNET_REVISION, expected)
    stat = {'imported': 0, 'bad_weights': 0, 'bad_file': 0, 'no_node': 0, 'dup': 0}
    seen = set()
    rows = [json.loads(x) for x in open(os.path.join(run, 'masks.jsonl'), encoding='utf-8') if x.strip()]
    for r in rows:
        if r.get('status') != 'ok' or r['sha'] in seen:
            stat['dup'] += r.get('status') == 'ok'
            continue
        node = r.get('node') or {}
        if node.get('precision') != 'fp32':
            stat['no_node'] += 1
            continue
        if node_fingerprint(node.get('weights')) != expected:
            stat['bad_weights'] += 1
            continue
        seen.add(r['sha'])
        try:
            src = Image.open(io.BytesIO(open(os.path.join(run, 'photos', r['sha'] + '.img'), 'rb').read())).convert('RGB')
            mask = Image.open(os.path.join(run, 'masks', r['sha'] + '.png'))
            mask.load()
            if mask.mode != 'L' or mask.size != src.size:
                raise ValueError(f'маска {mask.mode} {mask.size}, фото {src.size}')
        except Exception as e:  # noqa: BLE001
            print(f'!! {r["sku"]}: {type(e).__name__}: {str(e)[:100]}', flush=True)
            stat['bad_file'] += 1
            continue
        if MC.put(mask, src, tag, cfg):
            stat['imported'] += 1
        else:
            stat['bad_file'] += 1
    return stat


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--expected', action='store_true')
    ap.add_argument('--run')
    ap.add_argument('--weights', default=None)
    a = ap.parse_args()
    if a.expected:
        print(expected_fingerprint())
        return 0
    if not a.run:
        return print('нужен --run <папка прогона> или --expected') or 2
    cfg = MC.gpu_rules()
    exp = a.weights or cfg['weights'] or expected_fingerprint()
    st = import_run(os.path.expanduser(a.run), exp, cfg)
    print('импорт:', st, '| хранилище', cfg['dir'], '| отпечаток', exp[:16])
    return 0 if st['imported'] and not st['bad_weights'] else 1


if __name__ == '__main__':
    sys.exit(main())
