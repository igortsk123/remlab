"""Общая подготовка тестов tests/floorplan (T-20261210-p-zhivaya-baza).

Тесты плана /try и воркера гонят код, который в конце зовёт `korobki.roli_kataloga()`: при включённом выключателе
`tools/scout/rules/try-korobki.json` он читает роли каталога живым `docker exec … remlab-devdb psql`. В CI базы нет — запрос
падал, отказ проглатывался (коробок нет), тест зелёный; на машине разработчика база есть — ответ приходил настоящий, и результат зависел
от каталога. Подмена: запрос ролей в тестах — команда, которая сразу отказывает, как в CI. Код корзины не меняем, docker не зовём.

Исключение — `test_try_korobki.py`: он сам проверяет запрос (read-only) и всегда передаёт `run=` явно."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_OWN = {'test_try_korobki'}                      # сами тесты коробок: запрос ролей проверяют они


@pytest.fixture(autouse=True)
def _bez_zhivoj_bazy_korobok(request, monkeypatch):
    if request.module.__name__ in _OWN:
        yield
        return
    monkeypatch.syspath_prepend(str(ROOT / 'tools' / 'floorplan'))
    import korobki
    monkeypatch.setattr(korobki, 'PSQL', (sys.executable, '-c', 'import sys; sys.exit(1)'))   # «база не ответила», без docker
    monkeypatch.setattr(korobki, '_ROLI', {})                                                    # кэш удачного ответа не тянем из других тестов
    yield
