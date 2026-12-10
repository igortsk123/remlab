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
def _bez_zhivoj_bazy_korobok(request):
    """Подмена — не через `monkeypatch`: тест вправе звать `monkeypatch.undo()` посреди себя (test_try_etazhi так делает для «второй половины»),
    и это откатило бы нашу подмену вместе с его — база снова живая. Своё сохраняем и возвращаем сами."""
    if request.module.__name__ in _OWN:
        yield
        return
    d = str(ROOT / 'tools' / 'floorplan')
    added = d not in sys.path
    if added:
        sys.path.insert(0, d)
    import korobki
    was = (korobki.PSQL, korobki._ROLI)
    korobki.PSQL = (sys.executable, '-c', 'import sys; sys.exit(1)')    # «база не ответила», без docker
    korobki._ROLI = {}                                                  # кэш удачного ответа не тянем из других тестов
    try:
        yield
    finally:
        korobki.PSQL, korobki._ROLI = was
        if added and d in sys.path:
            sys.path.remove(d)
