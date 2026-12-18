"""«Поправить рамкой» на /try, К5в (Z44): правка из очереди → цикл воркера → журнал → версия. Фейковый прод на 127.0.0.1, фейковая модель в дочернем процессе.
Окружение CI-job floorplan. Живых вызовов нет: сборка результата и тура подменены (`podmena` в `dorabotka_try_cikl.vypolnit`)."""
import base64
import hashlib
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / 'tools' / 'floorplan'
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(HERE))
import dorabotka_try_cikl as OC  # noqa: E402
import dorabotka_try_worker as W  # noqa: E402
import worker as wk  # noqa: E402
from test_dorabotka_sliyanie import FA, FW, el, plan  # noqa: E402
from test_worker import TOKEN, mk  # noqa: E402,F401 — фикстура `mk` (сам воркер с фейковыми стадиями)

JID = 'AbCdEfGhIjKlMnOpQrStUv'
RID = 'RbCdEfGhIjKlMnOpQrStUv'
LEASE = 'L' * 32

# Дочерний процесс правки: настоящий `vypolnit` и настоящий журнал К3, но модель и сборка — фейковые (план = база с окном win1 сдвинутым на 0.3 м).
FAKE_OBLAST = r'''
import json, os, sys, types
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
import dorabotka_try_cikl as OC
wd = sys.argv[-1]
rezhim = os.environ['FAKE_OBLAST']
storozh = types.ModuleType('dorabotka_storozh')
class OtkazPerenosa(Exception):
    prichina = 'x'
storozh.OtkazPerenosa = OtkazPerenosa
storozh.perenesti = lambda st, nov, vne: None
storozh.proverit = lambda st, nov, vne: []
sys.modules['dorabotka_storozh'] = storozh
def chitat(vdir, tekst, img, dop):
    if rezhim == 'kosyak':
        raise SystemExit(7)
    if rezhim == 'pozzhe':
        import dorabotka_try_worker as W
        raise W.Pozzhe('окно лимита занято')
    p = json.loads(tekst.split('Текущий план:\n```json\n')[1].rsplit('\n```', 1)[0])
    for o in p['levels'][0]['openings']:
        if o['id'] == 'win1':
            o['offset'] = 1.3
    if rezhim == 'vne':
        for w in p['levels'][0]['walls']:
            if w['id'] == 'sh':
                w['to'] = [2, 1.6]
    return json.dumps(p, ensure_ascii=False)
kom = lambda res, p: [{'panel': 'p0', 'src_id': 'r1', 'id': 'a'}, {'panel': 'p0', 'src_id': 'r2', 'id': 'b'}, {'panel': 'p0', 'src_id': 'r3', 'id': 'c'}]
itog = OC.vypolnit(wd, podmena=dict(chitat=chitat, sborka_result=lambda p: {'plan': p}, komnaty_novye=kom, sborka_tur=lambda res, p, b, vne: {'tur': 'novyj'}))
open(wd + '/itog.json.part', 'w').write(json.dumps(itog, ensure_ascii=False)); os.replace(wd + '/itog.json.part', wd + '/itog.json')
'''


class Prod:
    def __init__(self):
        self.reqs, self.queue = [], []
        self.lease = None
        self.plan = plan()
        self.base = json.dumps({'trial': {'panels': [{'id': 'p0', 'rooms': [{'id': 'a', 'src_id': 'r1'}, {'id': 'b', 'src_id': 'r2'}, {'id': 'c', 'src_id': 'r3'}]}]}}).encode()
        self.zhurnal = None
        self.zhurnal_status = 200
        self.versions, self.fails, self.order = [], [], []
        self.lock = threading.Lock()

    def by(self, path):
        return [b for p, b, _ in self.reqs if p == path]


