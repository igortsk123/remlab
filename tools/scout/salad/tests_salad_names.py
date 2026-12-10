#!/usr/bin/env python3
"""Salad: занятое имя группы — чужую НЕ гасить, во всех драйверах (T-20261205-26; основание — T-20261205-21 ❓ 1: опоздавший при name_conflict гасил чужую группу). Без сети, денег и Salad:
Salad, шлюз и часы — подставные. Запуск: python3 tools/scout/salad/tests_salad_names.py

Что проверяется:
  1. имена: `new_suffix` — секунда + случайный хвост (1000 за одну секунду — все разные), `renamed_suffix` — тот же суффикс с новым хвостом, руками заданный суффикс не ломает;
  2. `create_and_start`: name_conflict с ПЕРВОЙ попытки → не гасим, место в пределе не снимаем, причина `name_conflict`; чужой живой держатель в реестре → то же без POST;
     504 + своя сирота (повтор вернул name_conflict, группа видна) → гасится с проверкой «0 нод»;
  3. `run_probe` (общий драйвер всех проб): гонка двух запусков — чужая группа появилась между проверкой и POST → другое имя, чужую не трогаем, 2 группы; занято 4 раза подряд → отказ без гашения;
  4. `sg_salad` (покраска) — то же через общий цикл; `trellis_trial`/`bench_run` — сторож репозитория: каждый `orphan_check(` получает результат create;
  5. сторож имён: ни один драйвер Salad не берёт суффикс по умолчанию «минута»;
  6. (совет 258) переименовываем ТОЛЬКО суффикс, выданный `new_suffix`; заданный руками / детерминированный (loop5, --keep-warm) → отказ `name_conflict` без гашения и без смены имени;
  7. (совет 258) имя занято НАШЕЙ брошенной группой (в реестре держателей этой машины запись, процесс мёртв) → гасится с проверкой (`orphans_stopped`), потом другое имя; живой чужой / запись другой машины /
     тёплая метка в будущем / записи нет — не трогаем."""
import argparse
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, HERE)
os.environ.setdefault('NO_3D_DB', '0')      # сторож «ковёр — не 3D» ищет роль в БД; тесту база не нужна (T-20261210-p-kovry)
sys.path.append(os.path.abspath(os.path.join(HERE, '..')))
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_salad_names')
import no_3d_gate as _NG  # noqa: E402
_NG.db_roles = lambda skus: {_NG.norm(s): 'диван' for s in skus}   # тест: БД нет; сторожу «ковёр — не 3D» нужна роль (роли нет → в 3D не отправляем, Codex 10.12) — у всех «диван»
os.environ.pop('SALAD_CEILING_DIR', None)
_HOLD = tempfile.TemporaryDirectory(prefix='holders-')
os.environ['SALAD_HOLDERS_DIR'] = _HOLD.name                       # свой реестр держателей: настоящий не трогаем
import kit_driver as KD  # noqa: E402

FAILS: list[str] = []


def check(cond, msg):
    print(('ok   ' if cond else 'FAIL ') + msg)
    if not cond:
        FAILS.append(msg)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


CONFLICT = (400, {'type': 'name_conflict', 'title': 'Bad Request', 'status': 400})
PRICES = {'low': 0.2, 'medium': 0.3, 'high': 0.45}
TEST_PROF = {'card': 'RTX X', 'card_fallbacks': [], 'cpu': 4, 'memory_mb': 8192, 'storage_gb': 10, 'shm_mb': 1024, 'tier': 'low', 'expect': {'job_s': 600}, 'basis': 'estimate', 'basis_note': 'тест'}
_real_profile = KD.resource_profile
KD.resource_profile = lambda wt, path=None: TEST_PROF if wt == 'kit-test' else _real_profile(wt, path)
KD.gpu_class = lambda MG_, name, tier, fetch=None: ('cls', PRICES.get(tier))
RELEASED: list[str] = []
KD.ceiling_admit = lambda MG_, name, need, **kw: (True, '')
KD.ceiling_release = lambda name: RELEASED.append(name)


