"""Г1 после цвета (Z116, директор 25.12): ключ `cvet_ochistka_posle` в dop шагов (k6t) — после цвета без частей файл `glb_cvet` чистится `kraska_ochistka` (Г1, без Г3) на месте, дальше его берёт `upak` как
прежде. Ворота налезания идут ДО очистки; сбой очистки — файл цвета цел, не брак. Без Chromium и моделей: рисовальщик цвета и очистка подменены."""
import json
import os

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('scipy')
pytest.importorskip('cv2')
Image = pytest.importorskip('PIL.Image')
ImageDraw = pytest.importorskip('PIL.ImageDraw')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import kraska_ochistka as KO  # noqa: E402
from tools.scout.konveyer import shag_cvet as SC  # noqa: E402
from tools.scout.konveyer import shag_cvet_k2 as K2  # noqa: E402

KONVEYER = os.path.dirname(os.path.abspath(SC.__file__))
BAZA = {'cvet_tolko_po_chastyam': True, 'cvet_odin_cvet_bez_chastej': True}
DIVAN = {'roli': {'112923:123456': 'диван'}}                                                # роль товара тестов (Г3б — только ткань и обивка)
K6T = {**BAZA, **DIVAN, 'cvet_ochistka_posle': True, 'cvet_ochistka_setka': True}                # как в shagi-k6t.json (видимое — выкл)
CVET, OCHISHCHENO = b'glTF-krasheno', b'glTF-ochishcheno'


