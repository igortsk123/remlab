"""Z167-n9 (владелец TG 6897, директор): форма не должна «нереально сплющиваться» от карточки.
П1 — порядок пары по полу (Ш/Г) у обычных товаров берём по модели, если другой порядок лучше на `OSI_VYIGRYSH` (шкаф-купе 177×60: в каталоге лежал как 60×177 и растягивался
в глубину на +205 %). П2 — `postavit` не маскирует форму: растяжка любой оси больше допуска ИЛИ постановка остановилась по размеру → единый масштаб по высоте карточки и полоса «не проверено»
(кровать «Велди»: форма не кровать, карточка вытягивала её на +39/+24/−42 %). Числа — с настоящих товаров 1510789 и 030238 (r13). Без сети, Salad и денег."""
import numpy as np
import pytest
import trimesh

from tools.scout.konveyer import razmery_istochniki as RI
from tools.scout.konveyer import shag_forma_post as FP

SHKAF_MODEL = [174.2, 196.8, 53.5]           # сырая сетка 1510789, см (Ш×В×Г)
SHKAF_KARTA = [60.0, 220.0, 177.0]           # как пришла из каталога: ширина и глубина наоборот
VELDI_MODEL = [164.0, 75.2, 197.1]
VELDI_KARTA = [213.0, 87.0, 107.0]


def _box(put, gabarit_m):
    trimesh.creation.box(extents=gabarit_m).export(put)
    return str(put)


def _gab_sm(put):
    b = trimesh.load(put, force='scene').bounds
    return [round(float(x) * 100, 1) for x in b[1] - b[0]]


# ── П1: порядок пары по полу ──────────────────────────────────────────────────────────────────────────
def test_p1_shkaf_para_pomenyana_po_modeli():
    nov, info = RI.osi_po_modeli([SHKAF_MODEL], SHKAF_KARTA, 'шкаф', 'Шкаф-купе 177х60')
    assert nov == [177.0, 220.0, 60.0], nov
    assert info['para_pomenyana']['bylo'] == [60.0, 177.0] and info['otklonenie'] < 0.15, info


def test_p1_poryadok_ne_zavisit_ot_togo_kak_pridumala_kartochka():
    """Карточка в верном порядке — не трогаем; в неверном — приводим к одному и тому же ответу."""
    verno = RI.osi_po_modeli([SHKAF_MODEL], [177.0, 220.0, 60.0], 'шкаф', 'Шкаф-купе')[0]
    naoborot = RI.osi_po_modeli([SHKAF_MODEL], SHKAF_KARTA, 'шкаф', 'Шкаф-купе')[0]
    assert verno == naoborot == [177.0, 220.0, 60.0]


def test_p1_kontr_pochti_kvadratnaya_model_porjadok_kartochki():
    """Контр-тест: пол модели почти квадратный — выигрыш от обмена мал (< порога), шум формы порядок не переворачивает."""
    nov, info = RI.osi_po_modeli([[78.0, 200.0, 80.0]], [60.0, 200.0, 100.0], 'шкаф', 'Шкаф')
    assert nov == [60.0, 200.0, 100.0] and 'para_pomenyana' not in info, (nov, info)


def test_p1_dva_kandidata_povorota_poryadok_ne_menyaem():
    """Постановка не знает, какой стороной модель стоит (кандидаты через 90°): оба порядка сходятся одинаково — верим карточке."""
    nov, info = RI.osi_po_modeli([SHKAF_MODEL, [SHKAF_MODEL[2], SHKAF_MODEL[1], SHKAF_MODEL[0]]], SHKAF_KARTA, 'шкаф', 'Шкаф-купе')
    assert nov == SHKAF_KARTA and 'para_pomenyana' not in info, (nov, info)


def test_p1_porog_idet_iz_konstanty(monkeypatch):
    """Порог — одна константа `OSI_VYIGRYSH`, не число в коде товара: подняли выше выигрыша — порядок карточки."""
    monkeypatch.setattr(RI, 'OSI_VYIGRYSH', 50.0)
    assert RI.osi_po_modeli([SHKAF_MODEL], SHKAF_KARTA, 'шкаф', 'Шкаф-купе')[0] == SHKAF_KARTA


def test_p1_krovat_i_dlinnoe_sidenie_ne_zadety():
    assert RI.osi_po_modeli([[110, 85, 196]], [118, 70, 230], 'кровать', 'Кровать')[0] == [118, 70, 230]
    assert RI.osi_po_modeli([[141, 42, 52]], [52, 42, 141], 'пуф', 'Банкетка Verda')[0] == [141, 42, 52]


# ── П2: postavit не маскирует ───────────────────────────────────────────────────────────────────────
def test_p2_bolshaya_rastyazhka_ne_delaetsya(tmp_path):
    """Сырая 40×50×100, карточка 100×50×40: поосевая растяжка +150 / −60 % — не делаем: единый масштаб по высоте (50 → 50, k = 1), причина в числах."""
    syr = _box(tmp_path / 'syr.glb', (0.40, 0.50, 1.00))
    chisla = FP.postavit(syr, str(tmp_path / 'f.glb'), {}, [100, 50, 40], {})
    assert chisla['rastyazhka_osi_pct'] == pytest.approx([0.0, 0.0, 0.0], abs=0.2), chisla
    assert _gab_sm(str(tmp_path / 'f.glb')) == [40.0, 50.0, 100.0]
    ot = chisla['rastyazhka_otkazana']
    assert max(abs(x) for x in ot['zhelaemaya_pct']) > 20 and 'допуска' in ot['prichina'] and 'высоте' in ot['masshtab'], ot