# ================================================================ 1. имена
many = {KD.new_suffix() for _ in range(1000)}
check(len(many) == 1000, 'new_suffix: 1000 вызовов подряд (одна секунда) — все разные (хвост 16 бит, повторов в процессе не выдаёт)')
check(all(re.fullmatch(r'\d{10}-[0-9a-f]{4}', s) for s in many), 'new_suffix: форма ММДДччммсс-xxxx')
s0 = KD.new_suffix()
s1 = KD.renamed_suffix(s0 + '-v1a2b3c4d')
check(s1.split('-')[0] == s0.split('-')[0] and s1.endswith('-v1a2b3c4d') and s1 != s0 + '-v1a2b3c4d', f'renamed_suffix: время и «-v<версия>» те же, хвост новый ({s0} → {s1})')
check(all(KD.renamed_suffix(x) is None for x in ('t', 'l5r1s0', 'w0-1a2b3c-run1', '1205190000', '1205190000-abcdef', 'x1205190000-abcd')),
      'renamed_suffix: заданный руками / детерминированный (loop5, тёплая) суффикс — None, имя не меняем')
check(KD.renamed_suffix(s0) not in (None, s0), 'renamed_suffix: выданный new_suffix — меняется')
check(KD.tier_suffix(s0, 'medium') == s0 + 'm', 'имя ступени выше — суффикс от нового базового имени')
check(KD.foreign_conflict(*CONFLICT, 0) and not KD.foreign_conflict(*CONFLICT, 1) and not KD.foreign_conflict(500, {}, 0), 'foreign_conflict: name_conflict с первой попытки — чужая; после повтора — своя; прочие коды — нет')


# ================================================================ 2. create_and_start
class FakeBR:
    def __init__(self):
        self.stops = []

    def stop_and_verify(self, name):
        self.stops.append(name)
        return True

    def group_state(self, name):
        return 200, 'stopped', {}


class SaladMG:
    """Salad с общим списком групп. `script` — ответы на POST создания по порядку: (код, ответ, создала ли группа); пусто — настоящее поведение (занято → name_conflict).
    `lag` — после создания группа видна по имени только через столько GET."""
    API = 'https://x/projects/p/containers'

    def __init__(self, groups=(), script=(), lag=0):
        self.groups, self.script, self.lag = {n: 0 for n in groups}, list(script), lag
        self.calls, self.posts = [], []

    def api(self, path, method='GET', body=None):
        self.calls.append((method, path))
        if method == 'GET' and path == '':
            return 200, {'items': [{'name': n, 'current_state': {'status': 'stopped'}} for n in self.groups]}
        if method == 'POST' and path == '':
            name = (body or {}).get('name', 'g')
            self.posts.append(name)
            if self.script:
                code, resp, creates = self.script.pop(0)
                if creates:
                    self.groups[name] = -1
                return code, resp
            if name in self.groups:
                return CONFLICT
            self.groups[name] = 0
            return 201, {}
        if method == 'POST':
            return 202, {}
        name = path[1:]
        if name not in self.groups:
            return 404, {}
        self.groups[name] += 1
        return (200, {'current_state': {'status': 'stopped'}}) if self.groups[name] > self.lag else (404, {})


def create(mg, br, name='g', **kw):
    clk, cnt = Clock(), {}
    good, t_start, why = KD.create_and_start(mg, br, name, {'name': name}, lambda *a: None, clk.sleep, clk, wait_s=300, counters=cnt, **kw)
    return good, why, cnt


# чужая группа с этим именем уже есть, create — name_conflict с первой попытки
RELEASED.clear()
mg, br = SaladMG(groups=['g']), FakeBR()
good, why, cnt = create(mg, br)
check(not good and why == 'name_conflict' and br.stops == [] and RELEASED == [] and cnt.get('foreign_conflicts') == 1 and mg.posts == ['g'] and ('POST', '/g/start') not in mg.calls,
      f'name_conflict с первой попытки: чужую не гасим, место в пределе не снимаем, /start нет ({why}, stops={br.stops}, released={RELEASED})')
