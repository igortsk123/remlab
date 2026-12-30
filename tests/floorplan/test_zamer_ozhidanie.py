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


def test_wait_over_total_is_flagged_not_hidden(tmp_path):
    """З5 (a4): ожидание больше «всего» — двойной счёт/пересечения: число остаётся как есть (не зажато), «работа» не уходит ниже нуля, в таблице пометка «!»."""
    s = z.svod(str(_job(tmp_path, ozh=[('heavy-slot-agent', 400.0), ('heavy-slot-walls', 400.0)])))
    assert s['itog'] == {'rabota': 0.0, 'ozhidanie': 800.0, 'vsego': 500.0, 'proverit': True}
    assert '! ожидание больше «всего»' in z.tablica(s)
    assert '! ожидание' not in z.tablica(z.svod(str(_job(tmp_path, 'J2', ozh=[('heavy-slot-agent', 60.0)]))))


def test_median_itog_over_jobs(tmp_path):
    sv = [z.svod(str(_job(tmp_path, f'J{i}', ozh=[('heavy-slot-agent', w)]))) for i, w in enumerate((50.0, 100.0, 150.0))]
    m = z.mediana(sv)
    assert 'ИТОГО (медиана, n=3): работа 400.0 с (80 %) / ожидание 100.0 с (20 %) / всего 500.0 с' in m
    # колонка «доля» у строк медианы — число, а не «-» (Н1 a4: переменная долей ИТОГО затирала доли стадий)
    rows = [ln for ln in m.splitlines() if ln.startswith('    ') and ' | ' in ln and not ln.lstrip().startswith('стадия')]
    assert rows, m
    for ln in rows:
        dolya = ln.split('|')[2].strip()
        assert dolya.endswith('%') and dolya[:-1].strip().isdigit(), (dolya, ln)
    row = [ln for ln in rows if 'heavy-slot-agent' in ln][0]
    assert row.split('|')[2].strip() == '20 %', row   # медиана ожидания 100 с от «всего» 500 с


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


def test_hooks_present_in_code():
    """Точки записи ожидания стоят там, где ждём очередь тяжёлых: агент и полный путь (floorplan), стены (pipeline), конвейерные процессы (trial_demo, trial_bundle: ZAMER_DIR + zamer_slot)."""
    for fn, needle in (('tools/floorplan/try_etazhi.py', "ozhidanie_slota(ctx.wd, 'heavy-slot-agent'"), ('tools/floorplan/pipeline.py', "ozhidanie_slota(zamer_dir, 'heavy-slot-walls'"),
                       ('tools/floorplan/pipeline.py', 'stage, slot, job, zamer_dir=workdir)'), ('tools/floorplan/pipeline.py', 'guess_ppm=ppm2, zamer_dir=workdir)'), ('tools/floorplan/try_polnyj.py', "ozhidanie_slota(ctx.wd, 'heavy-slot-polnyj'"),
                       ('tools/scout/trial_demo.py', "zamer_slot.obertka('heavy-slot-'"), ('tools/scout/trial_bundle.py', "zamer_slot.obertka('heavy-slot-cams'")):
        assert needle in (ROOT / fn).read_text(encoding='utf-8'), fn


# ── цикл 1 по просмотру a4 (zamer2) ─────────────────────────────────────────────────────────────────────────────────────

class SlotTimeout(Exception):
    pass


def _cm(info=None, exc=None, pause=0.0):
    @contextlib.contextmanager
    def cm():
        import time
        time.sleep(pause)
        if exc:
            raise exc
        yield info
    return cm()


def test_ozhidanie_slota_writes_at_entry_with_waited_seconds(tmp_path):
    with z.ozhidanie_slota(tmp_path, 'heavy-slot-walls', _cm({'waited_s': 30.0})) as info:
        assert info == {'waited_s': 30.0}                                      # обёртка отдаёт то же, что отдал слот
    r = _lines(tmp_path)[0]
    assert r['stadiya'] == 'ozhidanie:heavy-slot-walls' and r['sek'] == 30.0 and 'prichina' not in r
    assert abs(r['konec'] - __import__('time').time()) < 5.0                  # строка стоит в момент ПОЛУЧЕНИЯ слота, а не позже


