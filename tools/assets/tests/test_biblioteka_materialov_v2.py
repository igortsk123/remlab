"""Z3403 + Z3473 (v2): тесты библиотеки материалов. Синтетика, без сети и файлов. Запуск: python -m pytest -q tools/assets/tests/test_biblioteka_materialov_v2.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import biblioteka_materialov_v2 as B  # noqa: E402


def mash(sm=30):
    return B.masshtab([sm, sm], 750)


def obr(i, kat='tkan', kl='велюр', st='GODEN', por=None, lab=(50, 0, 0)):
    return {'kategoriya': kat, 'id': i, 'klass': kl, 'poroda': por, 'status': st, 'cvet_lab_srednij': list(lab)}


def lib(*o):
    return {'obrazcy': list(o)}


# ---- класс ----
def test_klass_sinonim_rogozhka():
    assert B.klass('Рогожка') == 'рогожа'


def test_klass_neizvesten():
    with pytest.raises(ValueError):
        B.klass('кожзам')


@pytest.mark.parametrize('kl,teg', [('велюр', ['velvet', 'red']), ('велюр', ['microsuede']), ('букле', ['boucle', 'wool']), ('шенилл', ['chenille']), ('рогожа', ['linen', 'woven'])])
def test_klass_podtverzhden_da(kl, teg):
    assert B.klass_podtverzhden(kl, teg)[0] == 'да'


@pytest.mark.parametrize('kl,teg', [('велюр', ['fleece', 'plush']), ('велюр', ['faux', 'fur']), ('велюр', ['corduroy', 'velveteen']), ('букле', ['jersey', 'knit']), ('рогожа', ['dish', 'towel', 'woven']), ('велюр', ['red'])])
def test_klass_podtverzhden_net(kl, teg):
    assert B.klass_podtverzhden(kl, teg)[0] == 'нет'


def test_gladkaya_klass_bez_tegov_podtverzhden():
    assert B.klass_podtverzhden('гладкая', [])[0] == 'да'


def test_ekokozha_tolko_chelovek():
    assert B.klass_podtverzhden('экокожа', ['leather'])[0] == 'нет_данных'
    assert B.status_tkani('экокожа', 'нет_данных', False, 'vidna', mash()) == 'ZHDET_RESHENIE'


# ---- масштаб ----
def test_masshtab_ne_ukazan():
    assert B.masshtab([0, 0])['status'] == 'ne_ukazan'
    assert B.masshtab(None)['status'] == 'ne_ukazan'
    assert B.masshtab([30, 0])['status'] == 'ne_ukazan'


def test_masshtab_izvesten():
    m = B.masshtab([30, 30], 750)
    assert m['status'] == 'izvesten' and m['sm'] == 30.0 and m['otnoshenie_k_kodu'] == 0.4


# ---- видимость фактуры ----
def test_faktura_porogi_po_klassu():
    assert B.faktura_vidna('велюр', 0.6) == 'vidna'
    assert B.faktura_vidna('рогожа', 0.6) == 'ne_vidna'
    assert B.faktura_vidna('рогожа', 1.5) == 'vidna'
    assert B.faktura_vidna('рогожа', None) == 'net_izmereniya'


# ---- статус ткани ----
def test_status_tkani_prioritet():
    ok = mash()
    assert B.status_tkani('велюр', 'да', False, 'vidna', ok) == 'GODEN'
    assert B.status_tkani('велюр', 'нет', True, 'ne_vidna', B.masshtab(None)) == 'KLASS_NE_PODTVERZHDEN'   # класс важнее всего
    assert B.status_tkani('велюр', 'да', True, 'ne_vidna', B.masshtab(None)) == 'KRUPNYJ_RISUNOK'
    assert B.status_tkani('велюр', 'да', False, 'ne_vidna', B.masshtab(None)) == 'FAKTURA_NE_VIDNA'
    assert B.status_tkani('велюр', 'да', False, 'vidna', B.masshtab(None)) == 'UNKNOWN_MASSHTAB'


def test_gladkaya_bez_proverki_klassa_i_faktury():
    assert B.status_tkani('гладкая', 'да', False, 'ne_vidna', mash()) == 'GODEN'
    assert B.status_tkani('гладкая', 'да', True, 'vidna', mash()) == 'KRUPNYJ_RISUNOK'


# ---- дерево ----
def test_poroda():
    assert B.poroda(['oak', 'wood']) == 'дуб'
    assert B.poroda(['american walnut', 'veneer']) == 'орех'
    assert B.poroda(['wood', 'smooth']) == 'неизвестна'
    assert B.poroda(['soak']) == 'неизвестна'   # не по подстроке


def test_derevo_karantin_i_provereno():
    m = mash(100)
    assert B.status_dereva('однотон', 2.0, ['wood'], '', m) == 'KARANTIN_ODNOTON'
    assert B.status_dereva('полосы без волокон', 2.0, ['wood'], '', m) == 'KARANTIN_POLOSY'
    assert B.status_dereva('однотон, серая', 2.0, ['wood'], '', m) == 'KARANTIN_ODNOTON'
    assert B.status_dereva('', 2.0, ['wood', 'painted'], '', m) == 'KARANTIN_NE_MEBEL'
    assert B.status_dereva('', 0.5, ['wood'], '', m) == 'FAKTURA_NE_VIDNA'
    assert B.status_dereva('серая', 2.0, ['wood'], '', m) == 'PROVERIT_SERYJ'
    assert B.status_dereva('', 2.0, ['wood', 'weathered'], '', m) == 'PROVERIT_IZNOSHEN'
    assert B.status_dereva('', 2.0, ['wood'], '', B.masshtab(None)) == 'UNKNOWN_MASSHTAB'
    assert B.status_dereva('', 2.0, ['wood'], '', m) == 'GODEN'


def test_derevo_sigma_granica():
    m = mash(100)
    assert B.status_dereva('', B.DEREVO_SIGMA_MIN, ['wood'], '', m) == 'GODEN'
    assert B.status_dereva('', B.DEREVO_SIGMA_MIN - 0.01, ['wood'], '', m) == 'FAKTURA_NE_VIDNA'


# ---- выбор: главное правило ----
def test_vybrat_tolko_goden():
    L = lib(obr('a', st='KARANTIN_ODNOTON'), obr('b'), obr('c', st='UNKNOWN_MASSHTAB'))
    assert B.vybrat(L, 'tkan', 'велюр')['id'] == 'b'


def test_vybrat_drugoj_klass_zapreshchen():
    L = lib(obr('a', kl='рогожа'), obr('b', kl='велюр', st='KLASS_NE_PODTVERZHDEN'))
    with pytest.raises(B.NetObraztsa):
        B.vybrat(L, 'tkan', 'велюр')          # рогожа GODEN есть, но класс другой — подмены нет


def test_vybrat_net_klassa_voobshche():
    with pytest.raises(B.NetObraztsa):
        B.vybrat(lib(obr('a')), 'tkan', 'шенилл')


def test_vybrat_zamena_s_resheniem():
    L = lib(obr('a', kl='рогожа'))
    o = B.vybrat(L, 'tkan', 'велюр', reshenie={'kto': 'директор', 'prichina': 'нет велюра', 'razreshit': 'рогожка'})
    assert o['id'] == 'a' and o['zamena'] is True


@pytest.mark.parametrize('r', [{}, {'kto': 'p20'}, {'kto': '', 'prichina': 'x', 'razreshit': 'рогожа'}, {'kto': 'x', 'prichina': 'y'}, 'да', None])
def test_vybrat_plokhoe_reshenie_ne_pomogaet(r):
    L = lib(obr('a', kl='рогожа'))
    with pytest.raises(B.NetObraztsa):
        B.vybrat(L, 'tkan', 'велюр', reshenie=r)


def test_reshenie_ne_delaet_negodnoe_godnym():
    L = lib(obr('a', kl='рогожа', st='KARANTIN_ODNOTON'))
    with pytest.raises(B.NetObraztsa):
        B.vybrat(L, 'tkan', 'велюр', reshenie={'kto': 'd', 'prichina': 'p', 'razreshit': 'рогожа'})


def test_vybrat_blizhajshij_cvet_i_tie_break():
    L = lib(obr('z', lab=(50, 0, 0)), obr('a', lab=(50, 0, 0)), obr('far', lab=(90, 0, 0)))
    assert B.vybrat(L, 'tkan', 'велюр', cvet_lab=(52, 0, 0))['id'] == 'a'      # ближе, при равенстве — меньший id
    assert B.vybrat(L, 'tkan', 'велюр', cvet_lab=(88, 0, 0))['id'] == 'far'


def test_vybrat_derevo_poroda_strogo():
    L = lib(obr('o', 'derevo', 'дерево', por='дуб'), obr('w', 'derevo', 'дерево', por='орех'))
    assert B.vybrat(L, 'derevo', 'дуб')['id'] == 'o'
    with pytest.raises(B.NetObraztsa):
        B.vybrat(L, 'derevo', 'сосна')
    assert B.vybrat(L, 'derevo', 'сосна', reshenie={'kto': 'd', 'prichina': 'p', 'razreshit': 'орех'})['id'] == 'w'


def test_vybrat_derevo_neizvestna_beret_lyuboe_goden():
    L = lib(obr('o', 'derevo', 'дерево', por='дуб', st='KARANTIN_ODNOTON'), obr('w', 'derevo', 'дерево', por='орех'))
    assert B.vybrat(L, 'derevo', 'неизвестна')['id'] == 'w'


# ---- Z3473: класс «мех» и правило велюра «образец из библиотеки первым» ----
def test_mekh_klass_i_porog():
    assert B.klass('мех') == 'мех' and 'мех' in B.KLASSY_TKANI
    assert B.ZERNO_MIN['мех'] == 1.0
    assert B.faktura_vidna('мех', 1.0) == 'vidna' and B.faktura_vidna('мех', 0.99) == 'ne_vidna'


def test_mekh_podtverzhden_po_svoim_tegam_a_fleece_net():
    assert B.klass_podtverzhden('мех', ['faux', 'fur'])[0] == 'да'      # fur — слово самого класса, не отрицание
    assert B.klass_podtverzhden('мех', ['teddy'])[0] == 'да'
    assert B.klass_podtverzhden('мех', ['fleece', 'fur'])[0] == 'нет'    # флис — другой материал
    assert B.klass_podtverzhden('мех', ['red'])[0] == 'нет'
    assert B.klass_podtverzhden('велюр', ['fur'])[0] == 'нет'            # у велюра fur по-прежнему против


def test_mekh_vybiraetsya_tolko_goden_i_ne_podmenyaetsya_drugim_klassom():
    L = lib(obr('m1', kl='мех', st='KANDIDAT'), obr('v1', kl='велюр'))
    with pytest.raises(B.NetObraztsa):
        B.vybrat(L, 'tkan', 'мех')          # кандидат без кадра на 3D не отдаётся, велюром не заменяется
    assert B.vybrat(lib(obr('m2', kl='мех')), 'tkan', 'мех')['id'] == 'm2'


def _gen(o):
    return dict(o, biblioteka='sgenerirovano-z3473')


def test_velyur_obrazets_iz_biblioteki_pervym_dazhe_esli_cvet_dalshe():
    L = lib(_gen(obr('g', lab=(50, 0, 0))), obr('p', lab=(90, 0, 0)))
    assert B.vybrat(L, 'tkan', 'велюр', cvet_lab=(50, 0, 0))['id'] == 'p'
    assert B.vybrat(L, 'tkan', 'велюр')['id'] == 'p'


def test_velyur_postroennyj_kogda_gotovogo_net():
    L = lib(_gen(obr('g', lab=(50, 0, 0))), _gen(obr('h', lab=(80, 0, 0))))
    assert B.vybrat(L, 'tkan', 'велюр', cvet_lab=(79, 0, 0))['id'] == 'h'


def test_pravilo_velyura_ne_kasaetsya_drugih_klassov():
    L = lib(_gen(obr('g', kl='букле', lab=(50, 0, 0))), obr('p', kl='букле', lab=(90, 0, 0)))
    assert B.vybrat(L, 'tkan', 'букле', cvet_lab=(50, 0, 0))['id'] == 'g'     # у букле — по цвету, как в Z3403


def test_vybrat_kategoriya():
    with pytest.raises(ValueError):
        B.vybrat(lib(), 'metall', 'x')


def test_net_nomerov_tovarov_v_kode():
    import re
    s = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'biblioteka_materialov_v2.py'), encoding='utf-8').read()
    assert not re.search(r'\bn\d{1,3}\b', s) and not re.search(r'\bZ\d{3,4}\b(?!-)', s.replace('Z3403', '').replace('Z3473', '').replace('Z-A04', ''))
