#!/usr/bin/env python3
"""ЧИСТКА scratchpad Claude на pakardev (Z3270, слово директора 31.12 21:54: /tmp/claude-1000 раздувается).

Ищет обычные файлы в `<koren>/**/scratchpad/**`, старше --starshe-min (по mtime И atime — берётся более свежее) и крупнее --bolshe-kb.
ПО УМОЛЧАНИЮ — СУХО (--suho): печатает список и сумму, ничего не удаляет. Удаление — только --udalit.
  --koren ПУТЬ        корень поиска (по умолчанию /tmp/claude-1000); за его пределы (по realpath) не выходим
  --starshe-min 120   файлы моложе — не трогаем          --bolshe-kb 200   файлы меньше — не трогаем
  --storozh           удаляет, только если /tmp/claude-* (соседи корня) занимает > --porog-mb (600); иначе тихо выходит, код 0
  --max-udalit 2000   больше найдено — НЕ удаляем ничего, печатаем ❗, код 3 (подозрительно много: сперва посмотреть список --suho)
  --zhurnal-papka     куда писать журнал (по умолчанию ~/remlab-logs): tmp-claude-udaleno-ЧЧММ.txt — строка «путь<TAB>КБ<TAB>возраст мин»
Не трогает никогда: симлинки и каталоги; файлы, у которых в настоящем пути (realpath) нет компонента `scratchpad`; файлы, открытые процессом
(/proc/*/fd). Таймер не ставит — после PASS ставит директор."""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import stat
import sys
import time

KOREN = '/tmp/claude-1000'
MB = 1024 * 1024


def otkrytye_faily() -> set:
    """Настоящие пути всех файлов, открытых любым процессом (чужие процессы без доступа пропускаем)."""
    res = set()
    for fd in glob.glob('/proc/[0-9]*/fd/*'):
        try:
            t = os.readlink(fd)
        except OSError:
            continue
        if not t.startswith('/'):
            continue
        if t.endswith(' (deleted)'):
            t = t[:-10]
        res.add(os.path.realpath(t))
    return res


def razmer_mb(shablon_koren: str) -> float:
    """Сколько реально занимают на диске каталоги по шаблону (st_blocks), МБ; ошибки доступа пропускаются."""
    itog = 0
    for top in glob.glob(shablon_koren):
        for root, dirs, files in os.walk(top, followlinks=False):
            for n in files:
                try:
                    st = os.lstat(os.path.join(root, n))
                except OSError:
                    continue
                itog += st.st_blocks * 512
    return itog / MB


def naiti(koren: str, starshe_min: float, bolshe_kb: float, now: float, otkr: set) -> list:
    """[(путь, размер_байт, возраст_мин)] — кандидаты. Только обычные файлы внутри scratchpad под корнем."""
    real_koren = os.path.realpath(koren)
    res = []
    if not os.path.isdir(real_koren):
        return res
    for root, dirs, files in os.walk(real_koren, followlinks=False):
        for n in files:
            p = os.path.join(root, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            real = os.path.realpath(p)
            if not real.startswith(real_koren + os.sep):
                continue
            if 'scratchpad' not in real[len(real_koren):].split(os.sep)[:-1]:
                continue
            vozrast = (now - max(st.st_mtime, st.st_atime)) / 60
            if vozrast <= starshe_min or st.st_size <= bolshe_kb * 1024:
                continue
            if real in otkr:
                continue
            res.append((p, st.st_size, vozrast))
    res.sort()
    return res


def udalit_odin(p: str, starshe_min: float, bolshe_kb: float) -> bool:
    """Повторная проверка перед unlink (файл мог обновиться/подмениться после списка)."""
    st = os.lstat(p)
    if not stat.S_ISREG(st.st_mode) or st.st_size <= bolshe_kb * 1024:
        return False
    if (time.time() - max(st.st_mtime, st.st_atime)) / 60 <= starshe_min:
        return False
    os.unlink(p)
    return True


def razbor(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--koren', default=KOREN)
    ap.add_argument('--starshe-min', type=float, default=120)
    ap.add_argument('--bolshe-kb', type=float, default=200)
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--suho', action='store_true', help='по умолчанию: только список')
    g.add_argument('--udalit', action='store_true')
    ap.add_argument('--storozh', action='store_true')
    ap.add_argument('--porog-mb', type=float, default=600)
    ap.add_argument('--max-udalit', type=int, default=2000)
    ap.add_argument('--zhurnal-papka', default=os.path.expanduser('~/remlab-logs'))
    return ap.parse_args(argv)


def main(argv=None) -> int:
    a = razbor(argv)
    udalyat = a.udalit
    if a.storozh:
        shablon = os.path.join(os.path.dirname(os.path.abspath(a.koren)), 'claude-*')
        if razmer_mb(shablon) <= a.porog_mb:
            return 0
        udalyat = True

    now = time.time()
    kand = naiti(a.koren, a.starshe_min, a.bolshe_kb, now, otkrytye_faily())
    summa = sum(s for _, s, _ in kand)
    if len(kand) > a.max_udalit:
        print(f'❗ найдено {len(kand)} файлов (> {a.max_udalit}) — ничего не удалено; посмотреть: --suho', file=sys.stderr)
        return 3
    if not udalyat:
        for p, s, v in kand:
            print(f'{p}\t{s // 1024} КБ\t{int(v)} мин')
        print(f'сухо: найдено {len(kand)} файлов, {summa / MB:.0f} МБ — ничего не удалено (удалять: --udalit)')
        return 0

    zhurnal = os.path.join(a.zhurnal_papka, 'tmp-claude-udaleno-' + time.strftime('%H%M') + '.txt')
    n = 0
    udaleno = 0
    oshibok = 0
    strochki = []
    for p, s, v in kand:
        try:
            if udalit_odin(p, a.starshe_min, a.bolshe_kb):
                n += 1
                udaleno += s
                strochki.append(f'{p}\t{s // 1024}\t{int(v)}')
        except OSError:
            oshibok += 1
    svobodno = shutil.disk_usage(a.koren if os.path.isdir(a.koren) else '/').free / MB
    itog = f'удалено {n} файлов, {udaleno / MB:.0f} МБ, свободно стало {svobodno:.0f} МБ' + (f' (ошибок: {oshibok})' if oshibok else '')
    if strochki:
        os.makedirs(a.zhurnal_papka, exist_ok=True)
        with open(zhurnal, 'a', encoding='utf-8') as f:
            f.write('\n'.join(strochki) + '\n# ' + itog + '\n')
    print(itog)
    return 0


if __name__ == '__main__':
    sys.exit(main())
