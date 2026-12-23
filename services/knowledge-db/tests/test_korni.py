"""Z118 волна 2В: корпус базы знаний берётся из закрытой папки, если он там есть; иначе из репо; нет нигде — понятная ошибка; путь строит только korni.

Проверки идут на ПОДСТАВНОМ репо во временной папке (копия korni.py и private_dir.py на тех же относительных путях), поэтому не зависят от того,
лежит ли настоящий корпус в этой копии проекта. Приёмка 23.12 (рабочий 5): ветка «нет private_dir.py» и «нет корпуса нигде» были без теста, а путь мимо
korni (phase9) тесты не замечали — сторож внизу."""
import ast
import importlib.util
import shutil
from pathlib import Path

import pytest

KDB = Path(__file__).resolve().parents[1]
KORNI = KDB / "kdb" / "korni.py"
REPO = Path(__file__).resolve().parents[3]
PRIVATE_DIR = REPO / "tools" / "floorplan" / "private_dir.py"
NAME = "remlab_knowledge_db_v1"


def _repo(tmp_path, *, private_dir=True, korpus_v_repo=False):
    """Подставной репо: services/knowledge-db/kdb/korni.py (+ tools/floorplan/private_dir.py, + корпус в репо)."""
    r = tmp_path / "repo"
    (r / "services" / "knowledge-db" / "kdb").mkdir(parents=True)
    shutil.copy(KORNI, r / "services" / "knowledge-db" / "kdb" / "korni.py")
    if private_dir:
        (r / "tools" / "floorplan").mkdir(parents=True)
        shutil.copy(PRIVATE_DIR, r / "tools" / "floorplan" / "private_dir.py")
    if korpus_v_repo:
        (r / NAME).mkdir()
    return r


def _zagruzit(r):
    spec = importlib.util.spec_from_file_location("kdb_korni_proba", r / "services" / "knowledge-db" / "kdb" / "korni.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(autouse=True)
def _bez_peremennoj(monkeypatch):
    monkeypatch.delenv("REMLAB_PRIVATE_DIR", raising=False)


def test_nastoyashchij_korpus_na_meste():
    from kdb.korni import KB_ROOT
    assert KB_ROOT.is_dir() and KB_ROOT.name == NAME


def test_bez_zakrytoj_papki_iz_repo(tmp_path):
    r = _repo(tmp_path, korpus_v_repo=True)
    assert _zagruzit(r).KB_ROOT == r / NAME


def test_est_v_zakrytoj_papke_beretsya_ottuda(monkeypatch, tmp_path):
    r = _repo(tmp_path, korpus_v_repo=True)             # в репо тоже есть — закрытая папка главнее
    z = tmp_path / "zakrytaya"
    (z / NAME).mkdir(parents=True)
    monkeypatch.setenv("REMLAB_PRIVATE_DIR", str(z))
    assert _zagruzit(r).KB_ROOT == z / NAME


def test_est_v_private_vnutri_repo_beretsya_ottuda(tmp_path):
    r = _repo(tmp_path, korpus_v_repo=True)
    (r / "private" / NAME).mkdir(parents=True)
    assert _zagruzit(r).KB_ROOT == r / "private" / NAME


def test_net_v_zakrytoj_papke_iz_repo(monkeypatch, tmp_path):
    r = _repo(tmp_path, korpus_v_repo=True)
    z = tmp_path / "zakrytaya"
    z.mkdir()                                            # папка есть, корпуса в ней нет — запасной путь репо
    monkeypatch.setenv("REMLAB_PRIVATE_DIR", str(z))
    assert _zagruzit(r).KB_ROOT == r / NAME


def test_peremennaya_na_nesushchestvuyushchuyu_papku_oshibka(monkeypatch, tmp_path):
    r = _repo(tmp_path, korpus_v_repo=True)
    monkeypatch.setenv("REMLAB_PRIVATE_DIR", str(tmp_path / "net-takoj"))
    with pytest.raises(ValueError):
        _zagruzit(r)


def test_net_private_dir_py_beretsya_iz_repo(tmp_path):
    """Старая копия без tools/floorplan/private_dir.py: корпус из репо, чужое не подставляется."""
    r = _repo(tmp_path, private_dir=False, korpus_v_repo=True)
    assert _zagruzit(r).KB_ROOT == r / NAME


def test_net_private_dir_py_i_net_korpusa_oshibka(tmp_path):
    r = _repo(tmp_path, private_dir=False)
    with pytest.raises(FileNotFoundError) as e:
        _zagruzit(r)
    assert "нет корпуса" in str(e.value) and str(r / NAME) in str(e.value)


def test_net_korpusa_nigde_ponyatnaya_oshibka(monkeypatch, tmp_path):
    """Закрытая папка подключена (есть), а корпуса нет ни в ней, ни в репо: ошибка называет ОБА пути и говорит про закрытую папку."""
    r = _repo(tmp_path)
    z = tmp_path / "zakrytaya"
    z.mkdir()
    monkeypatch.setenv("REMLAB_PRIVATE_DIR", str(z))
    with pytest.raises(FileNotFoundError) as e:
        _zagruzit(r)
    t = str(e.value)
    assert "нет корпуса" in t and str(z / NAME) in t and str(r / NAME) in t and "закрытая папка" in t


def test_net_korpusa_nigde_i_net_zakrytoj_papki(tmp_path):
    r = _repo(tmp_path)
    with pytest.raises(FileNotFoundError) as e:
        _zagruzit(r)
    t = str(e.value)
    assert "нет корпуса" in t and str(r / NAME) in t and "закрытая папка не найдена" in t


# ── сторож: путь к корпусу строит только korni ──

def _fajly_kdb():
    out = [p for p in sorted((KDB / "kdb").glob("*.py")) + sorted((KDB / "tests").glob("*.py")) if p.name not in ("korni.py", "test_korni.py")]
    assert len(out) > 10, "сторож ничего не нашёл — путь к папкам изменился?"
    return out


def _dokstroki(tree):
    """id узлов-докстрингов (в них путь можно упоминать)."""
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant):
            ids.add(id(n.body[0].value))
    return ids


