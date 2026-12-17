"""Переходник Этажей plan.v1 → result.json (plan_to_result.py): имя комнаты → вид. Общее правило (rab-10, 28.11; слово директора):
«Кухня-гостиная / кухня-столовая / кухня-гостиная-столовая» (и en kitchen-living, kitchen/diner) → ГОСТИНАЯ с кухонной зоной (флаг kitchen_zone), «С/у» и «с/у» → санузел;
простое «Кухня» остаётся kitchen. Раньше «кухн» проверялось первым: кухня-гостиная становилась kitchen, а гостиной назначалась САМАЯ БОЛЬШАЯ ЧУЖАЯ комната (→ no_space).
С 17.12 (владелец TG 7381/7391) код тип комнаты НЕ назначает: ни «самую большую» гостиной (запасное правило убрано), ни «кухня-столовая → кухня» при явной гостиной;
только имя нейросети → вид каталога. Нет гостиной в ответе — её нет (заметка «гостиной в ответе нейросети нет», флаг результата no_living_found).
Фикстуры test_plan_to_result_fixtures/ — ТОЛЬКО наборы подстройки (экзамена 99 и запаса 68 в репо нет и быть не должно): ответ чтения plan-clean.json как есть —
krasnodar-14607645 (сотня 2), omsk-7435165 (резерв 74), samara-10758859 и samara-10758856 (подбор 341); англ. имена и явная Гостиная/Зал — переименованием в тесте
(в наборах таких листов нет); synthetic-cloak-dressing-store — СИНТЕТИКА (meta.synthetic), т.к. cloak|dressing|store в наборах нет. Без внешних данных; нужны shapely и pillow.
  python tools/floorplan/etazhi/test_plan_to_result_kinds.py   (CI, job planner; PTR_FILE=<другой файл> — −контроль на старом: красный)"""
import copy
import json
import os
import sys

import importlib.util  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(REPO, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_plan_to_result_kinds')      # временное теста (run_script) — на диске, с уборкой (test_tmp_hygiene)
PTR_FILE = os.environ.get('PTR_FILE') or os.path.join(HERE, 'plan_to_result.py')       # PTR_FILE=<другой файл> — −контроль: тест на старом файле красный
_spec = importlib.util.spec_from_file_location('plan_to_result_under_test', PTR_FILE)
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)

FX = os.environ.get('PTR_FIXTURES') or os.path.join(HERE, 'test_plan_to_result_fixtures')
ok = 0


def check(cond, msg):
    global ok
    if not cond:
        print('FAIL:', msg)
        sys.exit(1)
    ok += 1


def panel_of(plan):
    k = P.UNIT.get(plan.get('units', 'cm'), 1.0)
    notes = []
    pan = P.convert_level(plan['levels'][0], k, 0, notes)
    return pan, notes


def by_kind(pan, kind):
    return [r for r in pan['rooms'] if r['kind'] == kind]


def mk(*rooms):
    out = []
    for i, (n, w, d) in enumerate(rooms):
        x = i * 1000
        out.append({'name': n, 'polygon': [[x, 0], [x + w, 0], [x + w, d], [x, d]]})
    return {'units': 'cm', 'levels': [{'id': 'L0', 'rooms': out, 'walls': [], 'openings': []}]}


def kinds_of(*rooms):
    pan, notes = panel_of(mk(*rooms))
    return {r['name']: r['kind'] for r in pan['rooms']}, notes


# 0. код не придумывает тип: запасного правила гостиной, кандидатов и «кухня-столовая → кухня» в коде больше нет
for nm in ('living_candidate', 'LIVING_CANDIDATE_NAME', 'LIVING_NEVER_NAME', 'is_diner_combo', 'LIVING_EXPLICIT'):
    check(not hasattr(P, nm), 'в коде нет %s' % nm)

# 1. имя нейросети → вид каталога (перевод слова, не решение кода): плюс и минус
for n in ('Кухня-гостиная', 'кухня-столовая', 'Кухня-гостиная-столовая', 'Кухня / гостиная', 'Гостиная-кухня', 'Кухня и гостиная',
          'Kitchen-living', 'Kitchen-living room', 'Kitchen/Diner', 'Столовая-кухня'):
    check(P.guess_use({'name': n}) == 'living', 'имя %r → living' % n)
for n in ('Кухня', 'Kitchen', 'Кухня 8,2', 'кухня'):
    check(P.guess_use({'name': n}) == 'kitchen', '−контроль: имя %r остаётся kitchen' % n)
for n in ('С/у', 'с/у', 'С/У 2', 'Санузел', 'Ванная'):
    check(P.guess_use({'name': n}) == 'bathroom', 'имя %r → bathroom' % n)
for n, u in (('Гостиная', 'living'), ('Зал', 'living'), ('Столовая', 'other'), ('Спальня', 'bedroom'), ('Коридор', 'hall'), ('Балкон', 'outdoor')):
    check(P.guess_use({'name': n}) == u, 'без изменений: %r → %s' % (n, u))
