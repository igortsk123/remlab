#!/usr/bin/env python3
"""Сторож «K of N»: флаг включён, а раннер снимка не читает `kvartira_kn` → ТРЕВОГА (T-20261130-kofn-podacha · фаза 2, условие советника 118; директор common 30.11).

ЗАЧЕМ. Номер выбранной квартиры K из N доходит до рисующего Opus двумя половинами: `try_pripiska.pripisat` кладёт `obyavlenie.kvartira_kn` в `plans/<лист>/listing.json`
(включает `tools/scout/rules/try-pripiska.json#enabled`), а `addendum` раннера СНИМКА (`run_sb100.agent.py`, снимок …-kofn-podacha и потомки) читает ключ и пишет отдельное
предложение. Флаг вкл, а раннер живого снимка ключ не читает — номер квартиры молча никуда не уходит (старый `addendum` его не видит): листы с двумя квартирами рисуются как раньше,
а «включено» числится. Скрипт ловит это расхождение.

Что проверяет: (1) флаг `enabled` в файле правил репо (как `try_pripiska.vklyucheno`: только `true`); (2) снимок — по указателю ZHIVOY (строка 1 — папка от папки указателя) или `--snap`;
(3) в нём `run_sb100.agent.py`: функция `addendum` (разбор AST, как `try_etazhi._iz_runnera`) упоминает `kvartira_kn`.
Исходы: флаг выкл → «ок» (раннер любой); флаг вкл + раннер читает → «ок»; флаг вкл + НЕ читает → ТРЕВОГА (rc 1); не прочитать файл/указатель/функцию → «не проверено» (rc 2, это тоже тревога обхода).
  python3 tools/ops/kn_flag_check.py [--root <корень репо>] [--zhivoy <указатель>] [--snap <папка снимка>]
Строка для обхода: `python3 tools/ops/kn_flag_check.py; echo rc=$?` — rc 0 тихо; rc 1 или 2 — тревога владельцу."""
import argparse
import ast
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ZHIVOY = '~/remlab-logs/etazhi-walls/voronka/ZHIVOY'
RUNNER = 'run_sb100.agent.py'      # `try_etazhi.RUNNER`
KEY = 'kvartira_kn'


def flag_on(root: str) -> bool | None:
    """`try-pripiska.json#enabled` — True только при литерале true (как `try_pripiska.vklyucheno`). Файл не прочитан — None."""
    try:
        with open(os.path.join(root, 'tools', 'scout', 'rules', 'try-pripiska.json'), encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return isinstance(d, dict) and d.get('enabled') is True


def snap_dir(zhivoy: str, snap: str | None) -> str | None:
    if snap:
        return os.path.expanduser(snap)
    zp = os.path.expanduser(zhivoy)
    try:
        with open(zp, encoding='utf-8') as f:
            first = f.readline().strip()
    except OSError:
        return None
    return os.path.join(os.path.dirname(zp), first) if first else None


def runner_reads_key(snap: str) -> bool | None:
    """Функция `addendum` раннера снимка упоминает `kvartira_kn`. Раннер или функция не найдены — None."""
    try:
        with open(os.path.join(snap, RUNNER), encoding='utf-8') as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == 'addendum':
            return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and KEY in n.value for n in ast.walk(node))
    return None


def check(root: str, zhivoy: str = ZHIVOY, snap: str | None = None) -> tuple[int, str]:
    fl = flag_on(root)
    if fl is None:
        return 2, 'не проверено: файл правил try-pripiska.json не прочитан (%s)' % root
    sd = snap_dir(zhivoy, snap)
    reads = runner_reads_key(sd) if sd else None
    where = '%s · снимок %s' % ('флаг ВКЛ' if fl else 'флаг выкл', os.path.basename(sd.rstrip('/')) if sd else '?')
    if not fl:
        return 0, 'ок: %s; раннер читает kvartira_kn: %s' % (where, {True: 'да', False: 'нет', None: 'не проверено'}[reads])
    if reads is None:
        return 2, 'не проверено: флаг ВКЛ, но раннер снимка/функция addendum не прочитаны (%s)' % where
    if not reads:
        return 1, 'ТРЕВОГА: %s, а раннер снимка НЕ читает kvartira_kn — номер квартиры никуда не уходит; переключи снимок на кандидата с kofn-podacha или выключи флаг' % where
    return 0, 'ок: %s; раннер читает kvartira_kn' % where


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--root', default=ROOT)
    ap.add_argument('--zhivoy', default=ZHIVOY)
    ap.add_argument('--snap')
    a = ap.parse_args(argv)
    rc, msg = check(a.root, a.zhivoy, a.snap)
    print('kn_flag_check: ' + msg)
    return rc


if __name__ == '__main__':
    sys.exit(main())
