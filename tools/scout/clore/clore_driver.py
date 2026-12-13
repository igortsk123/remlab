#!/usr/bin/env python3
"""Clore.ai как вторая площадка машин для пробы формы/краски (T-20261213-clore-driver; владелец TG 5941/5949, совет 330 §2–§4).

Замер ведёт ТОТ ЖЕ `trellis_trial.run()` — он не менялся. Здесь только то, что он ждёт от площадки Salad:
  • `CloreMG.api(путь, метод, тело)` — «создать» (тело запоминаем, денег нет), «/start» (create_order — отсюда идут деньги), «GET /имя»;
  • `CloreBR.group_state / instances / stop_and_verify` — из `my_orders`, ssh и `cancel_order`;
  • `gw_factory` — тот же `Gateway`, но к `127.0.0.1` через ssh-туннель (`-L …:8000`).
Свежий код воркера и его окружение едут на машину по ssh (файлом и через stdin, не в заказе: у Clore env — ≤30 переменных по ≤1536 знаков,
а код ≈120 КБ); в заказе — только `ports {"22":"tcp"}` и `NVIDIA_VISIBLE_DEVICES`. Ключ Salad на чужую машину НЕ уходит.

Сторожа (сигнал `run()` — `a.cap = 0`, причина — в `summary.stopped_by`): загрузка образа (mon_container 0→2) не дольше (образ ÷ сеть) × 1,5 и ≤45 мин;
мёртвая машина (ssh/туннель молчит 5 мин); 30 мин без хода; потолок денег СЧИТАЯ С СОЗДАНИЯ заказа (run() считает только с running).
Если умрёт сам драйвер — отдельный процесс `clore_driver.py storozh <состояние>` снимает заказ (пульс протух 10 мин, потолок, загрузка);
и сверху `rental_hours` заказа — потолок, округлённый вверх до часа.
"""
from __future__ import annotations

import base64
import json
import math
import os
import shlex
import socket
import subprocess
import sys
import threading
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SALAD = os.path.normpath(os.path.join(HERE, '..', 'salad'))
for _p in (HERE, SALAD, os.path.join(SALAD, 'trellis')):
    if _p not in sys.path:
        sys.path.append(_p)
import clore_api as CA  # noqa: E402

PORTY = {'22': 'tcp'}                                  # воркер ходит только через ssh-туннель, порт 8000 наружу не открываем
KLYUCH_SSH = '~/.ssh/clore_ed25519'
PAPKA = '~/remlab-logs/clore'
KARTA = '1x NVIDIA GeForce RTX 5090'
KOMISSIYA_USD = 0.10                                   # разовая за создание on-demand заказа, прожившего > 10 мин (совет 330 §4)
ZAPAS_POTOLKA = 0.03                                   # снимаем чуть раньше потолка: опрос и отмена тоже стоят денег
DISK_MIN_GB = 90.0                                     # 2 × сжатый образ + веса
ZAGRUZKA_OTBOR_S = 30 * 60.0                           # не берём машину, где образ по расчёту качается дольше
ZAGRUZKA_MAX_S = 45 * 60.0                             # предел ожидания загрузки при любой сети
ZAPAS_ZAGRUZKI = 1.5
MERTVA_S = 300.0
BEZ_HODA_S = 1800.0
PROBA_SSH_S = 20.0                                     # не чаще: run() опрашивает каждые несколько секунд
PULS_S = 30.0
PULS_PROTUH_S = 600.0
ENV_MAX_N, ENV_MAX_ODNA, ENV_MAX_VSEGO = 30, 1536, 12288      # пределы env в create_order (docs.clore.ai)
NE_NUZHNY = ('TRIAL_WORKER_Z', 'NVIDIA_DRIVER_CAPABILITIES', 'DEPLOYMENT_EPOCH')      # из env тела Salad: код едет файлом, остальное — служебное Salad


class CloreOtkaz(Exception):
    pass


def say(*a) -> None:
    print(time.strftime('%H:%M:%S', time.gmtime()), 'clore:', *a, flush=True)


# ——— выбор машины и тело заказа ———
def vremya_zagruzki_s(obraz_gib: float | None, down_mbit: float | None) -> float | None:
    if not obraz_gib or not down_mbit:
        return None
    return obraz_gib * 2 ** 30 * 8 / (down_mbit * 1e6)


