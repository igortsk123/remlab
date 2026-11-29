"""Отладка 174 · «без подписей → готово» (путь А; владелец TG 1933, ADR-0501; советник router, ответ 85; условия до счёта — otladka/OZHIDANIE-bez-podpisej-A.md):
storozh.finish(), ветка класса Д при пустом bad — d_ready.enabled и наложение из d_ready.overlay_statuses («легло») и не «частично» → «готово» со справкой «Д».
Синтетика + −контроли («сломал — покраснело»): выключено / ключа нет — побайтно как было; меняется ТОЛЬКО Д + «легло» + без звонков + не «частично».
$0, без сети и нейросетей. Запуск: python tools/floorplan/etazhi/test_d_ready.py (нужны numpy, pillow, shapely)."""
import copy
import itertools
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for _name in ('nc_eval', 'neutral_names', 'words_on_sheet', 'vetka_a_eval', 'vetka_a_cmp_bd'):      # модули чужих папок: в CI их нет, сторожу эти проверки не нужны
    sys.modules.setdefault(_name, types.ModuleType(_name))
os.environ['SB_RULES'] = HERE + '/storozh_rules.json'      # правила — свои, из репо
os.environ['LABELS_SRC'] = 'labels5'
sys.path.insert(1, os.path.dirname(HERE))      # tools/floorplan: opus_agent.py
import storozh as S  # noqa: E402

assert os.path.abspath(S.__file__) == os.path.join(HERE, 'storozh.py'), 'импортирован не рабочий storozh: %s' % S.__file__
import opus_agent as AG  # noqa: E402

fails = []
n = 0


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + str(info)) if info and not ok else ''))
    if not ok:
        fails.append(name)


def rules(enabled=True, statuses=('легло',), key=True):
    r = copy.deepcopy(S.RULES)
    if key:
        r['d_ready'] = {'enabled': enabled, 'overlay_statuses': list(statuses)}
    else:
        r.pop('d_ready', None)
    return r


ON, OFF, NOKEY = rules(True), rules(False), rules(key=False)
SP = [('П2', 'подписей вне комнат 1')]
BAD4 = [('П4', 'сумма площадей ≠ объявлению')]
SPD = 'без подписей: сверено по стенам и объявлению'


def fin(r, overlay, klass='Д', bad=None, info=None, line=0.8):
    return S.finish({'класс': klass}, list(bad or []), list(info or []), overlay, r, ov=None if line is None else {'на_линии': line})


# ---- D1: Д + «легло» + без звонков → готово со справкой Д
g = fin(ON, 'легло')
check('D1 Д + «легло» + bad пуст → исход «готово · справка (не звонок): Д: …», звонков нет',
      g['исход'] == 'готово · справка (не звонок): Д: ' + SPD and g['звонки'] == [] and g['справка'] == ['Д'], g)
check('D1б verdict → «проверено (справка: Д)», счётчик opus_agent — «верно» (как «готово» с подписями)',
      S.verdict(g) == 'проверено (справка: Д)' and AG.outcome_of(S.verdict(g), 'легло') == AG.K_OK == AG.outcome_of('проверено', 'легло'), S.verdict(g))
g = fin(ON, 'легло', info=SP)
check('D1в прежняя справка сохраняется, «Д» — последней: справка [П2, Д], verdict «проверено (справка: П2,Д)»',
      g['справка'] == ['П2', 'Д'] and S.verdict(g) == 'проверено (справка: П2,Д)' and g['исход'].startswith('готово · справка (не звонок): П2: '), g)
inf = list(SP)
fin(ON, 'легло', info=inf)
check('D1г список info вызывающего не меняется (справка Д — в копии)', inf == SP, inf)

# ---- D2: Д + «частично» → как было (и с partial_alarm, и без)
check('D2 Д + «частично» → побайтно как при выключенном (partial_alarm боевой)', fin(ON, 'частично') == fin(OFF, 'частично'))
r_pa = rules(True)
r_pa['overlay_fail']['partial_alarm'] = {'enabled': False}
r_pa_off = copy.deepcopy(r_pa)
r_pa_off['d_ready']['enabled'] = False
g = fin(r_pa, 'частично')
check('D2б Д + «частично» (partial_alarm выкл) → «сверено только с объявлением … лёг частично», не готово',
      g['исход'].startswith('сверено только') and 'лёг частично' in g['исход'] and 'Д' not in g['справка'] and g == fin(r_pa_off, 'частично'), g['исход'])

