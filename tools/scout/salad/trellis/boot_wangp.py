#!/usr/bin/env python3
"""Конвейер 4 (WanGP) на ГОТОВОМ образе: всё своё ставится на старте машины (Salad не доводит новые образы — директор 12.12 ~20:52; план konveyer4-wangp-01 § 4).

Едет на машину переменной окружения `TRIAL_WANGP_BOOT_Z` (как код воркера) и кладётся в `$WANGP_HOME/boot_wangp.py`.
  `boot_wangp.py boot` — системным питоном образа ДО воркера: свой Python 3.11 (`uv`), torch, код WanGP на закреплённом коммите, его зависимости. Успех — файл `ok`,
                         отказ — `boot-error.txt` с названием шага (воркер всё равно стартует и называет причину: машину гасят сразу, а не по таймауту прогрева).
  `boot_wangp.py vesa` — питоном из venv, из `load()` воркера: веса с HuggingFace по закреплённым ревизиям (≈ 10 ГБ) в `WanGP/ckpts`.
Питон и torch образа не трогаем: от образа нужны карта, `python3 -m pip` и curl не нужен."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request

COMMIT = '4fcc5dbbcc562a443320d34b2c1d179724863e4f'          # WanGP: разбор и формат заданий сделаны по нему
TARBALL = f'https://codeload.github.com/deepbeepmeep/WanGP/tar.gz/{COMMIT}'
TORCH = ('torch==2.10.0', 'torchvision==0.25.0', 'torchaudio==2.10.0')
TORCH_INDEX = 'https://download.pytorch.org/whl/cu128'
EXTRA = ('trimesh', 'huggingface_hub')
APT = ('libportaudio2', 'libgl1', 'libglib2.0-0')
BUDGET_S = 17 * 60                                           # стартовая проба Salad ждёт 20 мин; /health отвечает только после exec воркера
MODELS = ('DeepBeepMeep/3D', '4c6f2d538e0fad49e1674e187e7b3cf14c7e252f')
REMBG = ('DeepBeepMeep/Wan2.1', '548b081b382991e758257d6c5c3b1e4e19cf7b76')
FILES = tuple((MODELS, p) for p in (
    'hunyuan3d_21_dit_int8_convrot.safetensors', 'hunyuan3d/hunyuan3d_21_shape_vae_fp16.safetensors', 'hunyuan3d/dinov2_large_fp16.safetensors',
    'pixal3d_texture_int8_convrot.safetensors', 'dinov3_vitl16/dinov3_vitl16_lvd1689m.safetensors', 'dinov3_vitl16/LICENSE_DINOv3.md',
    'supratex/naf_bf16.safetensors', 'supratex/LICENSE_NAF.txt', 'supratex/LICENSE_Pixal3D.txt',
    'trellis2/trellis2_shape_encoder_fp16.safetensors', 'trellis2/trellis2_texture_decoder_fp16.safetensors')) + ((REMBG, 'rembg/birefnet-general_bf16.safetensors'),)


def home() -> str:
    return os.environ.get('WANGP_HOME', '/opt/wg')


def root() -> str:
    return os.path.join(home(), 'WanGP')


def say(text: str) -> None:
    print(f'[wangp] {text}', flush=True)


def _run(cmd: list, timeout: float, env: dict | None = None) -> None:
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout, env=env)
    if p.returncode != 0:
        raise RuntimeError(f'{" ".join(cmd[:6])}… → код {p.returncode}: {(p.stdout or "")[-600:]}')


def _skachat_kod(timeout: float) -> None:
    os.makedirs(home(), exist_ok=True)
    arch, tmp = os.path.join(home(), 'wangp.tar.gz'), os.path.join(home(), 'kod-tmp')
    with urllib.request.urlopen(TARBALL, timeout=min(timeout, 120)) as r, open(arch, 'wb') as f:
        shutil.copyfileobj(r, f)
    shutil.rmtree(tmp, ignore_errors=True)
    with tarfile.open(arch) as t:
        t.extractall(tmp, filter='data')
    shutil.rmtree(root(), ignore_errors=True)
    os.rename(os.path.join(tmp, os.listdir(tmp)[0]), root())


def boot(run=_run, kod=_skachat_kod, now=time.monotonic, sleep=time.sleep) -> bool:
    """Поставить всё до весов. → True и файл `ok`; False и `boot-error.txt` «шаг: причина»."""
    h = home()
    os.makedirs(h, exist_ok=True)
    ok, err = os.path.join(h, 'ok'), os.path.join(h, 'boot-error.txt')
    for p in (ok, err):
        if os.path.exists(p):
            os.unlink(p)
    venv = os.path.join(h, 'venv')
    py = os.path.join(venv, 'bin', 'python')
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV')}       # пакеты образа (py3.12) в наш 3.11 не должны попасть
    env.update(UV_PYTHON_INSTALL_DIR=os.path.join(h, 'python'), UV_HTTP_TIMEOUT='120')
    uv = [sys.executable, '-m', 'uv']
    pip = [*uv, 'pip', 'install', '--no-cache', '--python', py]
    shagi = (
        ('uv', lambda t: run([sys.executable, '-m', 'pip', 'install', '-q', 'uv'], t)),
        ('python 3.11', lambda t: run([*uv, 'venv', '--seed', '--python', '3.11', venv], t, env)),
        ('torch', lambda t: run([*pip, *TORCH, '--index-url', TORCH_INDEX], t, env)),
        ('код WanGP', kod),
        ('зависимости', lambda t: run([*pip, '-r', os.path.join(root(), 'requirements.txt'), *TORCH, *EXTRA, '--extra-index-url', TORCH_INDEX,
                                       '--index-strategy', 'unsafe-best-match'], t, env)),
    )
    t0, vremya = now(), {}
    try:
        run(['bash', '-c', f'apt-get update -qq && apt-get install -y -qq --no-install-recommends {" ".join(APT)}'], 180)
    except Exception as e:  # noqa: BLE001 — системные библиотеки обычно уже есть в образе; нет — упадёт импорт, и это будет названо
        say(f'apt не прошёл (идём дальше): {str(e)[-200:]}')
    for imya, shag in shagi:
        nachalo, oshibka = now(), None
        for popytka in (1, 2, 3):
            ostalos = BUDGET_S - (now() - t0)
            if ostalos <= 30:
                oshibka = oshibka or RuntimeError('кончилось время прогрева')
                break
            try:
                shag(ostalos)
                oshibka = None
                break
            except Exception as e:  # noqa: BLE001
                oshibka = e
                say(f'{imya}: попытка {popytka} не удалась: {str(e)[-300:]}')
                sleep(5)
        vremya[imya] = round(now() - nachalo, 1)
        if oshibka:
            with open(err, 'w', encoding='utf-8') as f:
                f.write(f'{imya}: {str(oshibka)[-900:]}')
            say(f'ОТКАЗ на шаге «{imya}»')
            return False
        say(f'{imya}: {vremya[imya]} с')
    with open(os.path.join(h, 'boot.json'), 'w', encoding='utf-8') as f:
        json.dump(vremya, f, ensure_ascii=False)
    with open(ok, 'w', encoding='utf-8') as f:
        f.write(COMMIT)
    return True


def missing(base: str | None = None) -> list:
    base = base or os.path.join(root(), 'ckpts')
    return [p for _r, p in FILES if not os.path.isfile(os.path.join(base, p)) or os.path.getsize(os.path.join(base, p)) == 0]


def vesa(download=None, workers: int = 4) -> int:
    """Все веса в `WanGP/ckpts/<путь репозитория>` (там их ищет `shared/utils/files_locator.py`). → 0 все на месте, 1 — нет (названы)."""
    from concurrent.futures import ThreadPoolExecutor
    if download is None:
        from huggingface_hub import hf_hub_download as download
    base = os.path.join(root(), 'ckpts')

    def odin(item):
        (repo, rev), path = item
        for popytka in (1, 2, 3):
            try:
                download(repo_id=repo, filename=path, revision=rev, local_dir=base)
                say(f'вес {path}')
                return
            except Exception as e:  # noqa: BLE001
                say(f'вес {path}: попытка {popytka} не удалась: {str(e)[:200]}')
                time.sleep(5 * popytka)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(odin, FILES))
    lost = missing(base)
    if lost:
        say(f'нет весов: {", ".join(lost)}')
    return 1 if lost else 0


if __name__ == '__main__':
    rezhim = sys.argv[1] if len(sys.argv) > 1 else 'boot'
    if rezhim == 'vesa':
        sys.exit(vesa())
    boot()                      # код выхода всегда 0: при отказе воркер стартует системным питоном и называет причину