def nashli_narusheniya(fajly):
    """[(файл, строка, что)]: имя корпуса в обычной строке кода (не докстринг) или своё присваивание KB_ROOT; KB_ROOT — только `from .korni import`."""
    bad = []
    for p in fajly:
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        doc = _dokstroki(tree)
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and NAME in n.value and id(n) not in doc:
                bad.append((p.name, n.lineno, f"строка с {NAME} мимо korni"))
            if isinstance(n, (ast.Assign, ast.AnnAssign)):
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    if isinstance(t, ast.Name) and t.id == "KB_ROOT":
                        bad.append((p.name, n.lineno, "свой KB_ROOT мимо korni"))
            if isinstance(n, ast.ImportFrom) and any(a.name == "KB_ROOT" for a in n.names) and (n.module or "").split(".")[-1] != "korni":
                bad.append((p.name, n.lineno, "KB_ROOT берётся не из korni"))
    return bad


def test_put_k_korpusu_tolko_cherez_korni():
    bad = nashli_narusheniya(_fajly_kdb())
    assert not bad, "путь к корпусу строится только в kdb/korni.py (Z118 2В): " + "; ".join(f"{f}:{ln} {c}" for f, ln, c in bad)


def test_storozh_lovit_put_mimo_korni(tmp_path):
    """Контроль сторожа: файл, строящий путь сам (как было у phase9), и файл со своим KB_ROOT — нарушения."""
    a = tmp_path / "plohoj.py"
    a.write_text('"""Докстринг с remlab_knowledge_db_v1 — можно."""\nfrom pathlib import Path\nP = Path(__file__).parents[3] / "remlab_knowledge_db_v1" / "runs"\nKB_ROOT = P\n', encoding="utf-8")
    b = tmp_path / "chuzhoj.py"
    b.write_text("from .drugoj import KB_ROOT\n", encoding="utf-8")
    c = tmp_path / "horoshij.py"
    c.write_text('"""remlab_knowledge_db_v1."""\nfrom .korni import KB_ROOT\n# remlab_knowledge_db_v1 в комментарии — можно\n', encoding="utf-8")
    kinds = sorted(x[2] for x in nashli_narusheniya([a, b, c]))
    assert kinds == sorted([f"строка с {NAME} мимо korni", "свой KB_ROOT мимо korni", "KB_ROOT берётся не из korni"])
