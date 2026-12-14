#!/usr/bin/env python3
"""Декодер meshoptimizer (`gltfpack`) для загрузчика моделей службы фото: версия и сумма закреплены. Один источник для образа службы и CI.

  python3 tools/ops/ustanovit_gltfpack.py <папка>
"""
import hashlib
import io
import os
import sys
import urllib.request
import zipfile

URL = 'https://github.com/zeux/meshoptimizer/releases/download/v0.24/gltfpack-ubuntu.zip'
SHA256 = '4a8a1724706380738ca3e026f106849b8f891ffa725a73f9c9d184d3db68de37'


def main() -> int:
    kuda = sys.argv[1]
    data = urllib.request.urlopen(URL, timeout=120).read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit('gltfpack: сумма архива не та — не ставлю')
    os.makedirs(kuda, exist_ok=True)
    put = zipfile.ZipFile(io.BytesIO(data)).extract('gltfpack', kuda)
    os.chmod(put, 0o755)
    print(put)
    return 0


if __name__ == '__main__':
    sys.exit(main())
