"""Второй путь тревоги директору — `try_etazhi.trevoga_direktoru` (потолок прогонов, воркер, правка рамкой; р3 приёмка z87, 23.12, замечание 1): раньше он держался
только на переменной `TRIAL_TREVOGA_OKNO=0` из conftest. Теперь и без переменной тест не вставит строку в окно директора: `run` по умолчанию — заглушка conftest, которая записывает
вызов, а тест, оставивший запись, падает (фикстура `trevogi_popen`)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import try_etazhi as te  # noqa: E402


def test_try_etazhi_alarm_without_env_is_caught_by_guard_not_sent(monkeypatch, trevogi_popen):
    monkeypatch.delenv('TRIAL_TREVOGA_OKNO', raising=False)
    assert te.trevoga_direktoru('ТРЕВОГА 234 из 260', {}) == ''                         # env пуст — окно «включено»; run по умолчанию — заглушка
    assert len(trevogi_popen) == 1 and trevogi_popen[0][-1] == 'ТРЕВОГА 234 из 260' and 'stroka.py' in trevogi_popen[0][1]
    trevogi_popen.clear()                                                              # проверка сама забрала запись — иначе тест упал бы по правилу сторожа


def test_try_etazhi_alarm_with_env_off_does_not_even_try(trevogi_popen):
    assert os.environ['TRIAL_TREVOGA_OKNO'] == '0'
    assert 'выключено' in te.trevoga_direktoru('x', os.environ)
    assert trevogi_popen == []


def test_default_run_inside_test_is_the_guard_not_real_subprocess_run():
    import subprocess
    d = te.trevoga_direktoru.__defaults__
    assert d is not None and d[1] is not subprocess.run                                 # внутри теста — заглушка (после теста conftest возвращает прежнее значение)


def test_uchetki_log_is_not_the_live_one():
    p = os.environ['UCHETKI_LOG']
    assert 'remlab-logs' not in p and 'bez-trevog' in p                                 # журнал выбора, карантин и «вход просрочен» в тесте — во временной папке
