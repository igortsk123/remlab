"""Z4114: общий помощник тестов очереди `ochered_pomoshchniki.vzyat_kartu` — отличает «карточку нельзя выдать из-за проверки s5» (выдаём напрямую) от любой иной причины отказа (падаем).
Настоящая очередь (SQLite во временной папке); боевая не трогается."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'direktor'))
sys.path.insert(0, HERE)
import ochered_pomoshchniki as OP  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

SHA = '19982c1b888e83d5d654b154a792a07aa486f088'


@pytest.fixture(autouse=True)
def sreda(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def _sdana(c, z='Z1', avtor='a1'):
    Q.dobavit(c, z, 1, kto='c2', tekst='суть', teper=1000)
    Q.vzyat_z(c, avtor, z, teper=1100)
    Q.sdat(c, z, avtor, f'СДАНО коммит {SHA}', teper=1200)


def _karta(c, z='Z1'):
    pz = z + '-priemka'
    Q.dobavit(c, pz, 1, kto='obhod', tekst=f'[приёмка] принять {z}', teper=1300)
    return pz


def _s5(c, z='Z1'):
    v = Q._versiya_sdachi(c, z)[0]
    c.execute("INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t, status, zakryta_t, verdikt) VALUES (?,?,?,?,?,'zakryta',?,?)",
              (z, v, 'b2', 1, 1, 2, json.dumps(dict(itog='PASS', sha=SHA, punkty={}, prichina='x'))))


def _strochka(c, z):
    return c.execute('SELECT sost, ispolnitel FROM zadachi WHERE z=?', (z,)).fetchone()


def test_obychnaya_karta_vydayotsya_kak_vsegda():
    c = Q.otkryt()
    _sdana(c)
    pz = _karta(c)
    assert not Q.proverka_starym_putem_dlya_karty(c, pz)
    OP.vzyat_kartu(c, 'b3', pz, 1400)
    s = _strochka(c, pz)
    assert (s['sost'], s['ispolnitel']) == ('vzyata', 'b3')


def test_karta_s_proverkoj_s5_vydayotsya_napryamuyu():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    pz = _karta(c)
    assert Q.proverka_starym_putem_dlya_karty(c, pz)
    assert Q.vzyat_z(c, 'b3', pz, teper=1400) is None      # боевой путь её не выдаёт (Z3560) — ради этого помощник и нужен
    OP.vzyat_kartu(c, 'b3', pz, 1400)
    s = _strochka(c, pz)
    assert (s['sost'], s['ispolnitel']) == ('vzyata', 'b3')


def test_inaya_prichina_otkaza_padaet_a_ne_pryachetsya():
    c = Q.otkryt()
    _sdana(c)
    pz = _karta(c)
    Q.vzyat_z(c, 'b4', pz, teper=1350)      # карточку уже взяло другое окно — vzyat_z откажет, но не из-за s5
    assert not Q.proverka_starym_putem_dlya_karty(c, pz)
    with pytest.raises(AssertionError, match='не из-за проверки'):
        OP.vzyat_kartu(c, 'b3', pz, 1400)
    assert _strochka(c, pz)['ispolnitel'] == 'b4'      # чужое окно не перебито


def test_karta_s_s5_no_uzhe_zanyata_drugim_oknom_ne_perebivaetsya():
    c = Q.otkryt()
    _sdana(c)
    _s5(c)
    pz = _karta(c)
    OP.vzyat_kartu(c, 'b4', pz, 1350)
    with pytest.raises(AssertionError):
        OP.vzyat_kartu(c, 'b3', pz, 1400)      # прямая выдача второму окну не записывается (_vzyat_stroku требует свободную карточку)
    assert _strochka(c, pz)['ispolnitel'] == 'b4'
