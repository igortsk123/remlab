"""Шаг put: «товар не в наличии — модель не делаем» (Z4569, рубильник rules/put-nalichie.json, по умолчанию ВЫКЛ). Без сети, Salad и денег.
  в наличии → как было · нет в наличии + рубильник вкл → ne_provereno с причиной, до вырезки · выкл → как было ·
  нет данных (нет записи, не bool, нет/кривая дата, старше срока) → как было, не отказ · хеш входа: выкл — прежний, вкл — меняется с записью.
    python3 tools/scout/konveyer/tests/test_put_nalichie.py          (или pytest)"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.append(os.path.abspath(os.path.join(HERE, '..', '..')))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_put_nalichie')
import test_shag_put_gen as T  # noqa: E402  — фикстуры шага put (вырезки, inputs.json, размеры), как у соседних тестов

from tools.scout.konveyer import shag_put as S  # noqa: E402

SEG = '2027-01-02'
PR_ON, PR_OFF, PR_SROK0 = (os.path.join(T.TMP, f'nalichie-{n}.json') for n in ('on', 'off', 'srok0'))
json.dump({'on': True, 'srok_dnej': 3}, open(PR_ON, 'w'))
json.dump({'on': False, 'srok_dnej': 3}, open(PR_OFF, 'w'))
json.dump({'on': True, 'srok_dnej': 0}, open(PR_SROK0, 'w'))


def zap(key, v=False, data='2027-01-02'):
    return {T.SK[key]: {'v_nalichii': v, 'na_datu': data}}


def run(key, nalichie, pravila=PR_ON, **dop):
    kt = T.kont(nalichie=nalichie, nalichie_pravila=pravila, segodnya=SEG, **dop)
    return S.run(T.tovar(key, kt), kt).proverit()


def test_v_nalichii_kak_bylo():
    r = run(T.B, zap(T.B, True))
    assert r.status == 'proshla', r


def test_net_v_nalichii_rubilnik_vkl_ne_provereno_s_prichinoj():
    r = run(T.B, zap(T.B, False))
    assert r.status == 'ne_provereno' and 'нет в наличии' in r.prichina and '2027-01-02' in r.prichina and 'модель не делаем' in r.prichina, r
    assert r.chisla == {'v_nalichii': 0}, r.chisla


def test_net_v_nalichii_rubilnik_vykl_kak_bylo():
    assert run(T.B, zap(T.B, False), pravila=PR_OFF).status == 'proshla'


def test_rubilnik_po_umolchaniyu_vykl_v_repo():
    pr = S.nalichie_pravila()
    assert pr['on'] is False and pr['srok_dnej'] == 3, pr          # файл rules/put-nalichie.json: включает директор, не код
    assert S.nalichie_pravila(os.path.join(T.TMP, 'net-takogo-fajla.json')) == {'on': False, 'srok_dnej': 3}


def test_net_dannyh_o_nalichii_kak_bylo_ne_otkaz():
    for nal in ({}, None, {T.SK[T.B]: False}, {T.SK[T.B]: {'v_nalichii': 'нет', 'na_datu': SEG}}, {T.SK[T.B]: {'v_nalichii': None, 'na_datu': SEG}},
                {T.SK[T.B]: {'v_nalichii': False}}, zap(T.B, False, 'вчера'), zap(T.B, False, None), zap(T.A, False)):
        r = run(T.B, nal)
        assert r.status == 'proshla', (nal, r)


def test_svezhest_zapisi_srok_dnej():
    assert run(T.B, zap(T.B, False, '2026-12-30')).status == 'ne_provereno'          # ровно 3 дня — ещё свежая
    assert run(T.B, zap(T.B, False, '2026-12-29')).status == 'proshla'                # 4 дня — старше срока: данных нет, как было
    assert run(T.B, zap(T.B, False, '2027-01-05')).status == 'proshla'                # дата из будущего — не доверяем
    assert run(T.B, zap(T.B, False, '2026-01-01'), pravila=PR_SROK0).status == 'ne_provereno'   # срок 0 — давность не проверяем


def test_otkaz_do_vyrezki_bez_trat():
    kt = T.kont(nalichie=zap(T.U, False), nalichie_pravila=PR_ON, segodnya=SEG)           # U: вырезки в папке нет — иначе было бы «нет вырезки»
    r = S.run(T.tovar(T.U, kt), kt).proverit()
    assert r.status == 'ne_provereno' and 'нет в наличии' in r.prichina, r
    kt2 = T.kont(nalichie=zap(T.U, True), nalichie_pravila=PR_ON, segodnya=SEG)
    r2 = S.run(T.tovar(T.U, kt2), kt2).proverit()
    assert r2.status == 'ne_provereno' and 'нет в наличии' not in r2.prichina, r2        # в наличии — как раньше, упирается в отсутствие вырезки


def test_hesh_vhoda_vykl_prezhnij_vkl_menyaetsya():
    kt0 = T.kont()
    kt_off = T.kont(nalichie=zap(T.B, False), nalichie_pravila=PR_OFF, segodnya=SEG)
    a = S.vneshnij_vhod(T.tovar(T.B, kt0), kt0)
    b = S.vneshnij_vhod(T.tovar(T.B, kt_off), kt_off)
    assert 'nalichie' not in a and a == b, (a, b)                                       # выкл — хеш байт в байт прежний, даже если записи в dop лежат
    kt_on = T.kont(nalichie=zap(T.B, False), nalichie_pravila=PR_ON, segodnya=SEG)
    c = S.vneshnij_vhod(T.tovar(T.B, kt_on), kt_on)
    assert c['nalichie'] == [False, True], c
    kt_on2 = T.kont(nalichie=zap(T.B, True), nalichie_pravila=PR_ON, segodnya=SEG)
    assert S.vneshnij_vhod(T.tovar(T.B, kt_on2), kt_on2)['nalichie'] == [True, True]
    kt_old = T.kont(nalichie=zap(T.B, False, '2026-12-01'), nalichie_pravila=PR_ON, segodnya=SEG)
    assert S.vneshnij_vhod(T.tovar(T.B, kt_old), kt_old)['nalichie'] == [None, False]      # старая запись = «нет данных», хеш это видит


if __name__ == '__main__':
    import pytest
    sys.exit(pytest.main([__file__, '-q']))
