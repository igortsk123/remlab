"""Сторож пачки: пересчёт 50 листов и больше локально НЕ идёт — только Salad (T-20261204-33, владелец 04.12 TG 4982–4986:
«50 листов и больше — на Salad» · «код должен не давать» · исключений «никакой»; план uskorenie-01 § Ш2).

Где стоит: `podtyazhka.ink_dt` (общий шаг подтяжки стен, «пластилина», выпрямления и поиска места) и `okna_tipovye.primenit` — через них идёт
любой пересчёт геометрии /try, чем бы его ни запускали. Лист узнаётся по самой картинке (не по имени и не по метке задачи): прогоны вариантов одного
листа — один лист. Счёт — отдельно по каждому этапу (кто позвал): этапам один и тот же лист приходит разными картинками (исходная, увеличенная под
модель, повёрнутая поиском), а внутри этапа лист — одна картинка.

Что считается одним запуском: всё дерево процессов от «корня» — самого верхнего предка ниже claude / tmux / cron / systemd / sshd / оболочки в
терминале. Значит один счёт у одного вызова рабочего, одной заявки heavy-slot, одного shell-скрипта и всех его процессов (и дочерних multiprocessing).

Кому не мешает (флагов и переменных окружения «разрешить» нет):
  * контейнер Salad: первый процесс машины — не systemd/init, а среди предков воркер набора (`KIT_WORKER_Z` в его команде);
  * живой /try покупателя: процесс в cgroup службы `remlab-trial-worker.service` (одно задание — один лист, это не пересчёт);
  * настоящий pytest: счёт отдельный на каждый тест (наборы тестов < 50 листов).
Ничего не удаляет и не меняет: только отказывает. Счётчики — крошечные файлы в /tmp (их убирает общая авточистка /tmp).
"""
from __future__ import annotations

import fcntl
import hashlib
import multiprocessing
import os
import sys

PREDEL = 50                                             # слово владельца: с этого числа разных листов — только Salad
PAPKA = '/tmp/remlab-pachka-%d' % os.getuid()           # намеренно не TMPDIR: переменной окружения счётчик не уводится
# имя живой службы — имя файла её юнита в репо (один источник; тест сверяет: переименуют юнит — тест красный, а не сайт встаёт на 50-м листе)
YUNIT_ZHIVOGO_TRY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'systemd', 'remlab-trial-worker.service')
ZHIVYE_SLUZHBY = (os.path.basename(YUNIT_ZHIVOGO_TRY),)
GRANICY = ('claude', 'systemd', 'init', 'cron', 'sshd')
OBOLOCHKI = ('bash', 'zsh', 'sh', 'dash', 'fish')

_koren_zapuska: str | None = None
_skazal_pid: int | None = None                         # какой процесс уже написал в журнал своё решение
_svoi: set[str] = set()                                 # листы этого процесса — запас, если файл счётчика не открылся


class TolkoSalad(Exception):
    """Отказ в дочернем процессе пула: Exception, чтобы пул вернул его родителю (BaseException повесил бы `multiprocessing.Pool`)."""


class TolkoSaladStop(SystemExit):
    """Отказ в обычном процессе: SystemExit проходит мимо `except Exception` необязательных шагов — прогон обрывается, а не «считается без шага»."""


OTKAZ = (TolkoSalad, TolkoSaladStop)


def _chitat(put: str) -> str:
    try:
        with open(put, 'rb') as f:
            return f.read().decode('utf-8', 'replace')
    except OSError:
        return ''


def _stat(pid: int):
    """→ (имя процесса, pid родителя, номер терминала, время старта) или None."""
    s = _chitat(f'/proc/{pid}/stat')
    if ')' not in s:
        return None
    polya = s[s.rindex(')') + 2:].split()
    return s[s.index('(') + 1:s.rindex(')')], int(polya[1]), int(polya[4]), polya[19]


def _komanda(pid: int) -> list[str]:
    return [x for x in _chitat(f'/proc/{pid}/cmdline').split('\0') if x]