def make_handler(prod):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body=None, raw=None):
            data = raw if raw is not None else json.dumps(body or {}).encode()
            self.send_response(code)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def fenced(self, b):
            L = prod.lease
            return L and b.get('id') == L['id'] and b.get('attempt') == L['attempt'] and b.get('leaseToken') == L['leaseToken']

        def lease_ok(self):
            L = prod.lease
            return L and self.headers.get('X-Trial-Lease') == L['leaseToken'] and self.headers.get('X-Trial-Attempt') == str(L['attempt'])

        def do_GET(self):
            with prod.lock:
                prod.reqs.append((self.path, None, dict(self.headers)))
            if self.path == '/api/health':
                return self.send(200, {'ok': True})
            if self.headers.get('Authorization') != f'Bearer {TOKEN}':
                return self.send(401, {})
            if self.path == f'/api/trial/worker/rebuild/{RID}/oblast':
                if not self.lease_ok():
                    return self.send(409, {'error': 'lease_lost'})
                if prod.plan is None:
                    return self.send(410, {'error': 'plan_missing'})
                return self.send(200, {'ok': True, 'nomer': 1, 'oblasti': prod.lease['oblast']['oblasti'], 'bazaVersion': 1, 'plan': prod.plan, 'istoriya': []})
            if self.path == f'/api/trial/worker/rebuild/{RID}/base':
                if not self.lease_ok():
                    return self.send(409, {'error': 'lease_lost'})
                return self.send(200, raw=prod.base)
            self.send(404, {})

        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            with prod.lock:
                prod.reqs.append((self.path, b, dict(self.headers)))
            if self.headers.get('Authorization') != f'Bearer {TOKEN}':
                return self.send(401, {})
            if self.path == '/api/trial/worker/claim':
                if not b.get('paused') and prod.queue and b.get('rebuilds') and b.get('oblast'):
                    prod.lease = prod.queue.pop(0)
                    return self.send(200, {'ok': True, 'job': None, 'rebuild': prod.lease})
                return self.send(200, {'ok': True, 'job': None})
            if not self.fenced(b):
                return self.send(409, {'error': 'lease_lost'})
            if self.path == f'/api/trial/worker/rebuild/{RID}/zhurnal':     # = app/api/trial/worker/rebuild/[id]/zhurnal/route.ts: имена, ≥ 2 файла
                if prod.zhurnal_status != 200:
                    return self.send(prod.zhurnal_status, {'error': 'x'})
                prod.zhurnal = {k: base64.b64decode(v) for k, v in b['files'].items()}
                assert 'SOSTAV.json' in prod.zhurnal and len(prod.zhurnal) >= 2
                prod.order.append('zhurnal')
                return self.send(200, {'ok': True})
            if self.path == '/api/trial/worker/rebuild/publish':
                if prod.zhurnal is None:
                    return self.send(409, {'error': 'zhurnal_missing'})
                raw = b['bundle'].encode()
                if hashlib.sha256(raw).hexdigest() != b['sha256']:
                    return self.send(422, {'error': 'hash_mismatch'})
                prod.versions.append({'plan': b['plan'], 'bundle': json.loads(raw), 'zametki': b['zametki'], 'result': b.get('result')})
                prod.order.append('publish')
                return self.send(200, {'ok': True, 'version': len(prod.versions) + 1, 'repeated': False})
            if self.path == '/api/trial/worker/rebuild/heartbeat':
                return self.send(200, {'ok': True, 'leaseUntil': 'x'})
            if self.path == '/api/trial/worker/rebuild/fail':
                prod.fails.append(b)
                prod.order.append('fail:' + b['code'])
                return self.send(200, {'ok': True, 'status': 'failed'})
            self.send(404, {})
    return H


@pytest.fixture
def prod():
    p = Prod()
    srv = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    p.url = f'http://127.0.0.1:{srv.server_address[1]}'
    yield p
    srv.shutdown()


