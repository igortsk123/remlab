"""Отметки владельца /try → журнал владельца (T-try-etazhi-1): строка журнала, синхронизация без дублей, воркер при etazhi (причина паузы в claim,
сбор отметок, только версия «стены»). Сервер и журнал — подделки во временной папке; настоящий журнал не трогается."""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import conveyor  # noqa: E402
import owner_marks as om  # noqa: E402
import worker as wk  # noqa: E402

MARK = {'id': 7, 'jobId': 'AbCdEfGhIjKlMnOpQrStUv', 'mark': 'fix', 'comment': 'Кухня\nслита с коридором,  дверь не там', 'createdAt': '2026-11-28T21:05:00.000Z',
        'sheetSha': '0123456789abcdef', 'reader': 'etazhi', 'snapshot': '20261128-0400', 'snapshotSha': 'c' * 64, 'verdict': 'fix',
        'rules': [{'code': 'П3', 'text': 'у комнаты нет входа'}, {'code': 'П7', 'text': 'площадь не сходится'}]}


def test_journal_line_has_everything_the_brief_asks():
    r = om.journal_line(MARK, 'tg-remlab', '555')
    assert (r['t'], r['bot'], r['chat'], r['user'], r['tip']) == ('msg', 'tg-remlab', '555', 'igor', 'otmetka-try')
    assert r['id'] == om.NUMBER_BASE + 7 and r['id'] > 1_000_000                     # Telegram-номера (тысячи) не пересекаются
    assert r['zadanie'] == MARK['jobId'] and r['list_sha'] == '0123456789abcdef' and r['chitatel'] == 'etazhi'
    assert r['snimok'] == '20261128-0400' and r['snimok_sha'] == 'c' * 64 and r['ishod'] == 'fix' and r['pravila'] == ['П3', 'П7']
    assert r['knopka'] == 'нужна правка' and r['kommentarij'] == MARK['comment'] and r['vremya'] == MARK['createdAt'] and r['ts'] == MARK['createdAt']
    assert len(r['nachalo']) <= om.NACHALO and r['nachalo'].startswith('/try AbCdEf') and 'нужна правка' in r['nachalo']
    assert om.journal_line({**MARK, 'mark': 'build', 'comment': ''})['knopka'] == 'можно строить'


def test_sync_writes_once_acks_and_skips_duplicates(tmp_path):
    j = tmp_path / 'journal.jsonl'
    j.write_text(json.dumps({'t': 'msg', 'bot': 'tg-remlab', 'id': 4242, 'chat': '777', 'user': 'igor', 'tip': 'text', 'nachalo': 'привет'}) + '\n', encoding='utf-8')
    acks = []
    get = lambda: [MARK, {**MARK, 'id': 8, 'mark': 'build', 'comment': ''}]            # noqa: E731
    post = lambda ids: acks.append(ids) or 200                                          # noqa: E731
    assert om.sync(get, post, j, 'tg-remlab') == 2
    rows = [json.loads(x) for x in j.read_text(encoding='utf-8').splitlines()]
    assert [r['id'] for r in rows] == [4242, om.NUMBER_BASE + 7, om.NUMBER_BASE + 8] and rows[1]['chat'] == '777'   # чат — по прежней строке бота
    assert acks == [[7, 8]]
    assert om.sync(get, post, j, 'tg-remlab') == 0                                      # подтверждение потерялось → пришло снова: дубля нет
    assert len(j.read_text(encoding='utf-8').splitlines()) == 3 and acks[-1] == [7, 8]   # а подтверждение — повторяется
    assert om.sync(lambda: None, post, j, 'tg-remlab') == 0 and om.sync(lambda: [], post, j, 'tg-remlab') == 0


def test_learn_line_has_record_number_and_faktura():
    """С1/Э4: «Комментарий для обучения» (learn) — строка журнала с номером записи прогона и папкой фактуры; нет номера — None, строка всё равно пишется."""
    r = om.journal_line({**MARK, 'mark': 'learn', 'comment': 'на кухне два окна', 'traceRunId': 2381}, 'tg-remlab', '555')
    assert r['knopka'] == 'комментарий для обучения' and 'комментарий для обучения' in r['nachalo'] and r['kommentarij'] == 'на кухне два окна'
    assert r['zapis'] == '2381' and r['faktura'] == '~/remlab-logs/try-faktura/AbCdEfGhIjKlMnOpQrStUv/'
    assert r['tip'] == 'otmetka-try' and r['id'] == om.NUMBER_BASE + 7                 # тот же путь в журнал и напоминание, что у прежних кнопок
    r0 = om.journal_line({**MARK, 'mark': 'learn', 'comment': 'x'})
    assert r0['zapis'] is None and r0['faktura'].endswith('/AbCdEfGhIjKlMnOpQrStUv/')
    assert om.journal_line({**MARK, 'traceRunId': None})['zapis'] is None