def _granica(pid: int, st) -> bool:
    imya, _ppid, tty, _start = st
    if pid <= 1 or imya in GRANICY or imya.startswith(('tmux', 'Runner.')):     # Runner.* — шаг CI: каждый шаг сам по себе запуск
        return True
    # оболочка, в которую печатают: есть терминал и нет ни «-c», ни файла скрипта — каждая команда из неё сама по себе запуск
    return imya in OBOLOCHKI and tty != 0 and all(a in ('-i', '-l', '--login') for a in _komanda(pid)[1:])


def koren(pid: int | None = None, stat=_stat) -> str:
    """Имя запуска: «pid-время старта» самого верхнего предка ниже границы."""
    pid = pid or os.getpid()
    st = stat(pid)
    if st is None:
        return str(pid)
    for _ in range(64):
        vyshe = stat(st[1]) if st[1] > 0 else None
        if vyshe is None or _granica(st[1], vyshe):
            break
        pid, st = st[1], vyshe
    return f'{pid}-{st[3]}'


def v_salad() -> bool:
    """Контейнер Salad: на наших машинах первый процесс — systemd, этого признака там не выставить ни флагом, ни переменной."""
    pervyj = _komanda(1)
    if not pervyj or os.path.basename(pervyj[0].split()[0]) in ('systemd', 'init'):
        return False
    pid = os.getpid()
    for _ in range(64):
        if any('KIT_WORKER_Z' in a for a in _komanda(pid)):
            return True
        st = _stat(pid)
        if pid <= 1 or st is None or st[1] <= 0:
            return False
        pid = st[1]
    return False


def zhivoj_try() -> bool:
    return any(s.rstrip().endswith('/' + u) for s in _chitat('/proc/self/cgroup').splitlines() for u in ZHIVYE_SLUZHBY)


def _klyuch() -> str:
    global _koren_zapuska
    if _koren_zapuska is None:
        _koren_zapuska = koren()
    test = os.environ.get('PYTEST_CURRENT_TEST') if '_pytest' in sys.modules else None
    return _koren_zapuska if not test else f'{_koren_zapuska}-{hashlib.md5(test.rsplit(" ", 1)[0].encode()).hexdigest()[:12]}'


def _otkaz() -> None:
    tekst = (f'СТОП: это уже {PREDEL}-й разный лист в одном запуске. Пересчёт {PREDEL} листов и больше локально не идёт — только Salad '
             '(владелец 04.12, TG 4982–4986): tools/ops/salad_recount.py check → run → compare, порядок — .memory_bank/plans/uskorenie-01.md § Ш2. '
             'Флага или переменной «разрешить локально» нет.')
    if multiprocessing.parent_process() is not None:
        raise TolkoSalad(tekst)
    raise TolkoSaladStop(tekst)


def _skazat(reshenie: str) -> None:
    """Одна строка в журнал на процесс — по ней на живом видно, что решил сторож (журнал задания /try — pipeline.log)."""
    global _skazal_pid
    if _skazal_pid != os.getpid():                     # по pid: fork копирует память родителя
        _skazal_pid = os.getpid()
        print(f'сторож пачки: {reshenie}', file=sys.stderr, flush=True)


def list_idet(g, etap: str) -> None:
    """Звать перед счётом по листу; g — картинка листа (numpy), etap — кто считает. 50-й разный лист этапа в запуске — отказ (и дальше каждый новый)."""
    if zhivoj_try():
        _skazat('живой /try — не считаю')
        return
    if v_salad():
        _skazat('Salad — не считаю')
        return
    _skazat(f'считаю, запуск {_klyuch()}')
    h = hashlib.md5(repr(g.shape).encode())
    h.update(g.tobytes())
    metka = f"{etap}:{h.hexdigest()}"
    nachalo = f"{etap}:"
    try:
        os.makedirs(PAPKA, mode=0o700, exist_ok=True)
        with open(os.path.join(PAPKA, _klyuch()), 'a+', encoding='ascii') as f:
            fcntl.flock(f, fcntl.LOCK_EX)                 # процессы одного запуска пишут один счётчик
            f.seek(0)
            byli = set(f.read().split())
            if metka in byli:
                return
            if sum(1 for x in byli if x.startswith(nachalo)) + 1 >= PREDEL:
                _otkaz()
            f.write(metka + '\n')
    except OSError:
        if metka not in _svoi and sum(1 for x in _svoi if x.startswith(nachalo)) + 1 >= PREDEL:
            _otkaz()
        _svoi.add(metka)
