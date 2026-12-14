"""shagi-k4-bez-chastej.json (директор common 13.12 13:59): к4 на страницу ДО частей и цвета, сырая кривая модель не идёт. Без сети, Salad и денег."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_shagi_k4_bez_chastej')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402

PAPKA = os.path.join(ROOT, 'tools', 'scout', 'konveyer')


def _cfg(imya):
    with open(os.path.join(PAPKA, imya), encoding='utf-8') as f:
        return json.load(f)


def test_te_zhe_shagi_chto_v_k4_bez_shvy_chasti_cveta():
    a, b = _cfg('shagi-k4.json'), _cfg('shagi-k4-bez-chastej.json')
    assert b['poryadok'] == [x for x in a['poryadok'] if x not in ('shvy', 'chasti', 'cvet')]
    for imya in b['poryadok']:
        assert a['shagi'][imya] == b['shagi'][imya], imya                                 # описание шага то же: правка в k4 переносится сюда
    assert set(b['shagi']) == set(b['poryadok'])
    assert set(b['obyazatelnye']) <= set(b['poryadok'])
    assert b['dop'] == {k: v for k, v in a['dop'].items() if k != 'chasti_gruppa'}
    assert b['posle_otkaza'] == a['posle_otkaza'] and b['ostanovka_posle_otkaza'] == a['ostanovka_posle_otkaza']


def test_cepochka_ne_dohodit_do_syroj():
    z = _cfg('shagi-k4-bez-chastej.json')['zamena_vhoda']
    assert 'glb_syroy' not in z.values() and 'glb_syroy' not in z
    imya, cep = 'glb_cvet', []
    while imya in z:
        imya = z[imya]
        cep.append(imya)
    assert cep == ['glb_forma', 'glb_postavlen']                                         # упаковка: цвет → форма принята → поставленная


def _vhod_upak(fayly, bez_postavlen=False):
    cfg = _cfg('shagi-k4-bez-chastej.json')
    t = K.Tovar('112923:1', '/tmp', dict(fayly))
    R._podstavit_vhody(t, cfg['shagi']['upak'], cfg)
    return t.fayly.get('glb_cvet')


def test_upak_beret_formu_potom_postavlennuyu_a_syroj_ne_beret():
    assert _vhod_upak({'glb_syroy': 's', 'glb_forma': 'f', 'glb_postavlen': 'p'}) == 'f'
    assert _vhod_upak({'glb_syroy': 's', 'glb_postavlen': 'p'}) == 'p'
    assert _vhod_upak({'glb_syroy': 's'}) is None                                        # нет ровного файла — упаковке нечего брать (не проверено), кривая не идёт на страницу
    assert _vhod_upak({'glb_syroy': 's', 'glb_shvy': 'sh', 'glb_cvet': 'c'}) == 'c'      # потом, когда цвет посчитан, — он


def test_klyuch_konvejera_bez_chastej_ravno_k4_dengi_k4():
    assert R.KLYUCH_KONVEJERA['shagi-k4-bez-chastej'] == R.KLYUCH_KONVEJERA['shagi-k4'] == 'k4'    # деньги/ворота/счёт — по ключу k4, не по «минимуму всех»
    assert R.pravila_partii('shagi-k4-bez-chastej') == R.pravila_partii('shagi-k4')
