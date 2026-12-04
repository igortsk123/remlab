"""Пересчёты на Salad (tools/ops/salad_recount.py + воркер) без сети, денег и Salad: разбор задания, приём ответа машины, сверка итогов, контрольный лист,
гашение при любом выходе. Воркер настоящий (Engine), «машина» и шлюз — подставные; один тест гоняет всё по настоящему HTTP на localhost.
  python -m pytest tools/ops/tests/test_salad_recount.py -q"""
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tarfile
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.dirname(HERE)
sys.path.insert(0, OPS)
import salad_recount as SR  # noqa: E402
import salad_recount_worker as W  # noqa: E402

CALC = """import json, os, sys
d = json.load(open(sys.argv[1]))
out = sys.argv[3] + d['out']
if d.get('fail'):
    sys.exit('нарочно')
os.makedirs(out, exist_ok=True)
bylo = len(os.listdir(out))
x = open(sys.argv[3] + d['in']).read()
open(out + '/res.txt', 'w').write(x.upper() + sys.argv[2] + os.environ.get('SDVIG', '') + str(bylo))
json.dump({'sek': os.getpid(), 'log': ['шаг за %d мс' % os.getpid()], 'n': len(x)}, open(out + '/a.json', 'w'))
open(out + '/vhod.pkl', 'wb').write(b'pickle')
"""


def mk_spec(tmp, n=4):
    """Задание на n «листов»: вход — файл, расчёт — переводит в верхний регистр; эталон контроля посчитан «локально» (в ref/)."""
    src, ref = tmp / 'src', tmp / 'ref'
    src.mkdir()
    runner = src / 'calc.py'
    runner.write_text(CALC, encoding='utf-8')
    jobs = []
    for i in range(n):
        f = src / f'in{i}.txt'
        f.write_text(f'list{i}', encoding='utf-8')
        out = str(tmp / 'rabota' / f's{i}')
        jobs.append({'id': f's{i}', 'files': [str(f)], 'data': {'in': str(f), 'out': out}, 'args': {'arg': 'q0'}, 'outputs': [out], 'weight': i})
    spec = {'sha': 'abc1234', 'code_paths': ['tools'], 'code_dir': str(tmp / 'kod'), 'common_files': [str(runner)],
            'cmd': ['python', str(runner), '{data}', '{arg}', '{root}'], 'ignore_keys': ['sek'], 'time_text_keys': ['log'], 'control': 's1', 'control_ref': str(ref), 'jobs': jobs}
    d = SR.under(str(ref), jobs[1]['outputs'][0])
    os.makedirs(d)
    open(d + '/res.txt', 'w').write('LIST1q00')
    json.dump({'sek': 1, 'log': ['шаг за 7 мс'], 'n': 5}, open(d + '/a.json', 'w'))
    path = tmp / 'spec.json'
    path.write_text(json.dumps(spec), encoding='utf-8')
    return SR.load_spec(str(path)), str(path)


def code_of(spec):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz'):
        pass
    import base64
    body = SR.code_body(spec, base64.b64encode(buf.getvalue()).decode())
    # на подставной машине cmd и общие файлы лежат под её корнем
    body['cmd'] = ['python', '{root}' + spec['common_files'][0], '{data}', '{arg}', '{root}']
    return body


def wait_done(engine, jid, timeout=30):
    t0 = time.time()
    while engine.jobs[jid]['status'] not in ('done', 'failed'):
        assert time.time() - t0 < timeout, 'задание не досчиталось'
        time.sleep(0.02)
    return engine.jobs[jid]


class Gw:
    """Шлюз к настоящему Engine без HTTP: ответы и задания — через JSON, как по сети."""

    def __init__(self, engine):
        self.engine = engine

    def call(self, method, path, body=None, timeout=0, raw=False):
        body = json.loads(json.dumps(body)) if body is not None else None
        code, obj = self.engine.handle(method, path, body) or (404, {})
        if isinstance(obj, bytes):
            return code, obj
        return code, json.loads(json.dumps(obj))


