"""Сторож групп Salad по аренде (рецепт Р11, советник otvet-309): кейсы советника + общий вход аренды у драйверов. Без сети, $0."""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/ops'))
sys.path.insert(0, str(ROOT / 'tools/scout/salad'))
import holder_registry as HR  # noqa: E402
import salad_storozh_grupp as SG  # noqa: E402

NOW = 1_800_000_000.0
IDLE = 20.0


def grp(name, status='running', running=1, creating=0, allocating=0):
    return {'name': name, 'current_state': {'status': status, 'instance_status_counts': {'running_count': running, 'creating_count': creating, 'allocating_count': allocating}}}


def lease(**kw):
    r = {'group': 'g', 'host': 'h', 'pid': 1, 'obnovleno': NOW - 60, 'zhit_do': NOW + 3600, 'zhdat_mashinu_do': NOW + 1800}
    r.update(kw)
    return r


def kind(item, rec):
    return SG.reshenie(item, rec, NOW, IDLE)[0]


def test_no_lease_kills():
    assert kind(grp('a'), None) == 'gasit'


def test_stale_lease_kills():
    assert kind(grp('a'), lease(obnovleno=NOW - 11 * 60)) == 'gasit'                     # протухла: 10 мин без пульса
    assert kind(grp('a'), lease(obnovleno=NOW - 9 * 60)) == 'ok'
    assert kind(grp('a'), lease(obnovleno=None, heartbeat_at=NOW - 60)) == 'ok'          # драйвер до печати 2: пульс heartbeat_at тот же


def test_zhit_do_kills():
    assert kind(grp('a'), lease(zhit_do=NOW - 1)) == 'gasit'


def test_idle_machine_kills():
    assert kind(grp('a'), lease(zadanie_at=NOW - 21 * 60)) == 'gasit'                    # простой > idle_min loop5 (20)
    assert kind(grp('a'), lease(zadanie_at=NOW - 19 * 60)) == 'ok'
    assert kind(grp('a'), lease()) == 'ok'                                               # заданий ещё не было (образ, прогрев) — по простою не судим
    assert SG.idle_min() == 20.0                                                         # число — из rules/loop5.json


def test_zero_machines_waits_until_deadline():
    zero = grp('a', status='deploying', running=0)
    assert kind(zero, lease(zhdat_mashinu_do=NOW + 60)) == 'zhdat'                       # машин 0 до срока — не трогаем
    assert kind(zero, lease(zhdat_mashinu_do=NOW - 60)) == 'gasit'
    assert kind(grp('a', status='stopped', running=0), None) == 'mimo'                   # остановленная без машин — не наша забота


def test_warm_node():
    assert kind(grp('a'), lease(warm_until=NOW + 600, obnovleno=NOW - 3600)) == 'ok'     # тёплая метка в силе: процесс мог уйти
    assert kind(grp('a'), lease(warm_until=NOW - 1)) == 'gasit'                          # --sweep-warm тем же ходом


def test_new_digest_waits_3h(tmp_path):
    d = str(tmp_path)
    f = HR.lease_fields(None, NOW, 'kit_driver', 'reg/x@sha256:new', None, d)
    assert f['zhdat_mashinu_do'] == NOW + 3 * 3600 and f['digest'] == 'sha256:new'
    HR.mark_seen({'sha256:new'}, d)
    assert HR.lease_fields(None, NOW, 'kit_driver', 'reg/x@sha256:new', None, d)['zhdat_mashinu_do'] == NOW + 30 * 60
    listing = {'items': [grp('a', running=1), grp('b', running=0, status='deploying')]}
    assert SG.seen_now(listing, {'a': {'digest': 'sha256:A'}, 'b': {'digest': 'sha256:B'}}) == {'sha256:A'}   # «запускался» — только с работающей машиной