def test_sync_mixed_old_and_learn_marks(tmp_path):
    """Прежние отметки (build/fix) и learn в одной выдаче: все три в журнал, все подтверждены — выдача старых видов не падает."""
    j = tmp_path / 'journal.jsonl'
    acks = []
    marks = [MARK, {**MARK, 'id': 8, 'mark': 'build', 'comment': ''}, {**MARK, 'id': 9, 'mark': 'learn', 'comment': 'дверь не там', 'traceRunId': 77}]
    assert om.sync(lambda: marks, lambda ids: acks.append(ids) or 200, j, 'tg-remlab') == 3
    rows = [json.loads(x) for x in j.read_text(encoding='utf-8').splitlines()]
    assert [r['knopka'] for r in rows] == ['нужна правка', 'можно строить', 'комментарий для обучения']
    assert rows[2]['zapis'] == '77' and acks == [[7, 8, 9]]


def test_sync_unwritable_journal_is_not_acked(tmp_path):
    blocker = tmp_path / 'file'
    blocker.write_text('x', encoding='utf-8')                                           # «папка» журнала — файл: дописать нельзя
    acks, msgs = [], []
    assert om.sync(lambda: [MARK], lambda ids: acks.append(ids) or 200, blocker / 'j.jsonl', 'tg-remlab', log=msgs.append) == 0
    assert acks == [] and msgs and 'придёт снова' in msgs[0]


class FakeApi:
    def __init__(self, marks=None):
        self.calls, self.marks = [], marks or []

    def call(self, method, path, body=None, **kw):
        self.calls.append((method, path, body))
        if path == '/api/trial/worker/marks':
            return (200, {'ok': True, 'marks': self.marks}) if method == 'GET' else (200, {'ok': True})
        if path == '/api/trial/worker/claim':
            return 200, {'ok': True, 'job': None}
        return 404, None


def test_worker_syncs_marks_only_for_etazhi_and_not_too_often(tmp_path, monkeypatch):
    j = tmp_path / 'journal.jsonl'
    monkeypatch.setenv('OWNER_JOURNAL', str(j))
    leg = wk.Worker(wk.Cfg(base=tmp_path), api=FakeApi([MARK]))
    assert leg.sync_marks() == 0 and leg.api.calls == []                                # прежний путь: сеть не трогаем
    api = FakeApi([MARK])
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=api)
    t = time.time()
    assert w.sync_marks(now=t) == 1 and ('POST', '/api/trial/worker/marks', {'ids': [7]}) in api.calls
    n = len(api.calls)
    assert w.sync_marks(now=t + 5) == 0 and len(api.calls) == n                         # не чаще раза в 30 с
    assert w.sync_marks(now=t + 31) == 0                                                # уже в журнале: дубля нет
    assert len(j.read_text(encoding='utf-8').splitlines()) == 1


def test_claim_carries_pause_reason(tmp_path, monkeypatch):
    api = FakeApi()
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False, poll_s=0.01), api=api, waiting=lambda: 0)
    monkeypatch.setattr(w, 'breaker', lambda: 'etazhi_queue_busy: потолок прогонов за сутки: 10 из 10')
    monkeypatch.setattr(w, 'janitor', lambda *a, **k: [])
    w.loop(max_iter=1)
    claim = next(b for m, p, b in api.calls if p == '/api/trial/worker/claim')
    assert claim['paused'] is True and claim['pauseReason'].startswith('etazhi_queue_busy: потолок')
    # при etazhi из пересборок — только правка окон и дверей владельца (С4, `etazhi_edit.py`): ни текста, ни «перечитать»
    assert claim['rebuilds'] is True and claim['edit'] is True and 'listing' not in claim and 'reparse' not in claim
    api.calls.clear()
    monkeypatch.setattr(w, 'breaker', lambda: None)
    w.loop(max_iter=1)
    assert 'pauseReason' not in next(b for m, p, b in api.calls if p == '/api/trial/worker/claim')


class StepProbe(conveyor.Conveyor):
    def __init__(self, cur):                                                            # без воркера: только то, что читает walls_only
        self.cur, self.stopped, self.timings, self.steps = cur, None, {}, []

    def log(self, msg):
        pass

    def step(self, tag, scene, parts, fallback, publish=True):
        self.steps.append((tag, scene, parts, publish))
        return scene, parts


def test_walls_only_builds_one_version_and_no_furniture_stages():
    cv = StepProbe({'trial': {'complete': True}})
    assert cv.walls_only() == 'result'
    assert cv.steps == [('v1-walls', None, None, True)]                                 # ни гостиной, ни спален, ни v3
    none = StepProbe(None)
    assert none.walls_only() == 'result' and none.steps == [('v1-walls', None, None, True)]   # стен нет — задание закрывается без версии
    lost = StepProbe({'trial': {}})
    lost.stopped = 'lost'
    assert lost.walls_only() == 'lost'
