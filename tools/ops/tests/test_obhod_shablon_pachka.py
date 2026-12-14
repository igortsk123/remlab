"""«Пачка 75» шаблона обхода `~/.local/bin/obhod-shablon`: паспорта конвейеров к1–к5 лежат в `~/remlab-logs/konveyer-75/k*/<товар>/pasport.json`
(не только в `T-20261211-konveyer/progon-*`). Было 14.12: шаблон читал лишь progon-* — «свежайший паспорт 1798 мин», строка «⏱ устарело» врала.
  python -m pytest tools/ops/tests/test_obhod_shablon_pachka.py -q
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

_ld = importlib.machinery.SourceFileLoader('obhod_shablon_p', SHABLON)
OS = importlib.util.module_from_spec(importlib.util.spec_from_loader('obhod_shablon_p', _ld))
_ld.exec_module(OS)


def pasport(papka, status, mi_ago=0):
    os.makedirs(papka, exist_ok=True)
    p = os.path.join(papka, 'pasport.json')
    json.dump({'itog': {'status': status}}, open(p, 'w'))
    t = time.time() - mi_ago * 60
    os.utime(p, (t, t))


def test_pasporta_konvejerov_75_chitayutsya(tmp_path, monkeypatch):
    monkeypatch.setattr(OS, 'KONV', str(tmp_path / 'staryj'))
    monkeypatch.setattr(OS, 'KONV75', str(tmp_path / 'k75'))
    pasport(tmp_path / 'staryj' / 'progon-a' / '1_100', 'ne_gotovo', mi_ago=1800)      # старая выкладка
    pasport(tmp_path / 'k75' / 'k1' / '1_200', 'gotovo', mi_ago=5)                      # свежий паспорт к1
    cnt, n, mt = OS.pachka75()
    assert n == 2 and cnt == {'ne_gotovo': 1, 'gotovo': 1}
    assert (time.time() - mt) / 60 < 10, 'свежайший паспорт — из konveyer-75, а не 1800 мин назад'


def test_svezhee_pobezhdaet_na_odnom_tovare(tmp_path, monkeypatch):
    monkeypatch.setattr(OS, 'KONV', str(tmp_path / 'staryj'))
    monkeypatch.setattr(OS, 'KONV75', str(tmp_path / 'k75'))
    pasport(tmp_path / 'staryj' / 'progon-a' / '1_100', 'ne_gotovo', mi_ago=3000)
    pasport(tmp_path / 'k75' / 'k4' / '1_100', 'gotovo', mi_ago=1)
    cnt, n, _ = OS.pachka75()
    assert n == 1 and cnt == {'gotovo': 1}


def test_istochniki_pokazyvaet_svezhij_pasport(tmp_path, monkeypatch):
    monkeypatch.setattr(OS, 'KONV', str(tmp_path / 'staryj'))
    monkeypatch.setattr(OS, 'KONV75', str(tmp_path / 'k75'))
    pasport(tmp_path / 'k75' / 'k2' / '9_9', 'gotovo', mi_ago=2)
    rows = OS.istochniki('', {}, time.time())
    pr = [r for r in rows if r[0].startswith('Пачка 75')][0]
    assert pr[2] is not None and pr[2] < 10
