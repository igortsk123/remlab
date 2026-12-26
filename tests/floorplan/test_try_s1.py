"""/try С1 (план try-skvoznoy-02): экран Э2 «таблица комнат» ждёт «Далее», запись шагов задания в базу, фактура, план для 3D.

Мерка брифа T-try-S1/Э2: e2e с подменой агента — загрузка → Э2 → «Далее» → результат; шагов в записи = вызовов; в записи нет ключей и
заголовков; без «Далее» агент не зван; откат `TRIAL_READER`. Воркер — против поддельного прода (`test_worker.Prod` + ручки С1), процесс
Этажей — поддельный (`FAKE_ETAZHI`: те же файлы, что у `try_etazhi.py job`, каждый «вызов модели» — строка в FAKE_CALLS).
"""
import json
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
sys.path.insert(2, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402,F401 — `pipeline` листа (floorplan) ДО остальных: `tools/scout/pipeline.py` того же имени исполняет прогон при импорте
import komnaty_tablica as KT  # noqa: E402
import try_etazhi as te  # noqa: E402
import try_trace  # noqa: E402
import worker as wk  # noqa: E402
import test_worker as TW  # noqa: E402
from test_try_etazhi import L5, fake_chain, job_args, sheet  # noqa: E402,F401 — `sheet` — фикстура

JID, TOKEN = TW.JID, TW.TOKEN
SID = try_trace.sid_of(JID)
SECRET = 'sk-ant-' + 'k' * 30

EKRAN = {'v': 1, 'title': ['Вот что удалось найти на плане.', 'Для продолжения нажмите Далее.'], 'cols': ['Комната', 'Длина', 'Ширина', 'Площадь'],
         'note': None, 'empty': None,
         'rows': [{'n': 0, 'name': 'Кухня', 'outside': False, 'cells': {
             'dlina': {'v': 3.2, 'yellow': False, 'why': None, 'src': 'plan'}, 'shirina': {'v': None, 'yellow': True, 'why': 'нет на плане', 'src': None},
             'ploshchad': {'v': 9.8, 'yellow': False, 'why': None, 'src': 'plan'}}}],
         'total': {'name': 'Общая площадь (без балкона и лоджии)', 'cell': {'v': 41.0, 'yellow': True, 'why': 'проверьте', 'src': 'plan'}, 'living': None},
         'asks': []}

FAKE_ETAZHI = r'''
import json, os, sys
a = sys.argv[1:]
W = a[a.index('--workdir') + 1]
phase = a[a.index('--phase') + 1] if '--phase' in a else 'all'
jid = [x for x in a if x.startswith('--job-id=')][0].split('=', 1)[1]
sid = 'try-' + ''.join(c for c in jid if c.isalnum() or c in '_-')[:16]
def put(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p + '.tmp', 'w', encoding='utf-8').write(text); os.replace(p + '.tmp', p)
def add(p, row):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'a', encoding='utf-8').write(json.dumps(row, ensure_ascii=False) + '\n')
def called(name):
    open(os.environ['FAKE_CALLS'], 'a').write(name + '\n')
run = os.path.join(W, 'etazhi', 'run')
open(os.path.join(W, 'argv-' + phase + '.json'), 'w').write(json.dumps(a))
put(os.path.join(W, 'stage'), 'labels')
l5 = os.path.join(run, 'vlm2', sid)
if not os.path.exists(os.path.join(l5, 'labels5.json')):        # как labels5_step: лежащий ответ не перезапрашивается
    called('labels5')
    put(os.path.join(l5, 'labels5.json'), '{"rooms": []}')
    put(os.path.join(l5, 'raw-T-labels5.txt'), 'ответ; Authorization: Bearer ' + os.environ['FAKE_SECRET'] + ' data:image/png;base64,' + 'A' * 80)
    add(os.path.join(l5, 'calls.jsonl'), {'id': sid, 'sec': 1.5, 'usd': 0.004, 'json_ok': True})
l6 = os.path.join(run, 'vlm6', sid)
if not os.path.exists(os.path.join(l6, 'labels6-try.json')):    # как _komnaty_labels6
    called('labels6')
    put(os.path.join(l6, 'labels6-try.json'), '{"rooms": []}')
    add(os.path.join(l6, 'trace-try.jsonl'), {'stepName': 'try_labels6', 'kind': 'vision', 'provider': 'vercel-gateway', 'model': 'google/gemini-3.8-flash',
        'params': {'headers': {'Authorization': 'Bearer zzzzzzzzzzzz'}, 'max_tokens': 900, 'api_key': os.environ['FAKE_SECRET']}, 'status': 'ok',
        'latencyMs': 900, 'costUsd': 0.003, 'startedAt': '2026-11-29T10:00:01.000Z', 'finishedAt': '2026-11-29T10:00:02.000Z'})
put(os.path.join(W, 'spent'), '0.007')
put(os.path.join(W, 'komnaty.json'), json.dumps({'stroki': []}))
if phase == 'komnaty':
    put(os.path.join(W, 'komnaty-ekran.json'), os.environ['FAKE_EKRAN'])
    sys.exit(0)
if phase == 'build':
    pr = os.path.join(W, 'komnaty-pravki.json')
    put(os.path.join(W, 'pravki-seen.json'), open(pr, encoding='utf-8').read() if os.path.exists(pr) else 'НЕТ')
called('agent')
opus = os.path.join(run, sid, 'opus')
put(os.path.join(opus, 'answer.txt'), 'ответ агента')
put(os.path.join(opus, 'plan-clean.json'), json.dumps({'units': 'm', 'levels': [{'id': 'L1', 'rooms': []}]}))
add(os.path.join(run, 'vetka-a', 'calls.jsonl'), {'id': sid, 'model': 'claude-opus-5-5', 'called': True, 'ok': True, 'sec': 60, 'version': 'v1'})
add(os.path.join(run, 'vetka-a', 'calls.jsonl'), {'id': sid, 'called': False, 'error': 'нет добавки'})
put(os.path.join(W, 'stage'), 'export')
put(os.path.join(W, 'result.json'), json.dumps({'version': 1, 'units': 'cm', 'fake': True, 'panels': [{'id': 'p0', 'rooms': []}],
    'etazhi': {'verdict': 'ready', 'verdictText': 'Готово'}}))
'''


def s1_handler(prod):
    """Ручки С1 поверх поддельного прода: таблица (задание ждёт «Далее»), запись шагов, план для 3D."""
    base = TW.make_handler(prod)

    class H(base):
        def do_POST(self):
            p = self.path
            if p not in ('/api/trial/worker/komnaty', '/api/trial/worker/trace') and not (p.startswith('/api/trial/worker/') and p.endswith('/plan')):
                return super().do_POST()
            n = int(self.headers.get('Content-Length') or 0)
            b = json.loads(self.rfile.read(n) or b'{}')
            with prod.lock:
                prod.reqs.append((p, b, dict(self.headers)))
            if self.headers.get('Authorization') != f'Bearer {TOKEN}':
                return self.send(401, {'ok': False})
            if p.endswith('/plan'):
                return self.send(200, {'ok': True})
            if not self.fenced(b):
                return self.send(409, {'error': 'lease_lost'})
            if p == '/api/trial/worker/komnaty':
                prod.waiting = b['doc']
                prod.lease = None                         # аренда снята — задание ждёт «Далее», воркеру его не отдают
                return self.send(200, {'ok': True})
            prod.trace_seq = getattr(prod, 'trace_seq', 0) + 1
            return self.send(200, {'ok': True, 'seq': prod.trace_seq, 'repeated': False})
    return H


@pytest.fixture
def prod():
    p = TW.Prod()
    srv = ThreadingHTTPServer(('127.0.0.1', 0), s1_handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    p.url = f'http://127.0.0.1:{srv.server_address[1]}'
    yield p
    srv.shutdown()


@pytest.fixture
def mk(prod, tmp_path, monkeypatch):
    """Как `test_worker.mk` (поддельные стадии, свой meminfo, фото тура выключены) + поддельный процесс Этажей."""
    monkeypatch.setenv('TRIAL_TOUR_WARM', '0')
    monkeypatch.setenv('FAKE_MODE', 'ok')
    mem = tmp_path / 'meminfo'
    mem.write_text('MemTotal:       16000000 kB\nMemAvailable:    8000000 kB\n')
    progs = {}
    for name, src in (('pipeline', TW.FAKE_CHILD), ('bundle', TW.FAKE_BUNDLE), ('living', TW.FAKE_LIVING), ('bedrooms', TW.FAKE_BEDROOMS)):
        p = tmp_path / f'fake_{name}.py'
        p.write_text(src)
        progs[name] = [sys.executable, str(p)]

    def mk_(**over):
        kw = dict(url=prod.url, token=TOKEN, worker_id='dev-test', base=tmp_path / 'trial', poll_s=0.05, heartbeat_s=0.1, stage_poll_s=0.05,
                  meminfo=str(mem), retry_s=0.01, kill_grace_s=2, pipeline=progs['pipeline'], scenes_root=tmp_path / 'scenes',
                  stage_cmds={k: v for k, v in progs.items() if k != 'pipeline'})
        kw.update(over)
        return wk.Worker(wk.Cfg(**kw), waiting=lambda: 0)
    fake = tmp_path / 'fake_etazhi.py'
    fake.write_text(FAKE_ETAZHI)
    calls = tmp_path / 'calls.txt'
    calls.write_text('')
    monkeypatch.setenv('FAKE_CALLS', str(calls))
    monkeypatch.setenv('FAKE_EKRAN', json.dumps(EKRAN, ensure_ascii=False))
    monkeypatch.setenv('FAKE_SECRET', SECRET)
    monkeypatch.setenv('TRIAL_FAKTURA_DIR', str(tmp_path / 'faktura'))
    monkeypatch.setattr(te, 'queue_busy', lambda *a, **k: None)          # счётчик лимита подписки в проверках не читается

    def make(reader='etazhi', **over):
        w = mk_(reader=reader, furnish=False, **over)
        if reader == 'etazhi':
            w.job_prefix = lambda: [sys.executable, str(fake)]
        return w
    make.calls = lambda: [x for x in calls.read_text().split('\n') if x]
    return make


def _paths(prod):
    return [p for p, _, _ in prod.reqs]


def test_e2e_upload_table_next_result(prod, mk, tmp_path):
    """Загрузка → Э2 (таблица, ждём) → «Далее» с правкой → план с правками в той же папке → шаги в базу ДО результата → результат."""
    prod.add_job(komnaty={'state': None, 'pravki': []})
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(JID, 'komnaty')] and mk.calls() == ['labels5', 'labels6']      # агент до «Далее» не зван
    k = prod.by('/api/trial/worker/komnaty')
    assert len(k) == 1 and k[0]['doc'] == EKRAN and k[0]['spentUsd'] == pytest.approx(0.007)
    assert prod.by('/api/trial/worker/result') == [] and prod.by('/api/trial/worker/trace') == [] and prod.by('/api/trial/worker/fail') == []
    first = next((w.cfg.base / JID).glob('a*'))
    argv = json.loads((first / 'argv-komnaty.json').read_text())
    assert argv[argv.index('--phase') + 1] == 'komnaty'

    pravki = [{'stroka': 0, 'pole': 'shirina', 'bylo': None, 'stalo': 3.1, 'vremya': '2026-11-29T10:05:00.000Z'}]
    prod.add_job(attempt=1, leaseToken='M' * 32, komnaty={'state': 'go', 'pravki': pravki})     # «Далее»: попытка возвращена, новая аренда
    w.loop(max_iter=2)
    assert w.done[-1] == (JID, 'done')
    assert [d.name for d in (w.cfg.base / JID).glob('a*')] == [first.name]         # та же папка: ответы читателей не перезапрашиваются
    assert mk.calls() == ['labels5', 'labels6', 'agent']
    assert json.loads((first / 'pravki-seen.json').read_text()) == pravki
    order = _paths(prod)
    assert order.index('/api/trial/worker/trace') < order.index('/api/trial/worker/result')   # под той же арендой, до результата
    tr = prod.by('/api/trial/worker/trace')
    assert len(tr) == 1 and tr[0]['leaseToken'] == 'M' * 32 and tr[0]['status'] == 'ok'
    steps = tr[0]['steps']
    assert len(steps) == len(mk.calls()) == 3                                       # шагов в записи = вызовов
    assert sorted(s['stepName'] for s in steps) == ['try_agent', 'try_labels5', 'try_labels6']
    assert all(s['kind'] in ('vision', 'image', 'text') and s['provider'] and s['model'] for s in steps)
    meta = tr[0]['meta']
    assert meta['phase'] == 'build' and meta['pravki'] == pravki and meta['verdict'] == 'ready' and meta['otkazy'][0]['error'] == 'нет добавки'
    fk = Path(meta['faktura'])
    assert fk == tmp_path / 'faktura' / JID and {'result.json', 'plan-clean.json', 'komnaty-ekran.json', 'komnaty-pravki.json', 'trace-try.jsonl',
                                                  'labels5.json', 'faktura.json'} <= {p.name for p in fk.iterdir()}
    plan = prod.by(f'/api/trial/worker/{JID}/plan')
    assert plan == [{'id': JID, 'plan': {'units': 'm', 'levels': [{'id': 'L1', 'rooms': []}]}}]


def test_trace_has_no_keys_or_headers(prod, mk):
    prod.add_job()                                                                  # старый сервер: без `komnaty` — одним ходом
    mk().loop(max_iter=2)
    raw = json.dumps(prod.by('/api/trial/worker/trace'), ensure_ascii=False)
    assert raw.count('stepName') == 3
    assert SECRET not in raw and 'zzzzzzzzzzzz' not in raw and 'A' * 80 not in raw and '"headers"' not in raw and '"api_key"' not in raw
    assert 'base64,<вырезано>' in raw and '<вырезано>' in raw.split('ответ;')[1][:80]


def test_without_next_agent_is_never_called(prod, mk):
    prod.add_job(komnaty={'state': None, 'pravki': []})
    w = mk()
    w.loop(max_iter=6)                                                              # опросы идут, «Далее» нет — задание ждёт
    assert 'agent' not in mk.calls() and prod.by('/api/trial/worker/result') == [] and prod.by(f'/api/trial/worker/{JID}/plan') == []
    assert len(prod.by('/api/trial/worker/komnaty')) == 1 and w.done == [(JID, 'komnaty')]


def test_old_server_without_komnaty_runs_whole_path(prod, mk):
    prod.add_job()
    w = mk()
    w.loop(max_iter=2)
    wd = next((w.cfg.base / JID).glob('a*'))
    assert '--phase' not in json.loads((wd / 'argv-all.json').read_text()) and w.done == [(JID, 'done')]
    assert mk.calls() == ['labels5', 'labels6', 'agent'] and prod.by('/api/trial/worker/komnaty') == []


def test_rollback_trial_reader_legacy(prod, mk, monkeypatch):
    """Откат одной настройкой: TRIAL_READER=legacy — прежний `pipeline.py`, `komnaty` из claim не трогается, шаги /try не пишутся."""
    assert wk.Cfg.from_env({'TRIAL_READER': 'legacy'}).reader == 'legacy' and wk.Cfg.from_env({}).reader == 'legacy'
    assert wk.Cfg.from_env({'TRIAL_READER': 'etazhi'}).reader == 'etazhi'
    prod.add_job(komnaty={'state': None, 'pravki': []})
    w = mk(reader='legacy')
    assert w.phase_of({'id': JID, 'komnaty': {'state': None}}) == ('all', None)
    w.loop(max_iter=2)
    wd = next((w.cfg.base / JID).glob('a*'))
    assert '--phase' not in json.loads((wd / 'argv.json').read_text())
    assert w.done == [(JID, 'done')] and mk.calls() == []
    assert prod.by('/api/trial/worker/komnaty') == [] and prod.by('/api/trial/worker/trace') == []


def test_failed_job_trace_sent_before_fail(prod, mk, monkeypatch):
    prod.add_job()
    w = mk()
    monkeypatch.setattr(w, 'result', lambda lease, wd, res, mebel=None: w.fail(lease, wd, 'pipeline_error', False, 'проверка') or False)
    w.loop(max_iter=2)
    order = _paths(prod)
    assert order.index('/api/trial/worker/trace') < order.index('/api/trial/worker/fail')
    tr = prod.by('/api/trial/worker/trace')
    assert len(tr) == 1 and tr[0]['status'] == 'error' and tr[0]['error'].startswith('pipeline_error')


def test_waiting_capacity_writes_no_trace(tmp_path):
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=object())
    posts = []
    w._post = lambda path, body, tries=5, **kw: posts.append(path) or 200
    w.trace_for = ({'id': JID, 'attempt': 1, 'leaseToken': 'L' * 32}, tmp_path, 'all')
    w.fail({'id': JID, 'attempt': 1, 'leaseToken': 'L' * 32}, tmp_path, 'waiting_capacity', True, 'позже')
    assert posts == ['/api/trial/worker/fail'] and w.trace_for is not None        # «позже» — не конец задания