# ---- D3: выключено → как было
g = fin(OFF, 'легло')
check('D3 Д + «легло», enabled=false → «сверено только с объявлением», справки Д нет',
      g['исход'].startswith('сверено только с объявлением') and g['справка'] == [] and S.verdict(g) == 'проверено частично (только с объявлением)', g['исход'])
check('D3б −КОНТРОЛЬ: enabled=false → тест D1 красный', fin(OFF, 'легло')['исход'] != 'готово · справка (не звонок): Д: ' + SPD)
check('D3в −КОНТРОЛЬ: overlay_statuses пуст → тест D1 красный', not fin(rules(True, ()), 'легло')['исход'].startswith('готово'))
check('D3г −КОНТРОЛЬ: ключа d_ready нет → тест D1 красный', not fin(NOKEY, 'легло')['исход'].startswith('готово'))

# ---- D4: лист с подписями → как было
for st in ('легло', 'частично', 'не легло', 'не проверено', None):
    check('D4 с подписями, наложение %r → побайтно как при выключенном' % st, fin(ON, st, klass='с подписями') == fin(OFF, st, klass='с подписями'))

# ---- D5: Д с жёстким звонком → как было
g = fin(ON, 'легло', bad=BAD4)
check('D5 Д + «легло» + жёсткий П4 → «на правку», как при выключенном', g['исход'].startswith('на правку') and g == fin(OFF, 'легло', bad=BAD4), g['исход'])

# ---- D6: прочие статусы наложения у Д → как было
for st, line in (('не проверено', 0.8), (None, None), ('не легло', 0.30), ('не легло', 0.70)):
    check('D6 Д + наложение %r (на линии %s) → побайтно как при выключенном, не готово' % (st, line),
          fin(ON, st, line=line) == fin(OFF, st, line=line) and not fin(ON, st, line=line)['исход'].startswith('готово'))

# ---- D7: страховка partial == False (кто-то расширил overlay_statuses)
g = fin(rules(True, ('легло', 'не легло')), 'не легло', line=0.70)
check('D7 overlay_statuses расширен «не легло», на линии 0,70 (partial) → НЕ готово', not g['исход'].startswith('готово') and 'Д' not in g['справка'], g['исход'])

# ---- D8: −контроль по сетке: выкл = ключа нет побайтно; вкл меняет только Д + «легло» + без звонков
same_off = only_d = True
for kl, bad, info, st, line in itertools.product(('с подписями', 'Д'), ([], BAD4), ([], SP), ('легло', 'частично', 'не легло', 'не проверено', None), (None, 0.30, 0.70)):
    a, b, c = fin(OFF, st, kl, bad, info, line), fin(NOKEY, st, kl, bad, info, line), fin(ON, st, kl, bad, info, line)
    same_off &= json.dumps(a, ensure_ascii=False, sort_keys=True) == json.dumps(b, ensure_ascii=False, sort_keys=True)
    changed = a != c
    only_d &= changed == (kl == 'Д' and not bad and st == 'легло')
check('D8 −КОНТРОЛЬ: enabled=false = ключа нет — побайтно на всей сетке (класс × звонки × справка × наложение × на линии)', same_off)
check('D8б вкл: исход меняется ТОЛЬКО у Д + «легло» + без звонков', only_d)

# ---- D9: ключ в файле правил
dr = S.RULES.get('d_ready')
check('D9 storozh_rules.json: d_ready есть, overlay_statuses = ["легло"], enabled — bool, _why ссылается на TG 1933 и ADR-0501',
      isinstance(dr, dict) and dr.get('overlay_statuses') == ['легло'] and isinstance(dr.get('enabled'), bool) and 'TG 1933' in dr.get('_why', '') and 'ADR-0501' in dr.get('_why', ''), dr)

print('проверок %d, красных %d' % (n, len(fails)))
sys.exit(1 if fails else 0)
