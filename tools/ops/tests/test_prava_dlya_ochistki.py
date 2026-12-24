"""Прибиратель прав из conftest (`vernut_prava_na_zapis`): возвращает владельцу rwx на каталогах и rw на файлах, не трогает ссылки и не зависит от того,
что тест подменил в `os` (24.12: подмена os.scandir в test_logs_size_report роняла прибиратель на os.walk — «'Ctx' object is not an iterator»)."""
import importlib.util
import os
import stat
from pathlib import Path

spec = importlib.util.spec_from_file_location("conftest_ops_prava", Path(__file__).with_name("conftest.py"))
CF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CF)


def derevo(tmp_path: Path) -> Path:
    r = tmp_path / "r"
    (r / "a" / "b").mkdir(parents=True)
    (r / "a" / "b" / "f.txt").write_text("x")
    (r / "a" / "b" / "f.txt").chmod(0o400)
    (r / "c").mkdir()
    (r / "c" / "g.txt").write_text("y")
    (tmp_path / "snaruzhi").write_text("не наш")
    (tmp_path / "snaruzhi").chmod(0o444)
    os.symlink(str(tmp_path / "snaruzhi"), str(r / "c" / "ssylka"))
    (r / "a" / "b").chmod(0o644)      # без x, как делал TlsCaddy с certs/ca
    (r / "a").chmod(0o555)            # без w, как тест 0555
    (r / "c").chmod(0o000)
    return r


def mody(r: Path) -> dict:
    return {p: stat.S_IMODE(os.lstat(p).st_mode) for p in (r / "a", r / "a" / "b", r / "a" / "b" / "f.txt", r / "c", r / "c" / "g.txt")}


def test_vozvrashchaet_prava_kak_est(tmp_path):
    r = derevo(tmp_path)
    try:
        assert CF.vernut_prava_na_zapis(r) == 4
        m = mody(r)
        assert m[r / "a"] & 0o700 == 0o700 and m[r / "a" / "b"] & 0o700 == 0o700 and m[r / "c"] & 0o700 == 0o700
        assert m[r / "a" / "b" / "f.txt"] & 0o600 == 0o600 and m[r / "c" / "g.txt"] & 0o600 == 0o600
        assert stat.S_IMODE(os.lstat(tmp_path / "snaruzhi").st_mode) == 0o444, "чужое по ссылке не трогаем"
        assert CF.vernut_prava_na_zapis(r) == 0, "второй проход ничего не меняет"
    finally:
        CF.vernut_prava_na_zapis(r)


def test_ne_zavisit_ot_podmenennyh_os_funkcij(tmp_path, monkeypatch):
    """Как test_logs_size_report: scandir/walk/listdir подменены на «ломаные» — прибиратель обязан работать на настоящих."""
    r = derevo(tmp_path)

    def lomano(*a, **k):
        raise AssertionError("прибиратель позвал подменённую функцию os")

    for imya in ("scandir", "walk", "listdir"):
        monkeypatch.setattr(os, imya, lomano)
    try:
        assert CF.vernut_prava_na_zapis(r) == 4
        assert mody(r)[r / "a" / "b"] & 0o700 == 0o700
    finally:
        monkeypatch.undo()
        CF.vernut_prava_na_zapis(r)
