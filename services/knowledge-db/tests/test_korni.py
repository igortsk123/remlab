"""Z118 волна 2В: корпус базы знаний берётся из закрытой папки, если он там есть; иначе из репо; опечатка в переменной — ошибка."""
import importlib.util
from pathlib import Path

import pytest

KORNI = Path(__file__).resolve().parents[1] / "kdb" / "korni.py"
REPO = Path(__file__).resolve().parents[3]


def _zagruzit():
    spec = importlib.util.spec_from_file_location("kdb_korni_proba", KORNI)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_bez_zakrytoj_papki_iz_repo(monkeypatch, tmp_path):
    monkeypatch.delenv("REMLAB_PRIVATE_DIR", raising=False)
    m = _zagruzit()
    assert m.KB_ROOT in (REPO / "remlab_knowledge_db_v1", REPO / "private" / "remlab_knowledge_db_v1")


def test_est_v_zakrytoj_papke_beretsya_ottuda(monkeypatch, tmp_path):
    (tmp_path / "remlab_knowledge_db_v1").mkdir()
    monkeypatch.setenv("REMLAB_PRIVATE_DIR", str(tmp_path))
    assert _zagruzit().KB_ROOT == tmp_path / "remlab_knowledge_db_v1"


def test_net_v_zakrytoj_papke_iz_repo(monkeypatch, tmp_path):
    monkeypatch.setenv("REMLAB_PRIVATE_DIR", str(tmp_path))      # папка есть, корпуса в ней нет — запасной путь репо
    assert _zagruzit().KB_ROOT == REPO / "remlab_knowledge_db_v1"


def test_peremennaya_na_nesushchestvuyushchuyu_papku_oshibka(monkeypatch, tmp_path):
    monkeypatch.setenv("REMLAB_PRIVATE_DIR", str(tmp_path / "net-takoj"))
    with pytest.raises(ValueError):
        _zagruzit()
