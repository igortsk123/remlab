"""Z4112: быстрый предфильтр «затронутые тесты» (tools/ops/zatronutye_testy.py) на ВРЕМЕННОМ репо в tmp_path: реальный git, коммиты base и SHA, боевая копия не читается.
Проверяем: изменение модуля находит ВСЕ его тесты (import, from, имя в тексте, имя файла), чужие не берёт; изменение теста — сам тест; неизвестный файл — пусто с пометкой;
conftest — папка; общее и короткое имя не раздувают список; удалённый тест выпадает, удалённый модуль всё ещё находит свои тесты; .ts — в vitest, не в pytest; чужие папки не считаются тестами;
вывод — ОДНА команда na-azure; плохая ревизия — код 2; рабочее дерево не меняется."""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import zatronutye_testy as Z  # noqa: E402

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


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


BASES: dict = {}
BASE = {
    "tools/direktor/m_alpha.py": "def f():\n    return 1\n",
    "tools/direktor/m_beta.py": "def f():\n    return 2\n",
    "tools/direktor/run.py": "def f():\n    return 3\n",
    "tools/direktor/word_mod.py": "def f():\n    return 4\n",
    "tools/ops/tests/test_imp.py": "import m_alpha\n\n\ndef test_a():\n    assert m_alpha.f() == 1\n",
    "tools/ops/tests/test_from.py": "from m_alpha import f\n\n\ndef test_a():\n    assert f() == 1\n",
    "tools/ops/tests/test_text.py": "# проверяет поведение m_alpha через командную строку\n\n\ndef test_a():\n    assert True\n",
    "tools/ops/tests/test_m_alpha_extra.py": "def test_a():\n    assert True\n",
    "tools/ops/tests/test_beta_only.py": "import m_beta\n\n\ndef test_a():\n    assert m_beta.f() == 2\n",
    "tools/ops/tests/test_longer_name.py": "# m_alpha_long — другое слово\n\n\ndef test_a():\n    assert True\n",
    "tools/ops/tests/test_run_word.py": "# слово run тут просто текст\n\n\ndef test_a():\n    assert True\n",
    "tools/ops/tests/test_run_imp.py": "import run\n\n\ndef test_a():\n    assert run.f() == 3\n",
    "tools/ops/tests/test_run_from.py": "from run import f\n\n\ndef test_a():\n    assert f() == 3\n",
    "tools/direktor/ad2/tests/test_deep.py": "import m_beta\n\n\ndef test_a():\n    assert True\n",
    "tests/unit/login.test.ts": "import { x } from \"@/lib/lk/login-code\";\n",
    "lib/lk/login-code.ts": "export const x = 1;\n",
    "docs/test_not_a_test.py": "import m_alpha\n",
    "tools/direktor/m_gamma.py": "def f():\n    return 5\n",
    "tools/direktor/m_delta.py": "def f():\n    return 6\n",
    "tools/ops/tests/test_sp ace.py": "import m_gamma\n\n\ndef test_a():\n    assert True\n",
    "tools/ops/tests/test_юникод.py": "import m_delta\n\n\ndef test_a():\n    assert True\n",
    "tools/ops/x-helper.sh": "echo 1\n",
    "tools/ops/tests/test_sh.py": "SH = 'tools/ops/x-helper.sh'\n\n\ndef test_a():\n    assert SH\n",
    "tools/direktor/ochered_rabochih.py": "def f():\n    return 7\n",
    "tools/direktor/bin/ochered-rabochih": "#!/bin/sh\necho 1\n",
    "tools/ops/tests/test_cli.py": "CMD = ['bin/ochered-rabochih', 'vzyat']\n\n\ndef test_a():\n    assert CMD\n",
    "tools/ops/tests/test_run_comma.py": "from pkg import a, run\n\n\ndef test_a():\n    assert True\n",
    "tools/ops/tests/test_run_dotted.py": "P = 'pkg.run.f'\n\n\ndef test_a():\n    assert P\n",
    "README.md": "m_alpha\n",
    "data/rules.json": "{}\n",
}


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    g(r, "init", "-q")
    put(r, BASE)
    put(r, {f"tools/ops/tests/test_w{i:02d}.py": "# word_mod упомянут в тексте\n\n\ndef test_a():\n    assert True\n" for i in range(32)})
    put(r, {"tools/ops/tests/test_w_imp.py": "import word_mod\n\n\ndef test_a():\n    assert True\n"})
    BASES[r] = commit(r, "base")
    return r


