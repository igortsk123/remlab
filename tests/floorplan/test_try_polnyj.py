"""T-try-steny: /try считает сторожа ПОЛНЫМ путём снимка (clean_all → наложение заново → стены + числа 2б/2в → guard(ov) → ярлык), а не коротким guard раннера.

Настоящий снимок (его сторож, стены, `with_ext_live`) лежит только на DEV, поэтому здесь — снимок-заглушка: те же имена модулей и функций, каждая пишет шаг в журнал.
Проверяется стык: порядок шагов, что звонок «Ст» появляется только через числа 2б/2в, старый снимок без `with_ext_live` считается как раньше, сбой ext — примечанием
(исход без 2б/2в), подкладка результата туда, откуда читает `collect` (прежнее — в `put-agent`), команда процесса (код только из снимка, 1 ядро), отказ задания причиной.
Агент по подписке, сеть, OCR и платные чтения не зовутся."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import try_etazhi as te  # noqa: E402
import try_polnyj as tp  # noqa: E402

LOG_HEAD = 'import os\n\n\ndef _log(x):\n    open(os.environ["STUB_LOG"], "a", encoding="utf-8").write(x + "\\n")\n'

STUB_CLEAN = LOG_HEAD + '''

def words_from_sheet(sheet):
    _log('words ' + os.path.basename(sheet))
    return True


def clean_all(plan, words):
    _log('clean_all')
    return dict(plan, cleaned=1), {'CLEAN_E004': '1'}
'''
STUB_RU = 'VK = None\n'
STUB_E = 'A = None\n'
STUB_OV = LOG_HEAD + '''import json


def measure(plan_path, sheet, out):
    _log('measure')
    os.makedirs(out, exist_ok=True)
    open(out + '/walls.csv', 'w').write('x,y\\n1,2\\n')
    json.dump({'shift_px': [1, 2], 'scale_px_per_unit_cm': 0.5}, open(out + '/fit.json', 'w'))
    return {'overlay_status': 'легло'}


def column(m):
    return m
'''
STUB_RS = '''def verdict(g):
    return 'звонок ' + ','.join(g['звонки']) if g['звонки'] else 'проверено'
'''
STUB_VF = 'MARK = "vetka_fit-снимка"\n'
STUB_STOROZH_LIVE = LOG_HEAD + '''
RULES = {'r': 1}
PLANS = None
_FITS = {}


def guard(sid, var, model, plan, key, overlay=None, ov=None):
    _log('guard overlay=%s ov=%s' % (overlay, sorted((ov or {}).keys())))
    zv = ['Ст'] if ov and ov.get('ext') else []
    return {'исход': 'на правку' if zv else 'готово', 'звонки': zv, 'справка': ['П3'], 'вар': var, 'plan_cleaned': plan.get('cleaned')}


def with_walls(ov, d):
    _log('with_walls')
    return dict(ov, walls=1)


def with_ext_live(ov, sid, plan_clean, plan, img_d, img_b, fit, rows, vf, rules=None):
    _log('with_ext_live rows=%d vf=%s img=%s fit=%s' % (len(rows), vf.MARK, os.path.basename(img_d), fit['scale_px_per_unit_cm']))
    if os.environ.get('STUB_EXT_FAIL'):
        raise RuntimeError('нет данных 2б')
    return dict(ov, ext=1), {}
'''
STUB_STOROZH_OLD = LOG_HEAD + '''
RULES = {'r': 1}
PLANS = None
_FITS = {}


def guard(sid, var, model, plan, key, overlay=None):
    _log('guard-old overlay=%s' % overlay)
    return {'исход': 'готово', 'звонки': [], 'справка': [], 'вар': var}
'''


def make_snap(tmp: Path, live: bool = True) -> Path:
    d = tmp / 'snap'
    d.mkdir(parents=True)
    files = {'clean_all.py': STUB_CLEAN, 'ru_eval.py': STUB_RU, 'vetka_a_eval.py': STUB_E, 'overlay_status.py': STUB_OV, 'run_sb100.py': STUB_RS,
             'storozh.py': STUB_STOROZH_LIVE if live else STUB_STOROZH_OLD, 'storozh_rules.json': json.dumps({'r': 1})}
    if live:
        files['vetka_fit.py'] = STUB_VF
    for n, t in files.items():
        (d / n).write_text(t, encoding='utf-8')
    return d


def make_run(tmp: Path, sid='try-AbCd', with_plan=True) -> tuple:
    """Папка прогона раннера, как её оставляет `run_sb100.agent.py`: ответ агента, короткий путь (guard/overlay), входные картинки, table.tsv. → (plans, run, opus)."""
    plans, run = tmp / 'plans', tmp / 'run'
    (plans / sid).mkdir(parents=True)
    (plans / sid / 'plan.png').write_bytes(b'x')
    opus = run / sid / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    (run / 'vetka-a' / 'input').mkdir(parents=True)
    for v in ('b', 'd'):
        (run / 'vetka-a' / 'input' / f'{sid}__{v}.jpg').write_bytes(b'j')
    if with_plan:
        (opus / 'plan.json').write_text(json.dumps({'levels': [{'rooms': [{'name': 'Кухня'}]}]}), encoding='utf-8')
    (opus / 'plan-clean.json').write_text(json.dumps({'agent': 'plan-clean'}), encoding='utf-8')
    (opus / 'overlay.json').write_text(json.dumps({'agent': 'overlay'}), encoding='utf-8')
    (opus / 'guard.json').write_text(json.dumps({'исход': 'готово', 'звонки': [], 'вар': 'b', 'чистка': {'слова_на_листе': True}, 'validate': {'ok': 1}}), encoding='utf-8')
    (opus / 'overlay' / 'fit.json').write_text(json.dumps({'shift_px': [9, 9], 'scale_px_per_unit_cm': 9.0}), encoding='utf-8')
    (run / 'table.tsv').write_text('# шапка\nлист\tOpus проверено/звонок\tGPT+сторож\n%s\tпроверено\t—\n' % sid, encoding='utf-8')
    return plans, run, opus


def run_main(snap, run, plans, sid='try-AbCd'):
    return subprocess.run([sys.executable, '-I', str(ROOT / 'tools' / 'floorplan' / 'try_polnyj.py'), '--snap', str(snap), '--run', str(run), '--sid', sid, '--plans', str(plans)],
                          capture_output=True, text=True, timeout=120)


@pytest.fixture
def log(tmp_path, monkeypatch):
    p = tmp_path / 'steps.log'
    monkeypatch.setenv('STUB_LOG', str(p))
    monkeypatch.delenv('STUB_EXT_FAIL', raising=False)
    return p


def steps(p: Path) -> list:
    return p.read_text(encoding='utf-8').splitlines() if p.exists() else []


def test_full_path_order_and_ext_bell(tmp_path, log):
    """Порядок как у пересчёта: чистка → наложение заново → стены → числа 2б/2в (vetka_fit снимка, картинки d и b) → сторож получает ov СО стенами и ext → звонок «Ст»."""
    snap = make_snap(tmp_path)
    plans, run, opus = make_run(tmp_path)
    r = run_main(snap, run, plans)
    assert r.returncode == 0, r.stdout + r.stderr
    s = steps(log)
    assert s == ['words plan.png', 'clean_all', 'measure', 'with_walls', 'with_ext_live rows=1 vf=vetka_fit-снимка img=try-AbCd__d.jpg fit=0.5',
                 "guard overlay=легло ov=['ext', 'overlay_status', 'walls']"]
    itog = json.loads((opus / 'polnyj' / 'itog.json').read_text(encoding='utf-8'))
    assert itog['verdict'] == 'звонок Ст' and itog['zvonki'] == ['Ст'] and itog['spravka'] == ['П3'] and itog['put'] == 'polnyj' and itog['note'] == ''
    g = json.loads((opus / 'polnyj' / 'guard.json').read_text(encoding='utf-8'))
    assert g['plan_cleaned'] == 1 and g['чистка'] == {'слова_на_листе': True} and g['validate'] == {'ok': 1}   # поля раннера сохранены, признаки сторожа — свежие
    assert not list((snap).glob('**/__pycache__'))                       # снимок не пишется


def test_old_snapshot_without_ext_counts_like_its_runner(tmp_path, log):
    snap = make_snap(tmp_path, live=False)
    plans, run, opus = make_run(tmp_path)
    assert run_main(snap, run, plans).returncode == 0
    assert steps(log) == ['words plan.png', 'clean_all', 'measure', 'guard-old overlay=легло']
    itog = json.loads((opus / 'polnyj' / 'itog.json').read_text(encoding='utf-8'))
    assert itog['verdict'] == 'проверено' and itog['put'] == 'snimok-bez-ext'


def test_ext_failure_is_a_note_not_a_crash(tmp_path, log, monkeypatch):
    monkeypatch.setenv('STUB_EXT_FAIL', '1')
    snap = make_snap(tmp_path)
    plans, run, opus = make_run(tmp_path)
    assert run_main(snap, run, plans).returncode == 0
    itog = json.loads((opus / 'polnyj' / 'itog.json').read_text(encoding='utf-8'))
    assert itog['verdict'] == 'проверено' and itog['note'].startswith('ext_сбой: RuntimeError: нет данных 2б')
    assert "ov=['overlay_status', 'walls']" in steps(log)[-1]               # сторож — со стенами, без чисел 2б/2в (как стенд и пересчёт)


def test_snapshot_module_mismatch_refuses(tmp_path, log):
    snap = make_snap(tmp_path)
    (snap / 'storozh_rules.json').write_text(json.dumps({'r': 2}), encoding='utf-8')
    plans, run, opus = make_run(tmp_path)
    r = run_main(snap, run, plans)
    assert r.returncode != 0 and 'S.RULES ≠ storozh_rules.json' in r.stdout + r.stderr
    assert not (opus / 'polnyj' / 'itog.json').exists()


def test_install_puts_result_where_collect_reads_and_keeps_agent_copy(tmp_path, log):
    snap = make_snap(tmp_path)
    plans, run, opus = make_run(tmp_path)
    assert run_main(snap, run, plans).returncode == 0
    itog = tp.install(opus, run)
    assert itog['verdict'] == 'звонок Ст'
    assert json.loads((opus / 'guard.json').read_text(encoding='utf-8'))['звонки'] == ['Ст']
    assert json.loads((opus / 'plan-clean.json').read_text(encoding='utf-8'))['cleaned'] == 1
    assert json.loads((opus / 'overlay.json').read_text(encoding='utf-8')) == {'overlay_status': 'легло'}
    assert json.loads((opus / 'overlay' / 'fit.json').read_text(encoding='utf-8'))['scale_px_per_unit_cm'] == 0.5      # привязка — пересчитанная
    keep = opus / 'put-agent'
    assert json.loads((keep / 'guard.json').read_text(encoding='utf-8'))['звонки'] == []                                # что дал раннер — рядом
    assert json.loads((keep / 'overlay.json').read_text(encoding='utf-8')) == {'agent': 'overlay'}
    assert json.loads((keep / 'overlay' / 'fit.json').read_text(encoding='utf-8'))['scale_px_per_unit_cm'] == 9.0
    t = (run / 'table.tsv').read_text(encoding='utf-8').splitlines()
    assert t[2].split('\t') == ['try-AbCd', 'звонок Ст', '—'] and t[0] == '# шапка'                                      # ярлык заменён, остальные столбцы целы
    assert te._table_verdict(run) == 'звонок Ст'
    assert 'проверено' in (run / 'table.agent.tsv').read_text(encoding='utf-8')
    tp.install(opus, run)                                                                                                 # повтор не затирает копию раннера
    assert json.loads((keep / 'guard.json').read_text(encoding='utf-8'))['звонки'] == []


def test_install_drops_stale_agent_fit_when_full_path_has_none(tmp_path):
    plans, run, opus = make_run(tmp_path)
    wd = opus / 'polnyj'
    (wd / 'overlay').mkdir(parents=True)
    for n, v in (('plan-clean.json', {}), ('overlay.json', {'overlay_status': 'не легло'}), ('guard.json', {'звонки': []}),
                 (tp.ITOG, {'verdict': 'проверено', 'zvonki': [], 'spravka': [], 'note': ''})):
        (wd / n).write_text(json.dumps(v), encoding='utf-8')
    tp.install(opus, run)
    assert not (opus / 'overlay' / 'fit.json').exists()                                                                   # привязки нет — старую не оставляем (plan_to_result на ней упал бы)
    assert (opus / 'put-agent' / 'fit.json.agent').exists()


def ctx_for(tmp_path, snap, slot=False):
    sheet = tmp_path / 'in.png'
    sheet.write_bytes(b'x')
    ctx = te.Ctx(tmp_path / 'wd', {'dir': str(snap), 'name': snap.name, 'sums_sha': 'a' * 64, 'files': 1, 'date': ''}, 'AbCd', sheet, '', lambda s: None, 30.0, sys.executable, slot=slot)
    ctx.root.mkdir(parents=True, exist_ok=True)
    return ctx


def test_step_without_agent_answer_does_nothing(tmp_path, monkeypatch):
    ctx = ctx_for(tmp_path, make_snap(tmp_path))
    monkeypatch.setattr(tp.subprocess, 'run', lambda *a, **k: pytest.fail('процесс не должен запускаться без ответа агента'))
    assert tp.step(ctx) is None


def test_step_command_is_snapshot_code_one_core(tmp_path, monkeypatch):
    snap = make_snap(tmp_path)
    ctx = ctx_for(tmp_path, snap)
    plans, run = ctx.plans, ctx.run
    (ctx.opus / 'polnyj').mkdir(parents=True)
    (ctx.opus / 'plan.json').write_text('{}', encoding='utf-8')
    got = {}

    class R:
        returncode = 1

    def fake_run(cmd, **kw):
        got['cmd'], got['env'] = cmd, kw['env']
        return R()
    monkeypatch.setattr(tp.subprocess, 'run', fake_run)
    why = tp.step(ctx)
    cmd = got['cmd']
    assert cmd[:3] == [sys.executable, '-I', str(ROOT / 'tools' / 'floorplan' / 'try_polnyj.py')] and cmd[cmd.index('--snap') + 1] == str(snap)
    assert cmd[cmd.index('--run') + 1] == str(run) and cmd[cmd.index('--sid') + 1] == ctx.sid and cmd[cmd.index('--plans') + 1] == str(plans)
    assert got['env']['OMP_NUM_THREADS'] == got['env']['OPENBLAS_NUM_THREADS'] == got['env']['MKL_NUM_THREADS'] == '1' and got['env']['VORONKA_DIR'] == str(snap)
    assert why and 'не посчитан' in why and 'rc=1' in why                                                                 # сбой — причина задания, не молчаливый возврат к короткому пути


def test_step_end_to_end_on_stub_snapshot(tmp_path, log):
    snap = make_snap(tmp_path)
    ctx = ctx_for(tmp_path, snap)
    sid = ctx.sid
    plans, run, opus = ctx.plans, ctx.run, ctx.opus
    (plans / sid).mkdir(parents=True)
    (plans / sid / 'plan.png').write_bytes(b'x')
    (opus / 'overlay').mkdir(parents=True)
    (run / 'vetka-a' / 'input').mkdir(parents=True)
    for v in ('b', 'd'):
        (run / 'vetka-a' / 'input' / f'{sid}__{v}.jpg').write_bytes(b'j')
    (opus / 'plan.json').write_text(json.dumps({'levels': [{'rooms': [{'name': 'Кухня'}]}]}), encoding='utf-8')
    (opus / 'guard.json').write_text(json.dumps({'исход': 'готово', 'звонки': [], 'вар': 'b'}), encoding='utf-8')
    (run / 'table.tsv').write_text('# шапка\nлист\tOpus проверено/звонок\n%s\tпроверено\n' % sid, encoding='utf-8')
    (plans / sid / 'listing.json').write_text(json.dumps({'obyavlenie': {'dlya_llm': te.NO_LISTING}}, ensure_ascii=False), encoding='utf-8')
    ctx.listing_text = 'Квартира, общая площадь 54,3 м²'                  # T-try-P4-ploshchad: площадь человека → сторожу строкой «общая N м²» ПЕРЕД полным путём
    assert tp.step(ctx) is None
    assert te._table_verdict(run) == 'звонок Ст' and json.loads((opus / 'guard.json').read_text(encoding='utf-8'))['звонки'] == ['Ст']
    assert 'polnyj' in ctx.t
    ob = json.loads((plans / sid / 'listing.json').read_text(encoding='utf-8'))['obyavlenie']
    assert ob['dlya_llm'] == 'общая 54,3 м²' and ob['dlya_llm_agent'] == te.NO_LISTING
    want = {'m2': 54.3, 'istochnik': 'текст человека', 'pochemu': None}
    assert json.loads((opus / 'guard.json').read_text(encoding='utf-8'))['ploshchad_p4'] == want
    assert json.loads((opus / 'polnyj' / 'itog.json').read_text(encoding='utf-8'))['ploshchad_p4'] == want


def test_step_timeout_and_broken_stub_give_reason(tmp_path, monkeypatch, log):
    ctx = ctx_for(tmp_path, make_snap(tmp_path))
    (ctx.opus).mkdir(parents=True)
    (ctx.opus / 'plan.json').write_text('{}', encoding='utf-8')

    def boom(*a, **k):
        raise subprocess.TimeoutExpired('x', 1)
    monkeypatch.setattr(tp.subprocess, 'run', boom)
    assert 'дольше' in tp.step(ctx)
