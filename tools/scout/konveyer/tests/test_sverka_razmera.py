"""Размер glb.glb против карточки: числа настоящих товаров 14.12 (два сырых «годен» падают, три годных к5 проходят)."""
import json
import struct

import pytest

from tools.scout.konveyer import sverka_razmera as SR


def _glb(put, sm):
    """Файл как после упаковки: квантованные нормированные POSITION, размер — масштабом узла."""
    kray = 32767
    j = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}],
         'nodes': [{'mesh': 0, 'scale': [x / 200 for x in sm], 'translation': [0, sm[1] / 200, 0]}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
         'accessors': [{'componentType': 5122, 'normalized': True, 'type': 'VEC3', 'count': 2,
                        'min': [-kray if x else 0 for x in sm], 'max': [kray if x else 0 for x in sm]}]}
    js = json.dumps(j).encode()
    js += b' ' * (-len(js) % 4)
    put.write_bytes(struct.pack('<4sII', b'glTF', 2, 20 + len(js)) + struct.pack('<I4s', len(js), b'JSON') + js)


def _tovar(tmp_path, nomer, karta, fayl, forma=None):
    d = tmp_path / nomer.replace(':', '_')
    d.mkdir()
    shagi = [{'imya': 'forma', 'chisla': forma}] if forma else []
    (d / 'pasport.json').write_text(json.dumps({'nomer': nomer, 'vhod': {'razmery': dict(zip(('sh', 'v', 'g'), karta))}, 'shagi': shagi}), encoding='utf-8')
    if fayl:
        _glb(d / 'glb.glb', fayl)
    return d


SYRYE = [('112923:13076941648210127484', (60, 80, 60), (144.5, 195.9, 141.0)),       # стул: упакована сырая форма
         ('112923:14356914619450256505', (230, 70, 118), (110.0, 85.3, 195.6))]     # кровать: подгонки по размеру не было
GODNYE_K5 = [('112923:5797944114757567751', (132, 75, 88), (132.0, 75.0, 88.0)),     # кресло
             ('112923:660525822996864005', (185, 57, 40), (185.0, 57.0, 40.0)),      # ТВ-тумба
             ('112923:4828155848568072342', (50, 70, 2.5), (50.0, 70.0, 2.7))]       # картина


@pytest.mark.parametrize('nomer,karta,fayl', SYRYE)
def test_syraya_model_ne_prohodit(tmp_path, nomer, karta, fayl):
    r = SR.sverit(str(_tovar(tmp_path, nomer, karta, fayl)))
    assert r['status'] == 'ne_tot' and r['model_sm'] == pytest.approx(list(fayl), abs=0.1)


@pytest.mark.parametrize('nomer,karta,fayl', GODNYE_K5)
def test_godnye_k5_prohodyat(tmp_path, nomer, karta, fayl):
    assert SR.sverit(str(_tovar(tmp_path, nomer, karta, fayl)))['status'] == 'sovpal'


def test_perestanovka_osej_otdelno(tmp_path):
    r = SR.sverit(str(_tovar(tmp_path, '93965:2952771967529803137', (101, 51, 3), (51, 101, 3))))      # зеркало: в карточке ширина и высота наоборот
    assert r['status'] == 'osi' and 'Ш карточки — по оси В файла' in r['prichina']


def test_iz_podhodyashchih_poryadkov_blizhajshij():
    prichina = SR.sravnit([122.0, 45.0, 46.0], [46.0, 45.0, 122.0])[1]                              # банкетка: ширина↔глубина, высота на месте
    assert 'Ш карточки — по оси Г файла, Г карточки — по оси Ш файла' in prichina and 'В карточки' not in prichina


def test_mery_bez_chisla_ne_sravnivayutsya():
    assert SR.sravnit([230.0, 0.0, 160.0], [230.0, None, 160.0])[0] == 'sovpal'                    # ковёр: высоты в карточке нет
    assert SR.sravnit([50.0, 70.0, 3.0], [50.0, None, None])[0] == 'ne_s_chem'


def test_dopusk():
    assert SR.sravnit([140.0, 73.9, 80.0], [140.0, 73.0, 80.0])[0] == 'sovpal'
    assert SR.sravnit([140.0, 80.0, 80.0], [140.0, 73.0, 80.0])[0] == 'ne_tot'


def test_podushka_po_karte_formy(tmp_path):
    forma = {'karta_sm': [50, 30, 9.9], 'tolshchina_podushki': {'sm': 9.9}}
    d = _tovar(tmp_path, '112923:2730236163416187309', (50, 0, 30), (50, 30, 9.9), forma=forma)
    assert SR.sverit(str(d))['status'] == 'sovpal'


def test_net_fajla_i_bityj_fajl(tmp_path):
    d = _tovar(tmp_path, '1:1', (60, 80, 60), None)
    assert SR.sverit(str(d))['status'] == 'net_fayla'
    (d / 'glb.glb').write_bytes(b'ne glb')
    assert SR.sverit(str(d))['status'] == 'ne_chitaetsya'


def test_zapusk_po_progonu(tmp_path, capsys):
    _tovar(tmp_path, *GODNYE_K5[0])
    assert SR.main([str(tmp_path)]) == 0
    _tovar(tmp_path, *SYRYE[0])
    assert SR.main([str(tmp_path)]) == 1
    assert 'ne_tot\tразмер не тот' in capsys.readouterr().out


def test_sverka_po_chislam_formy_a_osi_reshaet_glaz(tmp_path):
    # банкетка 93965:7295114486075102409: во входе паспорта Ш/Г переставлены, форма ставила по [141,42,52]
    d = _tovar(tmp_path, '93965:7295114486075102409', (52, 42, 141), (141, 42, 52), forma={'karta_sm': [141, 42, 52]})
    assert SR.sverit(str(d))['status'] == 'sovpal'
    # тот же файл без чисел формы — стороны переставлены: программа сама не засчитывает, человек может
    karta = [52.0, 42.0, 141.0]
    assert SR.ne_v_razmer(str(d / 'glb.glb'), karta) == ''
    assert SR.ne_v_razmer(str(d / 'glb.glb'), karta, osi=True).startswith('решает глаз: оси переставлены')


def test_stranica_osi_programme_ne_zachityvaet_a_cheloveku_da(tmp_path):
    from tools.scout.konveyer import stranica as S
    from tools.scout.konveyer import stranica_konvejerov as SK
    d = _tovar(tmp_path, '93965:7295114486075102409', (52, 42, 141), (141, 42, 52))
    glb = str(d / 'glb.glb')
    versiya = lambda odobrena: {'vid': 'ok', 'odobrena': odobrena, 'proverka': 'глазами (директор)' if odobrena else '', 'pochemu': '', 'src': glb, 'forma': glb, 'gotovaya': ''}  # noqa: E731
    t = {'pasport': {'vhod': {'razmery': {'sh': 52, 'v': 42, 'g': 141}}, 'shagi': []}, 'versii': {'programma': versiya(False), 'chelovek': versiya(True)}}
    SK.ne_v_razmer({'x': t})
    assert t['versii']['programma']['pochemu'].startswith('Решает глаз: оси переставлены')
    assert t['versii']['chelovek']['odobrena'] is True and t['versii']['chelovek']['proverka']
    itog = {'shagi': [{'imya': 'forma', 'status': 'proshla'}], 'itog': {'status': 'ne_provereno', 'prichina': 'решает глаз: оси переставлены (…)'}}
    assert S.razobrat(itog) == ('vrabote', 'Стороны модели стоят не как в карточке — решает глаз.')
