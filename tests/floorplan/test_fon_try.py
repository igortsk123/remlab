"""Z30 Ф1 — «фоновая сборка 3D» /try: сразу после версии «стены» воркер собирает и публикует вторую — с мебелью по ответу нейросети
(`etazhi/rules/fon-try.json → mebel_srazu`, план советника plan-fon-try-07; владелец TG 6161/6163). Воркер — против поддельного прода и поддельных
стадий из `test_worker.py` (`FAKE_OPUS` — подделка `opus_mebel_tur.py`); сети, агента и платного нет.

* вкл: две версии — «стены» (без сборщика нейросети), потом с мебелью (`opus`, план агента); пересборки/подтверждения в проде НЕТ (ворота клиента их не видят);
* сбой не ухудшает прежний путь: сервер не принял вторую версию / сборщик отказал → одна версия «стены», `last` — она, задание закрывается как раньше;
* выкл (умолчание), нет режима 2 или плана — ровно как было: одна версия «стены»; выключатели в поставляемом файле — все выкл."""
import json
from pathlib import Path

import pytest

from test_worker import JID, mk, prod  # noqa: F401 — фикстуры поддельного прода
import conveyor
import worker as wk

LEASE = {'id': JID, 'attempt': 1, 'leaseToken': 'L' * 32}


def _cv(prod, mk, tmp_path, **cfg):
    prod.lease = dict(LEASE)
    w = mk(reader='etazhi', furnish=False, **cfg)
    wd = tmp_path / 'wd'
    wd.mkdir()
    res = wd / 'result.json'
    res.write_text(json.dumps({'version': 1, 'units': 'cm', 'panels': [{'id': 'p0', 'rooms': [
        {'id': 'r1', 'kind': 'living', 'flags': []}, {'id': 'k1', 'kind': 'kitchen', 'flags': []}]}]}))
    plan = wd / 'plan-agent.json'
    plan.write_text(json.dumps({'levels': [], 'units': 'cm'}))
    return w, conveyor.Conveyor(w, dict(LEASE), wd, wk.Heartbeat(w, dict(LEASE), wd), res), plan


def test_fon_on_publishes_walls_then_furnished_version(prod, mk, tmp_path):
    w, cv, plan = _cv(prod, mk, tmp_path)
    assert cv.walls_only(plan) == 'result'
    assert len(prod.bundles) == 2
    walls, fon = prod.bundles[0]['data'], prod.bundles[1]['data']
    assert 'opus' not in walls                                              # первая — прежняя версия «стены», сборщик нейросети не звался
    assert fon['opus']['plan'] == 'plan-agent.json' and '--walls-only' not in fon['opus']['argv']
    assert {r['furniture_state'] for r in fon['apartment_rooms'] if r['kind'] == 'living'} == {'ready'}
    assert cv.last is not None and cv.last['opus']                          # `done` задания — по версии с мебелью
    assert prod.by('/api/trial/worker/rebuild/publish') == [] and prod.by('/api/trial/worker/rebuild/fail') == []   # это НЕ подтверждение: пересборки нет
    assert 'fon_s' in cv.timings and cv.opus_plan is None                    # сборщик нейросети не «залип» для следующих шагов


def test_fon_server_rejects_second_version_keeps_walls(prod, mk, tmp_path):
    w, cv, plan = _cv(prod, mk, tmp_path)
    real = w.post_json
    calls = []

    def post(path, body, tries=5):
        calls.append(path)
        if len(calls) == 2:
            return 422, {'ok': False, 'error': 'ready_without_items'}      # как на живом 23:24: сервер не принял версию с мебелью
        return real(path, body, tries)
    w.post_json = post
    assert cv.walls_only(plan) == 'result'
    assert len(prod.bundles) == 1 and 'opus' not in prod.bundles[0]['data']
    assert cv.last is not None and 'opus' not in cv.last and cv.cur is not None and 'opus' not in cv.cur   # страница и «текущая» — стены


def test_fon_builder_refusal_keeps_walls(prod, mk, tmp_path, monkeypatch):
    monkeypatch.setenv('FAKE_OPUS', 'refuse')
    w, cv, plan = _cv(prod, mk, tmp_path)
    assert cv.walls_only(plan) == 'result'
    assert len(prod.bundles) == 1 and 'opus' not in prod.bundles[0]['data'] and cv.last is not None


def test_fon_lease_lost_during_furniture_stops(prod, mk, tmp_path):
    w, cv, plan = _cv(prod, mk, tmp_path)
    real = w.post_json
    calls = []

    def post(path, body, tries=5):
        calls.append(path)
        return (409, {'error': 'lease_lost'}) if len(calls) == 2 else real(path, body, tries)
    w.post_json = post
    assert cv.walls_only(plan) == 'lost'                                    # аренда потеряна — не «result»: воркер ничего больше не пишет


def test_fon_off_is_exactly_the_old_path(prod, mk, tmp_path):
    w, cv, plan = _cv(prod, mk, tmp_path)
    assert cv.walls_only() == 'result' and len(prod.bundles) == 1 and 'opus' not in prod.bundles[0]['data']


def test_worker_fon_plan_needs_switch_mode2_and_plan(prod, mk, tmp_path):
    prod.plan = {'levels': [], 'units': 'cm'}
    wd = tmp_path / 'w2'
    wd.mkdir()
    assert mk(reader='etazhi', furnish=False, etazhi_nejroset=True).fon_plan(JID, wd) is None                       # выключатель выкл
    assert mk(reader='etazhi', furnish=False, fon_mebel=True).fon_plan(JID, wd) is None                            # режим 2 не включён
    assert mk(reader='etazhi', furnish=False, fon_mebel=True, etazhi_nejroset=True, etazhi_furnish=False).fon_plan(JID, wd) is None
    got = mk(reader='etazhi', furnish=False, fon_mebel=True, etazhi_nejroset=True).fon_plan(JID, wd)
    assert got is not None and got.name == 'plan-agent.json'
    prod.plan = None
    assert mk(reader='etazhi', furnish=False, fon_mebel=True, etazhi_nejroset=True).fon_plan(JID, wd) is None      # плана агента нет


def test_switch_file_ships_all_off_and_reader_is_strict(tmp_path):
    shipped = json.loads(wk.FON_RULES.read_text(encoding='utf-8'))
    vkl = {"pereschet_po_sohranit", "foto_srazu", "mebel_srazu", "prefetch_srazu"}                                                                                # prefetch_srazu — Z177-ж (c1, контракт принят директором 28.12); включены владельцем 17.12: пересчёт TG 6357 №50, фото сразу TG 6356 №47, мебель сразу TG 6475 №49
    assert [k for k, v in shipped.items() if not k.startswith('_') and k not in vkl and v is not False] == []       # прочие — умолчание выкл
    assert all(shipped.get(k) is True for k in vkl)                                                                  # включённые — ровно true, не «true»/1
    assert wk.Cfg.from_env({'TRIAL_READER': 'etazhi'}).fon_mebel is True      # мебель сразу включена владельцем (TG 6475 №49): из файла выключателей
    f = tmp_path / 'r.json'
    for text, want in (('{"mebel_srazu": true}', True), ('{"mebel_srazu": "true"}', False), ('{"mebel_srazu": 1}', False),
                       ('{}', False), ('не json', False), ('[]', False)):
        f.write_text(text, encoding='utf-8')
        assert wk.fon_rule('mebel_srazu', f) is want, text
    assert wk.fon_rule('mebel_srazu', Path(tmp_path / 'нет.json')) is False
