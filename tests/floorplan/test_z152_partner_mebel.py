"""Z152 (владелец TG 6329): задание партнёра API = планировка → 3D-тур с расставленной мебелью; суточного потолка нет.

* `TRIAL_PARTNER_MEBEL=1` у воркера партнёров включает мебель сразу после «стен» (нужны etazhi и режим 2); без флага — как было (мебель партнёру выключена, прод не меняется);
* мебель не вышла (версию не приняли / сборщик отказал / в версии нет комнат с мебелью) → `cv.mebel_prinyata` = False; вышла → True; мебель не пробовали → None;
* воркер шлёт серверу `furniture` ТОЛЬКО когда пробовал мебель у партнёра (иначе тело результата прежнее);
* воркер партнёров не держится за суточные 100 прогонов /try: свой счёт в `partner-runs`, `bez_potolka` в воротах, статуса потолка и тревоги 90 % у него нет."""
import json
from pathlib import Path

import pytest

from test_worker import JID, mk, prod  # noqa: F401 — фикстуры поддельного прода
import conveyor
import try_etazhi as te
import worker as wk

LEASE = {'id': JID, 'attempt': 1, 'leaseToken': 'L' * 32}
ENV = {'TRIAL_READER': 'etazhi', 'TRIAL_ETAZHI_FURNISH': '2', 'TRIAL_WORKER_LANE': 'partner', 'TRIAL_WORKER_ID': 'papi-t'}


def _cv(prod, mk, tmp_path, **cfg):
    prod.lease = dict(LEASE)
    w = mk(reader='etazhi', furnish=False, **cfg)
    wd = tmp_path / 'wd'
    wd.mkdir(parents=True)
    res = wd / 'result.json'
    res.write_text(json.dumps({'version': 1, 'units': 'cm', 'panels': [{'id': 'p0', 'rooms': [
        {'id': 'r1', 'kind': 'living', 'flags': []}, {'id': 'k1', 'kind': 'kitchen', 'flags': []}]}]}))
    plan = wd / 'plan-agent.json'
    plan.write_text(json.dumps({'levels': [], 'units': 'cm'}))
    return w, conveyor.Conveyor(w, dict(LEASE), wd, wk.Heartbeat(w, dict(LEASE), wd), res), plan


# ── включение ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_partner_mebel_off_by_default_prod_unchanged():
    c = wk.Cfg.from_env(dict(ENV))
    assert (c.lane, c.fon_mebel, c.partner_mebel) == ('partner', False, False)           # без флага мебели партнёру нет — как на main


def test_partner_mebel_flag_turns_furniture_on_only_for_partner_lane():
    c = wk.Cfg.from_env({**ENV, 'TRIAL_PARTNER_MEBEL': '1'})
    assert (c.lane, c.fon_mebel, c.partner_mebel, c.etazhi_nejroset) == ('partner', True, True, True)
    t = wk.Cfg.from_env({'TRIAL_READER': 'etazhi', 'TRIAL_ETAZHI_FURNISH': '2', 'TRIAL_PARTNER_MEBEL': '1'})   # воркер /try флагом не трогаем
    assert (t.lane, t.partner_mebel) == ('try', False) and t.fon_mebel is True            # его мебель — по файлу выключателей, как раньше


def test_partner_mebel_flag_needs_mode_2_and_etazhi():
    for bad in ({'TRIAL_ETAZHI_FURNISH': '1'}, {'TRIAL_ETAZHI_FURNISH': '0'}, {'TRIAL_READER': 'legacy'}):
        with pytest.raises(ValueError):
            wk.Cfg.from_env({**ENV, **bad, 'TRIAL_PARTNER_MEBEL': '1'})


# ── признак «мебель в туре» ──────────────────────────────────────────────────────────────────────────────────────────────

def test_mebel_prinyata_true_when_furnished_version_accepted(prod, mk, tmp_path):
    w, cv, plan = _cv(prod, mk, tmp_path)
    assert cv.mebel_prinyata is None                                                      # не пробовали
    assert cv.walls_only(plan) == 'result' and cv.mebel_prinyata is True


def test_mebel_prinyata_false_when_server_rejects_builder_refuses_or_rooms_empty(prod, mk, tmp_path, monkeypatch):
    w, cv, plan = _cv(prod, mk, tmp_path)
    real = w.post_json
    calls = []

    def post(path, body, tries=5):
        calls.append(path)
        return (422, {'ok': False, 'error': 'ready_without_items'}) if len(calls) == 2 else real(path, body, tries)
    w.post_json = post
    assert cv.walls_only(plan) == 'result' and cv.mebel_prinyata is False                 # сервер не принял версию с мебелью — остались стены

    monkeypatch.setenv('FAKE_OPUS', 'refuse')
    prod.bundles.clear()
    w2, cv2, plan2 = _cv(prod, mk, tmp_path / 'b')
    assert cv2.walls_only(plan2) == 'result' and cv2.mebel_prinyata is False              # сборщик отказал

    monkeypatch.setenv('FAKE_OPUS', 'empty')
    prod.bundles.clear()
    w3, cv3, plan3 = _cv(prod, mk, tmp_path / 'c')
    assert cv3.walls_only(plan3) == 'result' and cv3.mebel_prinyata is False              # версия принята, но ни одной комнаты с мебелью


