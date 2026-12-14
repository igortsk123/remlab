"""Порядку чисел карточки не верим: они сопоставляются с осями модели (директор 14.12, TG 2986). Числа — с настоящих товаров."""
import pytest

from tools.scout.konveyer import razmery_istochniki as RI
from tools.scout.konveyer import sverka_razmera as SR

BANKETKA = 'Пуфик Банкетка Verda Bliss (Ткань: Велюр Noel Steel (стальной)) 141x52'


def test_banketka_dlinnaya_storona_po_shirine():
    # 93965:7295114486075102409: в карточке 52×42×141, модель длинная по ширине (или боком — поворот выбирает «перёд»)
    for model in ([141, 42, 52], [52, 42, 141], [138, 45, 55]):
        nov, info = RI.osi_po_modeli([model], [52, 42, 141], 'пуф', BANKETKA)
        assert nov == [141, 42, 52] and info['vysota_iz'] == 'В'


def test_tahta_storony_pola_iz_kartochki():
    # 112923:14356914619450256505 (тахта, спинка по длинной стороне): карточка 230×70×118, у модели в плане перед — торец 110×85×196
    nov, info = RI.osi_po_modeli([[110, 85, 196]], [230, 70, 118], 'кровать', 'Кровать')
    assert nov is None and info['otklonenie'] > RI.OSI_PREDEL                        # стороны не переставляем — на глаз
    nov, info = RI.osi_po_modeli([[110, 85, 196], [196, 85, 110]], [230, 70, 118], 'кровать', 'Кровать')
    assert nov == [230, 70, 118] and info['podhodyat'] == [1]                        # берём только поворот, что сошёлся


def test_krovat_s_kartochkoj_dlina_v_glubine():
    assert RI.osi_po_modeli([[110, 85, 196]], [118, 70, 230], 'кровать', 'Кровать')[0] == [118, 70, 230]
    assert RI.osi_po_modeli([[280, 100, 220]], [280, 100, 220], 'кровать', 'Кровать с тумбами')[0] == [280, 100, 220]


def test_vysota_stoit_ne_tam():
    # 93965:2952771967529803137: зеркало 51×101, в карточке 101×51×3
    assert RI.osi_po_modeli([[51, 101, 3]], [101, 51, 3], 'зеркало', 'Зеркало')[0] == [51, 101, 3]


def test_vernyj_poryadok_ne_trogaem():
    assert RI.osi_po_modeli([[60, 82, 58]], [60, 80, 60], 'стул', 'Стул Селтис')[0] == [60, 80, 60]
    assert RI.osi_po_modeli([[80, 180, 40]], [80, 180, 40], 'стеллаж', 'Стеллаж')[0] == [80, 180, 40]


def test_ne_shoditsya_ni_v_kakom_poryadke():
    nov, info = RI.osi_po_modeli([[50, 50, 50]], [200, 40, 40], 'комод', 'Комод')
    assert nov is None and info['otklonenie'] > RI.OSI_PREDEL


def test_bez_treh_chisel_ne_primenyaetsya():
    assert RI.osi_po_modeli([[50, 50, 50]], [200, None, 40], 'ковёр')[0] == [200, None, 40]


@pytest.mark.parametrize('rol,name,da', [('пуф', BANKETKA, True), ('диван', 'Диван Мэдисон', True), ('', 'Скамья дачная', True), ('комод', 'Комод к дивану', False),
                                         ('подушка', 'Подушка диванная', False), ('столик', 'Столик диванный', False), ('пуф', 'Пуф круглый', False),
                                         ('кровать', 'Кровать с банкеткой', False)])
def test_chto_takoe_dlinnoe_sidenie(rol, name, da):
    assert RI.dlinnoe_sidenie(rol, name) is da


def test_ne_v_razmer_ne_goden(monkeypatch, tmp_path):
    glb = tmp_path / 'glb.glb'
    glb.write_bytes(b'x')
    monkeypatch.setattr(SR, 'gabarit', lambda p: [144, 196, 141])
    assert SR.ne_v_razmer(str(glb), [60, 80, 60]).startswith('размер не сходится')
    monkeypatch.setattr(SR, 'gabarit', lambda p: [52, 42, 141])                      # переставлены стороны — не отказ
    assert SR.ne_v_razmer(str(glb), [141, 42, 52]) == ''
    assert SR.ne_v_razmer(str(glb), [None, 42, None]) == ''                          # сравнивать не с чем