def test_ozhidanie_slota_records_queue_refusal_with_reason(tmp_path):
    """З1 (a4): отказ очереди (SlotTimeout) — самое долгое ожидание; пишется со временем от входа до отказа, исключение идёт дальше."""
    try:
        with z.ozhidanie_slota(tmp_path, 'heavy-slot-agent', _cm(exc=SlotTimeout('очередь'), pause=0.12)):
            raise AssertionError('сюда не должны попасть')
    except SlotTimeout:
        pass
    r = _lines(tmp_path)[0]
    assert r['stadiya'] == 'ozhidanie:heavy-slot-agent' and r['prichina'] == 'SlotTimeout' and 0.1 <= r['sek'] < 3.0


def test_ozhidanie_slota_body_error_is_not_a_queue_refusal(tmp_path):
    try:
        with z.ozhidanie_slota(tmp_path, 'heavy-slot-agent', _cm({'waited_s': 0.0})):
            __import__('time').sleep(0.12)                                  # шаг работал, потом упал
            raise ValueError('упал сам шаг')
    except ValueError:
        pass
    assert not (tmp_path / z.FILE).exists()                                    # слот получили мгновенно, шаг упал — ожидания нет


def test_ozhidanie_slota_without_dir_or_with_broken_dir_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv('ZAMER_DIR', raising=False)
    with z.ozhidanie_slota(None, 'x', _cm({'waited_s': 5.0})) as info:
        assert info['waited_s'] == 5.0
    assert not (tmp_path / z.FILE).exists()
    with z.ozhidanie_slota(tmp_path / 'net-takoj', 'x', _cm({'waited_s': 5.0})) as info:
        assert info['waited_s'] == 5.0                                         # папки нет — шаг идёт как обычно


def test_ozhidanie_slota_env_dir_for_child_process(tmp_path, monkeypatch):
    monkeypatch.setenv('ZAMER_DIR', str(tmp_path))
    with z.ozhidanie_slota(None, 'heavy-slot-cams', _cm({'waited_s': 7.0})):
        pass
    assert _lines(tmp_path)[0]['stadiya'] == 'ozhidanie:heavy-slot-cams'


