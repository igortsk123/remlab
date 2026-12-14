#!/usr/bin/env python3
"""`--stop-only` гасит только СВОЮ группу (урок 1361: 14.12 пачка, не сумевшая взять занятую группу, погасила её вместе с чужими заданиями). Без сети и денег."""
import glob
import os
import re
import sys
import tempfile
import types

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import remlab_tmp  # noqa: E402  временное теста — на диске, папка убирается при выходе
remlab_tmp.use('tests_gasit_tolko_svoyo')
TMP = tempfile.mkdtemp(prefix="gasit-svoyo-")
os.environ['SALAD_REUSE_LOCKS'] = os.path.join(TMP, 'locks')
os.environ['SALAD_HOLDERS_DIR'] = os.path.join(TMP, 'holders')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'parts'))

import group_reuse as GR  # noqa: E402
import kit_driver as KD  # noqa: E402

KD.ceiling_release = lambda name: None                          # настоящий счёт живых машин тест не трогает
FAILS = []


def check(ok, msg):
    print(('ok   ' if ok else 'FAIL ') + msg)
    if not ok:
        FAILS.append(msg)


Z = 'trial-parts-partllm-z'
TELO = {'image': 'img@sha256:1', 'resources': {'cpu': 4}, 'environment_variables': {}, 'command': []}


class MG:
    def __init__(self, status='stopped'):
        self.g = {'name': Z, 'create_time': '2026-01-01T00:00:00', 'current_state': {'status': status}, 'container': dict(TELO)}

    def api(self, path, *a):
        return (200, {'items': [self.g]}) if path == '' else (200, self.g)


class BR:
    def __init__(self):
        self.stops = []

    def stop_and_verify(self, name):
        self.stops.append(name)
        return True


def vzyat(suffix, status='stopped'):
    """Как драйвер с `--reuse Z`: → (моё имя, взял ли группу)."""
    svoyo = f'trial-parts-partllm-{suffix}'
    name, _why = GR.pick(MG(status), {'name': svoyo, 'container': dict(TELO)}, Z, say_fn=lambda *a: None, patch=lambda *a: (200, ''), sleep=lambda s: None)
    return svoyo, name == Z


def gasit(svoyo, reuse=Z):
    br = BR()
    ok = KD.stop_ladder(br, svoyo, reuse)
    return ok, br.stops


a, vzyal_a = vzyat('a')
b, vzyal_b = vzyat('b')                                         # пока A держит замок
check(vzyal_a and not vzyal_b, 'вторая пачка занятую группу не берёт')
check(gasit(b) == (True, []), '− чужая занятая группа после отказа НЕ гасится')
check(gasit(b, 'auto') == (True, []), '− то же с --reuse без имени')
check(gasit(a) == (True, [Z]), '+ своя взятая группа гасится')
check(gasit(a, 'auto') == (True, [Z]), '+ своя взятая гасится и при --reuse без имени')
check(gasit(a, None) == (True, [Z]), '+ гашение без --reuse (так зовёт шаг формы) тоже гасит взятую, а не несуществующее своё имя')
import holder_registry as HR  # noqa: E402

H = os.environ['SALAD_HOLDERS_DIR']
HR.write(Z, pid=os.getppid(), d=H)                              # держатель группы — другой живой процесс, а метка осталась прежней (новая не записалась)
check(gasit(a) == (True, []), '− группу держит другой живой драйвер: по старой метке не гасим')
with open(os.path.join(os.environ['SALAD_REUSE_LOCKS'], Z + '.run'), 'w', encoding='utf-8') as f:
    f.write(f'{a}\n{os.getppid()}\n')                          # тот же живой процесс и есть взявший: зависшую пачку гасят, пока её драйвер работает
check(gasit(a) == (True, [Z]), '+ свой ещё живой драйвер не считается чужим — зависшая группа гасится')
HR.clear(Z, d=H)

GR.release(Z)                                                   # драйвер A кончился
b, vzyal_b = vzyat('b2')
check(vzyal_b and gasit(a) == (True, []), '− запоздалое гашение прежней пачки не трогает группу, которую уже взял следующий')
check(gasit(b) == (True, [Z]), '+ следующий свою гасит')

GR.release(Z)
c, vzyal_c = vzyat('c', status='running')                       # замок свободен, но группа не готова — отказ
check(not vzyal_c and gasit(c) == (True, []), '− отказ «не готова» метку не ставит и ничего не гасит')

check(gasit('trial-parts-partllm-d', None) == (True, ['trial-parts-partllm-d']), '+ без --reuse своя по имени гасится как раньше')

# драйвер частей целиком: `--stop-only --reuse <чужая>` не шлёт /stop
br = BR()
sys.modules['bench_run'] = br
sys.modules['migrate_groups'] = types.SimpleNamespace(env_from_file=lambda: None)
import parts_trial  # noqa: E402

argv, sys.argv = sys.argv, ['parts_trial.py', '--model', 'partllm', '--image', 'x', '--items', 'x', '--out', TMP, '--suffix', 'e', '--reuse', Z, '--stop-only']
try:
    rc = parts_trial.main()
finally:
    sys.argv = argv
check(rc == 0 and br.stops == [], f'− parts_trial --stop-only --reuse чужая: /stop не шлётся ({br.stops})')

plohie = [p for p in glob.glob(os.path.join(HERE, '**', '*.py'), recursive=True)
          if not os.path.basename(p).startswith('tests_') and re.search(r'stop_ladder\([^\n]*,\s*a\.reuse\s+if\b', open(p, encoding='utf-8').read())]
check(not plohie, f'ни один драйвер не подставляет имя из --reuse целью гашения ({plohie})')

print('\nИТОГ:', 'ВСЁ ЗЕЛЁНОЕ' if not FAILS else f'ПАДЕНИЙ {len(FAILS)}')
sys.exit(1 if FAILS else 0)
