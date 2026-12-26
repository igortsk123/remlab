#!/usr/bin/env python3
"""Кэш инструментов раннера (RUNNER_TOOL_CACHE) при сборке образа — Python и Node нужных версий уже лежат, job их не качает (Z117).
Берёт те же сборки, что и actions/setup-python и actions/setup-node: манифесты actions/python-versions и actions/node-versions.
  python3 kesh_instrumentov.py --kesh /opt/hostedtoolcache --python 3.12 --node 20
Версия — «3.12» / «20»: берётся самая свежая стабильная с этим началом. Сбой скачивания или распаковки — код 1 (образ без кэша не собираем:
на пробе job молча пошла бы качать сама). Запуск — root при сборке образа (ustanovka.sh); права на кэш отдаёт потом сам ustanovka.sh.
Кэш в setup-*: <кэш>/<Инструмент>/<версия>/<arch>/ + пустой файл <arch>.complete рядом с каталогом версии — по нему action признаёт версию готовой."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

MANIFEST_PYTHON = "https://raw.githubusercontent.com/actions/python-versions/main/versions-manifest.json"
MANIFEST_NODE = "https://raw.githubusercontent.com/actions/node-versions/main/versions-manifest.json"


def _kluch(versiya: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in versiya.replace("-", ".").split("."))


def vybrat(manifest: list[dict], nachalo: str, platforma: str = "linux", platform_version: str | None = None, arch: str = "x64") -> tuple[str, str]:
    """(версия, download_url) самой свежей стабильной версии, начинающейся с `nachalo` + ".", с файлом под платформу. Нет — ValueError."""
    luchshij = None
    for zapis in manifest:
        v = str(zapis.get("version", ""))
        if not zapis.get("stable") or not (v == nachalo or v.startswith(nachalo + ".")):
            continue
        for f in zapis.get("files", []):
            if f.get("platform") != platforma or f.get("arch") != arch:
                continue
            if platform_version and f.get("platform_version") != platform_version:
                continue
            if luchshij is None or _kluch(v) > _kluch(luchshij[0]):
                luchshij = (v, f["download_url"])
            break
    if luchshij is None:
        raise ValueError(f"в манифесте нет стабильной версии {nachalo}.* для {platforma} {platform_version or ''} {arch}".replace("  ", " "))
    return luchshij


def _poluchit(url: str, popytok: int = 4) -> bytes:
    pos = None
    for i in range(popytok):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001 — любая сетевая причина: повтор, потом громко
            pos = e
            time.sleep(min(2 ** i, 10) if not url.startswith("file:") else 0)
    raise RuntimeError(f"не скачалось {url}: {pos}")


def _manifest(istochnik: str) -> list[dict]:
    return json.loads(_poluchit(istochnik if "://" in istochnik else Path(istochnik).resolve().as_uri()).decode("utf-8"))


def _rasputat(url: str, kuda: Path) -> None:
    arh = kuda.with_suffix(".tgz")
    arh.write_bytes(_poluchit(url))
    with tarfile.open(arh) as t:
        t.extractall(kuda, filter="data")
    arh.unlink()


def postavit_python(kesh: Path, nachalo: str, manifest: list[dict], platform_version: str = "24.04") -> str:
    versiya, url = vybrat(manifest, nachalo, "linux", platform_version)
    if (kesh / "Python" / versiya / "x64.complete").exists():
        return versiya
    with tempfile.TemporaryDirectory(dir=kesh) as tmp:
        papka = Path(tmp) / "py"
        _rasputat(url, papka)
        # в архиве actions/python-versions — setup.sh: кладёт Python в $AGENT_TOOLSDIRECTORY/Python/<версия>/x64 и ставит метку x64.complete
        env = {**os.environ, "AGENT_TOOLSDIRECTORY": str(kesh)}
        r = subprocess.run(["bash", "setup.sh"], cwd=papka, env=env, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"setup.sh Python {versiya}: {(r.stdout + r.stderr)[-600:]}")
    if not (kesh / "Python" / versiya / "x64.complete").exists():
        raise RuntimeError(f"после setup.sh нет {kesh}/Python/{versiya}/x64.complete")
    return versiya


def postavit_node(kesh: Path, nachalo: str, manifest: list[dict]) -> str:
    versiya, url = vybrat(manifest, nachalo, "linux", None)
    cel = kesh / "node" / versiya / "x64"
    if (kesh / "node" / versiya / "x64.complete").exists():
        return versiya
    with tempfile.TemporaryDirectory(dir=kesh) as tmp:
        papka = Path(tmp) / "nd"
        _rasputat(url, papka)
        vnutri = [p for p in papka.iterdir()]
        koren = vnutri[0] if len(vnutri) == 1 and vnutri[0].is_dir() else papka   # архив node-<версия>-linux-x64/…
        cel.parent.mkdir(parents=True, exist_ok=True)
        koren.rename(cel)
    (kesh / "node" / versiya / "x64.complete").touch()
    if not (cel / "bin" / "node").exists():
        raise RuntimeError(f"в {cel} нет bin/node")
    return versiya


def glavnaya(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--kesh", required=True)
    p.add_argument("--python", action="append", default=[], help="начало версии, напр. 3.12")
    p.add_argument("--node", action="append", default=[], help="начало версии, напр. 20")
    p.add_argument("--manifest-python", default=MANIFEST_PYTHON)
    p.add_argument("--manifest-node", default=MANIFEST_NODE)
    a = p.parse_args(argv)
    kesh = Path(a.kesh)
    kesh.mkdir(parents=True, exist_ok=True)
    try:
        if a.python:
            mp = _manifest(a.manifest_python)
            for v in a.python:
                print(f"kesh: Python {postavit_python(kesh, v, mp)}")
        if a.node:
            mn = _manifest(a.manifest_node)
            for v in a.node:
                print(f"kesh: Node {postavit_node(kesh, v, mn)}")
    except (ValueError, RuntimeError, OSError) as e:
        print(f"kesh_instrumentov: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(glavnaya(sys.argv[1:]))
