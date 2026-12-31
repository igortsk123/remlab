"""Z180-ochered-s36: приёмка приёмки не создаётся. Сданная «<Z>-priemka» / «<Z>-priemka2» / «<Z>-priemka-priemka» — кем бы ни была заведена
(обходом или человеком) — не порождает ни s3-задачу «…-priemka» (priemka_zadachami), ни проверку s5 (priemka_ochered → пул vydacha_pula.otkrytye):
её вердикт принимает ведущий (prinyat/vernut). Обычная сданная задача приёмку порождает. Настоящая очередь (SQLite во временной папке)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 1_800_000_000
MIN = 60
PRIEMKI = ['Z901-priemka', 'Z902-priemka2', 'Z903-priemka-priemka']


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(PZ, 'PRIEMKA_VKL', str(tmp_path / 'priemka.txt'))
    return tmp_path


@pytest.fixture
def c():
    c = Q.otkryt()
    for z in ['Z900'] + PRIEMKI:      # все заведены человеком (c2), не обходом: eto_priemka() их приёмкой не считает
        Q.dobavit(c, z, 3, kto='c2', prioritet=3, tekst='бриф', teper=T0 - 3600)
        Q.vzyat_z(c, 'a4', z, teper=T0 - 1800)
        Q.sdat(c, z, 'a4', 'SHA abc123 · вердикт', teper=T0)
    yield c
    c.close()      # не копить открытые файлы: общий прогон папки упирался в ulimit 1024


def sozdano(c):
    PZ.priemka_zadachami(c, Q, T0 + 20 * MIN, vkl={'all'})
    return sorted(r['z'] for r in c.execute("SELECT z FROM zadachi WHERE sozd_t > ?", (T0,)))


def test_obychnaya_porozhdaet_priemka_ne_porozhdaet(c):
    assert [x['z'] for x in Q.priemka_ochered(c)] == ['Z900']      # s5: проверка — только обычной сдаче
    assert [x['z'] for x in PZ.nuzhnye(c, Q, T0 + 20 * MIN)] == ['Z900']
    assert sozdano(c) == ['Z900-priemka']      # s3: задача-приёмка — только обычной сдаче


def test_pul_ne_vidit_sdach_priemok(c):
    imena = {r['z'] for r in VP.otkrytye(c, pvkl={'all'}, teper=T0 + 20 * MIN)}
    assert 'Z900-priemka' in imena
    assert not {z + '-priemka' for z in PRIEMKI} & imena


def test_imya_priemki():
    assert all(Q.imya_priemki(z) for z in PRIEMKI)
    assert not any(Q.imya_priemki(z) for z in ['Z900', 'Z177-priemka-x', 'Z1675-arhiv', '', None])


@pytest.mark.parametrize('mutant, ozhid', [
    (lambda z: False, ['Z900', 'Z901-priemka', 'Z902-priemka2', 'Z903-priemka-priemka']),     # условие снято — приёмкам снова положена приёмка
    (lambda z: True, []),                                                                    # условие ловит всё — и обычной сдаче приёмки нет
])
def test_mutant_usloviya(c, monkeypatch, mutant, ozhid):
    """Мутант условия: тесты выше на нём падают (нужны ровно ['Z900'] в обоих путях)."""
    monkeypatch.setattr(Q, 'imya_priemki', mutant)
    assert sorted(x['z'] for x in PZ.nuzhnye(c, Q, T0 + 20 * MIN)) == ozhid
    assert sorted(x['z'] for x in Q.priemka_ochered(c)) == ozhid
