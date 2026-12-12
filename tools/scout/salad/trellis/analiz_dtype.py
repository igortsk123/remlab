"""Какие тензоры DiT-весов Pixal3D переводит в bf16 `convert_to(bf16)` (совет 305, п. (а)): модель на meta-устройстве по config.json, dtype каждого ключа state_dict после конструктора.
Только чтение, без GPU. Запуск: PYTHONPATH=<Pixal3D> python analiz_dtype.py <папка_с_json> имя1 имя2 ...  → печатает по ключам: сколько приведено к bf16, сколько осталось как есть."""
import json
import os
import re
import sys
import collections

import torch
from pixal3d import models as M

d = sys.argv[1]
for name in sys.argv[2:]:
    cfg = json.load(open(os.path.join(d, name + '.json')))
    print('==', name, cfg['name'], {k: v for k, v in cfg['args'].items() if 'dtype' in k or k in ('num_blocks', 'model_channels', 'use_fp16')})
    with torch.device('meta'):
        m = getattr(M, cfg['name'])(**cfg['args'])
    sd = m.state_dict()
    by = collections.Counter()
    ex = {}
    for k, v in sd.items():
        kind = re.sub(r'\.\d+\.', '.N.', k)
        by[(kind, str(v.dtype))] += 1
    for (kind, dt), n in sorted(by.items()):
        print(f'  {dt:>15} x{n:<4} {kind}')
    json.dump({k: str(v.dtype) for k, v in sd.items()}, open(os.path.join(d, name + '.dtypes.json'), 'w'))
