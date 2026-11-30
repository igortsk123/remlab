#!/usr/bin/env python3
"""Сторож «K of N»: флаг включён, а раннер снимка не читает `kvartira_kn` → ТРЕВОГА (T-20261130-kofn-podacha · фаза 2, условие советника 118; директор common 30.11).

С T-20261130-r2-uchet-pravil-try (совет 122 § 4.1) — частный случай договора «репо ↔ снимок» `tools/ops/snimok_dogovor.py`: строка `kvartira_kn` с `esli_flag` в
`tools/floorplan/snimok_dogovor.json`. Флаг, указатель снимка и разбор `addendum` — оттуда (один источник); здесь — прежние команда, сообщения и коды выхода
(обход и тест `tools/ops/tests/test_kn_flag_check.py` зовут его как раньше). Полная проверка снимка (ключи раннера, файлы ответа, EFFORTS) — `snimok_dogovor.py`.

ЗАЧЕМ. Номер выбранной квартиры K из N доходит до рисующего Opus двумя половинами: `try_pripiska.pripisat` кладёт `obyavlenie.kvartira_kn` в `plans/<лист>/listing.json`
(включает `tools/scout/rules/try-pripiska.json#enabled`), а `addendum` раннера СНИМКА (`run_sb100.agent.py`) читает ключ и пишет отдельное предложение. Флаг вкл, а раннер
живого снимка ключ не читает — номер квартиры молча никуда не уходит, а «включено» числится.
Исходы: флаг выкл → «ок» (раннер любой); флаг вкл + раннер читает → «ок»; флаг вкл + НЕ читает → ТРЕВОГА (rc 1); не прочитать файл/указатель/функцию → «не проверено» (rc 2, это тоже тревога обхода).
  python3 tools/ops/kn_flag_check.py [--root <корень репо>] [--zhivoy <указатель>] [--snap <папка снимка>]
Строка для обхода: `python3 tools/ops/kn_flag_check.py; echo rc=$?` — rc 0 тихо; rc 1 или 2 — тревога владельцу."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import snimok_dogovor as SD  # noqa: E402

ROOT = SD.ROOT
KEY = 'kvartira_kn'


def _dogovor() -> dict:
    with open(SD.DOGOVOR, encoding='utf-8') as f:
        return json.load(f)


def _stroka(dog: dict) -> dict:
    return next(x for x in dog['listing'] if x['klyuch'] == KEY)


ZHIVOY = _dogovor()['zhivoy']
RUNNER, _, FUNC = _stroka(_dogovor())['chitaet'].rpartition(':')      # run_sb100.agent.py:addendum


def flag_on(root: str):
    """`try-pripiska.json#enabled` — True только при литерале true (как `try_pripiska.vklyucheno`). Файл не прочитан — None."""
    return SD.flag_vkl(root, _stroka(_dogovor())['esli_flag'])


def runner_reads_key(snap: str):
    """Функция `addendum` раннера снимка упоминает `kvartira_kn`. Раннер или функция не найдены — None."""
    node = SD._func(SD._tree(os.path.join(snap, RUNNER)), FUNC)
    return None if node is None else any(KEY in s for s in SD._strs(node))


def check(root: str, zhivoy: str = ZHIVOY, snap: str | None = None) -> tuple[int, str]:
    dog = _dogovor()
    fl = flag_on(root)
    if fl is None:
        return 2, 'не проверено: файл правил try-pripiska.json не прочитан (%s)' % root
    sd, _ = SD.snap_dir(dog, zhivoy, snap)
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
