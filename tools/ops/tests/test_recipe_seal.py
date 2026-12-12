"""Печать рецепта образа Salad (T-20261212-14): без ответа советника печати нет; ручная правка рецепта — красная проверка конвейера."""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/ops'))
import conveyor_check as CC  # noqa: E402
import conveyor_seal as SEAL  # noqa: E402
import recipe_seal as RS  # noqa: E402

RECIPE = ROOT / 'tools/scout/rules/salad-image-recipe.json'


def otvet(home: Path, name: str, text: str):
    d = home / 'remlab-logs/sovet-router'
    d.mkdir(parents=True, exist_ok=True)
    (d / f'{name}-opus.md').write_text(text, encoding='utf-8')


def copy(tmp_path) -> Path:
    p = tmp_path / 'recipe-copy.json'
    shutil.copy(RECIPE, p)
    return p


def test_refuses_without_adviser_answer(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    p = copy(tmp_path)
    before = p.read_text(encoding='utf-8')
    assert RS.main(['--otvet', 'otvet-7', '--recipe', str(p)]) == 1          # файла нет
    otvet(tmp_path, 'otvet-7', 'про другое')
    assert RS.main(['--otvet', 'otvet-7', '--recipe', str(p)]) == 1          # рецепт не упомянут
    assert RS.main(['--otvet', '../otvet-7', '--recipe', str(p)]) == 1       # не имя ответа
    assert p.read_text(encoding='utf-8') == before


def test_seals_with_answer_and_hand_edit_breaks(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    otvet(tmp_path, 'otvet-7', 'Рецепт поправить так.')
    p = copy(tmp_path)
    assert RS.main(['--otvet', 'otvet-7', '--recipe', str(p)]) == 0
    text = p.read_text(encoding='utf-8')
    assert SEAL.verify_text(text) is True
    assert json.loads(text)['_sovetnik'] == 'otvet-7'
    assert SEAL.verify_text(text.replace('"max_compressed_gib": 28', '"max_compressed_gib": 40')) is False


def test_committed_recipe_is_sealed_and_registered():
    assert SEAL.verify_text(RECIPE.read_text(encoding='utf-8')) is True
    entry = [e for e in CC.load(str(ROOT))['tracked'] if e['path'] == 'tools/scout/rules/salad-image-recipe.json']
    assert entry and entry[0]['check'] == 'seal' and entry[0]['generator'] == 'tools/ops/recipe_seal.py'
