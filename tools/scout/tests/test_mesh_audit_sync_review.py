"""«Проверен» / «Не брак» владельца на стороне DEV (Z177-n59и, проект a5w2 `T-20261229-z259/otmetki-proekt.md`; решение директора, TG 872/«ДА кодом»).

  1) Защита `apply_decision`: неизвестный вердикт (в том числе `accepted`) НЕ применяется и НЕ отвязывает модель — ни одного запроса в базу, ACK `blocked`, курсор идёт дальше.
  2) «Принял» (`accepted`) и «Не брак» (`not_defect`) пишутся ТОЛЬКО в `owner_review*`: вердикт, ревизия, привязка товара не меняются; на отвергнутое поколение — не пишутся.
  3) Отметки «брак»/«снять» не трогают базу (старый путь через /decisions и /cancellations).
  4) Снятие брака в очереди: запрос `requested|queued` без нового поколения откатывается (`revert_decision`) → ACK `cancelled` и перепривязка; иначе — ACK `too_late`, ничего не откатывается; повтор безвреден.
  5) Выключатель MESH_REVIEW_PULL: выкл. — ни запроса к API, ни записи; `--proba` — печатает, но ни базы, ни курсора, ни ACK.
  6) Курсор отметок двигается только после применения (сбой — курсор на месте).
    python tools/scout/tests/test_mesh_audit_sync_review.py"""
import contextlib
import io
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_mesh_audit_sync_review')  # временное теста — на диске, не в /tmp; папка убирается при выходе (T-20261107-13)
import tempfile  # noqa: E402
import mesh_audit_sync as S  # noqa: E402


class Env:
    """Подмена базы, API и состояния моста: всё записывается, ничего не уходит наружу."""

    def __init__(self, rows=None, feed=None, enabled=True, fail_on=None):
        self.sql, self.posted, self.bound = [], [], []
        self.rows = rows or {}          # подстрока запроса → строки ответа
        self.feed = feed or {}
        self.enabled = enabled
        self.fail_on = fail_on
        self.api_calls = []

    def __enter__(self):
        self.td = tempfile.TemporaryDirectory()
        self.keep = (S.db, S.api, S.STATE_DIR, S.CURSOR, S.CANCEL_CURSOR, S.STUCK, S.MARKS_CURSOR, sys.modules.get('mesh_bind'), S.journal,
                     os.environ.get('MESH_REVIEW_PULL'))
        S.STATE_DIR = self.td.name
        S.CURSOR, S.CANCEL_CURSOR, S.STUCK, S.MARKS_CURSOR = (os.path.join(self.td.name, n) for n in ('c', 'cc', 'stuck.json', 'mc'))

        def fake_db(sql):
            self.sql.append(sql)
            if self.fail_on and self.fail_on in sql:
                raise RuntimeError('база недоступна')
            for part, rows in self.rows.items():
                if part in sql:
                    return rows
            return []

        def fake_api(method, path, body=None):
            self.api_calls.append((method, path))
            if method == 'POST':
                self.posted.append(body)
                return {}
            return {k: v for k, v in self.feed.items() if k in path}
        S.db, S.api, S.journal = fake_db, fake_api, lambda *a, **k: None
        sys.modules['mesh_bind'] = types.SimpleNamespace(bind_ready=lambda: self.bound.append(1))
        if self.enabled:
            os.environ['MESH_REVIEW_PULL'] = '1'
        else:
            os.environ.pop('MESH_REVIEW_PULL', None)
        return self

    def __exit__(self, *a):
        S.db, S.api, S.STATE_DIR, S.CURSOR, S.CANCEL_CURSOR, S.STUCK, S.MARKS_CURSOR, mb, S.journal, ev = self.keep
        if mb is None:
            sys.modules.pop('mesh_bind', None)
        else:
            sys.modules['mesh_bind'] = mb
        if ev is None:
            os.environ.pop('MESH_REVIEW_PULL', None)
        else:
            os.environ['MESH_REVIEW_PULL'] = ev
        self.td.cleanup()

    def writes(self):
        return [s for s in self.sql if not s.lstrip().lower().startswith('select')]


def mark(i=1, **kw):
    return {'id': i, 'sku': 'm:1', 'generationKey': 'g1', 'mark': 'ok', 'wasBad': False, 'reason': None, 'reviewer': 'Аня', **kw}