@pytest.fixture
def oblast(prod, mk, tmp_path, monkeypatch):
    """→ run(rezhim='ok', osnova=True, flag='1'): одна правка рамкой из очереди; воркер крутится, пока задание не закрыто."""
    script = tmp_path / 'fake_oblast.py'
    script.write_text(FAKE_OBLAST)

    def run(rezhim='ok', osnova=True, flag='1', uroven=None):
        monkeypatch.setenv('FAKE_OBLAST', rezhim)
        if flag is None:
            monkeypatch.delenv('TRIAL_DORABOTKA', raising=False)
        else:
            monkeypatch.setenv('TRIAL_DORABOTKA', flag)
        prod.queue.append({'id': RID, 'jobId': JID, 'attempt': 1, 'leaseToken': LEASE, 'leaseUntil': 'x', 'kind': 'oblast', 'baseVersion': 1,
                           'result': {}, 'oblast': {'nomer': 1, 'oblasti': [{'n': 1, 'uroven': uroven, 'oblast_m': dict((FA if rezhim == 'vne' else FW)['oblast_m'])}], 'bazaVersion': 1}})
        if osnova:                                                    # рабочая папка исходного задания на этой машине
            o = tmp_path / 'trial' / JID / 'a1-000000'
            (o / 'etazhi' / 'run' / f'try-{JID}' / 'opus').mkdir(parents=True, exist_ok=True)
            (o / 'result.json').write_text('{}')
            from PIL import Image
            Image.new('RGB', (1300, 400), (240, 240, 240)).save(o / 'sheet.png')
        w = mk(stage_cmds={'oblast': [sys.executable, str(script), str(TOOLS), str(TOOLS.parent / 'scout')]})
        w.loop(max_iter=40)
        return w
    return run


def test_zadanie_dorabotki_iz_ocheredi_vzyato_i_zakryto(prod, oblast):
    """Правка рамкой из очереди: claim с навыком `oblast`, журнал К3 на сайте ДО публикации, версия с планом (окно сдвинуто) и туром, строка закрыта."""
    w = oblast()
    assert (RID, 'rebuilt') in w.done and prod.fails == []
    claim = prod.by('/api/trial/worker/claim')[0]
    assert claim['rebuilds'] is True and claim['oblast'] is True
    assert prod.order == ['zhurnal', 'publish']
    assert 'SOSTAV.json' in prod.zhurnal and any(n.startswith('01-') for n in prod.zhurnal)
    v = prod.versions[0]
    assert el(v['plan'], 'openings', 'win1')['offset'] == 1.3 and v['bundle'] == {'tur': 'novyj'} and v['result'] == {'plan': v['plan']}
    pub = prod.by('/api/trial/worker/rebuild/publish')[0]
    assert pub['id'] == RID and pub['jobId'] == JID and pub['attempt'] == 1 and pub['leaseToken'] == LEASE
    assert prod.by(f'/api/trial/worker/rebuild/{RID}/zhurnal')[0]['leaseToken'] == LEASE


def test_ramka_s_id_paneli_p0_na_plane_s_etazhom_L0_dohodit_do_versii(prod, oblast):
    """Как шлёт страница (uroven p0 — id панели), а в плане этаж L0 (T-20261218-ramka-020: так отказывал лист сотни 020 до модели): весь цикл до версии, отказа нет."""
    w = oblast(uroven='p0')
    assert (RID, 'rebuilt') in w.done and prod.fails == [] and prod.order == ['zhurnal', 'publish']
    assert prod.by(f'/api/trial/worker/rebuild/{RID}/oblast') and prod.plan['levels'][0]['id'] == 'L0'
    assert prod.lease['oblast']['oblasti'][0]['uroven'] == 'p0'
    assert el(prod.versions[0]['plan'], 'openings', 'win1')['offset'] == 1.3


def test_ramka_s_neizvestnym_etazhom_otkaz_bez_versii(prod, oblast):
    w = oblast(uroven='L7')
    assert prod.versions == [] and len(prod.fails) == 1 and (RID, 'rebuilt') not in w.done


