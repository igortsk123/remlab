#!/usr/bin/env python3
"""Тесты тарифной лестницы «нет машин → ступень выше» (T-20261205-19, владелец 05.12 TG 5372) без сети и денег: подставные Salad, шлюз и часы.
Запуск: python3 tools/scout/salad/tests_tier_ladder.py. Механика подъёма — на копии правил с тремя ступенями; боевые правила — только low (владелец TG 5947), раздел в конце."""
import argparse
import contextlib
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.append(os.path.abspath(os.path.join(HERE, '..')))  # tools/scout — помощник временного
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_tier_ladder')
os.environ.pop('SALAD_CEILING_DIR', None)                      # ворота включает только раздел про них — на своей временной папке
import kit_driver as KD  # noqa: E402

_BOEVYE = KD.resources_path
_tri = json.load(open(_BOEVYE(), encoding='utf-8'))
_tri['tier_ladder'] = ['low', 'medium', 'high']                 # механика подъёма проверяется на тестовой копии правил; боевые — только low (TG 5947)
_tri_put = os.path.join(tempfile.mkdtemp(), 'salad-resources.json')
json.dump(_tri, open(_tri_put, 'w', encoding='utf-8'), ensure_ascii=False)
KD.resources_path = lambda: _tri_put

FAILS = []


def check(cond, msg):
    print(('ok   ' if cond else 'FAIL ') + msg)
    if not cond:
        FAILS.append(msg)


PRICES = {'low': 0.2, 'medium': 0.3, 'high': 0.45}
TEST_PROF = {'card': 'RTX X', 'card_fallbacks': [], 'cpu': 4, 'memory_mb': 8192, 'storage_gb': 10, 'shm_mb': 1024, 'tier': 'low', 'expect': {'job_s': 600}, 'basis': 'estimate', 'basis_note': 'тест'}
_real_profile = KD.resource_profile
KD.resource_profile = lambda wt, path=None: TEST_PROF if wt == 'kit-test' else _real_profile(wt, path)
KD.gpu_class = lambda MG_, name, tier, fetch=None: ('cls', PRICES.get(tier))

check(KD.ladder_rules() == (['low', 'medium', 'high'], 30.0, 240.0), f'копия правил с тремя ступенями читается ({KD.ladder_rules()})')


# ---------------------------------------------------------------- 1. одна ступень: часы подставные
def ladder(tier, verdict=(0.3, '')):
    log, asked = [], []

    def climb(to):
        asked.append(to)
        return verdict
    return KD.TierLadder(tier, PRICES[tier], 0.0, climb, log.append), log, asked


lad, log, asked = ladder('low')
check(not lad.step(29 * 60, [], None) and lad.holding and not asked and not log, 'low без машин 29 мин → ещё low')
check(lad.step(30 * 60, [], None) and lad.to == 'medium', 'low без машин 30 мин → medium')
check(log == ['Salad: на low нет машин 30 мин → medium, цена 0.2 → 0.3 долл./ч'], f'строка журнала с ценой ({log})')
lad, log, asked = ladder('medium', (0.45, ''))
check(lad.step(30 * 60, [{'state': 'allocating'}], None) and lad.to == 'high', 'medium без машин 30 мин (только allocating — машины ещё нет) → high')
lad, log, asked = ladder('high')
check(not lad.step(30 * 60, [], None) and lad.to is None and lad.holding and not lad.give_up and not asked, 'high без машин 30 мин → ждём (выше нет)')
check('выше ступени нет — жду дальше на high' in log[-1], f'верх лестницы — строка в журнал ({log[-1]})')
check(not lad.step(269 * 60, [], None) and not lad.give_up and lad.holding, 'high без машин 269 мин → всё ещё ждём')
check(not lad.step(300 * 60, [], None) and lad.give_up and not lad.holding and 'гашу' in log[-1], f'не вечно: после tier_wait_min + tier_top_wait_min → гасим ({log[-1]})')

