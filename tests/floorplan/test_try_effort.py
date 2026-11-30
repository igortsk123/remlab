"""T-20261130-effort-po-kachestvu: уровень размышления агента-чертёжника /try — по вердикту OpenCV листа, кодом (владелец TG 2647/2648) — без сети и агента.

Что проверяется: три вердикта → уровни (плохой high — TG 2793, граница high, хороший medium); оценка упала / нет вердикта / лист не читается → net_ocenki (high); правило
выключено → TRIAL_AGENT_EFFORT, иначе medium (как раньше); правило включено — оно главнее окружения, окружение пишется «перекрыто»; −контроль: подменённый вердикт
МЕНЯЕТ уровень, а подмена окружения при включённом правиле — нет; кривой файл правила → умолчания; запись `etazhi/effort.json`, шаг трассы, повтор берёт запись;
поле результата `etazhi.effort`; проводка в `try_etazhi.agent_step` (`--agent-effort`) и в строку срока `calls.jsonl`."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import try_effort as ef  # noqa: E402


def rez(verdict, main=''):
    """Подмена `try_uluchshatel.reshenie`: вердикт листа без OpenCV."""
    return lambda sheet: {'nuzhno': verdict == 'плохой', 'verdict': verdict, 'main': main, 'reasons': main, 'flags': [], 'mnogo_planov': False}


def boom(sheet):
    raise RuntimeError('оценка упала')


def mk(tmp_path):
    sheet = tmp_path / 'sheet.png'
    sheet.write_bytes(b'not-an-image')
    return SimpleNamespace(wd=tmp_path / 'wd', sheet=sheet, job_id='AbCdEfGhIjKlMnOpQrStUv')


ON = dict(ef.DEFAULTS)
OFF = dict(ef.DEFAULTS, enabled=False)


def test_tri_verdikta_tri_urovnya():
    for v, want in (('плохой', 'high'), ('граница', 'high'), ('хороший', 'medium')):              # TG 2793: плохой — high (xhigh не укладывался в 10 мин)
        r = ef.vybrat(ON, ef.otsenka('x', rez(v, 'размыто' if v != 'хороший' else '')), env={})
        assert (r['effort'], r['istochnik'], r['kachestvo']['verdict']) == (want, 'pravilo', v)
    assert ef.vybrat(ON, ef.otsenka('x', rez('плохой', 'размыто')), env={})['kachestvo']['prichina'] == 'размыто'


def test_otsenka_upala_net_otsenki():
    for fn in (boom, rez('нет'), lambda s: {}):
        o = ef.otsenka('x', fn)
        assert o['verdict'] == 'нет'
        r = ef.vybrat(ON, o, env={})
        assert (r['effort'], r['istochnik']) == ('high', 'net_ocenki')
    assert ef.vybrat(dict(ON, net_ocenki='medium'), ef.otsenka('x', boom), env={})['effort'] == 'medium'     # уровень «нет оценки» — тоже из правила, не из кода


def test_pravilo_glavnee_okruzheniya_i_perekryto():
    env = {ef.ENV: 'low'}
    r = ef.vybrat(ON, ef.otsenka('x', rez('хороший')), env)
    assert (r['effort'], r['istochnik'], r['perekryto']) == ('medium', 'pravilo', 'low')
    r = ef.vybrat(ON, ef.otsenka('x', boom), env)                                                          # нет оценки + env: правило (net_ocenki), env перекрыт
    assert (r['effort'], r['istochnik'], r['perekryto']) == ('high', 'net_ocenki', 'low')
    assert ef.vybrat(ON, ef.otsenka('x', rez('хороший')), {})['perekryto'] is None


def test_pravilo_vykl_kak_ranshe():
    o = ef.otsenka('x', rez('плохой', 'фото'))
    r = ef.vybrat(OFF, o, {ef.ENV: 'high'})
    assert (r['effort'], r['istochnik'], r['perekryto']) == ('high', 'env', None)
    r = ef.vybrat(OFF, o, {})
    assert (r['effort'], r['istochnik']) == ('medium', 'umolchanie')
    assert ef.vybrat(OFF, o, {ef.ENV: '  '})['effort'] == 'medium'                                       # пустое окружение — не уровень


def test_kontrol_minus_podmena_verdikta_menyaet_uroven():
    a = ef.vybrat(ON, ef.otsenka('x', rez('плохой')), {})['effort']
    b = ef.vybrat(ON, ef.otsenka('x', rez('хороший')), {})['effort']
    assert a != b and (a, b) == ('high', 'medium')
    assert ef.vybrat(ON, ef.otsenka('x', rez('плохой')), {ef.ENV: 'low'})['effort'] == a                    # подмена env при включённом правиле уровень не меняет


def test_pravila_fajl(tmp_path):
    p = tmp_path / 'r.json'
    assert ef.rules(p) == ef.DEFAULTS                                                                      # нет файла — умолчания
    p.write_text('{не json', encoding='utf-8')
    assert ef.rules(p) == ef.DEFAULTS
    p.write_text(json.dumps({'enabled': False, 'plohoj': 'max', 'granica': 'мусор', 'horoshij': 'low', 'net_ocenki': 5}), encoding='utf-8')
    r = ef.rules(p)
    assert r == dict(ef.DEFAULTS, enabled=False, plohoj='max', horoshij='low')                              # мусорное поле — умолчание, остальные берутся
    p.write_text('[1]', encoding='utf-8')
    assert ef.rules(p) == ef.DEFAULTS


def test_pravila_v_repo_stoyat_po_slovu_vladeltsa():
    r = ef.rules()
    assert (r['enabled'], r['plohoj'], r['granica'], r['horoshij'], r['net_ocenki']) == (True, 'high', 'high', 'medium', 'high')


def test_resolve_pishet_zapis_i_shag_trassy(tmp_path):
    ctx = mk(tmp_path)
    rp = tmp_path / 'r.json'
    rp.write_text(json.dumps(ef.DEFAULTS), encoding='utf-8')
    rec = ef.resolve(ctx, env={ef.ENV: 'low'}, reshenie=rez('граница', 'под углом'), rules_path=rp)
    assert (rec['effort'], rec['istochnik'], rec['perekryto']) == ('high', 'pravilo', 'low')
    disk = json.loads((ctx.wd / 'etazhi' / ef.FILE).read_text(encoding='utf-8'))
    assert disk['effort'] == 'high' and disk['kachestvo'] == {'verdict': 'граница', 'prichina': 'под углом'} and disk['pravilo_vklyucheno'] is True
    assert ef.read(ctx)['effort'] == 'high'
    tr = list(ctx.wd.rglob('trace-try.jsonl'))
    assert len(tr) == 1
    rows = [json.loads(x) for x in tr[0].read_text(encoding='utf-8').splitlines() if x.strip()]
    assert [x['stepName'] for x in rows] == [ef.STEP] and 'high' in json.dumps(rows[0], ensure_ascii=False)
    again = ef.resolve(ctx, env={}, reshenie=boom, rules_path=rp)                                          # повтор фазы: берёт запись, оценку не пересчитывает
    assert again['effort'] == 'high' and again['at'] == rec['at']
    assert len(tr[0].read_text(encoding='utf-8').splitlines()) == 1


def test_resolve_pravilo_smeneno_pereschet(tmp_path):
    ctx = mk(tmp_path)
    rp = tmp_path / 'r.json'
    rp.write_text(json.dumps(ef.DEFAULTS), encoding='utf-8')
    assert ef.resolve(ctx, env={}, reshenie=rez('хороший'), rules_path=rp)['effort'] == 'medium'
    rp.write_text(json.dumps(dict(ef.DEFAULTS, enabled=False)), encoding='utf-8')
    r = ef.resolve(ctx, env={ef.ENV: 'high'}, reshenie=rez('хороший'), rules_path=rp)
    assert (r['effort'], r['istochnik']) == ('high', 'env')


def test_resolve_ne_roniyaet_pri_oshibke(tmp_path):
    ctx = mk(tmp_path)
    rp = tmp_path / 'r.json'
    rp.write_text(json.dumps(ef.DEFAULTS), encoding='utf-8')
    r = ef.resolve(ctx, env={}, reshenie=boom, rules_path=rp)
    assert (r['effort'], r['istochnik'], r['kachestvo']['verdict']) == ('high', 'net_ocenki', 'нет')           # TG 2650: не посчиталось — худший случай (с 30.11 ночи high, ответ 125), НЕ medium
    assert 'оценка упала' in r['kachestvo']['prichina']                                                            # причина сбоя — в записи
    tr = list(ctx.wd.rglob('trace-try.jsonl'))
    rows = [json.loads(x) for x in tr[0].read_text(encoding='utf-8').splitlines() if x.strip()]
    assert [x['stepName'] for x in rows] == [ef.STEP]                                                              # строка в журнале шагов есть и при сбое оценки
    out = json.dumps(rows[0], ensure_ascii=False)
    assert 'net_ocenki' in out and 'high' in out and 'оценка упала' in out
    assert ef.read(ctx)['effort'] == 'high'
    bad = SimpleNamespace(wd=tmp_path / 'wd2', sheet=tmp_path / 'net-takogo.png', job_id='x')                # листа нет — тоже перестраховка, без падения
    r2 = ef.resolve(bad, env={}, rules_path=rp)
    assert (r2['effort'], r2['istochnik']) == ('high', 'net_ocenki')


def test_stroka_rezultata():
    rec = {'kachestvo': {'verdict': 'плохой', 'prichina': 'фото'}, 'effort': 'xhigh', 'istochnik': 'pravilo', 'perekryto': 'low'}
    assert ef.stroka(rec) == {'kachestvo': 'плохой', 'prichina': 'фото', 'effort': 'xhigh', 'istochnik': 'pravilo', 'perekryto': 'low'}
    rec2 = {'kachestvo': {'verdict': 'хороший', 'prichina': ''}, 'effort': 'medium', 'istochnik': 'umolchanie', 'perekryto': None}
    assert ef.stroka(rec2) == {'kachestvo': 'хороший', 'prichina': '', 'effort': 'medium', 'istochnik': 'umolchanie'}
    assert ef.stroka(None) is None and ef.stroka({'effort': 'мусор'}) is None


def test_urovni_iz_spiska_agenta():
    """Допустимые уровни правила — те же, что принимает `claude --effort` у агента (`opus_agent.EFFORTS`): иначе агент остановится с AgentStop."""
    import opus_agent
    assert tuple(opus_agent.EFFORTS) == ef.LEVELS
    assert {ef.DEFAULTS[k] for k in ('plohoj', 'granica', 'horoshij', 'net_ocenki')} <= set(ef.LEVELS)
