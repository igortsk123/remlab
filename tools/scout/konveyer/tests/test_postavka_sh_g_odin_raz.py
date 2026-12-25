"""Круг 1 Astra, п. 5 (директор 25.12): размеры карточки после постановки с перестановкой Ш↔Г не растягивают модель второй раз.
Постановка может повернуть тело на 90° (карточка называет ширину и глубину наоборот сырой сетке): `postavit` впечатывает поворот и размер ОДИН раз; дальше — цвет и упаковка берут уже
поставленный файл и не масштабируют. Если поворот на 90° не применён, растяжка огромная — и приговор размеров (п. 4) ловит это браком до краски. Без сети, Salad и денег."""
import math

import numpy as np
import pytest
import trimesh

from tools.scout.konveyer import forma_razmery as FRZ
from tools.scout.konveyer import postanovka as PO
from tools.scout.konveyer import shag_forma_post as FP

KARTA = [100, 50, 40]                       # Ш × В × Г, см: ширина вдвое больше глубины без малого


def _sera(put, gabarit_m):
    trimesh.creation.box(extents=gabarit_m).export(put)
    return str(put)


def _gab_sm(put):
    b = trimesh.load(put, force='scene').bounds
    return [round(float(x) * 100, 1) for x in b[1] - b[0]]


@pytest.fixture
def perestavlennaya(tmp_path):
    """Сырая сетка вытянута вдоль глубины (0,40 × 0,50 × 1,00 м): ширина и глубина карточки лежат наоборот; постановка кладёт её поворотом на 90°."""
    return _sera(tmp_path / 'syroy.glb', (0.40, 0.50, 1.00)), tmp_path


def test_povorot_90_i_razmer_odin_raz_bez_rastyazhki(perestavlennaya):
    syr, tmp = perestavlennaya
    dst = str(tmp / 'forma.glb')
    chisla = FP.postavit(syr, dst, {'M': PO._yaw(math.radians(90.0))}, KARTA)
    assert chisla['gabarit_sm'] == pytest.approx(KARTA, abs=0.2)
    assert chisla['rastyazhka_osi_pct'] == pytest.approx([0.0, 0.0, 0.0], abs=0.2), chisla       # перестановка — поворот, не растяжка
    assert FP.prigovor_razmerov(chisla['rastyazhka_osi_pct'], None) == ('', '')


def test_vtoroj_prohod_po_postavlennomu_ne_tyanet_vtoroj_raz(perestavlennaya):
    """Любой следующий шаг, поставивший ещё раз по той же карточке (цвет, упаковка, перезапуск), оставляет габарит и не даёт растяжки."""
    syr, tmp = perestavlennaya
    forma = str(tmp / 'forma.glb')
    FP.postavit(syr, forma, {'M': PO._yaw(math.radians(90.0))}, KARTA)
    vtoroj = str(tmp / 'vtoroj.glb')
    chisla = FP.postavit(forma, vtoroj, {}, KARTA)                      # постановки нет: сетка как есть, размер карточки
    assert chisla['rastyazhka_osi_pct'] == pytest.approx([0.0, 0.0, 0.0], abs=0.2), chisla
    assert _gab_sm(vtoroj) == pytest.approx(_gab_sm(forma), abs=0.2)
    tretij = str(tmp / 'tretij.glb')
    assert FP.postavit(vtoroj, tretij, {}, KARTA)['rastyazhka_osi_pct'] == pytest.approx([0.0, 0.0, 0.0], abs=0.2)


def test_bez_povorota_rastyazhka_bolshaya_i_ona_brak(perestavlennaya):
    """Без поворота постановки карточку не уложить без вытягивания: растяжка по ширине и глубине в разные стороны — код браку до краски (п. 4)."""
    syr, tmp = perestavlennaya
    chisla = FP.postavit(syr, str(tmp / 'plohaya.glb'), {}, KARTA)
    assert max(abs(x) for x in chisla['rastyazhka_osi_pct']) > 20, chisla
    p, tekst = FP.prigovor_razmerov(chisla['rastyazhka_osi_pct'], None)
    assert p == 'brak' and tekst.startswith(FRZ.BRAK), tekst


def test_kartochka_perestavlena_ravnye_osi_ne_lozhnoe_prigovorenie(perestavlennaya):
    """Карточка 40 × 50 × 100 (ширина и глубина поменяны) к той же сырой сетке без поворота ложится прямо: растяжки нет, брака нет."""
    syr, tmp = perestavlennaya
    chisla = FP.postavit(syr, str(tmp / 'pryamaya.glb'), {}, [40, 50, 100])
    assert chisla['rastyazhka_osi_pct'] == pytest.approx([0.0, 0.0, 0.0], abs=0.2)
    assert FP.prigovor_razmerov(chisla['rastyazhka_osi_pct'], None) == ('', '')


def test_masshtaby_ne_zavisyat_ot_poryadka_vyzovov():
    """Масштабы по карточке — чистая функция от габарита и карточки: повторный вызов по уже подогнанному габариту даёт единицы."""
    s = FP.masshtaby(np.array([0.4, 0.5, 1.0]), [100, 50, 40])
    gab2 = np.array([0.4, 0.5, 1.0]) * s
    assert FP.masshtaby(gab2, [100, 50, 40]) == pytest.approx([1.0, 1.0, 1.0])