# ── план для «Посмотреть в 3D» (добавка директора: подмена _post) ──────────────────────────────────────────────

def test_send_plan_posts_plan_clean_with_fake_post(tmp_path):
    w = wk.Worker(wk.Cfg(base=tmp_path), api=object())
    got = []
    w._post = lambda path, body, tries=5, **kw: got.append((path, body, tries)) or 200
    wd = tmp_path / 'wd'
    assert w.send_plan(JID, wd) is False and got == []                             # файла нет — тихо пропустить
    p = w.plan_file(wd, JID)
    assert p == wd / 'etazhi' / 'run' / SID / 'opus' / 'plan-clean.json'
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({'units': 'm', 'levels': []}))
    assert w.send_plan(JID, wd) is True
    assert got == [(f'/api/trial/worker/{JID}/plan', {'id': JID, 'plan': {'units': 'm', 'levels': []}}, 3)]
    p.write_text('{"x": "' + 'a' * wk.PLAN_MAX + '"}')                              # больше 2 МБ — не шлём
    assert w.send_plan(JID, wd) is False and len(got) == 1
    p.write_text('не json')
    assert w.send_plan(JID, wd) is False and len(got) == 1


# ── фазы `try_etazhi.py job` в процессе (агент подменён) ───────────────────────────────────────────────────────

