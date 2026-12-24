"""Тесты AD2 не пишут в боевое состояние (24.12, советник AD2 п. 8 / Astra-2 шаг 1): живой svodka-gotovoe-ten.jsonl пополнялся тестами."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'direktor', 'ad2'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'direktor'))

import resheniya as rs  # noqa: E402

BOEVOE = os.path.expanduser('~/.local/state/remlab/')


def test_пути_состояния_AD2_по_умолчанию_во_временной_папке():
    for env in ('AD2_RESHENIYA', 'AD2_REZHIMY', 'AD2_PAUZA', 'AD2_VNESHNIJ', 'AD2_SBOI', 'AD2_SCHETCHIKI', 'AD2_SVODKA_GOTOVOE_TEN', 'AD2_STROKI', 'AD2_REZERV', 'AD2_SOSTAV', 'AD2_VYKLADKA'):
        p = os.environ.get(env)
        assert p and not os.path.abspath(p).startswith(BOEVOE), env


def test_put_без_переменной_под_pytest_боевой_путь_не_отдаёт(monkeypatch):
    monkeypatch.delenv('AD2_SVODKA_GOTOVOE_TEN', raising=False)
    with pytest.raises(RuntimeError, match='боевому пути'):
        rs.put('svodka-gotovoe-ten.jsonl', 'AD2_SVODKA_GOTOVOE_TEN')


def test_тень_сводки_пишет_во_временный_журнал_а_не_в_живой():
    import dostavka
    f = os.environ['AD2_SVODKA_GOTOVOE_TEN']
    zhivoj = BOEVOE + 'ad2/svodka-gotovoe-ten.jsonl'
    do = os.path.getsize(zhivoj) if os.path.exists(zhivoj) else None
    import datetime
    dostavka.zhurnal_teni(dict(bylo=1, stalo=1, skryto=[], dobavleno=[]), datetime.datetime(2026, 12, 24, tzinfo=datetime.timezone.utc), 'proba/ten')
    assert os.path.getsize(f) > 0
    assert (os.path.getsize(zhivoj) if os.path.exists(zhivoj) else None) == do


def test_запись_в_боевой_путь_ловится_и_без_переменных(monkeypatch):
    for env in ('AD2_REZHIMY', 'AD2_RESHENIYA'):
        monkeypatch.delenv(env, raising=False)
    with pytest.raises(RuntimeError):
        rs.rezhimy()
