#!/usr/bin/env python3
"""Замер «стадия → секунды» по каждому заданию /try (Z183-zamer, цель №5 «скорость — только по замеру, не на глаз»; задание ведущего №5 r12, 30.12).

ЗАЧЕМ. План на стенде строится 6–8 минут, но что именно занимает эти минуты — не знали: времена стадий лежали в четырёх разных местах и нигде вместе.
Теперь воркер и конвейер дописывают по строке «стадия, начало, конец, секунды» в `zamer.jsonl` В ПАПКЕ ЗАДАНИЯ (рядом с `pipeline.log`, `stage`, `result.json`);
этот скрипт собирает из неё и из того, что уже писалось раньше, ОДНУ таблицу «стадия | сек | доля» по заданию и медиану по N заданий. Ни сети, ни сервера, ни платных вызовов.

ОТКУДА БЕРУТСЯ ВРЕМЕНА (группа в таблице):
  • `stage`    — стадии воркера (raster, labels, walls, verify, redraw, export…): смена файла `<папка>/stage`, пишет `Heartbeat.run` в `zamer.jsonl` (начало, конец, секунды);
  • `konveyer` — процессы конвейера (`pipeline`, `living`, `bedrooms`, `bundle-<n>-<метка>` — сборка версии тура с ракурсами): пишет `conveyor._stage` в `zamer.jsonl`;
  • `shagi`    — секунды шагов чтения плана (подписи, таблица, агент, толщина, проёмы…) из строки `[try_etazhi] время шагов: {…}` в `pipeline.log` (были и раньше; ВЛОЖЕНЫ в stage);
  • `zhurnal`  — старые задания без `zamer.jsonl`: строка `conveyor <id>: итог: …, время {…}` из ЖУРНАЛА ВОРКЕРА (`--zhurnal`) — living_s, bedrooms_s, v1_s, fon_s, total_s;
  • `server`   — ответ `GET /api/trial/<id>` (`--api файл.json`): `stages=[{stage, at}]` — момент старта стадии на сервере, конец стадии = старт следующей.
Доля — от общего времени задания (от первого начала до последнего конца в `zamer.jsonl`; нет его — от createdAt до finishedAt из `--api`; нет и этого — `-`). Группы вложены друг в друга
(шаги чтения идут внутри `labels`, процессы конвейера — внутри стадий), поэтому доли РАЗНЫХ групп не складываются в 100 %.

Запуск (по папке задания воркера; у стенда она закрыта для pakar — читает тот, у кого есть доступ, см. отчёт Z183-zamer):
  python tools/floorplan/zamer_stadij.py <папка задания> [<папка> …] [--zhurnal worker.log] [--api otvet.json] [--json]
  с несколькими папками — таблица по каждой и медиана по N заданиям. Папка задания — та, что содержит `aN-ЧЧММСС/` (попытки); берутся файлы и самой папки, и подпапок первого уровня.
Запись (`zapisat`) НИКОГДА не бросает исключение и не меняет поведение конвейера."""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time

FILE = 'zamer.jsonl'
VREMYA_SHAGOV = re.compile(r'время шагов:\s*(\{.*\})\s*$')
ITOG_ZHURNALA = re.compile(r'conveyor\s+(\S+):\s+итог:.*?время\s+(\{.*?\})')
GRUPPY = ('stage', 'konveyer', 'shagi', 'zhurnal', 'server')
GRUPPA_TEXT = {'stage': 'стадии воркера (смена `stage`)', 'konveyer': 'процессы конвейера', 'shagi': 'шаги чтения плана (pipeline.log, вложены в стадии)',
               'zhurnal': 'итог конвейера из журнала воркера (старые задания)', 'server': 'стадии на сервере (GET /api/trial/<id>, старт → старт)'}


# ── запись (зовут воркер и конвейер) ───────────────────────────────────────────────────────────────────────────────────

