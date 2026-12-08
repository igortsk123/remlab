#!/usr/bin/env python3
"""prepush по правке файла данных запускает самопроверки тех, кто берёт его ЧЕРЕЗ модуль-читатель (T-20261208-35).
08.12 роли в rules/asset-strategies.json сменили без паспортов: `mesh_type_passports.py --selftest` сам файл не называет (берёт его через asset_strategy.py),
prepush его не выбрал, CI main был красным ~1 ч. Мини-репозиторий: читатель → проверка, что его импортирует (скрипт, pytest, .mjs); упоминание в комментарии
связью не считается. И настоящий ci.yml: найденные пары «данные → самопроверка».
Запуск: python tools/scout/tests/test_prepush_data_readers.py (pyyaml)."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_prepush_data_readers')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
import prepush_check as PC  # noqa: E402

bad = []


def check(cond, msg, got=None):
    print(('OK   ' if cond else 'FAIL ') + msg + ('' if cond else ': %r' % (got,)))
    if not cond:
        bad.append(msg)


DATA, COPY = 'tools/scout/rules/roles.json', 'tools/scout/salad/roles.json'
FILES = {
    '.github/workflows/ci.yml': """name: CI
on: push
jobs:
  gate:
    steps:
      - run: python tools/scout/passports.py --selftest
      - run: python tools/scout/passports2.py --selftest
      - run: python tools/scout/by_comment.py --selftest
      - run: python tools/scout/mentions_loader.py --selftest
      - run: node tools/ops/check.mjs --selftest
      - run: python -m pytest tools/scout/pt -q
""",
    DATA: '{}\n',
    COPY: '{}\n',                                                       # копия того же имени — имя файла в репо не единственное
    'tools/scout/loader.py': 'import json, os\nH = os.path.dirname(__file__)\nR = json.load(open(os.path.join(H, "rules", "roles.json")))\n',
    'tools/scout/passports.py': 'import loader as L\n',
    'tools/scout/notes.py': '"""Роли — rules/roles.json."""\n# см. rules/roles.json\n',     # только пояснения: не читатель
    'tools/scout/by_comment.py': 'import notes\n',
    'tools/scout/mentions_loader.py': '# так же, как loader.py\nprint(1)\n',              # загрузчик только назван в комментарии
    'tools/scout/pt/test_uses.py': 'import loader\n',
    'tools/scout/pt/test_other.py': 'print(1)\n',
    'tools/ops/lib.mjs': 'export const R = readFileSync(new URL("../scout/rules/roles.json", import.meta.url));\n',
    'tools/ops/check.mjs': 'import { R } from "./lib.mjs";\n',
    'tools/scout/rules/alone.json': '{}\n',
    'tools/scout/rules/profiles/hall.json': '{}\n',
    'tools/scout/folder_loader.py': 'import os\nP = os.path.join(os.path.dirname(__file__), "rules", "profiles")\n',   # имя файла собирают на ходу
    'tools/scout/passports2.py': 'import folder_loader\n',
}


def world():
    root = tempfile.mkdtemp(prefix='prepush-readers-')
    for p, body in FILES.items():
        os.makedirs(os.path.dirname(os.path.join(root, p)), exist_ok=True)
        with open(os.path.join(root, p), 'w', encoding='utf-8') as f:
            f.write(body)
    return root


def pick(root, changed):
    return PC.select(PC.ci_units(os.path.join(root, '.github/workflows/ci.yml'), root), changed, root)


root = world()
s = pick(root, [DATA])
cmds = [u['cmd'] for u in s]
check('python tools/scout/passports.py --selftest' in cmds, 'проверка берёт данные через модуль-читатель — выбрана', cmds)
check('node tools/ops/check.mjs --selftest' in cmds, 'то же для .mjs: читатель lib.mjs → check.mjs', cmds)
check('python -m pytest tools/scout/pt/test_uses.py -q' in cmds, 'pytest: выбран тест, что импортирует читателя, соседний — нет', cmds)
check('python tools/scout/by_comment.py --selftest' not in cmds, '(−) файл назван только в пояснениях модуля — он не читатель', cmds)
check('python tools/scout/mentions_loader.py --selftest' not in cmds, '(−) читатель назван только в комментарии проверки — не выбрана', cmds)
check(all(u['why'] == [DATA] for u in s), 'причина — сам файл данных (его содержимое видит память «зелёного»)', [u['why'] for u in s])
check(pick(root, ['tools/scout/rules/alone.json']) == [], '(−) файл, который никто не читает, ничего не тянет')
got = [u['cmd'] for u in pick(root, ['tools/scout/rules/profiles/hall.json'])]
check(got == ['python tools/scout/passports2.py --selftest'], 'подпапка правил читается папкой (имя файла собирают на ходу) — проверка читателя выбрана', got)

# настоящий ci.yml: пары «данные → самопроверка», которые прежняя карта пропускала
units = PC.ci_units(os.path.join(ROOT, '.github', 'workflows', 'ci.yml'), ROOT)
PASSPORTS = 'python tools/scout/mesh_type_passports.py --selftest'
PAIRS = {
    'tools/scout/rules/asset-strategies.json': (PASSPORTS, 'python tools/scout/category_map.py --selftest', 'python tools/scout/room_mesh_demand.py --selftest'),
    'tools/scout/salad/asset-strategies.json': (PASSPORTS,),
    'tools/scout/rules/mesh-type-passports.json': (PASSPORTS, 'python tools/scout/cutout_guards.py --selftest', 'python tools/scout/passport_shadow.py --selftest',
                                                   'python tools/scout/tests/test_mesh_type_passports.py'),
    'tools/scout/rules/profiles/hall.json': ('python tools/scout/room_profile.py --selftest',),
}
for data, want in PAIRS.items():
    got = [u['cmd'] for u in PC.select(units, [data], ROOT)]
    check(not [w for w in want if w not in got], 'настоящий ci.yml: правка %s запускает %d самопроверки читателей' % (data, len(want)), [w for w in want if w not in got])

print('ИТОГ: %s' % ('OK' if not bad else 'FAIL %d' % len(bad)))
sys.exit(1 if bad else 0)
