"""Строка обхода «переделка выключена в dop.json» (`~/.local/bin/obhod-shablon`, stroki_peredelki). Было 14.12: во всех пачках к5 стояло
peredelka=false — отклонённые ни разу не переделывались, и никто этого не видел.
  python -m pytest tools/ops/tests/test_obhod_shablon_peredelka.py -q
Нет шаблона на машине (CI) — тесты пропускаются."""
import importlib.machinery
import importlib.util
import json
import os
import time

import pytest

SHABLON = os.path.expanduser('~/.local/bin/obhod-shablon')
if not os.path.exists(SHABLON):
    pytest.skip('нет obhod-shablon на этой машине', allow_module_level=True)

_ld = importlib.machinery.SourceFileLoader('obhod_shablon_per', SHABLON)
OS = importlib.util.module_from_spec(importlib.util.spec_from_loader('obhod_shablon_per', _ld))
_ld.exec_module(OS)


def pachka(koren, imya, dop, status, ch_ago=0):
    papka = koren / imya
    (papka / '1_100').mkdir(parents=True)
    (papka / 'dop.json').write_text(json.dumps(dop))
    p = papka / '1_100' / 'pasport.json'
    p.write_text(json.dumps({'shagi': [{'imya': 'gen', 'status': status}]}))
    t = time.time() - ch_ago * 3600
    os.utime(p, (t, t))


def test_vyklyuchena_i_est_otklonennye__vosklicatelnyj(tmp_path):
    pachka(tmp_path, 'k5-s1', {'peredelka': False}, 'ne_proshla')
    [stroka] = OS.stroki_peredelki(str(tmp_path))
    assert stroka.startswith('❗') and 'переделка выключена в dop' in stroka and 's1 1' in stroka.replace('\\', '')


@pytest.mark.parametrize('dop, status, ch_ago', [
    ({'peredelka': True}, 'ne_proshla', 0),        # переделка включена
    ({}, 'ne_proshla', 0),                         # ключа нет — в run.py по умолчанию включена
    ({'peredelka': False}, 'proshla', 0),          # отклонённых нет
    ({'peredelka': False}, 'ne_proshla', 48),      # старая пачка
])
def test_tihie_sluchai(tmp_path, dop, status, ch_ago):
    pachka(tmp_path, 'k5-s1', dop, status, ch_ago)
    assert OS.stroki_peredelki(str(tmp_path)) == []


def test_bityj_dop_ne_molchit(tmp_path):
    (tmp_path / 'k5-s9').mkdir()
    (tmp_path / 'k5-s9' / 'dop.json').write_text('{')
    assert 'не прочитана' in OS.stroki_peredelki(str(tmp_path))[0]
