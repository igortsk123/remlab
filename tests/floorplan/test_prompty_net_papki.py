"""Z118 (владелец TG 4596–4598; директор 25.12): нет закрытой папки с промптами /try (и в репо их нет) — читатели останавливают задание ПОНЯТНОЙ ошибкой,
а не подставляют пустой промпт и не падают голым FileNotFoundError. Моделей не зовём, сети нет: временные папки pytest, настоящих промптов не читаем."""
import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FP = REPO / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))
sys.path.insert(0, str(FP / 'etazhi'))


def _golyj_repo(tmp_path, monkeypatch, *, private_dir=True):
    """Подставной репо: tools/floorplan/{prompty_aktivnye.py, private_dir.py} и ни одного промпта; закрытой папки нет."""
    fp = tmp_path / 'repo' / 'tools' / 'floorplan'
    fp.mkdir(parents=True)
    shutil.copy(FP / 'prompty_aktivnye.py', fp / 'prompty_aktivnye.py')
    if private_dir:
        shutil.copy(FP / 'private_dir.py', fp / 'private_dir.py')
    monkeypatch.delenv('REMLAB_PRIVATE_DIR', raising=False)
    spec = importlib.util.spec_from_file_location('pa_golyj_%s' % tmp_path.name.replace('-', '_'), fp / 'prompty_aktivnye.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize('private_dir', [True, False])
def test_net_promptov_nigde_aktivnye_bajty_versii_dayut_ponyatnuyu_oshibku(tmp_path, monkeypatch, private_dir):
    pa = _golyj_repo(tmp_path, monkeypatch, private_dir=private_dir)
    for vyzov in (lambda: pa.aktivnye(), lambda: pa.bajty('opus'), lambda: pa.bajty('gemini', 'v3-3'), lambda: pa.versii('gemini')):
        with pytest.raises(pa.PromptyNeNajdeny) as e:
            vyzov()
        t = str(e.value)
        assert 'REMLAB_PRIVATE_DIR' in t and 'PRIVATE-PROMPTY.md' in t and 'Пустой промпт не подставляем' in t
        assert isinstance(e.value, FileNotFoundError)                  # прежние `except FileNotFoundError` работают


def test_zakrytaya_papka_est_no_bez_promptov_tozhe_oshibka(tmp_path, monkeypatch):
    """Закрытая папка подключена, а промптов в ней нет (не тот репо) — та же ошибка, не пустое."""
    pa = _golyj_repo(tmp_path, monkeypatch)
    (tmp_path / 'zakrytaya').mkdir()
    monkeypatch.setenv('REMLAB_PRIVATE_DIR', str(tmp_path / 'zakrytaya'))
    spec = importlib.util.spec_from_file_location('pa_zakr', tmp_path / 'repo' / 'tools' / 'floorplan' / 'prompty_aktivnye.py')
    pa2 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pa2)
    with pytest.raises(pa2.PromptyNeNajdeny, match='REMLAB_PRIVATE_DIR'):
        pa2.bajty('opus')
    assert pa is not pa2


def test_pustoj_fajl_prompta_ne_podstavlyaetsya(tmp_path, monkeypatch):
    pa = _golyj_repo(tmp_path, monkeypatch)
    kat = tmp_path / 'kat'
    (kat / 'opus').mkdir(parents=True)
    (kat / 'AKTIVNYE.json').write_text('{"opus": {"versiya": "v1", "sha256": "%s"}, "gemini": {"versiya": "v1", "sha256": "%s"}}' % ('0' * 64, '0' * 64), encoding='utf-8')
    (kat / 'opus' / 'v1.md').write_text('  \n', encoding='utf-8')
    with pytest.raises(ValueError, match='пуст'):
        pa.bajty('opus', katalog=kat)


def test_aktivnye_est_no_fajla_versii_net_ponyatnaya_oshibka(tmp_path, monkeypatch):
    """Список активных на месте, а файла самой версии нет (закрытая папка скопирована не целиком) — та же понятная ошибка, не голый FileNotFoundError."""
    pa = _golyj_repo(tmp_path, monkeypatch)
    kat = tmp_path / 'kat'
    (kat / 'opus').mkdir(parents=True)
    (kat / 'AKTIVNYE.json').write_text('{"opus": {"versiya": "v1", "sha256": "%s"}, "gemini": {"versiya": "v1", "sha256": "%s"}}' % ('0' * 64, '0' * 64), encoding='utf-8')
    monkeypatch.setattr(pa, 'KATALOG', kat)
    with pytest.raises(pa.PromptyNeNajdeny, match='opus/v1.md'):
        pa.bajty('opus')


def test_svoj_katalog_kandidata_chitaetsya_kak_est(tmp_path, monkeypatch):
    """prompt_swap передаёт каталог кандидата: там своя ошибка чтения, объяснение про закрытую папку — только для основного каталога."""
    pa = _golyj_repo(tmp_path, monkeypatch)
    with pytest.raises(FileNotFoundError) as e:
        pa.aktivnye(tmp_path / 'net-kandidata')
    assert not isinstance(e.value, pa.PromptyNeNajdeny)


def test_pravila_chitatelya_net_fajla_ponyatnaya_oshibka(tmp_path, monkeypatch):
    import reader_labels6_try as L6
    import prompty_aktivnye as PA
    monkeypatch.setattr(L6, 'PRAVILA_DIR', str(tmp_path / 'net-pravil'))
    with pytest.raises(PA.PromptyNeNajdeny, match='PRAVILA-labels7'):
        L6.pravila_rf('labels7')