def test_phase_komnaty_writes_screen_and_never_calls_agent(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    calls = []
    ch = fake_chain(tmp_path, calls=calls)
    ch['labels6'] = lambda ctx: None
    a = job_args(tmp_path, sheet, phase='komnaty')
    assert te.run_job(a, ch) == 0
    wd = Path(a.workdir)
    assert calls == ['labels5'] and not (wd / 'result.json').exists() and not (wd / 'error.json').exists()
    doc = json.loads((wd / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert doc['v'] == KT.EKRAN_V and doc['cols'] == ['Комната', 'Длина', 'Ширина', 'Площадь'] and doc['total']['cell']['yellow'] is True
    assert [r['n'] for r in doc['rows']] == list(range(len(doc['rows']))) and doc['rows']
    nom = json.loads((wd / 'komnaty.json').read_text(encoding='utf-8'))['nomera']['nomera']      # T-nomera-komnat: номера — в таблице, из них строки Э2
    assert nom and {(n['stroka'], n['metka']) for n in nom} == {(r['n'], r['metka']) for r in doc['rows'] if 'metka' in r}
    pravki = [{'stroka': 0, 'pole': 'dlina', 'bylo': None, 'stalo': 4.0, 'vremya': '2026-11-29T10:00:00Z'}]
    (wd / 'komnaty-pravki.json').write_text(json.dumps(pravki))
    assert te.run_job(job_args(tmp_path, sheet, phase='build'), ch) == 0          # «Далее»: та же папка, агент зван один раз
    assert calls == ['labels5', 'labels5', 'agent'] and (wd / 'result.json').exists()
    tab = json.loads((wd / 'komnaty.json').read_text(encoding='utf-8'))
    assert tab['stroki'][0]['dlina']['znach'] == 4.0 and tab['stroki'][0]['dlina']['src'] == 'ruki'   # правка руками — в таблице


def test_phase_unknown_is_explicit_error(tmp_path, sheet):
    a = job_args(tmp_path, sheet, phase='вдруг')
    assert te.run_job(a, fake_chain(tmp_path)) == 3
    assert 'фаза' in json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))['detail']


def test_labels_answers_are_reused_not_recalled(tmp_path, sheet, monkeypatch):
    snap = te.resolve_snapshot(str(sys.modules['test_try_etazhi'].make_snapshot(tmp_path / 's')))
    ctx = te.Ctx(tmp_path / 'wd', snap, JID, sheet, '', lambda s: None, 5.0, sys.executable, slot=False, runs_base=tmp_path / 'runs')
    for d, name in ((ctx.run / 'vlm2' / ctx.sid, 'labels5.json'), (te.labels6_dir(ctx) / ctx.sid, 'labels6-try.json')):
        d.mkdir(parents=True)
        (d / name).write_text(json.dumps(L5), encoding='utf-8')
    monkeypatch.setattr(te.subprocess, 'run', lambda *a, **k: (_ for _ in ()).throw(AssertionError('второй платный вызов')))
    assert te.labels5_step(ctx) == L5 and te._komnaty_labels6(ctx) == L5


def test_ekran_empty_table_and_words_from_rules():
    R = KT.rules()
    e = KT.ekran(None)
    assert e['rows'] == [] and e['empty'] == R['ekran_pusto'] and e['total']['cell']['yellow'] is False
    assert set(R['zhyoltoe_teksty']) >= {'net_nigde', 'rashozhdenie', 'iz_teksta', 'obshchaya'}


# ── запись шагов: вырезка и размер ──────────────────────────────────────────────────────────────────────────────

def test_scrub_and_fit_body():
    t = try_trace.scrub(f'Authorization: Bearer abcdefghijkl {SECRET} AIza{"x" * 35} data:image/jpeg;base64,{"B" * 60}')
    assert SECRET not in t and 'abcdefghijkl' not in t and 'AIza' not in t and 'B' * 60 not in t
    assert try_trace._params({'headers': {'a': 1}, 'x_api_key': 'k', 'temperature': 0.2, 'max_tokens': 900, 'sub': {'token': 't', 'access_token': 'a', 'n': 1}}) == \
        {'temperature': 0.2, 'max_tokens': 900, 'sub': {'n': 1}}
    body = {'steps': [{'promptText': 'п' * 400_000, 'inputText': None, 'outputText': 'о' * 400_000}]}
    assert len(json.dumps(try_trace.fit_body(body, 200_000), ensure_ascii=False).encode('utf-8')) <= 200_000


def test_janitor_keeps_dir_waiting_for_next(tmp_path):
    import os
    import time
    w = wk.Worker(wk.Cfg(base=tmp_path, keep_hours=24), api=object())
    old = time.time() - 3 * 86400
    wait, done = tmp_path / ('W' * 22) / 'a1-100000', tmp_path / ('D' * 22) / 'a1-100000'
    for d in (wait, done):
        d.mkdir(parents=True)
    (wait / wk.KOMNATY_EKRAN).write_text('{}')
    (done / wk.KOMNATY_EKRAN).write_text('{}')
    (done / 'result.json').write_text('{}')
    for p in list(tmp_path.rglob('*')) + [tmp_path / ('W' * 22), tmp_path / ('D' * 22)]:
        os.utime(p, (old, old))
    gone = w.janitor(now=time.time())
    assert str(tmp_path / ('D' * 22)) in gone and (tmp_path / ('W' * 22)).exists()   # ждущее «Далее» — держим (до 30 дней)


# ——— T-try-ne-plan: машина рендера греется ПОСЛЕ ступени 0 + первого чтения, «не план» её не включает; код not_plan — вина файла

def _tour_spy(monkeypatch):
    spy = TW._TourSpy()
    monkeypatch.setitem(sys.modules, 'render_tour', spy)
    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    return spy


def test_ne_plan_kod_not_plan_vina_faila_ne_seriya_sboev():
    assert 'not_plan' in wk.USER_CODES and 'no_plan' in wk.USER_CODES


def test_tour_begin_ne_zovyotsya_na_puti_etazhi_v_faze_komnaty(prod, mk, monkeypatch):
    """Путь Этажей, фаза komnaty, это план (T-20261202-6 ч. 0, владелец TG 3209/3212): фото тура на этом пути нет — машину рендера не греем ни при «взял», ни после чтения листа;
    крючок конца (`finish`) остаётся. −контроль: legacy (тест ниже) — begin есть."""
    spy = _tour_spy(monkeypatch)
    prod.add_job(komnaty={'state': None, 'pravki': []})
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(JID, 'komnaty')]
    assert [c[0] for c in spy.calls] == ['finish'], spy.calls
    paths = _paths(prod)
    assert paths.index('/api/trial/worker/komnaty') >= 0 and prod.by('/api/trial/worker/fail') == []


