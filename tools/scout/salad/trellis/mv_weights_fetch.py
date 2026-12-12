#!/usr/bin/env python3
"""Скачивание весов `_mv` Pixal3D в кэш HF ПРИ СБОРКЕ образа `Dockerfile.pixal3d-mv` (T-20261212-09). На машине Salad не запускается.

Список — ОДИН: `mv_weights.json` рядом (его же читает воркер: `worker_trellis.MV_WEIGHTS`; `tests_trellis_trial.py` сверяет оба). Скрипт воркер НЕ импортирует:
в образе код воркера копируется последним слоем, после весов (совет 302, 4.4), поэтому на шагах сборки его ещё нет. Группы — по слоям образа (каждый ≤ ~5,2 ГиБ):
  0…6 — по одной контрольной точке (`CKPTS[i]`: .json + .safetensors) · 7 — `pipeline_mv.json` и DINOv3 (закрытый — нужен токен HF с принятыми условиями).
  python3 mv_weights_fetch.py --group 3 --token-file /run/secrets/hf_token     # скачать группу
  python3 mv_weights_fetch.py --check                                          # без сети: все файлы в кэше, иначе код 1
Токен читается из файла секрета сборки (BuildKit), в аргументы, слои и логи не попадает."""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, 'mv_weights.json'), encoding='utf-8') as _f:
    _D = json.load(_f)
REPO, CKPTS, DINO = _D['repo'], tuple(_D['ckpts']), _D['dino']
WEIGHTS = ((REPO, 'pipeline_mv.json'),
           *[(REPO, f'ckpts/{c}.{e}') for c in CKPTS for e in ('json', 'safetensors')],
           (DINO, 'config.json'), (DINO, 'model.safetensors'))


def group_files(k: int) -> list:
    """Пары (репозиторий, файл) группы k."""
    if 0 <= k < len(CKPTS):
        c = CKPTS[k]
        return [(REPO, f'ckpts/{c}.json'), (REPO, f'ckpts/{c}.safetensors')]
    if k == len(CKPTS):
        return [(REPO, 'pipeline_mv.json'), (DINO, 'config.json'), (DINO, 'model.safetensors')]
    raise SystemExit(f'нет группы {k}: допустимо 0…{len(CKPTS)}')


def all_groups_cover_list() -> bool:
    got = [p for k in range(len(CKPTS) + 1) for p in group_files(k)]
    return sorted(got) == sorted(WEIGHTS)


def missing(local_files_only: bool = True) -> list:
    """Файлы списка, которых нет в кэше HF (без сети). Пусто — комплект полный (то же делает воркер на старте: `worker_trellis.mv_weights_missing`)."""
    from huggingface_hub import hf_hub_download
    miss = []
    for repo, fn in WEIGHTS:
        try:
            if os.path.getsize(hf_hub_download(repo, fn, local_files_only=local_files_only)) <= 0:
                miss.append(f'{repo}/{fn}')
        except Exception:  # noqa: BLE001 — нет файла в кэше, нет кэша, пустой файл — всё это «нет»
            miss.append(f'{repo}/{fn}')
    return miss


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--group', type=int)
    ap.add_argument('--token-file')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    if not all_groups_cover_list():
        print('группы не покрывают список весов')
        return 1
    if a.check:
        miss = missing()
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
