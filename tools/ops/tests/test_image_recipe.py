"""Машинный рецепт образа Salad (T-20261212-14): все пункты ответа советника 299 на месте, числа — из рецепта."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RECIPE = ROOT / 'tools/scout/rules/salad-image-recipe.json'


def recipe():
    return json.loads(RECIPE.read_text(encoding='utf-8'))


def test_all_points_present_and_complete():
    r = recipe()
    ids = [p['id'] for p in r['punkty']]
    assert ids == [f'Р{i}' for i in range(1, 12)] + [f'4.{i}' for i in range(1, 9)]
    for p in r['punkty']:
        assert p['tekst'].strip(), p['id']
        assert isinstance(p['proverka'], list), p['id']


def test_limits_and_owner_fields():
    r = recipe()
    assert r['predely'] == {'max_layer_gib': 5.2, 'max_compressed_gib': 33, 'max_file_gib': 10}       # otvet-308 §0 (владелец TG 3944) и §1
    assert r['_sovetnik'].startswith('otvet-')
    assert '_seal' in r
