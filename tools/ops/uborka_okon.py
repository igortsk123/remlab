#!/usr/bin/env python3
"""Z3946 · регулярная уборка старых папок окон на cpu1 и копий кода на pakardev (~/remlab-wt). ПО УМОЛЧАНИЮ СУХО.
    uborka_okon.py [--gde cpu1|pakardev|oba] [--primenit] [--chasy-cpu1 24] [--chasy-pakardev 48]
Правила — в `uborka_okon.sh` (одно ядро для обеих машин): никто не держит, нет файлов новее порога, защищённые имена, копия git — только
`git worktree remove` без --force и только если HEAD в ветке, клон — без непушнутого или с bundle, не-git — код ≤1 МБ в tgz, потом rm.
cpu1: ядро идёт по ssh (`bash -s`, тот же доступ, что у azure_run), корень /home/remlab, снятое — в /home/remlab/uborka-okon.log на cpu1.
pakardev: корень ~/remlab-wt, только копии git (влитые чистые копии убирает и `uborka_kopij.py` — этот берёт и невлитые, ветка остаётся).
Итог каждой машины — строкой в ~/remlab-logs/uborka-okon.log (UBORKA_OKON_ZHURNAL) при --primenit; проба (без ключа) только печатает.
Замок: второй запуск, пока идёт первый, — выходит сразу (код 0, строка «уже идёт»). cpu1 недоступен — код 125, pakardev всё равно убирается.
Таймер (включает директор): раз в час `python3 /home/pakar/igor/remlab/tools/ops/uborka_okon.py --primenit`."""
from __future__ import annotations

import argparse
import fcntl
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
YADRO = os.path.join(HERE, 'uborka_okon.sh')
KOREN_CPU1 = os.environ.get('UBORKA_OKON_KOREN_CPU1', '/home/remlab')
KOREN_WT = os.environ.get('UBORKA_OKON_KOREN_WT') or os.path.expanduser('~/remlab-wt')


def zhurnal_put() -> str:
    return os.environ.get('UBORKA_OKON_ZHURNAL') or os.path.expanduser('~/remlab-logs/uborka-okon.log')


def zamok_put() -> str:
    return os.environ.get('UBORKA_OKON_ZAMOK') or os.path.expanduser('~/.local/state/remlab/uborka-okon.lock')


def cpu1_ssh() -> list[str]:
    """ssh на cpu1 — тот же, что у azure_run (один источник адреса и ключа)."""
    sys.path.insert(0, HERE)
    import azure_run
    return list(azure_run.CPU1)


def zapisat(stroka: str) -> None:
    try:
        os.makedirs(os.path.dirname(zhurnal_put()), exist_ok=True)
        with open(zhurnal_put(), 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())} uborka_okon {stroka}\n')
    except OSError:
        pass


def klyuchi(vid: str, koren: str, chasy: int, primenit: bool) -> list[str]:
    return ['--vid', vid, '--koren', koren, '--chasy', str(chasy)] + (['--primenit'] if primenit else [])


def na_cpu1(chasy: int, primenit: bool, timeout: int = 1800) -> tuple[int, str]:
    import shlex
    cmd = 'bash -s -- ' + shlex.join(klyuchi('cpu1', KOREN_CPU1, chasy, primenit))
    try:
        with open(YADRO, 'rb') as f:
            r = subprocess.run(cpu1_ssh() + [cmd], stdin=f, capture_output=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError) as x:
        return 125, f'cpu1 недоступен: {x}'
    vyvod = (r.stdout + r.stderr).decode('utf-8', 'replace')
    return (125 if r.returncode == 255 else r.returncode), vyvod


def na_pakardev(chasy: int, primenit: bool, timeout: int = 1800) -> tuple[int, str]:
    if not os.path.isdir(KOREN_WT):
        return 0, f'нет {KOREN_WT} — нечего убирать'
    os.makedirs(os.path.dirname(zhurnal_put()), exist_ok=True)
    try:
        r = subprocess.run(['bash', YADRO] + klyuchi('wt', KOREN_WT, chasy, primenit) + ['--zhurnal', zhurnal_put()],
                           capture_output=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError) as x:
        return 1, f'ядро не отработало: {x}'
    return r.returncode, (r.stdout + r.stderr).decode('utf-8', 'replace')


def itog_stroka(vyvod: str) -> str:
    for ln in vyvod.splitlines():
        if ln.startswith(('suho ', 'primenit ')):
            return ln
    return (vyvod.strip().splitlines() or ['(пусто)'])[-1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--gde', choices=('cpu1', 'pakardev', 'oba'), default='oba')
    ap.add_argument('--primenit', action='store_true', help='снимать (по умолчанию — только список)')
    ap.add_argument('--suho', action='store_true', help='только список (так и по умолчанию)')
    ap.add_argument('--chasy-cpu1', type=int, default=24)
    ap.add_argument('--chasy-pakardev', type=int, default=48)
    a = ap.parse_args(argv)
    primenit = a.primenit and not a.suho
    os.makedirs(os.path.dirname(zamok_put()), exist_ok=True)
    fd = os.open(zamok_put(), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('uborka_okon: уже идёт — выхожу')
        os.close(fd)
        return 0
    kod = 0
    try:
        for gde, fn, chasy in (('cpu1', na_cpu1, a.chasy_cpu1), ('pakardev', na_pakardev, a.chasy_pakardev)):
            if a.gde not in (gde, 'oba'):
                continue
            k, vyvod = fn(chasy, primenit)
            print(f'== {gde} (код {k})\n{vyvod.rstrip()}', flush=True)
            if primenit or k:
                zapisat(f'{gde} код {k}: {itog_stroka(vyvod)}')
            kod = kod or k
    finally:
        os.close(fd)
    return kod


if __name__ == '__main__':
    sys.exit(main())
