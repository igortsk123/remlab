"""Тесты /try не ходят в живую базу DEV (`conftest._bez_zhivoj_bazy_kataloga`, 23.12): `docker exec` не вызывается, ответ тот же, что в CI (отказ).
Следим за запуском процессов (`subprocess.Popen`), а не за подменой: уберут подмену из conftest — тест упадёт и на машине с docker, и без него."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def zapuski(monkeypatch):
    """Все запуски процессов за тест: список argv. Запуск идёт дальше как есть (нет docker — FileNotFoundError, как в CI)."""
    log = []
    real = subprocess.Popen

    def popen(args, *a, **k):
        log.append(list(args) if isinstance(args, (list, tuple)) else [str(args)])
        return real(args, *a, **k)
    monkeypatch.setattr(subprocess, 'Popen', popen)
    return log


def docker_v(log):
    return [c for c in log if c and 'docker' in str(c[0])]


def test_catalog_items_fetch_ne_zovet_docker(zapuski):
    CI = sys.modules['catalog_items']                 # автофикстура подмены уже подгрузила модуль
    with pytest.raises(RuntimeError, match='SQL упал'):
        CI.fetch('select 1')                          # отказ как в CI: база не ответила
    assert zapuski and not docker_v(zapuski)


def test_mesh_queue_db_ne_zovet_docker(zapuski):
    MQ = sys.modules['mesh_queue']
    with pytest.raises(RuntimeError):
        MQ.db('select 1')
    assert zapuski and not docker_v(zapuski)


def test_mesh_rep_bez_bazy_pustoj_i_bez_docker(zapuski, monkeypatch):
    """Путь тура `scene_live` → `room_bindings.mesh_rep()` без своей `db`: модель у каждого товара своя ({}), docker не звали."""
    monkeypatch.syspath_prepend(str(ROOT / 'tools' / 'scout'))
    import room_bindings as RB
    assert RB.mesh_rep() == {}
    assert zapuski and not docker_v(zapuski)
