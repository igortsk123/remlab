"""Z118 · сборщик снимка читает промпты /try из закрытого репо: `make_snapshot_sha` (--private-repo/--private-sha). БЕЗ сети, свои мини-репо в tmp.

Что проверяем:
  1) privatnye_puti — только tools/floorplan/prompty и вложенное, не соседние имена;
  2) prompt_opus_v_repo: закрытый репо задан — каталог читается оттуда, sha256 сверяется; нет AKTIVNYE.json в закрытом — отказ;
  3) промпты вынесены из основного репо (есть private_dir.py, нет AKTIVNYE.json), закрытого репо не дали — отказ с подсказкой, а не тихий откат на старое место;
  4) старый коммит без каталога и без private_dir.py — прежнее место PROMPT_DO_KATALOGA (поведение не менялось);
  5) repo_files_priv: пути каталога — из закрытого репо, прочее — из основного;
  6) sliyanie_zakrytogo: файл есть в обоих репо с разными байтами — отказ; те же байты — источник «закрытый»; файла в основном нет — добавляется.
"""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))

if shutil.which("git") is None:
    pytest.skip("нет git", allow_module_level=True)

import make_snapshot_sha as MS  # noqa: E402

PROMPT = b"prompt v1 \xd1\x82\xd0\xb5\xd1\x81\xd1\x82\n"
AKT = lambda data: json.dumps({"opus": {"versiya": "v1", "sha256": hashlib.sha256(data).hexdigest()}}).encode()  # noqa: E731


def mkrepo(path, files):
    path.mkdir(parents=True)
    for rel, data in files.items():
        f = path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    git = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git[:3] + ["init", "-q"], check=True, stdin=subprocess.DEVNULL)
    subprocess.run(git + ["add", "-A"], check=True, stdin=subprocess.DEVNULL)
    subprocess.run(git + ["commit", "-q", "-m", "x"], check=True, stdin=subprocess.DEVNULL)
    return str(path), subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()


@pytest.fixture()
def mir(tmp_path):
    zakr = mkrepo(tmp_path / "zakr", {"tools/floorplan/prompty/AKTIVNYE.json": AKT(PROMPT), "tools/floorplan/prompty/opus/v1.md": PROMPT})
    osn_vynes = mkrepo(tmp_path / "osn", {"tools/floorplan/private_dir.py": b"# marker\n", "tools/floorplan/x.py": b"x=1\n"})
    osn_staryj = mkrepo(tmp_path / "staryj", {"tools/floorplan/x.py": b"x=1\n"})
    return zakr, osn_vynes, osn_staryj


def test_privatnye_puti():
    got = MS.privatnye_puti(["tools/floorplan/prompty/opus/v1.md", "tools/floorplan/prompty", "tools/floorplan/prompty_aktivnye.py", "tools/floorplan/etazhi/x.py"])
    assert got == ["tools/floorplan/prompty/opus/v1.md", "tools/floorplan/prompty"]


def test_prompt_iz_zakrytogo(mir):
    zakr, osn, _ = mir
    assert MS.prompt_opus_v_repo(osn[0], osn[1], zakr) == "tools/floorplan/prompty/opus/v1.md"


def test_zakrytyj_bez_kataloga_otkaz(mir, tmp_path):
    _, osn, _ = mir
    pusto = mkrepo(tmp_path / "pusto", {"a.txt": b"a\n"})
    with pytest.raises(RuntimeError, match="нет tools/floorplan/prompty/AKTIVNYE.json"):
        MS.prompt_opus_v_repo(osn[0], osn[1], pusto)


def test_sha256_ne_tot_otkaz(tmp_path, mir):
    _, osn, _ = mir
    bad = mkrepo(tmp_path / "bad", {"tools/floorplan/prompty/AKTIVNYE.json": AKT(PROMPT), "tools/floorplan/prompty/opus/v1.md": b"podmena\n"})
    with pytest.raises(RuntimeError, match="sha256 не тот"):
        MS.prompt_opus_v_repo(osn[0], osn[1], bad)


def test_vyneseno_bez_zakrytogo_otkaz(mir):
    _, osn, _ = mir
    with pytest.raises(RuntimeError, match="--private-repo"):
        MS.prompt_opus_v_repo(osn[0], osn[1])


def test_staryj_kommit_prezhnee_mesto(mir):
    _, _, stary = mir
    assert MS.prompt_opus_v_repo(stary[0], stary[1]) == MS.PROMPT_DO_KATALOGA


def test_repo_files_priv_razdelyaet(mir):
    zakr, osn, _ = mir
    got = MS.repo_files_priv(osn[0], osn[1], ["tools/floorplan/x.py", "tools/floorplan/prompty/opus/v1.md"], zakr)
    assert got["tools/floorplan/x.py"][0] == b"x=1\n" and got["tools/floorplan/prompty/opus/v1.md"][0] == PROMPT


def test_sliyanie_dobavlyaet_i_pomechaet(mir):
    zakr, osn, _ = mir
    plan = {"tools/floorplan/x.py": (b"x=1\n", 0o644, "репо", 0)}
    MS.sliyanie_zakrytogo(plan, zakr)
    assert plan["tools/floorplan/prompty/opus/v1.md"][0] == PROMPT
    assert plan["tools/floorplan/prompty/opus/v1.md"][2].startswith("закрытый " + zakr[1])


def test_sliyanie_raznye_bajty_otkaz(mir):
    zakr, _, _ = mir
    plan = {"tools/floorplan/prompty/opus/v1.md": (b"drugoe\n", 0o644, "репо", 0)}
    with pytest.raises(RuntimeError, match="разные"):
        MS.sliyanie_zakrytogo(plan, zakr)


def test_sliyanie_odinakovye_bajty_ok(mir):
    zakr, _, _ = mir
    plan = {"tools/floorplan/prompty/opus/v1.md": (PROMPT, 0o644, "репо", 0)}
    MS.sliyanie_zakrytogo(plan, zakr)
    assert plan["tools/floorplan/prompty/opus/v1.md"][2].startswith("закрытый ")
