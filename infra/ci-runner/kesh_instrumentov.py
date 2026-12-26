#!/usr/bin/env python3
"""Кэш инструментов раннера (RUNNER_TOOL_CACHE) при сборке образа — Python и Node нужных версий уже лежат, job их не качает (Z117).
Берёт те же сборки, что и actions/setup-python и actions/setup-node: манифесты actions/python-versions и actions/node-versions.
  python3 kesh_instrumentov.py --kesh /opt/hostedtoolcache --python 3.12 --node 20
Версия — «3.12» / «20»: берётся самая свежая стабильная с этим началом. Сбой скачивания или распаковки — код 1 (образ без кэша не собираем:
на пробе job молча пошла бы качать сама). Архив сверяется с sha256, опубликованной GitHub у файла релиза (opublikovannaya_summa); не совпала или не опубликована — тоже код 1. Запуск — root при сборке образа (ustanovka.sh); права на кэш отдаёт потом сам ustanovka.sh.
Кэш в setup-*: <кэш>/<Инструмент>/<версия>/<arch>/ + пустой файл <arch>.complete рядом с каталогом версии — по нему action признаёт версию готовой."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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


RX_RELIZ = re.compile(r"^https://github\.com/(?P<repo>actions/(?:python|node)-versions)/releases/download/(?P<tag>[^/]+)/(?P<imya>[^/]+)$")


def opublikovannaya_summa(url: str) -> str:
    """sha256 архива, ОПУБЛИКОВАННАЯ GitHub у файла релиза (API releases/tags/<тег> → assets[].digest), а не из того же манифеста.
    Адрес — только релиз actions/python-versions или actions/node-versions (манифест из ветки main не уведёт нас на чужой сервер).
    Суммы нет или она не sha256 — ошибка: образ с непроверенным архивом не собираем."""
    m = RX_RELIZ.match(url)
    if not m:
        raise ValueError(f"адрес архива не из релиза actions/python-versions|node-versions: {url}")
    api = f"https://api.github.com/repos/{m['repo']}/releases/tags/{m['tag']}"
    zapros = urllib.request.Request(api, headers={"Accept": "application/vnd.github+json", "User-Agent": "remlab-ci-image"})
    pos = None
    for i in range(4):
        try:
            with urllib.request.urlopen(zapros, timeout=60) as r:
                reliz = json.loads(r.read().decode("utf-8"))
            break
        except Exception as e:  # noqa: BLE001 — сеть или лимит API: повтор, потом громко
            pos = e
            time.sleep(min(2 ** i, 10))
    else:
        raise RuntimeError(f"не прочитан релиз {api}: {pos}")
    for a in reliz.get("assets", []):
        if a.get("name") == m["imya"]:
            d = str(a.get("digest") or "")
            if re.fullmatch(r"sha256:[0-9a-f]{64}", d):
                return d.split(":", 1)[1]
            raise RuntimeError(f"у {m['imya']} в релизе {m['tag']} нет опубликованной суммы sha256 (digest={d!r})")
    raise RuntimeError(f"в релизе {m['tag']} нет файла {m['imya']}")


def _rasputat(url: str, kuda: Path, summa_iz=opublikovannaya_summa) -> None:
    """Скачать, сверить sha256 с опубликованной (summa_iz(url) → 64 hex), только потом писать и распаковывать."""
    dannye = _poluchit(url)
    ozhid, fakt = summa_iz(url).lower(), hashlib.sha256(dannye).hexdigest()
    if fakt != ozhid:
        raise RuntimeError(f"sha256 архива не совпал с опубликованным: {url}: получили {fakt}, опубликовано {ozhid}")
    arh = kuda.with_suffix(".tgz")
    arh.write_bytes(dannye)
    with tarfile.open(arh) as t:
        t.extractall(kuda, filter="data")
    arh.unlink()


def postavit_python(kesh: Path, nachalo: str, manifest: list[dict], platform_version: str = "24.04", summa_iz=opublikovannaya_summa) -> str:
    versiya, url = vybrat(manifest, nachalo, "linux", platform_version)
    if (kesh / "Python" / versiya / "x64.complete").exists():
        return versiya
    with tempfile.TemporaryDirectory(dir=kesh) as tmp:
        papka = Path(tmp) / "py"
        _rasputat(url, papka, summa_iz)
        # в архиве actions/python-versions — setup.sh: кладёт Python в $AGENT_TOOLSDIRECTORY/Python/<версия>/x64 и ставит метку x64.complete
        env = {**os.environ, "AGENT_TOOLSDIRECTORY": str(kesh)}
        r = subprocess.run(["bash", "setup.sh"], cwd=papka, env=env, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"setup.sh Python {versiya}: {(r.stdout + r.stderr)[-600:]}")
    if not (kesh / "Python" / versiya / "x64.complete").exists():
        raise RuntimeError(f"после setup.sh нет {kesh}/Python/{versiya}/x64.complete")
    return versiya


def postavit_node(kesh: Path, nachalo: str, manifest: list[dict], summa_iz=opublikovannaya_summa) -> str:
    versiya, url = vybrat(manifest, nachalo, "linux", None)
    cel = kesh / "node" / versiya / "x64"
    if (kesh / "node" / versiya / "x64.complete").exists():
        return versiya
    with tempfile.TemporaryDirectory(dir=kesh) as tmp:
        papka = Path(tmp) / "nd"
        _rasputat(url, papka, summa_iz)
        vnutri = [p for p in papka.iterdir()]
        koren = vnutri[0] if len(vnutri) == 1 and vnutri[0].is_dir() else papka   # архив node-<версия>-linux-x64/…
        cel.parent.mkdir(parents=True, exist_ok=True)
        koren.rename(cel)
    (kesh / "node" / versiya / "x64.complete").touch()
    if not (cel / "bin" / "node").exists():
        raise RuntimeError(f"в {cel} нет bin/node")
    return versiya


def glavnaya(argv: list[str], summa_iz=opublikovannaya_summa) -> int:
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
                print(f"kesh: Python {postavit_python(kesh, v, mp, summa_iz=summa_iz)}")
        if a.node:
            mn = _manifest(a.manifest_node)
            for v in a.node:
                print(f"kesh: Node {postavit_node(kesh, v, mn, summa_iz=summa_iz)}")
    except (ValueError, RuntimeError, OSError) as e:
        print(f"kesh_instrumentov: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(glavnaya(sys.argv[1:]))