check(P.guess_use({'name': 'Кухня-гостиная', 'use': 'kitchen'}) == 'kitchen', 'явное use из плана главнее имени')
for n in ('Комната', 'Комната 2', 'Room', 'Studio', 'Помещение 1', '3', 'Зона отдыха'):
    check(P.guess_use({'name': n}) == 'other', 'нейтральное имя %r → other (код не угадывает)' % n)

# 2. «кухня-столовая» — по имени всегда гостиная с кухонной зоной, наличие явной гостиной ничего не меняет
kd, nt = kinds_of(('Гостиная', 500, 400), ('Кухня-столовая', 400, 300), ('Спальня', 400, 300))
check(kd == {'Гостиная': 'living', 'Кухня-столовая': 'living', 'Спальня': 'bedroom'} and nt == [], 'тип «Кухня-столовая» не зависит от соседней Гостиной: %s' % kd)
kd, nt = kinds_of(('Кухня', 400, 300), ('Гостиная-столовая', 500, 400))
check(kd == {'Кухня': 'kitchen', 'Гостиная-столовая': 'living'}, 'простая Кухня — кухня, имя с «гостин» — гостиная: %s' % kd)
pan, nt = panel_of(mk(('Кухня-гостиная', 500, 400)))
check('kitchen_zone' in by_kind(pan, 'living')[0]['flags'], 'флаг kitchen_zone у кухни-гостиной (по имени нейросети)')

# 3. гостиной нет в ответе — её нет: ни «самая большая», ни «безымянная», ни флагов назначения; заметка и флаг результата
for rooms in ((('Спальня', 600, 500), ('Холл', 300, 300)),
              (('Спальня', 700, 500), ('Комната', 300, 300), ('Кухня', 300, 300)),
              (('Комната', 500, 400), ('Комната', 300, 300), ('Балкон', 200, 200)),
              (('Спальня', 700, 500), ('Studio', 300, 300)),
              (('Спальня', 600, 500), ('Зона отдыха', 700, 500), ('Atrium', 700, 500))):
    pan, nt = panel_of(mk(*rooms))
    check(not by_kind(pan, 'living') and len(nt) == 1 and 'гостиной в ответе нейросети нет' in nt[0], 'гостиную код не назначает: %s %s' % ([(r['name'], r['kind']) for r in pan['rooms']], nt))
    check(all('living_assigned_largest' not in r['flags'] and 'stairs' not in r['flags'] for r in pan['rooms']), 'флагов назначения нет')

# 4. флаг результата no_living_found: запуск скрипта целиком (--plan/--sheet/--out)
import subprocess  # noqa: E402
import tempfile  # noqa: E402
from PIL import Image  # noqa: E402


def run_script(plan):
    with tempfile.TemporaryDirectory() as td:
        pp, sp, od = os.path.join(td, 'plan.json'), os.path.join(td, 'sheet.png'), os.path.join(td, 'out')
        json.dump(plan, open(pp, 'w', encoding='utf-8'), ensure_ascii=False)
        Image.new('RGB', (40, 30), 'white').save(sp)
        cp = subprocess.run([sys.executable, '-B', '-I', PTR_FILE, '--plan', pp, '--sheet', sp, '--out', od], capture_output=True, text=True)
        check(cp.returncode == 0, 'скрипт отработал: %s' % cp.stderr[-200:])
        return json.load(open(os.path.join(od, 'result.json'), encoding='utf-8'))


res = run_script(mk(('Спальня', 600, 500), ('Комната', 300, 300), ('Кухня', 300, 300)))
check('no_living_found' in res['flags'] and 'neural_plan_v1' in res['flags'] and not [r for r in res['panels'][0]['rooms'] if r['kind'] == 'living'], 'гостиной нет → флаг no_living_found: %s' % res['flags'])
res = run_script(mk(('Гостиная', 600, 500), ('Спальня', 300, 300)))
check('no_living_found' not in res['flags'], '−контроль: явная «Гостиная» → флага нет')

# 5. листы подстройки (plan-clean как есть): кухня-гостиная — гостиная по имени, остальные комнаты тип не меняют; контракт result.json цел
for sid in ('samara-10758859', 'krasnodar-14607645', 'omsk-7435165', 'samara-10758856'):
    plan = json.load(open(os.path.join(FX, sid + '-plan-clean.json'), encoding='utf-8'))
    pan, notes = panel_of(plan)
    check(not [r for r in pan['rooms'] if 'living_assigned_largest' in r['flags'] or 'stairs' in r['flags']], '%s: флагов назначения нет' % sid)
    check(P.check_result({'version': 1, 'units': 'cm', 'panels': [pan]}) == [], '%s: контракт result.json цел' % sid)
    for lv in plan['levels']:
        for r in lv['rooms']:
            want = P.KIND.get(P.guess_use(r), 'other')
            got = [x['kind'] for x in pan['rooms'] if x['name'] == (r.get('name') or '')[:80]]
            check(want in got, '%s: «%s» → %s (только по имени нейросети), получили %s' % (sid, r.get('name'), want, got))

print('ВСЕ ПРОВЕРКИ ПЕРЕХОДНИКА (имя комнаты → вид) ПРОШЛИ: %d' % ok)
