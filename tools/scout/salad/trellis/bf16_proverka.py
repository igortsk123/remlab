#!/usr/bin/env python3
"""Проверка (б) совета 305: преобразованные в bf16 DiT-файлы дают на CPU ТЕ ЖЕ байты, что исходные fp32 после `convert_to(bf16)` кода Pixal3D. Только CPU, без GPU и без платного. T-20261212-09.

Как это устроено. `load_state_dict(strict=False)` кладёт каждый тензор файла в параметр модели через `copy_`, т.е. приводит его к dtype параметра. dtype параметров после конструктора (там же вызван `convert_to(bf16)`)
берём по модели на meta-устройстве из `config.json` (`analiz_dtype.py` пишет `<имя>.dtypes.json`). Значит для каждого ключа файла должно быть:
  1) dtype ключа в преобразованном файле == dtype параметра модели (загрузка преобразованного — без приведения);
  2) байты преобразованного тензора == байты исходного, приведённого `.to(dtype параметра)` (загрузка исходника даёт то же самое);
  3) набор ключей один и тот же; sha256 скачанного исходника == закреплённому (LFS-oid HF на revision).
Скачивание — во временную папку внутри `--work` (стирается самим скриптом при выходе из блока), в кэш не пишет.
  python3 bf16_proverka.py --dtypes <папка_с_.dtypes.json> --work <папка> [имя ...]"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mv_weights_fetch as F  # noqa: E402


def check_pair(src: str, conv: str, dtypes: dict) -> dict:
    """Сравнение пары файлов по ключам; → {'keys', 'cast', 'bad': [описания]}."""
    import torch
    from safetensors import safe_open
    bad, cast = [], 0
    with safe_open(src, 'pt') as a, safe_open(conv, 'pt') as b:
        ka, kb = set(a.keys()), set(b.keys())
        if ka != kb:
            bad.append(f'наборы ключей разные: только в исходнике {sorted(ka - kb)[:3]}, только в преобразованном {sorted(kb - ka)[:3]}')
        for k in sorted(ka & kb):
            want = dtypes.get(k)
            if want is None:
                bad.append(f'{k}: ключа нет в модели (дошёл бы до load_state_dict(strict=False) мимо)')
                continue
            ta, tb = a.get_tensor(k), b.get_tensor(k)
            if str(tb.dtype) != want:
                bad.append(f'{k}: в преобразованном {tb.dtype}, модель ждёт {want}')
                continue
            ref = ta.to(getattr(torch, want.split('.')[-1]))
            cast += int(ta.dtype != ref.dtype)
            if ref.shape != tb.shape or ref.contiguous().view(torch.uint8).numpy().tobytes() != tb.contiguous().view(torch.uint8).numpy().tobytes():
                bad.append(f'{k}: байты не равны')
    return {'keys': len(ka & kb), 'cast': cast, 'bad': bad}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--dtypes', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('names', nargs='*')
    a = ap.parse_args(argv)
    from huggingface_hub import hf_hub_download
    import json
    names = a.names or list(F.BF16)
    rc = 0
    for name in names:
        dtypes = json.load(open(os.path.join(a.dtypes, name + '.dtypes.json')))
        rev = F.REV[F.REPO]
        with tempfile.TemporaryDirectory(prefix='mvchk-', dir=a.work) as td:
            src = hf_hub_download(F.REPO, f'ckpts/{name}.safetensors', revision=rev, local_dir=td)
            sha = F.sha256_file(src)
            ok_sha = sha == F.SRC_SHA256.get(name)
            conv = os.path.join(td, 'conv', f'{name}.safetensors')
            st = F.convert_file(src, conv)
            r = check_pair(src, conv, dtypes)
            gb = lambda p: os.path.getsize(p) / 2 ** 30  # noqa: E731
            print(f'{name}: исходник {gb(src):.2f} ГиБ sha256 {"= закреплённому" if ok_sha else "НЕ СОВПАЛ " + sha} · преобразованный {gb(conv):.2f} ГиБ sha256 {F.sha256_file(conv)} '
                  f'· ключей {r["keys"]}, приведено {st["cast"]}/{r["cast"]}, блоки в bf16: {F.blocks_in_bf16(conv)} · расхождений {len(r["bad"])}', flush=True)
            for s in r['bad'][:5]:
                print('   ', s)
            if r['bad'] or not ok_sha or not F.blocks_in_bf16(conv) or st['cast'] != r['cast']:
                rc = 1
    print('ИТОГ:', 'побайтное равенство на всех' if rc == 0 else 'ЕСТЬ РАСХОЖДЕНИЯ')
    return rc


if __name__ == '__main__':
    sys.exit(main())
