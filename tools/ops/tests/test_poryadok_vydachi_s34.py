"""Z180-ochered-s34 (a15): порядок выдачи готовых задач окну в tools/direktor/raspredelenie_okon.py.
Причина (снимок очереди 31.12 04:17): приёмки («<Z>-priemka») шли в расчёт наравне с обычными и при равной срочности брались раньше по номеру в очереди — свободное окно получало приёмку, а обычная ждала.
Порядок: срочность → при равной ОБЫЧНАЯ раньше приёмки → «для этого окна» раньше безадресной → номер в очереди. Срочность не меняем: приёмка p1 по-прежнему раньше обычной p3."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import raspredelenie_okon as R  # noqa: E402

pytest.importorskip('yaml')

KONF = R.proverit_konfig({})
RES = R.razobrat_limity('m1       10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n')


def Z(z, n, id_, prior=5, tolko=None, tekst='', sost='gotova'):
    return dict(z=z, napr=n, prioritet=prior, sost=sost, ispolnitel=None, id=id_, sozd_t=id_, tekst=tekst, tolko_okno=tolko, ne_okno=None)


def okno(i, n=None):
    return dict(mashina='m1', okno=f'work:remlab-a{i}', vid='prostoj', minuty=30, napravlenie=n)


def raspr(zs, okna):
    return R.raspredelit(zs, okna, {}, RES, KONF)


def kto_poluchil(res):
    return {a['okno'].split('-')[-1]: a['z'] for a in res['naznacheniya']}


def test_pri_ravnoj_srochnosti_obychnaya_ran_she_priemki_hot_a_priemka_ran_she_po_nomeru():
    zs = [Z('Z10-priemka', '3', 10, prior=3), Z('Z20', '3', 20, prior=3)]
    assert kto_poluchil(raspr(zs, [okno(1, '3')])) == {'a1': 'Z20'}


def test_srochnost_ne_menyaetsya_priemka_p1_ran_she_obychnoj_p3():
    zs = [Z('Z10-priemka', '3', 20, prior=1), Z('Z20', '3', 10, prior=3)]
    assert kto_poluchil(raspr(zs, [okno(1, '3')])) == {'a1': 'Z10-priemka'}


def test_priemka_s_nomerom_na_konce_tozhe_priemka():
    zs = [Z('Z10-priemka2', '3', 10), Z('Z20', '3', 20)]
    assert kto_poluchil(raspr(zs, [okno(1, '3')])) == {'a1': 'Z20'}


def test_obychnaya_s_pohozhim_imenem_ne_priemka():
    zs = [Z('Z10-priemka-tekst', '3', 10), Z('Z20', '3', 20)]      # имя не оканчивается на -priemka[N] — обычная, идёт по номеру
    assert kto_poluchil(raspr(zs, [okno(1, '3')])) == {'a1': 'Z10-priemka-tekst'}


def test_adresnaya_zadacha_dlya_etogo_okna_ran_she_bezadresnoj():
    zs = [Z('Z10', '3', 10), Z('Z20', '3', 20, tolko='a1')]
    assert kto_poluchil(raspr(zs, [okno(1, '3')])) == {'a1': 'Z20'}


def test_adresnaya_chuzhomu_oknu_ne_otdayotsya_i_bezadresnaya_uhodit():
    zs = [Z('Z10', '3', 10, tolko='a9'), Z('Z20', '3', 20)]
    r = raspr(zs, [okno(1, '3')])
    assert kto_poluchil(r) == {'a1': 'Z20'} and ('Z10', 'для a9, ждёт адресата') in r['otkazy']


def test_poryadok_vydachi_klyuch():
    k = R.poryadok_vydachi
    assert k(Z('Z1', '3', 5, prior=3)) < k(Z('Z1-priemka', '3', 1, prior=3))
    assert k(Z('Z1-priemka', '3', 1, prior=1)) < k(Z('Z1', '3', 5, prior=3))
    assert k(Z('Z1', '3', 9, tolko='a1')) < k(Z('Z2', '3', 1))
    assert k(Z('Z1', '3', 1)) < k(Z('Z2', '3', 2))


def test_dva_okna_dve_zadachi_obychnaya_i_priemka_obe_vydayutsya_obychnaya_pervoj():
    zs = [Z('Z10-priemka', '3', 10), Z('Z20', '3', 20)]
    r = raspr(zs, [okno(1, '3'), okno(2, '3')])
    assert [a['z'] for a in r['naznacheniya']] == ['Z20', 'Z10-priemka']


def test_snimok_ocheredi_obychnyh_ne_menshe_chem_do_pravki_pri_tom_zhe_chisle_okon():
    """Несколько приёмок и обычных одной срочности: окон меньше, чем задач — обычные уходят первыми."""
    zs = [Z(f'Z{i}-priemka', '3', i) for i in range(1, 5)] + [Z(f'Z{i}', '3', 10 + i) for i in range(1, 3)]
    r = raspr(zs, [okno(1, '3'), okno(2, '3')])
    assert sorted(a['z'] for a in r['naznacheniya']) == ['Z1', 'Z2']


# ── настройки конфига s34: сдвиг срочности приёмки и «приёмка без добавки окон» (по умолчанию выключены — расчёт как раньше) ──────────────────────────────

def konf_s(**kw):
    return R.proverit_konfig(kw)


def test_konfig_umolchanie_ne_menyaet_raschet():
    assert KONF['priemka_sdvig'] == 0 and KONF['priemka_bez_dobavki'] is False


@pytest.mark.parametrize('plokho', [dict(priemka_sdvig=6), dict(priemka_sdvig=-1), dict(priemka_sdvig='1'), dict(priemka_sdvig=True), dict(priemka_bez_dobavki='да'), dict(priemka_bez_dobavki=1)])
def test_konfig_plohie_znacheniya_otvergayutsya(plokho):
    with pytest.raises(ValueError):
        konf_s(**plokho)


def test_konfig_horoshie_znacheniya_prinimayutsya():
    k = konf_s(priemka_sdvig=2, priemka_bez_dobavki=True)
    assert k['priemka_sdvig'] == 2 and k['priemka_bez_dobavki'] is True


def test_prior_r_sdvig_tolko_priemke_i_ne_dalshe_9():
    assert R.prior_r(Z('Z1-priemka', '3', 1, prior=1), 1) == 2
    assert R.prior_r(Z('Z1', '3', 1, prior=1), 1) == 1
    assert R.prior_r(Z('Z1-priemka', '3', 1, prior=9), 3) == 9
    assert R.prior_r(Z('Z1-priemka', '3', 1, prior=1), 0) == 1


def test_sdvig_1_priemka_p1_ravna_obychnoj_p2_i_obychnaya_ran_she_bez_sdviga_priemka():
    zs = [Z('Z10-priemka', '3', 10, prior=1), Z('Z20', '3', 20, prior=2)]
    assert kto_poluchil(R.raspredelit(zs, [okno(1, '3')], {}, RES, konf_s(priemka_sdvig=1))) == {'a1': 'Z20'}
    assert kto_poluchil(R.raspredelit(zs, [okno(1, '3')], {}, RES, KONF)) == {'a1': 'Z10-priemka'}


def test_bez_dobavki_priemka_ne_daet_dobavku_a_obychnaya_daet():
    zs = [Z('Z10-priemka', '3', 10, prior=1), Z('Z11-priemka', '3', 11, prior=1)]
    assert R.potrebnost(zs, KONF)['3']['dobavka_max'] > 0
    assert R.potrebnost(zs, konf_s(priemka_bez_dobavki=True))['3']['dobavka_max'] == 0
    zo = [Z('Z10', '3', 10, prior=1)]
    assert R.potrebnost(zo, konf_s(priemka_bez_dobavki=True))['3']['dobavka_max'] > 0


def test_dobavka_obychnoj_p2_idyot_ran_she_dobavki_priemki_p2_pri_ravnoj_srochnosti():
    zs = [Z('Z10-priemka', '3', 1, prior=2), Z('Z20', '3', 2, prior=2), Z('Z21-priemka', '5', 3, prior=2), Z('Z22', '5', 4, prior=2)]
    r = raspr(zs, [okno(1, '3'), okno(2, '5')])      # два окна: по одному своему на направление; обычные первыми
    assert sorted(kto_poluchil(r).values()) == ['Z20', 'Z22']


def vz(z, n, kto, prior=5):
    return dict(Z(z, n, abs(hash(z)) % 100000, prior=prior), sost='vzyata', ispolnitel=kto)


def test_krug_odin_pri_ravnom_chisle_okon_i_srochnosti_napravlenie_s_obychnoj_ran_she_napravleniya_s_priemkoj():
    zs = [Z('A1-priemka', '3', 1, prior=3), Z('Z2', '5', 1, prior=3)]
    r = raspr(zs, [okno(1, None)])      # одно окно без родного направления: достаётся обычной, хотя №3 меньше по номеру
    assert kto_poluchil(r) == {'a1': 'Z2'}


def test_krug_dva_dobavki_pri_ravnoj_srochnosti_obychnaya_ran_she_priemki_cherez_napravleniya():
    zs = [vz('B1', '3', 'a8'), vz('B2', '3', 'a9'), vz('B3', '5', 'a6'), vz('B4', '5', 'a7'), Z('A1-priemka', '3', 1, prior=1), Z('Z2', '5', 2, prior=1)]
    r = raspr(zs, [okno(1, None)])      # минимум у обоих закрыт взятыми; добавка p1 — одно окно: обычной, хотя «A1-priemka» раньше по имени
    assert kto_poluchil(r) == {'a1': 'Z2'}
