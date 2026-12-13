"""Висячая запятая в ответе читалки не даёт отказ чтения (tools/floorplan/zapyataya.py). Фикстура — настоящий ответ 13.12 (лист e008):
`"notes": "…",` перед `}` — боевой разбор вернул пусто, лист ушёл «отказ: ответ не разобрался»."""
import ast
import json
import os
import re
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, '..', '..', 'tools', 'floorplan')
sys.path.insert(0, TOOLS)
import dorabotka_core as C  # noqa: E402
import zapyataya as ZP  # noqa: E402

E008 = open(os.path.join(HERE, 'fixtures', 'otvet_visyachaya_zapyataya.txt'), encoding='utf-8').read()


def extract_json_snimka(raw):
    """Разбор раннера из снимка (vetka_a_eval.extract_json, в git его нет) — дословно."""
    m = re.search(r'```(?:json|text)?\s*(\{.*?\})\s*```', raw, re.S)
    t = m.group(1) if m else None
    if t is None:
        i, j = raw.find('{'), raw.rfind('}')
        t = raw[i:j + 1] if i >= 0 and j > i else None
    try:
        return json.loads(t) if t else None
    except Exception:
        return None


def runner():
    E = types.SimpleNamespace(extract_json=extract_json_snimka)
    ZP.vstroit(E)
    ZP.vstroit(E)                                                 # повторный вызов не оборачивает дважды
    return E


def test_e008_razbiraetsya_i_schitaetsya():
    assert extract_json_snimka(E008) is None                      # без защиты — отказ
    E = runner()
    d = E.extract_json(E008)
    assert [len(d['levels'][0][k]) for k in ('walls', 'openings', 'rooms')] == [17, 6, 5]
    assert ZP.skolko(E, E008) == 1 and E.extract_json.prezhnij is extract_json_snimka


def test_dorabotat_terpit_tu_zhe_zapyatuyu(capsys):
    assert C.extract_json(E008)['version'] == 1
    assert 'исправлена запятая' in capsys.readouterr().out


def test_celyj_otvet_ne_trogaem():
    ok = '```json\n{"a": "x,}", "b": [1, 2]}\n```'
    E = runner()
    assert E.extract_json(ok) == {'a': 'x,}', 'b': [1, 2]} and ZP.skolko(E, ok) == 0
    assert ZP.pochinit(ok) == (ok, 0)                             # запятая ВНУТРИ строки — не наша


def test_zapyataya_v_stroke_cela_ryadom_s_visyachej():
    assert runner().extract_json('{"a": "x,]", "b": [1, 2,], }') == {'a': 'x,]', 'b': [1, 2]}


@pytest.mark.parametrize('bitoe', ['{"a": 1', '{"a": 1 "b": 2}', '{"a": [,]}', '{,}', '{"a": 1,,}', '{"a":,}', "{'a': 1,}", 'нет плана'])
def test_prochee_bitoe_ostaetsya_otkazom(bitoe):
    E = runner()
    assert E.extract_json(bitoe) is None and ZP.skolko(E, bitoe) == 0
    with pytest.raises(C.PlanError):
        C.extract_json(bitoe)


def test_runner_vstraivaet_i_pishet_v_zhurnal():
    src = open(os.path.join(TOOLS, 'etazhi', 'run_sb100.agent.py'), encoding='utf-8').read()
    calls = [n.func.attr for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and getattr(n.func.value, 'id', None) == 'ZP']
    assert sorted(calls) == ['skolko', 'vstroit'] and 'исправлена запятая' in src