class Cloud:
    def __init__(self, tmp, procs=2, env=None):
        self.tmp, self.procs, self.env = tmp, procs, env or {}
        self.engines, self.log, self.alive, self.refuse, self.boom, self.unstoppable = {}, [], {}, set(), set(), set()
        self.n = 0
        self.clock = time.time

    def machine(self, name):
        self.n += 1
        work = self.tmp / f'm{self.n}'
        (work / 'work').mkdir(parents=True)
        e = W.Engine(str(work / 'root'), self.procs, work=str(work / 'work'))
        shift = self.env.get(name)
        if shift:
            real = e.set_code
            e.set_code = lambda body: real({**body, 'env': {**body['env'], 'SDVIG': shift}})
        self.engines[name] = e
        return e

    def create(self, name):
        self.log.append(('create', name))
        if name in self.boom:
            raise RuntimeError('сеть упала на создании')
        if name in self.refuse:
            return False, 'нет мощностей', 0.0
        self.machine(name)
        return True, '', self.clock()

    def gateway(self, name):
        cloud = self

        class G:
            def call(self, *a, **kw):
                return Gw(cloud.engines[name]).call(*a, **kw)
        return G()

    def running(self, name):
        seq = self.alive.get(name)
        if not seq:
            return True
        what = seq.pop(0)
        if what == 'новая':
            self.machine(name)
            return True
        if isinstance(what, BaseException):
            raise what
        return what

    def request_stop(self, name):
        self.log.append(('request_stop', name))

    def stop(self, name):
        self.log.append(('stop', name))
        return name not in self.unstoppable

    def beat(self, name):
        pass

    def stopped(self):
        return {n for what, n in self.log if what == 'stop'}


def mk_run(spec, cloud, tmp, **kw):
    kw.setdefault('tick_s', 0.02)
    kw.setdefault('say', lambda *a: None)
    return SR.Run(spec, cloud, str(tmp / 'out'), code_of(spec), **kw)


def got(tmp, spec, i):
    return open(SR.under(str(tmp / 'out'), spec['jobs'][i]['outputs'][0]) + '/res.txt', encoding='utf-8').read()


# ---------------------------------------------------------------- разбор задания
def test_zadanie_godnoe(tmp_path):
    spec, path = mk_spec(tmp_path)
    assert SR.spec_problems(spec) == []
    assert SR.main(['check', '--spec', path]) == 0


@pytest.mark.parametrize('portit, slovo', [
    (lambda s: s.pop('cmd'), 'нет поля «cmd»'),
    (lambda s: s['jobs'][0].update(files=['/net/takogo']), 'нет входа'),
    (lambda s: s['jobs'][0].update(outputs=[]), 'нет outputs'),
    (lambda s: s['jobs'][0].update(outputs=['otn/put']), 'не абсолютный'),
    (lambda s: s['jobs'][0].update(outputs=['/a/../etc']), 'не абсолютный'),
    (lambda s: s['jobs'][0].update(outputs=s['jobs'][2]['outputs']), 'занят заданием'),
    (lambda s: s['jobs'][0].update(id='_control-s1'), 'негоден'),
    (lambda s: s['jobs'][0].update(id='a/b'), 'негоден'),
    (lambda s: s['jobs'][0].update(id='s1'), 'повторяющиеся'),
    (lambda s: s['jobs'][0].update(outputs=[os.path.dirname(s['jobs'][0]['files'][0])]), 'внутри выхода'),
    (lambda s: s.update(control='net'), 'нет задания'),
    (lambda s: s.update(control='s0'), 'нет локального эталона'),
    (lambda s: s.update(common_files=['/net/takogo']), 'common_files'),
])
def test_zadanie_negodnoe(tmp_path, portit, slovo):
    spec, _ = mk_spec(tmp_path)
    portit(spec)
    assert any(slovo in x for x in SR.spec_problems(spec)), SR.spec_problems(spec)


def test_negodnoe_zadanie_ne_dohodit_do_mashin(tmp_path):
    spec, path = mk_spec(tmp_path)
    spec['jobs'][0]['files'] = ['/net/takogo']
    open(path, 'w').write(json.dumps(spec))
    assert SR.main(['run', '--spec', path, '--out', str(tmp_path / 'out'), '--image', 'x', '--groups', '5', '--cap', '1', '--apply']) == 2
    assert not (tmp_path / 'out').exists()