def predel_zagruzki_s(obraz_gib: float | None, down_mbit: float | None) -> float:
    t = vremya_zagruzki_s(obraz_gib, down_mbit)
    return ZAGRUZKA_MAX_S if t is None else min(t * ZAPAS_ZAGRUZKI, ZAGRUZKA_MAX_S)


def set_vniz(server: dict):
    return (((server.get('specs') or {}).get('net') or {}).get('down'))


def vybrat_server(servers: list, obraz_gib: float, cena_max_h: float, gpu: str = KARTA) -> dict | None:
    """Свободный сервер: отсев `clore_api.podhodyat`, диск ≥ 90 ГБ, цена ≤ потолка, образ качается ≤ 30 мин; дешевле → быстрее сеть."""
    ok = []
    for s in CA.podhodyat(servers, gpu=gpu, disk_min=DISK_MIN_GB):
        t = vremya_zagruzki_s(obraz_gib, set_vniz(s))
        if CA.cena_v_sutki(s) / 24.0 <= cena_max_h and t is not None and t <= ZAGRUZKA_OTBOR_S:
            ok.append(s)
    return min(ok, key=lambda s: (CA.cena_v_sutki(s), -set_vniz(s))) if ok else None


def proverit_env(env: dict) -> None:
    dlinnye = [k for k, v in env.items() if len(str(v)) > ENV_MAX_ODNA]
    vsego = sum(len(k) + len(str(v)) for k, v in env.items())
    if len(env) > ENV_MAX_N or dlinnye or vsego > ENV_MAX_VSEGO:
        raise CloreOtkaz(f'env заказа вне пределов Clore: переменных {len(env)}, длинные {dlinnye}, всего {vsego} знаков')


def telo_zakaza(server: dict, obraz: str, chasy: int, pub: str = '') -> dict:
    env = {'NVIDIA_VISIBLE_DEVICES': 'all'}
    proverit_env(env)
    body = {'renting_server': server['id'], 'type': 'on-demand', 'currency': 'USD-Blockchain', 'image': obraz, 'ports': dict(PORTY), 'env': env,
            'autossh_entrypoint': False, 'rental_hours': chasy, 'required_price': CA.cena_v_sutki(server)}
    if pub:
        body['ssh_key'] = pub
    return body


def adres(order: dict | None) -> tuple[str, str] | None:
    """(хост, внешний порт ssh) из заказа: pub_cluster[0] + tcp_ports вида «22:2804»."""
    host = ((order or {}).get('pub_cluster') or [''])[0]
    port = next((p.split(':', 1)[1] for p in ((order or {}).get('tcp_ports') or []) if p.split(':', 1)[0] == '22' and ':' in p), '')
    return (host, port) if host and port else None


