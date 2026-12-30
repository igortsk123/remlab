"""Воркер DEV пробы для агентов (agent-trial-01, T-B) против поддельного сервера на 127.0.0.1 — без сети к проду.

Поддельный прод повторяет контракт ручек `app/api/trial/worker/*` (Bearer, ограждение id/attempt/leaseToken, paused →
job null, 409 — аренда потеряна); вместо стенда — поддельный `pipeline.py job` (режим из FAKE_MODE).
"""
import hashlib
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import worker as wk  # noqa: E402

TOKEN = 'T' * 32
JID = 'AbCdEfGhIjKlMnOpQrStUv'

FAKE_CHILD = r'''
import json, os, sys, time
a = sys.argv[1:]
W = a[a.index('--workdir') + 1]
mode = os.environ.get('FAKE_MODE', 'ok')
def put(name, text):
    open(os.path.join(W, name + '.tmp'), 'w').write(text); os.replace(os.path.join(W, name + '.tmp'), os.path.join(W, name))
open(os.path.join(W, 'argv.json'), 'w').write(json.dumps(a))
open(os.path.join(W, 'job-env.json'), 'w').write(json.dumps({k: v for k, v in os.environ.items() if k.startswith('TRIAL_JOB_')}))   # режим и возраст задания для вызывальщика (Z195-Э1)
put('stage', 'raster'); time.sleep(0.25)
put('stage', 'labels'); put('spent', '0.012')
if os.environ.get('FAKE_ASK'):           # читатель подписей лёг в кэш и написал вопрос человеку (ask_areas.write_ask)
    put('ask.json', os.environ['FAKE_ASK'])
time.sleep(0.25)
if mode == 'slow':
    put('slow-started', str(os.getpid())); time.sleep(60); put('slow-woke', '1')
if mode == 'crash':
    os._exit(9)
if mode == 'killed':                     # OOM / earlyoom: напечатал (без flush) и убит сигналом — строка должна остаться в журнале
    print('разбор: лист 1 из 1, VLM 4/9'); os.kill(os.getpid(), 9)
if mode in ('no_plan', 'capacity'):
    code = 'no_plan' if mode == 'no_plan' else 'waiting_capacity'
    put('error.json', json.dumps({'code': code, 'retryable': mode == 'capacity', 'detail': 'x'})); sys.exit(3)
if '--cache-only' in a:                  # план заново с текстом агента (Р2-текст): «лёг», если в тексте «A на B»
    if os.environ.get('FAKE_CACHE') == 'gone':
        put('error.json', json.dumps({'code': 'source_gone', 'retryable': False, 'detail': 'vlm cache missing'})); sys.exit(3)
    if os.environ.get('FAKE_REREAD'):    # «перечитать планировку» (T-20261111-02): заданный перечитанный результат
        open(os.path.join(W, 'listing-seen.txt'), 'w').write(open(a[a.index('--listing-file') + 1], encoding='utf-8').read())
        put('result.json', open(os.environ['FAKE_REREAD'], encoding='utf-8').read())
        if 'preview' in json.load(open(os.environ['FAKE_REREAD'])).get('source', {}):    # превью чертежа (T-20261112-52)
            open(os.path.join(W, 'source.webp'), 'wb').write(b'RIFF\x10\x00\x00\x00WEBPVP8 reread')
        sys.exit(0)
    if os.environ.get('FAKE_NAMES'):     # подписи плана с этими именами; текст — настоящим разбором `listing` (как bench.blind_gold)
        sys.path.insert(0, os.environ['FAKE_FP'])
        import listing
        names = os.environ['FAKE_NAMES'].split('|')
        labs, _ = listing.match([{'name': n, 'dims': None} for n in names],
                                listing.parse_listing(open(a[a.index('--listing-file') + 1], encoding='utf-8').read()))
        rooms = []
        for i, lb in enumerate(labs):
            r = {'id': f'p0-r{i}', 'name': lb['name'], 'kind': 'kitchen', 'flags': []}
            if lb.get('dims_src') == 'text':
                r['dims'] = {'w': round(lb['dims'][0] * 100, 1), 'd': round(lb['dims'][1] * 100, 1), 'src': 'listing'}
            rooms.append(r)
        n = sum(1 for r in rooms if 'dims' in r)
        put('result.json', json.dumps({'version': 1, 'units': 'cm', 'fake': True, 'reread': True,
                                       'scale': {'status': 'listing' if n else 'not_verified'}, 'panels': [{'id': 'p0', 'rooms': rooms}]}))
        sys.exit(0)
    if '--person-file' in a:             # числа человека (try-ploshchadi-01): свой файл, источник площади — person
        open(os.path.join(W, 'person-seen.json'), 'w').write(open(a[a.index('--person-file') + 1], encoding='utf-8').read())
        applied = os.environ.get('FAKE_PERSON', 'ok') == 'ok'
        rooms = [{'id': 'r1', 'kind': 'living', 'flags': []}, {'id': 'k1', 'kind': 'kitchen', 'flags': []},
                 {'id': 'b1', 'kind': 'bedroom', 'flags': []}]
        put('result.json', json.dumps({'version': 1, 'units': 'cm', 'fake': True, 'reread': True,
                                       'scale': {'status': 'listing', **({'areaSrc': 'person'} if applied else {})},
                                       'flags': ['area_from_person'] if applied else [], 'panels': [{'id': 'p0', 'rooms': rooms}]}))
        sys.exit(0)
    ok = ' на ' in open(a[a.index('--listing-file') + 1], encoding='utf-8').read()
    keep =os.environ.get('FAKE_KEEP_FLAG', '').split(',')         # эти комнаты и с текстом ждут проверки
    rooms = [{'id': 'r1', 'kind': 'living'}, {'id': 'k1', 'kind': 'kitchen'}, {'id': 'b1', 'kind': 'bedroom'}]
    for r in rooms:
        r['flags'] = ['dims_mismatch'] if r['id'] in keep or (not ok and r['id'] == 'r1') else []
    if ok:
        rooms[0]['dims'] = {'w': 420, 'd': 380, 'src': 'listing'}
    put('result.json', json.dumps({'version': 1, 'units': 'cm', 'fake': True, 'reread': True,
                                   'scale': {'status': 'listing' if ok else 'not_verified'}, 'panels': [{'id': 'p0', 'rooms': rooms}]}))
    sys.exit(0)
put('stage', 'walls'); time.sleep(0.25)
flagged = os.environ.get('FAKE_SIZE_FLAG', '').split(',')        # «размер не сошёлся» у этих комнат
rooms = [{'id': 'r1', 'kind': 'living'}, {'id': 'k1', 'kind': 'kitchen'}]
if os.environ.get('FAKE_BEDROOMS_IN_PLAN', '1') == '1':
    rooms.append({'id': 'b1', 'kind': 'bedroom'})
if os.environ.get('FAKE_NO_LIVING') == '1':                       # гостиной в плане нет (T-20261110-07)
    rooms = [r for r in rooms if r['kind'] != 'living']
for r in rooms:
    r['flags'] = ['dims_mismatch'] if r['id'] in flagged else []
res = {'version': 1, 'units': 'cm', 'fake': True, 'panels': [{'id': 'p0', 'rooms': rooms}]}
if os.environ.get('FAKE_PREVIEW'):       # превью чертежа (T-20261112-52, `pipeline.add_preview`)
    open(os.path.join(W, 'source.webp'), 'wb').write(b'RIFF\x10\x00\x00\x00WEBPVP8 fake')
    res['source'] = {'preview': {'w': 10, 'h': 10, 'crops': [{'panel': 'p0', 'sheet': [0, 0, 10, 10], 'at': [0, 0, 10, 10]}]}}
put('result.json', json.dumps(res))
'''

# ── поддельные стадии конвейера (`conveyor.py`): тот же интерфейс командной строки, что у настоящих ──
FAKE_BUNDLE = r'''
import json, os, sys
a = sys.argv[1:]
def opt(n):
    if n in a:
        i = a.index(n); v = a[i + 1]; del a[i:i + 2]; return v
scene, parts, out, old = opt('--scene'), opt('--parts'), opt('--out'), opt('--old')
release = (opt('--release') or '').split(',')
cams = '--no-cams' not in a
if not cams:
    a.remove('--no-cams')
walls = '--walls-only' in a      # итоговая версия без стадий мебели: комнаты «ждут подтверждения», не «подбираются»
if walls:
    a.remove('--walls-only')
idle = 'awaiting_confirm' if walls else 'pending'
jid, res = a
result = json.load(open(res))
mode = os.environ.get('FAKE_BUNDLE', 'ok')
sc = json.load(open(scene)) if scene else None
if mode == 'refuse' or (mode == 'leak' and sc and sc['status'] == 'ok'):
    print('сборка: отказ')
    print(json.dumps({'refusal': 'shop_leak' if mode == 'leak' else 'bad_result', 'detail': 'x'})); sys.exit(2)
got = {e['src_id']: e for e in (json.load(open(parts)) if parts else {}).get('apartment_rooms') or []}
rooms, n, pages = [], {}, []
for p in result['panels']:
    pages.append({'id': p['id'], 'rooms': []})
    for r in p['rooms']:
        n[r['kind']] = n.get(r['kind'], 0) + 1
        rid = 'living' if r['kind'] == 'living' and n['living'] == 1 else f"{r['kind']}-{n[r['kind']]}"
        pages[-1]['rooms'].append({'id': rid, 'src_id': r['id'], 'name': r.get('name'), 'bbox': r.get('bbox'),
                                   **({'edited': r['edited']} if r.get('edited') else {})})
        consent = rid in release or 'approx_consent' in (r.get('flags') or [])
        if r['kind'] in ('living', 'bedroom') and 'dims_mismatch' in (r.get('flags') or []) and not consent \
                and not (r['kind'] == 'living' and sc and sc['status'] == 'ok'):
            st, code = 'awaiting_check', 'dims_mismatch'
        elif r['kind'] == 'living':
            if sc is None:
                st, code = idle, None
            elif sc['status'] in ('ok', 'partial'):
                st, code = 'ready', None
            else:
                st, code = 'refused', (sc.get('refusal') or {}).get('code') or sc['status']
        elif r['kind'] == 'bedroom':
            e = got.get(r['id'])
            st, code = (e['furniture_state'], e.get('furniture_code')) if e else (idle, None)
        else:
            st, code = 'not_furnished', None
        rooms.append({'id': rid, 'kind': r['kind'], 'furniture_state': st, 'furniture_code': code})
data = {'apartment_rooms': rooms, 'pad': 'x' * int(os.environ.get('FAKE_BUNDLE_PAD', '0')), 'cams': cams,
        'trial': {'job_id': jid, 'complete': all(x['furniture_state'] != 'pending' for x in rooms), 'panels': pages}}
if os.environ.get('FAKE_BUNDLE_OLD'):                 # проверка R1: какую прежнюю версию получила сборка (в байтах версии она бы ломала повтор «та же версия»)
    data['old'] = old and os.path.basename(old)
json.dump(data, open(out, 'w'))
print(json.dumps({'ok': True}))
'''

FAKE_OPUS = r'''
import json, os, sys, time
a = sys.argv[1:]
out = a[a.index('--out') + 1]
jid, res, plan = a[0], a[1], a[2]
mode = os.environ.get('FAKE_OPUS', 'ok')
if mode == 'refuse':
    print(json.dumps({'refusal': 'no_rooms', 'detail': 'x'})); sys.exit(2)
if mode == 'sleep':                          # обрыв по сроку (027: 176 с при потолке 180 с под нагрузкой)
    time.sleep(60)
result = json.load(open(res))
rooms, pages, n = [], [], {}
for p in result['panels']:
    pages.append({'id': p['id'], 'rooms': []})
    for r in p['rooms']:
        n[r['kind']] = n.get(r['kind'], 0) + 1
        rid = 'living' if r['kind'] == 'living' and n['living'] == 1 else f"{r['kind']}-{n[r['kind']]}"
        pages[-1]['rooms'].append({'id': rid, 'src_id': r['id'], 'name': r.get('name'), 'bbox': r.get('bbox')})
        rooms.append({'id': rid, 'kind': r['kind'], 'furniture_state': 'ready', 'furniture_code': None,
                      'furniture_outcome': 'empty' if mode == 'empty' else 'furnished'})
data = {'apartment_rooms': rooms, 'opus': {'argv': a, 'plan': os.path.basename(plan)}, 'cams': '--no-cams' not in a,
        'trial': {'job_id': jid, 'complete': True, 'furniture': 'ready', 'panels': pages}}
json.dump(data, open(out, 'w'))
print(json.dumps({'ok': True}))
'''

FAKE_LIVING = r'''
import json, os, sys, time
jid = sys.argv[1]
mode = os.environ.get('FAKE_LIVING', 'ok')
d = os.path.join(os.environ['TRIAL_SCENES_ROOT'], jid)
os.makedirs(d, exist_ok=True)
if mode == 'slow':
    open(os.path.join(d, 'living-started'), 'w').write(str(os.getpid())); time.sleep(60); open(os.path.join(d, 'living-woke'), 'w').close()
if mode == 'crash':
    os._exit(9)
if mode == 'stale':                      # упала тихо: scene.json не обновлён (лежит от прошлого раза)
    sys.exit(0)
open(os.path.join(d, 'living-runs'), 'a').write('1')
res = json.load(open(sys.argv[2]))
main = next(((p['id'], x['id']) for p in res['panels'] for x in p['rooms'] if x['kind'] == 'living'), (None, None))
json.dump({'trial_id': jid, 'status': mode, 'room': {'panel': main[0], 'id': main[1]}, 'flags': []}, open(os.path.join(d, 'scene.json'), 'w'))
sys.exit({'ok': 0, 'partial': 3}.get(mode, 2))
'''

FAKE_BEDROOMS = r'''
import json, os, sys
jid, res, out, *dirty = sys.argv[1:]
if os.environ.get('FAKE_BEDROOMS') == 'crash':
    os._exit(9)
r = json.load(open(res))
dirty = {tuple(k) for k in json.load(open(dirty[0]))} if dirty else None    # правка комнаты: правленые пересобрать, прочие — как были
rooms = [{'id': f'bedroom-{i}', 'panel': p['id'], 'src_id': x['id'], 'furniture_state': 'ready',
          **({'rebuilt': (p['id'], x['id']) in dirty} if dirty is not None else {})}
         for i, (p, x) in enumerate(((p, x) for p in r['panels'] for x in p['rooms'] if x['kind'] == 'bedroom'), 1)]
json.dump({'rooms_geo': {}, 'apartment_rooms': rooms, 'variants': []}, open(out, 'w'))
'''


class Prod:
    """Состояние поддельного прода: очередь, файл, ответы по ручкам, журнал запросов."""

    def __init__(self):
        self.jobs, self.reqs = [], []
        self.lease = None
        self.input = b'\x89PNG fake'
        self.input_status = 200
        self.hb_status = 200
        self.result_codes = []
        self.bundle_codes = []
        self.bundles = []                       # принятые версии: {'sha', 'data'} — как манифест `trial_jobs.bundle_version/hash`
        self.plan = None                        # план агента для `GET …/<id>/plan` (режим 2 мебели по нейросети; нет — 404)
        self.base = None                        # байты версии-основы для `GET …/rebuild/<id>/base` (Z30 Ф2б); нет — 410
        self.rebuilds = []                      # очередь пересборок «Обустроить» (claim отдаёт после заданий)
        self.rebuild_codes = []                 # ответы …/rebuild/publish по очереди: (код, error)
        self.ask_codes = []                     # ответы …/worker/ask по очереди (пусто — 200)
        self.health = 200
        self.lock = threading.Lock()

    def add_job(self, **over):
        j = {'id': JID, 'kind': 'floorplan', 'attempt': 1, 'leaseToken': 'L' * 32, 'leaseUntil': 'x',
             'inputMime': 'image/png', 'inputBytes': len(self.input), 'inputHash': None, 'listingText': 'Lounge 3x4',
             'budgetUsd': 0.1, **over}
        self.jobs.append(j)

    def by(self, path):
        return [b for p, b, _ in self.reqs if p == path]


