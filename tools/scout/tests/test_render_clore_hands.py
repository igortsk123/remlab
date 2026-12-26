#!/usr/bin/env python3
"""Clore второй площадкой: руки (clore_render) и отметка контроллера (render_machine.clore_step). Подменные API и ssh — без сети, GPU и денег."""
import json
import os
import sys
import tempfile

SCOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_render_clore_hands')

tmp = tempfile.TemporaryDirectory()
os.environ['RENDER_MACHINE_DIR'] = os.path.join(tmp.name, 'controller')
sys.path.insert(0, os.path.join(SCOUT, 'render_gpu'))
import clore_render as CR  # noqa: E402
import render_machine as RM  # noqa: E402

RULES = json.load(open(os.path.join(SCOUT, 'rules', 'salad-groups.json'), encoding='utf-8'))['render_machine']
CL = {**RULES['clore'], 'enabled': True}
NOW = 1_800_000_000.0
SERVER = {'id': 7, 'allowed_coins': ['USD-Blockchain'], 'price': {'on_demand': {'USD-Blockchain': 9.6}}}


class Fake:
    """API Clore в памяти. Ответ create_order без номера — как настоящий."""

    def __init__(self):
        self.orders, self.calls, self.cancel_fails, self.before_create, self.extend_fails = [], [], 0, None, 0

    def wallets(self):
        return {'USD-Blockchain': 15.0}

    def my_orders(self):
        return [dict(o) for o in self.orders]

    def create_order(self, body):
        self.calls.append('create')
        if self.before_create:
            self.before_create()
        self.orders.append({'id': 900 + len(self.calls), 'si': body['renting_server'], 'ct': NOW, 'pub_cluster': ['h'], 'tcp_ports': ['22:4022']})
        return {'code': 0}

    def set_order_hours(self, oid, hours):
        self.calls.append(f'extend {oid} {hours}')
        if self.extend_fails:
            self.extend_fails -= 1
            raise CR.CA.CloreError('rental_hours_exceeds_mrl')
        return {'code': 0}

    def cancel_order(self, oid, prichina=None):
        self.calls.append(f'cancel {oid}')
        if self.cancel_fails:
            self.cancel_fails -= 1
            raise CR.CA.CloreError('boom')
        self.orders = [o for o in self.orders if o['id'] != oid]
        return {'code': 0}


class SSH:
    log: list = []
    up = True

    def __init__(self, host, port, known_hosts, key=None):
        pass

    def run(self, cmd, stdin=None, timeout=0):
        SSH.log.append((cmd, stdin))
        return (0, 'ok') if SSH.up else (255, 'Connection refused')


class Hands(CR.Hands):
    def choose(self, cr):
        return SERVER


def setup(name):
    SSH.log, SSH.up = [], True
    fake = Fake()
    hands = Hands(os.path.join(tmp.name, name), client=fake, ssh=SSH, pub='ssh-ed25519 AAA', sleep=lambda s: None)
    got = {'marks': {}, 'salad_stopped': 0, 'alerts': [], 'saved': []}
    io = {'salad_ready': False, 'image': 'img', 'ready': lambda tag: got['marks'].get(tag), 'ready_stale_s': 120, 'silent_s': 180,
          'env': lambda tag: {'MESH_SINK_TOKEN': 'SEKRET', 'JOB_FILE': 'job-clore.json', 'READY_NAME': f'ready-{tag}.json'},
          'stop_salad': lambda: got.update(salad_stopped=got['salad_stopped'] + 1), 'save': lambda s: got['saved'].append(json.loads(json.dumps(s))),
          'say': lambda *a: None, 'alert': got['alerts'].append, 'day_of': RM.london_date}
    return fake, hands, got, io


def box(s=None, waiting=True, now=NOW):
    return {'clore': s or {}, 'order_busy_until': now + 300 if waiting else 0, 'order_at': now if waiting else 0, 'busy_until': 0}


def test_disabled_touches_nothing():
    fake, hands, got, io = setup('off')
    assert not CR.needed(RULES['clore'], box(), NOW), 'выключено по умолчанию'
    CR.tick(hands, box(), RULES['clore'], NOW, io)
    assert fake.calls == [] and SSH.log == []