# ——— ssh ———
def svobodnyy_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class SSH:
    def __init__(self, host: str, port: str, known_hosts: str, key: str = KLYUCH_SSH):
        self.base = ['ssh', '-i', os.path.expanduser(key), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'StrictHostKeyChecking=accept-new',
                     '-o', f'UserKnownHostsFile={known_hosts}', '-p', str(port)]          # свой файл на заказ: тот же адрес у следующей аренды — другой ключ
        self.cel = f'root@{host}'

    def run(self, cmd: str, stdin: bytes | None = None, timeout: int = 120) -> tuple[int, str]:
        try:
            r = subprocess.run(self.base + [self.cel, cmd], input=stdin if stdin is not None else b'', capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, 'ssh: таймаут'
        except OSError as e:
            return 127, f'ssh: {type(e).__name__}'
        return r.returncode, (r.stdout + r.stderr).decode('utf-8', 'replace')

    def tunnel(self, lport: int):
        return subprocess.Popen(self.base + ['-N', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3', '-o', 'ExitOnForwardFailure=yes',
                                             '-L', f'127.0.0.1:{lport}:127.0.0.1:8000', self.cel], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ——— что едет на машину ———
def razobrat_komandu(command: list | None) -> tuple[str, str]:
    """Команда тела Salad (`trellis_trial.worker_command`) → (подготовка перед воркером, чем запускать python)."""
    if not command:
        raise CloreOtkaz('в теле нет команды с кодом воркера (образ-образец без своего кода) — на Clore так не запускаем')
    if command[:2] == ['bash', '-c']:
        pre, tail = command[2].rsplit('\nexec ', 1)
        return pre, tail.split(' -u ')[0]
    return '', command[0]


def paket(telo_salad: dict) -> tuple[bytes, str, str]:
    """(исходник воркера, env.sh, start.sh) из тела группы Salad: ровно то, что запустил бы Salad, включая список весов mv и pip-пины."""
    c = telo_salad['container']
    env = dict(c.get('environment_variables') or {})
    if 'TRIAL_WORKER_Z' not in env:
        raise CloreOtkaz('в теле нет кода воркера (TRIAL_WORKER_Z)')
    src = zlib.decompress(base64.b64decode(env['TRIAL_WORKER_Z']))
    env_sh = ''.join(f'export {k}={shlex.quote(str(v))}\n' for k, v in env.items() if k not in NE_NUZHNY)
    pre, python = razobrat_komandu(c.get('command'))
    start_sh = 'cd /opt/w || exit 1\n. ./env.sh\nmkdir -p "${HF_HOME:-/data/hf}" "${OUT_DIR:-/data/out}"\n' + (pre + '\n' if pre else '') + f'exec {python} -u /opt/w/worker.py\n'
    return src, env_sh, start_sh


def komanda_starta(metka: str) -> str:
    """Запуск один раз: повтор после обрыва ssh видит свою метку; чужой слушатель на :8000 (старый воркер из образа) — отказ, а не тихий старый код."""
    m = shlex.quote(metka)
    return (f'if [ "$(cat /opt/w/metka 2>/dev/null)" = {m} ]; then echo uzhe; exit 0; fi; '
            'python3 -c "import socket; socket.socket().bind((\'0.0.0.0\', 8000))" || exit 98; '
            f'echo {m} > /opt/w/metka; nohup bash /opt/w/start.sh > /var/log/clore-worker.log 2>&1 < /dev/null & echo ok')


# ——— состояние на диске и сторож-процесс ———
def zapisat_json(path: str, d: dict) -> None:
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def tronut(path: str) -> None:
    with open(path, 'a', encoding='utf-8'):
        os.utime(path, None)


def zapustit_storozha(path: str) -> None:
    with open(path + '.storozh.log', 'ab') as log:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), 'storozh', path], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


def moy_zakaz(orders: list, server_id, t0: float):
    return next((o.get('id') for o in orders if o.get('si') == server_id and (o.get('ct') or 0) >= t0 - 60), None)


def snyat_zakaz(c, oid) -> str:
    """'' — заказ снят (или уже был снят: order_not_active); иначе текст ошибки."""
    try:
        c.cancel_order(oid)
    except CA.CloreError as e:
        if 'order_not_active' not in str(e):
            return str(e)[:200]
    except OSError as e:                              # URLError/таймаут: не знаем — повторить
        return f'нет ответа: {type(e).__name__}'
    return ''


def reshenie_storozha(st: dict, now: float, puls_vozrast_s: float) -> str:
    if st['cena_h'] * (now - st['t0']) / 3600.0 >= st['potolok'] - ZAPAS_POTOLKA:
        return 'potolok_deneg'
    if not st.get('zagruzhen') and now - st['t0'] >= st['zagruzka_max_s'] + MERTVA_S:      # первым снимает драйвер; здесь — с запасом
        return 'obraz_ne_zagruzilsya'
    if puls_vozrast_s >= PULS_PROTUH_S:
        return 'drayver_molchit'
    return ''


def storozh(path: str, c, clock=time.time, sleep=time.sleep) -> int:
    """Независимый от драйвера процесс: выходит, когда драйвер подтвердил снятие или сам снял заказ."""
    net = 0
    while True:
        with open(path, encoding='utf-8') as f:
            st = json.load(f)
        if st.get('snyat'):
            return 0
        oid = st.get('order_id')
        try:
            orders = c.my_orders()
            oid = oid or moy_zakaz(orders, st['server'], st['t0'])
            net = net + 1 if oid and not any(o.get('id') == oid for o in orders) else 0
        except (CA.CloreError, OSError) as e:
            say('сторож: my_orders не прочитан:', str(e)[:100])
        if net >= 3:
            say(f'сторож: заказа {oid} в my_orders нет — снимать нечего')
            return 0
        try:
            vozrast = clock() - os.path.getmtime(path + '.puls')
        except OSError:
            vozrast = clock() - st['t0']
        why = reshenie_storozha(st, clock(), vozrast)
        if why and oid:
            err = snyat_zakaz(c, oid)
            say(f'сторож: {why} → заказ {oid} ' + (f'❗ НЕ снят: {err}' if err else 'снят'))
            if not err:
                return 0
        elif why and clock() - st['t0'] > PULS_PROTUH_S:
            say(f'сторож: {why}, заказа в my_orders нет — выхожу')
            return 0
        sleep(PULS_S)