def test_tour_begin_ne_pri_otkaze_ne_plan(prod, mk, monkeypatch):
    """Экран отказа («не план», поле refusal) — машина рендера не включается ни при «взял», ни после (с T-20261202-6 ч. 0 на пути Этажей её не греют и на плане — тест выше)."""
    monkeypatch.setenv('FAKE_EKRAN', json.dumps({**EKRAN, 'refusal': {'put': 'kod+chitatel'}}, ensure_ascii=False))
    spy = _tour_spy(monkeypatch)
    prod.add_job(komnaty={'state': None, 'pravki': []})
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(JID, 'komnaty')]
    assert [c[0] for c in spy.calls] == ['finish'], spy.calls                 # begin нет
    assert prod.by('/api/trial/worker/komnaty')[0]['doc']['refusal'] == {'put': 'kod+chitatel'}   # экран отказа ушёл на сайт как есть


@pytest.mark.parametrize('kvartira, fajl', [(2, '2'), (None, ''), (0, ''), (True, ''), ('2', '')])
def test_daleye_kladyot_vybor_kvartiry(prod, mk, kvartira, fajl):
    """«Далее» с квартирой, выбранной на Э2 (совет 106 § 3.4): воркер кладёт номер в `komnaty-kvartira.txt` рядом с правками — его берёт сборка
    таблицы (`try_etazhi.vybor_cheloveka`). −контроли: нет выбора / 0 / не целое — файл пустой (квартира по умолчанию), прежний выбор не остаётся."""
    prod.add_job(komnaty={'state': None, 'pravki': []})
    w = mk()
    w.loop(max_iter=2)
    first = next((w.cfg.base / JID).glob('a*'))
    (first / 'komnaty-kvartira.txt').write_text('3', encoding='utf-8')              # след прошлой сборки в той же папке
    go = {'state': 'go', 'pravki': [], **({'kvartira': kvartira} if kvartira is not None else {})}
    prod.add_job(attempt=1, leaseToken='M' * 32, komnaty=go)
    w.loop(max_iter=2)
    assert w.done[-1] == (JID, 'done')
    assert (first / 'komnaty-kvartira.txt').read_text(encoding='utf-8') == fajl
    import try_etazhi
    assert try_etazhi.vybor_cheloveka(first) == (2 if fajl else None)