def quiet(f, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        r = f(*a, **k)
    return r, out.getvalue()


# ---- 1. защита apply_decision
def test_unknown_verdict_not_applied():
    with Env(rows={'select path': [['/x', 'sha16']]}) as e:
        try:
            S.apply_decision({'id': 5, 'sku': 'm:1', 'generationKey': 'g1', 'verdict': 'accepted', 'manualAttemptNo': 1})
            raised = False
        except ValueError:
            raised = True
        assert raised, 'неизвестный вердикт должен отклоняться'
        assert e.sql == [], 'до отказа в базу не ходим'


def test_pull_unknown_verdict_blocked_ack_and_cursor_moves():
    feed = {'decisions': [{'id': 7, 'sku': 'm:1', 'generationKey': 'g1', 'verdict': 'accepted', 'manualAttemptNo': 1},
                          {'id': 8, 'sku': 'm:2', 'generationKey': 'g2', 'verdict': 'redo', 'manualAttemptNo': 1}]}
    with Env(rows={'select path': [['/tmp/none', 'sha16']]}, feed=feed) as e:
        n, _ = quiet(S.pull)
        assert n == 2 and S._cursor(S.CURSOR) == 8
        acks = e.posted[0]['acks']
        assert acks[0]['reworkStatus'] == 'blocked' and 'accepted' in acks[0]['error']
        assert acks[1]['reworkStatus'] == 'applied'
        assert not any("m:1" in s and 'mesh_status' in s for s in e.writes()), 'товар m:1 не отвязываем'


# ---- 2. accepted / not_defect — только owner_review
def test_accepted_writes_only_owner_review():
    with Env() as e:
        ack = S.apply_review(mark(11))
        assert ack is None
        w = '\n'.join(e.writes())
        assert "owner_review='accepted'" in w and 'owner_verdict is null' in w
        for forbidden in ('mesh_status', 'asset_revisions', 'owner_verdict=', 'mesh_rework_requests', 'mesh_uri'):
            assert forbidden not in w, forbidden


def test_not_defect_when_was_bad():
    with Env() as e:
        S.apply_review(mark(12, wasBad=True))
        assert "owner_review='not_defect'" in '\n'.join(e.writes())


def test_review_does_not_overwrite_newer_or_rejected_generation():
    with Env() as e:
        S.apply_review(mark(13))
        w = e.writes()[0]
        assert 'owner_verdict is null' in w, 'на отвергнутое поколение «принял» не пишем'
        assert 'owner_review_mark_id < 13' in w, 'старая отметка не затирает новую'


# ---- 3. брак/снять — прежний путь
def test_bad_and_clear_marks_do_not_touch_db():
    with Env() as e:
        for m in ('bad', 'clear'):
            assert S.apply_review(mark(20, mark=m)) is None
        assert e.sql == []


# ---- 3б. «брак» и «отмена» сбрасывают прежнюю отметку «ок» (Z177-n99в 2б-1)
def test_bad_decision_clears_previous_owner_review():
    with Env(rows={'select path': [['/tmp/none', 'sha16']]}) as e:
        quiet(S.apply_decision, {'id': 9, 'sku': 'm:1', 'generationKey': 'g1', 'verdict': 'redo', 'manualAttemptNo': 1,
                                 'comment': ''})
        upd = [s for s in e.writes() if 'update mesh_generations set owner_verdict=' in s]
        assert len(upd) == 1
        assert 'owner_review=null' in upd[0] and 'owner_review_at=null' in upd[0] and 'owner_review_mark_id=null' in upd[0]


def test_revert_decision_clears_owner_review_of_that_decision_only():
    with Env(rows={'select path': [['/tmp/none']]}) as e:
        quiet(S.revert_decision, {'generationKey': 'g1', 'sku': 'm:1', 'decisionId': 9})
        upd = [s for s in e.writes() if 'update mesh_generations set owner_verdict=null' in s]
        assert len(upd) == 1 and 'owner_review=null' in upd[0] and 'owner_decision_id=9' in upd[0], upd


# ---- 4. снятие брака в очереди
def test_release_queued_cancels_and_acks():
    rows = {'from mesh_rework_requests': [['41', 'queued']], 'join mesh_generations': [['0']]}
    with Env(rows=rows) as e:
        ack = S.apply_review(mark(30, wasBad=True, reason='release_requested'))
        assert ack == 'cancelled'
        w = '\n'.join(e.writes())
        assert "status='cancelled'" in w and 'prod_decision_id=41' in w, 'откат запроса'
        assert "owner_verdict=null" in w, 'вердикт поколения снят'
        assert "owner_review='not_defect'" in w


def test_release_too_late_when_wave_started_or_done():
    for status in ('running', 'done', 'blocked'):
        with Env(rows={'from mesh_rework_requests': [['41', status]], 'join mesh_generations': [['0']]}) as e:
            assert S.apply_review(mark(31, reason='release_requested')) == 'too_late', status
            assert "status='cancelled'" not in '\n'.join(e.writes()), status


def test_release_too_late_when_new_generation_exists():
    with Env(rows={'from mesh_rework_requests': [['41', 'queued']], 'join mesh_generations': [['1']]}) as e:
        assert S.apply_review(mark(32, reason='release_requested')) == 'too_late'
        assert "status='cancelled'" not in '\n'.join(e.writes())


def test_release_repeat_after_failure_is_harmless():
    with Env(rows={'from mesh_rework_requests': [['41', 'cancelled']], 'join mesh_generations': [['0']]}) as e:
        assert S.apply_review(mark(33, reason='release_requested')) == 'cancelled'
        assert "status='cancelled'" not in '\n'.join(e.writes()), 'второй раз откат не повторяем'


def test_release_without_request_is_too_late_not_cancelled():
    with Env() as e:
        assert S.apply_review(mark(34, reason='release_requested')) == 'too_late'


def test_pull_marks_posts_ack_and_rebinds_only_on_cancel():
    feed = {'marks': [mark(40, reason='release_requested')]}
    with Env(rows={'from mesh_rework_requests': [['41', 'queued']], 'join mesh_generations': [['0']]}, feed=feed) as e:
        n, _ = quiet(S.pull_marks)
        assert n == 1 and S._cursor(S.MARKS_CURSOR) == 40
        assert e.posted == [{'acks': [{'sku': 'm:1', 'reworkStatus': 'cancelled'}]}]
        assert e.bound == [1]
    with Env(rows={'from mesh_rework_requests': [['41', 'running']], 'join mesh_generations': [['0']]}, feed={'marks': [mark(41, reason='release_requested')]}) as e:
        quiet(S.pull_marks)
        assert e.posted[0]['acks'][0]['reworkStatus'] == 'too_late' and e.bound == []


# ---- 5. выключатель и проба
def test_disabled_makes_no_requests():
    with Env(enabled=False, feed={'marks': [mark(50)]}) as e:
        n, _ = quiet(S.pull_marks)
        assert n == 0 and e.api_calls == [] and e.sql == [] and S._cursor(S.MARKS_CURSOR) == 0


def test_proba_prints_but_writes_nothing():
    with Env(enabled=False, feed={'marks': [mark(51), mark(52, wasBad=True), mark(53, mark='bad')]}) as e:
        n, out = quiet(S.pull_marks, True)
        assert n == 3 and 'проверен' in out and 'не брак' in out
        assert e.sql == [] and e.posted == [] and S._cursor(S.MARKS_CURSOR) == 0


# ---- 6. курсор — после применения
def test_cursor_stays_when_apply_fails():
    with Env(feed={'marks': [mark(60), mark(61)]}, fail_on='owner_review=') as e:
        try:
            quiet(S.pull_marks)
            raised = False
        except RuntimeError:
            raised = True
        assert raised and S._cursor(S.MARKS_CURSOR) == 0, 'курсор не двигаем после сбоя'


def test_cursor_moves_per_mark():
    with Env(feed={'marks': [mark(70), mark(71), mark(72)]}) as e:
        n, _ = quiet(S.pull_marks)
        assert n == 3 and S._cursor(S.MARKS_CURSOR) == 72
        assert len([s for s in e.writes() if 'owner_review=' in s]) == 3


def test_tick_runs_pull_marks_step():
    names = []
    import inspect
    src = inspect.getsource(S.tick)
    assert 'pull_marks' in src
    assert src.index('pull_cancellations') < src.index('pull_marks')


if __name__ == '__main__':
    bad = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('  ✓', name)
            except AssertionError as e:
                bad += 1
                print('  ✗', name, '—', e)
    print(f'mesh_audit_sync review: ошибок {bad}')
    sys.exit(1 if bad else 0)
