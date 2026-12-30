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


def _raw(p):
    return [json.loads(x) for x in (Path(p) / z.FILE).read_text(encoding='utf-8').splitlines()]


def _lines(p):
    """Только ЗАКРЫТЫЕ строки (строки-«начала» с konec=null — отдельно, `_raw`)."""
    return [r for r in _raw(p) if r.get('konec') is not None]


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
    assert ('shagi', 'vsego_processa') not in s['stroki'] and 'vsego_processa' not in z.tablica(s)     # З1: итог процесса — не шаг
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
    assert s['stroki'][('zhurnal', 'living_s')] == 41.5                       # своё задание, не чужое J1
    assert ('zhurnal', 'total_s') not in s['stroki'] and s['obshchee'] == 300.0   # З1: total_s — итог (идёт в «всего»), не строка среди слагаемых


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


# ── Z183-zamer, цикл 1 (правки по просмотру a4) ─────────────────────────────────────────────────────────────────────────

def test_z1_vsego_processa_and_total_are_not_steps(tmp_path):
    d = tmp_path / 'J1' / 'a1-101500'
    d.mkdir(parents=True)
    (d / 'pipeline.log').write_text('[try_etazhi] время шагов: {"agent": 50.0, "vsego_processa": 190.0, "total_s": 5.0, "faza": "x"}\n', encoding='utf-8')
    assert z.chitat_shagi(str(tmp_path / 'J1')) == {'agent': 50.0}


def _popytka(root, name, intervals, jid='J1'):
    d = root / jid / name
    d.mkdir(parents=True, exist_ok=True)
    for st, a, b in intervals:
        z.zapisat(d, st, a, b)
    return d


def test_z2_total_is_sum_over_attempts_without_pauses(tmp_path):
    _popytka(tmp_path, 'a1-100000', [('stage:raster', 1000.0, 1100.0), ('stage:labels', 1100.0, 1300.0)])        # 300 с
    _popytka(tmp_path, 'a2-110000', [('stage:raster', 5000.0, 5100.0), ('stage:walls', 5100.0, 5200.0)])         # 200 с, пауза между попытками 3700 с
    s = z.svod(str(tmp_path / 'J1'))
    assert s['obshchee'] == 500.0 and s['pauza_popytok'] == 3700.0
    t = z.tablica(s)
    assert 'пауза между попытками 3700 с — не считается' in t


def test_z2_human_pause_between_phases_in_one_folder_is_not_counted(tmp_path):
    _popytka(tmp_path, 'a1-100000', [('stage:raster', 1000.0, 1100.0), ('stage:labels', 1100.0, 1300.0),            # фаза komnaty: 300 с
                                       ('stage:raster', 2500.0, 2550.0), ('stage:walls', 2550.0, 2600.0)])         # build через 1200 с «Далее»: 100 с
    s = z.svod(str(tmp_path / 'J1'))
    assert s['obshchee'] == 400.0 and s['pauza_faz'] == 1200.0
    assert 'пауза между фазами 1200 с — не считается' in z.tablica(s)
    assert '50 %' in z.tablica(s)                                                 # labels 200 с — половина от 400 с, а не 12 % от 1600


def test_z2_short_gap_below_threshold_is_work(tmp_path):
    _popytka(tmp_path, 'a1-100000', [('stage:raster', 1000.0, 1100.0), ('stage:walls', 1219.0, 1300.0)])
    s = z.svod(str(tmp_path / 'J1'))
    assert s['pauza_faz'] == 0.0 and s['obshchee'] == 300.0                       # разрыв 119 с < порога — ещё работа (чтение/ожидание внутри фазы)


def test_z2_share_uses_cleaned_total(tmp_path):
    _popytka(tmp_path, 'a1-100000', [('stage:labels', 1000.0, 1100.0), ('stage:labels', 9000.0, 9100.0)])
    s = z.svod(str(tmp_path / 'J1'))
    assert s['obshchee'] == 200.0 and '100 %' in z.tablica(s)


def test_z4_boundary_is_stage_file_mtime_not_time_of_noticing(tmp_path):
    hb = wk.Heartbeat(SimpleNamespace(), {'id': 'J1', 'attempt': 1, 'leaseToken': 't'}, tmp_path)
    assert abs(hb.zamer_moment() - __import__('time').time()) < 1.0               # первая стадия / нет файла — сейчас
    hb.zamer_stage('raster', now=100.0)
    assert abs(hb.zamer_moment() - __import__('time').time()) < 1.0               # файла stage нет — запасной путь time.time()
    (tmp_path / 'stage').write_text('labels')
    os.utime(tmp_path / 'stage', (150.0, 150.0))
    assert hb.zamer_moment() == 150.0                                             # mtime файла
    os.utime(tmp_path / 'stage', (50.0, 50.0))
    assert hb.zamer_moment() == 100.0                                             # след прошлой фазы старше начала стадии → не раньше начала
    os.utime(tmp_path / 'stage', (4102444800.0, 4102444800.0))
    assert hb.zamer_moment() <= __import__('time').time() + 0.01                  # будущее (часы) → не позже «сейчас»