def test_kod_po_sha(tmp_path):
    repo = tmp_path / 'repo'
    (repo / 'tools').mkdir(parents=True)
    git = ['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t']
    (repo / 'tools' / 'k.py').write_text('V = 1\n')
    for cmd in (['init', '-q'], ['add', '-A'], ['commit', '-qm', 'x']):
        subprocess.run(git + cmd, check=True)
    (repo / 'tools' / 'k.py').write_text('V = 2  # незакоммиченное не едет\n')
    W.unpack(SR.code_pack('HEAD', ['tools'], str(repo)), str(tmp_path / 'tam'))
    assert (tmp_path / 'tam' / 'tools' / 'k.py').read_text() == 'V = 1\n'


# ---------------------------------------------------------------- ответ чужой машины
def tgz(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        for name, kind in members:
            m = tarfile.TarInfo(name)
            if kind == 'ssylka':
                m.type, m.linkname = tarfile.SYMTYPE, '/etc/passwd'
                t.addfile(m)
            else:
                m.size = 1
                t.addfile(m, io.BytesIO(b'x'))
    return buf.getvalue()


@pytest.mark.parametrize('chuzhoe', [('home/u/drugoe/f', 'file'), ('home/u/out/../../.bashrc', 'file'), ('home/u/outX/f', 'file'), ('/etc/f', 'file'),
                                     ('home/u/out/s', 'ssylka')])
def test_lishnee_v_otvete_ne_pishetsya_nichego(tmp_path, chuzhoe):
    with pytest.raises(ValueError):
        SR.take_result(tgz([('home/u/out/ok.txt', 'file'), chuzhoe]), ['/home/u/out'], str(tmp_path / 'd'))
    assert not (tmp_path / 'd').exists()


def test_pickle_s_chuzhoj_mashiny_ne_beryom(tmp_path):
    SR.take_result(tgz([('home/u/out/ok.txt', 'file'), ('home/u/out/v.pkl', 'file')]), ['/home/u/out'], str(tmp_path))
    assert sorted(os.listdir(tmp_path / 'home/u/out')) == ['ok.txt']


# ---------------------------------------------------------------- сверка итогов
def two(tmp, a, b, name='a.json'):
    for d, v in (('ref', a), ('got', b)):
        (tmp / d / 'o').mkdir(parents=True, exist_ok=True)
        (tmp / d / 'o' / name).write_text(v if isinstance(v, str) else json.dumps(v), encoding='utf-8')
    return SR.compare({'ignore_keys': ['sek'], 'time_text_keys': ['log']}, ['/o'], str(tmp / 'ref'), str(tmp / 'got'))


def test_sverka_vremya_ne_razlichie(tmp_path):
    assert two(tmp_path, {'sek': 1, 'log': ['чтение 12,5 с, окна 3 мс'], 'x': 1.5}, {'sek': 900, 'log': ['чтение 4 с, окна 11 мс'], 'x': 1.5}) == ([], 1)


@pytest.mark.parametrize('b', [{'sek': 1, 'log': ['стен 5'], 'x': 1.5000001}, {'sek': 1, 'log': ['стен 6'], 'x': 1.5}, {'sek': 1, 'log': ['стен 5']}])
def test_sverka_chislo_razlichie(tmp_path, b):
    bad, n = two(tmp_path, {'sek': 1, 'log': ['стен 5'], 'x': 1.5}, b)
    assert bad and n == 1


def test_sverka_vremya_vne_zhurnala_razlichie(tmp_path):
    assert two(tmp_path, {'itog': 'срок 3 с'}, {'itog': 'срок 4 с'})[0]
    assert two(tmp_path, 'шаг 3 с', 'шаг 4 с', name='t.txt')[0]


def test_sverka_spiski_fajlov_i_pustota(tmp_path):
    (tmp_path / 'ref/o').mkdir(parents=True)
    (tmp_path / 'got/o').mkdir(parents=True)
    spec = {'ignore_keys': [], 'time_text_keys': []}
    roots = (str(tmp_path / 'ref'), str(tmp_path / 'got'))
    assert SR.compare(spec, ['/o'], *roots)[0] == ['сверять нечего (0 файлов)']
    (tmp_path / 'ref/o/a').write_text('1')
    (tmp_path / 'got/o/b').write_text('1')
    bad, n = SR.compare(spec, ['/o'], *roots)
    assert n == 0 and any('у машины нет' in x for x in bad) and any('лишний' in x for x in bad)
    assert 'нет выхода' in SR.compare(spec, ['/o'], roots[0], str(tmp_path / 'pusto'))[0][0]
    assert 'нет эталона' in SR.compare(spec, ['/o'], str(tmp_path / 'pusto'), roots[1])[0][0]


# ---------------------------------------------------------------- воркер
def test_vorker_schitaet_povtoryaet_i_otodvigaet_staroe(tmp_path):
    spec, _ = mk_spec(tmp_path)
    (tmp_path / 'w').mkdir()
    e = W.Engine(str(tmp_path / 'root'), 2, work=str(tmp_path / 'w'))
    job = spec['jobs'][0]
    assert e.handle('POST', '/job', SR.job_body(job, 's0'))[0] == 409
    assert e.handle('POST', '/code', code_of(spec))[0] == 200
    plohoe = {**SR.job_body(job, 's0'), 'data': {**job['data'], 'fail': True}}
    assert e.handle('POST', '/job', plohoe)[0] == 202
    assert wait_done(e, 's0')['status'] == 'failed' and 'нарочно' in e.jobs['s0']['note']
    assert e.handle('GET', '/result/s0', None)[0] == 404
    for _raz in range(2):                                    # упавшее пересчитывается; второй счёт того же выхода (другим id) старых файлов не видит
        jid = 's0' if _raz == 0 else '_control-s0'
        assert e.handle('POST', '/job', SR.job_body(job, jid))[0] == 202
        assert wait_done(e, jid)['status'] == 'done', e.jobs[jid]['note']
        assert open(e.at(job['outputs'][0]) + '/res.txt').read() == 'LIST0q00'
    assert any(x.startswith('s0.prev-') for x in os.listdir(os.path.dirname(e.at(job['outputs'][0]))))
    view = e.handle('GET', '/jobs', None)[1]
    assert view['sha'] == 'abc1234' and view['boot'] and view['procs'] == 2


def test_vorker_chuzhoj_put_v_arhive(tmp_path):
    import base64
    with pytest.raises(ValueError):
        W.unpack(base64.b64encode(tgz([('../x', 'file')])).decode(), str(tmp_path / 'd'))


def test_vorker_bez_kornya_ne_startuet(monkeypatch):
    monkeypatch.delenv('KIT_WORKER_Z', raising=False)
    monkeypatch.delenv('RECOUNT_ROOT', raising=False)
    assert W.main() == 2


# ---------------------------------------------------------------- пачка
def test_pachka_vsya_i_vse_pogasheny(tmp_path):
    spec, _ = mk_spec(tmp_path, n=6)
    cloud = Cloud(tmp_path)
    run = mk_run(spec, cloud, tmp_path)
    assert run.execute(['g1', 'g2']) == 0
    assert [got(tmp_path, spec, i) for i in range(6)] == [f'LIST{i}q00' for i in range(6)]
    assert cloud.stopped() == {'g1', 'g2'} and run.created == []
    s = json.loads((tmp_path / 'out/summary.json').read_text())
    assert s['done'] == 6 and not s['unverified_stop'] and len([x for x in s['events'] if x['what'] == 'контроль совпал']) >= 1
    assert not (tmp_path / 'out' / SR.under('', spec['jobs'][0]['outputs'][0]) / 'vhod.pkl').exists()


def test_kontrol_ne_sovpal_mashina_pachku_ne_poluchaet(tmp_path):
    spec, _ = mk_spec(tmp_path, n=4)
    cloud = Cloud(tmp_path, env={'g1': '+'})
    run = mk_run(spec, cloud, tmp_path)
    assert run.execute(['g1', 'g2']) == 0
    assert {j['node'] for j in run.results.values()} == {'g2'}
    assert any('контроль НЕ совпал' in e['extra'] for e in run.events)
    assert set(cloud.engines['g1'].jobs) == {'_control-s1'} and 'g1' in cloud.stopped()


def test_kontrol_ne_sovpal_nigde(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path, env={'g1': '+', 'g2': '+'})
    run = mk_run(spec, cloud, tmp_path)
    assert run.execute(['g1', 'g2']) == 3
    assert run.results == {} and cloud.stopped() == {'g1', 'g2'}


def test_mashinu_zabrali_novaya_snova_prohodit_kontrol(tmp_path):
    spec, _ = mk_spec(tmp_path, n=5)
    cloud = Cloud(tmp_path, procs=1)
    run = mk_run(spec, cloud, tmp_path)
    plain, zabrali = cloud.running, []

    def running(name):                                       # забирают после первого пройденного контроля
        if not zabrali and any(e['what'] == 'контроль совпал' for e in run.events):
            zabrali.append(True)
            cloud.alive['g1'] = [False, False, 'новая']
        return plain(name)
    cloud.running = running
    assert run.execute(['g1']) == 0
    assert [e['what'] for e in run.events].count('контроль совпал') == 2
    assert any(e['what'] == 'машина пропала' for e in run.events) and run.done_count() == 5


def test_otkazy_povtor_i_predel(tmp_path):
    spec, _ = mk_spec(tmp_path, n=6)
    spec['jobs'][5]['data']['fail'] = True                   # самое тяжёлое — идёт первым
    cloud = Cloud(tmp_path)
    run = mk_run(spec, cloud, tmp_path)
    assert run.execute(['g1']) == 1
    assert run.failures == 2 and run.done_count() == 5 and run.results['s5']['status'] == 'failed'
    for j in spec['jobs']:
        if j['id'] != 's1':
            j['data']['fail'] = True
    cloud = Cloud(tmp_path / 'b')
    run = SR.Run(spec, cloud, str(tmp_path / 'out2'), code_of(spec), max_fail=3, tick_s=0.02, say=lambda *a: None)
    assert run.execute(['g1']) == 1
    assert run.halt.startswith('отказов') and cloud.stopped() == {'g1'}


def test_potolok_deneg(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path)
    t = [0.0]

    def clock():
        t[0] += 100
        return t[0]
    cloud.clock = clock
    run = mk_run(spec, cloud, tmp_path, clock=clock, price=10.0, cap=0.5, max_s=1e9, silent_s=1e9)
    assert run.execute(['g1']) == 1
    assert run.halt.startswith('потолок денег') and cloud.stopped() == {'g1'}


# ---------------------------------------------------------------- гашение при любом выходе
@pytest.mark.parametrize('chto', [RuntimeError('баг в цикле'), KeyboardInterrupt(), SystemExit(143)])
def test_gashenie_pri_isklyuchenii(tmp_path, chto):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path)
    cloud.alive['g2'] = [chto]
    run = mk_run(spec, cloud, tmp_path)
    with pytest.raises(type(chto)):
        run.execute(['g1', 'g2', 'g3'])
    assert cloud.stopped() == {'g1', 'g2', 'g3'} and run.created == []
    first_stop = next(i for i, (w, _n) in enumerate(cloud.log) if w == 'stop')
    assert {n for w, n in cloud.log[:first_stop] if w == 'request_stop'} == {'g1', 'g2', 'g3'}, 'сперва «стоп» всем, потом подтверждения'
    assert (tmp_path / 'out/summary.json').exists()


