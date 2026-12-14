"""Выбор учёток выше стопа читалки снимка → тревога (tools/ops/snimok_sverka.py#vybor_vyshe_stopa; советник 17 § 4, 13.12: стоп в снимке 60 %,
а учётки берутся до 97 % — задания упираются в стоп). Снимок и правила — временные, дата подставная."""
import ast
import calendar
import json
import os
import sys
import time
import types

import pytest

ROOT = os.path.join(os.path.dirname(__file__), '..', '..')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'floorplan'))
import snimok_sverka as SS  # noqa: E402
import worker as W  # noqa: E402

_AGENT = open(os.path.join(ROOT, 'tools', 'floorplan', 'opus_agent.py'), encoding='utf-8').read()
RAZBOR = ''.join(ast.get_source_segment(_AGENT, n) + '\n' for n in ast.parse(_AGENT).body      # настоящий разбор допуска — в подменный снимок
                 if getattr(n, 'name', None) in ('AgentStop', 'week_allow') or any(getattr(t, 'id', None) == 'ALLOW_RX' for t in getattr(n, 'targets', [])))

SEGODNYA = calendar.timegm(time.strptime('2026-12-12 12:00', '%Y-%m-%d %H:%M'))
ZAVTRA = SEGODNYA + 86400


def stend(tmp_path, nedelya: int, stop: int, allow: str = '', hard: str = '', s_dopuskom: bool = True) -> tuple[str, dict]:
    snap = tmp_path / 'snap'
    (snap / 'tools' / 'floorplan').mkdir(parents=True)
    kod = 'WEEK_STOP = %d                                       # %% недели\n' % stop + (RAZBOR if s_dopuskom else '')
    (snap / 'tools' / 'floorplan' / 'opus_agent.py').write_text(kod, encoding='utf-8')
    rules = tmp_path / 'uchetki.json'
    rules.write_text(json.dumps({'porog': {'nedelya': nedelya}, 'uchetki': [{'name': 'a', 'claude': 'c', 'limit': 'l'}]}), encoding='utf-8')
    env = {'UCHETKI_RULES': str(rules), 'OPUS_AGENT_WEEK_ALLOW': allow, 'OPUS_AGENT_WEEK_HARD': hard}
    return str(snap), env


def test_istekshij_dopusk_90_protiv_60_trevoga(tmp_path):
    snap, env = stend(tmp_path, 90, 60, '3000:2026-12-10/2026-12-11:TG5310', '90')
    t = SS.vybor_vyshe_stopa(snap, env, SEGODNYA)
    assert 'неделя < 90 %' in t and 'встаёт с 60 %' in t and 'TG5310' in t and 'на 2026-12-12 не действует' in t


def test_97_protiv_97_s_zhivym_dopuskom_tiho(tmp_path):
    snap, env = stend(tmp_path, 97, 60, '3000:2026-12-12/2026-12-13:TG6251', '97')
    assert SS.vybor_vyshe_stopa(snap, env, SEGODNYA) == ''


def test_stop_snimka_raven_vyboru_tiho_i_bez_dopuska(tmp_path):
    snap, env = stend(tmp_path, 97, 97)
    assert SS.vybor_vyshe_stopa(snap, env, SEGODNYA) == ''


@pytest.mark.parametrize('allow', ['3000:2026-12-12:TG6251', '3000:2026-12-11/2026-12-12:TG6251'])
def test_poslednij_den_dopuska_prosit_prodlit_a_zavtra_trevoga(tmp_path, allow):
    snap, env = stend(tmp_path, 97, 60, allow, '97')
    t = SS.vybor_vyshe_stopa(snap, env, SEGODNYA)
    assert t.startswith('продлить допуск') and 'на 2026-12-13 не действует' in t and 'с 60 %' in t
    assert 'встаёт с 60 %' in SS.vybor_vyshe_stopa(snap, env, ZAVTRA)


def test_dve_daty_ne_diapazon(tmp_path):
    snap, env = stend(tmp_path, 97, 60, '3000:2026-12-10/2026-12-14:TG6251', '97')
    assert 'встаёт с 60 %' in SS.vybor_vyshe_stopa(snap, env, SEGODNYA)


@pytest.mark.parametrize('allow,hard,s_dopuskom', [('', '97', True), ('3000:2026-12-12:TG1', '', True), ('3000:2026-12-12:TG1', '97', False)])
def test_dopusk_bez_potolka_i_snimok_bez_dopuskov_ne_podnimayut_stop(tmp_path, allow, hard, s_dopuskom):
    snap, env = stend(tmp_path, 97, 60, allow, hard, s_dopuskom)
    assert 'встаёт с 60 %' in SS.vybor_vyshe_stopa(snap, env, SEGODNYA)


@pytest.mark.parametrize('porcha', ['dopusk', 'pravila'])
def test_bitaya_nastrojka_ne_molchit(tmp_path, porcha):
    snap, env = stend(tmp_path, 97, 60, 'мусор' if porcha == 'dopusk' else '')
    if porcha == 'pravila':
        env['UCHETKI_RULES'] = str(tmp_path / 'net.json')
    assert 'не сверены' in SS.vybor_vyshe_stopa(snap, env, SEGODNYA)


def test_dopusk_razbiraet_snimok_a_ne_repozitorij(tmp_path):
    snap, env = stend(tmp_path, 97, 60, '3000:2026-12-12/2026-12-13:TG6251', '97', s_dopuskom=False)
    agent = os.path.join(snap, 'tools', 'floorplan', 'opus_agent.py')
    with open(agent, 'a', encoding='utf-8') as f:            # старый снимок: знает только одну дату и на двух падает
        f.write("def week_allow(s=None):\n    raise ValueError('снимок не понимает две даты')\n")
    t = SS.vybor_vyshe_stopa(snap, env, SEGODNYA)
    assert 'не сверены' in t and 'снимок не понимает две даты' in t
    assert not os.path.isdir(os.path.join(snap, 'tools', 'floorplan', '__pycache__'))


def test_vorker_pishet_trevogu_pri_starte(tmp_path, monkeypatch):
    snap, env = stend(tmp_path, 90, 60)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    stroki = []
    monkeypatch.setattr(W, 'log', stroki.append)
    W.sverit_vybor(types.SimpleNamespace(reader='etazhi', etazhi_snap=snap))
    assert len(stroki) == 1 and stroki[0].startswith('❗ ') and 'встаёт с 60 %' in stroki[0]
    W.sverit_vybor(types.SimpleNamespace(reader='pipeline', etazhi_snap=snap))
    assert len(stroki) == 1


def test_stroka_v_obhod_kod_vyhoda_prezhnij(tmp_path, monkeypatch, capsys):
    snap, env = stend(tmp_path, 90, 60)
    monkeypatch.setattr(SS, 'okruzhenie_sluzhby', lambda *a: env)
    monkeypatch.setattr(SS, 'proverit', lambda *a: {'ok': True, 'name': 's', 'files': 1, 'sums_sha': 'a' * 64, 'bad': [], 'prichiny': []})
    assert SS.main(['--snap', snap]) == 0
    out = capsys.readouterr().out
    assert 'сошёлся' in out and '❗ выбор учёток' in out
