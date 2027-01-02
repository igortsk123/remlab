#!/usr/bin/env python3
"""Z496: снятие не отправленных заданий `queued` у товаров вне спроса (mesh_queue.snyat_zadaniya_vne_sprosa) — бесплатный тест без базы и сети.

Проверяет: по умолчанию ВЫКЛ и в базу не ходит; рубильник читает файл правила и гасится окружением; включённый вызывает один update со статусом
superseded и условием «попыток 0, пакета нет, спроса wanted нет»; сухой счёт — только select; планировщик оживляет superseded и не трогает прочее;
замер воронки не считает superseded «в очереди».
Запуск: python tools/scout/tests/test_mesh_jobs_vne_sprosa.py (или pytest).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import mesh_queue as MQ  # noqa: E402
import mesh_scheduler as MS  # noqa: E402
import voronka_zamer as VZ  # noqa: E402

RULES = os.path.join(os.path.dirname(HERE), 'rules', 'mesh-jobs-vne-sprosa.json')


class FakeDb:
    def __init__(self, rows):
        self.sql, self.rows = [], rows

    def __call__(self, sql, quiet=True):
        self.sql.append(sql)
        return self.rows


def _env(monkeypatch=None, val=None):
    if val is None:
        os.environ.pop('MESH_JOBS_VNE_SPROSA', None)
    else:
        os.environ['MESH_JOBS_VNE_SPROSA'] = val


def test_rule_file_default_off():
    _env()
    cfg = json.load(open(RULES, encoding='utf-8'))
    assert cfg['enabled'] is False                          # включает директор, не код
    assert MQ.jobs_vne_sprosa_on() is False
    assert MQ.jobs_vne_sprosa_on({'enabled': True}) is True
    assert MQ.jobs_vne_sprosa_on({'enabled': 'true'}) is False and MQ.jobs_vne_sprosa_on({}) is False and MQ.jobs_vne_sprosa_on([]) is False


def test_env_zero_kills_enabled_rule():
    _env(val='0')
    try:
        assert MQ.jobs_vne_sprosa_on({'enabled': True}) is False
    finally:
        _env()


def test_off_does_not_touch_db():
    _env()
    old, fake = MQ.db, FakeDb([['k1']])
    MQ.db = fake
    try:
        assert MQ.snyat_zadaniya_vne_sprosa() == 0
    finally:
        MQ.db = old
    assert fake.sql == []                                   # выключено: в базу не ходит


def test_on_one_update_with_guards():
    old_db, old_on, fake = MQ.db, MQ.jobs_vne_sprosa_on, FakeDb([['a|h|v1'], ['b|h|v1'], []])
    MQ.db, MQ.jobs_vne_sprosa_on = fake, lambda cfg=None: True
    try:
        assert MQ.snyat_zadaniya_vne_sprosa() == 2          # пустая строка результата не считается
    finally:
        MQ.db, MQ.jobs_vne_sprosa_on = old_db, old_on
    assert len(fake.sql) == 1
    s = ' '.join(fake.sql[0].split())
    assert s.startswith('update mesh_jobs j set status = \'superseded\'')
    for part in ("j.status = 'queued'", 'j.attempts = 0', 'j.batch_id is null',
                 "not exists (select 1 from mesh_demand d where d.sku = j.sku and d.status = 'wanted')"):
        assert part in s                                    # отправленное/повторённое/нужное — не трогаем


def test_count_is_select_only():
    old, fake = MQ.db, FakeDb([['112923', '5', '2026-08-29'], ['900001', '3', '2026-10-12']])
    MQ.db = fake
    try:
        MQ.jobs_vne_sprosa_count()
    finally:
        MQ.db = old
    s = fake.sql[0].lower()
    assert s.startswith('select') and 'update' not in s and 'delete' not in s


def test_count_has_same_guards_as_update():
    """Сухой счёт считает ровно то, что снимет update: то же условие WHERE (CR r8: счёт без WHERE считал бы все задания, в т.ч. отправленные и нужные)."""
    import contextlib
    import io
    old, fake = MQ.db, FakeDb([['112923', '5', '2026-08-29'], ['900001', '3', '2026-10-12']])
    MQ.db = fake
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            MQ.jobs_vne_sprosa_count()
    finally:
        MQ.db = old
    assert len(fake.sql) == 1
    s = ' '.join(fake.sql[0].split())
    assert f'where {MQ.JOBS_VNE_SPROSA_WHERE} group by' in s          # условие то же, что у снятия, и стоит до group by
    for part in ("j.status = 'queued'", 'j.attempts = 0', 'j.batch_id is null',
                 "not exists (select 1 from mesh_demand d where d.sku = j.sku and d.status = 'wanted')"):
        assert part in s                                              # в спросе / отправлено / повторено — в счёт не входит
    assert 'from mesh_jobs j' in s
    line = out.getvalue()
    assert 'снимется заданий вне спроса: 8 ' in line and '112923 5 (с 2026-08-29)' in line and '900001 3 (с 2026-10-12)' in line


def test_count_empty_prints_zero():
    import contextlib
    import io
    old, fake = MQ.db, FakeDb([])
    MQ.db = fake
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            MQ.jobs_vne_sprosa_count()
    finally:
        MQ.db = old
    assert 'снимется заданий вне спроса: 0 ' in out.getvalue() and out.getvalue().rstrip().endswith('—')


def test_run_calls_snyatie_after_demand_update_before_ingest():
    """`run()` зовёт снятие заданий вне спроса: после пометки `not_required` и до приёма фото (CR r8: без вызова правило лежало бы мёртвым)."""
    import inspect
    src = inspect.getsource(MQ.run)
    call = src.find('snyat_zadaniya_vne_sprosa()')
    assert call > 0 and src.count('snyat_zadaniya_vne_sprosa()') == 1
    assert 0 < src.find("set status='not_required'") < call < src.find('copy_photo_current()')
    assert 'snyato = snyat_zadaniya_vne_sprosa()' in src and 'if snyato:' in src[call:]      # результат используется, не отброшен


def test_scheduler_revives_superseded_only():
    src = open(os.path.join(os.path.dirname(HERE), 'mesh_scheduler.py'), encoding='utf-8').read()
    assert "on conflict (job_key) do update set status = 'queued', updated = now() where mesh_jobs.status = 'superseded' returning job_key" in src
    assert 'do nothing returning job_key' not in src


def _d(**kw):
    d = {k: '' for k in VZ.POLYA}
    d.update(id='1:1', mesh_required='f', image_url='u', source_sha='s', w_cm='10', d_cm='10', h_cm='10', est_ocenka='true')
    d.update(kw)
    return d


def test_voronka_e5_ignores_superseded_job():
    v = {'id': '1:1', 'magazin': 'm', 'tip': 't'}
    est = lambda p: True  # noqa: E731
    e5 = lambda d: VZ.razobrat_tovar(v, d, '/k', est)[11]  # noqa: E731
    assert e5(_d(job='queued', demand_status='not_required')) == 0      # Z4421: задание без поколения — не запуск (оно только пометка)
    assert e5(_d(job='superseded', demand_status='not_required')) == 0      # снятое «в очереди» не считаем
    assert e5(_d(job='superseded', demand_status='wanted')) == 0            # Z4421: спрос без поколения — не запуск
    assert e5(_d(job='superseded', mesh_status='ready')) == 1               # готовая модель — обработан
    assert e5(_d()) == 0


if __name__ == '__main__':
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('ok  ', name)
            except AssertionError as e:
                fails += 1
                print('FAIL', name, e)
    print('ошибок', fails)
    sys.exit(1 if fails else 0)
