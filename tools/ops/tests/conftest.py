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
import sys
import os
import stat

import pytest

ZAPRESHCHENNYE = ('ssh', 'scp', 'systemd-run', 'setsid')
KOD_OTKAZA = 97
ZAGLUSHKA = '#!/bin/sh\necho "ЗАПРЕЩЕНО: тест вызвал внешнее действие «$(basename "$0") $*» — подмените команду своей заглушкой в PATH (Z76 п. 11)" >&2\nexit %d\n' % KOD_OTKAZA


def pytest_configure(config):
    config.addinivalue_line('markers', 'vedushchie_nastoyashchie: тест проверяет правило «ведущий не берёт из очереди» (s39) — список ведущих из obhod_rabochie.vedushchie(), а не пустой')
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


# 24.12 (советник AD2, п. 8): тесты писали в БОЕВОЕ состояние AD2 — тень сводки дописывала живой svodka-gotovoe-ten.jsonl. Пути состояния по умолчанию — во временную папку теста;
# тест, которому нужен свой, ставит переменную сам (monkeypatch.setenv). Запасной замок — resheniya.boevoj_pod_pytest (отказ, если путь всё же боевой).
AD2_PUTI = dict(AD2_RESHENIYA='resheniya.jsonl', AD2_REZHIMY='rezhimy.json', AD2_PAUZA='pauza-do', AD2_VNESHNIJ='vneshnij.json', AD2_PROGRESS_PREDL='progress-predlozhenie.tsv',
                AD2_SBOI='sboi.jsonl', AD2_SCHETCHIKI='obhod-schetchiki.jsonl', AD2_SVODKA_GOTOVOE_TEN='svodka-gotovoe-ten.jsonl', AD2_STROKI='stroki-direktoru.jsonl',
                AD2_REZERV='rezerv', AD2_SOSTAV='sostav-proekta.json', AD2_VYKLADKA='vykladka.json', VHOD_REDAKCII_PAPKA='vhod-redakcii',
                AD2_SLOVA_UCHET='slova-uchet.txt', AD2_GRUPPA_TEMY='gruppa-temy.tsv',
                AD2_NAPRAVLENIYA='napravleniya.tsv')                  # Z180-n2 К6: нет файла — список из шапки, как в прежних тестах; настоящий — тест сам (monkeypatch)


@pytest.fixture(autouse=True)
def ad2_bez_boevogo_sostoyaniya(monkeypatch, tmp_path_factory):
    papka = None
    for env, imya in AD2_PUTI.items():
        if env not in os.environ:
            papka = papka or str(tmp_path_factory.mktemp('ad2-sostoyanie'))
            monkeypatch.setenv(env, os.path.join(papka, imya))


@pytest.fixture(autouse=True)
def propusk_bez_ssh(monkeypatch):
    """Z180-ochered-s49: AD2 читает pinok-propusk.txt / okna.yaml с router по ssh — тестам сеть не нужна (тест, которому нужно, ставит OBHOD_PROPUSK_SSH=1 и подменяет subprocess сам)."""
    monkeypatch.setenv('OBHOD_PROPUSK_SSH', '0')


# Настоящие функции берём при импорте: тесты подменяют os.scandir/os.listdir/os.lstat через monkeypatch (test_logs_size_report), а прибиратель
# иногда отрабатывает до отката подмены — os.walk (он зовёт os.scandir) тогда падал «'Ctx' object is not an iterator». Свой обход их не использует.
_LISTDIR, _LSTAT, _CHMOD = os.listdir, os.lstat, os.chmod


def vernut_prava_na_zapis(koren) -> int:
    """Каталогам — rwx владельцу, файлам — rw: тест, который снял права (режим 0555, `chmod 0644` по каталогу), не оставляет папку, которую не удалить
    ни pytest при следующем запуске, ни человек (24.12: в pytest-root лежали каталоги без записи и без входа). Ссылки не трогаем. Возвращает, сколько исправлено."""
    n, stek = 0, [str(koren)]
    while stek:
        dp = stek.pop()
        try:
            m = _LSTAT(dp).st_mode
            if stat.S_ISLNK(m) or not stat.S_ISDIR(m):
                continue
            if (m & stat.S_IRWXU) != stat.S_IRWXU:         # сперва сам каталог — иначе в него не войти
                _CHMOD(dp, m | stat.S_IRWXU)
                n += 1
            imena = _LISTDIR(dp)
        except OSError:
            continue
        for imya in imena:
            p = dp + os.sep + imya
            try:
                m = _LSTAT(p).st_mode
                if stat.S_ISDIR(m):
                    stek.append(p)
                elif stat.S_ISREG(m) and (m & (stat.S_IRUSR | stat.S_IWUSR)) != (stat.S_IRUSR | stat.S_IWUSR):
                    _CHMOD(p, m | stat.S_IRUSR | stat.S_IWUSR)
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


@pytest.fixture(autouse=True)
def _kopii_ne_sprashivat_pakardev(monkeypatch):
    """Z4368: выдача очереди спрашивает у pakardev флаг запрета новых копий по ssh; тесты других файлов этого не ждут (строки событий, ссыльная сеть) — по умолчанию выключено,
    проверку включают только тесты `test_kopii_vydacha.py` (delenv)."""
    monkeypatch.setenv('OCHERED_KOPII_OFF', '1')


@pytest.fixture(autouse=True)
def _bot_azure_bez_fona(monkeypatch):
    """Бот расходов Azure по умолчанию читает Azure в фоне (владелец TG 768); тесты других файлов ждут прежнего «читаем тут же» —
    фоновый режим включают только свои тесты (`test_azure_bot_klyuch.py::test_fon_*`)."""
    b = sys.modules.get('klyuch_bot')
    if b is not None:
        monkeypatch.setattr(b.Bot, 'FON', False)


@pytest.fixture(autouse=True)
def vedushchie_ne_iz_zhivogo_sessii(request, monkeypatch):
    '''Z180-ochered-s39: очередь отказывает vzyat окну-ведущему (список — sessii.tsv). Тесты берут из очереди под именами a2, a5, c1… — настоящий sessii.tsv им не нужен: список пуст.
    Тест самого правила — метка vedushchie_nastoyashchie (подменяет obhod_rabochie.vedushchie своим списком).'''
    if request.node.get_closest_marker('vedushchie_nastoyashchie'):
        return
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
    try:
        import ochered_rabochih as Q
    except ImportError:      # conftest скопирован отдельно (test_net_vneshnih_iz_testa) — очереди рядом нет, патчить нечего
        return
    monkeypatch.setattr(Q, 'vedushchie_okna', lambda: set())
