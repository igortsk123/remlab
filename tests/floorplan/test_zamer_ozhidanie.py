"""Z183-zamer2: ожидание (очередь тяжёлых, фон, очередь задания на сервере) в замере «стадия → секунды»: запись `ozhidanie:*` и итог «работа / ожидание / всего».
Синтетика в tmp_path: ни сети, ни сервера, ни платного."""
from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
sys.path.insert(2, str(ROOT / 'tools' / 'scout'))
import zamer_stadij as z  # noqa: E402
import conveyor as cv  # noqa: E402


def _lines(p):
    return [json.loads(x) for x in (Path(p) / z.FILE).read_text(encoding='utf-8').splitlines()]


def _job(root, name='J1', ozh=(), shagi=None, stages=((1000.0, 1500.0),)):
    """Задание: одна стадия `labels` на 500 с (по умолчанию) + строки ожидания `ozh` [(что, сек)] + строка «время шагов» в pipeline.log."""
    d = root / name / 'a1-1'
    d.mkdir(parents=True)
    for t0, t1 in stages:
        z.zapisat(d, 'stage:labels', t0, t1)
    for chto, w in ozh:
        z.zapisat_ozhidanie(d, chto, w, konec=1500.0)
    if shagi is not None:
        (d / 'pipeline.log').write_text('[try_etazhi] время шагов: ' + json.dumps(shagi) + '\n', encoding='utf-8')
    return root / name


def test_zapisat_ozhidanie_row_starts_waited_seconds_before_end(tmp_path):
    z.zapisat_ozhidanie(tmp_path, 'heavy-slot-agent', 60.0, konec=500.0)
    r = _lines(tmp_path)[0]
    assert r['stadiya'] == 'ozhidanie:heavy-slot-agent' and r['nachalo'] == 440.0 and r['konec'] == 500.0 and r['sek'] == 60.0


def test_zapisat_ozhidanie_skips_noise_and_never_raises(tmp_path):
    z.zapisat_ozhidanie(tmp_path, 'heavy-slot-agent', 0.0)
    z.zapisat_ozhidanie(tmp_path, 'heavy-slot-agent', None)
    z.zapisat_ozhidanie(tmp_path, 'heavy-slot-agent', 'мусор')
    z.zapisat_ozhidanie(tmp_path / 'net-takoj', 'x', 30.0)
    assert not (tmp_path / z.FILE).exists()


def test_env_variant_writes_only_with_zamer_dir(tmp_path, monkeypatch):
    monkeypatch.delenv('ZAMER_DIR', raising=False)
    z.zapisat_ozhidanie_env('heavy-slot-trial-living', 20.0)
    assert not (tmp_path / z.FILE).exists()
    monkeypatch.setenv('ZAMER_DIR', str(tmp_path))
    z.zapisat_ozhidanie_env('heavy-slot-trial-living', 20.0)
    assert _lines(tmp_path)[0]['stadiya'] == 'ozhidanie:heavy-slot-trial-living'


def test_itog_work_wait_total(tmp_path):
    s = z.svod(str(_job(tmp_path, ozh=[('heavy-slot-agent', 60.0), ('heavy-slot-walls', 30.0)])))
    assert s['itog'] == {'rabota': 410.0, 'ozhidanie': 90.0, 'vsego': 500.0}
    t = z.tablica(s)
    assert 'ОЖИДАНИЕ' in t and 'ИТОГО: работа 410.0 с (82 %) / ожидание 90.0 с (18 %) / всего 500.0 с' in t


def test_slot_wait_from_steps_not_counted_twice_when_own_rows_exist(tmp_path):
    s = z.svod(str(_job(tmp_path, ozh=[('heavy-slot-agent', 60.0)], shagi={'slot_wait': 60.0, 'agent': 100.0})))
    assert s['itog']['ozhidanie'] == 60.0                                    # строка слота есть — slot_wait из «времени шагов» не прибавляем
    assert s['stroki'][('shagi', 'slot_wait')] == 60.0                       # а в группе шагов он остаётся как был


def test_old_job_without_zamer_rows_takes_wait_from_steps(tmp_path):
    s = z.svod(str(_job(tmp_path, shagi={'slot_wait': 40.0, 'ozhidanie_fona': 25.0, 'agent': 90.0})))
    assert s['stroki'][('ozhidanie', 'heavy-slot (очередь тяжёлых)')] == 40.0 and s['stroki'][('ozhidanie', 'фон (ждём мебель по ответу нейросети)')] == 25.0
    assert s['itog']['ozhidanie'] == 65.0 and s['itog']['rabota'] == 435.0


def test_fon_wait_counted_even_when_slot_rows_exist(tmp_path):
    s = z.svod(str(_job(tmp_path, ozh=[('heavy-slot-agent', 60.0)], shagi={'slot_wait': 60.0, 'ozhidanie_fona': 25.0})))
    assert s['itog']['ozhidanie'] == 85.0


def test_server_queue_adds_before_worker_time(tmp_path):
    d = _job(tmp_path, ozh=[('heavy-slot-agent', 60.0)])
    api = tmp_path / 'otvet.json'
    api.write_text(json.dumps({'job': {'createdAt': '2026-12-30T08:00:00Z', 'finishedAt': '2026-12-30T08:20:00Z', 'stages': [
        {'stage': 'queued', 'at': '2026-12-30T08:00:00Z'}, {'stage': 'raster', 'at': '2026-12-30T08:02:00Z'}, {'stage': 'done', 'at': '2026-12-30T08:20:00Z'}]}}), encoding='utf-8')
    s = z.svod(str(d), api=str(api))
    assert s['stroki'][('ozhidanie', z.OCHERED_SERVER)] == 120.0
    assert s['itog'] == {'rabota': 440.0, 'ozhidanie': 180.0, 'vsego': 620.0}     # 500 с воркера + 120 с очереди; ожидание = слот 60 + очередь 120


