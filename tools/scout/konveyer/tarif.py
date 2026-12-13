"""Один сторож тарифа Salad для конвейера (владелец TG 5947: повышение не работает).
Разрешённые тарифы — `tier_ladder` из rules/salad-resources.json, одна правда с `kit_driver`; в коде тарифов нет. Без тяжёлых зависимостей."""
from __future__ import annotations

import json
import os

PRAVILA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rules', 'salad-resources.json')


class TarifVyshe(ValueError):
    """Ключ конвейера просит тариф вне лестницы."""


def razreshennye(path: str | None = None) -> list:
    """Ступени лестницы; нет файла или списка — пусто (отказ любому тарифу). `batch` ступенью не бывает."""
    try:
        with open(path or PRAVILA, encoding='utf-8') as f:
            v = json.load(f).get('tier_ladder')
    except (OSError, ValueError, AttributeError):
        return []
    return [str(x) for x in v if str(x) != 'batch'] if isinstance(v, list) else []


def tolko_low(dop: dict, *klyuchi: str) -> None:
    """Ключ с тарифом вне лестницы — отказ с причиной. Без `klyuchi` — все ключи настроек, где в имени есть `tier` и значение — слово (минуты ожидания не тариф)."""
    dop = dop or {}
    ok = razreshennye()
    for k in klyuchi or [k for k, v in dop.items() if 'tier' in k and isinstance(v, str)]:
        v = dop.get(k)
        if v and str(v) not in ok:
            raise TarifVyshe(f'ключ {k}={v}: Salad только {", ".join(ok) or "— список tier_ladder пуст"} '
                             '(владелец TG 5947: повышение не работает; нет машин — другой поставщик)')
