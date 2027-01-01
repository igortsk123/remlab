"""Z3922 · очередь рабочих (tools/direktor/ochered_rabochih.py): запись ждёт занятый замок, а не падает «database is locked».
Нагрузочный test_ochered_atomic::test_nagruzka_8_processov под нагрузкой cpu1 (load > 100) падал: 8 писателей стоят в очереди на один файл, каждый коммит медленный,
и хвосту очереди не хватало одного 30-секундного ожидания. Здесь — то же без нагрузки, детерминированно: ДРУГОЙ процесс держит замок записи заранее известное время,
а ожидание одной попытки (OCHERED_BUSY_MS) в тесте куда короче. Проверка атомарности (test_ochered_atomic) не ослаблена. База — только tmp_path (OCHERED_DB)."""
import multiprocessing
import os
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.environ.get('OCHERED_MODUL_DIR') or os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402

CTX = multiprocessing.get_context('fork')


@pytest.fixture(autouse=True)
def db_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_BUSY_MS', '100')      # одна попытка sqlite — 0,1 с; дальше работает только повтор BEGIN IMMEDIATE из кода очереди


def _derzhit(put, sek, gotov):
    """Другой процесс: берёт замок записи, говорит «взял», держит sek секунд, отпускает."""
    c = sqlite3.connect(put, isolation_level=None, timeout=30)
    c.execute('BEGIN IMMEDIATE')
    gotov.set()
    time.sleep(sek)
    c.execute('COMMIT')
    c.close()


def _s_zamkom(sek):
    Q.otkryt(os.environ['OCHERED_DB']).close()      # база и схема уже есть
    gotov = CTX.Event()
    p = CTX.Process(target=_derzhit, args=(os.environ['OCHERED_DB'], sek, gotov))
    p.start()
    assert gotov.wait(60), 'держатель замка не стартовал'
    return p


def test_zapis_dozhidaetsya_zamka_dolshe_odnoj_popytki(monkeypatch):
    monkeypatch.setenv('OCHERED_POVTOR_S', '60')
    c = Q.otkryt(os.environ['OCHERED_DB'])
    p = _s_zamkom(1.5)
    t0 = time.monotonic()
    Q.dobavit(c, 'Z1', 3, kto='c2')      # 0,1 с одной попытки << 1,5 с замка: без повтора упадёт «database is locked»
    assert time.monotonic() - t0 >= 0.5
    p.join(60)
    assert p.exitcode == 0
    assert [z['z'] for z in Q.spisok(c)] == ['Z1']


def test_vzyat_dozhidaetsya_zamka_i_beret_rovno_odnu(monkeypatch):
    monkeypatch.setenv('OCHERED_POVTOR_S', '60')
    c = Q.otkryt(os.environ['OCHERED_DB'])
    Q.dobavit(c, 'Z1', 3, kto='c2')
    p = _s_zamkom(1.5)
    r = Q.vzyat(c, 'a1', napr=3)
    assert r and r['z'] == 'Z1'
    p.join(60)
    assert p.exitcode == 0
    z = {x['z']: x for x in Q.spisok(c)}['Z1']
    assert z['sost'] == 'vzyata' and z['ispolnitel'] == 'a1'


def test_predel_ozhidaniya_sobludaetsya_a_ne_beskonechnyj_cikl(monkeypatch):
    monkeypatch.setenv('OCHERED_POVTOR_S', '0.3')
    c = Q.otkryt(os.environ['OCHERED_DB'])
    p = _s_zamkom(8)
    t0 = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match='locked'):
        Q.dobavit(c, 'Z1', 3, kto='c2')
    assert time.monotonic() - t0 < 6      # вышли по пределу 0,3 с, а не дождались конца замка (8 с)
    p.join(60)
    assert p.exitcode == 0
    assert Q.spisok(c) == []      # неудавшаяся запись ничего не оставила


def test_ne_lockedovaya_oshibka_ne_povtoryaetsya(monkeypatch):
    monkeypatch.setenv('OCHERED_POVTOR_S', '60')
    c = Q.otkryt(os.environ['OCHERED_DB'])
    Q.dobavit(c, 'Z1', 3, kto='c2')
    with pytest.raises(Q.OcheredError):      # дубль Z — отказ по делу, сразу, без ожидания
        t0 = time.monotonic()
        try:
            Q.dobavit(c, 'Z1', 3, kto='c2')
        finally:
            assert time.monotonic() - t0 < 5


def test_drugaya_oshibka_sqlite_ne_povtoryaetsya(monkeypatch):
    monkeypatch.setenv("OCHERED_POVTOR_S", "4")
    c = Q.otkryt(os.environ["OCHERED_DB"])
    c.execute("BEGIN")      # транзакция уже открыта: BEGIN IMMEDIATE даст «cannot start a transaction within a transaction» — не «locked», ждать нечего
    t0 = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match="within a transaction"):
        Q.dobavit(c, "Z1", 3, kto="c2")
    assert time.monotonic() - t0 < 2      # сразу, а не через весь предел повтора
    c.execute("ROLLBACK")
