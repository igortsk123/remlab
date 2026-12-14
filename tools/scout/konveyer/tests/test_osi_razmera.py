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
    # 112923:14356914619450256505 (тахта): карточка 230×70×118; модель по осям лежит торцом вперёд — сходится, повёрнутая на 90° (чётность 1)
    nov, info = RI.osi_po_modeli([[110, 85, 196]], [230, 70, 118], 'кровать', 'Кровать')
    assert nov == [230, 70, 118] and info['chetnosti'] == {0: [1]}
    nov, info = RI.osi_po_modeli([[110, 85, 196], [196, 85, 110]], [230, 70, 118], 'кровать', 'Кровать')
    assert info['chetnosti'] == {0: [1], 1: [0]}
    nov, info = RI.osi_po_modeli([[110, 85, 196]], [200, 60, 200], 'кровать', 'Кровать')
    assert nov is None and info['otklonenie'] > RI.OSI_PREDEL                        # ни одной стороной не сходится — на глаз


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


def _krovat(tmp_path, vid_s_torca: bool):
    """Ровная кровать 110 (x) × 196 (z): при k = 0 торец вперёд. Фото — вид с торца сетки или с длинной стороны."""
    import numpy as np
    import trimesh
    from PIL import Image, ImageDraw

    def b(sx, sy, sz, x, y, z):
        return trimesh.creation.box((sx, sy, sz), trimesh.transformations.translation_matrix((x, y, z)))
    nozhki = [b(0.08, 0.15, 0.08, x, 0.075, z) for x in (-0.5, 0.5) for z in (-0.93, 0.93)]
    m = trimesh.util.concatenate(nozhki + [b(1.1, 0.25, 1.96, 0, 0.275, 0)])          # без изголовья: оно само ставит кровать по карточке и скрыло бы ошибку
    glb, rgba = str(tmp_path / 's.glb'), str(tmp_path / 'rgba.png')
    m.export(glb)
    V = m.vertices @ trimesh.transformations.rotation_matrix(np.radians(0 if vid_s_torca else 90), (0, 1, 0))[:3, :3].T
    k = 700 / max(np.ptp(V[:, 0]), np.ptp(V[:, 1]))
    foto = Image.new('RGBA', (900, 900), (0, 0, 0, 0))
    for t in m.faces:
        ImageDraw.Draw(foto).polygon([(450 + V[i, 0] * k, 800 - V[i, 1] * k) for i in t], fill=(150, 110, 80, 255))
    foto.save(rgba)
    return glb, rgba


def _postavit(tmp_path, karta, vid_s_torca):
    from tools.scout.konveyer import postanovka as PO
    glb, rgba = _krovat(tmp_path, vid_s_torca)
    return PO.postanovka(glb, rgba, {'role': 'кровать', 'name': 'кровать', 'card_cm': karta}, R={**PO.DEFAULTS, 'vlm_pered': False})


@pytest.mark.parametrize('vid_s_torca', [False, True])     # True — силуэт тянет на торец против карточки
def test_postanovka_krovati_beret_chetnost_kartochki(tmp_path, vid_s_torca):
    out = _postavit(tmp_path, [230, 70, 118], vid_s_torca)
    assert not any(x.startswith('размер') for x in out['ne_provereno']), out['ne_provereno']
    V = out['telo'][0]
    sh, g = float(V[:, 0].max() - V[:, 0].min()), float(V[:, 2].max() - V[:, 2].min())
    assert sh > 1.5 * g, (sh, g, out['shagi'].get('pered'), out['zametki'])


def test_postanovka_krovati_ne_shoditsya_ni_odnoj_storonoj(tmp_path):
    out = _postavit(tmp_path, [200, 60, 200], False)
    assert out['status'] == 'ne_provereno' and any(x.startswith('размер: размер не сходится') for x in out['ne_provereno']) and 'telo' not in out
