"""Z180-f2 (r14, ретро выдачи 09:23–10:25): строка ВЗЯЛ/ВЫДАЧА про окно перестаёт держать выдачу, если окно после неё само написало СДАЛ/СДАНО/ГОТОВО про ту же Z
(obhod_rabochie.hod_pro_okno). Раньше окно, сдавшее задачу через 3 мин, простаивало до 15 мин без выдачи (12 из 57 кругов простоя)."""
import datetime as _dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402


@pytest.fixture(autouse=True)
def domashnyaya_papka_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def t(chas, minuta):
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def pro(hod, okno='a1', chas=10, minuta=10):
    return O.hod_pro_okno(hod, okno, t(chas, minuta))


def test_vzyal_i_sdal_togo_zhe_z_ne_derzhit():
    assert pro('[10:02] a1 ВЗЯЛ Z5 · срок 10:30\n')                                     # без сдачи — держит, как раньше
    assert not pro('[10:02] a1 ВЗЯЛ Z5 · срок 10:30\n[10:06] a1 СДАЛ Z5: готово\n')
    assert not pro('[10:02] a1 ВЗЯЛ Z5\n[10:06] a1 → c1 №4 · Z5 СДАНО, ветка x\n')
    assert not pro('[10:02] a1 ВЗЯЛ Z5\n[10:06] a1 Z5 ГОТОВО\n')


def test_vydacha_ot_vedushchego_i_sdal_okna():
    h = '[10:00] a5 №7 → директору · ВЫДАЧА a3 Z388 (фикс)\n[10:07] a3 СДАЛ Z388\n'
    assert pro(h, 'a3') is False
    assert pro('[10:00] a5 №7 → директору · ВЫДАЧА a3 Z388 (фикс)\n', 'a3') is True


def test_sdal_drugoj_z_ili_bez_z_ne_snimaet():
    assert pro('[10:02] a1 ВЗЯЛ Z5\n[10:06] a1 СДАЛ Z4\n')                               # другая Z
    assert pro('[10:02] a1 ВЗЯЛ Z5\n[10:06] a1 СДАЛ, жду приёмку\n')                    # без Z — осторожно держим
    assert not pro('[10:02] a1 ВЗЯЛ (без номера)\n[10:06] a1 СДАЛ Z4\n')                # ВЗЯЛ без Z — про любую


def test_vzyal_drugoj_zadachi_posle_sdal_i_dve_zadachi():
    assert pro('[10:02] a1 ВЗЯЛ Z5\n[10:05] a1 СДАЛ Z5\n[10:07] a1 ВЗЯЛ Z6\n')            # новая задача после сдачи держит
    assert pro('[10:02] a1 ВЗЯЛ Z5\n[10:03] a1 ВЗЯЛ Z6\n[10:06] a1 СДАЛ Z5\n')            # Z6 ещё в работе
    assert not pro('[10:02] a1 ВЗЯЛ Z5\n[10:03] a1 ВЗЯЛ Z6\n[10:06] a1 СДАЛ Z5\n[10:08] a1 СДАЛ Z6\n')
    assert pro('[10:02] a1 ВЗЯЛ Z5\n[10:03] a1 ВЗЯЛ Z6\n[10:06] a1 СДАЛ Z6\n')            # Z5 ещё в работе (держит не только последняя ВЗЯЛ)


def test_sdal_chuzhogo_okna_i_do_vzyal_ne_vlyayut():
    assert pro('[10:02] a1 ВЗЯЛ Z5\n[10:06] a2 СДАЛ Z5\n')                               # сдал не автор
    assert pro('[10:02] a1 ВЗЯЛ Z5\n[10:06] a11 СДАЛ Z5\n')                             # a11 ≠ a1
    assert pro('[10:00] a1 СДАЛ Z5\n[10:02] a1 ВЗЯЛ Z5\n')                              # СДАЛ раньше ВЗЯЛ
    assert not pro('[09:30] a1 ВЗЯЛ Z5\n[09:40] a1 СДАЛ Z5\n', chas=10, minuta=10)        # обе строки старше 15 мин


def test_sdal_za_oknom_vremeni_ne_snimaet_vzyal_v_okne():
    assert pro('[10:02] a1 ВЗЯЛ Z5\n[10:30] a1 СДАЛ Z5\n')                               # СДАЛ «из будущего» — не считаем


def test_formy_vremeni_i_registr():
    assert not pro('Wed 30.12 10:02 a1 ВЗЯЛ Z5\nWed 30.12 10:06 a1 сдал Z5\n')
    assert not pro('[30.12 10:02] a1: взял Z5\n[30.12 10:06] a1: Z5 сдано\n')


def test_polnoch():
    assert not O.hod_pro_okno('[23:58] a1 ВЗЯЛ Z5\n[00:03] a1 СДАЛ Z5\n', 'a1', t(0, 8))


def test_nazvaniya_z_s_defisom_i_registr_z():
    assert not pro('[10:02] a1 ВЗЯЛ Z163-p2podpisi28\n[10:06] a1 → Z163-p2podpisi28 готово: подписи\n')
    assert pro('[10:02] a1 ВЗЯЛ Z163-p2podpisi28\n[10:06] a1 → Z163-p2zapusk3 готово\n')