def test_server_only_total_already_includes_queue(tmp_path):
    d = tmp_path / 'J2'
    d.mkdir()
    api = tmp_path / 'otvet.json'
    api.write_text(json.dumps({'job': {'createdAt': '2026-12-30T08:00:00Z', 'finishedAt': '2026-12-30T08:10:00Z', 'stages': [
        {'stage': 'queued', 'at': '2026-12-30T08:00:00Z'}, {'stage': 'raster', 'at': '2026-12-30T08:03:00Z'}, {'stage': 'done', 'at': '2026-12-30T08:10:00Z'}]}}), encoding='utf-8')
    s = z.svod(str(d), api=str(api))
    assert s['itog'] == {'rabota': 420.0, 'ozhidanie': 180.0, 'vsego': 600.0}     # без zamer.jsonl «всего» уже с очередью — второй раз её не прибавляем


def test_wait_is_capped_by_total(tmp_path):
    s = z.svod(str(_job(tmp_path, ozh=[('heavy-slot-agent', 400.0), ('heavy-slot-walls', 400.0)])))     # параллельные ожидания не дают «работа < 0»
    assert s['itog'] == {'rabota': 0.0, 'ozhidanie': 500.0, 'vsego': 500.0}


def test_median_itog_over_jobs(tmp_path):
    sv = [z.svod(str(_job(tmp_path, f'J{i}', ozh=[('heavy-slot-agent', w)]))) for i, w in enumerate((50.0, 100.0, 150.0))]
    m = z.mediana(sv)
    assert 'ИТОГО (медиана, n=3): работа 400.0 с (80 %) / ожидание 100.0 с (20 %) / всего 500.0 с' in m


def test_json_has_itog(tmp_path, capsys):
    p = str(_job(tmp_path, ozh=[('heavy-slot-agent', 60.0)]))
    assert z.main([p, '--json']) == 0
    j = json.loads(capsys.readouterr().out)
    assert j[0]['itog']['ozhidanie'] == 60.0 and j[0]['stroki']['ozhidanie:heavy-slot-agent'] == 60.0


def test_conveyor_stage_passes_zamer_dir_to_child(tmp_path):
    seen = {}

    class W:
        def run_child(self, cmd, log, timeout, hb, env=None):
            seen.update(env or {})
            return 0, None
    c = cv.Conveyor.__new__(cv.Conveyor)
    c.w, c.wd, c.hb, c.stopped = W(), tmp_path, None, None
    c._env = lambda: {'A': '1'}
    c._stage('living', ['x'], 60.0)
    assert seen['ZAMER_DIR'] == str(tmp_path) and seen['A'] == '1' and seen['TRIAL_STAGE_TIMEOUT_S'] == '60'


def test_machine_slot_writes_queue_wait_into_job_dir(tmp_path, monkeypatch):
    """Настоящий `trial_demo.machine_slot` под подставной очередью: ожидание в слоте → строка `ozhidanie:heavy-slot-trial-living` в папке задания (ZAMER_DIR)."""
    import trial_demo as TD

    @contextlib.contextmanager
    def fake_slot(label, **kw):
        yield {'waited_s': 12.5}
    fake = type(sys)('heavy_slot')
    fake.heavy_slot = fake_slot
    monkeypatch.setitem(sys.modules, 'heavy_slot', fake)
    monkeypatch.setenv('ZAMER_DIR', str(tmp_path))
    with TD.machine_slot('trial-living-abc_def') as info:
        assert info['waited_s'] == 12.5
    r = _lines(tmp_path)[0]
    assert r['stadiya'] == 'ozhidanie:heavy-slot-trial-living' and r['sek'] == 12.5
    monkeypatch.delenv('ZAMER_DIR')
    (tmp_path / z.FILE).unlink()
    with TD.machine_slot('trial-living-abc_def'):
        pass
    assert not (tmp_path / z.FILE).exists()                                  # без ZAMER_DIR ничего не пишем


def test_machine_slot_survives_broken_zamer(tmp_path, monkeypatch):
    import trial_demo as TD

    @contextlib.contextmanager
    def fake_slot(label, **kw):
        yield {'waited_s': 5.0}
    fake = type(sys)('heavy_slot')
    fake.heavy_slot = fake_slot
    monkeypatch.setitem(sys.modules, 'heavy_slot', fake)
    monkeypatch.setenv('ZAMER_DIR', str(tmp_path / 'net-takoj'))
    monkeypatch.setattr(z, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(OSError('диск')))
    with TD.machine_slot('trial-bedroom-x') as info:
        assert info['waited_s'] == 5.0                                       # стадия идёт как обычно


def test_agent_and_walls_hooks_present_in_code():
    """Точки записи ожидания стоят там, где ждём очередь тяжёлых: агент (try_etazhi), стены (pipeline), conveyor-стадии (ZAMER_DIR + trial_demo)."""
    for fn, needle in (('tools/floorplan/try_etazhi.py', "zapisat_ozhidanie(ctx.wd, 'heavy-slot-agent'"), ('tools/floorplan/pipeline.py', "zapisat_ozhidanie(workdir, 'heavy-slot-walls'"),
                       ('tools/scout/trial_demo.py', 'zapisat_ozhidanie_env(')):
        assert needle in (ROOT / fn).read_text(encoding='utf-8'), fn
