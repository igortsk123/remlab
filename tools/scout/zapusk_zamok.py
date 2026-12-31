"""Z2786 (Z2291 п.1): замок от второго запуска пакета Azure — один платный запускатель на машину.

ЗАЧЕМ. У запускателя пакета (`zapusk_paketa_azure.py`, лежит в папке запуска, не в main) не было защиты от второго экземпляра: два запуска (разные `--papka`, ручной старт поверх ночного)
берут один и тот же остаток и платят за одни и те же карточки. Замок — `fcntl.flock(LOCK_EX | LOCK_NB)` на одном файле на машину (не по папке задачи: два пакета в разных папках — как раз то,
от чего защищаем). Замок держит ядро: процесс умер (kill -9, перезагрузка) — замок свободен сам, «мёртвых» замков и проверки «жив ли pid» не нужно. В файл при взятии пишутся pid, время, команда —
только для понятной строки отказа второму запуску (по ним замок не решает).

КАК ПОЛЬЗОВАТЬСЯ (запускатель, до получения ключа, для всех режимов, кроме `--ostatok`):
    import zapusk_zamok as ZZ
    try:
        fd = ZZ.vzyat(argv=argv)
    except ZZ.Zanyat as e:
        print(e); return ZZ.KOD_ZANYAT
    ... run(cmd, ..., pass_fds=(fd,))      # ребёнок (enrich.py) тоже держит замок: запускатель убит, а ребёнок ещё платит — второй запуск всё равно не стартует
Рубильник — флаг `--zamok` в запускателе (по умолчанию ВЫКЛ); без него поведение прежнее.
Платного здесь нет, ключей и сети тоже."""
from __future__ import annotations

import errno
import fcntl
import json
import os
import time

KOD_ZANYAT = 10      # код возврата запускателя: пакет уже идёт
ZAMOK = os.path.join(os.path.expanduser('~'), '.cache', 'remlab', 'zapusk-paketa-azure.lock')


class Zanyat(Exception):
    """Замок у другого процесса. `str(e)` — готовая строка для оператора (pid, с какого часа, команда)."""


def _opisanie(put: str) -> str:
    try:
        d = json.loads(open(put, encoding='utf-8').read() or '{}')
    except Exception:  # noqa: BLE001 — файл мог быть пуст/пишется прямо сейчас; отказ всё равно понятен
        d = {}
    return (f'СТОП: пакет уже идёт — pid {d.get("pid", "?")}, с {d.get("s", "?")}, команда {d.get("cmd", "?")} '
            f'(замок {put}); второй запуск не стартует, ключ не запрашивается')


def vzyat(put: str | None = None, argv: list[str] | None = None) -> int:
    """Взять замок или бросить `Zanyat`. Возвращает открытый fd (держать до конца процесса; передать ребёнку через `pass_fds`)."""
    put = put or ZAMOK
    os.makedirs(os.path.dirname(put), exist_ok=True)
    fd = os.open(put, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
            raise Zanyat(_opisanie(put)) from None
        raise
    os.ftruncate(fd, 0)
    os.write(fd, json.dumps({'pid': os.getpid(), 's': time.strftime('%Y-%m-%d %H:%M:%S'), 'cmd': ' '.join(argv or [])[:300]}, ensure_ascii=False).encode())
    os.set_inheritable(fd, True)      # дойдёт до ребёнка, когда его запускают с pass_fds=(fd,)
    return fd