def test_order_start_race_won():
    fake, hands, got, io = setup('win')
    SSH.up = False
    fake.before_create = lambda: got['saved'] or (_ for _ in ()).throw(AssertionError('намерение не записано до денег'))
    s = CR.tick(hands, box(), CL, NOW, io)
    (o,) = s['orders']
    assert o['order_id'] == 901 and o['server'] == 7 and o['price_h'] == 0.4 and not o.get('started')
    assert got['saved'][0]['orders'][0]['server'] == 7

    s = CR.tick(hands, box(s), CL, NOW + 60, io)                 # ssh ещё не пускает
    assert not s['orders'][0].get('started') and got['salad_stopped'] == 0

    SSH.up, SSH.log = True, []
    s = CR.tick(hands, box(s), CL, NOW + 120, io)
    assert s['orders'][0]['started']
    assert [c for c, _ in SSH.log if c.startswith('cat >')] == [f'cat > {d}' for _, d in CR.FILES]
    assert all(os.path.isfile(os.path.join(CR.HERE, n)) for n, _ in CR.FILES)
    assert not any('SEKRET' in c for c, _ in SSH.log), 'токен только во входе, не в команде'
    script = SSH.log[-1][1].decode()
    assert 'export MESH_SINK_TOKEN=SEKRET' in script and 'export JOB_FILE=job-clore.json' in script and 'bash boot.sh' in script
    last = script.rstrip().splitlines()[-1]
    assert last.startswith('setsid nohup bash boot.sh') and last.endswith('< /dev/null &') and '&&' not in last, 'в фон — только установка'
    boot = open(os.path.join(CR.HERE, 'clore_boot.sh'), encoding='utf-8').read()
    assert boot.rstrip().endswith('-u render_worker.py') and 'sha256sum -c' in boot

    got['marks'][o['tag']] = {'ready': True, 'ts': NOW + 170, 'caps': {'frames': ['png', 'jpg'], 'masks': 1}}
    s = CR.tick(hands, box(s), CL, NOW + 180, io)
    assert got['salad_stopped'] == 1 and s['orders'][0]['ready_at'] == NOW + 180 and len(fake.orders) == 1
    assert s['orders'][0]['caps'] == {'frames': ['png', 'jpg'], 'masks': 1}, 'что умеет воркер Clore — в записи заказа'

    s = CR.tick(hands, box(s), CL, NOW + 400, io)                # отметка замолчала дольше silent_s
    assert s['orders'] == [] and fake.orders == [] and CR.ledger_rows(hands.state_dir)[-1]['why'] == 'silent'


def test_second_start_does_not_launch_twice():
    fake, hands, got, io = setup('twice')
    fake.orders.append({'id': 5, 'si': 7, 'ct': NOW, 'pub_cluster': ['h'], 'tcp_ports': ['22:4022']})

    class Started(SSH):
        def run(self, cmd, stdin=None, timeout=0):
            SSH.log.append((cmd, stdin))
            return 0, 'UZHE'

    hands.ssh = Started
    assert hands.start_worker({'tag': 't', 'order_id': 5}, {}) == '' and len(SSH.log) == 1


def test_ready_mark_passes_a_nearly_full_receiver():
    sys.path.insert(0, os.path.join(SCOUT, 'salad'))
    import receiver as RC
    name = CR.ready_name('render-1797276576-12')
    assert RC.is_machine_mark(RULES['sink_prefix'], name, 400), 'иначе при малом месте 507 и машина «не прогревается» никогда'
    assert not RC.is_machine_mark(RULES['sink_prefix'], 'ready-render-1.json', 400)


def test_salad_first_cancels_clore():
    fake, hands, got, io = setup('lose')
    s = CR.tick(hands, box(), CL, NOW, io)
    io['salad_ready'] = True
    s = CR.tick(hands, box(s), CL, NOW + 60, io)
    assert s['orders'] == [] and fake.orders == [] and got['salad_stopped'] == 0
    (row,) = CR.ledger_rows(hands.state_dir)
    assert row['why'] == 'race_lost' and 0 < row['usd'] < 0.05


def test_cancel_failure_is_retried():
    fake, hands, got, io = setup('stuck')
    s = CR.tick(hands, box(), CL, NOW, io)
    io['salad_ready'], fake.cancel_fails = True, 1
    s = CR.tick(hands, box(s), CL, NOW + 60, io)
    assert s['orders'] == [] and s['stuck'] and got['alerts'] and fake.orders
    assert CR.needed({**CL, 'enabled': False}, {'clore': s}, NOW), 'несъёмный хвост ведём и при выключенной площадке'
    s = CR.tick(hands, box(s, waiting=False), {**CL, 'enabled': False}, NOW + 120, io)
    assert not s.get('stuck') and fake.orders == []


