#!/usr/bin/env python3
"""Тесты P0-2 «Salad без потерь» (T-20261211-konveyer): подставной API, без сети и денег. Запуск: python3 tools/scout/tests/test_kit_driver_povtor.py (или pytest).
Главный: обрыв сети на 2-м опросе + перезапуск драйвера → 10 из 10, ни одного повторного POST (оплаты), все группы погашены.
Также: опрос с повтором, журнал на диске (sha входа, запрос без картинки), таймаут 2,5×, пачка ≥ 4, «жив/готов»."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'salad'))
sys.path.insert(0, os.path.join(HERE, '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_kit_driver_povtor')
import kit_driver as KD  # noqa: E402

KD.holder_do = lambda *a, **k: None               # реальные реестры держателей и предел машин в тесте не трогаем
KD.ceiling_release = lambda *a, **k: None
RULES = {'tries': 6, 'pauses_s': [5, 10], 'codes': [-1, 502, 503, 504, 599]}
POST_RULES = {'base_s': 90, 'per_mb_s': 30, 'max_s': 300, 'retry_http': [502, 503, 504]}
QUIET = lambda *a, **k: None  # noqa: E731


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Worker:
    """Машина Salad: помнит задания и ЧИСЛО ОПЛАТ (каждый новый job_id = одна оплата; повтор того же — 409, не оплата)."""

    def __init__(self, done_after_polls=2, never_done=()):
        self.jobs, self.charges, self.done_after, self.never_done = {}, 0, done_after_polls, set(never_done)
        self.polls = 0                           # все GET /job за всё время (общая нумерация опросов)
        self.post_log = []


class Gateway:
    def __init__(self, worker: Worker, drop=(), crash_at=None):
        self.w, self.drop, self.crash_at = worker, set(drop), crash_at

    def call(self, method, path, body=None, timeout=60, raw=False):
        w = self.w
        if method == 'POST' and path == '/generate':
            jid = body['job_id']
            w.post_log.append(jid)
            if jid in w.jobs:
                return 409, {}
            w.jobs[jid] = {'polls': 0}
            w.charges += 1
            return 202, {}
        if method == 'GET' and path.startswith('/job/'):
            w.polls += 1
            if self.crash_at is not None and w.polls == self.crash_at:
                raise RuntimeError('драйвер убит')
            if w.polls in self.drop:
                return -1, {}
            j = w.jobs.get(path[5:])
            if j is None:
                return 404, {}
            j['polls'] += 1
            if path[5:] in w.never_done:
                return 200, {'status': 'running'}
            return 200, {'status': 'done' if j['polls'] >= w.done_after else 'running', 'metrics': {'mode': 'шаблон'}}
        if method == 'GET' and path == '/health':
            return 200, {'ok': True}
        return 404, {}


def make_jobs(n=10, tag='t'):
    jobs = []
    for i in range(n):
        body = {'job_id': f'{tag}{i}', 'image_b64': 'A' * 5000 + str(i), 'seed': 3}
        jobs.append({'job_id': body['job_id'], 'path': '/generate', 'body': body, 'vhod_sha': KD.sha256_bytes(body['image_b64'].encode())})
    return jobs


class FakeBR:
    def __init__(self, fail=()):
        self.stopped, self.fail = [], set(fail)

    def stop_and_verify(self, name):
        if name in self.fail:
            return False
        self.stopped.append(name)
        return True


def run(worker, ledger, jobs, clock, gw=None, normal=100.0, counters=None, **kw):
    return KD.run_batch(gw or Gateway(worker), jobs, ledger, normal, say_fn=QUIET, sleep=clock.sleep, clock=clock, rules=RULES, post_rules=POST_RULES, counters=counters, **kw)


def test_obryv_na_2_om_oprose_perezapusk_10_iz_10():
    """Обрыв на 2-м опросе (3 подряд) → повтор опроса, не задания; драйвер убит на 14-м опросе → перезапуск с журналом с диска: 10 из 10, оплат ровно 10."""
    with tempfile.TemporaryDirectory() as d:
        led_p, clock, w = os.path.join(d, 'zadaniya.json'), Clock(), Worker()
        jobs, br = make_jobs(10), FakeBR()
        led = KD.JobLedger(led_p, clock)
        led.add_group('trellis-g1')
        crashed = False
        try:
            run(w, led, jobs, clock, gw=Gateway(w, drop={2, 3, 4}, crash_at=14))
        except RuntimeError:
            crashed = True
        assert crashed, 'драйвер должен был упасть посреди пачки'
        assert 0 < w.charges < 10, w.charges
        led2 = KD.JobLedger(led_p, clock)                                 # новый процесс: всё из файла
        cnt = {}
        out = run(w, led2, jobs, clock, counters=cnt)
        done = [k for k, v in out['results'].items() if v == 'done']
        assert len(done) == 10, out['results']
        assert w.charges == 10, f'оплат {w.charges}, ожидалось 10 (повторной оплаты быть не должно)'
        assert sorted(w.post_log) == sorted(set(w.post_log)), 'один и тот же job_id послан дважды'
        assert out['repaid'] == [] and out['skipped'] >= 1 and out['resumed'] >= 1, out
        res = KD.stop_ledger_groups(br, led2, say_fn=QUIET)
        assert res == {'trellis-g1': True} and br.stopped == ['trellis-g1'] and KD.JobLedger(led_p, clock).live_groups() == []


def test_obryv_opros_povtor_bez_dubliruyushchego_post():
    with tempfile.TemporaryDirectory() as d:
        clock, w = Clock(), Worker()
        led, cnt = KD.JobLedger(os.path.join(d, 'z.json'), clock), {}
        out = run(w, led, make_jobs(10), clock, gw=Gateway(w, drop={2, 3, 4}), counters=cnt)
        assert list(out['results'].values()) == ['done'] * 10, out
        assert w.charges == 10 and len(w.post_log) == 10, (w.charges, len(w.post_log))
        assert cnt['retries_poll'] == 3 and out['retries_poll'] == 3, cnt
        assert out['repaid'] == []


def test_dolgii_obryv_lost_i_perezapusk_oprashivaet():
    """Сеть не вернулась за все повторы → 'lost', задание НЕ перепосылается; после перезапуска — опрос, а не POST."""
    with tempfile.TemporaryDirectory() as d:
        led_p, clock, w = os.path.join(d, 'z.json'), Clock(), Worker()
        jobs = make_jobs(4)
        out = run(w, KD.JobLedger(led_p, clock), jobs, clock, gw=Gateway(w, drop=set(range(2, 12))))
        lost = [k for k, v in out['results'].items() if v == 'lost']
        assert lost == ['t0'] and out['results']['t1'] == 'done', out['results']          # опросы 2–11 в обрыве: первое задание «потеряно», остальные идут
        assert w.charges == 4, w.charges
        out2 = run(w, KD.JobLedger(led_p, clock), jobs, clock)
        assert list(out2['results'].values()) == ['done'] * 4, out2
        assert w.charges == 4 and out2['repaid'] == [] and out2['skipped'] == 3 and out2['resumed'] == 1, (w.charges, out2)


def test_worker_ne_znaet_zadanie_odin_repost():
    with tempfile.TemporaryDirectory() as d:
        led_p, clock, w = os.path.join(d, 'z.json'), Clock(), Worker()
        jobs = make_jobs(4)
        led = KD.JobLedger(led_p, clock)
        led.start(jobs[0]['job_id'], jobs[0]['vhod_sha'], jobs[0]['body'])        # в журнале «отправлено», а у новой машины задания нет
        out = run(w, KD.JobLedger(led_p, clock), jobs, clock)
        assert list(out['results'].values()) == ['done'] * 4 and w.charges == 4, (out, w.charges)
        assert out['repaid'] == [jobs[0]['job_id']], 'повтор после 404 должен быть виден в отчёте'


def test_taimaut_2_5_raza():
    with tempfile.TemporaryDirectory() as d:
        clock, w = Clock(), Worker(never_done={'t0'})
        led = KD.JobLedger(os.path.join(d, 'z.json'), clock)
        jobs = make_jobs(4)
        t0 = clock()
        out = run(w, led, jobs, clock, normal=100.0, poll_every_s=10.0)
        assert out['results']['t0'] == 'timeout' and out['results']['t1'] == 'done', out['results']
        assert KD.job_timeout_s(100) == 250.0
        assert 250 < clock() - t0 < 300, clock() - t0
        assert 'нет done/failed за 250' in led.job('t0')['error']


def test_zhurnal_na_diske_sha_vhoda_i_zapros_bez_kartinki():
    with tempfile.TemporaryDirectory() as d:
        p, clock, w = os.path.join(d, 'z.json'), Clock(), Worker()
        jobs = make_jobs(4)
        run(w, KD.JobLedger(p, clock), jobs, clock)
        j = json.load(open(p, encoding='utf-8'))['jobs']['t1']
        assert j['vhod_sha'] == jobs[1]['vhod_sha'] and len(j['zapros_sha']) == 64 and j['status'] == 'done' and j['posts'] == 1
        assert 'AAAA' not in json.dumps(j) and j['zapros']['seed'] == 3 and j['krupnye']['image_b64']['chars'] == 5001
        assert j['zapros_sha'] == KD.sha256_json(jobs[1]['body'])
        assert not [f for f in os.listdir(d) if '.tmp' in f], 'временный файл журнала остался'


def test_smena_vhoda_eto_novoe_zadanie_i_skip_togo_zhe():
    with tempfile.TemporaryDirectory() as d:
        led = KD.JobLedger(os.path.join(d, 'z.json'))
        b = {'job_id': 'a', 'image_b64': 'x' * 10}
        assert led.plan('a', 'S1') == 'post'
        led.start('a', 'S1', b)
        assert led.plan('a', 'S1') == 'poll' and led.plan('a', 'S2') == 'post'
        led.update('a', status='done')
        assert led.plan('a', 'S1') == 'skip' and led.plan('a', 'S2') == 'post'
        led.start('a', 'S2', b)
        assert led.job('a')['posts'] == 1, 'новый вход — счёт оплат с нуля'


def test_pachka_ne_menshe_4_na_kholodnuyu():
    assert KD.batch_refusal(3) and '< 4' in KD.batch_refusal(3)
    assert KD.batch_refusal(4) is None and KD.batch_refusal(3, warm=True) is None and KD.batch_refusal(0, warm=True)
    with tempfile.TemporaryDirectory() as d:
        clock, w = Clock(), Worker()
        try:
            run(w, KD.JobLedger(os.path.join(d, 'z.json'), clock), make_jobs(3), clock, warm=False)
        except ValueError as e:
            assert 'пачка 3' in str(e)
        else:
            raise AssertionError('пачка 3 на холодную машину должна быть отказом')
        assert w.charges == 0


def test_gashenie_grupp_i_node_state():
    with tempfile.TemporaryDirectory() as d:
        led = KD.JobLedger(os.path.join(d, 'z.json'))
        for n in ('a', 'b', 'c'):
            led.add_group(n)
        br = FakeBR(fail={'b'})
        res = KD.stop_ledger_groups(br, led, say_fn=QUIET)
        assert res == {'a': True, 'b': False, 'c': True} and led.live_groups() == ['b'], (res, led.live_groups())
        w = Worker()
        assert KD.node_state(Gateway(w)) == 'жив'
        assert KD.node_state(Gateway(w), ready_probe=lambda: True) == 'готов'
        assert KD.node_state(Gateway(w), ready_probe=lambda: False) == 'жив'

        class Dead:
            def call(self, *a, **k):
                return -1, {}

        class Broken:
            def call(self, *a, **k):
                return 200, {'broken': 'CUDA'}
        assert KD.node_state(Dead()) == 'нет ответа' and KD.node_state(Broken()) == 'сломан'


def main() -> int:
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('ok', name)
    print(f'{n} passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