# ——— машина: один заказ ———
class CloreMashina:
    def __init__(self, c, server: dict, obraz: str, obraz_gib: float | None, cap_usd: float, name: str, *, ssh_factory=SSH, papka: str = PAPKA,
                 storozh_start=zapustit_storozha, gateway_cls=None, clock=time.time, sleep=time.sleep, pub: str = '', say_fn=say, puls: bool = True):
        self.c, self.server, self.obraz, self.name, self.say = c, server, obraz, name, say_fn
        self.cena_h = CA.cena_v_sutki(server) / 24.0
        self.potolok = cap_usd - KOMISSIYA_USD
        if self.potolok <= ZAPAS_POTOLKA:
            raise CloreOtkaz(f'потолок {cap_usd} меньше комиссии {KOMISSIYA_USD} + запас')
        self.predel_s = predel_zagruzki_s(obraz_gib, set_vniz(server))
        self.chasy = max(1, min(math.ceil(self.potolok / self.cena_h), int(server.get('mrl') or 10 ** 6)))
        self.ssh_factory, self.storozh_start, self.gateway_cls = ssh_factory, storozh_start, gateway_cls
        self.clock, self.sleep, self.pub, self.nado_puls = clock, sleep, pub, puls
        self.papka = os.path.expanduser(papka)
        self.path = os.path.join(self.papka, f'zakaz-{name}.json')
        self.telo_salad = None
        self.oid = self.t0 = self.t1 = self.ssh = self.tunnel = None
        self.otpravlen = self.snyat_ok = self.gotov = self.vorker = False
        self.prichina = ''
        self.lport = 0
        self.molchit_s = self.proba_t = self.hod_t = None
        self.net = 0
        self.metki: dict = {}
        self._puls_stop = threading.Event()

    # — деньги и состояние —
    def vremya_usd(self) -> float:
        return 0.0 if self.t0 is None else self.cena_h * ((self.t1 if self.t1 is not None else self.clock()) - self.t0) / 3600.0

    def trata(self) -> float:
        return 0.0 if self.t0 is None else self.vremya_usd() + KOMISSIYA_USD

    def status(self) -> str:
        return 'running' if self.otpravlen and not self.snyat_ok else 'stopped'

    def zapisat(self) -> None:
        zapisat_json(self.path, {'name': self.name, 'order_id': self.oid, 'server': self.server['id'], 'cena_h': self.cena_h, 't0': self.t0,
                                 'potolok': self.potolok, 'zagruzka_max_s': self.predel_s, 'zagruzhen': self.gotov, 'snyat': self.snyat_ok})

    def _puls(self) -> None:
        while not self._puls_stop.wait(PULS_S):
            tronut(self.path + '.puls')

    # — создать / найти / снять —
    def najti(self, proby: int = 1):
        for i in range(proby):
            self.oid = moy_zakaz(self.c.my_orders(), self.server['id'], self.t0)
            if self.oid is not None:
                self.zapisat()
                break
            if i + 1 < proby:
                self.sleep(3)
        return self.oid

    def sozdat(self) -> None:
        """create_order не больше одного раза, пока не ясно, что прошлый отвергнут; номер заказа — из my_orders (create_order отвечает только {code: 0})."""
        if self.snyat_ok:
            raise CloreOtkaz('заказ уже снят — для новой работы нужна новая машина')
        if not self.otpravlen:
            paket(self.telo_salad)                                      # нет кода воркера — отказ ДО денег
            body = telo_zakaza(self.server, self.obraz, self.chasy, self.pub)
            os.makedirs(self.papka, exist_ok=True)
            self.t0, self.otpravlen = self.clock(), True
            self.zapisat()                                              # сторож видит аренду раньше, чем пришёл ответ
            tronut(self.path + '.puls')
            self.storozh_start(self.path)
            if self.nado_puls:
                threading.Thread(target=self._puls, name='clore-puls', daemon=True).start()
            try:
                self.c.create_order(body)
            except CA.CloreError:                                       # сервер ответил отказом: заказа нет (обрыв связи — другое исключение, заказ МОГ создаться)
                self.otpravlen, self.t0 = False, None
                self._puls_stop.set()
                raise
            self.say(f'заказ отправлен: сервер {self.server["id"]}, {self.cena_h:.3f} долл/ч, аренда ≤{self.chasy} ч, загрузка образа ≤{self.predel_s / 60:.0f} мин')
        if self.oid is None and self.najti(6) is None:
            raise CloreOtkaz('заказ отправлен, но номера в my_orders нет')

    def zakaz(self) -> dict | None:
        return next((o for o in self.c.my_orders() if o.get('id') == self.oid), None)

    def zakryt_tunnel(self) -> None:
        if self.tunnel is not None and self.tunnel.poll() is None:
            self.tunnel.terminate()
        self.tunnel = None

    def snyat(self) -> bool:
        """True — подтверждено: заказа в my_orders нет."""
        if not self.otpravlen or self.snyat_ok:
            return True
        self.zakryt_tunnel()
        try:
            if self.oid is None and self.najti(3) is None:
                if self.clock() - self.t0 < 120:                          # список мог отстать — вызывающий повторит
                    return False
            else:
                err = snyat_zakaz(self.c, self.oid)
                if err:
                    self.say(f'❗ cancel_order {self.oid} не прошёл: {err}')
                    return False
                if self.zakaz() is not None:
                    return False
        except (CA.CloreError, OSError) as e:
            self.say('❗ снятие не подтверждено:', str(e)[:150])
            return False
        self.snyat_ok, self.t1 = True, self.clock()
        self._puls_stop.set()
        self.zapisat()
        self.say(f'заказ {self.oid} снят, траты ≈{self.trata():.3f} долл')
        return True

    # — вход на машину —
    def razvernut(self) -> None:
        src, env_sh, start_sh = paket(self.telo_salad)
        for cmd, data in (('mkdir -p /opt/w', None), ('umask 077; cat > /opt/w/worker.py', src), ('umask 077; cat > /opt/w/env.sh', env_sh.encode()),
                          ('umask 077; cat > /opt/w/start.sh', start_sh.encode()), (komanda_starta(self.name), None)):
            rc, out = self.ssh.run(cmd, stdin=data)
            if rc == 98:
                self.prichina = 'port_8000_zanyat'
                raise CloreOtkaz('на :8000 уже кто-то слушает (старый воркер из образа?)')
            if rc != 0:
                raise OSError(f'ssh rc {rc}: {out[-200:]}')
        self.vorker = True
        self.say(f'воркер запущен: код {len(src)} байт по ssh')

    def svyaz(self, o: dict) -> bool:
        if o.get('online') is False:
            return False
        if self.tunnel is not None and self.tunnel.poll() is None:
            return True
        self.tunnel = None
        a = adres(o)
        if a is None:
            return False
        if self.ssh is None:
            self.ssh = self.ssh_factory(a[0], a[1], os.path.join(self.papka, f'known_hosts-{self.name}'))
        if self.ssh.run('true', timeout=30)[0] != 0:
            return False
        if not self.gotov:
            self.gotov, self.hod_t = True, self.clock()
            self.zapisat()
            self.say(f'машина отвечает по ssh: {(self.clock() - self.t0) / 60:.1f} мин от создания')
        try:
            if not self.vorker:
                self.razvernut()
        except (OSError, CloreOtkaz) as e:
            self.say('развёртывание не вышло:', str(e)[:200])
            return False
        self.lport = self.lport or svobodnyy_port()
        self.tunnel = self.ssh.tunnel(self.lport)
        self.sleep(1)
        return self.tunnel.poll() is None

    def shag(self) -> str | None:
        """Один опрос: 'running' (воркер запущен, туннель открыт) · 'downloading' (ждём) · None (машины нет). Причина снятия — в `prichina`."""
        if not self.otpravlen or self.snyat_ok:
            return None
        t = self.clock()
        if self.vremya_usd() >= self.potolok - ZAPAS_POTOLKA:
            self.prichina = self.prichina or 'potolok_deneg'
        try:
            if self.oid is None and self.najti() is None:
                o = {}
                if t - self.t0 >= 120:                        # обрыв на create_order, и заказ так и не появился
                    self.prichina = self.prichina or 'zakaz_ne_poyavilsya'
            else:
                o = self.zakaz()
        except CA.CloreError as e:
            self.say('my_orders не прочитан:', str(e)[:100])
            return 'running' if self.tunnel is not None else 'downloading'
        if o is None:
            self.net += 1
            if self.net >= 3:
                self.prichina = self.prichina or 'zakaza_net'
            return None
        self.net = 0
        est = False
        if self.tunnel is not None and self.tunnel.poll() is None and o.get('online') is not False:
            est = True
        elif self.tunnel is not None or self.proba_t is None or t - self.proba_t >= PROBA_SSH_S:      # упавший туннель поднимаем сразу
            self.proba_t = t
            est = self.svyaz(o)
        if est:
            self.molchit_s = None
        else:
            mon2 = str(o.get('mon_container')) == '2'
            if not self.gotov and not mon2:                  # образ ещё качается: молчание — не признак смерти
                self.molchit_s = None
                if t - self.t0 >= self.predel_s:
                    self.prichina = self.prichina or 'obraz_ne_zagruzilsya'
            else:
                self.molchit_s = t if self.molchit_s is None else self.molchit_s
                if t - self.molchit_s >= MERTVA_S:
                    self.prichina = self.prichina or 'mashina_mertva'
        if self.gotov and t - self.hod_t >= BEZ_HODA_S:
            self.prichina = self.prichina or 'net_hoda_30_min'
        return 'running' if est else 'downloading'

    def otmetit_hod(self, vid: str, mark) -> None:
        if self.metki.get(vid) != mark:
            self.metki[vid] = mark
            self.hod_t = self.clock()

    def gw_factory(self, base: str, key: str):
        """`base` и `key` от run() — Salad; на Clore идём в свой конец туннеля и ключ Salad не передаём."""
        cls = self.gateway_cls
        if cls is None:
            import trellis_trial as TT
            cls = TT.Gateway
        return HodGateway(cls(f'http://127.0.0.1:{self.lport}', 'clore'), self)


