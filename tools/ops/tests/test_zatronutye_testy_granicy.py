"""Z4112 (возврат r17): границы предфильтра «затронутые тесты» — то, что прошлый набор не держал (13 выживших поломок).
Каждый тест — на одну границу: *_test.py; область tools/**/tests; переименование в diff; префикс папки conftest; сам модуль не в своём списке;
фильтр «тест есть в дереве»; удалённый тест с пометкой; левая граница имени файла; .tsx как модуль; index/__init__ по папке; путь без расширения для .ts;
пометка «тестов не нашла»; *.test.tsx как тест. Реальный git во временной папке, боевая копия не читается."""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import zatronutye_testy as Z  # noqa: E402

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
OK = "def test_a():\n    assert True\n"
JS_OK = "it('a', () => {});\n"


def g(repo, *a):
    r = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, env=ENV)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def put(repo, files):
    for p, t in files.items():
        f = repo / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(t, encoding="utf-8")


def commit(repo, msg):
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", msg)
    return g(repo, "rev-parse", "HEAD")


class Mini:
    """Маленькое репо: base из files, потом change() одним коммитом и run()."""

    def __init__(self, tmp_path, files):
        self.r = tmp_path / "m"
        self.r.mkdir()
        g(self.r, "init", "-q")
        put(self.r, files)
        self.base = commit(self.r, "base")
        self.sha = None

    def change(self, edits=None, delete=(), rename=()):
        put(self.r, edits or {})
        for d in delete:
            (self.r / d).unlink()
        for a, b in rename:
            (self.r / b).parent.mkdir(parents=True, exist_ok=True)
            (self.r / a).rename(self.r / b)
        self.sha = commit(self.r, "change")
        return Z.run(str(self.r), self.base, self.sha)


@pytest.fixture()
def mini(tmp_path):
    def make(files):
        return Mini(tmp_path, files)
    return make


def test_fajl_test_py_s_suffiksom_ne_teryaetsya(mini):
    m = mini({"tests/check_test.py": OK})
    r = m.change({"tests/check_test.py": OK + "\n# правка\n"})
    assert r["pytest"] == ["tests/check_test.py"]


def test_papka_tests_v_tools_nahoditsya_dazhe_bez_prefiksa_test_v_imeni(mini):
    m = mini({"tools/web/tests/panel.test.ts": JS_OK})
    r = m.change({"tools/web/tests/panel.test.ts": JS_OK + "// правка\n"})
    assert r["vitest"] == ["tools/web/tests/panel.test.ts"]               # область tools/**/tests/** — иначе тест без префикса test_ теряется


def test_vne_oblastej_test_ne_schitaetsya(mini):
    m = mini({"docs/guide_test.py": OK, "src/spec_check.test.ts": JS_OK})
    r = m.change({"docs/guide_test.py": OK + "# x\n", "src/spec_check.test.ts": JS_OK + "// x\n"})
    assert r["pytest"] == [] and r["vitest"] == []


def test_pereimenovanie_v_diff_dayot_dva_fajla_a_ne_sbivaet_razbor(mini):
    m = mini({"tools/direktor/m_alpha.py": "def f():\n    return 1\n", "tools/ops/tests/test_imp.py": "import m_alpha\n\n\n" + OK,
              "tools/ops/tests/test_other.py": "import m_other\n\n\n" + OK, "tools/direktor/m_other.py": "def f():\n    return 9\n"})
    r = m.change(rename=[("tools/direktor/m_alpha.py", "tools/direktor/m_alpha_new.py")])
    st = {row["file"]: row["status"] for row in r["by_file"]}
    assert st == {"tools/direktor/m_alpha.py": "D", "tools/direktor/m_alpha_new.py": "A"}
    assert r["pytest"] == ["tools/ops/tests/test_imp.py"]                     # тест старого имени ещё в дереве


def test_conftest_ne_beryot_sosednyuyu_papku_s_obshchim_nachalom_imeni(mini):
    m = mini({"tools/direktor/ad2/tests/test_in.py": OK, "tools/direktor/ad2/tests2/test_sib.py": OK, "tools/direktor/ad2/tests/conftest.py": "x = 1\n"})
    r = m.change({"tools/direktor/ad2/tests/conftest.py": "x = 2\n"})
    assert r["pytest"] == ["tools/direktor/ad2/tests/test_in.py"]


def test_conftest_v_korne_beryot_vse_testy(mini):
    m = mini({"tests/test_in.py": OK, "tools/ops/tests/test_in2.py": OK, "conftest.py": "x = 1\n"})
    r = m.change({"conftest.py": "x = 2\n"})
    assert set(r["pytest"]) == {"tests/test_in.py", "tools/ops/tests/test_in2.py"}