def test_tour_begin_ne_zovyotsya_na_puti_etazhi_v_faze_build(prod, mk, monkeypatch):
    """«Далее» / «Всё равно попробовать» (фаза build) на пути Этажей: машину рендера не греем (фото тура нет); в конце — только finish."""
    spy = _tour_spy(monkeypatch)
    prod.add_job(komnaty={'state': None, 'pravki': []})
    w = mk()
    w.loop(max_iter=2)
    spy.calls.clear()
    prod.add_job(attempt=1, leaseToken='M' * 32, komnaty={'state': 'go', 'pravki': []})
    w.loop(max_iter=2)
    assert w.done[-1] == (JID, 'done')
    kinds = [c[0] for c in spy.calls]
    assert 'begin' not in kinds and kinds[-1] == 'finish', spy.calls              # версии стен (publish) и конец — как были, машина не включается


def test_tour_begin_ne_zovyotsya_na_puti_etazhi_v_faze_all(prod, mk, monkeypatch):
    """Фаза all (задание без экрана Э2 — `komnaty` нет в claim) на пути Этажей: begin нет."""
    spy = _tour_spy(monkeypatch)
    prod.add_job()
    w = mk()
    assert w.phase_of({'id': JID})[0] == 'all'
    w.loop(max_iter=2)
    assert w.done == [(JID, 'done')]
    assert 'begin' not in [c[0] for c in spy.calls], spy.calls


def test_tour_begin_ne_zovyotsya_na_puti_etazhi_v_pereborke(prod, mk, monkeypatch):
    """`tour_begin` сам молчит при reader == etazhi — и из любого другого места воркера (правка окон/дверей, «Подтвердить»): `render_tour.begin` не вызван."""
    spy = _tour_spy(monkeypatch)
    w = mk()
    w.tour_begin(JID)
    assert spy.calls == [], spy.calls


def test_tour_begin_na_puti_legacy_zovyotsya_kak_ranshe(prod, mk, monkeypatch):
    """+контроль: прежний путь (legacy) — «взял» греет машину один раз, как до правки (TRIAL_TOUR_WARM=1)."""
    spy = _tour_spy(monkeypatch)
    prod.add_job()
    w = mk(reader='legacy')
    w.loop(max_iter=2)
    assert w.done == [(JID, 'done')]
    assert [c[0] for c in spy.calls].count('begin') == 1 and spy.calls[-1][0] == 'finish', spy.calls
    spy.calls.clear()
    w.tour_begin(JID)
    assert [c[0] for c in spy.calls] == ['begin']
