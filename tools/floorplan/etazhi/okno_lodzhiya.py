#!/usr/bin/env python3
"""ОКНО ЧЕРЕЗ ЛОДЖИЮ — одно правило для имени комнаты и для мебели (T-20261130-okno-cherez-lodzhiyu; директор common 30.11, живое задание HoZDNqT5, Тюмень, студия
с тёплой лоджией: главная комната 12,84 м² названа «Помещение 2» (E8: «Комната N — только с окном»), гостиной отказано `living_no_window`, мебели нет).

ПРАВИЛО. Окно лоджии или балкона, куда из комнаты ведёт дверь или проём, считается окном этой комнаты. Условие, все три:
  1. есть уличное помещение (лоджия/балкон/терраса — решает вызывающий: поле `ceiling:false`/`use`, слово в имени, флаг `outdoor`) с окном у его контура;
  2. есть дверь или проём (`door` / `passage` / `opening`), центр которого у контура КОМНАТЫ и у контура уличного помещения (общая стена);
  3. правило включено (`rules/okno-lodzhiya.json#enabled`, по умолчанию да).
Лоджия без окна, нет двери/проёма в неё, комната сама уличная — окна нет. Функция чистая: единицы любые (см или м), но одни и те же у контуров, точек и `kasanie`.

Зовут ОБА места, чтобы правило не разъехалось: `neutral_names.room_facts` (имя; метры, `TOUCH_M`) и `trial_room.light_of` (отказ `living_no_window`, флаг спальни
`no_window`; см, `opening_near_cm`). Загружается по пути файла (`importlib`), как `nomera.py` грузит `neutral_names.py`: оба вызывающих запускаются и как модуль, и как скрипт с `-I`.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
# Выключатель один (tools/scout/rules/okno-lodzhiya.json), мест у модуля два: в репо (tools/floorplan/etazhi/) и в корне плоского снимка /try, где рядом лежит копия tools/
# того же SHA (T-20261204-70: путь репо из корня снимка уводил наружу, файла не находил — правило было ВКЛ всегда). Снимок — первым: наружу из него не читать.
_KANDIDATY = (os.path.join(HERE, 'tools', 'scout', 'rules', 'okno-lodzhiya.json'), os.path.join(HERE, '..', '..', 'scout', 'rules', 'okno-lodzhiya.json'))
RULES_PATH = next((p for p in _KANDIDATY if os.path.exists(p)), _KANDIDATY[-1])
DOOR_KINDS = ('door', 'passage', 'opening')


def vklyucheno(path: str | None = None) -> bool:
    """Выключатель правила. Файла нет или он не читается — ВКЛ (правило владельца «Комната N — помещению с окном» этим расширяется)."""
    try:
        with open(path or RULES_PATH, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return True
    return not (isinstance(d, dict) and d.get('enabled') is False)


def okno_cherez_lodzhiyu(komnata, ulichnye, dveri, okna, kasanie: float, on: bool | None = None) -> bool:
    """`komnata` — контур (shapely); `ulichnye` — контуры уличных помещений (без самой комнаты); `dveri` — точки (центры) дверей/проёмов; `okna` — точки (центры) окон;
    `kasanie` — «у контура» (≤, те же единицы). → окно комнаты есть через лоджию/балкон. `on` — выключатель (None — прочесть файл)."""
    if on is None:
        on = vklyucheno()
    if not on or komnata is None or not ulichnye or not dveri or not okna:
        return False
    for u in ulichnye:
        if u is None or u.is_empty:
            continue
        if not any(u.distance(w) <= kasanie for w in okna):
            continue
        if any(komnata.distance(d) <= kasanie and u.distance(d) <= kasanie for d in dveri):
            return True
    return False
