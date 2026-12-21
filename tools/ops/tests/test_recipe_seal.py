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
    otvet(tmp_path, 'otvet-7', 'Рецепт поправить так.\nРЕЦЕПТ: Р1; старые образы: пересобрать\n')
    p = copy(tmp_path)
    assert RS.main(['--otvet', 'otvet-7', '--recipe', str(p)]) == 0
    text = p.read_text(encoding='utf-8')
    assert SEAL.verify_text(text) is True
    assert json.loads(text)['_sovetnik'] == 'otvet-7'
    limit = json.loads(text)['predely']['max_compressed_gib']                     # число — из рецепта, не из теста (otvet-308: 28 → 33)
    hand = text.replace(f'"max_compressed_gib": {limit}', '"max_compressed_gib": 40')
    assert hand != text and SEAL.verify_text(hand) is False


def test_committed_recipe_is_sealed_and_registered():
    assert SEAL.verify_text(RECIPE.read_text(encoding='utf-8')) is True
    entry = [e for e in CC.load(str(ROOT))['tracked'] if e['path'] == 'tools/scout/rules/salad-image-recipe.json']
    assert entry and entry[0]['check'] == 'seal' and entry[0]['generator'] == 'tools/ops/recipe_seal.py'


def test_line_names_changed_items_and_old_images(tmp_path, monkeypatch):
    """Совет 302 P2: «упомянут рецепт» — слабый ключ; изменённые пункты названы советником, старые печати остаются годными только по его слову."""
    monkeypatch.setenv('HOME', str(tmp_path))
    p = copy(tmp_path)

    def seal(n, line):
        otvet(tmp_path, f'otvet-{n}', f'Рецепт.\n{line}\n')
        return RS.main(['--otvet', f'otvet-{n}', '--recipe', str(p)])

    def load():
        return json.loads(p.read_text(encoding='utf-8'))

    def edit(limit):
        d = load()
        d['predely']['max_compressed_gib'] = limit
        p.write_text(json.dumps(d, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')

    d = load()                                                                     # советник поправил Р1 (живой рецепт уже с отпечатками — без правки «пересобрать» нечего)
    d['punkty'][0]['tekst'] += ' (проба)'
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    assert seal(1, 'рецепт годится') == 1                                          # нет строки РЕЦЕПТ
    assert seal(1, 'РЕЦЕПТ: Р99; старые образы: годны') == 1                       # такого пункта нет
    assert seal(1, 'РЕЦЕПТ: Р1; старые образы: пересобрать') == 0
    first = load()['_seal']
    assert load()['_godnye'] == [] and 'predely' in load()['_otpechatki']
    edit(27)
    assert seal(2, 'РЕЦЕПТ: Р1; старые образы: годны') == 1                        # поправили пределы, а названо другое
    assert seal(2, 'РЕЦЕПТ: predely; старые образы: годны') == 0
    assert load()['_godnye'] == [first] and load()['_seal'] != first
    assert SEAL.verify_text(p.read_text(encoding='utf-8')) is True
    edit(26)
    assert seal(3, '**РЕЦЕПТ: predely | старые образы: пересобрать**') == 0
    assert load()['_godnye'] == []
    last = load()['_seal']
    assert seal(4, 'РЕЦЕПТ: Р1; старые образы: пересобрать') == 0                  # ничего не поправлено — прежняя печать годна
    assert load()['_godnye'] == [last]
