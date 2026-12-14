"""Замечания Astra 5 и 6 (14.12): «готово» только после состоявшихся мерок; части — по надобности; бесцветный, квад-дыра."""
import os
import sys

import numpy as np
import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
KONVEYER = os.path.dirname(HERE)
SCOUT = os.path.dirname(KONVEYER)
ROOT = os.path.dirname(os.path.dirname(SCOUT))
for _p in (ROOT, os.path.join(SCOUT, 'salad', 'trellis')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools.scout.konveyer import kontrakt as K          # noqa: E402
from tools.scout.konveyer import shag_cvet as SC        # noqa: E402

OB = ['gen', 'cvet']


def _z(imya, status='proshla', prichina='', **chisla):
    return {'imya': imya, 'status': status, 'prichina': prichina, 'chisla': chisla}


def _itog(*zapisi):
    return K.schitat_itog({z['imya']: z for z in zapisi}, OB, 'a', 'a')


def _part(st='ok'):
    return {'статус': st, 'имя': 'seat', 'ΔL': 0.0, 'ΔE': 1.0}


# ── мерка цвета не состоялась → не «готово», файл цел ──
@pytest.mark.parametrize('pcc', [{'итог': 'не измерено', 'ошибка': 'рендер упал'}, None])
def test_otkaz_proverki_cveta_ne_daet_gotovo(pcc):
    st, _why, nums = SC.itog_shaga({0: _part()}, {0: 1.0}, pcc)
    assert st == SC.PROSHLA and nums['ne_izmereno']
    it = _itog(_z('gen'), _z('cvet', **nums))
    assert it['status'] == 'ne_provereno' and 'не проверено' in it['prichina']


def test_bez_kadra_tura_ne_daet_gotovo():
    _st, _why, nums = SC.itog_shaga_tura(None, 'нет chromium', {0: 1.0}, {'итог': 'проходит'}, bez_sveta={0: _part()})
    assert _itog(_z('gen'), _z('cvet', **nums))['status'] == 'ne_provereno'


def test_kontrol_plyus_izmerennyj_cvet_gotov():
    _st, _why, nums = SC.itog_shaga_tura({0: _part()}, '', {0: 1.0}, {'итог': 'проходит'})
    assert 'ne_izmereno' not in nums and _itog(_z('gen'), _z('cvet', **nums))['status'] == 'gotovo'


# ── части и дозаливка: по надобности ──
def test_odnocvetnomu_chasti_ne_nuzhny():
    it = _itog(_z('gen'), _z('chasti', 'ne_provereno', 'частей 1, допустимо 2…12', chastej=1), _z('cvet', zamenyaet=['chasti']))
    assert it['status'] == 'gotovo'


@pytest.mark.parametrize('prichina', ['образ PartLLM не задан', 'PartLLM не отдал метки (rc=2)', 'ждёт ресурса: машину не дали', 'потолок денег'])
def test_oborvannye_chasti_zamenoj_ne_snimayutsya(prichina):
    """Директор 14.12: PartLLM не спросили или он не ответил — товар не «готово», причина в итоге."""
    it = _itog(_z('gen'), _z('chasti', 'ne_provereno', prichina, dollary=0.0), _z('cvet', zamenyaet=['chasti']))
    assert it['status'] == 'ne_provereno' and 'chasti' in it['prichina'] and prichina in it['prichina']


@pytest.mark.parametrize('cvet', [_z('cvet'), _z('cvet', 'ne_provereno', 'не один цвет'), _z('cvet', ne_izmereno=['несколько цветов'])])
def test_mnogocvetnyj_bez_chastej_ne_gotov(cvet):
    assert _itog(_z('gen'), _z('chasti', 'ne_provereno', 'образ не задан'), cvet)['status'] == 'ne_provereno'


def test_brak_zamenoj_ne_snimaetsya():
    assert _itog(_z('gen'), _z('chasti', 'ne_proshla', 'брак'), _z('cvet', zamenyaet=['chasti']))['status'] == 'ne_gotovo'


def test_pasport_soglasen_s_itogom():
    zz = [_z('chasti', 'ne_provereno', chastej=1), _z('cvet', zamenyaet=['chasti'])]
    zam = K.zamenennye(zz)
    assert all(K.zachten(z['imya'], z, zam) for z in zz) and not K.zachten('cvet', _z('cvet', ne_izmereno=['x']))


def test_k5_odnocvetnomu_tot_zhe_obhod_chto_k3_k4():
    import json
    for f in ('shagi-k3.json', 'shagi-k4.json', 'shagi-k5.json'):
        with open(os.path.join(KONVEYER, f), encoding='utf-8') as fh:
            assert json.load(fh)['dop']['cvet_odin_cvet_bez_chastej'] is True, f


# ── бесцветный товар: непрокрас проверяется по светлоте ──
def _bescvetnyj(tmp_path, monkeypatch, dolya_svetlyh):
    from tools.scout.konveyer import dozalivka_k3 as D
    import tex_coverage as TC
    import tex_fill as TF
    T = 64
    tex = np.full((T, T, 3), 90, np.uint8)
    tex[: int(T * dolya_svetlyh)] = 235
    foto = np.zeros((40, 40, 4), np.uint8)
    foto[4:36, 4:36] = (90, 90, 90, 255)
    rgba = str(tmp_path / 'r.png')
    Image.fromarray(foto).save(rgba)

    class _Tex:
        def __init__(self, *a, **k):
            self.ti = np.arange(T * T)

    monkeypatch.setattr(TC, 'load_geoms', lambda p: [{'V': np.zeros((3, 3)), 'tex': tex}])
    monkeypatch.setattr(TF, 'frame_of', lambda g: (np.zeros(3), 1.0))
    monkeypatch.setattr(TF, '_grid', lambda g: T)
    monkeypatch.setattr(TF, 'Tex', _Tex)
    return D, D.proverit('net.glb', rgba)


def test_bescvetnyj_bez_svetlyh_pyaten_chist(tmp_path, monkeypatch):
    D, r = _bescvetnyj(tmp_path, monkeypatch, 0.0)
    assert r['itog'] == D.ITOG_CHISTO


def test_bescvetnyj_s_belymi_pyatnami_ne_proveren(tmp_path, monkeypatch):
    D, r = _bescvetnyj(tmp_path, monkeypatch, 0.2)
    assert r['itog'] == D.ITOG_NE and 'светлых мест' in r['prichina']


# ── дыра из четырёх вершин ──
KUB = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]
BOKA = [(0, 1, 2, 3), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]                # ящик без верха


