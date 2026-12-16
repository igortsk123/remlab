"""Билдер снимков «из репо по SHA» (tools/ops/make_snapshot_sha.py; канон по вердикту Fable 28.11, условия а/б/в).

Что проверяем (свой мир в tmp_path: «база 2234», «база 2105», внешний файл, явный список; код репо — настоящий, `git archive HEAD`; правки путей выключены ключом --bez-pravok):
  1. ДЕТЕРМИНИЗМ (условие в): два запуска с одного SHA в ту же папку → побайтно одинаковые SHA256SUMS (и MANIFEST, FLOORPLAN-SHA, KAK-ZAPUSKAT);
  2. −контроль детерминизма: изменилось содержимое файла списка (и список пересоздан) → SHA256SUMS другие (значит «одинаковые» в п.1 — не пустое сравнение);
  3. ЯВНЫЙ СПИСОК (условие а): черновики в базовых папках (plan_to_result.rab10.py, y2_b3_stend.py, make_snapshot.sha.py, *.bak-*) в снимок НЕ попадают; файл, убранный из списка, тоже не попадает;
  4. файл списка изменился с момента записи → ОТКАЗ (rc=1) и снимок не создан; нет файла → ОТКАЗ; непустая папка назначения → ОТКАЗ;
  5. MANIFEST (условие б): «из репо по SHA <полный sha>» и по строке на каждый файл не из репо — путь · источник · путь источника · sha256 ИСТОЧНИКА (до правки пути);
  6. настоящий список tools/ops/make_snapshot_sha_base.tsv: разбирается, у каждой строки 4 поля, sha256 из 64 hex, пути не повторяются, ни одного черновика и ни одного пути из репо (tools/…);
  7. корневые vetka_fit.py и ink_kraj.json — из репо побайтно, в списке базы их нет, правка пути vetka_fit меняет одну строку (T-20261201-snimok-vetka);
  8. то же для overlay_status.py и overlay_status_config.json; строка этого файла в списке базы — ОТКАЗ (T-20261204-47).
Запуск: `python -m pytest tools/ops/tests/test_make_snapshot_sha.py -q -p no:cacheprovider`. Нужны только git и стандартная библиотека (реальные базы 2234/2105 не нужны — в CI их нет)."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
REPO = OPS.parents[1]
BUILDER = OPS / "make_snapshot_sha.py"
REAL_LIST = OPS / "make_snapshot_sha_base.tsv"
DRAFTS = ["plan_to_result.rab10.py", "plan_to_result.rab10b.py", "y2_b3_stend.py", "y2_b3_stend_v2.py", "make_snapshot.sha.py", "make_snapshot.rab8.py", "tool_a.py.bak-1128"]

sys.path.insert(0, str(OPS))

if shutil.which("git") is None:
    pytest.skip("нет git", allow_module_level=True)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def head_sha():
    return subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()


class World:
    """база 2234 (3 файла + KAK-ZAPUSKAT + черновики), база 2105 (run_sb100.py), внешний файл, список"""

    def __init__(self, root):
        self.root = root
        self.b34, self.b05, self.ext = root / "base2234", root / "base2105", root / "ext"
        for d in (self.b34, self.b34 / "sub", self.b05, self.ext):
            d.mkdir(parents=True, exist_ok=True)
        (self.b34 / "tool_a.py").write_text("DATA = '%s/data'\nprint('a')\n" % self.b34, encoding="utf-8")
        (self.b34 / "conf.json").write_text('{"k": 1}\n', encoding="utf-8")
        (self.b34 / "sub" / "inner.py").write_text("X = 1\n", encoding="utf-8")
        (self.b34 / "KAK-ZAPUSKAT.md").write_text("Запуск из %s\n" % self.b34, encoding="utf-8")
        for n in DRAFTS:
            (self.b34 / n).write_text("# черновик %s\n" % n, encoding="utf-8")
        (self.b05 / "run_sb100.py").write_text("S = '%s'\n" % self.b05, encoding="utf-8")
        (self.ext / "nc_ext.py").write_text("E = 2\n", encoding="utf-8")
        self.rows = [
            ("tool_a.py", "2234", "tool_a.py", self.b34 / "tool_a.py"),
            ("conf.json", "2234", "conf.json", self.b34 / "conf.json"),
            ("sub/inner.py", "2234", "sub/inner.py", self.b34 / "sub" / "inner.py"),
            ("KAK-ZAPUSKAT.md", "2234-sluzh", "KAK-ZAPUSKAT.md", self.b34 / "KAK-ZAPUSKAT.md"),
            ("run_sb100.py", "2105", "run_sb100.py", self.b05 / "run_sb100.py"),
            ("nc-models/nc_ext.py", "vneshniy", str(self.ext / "nc_ext.py"), self.ext / "nc_ext.py"),
        ]
        self.tsv = root / "base.tsv"
        self.write_list()

    def write_list(self, skip=()):
        lines = ["# тестовый список"]
        for dst, tag, src, p in self.rows:
            if dst not in skip:
                lines.append("\t".join((dst, tag, src, sha(p.read_bytes()))))
        self.tsv.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def build(self, dest, klyuch=("--ne-dlya-vklyucheniya",)):
        return subprocess.run([sys.executable, "-I", str(BUILDER), head_sha(), str(dest), "--repo", str(REPO), "--base-2234", str(self.b34), "--base-2105", str(self.b05),
                               "--list", str(self.tsv), "--bez-pravok", *klyuch], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=900)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return World(tmp_path_factory.mktemp("snapsha"))


@pytest.fixture(scope="module")
def two_runs(world):
    """два запуска с одного SHA в одну и ту же папку (первый результат уносится в сторону); → (dest, первый комплект байтов, второй)"""
    dest = world.root / "out" / "snap"
    dest.parent.mkdir()
    keep = ("SHA256SUMS", "MANIFEST.md", "FLOORPLAN-SHA.txt", "KAK-ZAPUSKAT.md")
    r1 = world.build(dest)
    assert r1.returncode == 0, r1.stdout + r1.stderr
    first = {n: (dest / n).read_bytes() for n in keep}
    first_files = sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file())
    shutil.move(str(dest), str(world.root / "out" / "run1"))
    r2 = world.build(dest)
    assert r2.returncode == 0, r2.stdout + r2.stderr
    second = {n: (dest / n).read_bytes() for n in keep}
    return dest, first, second, first_files


def test_two_runs_same_sha256sums(two_runs):
    dest, first, second, first_files = two_runs
    assert len(first["SHA256SUMS"].splitlines()) > 1000          # настоящий код репо (tools/scout, tools/floorplan) — не пустой снимок
    assert first["SHA256SUMS"] == second["SHA256SUMS"]
    assert first["MANIFEST.md"] == second["MANIFEST.md"]
    assert first["FLOORPLAN-SHA.txt"] == second["FLOORPLAN-SHA.txt"] and first["KAK-ZAPUSKAT.md"] == second["KAK-ZAPUSKAT.md"]
    assert sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file()) == first_files


def test_sha256sums_match_files(two_runs):
    dest = two_runs[0]
    for ln in (dest / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        h, _, name = ln.partition("  ")
        assert sha((dest / name).read_bytes()) == h, name


def test_control_changed_content_changes_sums(world, two_runs):
    """−контроль п.1: другое содержимое файла списка → другие SHA256SUMS"""
    old = two_runs[1]["SHA256SUMS"]
    (world.b34 / "conf.json").write_text('{"k": 2}\n', encoding="utf-8")
    world.write_list()
    d = world.root / "out2" / "snap"
    d.parent.mkdir()
    r = world.build(d)
    assert r.returncode == 0, r.stdout
    assert (d / "SHA256SUMS").read_bytes() != old
    (world.b34 / "conf.json").write_text('{"k": 1}\n', encoding="utf-8")        # вернуть как было
    world.write_list()


def test_drafts_not_in_snapshot(two_runs):
    dest = two_runs[0]
    present = {str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file()}
    sums = (dest / "SHA256SUMS").read_text(encoding="utf-8")
    snimok = (dest / "SNIMOK.md").read_text(encoding="utf-8")
    for n in DRAFTS:
        assert n not in present and n not in sums and n not in snimok, n
    assert {"tool_a.py", "conf.json", "sub/inner.py", "run_sb100.py", "nc-models/nc_ext.py"} <= present      # файлы списка — взяты
    assert "KAK-ZAPUSKAT.md" in present                                                                   # служебный — пишется заново


def test_file_removed_from_list_not_taken(world):
    world.write_list(skip=("sub/inner.py",))
    d = world.root / "out3" / "snap"
    d.parent.mkdir()
    r = world.build(d)
    assert r.returncode == 0, r.stdout
    assert not (d / "sub" / "inner.py").exists() and (world.b34 / "sub" / "inner.py").exists()        # файл лежит в базе, но в списке его нет
    world.write_list()


def test_changed_source_refused(world):
    p = world.b34 / "tool_a.py"
    old = p.read_text(encoding="utf-8")
    p.write_text(old + "# правка после записи списка\n", encoding="utf-8")
    d = world.root / "out4" / "snap"
    d.parent.mkdir()
    r = world.build(d)
    p.write_text(old, encoding="utf-8")
    assert r.returncode == 1 and "изменился" in r.stdout and "tool_a.py" in r.stdout, r.stdout
    assert not d.exists()


def test_missing_source_refused(world):
    p = world.ext / "nc_ext.py"
    data = p.read_bytes()
    p.rename(world.ext / "nc_ext.py.moved")
    d = world.root / "out5" / "snap"
    d.parent.mkdir()
    r = world.build(d)
    (world.ext / "nc_ext.py.moved").rename(p)
    assert p.read_bytes() == data
    assert r.returncode == 1 and "нет файла списка" in r.stdout, r.stdout
    assert not d.exists()


def test_nonempty_dest_refused(world):
    d = world.root / "out6" / "snap"
    d.mkdir(parents=True)
    (d / "x.txt").write_text("занято", encoding="utf-8")
    r = world.build(d)
    assert r.returncode == 1 and "не пуста" in r.stdout, r.stdout
    assert (d / "x.txt").read_text(encoding="utf-8") == "занято"


def test_manifest_lists_every_non_repo_file(world, two_runs):
    dest = two_runs[0]
    man = (dest / "MANIFEST.md").read_text(encoding="utf-8")
    full = head_sha()
    assert "из репо по SHA %s" % full in man
    assert "## Файлы НЕ из репо (5)" in man
    assert "(sha256 %s)" % sha(world.tsv.read_bytes()) in man                      # какой именно список взят
    for dst, tag, src, p in world.rows:
        if tag == "2234-sluzh":
            continue
        line = "- %s · %s · %s · %s" % (dst, tag, p, sha(p.read_bytes()))
        assert line in man, line
    assert "БЕЗ ПРАВОК ПУТЕЙ" in man                                              # пробный режим помечен
    assert "из репо по SHA %s" % full in (dest / "SNIMOK.md").read_text(encoding="utf-8")
    # путь к снимку в копии заменён, а в MANIFEST — sha256 источника (до замены): они различаются
    assert sha((dest / "tool_a.py").read_bytes()) != sha((world.b34 / "tool_a.py").read_bytes())
    assert str(dest) in (dest / "tool_a.py").read_text(encoding="utf-8") and str(world.b34) not in (dest / "tool_a.py").read_text(encoding="utf-8")


def test_real_list_is_explicit_and_clean():
    import make_snapshot_sha as B

    rows = B.load_list(str(REAL_LIST))
    assert len(rows) >= 100
    paths = [r[0] for r in rows]
    assert len(set(paths)) == len(paths)
    assert sum(1 for r in rows if r[1] == "2234-sluzh") == 1 and sum(1 for r in rows if r[1] == "2105") == 1
    draft = re.compile(r"(^|/)(plan_to_result\.rab|y2_b3_stend|make_snapshot\.(sha|rab\d|frozen)|patch_|scratch_)|\.bak")
    for p in paths:
        assert not draft.search(p), p
        assert not p.startswith(("tools/", "floorplan/")), p                         # то, что идёт из репо, в списке не повторяется
    for r in rows:
        assert re.fullmatch(r"[0-9a-f]{64}", r[3]), r


def test_neutral_names_comes_from_repo(two_runs):
    """28.11 (чистка балкона): neutral_names.py — из репо на SHA (как storozh.py), побайтно; в списке «не из репо» его больше нет"""
    dest = two_runs[0]
    blob = subprocess.run(["git", "-C", str(REPO), "show", "%s:tools/floorplan/etazhi/neutral_names.py" % head_sha()], capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    assert (dest / "neutral_names.py").read_bytes() == blob
    assert "\nneutral_names.py\t" not in REAL_LIST.read_text(encoding="utf-8")
    sums = (dest / "SHA256SUMS").read_text(encoding="utf-8")
    assert "%s  neutral_names.py" % sha(blob) in sums


def test_kruzhki_comes_from_repo(two_runs):
    """30.11 (storozh ink_fon): сторож импортирует kruzhki (порог фона листа) из корня снимка — kruzhki.py из репо на SHA, побайтно"""
    dest = two_runs[0]
    blob = subprocess.run(["git", "-C", str(REPO), "show", "%s:tools/floorplan/etazhi/kruzhki.py" % head_sha()], capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    assert (dest / "kruzhki.py").read_bytes() == blob
    assert "%s  kruzhki.py" % sha(blob) in (dest / "SHA256SUMS").read_text(encoding="utf-8")


VF_REPO = "tools/floorplan/etazhi/steny/work/"


def test_vetka_fit_and_ink_kraj_from_repo(two_runs):
    """01.12 (T-20261201-snimok-vetka): привязку (overlay_status → корневой vetka_fit.py) снимок берёт из репо на SHA, рядом — её ink_kraj.json
    (vetka_fit читает его из своей папки); без правок путей — побайтно как в репо. Раньше корневой vetka_fit шёл из 2234 и /try не видел ink-kraj."""
    dest = two_runs[0]
    sums = (dest / "SHA256SUMS").read_text(encoding="utf-8")
    for name in ("vetka_fit.py", "ink_kraj.json"):
        blob = subprocess.run(["git", "-C", str(REPO), "show", "%s:%s%s" % (head_sha(), VF_REPO, name)], capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
        assert (dest / name).read_bytes() == blob, name
        assert "%s  %s\n" % (sha(blob), name) in sums, name
    assert "INK_KRAJ" in (dest / "vetka_fit.py").read_text(encoding="utf-8")          # тот, что знает тёмное поле у края (ink-kraj), а не копия 2234


def test_vetka_fit_not_in_base_list():
    """корневой vetka_fit.py больше не из базы 2234 (иначе — ОТКАЗ «файлы списка совпадают с приходящими из репо»); vetka_fit_new.py — другой файл, остаётся"""
    import make_snapshot_sha as B

    paths = [r[0] for r in B.load_list(str(REAL_LIST))]
    assert "vetka_fit.py" not in paths and "ink_kraj.json" not in paths
    assert ("tools/floorplan/etazhi/steny/work/vetka_fit.py", "vetka_fit.py") in B.REPO_MAP
    assert ("tools/floorplan/etazhi/steny/work/ink_kraj.json", "ink_kraj.json") in B.REPO_MAP


def test_vetka_fit_pravka_only_path_line():
    """правка пути (make_snapshot_sha_pravki, vetka_fit.py) на файле репо срабатывает ровно один раз и меняет одну строку — INK_LAYERS_DIR"""
    import make_snapshot_sha_pravki as PR

    src = (REPO / VF_REPO / "vetka_fit.py").read_text(encoding="utf-8")
    out = PR.apply("vetka_fit.py", src, "/snap/X")
    a, b = src.splitlines(), out.splitlines()
    assert len(a) == len(b)
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    assert len(diff) == 1 and diff[0][1].startswith("INK_LAYERS_DIR =") and "'/snap/X/tools/floorplan'" in diff[0][1], diff


OV_FILES = ("overlay_status.py", "overlay_status_config.json")


def test_overlay_status_from_repo(two_runs):
    """04.12 (T-20261204-47, совет 211 § 4 B): статус наложения и его пороги снимок берёт из репо на SHA, побайтно; в «базе 2234» теста этих файлов нет вовсе.
    Раньше шли из 2234 — правки привязки места в репо до /try не доходили."""
    dest = two_runs[0]
    sums = (dest / "SHA256SUMS").read_text(encoding="utf-8")
    snimok = (dest / "SNIMOK.md").read_text(encoding="utf-8")
    for name in OV_FILES:
        blob = subprocess.run(["git", "-C", str(REPO), "show", "%s:%s%s" % (head_sha(), VF_REPO, name)], capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
        assert (dest / name).read_bytes() == blob, name
        assert "%s  %s\n" % (sha(blob), name) in sums, name
        assert "%s  %s  |  репо %s:%s%s\n" % (sha(blob), name, head_sha(), VF_REPO, name) in snimok, name


def test_overlay_status_one_source(world):
    """один источник: в настоящем списке базы этих файлов нет, а список, где такая строка есть, — ОТКАЗ (копия базы не подменит репо молча)"""
    import make_snapshot_sha as B

    paths = [r[0] for r in B.load_list(str(REAL_LIST))]
    for name in OV_FILES:
        assert name not in paths and (VF_REPO + name, name) in B.REPO_MAP, name
    old = world.b34 / "overlay_status.py"
    old.write_text("# старая копия базы\n", encoding="utf-8")
    world.rows.append(("overlay_status.py", "2234", "overlay_status.py", old))
    world.write_list()
    d = world.root / "out8" / "snap"
    d.parent.mkdir()
    r = world.build(d)
    world.rows.pop()
    world.write_list()
    old.unlink()
    assert r.returncode == 1 and "совпадают с приходящими из репо: overlay_status.py" in r.stdout, r.stdout + r.stderr
    assert not d.exists()


def test_overlay_status_pravka_only_path_line():
    """правка пути overlay_status.py на файле РЕПО срабатывает один раз и меняет одну строку — запасной путь на живой репозиторий; путей наружу в файлах не остаётся
    (к файлам из репо замена папки 2234 → снимок не применяется, поэтому папки 2234 в них быть не должно)"""
    import make_snapshot_sha_pravki as PR

    src = (REPO / VF_REPO / "overlay_status.py").read_text(encoding="utf-8")
    out = PR.apply("overlay_status.py", src, "/snap/X")
    a, b = src.splitlines(), out.splitlines()
    assert len(a) == len(b)
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    assert len(diff) == 1 and "/home/pakar/igor/remlab/tools/floorplan" in diff[0][0] and diff[0][1].startswith("        return near"), diff
    assert "/home/" not in out
    for name in OV_FILES:
        assert "versii/20261126-2234" not in (REPO / VF_REPO / name).read_text(encoding="utf-8"), name


# (путь в репо, путь в снимке) — промпт и раннер чтения /try
# файл промпта — активная версия каталога (T-20261208-12): путь берём из AKTIVNYE.json, конкретную версию не зашиваем
PROMPT_OPUS = "tools/floorplan/prompty/opus/%s.md" % json.loads((REPO / "tools/floorplan/prompty/AKTIVNYE.json").read_text(encoding="utf-8"))["opus"]["versiya"]
CHTENIE = [(PROMPT_OPUS, "planwalk-src/repo/docs/PROMPT.md"), ("tools/floorplan/etazhi/run_sb100.agent.py", "run_sb100.agent.py")]


def test_prompt_i_ranner_from_repo(two_runs):
    """04.12 (T-20261204-53, совет 192 шаг Б): промпт и раннер чтения /try снимок берёт из репо на SHA, побайтно (без правок путей); раньше — из старых внешних копий,
    и свежий снимок откатил бы живое чтение."""
    dest = two_runs[0]
    sums = (dest / "SHA256SUMS").read_text(encoding="utf-8")
    snimok = (dest / "SNIMOK.md").read_text(encoding="utf-8")
    for rp, d in CHTENIE:
        blob = subprocess.run(["git", "-C", str(REPO), "show", "%s:%s" % (head_sha(), rp)], capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
        assert (dest / d).read_bytes() == blob, d
        assert "%s  %s\n" % (sha(blob), d) in sums, d
        assert "%s  %s  |  репо %s:%s\n" % (sha(blob), d, head_sha(), rp) in snimok, d


def test_prompt_i_ranner_one_source(world, tmp_path):
    """один источник: нет ни в настоящем списке базы, ни среди внешних копий (иначе --zapisat-spisok вернул бы строки); строка в списке — ОТКАЗ"""
    import make_snapshot_sha as B
    import make_snapshot_sha_pravki as PR

    paths = [r[0] for r in B.load_list(str(REAL_LIST))]
    vneshnie = [d for _, d in PR.externals(str(tmp_path))]
    for rp, d in CHTENIE:
        assert (rp, d) in B.REPO_MAP, d
        assert d not in paths and d not in vneshnie, d
    old = world.ext / "run_sb100.agent.py"
    old.write_text("# старая внешняя копия раннера\n", encoding="utf-8")
    world.rows.append(("run_sb100.agent.py", "vneshniy", str(old), old))
    world.write_list()
    d = world.root / "out9" / "snap"
    d.parent.mkdir()
    r = world.build(d)
    world.rows.pop()
    world.write_list()
    old.unlink()
    assert r.returncode == 1 and "совпадают с приходящими из репо: run_sb100.agent.py" in r.stdout, r.stdout + r.stderr
    assert not d.exists()


def test_ranner_pravka_only_snapshot_folder():
    """раннер в репо — копия живого снимка: правка меняет только путь его папки (3 строки; задание чтения — не путём, а рядом с раннером) на папку нового снимка; обратная замена даёт файл репо байт в байт —
    значит свежий снимок против живого по раннеру без отличий (zhivoy_set сравнивает с точностью до своей папки)"""
    import make_snapshot_sha_pravki as PR

    src = (REPO / CHTENIE[1][0]).read_text(encoding="utf-8")
    out = PR.apply("run_sb100.agent.py", src, "/snap/X")
    a, b = src.splitlines(), out.splitlines()
    assert len(a) == len(b)
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    assert len(diff) == 3 and all(PR.RUNNER_IZ_SNIMKA in x and x.replace(PR.RUNNER_IZ_SNIMKA, "/snap/X") == y for x, y in diff), diff
    assert "versii-kandidat/" not in out and out.replace("/snap/X", PR.RUNNER_IZ_SNIMKA) == src
    assert "prochitat_prompt(a.prompt, __file__)" in out and "PROMPT.md'" in out            # промпт раннер читает из своего снимка (test_runner_prompt)
    with pytest.raises(PR.PravkaError):                                                   # путь ДРУГОЙ папки снимка остался — сборка откажет, а не соберёт полуправленый
        PR.apply("run_sb100.agent.py", src.replace(PR.RUNNER_IZ_SNIMKA, "/home/pakar/remlab-logs/etazhi-walls/voronka/versii/20261126-2234", 1), "/snap/X")
    with pytest.raises(PR.PravkaError):                                                   # путей нашей папки нет совсем — раннер не тот
        PR.apply("run_sb100.agent.py", src.replace(PR.RUNNER_IZ_SNIMKA, "/другое"), "/snap/X")


def test_ranner_pravka_ne_zavisit_ot_chisla_putej():
    """кандидат нового промпта собирается из SHA ЖИВОГО снимка, а раннер на нём старше репо (путей папки 4 — до T-20261213-etazhi-12, в репо 3): правка — правило «все вхождения», не число
    под коммит (иначе «встретилось 4 раз, ждали 3», 16.12). Любое число ≥ 1 — путь каждый раз заменён на папку нового снимка, обратная замена даёт исходный текст."""
    import make_snapshot_sha_pravki as PR

    p = PR.RUNNER_IZ_SNIMKA
    for n in (1, 3, 4, 7):
        src = "".join("P%d = '%s/x%d'\n" % (i, p, i) for i in range(n)) + "# versii/<время>, voronka/versii/<время>\n"
        out = PR.apply("run_sb100.agent.py", src, "/snap/X")
        assert p not in out and out.count("/snap/X") == n and out.replace("/snap/X", p) == src
    four = (REPO / CHTENIE[1][0]).read_text(encoding="utf-8") +"prompt0 = open('%s/planwalk-src/repo/docs/PROMPT.md', encoding='utf-8').read()\n" % p      # раннер до ddcf8a71b: четвёртый путь — зашитый промпт
    out = PR.apply("run_sb100.agent.py", four, "/snap/Y")
    assert "versii-kandidat/" not in out and out.count("/snap/Y") == 4


# сторож «план стянут в точку»: (путь в репо, путь в снимке)
PRIVYAZKA = [(VF_REPO + "privyazka.py", "privyazka.py"), ("tools/floorplan/etazhi/rules/podtyazhka.json", "podtyazhka.json")]


def test_privyazka_from_repo(two_runs):
    """04.12 (T-20261204-53 доп., T-52): overlay_status из корня снимка импортирует privyazka, та читает пороги — оба файла из репо на SHA, побайтно; и в собранном
    снимке (python -I, виден только он) сторож действительно находит свои пороги — без копии рядом он отказал бы FileNotFoundError."""
    import make_snapshot_sha as B

    dest = two_runs[0]
    sums = (dest / "SHA256SUMS").read_text(encoding="utf-8")
    snimok = (dest / "SNIMOK.md").read_text(encoding="utf-8")
    for rp, d in PRIVYAZKA:
        assert (rp, d) in B.REPO_MAP, d
        assert d not in [r[0] for r in B.load_list(str(REAL_LIST))], d
        blob = subprocess.run(["git", "-C", str(REPO), "show", "%s:%s" % (head_sha(), rp)], capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
        assert (dest / d).read_bytes() == blob, d
        assert "%s  %s\n" % (sha(blob), d) in sums, d
        assert "%s  %s  |  репо %s:%s\n" % (sha(blob), d, head_sha(), rp) in snimok, d
    code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); import privyazka as P; R = P.porogi(); "
            "print(P.__file__); print(R['privyazka_dolya_lista_min'], R['privyazka_ostatok_min_px'])")
    r = subprocess.run([sys.executable, "-I", "-c", code, str(dest)], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == str(dest / "privyazka.py"), r.stdout


# ── T-20261204-70: файл, переехавший в снимке, находит всё, что грузит по пути ──────────────────────────────

def _plan_iz_snimka(dest):
    return {str(p.relative_to(dest)): (p.read_bytes(),) for p in dest.rglob("*") if p.is_file()}


def _repo_set():
    out = subprocess.run(["git", "-C", str(REPO), "-c", "core.quotepath=off", "ls-tree", "-r", "--name-only", head_sha()], capture_output=True, text=True, check=True,
                         stdin=subprocess.DEVNULL).stdout
    return set(out.splitlines())


def test_path_refs_vidit_vse_formy():
    """как модули этажей строят путь от своего места; путь не от __file__ и папки — не в счёт"""
    import make_snapshot_sha as B

    src = (
        "import os, importlib.util\n"
        "from pathlib import Path\n"
        "HERE = os.path.dirname(os.path.abspath(__file__))\n"
        "P = Path(__file__).resolve().parent\n"
        "A = os.path.join(HERE, '..', '..', 'scout', 'rules', 'a.json')\n"
        "B = P / 'rules' / 'b.json'\n"
        "C = (os.path.join(HERE, 'c.json'), os.path.join(HERE, 'x', 'c.json'))\n"
        "def f():\n"
        "    sp = importlib.util.spec_from_file_location('d', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'd.py'))\n"
        "    sq = importlib.util.spec_from_file_location('e', P.parent / 'e.py')\n"
        "    open(os.path.dirname(__file__) + '/g.txt')\n"
        "    q = Path(__file__).parents[1] / 'h.json'\n"
        "    r = P.joinpath('i.json')\n"
        "    ne = (os.path.join('/etc', 'z.json'), os.path.join(HERE, 'papka'), Path(f.__file__) / 'y.json', os.path.join(HERE, imya, 'v.json'))\n")
    assert B.path_refs(src) == {"../../scout/rules/a.json", "rules/b.json", "c.json", "x/c.json", "d.py", "../e.py", "g.txt", "../h.json", "i.json"}


def test_zagruzki_po_puti_vidny_v_snimke(two_runs):
    """всё, что переехавшие модули грузят по пути и что есть в репо, лежит в собранном снимке; −контроль: убрать любой из трёх файлов задачи — потеря названа"""
    import make_snapshot_sha as B

    plan, repo, rmap = _plan_iz_snimka(two_runs[0]), _repo_set(), B.REPO_MAP + B.FLOORPLAN_MAP
    assert B.poteri_po_puti(rmap, plan, repo) == []
    for net, kto in (("okno_lodzhiya.py", "neutral_names.py"), ("rules/nomera.json", "kruzhki.py"), ("floorplan/apartment_cut_rules.json", "floorplan/apartment_cut.py"),
                     ("tools/scout/rules/okno-lodzhiya.json", "okno_lodzhiya.py")):
        poteri = B.poteri_po_puti(rmap, {k: v for k, v in plan.items() if k != net}, repo)
        assert len(poteri) == 1 and poteri[0].startswith(kto + " ") and net.split("/")[-1] in poteri[0], (net, poteri)


def test_bez_stroki_okno_sborka_otkazyvaet(world):
    """−контроль на живом пути: тот же сборщик без строки okno_lodzhiya.py — ОТКАЗ и снимка нет (до T-70 собирал, а задания /try падали FileNotFoundError)"""
    dest = world.root / "out-okno" / "snap"
    code = ("import sys; sys.path.insert(0, sys.argv.pop(1)); import make_snapshot_sha as B; "
            "B.REPO_MAP = [r for r in B.REPO_MAP if r[1] != 'okno_lodzhiya.py']; sys.exit(B.main())")
    r = subprocess.run([sys.executable, "-I", "-c", code, str(OPS), head_sha(), str(dest), "--repo", str(REPO), "--base-2234", str(world.b34), "--base-2105", str(world.b05),
                        "--list", str(world.tsv), "--bez-pravok", "--ne-dlya-vklyucheniya"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=900)
    assert r.returncode == 1 and "ОТКАЗ · загрузка по пути" in r.stdout and "okno_lodzhiya.py" in r.stdout, r.stdout + r.stderr
    assert not dest.exists()


# комната без своего окна, лоджия с окном, дверь из комнаты в лоджию (м)
_LODZHIYA = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); import neutral_names as N; "
             "w = lambda i, y: {'id': i, 'from': [0, y], 'to': [5, y]}; "
             "lv = {'rooms': [{'name': 'Комната', 'polygon': [[0, 1.5], [5, 1.5], [5, 5.5], [0, 5.5]]}, {'name': 'Лоджия', 'polygon': [[0, 0], [5, 0], [5, 1.5], [0, 1.5]]}], "
             "'walls': [w('a', 0), w('b', 1.5)], "
             "'openings': [{'type': 'window', 'wall': 'a', 'offset': 1.75, 'width': 1.5}, {'type': 'door', 'wall': 'b', 'offset': 0.6, 'width': 0.8}]}; "
             "f = N.room_facts({'units': 'm'}, lv); print(f['rooms'][0]['window'], N._okno().__file__, N._okno().RULES_PATH, sep='\\n')")


def _okno_v_snimke(snap):
    r = subprocess.run([sys.executable, "-I", "-c", _LODZHIYA, str(snap)], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
    assert r.returncode == 0, r.stderr
    window, modul, pravila = r.stdout.splitlines()
    assert modul == str(snap / "okno_lodzhiya.py") and pravila == str(snap / "tools/scout/rules/okno-lodzhiya.json"), (modul, pravila)
    return window


def test_okno_cherez_lodzhiyu_iz_snimka(two_runs, tmp_path):
    """neutral_names из КОРНЯ снимка (python -I) грузит правило и его выключатель из снимка; выключатель ВЫКЛ в снимке → правило не работает (до T-70 было ВКЛ всегда)"""
    dest = two_runs[0]
    assert _okno_v_snimke(dest) == "True"
    snap = tmp_path / "snap"
    for rel in ("neutral_names.py", "okno_lodzhiya.py", "tools/scout/rules/okno-lodzhiya.json"):
        (snap / rel).parent.mkdir(parents=True, exist_ok=True)
        (snap / rel).write_bytes((dest / rel).read_bytes())
    assert _okno_v_snimke(snap) == "True"
    sw = snap / "tools/scout/rules/okno-lodzhiya.json"
    text = sw.read_text(encoding="utf-8")
    assert '"enabled": true' in text
    sw.write_text(text.replace('"enabled": true', '"enabled": false'), encoding="utf-8")
    assert _okno_v_snimke(snap) == "False"


def test_bez_yavnogo_klyucha_ne_sobiraet(world):
    """совет 192: пока часть файлов берётся не из репо, снимок «для включения» не собирается — только с явным ключом"""
    d = world.root / "out7" / "snap"
    d.parent.mkdir()
    r = world.build(d, klyuch=())
    assert r.returncode == 1 and "для включения не годится, см. совет 192" in r.stdout, r.stdout + r.stderr
    assert not d.exists()


def test_snimok_md_istochnik_po_faktu(world, two_runs):
    """строка таблицы: sha256 файла в снимке | откуда взят на этой сборке (для файла не из репо — путь и sha256 источника, замены пути)"""
    dest = two_runs[0]
    rows = dict(re.findall(r"^[0-9a-f]{64}  (.+?)  \|  (.*)$", (dest / "SNIMOK.md").read_text(encoding="utf-8"), re.M))
    src = world.b34 / "tool_a.py"
    assert rows["tool_a.py"] == "2234 · файл %s · sha256 источника %s · путь папки заменён ×1" % (src, sha(src.read_bytes()))
    ext = world.ext / "nc_ext.py"
    assert rows["nc-models/nc_ext.py"].startswith("внешний: %s" % ext) and sha(ext.read_bytes()) in rows["nc-models/nc_ext.py"]
    assert rows["neutral_names.py"] == "репо %s:tools/floorplan/etazhi/neutral_names.py" % head_sha()
    assert rows["MANIFEST.md"] == "служебный: сгенерирован сборкой"
    for h, rel in re.findall(r"^([0-9a-f]{64})  (.+?)  \|", (dest / "SNIMOK.md").read_text(encoding="utf-8"), re.M):
        assert h == sha((dest / rel).read_bytes()), rel
