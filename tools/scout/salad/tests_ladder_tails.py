#!/usr/bin/env python3
"""Хвосты тарифной лестницы (T-20261205-20, советник 249) без сети и денег: срок ноды — от выдачи машины (`node_clock.py`, loop5), строка директору на верхней ступени,
покраска `stablegen/sg_salad.py` — со старта на low и по общей лестнице.
Запуск: python3 tools/scout/salad/tests_ladder_tails.py. Ступени и ожидания — из боевых rules/salad-resources.json и rules/loop5.json."""
import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, HERE)
os.environ.setdefault('NO_3D_DB', '0')      # сторож «ковёр — не 3D» ищет роль в БД; тесту база не нужна (T-20261210-p-kovry)
sys.path.append(os.path.abspath(os.path.join(HERE, '..')))  # tools/scout — помощник временного
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_ladder_tails')
import no_3d_gate as _NG  # noqa: E402
_NG.db_roles = lambda skus: {_NG.norm(s): 'диван' for s in skus}   # тест: БД нет; сторожу «ковёр — не 3D» нужна роль (роли нет → в 3D не отправляем, Codex 10.12) — у всех «диван»
os.environ.pop('SALAD_CEILING_DIR', None)
os.environ.pop('NODE_CLOCK_MARK', None)
import kit_driver as KD  # noqa: E402
_BOEVYE = KD.resources_path
_tri = json.load(open(_BOEVYE(), encoding='utf-8'))
_tri['tier_ladder'] = ['low', 'medium', 'high']                 # механика подъёма проверяется на тестовой копии правил; боевые — только low (TG 5947)
_tri_put = os.path.join(tempfile.mkdtemp(), 'salad-resources.json')
json.dump(_tri, open(_tri_put, 'w', encoding='utf-8'), ensure_ascii=False)
KD.resources_path = lambda: _tri_put
import node_clock as NC  # noqa: E402

FAILS = []


def check(cond, msg):
    print(('ok   ' if cond else 'FAIL ') + msg)
    if not cond:
        FAILS.append(msg)


# ---------------------------------------------------------------- 1. правило часов ноды (подставное время, минуты)
def clock(wait_min=380, life_min=50):
    return NC.Deadline(0.0, wait_min * 60, life_min * 60)


def run_beats(c, upto_min, running_from=None):
    """Драйвер пишет пульс каждую минуту; с `running_from` — `running`. → (минута срезки, причина) или (None, '')."""
    for m in range(1, upto_min + 1):
        mark = NC.RUNNING if running_from is not None and m >= running_from else f'waiting {m}'
        why = c.step(m * 60.0, mark)
        if why:
            return m, why
    return None, ''


check(run_beats(clock(), 60) == (None, ''), 'машины нет 60 мин, драйвер жив → не режем (раньше резали на 50-й)')
check(run_beats(clock(), 330) == (None, ''), 'весь срок лестницы без машины (330 мин) → не режем')
at, why = run_beats(clock(), 500)
check(at == 380 and 'предел ожидания' in why, f'машины нет дольше общего предела → режем ({at}, {why})')
at, why = run_beats(clock(), 500, running_from=100)
check(at == 150 and 'с выдачи машины' in why, f'машину выдали на 100-й → режем на 150-й: 50 мин от выдачи, не от создания ({at}, {why})')
c = clock()
run_beats(c, 20)
check(c.step(69 * 60.0, 'waiting 20') == '' and 'молчит' in c.step(70 * 60.0, 'waiting 20'), 'драйвер завис без машины → режем через 50 мин молчания')
c = clock()
check(c.step(49 * 60.0, '') == '' and 'молчит' in c.step(50 * 60.0, ''), 'драйвер не дал ни одного пульса → прежние 50 мин от старта')
c = clock(wait_min=0)
check(run_beats(c, 900) == (None, ''), 'лестница без предела (0) → общего предела нет, пока драйвер жив')

check(KD.ladder_wait_max_min() == 330.0, f'сколько лестница может ждать — из rules/salad-resources.json ({KD.ladder_wait_max_min()})')