def test_z4_slow_beat_does_not_shift_the_boundary(tmp_path):
    """beat() завис (сеть): цикл заметил смену стадии позже — граница всё равно по mtime файла, а не по моменту замечания."""
    import threading
    import time

    class Api:
        n = 0

        def call(self, *a, **k):
            Api.n += 1
            time.sleep(0.5)                                                       # зависший heartbeat
            return 200, {'ok': True}
    c = wk.Cfg(**{'heartbeat_s': 5.0, 'heartbeat_retry_s': 0.05, 'heartbeat_http_s': 1.0, 'stage_poll_s': 0.01})
    w = SimpleNamespace(api=Api(), cfg=c, spent=lambda wd: 0.0)
    (tmp_path / 'stage').write_text('raster')
    hb = wk.Heartbeat(w, {'id': 'J1', 'attempt': 1, 'leaseToken': 't'}, tmp_path)
    hb.start()
    time.sleep(0.2)                                                               # первый beat (0,5 с) ещё идёт
    (tmp_path / 'stage').write_text('labels')
    m = os.stat(tmp_path / 'stage').st_mtime
    time.sleep(0.6)
    hb.stop_ev.set()
    hb.join(3)
    r = {x['stadiya']: x for x in _lines(tmp_path)}
    assert abs(r['stage:raster']['konec'] - m) < 0.03, (r['stage:raster']['konec'], m)       # цикл заметил бы только через ~0,3 с
    assert r['stage:labels']['nachalo'] == r['stage:raster']['konec']


def test_z3_conveyor_stage_writes_line_even_if_run_child_raises(tmp_path):
    class W:
        def run_child(self, *a, **k):
            raise RuntimeError('взорвалось')
    c = cv.Conveyor.__new__(cv.Conveyor)
    c.w, c.wd, c.hb, c.stopped = W(), tmp_path, None, None
    c._env = lambda: {}
    try:
        c._stage('living', ['x'], 60.0)
        raise AssertionError('исключение должно дойти до вызывающего')
    except RuntimeError:
        pass
    r = _lines(tmp_path)[0]
    assert r['stadiya'] == 'konveyer:living' and r['prichina'] == 'isklyuchenie'


def _oblast_worker(tmp_path, run_child):
    class Api:
        def call(self, method, path, headers=None, read_max=None, stream_to=None, max_bytes=None, **k):
            if path.endswith('/oblast'):
                return 200, {'plan': {}}
            stream_to.write_text('{}', encoding='utf-8')
            return 200, {}
    oc = SimpleNamespace(najti_osnovu=lambda base, jid: tmp_path, podgotovit=lambda *a, **k: None, CHILD_CMD=['x'], ITOG='itog.json',
                         srok_dochernego_s=lambda p: 5.0, W=SimpleNamespace(pravila=lambda: None))
    w = wk.Worker.__new__(wk.Worker)
    w.api, w.cfg, w.run_child = Api(), SimpleNamespace(base=tmp_path, stage_cmds={}), run_child
    wd = tmp_path / 'o1-abcdef-101500'
    wd.mkdir()
    return w, oc, wd


def test_z3_ramka_writes_one_konveyer_line(tmp_path):
    w, oc, wd = _oblast_worker(tmp_path, lambda *a, **k: (0, None))
    w._oblast(oc, {'id': 'R1'}, wd, {}, 'J1', 1, {'oblasti': []}, None)
    r = _lines(wd)
    assert [x['stadiya'] for x in r] == ['konveyer:ramka'] and r[0]['rc'] == 0 and r[0]['sek'] >= 0


def test_z3_ramka_line_written_when_run_child_raises(tmp_path):
    def boom(*a, **k):
        raise RuntimeError('x')
    w, oc, wd = _oblast_worker(tmp_path, boom)
    try:
        w._oblast(oc, {'id': 'R1'}, wd, {}, 'J1', 1, {'oblasti': []}, None)
    except RuntimeError:
        pass
    assert [x['stadiya'] for x in _lines(wd)] == ['konveyer:ramka'] and _lines(wd)[0]['prichina'] == 'isklyuchenie'


