#!/usr/bin/env python3
"""Драйвер Clore на подмене площадки, ssh и воркера (T-20261213-clore-driver, совет 330 §3.3). Ни сети, ни заказов, ни денег.
Главное: настоящий `trellis_trial.run()` проходит на машине Clore целиком — создать, дождаться образа, запустить воркер, сделать задание, снять."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import tempfile
import types
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..')))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', 'salad', 'trellis')))
import remlab_tmp  # noqa: E402

remlab_tmp.use('tests_clore_driver')
import clore_api as CA  # noqa: E402
import clore_driver as D  # noqa: E402
import trellis_trial as T  # noqa: E402

bad = 0
IMG = 'ghcr.io/x/y@sha256:' + 'a' * 64
GIB = 31.0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def server(sid=7, cena=12.0, down=1000, disk=200, mrl=48):
    return {'id': sid, 'rented': False, 'allowed_coins': ['USD-Blockchain'], 'price': {'on_demand': {'USD-Blockchain': cena}}, 'reliability': 0.99,
            'rating': {'cnt': 50}, 'mrl': mrl,
            'specs': {'gpu': D.KARTA, 'disk': f'NVMe {disk} GB', 'ram': 64, 'net': {'down': down, 'up': 500}, 'cpus': '16/32', 'pcie_rev': 4, 'pcie_width': 16,
                      'pl': [575], 'stock_pl': [575], 'disk_speed': 2000}}


class Chasy:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeClore:
    """Как api.clore.ai: create_order отвечает {code: 0} без номера; образ качается `zagruzka_s`; чужой заказ на другом сервере всегда рядом."""

    def __init__(self, chasy, zagruzka_s=300, lag=0, cancel_error='', ne_sozdaet=False, otkaz='', obryv=False):
        self.k, self.zagruzka_s, self.lag, self.cancel_error = chasy, zagruzka_s, lag, cancel_error
        self.po_serveru: dict = {}                     # сервер → своё время загрузки
        self.servers = [server(7, cena=10.0), server(8, cena=11.0), server(9, cena=12.0), server(10, cena=12.5)]
        self.zanyatye: set = set()                     # create_order на этих серверах площадка отвергает
        self.ne_sozdaet, self.otkaz, self.obryv = ne_sozdaet, otkaz, obryv
        self.bodies, self.cancels, self.list_calls = [], [], 0
        self.orders = [{'id': 1, 'si': 999, 'ct': chasy() - 5000, 'mon_container': 2}]

    def marketplace(self):
        return list(self.servers)

    def zagruzka(self, si):
        return self.po_serveru.get(si, self.zagruzka_s)

    def create_order(self, body):
        if body['renting_server'] in self.zanyatye:
            raise CA.CloreError('create_order: HTTP 200 code 3 server_busy')
        if self.otkaz:
            raise CA.CloreError(f'create_order: HTTP 200 code 3 {self.otkaz}')
        self.bodies.append(body)
        if not self.ne_sozdaet:
            self.orders.append({'id': 500 + len(self.bodies), 'si': body['renting_server'], 'ct': self.k(), 'online': True,
                                'pub_cluster': ['n1.example'], 'tcp_ports': ['22:2804']})
        if self.obryv:
            raise OSError('обрыв связи после отправки')
        return {'code': 0}

    def my_orders(self, completed=False):
        self.list_calls += 1
        out = []
        for o in self.orders:
            if o['id'] != 1:
                if self.lag >= self.list_calls:
                    continue
                o = {**o, 'mon_container': 2 if self.k() - o['ct'] >= self.zagruzka(o['si']) else 0}
            out.append(o)
        return out

    def cancel_order(self, oid):
        self.cancels.append(oid)
        self.orders = [o for o in self.orders if o['id'] != oid]
        if self.cancel_error:
            raise CA.CloreError(f'cancel_order: HTTP 200 code 3 {self.cancel_error}')
        return {'code': 0}


class Proc:
    def __init__(self, ssh):
        self.ssh, self.dead = ssh, False

    def poll(self):
        return 1 if self.dead or not self.ssh.zhiva() else None

    def terminate(self):
        self.dead = True


class FakeSSH:
    """ssh отвечает, когда образ загружен; `smert_s` — через сколько после создания заказа машина замолкает."""

    def __init__(self, clore, smert_s=None, port_zanyat=False, obryv_tunnelya=False):
        self.clore, self.smert_s, self.port_zanyat, self.obryv_tunnelya = clore, smert_s, port_zanyat, obryv_tunnelya
        self.cmds, self.files, self.tunnels = [], {}, []

    def __call__(self, host, port, known_hosts):
        self.host, self.port = host, port
        return self

    def zhiva(self):
        o = [o for o in self.clore.orders if o['id'] != 1]
        if not o:
            return False
        age = self.clore.k() - o[0]['ct']
        return age >= self.clore.zagruzka(o[0]['si']) and (self.smert_s is None or age < self.smert_s)

    def run(self, cmd, stdin=None, timeout=120):
        if not self.zhiva():
            return 255, 'Connection refused'
        self.cmds.append(cmd)
        if stdin is not None:
            self.files[cmd.rsplit('> ', 1)[1]] = stdin
        if 'nohup' in cmd and self.port_zanyat:
            return 98, ''
        return 0, 'ok'

    def tunnel(self, lport):
        self.tunnels.append(Proc(self))
        if self.obryv_tunnelya and len(self.tunnels) == 1:              # первый туннель падает через пару опросов
            p, ostalos = self.tunnels[0], [3]
            zhiv = p.poll

            def poll():
                ostalos[0] -= 1
                return 1 if ostalos[0] < 0 else zhiv()
            p.poll = poll
        return self.tunnels[-1]


class FakeGW:
    """Воркер за туннелем: прогрет через `progrev` опросов; `stoit=True` — вечно «грузится» без изменений."""
    stoit = False
    bases: list = []

    def __init__(self, base, key):
        FakeGW.bases.append((base, key))
        self.jobs, self.n = {}, 0

    def call(self, method, path, body=None, timeout=60, raw=False):
        if path == '/health':
            self.n += 1
            warm = not FakeGW.stoit and self.n >= 3
            return 200, {'ok': True, 'warm': warm, 'phase': 'ready' if warm else 'loading', 'error': None, 'timings': {},
                         'progress': {'hf_gb': 1.0}, 'child': {'alive': True, 'cpu_s': 5}, 'cgroup_gb': {'current': 1.0, 'max': 24.0}, 'disk_gb': {'hf': {'free': 50.0}}}
        if path == '/info':
            return 200, {'gpu': {'name': 'RTX 5090', 'driver': '580.00'}}
        if path == '/generate':
            self.jobs[body['job_id']] = 'done'
            return 202, {'status': 'queued'}
        if path.startswith('/job/'):
            return (200, {'status': 'done', 'metrics': {'peak_vram_gb': 19.0, 'glb': {'triangles': 10}}}) if path[5:] in self.jobs else (404, {})
        if path.startswith('/glb/'):
            return 200, b'GLBDATA'
        return 404, {}


class BaseMG:
    def env_from_file(self):
        os.environ['SALAD_API_KEY'] = 'SEKRET-SALAD'
        os.environ['HF_TOKEN'] = 'hf_test'

    def ghcr_auth(self):
        return {'basic': {'username': 'u', 'password': 'PAROL-GHCR'}}


def args(tmp, **kw):
    d = dict(donor='mesh-q-low-1', set=None, fail_streak=2, model='trellis2', image=IMG, inputs=tmp, skus=['a:1'], plan='1024:1', seed=42, decimation=500000, texture=2048, tier='low',
             cap=3.0, max_min=240, ready_min=90, health_min=60, stall_min=90, disk_min_gb=3.0, job_timeout=15, suffix='t1', out=os.path.join(tmp, 'out'), apply=True, stop_only=False)
    d.update(kw)
    return types.SimpleNamespace(**d)


def make_inputs(tmp):
    png = T.CORIGIN.placeholder_png(T.CORIGIN.example())
    open(os.path.join(tmp, 'a_1.rgba.png'), 'wb').write(png)
    json.dump({'a:1': {'input_png_sha256': hashlib.sha256(png).hexdigest(), 'origin': T.CORIGIN.example(), 'role': 'диван'}}, open(os.path.join(tmp, 'inputs.json'), 'w'))


def go(cap=3.0, smert_s=None, port_zanyat=False, obryv_tunnelya=False, stoit=False, srv=None, gib=GIB, **ck):
    tmp = tempfile.mkdtemp(prefix='cd-')
    make_inputs(tmp)
    k = Chasy()
    c = FakeClore(k, **ck)
    ssh = FakeSSH(c, smert_s=smert_s, port_zanyat=port_zanyat, obryv_tunnelya=obryv_tunnelya)
    FakeGW.stoit, FakeGW.bases = stoit, []
    a = args(tmp, cap=cap)
    storozha = []
    m = D.CloreMashina(c, srv or server(), a.image, a.cap, D.name_of(a), ssh_factory=ssh, papka=os.path.join(tmp, 'clore'), storozh_start=storozha.append,
                       gateway_cls=FakeGW, clock=k, sleep=k.sleep, pub='ssh-ed25519 AAAA test', say_fn=lambda *x: None, puls=False)
    t0 = k()
    try:
        rc = D.zapusk(a, m, BaseMG(), hf_head=lambda p, t: 200, image_gib=gib)
    except Exception as e:  # noqa: BLE001
        rc = f'exc:{type(e).__name__}: {e}'
    sp = os.path.join(tmp, 'out', f'summary-{D.name_of(a)}.json')
    s = json.load(open(sp, encoding='utf-8')) if os.path.exists(sp) else {}
    return types.SimpleNamespace(rc=rc, c=c, ssh=ssh, m=m, a=a, s=s, tmp=tmp, storozha=storozha, min=(k() - t0) / 60.0)


print('[1] отбор машины и тело заказа')
ok('отбор: 31 ГБ по 1000 Мбит ≈ 4,4 мин; предел развёртывания — одна константа 15 мин', abs(D.vremya_zagruzki_s(31, 1000) - 266.3) < 1 and D.ZAGRUZKA_MAX_S == 900)
pula = [server(1, cena=20), server(2, cena=12, down=600), server(3, cena=12, down=900), server(4, cena=5, disk=60), server(5, cena=40)]
ok('выбор: дешевле, при равной цене быстрее сеть; малый диск не берём', D.vybrat_server(pula, GIB, 1.0)['id'] == 3)
ok('цена выше потолка или образ по расчёту не уложится в 15 мин — никого', D.vybrat_server(pula, GIB, 0.1) is None and D.vybrat_server(pula, 250.0, 1.0) is None)
body = D.telo_zakaza(server(), IMG, 4, pub='ssh-ed25519 AAAA')
ok('в заказе только порт 22 по tcp и NVIDIA_VISIBLE_DEVICES', body['ports'] == {'22': 'tcp'} and body['env'] == {'NVIDIA_VISIBLE_DEVICES': 'all'} and body['autossh_entrypoint'] is False)
for env, imya in (({f'K{i}': 'v' for i in range(31)}, 'переменных > 30'), ({'A': 'x' * 1537}, 'значение > 1536'), ({f'K{i}': 'x' * 1500 for i in range(9)}, 'всего > 12288')):
    try:
        D.proverit_env(env)
        ok(f'env: {imya} — отказ', False)
    except D.CloreOtkaz:
        ok(f'env: {imya} — отказ', True)

print('[2] настоящий run() на машине Clore')
r = go()
ok('задание сделано, код 0, причина done', r.rc == 0 and r.s.get('stopped_by') == 'done' and r.s.get('failed') == 0 and [j['status'] for j in r.s.get('jobs', [])] == ['done'], f'{r.rc} {r.s.get("stopped_by")} {r.s.get("jobs")}')
ok('один create_order, номер взят из my_orders (не чужой), снят один раз', len(r.c.bodies) == 1 and r.m.oid == 501 and r.c.cancels == [501] and r.m.snyat_ok, f'{r.m.oid} {r.c.cancels}')
ok('чужой заказ не тронут', [o['id'] for o in r.c.orders] == [1])
tekst = json.dumps(r.c.bodies)
ok('в заказе Clore нет кода, токенов и паролей', not [x for x in ('TRIAL_WORKER_Z', 'hf_test', 'SEKRET-SALAD', 'PAROL-GHCR') if x in tekst])
src = r.ssh.files['/opt/w/worker.py']
ok('код воркера по ssh = свежий worker_source()', src == T.worker_source(), f'{len(src)} байт')
envsh = r.ssh.files['/opt/w/env.sh'].decode()
ok('env по ssh: MODEL и HF_TOKEN есть, кода и служебного Salad нет', 'export MODEL=trellis2' in envsh and 'export HF_TOKEN=hf_test' in envsh and 'TRIAL_WORKER_Z' not in envsh and 'DEPLOYMENT_EPOCH' not in envsh)
start = r.ssh.files['/opt/w/start.sh'].decode()
ok('подготовка Salad (pip-пин) сохранена, воркер стартует из файла', T.TRELLIS_PIP_PIN in start and 'exec python3 -u /opt/w/worker.py' in start)
ok('токен не попал ни в одну командную строку', not [x for x in r.ssh.cmds if 'hf_test' in x])
ok('шлюз — свой конец туннеля, ключ Salad на чужую машину не уходит', FakeGW.bases and all(b.startswith('http://127.0.0.1:') and k != 'SEKRET-SALAD' for b, k in FakeGW.bases), str(FakeGW.bases))
ok('деньги в сводке — с создания заказа (с комиссией), не с running', r.s.get('ploshchadka') == 'clore' and abs(r.s['cost_usd_est'] - r.m.trata()) < 0.001 and r.s['cost_usd_est'] > 0.1 + 0.5 * 300 / 3600)
ok('сторож-процесс запущен один раз, состояние помечено снятым', r.storozha == [r.m.path] and json.load(open(r.m.path, encoding='utf-8'))['snyat'] is True)
ok('после прогона карта и потолок run() возвращены как были', T.CARD['class_id'] != 'clore' and r.a.cap == 3.0)

print('[3] пути отказа — заказ всегда снят')
r = go(cancel_error='order_not_active')
ok('cancel отвечает order_not_active — это «уже снят», не тревога', r.rc == 0 and r.m.snyat_ok and r.c.cancels == [501], f'{r.rc} {r.c.cancels}')
r = go(lag=3)
ok('номер появился в my_orders не сразу — нашли, второго заказа нет', r.rc == 0 and len(r.c.bodies) == 1 and r.m.oid == 501, f'{r.rc} {r.m.oid}')
r = go(obryv=True)
ok('обрыв связи на create_order: заказ найден, второй не создаётся', r.rc == 0 and len(r.c.bodies) == 1 and r.c.cancels == [501], f'{r.rc} {len(r.c.bodies)} {r.c.cancels}')
r = go(zagruzka_s=14 * 60)
ok('загрузка 14 мин на быстрой сети — ждём (без формулы)', r.rc == 0 and r.s.get('stopped_by') == 'done', f'{r.rc} {r.s.get("stopped_by")} {r.min:.0f}')
r = go(zagruzka_s=10 ** 9)
ok('не развернулось за 15 мин от заказа — снят', r.rc == 1 and r.s.get('stopped_by') == 'obraz_ne_zagruzilsya' and r.m.snyat_ok and 14.5 < r.min < 17, f'{r.s.get("stopped_by")} {r.min:.1f}')
r = go(smert_s=700, stoit=True)
ok('машина замолчала — снята через 5 мин', r.s.get('stopped_by') == 'mashina_mertva' and r.m.snyat_ok and 15 < r.min < 20, f'{r.s.get("stopped_by")} {r.min:.1f}')
r = go(stoit=True)
ok('30 мин без хода — снята', r.s.get('stopped_by') == 'net_hoda_30_min' and r.m.snyat_ok and 34 < r.min < 40, f'{r.s.get("stopped_by")} {r.min:.1f}')
r = go(cap=0.22, zagruzka_s=10 ** 9)
ok('потолок денег считается с создания: 0,22 долл = 0,10 комиссия + ≈11 мин по 0,5 долл/ч', r.s.get('stopped_by') == 'potolok_deneg' and r.m.trata() <= 0.22 and r.m.snyat_ok and 9 < r.min < 14,
   f'{r.s.get("stopped_by")} {r.m.trata():.3f} {r.min:.1f}')
r = go(ne_sozdaet=True, obryv=True)
ok('обрыв и заказа так и нет — выходим, ничего чужого не снимаем', r.rc == 1 and r.c.cancels == [] and r.min < 10, f'{r.rc} {r.c.cancels} {r.min:.1f}')
r = go(otkaz='not_enough_money')
ok('площадка отказала в заказе — денег нет, отменять нечего', r.rc == 1 and r.c.cancels == [] and r.m.trata() == 0.0, f'{r.rc} {r.c.cancels}')
r = go(port_zanyat=True)
ok('на :8000 старый воркер из образа — отказ, старый код не используем', r.s.get('stopped_by') == 'port_8000_zanyat' and r.m.snyat_ok, f'{r.s.get("stopped_by")}')

r = go(obryv_tunnelya=True)
ok('туннель упал — поднят снова на той же машине, воркер второй раз не запускается', r.rc == 0 and len(r.ssh.tunnels) == 2 and sum('nohup' in x for x in r.ssh.cmds) == 1 and len(r.c.bodies) == 1,
   f'{r.rc} {len(r.ssh.tunnels)} {r.s.get("stopped_by")}')
k = Chasy()
c = FakeClore(k)
def cancel_zanyat(oid):
    c.cancels.append(oid)
    raise CA.CloreError('cancel_order: HTTP 200 code 3 server_busy')
c.cancel_order = cancel_zanyat
soobsch = []
m = D.CloreMashina(c, server(), IMG, 3.0, 'trial-x', papka=tempfile.mkdtemp(prefix='cd-'), storozh_start=lambda p: None, clock=k, sleep=k.sleep, say_fn=lambda *x: soobsch.append(' '.join(map(str, x))), puls=False)
m.telo_salad = T.build_body('trial-x', IMG, 'low', 'trellis2', 'hf_test', 'n', None)
m.sozdat()
ok('другой отказ cancel — снятие НЕ подтверждено, ❗ в журнал, состояние не помечено', m.snyat() is False and not m.snyat_ok and any('❗' in x for x in soobsch) and json.load(open(m.path, encoding='utf-8'))['snyat'] is False)
src, envsh, _start = D.paket(T.build_body('trial-x', IMG, 'low', 'pixal3d', 'hf_test', 'n', None, mv=True))
ok('«несколько фото»: по ssh едет код со списком весов mv и PIXAL3D_MV=1', src == T.worker_source(mv=True) and b'_MVW_S_KODOM = {' in src and 'export PIXAL3D_MV=1' in envsh)

print('[3б] свои ворота Clore и замена машины (владелец TG 5968/5970)')


def mashina(c, k, papka, srv=None, obraz=IMG, cap=3.0):
    m = D.CloreMashina(c, srv or server(), obraz, cap, 'trial-x', papka=papka, storozh_start=lambda p: None, clock=k, sleep=k.sleep, say_fn=lambda *x: None, puls=False)
    m.telo_salad = T.build_body('trial-x', obraz, 'low', 'trellis2', 'hf_test', 'n', None)
    return m


def otkaz(m):
    try:
        m.sozdat()
    except D.CloreOtkaz as e:
        return str(e)
    return ''


k = Chasy()
c = FakeClore(k)
papka = tempfile.mkdtemp(prefix='cd-')
m1 = mashina(c, k, papka, cap=5.0)
ok('потолок не выше 2 долл., даже если --cap больше', abs(m1.potolok - 1.9) < 1e-9)
m1.sozdat()
ok('вторая машина на той же основе — отказ до денег', 'одна на основу' in otkaz(mashina(c, k, papka, srv=server(8))) and len(c.bodies) == 1)
m3 = mashina(c, k, papka, srv=server(9), obraz='ghcr.io/x/drugaya@sha256:' + 'b' * 64)
ok('другая основа — можно', otkaz(m3) == '' and len(c.bodies) == 2)
m1.snyat()
ok('после снятия на основе снова можно', otkaz(mashina(c, k, papka, srv=server(8))) == '' and len(c.bodies) == 3)
c.orders = [o for o in c.orders if o['si'] != 8]
ok('брошенное состояние (заказа в my_orders нет) основу не держит', otkaz(mashina(c, k, papka, srv=server(10))) == '', str(D.podryad(papka, IMG)))

_bylo = T.KD.ceiling_admit
T.KD.ceiling_admit = lambda *x, **kw: (False, 'Salad: живо 50, предел 50')
try:
    r = go()
    ok('предел машин Salad занят — Clore работает (свои ворота)', r.rc == 0 and len(r.c.bodies) == 1, f'{r.rc} {r.s.get("stopped_by")}')
    code, _resp, _n = T.KD.api_retry(types.SimpleNamespace(api=lambda *x: (200, {})), '', 'POST', {'replicas': 1}, 'trial-y', lambda *x: None)
    ok('для Salad ворота предела на месте', code == T.KD.CEILING_REFUSED)
finally:
    T.KD.ceiling_admit = _bylo


os.environ.pop('SALAD_ALERT_FILE', None)


def seriya(po_serveru=None, zanyatye=(), cap=2.0, papka=None, k=None, cancel_ne_prohodit=False, zagruzka_s=300):
    tmp = tempfile.mkdtemp(prefix='cd-')
    make_inputs(tmp)
    k = k or Chasy()
    c = FakeClore(k, zagruzka_s=zagruzka_s)
    c.po_serveru, c.zanyatye = po_serveru or {}, set(zanyatye)
    if cancel_ne_prohodit:
        def ne(oid):
            c.cancels.append(oid)
            raise CA.CloreError('cancel_order: HTTP 200 code 3 server_busy')
        c.cancel_order = ne
    FakeGW.stoit, FakeGW.bases = False, []
    a = args(tmp, cap=cap)
    papka = papka or os.path.join(tmp, 'clore')
    rc = D.zapusk_seriya(a, c, BaseMG(), GIB, 1.0, hf_head=lambda p, t: 200,
                         mashina_kw=dict(ssh_factory=FakeSSH(c), papka=papka, storozh_start=lambda p: None, gateway_cls=FakeGW, clock=k, sleep=k.sleep, say_fn=lambda *x: None, puls=False))
    return types.SimpleNamespace(rc=rc, c=c, a=a, papka=papka, k=k, servery=[b['renting_server'] for b in c.bodies])


r = seriya(po_serveru={7: 10 ** 9})
ok('первая не развернулась — снята, взята другая, работа сделана', r.rc == 0 and r.servery == [7, 8] and r.c.cancels == [501, 502] and [o['id'] for o in r.c.orders] == [1] and D.podryad(r.papka, IMG) == 0 and r.a.cap == 2.0,
   f'{r.rc} {r.servery} {r.c.cancels} {D.podryad(r.papka, IMG)}')
r = seriya(zanyatye={7})
ok('площадка отказала в сервере — берём следующий', r.rc == 0 and r.servery == [8], f'{r.rc} {r.servery}')
r = seriya(zagruzka_s=10 ** 9)
ok('не развернулась ни одна: ровно 3 заказа, все сняты', r.rc == 1 and r.servery == [7, 8, 9] and r.c.cancels == [501, 502, 503] and [o['id'] for o in r.c.orders] == [1], f'{r.servery} {r.c.cancels}')
r2 = seriya(papka=r.papka, k=r.k)
ok('после 3 подряд новых заказов нет, пока не сброшено', r2.rc == 1 and r2.servery == [], f'{r2.servery}')
D.podryad_zapisat(r.papka, IMG, 0)
ok('после сброса — снова можно', seriya(papka=r.papka, k=r.k).servery == [7])
r = seriya(zagruzka_s=10 ** 9, cap=0.35)
ok('потолок общий на серию: из 0,35 долл. после первой на вторую не хватает — не берём', r.servery == [7] and len(r.c.cancels) == 1 and sum(p['usd'] for p in r.a.popytki) <= 0.35, f'{r.servery} {r.a.popytki}')
r = seriya(zagruzka_s=10 ** 9)
ok('траты всей серии не выше 2 долл.', len(r.a.popytki) == 3 and sum(p['usd'] for p in r.a.popytki) <= 2.0, str(r.a.popytki))
r = seriya(po_serveru={7: 10 ** 9}, cancel_ne_prohodit=True)
ok('снятие не подтверждено — вторую машину не берём', r.servery == [7], f'{r.servery}')

print('[4] сторож-процесс (умер сам драйвер)')
st = {'cena_h': 0.5, 't0': 0.0, 'potolok': 2.0, 'zagruzka_max_s': 600.0, 'zagruzhen': True}
ok('держим, пока пульс свежий', D.reshenie_storozha(st, 3600, 10) == '')
ok('пульс протух — снять', D.reshenie_storozha(st, 3600, 601) == 'drayver_molchit')
ok('потолок — снять', D.reshenie_storozha(st, 4 * 3600, 10) == 'potolok_deneg')
ok('образ так и не загрузился — снять (с запасом после драйвера)', D.reshenie_storozha({**st, 'zagruzhen': False}, 901, 10) == 'obraz_ne_zagruzilsya' and D.reshenie_storozha({**st, 'zagruzhen': False}, 800, 10) == '')
k = Chasy()
c = FakeClore(k, cancel_error='')
c.create_order({'renting_server': 7})
tmp = tempfile.mkdtemp(prefix='cd-')
p = os.path.join(tmp, 'z.json')
D.zapisat_json(p, {**st, 'order_id': None, 'server': 7, 't0': k(), 'snyat': False})
D.tronut(p + '.puls')
os.utime(p + '.puls', (k() - 700, k() - 700))
ok('номера в состоянии нет — находит по серверу и снимает только свой', D.storozh(p, c, clock=k, sleep=k.sleep) == 0 and c.cancels == [501] and [o['id'] for o in c.orders] == [1], str(c.cancels))

print('ИТОГО: ' + ('всё в норме' if not bad else f'провалов {bad}'))
sys.exit(1 if bad else 0)
