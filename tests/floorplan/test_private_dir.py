"""Z118 Э0: закрытая папка проекта (`private_dir`) — путь промптов /try берётся оттуда, если файл там есть, иначе из репо (запасной путь до удаления из репо).
Моделей не зовём, сети нет: временные папки pytest."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FP = REPO / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))

import private_dir as PD  # noqa: E402


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, FP / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(autouse=True)
def _bez_peremennoj(monkeypatch):
    monkeypatch.delenv(PD.ENV, raising=False)


def test_bez_zakrytoj_papki_chitaem_iz_repo(monkeypatch):
    monkeypatch.setattr(PD, 'REPO', REPO / 'net-takoj-papki')            # папки private/ рядом нет
    assert PD.private_root() is None
    assert PD.put('tools/floorplan/prompty') == REPO / 'net-takoj-papki' / 'tools/floorplan/prompty'
    assert PD.istochnik('tools/floorplan/prompty') == 'repo'


def test_peremennaya_vedet_v_zakrytuyu_papku(tmp_path, monkeypatch):
    (tmp_path / 'tools/floorplan/prompty').mkdir(parents=True)
    monkeypatch.setenv(PD.ENV, str(tmp_path))
    assert PD.put('tools/floorplan/prompty') == tmp_path / 'tools/floorplan/prompty'
    assert PD.istochnik('tools/floorplan/prompty') == 'private'
    # файла в закрытой папке нет — запасной путь из репо, по каждому файлу отдельно
    assert PD.put('tools/floorplan/labels_try/kvartira-vybor.json') == PD.REPO / 'tools/floorplan/labels_try/kvartira-vybor.json'
    assert PD.istochnik('tools/floorplan/labels_try/kvartira-vybor.json') == 'repo'


def test_peremennaya_na_nesushchestvuyushchuyu_papku_oshibka(tmp_path, monkeypatch):
    monkeypatch.setenv(PD.ENV, str(tmp_path / 'opechatka'))
    with pytest.raises(ValueError, match='такой папки нет'):
        PD.private_root()


def test_papka_private_ryadom_s_repo(tmp_path, monkeypatch):
    (tmp_path / 'private' / 'a').mkdir(parents=True)
    monkeypatch.setattr(PD, 'REPO', tmp_path)
    assert PD.private_root() == tmp_path / 'private'
    assert PD.put('a') == tmp_path / 'private' / 'a'


def test_katalog_promptov_beretsya_iz_zakrytoj_papki(tmp_path, monkeypatch):
    kat = tmp_path / 'tools/floorplan/prompty'
    (kat / 'opus').mkdir(parents=True)
    monkeypatch.setenv(PD.ENV, str(tmp_path))
    pa = _load('pa_private', 'prompty_aktivnye.py')
    assert pa.KATALOG_ISHODNYJ == kat and pa.KATALOG == kat


def test_katalog_promptov_bez_zakrytoj_papki_iz_repo():
    pa = _load('pa_repo', 'prompty_aktivnye.py')
    assert pa.KATALOG_ISHODNYJ == PD.put('tools/floorplan/prompty')       # нет закрытой папки (в этой копии) — это FP / 'prompty'
    assert (pa.KATALOG_ISHODNYJ / 'AKTIVNYE.json').is_file()


def test_pravila_podmena_papki_chitaetsya_kak_est(tmp_path):
    """Тест подменяет PRAVILA_DIR — читатель берёт файл оттуда, закрытая папка не вмешивается (поведение test_labels8b.py сохранено)."""
    import reader_labels6_try as L6
    assert Path(L6._pravila_put('PRAVILA-labels7.txt')) == Path(L6.PRAVILA_DIR) / 'PRAVILA-labels7.txt'
    old = L6.PRAVILA_DIR
    try:
        L6.PRAVILA_DIR = str(tmp_path)
        assert Path(L6._pravila_put('x.txt')) == tmp_path / 'x.txt'
    finally:
        L6.PRAVILA_DIR = old


def test_pravila_iz_zakrytoj_papki(tmp_path, monkeypatch):
    import reader_labels6_try as L6
    (tmp_path / 'tools/floorplan/labels_try').mkdir(parents=True)
    (tmp_path / 'tools/floorplan/labels_try/PRAVILA-labels7.txt').write_text('x', encoding='utf-8')
    monkeypatch.setenv(PD.ENV, str(tmp_path))
    assert Path(L6._pravila_put('PRAVILA-labels7.txt')) == tmp_path / 'tools/floorplan/labels_try/PRAVILA-labels7.txt'
    assert Path(L6._pravila_put('PRAVILA-labels8b.txt')) == Path(L6.PRAVILA_DIR) / 'PRAVILA-labels8b.txt'   # там нет — из репо


def _ignorirovan(rel):
    r = subprocess.run(['git', 'check-ignore', '-q', rel], cwd=str(PD.REPO), capture_output=True)
    assert r.returncode in (0, 1), 'git check-ignore: ' + r.stderr.decode('utf-8', 'replace')[:200]
    return r.returncode == 0


def test_zakrytaya_papka_v_gitignore():
    # приёмка 23.12: `private/` — папка по умолчанию; без правила один git add -A унёс бы закрытые тексты в публичный репо
    assert _ignorirovan('private/x')
    assert _ignorirovan('private/tools/floorplan/prompty/AKTIVNYE.json')


def test_gitignore_ne_zadevaet_zaglushki_i_chuzhie_private():
    assert not _ignorirovan('tests/fixtures/private-stub/tools/floorplan/prompty/AKTIVNYE.json')
    assert not _ignorirovan('tools/ops/private_ci.py')
    assert not _ignorirovan('tools/ops/private_ci_zagotovka/job-private.yml.sample')