def test_order_without_number_is_not_cancelled_blind():
    fake, hands, got, io = setup('lost')
    real = fake.create_order

    def broken(body):
        real(body)
        raise CR.CA.CloreError('ответ не дошёл')

    fake.create_order = broken
    chuzhoy = {'id': 500, 'si': 7, 'ct': NOW - 30}
    fake.orders.append(chuzhoy)
    s = CR.tick(hands, box(), CL, NOW, io)
    assert s['orders'] == [] and len(fake.orders) == 2 and not any(c.startswith('cancel') for c in fake.calls), 'без номера не снимаем'
    assert s['stuck'] and len(got['alerts']) == 1 and '❗' in got['alerts'][0]
    s = CR.tick(hands, box(s, waiting=False), CL, NOW + 60, io)
    assert s['stuck'] and len(got['alerts']) == 1, 'зовём человека один раз'
    fake.orders = [chuzhoy]                                       # человек снял (или Clore закрыл сам)
    s = CR.tick(hands, box(s, waiting=False), CL, NOW + 120, io)
    assert not s.get('stuck') and fake.orders == [chuzhoy]


def test_crash_before_number_saved_touches_no_machine():
    fake, hands, got, io = setup('crash')
    fake.orders.append({'id': 600, 'si': 7, 'ct': NOW, 'pub_cluster': ['h'], 'tcp_ports': ['22:4022']})
    half = {'seq': 1, 'orders': [{'tag': 'render-1-1', 'ordered_at': NOW, 'ready_at': None, 'lease_until': None, 'server': 7, 't0': NOW, 'was': []}]}
    s = CR.tick(hands, box(half, waiting=False), CL, NOW + 60, io)
    assert s['orders'] == [] and s['stuck'] and SSH.log == [] and not fake.calls and got['alerts']


def test_off_cancels_all():
    fake, hands, got, io = setup('manual')
    s = CR.tick(hands, box(), CL, NOW, io)
    s = CR.off(hands, box(s), CL, NOW + 120, io)
    assert s['orders'] == [] and fake.orders == [] and CR.ledger_rows(hands.state_dir)[-1]['why'] == 'off'


def test_order_marks_and_controller_step():
    now = 1000.0
    with RM.Box() as b:
        b.state = RM.new_state()
        b.save()
    RM.pulse(600, now=now)
    with RM.Box() as b:
        assert b.state['busy_until'] == 1600 and not b.state.get('order_busy_until'), 'обычный пульс — не заказ человека'
    RM.pulse(600, now=now, kind='order')
    with RM.Box() as b:
        assert b.state['order_busy_until'] == 1600 and b.state['order_at'] == now
    RM.pulse(0, now=now + 5, kind='order')
    with RM.Box() as b:
        assert b.state['order_busy_until'] == 0 and b.state['order_at'] == now, 'конец задания: ждать нечего, а время заказа остаётся'
    assert RM.clore_step(RULES) == '', 'выключатель выкл и заказов нет — площадки нет'


def test_off_command_cancels_clore_first_and_forgets_waiting():
    seen = []
    keep = RM.clore_step, RM.Salad, RM.observe, RM.retire_previous
    RM.clore_step = lambda rules, salad_ready=False, off=False: seen.append(off) or ''
    RM.Salad = lambda rules: object()
    RM.observe = lambda sal, rules, with_ready=True: {'status': None, 'price': 0.0}
    RM.retire_previous = lambda *a: True
    try:
        RM.pulse(600, kind='order')
        RM.cmd_off(type('A', (), {'by': 'owner', 'lang': 'ru'})(), RULES)
        assert seen == [True]
        with RM.Box() as b:
            assert b.state['order_busy_until'] == 0
    finally:
        RM.clore_step, RM.Salad, RM.observe, RM.retire_previous = keep