def make_handler(prod: Prod):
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

        def do_GET(self):
            with prod.lock:
                prod.reqs.append((self.path, None, dict(self.headers)))
            if self.path == '/api/health':
                return self.send(prod.health, {'ok': prod.health == 200})
            if self.headers.get('Authorization') != f'Bearer {TOKEN}':
                return self.send(401, {'ok': False})
            if self.path == f'/api/trial/worker/{(prod.lease or {}).get("id") or JID}/input':
                L = prod.lease
                if not L or self.headers.get('X-Trial-Lease') != L['leaseToken'] or \
                        self.headers.get('X-Trial-Attempt') != str(L['attempt']):
                    return self.send(409, {'error': 'lease_lost'})
                if prod.input_status != 200:
                    return self.send(prod.input_status, {'error': 'x'})
                return self.send(200, raw=prod.input)
            if self.path == f'/api/trial/worker/{JID}/plan' and prod.plan is not None:
                return self.send(200, {'plan': prod.plan})
            if self.path.startswith('/api/trial/worker/rebuild/') and self.path.endswith('/input'):   # = rebuild/[id]/input
                L = prod.lease
                if not L or self.path != f'/api/trial/worker/rebuild/{L["id"]}/input' or L.get('kind') not in ('listing', 'reparse') or \
                        self.headers.get('X-Trial-Lease') != L['leaseToken'] or self.headers.get('X-Trial-Attempt') != str(L['attempt']):
                    return self.send(409, {'error': 'lease_lost'})
                if prod.input_status != 200:
                    return self.send(prod.input_status, {'error': 'source_gone'})
                return self.send(200, raw=prod.input)
            if self.path.startswith('/api/trial/worker/rebuild/') and self.path.endswith('/base'):   # = rebuild/[id]/base (Z30 Ф2б)
                L = prod.lease
                if not L or self.path != f'/api/trial/worker/rebuild/{L["id"]}/base' or \
                        self.headers.get('X-Trial-Lease') != L['leaseToken'] or self.headers.get('X-Trial-Attempt') != str(L['attempt']):
                    return self.send(409, {'error': 'lease_lost'})
                return self.send(200, raw=prod.base) if prod.base is not None else self.send(410, {'error': 'base_missing'})
            self.send(404, {})

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            b = json.loads(self.rfile.read(n) or b'{}')
            with prod.lock:
                prod.reqs.append((self.path, b, dict(self.headers)))
            if self.headers.get('Authorization') != f'Bearer {TOKEN}':
                return self.send(401, {'ok': False})
            if self.path == '/api/trial/worker/claim':
                if not b.get('paused') and not prod.jobs and prod.rebuilds and b.get('rebuilds') and \
                        (prod.rebuilds[0].get('kind') != 'listing' or b.get('listing')) and \
                        (prod.rebuilds[0].get('kind') != 'reparse' or b.get('reparse')):
                    prod.lease = prod.rebuilds.pop(0)
                    return self.send(200, {'ok': True, 'job': None, 'rebuild': prod.lease})
                if b.get('paused') or not prod.jobs:
                    return self.send(200, {'ok': True, 'job': None})
                prod.lease = prod.jobs.pop(0)
                return self.send(200, {'ok': True, 'job': prod.lease})
            if self.path == '/api/trial/worker/rebuild/publish':   # = app/api/trial/worker/rebuild/publish/route.ts
                if not self.fenced(b) or b.get('jobId') != prod.lease.get('jobId'):
                    return self.send(409, {'error': 'lease_lost'})
                raw = b['bundle'].encode()
                if hashlib.sha256(raw).hexdigest() != b['sha256']:
                    return self.send(422, {'error': 'hash_mismatch'})
                if prod.rebuild_codes:
                    code, err = prod.rebuild_codes.pop(0)
                    return self.send(code, {'error': err})
                if ('result' in b and prod.lease.get('kind') not in ('listing', 'reparse')) or \
                        ('reparse' in b and prod.lease.get('kind') != 'reparse'):
                    return self.send(422, {'error': 'result_unexpected'})
                if b['sha256'] == prod.lease.get('baseSha') and 'result' not in b:    # та же страница и тот же result — `same`
                    return self.send(200, {'ok': True, 'version': prod.lease.get('baseVersion'), 'repeated': True})
                with prod.lock:
                    prod.bundles.append({'sha': b['sha256'], 'data': json.loads(raw), 'result': b.get('result'), 'reparse': b.get('reparse')})
                    return self.send(200, {'ok': True, 'version': len(prod.bundles), 'repeated': False})
            if self.path in ('/api/trial/worker/rebuild/heartbeat', '/api/trial/worker/rebuild/fail'):
                if prod.hb_status != 200 or not self.fenced(b):
                    return self.send(409, {'error': 'lease_lost'})
                return self.send(200, {'ok': True, 'leaseUntil': 'x', 'status': 'failed'})
            if self.path == '/api/trial/worker/heartbeat':
                if prod.hb_status != 200 or not self.fenced(b):
                    return self.send(409, {'error': 'lease_lost'})
                return self.send(200, {'ok': True, 'leaseUntil': 'x'})
            if self.path == '/api/trial/worker/result':
                code = prod.result_codes.pop(0) if prod.result_codes else 200
                if code == 200 and not self.fenced(b):
                    code = 409
                return self.send(code, {'ok': code == 200})
            if self.path == '/api/trial/worker/bundle':          # = app/api/trial/worker/bundle/route.ts (без проверки формы)
                if not self.fenced(b):
                    return self.send(409, {'error': 'lease_lost'})
                raw = b['bundle'].encode()
                if len(raw) > 8 * 1024 * 1024:
                    return self.send(413, {'error': 'too_large'})
                if hashlib.sha256(raw).hexdigest() != b['sha256']:
                    return self.send(422, {'error': 'hash_mismatch'})
                if prod.bundle_codes:
                    code = prod.bundle_codes.pop(0)
                    return self.send(code, {'error': 'x'})
                with prod.lock:
                    if prod.bundles and prod.bundles[-1]['sha'] == b['sha256']:
                        return self.send(200, {'ok': True, 'version': len(prod.bundles), 'repeated': True})
                    prod.bundles.append({'sha': b['sha256'], 'data': json.loads(raw)})
                    return self.send(200, {'ok': True, 'version': len(prod.bundles), 'repeated': False})
            if self.path == '/api/trial/worker/ask':             # = app/api/trial/worker/ask/route.ts: вопрос человеку под арендой задания
                if not self.fenced(b):
                    return self.send(409, {'error': 'lease_lost'})
                code = prod.ask_codes.pop(0) if prod.ask_codes else 200
                return self.send(code, {'ok': code == 200, 'stored': code == 200})
            if self.path == '/api/trial/worker/fail':
                return self.send(200 if self.fenced(b) else 409, {'ok': True, 'status': 'queued'})
            if self.path == f"/api/trial/worker/{b.get('id')}/source":   # = app/api/trial/worker/[id]/source/route.ts (Bearer, без аренды)
                return self.send(200, {'ok': True})
            self.send(404, {})
    return H


@pytest.fixture
def prod():
    p = Prod()
    srv = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(p))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    p.url = f'http://127.0.0.1:{srv.server_address[1]}'
    yield p
    srv.shutdown()


@pytest.fixture
def mk(prod, tmp_path, monkeypatch):
    monkeypatch.setenv('TRIAL_TOUR_WARM', '0')      # крючки фото тура (`render_tour`, T-20261118-20/13) в проверках выключены: иначе воркер включал бы настоящую машину рендера (платно)
    child = tmp_path / 'fake_pipeline.py'
    child.write_text(FAKE_CHILD)
    mem = tmp_path / 'meminfo'
    mem.write_text('MemTotal:       16000000 kB\nMemAvailable:    8000000 kB\n')

    stages = {}
    for name, src in (('bundle', FAKE_BUNDLE), ('opus', FAKE_OPUS), ('living', FAKE_LIVING), ('bedrooms', FAKE_BEDROOMS)):
        p = tmp_path / f'fake_{name}.py'
        p.write_text(src)
        stages[name] = [sys.executable, str(p)]

    def make(mode='ok', waiting=0, furnish=False, bedroom_stage=True, **over):
        monkeypatch.setenv('FAKE_MODE', mode)
        kw = dict(url=prod.url, token=TOKEN, worker_id='dev-test', base=tmp_path / 'trial', poll_s=0.05,
                  heartbeat_s=0.1, stage_poll_s=0.05, meminfo=str(mem), retry_s=0.01, kill_grace_s=2,
                  pipeline=[sys.executable, str(child)], furnish=furnish, scenes_root=tmp_path / 'scenes',
                  stage_cmds={**stages, 'bedrooms': stages['bedrooms'] if bedroom_stage else None})
        kw.update(over)
        cfg = wk.Cfg(**kw)
        return wk.Worker(cfg, waiting=lambda: waiting)
    make.mem = mem
    return make


def test_happy_path_claim_input_heartbeat_result(prod, mk):
    prod.add_job()
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(JID, 'done')]
    claims = prod.by('/api/trial/worker/claim')
    assert {k: v for k, v in claims[0].items() if k != 'instance'} == {'workerId': 'dev-test', 'version': wk.VERSION, 'paused': False}
    assert claims[0]['instance'] == wk.INSTANCE and len(wk.INSTANCE) == 32   # Z101: номер запуска — один на процесс
    hbs = prod.by('/api/trial/worker/heartbeat')
    assert len(hbs) >= 3 and {h['stage'] for h in hbs} <= set(wk.STAGES)
    assert hbs[0]['stage'] == 'raster' and {'labels', 'walls'} & {h['stage'] for h in hbs}
    assert all(h['id'] == JID and h['attempt'] == 1 and h['leaseToken'] == 'L' * 32 for h in hbs)
    res = prod.by('/api/trial/worker/result')
    assert len(res) == 1 and res[0]['result']['fake'] and res[0]['spentUsd'] == pytest.approx(0.012)
    assert prod.by('/api/trial/worker/fail') == []
    # все ручки воркера — с Bearer; файл — с аренды в заголовках, не в адресе
    assert all(h.get('Authorization') == f'Bearer {TOKEN}' for p, _, h in prod.reqs if p.startswith('/api/trial/'))
    wd = next((w.cfg.base / JID).iterdir())
    argv = json.loads((wd / 'argv.json').read_text())
    assert argv[argv.index('--mime') + 1] == 'image/png' and (wd / 'input.png').read_bytes() == prod.input
    assert (wd / 'listing.txt').read_text() == 'Lounge 3x4' and argv[argv.index('--cap-usd') + 1] == '0.1'


def test_partner_lane_claim_tolko_svoya_ochered(prod, mk, tmp_path, monkeypatch):
    """Воркер партнёров API (план partner-api-01, ❓331): тот же цикл, в claim — `lane: partner`, без пересборок; фото тура не заказывает."""
    pe = wk.Worker(wk.Cfg(base=tmp_path / 'pe', reader='etazhi', furnish=False, lane='partner', worker_id='papi-x'), api=object())
    te = wk.Worker(wk.Cfg(base=tmp_path / 'te', reader='etazhi', furnish=False), api=object())
    assert pe.rebuild_skills() == {} and te.rebuild_skills() == {'rebuilds': True, 'edit': True, 'fon': True}   # (−) /try на пути Этажей — edit и fon
    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    assert pe._tour_mod() is None                                                  # фото тура у партнёров нет и при включённых крючках
    monkeypatch.delenv('TRIAL_TOUR_WARM')
    # Z177 Д1/Д3: допуск воркера партнёров к пересборкам и к фото — только по своим флагам, по умолчанию выкл
    monkeypatch.setenv('TRIAL_PARTNER_REBUILDS', '1')
    assert pe.rebuild_skills() == {'rebuilds': True, 'edit': True, 'fon': True}   # только edit/fon (и oblast при TRIAL_DORABOTKA); listing/reparse партнёру нет
    pf = wk.Worker(wk.Cfg(base=tmp_path / 'pf', reader='scout', lane='partner', worker_id='papi-y'), api=object())
    assert pf.rebuild_skills() == {}                                               # не путь Этажей — пересборок нет и при флаге
    monkeypatch.delenv('TRIAL_PARTNER_REBUILDS')
    assert pe.rebuild_skills() == {}
    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    monkeypatch.setenv('TRIAL_PARTNER_FOTO', '1')
    assert pe._tour_mod() is not None                                              # TRIAL_PARTNER_FOTO=1 + TRIAL_TOUR_WARM=1 — фото тура у воркера партнёров включены
    assert te._tour_mod() is not None                                              # воркер /try — как был
    monkeypatch.delenv('TRIAL_TOUR_WARM')
    assert pe._tour_mod() is None                                                  # одного TRIAL_PARTNER_FOTO мало: машина фото греется только при TRIAL_TOUR_WARM=1
    monkeypatch.delenv('TRIAL_PARTNER_FOTO')
    prod.add_job()
    w = mk(worker_id='papi-test', lane='partner')
    w.loop(max_iter=1)
    claims = prod.by('/api/trial/worker/claim')
    assert claims and {k: v for k, v in claims[0].items() if k != 'instance'} == {'workerId': 'papi-test', 'version': wk.VERSION, 'paused': False, 'lane': 'partner'}


def test_z195_rezhim_i_vozrast_zadaniya_idut_v_okruzhenie_chteniya(prod, mk):
    """Z195-Э1: сервер прислал `vyzov` (режим и ВОЗРАСТ) — воркер кладёт их в окружение процесса чтения (`TRIAL_JOB_*`), по ним `vyzyvalshchik` решает «подписка / ждать / API»;
    возраст пересчитан в время по часам воркера. Блока нет (API выключен — ответ как на origin/main) — переменных нет, чтение по-старому."""
    prod.add_job(vyzov={'speed': 'queue', 'ageSec': 90061, 'startedAgoSec': 40, 'apiInSec': 0, 'failInSec': 0})
    w = mk()
    t0 = time.time()
    w.loop(max_iter=2)
    wd = next((w.cfg.base / JID).iterdir())
    e = json.loads((wd / 'job-env.json').read_text())
    assert e['TRIAL_JOB_SPEED'] == 'queue'
    assert t0 - 90061 - 5 < float(e['TRIAL_JOB_CREATED']) < time.time() - 90061 + 1
    assert t0 - 40 - 5 < float(e['TRIAL_JOB_STARTED']) < time.time() - 40 + 1


def test_z195_bez_bloka_vyzov_okruzhenie_chteniya_ne_trogaem(prod, mk):
    prod.add_job()
    w = mk()
    w.loop(max_iter=2)
    assert json.loads((next((w.cfg.base / JID).iterdir()) / 'job-env.json').read_text()) == {}


def test_partner_lane_iz_okruzheniya():
    assert wk.Cfg.from_env({}).lane == 'try'                                      # без переменной — прежний воркер /try
    c = wk.Cfg.from_env({'TRIAL_WORKER_LANE': 'partner', 'TRIAL_WORKER_ID': 'papi-dev', 'TRIAL_READER': 'etazhi'})
    assert (c.lane, c.worker_id, c.fon_mebel) == ('partner', 'papi-dev', False)  # фона мебели у партнёров на ступени 1 нет
    with pytest.raises(ValueError, match='papi-'):
        wk.Cfg.from_env({'TRIAL_WORKER_LANE': 'partner', 'TRIAL_WORKER_ID': 'dev-host'})   # имя не papi- — /try счёл бы его своим
    with pytest.raises(ValueError, match='TRIAL_WORKER_LANE'):
        wk.Cfg.from_env({'TRIAL_WORKER_LANE': 'partnr'})