def _foto(tmp_path):
    im = Image.new('RGBA', (600, 500), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for pr, c in [((80, 100, 420, 380), (170, 80, 60)), ((421, 100, 500, 380), (115, 54, 40)), ((100, 381, 108, 440), (20, 20, 20)), ((470, 381, 478, 440), (20, 20, 20))]:
        d.rectangle(pr, fill=(*c, 255))
    put = str(tmp_path / 'odin.png')
    im.save(put)
    return put


def _tovar(tmp_path):
    glb = tmp_path / 'forma.glb'
    glb.write_bytes(b'glTF')
    return K.Tovar(nomer='112923:123456', papka=str(tmp_path), fayly={'glb_forma': str(glb), 'rgba': _foto(tmp_path)})


def _kont(tmp_path, **dop):
    return K.Kontekst(papka_progona=str(tmp_path), dop=dop)


@pytest.fixture
def stend(monkeypatch):
    """Цвет подменён (пишет CVET); очистка — подмена, журнал вызовов; ворота налезания запоминают, ЧТО лежало в файле цвета, когда смотрели."""
    from tools.scout.konveyer import pyatna as PY
    zhurnal = {'ochistka': [], 'vorota_videli': []}

    def cvet(glb, foto, out_glb, **kw):
        with open(out_glb, 'wb') as f:
            f.write(CVET)
        return {'статус': SC.PROSHLA, 'причина': '', 'числа': {'сдвиг': [3.0, 1.0, 2.0]}}

    def ochistka(glb, foto, out_glb, **kw):
        zhurnal['ochistka'].append((glb, kw))
        rep = zhurnal.get('otvet') or {'статус': 'ok', 'числа_до': {'доля_пятен': 0.139}, 'числа_после': {'доля_пятен': 0.056}, 'г1': {'граней_перекрашено_доля': 0.046}}
        if rep['статус'] == 'ok':
            with open(out_glb, 'wb') as f:
                f.write(OCHISHCHENO)
        if zhurnal.get('upast'):
            raise RuntimeError('сбой очистки')
        return rep

    def vorota_nalezaniya(do, posle, chasti=None):
        with open(posle, 'rb') as f:
            zhurnal['vorota_videli'].append(f.read())
        return 0.0

    monkeypatch.setattr(K2, 'vypolnit', cvet)
    monkeypatch.setattr(KO, 'vypolnit', ochistka)
    monkeypatch.setattr(SC.NZ, 'utyanuto', vorota_nalezaniya)
    monkeypatch.setattr(SC, '_szhatie_glb', lambda p: '')
    monkeypatch.setattr(SC, '_povorot_uzlov', lambda p: False)
    monkeypatch.setattr(PY, 'vorota', lambda r: r)
    return zhurnal


def _prochitat(r):
    with open(r.vyhod['glb_cvet'], 'rb') as f:
        return f.read()


def test_s_klyuchom_glb_cvet_ochishchen_na_meste_a_vorota_videli_do(tmp_path, stend):
    t = _tovar(tmp_path)
    r = SC.run(t, _kont(tmp_path, **K6T))
    assert r.status == SC.PROSHLA, r.prichina
    assert len(stend['ochistka']) == 1 and stend['ochistka'][0][0] == r.vyhod['glb_cvet']          # чистим именно файл цвета, правка на месте
    assert stend['ochistka'][0][1] == {'g1': True, 'g3': True, 'P': {'svet_vkl': 0}}               # Г1 + только решётка Г3б (блеск и рельеф Г3 выкл), видимое выкл
    assert _prochitat(r) == OCHISHCHENO                                                            # дальше upak берёт этот файл
    assert stend['vorota_videli'] == [CVET]                                                        # ворота налезания смотрели работу цвета ДО очистки
    assert not os.path.exists(os.path.join(t.papka, 'cvet-ochistka.glb'))                          # временный файл убран
    o = r.chisla['ochistka_posle']
    assert o['статус'] == 'ok' and o['до']['доля_пятен'] == 0.139 and o['после']['доля_пятен'] == 0.056 and o['г1'] == 0.046
    r.proverit()


def test_kontrol_bez_klyucha_ochistki_net(tmp_path, stend):
    r = SC.run(_tovar(tmp_path), _kont(tmp_path, cvet_tolko_po_chastyam=True, cvet_odin_cvet_bez_chastej=True))
    assert r.status == SC.PROSHLA and not stend['ochistka'] and _prochitat(r) == CVET and 'ochistka_posle' not in r.chisla


def test_sboj_ochistki_ne_brak_fajl_cveta_cel(tmp_path, stend):
    stend['upast'] = True
    r = SC.run(_tovar(tmp_path), _kont(tmp_path, **K6T))
    assert r.status == SC.PROSHLA and _prochitat(r) == CVET, r.prichina
    assert r.chisla['ochistka_posle']['статус'] == SC.NE_PROVERENO and 'сбой очистки' in r.chisla['ochistka_posle']['причина']
    assert not os.path.exists(os.path.join(tmp_path, 'cvet-ochistka.glb'))


def test_ne_provereno_ochistki_fajl_cveta_cel(tmp_path, stend):
    stend['otvet'] = {'статус': 'ne_provereno', 'причина': 'ракурс фото не найден: x'}
    r = SC.run(_tovar(tmp_path), _kont(tmp_path, **K6T))
    assert r.status == SC.PROSHLA and _prochitat(r) == CVET
    assert r.chisla['ochistka_posle'] == {'статус': 'ne_provereno', 'причина': 'ракурс фото не найден: x'}


def test_brak_nalezaniya_ochistku_ne_otmenyaet_no_ne_zavisit(tmp_path, stend, monkeypatch):
    """Налезло — шаг «не прошла» (как прежде), файл остаётся и чистится: пометка вместо брака у k6t, глаз смотрит очищенный."""
    monkeypatch.setattr(SC.NZ, 'utyanuto', lambda *a, **k: 0.046)
    r = SC.run(_tovar(tmp_path), _kont(tmp_path, **K6T))
    assert r.status == SC.NE_PROSHLA and 'налезла' in r.prichina
    assert len(stend['ochistka']) == 1 and _prochitat(r) == OCHISHCHENO


def test_dop_vhod_klyuch_ochistki_pereschityvaet_pri_pravke_kraska_ochistka(tmp_path):
    t = _tovar(tmp_path)
    bez = SC.dop_vhod(t, _kont(tmp_path, cvet_tolko_po_chastyam=True, cvet_odin_cvet_bez_chastej=True))
    s = SC.dop_vhod(t, _kont(tmp_path, **K6T))
    assert 'ochistka_posle' not in bez and s['ochistka_posle'] == K.sha_fayla(os.path.join(KONVEYER, 'kraska_ochistka.py'))


@pytest.mark.parametrize('fajl,zhdem', [('shagi-k6t.json', True), ('shagi.json', None), ('shagi-k2.json', None), ('shagi-k3.json', None), ('shagi-k4.json', None), ('shagi-k5.json', None)])
def test_klyuch_tolko_u_k6t(fajl, zhdem):
    with open(os.path.join(KONVEYER, fajl), encoding='utf-8') as f:
        dop = json.load(f).get('dop') or {}
    assert dop.get('cvet_ochistka_posle') is zhdem and dop.get('cvet_ochistka_setka') is zhdem
    assert dop.get('cvet_ochistka_vidimoe') is (False if zhdem else None)                           # видимое — ключ есть, по умолчанию выкл


def test_tolko_setka_bez_g1(tmp_path, stend):
    r = SC.run(_tovar(tmp_path), _kont(tmp_path, **BAZA, **DIVAN, cvet_ochistka_setka=True))
    assert stend['ochistka'][0][1] == {'g1': False, 'g3': True, 'P': {'svet_vkl': 0}} and _prochitat(r) == OCHISHCHENO


def test_vidimoe_tolko_po_klyuchu_i_s_g1(tmp_path, stend):
    SC.run(_tovar(tmp_path), _kont(tmp_path, **K6T, cvet_ochistka_vidimoe=True))
    assert stend['ochistka'][0][1]['P'] == {'svet_vkl': 0, 'vidimoe_de': 20.0}
    stend['ochistka'].clear()
    SC.run(_tovar(tmp_path), _kont(tmp_path, **BAZA, **DIVAN, cvet_ochistka_setka=True, cvet_ochistka_vidimoe=True))
    assert stend['ochistka'][0][1]['P'] == {'svet_vkl': 0}                                         # «видимое» без Г1 смысла не имеет


def test_dop_vhod_setka_tozhe_pereschityvaet(tmp_path):
    s = SC.dop_vhod(_tovar(tmp_path), _kont(tmp_path, **BAZA, **DIVAN, cvet_ochistka_setka=True))
    assert s['ochistka_posle'] == K.sha_fayla(os.path.join(KONVEYER, 'kraska_ochistka.py'))


def test_kraska_ochistka_svet_vkl_0_ne_zovet_snyat_svet(monkeypatch):
    """Переключатель в самой очистке: svet_vkl=0 — блеск и рельеф не трогаются, решётка работает."""
    assert KO.DEFAULTS['svet_vkl'] == 1 and KO.DEFAULTS['setka_vkl'] == 1 and KO.DEFAULTS['vidimoe_de'] == 0.0
    chisla = []
    monkeypatch.setattr(KO, 'snyat_svet', lambda *a, **k: chisla.append('svet') or (a[0], {}))
    monkeypatch.setattr(KO, 'snyat_setku', lambda tex, m, P: chisla.append('setka') or (tex, {}))
    tex = np.zeros((8, 8, 3), np.uint8)
    g = {'tex': tex, 'F': np.zeros((1, 3), int), 'uv': np.array([[0.0, 0.0], [1.0, 1.0]]), 'V': None, 'lab': None, 'area': None, 'j': None, 'binc': None}
    monkeypatch.setattr(KO, 'zagruzit', lambda p: g)
    monkeypatch.setattr(KO, 'kamera_foto', lambda g_, f: ((0, 0, 0), ''))
    monkeypatch.setattr(KO, 'tsveta_foto', lambda f, r, d: np.zeros((3, 3)))
    monkeypatch.setattr(KO, 'izmerit', lambda *a, **k: {})
    monkeypatch.setattr(KO, 'rastr_granej', lambda *a, **k: np.ones((8, 8), bool))
    import paint_color_check as PCC
    monkeypatch.setattr(PCC, 'load_rules', lambda: {})
    KO.vypolnit('x.glb', 'f.png', None, g1=False, g3=True, P={'svet_vkl': 0})
    assert chisla == ['setka']
    chisla.clear()
    KO.vypolnit('x.glb', 'f.png', None, g1=False, g3=True)
    assert chisla == ['svet', 'setka']


def test_tolko_g1_bez_setki(tmp_path, stend):
    SC.run(_tovar(tmp_path), _kont(tmp_path, **BAZA, cvet_ochistka_posle=True))
    assert stend['ochistka'][0][1] == {'g1': True, 'g3': False, 'P': {'svet_vkl': 0}}


# ── Г3б «решётка» — только ткань и обивка по роли товара (совет Z116 25.12) ─────────────────────────────────────────
@pytest.mark.parametrize("rol,reshetka", [("диван", True), ("кресло", True), ("пуф", True), ("кровать двуспальная", True), ("Подушка", True),
                                          ("комод", False), ("тв-тумба", False), ("стеллаж", False), ("стол обеденный", False), ("", False)])
def test_setka_tolko_na_tkani_po_roli(tmp_path, stend, rol, reshetka):
    dop = {**BAZA, "cvet_ochistka_posle": True, "cvet_ochistka_setka": True, "roli": {"112923:123456": rol}}
    r = SC.run(_tovar(tmp_path), _kont(tmp_path, **dop))
    kw = stend["ochistka"][0][1]
    assert kw["g1"] is True and kw["g3"] is reshetka, (rol, kw)
    assert ("решётка_пропущена" in r.chisla["ochistka_posle"]) is (not reshetka)


def test_korpus_bez_g1_setka_ne_zvana_i_pometka(tmp_path, stend):
    """Корпус с рельефом и без Г1: очистка не зовётся совсем, файл цвета как был, в числах — почему."""
    r = SC.run(_tovar(tmp_path), _kont(tmp_path, **BAZA, roli={"112923:123456": "комод"}, cvet_ochistka_setka=True))
    assert not stend["ochistka"] and _prochitat(r) == CVET
    assert r.chisla["ochistka_posle"]["статус"] == SC.NE_PRIMENYAETSYA and "комод" in r.chisla["ochistka_posle"]["решётка_пропущена"]


def test_roli_setki_zadayutsya_v_dop(tmp_path, stend):
    SC.run(_tovar(tmp_path), _kont(tmp_path, **BAZA, roli={"112923:123456": "комод"}, cvet_ochistka_setka=True, cvet_ochistka_setka_roli=["комод"]))
    assert stend["ochistka"][0][1]["g3"] is True
