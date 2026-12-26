"""Подмены для тестов драйвера Clore: api.clore.ai, ssh, воркер за туннелем, часы. Ни сети, ни заказов, ни денег."""
from __future__ import annotations

import copy
import os

import clore_api as CA
import clore_driver as D


def server(sid=7, cena=12.0, down=1000, disk=200, mrl=48):
    return {'id': sid, 'rented': False, 'allowed_coins': ['USD-Blockchain'], 'price': {'on_demand': {'USD-Blockchain': cena}}, 'reliability': 0.99,
            'rating': {'cnt': 50, 'avg': 4.9}, 'mrl': mrl,
            'specs': {'gpu': '1x NVIDIA GeForce RTX 5090', 'disk': f'NVMe {disk} GB', 'ram': 64, 'net': {'down': down, 'up': 500}, 'cpus': '16/32', 'pcie_rev': 4, 'pcie_width': 16,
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

    def __init__(self, chasy, zagruzka_s=300, lag=0, cancel_error='', ne_sozdaet=False, otkaz='', obryv=False, status_s=None):
        self.status_s = status_s                       # когда площадка сама пишет «запущен» (None — вместе с откликом контейнера)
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
                                'pub_cluster': ['n1.example'], 'tcp_ports': [f'22:{2800 + body["renting_server"]}']})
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
                zapushchen = self.zagruzka(o['si']) if self.status_s is None else self.status_s
                o = {**o, 'mon_container': 2 if self.k() - o['ct'] >= zapushchen else 0}
            out.append(o)
        return out

    def cancel_order(self, oid, prichina=None):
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

    def __init__(self, clore, smert_s=None, port_zanyat=False, obryv_tunnelya=False, smi='NVIDIA GeForce RTX 5090, 580.95.05'):
        self.smi = smi                                 # ответ nvidia-smi: строка, {сервер: строка} или None (команда падает)
        self.clore, self.smert_s, self.port_zanyat, self.obryv_tunnelya = clore, smert_s, port_zanyat, obryv_tunnelya
        self.cmds, self.files, self.tunnels = [], {}, []

    def __call__(self, host, port, known_hosts):
        self.host, self.port = host, port
        return self

    def zakaz(self):
        """Заказ, к которому идёт этот ssh: по порту (у каждого заказа свой); без совпадения — первый."""
        zs = [o for o in self.clore.orders if o['id'] != 1]
        return next((o for o in zs if f'22:{getattr(self, "port", "")}' in o.get('tcp_ports', [])), zs[0] if zs else None)

    def zhiva(self):
        o = self.zakaz()
        if o is None:
            return False
        age = self.clore.k() - o['ct']
        return age >= self.clore.zagruzka(o['si']) and (self.smert_s is None or age < self.smert_s)

    def run(self, cmd, stdin=None, timeout=120):
        if not self.zhiva():
            return 255, 'Connection refused'
        self.cmds.append(cmd)
        if cmd.startswith('nvidia-smi'):
            si = self.zakaz()['si']
            smi = self.smi.get(si, 'NVIDIA GeForce RTX 5090, 580.95.05') if isinstance(self.smi, dict) else self.smi
            return (9, 'NVIDIA-SMI has failed') if smi is None else (0, smi + '\n')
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


class FakeSSHMulti(FakeSSH):
    """Несколько заказов одной группы («по 3»): на каждое подключение — свой вид со своим портом; списки команд, файлов и туннелей общие."""

    def __init__(self, *a, otvet=None, **kw):
        super().__init__(*a, **kw)
        self.otvet = otvet or {}                       # {сервер: текст отказа ssh, пока машина не поднялась} — для проверки диагностики

    def __call__(self, host, port, known_hosts):
        v = copy.copy(self)
        v.host, v.port = host, port
        return v

    def run(self, cmd, stdin=None, timeout=120):
        if not self.zhiva():
            o = self.zakaz()
            return 255, self.otvet.get(o['si'] if o else None, 'Connection refused')
        return super().run(cmd, stdin, timeout)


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