def test_gashenie_esli_upalo_na_sozdanii(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path)
    cloud.boom.add('g2')
    run = mk_run(spec, cloud, tmp_path)
    with pytest.raises(RuntimeError):
        run.execute(['g1', 'g2', 'g3'])
    assert cloud.stopped() == {'g1', 'g2'}, 'и недосозданную тоже; третью не создавали'


def test_ne_dali_gruppu_ostalnye_schitayut(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path)
    cloud.refuse.add('g1')
    run = mk_run(spec, cloud, tmp_path)
    assert run.execute(['g1', 'g2']) == 0
    assert cloud.stopped() == {'g1', 'g2'}


def test_stop_ne_podtverzhdyon_kod_4(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path)
    cloud.unstoppable.add('g1')
    said = []
    run = mk_run(spec, cloud, tmp_path, say=lambda *a: said.append(' '.join(map(str, a))))
    assert run.execute(['g1']) == 4
    assert run.unverified == ['g1'] and [n for w, n in cloud.log if w == 'stop'].count('g1') == 3
    assert any('НЕ ПОДТВЕРЖДЕНА' in x for x in said)


def test_zhurnal_zakryt_gashenie_idyot(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path)

    def broken(*a):
        raise BrokenPipeError()
    assert mk_run(spec, cloud, tmp_path, say=broken).execute(['g1', 'g2']) == 0
    assert cloud.stopped() == {'g1', 'g2'}


