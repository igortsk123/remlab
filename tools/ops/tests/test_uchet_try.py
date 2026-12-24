"""Учёт правил /try (T-20261130-r2-uchet-pravil-try; совет 122 § 1): `try_rules` реестра — проверка `rule_registry_audit.audit_try`, область сторожа выключателей
расширена на `tools/floorplan/**/*.json`. Хороший молчит (реальный реестр чист; правило с парой тестов, флагом и кодом — без ошибок), плохой ловится
(новое правило без пары, порог превышен, runtime против флага, блок без enabled, потребителя нет, файл правил /try не отнесён, выключатель /try мимо реестра).
$0, без сети; временное — tmp_path. Запуск: `python -m pytest tools/ops/tests/test_uchet_try.py -q -p no:cacheprovider`."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rule_registry_audit as RA  # noqa: E402
import rule_switch_guard as SG  # noqa: E402

ROOT = Path(RA.ROOT)
FL = 'tools/floorplan/x_rules.json'


def mir(tmp: Path, flag_val=True) -> Path:
    """Мини-репо: код с потребителем, тест с парой, файл правил /try."""
    (tmp / 'tools/floorplan').mkdir(parents=True)
    (tmp / 'tools/floorplan/x.py').write_text('def pravilo(p):\n    return p\n\n\ndef main():\n    return pravilo(1)\n', encoding='utf-8')
    (tmp / FL).write_text(json.dumps({'a': {'enabled': flag_val}, 'b': True, 'blok': {'porog': 3}}), encoding='utf-8')
    (tmp / 'tests').mkdir()
    (tmp / 'tests/test_x.py').write_text('def test_horoshij():\n    pass\n\n\ndef test_plohoj():\n    pass\n', encoding='utf-8')
    return tmp


def pr(rid='R-TRY-X', **kw):
    d = {'rule_id': rid, 'title': 't', 'source': ['s'], 'consumer': 'tools/floorplan/x.py:pravilo', 'runtime': 'enforce', 'flag': FL + '#a',
         'test': '', 'test_positive': 'tests/test_x.py::test_horoshij', 'test_negative': 'tests/test_x.py::test_plohoj'}
    d.update(kw)
    return d


def audit(root: Path, rules, porog=None, ci='tests/test_x.py'):
    probs = []
    reg = {'rules': [], 'try_rules': rules, 'try_porog': porog if porog is not None else {'bez_pary_max': 0, 'bez_pary_known': []}}
    t = RA.audit_try(reg, str(root), ci, lambda rid, cls, why, error=False: probs.append((rid, cls, why, error)))
    return t, [p for p in probs if p[3]], probs


# ── хороший молчит ──

def test_realnyj_reestr_chist_i_pechataet_svodku():
    res = RA.audit(root=str(ROOT))
    errs = [p for p in res['problems'] if p['error'] and (p['rule_id'].startswith('R-TRY') or p['rule_id'] == 'правила /try')]
    assert errs == [], errs
    t = res['try']
    assert t['n'] >= 40 and len(t['vkl']) + len(t['vykl']) == t['n'] and len(t['bez_pary']) <= t['porog']
    text, _ = RA.report(res)
    assert 'правила /try:' in text and 'без пары тестов' in text and 'выкл:' in text


def test_pravilo_s_paroj_flagom_i_kodom_bez_oshibok(tmp_path):
    t, errs, _ = audit(mir(tmp_path), [pr()])
    assert errs == [] and t['vkl'] == ['R-TRY-X'] and t['bez_pary'] == []


def test_vykl_flag_i_runtime_off_eto_vykl_ne_oshibka(tmp_path):
    t, errs, _ = audit(mir(tmp_path, flag_val=False), [pr(runtime='off')])
    assert errs == [] and t['vykl'] == ['R-TRY-X']


def test_bez_pary_v_known_v_poroge_ne_oshibka(tmp_path):
    t, errs, _ = audit(mir(tmp_path), [pr(test_negative='')], {'bez_pary_max': 1, 'bez_pary_known': ['R-TRY-X']})
    assert errs == [] and t['bez_pary'] == ['R-TRY-X']


# ── плохой ловится ──

def test_novoe_bez_pary_vne_known_krasnyj(tmp_path):
    _, errs, _ = audit(mir(tmp_path), [pr(test_negative='')], {'bez_pary_max': 1, 'bez_pary_known': []})
    assert any('новое правило без пары' in e[2] for e in errs), errs


def test_bez_pary_bolshe_poroga_krasnyj(tmp_path):
    _, errs, _ = audit(mir(tmp_path), [pr(test_negative=''), pr('R-TRY-Y', test_positive='')], {'bez_pary_max': 1, 'bez_pary_known': ['R-TRY-X', 'R-TRY-Y']})
    assert any('> порога' in e[2] for e in errs), errs


def test_menshe_poroga_podskazka_opustit(tmp_path):
    t, errs, _ = audit(mir(tmp_path), [pr()], {'bez_pary_max': 2, 'bez_pary_known': ['R-TRY-A', 'R-TRY-B']})
    assert errs == [] and 'опусти' in t.get('opusti', '')


def test_net_poroga_krasnyj(tmp_path):
    probs = []
    RA.audit_try({'try_rules': [pr()]}, str(mir(tmp_path)), '', lambda *a, **k: probs.append(a))
    assert any('try_porog' in p[2] for p in probs)


def test_runtime_protiv_flaga_krasnyj(tmp_path):
    _, errs, _ = audit(mir(tmp_path, flag_val=False), [pr(runtime='enforce')])
    assert any('противоречит флагу' in e[2] for e in errs), errs


def test_flag_blok_bez_enabled_krasnyj(tmp_path):
    _, errs, _ = audit(mir(tmp_path), [pr(flag=FL + '#blok')])
    assert any('блок без enabled' in e[2] for e in errs), errs


def test_potrebitelya_net_ili_ne_vyzyvaetsya_krasnyj(tmp_path):
    root = mir(tmp_path)
    _, errs, _ = audit(root, [pr(consumer='tools/floorplan/x.py:netu')])
    assert any('не определён' in e[2] for e in errs), errs
    _, errs, _ = audit(root, [pr(consumer='tools/floorplan/x.py:main')])
    assert any('не вызывает' in e[2] for e in errs), errs


def test_test_ne_najden_i_povtor_id_krasnyj(tmp_path):
    _, errs, _ = audit(mir(tmp_path), [pr(test_positive='tests/test_x.py::test_netu'), pr()])
    assert any('не найдена' in e[2] for e in errs) and any('повторяется' in e[2] for e in errs), errs


def test_ne_v_ci_tolko_zametka(tmp_path):
    t, errs, probs = audit(mir(tmp_path), [pr()], ci='')
    assert errs == [] and t['ne_v_ci'] and any('не прописан в ci.yml' in p[2] for p in probs)


# ── тест в CI: строкой или папкой pytest (T-20261130-r1-ci-bystree перевёл job на `pytest <папка>`) ──

CI_PAPKA = '\n'.join([
    '  floorplan:',
    '    steps:',
    '      - run: python -m pytest tests/floorplan -q -p no:cacheprovider',
    '      # test_staryj: прежняя строка по файлу — комментарий, не прогон',
    '      # - run: python -m pytest tools/zakomm -q',
    '      - run: python -m pytest tools/ops/tests --ignore=tools/ops/tests/tyazh -q -p no:cacheprovider   # папкой',
    '      - run: cd services/kdb && python -m pytest -q -p no:cacheprovider',
    '      - run: python tools/one/test_odin.py',
    '      - run: python -m pytest tools/para/test_para.py -k horosh -q',
])


@pytest.mark.parametrize('ref', [
    'tests/floorplan/test_x.py::test_horoshij',               # файл в папке pytest
    'tests/floorplan/glubzhe/test_y.py',                      # pytest идёт в подпапки
    'tools/ops/tests/test_sroki.py::test_poryadok',           # вторая папка, после опций
    'services/kdb/tests/test_k.py::test_a',                    # cd X && pytest без пути = папка X
    'tools/one/test_odin.py',                                  # строкой, как раньше
    'tools/para/test_para.py::test_horosh',                    # файлом pytest
])
def test_v_ci_papkoj_ili_strokoj_horoshij(ref):
    assert RA.v_ci(ref, CI_PAPKA), ref


@pytest.mark.parametrize('ref', [
    'tests/other/test_x.py::test_a',                           # папки нет в ci.yml
    'tools/zakomm/test_z.py',                                  # папка только в комментарии
    'tools/ops/tests/tyazh/test_t.py',                         # под --ignore
    'tests/floorplan/helper.py',                               # pytest такой файл не собирает
    'tests/floorplan/test_x.py::pomoshchnik',                  # функция не test* — pytest её не вызовет
    'tests/floorplanx/test_x.py',                              # похожий префикс — не та папка
    '',
])
def test_v_ci_mimo_krasnyj(ref):
    assert not RA.v_ci(ref, CI_PAPKA), ref


def test_v_ci_audit_try_papka_ne_zametka(tmp_path):
    """В audit_try тест из папки, которую гоняет pytest, — не «не в ci»; та же папка закомментирована — снова заметка."""
    root = mir(tmp_path)
    t, errs, _ = audit(root, [pr()], ci='      - run: python -m pytest tests -q')
    assert errs == [] and t['ne_v_ci'] == []
    t, _, _ = audit(root, [pr()], ci='      # - run: python -m pytest tests -q')
    assert t['ne_v_ci']


# ── сторож выключателей: область tools/floorplan/**, try_rules ──

def _sg(root: Path, reg, scan, skip=None, known=()):
    r = root / 'tools/scout/rules'
    r.mkdir(parents=True, exist_ok=True)
    (r / 'rule-registry.json').write_text(json.dumps(reg), encoding='utf-8')
    (r / 'switch-settings.json').write_text(json.dumps({'scan': scan, 'skip_files': skip or {}, 'settings': {}}), encoding='utf-8')
    (r / 'switch-guard-threshold.json').write_text(json.dumps({'max_uncovered': len(known), 'known': list(known)}), encoding='utf-8')
    return SG.guard(str(root), str(r / 'rule-registry.json'), str(r / 'switch-settings.json'), str(r / 'switch-guard-threshold.json'))


def test_sg_vyklyuchatel_try_v_reestre_ok(tmp_path):
    root = mir(tmp_path)
    res = _sg(root, {'rules': [], 'try_rules': [pr(flags=[FL + '#b'])]}, [FL])
    assert res['errors'] == [] and res['in_registry'] == 2, res


def test_sg_vyklyuchatel_try_mimo_reestra_krasnyj(tmp_path):
    root = mir(tmp_path)
    res = _sg(root, {'rules': [], 'try_rules': [pr()]}, [FL])
    assert any('НОВЫЙ выключатель' in e and '#b' in e for e in res['errors']), res


def test_sg_novyj_fajl_pravil_v_floorplan_gluboko_ne_otnesen_krasnyj(tmp_path):
    root = mir(tmp_path)
    (root / 'tools/floorplan/etazhi/rules').mkdir(parents=True)
    (root / 'tools/floorplan/etazhi/rules/novoe.json').write_text('{"enabled": true}', encoding='utf-8')
    res = _sg(root, {'rules': [], 'try_rules': [pr(flags=[FL + '#b'])]}, [FL])
    assert any('tools/floorplan/etazhi/rules/novoe.json не отнесён' in e for e in res['errors']), res
    res = _sg(root, {'rules': [], 'try_rules': [pr(flags=[FL + '#b'])]}, [FL], {'tools/floorplan/etazhi/*': 'проба — данные'})
    assert res['errors'] == [], res


# ── перевод строки в конце — отказ: `$` в ^…$ пропускал «…\n», проверки — fullmatch (директор 24.12) ──
def test_try_rule_id_s_perevodom_stroki_krasnyj(tmp_path):
    _, errs, _ = audit(mir(tmp_path), [pr(rid="R-TRY-X\n")])
    assert any("не по шаблону" in e[2] for e in errs), errs