def test_controller_step_enabled_runs_tick():
    seen = {}
    keep = CR.tick, CR.Hands, RM.Salad
    CR.Hands = lambda state_dir: None
    CR.tick = lambda hands, bx, cr, now, io: seen.update(io=io, env=io['env']('t1')) or {'seq': 1, 'orders': [{'tag': 't1', 'order_id': 5}]}
    RM.Salad = lambda rules: type('S', (), {'sink_env': lambda self: {'MESH_SINK_URL': 'u', 'MESH_SINK_TOKEN': 'k'}})()
    try:
        RM.pulse(600, kind='order')
        assert RM.clore_step({**RULES, 'clore': CL}) == ' clore=[5]'
        with RM.Box() as b:
            assert b.state['clore']['orders'][0]['order_id'] == 5
        assert seen['env']['READY_NAME'] == CR.ready_name('t1') and seen['env']['JOB_FILE'] == 'job-clore.json' and seen['env']['MESH_SINK_URL'] == 'u'
    finally:
        CR.tick, CR.Hands, RM.Salad = keep


def _live(name):
    """Заказ Clore в готовом виде: заказан NOW, воркер ответил на NOW+180."""
    fake, hands, got, io = setup(name)
    s = CR.tick(hands, box(), CL, NOW, io)
    s = CR.tick(hands, box(s), CL, NOW + 60, io)
    got['marks'][s['orders'][0]['tag']] = {'ready': True, 'ts': NOW + 170, 'caps': {}}
    s = CR.tick(hands, box(s), CL, NOW + 180, io)
    assert s['orders'][0]['ready_at'] == NOW + 180
    return fake, hands, got, io, s


def _fresh(got, s, t):
    """Воркер Clore жив: отметка готовности свежая на момент t."""
    for o in s['orders']:
        got['marks'][o['tag']] = {'ready': True, 'ts': t - 10, 'caps': {}}


def _bx(s, order_at, busy_until=0, waiting=False):
    return {'clore': s, 'order_at': order_at, 'order_busy_until': order_at + 300 if waiting else 0, 'busy_until': busy_until}


def test_new_order_extends_the_same_clore_order_without_restart():
    fake, hands, got, io, s = _live('extend')
    oid = s['orders'][0]['order_id']
    assert s['orders'][0]['paid_h'] == CL['rental_hours'] == 2
    late = NOW + 100 * 60                                            # новый заказ человека в 1:40: конец = 2:40, оплачено 2 ч → нужно 3
    _fresh(got, s, late)
    s = CR.tick(hands, _bx(s, late, waiting=True), CL, late, io)
    assert f'extend {oid} 3' in fake.calls and s['orders'][0]['paid_h'] == 3 and s['orders'][0]['order_id'] == oid
    assert s['orders'][0]['lease_until'] == late + 60 * 60
    assert fake.calls.count('create') == 1 and not any(c.startswith('cancel') for c in fake.calls), 'машина та же: без нового заказа и без снятия'
    assert len(SSH.log) and [c for c, _ in SSH.log].count('nvidia-smi -L > /dev/null && mkdir -p /app /data/flat3d && if test -e /app/started; then echo UZHE; fi') == 1, 'воркер не запускали заново'


def test_extend_refused_by_clore_keeps_the_paid_end():
    fake, hands, got, io, s = _live('extend-no')
    fake.extend_fails = 1
    late = NOW + 100 * 60
    _fresh(got, s, late)
    s = CR.tick(hands, _bx(s, late, waiting=True), CL, late, io)
    o = s['orders'][0]
    assert o['paid_h'] == 2 and o['lease_until'] == o['ordered_at'] + 2 * 3600, 'не продлилось — конец не уходит за оплаченное'


def test_idle_hour_after_last_order_releases_the_machine():
    fake, hands, got, io, s = _live('idle')
    last = NOW + 40 * 60
    _fresh(got, s, last + 59 * 60)
    s = CR.tick(hands, _bx(s, last), CL, last + 59 * 60, io)         # 59 мин после последнего заказа — ещё держим
    assert len(s['orders']) == 1
    _fresh(got, s, last + 61 * 60)
    s = CR.tick(hands, _bx(s, last), CL, last + 61 * 60, io)
    assert s['orders'] == [] and fake.orders == [] and CR.ledger_rows(hands.state_dir)[-1]['why'] == 'idle'


