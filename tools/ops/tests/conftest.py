"""Тесты tools/ops/tests: никаких внешних действий (Z76 п. 11, Astra; 23.12).

Что случилось (22.12): `test_ssh_keys` запустил настоящий `publish_demo.sh --rollback` с подставным ssh, откат вызвал настоящий
`tour-reissue.sh`, и за день 20 проходов по ~640 турам на проде шли кодом чужих веток; тест из prepush сделал то же дважды.
Защиту поставили В СКРИПТАХ (блок «ТОЛЬКО ОСНОВНАЯ КОПИЯ») — она закрывает два скрипта. Здесь — общая: у КАЖДОГО теста в начале `PATH`
стоит папка с заглушками `ssh`, `scp`, `systemd-run`, `setsid`: вызов настоящей команды (прямо или из скрипта, который тест запустил)
даёт код 97 и строку «ЗАПРЕЩЕНО …» в stderr, а не соединение с сервером. Тест, который подменяет команду своей заглушкой (все прежние
так и делают: `PATH=<своя папка>:…`), не задет — его папка стоит раньше. Законная настоящая команда — метка
`@pytest.mark.vneshnee_nastoyashchee` (пока ни одному тесту не нужна). `rsync` не закрыт: им копируют локально; на сервер он идёт через ssh — заглушка его остановит.
Чего не видит: тест, собравший окружение без PATH (`env={}`) или вызвавший команду по полному пути `/usr/bin/ssh`.
Сторож и мутация — `test_net_vneshnih_iz_testa.py`."""
import os
import stat

import pytest

ZAPRESHCHENNYE = ('ssh', 'scp', 'systemd-run', 'setsid')
KOD_OTKAZA = 97
ZAGLUSHKA = '#!/bin/sh\necho "ЗАПРЕЩЕНО: тест вызвал внешнее действие «$(basename "$0") $*» — подмените команду своей заглушкой в PATH (Z76 п. 11)" >&2\nexit %d\n' % KOD_OTKAZA


def pytest_configure(config):
    config.addinivalue_line('markers', 'vneshnee_nastoyashchee: тест вправе вызывать настоящие ssh/scp/systemd-run/setsid (заглушки не ставятся)')


@pytest.fixture(scope='session')
def _papka_zaglushek(tmp_path_factory):
    p = tmp_path_factory.mktemp('net-vneshnego')
    for imya in ZAPRESHCHENNYE:
        f = p / imya
        f.write_text(ZAGLUSHKA, encoding='utf-8')
        f.chmod(f.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(p)


@pytest.fixture(autouse=True)
def net_vneshnih_deystvij(request, monkeypatch, _papka_zaglushek):
    if request.node.get_closest_marker('vneshnee_nastoyashchee'):
        return
    monkeypatch.setenv('PATH', _papka_zaglushek + os.pathsep + os.environ.get('PATH', ''))
