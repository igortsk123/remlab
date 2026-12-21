"""Z101 (Astra v3.6 § 2): `tools/ops/worker-token-new.sh` пишет токен АТОМАРНО и не перезаписывает существующий файл (раньше «есть ли файл» и запись были
двумя шагами — гонка и запись поверх ссылки). Печатает только строку `имя=sha256`, сам токен — только в файл с правами 600.
Запуск: python3 -m pytest tools/ops/tests/test_worker_token_new.py"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "worker-token-new.sh"


def run(*args: str):
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, timeout=30)


def test_pishet_token_v_fajl_600_i_pechataet_tolko_hesh(tmp_path):
    f = tmp_path / "tok"
    r = run("dev-A", str(f))
    assert r.returncode == 0, r.stderr
    tok = f.read_text()
    assert len(tok) >= 40 and stat.S_IMODE(f.stat().st_mode) == 0o600
    assert r.stdout.strip() == f"dev-A={hashlib.sha256(tok.encode()).hexdigest()}"
    assert tok not in r.stdout and tok not in r.stderr


def test_sushchestvuyushchij_fajl_ne_perezapisyvaetsya(tmp_path):
    f = tmp_path / "tok"
    f.write_text("STARYJ")
    r = run("dev-A", str(f))
    assert r.returncode == 1 and r.stdout == "" and "не перезаписываю" in r.stderr
    assert f.read_text() == "STARYJ"


def test_ssylka_ne_proglatyvaetsya_i_cel_ne_trogaetsya(tmp_path):
    target = tmp_path / "target"
    target.write_text("ЧУЖОЕ")
    link = tmp_path / "link"
    link.symlink_to(target)
    r = run("dev-A", str(link))
    assert r.returncode == 1 and r.stdout == ""
    assert target.read_text() == "ЧУЖОЕ" and link.is_symlink()
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "net-takogo")
    r = run("dev-A", str(dangling))
    assert r.returncode == 1 and not (tmp_path / "net-takogo").exists()


def test_gonka_dvuh_zapuskov_pobezhdaet_odin(tmp_path):
    f = tmp_path / "tok"
    with ThreadPoolExecutor(8) as ex:
        out = list(ex.map(lambda _: run("dev-A", str(f)), range(8)))
    ok = [r for r in out if r.returncode == 0]
    assert len(ok) == 1                                                    # файл создан одним; остальные отказ без вывода хеша
    assert all(r.stdout == "" for r in out if r.returncode != 0)
    tok = f.read_text()
    assert ok[0].stdout.strip() == f"dev-A={hashlib.sha256(tok.encode()).hexdigest()}"      # напечатан хеш именно оставшегося токена


def test_photos_i_plohie_argumenty(tmp_path):
    f = tmp_path / "ptok"
    r = run("dev-host-photos", str(f), "photos")
    assert r.returncode == 0 and re.fullmatch(r"dev-host-photos=[0-9a-f]{64}", r.stdout.strip()) and "TRIAL_PHOTO_TOKENS" in r.stderr
    assert run("bad name", str(tmp_path / "x")).returncode == 2
    assert run("dev-A", "").returncode == 2
    assert run("dev-A", str(tmp_path / "y"), "voobshche-drugoe").returncode == 2 and not (tmp_path / "y").exists()
    assert not os.path.exists(tmp_path / "x")
