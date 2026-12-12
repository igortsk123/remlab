#!/usr/bin/env python3
"""ПЕЧАТЬ РЕЦЕПТА ОБРАЗА SALAD (T-20261212-14, владелец TG 5157: «дополнить или поправить рецепт может только советник»).

    python3 tools/ops/recipe_seal.py --otvet otvet-NNN

Ставит в `tools/scout/rules/salad-image-recipe.json` поле `_sovetnik` и печать `_seal` (алгоритм conveyor_seal). Отказ, если нет ответа
советника `~/remlab-logs/sovet-router/otvet-NNN-opus.md` или в нём не упомянут рецепт. Ручная правка без этой команды ломает печать —
красный `tools/ops/conveyor_check.py` (CI, prepush).
Честно: код не знает, КТО запускал. Гарантия — договорённость «запускает только советник» и приёмка директора «правка рецепта = ссылка на ответ».
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from conveyor_seal import dump_sealed  # noqa: E402

RECIPE = os.path.join(HERE, '..', 'scout', 'rules', 'salad-image-recipe.json')
OTVETY = '~/remlab-logs/sovet-router'


def otvet_problem(otvet: str) -> str:
    """'' — ответ советника годится; иначе причина отказа."""
    if not re.fullmatch(r'otvet-\d+', otvet or ''):
        return f'--otvet: нужно otvet-NNN, а не «{otvet}»'
    path = os.path.join(os.path.expanduser(OTVETY), f'{otvet}-opus.md')
    try:
        with open(path, encoding='utf-8') as fh:
            text = fh.read()
    except OSError:
        return f'нет ответа советника {path}'
    if 'рецепт' not in text.lower():
        return f'в {path} не упомянут рецепт'
    return ''


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--otvet', required=True)
    ap.add_argument('--recipe', default=RECIPE)
    a = ap.parse_args(argv)
    why = otvet_problem(a.otvet)
    if why:
        print('ОТКАЗ: ' + why)
        return 1
    with open(a.recipe, encoding='utf-8') as fh:
        recipe = json.load(fh)
    recipe['_sovetnik'] = a.otvet
    dump_sealed(recipe, a.recipe)
    print(f'печать поставлена: {os.path.normpath(a.recipe)} (по {a.otvet})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