# то же при keep_conflict=False (старое поведение, оставлено только для явного вызова): гасит — этим тест и фиксирует разницу
mg, br = SaladMG(groups=['g']), FakeBR()
good, why, cnt = create(mg, br, keep_conflict=False)
check(not good and br.stops == ['g'], 'контроль: keep_conflict=False — прежнее поведение «гасим видимую группу» (так делали ДО T-26)')
# обычный отказ create (500): место в пределе снимаем, группы нет — гасить нечего
RELEASED.clear()
mg, br = SaladMG(script=[(500, {'e': 1}, False)]), FakeBR()
good, why, cnt = create(mg, br)
check(not good and why == 'create_http_500' and RELEASED == ['g'] and br.stops == [], 'create 500 без группы: место снято, гасить нечего')
# 504 создал группу, список отстаёт, повтор вернул name_conflict (группа от ПЕРВОГО вызова, видна) → своя сирота: гасится с проверкой
mg, br = SaladMG(script=[(504, {}, True)], lag=5), FakeBR()
good, why, cnt = create(mg, br)
check(not good and why.startswith('create_http_') and br.stops == ['g'] and cnt.get('orphans_stopped') == 1 and cnt.get('retries_create') == 1 and not cnt.get('foreign_conflicts'),
      f'504 + своя сирота (повтор → name_conflict, группа видна): гасится ровно один раз ({why}, stops={br.stops}, {cnt})')
# 504 создал группу, список успел догнать → подхват (штатно), не гасим
mg, br = SaladMG(script=[(504, {}, True)], lag=1), FakeBR()
good, why, cnt = create(mg, br)
check(good and br.stops == [] and cnt.get('adopted_after_504') == 1, 'контроль: 504 + группа найдена → подхват, не гашение')
# чужой живой держатель в реестре (процесс-родитель, не мы): POST не шлём вообще
HR = KD._hr()
HR.write('h', 'чужая проба', pid=os.getppid())
mg, br = SaladMG(), FakeBR()
good, why, cnt = create(mg, br, name='h')
check(not good and why == 'name_conflict' and mg.posts == [] and br.stops == [] and cnt.get('foreign_conflicts') == 1, f'имя держит другой живой процесс (реестр): ни POST, ни гашения ({why})')
HR.write('h2', 'мёртвый', pid=4000001)
mg, br = SaladMG(), FakeBR()
good, why, cnt = create(mg, br, name='h2')
check(good and mg.posts == ['h2'], 'запись мёртвого держателя имя не занимает')
HR.write('h3', 'мы сами', pid=os.getpid())
mg, br = SaladMG(), FakeBR()
good, why, cnt = create(mg, br, name='h3')
check(good and mg.posts == ['h3'], 'своя запись в реестре (пересчёты пишут её ДО create) не мешает')
# orphan_check напрямую
mg, br = SaladMG(groups=['g']), FakeBR()
check(KD.orphan_check(mg, br, 'g', lambda *a: None, {}, create_result=(*CONFLICT, 0)) is None and br.stops == [], 'orphan_check: чужой конфликт → None, не гасит')
check(KD.orphan_check(mg, br, 'g', lambda *a: None, {}, create_result=(*CONFLICT, 1)) is True and br.stops == ['g'], 'orphan_check: тот же ответ после повтора своего POST → сирота гасится')
check(KD.orphan_check(SaladMG(), br, 'zz', lambda *a: None, {}, create_result=(500, {}, 0)) is None, 'orphan_check: группы нет — None')

# ---- 7. своя брошенная группа (совет 258, правка 2): запись в реестре этой машины, держатель мёртв → гасим с проверкой; иначе — не трогаем
def put(name, pid, host=None, warm_until=None):
    HR.write(name, 'проба', pid=pid, warm_until=warm_until)
    if host:
        rec = HR.read(name)
        rec['host'] = host
        HR._atomic_write(HR._path(name), rec)