def test_pipeline_slot_wrapper_writes_walls_wait_at_entry(tmp_path, monkeypatch):
    """Настоящий `pipeline._slot` под подставной очередью: строка `ozhidanie:heavy-slot-walls` в папку задания (раньше — суммой после стен, на конце стадии)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pl_floorplan_z183", str(ROOT / "tools" / "floorplan" / "pipeline.py"))      # по пути: в tools/scout есть другой pipeline.py
    PL = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(PL)
    fake = type(sys)('heavy_slot')
    fake.heavy_slot = lambda label, **kw: _cm({'waited_s': 41.0})
    monkeypatch.setitem(sys.modules, 'heavy_slot', fake)
    with PL._slot(True, 'J1', tmp_path) as info:
        assert info['waited_s'] == 41.0
    assert _lines(tmp_path)[0]['stadiya'] == 'ozhidanie:heavy-slot-walls' and _lines(tmp_path)[0]['sek'] == 41.0
    (tmp_path / z.FILE).unlink()
    with PL._slot(True, 'J1') as info:                                          # без папки (clean-вариант) — как было
        pass
    assert not (tmp_path / z.FILE).exists()


def test_slot_from_steps_adds_only_what_rows_do_not_cover(tmp_path):
    """З4 (a4): первая попытка записала слот только во «время шагов», вторая — и строкой: берём строки + РАЗНИЦУ, а не «есть строка — шаги отброшены»."""
    d = tmp_path / 'J1'
    a1, a2 = d / 'a1-100000', d / 'a2-101000'
    a1.mkdir(parents=True)
    a2.mkdir()
    (a1 / 'pipeline.log').write_text('[try_etazhi] время шагов: {"slot_wait": 40.0}\n', encoding='utf-8')
    (a2 / 'pipeline.log').write_text('[try_etazhi] время шагов: {"slot_wait": 25.0}\n', encoding='utf-8')
    z.zapisat(a1, 'stage:labels', 1000.0, 1300.0)
    z.zapisat(a2, 'stage:labels', 5000.0, 5300.0)
    z.zapisat_ozhidanie(a2, 'heavy-slot-agent', 25.0, konec=5100.0)
    s = z.svod(str(d))
    assert sum(v for (g, n), v in s['stroki'].items() if g == 'ozhidanie') == 65.0        # 25 (строка 2-й попытки) + 40 (только в шагах 1-й)


def test_zamer_slot_module_wraps_only_with_dir_and_keeps_sys_path(tmp_path, monkeypatch):
    """Обёртка для tools/scout: без ZAMER_DIR возвращает тот же объект; с ним — пишет; `tools/floorplan` в sys.path НЕ добавляется (имена pipeline/worker/… не появляются)."""
    import zamer_slot as ZS
    before = list(sys.path)
    cm = _cm({'waited_s': 3.0})
    monkeypatch.delenv('ZAMER_DIR', raising=False)
    assert ZS.obertka('x', cm) is cm
    monkeypatch.setenv('ZAMER_DIR', str(tmp_path))
    with ZS.obertka('heavy-slot-cams', _cm({'waited_s': 3.0})):
        pass
    assert _lines(tmp_path)[0]['stadiya'] == 'ozhidanie:heavy-slot-cams' and sys.path == before



# ---- Н2 (a4, цикл 2): поведенческие тесты точек записи ожидания — агент, полный путь, ракурсы (раньше только поиск текста в файле) ----

class SlotTimeout(Exception):
    """Подставной отказ очереди: для строки замера важно лишь имя класса."""


def _fake_heavy_slot(monkeypatch, cm_factory):
    fake = type(sys)('heavy_slot')
    fake.heavy_slot = lambda label, **kw: cm_factory()
    monkeypatch.setitem(sys.modules, 'heavy_slot', fake)


def _row(p, chto):
    rs = [r for r in _lines(p) if r['stadiya'] == 'ozhidanie:' + chto]
    assert len(rs) == 1, _lines(p)
    return rs[0]


def _ctx_etazhi(tmp_path):
    from types import SimpleNamespace as NS
    for d in ('wd', 'opus', 'run'):
        (tmp_path / d).mkdir(exist_ok=True)
    return NS(runs_base=None, job_id='J1', effort=None, py='python3', vdir=tmp_path, plans=tmp_path, sid='s1', run=tmp_path / 'run', opus=tmp_path / 'opus',
              root=tmp_path, slot=True, timeout_s=100, wd=tmp_path / 'wd', t={}, stage=lambda s: None)


def _agent_step_stubs(monkeypatch, TE):
    from types import SimpleNamespace as NS
    for name in ('nezakonchennyj_v_storonu', 'record_run', 'gemini_dlya_opus', 'popytka_postavit', 'popytka_proverit'):
        monkeypatch.setattr(TE, name, lambda *a, **k: None)
    monkeypatch.setattr(TE.PZ, 'vkl', lambda: False)
    monkeypatch.setitem(sys.modules, 'try_effort', NS(resolve=lambda ctx: {'effort': 'low'}))

    def stop(ctx):
        raise RuntimeError('стоп после слота')                  # дальше — запуск агента: тесту нужен только вход в слот
    monkeypatch.setattr(TE, 'flag_ocr_zaranee', stop)


def test_agent_step_writes_queue_wait_row_at_entry(tmp_path, monkeypatch):
    """Настоящий `try_etazhi.agent_step` под подставной очередью: получен слот после ожидания → `ozhidanie:heavy-slot-agent` с этим ожиданием (ошибка шага после слота — не отказ очереди)."""
    import pytest
    import try_etazhi as TE
    ctx = _ctx_etazhi(tmp_path)
    _agent_step_stubs(monkeypatch, TE)
    _fake_heavy_slot(monkeypatch, lambda: _cm({'waited_s': 41.0}))
    with pytest.raises(RuntimeError):
        TE.agent_step(ctx)
    r = _row(ctx.wd, 'heavy-slot-agent')
    assert r['sek'] == 41.0 and 'prichina' not in r
    assert ctx.t['slot_wait'] == 41.0


def test_agent_step_writes_queue_refusal(tmp_path, monkeypatch):
    """Очередь отказала (SlotTimeout после ожидания) → строка с `prichina=SlotTimeout` и временем ожидания; исключение идёт дальше."""
    import pytest
    import try_etazhi as TE
    ctx = _ctx_etazhi(tmp_path)
    _agent_step_stubs(monkeypatch, TE)
    _fake_heavy_slot(monkeypatch, lambda: _cm(exc=SlotTimeout('слот не дали'), pause=0.12))
    with pytest.raises(SlotTimeout):
        TE.agent_step(ctx)
    r = _row(ctx.wd, 'heavy-slot-agent')
    assert r['prichina'] == 'SlotTimeout' and r['sek'] >= 0.1


def test_agent_step_without_slot_writes_nothing(tmp_path, monkeypatch):
    import pytest
    import try_etazhi as TE
    ctx = _ctx_etazhi(tmp_path)
    ctx.slot = False
    _agent_step_stubs(monkeypatch, TE)
    with pytest.raises(RuntimeError):
        TE.agent_step(ctx)
    assert not (ctx.wd / z.FILE).exists()


def _ctx_polnyj(tmp_path):
    ctx = _ctx_etazhi(tmp_path)
    return ctx


def test_polnyj_schitat_writes_queue_wait_row(tmp_path, monkeypatch):
    """`try_polnyj.schitat` под подставной очередью: ожидание слота → `ozhidanie:heavy-slot-polnyj`; отказ очереди → строка с причиной и «не запустился» строкой причины."""
    from types import SimpleNamespace as NS
    import try_polnyj as TP
    ctx = _ctx_polnyj(tmp_path)
    monkeypatch.setattr(TP.subprocess, 'run', lambda *a, **k: NS(returncode=1))
    _fake_heavy_slot(monkeypatch, lambda: _cm({'waited_s': 33.0}))
    assert 'не посчитан' in TP.schitat(ctx)
    r = _row(ctx.wd, 'heavy-slot-polnyj')
    assert r['sek'] == 33.0 and 'prichina' not in r
    (ctx.wd / z.FILE).unlink()
    _fake_heavy_slot(monkeypatch, lambda: _cm(exc=SlotTimeout('нет слота'), pause=0.12))
    assert 'не запустился' in TP.schitat(ctx)
    r = _row(ctx.wd, 'heavy-slot-polnyj')
    assert r['prichina'] == 'SlotTimeout' and r['sek'] >= 0.1


def _cams_stubs(monkeypatch, TB, tmp_path):
    from types import SimpleNamespace as NS
    monkeypatch.setitem(sys.modules, 'cams_par', NS(units_of=lambda root, path: [(1,), (2,)], cams=lambda root, path, jobs, budget, units=None: f'ракурсы ×{jobs}'))
    monkeypatch.setattr(TB, 'cams_jobs', lambda: 1)
    monkeypatch.setattr(TB, 'cams_budget', lambda *a, **k: 999.0)
    monkeypatch.setattr(TB, '_stage_s', lambda: None)
    monkeypatch.setenv('ZAMER_DIR', str(tmp_path))


def test_cams_run_writes_queue_wait_row(tmp_path, monkeypatch):
    """`trial_bundle._cams_run` с `ZAMER_DIR` под подставной очередью: ожидание → `ozhidanie:heavy-slot-cams`; отказ очереди (SlotTimeout) → строка с причиной, ракурсы считаются без слота."""
    import trial_bundle as TB
    _cams_stubs(monkeypatch, TB, tmp_path)
    _fake_heavy_slot(monkeypatch, lambda: _cm({'waited_s': 27.0}))
    assert TB._cams_run('x.json') == 'ракурсы ×1'
    r = _row(tmp_path, 'heavy-slot-cams')
    assert r['sek'] == 27.0 and 'prichina' not in r
    (tmp_path / z.FILE).unlink()
    _fake_heavy_slot(monkeypatch, lambda: _cm(exc=SlotTimeout('нет слота'), pause=0.12))
    assert 'без слота машины' in TB._cams_run('x.json')
    r = _row(tmp_path, 'heavy-slot-cams')
    assert r['prichina'] == 'SlotTimeout' and r['sek'] >= 0.1


def test_cams_run_without_zamer_dir_writes_nothing(tmp_path, monkeypatch):
    import trial_bundle as TB
    _cams_stubs(monkeypatch, TB, tmp_path)
    monkeypatch.delenv('ZAMER_DIR')
    _fake_heavy_slot(monkeypatch, lambda: _cm({'waited_s': 27.0}))
    assert TB._cams_run('x.json') == 'ракурсы ×1'
    assert not (tmp_path / z.FILE).exists()