lad, log, asked = ladder('low')
check(not lad.step(20 * 60, [{'state': 'creating'}], None) and not lad.holding, 'машина на low появилась (creating) → лестница не ждёт')
check(not lad.step(60 * 60, [{'state': 'downloading'}], None) and not asked, 'образ качается дольше 30 мин → остаёмся на low')
check(not lad.step(61 * 60, [], None) and not lad.step(90 * 60, [], None) and asked == [], 'машину отобрали → ожидание считается заново, а не от старта')
check(lad.step(91 * 60, [], None), '…и через 30 мин без машин — подъём')
lad, log, asked = ladder('low')
check(not lad.step(10 * 60, [{'state': 'running'}], None) and not lad.step(200 * 60, [], 600.0) and not asked and not lad.holding, 'машина была в running на low → остаёмся на low до конца группы')

lad, log, asked = ladder('low', (0.3, 'потолок: тест'))
check(not lad.step(30 * 60, [], None) and lad.holding and 'на medium не поднимаюсь — потолок: тест — жду дальше на low' in log[-1], f'отказ проверки → не поднимаемся, строка с причиной ({log[-1]})')
check(not lad.step(59 * 60, [], None) and len(asked) == 1 and not lad.step(60 * 60, [], None) and len(asked) == 2, 'после отказа спрашиваем снова через те же 30 мин')


# ---------------------------------------------------------------- 2. проверка подъёма: потолок денег по цене новой ступени и ворота предела
class ListMG:
    def __init__(self, groups):
        self.groups = groups

    def api(self, path, method='GET', body=None):
        return (200, {'items': self.groups}) if path == '' else (404, {})


def grp(name, n):
    return {'name': name, 'current_state': {'status': 'running', 'instance_status_counts': {'running_count': n}}}


def climb_check(caps, mg=None):
    return KD.tier_climb_check(mg or ListMG([]), 'RTX X', TEST_PROF, 'p-t', lambda tier: KD.tier_suffix('p-t', tier), caps)


price, why = climb_check([4.0, 1.0])('medium')
check(price == 0.3 and not why, f'потолок позволяет: цена новой ступени {price}, отказа нет ({why!r})')
price, why = climb_check([4.0, 0.049])('medium')                    # 600 с × 0,3 долл./ч = 0,05 долл.
check(price == 0.3 and why.startswith('потолок:'), f'потолок денег по фактической цене medium → отказ ({why})')
check(not climb_check([0.049])('low')[1], 'тот же потолок на цене low проходит (считаем по фактическому тарифу)')
check('запрещён' in climb_check([4.0])('batch')[1], 'batch проверка не пропускает')
KD.gpu_class = lambda MG_, name, tier, fetch=None: ('cls', None)
check('цены карты' in climb_check([4.0])('medium')[1], 'нет цены на ступени → не поднимаемся')
KD.gpu_class = lambda MG_, name, tier, fetch=None: ('cls', PRICES.get(tier))

lim = KD._sc().ceiling(KD._sc().load_rules())
with tempfile.TemporaryDirectory() as folder:
    os.environ['SALAD_CEILING_DIR'] = folder
    try:
        price, why = climb_check([4.0], ListMG([grp('other', lim), grp('p-t', 1)]))('medium')
        check(why.startswith('ворота предела:') and f'предел {lim}' in why, f'ворота предела отказали → не поднимаемся ({why})')
        price, why = climb_check([4.0], ListMG([grp('other', lim - 1), grp('p-t', 1)]))('medium')
        check(not why, f'старая группа гасится до создания новой — в счёт не идёт ({why!r})')
        check(not os.path.exists(os.path.join(folder, 'salad-ceiling-reserved.json')), 'проверка перед подъёмом резерв не пишет')
        lad = KD.TierLadder('low', 0.2, 0.0, climb_check([4.0], ListMG([grp('other', lim)])), lambda s: None)
        check(not lad.step(30 * 60, [], None) and lad.holding, 'лестница с отказавшими воротами остаётся на low')
    finally:
        os.environ.pop('SALAD_CEILING_DIR', None)


