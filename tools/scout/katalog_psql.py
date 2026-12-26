"""Как читать каталог (`products`, `room_catalog`) — одно место для читателей каталога в пути /try (Z142, 26.12, директор ❓69: «стенд = будущий прод, каталог ему нужен как на проде»).

БЫЛО. Читатели (`catalog_items`, `catalog_media`, `floorplan/korobki`) жёстко звали `docker exec -i remlab-devdb psql …`. Воркер стенда (`remlab-stend-worker`, `remlab-stend-papi`) — отдельный пользователь без docker:
журнал стенда «коробки мебели в 3D: сбой … база каталога не ответила: permission denied … docker.sock — план как есть» → «только стены, мебели нет».
СТАЛО. Переменная окружения `REMLAB_CATALOG_PSQL_CMD` — команда psql ДО запроса (без запроса и без флагов вывода), например
    REMLAB_CATALOG_PSQL_CMD=psql -h 127.0.0.1 -p 5433 -U remlab -d remlab
Пароль — как у любого psql: `PGPASSWORD` в окружении процесса (в журнал и в код не пишется). Читатель дописывает свои флаги вывода и запрос (`хвост`).
Нет переменной — всё как раньше (docker exec в `remlab-devdb`, имя базы из `REMLAB_DEVDB_NAME`); поведение на pakardev не меняется.

ПРАВИЛА.
  • Читатели только читают: при заданной переменной команда идёт через `env PGOPTIONS=-c default_transaction_read_only=on …` — запись в каталог по этому пути невозможна (на docker-пути у `korobki` то же самое уже было).
  • Пустая или из одних пробелов переменная = не задана (пустая строка в EnvironmentFile не должна ломать pakardev).
  • Разбор — `shlex.split` (кавычки как в оболочке); сама команда не проверяется и не печатается: пароли в неё не кладём.
Чистые функции — их проверяет `konveyer/tests/test_katalog_psql.py`."""
from __future__ import annotations

import os
import shlex

ENV = 'REMLAB_CATALOG_PSQL_CMD'
READ_ONLY = ('env', 'PGOPTIONS=-c default_transaction_read_only=on')


def komanda_iz_okruzheniya(env: dict | None = None) -> list:
    """→ команда psql из `REMLAB_CATALOG_PSQL_CMD` (список слов) или [] — переменной нет/пустая."""
    return shlex.split(((env if env is not None else os.environ).get(ENV) or '').strip())


def psql_cmd(po_umolchaniyu, hvost=(), env: dict | None = None) -> list:
    """Полная команда: `po_umolchaniyu` (docker exec … psql … — как было) + `hvost` (флаги вывода/запрос); переменная задана — вместо `po_umolchaniyu` её команда под `env PGOPTIONS=…read_only`."""
    ext = komanda_iz_okruzheniya(env)
    return [*(READ_ONLY + tuple(ext) if ext else po_umolchaniyu), *hvost]