def test_nobody_waits_cancels_the_booting_machine_at_once():
    fake, hands, got, io = setup('nowaiter')
    s = CR.tick(hands, box(), CL, NOW, io)
    assert fake.orders
    s = CR.tick(hands, box(s, waiting=False), CL, NOW + 60, io)
    assert s['orders'] == [] and fake.orders == [] and CR.ledger_rows(hands.state_dir)[-1]['why'] == 'no_waiter'


def test_stuck_order_blocks_a_new_one_and_costs_money():
    fake, hands, got, io = setup('stuck2')
    s = CR.tick(hands, box(), CL, NOW, io)
    io['salad_ready'], fake.cancel_fails = True, 5
    s = CR.tick(hands, box(s), CL, NOW + 60, io)
    assert s['stuck'] and s['stuck'][0]['stuck_at'] == NOW + 60
    io['salad_ready'] = False
    creates = fake.calls.count('create')
    s = CR.tick(hands, box(s, now=NOW + 180), CL, NOW + 180, io)
    assert fake.calls.count('create') == creates, 'пока заказ не снят, новый не берём'
    hour, day = CR.spent(hands.state_dir, [], CL, NOW + 180 + 3600, RM.london_date, s['stuck'])
    assert hour >= 0.4 * 59 / 60, 'неснятый заказ платный: его минуты считаются в потолки'


def test_race_winner_is_by_time_not_by_check_order():
    fake, hands, got, io = setup('byts')
    s = CR.tick(hands, box(), CL, NOW, io)
    tag = s['orders'][0]['tag']
    s = CR.tick(hands, box(s), CL, NOW + 60, io)                     # воркер на заказе запущен, отметки ещё нет
    io.update(salad_ready=True, salad_seen=NOW + 100, salad_mark=NOW + 95)
    got['marks'][tag] = {'ready': True, 'ts': NOW + 55, 'caps': {}}
    s = CR.tick(hands, box(s), CL, NOW + 120, io)                    # в одну отметку готовы оба; у Clore отметка раньше
    assert s['race']['winner'] == tag and got['salad_stopped'] == 1 and len(fake.orders) == 1, 'отметка Clore раньше: Salad гасим, Clore остаётся'
    assert s['orders'][0]['ready_at']


def test_strict_white_list_has_no_quarantine_fallback():
    import clore_driver as D
    papka = os.path.join(tmp.name, 'spiski')
    os.makedirs(papka, exist_ok=True)
    for name, body in (('belyj-spisok.txt', '9\t1\tok\t1\n'), ('karantin-spisok.txt', '9\t1\tплохо\t1\n'), ('chernyj-spisok.txt', '')):
        open(os.path.join(papka, name), 'w', encoding='utf-8').write(body)
    servers = [{'id': 9}, {'id': 4}]
    keep = D.CA.podhodyat, D.CA.cena_v_sutki
    D.CA.podhodyat, D.CA.cena_v_sutki = (lambda sv, **kw: list(sv)), (lambda s: 9.6)
    try:
        assert D.vybrat_server(servers, papka=papka, tolko_belye=True) is None, 'белый, но в карантине: не берём, чистых белых нет'
        assert D.vybrat_server(servers, papka=papka, tolko_belye=False)['id'] in (9, 4), 'без строгости прежнее поведение (карантин — запасной вход)'
        open(os.path.join(papka, 'karantin-spisok.txt'), 'w', encoding='utf-8').write('')
        assert D.vybrat_server(servers, papka=papka, tolko_belye=True)['id'] == 9, 'чистый белый — берём, небелый 4 — нет'
    finally:
        D.CA.podhodyat, D.CA.cena_v_sutki = keep


def test_clore_api_extend_posts_total_hours():
    seen = []
    c = CR.CA.Clore.__new__(CR.CA.Clore)
    c.call = lambda method, path, body=None, **kw: seen.append((method, path, body)) or {'code': 0}
    c.set_order_hours(77, 3)
    assert seen == [('POST', 'set_order_auto_renew', {'order_id': 77, 'rental_hours': 3})]


if __name__ == '__main__':
    bad = 0
    for name in [n for n in dir() if n.startswith('test_')]:
        try:
            globals()[name]()
            print('ok  ', name)
        except Exception as e:  # noqa: BLE001
            bad += 1
            print('FAIL', name, type(e).__name__, str(e)[:300])
    print(f'test_render_clore_hands: провалов {bad}')
    sys.exit(1 if bad else 0)