def test_z5_start_line_written_at_once_and_open_stage_is_counted(tmp_path):
    (tmp_path / 'J1' / 'a1-100000').mkdir(parents=True)
    hb = wk.Heartbeat(SimpleNamespace(), {'id': 'J1', 'attempt': 1, 'leaseToken': 't'}, tmp_path / 'J1' / 'a1-100000')
    hb.zamer_stage('raster', now=1000.0)
    hb.zamer_stage('labels', now=1100.0)                                          # воркер убит здесь: закрывающей строки у labels нет
    raw = _raw(hb.wd)
    assert raw[-1]['stadiya'] == 'stage:labels' and raw[-1]['konec'] is None and raw[-1]['nachalo'] == 1100.0
    os.utime(hb.wd / z.FILE, (1400.0, 1400.0))                                    # последняя отметка папки
    s = z.svod(str(tmp_path / 'J1'))
    assert s['stroki'][('stage', 'raster')] == 100.0 and s['stroki'][('stage', 'labels')] == 300.0     # идёт/оборвана — до последней метки папки
    assert [n for n, _ in s['otkrytye']] == ['stage:labels']
    assert '⚠ не закрыта: stage:labels' in z.tablica(s)


def test_z5_conveyor_writes_start_line_before_the_process_runs(tmp_path):
    seen = {}

    class W:
        def run_child(self, *a, **k):
            seen['raw'] = _raw(tmp_path)                                          # воркер мог бы умереть здесь
            return 0, None
    c = cv.Conveyor.__new__(cv.Conveyor)
    c.w, c.wd, c.hb, c.stopped = W(), tmp_path, None, None
    c._env = lambda: {}
    c._stage('bundle-1-v1', ['x'], 60.0)
    assert [(r['stadiya'], r['konec']) for r in seen['raw']] == [('konveyer:bundle-1-v1', None)]
    assert [r['stadiya'] for r in _lines(tmp_path)] == ['konveyer:bundle-1-v1']


def test_z5_closed_stage_is_not_counted_twice(tmp_path):
    d = tmp_path / 'J1' / 'a1-100000'
    d.mkdir(parents=True)
    hb = wk.Heartbeat(SimpleNamespace(), {'id': 'J1', 'attempt': 1, 'leaseToken': 't'}, d)
    hb.zamer_stage('raster', now=1000.0)
    hb.zamer_stage('labels', now=1100.0)
    hb.zamer_stage(None, now=1250.0)
    s = z.svod(str(tmp_path / 'J1'))
    assert s['stroki'][('stage', 'labels')] == 150.0 and s['otkrytye'] == []
    assert '⚠' not in z.tablica(s)


def test_z6_attempt_folder_with_journal_gives_message(tmp_path, capsys):
    d = tmp_path / 'J1' / 'a1-101500'
    d.mkdir(parents=True)
    zh = tmp_path / 'w.log'
    zh.write_text('x\n', encoding='utf-8')
    assert z.main([str(d), '--zhurnal', str(zh)]) == 2
    assert 'папка ПОПЫТКИ' in capsys.readouterr().err
    assert z.main([str(d)]) == 0                                                  # без журнала папка попытки читается как есть


def test_z7_bad_api_json_is_clear_error_not_traceback(tmp_path, capsys):
    d = tmp_path / 'J1'
    d.mkdir()
    api = tmp_path / 'bad.json'
    api.write_text('{не json', encoding='utf-8')
    assert z.main([str(d), '--api', str(api)]) == 2
    assert '--api' in capsys.readouterr().err


def test_z7_only_attempt_subfolders_are_read(tmp_path):
    d = _popytka(tmp_path, 'a1-100000', [('stage:labels', 0.0, 10.0)])
    (d / 'pipeline.log').write_text('[try_etazhi] время шагов: {"agent": 5.0}\n', encoding='utf-8')
    kopiya = tmp_path / 'J1' / 'kopiya-trace'
    kopiya.mkdir()
    (kopiya / 'pipeline.log').write_text('[try_etazhi] время шагов: {"agent": 5.0}\n', encoding='utf-8')
    z.zapisat(kopiya, 'stage:labels', 0.0, 999.0)
    s = z.svod(str(tmp_path / 'J1'))
    assert s['stroki'][('shagi', 'agent')] == 5.0 and s['stroki'][('stage', 'labels')] == 10.0       # копия — не считается
    _popytka(tmp_path, 'r1-abcdef-101500', [('konveyer:pipeline', 20.0, 30.0)])                      # пересборка — считается
    assert z.svod(str(tmp_path / 'J1'))['stroki'][('konveyer', 'pipeline')] == 10.0
