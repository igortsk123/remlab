"""Выбор SQLite для AD2 — импортировать ДО `store` (store.py — байт в байт из комплекта: его SHA сверяют проверки этапов 10–14).
Комплект требует SQLite ≥ 3.51.3 (или исправленные 3.44.6 / 3.50.7). CI ubuntu-24.04 + setup-python связан с системной 3.45.1 —
тогда `sqlite3` подменяется на `sqlean` (колесо с SQLite 3.55, requirements-ci-ops.txt). Нет и его — store.connect откажет с причиной."""
import sqlite3
import sys

v = sqlite3.sqlite_version_info
if not (v >= (3, 51, 3) or v in [(3, 44, 6), (3, 50, 7)]) and 'store' not in sys.modules:
    try:
        import sqlean
        sys.modules['sqlite3'] = sqlean
    except ImportError:
        pass