with tempfile.TemporaryDirectory() as tmp:
    p = os.path.join(tmp, 'm')
    b = NC.Beat(p)
    b(False)
    first = NC.read_mark(p)
    b(False)
    second = NC.read_mark(p)
    b(True)
    b(False)
    check(first.startswith('waiting') and first != second and NC.read_mark(p) == NC.RUNNING, 'пульс меняется на каждом шаге; `running` назад не возвращается (пересадка не продлевает срок)')
    NC.Beat('')(True)
    check(NC.Beat().path == '', 'без часов (переменной нет) пульс ничего не делает')

# настоящий дочерний процесс, секунды
CHILD = ('import sys, time; sys.path.insert(0, sys.argv[1]); import node_clock as N; b = N.Beat()\n'
         'for i in range(int(sys.argv[3])):\n'
         '    b(int(sys.argv[2]) >= 0 and i >= int(sys.argv[2])); time.sleep(0.1)\n'
         'sys.exit(7)')


def real(running_at, steps, wait_s, life_s):
    with tempfile.TemporaryDirectory() as tmp:
        t0 = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()):
            rc = NC.run([sys.executable, '-c', CHILD, HERE, str(running_at), str(steps)], os.path.join(tmp, 'mark'), wait_s, life_s, kill_after_s=2, poll_s=0.05)
        return rc, time.monotonic() - t0


old = {s: __import__('signal').getsignal(s) for s in (2, 15, 1)}
# «жизнь» 3 с — запас на запуск интерпретатора на нагруженной машине (до первого пульса действует она же)
rc, sec = real(-1, 40, 60, 3.0)
check(rc == 7 and sec > 3.5, f'процесс: без машины, пульс идёт дольше «жизни» → не срезан, свой код выхода ({rc}, {sec:.1f} с)')
rc, sec = real(5, 150, 60, 3.0)
check(rc == NC.EXIT_CUT and sec >= 3.3, f'процесс: машину выдали на ~0,5 с → срезан через 3 с после выдачи, код 124, а сам шёл бы 15 с ({rc}, {sec:.1f} с)')
for s, h in old.items():
    __import__('signal').signal(s, h)


# ---------------------------------------------------------------- 2. loop5: команда ноды идёт под часами, числа из правил
sys.path.insert(0, os.path.join(ROOT, 'tools', 'assets'))
import loop5 as L  # noqa: E402

rules = L.load_rules()
life, wait = L.node_limits(rules)
caps = rules['caps']
check(life == (caps['job_wait_min'] + caps['node_grace_min']) * 60 == 3000 and wait == 330 * 60 + life, f'пределы из правил: жизнь {life} с от выдачи, ждать машину {wait} с')
cmd = L.stage_cmd(rules, 'a' * 40, '07', 1, ['a:1'], '/run', '1300', None, '/run/in.json', True)
j = ' '.join(cmd)
i_clock, i_stage = cmd.index(L.NODE_CLOCK), cmd.index(L.STAGE_TRIAL)
check('timeout' not in cmd and i_clock < i_stage and os.path.isfile(L.NODE_CLOCK), 'команда ноды: heavy-slot → часы ноды → stage_trial, общего `timeout` от создания группы нет')
check(f'--mark /run/node-clock-sh1 --wait-s {wait} --life-s {life} --' in j, f'ключи часов из правил, свой файл пульса на ноду ({j[:200]})')


# ---------------------------------------------------------------- 3. строка директору: вход на верхнюю ступень
def ladder(tier, verdict=(0.3, ''), name='g'):
    log = []
    return KD.TierLadder(tier, 0.2, 0.0, lambda to: verdict, log.append, name=name), log


def to_director(log):
    return [s for s in log if s.startswith('!! ДИРЕКТОРУ:')]


lad, log = ladder('low')
check(lad.step(1800.0, [], None) and not to_director(log), 'low → medium: это не верх, директору не пишем')
lad, log = ladder('medium', (0.45, ''), name='kit-x-tm')
lad.step(1800.0, [], None)
d = to_director(log)
check(len(d) == 1 and 'kit-x-tm' in d[0] and 'верхнюю ступень high' in d[0] and '0.45' in d[0] and 'до 270 мин' in d[0], f'medium → high: одна строка директору с группой, ценой и пределом ({d})')
lad, log = ladder('high')
for m in (30, 60, 90, 300):
    lad.step(m * 60.0, [], None)
