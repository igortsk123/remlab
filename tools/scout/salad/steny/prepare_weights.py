#!/usr/bin/env python3
"""ВЕСА ОБРАЗА «МАСКА СТЕН»: скачать (или взять из файла), сверить sha256, положить в <папка>. Зовётся из Dockerfile.steny (по слою на сеть) и для локальной сверки.
    python prepare_weights.py <папка> mitunet|openbim [--from файл]
OpenBIM: в их файле кроме весов лежат числа numpy — читаем ТОЛЬКО безопасным загрузчиком (weights_only с явным списком типов) и сохраняем один state_dict; исходник на диск не пишется."""
from __future__ import annotations

import hashlib
import io
import os
import sys
import urllib.request

SRC = {
    'mitunet': ('https://github.com/aliasstudio/mitunet/releases/download/weights-v1/mitunet_finetune_a6_mit_b4_tversky_8864_28E.pth',
                '9c56c86723b0b5099ea63c82b5cac2f9c98c1816536003a78e422b7fcfadfbaf', 'mitunet.pth'),
    'openbim': ('https://github.com/Chunling1/OpenBIM-FloorPlan-AI/releases/download/v1.0.0/M2_DA_FT_v2_best.pt',
                'cd7f41460ca1d3cc99bca9c61db8ac83d0381ddec385d55257e3ccb99967ffd7', 'openbim.pt'),
}


def fetch(url: str, tries: int = 3) -> bytes:
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=600) as r:
                return r.read()
        except OSError:
            if i + 1 == tries:
                raise
    raise RuntimeError('не скачалось')


def openbim_state_dict(data: bytes) -> dict:
    import numpy as np
    import torch
    core = getattr(np, '_core', None) or np.core
    safe = [(core.multiarray.scalar, 'numpy.core.multiarray.scalar'), np.dtype, np.dtypes.Float64DType, np.dtypes.Float32DType, np.dtypes.Int64DType]
    with torch.serialization.safe_globals(safe):
        d = torch.load(io.BytesIO(data), map_location='cpu', weights_only=True)
    return d.get('model_state_dict', d)


def main(argv: list[str]) -> int:
    dest, net = argv[0], argv[1]
    url, sha, name = SRC[net]
    if '--from' in argv:
        with open(argv[argv.index('--from') + 1], 'rb') as f:
            data = f.read()
    else:
        data = fetch(url)
    got = hashlib.sha256(data).hexdigest()
    if got != sha:
        print(f'{net}: sha256 не сошёлся: ждали {sha}, получили {got} ({len(data)} байт)')
        return 1
    os.makedirs(dest, exist_ok=True)
    out = os.path.join(dest, name)
    if net == 'openbim':
        import torch
        torch.save(openbim_state_dict(data), out)
    else:
        with open(out, 'wb') as f:
            f.write(data)
    print(f'{net}: sha256 сошёлся, {out} {os.path.getsize(out) / 2 ** 20:.0f} МиБ')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