# ---------------------------------------------------------------- 3. весь драйвер run_probe: группы, тарифы, остановки
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class MG:
    def __init__(self):
        self.groups, self.log, self.started = {}, [], set()   # имя → тариф; log — создания по порядку

    def env_from_file(self):
        os.environ['SALAD_API_KEY'] = 'k'

    def ghcr_auth(self):
        return {'basic': {'username': 'u', 'password': 'p'}}

    def api(self, path, method='GET', body=None):
        if path == '' and method == 'GET':
            return 200, {'items': []}
        if path == '' and method == 'POST':
            self.groups[body['name']] = body['priority']
            self.log.append((body['name'], body['priority']))
            return 201, {}
        if method == 'GET':
            return (200, {'networking': {'dns': 'g.example'}}) if path[1:] in self.groups else (404, {})
        if path.endswith("/start"):
            self.started.add(path.split("/")[1])
        return 202, {}


class BR:
    """Машину дают только на тарифе из `have`."""
    def __init__(self, mg, have):
        self.mg, self.have, self.stops = mg, have, []

    def group_state(self, name):
        return 200, ('running' if name in self.mg.started and name not in self.stops else 'stopped'), 1

    def instances(self, name):
        if name in self.stops or self.mg.groups.get(name) not in self.have:
            return 200, []
        return 200, [{'id': 'inst-0123456789', 'state': 'running', 'started': True}]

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


def make_spec():
    def submit(gw, k, t):
        gw.call('POST', '/generate', {})
        return {'key': k, 'id': k, 't0': t}, {}
    return KD.Spec(prefix='kit-ladder', card='RTX X', model='m', jobs=['a'], build_body=lambda n, c, a: KD.group_body(n, 'img@sha256:1', 'low', c, 8000, {}, a, work_type='kit-test'),
                   submit=submit, poll=lambda gw, cur, t: ('done', {}), allow_no_worker_check=True, work_type='kit-test')


def spec_with_tier():
    """Боевые драйверы собирают тело с тарифом запуска (`a.tier`) — тут так же."""
    a = argparse.Namespace(image='x@sha256:1', suffix='t', tier='low', apply=True, cap=4.0, probe_cap=1.0, max_min=600, running_min=30, start_min=20, health_min=8, ready_min=30,
                           stall_min=5, stall_gb=0.05, job_min=0, out='', pull_guard=False)
    sp = make_spec()
    sp.build_body = lambda n, c, auth: KD.group_body(n, 'img@sha256:1', a.tier, c, 8000, {}, auth, work_type='kit-test')
    return a, sp


def drive(tmp, have, **kw):
    a, sp = spec_with_tier()
    a.out = os.path.join(tmp, 'out')
    for k, v in kw.items():
        setattr(a, k, v)
    clock, mg = Clock(), MG()
    br = BR(mg, have)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = KD.run_probe(a, mg, br, sp, gw_factory=lambda base, key: GW(), sleep=clock.sleep, clock=clock, slot_check=lambda: None,
                          image_check=lambda *x, **k: (True, 'ok', 1.0), ledger=lambda rec: None)
    summ = {}
    for name, _ in mg.log:
        p = os.path.join(a.out, f'summary-{name}.json')
        if os.path.exists(p):
            summ[name] = json.load(open(p))
    return rc, a, mg, br, summ, out.getvalue(), (clock.t - 1000.0) / 60.0


with tempfile.TemporaryDirectory() as tmp:
    rc, a, mg, br, summ, out, mins = drive(tmp, {'low'})
    check(rc == 0 and mg.log == [('kit-ladder-t', 'low')] and a.tier == 'low', f'машины на low есть → остаёмся на low ({rc}, {mg.log})')

with tempfile.TemporaryDirectory() as tmp:
    rc, a, mg, br, summ, out, mins = drive(tmp, {'medium'})
    check(rc == 0 and mg.log == [('kit-ladder-t', 'low'), ('kit-ladder-tm', 'medium')] and (a.tier, a.suffix) == ('medium', 'tm'), f'на low пусто → новая группа на medium, задание сделано ({rc}, {mg.log})')
    s0 = summ.get('kit-ladder-t', {})
    check(s0.get('stopped_by') == 'tier_wait' and s0.get('tier_up') == 'medium' and s0.get('stop_verified') and br.stops[0] == 'kit-ladder-t', f'прежняя группа погашена ДО новой ({s0.get("stopped_by")}, {br.stops})')
    check('Salad: на low нет машин 30 мин → medium, цена 0.2 → 0.3 долл./ч' in out, 'строка подъёма в журнале драйвера')
    check(summ.get('kit-ladder-tm', {}).get('price_usd_h') == 0.3 and 30 <= mins < 35, f'деньги считаются по цене medium; подъём через 30 мин ({mins:.1f} мин)')
    check(bool(KD.tier_refusal(TEST_PROF, 'medium')), 'после прогона право на medium снято: руками выше low нельзя')

