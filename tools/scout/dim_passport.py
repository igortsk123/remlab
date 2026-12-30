#!/usr/bin/env python3
"""Паспорт модели товара для правил парсера размеров (Z326, просмотр a9 к Z308/Z309).

Правила `dim-parser.json` принимают значение только при ПАСПОРТЕ модели (ширина / диаметр, допуск 6 %): `dim_resolver.resolve(…, passport=…)`.
Паспорт — `offer_asset_binding.passport.asset_dims_cm` ({w,d,h,dia}; привязка `room_bindings`, миграция 016): размеры принятого файла модели.
Боевые вызывающие `resolve` (load3, room_catalog.dims_of → hall_catalog.dims_of) берут его здесь: `passport_of(o, role)` (= `passport_for(mid, eid, role, params)`;
нет `eid` у карточки → `{}`, правило ничего не примет).

  • правила выключены / карточке они не подходят (`dim_resolver.needs_passport`) → None, база НЕ читается — поведение прежнее;
  • подходят → таблица читается ОДИН раз за процесс (5–6 тыс. строк), по товару — его `asset_dims_cm`; нет привязки/паспорта/базы → {} (правило не примет: fail-closed).
Подмена источника в тестах — `set_source(fn)` (fn() → {(mid, eid): {w,d,h,dia}})."""
import json
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dim_resolver as DR  # noqa: E402

PSQL = shlex.split(os.environ.get('SCOUT_PSQL_CMD') or '') or [      # как в load3.py
    'docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v', 'ON_ERROR_STOP=1']
SQL = ("select shop_mid, external_id, (passport->'asset_dims_cm')::text from offer_asset_binding "
       "where passport->'asset_dims_cm' is not null and passport->>'asset_dims_cm' <> 'null'")
_CACHE: dict | None = None
_SOURCE = None


def set_source(fn) -> None:
    """Тесты: подменить чтение таблицы (None — вернуть боевое) и сбросить кэш."""
    global _SOURCE, _CACHE
    _SOURCE, _CACHE = fn, None


def _read() -> dict:
    if _SOURCE is not None:
        return _SOURCE()
    r = subprocess.run(PSQL + ['-t', '-A', '-F', '\x1f'], input=SQL, capture_output=True, text=True)
    if r.returncode != 0:
        print('[dim_passport] паспорта не прочитаны (' + r.stderr[:200].strip() + ') — правила парсера ничего не примут', file=sys.stderr, flush=True)
        return {}
    out = {}
    for ln in r.stdout.split('\n'):
        p = ln.split('\x1f')
        if len(p) == 3:
            try:
                out[(int(p[0]), p[1])] = {k: float(v) for k, v in json.loads(p[2]).items() if v is not None}
            except (ValueError, AttributeError):
                continue
    return out


def asset_dims(mid, eid) -> dict:
    global _CACHE
    if _CACHE is None:
        _CACHE = _read()
    return _CACHE.get((int(mid), str(eid))) or {}


def passport_for(mid, eid, role, params) -> dict | None:
    """Паспорт для `dim_resolver.resolve(passport=)`: None — правилам парсера он не нужен (они выкл/не подходят), {} — нужен, но его нет."""
    if not DR.needs_passport(mid, role, params):
        return None
    if eid is None or str(eid) == '':        # карточка без external_id (самопроверки, ручные карточки): паспорта нет → правило не примет, база не читается
        return {}
    return asset_dims(mid, eid)


def passport_of(o: dict, role) -> dict | None:
    """Паспорт для карточки `o` — ЕДИНАЯ точка входа боевых вызывающих (load3, room_catalog, hall_catalog): `eid` берётся через `get`,
    карточка без него — fail-closed (`{}`), а не KeyError (Z358: 7 самопроверок prepush падали на `o['eid']`)."""
    return passport_for(o['mid'], o.get('eid'), role, o['params'])