class HodGateway:
    """Шлюз + отметка «есть ход»: фаза и докачка весов, состояние задания, принятое задание, скачанный результат."""

    def __init__(self, inner, m: CloreMashina):
        self.inner, self.m = inner, m

    def call(self, method: str, path: str, body: dict | None = None, timeout: int = 60, raw: bool = False):
        code, d = self.inner.call(method, path, body, timeout, raw)
        if 200 <= code < 300:
            if path == '/health' and isinstance(d, dict):
                self.m.otmetit_hod('health', (d.get('phase'), (d.get('progress') or {}).get('hf_gb'), d.get('warm')))
            elif path.startswith('/job/') and isinstance(d, dict):
                self.m.otmetit_hod('job', (path, d.get('status'), d.get('stage'), d.get('step')))
            elif path == '/generate' or path.startswith('/glb/'):
                self.m.otmetit_hod('rezultat', (method, path, self.m.clock()))
        return code, d


# ——— то, что run() ждёт вместо migrate_groups и bench_run ———
class CloreMG:
    API = CA.API

    def __init__(self, m: CloreMashina, base_mg, release=None):
        self.m, self.base, self._release, self.sozdana = m, base_mg, release, False

    def env_from_file(self) -> None:
        self.base.env_from_file()
        os.environ.setdefault('SALAD_API_KEY', 'clore-bez-klyucha')      # run() читает переменную; на Clore она никуда не уходит

    def ghcr_auth(self):
        """Только для чтения манифеста образа здесь же; в заказ Clore не кладётся."""
        try:
            return self.base.ghcr_auth()
        except (OSError, KeyError, ValueError):
            return None

    def _osvobodit(self, name: str) -> None:
        if self._release is not None:                  # ворота предела машин Salad резервируют место на любой create/start — машина Clore его не занимает
            self._release(name)

    def api(self, path: str, method: str = 'GET', body: dict | None = None):
        if path == '':
            if method == 'GET':
                return 200, {'items': []}
            self.m.telo_salad, self.sozdana = body, True
            self._osvobodit(self.m.name)
            return 201, {}
        name = path.strip('/').split('/')[0]
        if name != self.m.name or not self.sozdana:
            return 404, {}
        if method == 'POST' and path.endswith('/start'):
            self._osvobodit(name)
            try:
                self.m.sozdat()
            except (CA.CloreError, CloreOtkaz) as e:
                say('заказ не создан:', str(e)[:200])
                return 400, {'detail': str(e)[:200]}
            return 202, {}
        if method == 'POST' and path.endswith('/stop'):
            return (202 if self.m.snyat() else 500), {}
        if method == 'GET':
            return 200, {'current_state': {'status': self.m.status()}, 'networking': {'dns': 'clore-tunnel'}, 'replicas': 1}
        return 400, {'detail': 'Clore: такого запроса нет'}