def test_mebel_prinyata_none_when_furniture_not_tried(prod, mk, tmp_path):
    w, cv, plan = _cv(prod, mk, tmp_path)
    assert cv.walls_only() == 'result' and cv.mebel_prinyata is None                      # плана нет — мебель и не пробовали


def test_est_mebel_rule():
    est = conveyor.Conveyor.est_mebel
    assert est(None) is False and est({}) is False and est({'apartment_rooms': []}) is False
    assert est({'apartment_rooms': [{'furniture_outcome': 'empty', 'furniture_state': 'ready'}]}) is False
    assert est({'apartment_rooms': [{'furniture_outcome': 'furnished'}]}) is True
    assert est({'apartment_rooms': [{'furniture_state': 'ready'}]}) is True               # поля исхода нет — по состоянию
    assert est({'apartment_rooms': [{'furniture_state': 'pending'}]}) is False


# ── что уходит серверу ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_result_body_carries_furniture_only_when_partner_tried(prod, mk, tmp_path):
    prod.lease = dict(LEASE)
    w = mk(reader='etazhi', furnish=False)
    wd = tmp_path / 'wd'
    wd.mkdir()
    res = {'version': 1, 'units': 'cm', 'panels': []}
    w.result(dict(LEASE), wd, res)
    w.result(dict(LEASE), wd, res, False)
    w.result(dict(LEASE), wd, res, True)
    bodies = prod.by('/api/trial/worker/result')
    assert 'furniture' not in bodies[0]                                                   # воркер /try и прежний путь — тело как было
    assert bodies[1]['furniture'] is False and bodies[2]['furniture'] is True


# ── потолок ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

NOW = 1_800_000_000.0
FREE = lambda: (1, int(NOW) + 100, 1, int(NOW) + 100)  # noqa: E731 — окно подписки далеко от порога


def test_queue_busy_bez_potolka_ignores_day_cap_only(tmp_path):
    for i in range(5):
        te.record_run(tmp_path, f'J{i}', NOW - 100 + i)
    env = {'TRIAL_ETAZHI_DAY_CAP': '5'}
    assert te.queue_busy(tmp_path, env=env, now=NOW, numbers=FREE).startswith('потолок прогонов за сутки')   # /try — как было
    assert te.queue_busy(tmp_path, env=env, now=NOW, numbers=FREE, bez_potolka=True) is None                 # партнёр — потолка нет


def test_queue_busy_bez_potolka_keeps_five_hour_window(tmp_path, monkeypatch):
    monkeypatch.setattr(te, 'five_pause', lambda env=None: 80)
    monkeypatch.setattr(te, 'bez_uchetok', lambda env=None: False)
    why = te.queue_busy(tmp_path, env={}, now=NOW, numbers=lambda: (95, int(NOW) + 600, 1, int(NOW) + 100), bez_potolka=True)
    assert why and 'пятичасовое окно' in why                                              # защита учёток подписки остаётся


def test_partner_worker_has_own_runs_dir_and_no_cap_in_gate(prod, mk, tmp_path, monkeypatch):
    seen = []

    def spy(base, env=None, now=None, numbers=None, pending=(), bez_potolka=False):
        seen.append((Path(base), bez_potolka))
        return None
    monkeypatch.setattr(te, 'queue_busy', spy)
    wp = mk(reader='etazhi', lane='partner', worker_id='papi-t')
    wt = mk(reader='etazhi')
    assert wp.runs_base() == wp.cfg.base / 'partner-runs' and wt.runs_base() == wt.cfg.base
    assert wp.etazhi_busy(now=NOW) is None and wt.etazhi_busy(now=NOW) is None
    assert seen == [(wp.cfg.base / 'partner-runs', True), (wt.cfg.base, False)]


def test_partner_worker_writes_no_potolok_status(prod, mk, tmp_path):
    wp = mk(reader='etazhi', lane='partner', worker_id='papi-t')
    wp.potolok_tick(now=NOW)
    assert not (wp.cfg.base / 'etazhi-potolok.json').exists() and not (wp.cfg.base / 'partner-runs' / 'etazhi-potolok.json').exists()
