"""Метка попытки `run/.popytka` (Z120, совет советника § 4 «Папки»): раннер агента пишет в `run/` только своей попытки.

Причина: на общей папке задания чужой писатель (осиротевший раннер прошлой попытки, второй процесс) дописывал `table.tsv`/ответ в `run/` новой попытки — тур «агент не дал ответа» или чужой ответ в результате.
Метка ставится до раннера (`popytka_postavit`: номер + токен, токен — в окружении раннера), после агента сверяется (`popytka_proverit`): чужая/пропавшая метка → повтор, ответ не берём."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import try_etazhi as te  # noqa: E402
from test_try_etazhi import make_snapshot, sheet  # noqa: E402,F401


@pytest.fixture
def ctx(tmp_path, sheet):
    snap = te.resolve_snapshot(str(make_snapshot(tmp_path / 's')))
    c = te.Ctx(tmp_path / 'wd', snap, 'AbCdEfGhIjKlMnOpQrStUv', sheet, '', lambda s: None, 5.0, sys.executable, slot=False, runs_base=tmp_path / 'runs')
    te.prepare_plans(c)
    return c


class R:
    returncode, pid = 0, 4244

    def wait(self, timeout=None):
        return 0


def _popen(monkeypatch, ctx, vmeshat=None):
    """Подмена Popen раннера: запоминает окружение; `vmeshat(ctx)` — чужая запись в run/ посреди чтения."""
    got = {}

    def fake(cmd, **kw):
        got['env'] = kw['env']
        if vmeshat:
            vmeshat(ctx)
        return R()
    monkeypatch.setattr(te.subprocess, 'Popen', fake)
    return got


def _metka(ctx):
    return json.loads((ctx.run / te.POPYTKA).read_text(encoding='utf-8'))


# ── метка ───────────────────────────────────────────────────────────────────────────────────────

def test_metka_stavitsya_do_raskhoda_nomer_i_token(ctx):
    rec = te.popytka_postavit(ctx)
    assert rec['nomer'] == 1 and len(rec['token']) == 32 and rec['job'] == ctx.job_id
    assert _metka(ctx) == rec
    assert ctx.popytka_env == {'TRIAL_POPYTKA_FILE': str(ctx.run / '.popytka'), 'TRIAL_POPYTKA_TOKEN': rec['token'], 'TRIAL_POPYTKA_N': 1}


def test_nomer_rastet_s_kazhdoj_unesennoj_run(ctx):
    (ctx.root / te.RUN_BROSHENO).mkdir(parents=True)
    (ctx.root / (te.RUN_BROSHENO + '-2')).mkdir()
    assert te.popytka_postavit(ctx)['nomer'] == 3                                                  # две прошлые попытки унесены → эта третья


def test_token_kazhdyj_raz_novyj(ctx):
    assert te.popytka_postavit(ctx)['token'] != te.popytka_postavit(ctx)['token']


def test_sboj_zapisi_metki_ne_ronyaet_agenta(ctx, monkeypatch):
    monkeypatch.setattr(te, '_atomic', lambda p, t: (_ for _ in ()).throw(OSError('диск полон')))
    assert te.popytka_postavit(ctx) is None and ctx.popytka is None and ctx.popytka_env == {}
    te.popytka_proverit(ctx)                                                                       # метки нет — проверки нет, как было


def test_proverit_bez_metki_molchit():
    te.popytka_proverit(object())                                                                  # ctx без поля (подставной в тестах) — как было


# ── проверка после агента ───────────────────────────────────────────────────────────────────────

def test_agent_step_peredaet_token_raskhodu_i_svoya_metka_prohodit(ctx, monkeypatch):
    got = _popen(monkeypatch, ctx)
    assert te.agent_step(ctx) == 0
    rec = _metka(ctx)
    env = got['env']
    assert env['TRIAL_POPYTKA_TOKEN'] == rec['token'] and env['TRIAL_POPYTKA_FILE'] == str(ctx.run / '.popytka') and env['TRIAL_POPYTKA_N'] == '1'


def test_chuzhoj_pisatel_perepisal_metku_otvet_ne_berem(ctx, monkeypatch):
    def chuzhoj(c):
        (c.run / te.POPYTKA).write_text(json.dumps({'job': c.job_id, 'nomer': 7, 'token': 'chuzhoj'}), encoding='utf-8')
    _popen(monkeypatch, ctx, chuzhoj)
    with pytest.raises(te.EtazhiError) as e:
        te.agent_step(ctx)
    assert e.value.code == 'pipeline_error' and e.value.retryable is True and 'другой попыткой' in e.value.detail


def test_run_unesli_v_storonu_metki_net_otvet_ne_berem(ctx, monkeypatch):
    _popen(monkeypatch, ctx, lambda c: (c.run / te.POPYTKA).unlink())                                # повтор унёс run/ в сторону посреди чтения
    with pytest.raises(te.EtazhiError) as e:
        te.agent_step(ctx)
    assert e.value.retryable is True


def test_metka_ne_lezhit_v_papke_kak_kandidat_na_fazu(ctx):
    te.popytka_postavit(ctx)
    assert all(not p.name.startswith('a') for p in ctx.run.iterdir())                              # phase_of ищет «a*» с таблицей: метка с точки не мешает


def test_povtor_unosit_staruyu_metku_s_run_i_stavit_nomer_dva(ctx, monkeypatch):
    _popen(monkeypatch, ctx)
    te.popytka_postavit(ctx)
    old = _metka(ctx)
    (ctx.run / 'table-chastichnyj.tsv').write_text('x', encoding='utf-8')                          # прошлая попытка ответа не дала
    assert te.agent_step(ctx) == 0
    new = _metka(ctx)
    brosheno = ctx.root / te.RUN_BROSHENO
    assert json.loads((brosheno / te.POPYTKA).read_text(encoding='utf-8')) == old                  # старая метка уехала вместе со старой run/
    assert new['nomer'] == 2 and new['token'] != old['token']


def test_vtoroj_prohod_ctx_stavit_svoyu_metku(ctx, monkeypatch):
    _popen(monkeypatch, ctx)
    assert te.agent_step(ctx) == 0
    t1 = _metka(ctx)['token']
    assert te.agent_step(ctx) == 0                                                                 # второй проход той же попытки процесса: своя новая метка, своя проверка
    assert _metka(ctx)['token'] != t1


def test_env_beret_metku_tolko_posle_postanovki(ctx):
    assert 'TRIAL_POPYTKA_TOKEN' not in te._env(ctx)                                               # до метки в окружении шагов её нет
    te.popytka_postavit(ctx)
    assert te._env(ctx)['TRIAL_POPYTKA_TOKEN'] == ctx.popytka['token']
