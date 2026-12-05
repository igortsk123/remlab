#!/usr/bin/env python3
"""ВЕСА ОБРАЗА «МАСКА СТЕН»: скачать (или взять из файла), сверить sha256, положить в <папка>. Зовётся из Dockerfile.steny (по слою на сеть) и для локальной сверки.
    python prepare_weights.py <папка> mitunet|openbim|cubicasa [--from файл]
CubiCasa: кроме весов кладёт код их модели (закреплённый коммит, sha256) в <папка>/cubicasa_src.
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
    'cubicasa': ('https://drive.usercontent.google.com/download?id=1gRB7ez1e4H7a9Y09lLqRuna0luZO5VRK&export=download&confirm=t',   # model_best_val_loss_var.pkl из README CubiCasa5k
                 'dd20b4e1bf1d670f2125107b079df06958b1ccd36e49a464ab739aeb00b8e7a2', 'cubicasa.pt'),
}
# код модели CubiCasa (только floortrans.models) — из их репозитория на закреплённом коммите, каждый файл с sha256; кладётся в <папка>/cubicasa_src
CC_RAW = 'https://raw.githubusercontent.com/CubiCasa/CubiCasa5k/c34440266665a11f4484eb06cd2e4b7d72ad76c1/'
CC_CODE = {
    'floortrans/__init__.py': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    'floortrans/models/__init__.py': '9eb6b4906a922a8ceee9e925e89495408a0b163a64b30e13b52334957973b646',
    'floortrans/models/hg_furukawa_original.py': '05a07265d9ec8cade5228b834645af00c655e1413b21d02b0b3183d041f7752a',
    'floortrans/models/model_1427.py': '1b602dc086d3ea7f0eaefb480156c10e6e09bae073c08976c43fb0493613b921',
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


def cubicasa_state_dict(data: bytes) -> dict:
    import torch
    return torch.load(io.BytesIO(data), map_location='cpu', weights_only=True)['model_state']      # из их файла берём только веса (там ещё оптимизатор)


def cubicasa_code(dest: str) -> bool:
    for rel, sha in CC_CODE.items():
        data = fetch(CC_RAW + rel)
        if hashlib.sha256(data).hexdigest() != sha:
            print(f'cubicasa: sha256 кода не сошёлся: {rel}')
            return False
        path = os.path.join(dest, 'cubicasa_src', rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)
    return True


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
    if net == 'cubicasa' and not cubicasa_code(dest):
        return 1
    if net in ('openbim', 'cubicasa'):
        import torch
        torch.save(openbim_state_dict(data) if net == 'openbim' else cubicasa_state_dict(data), out)
    else:
        with open(out, 'wb') as f:
            f.write(data)
    print(f'{net}: sha256 сошёлся, {out} {os.path.getsize(out) / 2 ** 20:.0f} МиБ')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
