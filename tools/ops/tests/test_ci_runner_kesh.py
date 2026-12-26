"""Z117: кэш инструментов образа раннера (`infra/ci-runner/kesh_instrumentov.py`) — выбор версии из манифеста и установка в каталог кэша.
Без сети: «скачивание» — file:// из временной папки, архивы собраны тут же (настоящий setup.sh-подобный скрипт для Python, дерево bin/node для Node)."""
from __future__ import annotations

import importlib.util
import json
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PAPKA = ROOT / "infra" / "ci-runner"
spec = importlib.util.spec_from_file_location("ci_runner_kesh", PAPKA / "kesh_instrumentov.py")
K = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = K
spec.loader.exec_module(K)


def _zapis(v, url, stable=True, pv="24.04", platforma="linux", arch="x64"):
    f = {"filename": url.rsplit("/", 1)[-1], "arch": arch, "platform": platforma, "download_url": url}
    if pv:
        f["platform_version"] = pv
    return {"version": v, "stable": stable, "files": [f]}


def test_vybor_samoj_svezhej_stabilnoj_s_nachalom():
    m = [_zapis("3.12.8", "u/3.12.8"), _zapis("3.12.10", "u/3.12.10"), _zapis("3.12.9", "u/3.12.9"),
         _zapis("3.13.1", "u/3.13.1"), _zapis("3.12.11-rc.1", "u/rc", stable=False), _zapis("3.120.0", "u/3.120.0")]
    assert K.vybrat(m, "3.12", "linux", "24.04") == ("3.12.10", "u/3.12.10")      # 10 > 9 по числам, не по строкам; 3.120 — не «3.12»; нестабильная не берётся


def test_vybor_platforma_i_versiya_sistemy():
    m = [_zapis("3.12.9", "u/22", pv="22.04"), _zapis("3.12.8", "u/24", pv="24.04"), _zapis("3.12.10", "u/win", platforma="win32", pv=None),
         _zapis("3.12.11", "u/arm", arch="arm64")]
    assert K.vybrat(m, "3.12", "linux", "24.04") == ("3.12.8", "u/24")              # свежее есть, но под другую систему/платформу/arch — не берём


def test_vybor_node_без_версии_системы():
    m = [_zapis("20.18.1", "u/n1", pv=None), _zapis("20.19.0", "u/n2", pv=None), _zapis("22.1.0", "u/n3", pv=None)]
    assert K.vybrat(m, "20", "linux", None) == ("20.19.0", "u/n2")


@pytest.mark.parametrize("nachalo", ["3.9", "4", ""])
def test_vybor_net_podhodyashchej(nachalo):
    with pytest.raises(ValueError):
        K.vybrat([_zapis("3.12.8", "u/1")], nachalo, "linux", "24.04")


def _arhiv_python(papka: Path, versiya: str) -> str:
    """Архив как у actions/python-versions: setup.sh кладёт Python в $AGENT_TOOLSDIRECTORY/Python/<версия>/x64 и ставит метку x64.complete."""
    src = papka / f"src-py-{versiya}"
    src.mkdir()
    (src / "setup.sh").write_text(
        f'#!/bin/bash\nset -e\nD="$AGENT_TOOLSDIRECTORY/Python/{versiya}"\nmkdir -p "$D/x64/bin"\nprintf x > "$D/x64/bin/python"\ntouch "$D/x64.complete"\n', encoding="utf-8")
    a = papka / f"python-{versiya}.tar.gz"
    with tarfile.open(a, "w:gz") as t:
        t.add(src / "setup.sh", arcname="setup.sh")
    return a.as_uri()


def _arhiv_node(papka: Path, versiya: str, s_bin: bool = True) -> str:
    """Архив node: один каталог node-<версия>-linux-x64/ с bin/node внутри."""
    kor = papka / f"node-{versiya}-linux-x64"
    (kor / "bin").mkdir(parents=True)
    if s_bin:
        (kor / "bin" / "node").write_text("x", encoding="utf-8")
    (kor / "LICENSE").write_text("l", encoding="utf-8")
    a = papka / f"node-{versiya}.tar.gz"
    with tarfile.open(a, "w:gz") as t:
        t.add(kor, arcname=kor.name)
    return a.as_uri()


def test_python_stavitsya_v_kesh_i_vtoroj_raz_ne_kachaet(tmp_path):
    kesh = tmp_path / "kesh"
    kesh.mkdir()
    m = [_zapis("3.12.9", _arhiv_python(tmp_path, "3.12.9"))]
    assert K.postavit_python(kesh, "3.12", m) == "3.12.9"
    assert (kesh / "Python" / "3.12.9" / "x64" / "bin" / "python").exists() and (kesh / "Python" / "3.12.9" / "x64.complete").exists()
    m[0]["files"][0]["download_url"] = (tmp_path / "net-takogo.tgz").as_uri()
    assert K.postavit_python(kesh, "3.12", m) == "3.12.9"      # уже готово — сеть не нужна


def test_python_bez_metki_posle_setup_sh_oshibka(tmp_path):
    kesh = tmp_path / "kesh"
    kesh.mkdir()
    src = tmp_path / "s"
    src.mkdir()
    (src / "setup.sh").write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
    a = tmp_path / "p.tar.gz"
    with tarfile.open(a, "w:gz") as t:
        t.add(src / "setup.sh", arcname="setup.sh")
    with pytest.raises(RuntimeError):
        K.postavit_python(kesh, "3.12", [_zapis("3.12.9", a.as_uri())])


def test_node_stavitsya_s_metkoj_complete(tmp_path):
    kesh = tmp_path / "kesh"
    kesh.mkdir()
    m = [_zapis("20.19.0", _arhiv_node(tmp_path, "20.19.0"), pv=None)]
    assert K.postavit_node(kesh, "20", m) == "20.19.0"
    assert (kesh / "node" / "20.19.0" / "x64" / "bin" / "node").exists() and (kesh / "node" / "20.19.0" / "x64.complete").exists()
    assert not [p for p in kesh.iterdir() if p.name.startswith("tmp")], "временная папка не должна оставаться в кэше"


def test_node_bez_bin_node_oshibka(tmp_path):
    kesh = tmp_path / "kesh"
    kesh.mkdir()
    with pytest.raises(RuntimeError):
        K.postavit_node(kesh, "20", [_zapis("20.19.0", _arhiv_node(tmp_path, "20.19.0", s_bin=False), pv=None)])


def test_glavnaya_kod_i_stderr(tmp_path, capsys):
    kesh = tmp_path / "kesh"
    mp = tmp_path / "mp.json"
    mp.write_text(json.dumps([_zapis("3.12.9", _arhiv_python(tmp_path, "3.12.9"))]), encoding="utf-8")
    mn = tmp_path / "mn.json"
    mn.write_text(json.dumps([_zapis("20.19.0", _arhiv_node(tmp_path, "20.19.0"), pv=None)]), encoding="utf-8")
    assert K.glavnaya(["--kesh", str(kesh), "--python", "3.12", "--node", "20", "--manifest-python", str(mp), "--manifest-node", str(mn)]) == 0
    out = capsys.readouterr().out
    assert "Python 3.12.9" in out and "Node 20.19.0" in out
    assert K.glavnaya(["--kesh", str(kesh), "--python", "3.9", "--manifest-python", str(mp)]) == 1      # нет версии → образ не собирается
    assert "kesh_instrumentov:" in capsys.readouterr().err
