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


def vernut_prava_na_zapis(koren) -> int:
    """Каталогам — rwx владельцу, файлам — rw: тест, который снял права (режим 0555, `chmod 0644` по каталогу), не оставляет папку, которую не удалить
    ни pytest при следующем запуске, ни человек (24.12: в pytest-root лежали каталоги без записи и без входа). Ссылки не трогаем. Возвращает, сколько исправлено."""
    n = 0
    for dp, dn, fn in os.walk(koren, followlinks=False):
        for imya, bit in [(d, stat.S_IRWXU) for d in dn] + [(f, stat.S_IRUSR | stat.S_IWUSR) for f in fn]:
            p = os.path.join(dp, imya)
            try:
                if os.path.islink(p):
                    continue
                m = os.lstat(p).st_mode
                if (m & bit) != bit:
                    os.chmod(p, m | bit)
                    n += 1
            except OSError:
                pass
        try:
            m = os.lstat(dp).st_mode
            if (m & stat.S_IRWXU) != stat.S_IRWXU:
                os.chmod(dp, m | stat.S_IRWXU)
                n += 1
        except OSError:
            pass
    return n


@pytest.fixture(autouse=True)
def prava_dlya_ochistki(request):
    """После КАЖДОГО теста — вернуть права на запись во всём, что тест положил в свой `tmp_path` (только его папка: обход всей базовой папки после каждого
    теста растёт с числом тестов). os.walk идёт сверху вниз и исправляет каталоги списка до входа в них, поэтому каталог без `x` внутри тоже открывается."""
    yield
    t = request.node.funcargs.get('tmp_path') if hasattr(request.node, 'funcargs') else None
    if t is not None:
        vernut_prava_na_zapis(str(t))


@pytest.fixture(scope='session', autouse=True)
def prava_dlya_ochistki_v_konce(tmp_path_factory):
    """Страховка на конец прогона: то, что положили сеансовые/фабричные каталоги (`tmp_path_factory`), — тоже с правом на запись."""
    yield
    vernut_prava_na_zapis(str(tmp_path_factory.getbasetemp()))