def zapisat(papka, stadiya: str, nachalo: float, konec: float | None = None, **dop) -> None:
    """Дописать строку {stadiya, nachalo, konec, sek[, …]} в `<папка>/zamer.jsonl` (время — epoch-секунды). Одна строка — одним write (режим добавления): строки
    двух потоков не перемешиваются. Любая ошибка (нет папки, диск, не число) глотается: замер не должен уронить задание."""
    try:
        konec = time.time() if konec is None else konec
        rec = {'stadiya': str(stadiya), 'nachalo': round(float(nachalo), 2), 'konec': round(float(konec), 2), 'sek': round(max(0.0, float(konec) - float(nachalo)), 1)}
        for k, v in dop.items():
            if v is not None:
                rec[k] = v
        data = (json.dumps(rec, ensure_ascii=False) + '\n').encode('utf-8')
        fd = os.open(os.path.join(str(papka), FILE), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
    except Exception:  # noqa: BLE001
        pass


# ── чтение ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _papki(papka: str) -> list:
    """Сама папка и подпапки первого уровня (попытки `aN-ЧЧММСС`)."""
    out = [papka]
    try:
        out += sorted(os.path.join(papka, d) for d in os.listdir(papka) if os.path.isdir(os.path.join(papka, d)))
    except OSError:
        pass
    return out


def chitat_zamer(papka: str) -> list:
    recs = []
    for d in _papki(papka):
        p = os.path.join(d, FILE)
        if not os.path.isfile(p):
            continue
        for ln in open(p, encoding='utf-8', errors='replace'):
            try:
                r = json.loads(ln)
                if isinstance(r, dict) and 'stadiya' in r and isinstance(r.get('sek'), (int, float)):
                    recs.append(r)
            except ValueError:
                continue
    return recs


def chitat_shagi(papka: str) -> dict:
    """Секунды шагов из строк `время шагов: {…}` всех `pipeline.log` (повторные прогоны суммируются); `faza`, `vsego_processa` и None — не шаги."""
    out: dict = {}
    for d in _papki(papka):
        p = os.path.join(d, 'pipeline.log')
        if not os.path.isfile(p):
            continue
        for ln in open(p, encoding='utf-8', errors='replace'):
            m = VREMYA_SHAGOV.search(ln)
            if not m:
                continue
            try:
                j = json.loads(m.group(1))
            except ValueError:
                continue
            for k, v in j.items():
                if k in ('faza',) or isinstance(v, bool) or not isinstance(v, (int, float)):
                    continue
                out[k] = round(out.get(k, 0.0) + float(v), 1)
    return out


def chitat_zhurnal(path: str, jid: str | None) -> dict:
    """Итог конвейера из журнала воркера: последняя строка `conveyor <jid>: итог: …, время {json}` (jid не задан — любая последняя)."""
    last: dict = {}
    for ln in open(path, encoding='utf-8', errors='replace'):
        m = ITOG_ZHURNALA.search(ln)
        if not m or (jid and m.group(1) != jid):
            continue
        try:
            last = {k: float(v) for k, v in json.loads(m.group(2)).items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        except ValueError:
            continue
    return last


def _iso(s) -> float | None:
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(s).replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError):
        return None


def chitat_api(path: str) -> tuple:
    """(стадии [(имя, сек)], общее время или None) из JSON ответа /api/trial/<id>: сек стадии = старт следующей − свой старт; последняя (done) — без длительности."""
    j = json.load(open(path, encoding='utf-8'))
    j = j.get('job', j) if isinstance(j, dict) else {}
    st = [(s.get('stage'), _iso(s.get('at'))) for s in (j.get('stages') or []) if isinstance(s, dict)]
    rows = [(a[0], round(b[1] - a[1], 1)) for a, b in zip(st, st[1:]) if a[1] is not None and b[1] is not None and a[0]]
    c, f = _iso(j.get('createdAt')), _iso(j.get('finishedAt'))
    return rows, (round(f - c, 1) if c is not None and f is not None else None)


# ── свод ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

def svod(papka: str, zhurnal: str | None = None, api: str | None = None) -> dict:
    """{'imya', 'obshchee' (сек или None), 'stroki': {(группа, стадия): сек}} по одному заданию."""
    stroki: dict = {}

    def add(g, name, sek):
        stroki[(g, name)] = round(stroki.get((g, name), 0.0) + float(sek), 1)
    recs = chitat_zamer(papka)
    for r in recs:
        name = str(r['stadiya'])
        g, _, short = name.partition(':')
        if g not in ('stage', 'konveyer') or not short:
            g, short = 'konveyer', name
        add(g, short, r['sek'])
    obshchee = None
    if recs:
        starts = [r['nachalo'] for r in recs if isinstance(r.get('nachalo'), (int, float))]
        ends = [r['konec'] for r in recs if isinstance(r.get('konec'), (int, float))]
        if starts and ends:
            obshchee = round(max(ends) - min(starts), 1)
    for k, v in chitat_shagi(papka).items():
        add('shagi', k, v)
    if zhurnal and not any(g == 'konveyer' for g, _ in stroki):          # старые задания: конвейер только строкой журнала воркера
        for k, v in chitat_zhurnal(zhurnal, os.path.basename(os.path.normpath(papka))).items():
            add('zhurnal', k, v)
    if api:
        rows, total = chitat_api(api)
        for name, sek in rows:
            add('server', name, sek)
        if obshchee is None:
            obshchee = total
    if obshchee is None and any(g == 'stage' for g, _ in stroki):
        obshchee = round(sum(v for (g, _), v in stroki.items() if g == 'stage'), 1)
    return {'imya': os.path.basename(os.path.normpath(papka)) or papka, 'obshchee': obshchee, 'stroki': stroki}


def _dolya(sek, obshchee) -> str:
    return f'{100.0 * sek / obshchee:.0f} %' if obshchee else '-'


def tablica(s: dict) -> str:
    """Текст «стадия | сек | доля» по одному заданию, по группам; внутри группы — по убыванию секунд."""
    out = [f'Задание {s["imya"]}: всего {s["obshchee"]} с' if s['obshchee'] else f'Задание {s["imya"]}: общее время неизвестно']
    for g in GRUPPY:
        rows = sorted(((n, v) for (gg, n), v in s['stroki'].items() if gg == g), key=lambda x: -x[1])
        if not rows:
            continue
        out.append(f'  [{g}] {GRUPPA_TEXT[g]}')
        w = max(len(n) for n, _ in rows)
        for n, v in rows:
            out.append(f'    {n:<{w}} | {v:>8.1f} | {_dolya(v, s["obshchee"]):>6}')
    if len(out) == 1:
        out.append('  записей нет (ни zamer.jsonl, ни «время шагов» в pipeline.log)')
    return '\n'.join(out)


def mediana(svody: list) -> str:
    """Медиана секунд и доли по N заданиям: стадия берётся по заданиям, где она была (n — сколько таких)."""
    sek: dict = {}
    dol: dict = {}
    for s in svody:
        for key, v in s['stroki'].items():
            sek.setdefault(key, []).append(v)
            if s['obshchee']:
                dol.setdefault(key, []).append(100.0 * v / s['obshchee'])
    tot = [s['obshchee'] for s in svody if s['obshchee']]
    out = [f'Медиана по {len(svody)} заданиям' + (f': всего {statistics.median(tot):.1f} с (n={len(tot)})' if tot else '')]
    for g in GRUPPY:
        rows = sorted(((n, vs) for (gg, n), vs in sek.items() if gg == g), key=lambda x: -statistics.median(x[1]))
        if not rows:
            continue
        out.append(f'  [{g}] {GRUPPA_TEXT[g]}')
        w = max(len(n) for n, _ in rows)
        out.append(f'    {"стадия":<{w}} | {"медиана":>8} | {"доля":>6} | {"мин":>7} | {"макс":>7} | n')
        for n, vs in rows:
            d = dol.get((g, n))
            out.append(f'    {n:<{w}} | {statistics.median(vs):>8.1f} | {(f"{statistics.median(d):.0f} %" if d else "-"):>6} | {min(vs):>7.1f} | {max(vs):>7.1f} | {len(vs)}')
    return '\n'.join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Замер «стадия → секунды» по заданиям /try')
    ap.add_argument('papki', nargs='+', help='папка(и) задания воркера')
    ap.add_argument('--zhurnal', help='журнал воркера (для старых заданий без zamer.jsonl)')
    ap.add_argument('--api', help='JSON ответа GET /api/trial/<id> (только для одной папки)')
    ap.add_argument('--json', action='store_true', help='вывести свод JSON-ом')
    a = ap.parse_args(argv)
    if a.api and len(a.papki) != 1:
        print('--api — только для одной папки задания', file=sys.stderr)
        return 2
    svody = []
    for p in a.papki:
        if not os.path.isdir(p):
            print(f'нет папки {p}', file=sys.stderr)
            return 2
        svody.append(svod(p, a.zhurnal, a.api))
    if a.json:
        print(json.dumps([{'imya': s['imya'], 'obshchee': s['obshchee'], 'stroki': {f'{g}:{n}': v for (g, n), v in s['stroki'].items()}} for s in svody], ensure_ascii=False, indent=1))
        return 0
    for s in svody:
        print(tablica(s))
        print()
    if len(svody) > 1:
        print(mediana(svody))
    return 0


if __name__ == '__main__':
    sys.exit(main())