class CloreBR:
    def __init__(self, m: CloreMashina, a):
        self.m, self.a = m, a

    def group_state(self, name: str):
        return 200, self.m.status(), {}

    def instances(self, name: str):
        bylo = self.m.prichina
        st = self.m.shag()
        if self.m.prichina and not bylo:
            self.m.say(f'!! снимаю машину: {self.m.prichina} (траты ≈{self.m.trata():.3f} долл)')
        if self.m.prichina:
            self.a.cap = 0.0                   # run() проверяет `cost >= a.cap` сразу после этого опроса — выходит и гасит
        return 200, [] if st is None else [{'id': f'clore-{self.m.oid}', 'machine_id': f'clore-{self.m.server["id"]}', 'state': st}]

    def stop_and_verify(self, name: str, timeout_s: int = 300) -> bool:
        return self.m.snyat()


class BezSalad:
    """Вместо `PullGuard` Salad (он пересаживает машины через API Salad): загрузку образа сторожит `CloreMashina.shag`."""

    def __init__(self, m: CloreMashina):
        self.m, self.culls = m, 0
        self.verdict_kw = {'max_total_min': m.predel_s / 60.0}

    def configure(self, image_gib) -> None:
        pass

    def step(self, t: float, ins: list) -> bool:
        return False

    @property
    def give_up(self) -> str:
        return f'Clore: {self.m.prichina}' if self.m.prichina else ''