def test_preview_of_drawing_sent_before_result(prod, mk, monkeypatch):
    """T-20261112-52: разбор сделал превью чертежа → воркер шлёт его (Bearer, base64) ДО результата и версий страницы, которые на
    него ссылаются; нет превью — ничего не шлёт."""
    import base64
    monkeypatch.setenv('FAKE_PREVIEW', '1')
    prod.add_job()
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(JID, 'done')]
    paths = [p for p, _, _ in prod.reqs]
    src = f'/api/trial/worker/{JID}/source'
    assert paths.count(src) == 1 and paths.index(src) < paths.index('/api/trial/worker/result')
    b = prod.by(src)[0]
    assert b['id'] == JID and base64.b64decode(b['webp']).startswith(b'RIFF') and b'WEBP' in base64.b64decode(b['webp'])
    assert [h for p, _, h in prod.reqs if p == src][0]['Authorization'] == f'Bearer {TOKEN}'


def test_no_preview_nothing_sent(prod, mk):
    prod.add_job()
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(JID, 'done')] and not any(p.endswith('/source') for p, _, _ in prod.reqs)


def test_heartbeat_right_after_claim_and_on_each_stage_change(prod, mk):
    """Прод метит время шага только по heartbeat (`lib/trial/repo-worker.ts:heartbeat`): таймер 30 с здесь не успел бы
    ни разу — удары должны прийти сразу после claim и на каждую смену шага, по одному на шаг."""
    prod.add_job()
    w = mk(heartbeat_s=30)
    w.loop(max_iter=1)
    assert w.done == [(JID, 'done')]
    assert [h['stage'] for h in prod.by('/api/trial/worker/heartbeat')] == ['raster', 'labels', 'walls']


@pytest.mark.parametrize('mode, code, retryable, after', [
    ('no_plan', 'no_plan', False, None), ('crash', 'pipeline_error', True, None), ('capacity', 'waiting_capacity', True, 30),
])
def test_pipeline_errors_go_to_fail(prod, mk, mode, code, retryable, after):
    prod.add_job()
    w = mk(mode)
    w.loop(max_iter=1)
    f = prod.by('/api/trial/worker/fail')
    assert len(f) == 1 and f[0]['code'] == code and f[0]['retryable'] is retryable
    assert f[0].get('retryAfterSec') == after and f[0]['spentUsd'] == pytest.approx(0.012)
    assert prod.by('/api/trial/worker/result') == []
    assert w.streak == (1 if mode == 'crash' else 0)          # вина файла и «DEV занят» — не сбой DEV


def test_pipeline_killed_by_signal_reason_has_signal_and_log_tail(prod, mk, monkeypatch):
    """T-20261110-05: разбор убит сигналом без `error.json` — в причине сбоя имя сигнала и последние строки журнала; вывод без буфера
    (10.11 `pipeline.log` был пуст: строки остались в буфере убитого процесса)."""
    monkeypatch.delenv('PYTHONUNBUFFERED', raising=False)      # без буфера — забота воркера, не окружения
    prod.add_job()
    w = mk('killed')
    w.loop(max_iter=1)
    f = prod.by('/api/trial/worker/fail')
    assert len(f) == 1 and f[0]['code'] == 'pipeline_error' and f[0]['retryable'] is True
    assert f[0]['detail'] == 'pipeline rc=-9 (SIGKILL) · разбор: лист 1 из 1, VLM 4/9'
    prod.reqs.clear()
    prod.add_job(attempt=2)                                    # своя папка попытки: журнал первой сюда не дописывается
    w = mk('crash')
    w.loop(max_iter=1)
    assert prod.by('/api/trial/worker/fail')[0]['detail'] == 'pipeline rc=9 · журнал пуст'


def test_child_failure_signal_names_and_tail(tmp_path):
    log = tmp_path / 'x.log'
    assert wk.child_failure('living', -15, log) == 'living rc=-15 (SIGTERM) · журнал пуст'
    log.write_text('\n'.join(f'строка {i}' for i in range(20)) + '\n\n')
    got = wk.child_failure('bedrooms', 137, log, lines=3)
    assert got == 'bedrooms rc=137 (128+SIGKILL) · строка 17 | строка 18 | строка 19'
    log.write_text('я' * 5000)
    got = wk.child_failure('pipeline', 1, log, max_chars=200)
    assert len(got) == 200 and got.startswith('pipeline rc=1 · …я')


def _lease_lost_in_stage(prod, root: Path, name: str):
    """Аренда «теряется» по СОБЫТИЮ — стадия дошла до своего долгого сна (файл `<name>-started`), а не по таймеру: под нагрузкой таймер
    срабатывал раньше самой стадии. → проверка после `loop`: стадию сняли посреди сна (процесса нет, `<name>-woke` не написан)."""
    pids: list = []

    def watch():
        def started():
            got = [p.read_text() for p in root.rglob(f'{name}-started')]
            if got and got[0]:
                pids.append(int(got[0]))
            return bool(pids)
        if _until(started):
            prod.hb_status = 409
    threading.Thread(target=watch, daemon=True).start()

    def check():
        assert pids, f'стадия «{name}» не началась'
        assert not list(root.rglob(f'{name}-woke')), 'воркер дождался конца стадии вместо снятия'
        with pytest.raises(ProcessLookupError):
            os.kill(pids[0], 0)
    return check


def test_lease_lost_kills_pipeline_and_reports_nothing(prod, mk, tmp_path):
    prod.add_job()
    w = mk('slow')
    stage_killed = _lease_lost_in_stage(prod, tmp_path, 'slow')
    w.loop(max_iter=1)
    stage_killed()
    assert w.done == [(JID, 'lost')]
    assert prod.by('/api/trial/worker/result') == [] and prod.by('/api/trial/worker/fail') == []


def test_timeout_kills_and_fails(prod, mk):
    prod.add_job()
    w = mk('slow', job_timeout_s=1.0)
    w.loop(max_iter=1)
    f = prod.by('/api/trial/worker/fail')
    assert [x['code'] for x in f] == ['timeout'] and f[0]['retryable'] is False


def test_input_lease_lost_and_deleted(prod, mk):
    # 409: аренда сменилась до скачивания — молча отпустить, ничего не слать
    prod.add_job()
    prod.input_status = 409
    w = mk()
    w.loop(max_iter=1)
    assert prod.by('/api/trial/worker/result') == [] and prod.by('/api/trial/worker/fail') == [] and w.done == []
    # 410: файл уже удалён (истёк срок) — fail internal без повтора
    prod.reqs.clear()
    prod.input_status = 410
    prod.add_job()
    w.loop(max_iter=1)
    f = prod.by('/api/trial/worker/fail')
    assert len(f) == 1 and f[0]['code'] == 'internal' and f[0]['retryable'] is False


def test_result_rejected_and_retried(prod, mk):
    prod.add_job()
    prod.result_codes = [503, 200]                 # первый ответ потерян/сбой — повтор того же тела
    w = mk()
    w.loop(max_iter=1)
    assert len(prod.by('/api/trial/worker/result')) == 2 and w.done == [(JID, 'done')]
    prod.reqs.clear()
    prod.add_job()
    prod.result_codes = [422]
    w.loop(max_iter=1)
    f = prod.by('/api/trial/worker/fail')
    assert [x['code'] for x in f] == ['pipeline_error'] and f[0]['retryable'] is False


def test_breaker_memory_from_meminfo(prod, mk):
    mk.mem.write_text('MemTotal:       16000000 kB\nMemAvailable:    2000000 kB\n')   # 1,9 ГБ < 3
    prod.add_job()
    w = mk()
    w.loop(max_iter=2)
    claims = prod.by('/api/trial/worker/claim')
    assert len(claims) == 2 and all(c['paused'] for c in claims)
    assert prod.jobs and w.done == []                # задание не тронуто, но «жив» отмечен
    assert w.breaker().startswith('memory')


def test_breaker_heavy_queue_and_health(prod, mk):
    w = mk(waiting=2)
    assert w.breaker() == 'heavy_queue 2 waiting'
    w = mk()
    prod.health = 503
    assert w.breaker() == 'prod_health'
    prod.health = 200
    assert w.breaker() == 'prod_health'              # кэш проверки здоровья — 30 с
    w.health = (0.0, False)
    assert w.breaker() is None


def test_breaker_after_three_dev_failures(prod, mk):
    w = mk('crash')
    for _ in range(3):
        prod.add_job()
        w.loop(max_iter=1)
    assert len(prod.by('/api/trial/worker/fail')) == 3
    assert w.breaker().startswith('fail_streak') and w.pause_until > time.time() + 500
    prod.add_job()
    w.loop(max_iter=1)
    assert prod.by('/api/trial/worker/claim')[-1]['paused'] is True and prod.jobs


def test_bad_job_id_is_not_used_as_path(prod, mk):
    prod.add_job(id='../../etc')
    w = mk()
    w.loop(max_iter=1)
    assert not (w.cfg.base.parent / 'etc').exists()
    assert w.done and w.done[0][1].startswith('fail:internal')


DASH_JID = '-Z81ShbmyuxJFYL9xYLe8Q'          # T-04 №1: base64url-id с «-» в начале (~1 из 64) — дом Hanham упал в raster


def _pipeline_args(argv: list, monkeypatch) -> dict:
    """Разбор командной строки настоящим `pipeline.main` (без запуска стенда): argparse стенда видит ровно то, что дал воркер."""
    # одноимённый `pipeline.py` есть и в tools/scout (читает .env и ходит в OpenAI на импорте); `bank_invariants` и др. кладут tools/scout в начало
    # пути при импорте — берём модуль воркера явно, порядок файлов в прогоне не влияет (T-20261209-a2-noch п.0)
    import importlib
    fp = str((ROOT / 'tools' / 'floorplan').resolve())
    monkeypatch.syspath_prepend(fp)
    if str(Path(getattr(sys.modules.get('pipeline'), '__file__', '') or '').resolve().parent) != fp:
        monkeypatch.delitem(sys.modules, 'pipeline', raising=False)
    pl = importlib.import_module('pipeline')
    got = {}
    monkeypatch.setattr(pl, 'job_main', lambda a: got.update(vars(a)) or 0)
    assert pl.main(argv) == 0
    return got


def test_job_id_with_leading_dash_reaches_pipeline_as_value(prod, mk, monkeypatch):
    """T-20261111-07: `'--job-id', jid` двумя аргументами → argparse стенда «expected one argument» на id `-Z81…`; `--job-id=<id>` — значение."""
    prod.add_job(id=DASH_JID)
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(DASH_JID, 'done')]
    argv = json.loads((next((w.cfg.base / DASH_JID).iterdir()) / 'argv.json').read_text())
    a = _pipeline_args(argv, monkeypatch)
    assert a['cmd'] == 'job' and a['job_id'] == DASH_JID and a['mime'] == 'image/png' and a['cap_usd'] == pytest.approx(0.1)


def test_reread_job_id_with_leading_dash_reaches_pipeline_as_value(prod, mk, monkeypatch, tmp_path):
    """То же для плана заново по тексту (`conveyor.ListingRebuild.reread`)."""
    _listing(prod, jobId=DASH_JID)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    argv = json.loads((next((tmp_path / 'trial' / DASH_JID).glob('r1-*')) / 'plan' / 'argv.json').read_text())
    a = _pipeline_args(argv, monkeypatch)
    assert a['job_id'] == DASH_JID and a['cache_only'] and a['cap_usd'] == 0


def test_janitor_removes_old_job_dirs_only(mk, tmp_path):
    w = mk()
    base = w.cfg.base
    old, fresh, other = base / ('O' * 22), base / ('F' * 22), base / 'notes'
    for d in (old / 'a1', fresh / 'a1', other, base / 'vlm-cache' / 'oldhash', base / 'vlm-cache' / 'newhash'):
        d.mkdir(parents=True)
        (d / 'f').write_text('x')
    (base / ('S' * 22)).symlink_to(tmp_path)
    t = time.time() - 30 * 3600
    for p in (old, old / 'a1', old / 'a1' / 'f'):
        os.utime(p, (t, t))
    t2 = time.time() - 40 * 86400
    for p in (base / 'vlm-cache' / 'oldhash', base / 'vlm-cache' / 'oldhash' / 'f'):
        os.utime(p, (t2, t2))
    gone = w.janitor()
    assert sorted(Path(g).name for g in gone) == sorted(['O' * 22, 'oldhash'])
    assert fresh.exists() and other.exists() and (base / ('S' * 22)).is_symlink() and (base / 'vlm-cache' / 'newhash').exists()
    assert w.janitor() == []                         # не чаще раза в час


def test_heavy_waiting_counts_only_trial_class(monkeypatch):
    """T-20261110-29: предохранитель считает только ждущих класса пробы и выше — наши обычные прогоны задание не держат."""
    import heavy_slot as hs
    asked = []
    monkeypatch.setattr(hs, 'waiting', lambda p: asked.append(p) or 1)
    assert wk.heavy_waiting() == 1 and asked == [wk.conveyor.SLOT_PRIO_TRIAL]

    def boom(p):
        raise FileNotFoundError('wait')
    monkeypatch.setattr(hs, 'waiting', boom)
    assert wk.heavy_waiting() == 0
    # очередь старой версии (без `waiting`) — как раньше, по строке «ЖДУТ: N»
    monkeypatch.delattr(hs, 'waiting')
    monkeypatch.setattr(hs, 'status', lambda out: out.write('ДЕРЖИТ: x\nЖДУТ: 3 (по порядку прихода)\n'))
    assert wk.heavy_waiting() == 3


def test_main_without_token_exits(monkeypatch):
    monkeypatch.delenv('TRIAL_WORKER_TOKEN', raising=False)
    assert wk.main([]) == 2


def test_cfg_from_env():
    c = wk.Cfg.from_env({'TRIAL_WORKER_TOKEN': 'x', 'TRIAL_API_URL': 'https://example.test/', 'TRIAL_JOB_TIMEOUT_S': '60',
                         'TRIAL_WORK_DIR': '/tmp/t'})
    assert (c.url, c.token, c.job_timeout_s, str(c.base), str(c.vlm_root)) == \
        ('https://example.test', 'x', 60.0, '/tmp/t', '/tmp/t/vlm-cache')
    assert c.worker_id.startswith('dev-') and c.mem_min_gb == 3.0 and c.heartbeat_s == 10.0
    assert c.furnish is True and c.living_timeout_s == 1800.0 and c.bundle_max_bytes == 8 * 1024 * 1024
    c = wk.Cfg.from_env({'TRIAL_FURNISH': '0', 'TRIAL_SCENES_ROOT': '/tmp/s', 'TRIAL_LIVING_TIMEOUT_S': '30'})
    assert c.furnish is False and str(c.scenes_root) == '/tmp/s' and c.living_timeout_s == 30.0
    assert wk.Cfg.from_env({}).bundle_timeout_s == 180.0                                      # без переменной — прежние 180 с
    assert wk.Cfg.from_env({'TRIAL_BUNDLE_TIMEOUT_S': '600'}).bundle_timeout_s == 600.0       # стенд: 600 с окружением, не правкой кода
    assert wk.Cfg.from_env({'TRIAL_BUNDLE_TIMEOUT_S': 'мусор'}).bundle_timeout_s == 180.0     # мусор — прежнее, воркер не падает