RELEASED.clear()
put('ab', 4000001)                                                 # держатель умер (pid такого процесса нет)
mg, br = SaladMG(groups=['ab']), FakeBR()
good, why, cnt = create(mg, br, name='ab')
check(not good and why == 'name_conflict' and br.stops == ['ab'] and cnt.get('orphans_stopped') == 1 and cnt.get('orphan_stop_verified') is True and not cnt.get('foreign_conflicts')
      and HR.read('ab') is None and 'ab' in RELEASED,
      f'конфликт + мёртвый свой держатель: гасится один раз с проверкой, запись стёрта, место в пределе снято, причина name_conflict ({why}, stops={br.stops}, {cnt}, released={RELEASED})')
put('av', os.getppid())                                            # держатель жив (чужой процесс)
mg, br = SaladMG(groups=['av']), FakeBR()
good, why, cnt = create(mg, br, name='av')
check(not good and br.stops == [] and mg.posts == [] and HR.read('av') is not None, 'конфликт + живой чужой держатель: ни POST, ни гашения, запись цела')
mg, br = SaladMG(groups=['an']), FakeBR()
good, why, cnt = create(mg, br, name='an')
check(not good and br.stops == [] and cnt.get('foreign_conflicts') == 1 and not cnt.get('orphans_stopped'), 'конфликт + записи в реестре нет: чужая, не гасим')
put('af', 4000001, host='другая-машина')                           # запись другой машины: проверить процесс нельзя
mg, br = SaladMG(groups=['af']), FakeBR()
good, why, cnt = create(mg, br, name='af')
check(not good and br.stops == [] and cnt.get('foreign_conflicts') == 1 and HR.read('af') is not None, 'конфликт + запись другой машины: чужая, не гасим, запись цела')
put('aw', 4000001, warm_until=time.time() + 3600)                  # тёплая нода оставлена намеренно
mg, br = SaladMG(groups=['aw']), FakeBR()
good, why, cnt = create(mg, br, name='aw')
check(not good and br.stops == [] and cnt.get('foreign_conflicts') == 1, 'конфликт + тёплая метка в будущем: оставлена намеренно, не гасим')
put('ax', 4000001, warm_until=time.time() - 60)                    # тёплая метка истекла — брошенная
mg, br = SaladMG(groups=['ax']), FakeBR()
good, why, cnt = create(mg, br, name='ax')
check(not good and br.stops == ['ax'] and cnt.get('orphans_stopped') == 1, 'конфликт + тёплая метка истекла, держателя нет: брошенная, гасится')
put('ao', 4000001)
mg, br = SaladMG(groups=['ao']), FakeBR()
check(KD.orphan_check(mg, br, 'ao', lambda *a: None, {}, create_result=(*CONFLICT, 0)) is True and br.stops == ['ao'] and HR.read('ao') is None, 'orphan_check (trellis / sg_salad / bench_run): мёртвый свой держатель → гасится, запись стёрта')
check(KD.abandoned_holder('ao') is False and KD.abandoned_holder('av') is False and KD.abandoned_holder('af') is False and KD.abandoned_holder('нет-такой') is False, 'abandoned_holder: нет записи / живой / другая машина — не брошенная')