with tempfile.TemporaryDirectory() as tmp:
    rc, a, mg, br, summ, out, mins = drive(tmp, {'high'})
    check(rc == 0 and [t for _, t in mg.log] == ['low', 'medium', 'high'] and mg.log[-1][0] == 'kit-ladder-th' and 60 <= mins < 70, f'low и medium пусты → high ({mg.log}, {mins:.1f} мин)')

with tempfile.TemporaryDirectory() as tmp:
    rc, a, mg, br, summ, out, mins = drive(tmp, set())
    s2 = summ.get('kit-ladder-th', {})
    check([t for _, t in mg.log] == ['low', 'medium', 'high'] and s2.get('stopped_by') == 'no_machine' and s2.get('stop_verified') and 'выше ступени нет — жду дальше на high' in out,
          f'нигде нет машин → на high ждём, не по «30 мин нода не выдана» ({s2.get("stopped_by")})')
    check(330 <= mins < 340 and len(br.stops) == 3, f'предел ожидания на верху: 30 + 30 + 270 мин, все группы погашены ({mins:.1f} мин, {br.stops})')

with tempfile.TemporaryDirectory() as tmp:
    rc, a, mg, br, summ, out, mins = drive(tmp, {'medium'}, probe_cap=0.049)
    check(mg.log == [('kit-ladder-t', 'low')] and a.tier == 'low' and 'на medium не поднимаюсь — потолок:' in out and summ.get('kit-ladder-t', {}).get('stopped_by') == 'no_machine',
          f'потолок денег пробы → не поднимаемся ({mg.log}, {summ.get("kit-ladder-t", {}).get("stopped_by")})')

with tempfile.TemporaryDirectory() as tmp:
    rc, a, mg, br, summ, out, mins = drive(tmp, {'medium'}, tier='medium')
    check(rc == 3 and not mg.log and 'только лестницей' in out, f'тариф medium руками → отказ до группы ({rc})')


# пульс драйвера для внешних часов ноды (node_clock, T-20261205-20): без машины — waiting, с выдачи — running
for have, expect in (({'medium'}, 'running'), (set(), 'waiting')):
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['NODE_CLOCK_MARK'] = os.path.join(tmp, 'mark')
        try:
            drive(tmp, have)
            got = open(os.environ['NODE_CLOCK_MARK']).read()
        finally:
            os.environ.pop('NODE_CLOCK_MARK', None)
        check(got.startswith(expect), f'run_probe пишет пульс часов ноды: машины {"выданы" if have else "нет"} → {expect} ({got[:30]})')


# ---------------------------------------------------------------- 4. свой цикл trellis_trial ходит по той же лестнице
sys.path.insert(0, os.path.join(HERE, 'trellis'))
import trellis_trial as T  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    seen, real_run = [], T.run

    def fake_run(a, MG_, BR_, ladder_base='', **kw):
        seen.append((a.tier, a.suffix, ladder_base))
        summ = {'stopped_by': 'tier_wait', 'tier_up': 'medium', 'stop_verified': True} if a.tier == 'low' else {'stopped_by': 'done', 'stop_verified': True}
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, f'summary-trial-{a.model}-{a.suffix}.json'), 'w') as f:
            json.dump(summ, f)
        return 0
    T.run = fake_run
    try:
        a = argparse.Namespace(model='trellis2', tier='low', suffix='s', out=tmp, apply=True)
        with contextlib.redirect_stdout(io.StringIO()):
            T.run_tiers(a, None, None)
    finally:
        T.run = real_run
    check(seen == [('low', 's', 's'), ('medium', 'sm', 's')] and bool(KD.tier_refusal(TEST_PROF, 'medium')), f'trellis_trial.run_tiers: low → medium новой группой, право потом снято ({seen})')


