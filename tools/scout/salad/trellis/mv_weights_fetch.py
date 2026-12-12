#!/usr/bin/env python3
"""Скачивание весов `_mv` Pixal3D в кэш HF ПРИ СБОРКЕ образа `Dockerfile.pixal3d-mv` (T-20261212-09). На машине Salad не запускается.

Список — ОДИН: `worker_trellis.MV_WEIGHTS` (его же проверяет воркер на старте и `tests_trellis_trial.py`). Группы — по слоям образа (каждый ≤ ~5,2 ГиБ):
  0…6 — по одной контрольной точке (`MV_CKPTS[i]`: .json + .safetensors) · 7 — `pipeline_mv.json` и DINOv3 (закрытый — нужен токен HF с принятыми условиями).
  python3 mv_weights_fetch.py --group 3 --token-file /run/secrets/hf_token     # скачать группу
  python3 mv_weights_fetch.py --check                                          # без сети: все файлы в кэше, иначе код 1
Токен читается из файла секрета сборки (BuildKit), в аргументы, слои и логи не попадает."""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import worker_trellis as W  # noqa: E402  (наверху воркера — только стандартная библиотека)


def group_files(k: int) -> list:
    """Пары (репозиторий, файл) группы k."""
    if 0 <= k < len(W.MV_CKPTS):
        c = W.MV_CKPTS[k]
        return [(W.MV_REPO, f'ckpts/{c}.json'), (W.MV_REPO, f'ckpts/{c}.safetensors')]
    if k == len(W.MV_CKPTS):
        return [(W.MV_REPO, 'pipeline_mv.json'), (W.MV_DINO, 'config.json'), (W.MV_DINO, 'model.safetensors')]
    raise SystemExit(f'нет группы {k}: допустимо 0…{len(W.MV_CKPTS)}')


def all_groups_cover_list() -> bool:
    got = [p for k in range(len(W.MV_CKPTS) + 1) for p in group_files(k)]
    return sorted(got) == sorted(W.MV_WEIGHTS)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--group', type=int)
    ap.add_argument('--token-file')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    if not all_groups_cover_list():
        print('группы не покрывают MV_WEIGHTS')
        return 1
    if a.check:
        miss = W.mv_weights_missing()
        print('комплект весов _mv: ' + ('полный' if not miss else f'нет {len(miss)}: {miss[:5]}'))
        return 1 if miss else 0
    if a.group is None:
        ap.error('нужен --group или --check')
    from huggingface_hub import hf_hub_download
    token = open(a.token_file).read().strip() if a.token_file else None
    for repo, fn in group_files(a.group):
        p = hf_hub_download(repo, fn, token=token or None)
        print(f'{repo}/{fn}: {os.path.getsize(p) / 2 ** 30:.2f} ГиБ')
    return 0


if __name__ == '__main__':
    sys.exit(main())