def _dyry(V, kvady, role=None):
    import forma_check as FC
    F = np.array([t for a, b, c, d in kvady for t in ((a, b, c), (a, c, d))])
    return FC.holes(np.array(V, float), F, {'hole_min_size': 0.06, 'hole_min_edges': 12, 'bez_dyr_roli': ['зеркало']}, role)['крупные']


def test_krupnaya_chetyryohugolnaya_dyra_vidna():
    assert _dyry(KUB, BOKA)


def test_uzkaya_shchel_ne_dyra():
    V = KUB + [[0, .5, .5], [1, .5, .5], [1, .51, .5], [0, .51, .5]]                          # щель внутри закрытого ящика
    assert not _dyry(V, BOKA + [(4, 5, 6, 7), (8, 9, 10, 11)])


def test_kraj_lista_i_zerkala_ne_dyra():
    assert not _dyry(KUB[:4], [(0, 1, 2, 3)])                                                 # плоский лист: край — не дыра
    assert not _dyry(KUB, BOKA, role='зеркало настенное')

def test_belyj_tovar_ne_proveren(tmp_path, monkeypatch):
    D, r = _bescvetnyj(tmp_path, monkeypatch, 1.0)                                            # краска модели целиком белая
    assert r['itog'] == D.ITOG_NE and 'белый' in r['prichina']


def test_list_po_kartochke_a_ne_po_modeli():
    """Плоская модель шкафа 80×200×60 — дыра считается (otvet-39 § 6); зеркало-карточка 2 см — лист; без размеров в карточке решает модель."""
    import forma_check as FC
    V = np.array(KUB, float) * [1, 1, 0.02]
    F = np.array([t for a, b, c, d in BOKA for t in ((a, b, c), (a, c, d))])
    R = {'hole_min_size': 0.06, 'hole_min_edges': 12}
    karta = lambda sh, g, v: {'Размеры: Длина габаритная': f'{sh}см', 'Размеры: Глубина габаритная': f'{g}см', 'Размеры: Высота габаритная': f'{v}см'}
    assert FC.holes(V, F, R, 'шкаф', karta(80, 60, 200))['крупные']
    assert FC.holes(np.array(KUB, float), F, R, 'декор', karta(80, 2, 100)).get('лист')
    assert FC.holes(V, F, R, 'шкаф', None).get('лист')
