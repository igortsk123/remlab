#!/usr/bin/env python3
"""Веса конвейера 4 (WanGP) ВНУТРЬ образа: один файл за вызов — один слой Docker (T-20261212-24, рецепт образа Salad Р2/4.3).

`fetch_wangp.py <набор>` кладёт файлы в `$WANGP_ROOT/ckpts/<путь в репозитории>` — ровно туда, где их ищет `shared/utils/files_locator.py`.
`fetch_wangp.py --check` — сети не касается: все ли файлы на месте и не пустые (до публикации образа, в контейнере без сети).
Ревизии закреплены: смена весов — только правкой этого списка."""
from __future__ import annotations

import os
import sys

MODELS = ('DeepBeepMeep/3D', '4c6f2d538e0fad49e1674e187e7b3cf14c7e252f')
REMBG = ('DeepBeepMeep/Wan2.1', '548b081b382991e758257d6c5c3b1e4e19cf7b76')

SETS: dict[str, tuple[tuple, ...]] = {
    'forma': ((MODELS, 'hunyuan3d_21_dit_int8_convrot.safetensors'),),
    'forma-pomoshch': ((MODELS, 'hunyuan3d/hunyuan3d_21_shape_vae_fp16.safetensors'), (MODELS, 'hunyuan3d/dinov2_large_fp16.safetensors')),
    'kraska': ((MODELS, 'pixal3d_texture_int8_convrot.safetensors'),),
    'kraska-pomoshch': ((MODELS, 'dinov3_vitl16/dinov3_vitl16_lvd1689m.safetensors'), (MODELS, 'dinov3_vitl16/LICENSE_DINOv3.md'),
                        (MODELS, 'supratex/naf_bf16.safetensors'), (MODELS, 'supratex/LICENSE_NAF.txt'), (MODELS, 'supratex/LICENSE_Pixal3D.txt')),
    'kraska-kodery': ((MODELS, 'trellis2/trellis2_shape_encoder_fp16.safetensors'), (MODELS, 'trellis2/trellis2_texture_decoder_fp16.safetensors')),
    'vyrezka': ((REMBG, 'rembg/birefnet-general_bf16.safetensors'),),
}


def root() -> str:
    return os.path.join(os.environ.get('WANGP_ROOT', '/opt/wangp'), 'ckpts')


def missing(base: str | None = None) -> list[str]:
    base = base or root()
    out = []
    for files in SETS.values():
        for _repo, path in files:
            full = os.path.join(base, path)
            if not os.path.isfile(full) or os.path.getsize(full) == 0:
                out.append(path)
    return out


def fetch(name: str) -> None:
    from huggingface_hub import hf_hub_download
    for (repo, rev), path in SETS[name]:
        got = hf_hub_download(repo_id=repo, filename=path, revision=rev, local_dir=root())
        print(f'{path}: {os.path.getsize(got) / 2 ** 30:.3f} ГиБ')


if __name__ == '__main__':
    arg = sys.argv[1] if len(sys.argv) > 1 else ''
    if arg == '--check':
        lost = missing()
        print('веса на месте' if not lost else f'нет весов: {", ".join(lost)}')
        sys.exit(1 if lost else 0)
    fetch(arg)
