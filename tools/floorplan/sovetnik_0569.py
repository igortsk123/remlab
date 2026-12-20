"""Выключатели решений «советник за владельца 20.12 (TG 3709), ADR-0569» (T-20261220-isklyucheniya, этап 3): девять самовольных правок /try.

Правило владельца (ADR-0569): человек видит ответ нейросети. Откатываем то, где код ЗАМЕНЯЕТ или ВЫБРАСЫВАЕТ сказанное нейросетью.
Каждый пункт — свой выключатель в `tools/scout/rules/try-sovetnik-0569.json` (true — решение советника действует, false — как было до него);
файла нет или ключа нет — решение действует (откат — одной строкой в файле). Здесь только чтение: сами правила живут в своих модулях."""
from __future__ import annotations

import json
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / 'scout' / 'rules' / 'try-sovetnik-0569.json'
_KESH: dict = {}


def pravila(path: Path | None = None) -> dict:
    p = Path(path or RULES)
    try:
        m = p.stat().st_mtime_ns
        if _KESH.get('p') != str(p) or _KESH.get('m') != m:
            got = json.loads(p.read_text(encoding='utf-8'))
            _KESH.update(p=str(p), m=m, v=got if isinstance(got, dict) else {})
        return _KESH['v']
    except (OSError, ValueError):
        return {}


def vkl(klyuch: str, path: Path | None = None) -> bool:
    """Решение советника по ключу действует? Нет файла или ключа — действует."""
    return pravila(path).get(klyuch, True) is not False