check(not to_director(log), 'уже на верху: повторной строки нет (сказали при входе)')
lad, log = ladder('low', (0.3, 'потолок: тест'))
lad.step(1800.0, [], None)
lad.step(3600.0, [], None)
d = to_director(log)
check(len(d) == 1 and 'выше low не поднимаюсь — потолок: тест' in d[0], f'выше не пускают (ждать так же долго) → тоже одна строка, не повторяется ({d})')


# loop5 повторяет строку директору из журнала ноды в свой вывод, ПОКА нода ещё идёт (настоящие процессы и журналы)
NODE = ('import sys, time, os\n'
        'print("10:00:00 мин: группа running", flush=True)\n'
        'sys.stdout.write("10:00:01 !! ДИРЕКТОРУ: Salad kit-x-th — нет машин: тест"); sys.stdout.flush()\n'      # строка без конца — ещё не повторять
        'time.sleep(0.6); sys.stdout.write("; жду\\n"); sys.stdout.flush()\n'
        'for _ in range(100):\n'
        '    if os.path.exists(sys.argv[1]): break\n'          # живём, пока вызывающий не увидел строку
        '    time.sleep(0.1)\n'
        'else: sys.exit(9)\n'
        'print("10:00:02 !! ДИРЕКТОРУ: перед выходом", flush=True)\n'
        'sys.exit(int(sys.argv[2]))')
with tempfile.TemporaryDirectory() as tmp:
    said, real_say = [], L.say
    seen_flag = os.path.join(tmp, 'seen')

    def fake_say(msg):
        said.append(msg)
        if 'тест' in msg:
            open(seen_flag, 'w').close()
    L.say = fake_say
    try:
        procs = []
        for tag, args in (('log-sh0', [seen_flag, '0']), ('log-sh1', [seen_flag, '3'])):
            lf = open(os.path.join(tmp, f'{tag}.log'), 'w', encoding='utf-8')
            code = NODE if tag == 'log-sh0' else 'import sys; print("тихая нода", flush=True); sys.exit(int(sys.argv[2]))'
            procs.append((subprocess.Popen([sys.executable, '-X', 'utf8', '-c', code, *args], stdout=lf, stderr=subprocess.STDOUT), lf))
        codes = L.wait_nodes(procs, poll_s=0.05)
    finally:
        L.say = real_say
    check(codes == [0, 3] and all(lf.closed for _p, lf in procs), f'wait_nodes: коды всех нод по порядку, журналы закрыты ({codes}); код 9 значил бы, что строку увидели только после выхода')
    check(said == ['log-sh0: !! ДИРЕКТОРУ: Salad kit-x-th — нет машин: тест; жду', 'log-sh0: !! ДИРЕКТОРУ: перед выходом'],
          f'строки директору из журнала ноды — в выводе loop5, целиком и по одному разу, прочие строки не тянем ({said})')
lad, log = ladder('medium', (0.45, ''))
lad.step(1800.0, [], None)
check(KD.DIRECTOR_MARK == '!! ДИРЕКТОРУ:' and any(s.startswith(KD.DIRECTOR_MARK) for s in log), 'метка строки директору — одна на драйвер и loop5')


# ---------------------------------------------------------------- 4. покраска sg_salad: старт low, ворота предела, общая лестница
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout', 'stablegen'))
import sg_salad as S  # noqa: E402

PRICES = {'low': 0.2, 'medium': 0.3, 'high': 0.45}
KD.gpu_class = lambda MG_, name, tier, fetch=None: ('cls', PRICES.get(tier))
S.live_price_usd_h = lambda MG_, tier: PRICES.get(tier)
asked = []


def admit(MG_, name, need, **kw):
    asked.append((name, kw.get('dry', False), kw.get('replacing', '')))
    return True, ''


KD.ceiling_admit = admit
KD.ceiling_release = lambda name: None
KEY = '1_2'


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class MG:
    def __init__(self):
        self.groups, self.log = {}, []

    def env_from_file(self):
        os.environ['SALAD_API_KEY'] = 'k'

    def ghcr_auth(self):
        return {'basic': {'username': 'u', 'password': 'p'}}

    def api(self, path, method='GET', body=None):
        if path == '' and method == 'GET':
            return 200, {'items': []}
        if path == '' and method == 'POST':
            self.groups[body['name']] = body
            self.log.append((body['name'], body['priority'], body['container']['priority']))
            return 201, {}
        if method == 'GET':
            return (200, {'networking': {}}) if path[1:] in self.groups else (404, {})
        return 202, {}