def test_p2_edinyj_masshtab_po_vysote_karty(tmp_path):
    """Форма вдвое ниже карточки: масштаб единый по высоте (k = 2), ширина и глубина вырастают в той же мере, а не по своим числам карточки."""
    syr = _box(tmp_path / 'syr.glb', (0.40, 0.50, 1.00))
    chisla = FP.postavit(syr, str(tmp_path / 'f.glb'), {}, [100, 100, 40], {})
    assert _gab_sm(str(tmp_path / 'f.glb')) == [80.0, 100.0, 200.0] and 'rastyazhka_otkazana' in chisla


def test_p2_postanovka_ostanovilas_po_razmeru(tmp_path):
    """Растяжка небольшая, но постановка стоп по размеру (карточка к модели не ложится) — тоже единый масштаб, причина названа."""
    syr = _box(tmp_path / 'syr.glb', (0.40, 0.50, 1.00))
    h = {'status': 'ne_provereno', 'ne_provereno': ['размер: размер не сходится: карточка 44×50×100 см не ложится на модель (расхождение пропорций 76 %)']}
    chisla = FP.postavit(syr, str(tmp_path / 'f.glb'), h, [44, 50, 100], {})
    assert 'остановилась по размеру' in chisla['rastyazhka_otkazana']['prichina']
    assert _gab_sm(str(tmp_path / 'f.glb')) == [40.0, 50.0, 100.0]


def test_p2_kontr_malaya_rastyazhka_kak_ranshe(tmp_path):
    """Контр-тест: растяжка в допуске, постановка не стопорилась — карточка ложится по осям, как и прежде; пометки нет."""
    syr = _box(tmp_path / 'syr.glb', (0.40, 0.50, 1.00))
    chisla = FP.postavit(syr, str(tmp_path / 'f.glb'), {}, [44, 50, 100], {})
    assert _gab_sm(str(tmp_path / 'f.glb')) == [44.0, 50.0, 100.0] and 'rastyazhka_otkazana' not in chisla


def test_p2_dopusk_iz_pravil(tmp_path):
    """Допуск — `post_rastyazhka_brak` из правил, а не число в коде: подняли до 2,0 (растяжка там +150 %) — прежняя поосевая растяжка; R не задан — как раньше (старые тесты постановки)."""
    syr = _box(tmp_path / 'syr.glb', (0.40, 0.50, 1.00))
    FP.postavit(syr, str(tmp_path / 'f1.glb'), {}, [100, 50, 40], {'post_rastyazhka_brak': 2.0})
    assert _gab_sm(str(tmp_path / 'f1.glb')) == [100.0, 50.0, 40.0]
    FP.postavit(syr, str(tmp_path / 'f2.glb'), {}, [100, 50, 40])
    assert _gab_sm(str(tmp_path / 'f2.glb')) == [100.0, 50.0, 40.0]


def test_p2_veldi_krovat_ne_maskiruem(tmp_path):
    """030238: форма 164×75×197, карточка 213×87×107 (растяжка +39/+24/−42 %) — единый масштаб по высоте: 87/75,2 = 1,157; пропорции формы сохранены."""
    syr = _box(tmp_path / 'syr.glb', tuple(x / 100 for x in VELDI_MODEL))
    chisla = FP.postavit(syr, str(tmp_path / 'f.glb'), {}, VELDI_KARTA, {})
    k = VELDI_KARTA[1] / VELDI_MODEL[1]
    assert _gab_sm(str(tmp_path / 'f.glb')) == pytest.approx([round(x * k, 1) for x in VELDI_MODEL], abs=0.2)
    assert chisla['rastyazhka_otkazana']['zhelaemaya_pct'] == pytest.approx([39.0, 23.8, -41.9], abs=1.5)


def test_p2_polosa_ne_provereno_s_prichinoj():
    ot = {'prichina': 'растяжка оси +39 % больше допуска 20 %', 'zhelaemaya_pct': [39.0, 24.0, -42.0], 'masshtab': 'единый по высоте карточки'}
    p, why = FP.otkaz_v_polosu('godna', '', ot)
    assert p == 'ne_provereno' and 'не проверено' in why and '+39' in why and 'высоте' in why, (p, why)
    p, why = FP.otkaz_v_polosu('glazom', 'решает глаз: пропорции', ot)
    assert p == 'ne_provereno' and why.startswith('решает глаз: пропорции · не проверено'), why
    assert FP.otkaz_v_polosu('brak', 'замечание: перекос', ot) == ('brak', 'замечание: перекос')           # твёрдый код браком остаётся
    assert FP.otkaz_v_polosu('godna', '', None) == ('godna', '')


def test_p1_p2_vmeste_shkaf_bez_otkaza(tmp_path):
    """Сквозь оба: карточка шкафа после П1 в верном порядке — растяжка около 10 %, ниже допуска, отказа нет."""
    nov, _ = RI.osi_po_modeli([SHKAF_MODEL], SHKAF_KARTA, 'шкаф', 'Шкаф-купе')
    syr = _box(tmp_path / 'syr.glb', tuple(x / 100 for x in SHKAF_MODEL))
    chisla = FP.postavit(syr, str(tmp_path / 'f.glb'), {}, nov, {})
    assert 'rastyazhka_otkazana' not in chisla and max(abs(x) for x in chisla['rastyazhka_osi_pct']) < 15, chisla
    assert np.allclose(_gab_sm(str(tmp_path / 'f.glb')), nov, atol=0.2)
