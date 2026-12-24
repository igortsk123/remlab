"""Z120 шаг 4 (совет 23.12 § 5 п. 4): потолок ожидания мощности — часть воркера. Сайт закрыл задание по потолку (`failJob` → ответ ручки `fail`
`{status: "failed", potolok: "ozhidanie", minut}`) → воркер пишет тревогу директору: строка в журнал тревог и вставка в окно (здесь выключена).
Обычный возврат «в очередь» и прочие коды — без тревоги. Сервер — `tests/unit/_trial-ozhidanie-db.ts` (настоящий Postgres)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import worker as wk  # noqa: E402

JID = 'J' * 22
LEASE = {'id': JID, 'attempt': 1, 'leaseToken': 'L' * 32}


class Api:
    def __init__(self, telo, st=200):
        self.telo, self.st, self.calls = telo, st, []

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        return self.st, self.telo


@pytest.fixture
def jr(tmp_path, monkeypatch):
    monkeypatch.setenv('TRIAL_TREVOGA_FILE', str(tmp_path / 'trevogi.log'))
    monkeypatch.setenv('TRIAL_TREVOGA_OKNO', '0')                      # в окно директора не вставляем — только журнал
    return tmp_path / 'trevogi.log'


def _fail(tmp_path, api, code='waiting_capacity', detail='лимит подписки: все учётки на нуле'):
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=api)
    w.fail(LEASE, tmp_path, code, True, detail)
    th = getattr(w, 'trevoga_thread', None)
    if th:
        th.join(10)
    return w


def test_potolok_ozhidaniya_trevoga_direktoru_s_prichinoj(tmp_path, jr):
    api = Api({'ok': True, 'status': 'failed', 'potolok': 'ozhidanie', 'minut': 30})
    w = _fail(tmp_path, api)
    assert [c[1] for c in api.calls] == ['/api/trial/worker/fail'] and api.calls[0][2]['code'] == 'waiting_capacity'
    lines = jr.read_text(encoding='utf-8').splitlines()
    assert len(lines) == 1 and 'ТРЕВОГА /try' in lines[0] and JID in lines[0] and 'дольше 30 мин' in lines[0]
    assert 'Причина ожидания: лимит подписки: все учётки на нуле' in lines[0]
    assert w.trevoga_thread is not None


@pytest.mark.parametrize('telo, code, st', [
    ({'ok': True, 'status': 'queued'}, 'waiting_capacity', 200),                              # обычный возврат в очередь
    ({'ok': True, 'status': 'failed'}, 'pipeline_error', 200),                                 # прочий сбой
    ({'ok': True, 'status': 'failed', 'potolok': 'ozhidanie', 'minut': 30}, 'pipeline_error', 200),   # метка не к своему коду — не верим
    ({'error': 'lease_lost'}, 'waiting_capacity', 409),
])
def test_bez_potolka_trevogi_net(tmp_path, jr, telo, code, st):
    w = _fail(tmp_path, Api(telo, st), code=code)
    assert not jr.exists() and getattr(w, 'trevoga_thread', None) is None


def test_starye_podmeny_post_bez_otveta_ne_lomayutsya(tmp_path, jr):
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=object())
    posts = []
    w._post = lambda path, body, tries=5, **kw: posts.append(path) or 200            # подмена не кладёт тело ответа — тревоги нет, падения нет
    w.fail(LEASE, tmp_path, 'waiting_capacity', True, 'позже')
    assert posts == ['/api/trial/worker/fail'] and not jr.exists()
