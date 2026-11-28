"""Переходник Этажей plan.v1 → result.json (plan_to_result.py): имя комнаты → вид. Общее правило (rab-10, 28.11; слово директора):
«Кухня-гостиная / кухня-столовая / кухня-гостиная-столовая» (и en kitchen-living, kitchen/diner) → ГОСТИНАЯ с кухонной зоной (флаг kitchen_zone), «С/у» и «с/у» → санузел;
простое «Кухня» остаётся kitchen. Раньше «кухн» проверялось первым: кухня-гостиная становилась kitchen, а гостиной назначалась САМАЯ БОЛЬШАЯ ЧУЖАЯ комната (→ no_space).
Поправки Fable 28.11: «кухня-столовая» — гостиная только без явной гостиной/зала/living на уровне; запасное правило берёт только комнаты без узнаваемого имени
(спальню/холл/санузел/кухню/столовую — никогда), нет кандидатов — гостиной нет (заметка «гостиной нет…», флаг результата no_living_found).
Фикстуры test_plan_to_result_fixtures/ — ТОЛЬКО наборы подстройки (экзамена 99 и запаса 68 в репо нет и быть не должно): ответ чтения plan-clean.json как есть —
krasnodar-14607645 (сотня 2), omsk-7435165 (резерв 74), samara-10758859 и samara-10758856 (подбор 341); англ. имена и явная Гостиная/Зал — переименованием в тесте
(в наборах таких листов нет); synthetic-cloak-dressing-store — СИНТЕТИКА (meta.synthetic), т.к. cloak|dressing|store в наборах нет. Без внешних данных; нужны shapely и pillow.
  Раздел 7 — rab10c: англ. гардероб/кладовая cloak/dressing/store — «никогда гостиная». В репо с 28.11 (T-try-etazhi-0 v2).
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


# 0. запасное правило: кандидаты — одна константа словами + рядом константа «никогда» (вердикт Fable 28.11, ❓1)
check(hasattr(P, 'LIVING_CANDIDATE_NAME') and hasattr(P, 'LIVING_NEVER_NAME') and hasattr(P, 'living_candidate'), 'в коде есть константы LIVING_CANDIDATE_NAME и LIVING_NEVER_NAME и функция living_candidate')
for n in ('', '3', '9.8', '2М-2', 'Комната', 'комната', 'Room', 'Room 2', '7 Room', '1 (room)', 'Large room', 'Жилая комната', 'Studio', 'Студия', 'Комната-студия', 'Open area', 'Unlabelled room 3 (large, left)', 'Room (left)'):
    check(P.living_candidate(n), 'кандидат в гостиную: %r' % n)
for n in ('Спальня', 'Bedroom', 'Холл', 'Коридор', 'Прихожая', 'С/у', 'Санузел', 'Bathroom', 'Кухня', 'Kitchen', 'Столовая', 'Dining room', 'Кабинет', 'Utility room', 'Детская',
          'Зона отдыха', 'Atrium'):
    check(not P.living_candidate(n), 'НЕ кандидат в гостиную: %r' % n)


def panel_of(plan):
    k = P.UNIT.get(plan.get('units', 'cm'), 1.0)
    notes = []
    pan = P.convert_level(plan['levels'][0], k, 0, notes)
    return pan, notes


def by_kind(pan, kind):
    return [r for r in pan['rooms'] if r['kind'] == kind]


# 1. таблица имён: плюс и минус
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

def load_fx(sid, rename=None):
    """Фикстура <sid>-plan-clean.json; rename {старое имя: новое} — переименование комнат в памяти (англ. имена, явная Гостиная/Зал: в наборах подстройки таких листов нет)."""
    plan = json.load(open(os.path.join(FX, sid + '-plan-clean.json'), encoding='utf-8'))
    for lv in plan['levels']:
        for r in lv['rooms']:
            if rename and r.get('name') in rename:
                r['name'] = rename[r['name']]
    return plan


# 2. листы подстройки с кухней-гостиной: гостиная = кухня-гостиная, заметки «назначена самой большой» нет
#    (лист, переименование, имя гостиной, мин. площадь, комната, что раньше становилась гостиной, что делает запасное правило без кухни-гостиной)
EN = {'Кухня-гостиная': 'Kitchen-living', 'Комната 1': 'Room 1', 'Комната 2': 'Room 2'}
EXP = [('samara-10758859', None, 'Кухня-гостиная', 20.0, 'Комната', 'самой большой'),          # подбор 341
       ('krasnodar-14607645', None, 'Кухня-гостиная', 20.0, 'Комната 2', 'самой большой'),     # сотня 2 (по многоугольнику «Комната 2» больше «Комнаты 1»)
       ('krasnodar-14607645', EN, 'Kitchen-living', 20.0, 'Room 2', 'самой большой'),          # сотня 2, англ. имена
       ('omsk-7435165', None, 'Кухня-гостиная', 14.0, 'С/у', 'гостиной нет')]                  # резерв 74: кроме кухни-гостиной жилых нет (Холл, Спальня, С/у, Гардеробная)
for sid, rename, name, min_area, other_name, fallback in EXP:
    plan = load_fx(sid, rename)
    sid = sid + (' (англ.)' if rename else '')
    pan, notes = panel_of(plan)
    liv = by_kind(pan, 'living')
    check(len(liv) == 1 and liv[0]['name'] == name and liv[0]['areaM2'] >= min_area, '%s: living = %r (%s)' % (sid, name, [(r['name'], r['areaM2']) for r in liv]))
    check('kitchen_zone' in liv[0]['flags'] and 'living_assigned_largest' not in liv[0]['flags'], '%s: флаг kitchen_zone, не «назначена самой большой»' % sid)
    check(notes == [], '%s: заметок о назначении нет: %s' % (sid, notes))
    check(not [r for r in pan['rooms'] if r['name'] == other_name and r['kind'] == 'living'], '%s: «%s» больше не гостиная' % (sid, other_name))
    check(P.check_result({'version': 1, 'units': 'cm', 'panels': [pan]}) == [], '%s: контракт result.json цел' % sid)
    if other_name == 'С/у':
        check([r['kind'] for r in pan['rooms'] if r['name'] == 'С/у'] == ['bathroom'], '%s: «С/у» → bathroom' % sid)

    # 3. −контроль А: тот же лист, но «Кухня-гостиная» названа просто «Кухня» → kitchen, гостиной снова назначается самая большая чужая (поведение до правила)
    p2 = copy.deepcopy(plan)
    for lv in p2['levels']:
        for r in lv['rooms']:
            if r.get('name') == name:
                r['name'] = 'Кухня'
    pan2, notes2 = panel_of(p2)
    check([r['kind'] for r in pan2['rooms'] if r['name'] == 'Кухня'] == ['kitchen'], '−контроль %s: простое «Кухня» → kitchen' % sid)
    check(not [r for r in pan2['rooms'] if r['name'] == 'Кухня' and r['kind'] == 'living'], '−контроль %s: простая «Кухня» не гостиная' % sid)
    if fallback == 'самой большой':       # есть жилая «чужая» комната — запасное правило директора 26.11 назначает самую большую; где других жилых нет (С/у — санузел) → гостиной на листе нет (честно, не выдумываем)
        check(len(notes2) == 1 and 'самой большой' in notes2[0] and other_name in [r['name'] for r in by_kind(pan2, 'living')],
              '−контроль %s: без кухни-гостиной гостиную назначает запасное правило («%s»): %s' % (sid, other_name, notes2))
    else:
        check(len(notes2) == 1 and 'гостиной нет' in notes2[0] and not by_kind(pan2, 'living'), '−контроль %s: безымянных комнат нет — гостиной нет, заметка есть: %s' % (sid, notes2))

    # 4. −контроль Б: старый список имён (без правила) даёт прежний дефект — тест его видит
    new_names = P.NAME_USE
    P.NAME_USE = [(u, rx) for u, rx in new_names if rx != P.KITCHEN_LIVING]
    P.NAME_USE = [(u, rx.replace('|с/у|с\\.у', '')) for u, rx in P.NAME_USE]
    pan3, notes3 = panel_of(plan)
    P.NAME_USE = new_names
    check(name not in [r['name'] for r in by_kind(pan3, 'living')], '−контроль %s: по-старому «%s» не гостиная (%s)' % (sid, name, [r['name'] for r in by_kind(pan3, 'living')]))


# 5. «кухня-столовая»: гостиная только без явной гостиной/зала/living (поправка Fable 28.11); запасное правило — только безымянные комнаты
def mk(*rooms):
    out = []
    for i, (n, w, d) in enumerate(rooms):
        x = i * 1000
        out.append({'name': n, 'polygon': [[x, 0], [x + w, 0], [x + w, d], [x, d]]})
    return {'units': 'cm', 'levels': [{'id': 'L0', 'rooms': out, 'walls': [], 'openings': []}]}


def kinds_of(*rooms):
    pan, notes = panel_of(mk(*rooms))
    return {r['name']: r['kind'] for r in pan['rooms']}, notes


kd, nt = kinds_of(('Гостиная', 500, 400), ('Кухня-столовая', 400, 300), ('Спальня', 400, 300))
check(kd == {'Гостиная': 'living', 'Кухня-столовая': 'kitchen', 'Спальня': 'bedroom'} and nt == [], 'есть Гостиная → «Кухня-столовая» = кухня: %s' % kd)
kd, nt = kinds_of(('Зал', 500, 400), ('Кухня-столовая', 400, 300))
check(kd == {'Зал': 'living', 'Кухня-столовая': 'kitchen'}, 'есть Зал → «Кухня-столовая» = кухня: %s' % kd)
kd, nt = kinds_of(('Living room', 500, 400), ('Kitchen/Diner', 400, 300))
check(kd == {'Living room': 'living', 'Kitchen/Diner': 'kitchen'}, 'есть Living room → Kitchen/Diner = кухня: %s' % kd)
kd, nt = kinds_of(('Кухня-столовая', 500, 400), ('Спальня', 400, 300), ('Санузел', 200, 200))
check(kd == {'Кухня-столовая': 'living', 'Спальня': 'bedroom', 'Санузел': 'bathroom'} and nt == [], 'нет явной гостиной → «Кухня-столовая» = гостиная, заметок нет: %s %s' % (kd, nt))
kd, nt = kinds_of(('Кухня-гостиная', 500, 400), ('Кухня-столовая', 400, 300))
check(kd == {'Кухня-гостиная': 'living', 'Кухня-столовая': 'kitchen'}, 'кухня-гостиная всегда гостиная, столовая рядом — кухня: %s' % kd)
kd, nt = kinds_of(('Кухня-гостиная-столовая', 500, 400), ('Спальня', 400, 300))
check(kd['Кухня-гостиная-столовая'] == 'living', 'кухня-гостиная-столовая → гостиная')
kd, nt = kinds_of(('Кухня', 400, 300), ('Гостиная-столовая', 500, 400))
check(kd == {'Кухня': 'kitchen', 'Гостиная-столовая': 'living'}, 'имя с «гостин» — всегда гостиная; простая Кухня — кухня: %s' % kd)
for n in ('Спальня', 'спальня', 'Bedroom', 'Холл', 'Коридор', 'С/у'):                # запасное правило никогда не берёт спальню/холл/коридор/санузел
    kd, nt = kinds_of((n, 600, 500), ('Кухня', 300, 300))
    check('living' not in kd.values() and len(nt) == 1 and 'гостиной нет' in nt[0], 'запасное правило не берёт %r: %s %s' % (n, kd, nt))
kd, nt = kinds_of(('Столовая', 600, 500), ('Спальня', 400, 300), ('Кухня', 300, 300))
check('living' not in kd.values() and len(nt) == 1, 'запасное правило не берёт Столовую и Спальню: %s' % kd)
kd, nt = kinds_of(('Спальня', 700, 500), ('Комната', 300, 300), ('Кухня', 300, 300))
check(kd == {'Спальня': 'bedroom', 'Комната': 'living', 'Кухня': 'kitchen'} and len(nt) == 1 and 'самой большой' in nt[0], 'безымянная «Комната» — гостиная, хотя Спальня больше: %s' % kd)
kd, nt = kinds_of(('Спальня', 700, 500), ('Studio', 300, 300))
check(kd['Studio'] == 'living' and kd['Спальня'] == 'bedroom', 'безымянная/студия — гостиная, спальня — нет: %s' % kd)
pan, nt = panel_of(mk(('Комната', 500, 400), ('Комната', 300, 300), ('Балкон', 200, 200)))
check([r['areaM2'] for r in by_kind(pan, 'living')] == [20.0] and 'outdoor' in [f for r in pan['rooms'] if r['name'] == 'Балкон' for f in r['flags']], 'ровно одна гостиная — самая большая «Комната», балкон не берётся')
pan, nt = panel_of(mk(('Спальня', 600, 500), ('Холл', 300, 300)))
check(by_kind(pan, 'living') == [] and nt and 'гостиной нет' in nt[0], 'нет кандидатов — гостиной нет, пометка в заметках')

kd, nt = kinds_of(('Спальня', 600, 500), ('Холл', 300, 300), ('Санузел', 200, 200), ('Кухня', 300, 300), ('Столовая', 300, 300))
check('living' not in kd.values() and len(nt) == 1 and 'гостиной нет' in nt[0], 'все комнаты с явными не-жилыми именами → гостиной нет, заметка: %s %s' % (kd, nt))
kd, nt = kinds_of(('Спальня', 600, 500), ('Зона отдыха', 700, 500), ('Atrium', 700, 500))
check('living' not in kd.values() and len(nt) == 1, 'имя вне обоих списков («Зона отдыха», «Atrium») кандидатом не бывает: %s' % kd)

# 5б. флаг результата no_living_found: запуск скрипта целиком (--plan/--sheet/--out) на выдуманном плане + −контроль (с «Комната» вместо «Холл» флага нет)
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


res = run_script(mk(('Спальня', 600, 500), ('Холл', 300, 300), ('Кухня', 300, 300)))
check('no_living_found' in res['flags'] and 'neural_plan_v1' in res['flags'] and not [r for r in res['panels'][0]['rooms'] if r['kind'] == 'living'], 'гостиной нет → флаг результата no_living_found: %s' % res['flags'])
res = run_script(mk(('Спальня', 600, 500), ('Комната', 300, 300), ('Кухня', 300, 300)))
check('no_living_found' not in res['flags'] and [r['name'] for r in res['panels'][0]['rooms'] if r['kind'] == 'living'] == ['Комната'], '−контроль: с «Комната» флага нет, гостиная = «Комната»: %s' % res['flags'])
res = run_script(mk(('Гостиная', 600, 500), ('Спальня', 300, 300)))
check('no_living_found' not in res['flags'], '−контроль: явная «Гостиная» → флага нет')

# 6. реальный лист подбора 341 с «Кухня-столовая» (samara-10758856: Комната 1, Комната 2, Гардероб, С/у 1–2, Прихожая):
#    как есть — явной гостиной нет → «Кухня-столовая» = гостиная, заметок нет, «Гардероб» не гостиная;
#    «Комната 1» названа «Гостиная»/«Зал» (переименованием, таких листов в наборах нет) → столовая остаётся кухней, гостиная одна
SID6 = 'samara-10758856'
pan, notes = panel_of(load_fx(SID6))
check([r['name'] for r in by_kind(pan, 'living')] == ['Кухня-столовая'] and notes == [], '%s как есть: гостиная — «Кухня-столовая», заметок нет: %s %s' % (SID6, [(r['name'], r['kind']) for r in pan['rooms']], notes))
check([r['kind'] for r in pan['rooms'] if r['name'] == 'Гардероб'] == ['other'], '%s: «Гардероб» не гостиная' % SID6)
check(P.check_result({'version': 1, 'units': 'cm', 'panels': [pan]}) == [], '%s: контракт result.json цел' % SID6)
for living_name in ('Гостиная', 'Зал'):
    pan, notes = panel_of(load_fx(SID6, {'Комната 1': living_name}))
    liv = by_kind(pan, 'living')
    check(len(liv) == 1 and liv[0]['name'] == living_name, '%s+«%s»: одна гостиная «%s» (%s)' % (SID6, living_name, living_name, [(r['name'], r['areaM2']) for r in liv]))
    check([r['kind'] for r in pan['rooms'] if r['name'] == 'Кухня-столовая'] == ['kitchen'], '%s+«%s»: «Кухня-столовая» = кухня' % (SID6, living_name))
    check(P.check_result({'version': 1, 'units': 'cm', 'panels': [pan]}) == [], '%s+«%s»: контракт result.json цел' % (SID6, living_name))

# 7. rab10c (router-2, 28.11, очередь Fable): англ. гардероб/кладовая — «никогда гостиная» (слова cloak, dressing, store в LIVING_NEVER_NAME; общее правило по слову в имени, без id листов)
import re  # noqa: E402
for n in ('Cloak', 'Cloakroom', 'Cloak room', 'Dressing', 'Dressing room', 'Store', 'Storeroom', 'Store room', 'STORE ROOM 2'):
    check(re.search(P.LIVING_NEVER_NAME, n.lower()), 'в «никогда гостиная»: %r' % n)
    check(not P.living_candidate(n), 'англ. гардероб/кладовая НЕ кандидат в гостиную: %r' % n)
    kd, nt = kinds_of(('Спальня', 300, 300), (n, 700, 500))
    check(kd[n] != 'living' and 'living' not in kd.values() and len(nt) == 1 and 'гостиной нет' in nt[0], '%r больше спальни — не гостиная, гостиной нет: %s %s' % (n, kd, nt))
    kd, nt = kinds_of((n, 700, 500), ('Комната 3', 300, 300))
    check(kd[n] != 'living' and kd['Комната 3'] == 'living', '%r больше «Комната 3» — гостиная всё равно «Комната 3»: %s' % (n, kd))
# как раньше: «Living room», «Комната 3», «Studio»
kd, nt = kinds_of(('Living room', 300, 300), ('Dressing room', 700, 500))
check(kd == {'Living room': 'living', 'Dressing room': 'other'} and nt == [], 'как раньше: явная «Living room» — гостиная, «Dressing room» рядом — нет: %s %s' % (kd, nt))
for n in ('Комната 3', 'Studio'):
    check(P.living_candidate(n), 'как раньше: %r — кандидат в гостиную' % n)
    kd, nt = kinds_of(('Спальня', 700, 500), ('Cloakroom', 600, 500), (n, 300, 300))
    check(kd[n] == 'living' and kd['Cloakroom'] != 'living' and kd['Спальня'] == 'bedroom', 'как раньше: %r — гостиная, хотя Спальня и Cloakroom больше: %s' % (n, kd))
# через запуск скрипта целиком: «Спальня + Storeroom» → флаг no_living_found
res = run_script(mk(('Спальня', 300, 300), ('Storeroom', 700, 500)))
check('no_living_found' in res['flags'] and not [r for r in res['panels'][0]['rooms'] if r['kind'] == 'living'], '«Спальня + Storeroom» → гостиной нет, флаг no_living_found: %s' % res['flags'])

# 7б. СИНТЕТИЧЕСКИЙ plan-clean (в наборах подстройки cloak|dressing|store нет): Cloakroom 30 м², Store room 25, Dressing room 25 больше «Room» 9 —
#     гостиная = «Room» (запасное правило), гардероб/кладовая/гардеробная — никогда; −контроль: «Room» → «Спальня» — гостиной нет
SYN = 'synthetic-cloak-dressing-store'
plan = load_fx(SYN)
check(plan['meta'].get('synthetic') is True and plan['meta'].get('source') == 'synthetic', '%s: помечен как синтетика в meta' % SYN)
pan, notes = panel_of(plan)
kd = {r['name']: r['kind'] for r in pan['rooms']}
check([r['name'] for r in by_kind(pan, 'living')] == ['Room'] and len(notes) == 1 and 'самой большой' in notes[0], '%s: гостиная — «Room», не гардероб/кладовая: %s %s' % (SYN, kd, notes))
for n in ('Cloakroom', 'Store room', 'Dressing room'):
    check(kd[n] != 'living', '%s: %r не гостиная, хотя больше «Room»' % (SYN, n))
pan, notes = panel_of(load_fx(SYN, {'Room': 'Спальня'}))
check(not by_kind(pan, 'living') and len(notes) == 1 and 'гостиной нет' in notes[0], '−контроль %s: без «Room» гостиной нет (гардероб не берётся): %s' % (SYN, notes))
res = run_script(load_fx(SYN))
check('no_living_found' not in res['flags'] and [r['name'] for r in res['panels'][0]['rooms'] if r['kind'] == 'living'] == ['Room'], '%s скриптом целиком: гостиная «Room», флага нет: %s' % (SYN, res['flags']))
res = run_script(load_fx(SYN, {'Room': 'Спальня'}))
check('no_living_found' in res['flags'], '−контроль %s скриптом: без «Room» → флаг no_living_found: %s' % (SYN, res['flags']))

print('ВСЕ ПРОВЕРКИ ПЕРЕХОДНИКА (имя комнаты → вид) ПРОШЛИ: %d' % ok)