def test_modul_ne_popadaet_v_sobstvennyj_spisok(mini):
    m = mini({"tools/ops/tests/test_self.py": "import test_self_x\n\n\n" + OK, "tools/ops/tests/test_self_x.py": OK})
    T = Z.Tests(str(m.r), g(m.r, "rev-parse", "HEAD"))
    found, _ = Z.tests_for_module(T, "tools/ops/tests/test_self.py")         # имя файла теста содержит своё же имя — но себя не берём
    assert "tools/ops/tests/test_self.py" not in found
    assert "tools/ops/tests/test_self_x.py" in found


def test_prizrak_vne_dereva_iz_poiska_otsekaetsya(mini, monkeypatch):
    m = mini({"tools/direktor/m_ghost.py": "def f():\n    return 1\n", "tools/ops/tests/test_real.py": "import m_ghost\n\n\n" + OK})
    put(m.r, {"tools/direktor/m_ghost.py": "def f():\n    return 2\n"})
    sha = commit(m.r, "c")
    monkeypatch.setattr(Z, "tests_for_module", lambda T, p: ({"tools/ops/tests/test_ghost.py", "tools/ops/tests/test_real.py"}, ""))
    r = Z.run(str(m.r), m.base, sha)
    assert r["pytest"] == ["tools/ops/tests/test_real.py"]


def test_udalyonnyj_test_pomechen_v_note_i_ne_v_spiske(mini):
    m = mini({"tools/ops/tests/test_gone.py": OK, "tools/ops/tests/test_stay.py": OK})
    r = m.change(delete=["tools/ops/tests/test_gone.py"])
    assert r["pytest"] == []
    row = r["by_file"][0]
    assert row["status"] == "D" and "удалён" in row["note"]


def test_imya_fajla_s_levoj_granicej_chuzhoe_imya_ne_beryotsya(mini):
    m = mini({"tools/ops/x-helper.sh": "echo 1\n", "tools/ops/tests/test_own.py": "S = 'tools/ops/x-helper.sh'\n\n\n" + OK,
              "tools/ops/tests/test_alien.py": "S = 'old-x-helper.sh'\n\n\n" + OK, "tools/ops/tests/test_dot.py": "S = '.x-helper.sh'\n\n\n" + OK})
    r = m.change({"tools/ops/x-helper.sh": "echo 2\n"})
    assert r["pytest"] == ["tools/ops/tests/test_own.py"]


def test_tsx_modul_nahodit_vitest(mini):
    m = mini({"components/lk/StatTile.tsx": "export const StatTile = 1;\n", "tests/unit/stat-tile.test.ts": 'import { StatTile } from "@/components/lk/StatTile";\n' + JS_OK})
    r = m.change({"components/lk/StatTile.tsx": "export const StatTile = 2;\n"})
    assert r["vitest"] == ["tests/unit/stat-tile.test.ts"] and r["pytest"] == []


def test_init_py_beryotsya_po_imeni_papki(mini):
    m = mini({"tools/direktor/pkgmod/__init__.py": "x = 1\n", "tools/ops/tests/test_pkg.py": "from pkgmod import x\n\n\n" + OK})
    r = m.change({"tools/direktor/pkgmod/__init__.py": "x = 2\n"})
    assert r["pytest"] == ["tools/ops/tests/test_pkg.py"]


def test_index_ts_beryotsya_po_imeni_papki(mini):
    m = mini({"lib/lk/widget/index.ts": "export const w = 1;\n", "tests/unit/w.test.ts": 'import { w } from "@/lib/lk/widget";\n' + JS_OK})
    r = m.change({"lib/lk/widget/index.ts": "export const w = 2;\n"})
    assert r["vitest"] == ["tests/unit/w.test.ts"]


def test_ts_put_bez_rasshireniya_nahodit_test_pri_korotkom_imeni(mini):
    m = mini({"lib/lk/ab.ts": "export const a = 1;\n", "tests/unit/cover.test.ts": "// covers lib/lk/ab\n" + JS_OK, "tests/unit/other.test.ts": JS_OK})
    r = m.change({"lib/lk/ab.ts": "export const a = 2;\n"})
    assert r["vitest"] == ["tests/unit/cover.test.ts"]


def test_modul_bez_testov_pomechen_i_vidno_v_vyvode(mini):
    m = mini({"tools/direktor/lonely_mod.py": "x = 1\n", "tools/ops/tests/test_other.py": OK})
    r = m.change({"tools/direktor/lonely_mod.py": "x = 2\n"})
    assert r["by_file"][0]["note"] == "тестов, что импортируют или называют модуль, не нашла"
    assert "lonely_mod.py" in Z.render(r) and "не нашла" in Z.render(r)


def test_test_tsx_schitaetsya_testom_vitest(mini):
    m = mini({"tests/unit/panel.test.tsx": JS_OK, "tests/unit/other.test.ts": JS_OK})
    r = m.change({"tests/unit/panel.test.tsx": JS_OK + "// правка\n"})
    assert r["vitest"] == ["tests/unit/panel.test.tsx"] and r["pytest"] == []