def res(repo, edits=None, delete=()):
    put(repo, edits or {})
    for d in delete:
        (repo / d).unlink()
    sha = commit(repo, "change")
    return Z.run(str(repo), BASES[repo], sha)


def pyt(r):
    return set(r["pytest"])


def test_izmenenie_modulya_nahodit_vse_ego_testy_i_ne_chuzhie(repo):
    r = res(repo, {"tools/direktor/m_alpha.py": "def f():\n    return 11\n"})
    assert pyt(r) == {"tools/ops/tests/test_imp.py", "tools/ops/tests/test_from.py", "tools/ops/tests/test_text.py", "tools/ops/tests/test_m_alpha_extra.py"}
    assert "tools/ops/tests/test_longer_name.py" not in pyt(r)      # m_alpha_long — другое слово
    assert "tools/ops/tests/test_beta_only.py" not in pyt(r)
    assert "docs/test_not_a_test.py" not in pyt(r)                   # вне областей тестов


def test_izmenenie_testa_beryot_sam_test_i_tolko_ego(repo):
    r = res(repo, {"tools/ops/tests/test_beta_only.py": "import m_beta\n\n\ndef test_a():\n    assert True\n"})
    assert pyt(r) == {"tools/ops/tests/test_beta_only.py"}


def test_vlozhennaya_papka_testov_direktora(repo):
    r = res(repo, {"tools/direktor/m_beta.py": "def f():\n    return 22\n"})
    assert pyt(r) == {"tools/ops/tests/test_beta_only.py", "tools/direktor/ad2/tests/test_deep.py"}


def test_neizvestnyj_fajl_pusto_s_pometkoj(repo):
    r = res(repo, {"README.md": "другое\n", "data/rules.json": "{\"a\": 1}\n"})
    assert r["pytest"] == [] and r["vitest"] == []
    assert r["cmd_pytest"] == "" and r["cmd_vitest"] == ""
    assert all(row["tests"] == [] and row["note"] for row in r["by_file"])
    assert "Список пуст" in Z.render(r)


def test_conftest_beryot_vse_testy_papki(repo):
    r = res(repo, {"tools/direktor/ad2/tests/conftest.py": "import pytest\n"})
    assert pyt(r) == {"tools/direktor/ad2/tests/test_deep.py"}


def test_korotkoe_imya_ishchet_tolko_po_import(repo):
    r = res(repo, {"tools/direktor/run.py": "def f():\n    return 33\n"})
    assert pyt(r) == {"tools/ops/tests/test_run_imp.py", "tools/ops/tests/test_run_from.py", "tools/ops/tests/test_run_comma.py", "tools/ops/tests/test_run_dotted.py"}            # слово run в тексте другого теста — не связь
    assert any("короче" in row["note"] for row in r["by_file"])


def test_obshchee_imya_ne_razduvaet_spisok(repo):
    r = res(repo, {"tools/direktor/word_mod.py": "def f():\n    return 44\n"})
    assert pyt(r) == {"tools/ops/tests/test_w_imp.py"}
    assert any("общее" in row["note"] for row in r["by_file"])


def test_udalyonnyj_test_vypadaet_udalyonnyj_modul_vse_eshyo_nahodit_testy(repo):
    r = res(repo, delete=["tools/ops/tests/test_beta_only.py"])
    assert pyt(r) == set()
    r2 = res(repo, delete=["tools/direktor/m_beta.py"])
    assert "tools/direktor/ad2/tests/test_deep.py" in pyt(r2)
    assert {row["file"]: row["status"] for row in r2["by_file"]}["tools/direktor/m_beta.py"] == "D"


def test_ts_modul_idet_v_vitest_a_ne_v_pytest(repo):
    r = res(repo, {"lib/lk/login-code.ts": "export const x = 2;\n"})
    assert r["pytest"] == [] and r["vitest"] == ["tests/unit/login.test.ts"]
    assert "vitest run tests/unit/login.test.ts" in r["cmd_vitest"] and r["cmd_pytest"] == ""


def test_odna_komanda_na_azure_so_vsemi_faylami(repo):
    r = res(repo, {"tools/direktor/m_alpha.py": "def f():\n    return 55\n", "tools/direktor/m_beta.py": "def f():\n    return 56\n"})
    cmd = r["cmd_pytest"]
    assert cmd.startswith("bash ~/remlab-logs/na-azure pytest -q") and cmd.count("na-azure") == 1
    assert {p for p in cmd.split() if p.endswith(".py")} == pyt(r)