def test_lease_written_kept_and_refreshed(tmp_path):
    d = str(tmp_path)
    assert HR.write('trial-x', 'kit_driver', now=NOW, d=d, digest='r@sha256:q', zhit_s=7200)
    r = HR.read('trial-x', d)
    assert r['drajver'] == 'kit_driver' and r['zhit_do'] == NOW + 7200 and r['run_id'] and r['obnovleno'] == NOW and r['pid'] == os.getpid()
    assert HR.write('trial-x', now=NOW + 100, d=d)                                       # повторная запись тем же процессом — аренда та же
    r2 = HR.read('trial-x', d)
    assert r2['zhit_do'] == NOW + 7200 and r2['digest'] == 'sha256:q' and r2['task'] == 'kit_driver'
    assert HR.refresh('trial-x', now=NOW + 160, d=d) and HR.read('trial-x', d)['obnovleno'] == NOW + 160
    assert HR.zadanie('trial-x', now=NOW + 170, d=d) == 1 and HR.read('trial-x', d)['zadanie_at'] == NOW + 170
    assert not HR.refresh('trial-x', d=d, pid=os.getpid() + 1)                           # чужой процесс аренду не продлевает
    assert '_zapuskalis' not in ''.join(HR.read_all(d))


def test_gasit_checks_stopped_and_reports():
    rows = SG.obhod({'items': [grp('dead'), grp('live'), grp('stuck')]}, {'live': lease()}, NOW, IDLE)
    states = {'dead': grp('dead', status='stopped', running=0), 'stuck': grp('stuck', status='stopping', running=1)}
    stopped, cleared = [], []
    lines, rc = SG.gasit_vse(rows, stopped.append, lambda n: states[n], sleep=lambda s: None, clear_fn=cleared.append)
    assert stopped == ['dead', 'stuck'] and cleared == ['dead']                          # живую аренду не трогаем; не дошедшую до stopped — не стираем
    assert rc == 5 and any('погасил dead' in x for x in lines) and any('НЕ погасил stuck' in x for x in lines)


def test_api_retry_writes_lease_for_every_driver(tmp_path, monkeypatch):
    """Общий вход создания группы пишет аренду — драйверам своих правок не нужно (trellis_trial, sg_salad, render_machine, bench_run зовут KD.api_retry)."""
    import kit_driver as KD
    calls = []
    monkeypatch.setattr(KD, '_api_retry', lambda MG, path, method, body, name, *a, **k: (201 if path == '' else 202, {}, 0))
    monkeypatch.setattr(KD, 'holder_do', lambda fn, *a, **k: calls.append((fn, a, k)))
    KD.api_retry(object(), '', 'POST', {'container': {'image': 'r@sha256:z'}}, 'trial-y')
    KD.api_retry(object(), '/trial-y/start', 'POST', None, 'trial-y')
    clore = type('M', (), {'svoy_predel': True})()
    KD.api_retry(clore, '', 'POST', {}, 'clore-1')
    assert calls == [('write', ('trial-y',), {'digest': 'r@sha256:z'}), ('write', ('trial-y',), {'zhdat_snova': True})]
    for f in ('trellis/trellis_trial.py', '../stablegen/sg_salad.py', '../render_gpu/render_machine.py', '../render_gpu/bench_run.py'):
        text = (ROOT / 'tools/scout/salad' / f).read_text(encoding='utf-8')
        assert "api_retry(" in text and "'POST', body" in text, f                       # создают группу только через общий вход


def test_gateway_marks_jobs_not_health(monkeypatch):
    import kit_driver as KD
    calls = []
    monkeypatch.setattr(KD, 'holder_do', lambda fn, *a, **k: calls.append(fn))
    KD._last_zadanie[0] = 0.0
    assert not KD.mark_zadanie('/health', now=NOW)
    assert KD.mark_zadanie('/generate', now=NOW) and not KD.mark_zadanie('/job/1', now=NOW + 5)   # не чаще раза в 30 с
    assert KD.mark_zadanie('/job/1', now=NOW + 31) and calls == ['zadanie', 'zadanie']


def test_cli_dry_from_file(tmp_path, capsys):
    p = tmp_path / 'l.json'
    p.write_text(json.dumps({'items': [grp('nolease')]}), encoding='utf-8')
    assert SG.main(['--groups-file', str(p), '--registry', str(tmp_path)]) == 0
    assert '❗ nolease' in capsys.readouterr().out
