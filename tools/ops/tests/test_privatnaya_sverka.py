"""Z118 · сверка копий `privatnaya_sverka.py`: равные, разные, не скопированные, только в закрытом; режим --posle; содержимое в вывод не попадает. БЕЗ сети."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
SCRIPT = OPS / "privatnaya_sverka.py"

if shutil.which("git") is None:
    pytest.skip("нет git", allow_module_level=True)

SECRET = b"SEKRETNYJ-TEKST-PROMPTA\n"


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
    return str(path)


def run(repo, private, *extra):
    p = subprocess.run([sys.executable, str(SCRIPT), "--private", str(private), "--repo", repo, "--rev", "HEAD", *extra], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout


def put(root, rel, data):
    f = Path(root) / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)


@pytest.fixture()
def mir(tmp_path):
    repo = mkrepo(tmp_path / "osn", {"tools/floorplan/prompty/a.md": SECRET, "tools/floorplan/prompty/opus/b.md": b"b\n", "tools/floorplan/other.py": b"x\n"})
    priv = tmp_path / "zakr"
    put(priv, "tools/floorplan/prompty/a.md", SECRET)
    put(priv, "tools/floorplan/prompty/opus/b.md", b"b\n")
    return repo, priv


def test_ravny(mir):
    code, out = run(*mir)
    assert code == 0 and "равны: 2 · разные: 0" in out and "копии сходятся" in out


def test_raznye_bajty(mir):
    repo, priv = mir
    put(priv, "tools/floorplan/prompty/opus/b.md", b"drugoe\n")
    code, out = run(repo, priv)
    assert code == 1 and "РАЗНЫЕ БАЙТЫ: tools/floorplan/prompty/opus/b.md" in out


def test_ne_skopirovano(mir):
    repo, priv = mir
    (priv / "tools/floorplan/prompty/opus/b.md").unlink()
    code, out = run(repo, priv)
    assert code == 1 and "ТОЛЬКО В ОСНОВНОМ (не скопировано): tools/floorplan/prompty/opus/b.md" in out


def test_lishnee_v_zakrytom_do_i_posle(mir):
    repo, priv = mir
    put(priv, "tools/floorplan/prompty/new.md", b"n\n")
    assert run(repo, priv)[0] == 1
    assert run(repo, priv, "--posle")[0] == 0


def test_nechego_sveryat(tmp_path):
    repo = mkrepo(tmp_path / "osn", {"tools/floorplan/other.py": b"x\n"})
    (tmp_path / "zakr").mkdir()
    code, out = run(repo, tmp_path / "zakr")
    assert code == 1 and "НЕЧЕГО СВЕРЯТЬ" in out


def test_net_papki(tmp_path, mir):
    code, out = run(mir[0], tmp_path / "net")
    assert code == 2 and "нет папки" in out


def test_soderzhimoe_ne_pechataetsya(mir):
    repo, priv = mir
    put(priv, "tools/floorplan/prompty/a.md", SECRET + b"izmeneno\n")
    code, out = run(repo, priv)
    assert code == 1 and "SEKRETNYJ" not in out
