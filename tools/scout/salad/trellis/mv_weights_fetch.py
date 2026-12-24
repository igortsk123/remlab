#!/usr/bin/env python3
"""Скачивание весов `_mv` Pixal3D в кэш HF ПРИ СБОРКЕ образа `Dockerfile.pixal3d-mv` (T-20261212-09). На машине Salad не запускается.

Список — ОДИН: `mv_weights.json` рядом (его же читает воркер: `worker_trellis.MV_WEIGHTS`; `tests_trellis_trial.py` сверяет оба). Скрипт воркер НЕ импортирует:
в образе код воркера копируется последним слоем, после весов (совет 302, 4.4), поэтому на шагах сборки его ещё нет. Группы — по слоям образа (каждый ≤ ~5,2 ГиБ):
  0…6 — по одной контрольной точке (`CKPTS[i]`: .json + .safetensors) · 7 — `pipeline_mv.json` и DINOv3 (закрытый — нужен токен HF с принятыми условиями).
Совет 305: (4.3) КАЖДЫЙ вызов `hf_hub_download` с `revision` (коммит из `mv_weights.json`; в кэше потом пишется `refs/main` на тот же коммит — офлайн-поиск «main» в воркере и в коде Pixal3D находит файлы);
(размер) DiT из списка `bf16` хранятся в образе с блоками в bf16 — ПРЕОБРАЗОВАНИЕ В ТОМ ЖЕ RUN, что и скачивание (fp32-исходник качается во временную папку, сверяется по sha256 и стирается внутри RUN —
в слой он не попадает). Какие тензоры переводятся — ровно те, что переводит `convert_to(bf16)` кода Pixal3D: линейные слои блоков (`CAST_RE`); нормы, modulation, вход/выход и t_embedder остаются fp32.
  python3 mv_weights_fetch.py --group 3 --token-file /run/secrets/hf_token     # скачать группу
  python3 mv_weights_fetch.py --check                                          # без сети: все файлы в кэше и у bf16-точек блоки в bf16, иначе код 1
Токен читается из файла секрета сборки (BuildKit), в аргументы, слои и логи не попадает."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, 'mv_weights.json'), encoding='utf-8') as _f:
    _D = json.load(_f)
REPO, CKPTS, DINO = _D['repo'], tuple(_D['ckpts']), _D['dino']
REV = dict(_D.get('revision') or {})            # {репозиторий: коммит} — закреплено (совет 305, 4.3)
BF16 = tuple(_D.get('bf16') or ())              # контрольные точки, у которых блоки хранятся в bf16
SRC_SHA256 = dict(_D.get('src_sha256') or {})   # {точка: sha256 исходного fp32-файла}
WEIGHTS = ((REPO, 'pipeline_mv.json'),
           *[(REPO, f'ckpts/{c}.{e}') for c in CKPTS for e in ('json', 'safetensors')],
           (DINO, 'config.json'), (DINO, 'model.safetensors'))
# Что `convert_to(bf16)` Pixal3D (structured_latent_flow.py / sparse_structure_flow.py) переводит в bf16: параметры nn.Linear внутри `blocks` (MIX_PRECISION_MODULES; сверено на meta-модели
# всех четырёх DiT — `analiz_dtype.py`, совпало ключ в ключ: 480 из 700 тензоров). Остальное (norm2, rms-gamma, modulation, input/out_layer, t_embedder, adaLN) — fp32.
CAST_RE = re.compile(r'^blocks\.\d+\.(self_attn\.(to_qkv|to_out)|cross_attn\.(proj_linear|cross_attn_block\.(to_q|to_kv|to_out))|mlp\.mlp\.\d+)\.(weight|bias)$')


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


def ckpt_of(fn: str):
    """`ckpts/NAME.safetensors` → NAME, иначе None."""
    m = re.fullmatch(r'ckpts/(.+)\.safetensors', fn)
    return m.group(1) if m else None


def is_bf16_target(fn: str) -> bool:
    return ckpt_of(fn) in BF16


def header_dtypes(path: str) -> dict:
    """{ключ: dtype} из заголовка safetensors (без чтения весов и без torch)."""
    with open(path, 'rb') as f:
        n = struct.unpack('<Q', f.read(8))[0]
        h = json.loads(f.read(n))
    return {k: v['dtype'] for k, v in h.items() if k != '__metadata__'}


def blocks_in_bf16(path: str) -> bool:
    """Все тензоры, которые должны быть bf16 (CAST_RE), — BF16, и такие тензоры есть."""
    d = header_dtypes(path)
    cast = [k for k in d if CAST_RE.fullmatch(k)]
    return bool(cast) and all(d[k] == 'BF16' for k in cast)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for ch in iter(lambda: f.read(1 << 24), b''):
            h.update(ch)
    return h.hexdigest()


def convert_file(src: str, dst: str) -> dict:
    """Копия safetensors, где тензоры по CAST_RE (fp32) → bf16; остальные — как есть. → {'cast': N, 'total': M}. Память: один fp32-файл целиком не держим — по тензору."""
    import torch
    from safetensors import safe_open
    from safetensors.torch import save_file
    out, n_cast = {}, 0
    with safe_open(src, 'pt') as f:
        meta = dict(f.metadata() or {}) or {'format': 'pt'}
        for k in f.keys():
            t = f.get_tensor(k)
            if CAST_RE.fullmatch(k) and t.dtype == torch.float32:
                t = t.to(torch.bfloat16)
                n_cast += 1
            out[k] = t.contiguous()
    os.makedirs(os.path.dirname(dst) or '.', exist_ok=True)
    save_file(out, dst, metadata=meta)
    return {'cast': n_cast, 'total': len(out)}


def snapshot_dir(repo: str, rev: str) -> str:
    from huggingface_hub import constants
    return os.path.join(constants.HF_HUB_CACHE, 'models--' + repo.replace('/', '--'), 'snapshots', rev)


def pin_main_ref(repo: str, rev: str) -> None:
    """refs/main → коммит: воркер и код Pixal3D зовут hf_hub_download без revision (= main); офлайн без этой ссылки они кэш не найдут."""
    from huggingface_hub import constants
    refs = os.path.join(constants.HF_HUB_CACHE, 'models--' + repo.replace('/', '--'), 'refs')
    os.makedirs(refs, exist_ok=True)
    with open(os.path.join(refs, 'main'), 'w', encoding='utf-8') as f:
        f.write(rev)


def missing(local_files_only: bool = True) -> list:
    """Файлы списка, которых нет в кэше HF (без сети), и bf16-точки, у которых блоки не в bf16. Пусто — комплект полный (то же делает воркер на старте: `worker_trellis.mv_weights_missing`)."""
    from huggingface_hub import hf_hub_download
    miss = []
    for repo, fn in WEIGHTS:
        try:
            p = hf_hub_download(repo, fn, revision=REV.get(repo), local_files_only=local_files_only)
            if os.path.getsize(p) <= 0:
                miss.append(f'{repo}/{fn}')
            elif is_bf16_target(fn) and not blocks_in_bf16(p):
                miss.append(f'{repo}/{fn} (блоки не в bf16)')
        except Exception:  # noqa: BLE001 — нет файла в кэше, нет кэша, пустой файл — всё это «нет»
            miss.append(f'{repo}/{fn}')
    return miss


def fetch_one(repo: str, fn: str, token) -> str:
    """Скачать один файл на закреплённом коммите; bf16-точку — через fp32-исходник во временной папке (сверка sha256 → преобразование → стирание)."""
    from huggingface_hub import hf_hub_download
    rev = REV.get(repo)
    if not rev:
        raise SystemExit(f'нет revision для {repo} в mv_weights.json (рецепт 4.3: веса закреплены)')
    if not is_bf16_target(fn):
        return hf_hub_download(repo, fn, revision=rev, token=token or None)
    with tempfile.TemporaryDirectory(prefix='mvsrc-') as td:
        src = hf_hub_download(repo, fn, revision=rev, token=token or None, local_dir=td)
        got, want = sha256_file(src), SRC_SHA256.get(ckpt_of(fn))
        if want and got != want:
            raise SystemExit(f'{repo}/{fn}: sha256 исходника {got} ≠ закреплённого {want}')
        dst = os.path.join(snapshot_dir(repo, rev), fn)
        st = convert_file(src, dst)
        print(f'  bf16: тензоров {st["cast"]} из {st["total"]}; sha256 исходника {got[:16]}…, преобразованного {sha256_file(dst)}')
    return dst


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
        print('комплект весов _mv: ' + ('полный (revision закреплена, блоки DiT в bf16)' if not miss else f'нет {len(miss)}: {miss[:5]}'))
        return 1 if miss else 0
    if a.group is None:
        ap.error('нужен --group или --check')
    token = open(a.token_file).read().strip() if a.token_file else None
    repos = set()
    for repo, fn in group_files(a.group):
        p = fetch_one(repo, fn, token)
        repos.add(repo)
        print(f'{repo}/{fn}: {os.path.getsize(p) / 2 ** 30:.2f} ГиБ')
    for repo in repos:
        pin_main_ref(repo, REV[repo])
    return 0


if __name__ == '__main__':
    sys.exit(main())