def test_cli_files_json_i_plohaya_revizia(repo, capsys):
    put(repo, {"tools/direktor/m_alpha.py": "def f():\n    return 66\n"})
    sha = commit(repo, "c")
    assert Z.main(["--repo", str(repo), "--base", BASES[repo], "--sha", sha, "--files"]) == 0
    assert set(capsys.readouterr().out.split()) >= {"tools/ops/tests/test_imp.py", "tools/ops/tests/test_from.py"}
    assert Z.main(["--repo", str(repo), "--base", BASES[repo], "--sha", sha, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["changed"] == 1
    assert Z.main(["--repo", str(repo), "--base", "net-takoj-revizii", "--sha", sha]) == 2
    assert "zatronutye_testy" in capsys.readouterr().err


def test_rabochee_derevo_ne_menyaetsya(repo):
    put(repo, {"tools/direktor/m_alpha.py": "def f():\n    return 77\n"})
    sha = commit(repo, "c")
    put(repo, {"tools/ops/tests/test_untracked.py": "import m_alpha\n"})
    before = sorted(str(p.relative_to(repo)) for p in repo.rglob("*") if ".git" not in p.parts)
    assert Z.main(["--repo", str(repo), "--base", BASES[repo], "--sha", sha]) == 0
    assert sorted(str(p.relative_to(repo)) for p in repo.rglob("*") if ".git" not in p.parts) == before
    assert g(repo, "status", "--porcelain") == "?? tools/ops/tests/test_untracked.py"


def test_sh_i_fajl_bez_rasshireniya_nahodyat_testy_po_imeni(repo):
    r = res(repo, {"tools/ops/x-helper.sh": "echo 2\n"})
    assert pyt(r) == {"tools/ops/tests/test_sh.py"}


def test_cli_bez_rasshireniya_nahodit_test_po_imeni(repo):
    r = res(repo, {"tools/direktor/bin/ochered-rabochih": "#!/bin/sh\necho 2\n"})
    assert pyt(r) == {"tools/ops/tests/test_cli.py"}


def test_modul_s_podcherkivaniem_nahodit_test_s_defisom(repo):
    r = res(repo, {"tools/direktor/ochered_rabochih.py": "def f():\n    return 77\n"})
    assert pyt(r) == {"tools/ops/tests/test_cli.py"}


def test_imena_s_probelom_i_yunikodom_ne_teryayutsya_i_kvotiruyutsya(repo):
    import shlex
    r = res(repo, {"tools/direktor/m_gamma.py": "def f():\n    return 55\n", "tools/direktor/m_delta.py": "def f():\n    return 66\n"})
    assert pyt(r) == {"tools/ops/tests/test_sp ace.py", "tools/ops/tests/test_юникод.py"}
    assert {"tools/ops/tests/test_sp ace.py", "tools/ops/tests/test_юникод.py"} <= set(shlex.split(r["cmd_pytest"]))


def test_files_tolko_pytest_a_vitest_otdelnym_klyuchom(repo, capsys):
    put(repo, {"tools/direktor/m_alpha.py": "def f():\n    return 88\n", "lib/lk/login-code.ts": "export const x = 3;\n"})
    sha = commit(repo, "c")
    assert Z.main(["--repo", str(repo), "--base", BASES[repo], "--sha", sha, "--files"]) == 0
    out = capsys.readouterr().out.split("\n")
    assert "tests/unit/login.test.ts" not in out and "tools/ops/tests/test_imp.py" in out
    assert Z.main(["--repo", str(repo), "--base", BASES[repo], "--sha", sha, "--files-vitest"]) == 0
    assert capsys.readouterr().out.strip() == "tests/unit/login.test.ts"


def test_obshchee_imya_fajla_ne_beryotsya(repo):
    put(repo, {f"tools/ops/tests/test_r{i:02d}.py": "T = 'common-notes.md'\n\n\ndef test_a():\n    assert T\n" for i in range(32)})
    commit(repo, "readers")
    BASES[repo] = g(repo, "rev-parse", "HEAD")
    r = res(repo, {"common-notes.md": "x\n"})
    assert r["pytest"] == [] and "общее" in r["by_file"][0]["note"]