# ================================================================ 3. run_probe: гонка двух запусков
class RaceMG:
    """Общий Salad двух запусков. `foreign` — группы другого запуска: он создал их между нашей проверкой «группа уже есть?» и нашим POST (первый GET по имени отвечает 404).
    `always` — любое новое имя тоже занято (чужие запуски забирают имена одно за другим)."""
    def __init__(self, foreign=(), always=False):
        self.groups, self.foreign, self.always = {}, set(foreign), always
        self.hidden = set(foreign)
        self.posts, self.started = [], set()

    def env_from_file(self):
        os.environ['SALAD_API_KEY'] = 'k'

    def ghcr_auth(self):
        return {'basic': {'username': 'u', 'password': 'p'}}

    def api(self, path, method='GET', body=None):
        if path == '' and method == 'GET':
            return 200, {'items': []}
        if path == '' and method == 'POST':
            n = body['name']
            self.posts.append(n)
            if n in self.groups or n in self.foreign or self.always:
                return CONFLICT
            self.groups[n] = body['priority']
            return 201, {}
        if method == 'GET':
            n = path[1:]
            if n in self.hidden:
                self.hidden.discard(n)
                return 404, {}
            if n in self.foreign:
                return 200, {'networking': {'dns': 'x'}, 'current_state': {'status': 'running'}}
            return (200, {'networking': {'dns': 'g.example'}}) if n in self.groups else (404, {})
        if path.endswith('/start'):
            self.started.add(path.split('/')[1])
        return 202, {}


class RaceBR:
    def __init__(self, mg):
        self.mg, self.stops = mg, []

    def group_state(self, name):
        return 200, ('running' if name in self.mg.started and name not in self.stops else 'stopped'), 1

    def instances(self, name):
        return (200, []) if name in self.stops else (200, [{'id': 'inst-0123456789', 'state': 'running', 'started': True}])

    def stop_and_verify(self, name):
        self.stops.append(name)
        return True


class GW:
    def call(self, method, path, body=None, timeout=60, raw=False):
        if path == '/health':
            return 200, {'phase': 'ready', 'version': 'v', 'error': '', 'root_gb': 1.0}
        if path == '/generate':
            return 202, {}
        return 200, {'status': 'done'}


def make_spec(a):
    def submit(gw, k, t):
        gw.call('POST', '/generate', {})
        return {'key': k, 'id': k, 't0': t}, {}
    return KD.Spec(prefix='kit-names', card='RTX X', model='m', jobs=['a'], build_body=lambda n, c, auth: KD.group_body(n, 'img@sha256:1', a.tier, c, 8000, {}, auth, work_type='kit-test'),
                   submit=submit, poll=lambda gw, cur, t: ('done', {}), allow_no_worker_check=True, work_type='kit-test')


def drive(tmp, mg, suffix=None):
    a = argparse.Namespace(image='x@sha256:1', suffix=suffix or SFX, tier='low', apply=True, cap=4.0, probe_cap=1.0, max_min=600, running_min=30, start_min=20, health_min=8, ready_min=30,
                           stall_min=5, stall_gb=0.05, job_min=0, out=os.path.join(tmp, 'out'), pull_guard=False)
    br, clock, out = RaceBR(mg), Clock(), io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = KD.run_probe(a, mg, br, make_spec(a), gw_factory=lambda base, key: GW(), sleep=clock.sleep, clock=clock, slot_check=lambda: None,
                          image_check=lambda *x, **k: (True, 'ok', 1.0), ledger=lambda rec: None)
    return rc, a, br, out.getvalue()


SFX = KD.new_suffix()                                              # суффикс, как его выдаёт драйвер по умолчанию
FNAME = f'kit-names-{SFX}'
with tempfile.TemporaryDirectory() as tmp:
    mg = RaceMG(foreign=[FNAME])
    rc, a, br, out = drive(tmp, mg)
    check(rc == 0 and mg.posts[0] == FNAME and len(mg.posts) == 2 and mg.posts[1] != FNAME and mg.posts[1].startswith(f'kit-names-{SFX.split("-")[0]}-') and list(mg.groups) == [mg.posts[1]],
          f'run_probe: имя занято чужим запуском → другое имя, группы 2 (чужая и наша), проба дошла до конца ({rc}, {mg.posts})')
    check(FNAME not in br.stops and FNAME not in mg.started and br.stops == [mg.posts[1]], f'чужую группу никто не гасил и не стартовал; погашена только своя ({br.stops})')
    check(a.suffix == mg.posts[1].replace('kit-names-', '') and 'чужую группу не трогаю' in out, 'a.suffix сменён на месте, причина в журнале')

