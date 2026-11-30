"""Трейс шага агента несёт «лист для модели»: размер до/после, p10 зазора до/после, k и почему (TG 2671, T-20261130-risuyushchij-v5)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import try_trace as TT  # noqa: E402


def _wd(tmp_path, job_id, row):
    sid = TT.sid_of(job_id)
    d = tmp_path / 'etazhi' / 'run' / 'vetka-a'
    d.mkdir(parents=True)
    (d / 'calls.jsonl').write_text(json.dumps({'id': sid + '__b', 'called': True, 'ok': True, 'sec': 5, 'model': 'claude-opus-5-5', **row}, ensure_ascii=False) + '\n', encoding='utf-8')
    return tmp_path


def test_agent_step_has_list_for_model(tmp_path):
    row = {'razmer_do': [1000, 800], 'razmer_posle': [1840, 1472], 'k': 1.84, 'k_pochemu': 'проходы', 'p10_do': 30.4, 'p10_posle': 56.0, 'kontrast': 'да', 'kontrast_clip': 1.2}
    steps = TT.collect(_wd(tmp_path, 'abcdef0123456789', row), 'abcdef0123456789')
    st = [s for s in steps if s['stepName'] == 'try_agent']
    assert len(st) == 1
    lm = st[0]['params']['listForModel']
    assert lm['k'] == 1.84 and lm['k_pochemu'] == 'проходы' and lm['p10_do'] == 30.4 and lm['p10_posle'] == 56.0 and lm['razmer_posle'] == [1840, 1472]


def test_agent_step_without_fields_has_no_key(tmp_path):
    """−контроль: старые строки calls.jsonl (без полей листа) — шаг как раньше, ключа нет."""
    steps = TT.collect(_wd(tmp_path, 'abcdef0123456789', {}), 'abcdef0123456789')
    st = [s for s in steps if s['stepName'] == 'try_agent'][0]
    assert 'listForModel' not in st['params']