@pytest.mark.parametrize('sig', [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_signal_gasit_a_povtornyj_ne_preryvaet(tmp_path, sig):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path)
    real = cloud.stop

    def stop_pod_vtorym_signalom(name):
        os.kill(os.getpid(), sig)
        time.sleep(0.05)
        return real(name)
    cloud.stop = stop_pod_vtorym_signalom
    cloud.running = lambda name: os.kill(os.getpid(), sig) or time.sleep(0.05) or True
    old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
    try:
        SR.install_signals()
        with pytest.raises(SystemExit) as exc:
            mk_run(spec, cloud, tmp_path).execute(['g1', 'g2'])
    finally:
        for s, h in old.items():
            signal.signal(s, h)
    assert exc.value.code == 128 + sig and cloud.stopped() == {'g1', 'g2'}


class FakeMG:
    def __init__(self, codes):
        self.codes, self.calls = codes, []

    def api(self, path, method='GET', *a):
        self.calls.append((method, path))
        return (self.codes.pop(0) if self.codes else 200), {}


def test_salad_stop(monkeypatch):
    stopped = []
    monkeypatch.setattr(SR.KD, 'stop_and_verify', lambda BR, name: stopped.append(name) or True)
    monkeypatch.setattr(SR.time, 'sleep', lambda s: None)
    mg = FakeMG([200])
    cloud = SR.SaladCloud(mg, None, {}, 'k')
    cloud.request_stop('g')
    assert mg.calls == [('POST', '/g/stop')]
    assert SR.SaladCloud(FakeMG([404, 200]), None, {}, 'k').stop('pozdno') and stopped == ['pozdno'], 'список отстал — всё равно гасим'
    assert SR.SaladCloud(FakeMG([404, 404]), None, {}, 'k').stop('net') and stopped == ['pozdno']
    assert SR.SaladCloud(FakeMG([-1]), None, {}, 'k').stop('set') and stopped == ['pozdno', 'set'], 'не узнали — гасим'


# ---------------------------------------------------------------- по настоящему HTTP
def free_port():
    with socket.socket(socket.AF_INET6) as s:
        s.bind(('::', 0))
        return s.getsockname()[1]


def test_cherez_http_i_sverka(tmp_path):
    spec, path = mk_spec(tmp_path, n=3)
    repo = tmp_path / 'repo'
    (repo / 'tools').mkdir(parents=True)
    (repo / 'tools' / 'k.py').write_text('V = 1\n')
    git = ['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t']
    for cmd in (['init', '-q'], ['add', '-A'], ['commit', '-qm', 'x']):
        subprocess.run(git + cmd, check=True)
    root = tmp_path / 'kontejner'
    spec.update(sha=subprocess.run(git + ['rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip(),
                cmd=['python', '{root}' + spec['common_files'][0], '{data}', '{arg}', '{root}'])
    open(path, 'w').write(json.dumps(spec))
    port = free_port()
    (tmp_path / 'tmp').mkdir()
    env = {**os.environ, 'PORT': str(port), 'RECOUNT_ROOT': str(root), 'PROCS': '2', 'MAX_LIFETIME_S': '120', 'IDLE_S': '120',
           'TMPDIR': str(tmp_path / 'tmp'), 'KIT_DISK_TEST_DIR': str(tmp_path / 'tmp'), 'PYTHONPATH': os.path.join(OPS, '..', 'scout', 'salad')}
    log = open(tmp_path / 'worker.log', 'w')
    p = subprocess.Popen([sys.executable, '-u', SR.WORKER], env=env, stdout=log, stderr=log)
    try:
        url = f'http://127.0.0.1:{port}'
        t0 = time.time()
        while SR.KD.Gateway(url, 'x').call('GET', '/jobs', timeout=5)[0] != 200:
            assert time.time() - t0 < 30 and p.poll() is None, (tmp_path / 'worker.log').read_text()
            time.sleep(0.2)
        old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
        try:
            assert SR.main(['run', '--spec', path, '--out', str(tmp_path / 'out'), '--repo', str(repo), '--local', url]) == 0
        finally:
            for s, h in old.items():
                signal.signal(s, h)
    finally:
        p.terminate()
        p.wait(timeout=10)
        log.close()
    assert [got(tmp_path, spec, i) for i in range(3)] == [f'LIST{i}q00' for i in range(3)]
    assert SR.main(['compare', '--spec', path, '--out', str(tmp_path / 'out')]) == 0
    assert SR.main(['run', '--spec', path, '--out', str(tmp_path / 'out'), '--repo', str(repo), '--local', url]) == 2, 'поверх готового прогона не пишем'
    open(SR.under(str(tmp_path / 'out'), spec['jobs'][1]['outputs'][0]) + '/res.txt', 'w').write('другое')
    assert SR.main(['compare', '--spec', path, '--out', str(tmp_path / 'out')]) == 1


# ---------------------------------------------------------------- 3 условия до платной пачки (совет 197)
@pytest.fixture(autouse=True)
def svoj_reestr(tmp_path_factory, monkeypatch):
    """Ни один тест не трогает боевой реестр держателей машины."""
    d = tmp_path_factory.mktemp('reestr')
    monkeypatch.setenv('SALAD_HOLDERS_DIR', str(d))
    return d


class Chasy:
    def __init__(self, shag=0.0):
        self.t, self.shag = 1000.0, shag

    def __call__(self):
        self.t += self.shag
        return self.t


def medlennoe_sozdanie(cloud, t, sek):
    """Каждое создание группы длится `sek` по часам прогона (ждём образ); /start — в конце ожидания."""
    real = cloud.create

    def create(name):
        t.t += sek
        return real(name)
    cloud.create, cloud.clock = create, t


def test_dengi_ot_start_a_ne_ot_zamechennogo_running(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud, t = Cloud(tmp_path), Chasy()
    medlennoe_sozdanie(cloud, t, 600)
    run = mk_run(spec, cloud, tmp_path, clock=t, price=1.0, max_s=1e9, silent_s=1e9)
    assert run.execute(['g1', 'g2']) == 0
    assert run.billed['g1'][0] == 1600 and run.billed['g2'][0] == 2200
    assert run.billed_s(t.t)['g1'] >= 600, 'g1 платная, пока ждём g2, хотя «running» ещё никто не спросил'
    data = json.loads((tmp_path / 'out/summary.json').read_text(encoding='utf-8'))
    assert data['billed_s']['g1'] >= 600 > data['running_s']['g1'] and data['usd'] >= 600 / 3600


def test_potolok_vremeni_idyot_s_sozdaniya(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud, t = Cloud(tmp_path), Chasy()
    medlennoe_sozdanie(cloud, t, 600)
    run = mk_run(spec, cloud, tmp_path, clock=t, max_s=500, silent_s=1e9)
    assert run.execute(['g1', 'g2', 'g3']) == 1
    assert run.halt.startswith('потолок времени') and [n for w, n in cloud.log if w == 'create'] == ['g1'] and cloud.stopped() == {'g1'}


def test_bez_start_deneg_net_a_s_otkazom_start_est(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path)
    real = cloud.create

    def create(name):
        if name == 'g1':
            return False, 'нет мощностей', 0.0                 # /start не посылали
        if name == 'g2':
            return False, 'start_http_500', time.time()        # посылали — считаем до подтверждённого стопа
        return real(name)
    cloud.create = create
    run = mk_run(spec, cloud, tmp_path, price=1.0)
    assert run.execute(['g1', 'g2', 'g3']) == 0
    assert sorted(run.billed) == ['g2', 'g3'] and all(t1 is not None for _t0, t1 in run.billed.values())


def test_nepodtverzhdyonnyj_stop_schyot_ne_zakryvaet(tmp_path):
    spec, _ = mk_spec(tmp_path)
    cloud = Cloud(tmp_path)
    cloud.unstoppable.add('g1')
    run = mk_run(spec, cloud, tmp_path, price=1.0)
    assert run.execute(['g1']) == 4 and run.billed['g1'][1] is None


def test_storozh_na_postu(tmp_path):
    assert 'ни разу' in SR.guard_problem(str(tmp_path))
    SR.SL.write_beat(str(tmp_path))
    assert SR.guard_problem(str(tmp_path)) == ''
    old = time.time() - SR.SL.BEAT_MAX_S - 120
    os.utime(tmp_path / SR.SL.BEAT_FILE, (old, old))
    assert 'молчит' in SR.guard_problem(str(tmp_path))


@pytest.mark.parametrize('apply', [False, True])
def test_bez_storozha_platno_ne_startuet(tmp_path, monkeypatch, apply):
    """Настоящий `main run` до гашения: без отметки сторожа — сухой прогон идёт, `--apply` отказывает и ничего не создаёт."""
    import types
    _spec, path = mk_spec(tmp_path)
    monkeypatch.setitem(sys.modules, 'bench_run', types.ModuleType('bench_run'))
    mg = types.ModuleType('migrate_groups')
    mg.env_from_file, mg.ghcr_auth = lambda: None, lambda: {}
    monkeypatch.setitem(sys.modules, 'migrate_groups', mg)
    for name, value in (('check_image', lambda *a: (True, 'ok', 1)), ('resource_profile', lambda w: {'card': 'c', 'card_fallbacks': []}),
                        ('gpu_class', lambda *a: ('id', 0.017)), ('profile_resources', lambda *a: {'cpu': 8}), ('group_body', lambda n, *a, **kw: {'name': n}),
                        ('require_slot', lambda: pytest.fail('до платного дошли'))):
        monkeypatch.setattr(SR.KD, name, value)
    monkeypatch.setattr(SR.KW, 'bundle', lambda w: (['c'], 'z'))
    monkeypatch.setattr(SR, 'code_pack', lambda *a: 'eA==')
    monkeypatch.setattr(SR, 'install_signals', lambda: None)
    said = []
    monkeypatch.setattr(SR, 'say', lambda *a: said.append(' '.join(map(str, a))))
    argv = ['run', '--spec', path, '--out', str(tmp_path / 'out'), '--image', 'i', '--groups', '2', '--cap', '0.3'] + (['--apply'] if apply else [])
    assert SR.main(argv) == (3 if apply else 0)
    assert any('ни разу не отмечался' in x for x in said) and not (tmp_path / 'out').exists()


def test_derzhatel_zapisan_do_sozdaniya(monkeypatch, svoj_reestr):
    seen = []

    def create_and_start(MG, BR, name, body, **kw):
        seen.append((SR.SL.HR.read(name) or {}).get('pid'))
        return True, 123.0, ''
    monkeypatch.setattr(SR.KD, 'create_and_start', create_and_start)
    cloud = SR.SaladCloud(FakeMG([404, 404]), None, {'trial-recount-x-1': {}}, 'k')
    assert cloud.create('trial-recount-x-1') == (True, '', 123.0) and seen == [os.getpid()]
    monkeypatch.setattr(SR.time, 'sleep', lambda s: None)
    assert cloud.stop('trial-recount-x-1') and SR.SL.HR.read('trial-recount-x-1') is None, 'группы нет — запись стёрта'
    (svoj_reestr / 'blok').write_text('x')
    monkeypatch.setenv('SALAD_HOLDERS_DIR', str(svoj_reestr / 'blok' / 'dalshe'))
    ok, why, t_start = cloud.create('trial-recount-x-1')
    assert not ok and 'не записан' in why and t_start == 0.0 and len(seen) == 1, 'без записи группу не создаём'


def test_drajver_umer_storozh_gasit(svoj_reestr):
    """Держатель записан отдельным процессом, процесса больше нет (как после SIGKILL/OOM) — сторож гасит; живого держателя не трогает."""
    dead, alive = f'{SR.SL.ORPHAN_PREFIX}1204000000-1', f'{SR.SL.ORPHAN_PREFIX}1204000000-2'
    code = f'import sys; sys.path.insert(0, {SR.SALAD!r}); import holder_registry as HR; assert HR.write({dead!r}, "salad_recount")'
    subprocess.run([sys.executable, '-c', code], check=True)
    assert SR.SL.HR.write(alive, 'salad_recount')
    listing = {'items': [{'name': n, 'current_state': {'status': 'running', 'instance_status_counts': {'running_count': 1}}} for n in (dead, alive)]}
    stopped = []
    lines, rc = SR.SL.stop_orphans(listing, SR.SL.HR.read_all(), time.time(), stopped.append, socket.gethostname())
    assert stopped == [dead] and rc == 3 and len(lines) == 1 and 'МЁРТВ' in lines[0]
