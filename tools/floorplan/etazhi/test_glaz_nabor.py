"""Урок «пустой набор глаза» (T-171/urok-pustoy-nabor, 28.11): отбор верхушки записал контроль 0 из 10 и не упал —
passport_load искал объявление листа (listing.json) только в двух папках, листы резерва лежали в третьей → у всех «не свидетель».
Проверяем — «сломал — покраснело»:
  + лист в ЛЮБОЙ папке листов (имя папки нигде в коде) и в SB_PLANS_DIR находится; подписи и статус — как у листа старой папки;
  + лист в двух папках → прежний порядок (ru-plans-1000 раньше ru-plans), путь и подписи совпадают со старым правилом (побайтно);
  − объявления нет (папки листа нет / папка без listing.json / подменный R) → причина «объявления листа нет», не «не свидетель»,
    счётчик NO_LISTING ровно 1; лист с объявлением, но несверенной суммой — по-прежнему «не свидетель» и в счётчик не попадает;
  guard: группа пуста при непустом входе → SystemExit с причиной; неполна → SystemExit; полная и пустой вход → зелёная;
  сквозной случай урока: старое правило → 0 подписей → guard красный; новое → подписи есть → guard зелёный.
Герметично: папки листов и паспорт — во временной папке (remlab_tmp), без ~/remlab-logs, без сети; нужен shapely (requirements планировщика).
Запуск: python tools/floorplan/etazhi/test_glaz_nabor.py"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(REPO, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_glaz_nabor')      # временное теста — на диске, папка убирается при выходе (test_tmp_hygiene)
import tempfile  # noqa: E402

sys.path.insert(0, os.path.join(HERE, 'steny', 'work'))
sys.path.insert(0, HERE)
import passport_load as PL  # noqa: E402
import glaz_nabor_guard as GG  # noqa: E402

fails = []
n = 0


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + info) if info else ''))
    if not ok:
        fails.append(name)


def put(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False)


def old_listing(sid):
    """Правило ДО урока (main 61a5a454e, passport_load._listing): две папки вручную, иначе путь по умолчанию."""
    for d in ('ru-plans-1000', 'ru-plans'):
        p = f'{PL.R}/{d}/{sid}/listing.json'
        if os.path.exists(p):
            return p
    return f'{PL.R}/ru-plans/{sid}/listing.json'


def expect_raises(fn):
    try:
        fn()
    except SystemExit as e:
        return str(e)
    return None


ROOT = tempfile.mkdtemp(prefix='glaz-nabor-')
R = os.path.join(ROOT, 'etazhi-walls')
V = os.path.join(ROOT, 'snimok')
ENV_DIR = os.path.join(ROOT, 'svoi-listy')
PL.R, PL.V = R, V
os.environ.pop('SB_PLANS_DIR', None)

# паспорт листа: две комнаты 10 + 30 = 40 м² (точки подписей в долях листа 0–1000)
PAS = {'rooms': [{'name': 'Кухня', 'type': 'kitchen', 'pt': [250, 250], 'area_m2': 10.0, 'area_text': '10,0'},
                 {'name': 'Комната', 'type': 'room', 'pt': [750, 250], 'area_m2': 30.0, 'area_text': '30,0'}], 'dims': []}
PLAN = {'levels': [{'rooms': [{'id': 'r1', 'name': 'Кухня', 'polygon': [[0, 0], [500, 0], [500, 500], [0, 500]]},
                              {'id': 'r2', 'name': 'Комната', 'polygon': [[500, 0], [1000, 0], [1000, 500], [500, 500]]}]}]}
FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [0, 0], 'sheet_px': [1000, 1000]}
WANT = {'r1': 10.0, 'r2': 30.0}

for sid in ('a-dva', 'b-star', 'c-nov', 'd-net', 'e-env', 'f-bez', 'g-nesver'):
    put(f'{V}/vlm2/{sid}/labels5.json', PAS)
put(f'{R}/ru-plans-1000/a-dva/listing.json', {'square_total': '40'})      # лист в двух папках: старый порядок — эта
put(f'{R}/ru-plans/a-dva/listing.json', {'square_total': '99'})           # (если взять эту — сумма не сойдётся, подписей 0)
put(f'{R}/ru-plans/b-star/listing.json', {'square_total': '40,0'})        # старая папка
put(f'{R}/ru-plans-lyubaya-novaya/c-nov/listing.json', {'square_total': 40})   # новая папка листов, имени в коде нет
put(f'{ENV_DIR}/e-env/listing.json', {'square_total': 40})                # папка листов параметром SB_PLANS_DIR (как у сторожа)
os.makedirs(f'{R}/ru-plans/f-bez')                                        # папка листа есть, объявления в ней нет
put(f'{R}/ru-plans/g-nesver/listing.json', {'square_total': 55})          # объявление есть, сумма не сходится — «не свидетель»
os.makedirs(f'{R}/montage')                                               # посторонняя папка без листов — не мешает

# ── + старые папки: побайтно как старое правило
for sid in ('a-dva', 'b-star'):
    check(f'+ {sid}: путь как у старого правила', PL._listing(sid) == old_listing(sid), PL._listing(sid))
got, st = PL.printed_for_plan('a-dva', PLAN, 1.0, FIT)
check('+ a-dva (две папки): прежний порядок ru-plans-1000 → подписи и «сверен»', got == WANT and st == 'сверен', f'{got} {st}')
got, st = PL.printed_for_plan('b-star', PLAN, 1.0, FIT)
check('+ b-star (ru-plans): подписи и «сверен»', got == WANT and st == 'сверен', f'{got} {st}')

# ── + новая папка и SB_PLANS_DIR
got, st = PL.printed_for_plan('c-nov', PLAN, 1.0, FIT)
check('+ c-nov в новой папке листов: подписи и «сверен» как у старой', got == WANT and st == 'сверен', f'{got} {st}')
check('− контроль: старое правило c-nov не находит (тест не пустой)', not os.path.exists(old_listing('c-nov')))
os.environ['SB_PLANS_DIR'] = ENV_DIR
got, st = PL.printed_for_plan('e-env', PLAN, 1.0, FIT)
check('+ e-env через SB_PLANS_DIR: подписи и «сверен»', got == WANT and st == 'сверен', f'{got} {st}')
del os.environ['SB_PLANS_DIR']

# ── − объявления нет: отдельная причина и счётчик
PL.NO_LISTING.clear()
got, st = PL.printed_for_plan('d-net', PLAN, 1.0, FIT)
check('− d-net (папки листа нет): причина «объявления листа нет», подписей 0', got == {} and st == PL.NO_LISTING_REASON, st)
check('− счётчик NO_LISTING = 1 (d-net)', PL.NO_LISTING == {'d-net'}, str(PL.NO_LISTING))
got, st = PL.printed_for_plan('g-nesver', PLAN, 1.0, FIT)
check('− g-nesver (объявление есть, сумма не сходится): прежнее «не свидетель», не «объявления нет»',
      got == {} and st == 'паспорт не свидетель (пуст или не сверен)', st)
check('− счётчик не растёт от несверенного листа', PL.NO_LISTING == {'d-net'}, str(PL.NO_LISTING))
got, st = PL.printed_for_plan('f-bez', PLAN, 1.0, FIT)
check('− f-bez (папка листа без listing.json): «объявления нет»', got == {} and st == PL.NO_LISTING_REASON, st)
check('− счётчик = 2 (d-net, f-bez)', PL.NO_LISTING == {'d-net', 'f-bez'}, str(PL.NO_LISTING))
check('− _listing без объявления — прежний путь по умолчанию (старые вызовы в try)', PL._listing('d-net') == old_listing('d-net'))
PL.R = os.path.join(ROOT, 'net-takoy-papki')                              # подменный путь: R не существует — не падает, «объявления нет»
check('− подменный R: find_listing → None без исключения', PL.find_listing('b-star') is None)
got, st = PL.printed_for_plan('b-star', PLAN, 1.0, FIT)
check('− подменный R: причина «объявления нет», лист в счётчике', st == PL.NO_LISTING_REASON and 'b-star' in PL.NO_LISTING, st)
PL.R = R
got, st = PL.printed_for_plan('b-star', PLAN, 1.0, FIT)
check('+ R вернули: b-star снова «сверен» и ушёл из счётчика', st == 'сверен' and 'b-star' not in PL.NO_LISTING, st)

# ── guard набора глаза
msg = expect_raises(lambda: GG.check([GG.Group('контроль', got=0, of=10, want=10, reason=GG.passport_reason(PL, ['d-net', 'b-star']))]))
check('guard: пустая группа при непустом входе → SystemExit', msg is not None and 'группа «контроль» пуста: 0 из 10' in msg, str(msg))
check('guard: причина в тексте — «объявления листа нет … у 1 из 2»', msg is not None and PL.NO_LISTING_REASON in msg and 'у 1 из 2' in msg, str(msg))
msg = expect_raises(lambda: GG.check([GG.Group('верх', got=7, of=12, want=10)]))
check('guard: неполная группа (7 из 10, вход 12) → SystemExit', msg is not None and 'неполна: 7 из 10 (вход 12)' in msg, str(msg))
msg = expect_raises(lambda: GG.check([GG.Group('а', got=0, of=3), GG.Group('б', got=1, of=5, want=2)]))
check('guard: все нарушения одной строкой', msg is not None and '«а» пуста' in msg and '«б» неполна' in msg, str(msg))
check('guard: полная группа → зелёная', expect_raises(lambda: GG.check([GG.Group('контроль', got=10, of=10, want=10)])) is None)
check('guard: пустой вход (of=0) — не СТОП (решает отборщик)', expect_raises(lambda: GG.check([GG.Group('х', got=0, of=0, want=10)])) is None)
check('guard: вход меньше нужного (3 из want 10, взяты все 3) — не СТОП', expect_raises(lambda: GG.check([GG.Group('х', got=3, of=3, want=10)])) is None)
check('guard: passport_reason пуст, когда объявления у всех есть', GG.passport_reason(PL, ['b-star', 'c-nov']) == '')

# ── сквозной случай урока: листы набора — в новой папке
SIDS = ['c-nov']


def old_printed(sid):
    """−контроль: подписи по старому правилу поиска (как отбор 16:03:20)."""
    try:
        tot = float(str(json.load(open(old_listing(sid), encoding='utf-8')).get('square_total')).replace(',', '.'))
    except Exception:  # noqa: BLE001
        return {}
    return WANT if abs(40.0 / tot - 1) <= 0.03 else {}


old_got = [s for s in SIDS if old_printed(s)]
new_got = [s for s in SIDS if PL.printed_for_plan(s, PLAN, 1.0, FIT)[0]]
check('− урок: старое правило — 0 подписей, guard красный',
      not old_got and expect_raises(lambda: GG.check([GG.Group('контроль', got=len(old_got), of=len(SIDS))])) is not None)
check('+ урок: новое правило — подписи у всех, guard зелёный',
      new_got == SIDS and expect_raises(lambda: GG.check([GG.Group('контроль', got=len(new_got), of=len(SIDS))])) is None)

print(f'\nитого {n - len(fails)} из {n}' + (f'; КРАСНЫХ {len(fails)}: ' + '; '.join(fails) if fails else ''))
sys.exit(1 if fails else 0)
