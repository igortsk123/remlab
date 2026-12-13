"""Цвет без частей (владелец 13.12, TG 2598): один цвет на фото — по главному материалу (способ к2), несколько цветов — нужны части. Без Chromium и без моделей."""
import json
import os

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('scipy')
pytest.importorskip('cv2')
Image = pytest.importorskip('PIL.Image')
ImageDraw = pytest.importorskip('PIL.ImageDraw')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_cvet as SC  # noqa: E402
from tools.scout.konveyer import shag_cvet_k2 as K2  # noqa: E402

KONVEYER = os.path.dirname(os.path.abspath(SC.__file__))


def _foto(tmp_path, imya, figury):
    """Фото с прозрачным фоном: список (прямоугольник, цвет)."""
    im = Image.new('RGBA', (600, 500), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for pryamougolnik, cvet in figury:
        d.rectangle(pryamougolnik, fill=(*cvet, 255))
    put = str(tmp_path / imya)
    im.save(put)
    return put


def _odnotonnyj(tmp_path):
    """Кресло одного цвета: лицо, боковина в тени той же краски и тонкие чёрные ножки."""
    return _foto(tmp_path, 'odin.png', [((80, 100, 420, 380), (170, 80, 60)), ((421, 100, 500, 380), (115, 54, 40)),
                                        ((100, 381, 108, 440), (20, 20, 20)), ((470, 381, 478, 440), (20, 20, 20))])


def _dva_cveta(tmp_path):
    """Комод: дерево и крупные белые ящики (случай 13.12: мерка одним куском сравнивала их друг с другом)."""
    return _foto(tmp_path, 'dva.png', [((60, 120, 540, 380), (200, 165, 120)), ((300, 160, 500, 340), (242, 242, 240))])


def _tovar(tmp_path, foto):
    glb = tmp_path / 'forma.glb'
    glb.write_bytes(b'glTF')
    return K.Tovar(nomer='112923:123456', papka=str(tmp_path), fayly={'glb_forma': str(glb), 'rgba': foto})


@pytest.fixture
def podmena(monkeypatch):
    """Рисовальщик и чтение файла модели подменены: проверяется выбор способа. Крап (`pyatna.vorota`) — сквозной."""
    from tools.scout.konveyer import pyatna as PY
    vyzovy = []

    def vypolnit(glb, foto, out_glb, **kw):
        vyzovy.append(glb)
        with open(out_glb, 'wb') as f:
            f.write(b'glTF-krasheno')
        return {'статус': SC.PROSHLA, 'причина': '', 'числа': {'сдвиг': [3.0, 1.0, 2.0]}}

    monkeypatch.setattr(K2, 'vypolnit', vypolnit)
    monkeypatch.setattr(SC, '_szhatie_glb', lambda p: '')
    monkeypatch.setattr(SC, '_povorot_uzlov', lambda p: False)
    monkeypatch.setattr(PY, 'vorota', lambda r: r)
    return vyzovy


def _kont(tmp_path, **dop):
    return K.Kontekst(papka_progona=str(tmp_path), dop=dop)


K3 = {'cvet_tolko_po_chastyam': True, 'cvet_odin_cvet_bez_chastej': True}


def test_odin_cvet_na_foto_ten_i_nozhki_ne_vtoroj_cvet(tmp_path):
    odin, chisla = SC.odin_cvet_na_foto(_odnotonnyj(tmp_path))
    assert odin, chisla


def test_odin_cvet_na_foto_belye_yashchiki_na_dereve_eto_dva(tmp_path):
    odin, chisla = SC.odin_cvet_na_foto(_dva_cveta(tmp_path))
    assert not odin, chisla


def test_odnotonnyj_bez_chastej_sdvig_i_pometka(tmp_path, podmena):
    r = SC.run(_tovar(tmp_path, _odnotonnyj(tmp_path)), _kont(tmp_path, **K3))
    assert r.status == SC.PROSHLA and len(podmena) == 1 and os.path.isfile(r.vyhod['glb_cvet']), r.prichina
    assert 'по главному цвету' in r.prichina and r.chisla['по_главному_цвету'] is True and r.chisla['фото_главный_цвет'] > 0.45
    r.proverit()


def test_mnogocvetnyj_bez_chastej_zhdet_chasti(tmp_path, podmena):
    r = SC.run(_tovar(tmp_path, _dva_cveta(tmp_path)), _kont(tmp_path, **K3))
    assert r.status == 'ne_provereno' and 'нужны части' in r.prichina and not r.vyhod and not podmena


def test_kontrol_minus_bez_klyucha_po_glavnomu_ne_pravit(tmp_path, podmena):
    r = SC.run(_tovar(tmp_path, _odnotonnyj(tmp_path)), _kont(tmp_path, cvet_tolko_po_chastyam=True))
    assert r.status == 'ne_provereno' and 'только по частям' in r.prichina and not r.vyhod and not podmena


def test_k1_bez_chastej_na_dvuh_cvetah_merku_odnim_kuskom_ne_delaet(tmp_path, monkeypatch):
    monkeypatch.setattr(SC, 'vypolnit', lambda *a, **k: pytest.fail('мерка всей модели одним куском на двух цветах'))
    r = SC.run(_tovar(tmp_path, _dva_cveta(tmp_path)), _kont(tmp_path))
    assert r.status == 'ne_provereno' and 'не один цвет' in r.prichina and not r.vyhod


def test_dop_vhod_pereschityvaet_tolko_s_klyuchom(tmp_path):
    t = _tovar(tmp_path, _odnotonnyj(tmp_path))
    assert SC.dop_vhod(t, _kont(tmp_path)) is None
    assert SC.dop_vhod(t, _kont(tmp_path, cvet_tolko_po_chastyam=True)) == {'tolko_po_chastyam': True}
    assert SC.dop_vhod(t, _kont(tmp_path, **K3))['po_glavnomu'] == K.sha_fayla(os.path.join(KONVEYER, 'shag_cvet_k2.py'))


@pytest.mark.parametrize('fajl,zhdem', [('shagi.json', None), ('shagi-k2.json', None), ('shagi-k3.json', True), ('shagi-k4.json', True)])
def test_klyuch_tolko_u_k3_i_k4(fajl, zhdem):
    with open(os.path.join(KONVEYER, fajl), encoding='utf-8') as f:
        assert (json.load(f).get('dop') or {}).get('cvet_odin_cvet_bez_chastej') is zhdem
