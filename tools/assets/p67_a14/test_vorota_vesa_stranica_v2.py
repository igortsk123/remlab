"""Z3401 (c4): тесты ворот веса по базе. Номера товаров — только здесь (слово владельца TG 1757–1760).
Запуск (cpu1): python -m pytest p67/test_vorota_vesa_stranica_v2.py -q   (или python3 p67/test_vorota_vesa_stranica_v2.py)"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vorota_vesa as V  # noqa: E402
import vorota_vesa_stranica_v2 as W  # noqa: E402


def test_n45_nakopitelnyj_rost_lovitsya():
    # Астра §1.1: база 946 340; первая замена 990 436 (+4,66 %) проходила; вторая 1 010 628 (+6,79 %) прошла бы «к предыдущей» (+2 %), но к базе — нарушение
    assert W.proverit_baza(990436, 946340)[0] == 'ОК'
    st, why = W.proverit_baza(1010628, 946340)
    assert st == 'НАРУШЕНИЕ' and '6,79' in why


def test_granica_plus5_vklyuchena():
    assert W.proverit_baza(105, 100)[0] == 'ОК'
    assert W.proverit_baza(106, 100)[0] == 'НАРУШЕНИЕ'
    assert W.proverit_baza(1000000 * 105 // 100, 1000000)[0] == 'ОК'


def test_pyat_mb():
    assert W.proverit_baza(V.MAKS_BAYT, V.MAKS_BAYT)[0] == 'ОК'
    assert W.proverit_baza(V.MAKS_BAYT + 1, V.MAKS_BAYT)[0] == 'НАРУШЕНИЕ'


def test_net_bazy_ne_ok():
    assert W.proverit_baza(1000, None)[0] == 'НЕТ_БАЗЫ'
    assert W.proverit_baza(1000, 0)[0] == 'НЕТ_БАЗЫ'
    assert W.proverit_baza(None, 1000)[0] == 'НЕТ_БАЗЫ'


def test_porogi_tolko_iz_vorota_vesa():
    # своих чисел в v2 нет: те же формулы, что vorota_vesa.proverit (разница размеров файлов)
    with tempfile.TemporaryDirectory() as d:
        for n_, b_ in ((1050, 1000), (1051, 1000), (950, 1000)):
            a, b = os.path.join(d, 'a%d' % n_), os.path.join(d, 'b')
            open(a, 'wb').write(b'x' * n_)
            open(b, 'wb').write(b'y' * b_)
            assert V.proverit(a, b)[0] == (W.proverit_baza(n_, b_)[0] == 'ОК')


def test_vse_kartochki_a_ne_tolko_pary():
    html = ('<section class="pair" id="p5" data-x="1">data-src="m/o-n05.glb?v=1"</section>'
            '<section class="pair" id="p6">data-src="m/n06.glb?v=2" data-nw="m/n06.glb?v=2" data-prev="m/prev-n06.glb?v=3"</section>')
    assert W.kartochki(html) == {5: 'm/o-n05.glb', 6: 'm/n06.glb'}
    html2 = html + '<section class="pair" id="b19" data-x="2">data-src="m/o-n19.glb?v=1"</section>'
    assert W.kartochki(html2)[19] == 'm/o-n19.glb'      # карточка вида b<N> тоже считается


def test_prognat_papka_i_net_kartochki():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(d + '/m')
        open(d + '/m/n45.glb', 'wb').write(b'x' * 1010628)
        open(d + '/m/n46.glb', 'wb').write(b'x' * 1000)
        html = ('<section class="pair" id="p45">data-src="m/n45.glb?v=1"</section>'
                '<section class="pair" id="p46">data-src="m/n46.glb?v=1"</section>')
        man = {45: {'baza_bajt': 946340}, 46: {'baza_bajt': 1000}, 47: {'baza_bajt': 500}}
        r = {x[0]: x for x in W.prognat(man, html, d + '/')}
        assert r[45][4] == 'НАРУШЕНИЕ' and r[46][4] == 'ОК' and r[47][4] == 'НЕТ_КАРТОЧКИ'


if __name__ == '__main__':
    for k, v in sorted(globals().items()):
        if k.startswith('test_'):
            v()
            print('ok', k)
