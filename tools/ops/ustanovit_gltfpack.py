#!/usr/bin/env python3
"""Декодер meshoptimizer (`gltfpack`) для загрузчика моделей службы фото: версия и суммы закреплены. Один источник для образа службы и CI.

  python3 tools/ops/ustanovit_gltfpack.py <папка>

x86-64 — готовый бинарь релиза (`gltfpack-ubuntu.zip`, он только x86-64). Другая архитектура (образ службы фото — arm64; Deploy prod 16.12:
«gltfpack: Exec format error») — сборка из исходников того же тега: нужны g++ и make, исходники проверяются по сумме, libstdc++ вшиваем в бинарь.
"""
import hashlib
import io
import os
import platform
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile

VERSION = 'v0.24'
URL = f'https://github.com/zeux/meshoptimizer/releases/download/{VERSION}/gltfpack-ubuntu.zip'
SHA256 = '4a8a1724706380738ca3e026f106849b8f891ffa725a73f9c9d184d3db68de37'
SRC_URL = f'https://github.com/zeux/meshoptimizer/archive/refs/tags/{VERSION}.tar.gz'
SRC_SHA256 = 'af5f6bc410e2df9f0f80dce1f1d77ff55f53dc08c17fdc07e58367b613c27603'


def kak(machine: str) -> str:
    """'zip' — готовый бинарь (x86-64), 'src' — сборка из исходников (всё прочее, в первую очередь aarch64)."""
    return 'zip' if machine.lower() in ('x86_64', 'amd64') else 'src'


POPYTOK = 3          # GitHub на раннере отвечает не всегда (scout-render 16.12: TimeoutError при скачивании) — повтор с паузой
PAUZA_S = 10
TAJMAUT_S = 300


def _s_povtorami(skachat, popytok: int = POPYTOK, pauza_s: float = PAUZA_S, spat=time.sleep) -> bytes:
    """Вызывает `skachat()`; сетевой сбой (OSError: таймаут, обрыв, 5xx) — пауза и ещё раз, всего `popytok`; последний сбой — наружу."""
    for n in range(1, popytok + 1):
        try:
            return skachat()
        except OSError as e:
            if n == popytok:
                raise
            print(f'gltfpack: скачивание не удалось ({type(e).__name__}: {e}), попытка {n} из {popytok}, жду {pauza_s} с', file=sys.stderr, flush=True)
            spat(pauza_s)
    raise AssertionError('недостижимо')


def _skachat(url: str, summa: str) -> bytes:
    data = _s_povtorami(lambda: urllib.request.urlopen(url, timeout=TAJMAUT_S).read())
    if hashlib.sha256(data).hexdigest() != summa:
        raise SystemExit('gltfpack: сумма архива не та — не ставлю')
    return data


def _iz_zip(kuda: str) -> str:
    data = _skachat(URL, SHA256)
    return zipfile.ZipFile(io.BytesIO(data)).extract('gltfpack', kuda)


def _iz_istochnika(kuda: str) -> str:
    data = _skachat(SRC_URL, SRC_SHA256)
    with tempfile.TemporaryDirectory() as tmp:
        tarfile.open(fileobj=io.BytesIO(data), mode='r:gz').extractall(tmp, filter='data')
        src = os.path.join(tmp, f'meshoptimizer-{VERSION[1:]}')
        subprocess.run(['make', f'-j{os.cpu_count() or 1}', 'config=release', 'gltfpack',
                        'LDFLAGS=-static-libstdc++ -static-libgcc -lpthread'], cwd=src, check=True)
        os.makedirs(kuda, exist_ok=True)
        put = os.path.join(kuda, 'gltfpack')
        with open(os.path.join(src, 'build', 'release', 'gltfpack'), 'rb') as f, open(put, 'wb') as o:
            o.write(f.read())
        return put


def main() -> int:
    kuda = sys.argv[1]
    os.makedirs(kuda, exist_ok=True)
    put = _iz_zip(kuda) if kak(platform.machine()) == 'zip' else _iz_istochnika(kuda)
    os.chmod(put, 0o755)
    print(put)
    return 0


if __name__ == '__main__':
    sys.exit(main())