def test_bez_flaga_navyk_oblast_ne_zayavlyaetsya(prod, oblast):
    w = oblast(flag=None)
    claims = prod.by('/api/trial/worker/claim')
    assert claims and all('oblast' not in c for c in claims)
    assert w.done == [] and prod.versions == [] and prod.fails == [] and len(prod.queue) == 1    # строка осталась в очереди

    prod.queue.clear()
    w2 = oblast(flag='0')
    assert all('oblast' not in c for c in prod.by('/api/trial/worker/claim')) and w2.done == []


def test_otkaz_vne_ramki_zhurnal_ushel_i_fail_otkaz_vne(prod, oblast):
    w = oblast('vne')
    assert prod.order == ['zhurnal', 'fail:otkaz_vne'] and prod.versions == []
    assert prod.fails[0]['retryable'] is False and (RID, 'fail:otkaz_vne:200') in w.done
    meta = json.loads(prod.zhurnal['08-meta.json'].decode('utf-8'))
    assert meta['itog'] == 'otkaz' and meta['prichina'] == W.PRICHINA_VNE


def test_net_osnovy_na_mashine_sbor_do_modeli(prod, oblast):
    w = oblast(osnova=False)
    assert prod.order == ['fail:sbor'] and prod.zhurnal is None and prod.versions == []
    assert 'нет рабочей папки' in prod.fails[0]['detail'] and (RID, 'fail:sbor:200') in w.done


def test_plana_net_na_sajte_sbor(prod, oblast):
    prod.plan = None
    oblast()
    assert prod.order == ['fail:sbor'] and prod.versions == []


def test_zhurnal_ne_prinyat_versii_net(prod, oblast):
    prod.zhurnal_status = 500
    oblast()
    assert prod.order == ['fail:zhurnal'] and prod.versions == [] and prod.zhurnal is None


def test_pozzhe_fail_pozzhe_bez_zhurnala(prod, oblast):
    oblast('pozzhe')
    assert prod.order == ['fail:pozzhe'] and prod.zhurnal is None and prod.fails[0]['retryable'] is False


def test_dochernij_upal_bez_itoga_sbor(prod, oblast):
    oblast('kosyak')
    assert prod.order == ['fail:sbor'] and 'без итога' in prod.fails[0]['detail']


def test_kody_sbya_i_navyki():
    assert OC.kod_sbya('журнал правки не записан', 'otkaz') == 'zhurnal'
    assert OC.kod_sbya('что-то', 'sbor') == 'sbor'
    assert OC.kod_sbya(W.PRICHINA_VNE, 'otkaz') == 'otkaz_vne'
    assert OC.kod_sbya('модель вернула не план', 'otkaz') == 'model'
    for c in ('pozzhe', 'otkaz_vne', 'zhurnal', 'model', 'sbor'):
        assert c in wk.REBUILD_CODES


def test_najti_osnovu(tmp_path):
    assert OC.najti_osnovu(tmp_path, JID) is None
    a = tmp_path / JID / 'a1-1'
    (a / 'etazhi' / 'run' / 'try-x' / 'opus').mkdir(parents=True, exist_ok=True)
    (a / 'result.json').write_text('{}')
    assert OC.najti_osnovu(tmp_path, JID) is None            # листа нет
    (a / 'sheet.png').write_bytes(b'x')
    assert OC.najti_osnovu(tmp_path, JID) == a
    (tmp_path / JID / 'a2-2' / 'etazhi' / 'run' / 'try-y' / 'opus').mkdir(parents=True, exist_ok=True)
    (tmp_path / JID / 'a2-2' / 'result.json').write_text('{}')
    (tmp_path / JID / 'a2-2' / 'sheet.png').write_bytes(b'x')
    os.utime(tmp_path / JID / 'a2-2', (1, 1))
    assert OC.najti_osnovu(tmp_path, JID) == a               # самая свежая
