"""«Подтвердить планировку» → мебель на пути Этажей (T-try-mebel-etazhi; владелец TG 2362, совет 101): воркер `TRIAL_READER=etazhi` против
поддельного прода и поддельных стадий из `test_worker.py` (тот же контракт ручек и командной строки; сети, агента и платного нет).

* подтверждение (`confirm`) → стадии гостиной и спален и ОДНА итоговая версия с мебелью; ход «N из M» — гостиная и спальни (`progress.json` → пульс);
* комнаты, что ждут проверки размера, обставляются «как есть» (`approx_consent`) — человек подтвердил план;
* контроли: без подтверждения (правка окон/комнат) — без мебели; `TRIAL_ETAZHI_FURNISH=0` — подтверждение как правка, версия та же байт в байт;
  пустое подтверждение при выключенной настройке — `no_match`; первый проход etazhi мебели не строит; фото тура на пути Этажей не греется."""
import json

import pytest

from test_worker import JID, RID, _boxed, _edit, _edit_rebuild, mk, prod  # noqa: F401 — фикстуры prod/mk поддельного прода
import worker as wk


def _wd(tmp_path):
    return next((tmp_path / 'trial' / JID).glob('r1-*'))


def _rooms(bundle):
    return {r['id']: r['furniture_state'] for r in bundle['apartment_rooms']}


@pytest.fixture
def tur(monkeypatch):
    """Крючки фото тура включены (`TRIAL_TOUR_WARM=1`), модуль — подделка: что воркер позвал."""
    calls = []

    class RT:
        @staticmethod
        def begin(jid, py, log=None):
            calls.append(('begin', jid))

        @staticmethod
        def publish(jid, data, tag, log=None):
            calls.append(('publish', tag))

        @staticmethod
        def finish(jid):
            calls.append(('finish', jid))

    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    monkeypatch.setattr(wk.Worker, '_tour_mod', lambda self: RT)
    return calls


def test_confirm_etazhi_furnishes_living_and_bedrooms_one_version(prod, mk, tmp_path, tur):
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and prod.by('/api/trial/worker/rebuild/fail') == []
    assert len(prod.by('/api/trial/worker/rebuild/publish')) == 1 and len(prod.bundles) == 1
    data = prod.bundles[0]['data']
    assert data['cams'] is True and _rooms(data) == {'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'ready', 'bedroom-2': 'ready'}
    assert (tmp_path / 'scenes' / JID / 'living-runs').read_text() == '1'
    prog = json.loads((_wd(tmp_path) / 'progress.json').read_text())
    assert prog == {'rooms': {'living': 'ready', 'bedroom-1': 'ready', 'bedroom-2': 'ready'}, 'done': 3, 'total': 3}
    beats = [h['progress'] for h in prod.by('/api/trial/worker/rebuild/heartbeat') if 'progress' in h]
    assert beats and all(b['total'] == 3 for b in beats)                 # «Расставляем мебель · N из 3» — серверу пульсом
    t = prod.by('/api/trial/worker/rebuild/publish')[0]['timings']
    assert {'living_s', 'bedrooms_s', 'publish_s'} <= set(t)            # минуты на задание — в замерах публикации
    assert tur == []                                                     # фото тура на пути Этажей не греется и не ставится


def test_confirm_etazhi_furnishes_rooms_awaiting_size_check(prod, mk, tmp_path):
    """Масштаб «не подтверждён», гостиная ждёт проверки размера: подтверждение плана = согласие «как есть» — гостиная обставлена."""
    res = _boxed()
    res['scale'] = {'status': 'not_verified'}
    res['panels'][0]['rooms'][0]['flags'] = ['dims_mismatch']
    _edit_rebuild(prod, [], confirm=True, result=res)
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and _rooms(prod.bundles[0]['data'])['living'] == 'ready'
    r1 = json.loads((_wd(tmp_path) / 'result-consent.json').read_text())['panels'][0]['rooms'][0]
    assert 'approx_consent' in r1['flags']


def test_etazhi_edit_without_confirm_no_furniture(prod, mk, tmp_path):
    """−контроль: правка комнаты/окна без «Подтвердить» — одна версия «стены и проёмы», стадий мебели нет."""
    _edit_rebuild(prod, [_edit('b2', 450, 300)])
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and len(prod.bundles) == 1
    assert not (tmp_path / 'scenes' / JID / 'living-runs').exists() and not (_wd(tmp_path) / 'bedrooms-parts.json').exists()
    assert 'ready' not in _rooms(prod.bundles[0]['data']).values()


def test_furnish_off_confirm_is_byte_same_as_edit(prod, mk, tmp_path):
    """`TRIAL_ETAZHI_FURNISH=0`: подтверждение с правкой = прежняя правка байт в байт (одна версия «стены и проёмы»), мебели нет."""
    _edit_rebuild(prod, [_edit('b2', 450, 300)])
    mk(reader='etazhi', furnish=False).loop(max_iter=1)
    _edit_rebuild(prod, [_edit('b2', 450, 300)], confirm=True, leaseToken='S' * 32)
    w = mk(reader='etazhi', furnish=False, etazhi_furnish=False)
    w.loop(max_iter=1)
    assert len(prod.bundles) == 2
    assert [b['sha'] for b in prod.bundles][0] == prod.bundles[1]['sha']
    assert not (tmp_path / 'scenes' / JID / 'living-runs').exists()


def test_furnish_off_empty_confirm_no_match(prod, mk, tmp_path):
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_furnish=False)
    w.loop(max_iter=1)
    assert [f['code'] for f in prod.by('/api/trial/worker/rebuild/fail')] == ['no_match'] and prod.bundles == []
    assert not (tmp_path / 'scenes' / JID / 'living-runs').exists()


def test_legacy_edit_still_warms_tour(prod, mk, tur):
    """+контроль крючков: старый путь — как был (машина фото греется на пересборку)."""
    _edit_rebuild(prod, [_edit('b2', 450, 300)])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and ('begin', JID) in tur and ('finish', JID) in tur


def test_cfg_etazhi_furnish_env():
    base = {'TRIAL_READER': 'etazhi'}
    c = wk.Cfg.from_env(base)
    assert c.etazhi_furnish is True and c.furnish is False            # первый проход — только стены, подтверждение — с мебелью
    assert wk.Cfg.from_env({**base, 'TRIAL_ETAZHI_FURNISH': '0'}).etazhi_furnish is False
    assert wk.Cfg.from_env({**base, 'TRIAL_ETAZHI_FURNISH': '1'}).etazhi_furnish is True
    assert wk.Cfg.from_env({}).furnish is True                         # старый путь не меняется