with tempfile.TemporaryDirectory() as tmp:
    seen, real_run = [], T.run

    def fake_oom(a, MG_, BR_, ladder_base='', **kw):
        seen.append((a.tier, a.suffix))
        if a.tier == 'low' and a.suffix == 's':
            summ = {'stopped_by': 'tier_wait', 'tier_up': 'medium', 'stop_verified': True}
        elif a.suffix == 'sm':
            summ = {'stopped_by': 'done', 'stop_verified': True, 'jobs': [{'sku': 'a:1', 'job_id': 'j', 'status': 'failed', 'error': 'CUDA out of memory'}]}
        else:
            summ = {'stopped_by': 'done', 'stop_verified': True, 'jobs': []}
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, f'summary-trial-{a.model}-{a.suffix}.json'), 'w') as f:
            json.dump(summ, f)
        return 0
    T.run = fake_oom
    try:
        a = argparse.Namespace(model='trellis2', tier='low', suffix='s', out=tmp, apply=True, cap=2.0, card=None, oom_retry=True, skus=['a:1'])
        with contextlib.redirect_stdout(io.StringIO()):
            T.run_auto(a, None, None)
    finally:
        T.run = real_run
    check(seen == [('low', 's'), ('medium', 'sm'), ('low', 'smr')], f'повтор по памяти после подъёма — снова с low, а не с отказом «medium руками» ({seen})')


# ---------------------------------------------------------------- 5. --stop-only гасит и ступени выше (драйвер убит внешним таймаутом после подъёма)
class StopBR:
    def __init__(self, codes):
        self.codes, self.stops = codes, []

    def group_state(self, name):
        code = self.codes.get(name, 404)
        return code, ('stopped' if code == 200 else None), ({} if code == 200 else None)

    def stop_and_verify(self, name):
        self.stops.append(name)
        return True


with contextlib.redirect_stdout(io.StringIO()):
    br = StopBR({'g-x': 200, 'g-xm': 200})
    ok_all = KD.stop_ladder(br, 'g-x')
    br2 = StopBR({'g-x': 200})
    ok_base = KD.stop_ladder(br2, 'g-x')
    br3 = StopBR({'g-x': 200, 'g-xh': 503})
    ok_unknown = KD.stop_ladder(br3, 'g-x')
check(ok_all and br.stops == ['g-x', 'g-xm'], f'--stop-only: гасим и группу ступени выше ({br.stops})')
check(ok_base and br2.stops == ['g-x'], f'ступеней нет (404) → только сама группа ({br2.stops})')
check(not ok_unknown and br3.stops == ['g-x'], 'состояние ступени не прочитано → остановка НЕ подтверждена')

sys.path.insert(0, os.path.join(HERE, 'stage'))
import stage_trial as ST  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    br = StopBR({f'{ST.PREFIX}-w0': 200, f'{ST.PREFIX}-w0m': 200})
    with contextlib.redirect_stdout(io.StringIO()):
        rc = ST.stop_only(argparse.Namespace(suffix='w0', warm_dir=tmp, warm_owner=''), br.stop_and_verify, br)
    check(rc == 0 and br.stops == [f'{ST.PREFIX}-w0', f'{ST.PREFIX}-w0m'], f'stage_trial --stop-only (его зовёт loop5) гасит и ступень выше ({br.stops})')

# ---------------------------------------------------------------- карты краски: только те, под которые собран растеризатор (13.12: на 4090 «Cuda error 209»)
import group_reuse as GR  # noqa: E402
sys.path.insert(0, os.path.join(HERE, 'trellis'))
import trellis_trial as TT  # noqa: E402

