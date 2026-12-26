"""Срок «вниз» (Z120): один крайний час вызова агента (TRIAL_OPUS_DO) знают учётки и API — tools/floorplan/srok_vniz.py.

Было: сроки вложены друг в друга без знания о соседях; первая учётка падала через 4 минуты — вторая и API начинали поздно, их убивал внешний срок.
Стало: следующую учётку не начинаем, если до часа мало (сразу API); срок потока API = min(srok_s, осталось − запас); осталось слишком мало — API не зовём."""
import json
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import api_opus as A  # noqa: E402
import srok_vniz as SV  # noqa: E402
import uchetki as U  # noqa: E402
from test_try_etazhi import make_snapshot, sheet  # noqa: E402,F401
import try_etazhi as te  # noqa: E402
from test_api_opus import KEY, argv, data, otvet  # noqa: E402
from test_uchetki import NOW, Fake, limit_event_out, ok_out, rules  # noqa: E402


def _spy(monkeypatch):
    """Срок потока API: интервал таймера и крайний час чтения потока (то, что видит сам вызов)."""
    seen = {}
    real_timer = threading.Timer
    monkeypatch.setattr(A.threading, 'Timer', lambda s, f, *a, **k: seen.update(timer=s) or real_timer(s, f, *a, **k))
    real_chitat = A.chitat_potok
    monkeypatch.setattr(A, 'chitat_potok', lambda resp, out, dl, *a, **k: seen.update(do=dl) or real_chitat(resp, out, dl, *a, **k))
    return seen


@pytest.fixture
def env(tmp_path):
    return {'TRIAL_API_DIR': str(tmp_path / 'traty'), 'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put'), 'TRIAL_OPUS_PUT': 'api', 'TRIAL_OPUS_ZADANIE': 'JOB1abcdefgh'}


# ── сам крайний час ─────────────────────────────────────────────────────────────────────────────

def test_ostalos_est_chas_net_chasa_i_musor():
    assert SV.ostalos({}, 100.0) is None and SV.ostalos({SV.ENV: ''}, 100.0) is None            # нет часа — срок не ограничиваем, как до Z120
    assert SV.ostalos({SV.ENV: '1000'}, 400.0) == 600.0
    assert SV.ostalos({SV.ENV: '1000'}, 1500.0) == 0.0                                           # просрочено — ноль, не минус
    for bad in ('abc', 'nan', 'inf', '-inf'):
        assert SV.ostalos({SV.ENV: bad}, 1.0) is None, bad


def test_env_agenta_chas_ravno_nachalo_plyus_srok():
    assert SV.env_agenta(600, 1000.0) == {SV.ENV: '1600.0'}
    assert SV.ostalos(SV.env_agenta(600, 1000.0), 1100.0) == 500.0


# ── учётки: следующую не начинаем, если времени мало ───────────────────────────────────────────────

def test_malo_vremeni_posle_pervoj_sleduyushchaya_uchetka_ne_zapuskaetsya():
    f = Fake({n: (1, 1, 1, 1) for n in 'abc'}, {'a': limit_event_out, 'b': lambda: ok_out('B'), 'c': ok_out})
    env = {SV.ENV: str(NOW + 100)}                                                                 # до часа 100 с < 180 (srok_min_uchetke_s)
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b', 'c'), srok_min_uchetke_s=180), env=env, run=f, now=NOW)
    assert [c[0] for c in f.calls] == ['a'], 'вторую учётку начинать нельзя'
    ev = json.loads(out.strip().splitlines()[-1])
    assert [t['itog'] for t in ev['popytki']] == ['limit', 'net_vremeni']
    assert 'осталось' in ev['popytki'][-1]['prichina']
    assert U.vse_otkazali(out)                                                                     # ни одна не ответила → потребитель уходит на API


def test_hvataet_vremeni_sleduyushchaya_uchetka_idet_kak_prezhde():
    f = Fake({n: (1, 1, 1, 1) for n in 'abc'}, {'a': limit_event_out, 'b': lambda: ok_out('ОТВЕТ-B'), 'c': ok_out})
    env = {SV.ENV: str(NOW + 400)}
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b', 'c'), srok_min_uchetke_s=180), env=env, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b'] and 'ОТВЕТ-B' in out


def test_pervaya_uchetka_zapuskaetsya_vsegda_dazhe_pri_maloj_porcii_vremeni():
    f = Fake({n: (1, 1, 1, 1) for n in 'ab'}, {'a': lambda: ok_out('A'), 'b': ok_out})
    env = {SV.ENV: str(NOW + 5)}                                                                   # срока почти нет, но первая — всегда
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b'), srok_min_uchetke_s=180), env=env, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a']


def test_bez_chasa_ili_bez_porogа_uchetki_idut_kak_prezhde():
    for env, kw in (({}, {'srok_min_uchetke_s': 180}), ({SV.ENV: str(NOW + 1)}, {})):             # нет часа / нет порога в правилах
        f = Fake({n: (1, 1, 1, 1) for n in 'abc'}, {'a': limit_event_out, 'b': lambda: ok_out('B'), 'c': ok_out})
        rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b', 'c'), **kw), env=env, run=f, now=NOW)
        assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b'], (env, kw)


def test_ostalos_v_uchetki_uchityvaet_now_vyzova():
    assert U._ostalos({SV.ENV: '500'}, 200.0) == 300.0 and U._ostalos({}, 200.0) is None