def zapusk(a, m: CloreMashina, base_mg, **run_kw) -> int:
    """`trellis_trial.run()` на машине Clore. `a` — те же аргументы, что у пробы на Salad. Заказ снимается при любом исходе."""
    import kit_driver as KD
    import trellis_trial as TT
    prof = KD.resource_profile(TT.WORK_TYPES.get(a.model, ''))
    if name_of(a) != m.name:
        raise CloreOtkaz(f'имя машины {m.name} ≠ имя прогона {name_of(a)}')
    bylo_card, bylo_ceny, cap = dict(TT.CARD), dict(TT.LIVE_PRICES), a.cap
    TT.CARD.update(class_name=prof['card'], class_id='clore')                  # карта из профиля = «своя»: за классами Salad не ходим
    a.gpu_fetch = lambda: [{'name': prof['card'], 'id': 'clore', 'prices': [{'priority': a.tier, 'price': m.cena_h}]}]
    a.card = a.gpu = a.reuse = None
    a.tier_fallback = False                                                    # лестница тарифов — про Salad
    mg = CloreMG(m, base_mg, KD.ceiling_release)
    out = None
    try:
        rc = TT.run(a, mg, CloreBR(m, a), gw_factory=m.gw_factory, sleep=m.sleep, clock=m.clock, pull_guard=lambda name: BezSalad(m),
                    driver_gate=lambda name, bad: KD.DriverGate(name, bad, max_culls=0), **run_kw)      # негодный драйвер — гасим, не «пересаживаем»
        out = a.out
    finally:
        if not KD.stop_until_verified(m.snyat, m.name, say, m.sleep, m.clock):
            say(f'❗ заказ {m.oid} на Clore НЕ подтверждён снятым — проверить в кабинете')
        TT.CARD.clear()
        TT.CARD.update(bylo_card)
        TT.LIVE_PRICES.clear()
        TT.LIVE_PRICES.update(bylo_ceny)
        a.cap = cap
    sp = os.path.join(out, f'summary-{m.name}.json') if out else ''
    if sp and m.t0 is not None and os.path.exists(sp):                        # деньги Clore идут с создания заказа, а не с running — в сводку настоящие
        with open(sp, encoding='utf-8') as f:
            d = json.load(f)
        d.update(ploshchadka='clore', order_id=m.oid, server=m.server['id'], cap_usd=cap, cost_usd_est=round(m.trata(), 3), stop_verified=m.snyat_ok)
        if m.prichina:
            d['stopped_by'] = m.prichina
            rc = 1
        zapisat_json(sp, d)
    return rc


def name_of(a) -> str:
    return f'trial-{a.model}-{a.suffix}'


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == 'storozh':
        return storozh(argv[1], CA.Clore(CA.chitat_klyuch()))
    print('запуск: clore_driver.py storozh <файл состояния>; сам замер — zapusk() из кода', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