kraska = KD.resource_profile(TT.WORK_TYPES['pixal3d-tex'])
tolko = ['RTX 5090 (32 GB)', 'RTX 5090 D (32 GB)', 'RTX PRO 5000 (48 GB)']     # sm_120 и не меньше 32 ГБ (пик краски 30,6 ГБ) — T-20261220-salad-noch
check([kraska['card'], *kraska['card_fallbacks']] == tolko == kraska['cards_only'], f'краска pixal3d-tex: в профиле только карты sm_120 от 32 ГБ ({TT.WORK_TYPES["pixal3d-tex"]})')
check(all(TT.gpu_memory_gb(k) >= 32 for k in kraska['cards_only']), 'краска: ни одной карты меньше 32 ГБ (пик памяти карты 30,6 ГБ)')
check(kraska['memory_mb'] >= 4 * 1024 * (kraska['expect'] or {}).get('peak_rss_gb', 99), 'краска: ОЗУ группы не меньше 4 пиков замера')
for karta in ('RTX 4090 (24 GB)', 'RTX 5000 Ada (32 GB)', 'RTX 5080 (16 GB)'):
    check(KD.card_refusal(kraska, karta), f'краска: {karta} — отказ до группы')
    check(any('cards_only' in x for x in KD.profile_problems({**kraska, 'card_fallbacks': [karta]})), f'краска: {karta} запасной в профиле — профиль негоден')
# все карты в одну группу (gruppa_vse_karty): основная карта профиля — с запасными, названная руками другая — одна, без флага — одна (как прежде)
check(KD.zapasnye_v_gruppu(kraska, 'RTX 5090 (32 GB)') == ['RTX 5090 D (32 GB)', 'RTX PRO 5000 (48 GB)'], 'краска: группа на 5090 просит и 5090 D, и PRO 5000')
check(KD.zapasnye_v_gruppu(kraska, 'RTX PRO 5000 (48 GB)') == [], 'краска: названная руками запасная карта идёт одна')
check(KD.zapasnye_v_gruppu({**kraska, 'gruppa_vse_karty': False}, 'RTX 5090 (32 GB)') == [], 'без флага запасные в группу не идут')
check(KD.zapasnye_v_gruppu(KD.resource_profile('trellis_shape'), 'RTX 5060 Ti (16 GB)') == [], 'форма trellis_shape (выбор карты по памяти): одна карта, как прежде')
check(any('gruppa_vse_karty' in x for x in KD.profile_problems({**KD.resource_profile('trellis_shape'), 'gruppa_vse_karty': True})), 'все карты сразу + card_rule — профиль негоден')
_card0 = dict(TT.CARD)
TT.CARD.update(class_name='RTX 5090 (32 GB)', class_id='c5090', extra=[('RTX 5090 D (32 GB)', 'c5090d'), ('RTX PRO 5000 (48 GB)', 'cpro5000')])
telo_k = TT.build_body('trial-x', 'img', 'low', 'pixal3d-tex', '', 'note', {})
check(telo_k['container']['resources']['gpu_classes'] == ['c5090', 'c5090d', 'cpro5000'], f'краска: тело группы — все три класса ({telo_k["container"]["resources"]["gpu_classes"]})')
check(telo_k['container']['resources']['memory'] == kraska['memory_mb'], 'краска: ОЗУ тела — из профиля')
TT.CARD['extra'] = []
check(TT.build_body('trial-x', 'img', 'low', 'pixal3d-tex', '', 'note', {})['container']['resources']['gpu_classes'] == ['c5090'], 'без запасных — один класс, как прежде')
TT.CARD.clear()
TT.CARD.update(_card0)
gruppa = {'name': 'trial-x', 'current_state': {'status': 'stopped'}, 'container': {'image': 'i', 'resources': {'cpu': 8, 'gpu_classes': ['c5090', 'c4090']}}}
telo = {'container': {'image': 'i', 'resources': {'cpu': 8, 'gpu_classes': ['c5090']}}}
check(GR.unsuitable(gruppa, telo, 0.0, named=True) is None, 'прочие пути: названную группу с добавленными классами берём, как раньше')
check(GR.unsuitable(gruppa, telo, 0.0, named=True, strogo=True), 'краска: названную группу с лишней 4090 не берём')
gruppa['container']['resources']['gpu_classes'] = ['c5090']
check(GR.unsuitable(gruppa, telo, 0.0, named=True, strogo=True) is None, 'краска: группа с одной 5090 годится')