class BR:
    def __init__(self):
        self.stops = []

    def group_state(self, name):
        return 200, 'stopped', 1

    def instances(self, name):
        return 200, []

    def stop_and_verify(self, name):
        self.stops.append(name)
        return True


def paint(tmp, tier='low', **kw):
    a = argparse.Namespace(runs=f'{KEY}:q2509q5', image='r/i@sha256:x', suffix='s', tier=tier, apply=True, cap=4.0, cpu=8, mem_mb=32768, cameras=8, texture=2048, seed=42, max_min=150, ready_min=60,
                           health_min=8, disk_min_gb=3.0, stall_min=10, job_timeout=40, out=os.path.join(tmp, 'out'), relay_python='python3', relay_deps='', card=None, relay_port=None,
                           min_gb_min=0.5, slow_window_s=180, running_min=60, v2_inputs=None)
    for k, v in kw.items():
        setattr(a, k, v)
    clk, mg, br = Clock(), MG(), BR()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = S.run_tiers(a, mg, br, sleep=clk.sleep, clock=clk, head=lambda url: 200)
    summ = {}
    for name, _p, _c in mg.log:
        p = os.path.join(a.out, f'summary-{name}.json')
        if os.path.exists(p):
            summ[name] = json.load(open(p))
    return rc, a, mg, br, summ, out.getvalue(), (clk.t - 1000.0) / 60.0


with tempfile.TemporaryDirectory() as tmp:
    asked.clear()
    rc, a, mg, br, summ, out, mins = paint(tmp)
    check([(n, p, c) for n, p, c in mg.log] == [('trial-sg-s', 'low', 'low'), ('trial-sg-sm', 'medium', 'medium'), ('trial-sg-sh', 'high', 'high')],
          f'покраска: старт на low, дальше лестницей medium → high, тариф в теле группы тот же ({mg.log})')
    check(br.stops == ['trial-sg-s', 'trial-sg-sm', 'trial-sg-sh'] and summ.get('trial-sg-s', {}).get('tier_up') == 'medium' and summ.get('trial-sg-sh', {}).get('stopped_by') == 'no_machine',
          f'каждая группа гасится до следующей; нигде нет машин → no_machine на верху ({br.stops})')
    check(330 <= mins < 340, f'пока ждёт лестница, «за час нет running» не срабатывает: ждали {mins:.1f} мин')
    check([n for n, dry, _r in asked if not dry].count('trial-sg-s') >= 1 and ('trial-sg-sm', True, 'trial-sg-s') in asked and ('trial-sg-sm', False, '') in asked,
          'ворота предела: проверка перед подъёмом и на создании каждой группы')
    check('!! ДИРЕКТОРУ: Salad trial-sg-sm' in out and out.count('!! ДИРЕКТОРУ:') == 1, 'у покраски строка директору тоже одна')
    check(bool(KD.tier_refusal({'tier': 'low'}, 'medium')), 'после прогона право на medium снято')

for tier in ('high', 'medium', 'batch'):
    with tempfile.TemporaryDirectory() as tmp:
        rc, a, mg, br, summ, out, mins = paint(tmp, tier=tier)
        check(rc == 4 and not mg.log and 'ОТКАЗ' in out, f'покраска: тариф {tier} руками → отказ до группы ({rc})')

with tempfile.TemporaryDirectory() as tmp:
    rc, a, mg, br, summ, out, mins = paint(tmp, cap=0.19)               # 40 мин по 0,3 долл./ч = 0,2 долл.
    check([p for _n, p, _c in mg.log] == ['low'] and 'на medium не поднимаюсь — потолок:' in out, f'потолок денег не пускает прогон на medium → остаёмся на low ({mg.log})')

old_argv = sys.argv
try:
    sys.argv = ['sg_salad.py', '--help']
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        with contextlib.suppress(SystemExit):
            S.main()
    check('только low (владелец TG 5947)' in ' '.join(buf.getvalue().split()), 'в командной строке тариф только low')
finally:
    sys.argv = old_argv

print('\nFAILS:', FAILS or 'нет')
sys.exit(1 if FAILS else 0)