with tempfile.TemporaryDirectory() as tmp:
    mg = RaceMG(always=True)
    rc, a, br, out = drive(tmp, mg)
    check(rc != 0 and len(mg.posts) == 1 + KD.NAME_TRIES and len(set(mg.posts)) == len(mg.posts) and br.stops == [] and not mg.started,
          f'имя занято {1 + KD.NAME_TRIES} раза подряд → отказ, ничего не гасили, не стартовали ({rc}, {mg.posts})')

with tempfile.TemporaryDirectory() as tmp:
    mg = RaceMG()                                                  # контроль: обычный запуск ничего не переименовывает
    rc, a, br, out = drive(tmp, mg, suffix='ab')
    check(rc == 0 and mg.posts == ['kit-names-ab'] and a.suffix == 'ab', 'контроль: имя свободно — суффикс не меняется')

# ---- 7. run_probe: имя занято нашей брошенной группой → гасится один раз, дальше другое имя (выданный суффикс) или отказ (заданный)
SFX2 = KD.new_suffix()
with tempfile.TemporaryDirectory() as tmp:
    ab = f'kit-names-{SFX2}'
    put(ab, 4000001)
    mg = RaceMG(foreign=[ab])
    rc, a, br, out = drive(tmp, mg, suffix=SFX2)
    check(rc == 0 and mg.posts[0] == ab and len(mg.posts) == 2 and br.stops[0] == ab and br.stops.count(ab) == 1 and mg.posts[1] in br.stops and ab not in mg.started and HR.read(ab) is None,
          f'run_probe: имя занято своей брошенной (держатель мёртв) → погашена один раз, потом другое имя, проба дошла до конца ({rc}, posts={mg.posts}, stops={br.stops})')
with tempfile.TemporaryDirectory() as tmp:
    put('kit-names-hand', 4000001)
    mg = RaceMG(foreign=['kit-names-hand'])
    rc, a, br, out = drive(tmp, mg, suffix='hand')
    check(rc != 0 and mg.posts == ['kit-names-hand'] and br.stops == ['kit-names-hand'] and a.suffix == 'hand' and not mg.started,
          f'run_probe: заданный суффикс + своя брошенная: погашена один раз, имя не менялось, отказ без второго POST ({rc}, posts={mg.posts}, stops={br.stops})')

# ---- 6. заданный руками / детерминированный суффикс (loop5, --keep-warm, руками): конфликт → отказ, имя не меняем, ничего не гасим (совет 258, правка 1)
for given in ('t', 'l5r1s0', 'w0-1a2b3c-run1'):
    with tempfile.TemporaryDirectory() as tmp:
        mg = RaceMG(foreign=[f'kit-names-{given}'])
        rc, a, br, out = drive(tmp, mg, suffix=given)
        check(rc != 0 and mg.posts == [f'kit-names-{given}'] and br.stops == [] and not mg.started and a.suffix == given and 'задан' in out,
              f'заданный суффикс «{given}» + name_conflict: отказ (rc={rc}), ровно один POST, 0 гашений, суффикс на месте — `--stop-only --suffix` найдёт группу ({mg.posts}, {br.stops})')

# ================================================================ 4. sg_salad (покраска): тот же цикл
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout', 'stablegen'))
import sg_salad as S  # noqa: E402

S.live_price_usd_h = lambda MG_, tier: PRICES.get(tier)


class SgMG(RaceMG):
    def api(self, path, method='GET', body=None):
        if path == '' and method == 'POST':
            n = body['name']
            self.posts.append(n)
            if n in self.groups or n in self.foreign:
                return CONFLICT
            self.groups[n] = body['priority']
            return 201, {}
        if method == 'GET' and path != '' and path[1:] in self.groups:
            return 200, {'networking': {}}
        return super().api(path, method, body)


class SgBR:
    def __init__(self):
        self.stops = []

    def group_state(self, name):
        return 200, 'stopped', 1

    def instances(self, name):
        return 200, []

    def stop_and_verify(self, name):
        self.stops.append(name)
        return True