# ---------------------------------------------------------------- боевые правила: только low (владелец TG 5947)
KD.resources_path = _BOEVYE
KD.revoke_tiers()
check(KD.ladder_rules() == (['low'], 30.0, 240.0), f'боевые правила: одна ступень low ({KD.ladder_rules()})')
for _t in ('medium', 'high', 'batch'):
    check('TG 5947' in (KD.tier_forbidden(_t) or ''), f'{_t}: отказ с причиной ({KD.tier_forbidden(_t)})')
    try:
        KD.tier_arg(_t)
        check(False, f'--tier {_t}: принят')
    except argparse.ArgumentTypeError as e:
        check('только low' in str(e), f'--tier {_t}: отказ разбора с причиной')
KD.grant_tier('medium')
check(bool(KD.tier_refusal({'tier': 'low'}, 'medium')), 'даже с правом лестницы medium — отказ')
KD.revoke_tiers()

lad, log, asked = ladder('low')
check(not lad.step(60 * 60, [], None) and lad.tier == 'low' and lad.to is None and not asked and lad.holding and not lad.give_up,
      f'нет машин 60 мин → тариф остаётся low, подъёма не просим ({log})')
check(any(KD.DIRECTOR_MARK in x and 'TG 5947' in x for x in log), 'директору одна строка: тариф не поднимаем')
check(not lad.step(271 * 60, [], None) and lad.give_up and 'гашу' in log[-1], f'машин нет дольше предела → группу гасим ({log[-1]})')


class GroupsMG:
    def __init__(self, groups):
        self.groups = groups

    def api(self, path='', method='GET', body=None):
        if path == '':
            return 200, {'items': self.groups}
        return 200, {'replicas': 1}


import salad_ceiling as SC  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    mg = GroupsMG([{'name': 'staraya-h', 'priority': 'high', 'current_state': {'status': 'stopped'}},
                   {'name': 'nasha', 'priority': 'low', 'current_state': {'status': 'stopped'}}])
    ok_h, why_h = SC.admit(mg, 'staraya-h', None, d=tmp)
    ok_l, why_l = SC.admit(mg, 'nasha', None, d=tmp)
    check(not ok_h and 'TG 5947' in why_h, f'/start старой группы на high — отказ ({why_h})')
    check(ok_l, f'/start группы на low проходит ({why_l})')

RM = json.load(open(KD.groups_rules_path(), encoding='utf-8'))['render_machine']   # живая служба: тариф её блока без слова владельца не меняем
with tempfile.TemporaryDirectory() as tmp:
    mg = GroupsMG([{'name': RM['group'], 'priority': RM['tier'], 'current_state': {'status': 'stopped'}}])
    ok_r, why_r = SC.admit(mg, RM['group'], None, d=tmp)
    check(ok_r, f'рендер-машина не подпадает под low-only: {RM["group"]} на {RM["tier"]} стартует (владелец TG 5977; {why_r})')
check(KD.group_tier_forbidden(RM['group'], RM['tier']) is None and bool(KD.group_tier_forbidden('chuzhaya', 'high'))
      and bool(KD.group_tier_forbidden(RM['group'], 'batch')), 'исключение — только её группа и только её тариф')
rm_posts = []


class RenderMG:
    def api(self, path='', method='GET', body=None):
        rm_posts.append(method)
        return 201, {}


code, _resp, _ = KD.api_retry(RenderMG(), '', 'POST', {'name': RM['group'], 'priority': RM['tier'], 'container': {'priority': RM['tier']}}, RM['group'], lambda *a: None)
check(code == 201 and rm_posts == ['POST'], f'рендер-машина не подпадает под low-only: создание её группы уходит в Salad ({code}, {rm_posts})')

posts = []


class PostMG:
    def api(self, path='', method='GET', body=None):
        posts.append((method, path))
        return 201, {}


code, resp, _ = KD.api_retry(PostMG(), '', 'POST', {'name': 'x', 'priority': 'medium', 'container': {'priority': 'medium'}}, 'x', lambda *a: None)
check(code == KD.CEILING_REFUSED and 'TG 5947' in resp['detail'] and not posts, f'создание группы на medium в Salad не уходит ({code}, {posts})')

print('\nFAILS:', FAILS or 'нет')
sys.exit(1 if FAILS else 0)