# ───────────────────────── конвейер после стен (conveyor.py, T-20261109-23) ─────────────────────────

def _states(prod):
    """По каждой принятой версии: {комната: состояние[:код]} и `complete`."""
    out = []
    for b in prod.bundles:
        rooms = {r['id']: r['furniture_state'] + (f":{r['furniture_code']}" if r.get('furniture_code') else '')
                 for r in b['data']['apartment_rooms']}
        out.append((rooms, b['data']['trial']['complete']))
    return out


def _order(prod):
    return [p.rsplit('/', 1)[-1] for p, _, _ in prod.reqs if p in ('/api/trial/worker/bundle', '/api/trial/worker/result',
                                                                       '/api/trial/worker/fail')]


def test_conveyor_versions_in_order_then_done(prod, mk):
    """Стены → версия 1 (всё pending), гостиная → версия 2, спальни → версия 3 (complete), и только потом `result`."""
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(JID, 'done')]
    assert _states(prod) == [
        ({'living': 'pending', 'kitchen-1': 'not_furnished', 'bedroom-1': 'pending'}, False),
        ({'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'pending'}, False),
        ({'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'ready'}, True)]
    assert _order(prod) == ['bundle', 'bundle', 'bundle', 'result']
    sent = prod.by('/api/trial/worker/bundle')
    assert all(s['id'] == JID and s['attempt'] == 1 and s['leaseToken'] == 'L' * 32 for s in sent)
    assert all(hashlib.sha256(s['bundle'].encode()).hexdigest() == s['sha256'] for s in sent)
    # стадии живут, пока идёт heartbeat: аренда продлевается и во время мебели
    assert prod.by('/api/trial/worker/fail') == []


def test_conveyor_each_version_takes_cams_from_previous_built_one(prod, mk, monkeypatch):
    """R1 tour-speed-01: сборка версии получает `--old` = файл прежней СОБРАННОЙ версии этого же задания (v2 — v1, v3 — v2): пары ракурсов гостиной не считаются заново
    на каждую версию. У первой версии прежней нет; сборка без ракурсов (`--no-cams`) `--old` не получает."""
    monkeypatch.setenv('FAKE_BUNDLE_OLD', '1')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    olds = [b['data']['old'] for b in prod.bundles]
    assert len(olds) == 3 and olds[0] is None
    assert olds[1].endswith('-v1-walls.json') and olds[2].endswith('-v2-living.json')
    assert olds[1] != olds[2]                                              # v3 берёт у v2, а не у v1: гостиная в v2 уже с парами


class _TourSpy:
    """Подмена `render_tour`: что воркер вызвал и в каком порядке."""
    def __init__(self, boom=False):
        self.calls, self.boom = [], boom

    def begin(self, jid, python, log=print, **kw):
        self.calls.append(('begin', jid))
        if self.boom:
            raise RuntimeError('begin broke')

    def publish(self, jid, data, tag, log=print, **kw):
        self.calls.append(('publish', jid, tag, len(data)))
        if self.boom:
            raise RuntimeError('publish broke')

    def finish(self, jid, spool=None):
        self.calls.append(('finish', jid))


def test_tour_hooks_begin_on_claim_publish_each_version_finish_last(prod, mk, monkeypatch):
    """Фото тура (T-20261118-20/13/2): крючок ① — сразу после «взял» (до разбора), ② — после КАЖДОЙ принятой версии (v1, v2, v3), ③ — когда воркер закончил."""
    spy = _TourSpy()
    monkeypatch.setitem(sys.modules, 'render_tour', spy)
    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(JID, 'done')]
    kinds = [c[0] for c in spy.calls]
    assert kinds == ['begin', 'publish', 'publish', 'publish', 'finish'], spy.calls
    assert [c[2] for c in spy.calls if c[0] == 'publish'] == ['v1-walls', 'v2-living', 'v3-bedrooms']
    assert {c[1] for c in spy.calls} == {JID}


def test_tour_hooks_failure_never_breaks_the_tour(prod, mk, monkeypatch):
    """Крючок сломался — тур собирается как обычно (строка в журнал, результат принят)."""
    monkeypatch.setitem(sys.modules, 'render_tour', _TourSpy(boom=True))
    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(JID, 'done')]
    assert len(prod.by('/api/trial/worker/bundle')) == 3


def test_tour_hooks_off_by_env_by_default_in_checks(prod, mk, monkeypatch):
    spy = _TourSpy()
    monkeypatch.setitem(sys.modules, 'render_tour', spy)
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert spy.calls == []                           # `TRIAL_TOUR_WARM=0` (фикстура mk): ни включения машины, ни постановки


@pytest.mark.parametrize('val', [None, '0', '', 'true', 'yes', 'on', '2'])
def test_tour_hooks_off_unless_exactly_one(prod, mk, monkeypatch, val):
    """T-20261128 tour-warm: крючки фото тура включают ПЛАТНУЮ общую машину рендера — по умолчанию (нет переменной) и при любом значении, кроме ровно «1», машину не трогают."""
    spy = _TourSpy()
    monkeypatch.setitem(sys.modules, 'render_tour', spy)
    if val is None:
        monkeypatch.delenv('TRIAL_TOUR_WARM', raising=False)
    else:
        monkeypatch.setenv('TRIAL_TOUR_WARM', val)
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(JID, 'done')]
    assert spy.calls == [], (val, spy.calls)


def test_tour_hooks_on_only_with_explicit_one(prod, mk, monkeypatch):
    """Контроль к тесту выше: с явной `TRIAL_TOUR_WARM=1` те же крючки работают (begin → 3×publish → finish)."""
    spy = _TourSpy()
    monkeypatch.setitem(sys.modules, 'render_tour', spy)
    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert [c[0] for c in spy.calls] == ['begin', 'publish', 'publish', 'publish', 'finish'], spy.calls


def test_tour_unit_source_keeps_hooks_off():
    """Исходник юнита (его ставит worker_install.sh): крючки выключены явно — машина фото только по нажатию (владелец 12.12, TG 5646)."""
    txt = (ROOT / 'tools' / 'floorplan' / 'systemd' / 'remlab-trial-worker.service').read_text(encoding='utf-8')
    assert [l.strip() for l in txt.splitlines() if l.strip().startswith('Environment=TRIAL_TOUR_WARM=')] == ['Environment=TRIAL_TOUR_WARM=0']


def test_conveyor_living_failure_is_room_refusal_and_job_done(prod, mk, monkeypatch):
    for mode, code, over in (('crash', 'stage_failed', {}), ('slow', 'stage_timeout', {'living_timeout_s': 1.0})):
        prod.reqs.clear()
        prod.bundles.clear()
        monkeypatch.setenv('FAKE_LIVING', mode)
        prod.add_job(attempt=len(prod.reqs) + 1)
        w = mk(furnish=True, base=mk.mem.parent / f'trial-{mode}', **over)
        w.loop(max_iter=1)
        assert w.done == [(JID, 'done')], mode
        st = _states(prod)
        assert st[1][0]['living'] == f'refused:{code}' and st[-1][1] is True, (mode, st)
        assert _order(prod)[-1] == 'result'


def test_conveyor_stale_scene_is_not_taken_for_fresh(prod, mk, monkeypatch, tmp_path):
    """Гостиная вышла без новой сцены — старый `scene.json` (прошлая попытка) за итог не принимается."""
    d = tmp_path / 'scenes' / JID
    d.mkdir(parents=True)
    (d / 'scene.json').write_text(json.dumps({'trial_id': JID, 'status': 'ok'}))
    old = time.time() - 3600
    os.utime(d / 'scene.json', (old, old))
    monkeypatch.setenv('FAKE_LIVING', 'stale')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert _states(prod)[1][0]['living'] == 'refused:stage_failed' and w.done == [(JID, 'done')]


def test_conveyor_honest_living_outcome_kept(prod, mk, monkeypatch):
    monkeypatch.setenv('FAKE_LIVING', 'no_products')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert _states(prod)[1][0]['living'] == 'refused:no_products' and w.done == [(JID, 'done')]


def test_conveyor_without_bedroom_module_bedrooms_pending_then_refused(prod, mk):
    """Ветка спален не влита: в версии 2 спальня ещё `pending`, в последней — отказ `stage_unavailable`, задание — `done`."""
    prod.add_job()
    w = mk(furnish=True, bedroom_stage=False)
    w.loop(max_iter=1)
    st = _states(prod)
    assert st[1][0]['bedroom-1'] == 'pending' and st[2][0]['bedroom-1'] == 'refused:stage_unavailable' and st[2][1] is True
    assert w.done == [(JID, 'done')]


def test_conveyor_bedroom_crash_refused(prod, mk, monkeypatch):
    monkeypatch.setenv('FAKE_BEDROOMS', 'crash')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert _states(prod)[-1] == ({'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'refused:stage_failed'}, True)


def test_conveyor_builder_refusal_of_stage_piece_becomes_room_refusal(prod, mk, monkeypatch):
    """Сборщик не принял сцену (утечка магазина) — сцена не публикуется, гостиная получает отказ этим кодом."""
    monkeypatch.setenv('FAKE_BUNDLE', 'leak')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    st = _states(prod)
    assert st[1][0]['living'] == 'refused:shop_leak' and st[-1][1] is True and w.done == [(JID, 'done')]


def test_conveyor_repeat_does_not_duplicate_versions(prod, mk, monkeypatch):
    """Одинаковая версия не шлётся дважды: без спален в плане версия 3 = версия 2 — её нет; перезапуск (новая попытка того же
    задания) не откатывает страницу к пустой версии 1 и не плодит версий."""
    monkeypatch.setenv('FAKE_BEDROOMS_IN_PLAN', '0')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert len(prod.bundles) == 2 and len(prod.by('/api/trial/worker/bundle')) == 2
    prod.add_job(attempt=2, leaseToken='M' * 32)
    w.loop(max_iter=1)
    assert len(prod.bundles) == 2 and len(prod.by('/api/trial/worker/bundle')) == 2
    assert w.done == [(JID, 'done'), (JID, 'done')] and len(prod.by('/api/trial/worker/result')) == 2


def test_conveyor_lease_lost_during_living_stops_everything(prod, mk, monkeypatch, tmp_path):
    monkeypatch.setenv('FAKE_LIVING', 'slow')
    prod.add_job()
    w = mk(furnish=True)
    stage_killed = _lease_lost_in_stage(prod, tmp_path, 'living')
    w.loop(max_iter=1)
    stage_killed()
    assert w.done == [(JID, 'lost')]
    assert len(prod.bundles) == 1 and prod.by('/api/trial/worker/result') == [] and prod.by('/api/trial/worker/fail') == []


def test_conveyor_no_version_without_walls_bundle_still_done(prod, mk, monkeypatch):
    """Версию 1 не собрать (отказ сборщика) или она больше потолка — мебель не подбираем, задание закрываем как раньше."""
    monkeypatch.setenv('FAKE_BUNDLE', 'refuse')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert prod.bundles == [] and _order(prod) == ['result'] and w.done == [(JID, 'done')]
    monkeypatch.setenv('FAKE_BUNDLE', 'ok')
    monkeypatch.setenv('FAKE_BUNDLE_PAD', '5000')
    prod.reqs.clear()
    prod.add_job(attempt=2, leaseToken='M' * 32)
    w = mk(furnish=True, bundle_max_bytes=4096, base=mk.mem.parent / 'trial-big')
    w.loop(max_iter=1)
    assert prod.bundles == [] and _order(prod) == ['result']


def test_conveyor_no_living_tour_still_published_bedrooms_go_on(prod, mk, monkeypatch, tmp_path):
    """T-20261110-07: гостиной в плане нет — версия 1 есть (тур откроется), подбор гостиной не запускается, сцена-отказ
    «size_check» не пишется, спальня обставляется своей стадией, задание `done`."""
    monkeypatch.setenv('FAKE_NO_LIVING', '1')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    st = _states(prod)
    assert st[0] == ({'kitchen-1': 'not_furnished', 'bedroom-1': 'pending'}, False)
    assert st[-1] == ({'kitchen-1': 'not_furnished', 'bedroom-1': 'ready'}, True)
    assert _order(prod) == ['bundle', 'bundle', 'result'] and w.done == [(JID, 'done')]
    assert not (tmp_path / 'scenes' / JID).exists()                    # trial_demo не запускался
    wd = next(d for d in (w.cfg.base / JID).iterdir() if d.is_dir())
    assert not (wd / 'scene-refused.json').exists()


def test_conveyor_server_rejects_version_logged_and_job_finishes(prod, mk, capsys):
    prod.add_job()
    prod.bundle_codes = [422]
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert 'bundle_rejected http=422' in capsys.readouterr().out
    assert w.done == [(JID, 'done')]


def test_conveyor_size_flag_room_skipped_and_job_done(prod, mk, monkeypatch, tmp_path):
    """TG 531: гостиная с «размер не сошёлся» ждёт проверки — подбор гостиной не запускается, спальня обставляется, `done`."""
    monkeypatch.setenv('FAKE_SIZE_FLAG', 'r1')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    st = _states(prod)
    assert [s[0]['living'] for s in st] == ['awaiting_check:dims_mismatch'] * 2 and st[-1][0]['bedroom-1'] == 'ready'
    assert st[-1][1] is True and w.done == [(JID, 'done')]
    assert not (tmp_path / 'scenes' / JID).exists()                    # trial_demo не запускался
    # все комнаты-цели ждут проверки (масштаб квартиры / флаги): версия 1 уже полная — ни одной стадии, сразу `done`
    monkeypatch.setenv('FAKE_SIZE_FLAG', 'r1,b1')
    prod.reqs.clear()
    prod.bundles.clear()
    prod.add_job(attempt=2, leaseToken='M' * 32)
    w = mk(furnish=True, base=mk.mem.parent / 'trial-all')
    w.loop(max_iter=1)
    assert _order(prod) == ['bundle', 'result'] and _states(prod)[0][1] is True


def test_furnish_rooms_entry_releases_checked_rooms(prod, mk, monkeypatch, tmp_path):
    """Точка входа будущей кнопки «Обустроить»: по списку комнат проверка снята — стадия гостиной идёт, пустая версия 1 не шлётся."""
    import conveyor as cv
    monkeypatch.setenv('FAKE_SIZE_FLAG', 'r1')
    prod.add_job()
    w = mk(furnish=True)
    w.loop(max_iter=1)
    n = len(prod.bundles)
    wd = next(d for d in (w.cfg.base / JID).iterdir() if d.is_dir())
    hb = wk.Heartbeat(w, {'id': JID, 'attempt': 1, 'leaseToken': 'L' * 32}, wd)
    end = cv.furnish_rooms(w, {'id': JID, 'attempt': 1, 'leaseToken': 'L' * 32}, wd, hb, wd / 'result.json', ['living'])
    assert end == 'result' and len(prod.bundles) == n + 1
    assert prod.bundles[-1]['data']['apartment_rooms'][0]['furniture_state'] == 'ready'
    assert (tmp_path / 'scenes' / JID / 'scene.json').exists()


def test_bedroom_refusals_cover_every_bedroom():
    import conveyor as cv
    res = {'panels': [{'id': 'p0', 'rooms': [{'id': 'b1', 'kind': 'bedroom'}, {'id': 'r1', 'kind': 'living'}]},
                      {'id': 'p1', 'rooms': [{'id': 'b2', 'kind': 'bedroom'}]}]}
    parts = cv.bedroom_refusals(res, 'stage_unavailable')
    assert [(e['panel'], e['src_id'], e['furniture_state'], e['furniture_code']) for e in parts['apartment_rooms']] == \
        [('p0', 'b1', 'refused', 'stage_unavailable'), ('p1', 'b2', 'refused', 'stage_unavailable')]
    assert len({e['id'] for e in parts['apartment_rooms']}) == 2


# ───────────────────────── «Обустроить» — пересборка (conveyor.Rebuild, T-20261109-27) ─────────────────────────

RID = 'RbRbRbRbRbRbRbRbRbRbRb'


def _plan(flagged=('r1',)):
    """Сохранённый результат задания (как в Postgres): у комнат из `flagged` — «размер не сошёлся»."""
    rooms = [{'id': 'r1', 'kind': 'living'}, {'id': 'k1', 'kind': 'kitchen'}, {'id': 'b1', 'kind': 'bedroom'}]
    for r in rooms:
        r['flags'] = ['dims_mismatch'] if r['id'] in flagged else []
    return {'version': 1, 'units': 'cm', 'fake': True, 'panels': [{'id': 'p0', 'rooms': rooms}]}


def _rebuild(prod, rooms, flagged=('r1',), **over):
    prod.rebuilds.append({'id': RID, 'jobId': JID, 'attempt': 1, 'leaseToken': 'R' * 32, 'leaseUntil': 'x', 'rooms': rooms,
                          'baseVersion': 2, 'result': _plan(flagged), **over})


def test_rebuild_publishes_one_version_other_rooms_kept(prod, mk, tmp_path):
    """Гостиная ждала проверки, спальня была обставлена. «Обустроить» гостиную → ОДНА версия на …/rebuild/publish: гостиная с мебелью,
    спальня снова с мебелью (стадии из того же результата), кухня как была; ни `/bundle`, ни `result` задания."""
    _rebuild(prod, ['living'])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    assert prod.by('/api/trial/worker/claim')[0]['rebuilds'] is True
    sent = prod.by('/api/trial/worker/rebuild/publish')
    assert len(sent) == 1 and sent[0]['jobId'] == JID and sent[0]['id'] == RID and sent[0]['leaseToken'] == 'R' * 32
    assert _states(prod) == [({'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'ready'}, True)]
    assert prod.by('/api/trial/worker/bundle') == [] and prod.by('/api/trial/worker/result') == []
    assert prod.by('/api/trial/worker/rebuild/fail') == []
    hbs = prod.by('/api/trial/worker/rebuild/heartbeat')
    assert hbs and all(h['id'] == RID and 'stage' not in h for h in hbs) and prod.by('/api/trial/worker/heartbeat') == []
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    consent = json.loads((wd / 'result-consent.json').read_text())
    flags = {r['id']: r['flags'] for r in consent['panels'][0]['rooms']}
    assert flags == {'r1': ['dims_mismatch', 'approx_consent'], 'k1': [], 'b1': []}
    assert (tmp_path / 'scenes' / JID / 'scene.json').exists()            # стадия гостиной шла по заданию, не по id пересборки


# Обёртка стадии: пишет «имя класс-очереди» (HEAVY_SLOT_PRIO, которым стадия возьмёт heavy_slot) и запускает настоящую подделку.
PRIO_SPY = r'''
import os, runpy, sys
log, name, script = sys.argv[1:4]
open(log, 'a').write(f"{name} {os.environ.get('HEAVY_SLOT_PRIO', '-')}\n")
sys.argv = [script, *sys.argv[4:]]
runpy.run_path(script, run_name='__main__')
'''


def _prio_spy(mk, tmp_path):
    """Рабочий, у которого стены и все стадии мебели идут через `PRIO_SPY`. → (рабочий, путь журнала)."""
    spy, log = tmp_path / 'prio_spy.py', tmp_path / 'prio.log'
    spy.write_text(PRIO_SPY)
    w0 = mk(furnish=True)
    wrap = lambda name, cmd: [sys.executable, str(spy), str(log), name, cmd[-1]]   # noqa: E731
    w = mk(furnish=True, pipeline=wrap('walls', w0.cfg.pipeline),
           stage_cmds={k: wrap(k, v) for k, v in w0.cfg.stage_cmds.items() if v})
    return w, log


def test_heavy_slot_class_job_stages_trial_rebuild_first(prod, mk, tmp_path):
    """T-20261109-31: агент ждёт на открытой странице → стадии берут общую очередь heavy_slot не последними. Загрузка тура (стены
    и мебель задания) — класс 1, пересборка «Обустроить» — класс 2 (раньше всех); сам порядок по классу — `heavy-slot-selftest.sh`."""
    prod.add_job()
    w, log = _prio_spy(mk, tmp_path)
    w.loop(max_iter=1)
    assert w.done == [(JID, 'done')]
    got = log.read_text().split('\n')[:-1]
    assert got[0] == 'walls 1' and {'living 1', 'bedrooms 1', 'bundle 1'} <= set(got) and all(x.endswith(' 1') for x in got)
    assert wk.conveyor.SLOT_PRIO_TRIAL == 1 and wk.conveyor.SLOT_PRIO_REBUILD == 2

    log.write_text('')
    _rebuild(prod, ['*'], flagged=('r1', 'b1'))
    w.loop(max_iter=1)
    assert w.done[-1] == (RID, 'rebuilt')
    got = log.read_text().split('\n')[:-1]
    assert {'living 2', 'bedrooms 2', 'bundle 2'} <= set(got) and all(x.endswith(' 2') for x in got)


def test_rebuild_all_releases_every_waiting_room(prod, mk):
    _rebuild(prod, ['*'], flagged=('r1', 'b1'))
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    assert _states(prod) == [({'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'ready'}, True)]


def test_rebuild_only_chosen_room_others_keep_waiting(prod, mk):
    """Снята проверка только со спальни — гостиная по-прежнему ждёт проверки (без мебели), спальня обставлена."""
    _rebuild(prod, ['bedroom-1'], flagged=('r1', 'b1'))
    w = mk(furnish=True)
    w.loop(max_iter=1)
    st = _states(prod)
    assert len(st) == 1 and st[0][0]['living'] == 'awaiting_check:dims_mismatch' and st[0][0]['bedroom-1'] == 'ready'


def test_rebuild_stale_not_published_and_not_failed_again(prod, mk):
    """Сервер ответил `stale` (страница сменилась, пока подбирали): версия не записана, воркер не шлёт `fail` — сервер уже пометил."""
    _rebuild(prod, ['living'])
    prod.rebuild_codes = [(409, 'stale')]
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'stale')] and prod.bundles == [] and prod.by('/api/trial/worker/rebuild/fail') == []


def test_rebuild_nothing_to_furnish_fails_with_code(prod, mk):
    _rebuild(prod, ['bedroom-1'], flagged=('r1',))                     # спальня не ждёт проверки — снимать нечего
    w = mk(furnish=True)
    w.loop(max_iter=1)
    fails = prod.by('/api/trial/worker/rebuild/fail')
    assert len(fails) == 1 and fails[0]['code'] == 'nothing_to_furnish' and fails[0]['retryable'] is False
    assert prod.bundles == [] and w.done == [(RID, 'fail:nothing_to_furnish:200')]


def test_rebuild_lease_lost_kills_stage_and_publishes_nothing(prod, mk, monkeypatch, tmp_path):
    monkeypatch.setenv('FAKE_LIVING', 'slow')
    _rebuild(prod, ['living'])
    w = mk(furnish=True)
    stage_killed = _lease_lost_in_stage(prod, tmp_path, 'living')
    w.loop(max_iter=1)
    stage_killed()
    assert w.done == [(RID, 'lost')]
    assert prod.bundles == [] and prod.by('/api/trial/worker/rebuild/publish') == [] and prod.by('/api/trial/worker/rebuild/fail') == []


def test_rebuild_bad_claim_fails_internal(prod, mk):
    _rebuild(prod, ['living'], result=None)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert [f['code'] for f in prod.by('/api/trial/worker/rebuild/fail')] == ['internal']


def test_without_furnish_worker_does_not_ask_for_rebuilds(prod, mk):
    _rebuild(prod, ['living'])
    w = mk(furnish=False)
    w.loop(max_iter=1)
    assert 'rebuilds' not in prod.by('/api/trial/worker/claim')[0] and prod.rebuilds and w.done == []


# ───────────────────────── «Размеры своими словами» — пересборка по тексту (conveyor.ListingRebuild, T-20261109-33) ─────────────────

TEXT_OK = 'Гостиная 4,2 на 3,8'


def _listing(prod, text=TEXT_OK, rooms=(), **over):
    _rebuild(prod, list(rooms), **{'kind': 'listing', 'listingText': text, 'inputMime': 'image/png', **over})


def test_listing_rereads_plan_free_and_publishes_one_version_with_result(prod, mk, tmp_path, capsys):
    """Текст лёг: лист — под арендой пересборки, план заново только из кэша (`--cache-only`, 0 $) → ОДНА версия на …/rebuild/publish
    вместе с новым `result` (масштаб `listing`); гостиная больше не ждёт проверки и обставлена. Текста нет в журнале воркера."""
    _listing(prod)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    claim = prod.by('/api/trial/worker/claim')[0]
    assert claim['rebuilds'] is True and claim['listing'] is True
    got = [(p, h) for p, b, h in prod.reqs if p == f'/api/trial/worker/rebuild/{RID}/input']
    assert len(got) == 1 and got[0][1]['X-Trial-Lease'] == 'R' * 32 and got[0][1]['X-Trial-Attempt'] == '1'
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    argv = json.loads((wd / 'plan' / 'argv.json').read_text())
    assert '--cache-only' in argv and argv[argv.index('--cap-usd') + 1] == '0' and argv[argv.index('--mime') + 1] == 'image/png'
    assert (wd / 'plan' / 'listing.txt').read_text(encoding='utf-8') == TEXT_OK
    sent = prod.by('/api/trial/worker/rebuild/publish')
    assert len(sent) == 1 and sent[0]['result']['reread'] and sent[0]['result']['scale']['status'] == 'listing'
    assert 'approx_consent' not in json.dumps(sent[0]['result'])          # в задание — чистый результат, не копия со снятием
    assert _states(prod) == [({'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'ready'}, True)]
    assert prod.by('/api/trial/worker/bundle') == [] and prod.by('/api/trial/worker/rebuild/fail') == []
    assert TEXT_OK not in capsys.readouterr().out


PERSON = json.dumps({'v': 1, 'total': 52, 'rooms': [{'x': 294, 'y': 313, 'm2': 9.5}], 'doubtful': False})


def test_person_numbers_go_by_their_own_file_and_source(prod, mk, tmp_path, capsys):
    """Числа человека (try-ploshchadi-01): пересборка вида listing с `listingSource: person` → план заново из кэша (0 $), числа — отдельным
    файлом `--person-file`, НЕ строкой текста (в listing.txt их нет); результат с источником `person` уходит одной версией; чисел нет в журнале."""
    _listing(prod, text=PERSON, listingSource='person')
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    argv = json.loads((wd / 'plan' / 'argv.json').read_text())
    assert '--cache-only' in argv and argv[argv.index('--cap-usd') + 1] == '0'
    assert argv[argv.index('--person-file') + 1].endswith('person.json')
    assert json.loads((wd / 'plan' / 'person-seen.json').read_text()) == json.loads(PERSON)
    assert '52' not in (wd / 'plan' / 'listing.txt').read_text(encoding='utf-8')            # текст агента и числа человека не смешаны
    sent = prod.by('/api/trial/worker/rebuild/publish')
    assert len(sent) == 1 and sent[0]['result']['scale']['areaSrc'] == 'person'
    assert prod.by('/api/trial/worker/rebuild/fail') == [] and prod.by('/api/trial/worker/bundle') == []
    assert '"total": 52' not in capsys.readouterr().out


def test_agent_text_never_gets_person_file(prod, mk, tmp_path):
    _listing(prod)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    assert '--person-file' not in json.loads((wd / 'plan' / 'argv.json').read_text())


def test_person_numbers_that_did_not_land_are_no_match(prod, mk, monkeypatch):
    """Числа к плану не легли (ни общей, ни комнаты по точке) — `no_match` без повтора, страница как была."""
    monkeypatch.setenv('FAKE_PERSON', 'noop')
    _listing(prod, text=PERSON, listingSource='person')
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert [(f['code'], f['retryable']) for f in prod.by('/api/trial/worker/rebuild/fail')] == [('no_match', False)]
    assert prod.bundles == [] and prod.by('/api/trial/worker/rebuild/publish') == []


ASK = json.dumps({'v': 1, 'screen': 'rooms', 'found': 0, 'figures': 0, 'named': 2, 'cyr': True,
                  'rooms': [{'n': 1, 'name': 'Кухня', 'x': 294, 'y': 313, 'areaM2': None},
                            {'n': 2, 'name': 'Комната', 'x': 474, 'y': 477, 'areaM2': None}]}, ensure_ascii=False)


def test_ask_goes_to_site_once_under_the_lease(prod, mk, monkeypatch):
    """Читатель написал ask.json — воркер шлёт вопрос на сайт ОДИН раз (аренда та же), основное чтение его не ждёт: результат уходит как всегда."""
    monkeypatch.setenv('FAKE_ASK', ASK)
    prod.add_job()
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(JID, 'done')]
    sent = prod.by('/api/trial/worker/ask')
    assert len(sent) == 1 and sent[0]['ask']['screen'] == 'rooms' and len(sent[0]['ask']['rooms']) == 2
    assert sent[0]['id'] == JID and sent[0]['attempt'] == 1 and sent[0]['leaseToken'] == 'L' * 32 and 'sheet' not in sent[0]
    assert len(prod.by('/api/trial/worker/result')) == 1


def test_no_ask_file_nothing_sent(prod, mk):
    prod.add_job()
    w = mk()
    w.loop(max_iter=2)
    assert prod.by('/api/trial/worker/ask') == [] and len(prod.by('/api/trial/worker/result')) == 1


def test_ask_rejected_does_not_break_the_job_and_is_not_hammered(prod, mk, monkeypatch):
    """Сайт ответил отказом (400) — задание идёт дальше, повторов нет; ответ 500 — повтор на следующем ударе."""
    monkeypatch.setenv('FAKE_ASK', ASK)
    prod.ask_codes += [500, 400]
    prod.add_job()
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(JID, 'done')]
    assert len(prod.by('/api/trial/worker/ask')) == 2                    # 500 → ещё раз; 400 → больше не шлём
    assert len(prod.by('/api/trial/worker/result')) == 1


def test_listing_no_match_publishes_nothing(prod, mk):
    """Текст ни к одной комнате не подошёл — `no_match` без повтора, страница как была."""
    _listing(prod, text='позвоните после обеда')
    w = mk(furnish=True)
    w.loop(max_iter=1)
    fails = prod.by('/api/trial/worker/rebuild/fail')
    assert [(f['code'], f['retryable']) for f in fails] == [('no_match', False)]
    assert prod.bundles == [] and prod.by('/api/trial/worker/rebuild/publish') == []


def test_listing_source_gone_when_sheet_deleted(prod, mk, tmp_path):
    """Лист удалён по сроку (410) — `source_gone` без повтора; план не перечитывается."""
    prod.input_status = 410
    _listing(prod)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert [(f['code'], f['retryable']) for f in prod.by('/api/trial/worker/rebuild/fail')] == [('source_gone', False)]
    assert not list((tmp_path / 'trial' / JID).glob('r1-*/plan/argv.json'))


def test_listing_source_gone_when_vlm_cache_missing(prod, mk, monkeypatch):
    """Кэша чтения плана нет — платно заново не читаем: `source_gone`."""
    monkeypatch.setenv('FAKE_CACHE', 'gone')
    _listing(prod)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert [(f['code'], f['retryable']) for f in prod.by('/api/trial/worker/rebuild/fail')] == [('source_gone', False)]
    assert prod.bundles == []


def test_listing_keeps_rooms_released_earlier(prod, mk, monkeypatch):
    """Спальня и с текстом ждёт проверки; агент раньше снял с неё проверку («Обустроить») — в новой версии она снова обставлена.
    Без такого снятия — ждёт проверки (размеры по тексту есть не у всех комнат)."""
    monkeypatch.setenv('FAKE_KEEP_FLAG', 'b1')
    _listing(prod, rooms=['bedroom-1'])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert _states(prod) == [({'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'ready'}, True)]
    prod.bundles.clear()
    _listing(prod)
    w.loop(max_iter=1)
    assert _states(prod) == [({'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'awaiting_check:dims_mismatch'}, True)]


def test_listing_bad_claim_without_mime_fails_internal(prod, mk):
    _listing(prod, inputMime='text/plain')
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert [f['code'] for f in prod.by('/api/trial/worker/rebuild/fail')] == ['internal']


NAMES = 'Lounge|Kitchen|Bedroom 1|Bedroom 2'


def _dims(res):
    return {r['name']: (r['dims']['w'], r['dims']['d']) for p in res['panels'] for r in p['rooms'] if 'dims' in r}


def _second(prod, mk, monkeypatch, tmp_path, first, second):
    """Первый текст → опубликованный result → второй текст поверх него (как сервер: claim отдаёт текущий result задания)."""
    monkeypatch.setenv('FAKE_NAMES', NAMES)
    monkeypatch.setenv('FAKE_FP', str(ROOT / 'tools' / 'floorplan'))
    _listing(prod, text=first)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    one = prod.by('/api/trial/worker/rebuild/publish')[-1]['result']
    prod.reqs.clear()
    _listing(prod, text=second, result=one)
    w.loop(max_iter=1)
    sent = prod.by('/api/trial/worker/rebuild/publish')
    lst = sorted((tmp_path / 'trial' / JID).glob('r1-*/plan/listing.txt'), key=lambda p: p.stat().st_mtime)[-1]
    return one, sent, lst.read_text(encoding='utf-8')


def test_listing_second_text_supplements_first(prod, mk, monkeypatch, tmp_path, capsys):
    """Ведущий 10.11 (вариант А): второй текст ДОПОЛНЯЕТ. Первый — гостиная и спальня 1, второй — только спальня 2 → в новой
    версии размеры у всех трёх, масштаб не падает. Прошлые размеры берутся из result задания (текст не храним)."""
    one, sent, lst = _second(prod, mk, monkeypatch, tmp_path, 'Lounge 4.4m x 3.8m\nBedroom 1 5.5m x 4.0m', 'Bedroom 2 3.9m x 4.0m')
    assert _dims(one) == {'Lounge': (440, 380), 'Bedroom 1': (550, 400)} and one['scale']['status'] == 'listing'
    assert len(sent) == 1 and _dims(sent[0]['result']) == {'Lounge': (440, 380), 'Bedroom 1': (550, 400), 'Bedroom 2': (390, 400)}
    assert sent[0]['result']['scale']['status'] == 'listing'
    assert lst.splitlines() == ['Lounge — 4.40 m x 3.80 m', 'Bedroom 1 — 5.50 m x 4.00 m', 'Bedroom 2 3.9m x 4.0m']
    assert 'перенесено комнат 2' in capsys.readouterr().out


def test_listing_second_text_same_room_new_value(prod, mk, monkeypatch, tmp_path):
    """Та же комната во втором тексте — новое значение (не «повтор имени», не старое); по-русски — та же комната по виду и номеру."""
    _, sent, lst = _second(prod, mk, monkeypatch, tmp_path, 'Lounge 4.4m x 3.8m\nBedroom 1 5.5m x 4.0m', 'спальня 1 — 5 на 4,2')
    assert _dims(sent[0]['result']) == {'Lounge': (440, 380), 'Bedroom 1': (500, 420)}
    assert lst.splitlines()[0] == 'Lounge — 4.40 m x 3.80 m' and 'Bedroom 1 —' not in lst


def test_listing_second_text_without_match_is_no_match(prod, mk, monkeypatch, tmp_path):
    """Второй текст ни к чему не подошёл — `no_match`, хотя перенесённые прошлые размеры лягут снова: «лёг» считается по новому."""
    _, sent, _ = _second(prod, mk, monkeypatch, tmp_path, 'Lounge 4.4m x 3.8m', 'позвоните после обеда')
    assert sent == [] and [f['code'] for f in prod.by('/api/trial/worker/rebuild/fail')] == ['no_match']


def test_text_applied_only_length_anchors():
    """«Лёг» — размеры комнаты из текста или масштаб стал опираться на длины; только площадь (`area`) — не опора."""
    import conveyor as cv
    P = lambda st, dims=None: {'scale': {'status': st}, 'panels': [{'rooms': [{'id': 'r', **({'dims': dims} if dims else {})}]}]}  # noqa: E731
    assert cv.text_applied(P('not_verified'), P('listing'))
    assert cv.text_applied(P('verified'), P('verified', {'w': 1, 'd': 1, 'src': 'listing'}))
    assert not cv.text_applied(P('not_verified'), P('area'))
    assert not cv.text_applied(P('not_verified'), P('not_verified', {'w': 1, 'd': 1, 'src': 'plan'}))
    assert not cv.text_applied(P('verified'), P('verified'))
    # перенесённый прошлый размер (та же комната и раньше из текста) — не «лёг»; новый текст её задал (`hit`) — «лёг»
    L = {'w': 1, 'd': 1, 'src': 'listing'}
    assert not cv.text_applied(P('listing', L), P('listing', L))
    named = lambda: {'scale': {'status': 'listing'}, 'panels': [{'rooms': [{'id': 'r', 'name': 'Bedroom One', 'dims': L}]}]}  # noqa: E731
    assert cv.text_applied(named(), named(), {'bedroom 1'})


# ───────────────────────── правка комнаты в туре (conveyor.EditRebuild, T-20261110-36) ─────────────────────────

def _boxed():
    """Результат с охватами и контурами: гостиная 500×400, кухня, две спальни (правке есть к чему приложиться)."""
    def room(i, kind, name, x, y, w, d):
        return {'id': i, 'kind': kind, 'name': name, 'flags': [], 'areaM2': round(w * d / 1e4, 2),
                'bbox': {'x': x, 'y': y, 'w': w, 'd': d}, 'contour': [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]}
    rooms = [room('r1', 'living', 'Lounge', 0, 0, 500, 400), room('k1', 'kitchen', 'Kitchen', 500, 0, 300, 400),
             room('b1', 'bedroom', 'Bedroom 1', 0, 400, 400, 350), room('b2', 'bedroom', 'Bedroom 2', 400, 400, 400, 350)]
    return {'version': 1, 'units': 'cm', 'fake': True, 'scale': {'status': 'verified'}, 'panels': [{'id': 'p0', 'rooms': rooms}]}


def _edit(src, w=None, d=None, name=None, built=False, anchor=None):
    return {'panel': 'p0', 'srcId': src, 'anchor': anchor or {'x': 0.5, 'y': 0.5}, 'name': name or '', 'kind': '',
            'wCm': w, 'dCm': d, 'built': built}


def _edit_rebuild(prod, edits, rooms=(), **over):
    prod.rebuilds.append({'id': RID, 'jobId': JID, 'attempt': 1, 'leaseToken': 'R' * 32, 'leaseUntil': 'x', 'rooms': list(rooms),
                          'baseVersion': 3, 'kind': 'edit', 'result': _boxed(), 'edits': edits, **over})


def _old_scene(tmp_path, room=('p0', 'r1')):
    """Сцена гостиной от прошлой сборки задания (как оставляет стадия): правка спальни её не пересобирает."""
    d = tmp_path / 'scenes' / JID
    d.mkdir(parents=True, exist_ok=True)
    (d / 'scene.json').write_text(json.dumps({'trial_id': JID, 'status': 'ok', 'room': {'panel': room[0], 'id': room[1]}, 'flags': []}))
    return d


def test_edit_bedroom_rebuilds_only_it_living_scene_kept(prod, mk, tmp_path):
    """Правка спальни 2: одна версия на …/rebuild/publish (с ракурсами), гостиная — прежняя сцена (стадия не шла), стадия спален
    получила правленую комнату; в копии результата — размер агента, исходный охват в `plan`, флаг `user_dims`; канон не тронут."""
    scenes = _old_scene(tmp_path)
    _edit_rebuild(prod, [_edit('b1', built=True, name='Bedroom 1'), _edit('b2', 450, 300, 'Кабинет-спальня')])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    assert prod.by('/api/trial/worker/claim')[0]['edit'] is True
    sent = prod.by('/api/trial/worker/rebuild/publish')
    assert len(sent) == 1 and 'result' not in sent[0]
    data = prod.bundles[0]['data']
    assert data['cams'] is True                                     # итог — с ракурсами
    assert not (scenes / 'living-runs').exists()                    # гостиная не правлена — прежняя сцена
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    assert json.loads((wd / 'edit-dirty.json').read_text()) == [['p0', 'b2']]
    parts = json.loads((wd / 'bedrooms-parts.json').read_text())
    assert {e['src_id']: e['rebuilt'] for e in parts['apartment_rooms']} == {'b1': False, 'b2': True}
    ed = {r['id']: r for r in json.loads((wd / 'result-edited.json').read_text())['panels'][0]['rooms']}
    b2 = ed['b2']
    assert b2['bbox'] == {'x': 375.0, 'y': 425.0, 'w': 450.0, 'd': 300.0} and b2['edited'] == {'w': 450, 'd': 300}
    assert b2['plan']['bbox'] == {'x': 400, 'y': 400, 'w': 400, 'd': 350} and 'user_dims' in b2['flags'] and b2['name'] == 'Кабинет-спальня'
    assert b2['areaM2'] == round(14.0 * 450 / 400 * 300 / 350, 2)
    assert 'user_dims' not in ed['b1']['flags'] and ed['r1'] == _boxed()['panels'][0]['rooms'][0]
    assert json.loads((wd / 'result.json').read_text()) == _boxed()          # канон задания — как прочитан
    assert all(b.get('cams') for b in (json.loads(p.read_text()) for p in wd.glob('bundle-*-v3-*.json')))
    assert not any(json.loads(p.read_text()).get('cams') for p in wd.glob('bundle-*-v1-*.json'))   # промежуточная — без ракурсов


def test_edit_living_runs_living_stage(prod, mk, tmp_path):
    scenes = _old_scene(tmp_path)
    _edit_rebuild(prod, [_edit('r1', 560, 420)])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and (scenes / 'living-runs').read_text() == '1'


def test_edit_scene_of_other_living_not_reused(prod, mk, tmp_path):
    """Сцена на диске — не той гостиной (план перечитан и т. п.): стадия гостиной идёт заново, а не берёт чужую."""
    scenes = _old_scene(tmp_path, room=('p0', 'zz'))
    _edit_rebuild(prod, [_edit('b2', 450, 300)])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and (scenes / 'living-runs').read_text() == '1'


def test_edit_room_found_by_anchor_when_ids_changed(prod, mk, tmp_path):
    """id плана сменились (перечитывание): правка находит комнату по центру в долях охвата панели (спальня 2 — (0,75; 0,77))."""
    _old_scene(tmp_path)
    _edit_rebuild(prod, [_edit('old-b2', 450, 300, anchor={'x': 0.75, 'y': 0.766})])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    assert w.done == [(RID, 'rebuilt')] and json.loads((wd / 'edit-dirty.json').read_text()) == [['p0', 'b2']]


def test_edit_without_room_fails_no_match(prod, mk):
    _edit_rebuild(prod, [_edit('gone', 450, 300, anchor={'x': 5, 'y': 5})])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    fails = prod.by('/api/trial/worker/rebuild/fail')
    assert [f['code'] for f in fails] == ['no_match'] and prod.bundles == []


# ───────────────────────── «Подтвердить планировку» (confirm, ход по комнатам, замеры; T-20261111-16) ─────────────────────────

def test_confirm_without_edits_publishes_one_version_not_no_match(prod, mk, tmp_path):
    """Пустое подтверждение (только пересчёт фото-права): не `no_match`, одна итоговая версия; ход — пустой, замеры — в публикации."""
    _old_scene(tmp_path)
    _edit_rebuild(prod, [], confirm=True)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and prod.by('/api/trial/worker/rebuild/fail') == []
    sent = prod.by('/api/trial/worker/rebuild/publish')
    assert len(sent) == 1 and len(prod.bundles) == 1
    t = sent[0]['timings']
    assert {'v1_s', 'publish_s'} <= set(t) and all(isinstance(v, (int, float)) and v >= 0 for v in t.values())
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    assert json.loads((wd / 'progress.json').read_text()) == {'rooms': {}, 'done': 0, 'total': 0}


def test_confirm_bedroom_progress_file_and_heartbeat(prod, mk, tmp_path):
    """Правка спальни 2 под кнопкой: ход по комнатам страницы в `progress.json` (в конце — «готова», 1 из 1), пульс аренды несёт его
    серверу (`progress`); гостиная не правлена — её в ходе нет."""
    _old_scene(tmp_path)
    _edit_rebuild(prod, [_edit('b1', built=True), {**_edit('b2', 450, 300), 'dimsOk': True}], confirm=True)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    prog = json.loads((wd / 'progress.json').read_text())
    assert prog['total'] == 1 and prog['done'] == 1 and list(prog['rooms'].values()) == ['ready'] and 'living' not in prog['rooms']
    beats = [h['progress'] for h in prod.by('/api/trial/worker/rebuild/heartbeat') if 'progress' in h]
    assert beats and all(set(b) == {'rooms', 'done', 'total'} and b['total'] == 1 for b in beats)
    assert 'bedrooms_s' in prod.by('/api/trial/worker/rebuild/publish')[0]['timings']


def test_confirm_dims_ok_gives_trust_flag_in_copy(prod, mk, tmp_path):
    """Галочка «размеры верны» без размеров (`dimsOk`): в копии результата у комнаты флаг `user_dims`, геометрия как прочитана."""
    _old_scene(tmp_path)
    _edit_rebuild(prod, [{**_edit('b1'), 'dimsOk': True}], confirm=True)
    w = mk(furnish=True)
    w.loop(max_iter=1)
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    b1 = {r['id']: r for r in json.loads((wd / 'result-edited.json').read_text())['panels'][0]['rooms']}['b1']
    assert w.done == [(RID, 'rebuilt')] and 'user_dims' in b1['flags'] and 'edited' not in b1 and b1['bbox']['w'] == 400


# ───────────────────────── окна и двери агента (opening_edits поверх копии, T-20261110-39) ─────────────────────────

def _opening(key, kind='door', c=(400, 575), w=80, removed=False, built=False, src_c=None):
    return {'panel': 'p0', 'key': key, 'srcIdx': int(key[1:]) if key[0] == 's' else None, 'srcC': list(src_c) if src_c else None,
            'kind': kind, 'c': list(c), 'widthCm': w, 'removed': removed, 'built': built}


def test_edit_door_between_bedrooms_rebuilds_both_living_kept(prod, mk, tmp_path):
    """Дверь агента на стене между спальнями (x = 400): пересобираются обе спальни, гостиная — прежняя сцена; в копии — проём с ключом,
    канон без него."""
    scenes = _old_scene(tmp_path)
    _edit_rebuild(prod, [], openingEdits=[_opening('uDOOR001')])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    assert not (scenes / 'living-runs').exists()
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    assert json.loads((wd / 'edit-dirty.json').read_text()) == [['p0', 'b1'], ['p0', 'b2']]
    ops = json.loads((wd / 'result-edited.json').read_text())['panels'][0]['openings']
    assert ops == [{'kind': 'door', 'c': [400.0, 575.0], 'widthCm': 80.0, 'exterior': False, 'key': 'uDOOR001', 'user': True}]
    assert 'openings' not in json.loads((wd / 'result.json').read_text())['panels'][0]         # канон — как прочитан


def test_furnish_rebuild_keeps_openings(prod, mk, tmp_path):
    """«Обустроить» после правки проёмов: тур строится с ними (копия), а не по прочитанному."""
    _rebuild(prod, ['bedroom-1'], flagged=('b1',), result=_boxed(), openingEdits=[_opening('uDOOR002', built=True)])
    prod.rebuilds[0]['result']['panels'][0]['rooms'][2]['flags'] = ['dims_mismatch']
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    ops = json.loads((wd / 'result-consent.json').read_text())['panels'][0]['openings']   # сборка шла по копии с проёмом агента
    assert [o['key'] for o in ops] == ['uDOOR002']


def test_furnish_rebuild_keeps_edits(prod, mk, tmp_path):
    """«Обустроить» после правки: тур строится с правками агента (копия с размером), не по прочитанному."""
    _rebuild(prod, ['bedroom-1'], flagged=('b1',), result=_boxed(), edits=[_edit('b2', 450, 300, built=True)])
    prod.rebuilds[0]['result']['panels'][0]['rooms'][2]['flags'] = ['dims_mismatch']
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    wd = next((tmp_path / 'trial' / JID).glob('r1-*'))
    rooms = {r['id']: r for r in json.loads((wd / 'result-consent.json').read_text())['panels'][0]['rooms']}
    assert rooms['b2']['edited'] == {'w': 450, 'd': 300} and 'approx_consent' in rooms['b1']['flags']
    pan = {r['src_id']: r for r in prod.bundles[0]['data']['trial']['panels'][0]['rooms']}
    assert pan['b2']['edited'] == {'w': 450, 'd': 300}


# ── пул: сколько угодно листов одновременно (T-20261202-9; владелец TG 3257–3266) ──────────────────────────────────────

POOL_JIDS = [f'PoolJob{i:015d}' for i in range(8)]       # 22 знака — как TOKEN_RE


class MultiProd:
    """Поддельный прод с НЕСКОЛЬКИМИ арендами сразу (у `Prod` одна `lease`): claim отдаёт по заданию, ограждение — по номеру задания."""

    def __init__(self):
        self.jobs, self.reqs, self.leases = [], [], {}
        self.lock = threading.Lock()
        self.input = b'\x89PNG fake'

    def add_job(self, jid):
        self.jobs.append({'id': jid, 'kind': 'floorplan', 'attempt': 1, 'leaseToken': 'L' * 32, 'leaseUntil': 'x', 'inputMime': 'image/png',
                          'inputBytes': len(self.input), 'inputHash': None, 'listingText': 'Lounge 3x4', 'budgetUsd': 0.1})

    def by(self, path):
        with self.lock:
            return [b for p, b, _ in self.reqs if p == path]


@pytest.fixture
def mprod():
    p = MultiProd()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body=None, raw=None):
            data = raw if raw is not None else json.dumps(body or {}).encode()
            self.send_response(code)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == '/api/health':
                return self.send(200, {'ok': True})
            if self.path.endswith('/input') and self.path.startswith('/api/trial/worker/'):
                return self.send(200, raw=p.input)
            self.send(404, {})

        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
            with p.lock:
                p.reqs.append((self.path, b, dict(self.headers)))
                if self.path == '/api/trial/worker/claim':
                    if b.get('paused') or not p.jobs:
                        return self.send(200, {'ok': True, 'job': None})
                    j = p.jobs.pop(0)
                    p.leases[j['id']] = j
                    return self.send(200, {'ok': True, 'job': j})
            self.send(200, {'ok': True, 'leaseUntil': 'x', 'status': 'queued'})
    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    p.url = f'http://127.0.0.1:{srv.server_address[1]}'
    yield p
    srv.shutdown()


def _mem_for(mk, jobs: float, min_gb: float = 3.0, per_mb: float = 600.0):
    """MemAvailable в meminfo на `jobs` листов сверх порога (+ запас 50 МБ на округление)."""
    kb = int((min_gb * 1024 + per_mb * jobs + 50) * 1024)
    mk.mem.write_text(f'MemTotal:       16000000 kB\nMemAvailable:    {kb} kB\n')


HANG_S = 600.0     # ожидание события: срок — только страховка от зависания, исход решает событие (под нагрузкой 20 с не хватало)


def _until(cond, timeout=HANG_S):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_pool_takes_by_memory_then_waits_then_takes_and_stop_returns_all(mprod, mk, tmp_path):
    """ОЗУ на 3 листа: берёт 3 и не берёт 4-е (claim paused, задание ждёт в очереди сервера); память освободилась — берёт; стоп — все назад без траты попытки."""
    for jid in POOL_JIDS[:4]:
        mprod.add_job(jid)
    _mem_for(mk, 3)
    w = mk('slow', url=mprod.url, pool_max=None)             # дети спят 60 с — задания держат места
    th = threading.Thread(target=w.loop, daemon=True)
    th.start()
    assert _until(lambda: len(w.active) == 3)
    assert _until(lambda: any(c.get('paused') and 'pool 3/3' in c.get('pauseReason', '') for c in mprod.by('/api/trial/worker/claim')))
    assert len(mprod.jobs) == 1 and len(w.active) == 3                                # 4-е осталось в очереди
    assert len([c for c in mprod.by('/api/trial/worker/claim') if not c.get('paused')]) == 3          # три взятия без паузы, дальше — paused
    _mem_for(mk, 4)                                                                   # память освободилась
    assert _until(lambda: len(w.active) == 4 and not mprod.jobs)
    # два задания не делят папку: у каждого своя, со своим `--job-id`
    assert _until(lambda: all(list((w.cfg.base / j).glob('a1-*/argv.json')) for j in POOL_JIDS[:4]))
    dirs = [next((w.cfg.base / j).glob('a1-*')) for j in POOL_JIDS[:4]]
    assert len({str(d) for d in dirs}) == 4
    for j, d in zip(POOL_JIDS[:4], dirs):
        a = json.loads((d / 'argv.json').read_text())
        assert f'--job-id={j}' in a and a[a.index('--workdir') + 1] == str(d)
    assert _until(lambda: {h['id'] for h in mprod.by('/api/trial/worker/heartbeat')} >= set(POOL_JIDS[:4]))   # у каждого своя аренда и heartbeat
    w.stop.set()                                                                                    # остановка службы
    th.join(HANG_S)
    assert not th.is_alive() and not w.active
    fails = mprod.by('/api/trial/worker/fail')
    assert sorted(f['id'] for f in fails) == POOL_JIDS[:4]
    assert all(f['code'] == 'waiting_capacity' and f['retryable'] is True for f in fails)          # назад в очередь, попытка не тратится
    assert w.streak == 0 and w.pause_until == 0.0 and mprod.by('/api/trial/worker/result') == []


def test_pool_runs_jobs_in_parallel_and_logs_each_take(mprod, mk, capsys):
    """Три быстрых задания идут вместе (все три аренды живы одновременно) и все приняты; в журнале на каждое взятие — «пул k/N, ОЗУ свободно X ГБ»."""
    for jid in POOL_JIDS[:3]:
        mprod.add_job(jid)
    _mem_for(mk, 3)
    w = mk('ok', url=mprod.url, pool_max=None)
    peak = []
    orig = w.process

    vse_troe = threading.Barrier(3)     # ни одно не идёт дальше, пока не взяты все три: одновременность — событие, а не «успели за 0,75 с»

    def watch(job):
        vse_troe.wait(HANG_S / 5)
        peak.append(len(w.active))
        orig(job)
    w.process = watch
    th = threading.Thread(target=w.loop, daemon=True)
    th.start()
    assert _until(lambda: len(w.done) == 3)
    w.stop.set()
    th.join(HANG_S)
    assert sorted(j for j, r in w.done if r == 'done') == POOL_JIDS[:3] and max(peak) == 3
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if ' пул ' in ln and 'ОЗУ свободно' in ln and ': пул ' in ln]
    assert len(lines) == 3 and all('ГБ' in ln for ln in lines)
    assert sorted(ln.split(': пул ')[1].split(',')[0].split('/')[0] for ln in lines) == ['1', '2', '3']


def test_pool_max_one_is_the_old_sequential_path(prod, mk):
    """TRIAL_POOL_MAX=1 (и умолчание конструктора): без потоков и без опроса учёток — как до пула, задание идёт прямо в потоке цикла."""
    prod.add_job()
    w = mk()
    assert w.cfg.pool_max == 1
    import threading as th_
    main = th_.current_thread()
    seen = []
    orig = w.process
    w.process = lambda job: (seen.append(th_.current_thread() is main), orig(job))
    w.acct_room = lambda now=None: (_ for _ in ()).throw(AssertionError('учётки не опрашиваются'))
    w.loop(max_iter=2)
    assert w.done == [(JID, 'done')] and seen == [True] and not w.active


def test_pool_cfg_from_env():
    c = wk.Cfg.from_env({'TRIAL_WORKER_TOKEN': TOKEN})
    assert c.pool_max is None and c.pool_mb == 600.0 and c.pool_pct == 0.5                   # по умолчанию потолка нет
    assert wk.Cfg.from_env({'TRIAL_POOL_MAX': '1'}).pool_max == 1                               # аварийный выключатель
    assert wk.Cfg.from_env({'TRIAL_POOL_MAX': '0'}).pool_max == 1 and wk.Cfg.from_env({'TRIAL_POOL_MAX': 'x'}).pool_max is None
    c = wk.Cfg.from_env({'TRIAL_POOL_MAX': '6', 'TRIAL_POOL_MB_NA_LIST': '800', 'TRIAL_POOL_PCT_NA_CHTENIE': '2'})
    assert (c.pool_max, c.pool_mb, c.pool_pct) == (6, 800.0, 2.0)


def test_pool_limit_by_memory_accounts_and_switch(mk):
    w = mk(pool_max=None)
    _mem_for(mk, 3)
    assert w.pool_limit()[0] == 3                                                               # только по ОЗУ (legacy: учётки не считаются)
    mk.mem.write_text('MemTotal:       16000000 kB\nMemAvailable:    2000000 kB\n')
    assert w.pool_limit()[0] == 0                                                               # ниже порога памяти — не берём
    _mem_for(mk, 10)
    assert w.pool_limit()[0] == 10                                                              # без постоянного потолка
    w.cfg.pool_max = 4
    assert w.pool_limit()[0] == 4                                                               # аварийный потолок
    w.cfg.pool_max = None
    w.cfg.reader = 'etazhi'
    w.room_seen = (time.time(), 2)
    assert w.pool_limit()[0] == 2                                                               # учётки выдержат 2 чтения — меньше памяти
    w.room_seen = (time.time(), 0)
    assert w.pool_limit()[0] == 0
    mk.mem.write_text('нет такого поля\n')
    assert w.pool_limit() == (0, 0.0)                                                           # память не прочитана — не берём


def test_acct_room_counts_reads_per_account(mk, monkeypatch):
    import try_etazhi
    import uchetki
    w = mk(reader='etazhi', pool_max=None, pool_pct=3.0)                                        # порог окна 70 %, 3 % на чтение (явно: умолчание 0,5)
    st = lambda n, p5: {'name': n, 'ok': True, 'nums': (p5, 0, 0, 0), 'p5': p5, 'p7': 0, 'error': None}   # noqa: E731
    calls = []
    states = [st('a', 10), st('b', 40), st('c', 70), st('d', 5)]

    def pick():
        calls.append(1)
        return {'order': ['a', 'b', 'c'], 'states': states}                                    # d не в порядке (выключена/не подходит)
    monkeypatch.setattr(uchetki, 'pick', pick)
    assert try_etazhi.five_pause({}) == 70
    now = time.time()
    assert w.acct_room(now) == (60 // 3) + (30 // 3) + 0                                        # a: 20, b: 10, c: у порога — 0
    assert w.acct_room(now + 10) == 30 and len(calls) == 1                                      # опрос учёток — раз в минуту
    w.cfg.pool_pct = 7
    assert w.acct_room(now + 61) == (60 // 7) + (30 // 7) + 0 and len(calls) == 2
    monkeypatch.setattr(uchetki, 'pick', lambda: (_ for _ in ()).throw(uchetki.NoAccount('никто не ответил')))
    assert w.acct_room(now + 130) == 1                                                          # не посчитали — по одному, «пусто» решают ворота
    leg = mk(pool_max=None)
    assert leg.acct_room() is None                                                              # legacy: агент не зовётся — учётки не при чём


def test_acct_room_share_divided_by_capacity(mk, monkeypatch):
    """Доля окна на чтение = pool_pct / emkost_5ch учётки (владелец 17.12, TG 6618/6626): algor 0,5 %, pakardev 0,125 %; нет поля — 1."""
    import uchetki
    w = mk(reader='etazhi', pool_max=None)
    assert w.cfg.pool_pct == 0.5
    st = lambda n, p5, e=None: {'name': n, 'ok': True, 'nums': (p5, 0, 0, 0), 'p5': p5, 'p7': 0, 'error': None, **({} if e is None else {'emkost_5ch': e})}   # noqa: E731
    monkeypatch.setattr(uchetki, 'pick', lambda: {'order': ['pakardev', 'algor', 'common'], 'states': [st('pakardev', 0, 4), st('algor', 40, 1), st('common', 60)]})
    assert w.acct_room(time.time()) == 70 // 0.125 + 30 // 0.5 + 10 // 0.5                    # 560 + 60 + 20 (common без поля — ёмкость 1)


def test_uchetki_rules_capacity_fields(tmp_path):
    import json as _j
    import uchetki
    r = uchetki.load_rules()
    by = {a['name']: a for a in r['uchetki']}
    assert (by['pakardev']['emkost_5ch'], by['pakardev']['emkost_nedelya']) == (4, 2)
    assert all(a['emkost_5ch'] == 1 and a['emkost_nedelya'] == 1 for n, a in by.items() if n != 'pakardev')
    s = uchetki.survey(r, run=lambda *a, **k: (_ for _ in ()).throw(OSError('нет')), now=1.0)
    assert {x['name']: x['emkost_5ch'] for x in s}['pakardev'] == 4
    bad = dict(r, uchetki=[dict(r['uchetki'][0], emkost_5ch=0)])
    p = tmp_path / 'u.json'
    p.write_text(_j.dumps(bad))
    with pytest.raises(uchetki.NoAccount):
        uchetki.load_rules(str(p))


def test_day_counter_pending_blocks_parallel_takes_without_losing_a_run(tmp_path):
    """Потолок суток при параллели: задания в пути, ещё не записавшие прогон, считаются — иначе k взятых подряд все прошли бы (проверка-потом-запись);
    параллельные `record_run` строк не теряют."""
    import try_etazhi as te
    now = time.time()
    ok = lambda: (1, int(now) + 100, 1, int(now) + 100)   # noqa: E731
    te.record_run(tmp_path, 'JOB-A', now=now)
    env = {'TRIAL_ETAZHI_DAY_CAP': '3'}
    assert te.queue_busy(tmp_path, env=env, now=now, numbers=ok) is None
    assert te.queue_busy(tmp_path, env=env, now=now, numbers=ok, pending=['JOB-A', 'JOB-B']) is None          # A уже записан — вдвойне не считается: 1 + B = 2 < 3
    why = te.queue_busy(tmp_path, env=env, now=now, numbers=ok, pending=['JOB-A', 'JOB-B', 'JOB-C'])           # 1 + B + C = 3
    assert why and 'потолок прогонов за сутки: 3 из 3' in why and 'ещё не записаны: 2' in why
    assert te.runs_ids_last_day(tmp_path, now) == {'JOB-A'}
    ths = [threading.Thread(target=te.record_run, args=(tmp_path, f'P{i}', now)) for i in range(60)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert te.runs_last_day(tmp_path, now) == 61 and len(te.runs_ids_last_day(tmp_path, now)) == 61                # ни одна строка не потерялась


def test_worker_busy_counts_inflight_jobs_uncached(tmp_path, monkeypatch):
    """Пока задания идут, ворота суток спрашиваются на КАЖДОМ взятии (не из минутного кэша) и с номерами заданий в пути; пересборки в счёт не идут."""
    import try_etazhi
    got = []
    monkeypatch.setattr(try_etazhi, 'queue_busy', lambda base, now=None, **kw: got.append(kw.get('pending')) or None)
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False, pool_max=None), api=object())
    t = time.time()
    w.etazhi_busy(now=t)
    w.etazhi_busy(now=t + 1)
    assert got == [None]                                                                        # ничего не идёт — как прежде, кэш минуты
    w.active = {'J1': (None, 'J1'), 'J2': (None, 'J2'), 'R1': (None, 'J1')}                       # R1 — пересборка того же задания J1
    w.etazhi_busy(now=t + 2)
    w.etazhi_busy(now=t + 3)
    assert got[1:] == [['J1', 'J2'], ['J1', 'J2']]


def test_pool_numbers_cached_a_minute(tmp_path, monkeypatch):
    import try_etazhi
    n = []
    monkeypatch.setattr(try_etazhi, 'limit_numbers', lambda: n.append(1) or (1, 2, 3, 4))
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=object())
    assert w.pool_numbers() == (1, 2, 3, 4) and w.pool_numbers() == (1, 2, 3, 4) and len(n) == 1
    w.numbers_seen = (0.0, None)
    monkeypatch.setattr(try_etazhi, 'limit_numbers', lambda: (_ for _ in ()).throw(ValueError('нет счётчика')))
    for _ in range(2):
        with pytest.raises(ValueError):
            w.pool_numbers()                                                                    # сбой тоже держится минуту — без пачки опросов по ssh


def test_pool_unit_crash_is_logged_and_does_not_kill_loop(prod, mk, capsys):
    prod.add_job()
    w = mk(pool_max=None)
    _mem_for(mk, 3)
    w.process = lambda job: (_ for _ in ()).throw(RuntimeError('сбой кода задания'))
    w.loop(max_iter=3)
    assert not w.active and 'сбой кода задания' in capsys.readouterr().out


def test_fail_streak_is_thread_safe(tmp_path):
    """Серия сбоев из потоков пула: 6 сбоев при пороге 3 — ровно две паузы, счётчик в нуле."""
    class Api:
        def call(self, *a, **k):
            return 200, {}
    w = wk.Worker(wk.Cfg(base=tmp_path, fail_streak=3, retry_s=0.0), api=Api())
    ths = [threading.Thread(target=w.fail, args=({'id': f'J{i}', 'attempt': 1, 'leaseToken': 'x'}, tmp_path, 'internal', True)) for i in range(6)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert w.streak == 0 and w.pause_until > time.time() + 500 and len(w.done) == 6


def test_child_and_trace_are_per_thread(tmp_path):
    """`child` и `trace_for` — свои у каждого потока: процесс одного задания не затирается другим."""
    w = wk.Worker(wk.Cfg(base=tmp_path), api=object())
    w.child, w.trace_for = 'main-child', ('main',)
    seen = {}

    def other():
        seen['before'] = (w.child, w.trace_for)
        w.child, w.trace_for = 'other-child', ('other',)
        seen['after'] = (w.child, w.trace_for)
    t = threading.Thread(target=other)
    t.start()
    t.join()
    assert seen == {'before': (None, None), 'after': ('other-child', ('other',))} and (w.child, w.trace_for) == ('main-child', ('main',))


def test_tour_marks_are_per_job_machine_stays_while_another_waits(tmp_path, monkeypatch):
    """Legacy-путь, два задания пула: `tour_end` одного снимает ТОЛЬКО его метку — метки идут по номеру задания (набор, а не один флаг), машину рендера поток сервиса кадров
    выключает, лишь когда живых меток нет (`render_tour`, ③)."""
    import functools
    import types
    sys.path.insert(0, str(ROOT / 'tools' / 'scout'))
    import render_tour as rt
    spool = str(tmp_path / 'spool')
    shim = types.SimpleNamespace(begin=lambda jid, python, log=print: rt._mark(jid, spool, machine='pending'), finish=functools.partial(rt.finish, spool=spool))
    w = wk.Worker(wk.Cfg(base=tmp_path), api=object())
    monkeypatch.setattr(w, '_tour_mod', lambda: shim)
    a, b = POOL_JIDS[:2]
    ths = [threading.Thread(target=w.tour_begin, args=(j,)) for j in (a, b)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    live = lambda: sorted(p.name for p in Path(spool).glob('*.active'))   # noqa: E731
    assert live() == [f'{a}.active', f'{b}.active']
    w.tour_end(a)
    assert live() == [f'{b}.active']                                                            # b ещё ждёт машину — его метка цела
    w.tour_end(b)
    assert live() == []
    w.cfg.reader = 'etazhi'
    w.tour_begin(a)
    assert live() == []                                                                         # путь Этажей: не греем ни на одной фазе (T-20261202-6 ч. 0)



# ── 23.12, директор (сбой 07:36: DNS мигнул — задание потеряло аренду): окно терпения heartbeat ──

class _NetApi:
    """Подставной `Api.call`: ответы по списку (NetError — сбой сети, ('hang', с) — завис, иначе (статус, тело)); считает вызовы."""

    def __init__(self, script):
        self.script, self.n, self.times = list(script), 0, []

    def call(self, method, path, body=None, **kw):
        self.n += 1
        self.times.append(time.time())
        step = self.script.pop(0) if self.script else (200, {'ok': True})
        if isinstance(step, tuple) and step and step[0] == 'hang':
            time.sleep(step[1])
            return 200, {'ok': True}
        if step is wk.NetError:
            raise wk.NetError('POST /api/trial/worker/heartbeat: URLError: [Errno -3] Temporary failure in name resolution')
        return step


def _hb(tmp_path, script, **cfg):
    from types import SimpleNamespace
    c = wk.Cfg(**{'heartbeat_s': 5.0, 'heartbeat_retry_s': 0.05, 'heartbeat_http_s': 1.0, 'stage_poll_s': 0.01, **cfg})
    w = SimpleNamespace(api=_NetApi(script), cfg=c, spent=lambda wd: 0.0)
    (tmp_path / 'stage').write_text('walls')
    return wk.Heartbeat(w, {'id': 'J1', 'attempt': 1, 'leaseToken': 't'}, tmp_path), w


def test_heartbeat_net_blip_keeps_the_task_and_retries_fast_not_after_the_full_period(tmp_path, capsys):
    """Три удара подряд не прошли (DNS) — задание живо (lost не ставится), повторы идут через heartbeat_retry_s, а не через heartbeat_s=5 с;
    четвёртый прошёл — в журнале «снова проходит»."""
    hb, w = _hb(tmp_path, [wk.NetError, wk.NetError, wk.NetError, (200, {'ok': True})])
    hb.start()
    t0 = time.time()
    while w.api.n < 4 and time.time() - t0 < 3:
        time.sleep(0.02)
    hb.stop_ev.set()
    hb.join(2)
    assert w.api.n >= 4 and time.time() - t0 < 2.5                        # четыре удара быстрее одного периода в 5 с
    assert not hb.lost.is_set()
    out = capsys.readouterr().out
    assert 'задание не снимаю' in out and 'снова проходит после 3 неудач' in out
    assert out.count('задание не снимаю') == 1                             # строка о первом сбое — одна, не по числу ударов


def test_heartbeat_three_misses_over_45_seconds_task_alive_and_warning_once(tmp_path, monkeypatch, capsys):
    """Ровно сегодняшний случай на часах: удары в 0, 20 и 45 с не прошли — задание живо, «не проходит уже 45 с» — один раз, четвёртый прошёл."""
    now = [1000.0]
    monkeypatch.setattr(wk, 'time', type('T', (), {'time': staticmethod(lambda: now[0]), 'sleep': staticmethod(time.sleep), 'strftime': staticmethod(time.strftime)}))
    hb, w = _hb(tmp_path, [wk.NetError, wk.NetError, wk.NetError, wk.NetError, (200, {'ok': True})])
    for dt in (0, 20, 25, 5):                                              # 0, 20, 45, 50 с
        now[0] += dt
        assert hb.beat() is False and not hb.lost.is_set()
    out = capsys.readouterr().out
    assert out.count('не проходит уже 45 с (3 раз)') == 1 and out.count('не проходит уже') == 1
    assert hb.beat() is True and not hb.lost.is_set()
    assert 'снова проходит после 4 неудач за 50 с' in capsys.readouterr().out
    assert hb.net_n == 0


def test_heartbeat_dns_hang_is_cut_by_wall_clock_not_by_urlopen_timeout(tmp_path):
    """Зависший запрос (DNS вне срока urlopen) — не дольше heartbeat_http_s по часам: сбой сети, а не часы ожидания; цикл ударов не стоит."""
    hb, w = _hb(tmp_path, [('hang', 4)], heartbeat_http_s=0.2)
    t0 = time.time()
    assert hb.beat() is False
    assert time.time() - t0 < 1.5 and hb.net_n == 1 and not hb.lost.is_set()


def test_heartbeat_server_409_still_loses_the_lease_even_after_net_blips(tmp_path):
    """Терпение — только про сеть: 409 от сервера (аренда истекла/забрана) задание снимает, как раньше."""
    hb, w = _hb(tmp_path, [wk.NetError, (409, {'error': 'lease_lost'})])
    assert hb.beat() is False and not hb.lost.is_set()
    hb.beat()
    assert hb.lost.is_set()


def test_heartbeat_server_5xx_counts_as_a_miss_for_the_retry_pace_but_is_not_a_net_failure(tmp_path):
    hb, w = _hb(tmp_path, [(503, None), (200, {'ok': True})])
    assert hb.beat() is False and hb.net_n == 0 and not hb.lost.is_set()
    assert hb.beat() is True


# ── Z195-Э3: запасной исполнитель вне дома (TRIAL_WORKER_LANE=reserve, имя rezerv-…) ────────────────────────────────────────────────────────────────

def test_z195_e3_rezerv_iz_okruzheniya():
    c = wk.Cfg.from_env({'TRIAL_WORKER_LANE': 'reserve', 'TRIAL_WORKER_ID': 'rezerv-cpu1', 'TRIAL_READER': 'etazhi'})
    assert (c.lane, c.worker_id, c.pool_max, c.fon_mebel, c.partner_mebel) == ('reserve', 'rezerv-cpu1', 1, False, False)   # по одному (платное API), мебели и фото нет
    with pytest.raises(ValueError, match='rezerv-'):
        wk.Cfg.from_env({'TRIAL_WORKER_LANE': 'reserve', 'TRIAL_WORKER_ID': 'dev-host', 'TRIAL_READER': 'etazhi'})          # имя не rezerv- — сервер не примет очередь
    with pytest.raises(ValueError, match='rezerv-'):
        wk.Cfg.from_env({'TRIAL_WORKER_ID': 'rezerv-cpu1'})                                                                  # имя запасного без очереди reserve — сервер вернёт 400
    with pytest.raises(ValueError, match='Этажей'):
        wk.Cfg.from_env({'TRIAL_WORKER_LANE': 'reserve', 'TRIAL_WORKER_ID': 'rezerv-cpu1'})                                  # прежний путь вызывальщика не знает
    with pytest.raises(ValueError, match='TRIAL_WORKER_LANE'):
        wk.Cfg.from_env({'TRIAL_WORKER_LANE': 'rezerv'})


def test_z195_e3_rezerv_svoi_papki_bez_perestroek_i_foto(tmp_path, monkeypatch):
    r = wk.Worker(wk.Cfg(base=tmp_path / 'r', reader='etazhi', furnish=False, lane='reserve', worker_id='rezerv-x'), api=object())
    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    monkeypatch.setenv('TRIAL_PARTNER_REBUILDS', '1')
    monkeypatch.setenv('TRIAL_DORABOTKA', '1')
    assert r.rebuild_skills() == {} and r._tour_mod() is None                      # пересборки и фото тура — дому; и при любых флагах
    assert r.runs_base() == tmp_path / 'r' / 'reserve-runs' and r.bez_potolka() == {'bez_potolka': True}   # суточный счёт /try не его
    r.potolok_at = 0
    r.potolok_tick()                                                              # статуса суточного потолка у запасного нет
    assert not (tmp_path / 'r' / 'etazhi-potolok.json').exists()


def test_z195_e3_rezerv_claim_s_ocheredyu_i_okruzhenie_dom_molchit(prod, mk, monkeypatch):
    """В claim — `lane: reserve` без ключей пересборок; процесс чтения получает TRIAL_DOM_MOLCHIT=1 (вызывальщик: online — сразу API по потолку 2, queue — с 23-го часа);
    у воркера дома этой переменной нет (иначе он перестал бы ждать подписку)."""
    seen = []
    orig = wk.Worker.run_child

    def spy(self, cmd, log_path, timeout_s, hb, env=None):
        seen.append((self.cfg.lane, dict(env or {})))
        return orig(self, cmd, log_path, timeout_s, hb, env)

    monkeypatch.setattr(wk.Worker, 'run_child', spy)
    monkeypatch.delenv('TRIAL_DOM_MOLCHIT', raising=False)
    prod.add_job()
    w = mk(worker_id='rezerv-test', lane='reserve')
    w.loop(max_iter=2)
    claims = prod.by('/api/trial/worker/claim')
    assert claims and {k: v for k, v in claims[0].items() if k != 'instance'} == {'workerId': 'rezerv-test', 'version': wk.VERSION, 'paused': False, 'lane': 'reserve'}
    assert seen and seen[0][0] == 'reserve' and seen[0][1]['TRIAL_DOM_MOLCHIT'] == '1' and seen[0][1]['TRIAL_UCHET_LEASE']   # учёт вызовов Э2 — по той же аренде
    prod.reqs.clear()
    seen.clear()
    prod.add_job()
    mk(worker_id='dev-home').loop(max_iter=2)
    assert seen and 'TRIAL_DOM_MOLCHIT' not in seen[0][1]


def test_z195_e3_rezerv_istochnik_tolko_u_zadanij_partnera(tmp_path):
    r = wk.Worker(wk.Cfg(base=tmp_path / 'r', reader='etazhi', furnish=False, lane='reserve', worker_id='rezerv-x'), api=object())
    (tmp_path / 'wd').mkdir()
    assert r.istochnik_chteniya({'id': 'J1', 'partner': False}, tmp_path / 'wd') is None        # у людей пакета нет
    assert r.istochnik_chteniya({'id': 'J1', 'partner': True}, tmp_path / 'wd') in ('subscription', 'api', 'api_home_down', 'record', 'cache')
    t = wk.Worker(wk.Cfg(base=tmp_path / 't', reader='etazhi', furnish=False), api=object())
    assert t.istochnik_chteniya({'id': 'J1', 'partner': True}, tmp_path / 'wd') is None         # воркер /try — как был
