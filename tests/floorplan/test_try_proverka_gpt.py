"""T-20261130-proverka-gpt: проверяльщик формы плана на /try (GPT-6 через Codex; владелец TG 2530–2543) — без сети, codex и счёт сторожа подменены.

Что проверяется: разбор ответа (последний блок json, повтор при поломке, отказ), схема плана (невалидный — остаётся план Opus), мебель/лестницы возвращаются от Opus,
сторож «наложение до/после» (хуже по сумме с допуском — остаётся Opus; лучше — план GPT становится итоговым, прежний сохранён), выключатель (выкл — шаг ничего не пишет),
потолок в сутки, команда запуска codex (стандартный вход, read-only, ephemeral, лист и ответ), токены из журнала, экран ожидания (стадия repair), справка в guard.json."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import try_proverka_gpt as pg  # noqa: E402
import try_polnyj as tp  # noqa: E402

ON = dict(pg.DEFAULTS, enabled=True)
OV_GOOD = {'overlay_status': 'легло', 'на_линии': 0.80, 'покрыто': 0.70, 'лишнее_м': 1.0, 'пропущено_м': 2.0}
OV_BETTER = {'overlay_status': 'легло', 'на_линии': 0.90, 'покрыто': 0.80, 'лишнее_м': 0.5, 'пропущено_м': 1.0}
OV_WORSE = {'overlay_status': 'легло', 'на_линии': 0.70, 'покрыто': 0.70, 'лишнее_м': 3.0, 'пропущено_м': 4.0}
OV_NOTCHECKED = {'overlay_status': 'не проверено', 'причина': 'сбой'}


def plan_opus():
    return {'version': 1, 'name': 'p', 'units': 'm', 'meta': {'source': 'image'}, 'levels': [{
        'id': 'L0',
        'walls': [{'id': 'w1', 'from': [0, 0], 'to': [4, 0], 'kind': 'exterior'}, {'id': 'w2', 'from': [4, 0], 'to': [4, 3], 'kind': 'exterior'},
                  {'id': 'w3', 'from': [4, 3], 'to': [0, 3], 'kind': 'exterior'}, {'id': 'w4', 'from': [0, 3], 'to': [0, 0], 'kind': 'exterior'},
                  {'id': 'w5', 'from': [2, 0], 'to': [2, 3], 'kind': 'interior'}],
        'openings': [{'id': 'd1', 'wall': 'w5', 'type': 'door', 'offset': 1.0, 'width': 0.9}],
        'rooms': [{'id': 'r1', 'name': 'Кухня', 'polygon': [[0, 0], [2, 0], [2, 3], [0, 3]], 'area': 6.0},
                  {'id': 'r2', 'name': '2', 'polygon': [[2, 0], [4, 0], [4, 3], [2, 3]], 'area': 6.0}],
        'furniture': [{'id': 'f1', 'type': 'sofa', 'center': [3, 1.5], 'size': [1.8, 0.9]}], 'stairs': []}]}


def plan_gpt():
    p = plan_opus()
    L = p['levels'][0]
    L.pop('furniture')
    L.pop('stairs')
    L['walls'][4]['from'] = [2.4, 0]
    L['walls'][4]['to'] = [2.4, 3]
    L['walls'].append({'id': 'g1', 'from': [2.4, 1.5], 'to': [4, 1.5], 'kind': 'interior'})
    L['rooms'][0]['polygon'] = [[0, 0], [2.4, 0], [2.4, 3], [0, 3]]
    L['rooms'][1]['polygon'] = [[2.4, 0], [4, 0], [4, 3], [2.4, 3]]
    return p


def answer(verdict='fixed', plan=None, edits=None):
    d = {'verdict': verdict, 'edits': edits if edits is not None else [{'targets': ['w5', 'g1'], 'what': 'moved the partition, added g1'}], 'plan': plan if plan is not None else plan_gpt()}
    return 'Some words before.\n```json\n' + json.dumps(d, ensure_ascii=False) + '\n```\n'


class Fx:
    """Папка задания как у /try: <run>/<sid>/opus/{plan-clean.json, guard.json, overlay.json, overlay/}, лист в <plans>/<sid>/plan.png."""

    def __init__(self, tmp: Path, runs: bool = False):
        self.run = tmp / 'run'
        self.sid = 'try-AAAA'
        self.opus = self.run / self.sid / 'opus'
        self.opus.mkdir(parents=True)
        (self.opus / 'plan-clean.json').write_text(json.dumps(plan_opus()), encoding='utf-8')
        (self.opus / 'guard.json').write_text(json.dumps({'вар': 'b', 'ploshchad_p4': {'m2': 66.5, 'istochnik': 'объявление', 'pochemu': ''}}, ensure_ascii=False), encoding='utf-8')
        (self.opus / 'overlay.json').write_text(json.dumps(OV_GOOD, ensure_ascii=False), encoding='utf-8')
        (self.opus / 'overlay').mkdir()
        (self.opus / 'overlay' / 'fit.json').write_text('{"shift_px":[1,2],"scale_px_per_unit_cm":0.5}', encoding='utf-8')
        self.plans = tmp / 'plans'
        (self.plans / self.sid).mkdir(parents=True)
        (self.plans / self.sid / 'plan.png').write_bytes(b'\x89PNG\r\n\x1a\nfake')
        (self.run / 'vlm2' / self.sid).mkdir(parents=True)
        (self.run / 'vlm2' / self.sid / 'labels5.json').write_text(json.dumps({'rooms': [{'name': 'Кухня', 'type': 'kitchen', 'area_text': '6.0', 'area_m2': 6.0}],
                                                                                   'totals': [{'label': '2', 'text': '35.3/65.3'}]}, ensure_ascii=False), encoding='utf-8')
        self.stages = []
        self.runs_base = (tmp / 'runs') if runs else None
        self.ctx = SimpleNamespace(opus=self.opus, run=self.run, sid=self.sid, plans=self.plans, sheet=self.plans / self.sid / 'plan.png', job_id='JOB1', runs_base=self.runs_base,
                                   t={}, stage=self.stages.append)
        self.calls = []

    def zapusk(self, *texts, **extra):
        """Подмена `zapusk`: на каждый вызов — следующий текст ответа (последний повторяется)."""
        it = list(texts)

        def fn(papka, r, name='otvet.txt'):
            self.calls.append((Path(papka), name))
            t = it.pop(0) if len(it) > 1 else it[0]
            (Path(papka) / name).write_text(t, encoding='utf-8')
            return {'rc': 0, 'sec': 1.0, 'tokeny': 1000, 'tekst': t, 'timeout': False, **extra}
        return fn

    def polnyj(self, overlay):
        """Подмена счёта плана GPT: кладёт то, что кладёт `try_polnyj.compute`, в `<opus>/<out>/`."""
        def fn(ctx, plan_path=None, out='polnyj'):
            wd = self.opus / out
            wd.mkdir(parents=True, exist_ok=True)
            plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
            plan['gpt_marker'] = True
            (wd / 'plan-clean.json').write_text(json.dumps(plan), encoding='utf-8')
            (wd / 'overlay.json').write_text(json.dumps(overlay, ensure_ascii=False), encoding='utf-8')
            (wd / 'guard.json').write_text(json.dumps({'вар': 'b', 'новый': True}), encoding='utf-8')
            (wd / 'itog.json').write_text(json.dumps({'verdict': 'проверено'}), encoding='utf-8')
            (wd / 'overlay').mkdir(exist_ok=True)
            (wd / 'overlay' / 'fit.json').write_text('{"shift_px":[3,4],"scale_px_per_unit_cm":0.6}', encoding='utf-8')
            self.calls.append(('polnyj', out))
            return None
        return fn

    def jl(self, name):
        return json.loads((self.opus / name).read_text(encoding='utf-8'))


@pytest.fixture
def fx(tmp_path):
    return Fx(tmp_path)


# ── правила и выключатель ──────────────────────────────────────────────────────────────────────────────────────────────

def test_rules_default_off_and_repo_file_is_off():
    assert pg.rules(Path('/нет/такого.json'))['enabled'] is False
    assert pg.vklyucheno(pg.rules()) is False                   # боевой файл правил в репозитории — выключен (включает директор после живой пробы)
    r = pg.rules()
    assert r['model_cmd'].endswith('codex-sol') and r['effort'] == 'high' and r['timeout_s'] == 900 and r['max_v_sutki'] == 30


def test_rules_coerce_bad_types(tmp_path):
    p = tmp_path / 'r.json'
    p.write_text(json.dumps({'proverka_gpt': {'enabled': 'yes', 'timeout_s': 'long', 'max_v_sutki': 5, 'lishnee': 1}}), encoding='utf-8')
    r = pg.rules(p)
    assert r['enabled'] is False and r['timeout_s'] == 900 and r['max_v_sutki'] == 5 and 'lishnee' not in r


def test_off_does_nothing_not_even_a_file(fx):
    before = sorted(str(p) for p in fx.run.rglob('*'))
    assert pg.step(fx.ctx, zapusk_fn=fx.zapusk(answer()), r=dict(ON, enabled=False)) is None
    assert sorted(str(p) for p in fx.run.rglob('*')) == before
    assert fx.stages == [] and fx.calls == []


def test_no_plan_clean_means_nothing(fx):
    (fx.opus / 'plan-clean.json').unlink()
    assert pg.step(fx.ctx, zapusk_fn=fx.zapusk(answer()), r=ON) is None


# ── разбор ответа ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_razobrat_takes_last_json_block():
    t = '```json\n{"verdict":"ok","edits":[],"plan":{}}\n```\ntext\n' + answer()
    d, why = pg.razobrat(t)
    assert why == '' and d['verdict'] == 'fixed' and d['plan']['levels']


@pytest.mark.parametrize('bad', ['', 'без блока', '```json\n{не json}\n```', '```json\n{"verdict":"maybe","edits":[],"plan":{}}\n```',
                                 '```json\n{"verdict":"fixed","edits":[],"plan":[]}\n```', '```json\n{"verdict":"fixed","edits":"x","plan":{}}\n```', '```json\n[1,2]\n```'])
def test_razobrat_rejects_broken(bad):
    d, why = pg.razobrat(bad)
    assert d is None and why


def test_tokeny_from_codex_log():
    assert pg.tokeny('...\ntokens used\n199,276\n```json\n{}') == 199276
    assert pg.tokeny('tokens used\n5\n') == 5
    assert pg.tokeny('нет строки') is None


# ── схема и слияние ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_proverit_valid_and_broken_cases():
    ish = plan_opus()
    assert pg.proverit(plan_gpt(), ish) == []
    p = plan_gpt(); p['levels'][0]['walls'].append({'id': 'w1', 'from': [0, 0], 'to': [1, 1]})
    assert any('повтор' in e for e in pg.proverit(p, ish))
    p = plan_gpt(); p['levels'][0]['openings'][0]['wall'] = 'нет'
    assert any('стены' in e for e in pg.proverit(p, ish))
    p = plan_gpt(); p['levels'][0]['rooms'][0]['polygon'] = [[0, 0], [1, 1]]
    assert any('polygon' in e for e in pg.proverit(p, ish))
    p = plan_gpt(); p['levels'][0]['walls'][0]['from'] = [float('nan'), 0]
    assert any('from/to' in e for e in pg.proverit(p, ish))
    p = plan_gpt(); p['units'] = 'cm'
    assert any('единицы' in e for e in pg.proverit(p, ish))
    p = plan_gpt(); p['levels'][0]['id'] = 'X'
    assert any('уровни' in e for e in pg.proverit(p, ish))
    p = plan_gpt(); p['levels'][0]['openings'][0]['type'] = 'hatch'
    assert any('тип' in e for e in pg.proverit(p, ish))
    assert pg.proverit([], ish) == ['план не словарь']


def test_soedinit_brings_back_furniture_and_stairs():
    out = pg.soedinit(plan_opus(), plan_gpt())
    L = out['levels'][0]
    assert L['furniture'] == plan_opus()['levels'][0]['furniture'] and L['stairs'] == []
    assert [w['id'] for w in L['walls']][-1] == 'g1' and L['walls'][4]['from'] == [2.4, 0]
    assert out['meta'] == plan_opus()['meta']


def test_bez_mebeli_does_not_touch_source():
    p = plan_opus()
    q = pg.bez_mebeli(p)
    assert 'furniture' not in q['levels'][0] and 'stairs' not in q['levels'][0] and p['levels'][0]['furniture']


# ── сторож: наложение до/после ─────────────────────────────────────────────────────────────────────────────────────────

def test_khuzhe_rules():
    assert pg.khuzhe(OV_GOOD, OV_BETTER)[0] is False
    h, why, det = pg.khuzhe(OV_GOOD, OV_WORSE)
    assert h is True and 'хуже на 10' in why and det['дельта_суммы_пп'] == -10.0
    near = dict(OV_GOOD, на_линии=0.79)                       # −1 п.п. по сумме — в допуске 2 п.п.
    assert pg.khuzhe(OV_GOOD, near, 2.0)[0] is False
    assert pg.khuzhe(OV_GOOD, dict(OV_GOOD, на_линии=0.77), 2.0)[0] is True    # −3 п.п. — за допуском
    assert pg.khuzhe(OV_GOOD, OV_NOTCHECKED)[0] is True       # после не проверено — хуже
    assert pg.khuzhe(OV_NOTCHECKED, OV_BETTER)[0] is True     # до не проверено — сравнить нечем, остаётся Opus
    assert pg.khuzhe(None, None)[0] is True


# ── шаг целиком ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_accepted_when_overlay_better(fx):
    orig = (fx.opus / 'plan-clean.json').read_text(encoding='utf-8')
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk(answer()), polnyj_fn=fx.polnyj(OV_BETTER), r=ON)
    assert itog['prinyato'] is True and itog['verdict'] == 'fixed' and itog['pravok'] == 1 and itog['tokeny'] == 1000
    assert fx.stages == ['repair']                                                  # экран «Проверяем план…»
    assert (fx.opus / 'plan-clean.opus.json').read_text(encoding='utf-8') == orig   # план Opus до — сохранён целиком
    new = fx.jl('plan-clean.json')
    assert new['gpt_marker'] and new['levels'][0]['furniture'][0]['id'] == 'f1'     # итог — план GPT, мебель от Opus
    assert fx.jl('overlay.json') == OV_BETTER and fx.jl('overlay-opus.json') == OV_GOOD
    g = fx.jl('guard.json')
    assert g['новый'] is True and g['ploshchad_p4']['m2'] == 66.5                   # сторож — по плану GPT, источник площади П4 не потерян
    assert g['proverka_gpt']['prinyato'] is True and 'правок 1, принято' in g['proverka_gpt']['stroka'] and 'токенов 1000' in g['proverka_gpt']['stroka']
    assert fx.jl('guard-opus.json')['ploshchad_p4']['m2'] == 66.5 and 'новый' not in fx.jl('guard-opus.json')
    assert json.loads((fx.opus / 'overlay' / 'fit.json').read_text())['shift_px'] == [3, 4]      # привязка к листу — по плану GPT
    assert json.loads((fx.opus / 'overlay-opus' / 'fit.json').read_text())['shift_px'] == [1, 2]
    assert fx.jl('proverka-gpt/itog.json')['prinyato'] is True
    assert (fx.opus / 'proverka-gpt' / 'otvet.txt').exists() and (fx.opus / 'proverka-gpt' / 'plan.json').exists()
    assert fx.ctx.t['proverka_gpt'] >= 0


def test_rejected_when_overlay_worse_keeps_opus(fx):
    orig = {n: (fx.opus / n).read_bytes() for n in ('plan-clean.json', 'overlay.json', 'guard.json')}
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk(answer()), polnyj_fn=fx.polnyj(OV_WORSE), r=ON)
    assert itog['prinyato'] is False and 'хуже' in itog['pochemu'] and itog['storozh']['дельта_суммы_пп'] == -10.0
    assert (fx.opus / 'plan-clean.json').read_bytes() == orig['plan-clean.json'] and (fx.opus / 'overlay.json').read_bytes() == orig['overlay.json']
    g = fx.jl('guard.json')                                                          # guard.json — Opus + справка
    assert g['proverka_gpt']['prinyato'] is False and g['ploshchad_p4']['m2'] == 66.5 and 'новый' not in g


def test_verdict_ok_calls_no_second_count(fx):
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk(answer('ok', plan_opus(), [])), polnyj_fn=fx.polnyj(OV_BETTER), r=ON)
    assert itog['prinyato'] is False and itog['verdict'] == 'ok' and itog['pravok'] == 0 and ('polnyj', 'proverka-gpt/polnyj') not in fx.calls


def test_cannot_check_keeps_opus_with_reason(fx):
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk(answer('cannot_check', plan_opus(), [{'targets': [], 'what': 'image unreadable'}])), polnyj_fn=fx.polnyj(OV_BETTER), r=ON)
    assert itog['prinyato'] is False and 'image unreadable' in itog['pochemu']


def test_invalid_schema_keeps_opus_and_does_not_count(fx):
    bad = plan_gpt(); bad['levels'][0]['openings'][0]['wall'] = 'нет такой'
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk(answer(plan=bad)), polnyj_fn=fx.polnyj(OV_BETTER), r=ON)
    assert itog['prinyato'] is False and 'не по схеме' in itog['pochemu'] and ('polnyj', 'proverka-gpt/polnyj') not in fx.calls


def test_unchanged_plan_is_not_counted(fx):
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk(answer('fixed', plan_opus(), [{'targets': [], 'what': 'x'}])), polnyj_fn=fx.polnyj(OV_BETTER), r=ON)
    assert itog['prinyato'] is False and itog['pochemu'] == 'план не изменился'


def test_broken_answer_is_retried_once_then_ok(fx):
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk('мусор без блока', answer()), polnyj_fn=fx.polnyj(OV_BETTER), r=ON)
    assert itog['prinyato'] is True and itog['popytok'] == 2 and itog['tokeny'] == 2000
    assert [c[1] for c in fx.calls if c[0] != 'polnyj'] == ['otvet.txt', 'otvet-2.txt']


def test_broken_twice_is_a_refusal_not_a_third_call(fx):
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk('мусор'), polnyj_fn=fx.polnyj(OV_BETTER), r=ON)
    assert itog['prinyato'] is False and itog['popytok'] == 2 and 'не разобран' in itog['pochemu'] and len([c for c in fx.calls if c[0] != 'polnyj']) == 2
    assert fx.jl('plan-clean.json') == plan_opus()


def test_timeout_gives_reason_without_retry(fx):
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk('', timeout=True, tekst=''), polnyj_fn=fx.polnyj(OV_BETTER), r=ON)
    assert itog['prinyato'] is False and 'не ответил за 900 с' in itog['pochemu'] and itog['popytok'] == 1


def test_count_failure_keeps_opus(fx):
    itog = pg.step(fx.ctx, zapusk_fn=fx.zapusk(answer()), polnyj_fn=lambda c, plan_path=None, out='': 'etazhi: полный путь сторожа дольше 1200 с', r=ON)
    assert itog['prinyato'] is False and 'счёт плана GPT' in itog['pochemu'] and fx.jl('plan-clean.json') == plan_opus()


def test_any_crash_is_contained(fx):
    def boom(*a, **k):
        raise RuntimeError('сеть упала')
    itog = pg.step(fx.ctx, zapusk_fn=boom, polnyj_fn=fx.polnyj(OV_BETTER), r=ON)
    assert itog['prinyato'] is False and 'сбой шага: RuntimeError' in itog['pochemu'] and fx.jl('plan-clean.json') == plan_opus()


def test_daily_ceiling_stops_before_any_call(tmp_path):
    f = Fx(tmp_path, runs=True)
    f.runs_base.mkdir()
    (f.runs_base / pg.RUNS_FILE).write_text(''.join(json.dumps({'t': pg.time.time() - 60, 'job': str(i)}) + '\n' for i in range(3)), encoding='utf-8')
    itog = pg.step(f.ctx, zapusk_fn=f.zapusk(answer()), polnyj_fn=f.polnyj(OV_BETTER), r=dict(ON, max_v_sutki=3))
    assert itog['prinyato'] is False and 'потолок 3' in itog['pochemu'] and f.calls == [] and f.stages == []
    assert pg.sutki(f.runs_base) == 3


def test_each_call_is_counted_and_old_ones_are_not(tmp_path):
    f = Fx(tmp_path, runs=True)
    f.runs_base.mkdir()
    (f.runs_base / pg.RUNS_FILE).write_text(json.dumps({'t': pg.time.time() - 90000, 'job': 'old'}) + '\n', encoding='utf-8')
    pg.step(f.ctx, zapusk_fn=f.zapusk('мусор', answer()), polnyj_fn=f.polnyj(OV_BETTER), r=ON)
    assert pg.sutki(f.runs_base) == 2


# ── запуск codex и папка ───────────────────────────────────────────────────────────────────────────────────────────────

def test_sobrat_folder_and_task_text(tmp_path, fx):
    papka = pg.sobrat(tmp_path / 'p', fx.plans / fx.sid / 'plan.png', plan_opus(), 66.5, 'объявление', json.loads((fx.run / 'vlm2' / fx.sid / 'labels5.json').read_text(encoding='utf-8')))
    assert sorted(p.name for p in papka.iterdir()) == ['list.png', 'plan.json', 'zadanie.txt']
    plan = json.loads((papka / 'plan.json').read_text(encoding='utf-8'))
    assert 'furniture' not in plan['levels'][0] and 'stairs' not in plan['levels'][0]
    t = (papka / 'zadanie.txt').read_text(encoding='utf-8')
    assert t.startswith('You are given a floor plan image') and 'make the vector' in t and 'do not fit areas' in t
    assert 'Total area of the apartment: 66.5 m2 (source: объявление)' in t and "r1: name='Кухня', area=6.0" in t and 'Кухня / kitchen / printed area 6.0' in t and '35.3/65.3' in t


def test_task_text_is_the_agreed_v2_no_shift_limits():
    t = pg.TASK_PATH.read_text(encoding='utf-8')
    assert 'make the vector\'s shape match the image exactly' in t and 'Do not adjust anything to match printed areas' in t
    assert ' cm' not in t and 'centimet' not in t.lower() and 'at most' not in t.lower()   # ни слова про предел сдвига (меньше ограничений — слово владельца)


def test_zapusk_command_and_stdin(tmp_path):
    (tmp_path / 'zadanie.txt').write_text('TASK', encoding='utf-8')
    seen = {}

    def fake(cmd, stdin=None, stdout=None, stderr=None, timeout=None, env=None):
        seen.update(cmd=cmd, stdin=stdin.read(), timeout=timeout)
        (tmp_path / 'otvet.txt').write_text('```json\n{}\n```', encoding='utf-8')
        stdout.write(b'x\ntokens used\n12,345\n')
        return subprocess.CompletedProcess(cmd, 0)
    out = pg.zapusk(tmp_path, dict(ON, timeout_s=77), run=fake)
    c = seen['cmd']
    assert c[0].endswith('codex-sol') and c[1:3] == ['-c', 'model_reasoning_effort="high"'] and '-s' in c and c[c.index('-s') + 1] == 'read-only'
    assert '--skip-git-repo-check' in c and '--ephemeral' in c and c[c.index('-C') + 1] == str(tmp_path) and c[c.index('-i') + 1] == 'list.png'
    assert c[c.index('-o') + 1] == str(tmp_path / 'otvet.txt') and c[-1] == '-' and seen['stdin'] == b'TASK' and seen['timeout'] == 77.0
    assert out['rc'] == 0 and out['tokeny'] == 12345 and out['tekst'].startswith('```json') and out['timeout'] is False


def test_zapusk_timeout_and_missing_program(tmp_path):
    (tmp_path / 'zadanie.txt').write_text('T', encoding='utf-8')

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)
    assert pg.zapusk(tmp_path, ON, run=slow)['timeout'] is True

    def none(cmd, **kw):
        raise FileNotFoundError('codex-sol')
    o = pg.zapusk(tmp_path, ON, run=none)
    assert o['rc'] == 127 and o['tekst'] == '' and 'FileNotFoundError' in o['oshibka']


def test_install_other_folder_keeps_put_agent_and_chain_source(tmp_path):
    """`try_polnyj.install(…, src)` — GPT-результат ложится на места раннера, `put-agent/` (до полного пути) не перетирается."""
    opus, run = tmp_path / 'run' / 's' / 'opus', tmp_path / 'run'
    (opus / 'put-agent').mkdir(parents=True)
    for n in ('plan-clean.json', 'overlay.json', 'guard.json'):
        (opus / n).write_text('"opus"', encoding='utf-8')
        (opus / 'put-agent' / n).write_text('"agent"', encoding='utf-8')
    wd = opus / 'proverka-gpt' / 'polnyj'
    wd.mkdir(parents=True)
    for n in ('plan-clean.json', 'overlay.json', 'guard.json'):
        (wd / n).write_text('"gpt"', encoding='utf-8')
    (wd / 'itog.json').write_text('{"verdict": "проверено"}', encoding='utf-8')
    tp.install(opus, run, 'proverka-gpt/polnyj')
    assert (opus / 'plan-clean.json').read_text(encoding='utf-8') == '"gpt"' and (opus / 'put-agent' / 'plan-clean.json').read_text(encoding='utf-8') == '"agent"'


def test_polnyj_main_accepts_plan_and_out_arguments():
    """`try_polnyj.main` знает `--plan`/`--out`; без них — как было (по умолчанию `polnyj/`, план агента)."""
    import inspect
    sig = inspect.signature(tp.compute)
    assert list(sig.parameters)[:6] == ['snap', 'run', 'sid', 'plans', 'plan_path', 'out'] and sig.parameters['out'].default == 'polnyj' and sig.parameters['plan_path'].default is None
    assert 'schitat' in dir(tp) and 'step' in dir(tp)


def test_chain_is_wired_after_polnyj_and_off_by_default():
    src = (ROOT / 'tools' / 'floorplan' / 'try_etazhi.py').read_text(encoding='utf-8')
    a, b = src.index("chain.get('polnyj'"), src.index("chain.get('proverka_gpt'")
    assert a < b < src.index("stage('export')") and "'agent' not in chain" in src[b:b + 200]