SG_SFX = KD.new_suffix()
SG_NAME = f'trial-sg-{SG_SFX}'
for given in (SG_SFX, 's'):
  with tempfile.TemporaryDirectory() as tmp:
    a = argparse.Namespace(runs='1_2:q2509q5', image='r/i@sha256:x', suffix=given, tier='low', apply=True, cap=4.0, cpu=8, mem_mb=32768, cameras=8, texture=2048, seed=42, max_min=150, ready_min=60,
                           health_min=8, disk_min_gb=3.0, stall_min=10, job_timeout=40, out=os.path.join(tmp, 'out'), relay_python='python3', relay_deps='', card=None, relay_port=None,
                           min_gb_min=0.5, slow_window_s=180, running_min=60, v2_inputs=None)
    fname = f'trial-sg-{given}'
    mg, br, clk = SgMG(foreign=[fname]), SgBR(), Clock()
    with contextlib.redirect_stdout(io.StringIO()) as out:
        rc = S.run_tiers(a, mg, br, sleep=clk.sleep, clock=clk, head=lambda url: 200)
    if given == SG_SFX:
        check(mg.posts[0] == fname and mg.posts[1] != fname and mg.posts[1].startswith(f'trial-sg-{given.split("-")[0]}-') and fname not in br.stops and fname not in mg.groups,
              f'sg_salad: имя занято чужим запуском → другое имя, чужую группу не гасим ({mg.posts[:2]}, stops={br.stops[:2]})')
        check(all(n.startswith(f'trial-sg-{given.split("-")[0]}-') and n != fname for n in br.stops) and br.stops, f'sg_salad: гасятся только свои группы ({br.stops})')
    else:
        check(rc != 0 and mg.posts == [fname] and br.stops == [] and a.suffix == given,
              f'sg_salad: заданный суффикс «{given}» + name_conflict → отказ, один POST, 0 гашений, имя не менялось (rc={rc}, {mg.posts}, {br.stops})')


# ================================================================ 5. сторож репозитория
def py_files(*roots):
    for r_ in roots:
        base = os.path.join(ROOT, r_)
        if os.path.isfile(base):
            yield base
            continue
        for d, _dirs, files in os.walk(base):
            if '/.git' in d:
                continue
            for f in files:
                if f.endswith('.py'):
                    yield os.path.join(d, f)


bad_orphan, bad_suffix, seen_orphan = [], [], 0
for p in py_files('tools/scout', 'tools/ops', 'tools/assets'):
    base = os.path.basename(p)
    if base.startswith(('tests_', 'test_')):
        continue
    for i, line in enumerate(open(p, encoding='utf-8', errors='replace').read().splitlines(), 1):
        code = line.split('#')[0]
        if 'orphan_check(' in code and 'def orphan_check' not in code:
            seen_orphan += 1
            if 'create_result' not in code:
                bad_orphan.append(f'{os.path.relpath(p, ROOT)}:{i}')
        if "'--suffix'" in code and re.search(r"strftime\('%m%d%H%M'", code):
            if 'sg_runpod' not in p:                               # RunPod-поды, не группы Salad
                bad_suffix.append(f'{os.path.relpath(p, ROOT)}:{i}')
check(seen_orphan >= 4 and not bad_orphan, f'сторож: каждый вызов orphan_check передаёт результат create ({seen_orphan} вызовов; без него: {bad_orphan})')
check(not bad_suffix, f'сторож: суффикс по умолчанию — не «минута» ни у одного драйвера Salad ({bad_suffix})')
check(sum('KD.new_suffix()' in open(p, encoding='utf-8').read() for p in py_files('tools/scout/salad', 'tools/scout/stablegen', 'tools/scout/runpod/ultratex')) >= 8,
      'сторож: драйверы берут имя из одной функции KD.new_suffix()')

print()
print('FAILS: ' + ('; '.join(FAILS) if FAILS else 'нет'))
sys.exit(1 if FAILS else 0)
