#!/usr/bin/env python3
"""ПЕЧАТЬ РЕЦЕПТА ОБРАЗА SALAD (T-20261212-14, владелец TG 5157: «дополнить или поправить рецепт может только советник»).

    python3 tools/ops/recipe_seal.py --otvet otvet-NNN

Ставит в `tools/scout/rules/salad-image-recipe.json` поле `_sovetnik` и печать `_seal` (алгоритм conveyor_seal). Отказ, если нет ответа
советника `~/remlab-logs/sovet-router/otvet-NNN-opus.md` или в нём нет строки (совет 302, P2)

    РЕЦЕПТ: Р1, 4.2, predely; старые образы: годны|пересобрать

Изменённые пункты обязаны быть в этой строке (сверка с `_otpechatki` прошлой печати). «годны» (или ничего не менялось) — прежняя печать
остаётся в `_godnye`: образы с такой меткой драйвер не считает старыми; «пересобрать» — список обнуляется. Ручная правка без этой команды ломает печать —
красный `tools/ops/conveyor_check.py` (CI, prepush).
Честно: код не знает, КТО запускал. Гарантия — договорённость «запускает только советник» и приёмка директора «правка рецепта = ссылка на ответ».
"""
import argparse
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from conveyor_seal import dump_sealed  # noqa: E402

RECIPE = os.path.join(HERE, '..', 'scout', 'rules', 'salad-image-recipe.json')
OTVETY = '~/remlab-logs/sovet-router'


STROKA = re.compile(r'^\W*РЕЦЕПТ:\s*(.+?)\s*[;|]\s*старые образы:\s*(годны|пересобрать)\b', re.I | re.M)


def otpechatki(recipe: dict) -> dict:
    """Отпечаток каждого пункта и пределов — по ним видно, что поправили с прошлой печати."""
    items = {p['id']: p for p in recipe.get('punkty', [])}
    items['predely'] = recipe.get('predely', {})
    return {k: hashlib.sha256(json.dumps(v, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16] for k, v in items.items()}


def stroka_otveta(text: str):
    """→ (множество названных пунктов, годны ли старые образы) или None. Берётся последняя такая строка ответа."""
    found = STROKA.findall(text)
    if not found:
        return None
    ids, old = found[-1]
    return {x.strip(' .`*') for x in ids.split(',') if x.strip(' .`*')}, old.lower() == 'годны'


def otvet_text(otvet: str) -> str:
    with open(os.path.join(os.path.expanduser(OTVETY), f'{otvet}-opus.md'), encoding='utf-8') as fh:
        return fh.read()


def otvet_problem(otvet: str) -> str:
    """'' — ответ советника годится; иначе причина отказа."""
    if not re.fullmatch(r'otvet-\d+', otvet or ''):
        return f'--otvet: нужно otvet-NNN, а не «{otvet}»'
    path = os.path.join(os.path.expanduser(OTVETY), f'{otvet}-opus.md')
    try:
        text = otvet_text(otvet)
    except OSError:
        return f'нет ответа советника {path}'
    if stroka_otveta(text) is None:
        return f'в {path} нет строки «РЕЦЕПТ: <пункты>; старые образы: годны|пересобрать»'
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
    named, old_ok = stroka_otveta(otvet_text(a.otvet))
    now, before = otpechatki(recipe), recipe.get('_otpechatki')
    unknown = named - set(now) - set(before or {})
    if unknown:
        print(f'ОТКАЗ: в строке РЕЦЕПТ пункты, которых в рецепте нет: {", ".join(sorted(unknown))}')
        return 1
    changed = {k for k in set(now) | set(before or {}) if (before or {}).get(k) != now.get(k)} if before else None
    if changed and changed - named:
        print(f'ОТКАЗ: поправлены пункты, не названные советником в строке РЕЦЕПТ: {", ".join(sorted(changed - named))}')
        return 1
    previous = recipe.get('_seal')
    keep = old_ok or changed == set()                                   # правила не менялись — старые образы не стали хуже
    godnye = [x for x in recipe.get('_godnye', []) if x != previous] + ([previous] if previous else []) if keep else []
    recipe['_sovetnik'], recipe['_otpechatki'], recipe['_godnye'] = a.otvet, now, godnye
    dump_sealed(recipe, a.recipe)
    print(f'печать поставлена: {os.path.normpath(a.recipe)} (по {a.otvet})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
