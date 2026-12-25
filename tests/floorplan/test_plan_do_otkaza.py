"""Z120 (план устойчивости /try, слабое место 3): сбой 3D не мешает планировке.

Воркер шлёт план агента на сервер ДО отказа задания (`plan_do_otkaza`) — страница отказа тогда покажет «Посмотреть планировку».
Плана нет (упало на чтении листа) — ничего; «вернуть в очередь» (`waiting_capacity`) — не отказ, плана не шлём; сбой отправки
отказ не прячет.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
sys.path.insert(2, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402,F401 — `pipeline` листа (floorplan) ДО остальных: `tools/scout/pipeline.py` того же имени исполняет прогон при импорте
import worker as wk  # noqa: E402
import test_worker as TW  # noqa: E402
from test_worker import mk, prod  # noqa: E402,F401 — фикстуры

JID = TW.JID


def _plan_on_disk(w, wd):
    p = w.plan_file(wd, JID)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({'units': 'm', 'levels': []}))


def test_plan_do_otkaza_sends_existing_plan_only_for_etazhi(tmp_path):
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=object())
    got = []
    w._post = lambda path, body, tries=5, **kw: got.append(path) or 200
    wd = tmp_path / 'wd'
    w.plan_do_otkaza(JID, wd, True)
    assert got == []                                                   # плана ещё нет (упало на чтении листа) — ничего не шлём
    _plan_on_disk(w, wd)
    w.plan_do_otkaza(JID, wd, False)
    assert got == []                                                   # не путь Этажей — не шлём
    w.plan_do_otkaza(JID, wd, True)
    assert got == [f'/api/trial/worker/{JID}/plan']


def test_plan_do_otkaza_never_hides_the_failure(tmp_path):
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=object())
    wd = tmp_path / 'wd'
    _plan_on_disk(w, wd)

    def boom(*a, **k):
        raise OSError('нет сети')
    w._post = boom
    w.plan_do_otkaza(JID, wd, True)                                    # сбой отправки — только журнал, исключение наружу не выходит


@pytest.mark.parametrize('mode,extra,sent', [('crash', {}, 1), ('no_plan', {}, 1), ('capacity', {}, 0), ('slow', {'job_timeout_s': 1.0}, 1)])
def test_plan_sent_before_every_failure_but_waiting_capacity(prod, mk, monkeypatch, mode, extra, sent):
    """Упал, ошибка конвейера, срок — план идёт перед отказом; «вернуть в очередь» — нет (это не отказ)."""
    prod.add_job()
    w = mk(mode, **extra)
    calls = []
    monkeypatch.setattr(w, 'plan_do_otkaza', lambda jid, wd, etazhi: calls.append(jid))
    w.loop(max_iter=1)
    assert len(prod.by('/api/trial/worker/fail')) == 1 and len(calls) == sent