def test_pravila_uchetok_zadayut_porog_chteniya():
    r = json.loads((Path(U.HERE) / 'rules' / 'uchetki.json').read_text(encoding='utf-8'))
    assert r['srok_min_uchetke_s'] >= 120                                                          # чтение листа идёт минуты: короче двух минут не начинать


# ── API: срок потока = min(srok_s, осталось − запас) ───────────────────────────────────────────

def test_api_bez_chasa_zhivet_polnyj_srok(env, monkeypatch):
    seen = _spy(monkeypatch)
    rc, out, _ = A.vyzov(argv(), data(), env, lambda req, timeout: otvet(), lambda: KEY)
    assert rc == 0 and seen['timer'] == A.rules()['srok_s']


def test_api_pervaya_uchetka_upala_pozdno_srok_api_urezan(env, monkeypatch):
    seen = _spy(monkeypatch)
    now = A.time.time()
    env = dict(env, **{SV.ENV: str(now + 200)})                                                    # осталось 200 с, а полный срок 570
    rc, out, _ = A.vyzov(argv(), data(), env, lambda req, timeout: otvet(), lambda: KEY)
    zapas = A.rules()['srok_zapas_s']
    assert rc == 0 and seen['timer'] == pytest.approx(200 - zapas, abs=2) and seen['timer'] < A.rules()['srok_s']
    assert seen['do'] - now == pytest.approx(200 - zapas, abs=2)                                   # и чтение потока ждёт ровно столько же
    assert A.stroki_trat(env)[0]['vid'] == 'vyzov'


def test_api_chas_dalekij_srok_ne_dlinnee_srok_s(env, monkeypatch):
    seen = _spy(monkeypatch)
    env = dict(env, **{SV.ENV: str(A.time.time() + 5000)})                                         # времени с запасом: прежние 570, не больше
    A.vyzov(argv(), data(), env, lambda req, timeout: otvet(), lambda: KEY)
    assert seen['timer'] == A.rules()['srok_s']


def test_api_ne_uspevaem_ne_platim_i_ne_zovem_shlyuz(env):
    env = dict(env, **{SV.ENV: str(A.time.time() + 30)})                                           # 30 − 20 = 10 с < srok_min_api_s
    def nelzya(req, timeout):
        raise AssertionError('шлюз зовать нельзя: ответ всё равно убьют')
    rc, out, err = A.vyzov(argv(), data(), env, nelzya, lambda: KEY)
    assert rc == 1 and 'не успеваем' in out + err
    assert A.stroki_trat(env) == []                                                                # ни «начат», ни расхода: ничего не ушло


def test_api_kontrolnyj_vyzov_proverki_ne_zavisit_ot_chasa(env):
    env = dict(env, **{SV.ENV: str(A.time.time() + 1)})
    rc, out, _ = A.vyzov(argv(), data(A.KONTROL), env, lambda *a: (_ for _ in ()).throw(AssertionError), lambda: KEY)
    assert rc == 0                                                                                 # пробный вызов бесплатен и ответ свой — часа не касается


def test_api_ubityj_vyzov_ostavlyaet_stroku_nachat_i_ona_schitaetsya_po_svoemu_sroku(env):
    def ubit(req, timeout):
        raise KeyboardInterrupt                                                                    # процесс убит посреди ответа
    t0 = A.time.time()
    with pytest.raises(KeyboardInterrupt):
        A.vyzov(argv(), data(), dict(env, **{SV.ENV: str(t0 + 400)}), ubit, lambda: KEY)
    syr = A.stroki_trat_syrye(env)
    assert [r['vid'] for r in syr] == ['nachalo'] and syr[0]['srok_s'] <= 400                      # деньги видны как «начат, не закрыт», срок записан
    assert A.stroki_trat(env, now=t0 + 60) == []                                                   # ещё идёт: расходом не считаем
    rows = A.stroki_trat(env, now=t0 + 400 + 100)                                                  # срок вышел (400 − запас + 90) задолго до прежних 570 + 90
    assert len(rows) == 1 and rows[0]['ocenka'] is True and rows[0]['usd'] > 0
    assert A.rules()['srok_s'] + 90 > 400 + 100                                                    # по старому счёту этот расход ещё прятался бы


def test_pravila_api_zadayut_zapas_i_porog():
    r = A.rules()
    assert 0 < r['srok_zapas_s'] < r['srok_min_api_s'] < r['srok_s']


# ── раннер ставит крайний час агенту ───────────────────────────────────────────────────────────

def test_runner_stavit_chas_agentu_nachalo_plyus_srok_raskhoda(tmp_path, sheet, monkeypatch):
    snap = te.resolve_snapshot(str(make_snapshot(tmp_path / 's')))
    ctx = te.Ctx(tmp_path / 'wd', snap, 'AbCdEfGhIjKlMnOpQrStUv', sheet, '', lambda s: None, 5.0, sys.executable, slot=False, runs_base=tmp_path / 'runs')
    te.prepare_plans(ctx)
    got = {}

    class R:
        returncode, pid = 0, 4243

        def wait(self, timeout=None):
            return 0

    monkeypatch.setenv('TRIAL_AGENT_SROK_S', '420')
    monkeypatch.setattr(te.subprocess, 'Popen', lambda cmd, **kw: got.update(env=kw['env']) or R())
    t0 = time.time()
    assert te.agent_step(ctx) == 0
    do = float(got['env'][SV.ENV])
    assert t0 + 420 - 0.1 <= do <= time.time() + 420 + 0.1                                          # час пишется с одним знаком после запятой: допуск на округление                                                     # час = старт агента + срок раннера (wait_agent убьёт в тот же миг)
