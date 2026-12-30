"""Z183-zamer: замер «стадия → секунды» по заданиям /try — запись (`zapisat`, Heartbeat.zamer_stage, Conveyor._zamer) и сводка (`tools/floorplan/zamer_stadij.py`).
Всё на синтетике в tmp_path: ни сети, ни сервера, ни платных вызовов."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import zamer_stadij as z  # noqa: E402
import worker as wk  # noqa: E402
import conveyor as cv  # noqa: E402


def _lines(p):
    return [json.loads(x) for x in (Path(p) / z.FILE).read_text(encoding='utf-8').splitlines()]


def test_zapisat_appends_one_line_per_call_with_seconds(tmp_path):
    z.zapisat(tmp_path, 'stage:raster', 100.0, 112.5)
    z.zapisat(tmp_path, 'konveyer:living', 120.0, 150.04, rc=0, prichina=None)
    a, b = _lines(tmp_path)
    assert a == {'stadiya': 'stage:raster', 'nachalo': 100.0, 'konec': 112.5, 'sek': 12.5}
    assert b['sek'] == 30.0 and b['rc'] == 0 and 'prichina' not in b          # None не пишем


def test_zapisat_never_raises(tmp_path):
    z.zapisat(tmp_path / 'net-takoj-papki', 'x', 1.0, 2.0)                    # нет папки
    z.zapisat(tmp_path, 'x', 'не число', 2.0)                                 # мусор вместо времени
    z.zapisat(None, 'x', 1.0, 2.0)
    assert not (tmp_path / z.FILE).exists()


def test_zapisat_negative_interval_gives_zero(tmp_path):
    z.zapisat(tmp_path, 'stage:walls', 50.0, 40.0)
    assert _lines(tmp_path)[0]['sek'] == 0.0


def test_heartbeat_zamer_stage_writes_on_change_and_closes(tmp_path):
    hb = wk.Heartbeat(SimpleNamespace(), {'id': 'J1', 'attempt': 1, 'leaseToken': 't'}, tmp_path)
    hb.zamer_stage('raster', now=10.0)
    hb.zamer_stage('raster', now=11.0)                                        # та же стадия — строки нет
    hb.zamer_stage('labels', now=25.0)
    hb.zamer_stage('walls', now=100.0)
    hb.zamer_stage(None, now=130.0)                                           # конец задания
    got = [(r['stadiya'], r['sek']) for r in _lines(tmp_path)]
    assert got == [('stage:raster', 15.0), ('stage:labels', 75.0), ('stage:walls', 30.0)]


def test_heartbeat_run_records_stages_and_closes_last_one_on_stop(tmp_path):
    """Живой цикл `run`: стадия из файла `stage` → строка при её смене, последняя закрывается при остановке (иначе пропала бы самая длинная — export/done)."""
    import threading
    import time

    class Api:
        def call(self, *a, **k):
            return 200, {'ok': True}
    c = wk.Cfg(**{'heartbeat_s': 5.0, 'heartbeat_retry_s': 0.05, 'heartbeat_http_s': 1.0, 'stage_poll_s': 0.01})
    w = SimpleNamespace(api=Api(), cfg=c, spent=lambda wd: 0.0)
    (tmp_path / 'stage').write_text('raster')
    hb = wk.Heartbeat(w, {'id': 'J1', 'attempt': 1, 'leaseToken': 't'}, tmp_path)
    hb.start()
    time.sleep(0.15)
    (tmp_path / 'stage').write_text('labels')
    time.sleep(0.15)
    hb.stop_ev.set()
    hb.join(3)
    assert not isinstance(hb, threading.Thread) or not hb.is_alive()
    got = [r['stadiya'] for r in _lines(tmp_path)]
    assert got == ['stage:raster', 'stage:labels']


def test_heartbeat_rebuild_without_stage_writes_nothing(tmp_path):
    hb = wk.Heartbeat(SimpleNamespace(), {'id': 'J1', 'attempt': 1, 'leaseToken': 't'}, tmp_path, with_stage=False)
    hb.zamer_stage('raster', now=1.0)
    hb.zamer_stage(None, now=5.0)
    assert not (tmp_path / z.FILE).exists()


def test_conveyor_stage_records_process_time_and_does_not_change_result(tmp_path):
    class W:
        def run_child(self, cmd, log, timeout, hb, env=None):
            return 3, 'timeout'
    c = cv.Conveyor.__new__(cv.Conveyor)
    c.w, c.wd, c.hb, c.stopped = W(), tmp_path, None, None
    c._env = lambda: {}
    assert c._stage('living', ['x'], 60.0) == (3, 'timeout')                  # результат тот же, что отдал run_child
    r = _lines(tmp_path)[0]
    assert r['stadiya'] == 'konveyer:living' and r['rc'] == 3 and r['prichina'] == 'timeout'


def test_conveyor_stage_survives_broken_zamer(tmp_path, monkeypatch):
    class W:
        def run_child(self, *a, **k):
            return 0, None
    monkeypatch.setattr(z, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(OSError('диск')))
    c = cv.Conveyor.__new__(cv.Conveyor)
    c.w, c.wd, c.hb, c.stopped = W(), tmp_path, None, None
    c._env = lambda: {}
    assert c._stage('bedrooms', ['x'], 60.0) == (0, None)


def _zadanie(root, name='J1'):
    d = root / name
    a = d / 'a1-101500'
    a.mkdir(parents=True)
    for st, t0, t1 in (('raster', 1000.0, 1010.0), ('labels', 1010.0, 1210.0), ('walls', 1210.0, 1290.0), ('export', 1290.0, 1300.0)):
        z.zapisat(a, f'stage:{st}', t0, t1)
    z.zapisat(a, 'konveyer:living', 1300.0, 1400.0, rc=0)
    z.zapisat(a, 'konveyer:bundle-1-v1', 1400.0, 1500.0, rc=0)
    (a / 'pipeline.log').write_text(
        'шум\n[try_etazhi] время шагов: {"agent": 150.5, "podtyazhka": 20.0, "faza": "build", "vsego_processa": 190.0, "ok": true}\n', encoding='utf-8')
    return d


def test_svod_groups_and_shares(tmp_path):
    s = z.svod(str(_zadanie(tmp_path)))
    assert s['obshchee'] == 500.0                                             # от первого начала до последнего конца
    assert s['stroki'][('stage', 'labels')] == 200.0
    assert s['stroki'][('konveyer', 'bundle-1-v1')] == 100.0
    assert s['stroki'][('shagi', 'agent')] == 150.5
    assert ('shagi', 'faza') not in s['stroki'] and ('shagi', 'ok') not in s['stroki']      # не шаги: подпись фазы и булево
    t = z.tablica(s)
    assert 'labels' in t and '40 %' in t and 'bundle-1-v1' in t and '20 %' in t
    assert t.index('labels') < t.index('walls')                               # внутри группы — по убыванию секунд


def test_shagi_from_two_attempts_are_summed(tmp_path):
    d = _zadanie(tmp_path)
    b = d / 'a2-102000'
    b.mkdir()
    (b / 'pipeline.log').write_text('[try_etazhi] время шагов: {"agent": 10.0}\n', encoding='utf-8')
    assert z.svod(str(d))['stroki'][('shagi', 'agent')] == 160.5


def test_mediana_over_several_jobs(tmp_path):
    ps = []
    for i, k in enumerate((1, 2, 3)):
        d = tmp_path / f'J{i}' / 'a1-1'
        d.mkdir(parents=True)
        z.zapisat(d, 'stage:labels', 0.0, 100.0 * k)
        z.zapisat(d, 'stage:walls', 100.0 * k, 100.0 * k + 50.0)
        ps.append(str(tmp_path / f'J{i}'))
    sv = [z.svod(p) for p in ps]
    m = z.mediana(sv)
    assert 'Медиана по 3 заданиям' in m and 'всего 250.0 с' in m
    row = [x for x in m.splitlines() if x.strip().startswith('labels')][0]
    assert '200.0' in row and '| 3' in row.replace('  ', ' ') or row.rstrip().endswith('3')


def test_old_job_falls_back_to_worker_journal(tmp_path):
    d = tmp_path / 'J9'
    d.mkdir()
    zh = tmp_path / 'worker.log'
    zh.write_text('2026-12-30 08:05:00 conveyor J9: итог: complete=True, время {"living_s": 41.5, "bedrooms_s": 7.0, "fon_s": 60.0, "total_s": 300.0}\n'
                  '2026-12-30 08:09:00 conveyor J1: итог: complete=True, время {"living_s": 11.5, "total_s": 99.0}\n', encoding='utf-8')   # чужое задание — ПОСЛЕ своего
    s = z.svod(str(d), zhurnal=str(zh))
    assert s['stroki'][('zhurnal', 'living_s')] == 41.5 and s['stroki'][('zhurnal', 'total_s')] == 300.0     # своё задание, не чужое J1


def test_api_stages_start_to_start(tmp_path):
    d = tmp_path / 'J2'
    d.mkdir()
    api = tmp_path / 'otvet.json'
    api.write_text(json.dumps({'job': {'createdAt': '2026-12-30T08:00:00Z', 'finishedAt': '2026-12-30T08:07:00Z', 'stages': [
        {'stage': 'queued', 'at': '2026-12-30T08:00:00Z'}, {'stage': 'raster', 'at': '2026-12-30T08:00:30Z'},
        {'stage': 'labels', 'at': '2026-12-30T08:01:00Z'}, {'stage': 'done', 'at': '2026-12-30T08:07:00Z'}]}}), encoding='utf-8')
    s = z.svod(str(d), api=str(api))
    assert s['obshchee'] == 420.0
    assert s['stroki'][('server', 'queued')] == 30.0 and s['stroki'][('server', 'labels')] == 360.0 and ('server', 'done') not in s['stroki']


def test_empty_job_says_no_records(tmp_path):
    assert 'записей нет' in z.tablica(z.svod(str(tmp_path)))


def test_main_prints_table_and_median_and_json(tmp_path, capsys):
    a, b = str(_zadanie(tmp_path, 'J1')), str(_zadanie(tmp_path, 'J2'))
    assert z.main([a, b]) == 0
    out = capsys.readouterr().out
    assert 'Задание J1' in out and 'Задание J2' in out and 'Медиана по 2 заданиям' in out
    assert z.main([a, '--json']) == 0
    j = json.loads(capsys.readouterr().out)
    assert j[0]['obshchee'] == 500.0 and j[0]['stroki']['stage:labels'] == 200.0
    assert z.main([str(tmp_path / 'net')]) == 2
