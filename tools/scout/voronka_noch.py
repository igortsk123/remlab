#!/usr/bin/env python3
"""Z518-s3 · ночной запуск замера воронки этапов 1–6: одна строка в ХОД «133 из 1000, этапы 1–6, было→стало».

ЧТО ДЕЛАЕТ. Запускает `voronka_zamer.main` по ЗАМОРОЖЕННОЙ выборке (Z461), сравнивает итог с прошлым замером той же папки вывода и дописывает ОДНУ строку в файл ХОД.
Сам замер — только чтение (база select, файлы); эта обёртка пишет лишь в папку вывода замера и одну строку в ХОД. Платного нет, сети нет.

РУБИЛЬНИК: `rules/voronka-noch.json` → `enabled` (по умолчанию ВЫКЛ). Выключено — печатает «выключено» и выходит с кодом 0, ничего не читает и не пишет.
Ручной запуск при выключенном рубильнике — только флагом `--prinuditelno` (проба директора). В cron НЕ подключено — подключает директор отдельным словом.

ПУТИ — ТОЛЬКО АРГУМЕНТАМИ (в коде и правилах путей папок отчётов нет): `--vyborka` (замороженный TSV), `--out` (папка вывода замера), `--hod` (файл ХОД; не задан — строка только печатается).

ТРИ ИСХОДА (код выхода · что в ХОД):
  0  норма        — «<время> воронка-ночь №7: прошли этапы 1–6: 133 из 1000 (13,3 %), было→стало 133→133 · главный обрыв: …»; первый замер — «прошлого прогона нет»;
                    выборка другая (sha256 не совпал) — пометка «ВЫБОРКА ДРУГАЯ».
  3  нет выборки  — «❗ замер воронки НЕ выполнен: нет файла выборки (<имя файла>)»; замер не запускается, прежние файлы не тронуты.
  4  замер упал   — «❗ замер воронки УПАЛ: <код/причина>»; прежний zamer.json остаётся (замер пишет файлы только после успешного счёта).
  2  неверные аргументы.

    python tools/scout/voronka_noch.py --vyborka <vyborka-1000.tsv> --out <папка> --hod <файл ХОД> [--ozhidaemo 1000] [--prinuditelno]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules', 'voronka-noch.json')
PODPIS = 'воронка-ночь №7'


def rubilnik(put: str = RULES) -> bool:
    """Включена ли обёртка. Нет файла / битый / не объект — ВЫКЛ (ничего нового молча не включаем)."""
    try:
        with open(put, encoding='utf-8') as f:
            r = json.load(f)
    except (OSError, ValueError):
        return False
    return isinstance(r, dict) and r.get('enabled') is True


def vremya(seychas: datetime.datetime | None = None) -> str:
    """ЧЧ:ММ по Лондону (правило проекта)."""
    from zoneinfo import ZoneInfo
    t = seychas or datetime.datetime.now(datetime.timezone.utc)
    return t.astimezone(ZoneInfo('Europe/London')).strftime('%H:%M')


def chitat_zamer(put: str) -> dict | None:
    """zamer.json → словарь или None (нет/битый)."""
    try:
        with open(put, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get('itog'), dict) else None


def stroka_normy(stalo: dict, bylo: dict | None, seychas: datetime.datetime | None = None) -> str:
    """Одна строка итога. `stalo`/`bylo` — содержимое zamer.json (до и после прогона)."""
    v = stalo['itog']
    n, pr = v['n'], v['proshli_1_6']
    chast = f'{pr} из {n} ({100 * pr / max(n, 1):.1f} %)'.replace('.', ',')
    if bylo is None:
        sravn = 'прошлого прогона нет'
    elif bylo.get('vyborka_sha256') != stalo.get('vyborka_sha256'):
        sravn = f'было {bylo["itog"]["proshli_1_6"]} из {bylo["itog"]["n"]} — ВЫБОРКА ДРУГАЯ, сравнение неточное'
    else:
        a = bylo['itog']['proshli_1_6']
        sravn = f'было→стало {a}→{pr}' + ('' if a == pr else f' ({pr - a:+d})')
    obryvy = [(k, c) for k, c in (v.get('pervyj_obryv') or {}).items() if k != 'прошёл 1–6']
    obryv = f' · главный обрыв: {obryvy[0][0]} — {obryvy[0][1]}' if obryvy else ''
    return f'{vremya(seychas)} {PODPIS}: прошли этапы 1–6: {chast}, {sravn}{obryv}'


def v_hod(stroka: str, hod: str | None) -> None:
    """Одна строка в конец ХОД (дозапись); файл не задан — только печать. Перенос строки внутри — заменяется пробелом."""
    stroka = ' '.join(stroka.split('\n'))
    print(stroka)
    if hod:
        with open(hod, 'a', encoding='utf-8') as f:
            f.write(stroka + '\n')


def zapustit(argv: list[str] | None = None, zamer=None, rules: str = RULES, seychas: datetime.datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description='Z518-s3: ночной замер воронки → строка в ХОД (рубильник ВЫКЛ, в cron не подключено)')
    ap.add_argument('--vyborka', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--hod')
    ap.add_argument('--ozhidaemo', type=int)
    ap.add_argument('--prinuditelno', action='store_true', help='ручной запуск при выключенном рубильнике (проба)')
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if not rubilnik(rules) and not a.prinuditelno:
        print('voronka_noch: выключено (rules/voronka-noch.json: enabled=false) — ничего не делаю')
        return 0
    if not os.path.isfile(a.vyborka):
        v_hod(f'{vremya(seychas)} {PODPIS}: ❗ замер воронки НЕ выполнен: нет файла выборки ({os.path.basename(a.vyborka)})', a.hod)
        return 3
    if zamer is None:
        sys.path.insert(0, HERE)
        import voronka_zamer
        zamer = voronka_zamer.main
    bylo = chitat_zamer(os.path.join(a.out, 'zamer.json'))
    arg = ['--vyborka', a.vyborka, '--out', a.out] + (['--ozhidaemo', str(a.ozhidaemo)] if a.ozhidaemo is not None else [])
    try:
        rc = zamer(arg)
    except BaseException as e:  # noqa: BLE001 — любой сбой замера = строка ❗, а не молчание
        if isinstance(e, KeyboardInterrupt):
            raise
        v_hod(f'{vremya(seychas)} {PODPIS}: ❗ замер воронки УПАЛ: {type(e).__name__}: {str(e)[:160]}', a.hod)
        return 4
    stalo = chitat_zamer(os.path.join(a.out, 'zamer.json'))
    if rc != 0 or stalo is None:
        v_hod(f'{vremya(seychas)} {PODPIS}: ❗ замер воронки УПАЛ: код {rc}' + ('' if stalo else ', итога zamer.json нет'), a.hod)
        return 4
    v_hod(stroka_normy(stalo, bylo, seychas), a.hod)
    return 0


if __name__ == '__main__':
    raise SystemExit(zapustit())
