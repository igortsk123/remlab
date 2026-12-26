"""Z76 (26.12): prepush красный на origin/main — test_утро_нет_таблицы_пусто → «no such table: epizody» наружу (pytest -n 6, venv со sqlean).
Причина: `except sqlite3.OperationalError` в epizody.py ловил класс стандартного sqlite3, а соединение было sqlean (подмена sqlite_vybor при SQLite < 3.51.3)
— зависело от порядка импортов в процессе. Теперь ошибка узнаётся по имени и модулю (sqlite3 | sqlean), порядок не важен. Тест не зависит от того,
какой SQLite в окружении: класс sqlean подставляется вручную."""
import os
import sqlite3
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_zhurnal_epizody  # noqa: E402,F401  — подключает путь к tools/direktor/ad2
import epizody as E  # noqa: E402

NOW = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)


def _klass(imya, modul):
    return type(imya, (Exception,), {'__module__': modul})


class Soedinenie:
    """Соединение, чей execute падает заданной ошибкой (как sqlean при отсутствии таблицы)."""
    def __init__(self, oshibka):
        self.oshibka = oshibka

    def execute(self, *a, **k):
        raise self.oshibka('no such table: epizody')


@pytest.mark.parametrize('modul', ['sqlean.dbapi2', 'sqlite3'])
def test_net_tablicy_utro_pusto_dlya_lyubogo_klassa_oshibki(modul):
    c = Soedinenie(_klass('OperationalError', modul))
    assert E.utro_stroki(c, 'vkl') == []


@pytest.mark.parametrize('modul', ['sqlean.dbapi2', 'sqlite3'])
def test_net_tablicy_dolya_lozhnyh_pusto_dlya_lyubogo_klassa_oshibki(modul):
    r = E.dolya_lozhnyh(Soedinenie(_klass('OperationalError', modul)), NOW, 'vkl')
    assert r['vsego'] == 0 and r['lozhnyh'] == 0


def test_nastoyashchee_sqlite3_bez_tablicy_pusto():
    c = sqlite3.connect(':memory:')
    assert E.utro_stroki(c, 'vkl') == [] and E.dolya_lozhnyh(c, NOW, 'vkl')['vsego'] == 0


@pytest.mark.parametrize('imya,modul', [('ProgrammingError', 'sqlean.dbapi2'), ('OperationalError', 'drugaya_biblioteka'), ('DatabaseError', 'sqlite3')])
def test_chuzhie_oshibki_ne_glotayutsya(imya, modul):
    c = Soedinenie(_klass(imya, modul))
    with pytest.raises(Exception):
        E.utro_stroki(c, 'vkl')
    with pytest.raises(Exception):
        E.dolya_lozhnyh(c, NOW, 'vkl')


def test_oshibka_sqlite_uznaet_po_imeni_i_modulyu():
    assert E.oshibka_sqlite(_klass('OperationalError', 'sqlean.dbapi2')('x'))
    assert E.oshibka_sqlite(sqlite3.OperationalError('x'))
    assert not E.oshibka_sqlite(ValueError('x')) and not E.oshibka_sqlite(_klass('OperationalError', 'postgres')('x'))
