"""Цвет по поставленной геометрии (директор common 13.12, цель владельца «ровно»): форма «на глаз» → у к3/к4 части посчитаны по сырой сетке, а поставленный файл лежит рядом (6а).
Постановка порядок граней и UV не меняет, вершины — точное аффинное от сырой → метки частей те же, цвет красится по поставленной, платного нет. Без сети, Salad и денег."""
import math
import os
import shutil

import numpy as np
import pytest
import trimesh

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import postanovka as PO
from tools.scout.konveyer import shag_cvet as SC
from tools.scout.konveyer import shag_forma_post as FP
from tools.scout.konveyer import shag_upak as SU

KARTA = [200, 75, 90]
NOMER = '112923:1111111111111111111'


def korobka(put, razmer, yaw_grad):
    m = trimesh.creation.box(extents=razmer)
    m.vertices = m.vertices @ PO._yaw(math.radians(yaw_grad))
    m.export(put)
    return str(put)


def gabarit_sm(put):
    b = trimesh.load(put, force='scene').bounds
    return [round(float(x) * 100) for x in b[1] - b[0]]


@pytest.fixture
def tovar_s_chastyami(tmp_path):
    syr = korobka(tmp_path / 'glb_syroy.glb', (0.98, 0.42, 0.52), 23.0)
    post = str(tmp_path / 'glb_postavlen.glb')
    FP.postavit(syr, post, {'M': PO._yaw(math.radians(23.0))}, KARTA)
    d = tmp_path / 'chasti'
    d.mkdir()
    shutil.copyfile(syr, d / 'mesh.glb')
    n = len(trimesh.load(syr, force='mesh', process=False).faces)
    np.save(d / 'faces.npy', (np.arange(n) % 3).astype(np.int32))
    (d / 'names.json').write_text('{"0": "a", "1": "b", "2": "c"}', encoding='utf-8')
    tovar = K.Tovar(NOMER, str(tmp_path), {'glb_syroy': syr, 'glb_postavlen': post, 'rgba': str(tmp_path / 'r.png')})
    chasti = {'mesh': str(d / 'mesh.glb'), 'faces': str(d / 'faces.npy'), 'names': str(d / 'names.json')}
    return tmp_path, tovar, chasti, syr, post


def test_affinnoe_sovpalo_i_metki_te_zhe(tovar_s_chastyami):
    tmp_path, tovar, chasti, syr, post = tovar_s_chastyami
    af = FP.affinnoe(syr, post)
    assert af is not None
    novaya = str(tmp_path / 'nov.glb')
    FP.postavit_affinno(syr, novaya, *af)
    a = trimesh.load(syr, force='mesh', process=False)
    p = trimesh.load(post, force='mesh', process=False)
    n = trimesh.load(novaya, force='mesh', process=False)
    assert np.array_equal(n.faces, a.faces) and len(n.vertices) == len(a.vertices)          # те же грани по индексам → faces.npy годится без пересчёта
    assert np.allclose(n.vertices, p.vertices, atol=1e-4)                                      # то же, что дала сама постановка
    assert gabarit_sm(novaya) == KARTA                                                          # габарит = карточка


def test_podstavlennye_chasti_klyuch_ne_menyaetsya_gabarit_karty(tovar_s_chastyami):
    tmp_path, tovar, chasti, syr, post = tovar_s_chastyami
    do = {k: K.sha_fayla(chasti[k]) for k in ('mesh', 'faces', 'names')}
    td = tmp_path / 'td'
    td.mkdir()
    glb, ch, gab = SC._postavlennye(tovar, syr, chasti, str(td))
    assert gab == [float(x) for x in KARTA] or [round(x) for x in gab] == KARTA
    assert gabarit_sm(glb) == KARTA and ch['faces'] == chasti['faces'] and ch['names'] == chasti['names']
    assert ch['mesh'] == glb                                                                   # сетка цвета и сетка меток — один файл (вход одной сетки)
    assert {k: K.sha_fayla(chasti[k]) for k in ('mesh', 'faces', 'names')} == do              # chasti/ товара не тронуты — ключ частей не меняется
    assert len(trimesh.load(glb, force='mesh', process=False).faces) == len(np.load(chasti['faces']))


def test_dop_vhod_ne_menyaetsya_bez_postavlennogo(tovar_s_chastyami, monkeypatch):
    tmp_path, tovar, chasti, syr, post = tovar_s_chastyami
    kt = K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t')
    s = SC.dop_vhod(tovar, kt)
    assert set(s) == {'mesh', 'faces', 'names', 'postavlen'}
    bez = K.Tovar(NOMER, str(tmp_path), {'glb_syroy': syr})
    assert set(SC.dop_vhod(bez, kt)) == {'mesh', 'faces', 'names'}                             # нет поставленного (форма прошла) — хеш прежний, готовое не пересчитывается


def test_ne_poluchilos_krasim_po_syroj(tovar_s_chastyami, tmp_path_factory):
    tmp_path, tovar, chasti, syr, post = tovar_s_chastyami
    td = str(tmp_path_factory.mktemp('td'))
    assert SC._postavlennye(tovar, syr, None, td) is None                                      # частей нет
    tovar.fayly.pop('glb_postavlen')
    assert SC._postavlennye(tovar, syr, chasti, td) is None                                    # поставленного нет
    m = trimesh.load(syr, force='mesh', process=False)
    m.vertices[0] += [0.1, 0.2, 0.3]                                                          # одна вершина сдвинута — не аффинное
    m.export(str(tmp_path / 'drugaya.glb'))
    drugaya = str(tmp_path / 'drugaya.glb')
    tovar.fayly['glb_postavlen'] = drugaya
    chasti2 = {**chasti}
    assert SC._postavlennye(tovar, syr, chasti2, td) is None                                   # не аффинное от этой сырой — красим по сырой, как раньше


def test_run_krasit_po_postavlennoj(tovar_s_chastyami, monkeypatch):
    tmp_path, tovar, chasti, syr, post = tovar_s_chastyami
    (tmp_path / 'r.png').write_bytes(b'x')
    tovar.fayly['glb_forma'] = syr                      # вход цвета — сырая (как после шагов до платного)
    poluchil = {}

    def vypolnit(glb, foto, out_glb, chasti=None, **kw):
        poluchil['gab'] = gabarit_sm(glb)
        poluchil['mesh'] = chasti['mesh']
        poluchil['mesh_gab'] = gabarit_sm(chasti['mesh'])
        poluchil['faces'] = chasti['faces']
        return {'статус': 'ne_provereno', 'причина': 'опыт', 'числа': {}, 'части': [], 'материалы': [], 'svet_tura': None, 'камера': [None, None]}
    monkeypatch.setattr(SC, 'vypolnit', vypolnit)
    kt = K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t')
    SC.run(tovar, kt)
    assert poluchil['gab'] == KARTA and poluchil['mesh_gab'] == KARTA and poluchil['faces'] == chasti['faces']


@pytest.mark.parametrize('shvy', [False, True])
def test_vhod_uzhe_postavlennyj_masshtab_ne_dvazhdy(tovar_s_chastyami, shvy):
    """Диван …612839 (k5-10 14.12): форма «на глаз», вход цвета — сам поставленный файл (подмена glb_forma → glb_postavlen) или он же после швов: масштаб второй раз не применяется."""
    tmp_path, tovar, chasti, syr, post = tovar_s_chastyami
    vhod = post
    if shvy:                                                                                  # швы перестроили грани: тот же кадр, другая сетка
        vhod = str(tmp_path / 'glb_shvy.glb')
        trimesh.load(post, force='mesh', process=False).subdivide().export(vhod)
    do = K.sha_fayla(vhod)
    td = tmp_path / 'td'
    td.mkdir()
    glb, ch, gab = SC._postavlennye(tovar, vhod, chasti, str(td))
    assert glb == vhod and K.sha_fayla(glb) == do                                             # уже в кадре поставленной — не трогаем
    assert [round(x) for x in gab] == KARTA == gabarit_sm(glb) == gabarit_sm(ch['mesh'])      # сетка меток перенесена из сырой, габарит = карточка, не квадрат растяжки
    assert ch['mesh'] != chasti['mesh'] and ch['faces'] == chasti['faces']


def test_run_vhod_podmenen_postavlennym(tovar_s_chastyami, monkeypatch):
    tmp_path, tovar, chasti, syr, post = tovar_s_chastyami
    (tmp_path / 'r.png').write_bytes(b'x')
    tovar.fayly['glb_forma'] = post                     # так делает run.py при «на глаз»: zamena_vhoda glb_forma → glb_postavlen
    poluchil = {}

    def vypolnit(glb, foto, out_glb, chasti=None, **kw):
        poluchil['gab'], poluchil['mesh_gab'] = gabarit_sm(glb), gabarit_sm(chasti['mesh'])
        return {'статус': 'ne_provereno', 'причина': 'опыт', 'числа': {}, 'части': [], 'материалы': [], 'svet_tura': None, 'камера': [None, None]}
    monkeypatch.setattr(SC, 'vypolnit', vypolnit)
    monkeypatch.setattr(SC, '_chasti_tovara', lambda t, k: chasti)
    SC.run(tovar, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t'))
    assert poluchil == {'gab': KARTA, 'mesh_gab': KARTA}


@pytest.fixture
def tovar_forma_po_slovu_cheloveka(tmp_path):
    """Части по сырой (6а), форма принята по слову человека: `glb_postavlen` нет, есть `glb_forma` (то же аффинное от сырой), вход цвета — она же."""
    syr = korobka(tmp_path / 'glb_syroy.glb', (0.98, 0.42, 0.52), 23.0)
    forma = str(tmp_path / 'glb_forma.glb')
    FP.postavit(syr, forma, {'M': PO._yaw(math.radians(23.0))}, KARTA)
    d = tmp_path / 'chasti'
    d.mkdir()
    shutil.copyfile(syr, d / 'mesh.glb')
    n = len(trimesh.load(syr, force='mesh', process=False).faces)
    np.save(d / 'faces.npy', (np.arange(n) % 3).astype(np.int32))
    (d / 'names.json').write_text('{"0": "a", "1": "b", "2": "c"}', encoding='utf-8')
    tovar = K.Tovar(NOMER, str(tmp_path), {'glb_syroy': syr, 'glb_forma': forma, 'rgba': str(tmp_path / 'r.png')})
    chasti = {'mesh': str(d / 'mesh.glb'), 'faces': str(d / 'faces.npy'), 'names': str(d / 'names.json')}
    return tmp_path, tovar, chasti, syr, forma


def test_forma_po_slovu_cheloveka_metki_perenosyatsya_v_kadr_formy(tovar_forma_po_slovu_cheloveka):
    tmp_path, tovar, chasti, syr, forma = tovar_forma_po_slovu_cheloveka
    do = {k: K.sha_fayla(chasti[k]) for k in ('mesh', 'faces', 'names')}
    td = tmp_path / 'td'
    td.mkdir()
    glb, ch, gab = SC._postavlennye(tovar, forma, chasti, str(td))
    assert glb == forma and ch['faces'] == chasti['faces'] and ch['names'] == chasti['names']        # вход цвета не тронут, метки те же
    assert ch['mesh'] != chasti['mesh'] and gabarit_sm(ch['mesh']) == KARTA == gabarit_sm(glb)        # сетка меток теперь в кадре формы, габарит = карточка
    a = trimesh.load(ch['mesh'], force='mesh', process=False)
    b = trimesh.load(forma, force='mesh', process=False)
    assert np.array_equal(a.faces, b.faces) and np.allclose(a.vertices, b.vertices, atol=1e-4)
    assert {k: K.sha_fayla(chasti[k]) for k in ('mesh', 'faces', 'names')} == do                   # chasti/ товара не тронуты — ключ частей прежний


def test_forma_po_slovu_cheloveka_ne_po_syroj_ili_grani_drugie(tovar_forma_po_slovu_cheloveka, tmp_path_factory):
    tmp_path, tovar, chasti, syr, forma = tovar_forma_po_slovu_cheloveka
    td = str(tmp_path_factory.mktemp('td'))
    assert SC._postavlennye(tovar, syr, chasti, td) is None                                          # цвет и так по сырой — переносить нечего
    chasti2 = {**chasti, 'mesh': forma}                                                              # части уже по форме (обычный путь) — как раньше
    assert SC._postavlennye(tovar, forma, chasti2, td) is None
    m = trimesh.load(forma, force='mesh', process=False)
    m.faces = m.faces[:-2]                                                                           # швы перестроили грани цвета — метки не легли бы
    drugaya = str(tmp_path / 'forma_shvy.glb')
    m.export(drugaya)
    assert SC._postavlennye(tovar, drugaya, chasti, td) is None


def test_dop_vhod_forma_kadr_tolko_pri_chastyah_po_syroj(tovar_forma_po_slovu_cheloveka):
    tmp_path, tovar, chasti, syr, forma = tovar_forma_po_slovu_cheloveka
    kt = K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t')
    assert set(SC.dop_vhod(tovar, kt)) == {'mesh', 'faces', 'names', 'forma_kadr'}                  # смена glb_forma (слово человека) пересчитает цвет — бесплатно
    shutil.copyfile(forma, chasti['mesh'])                                                           # части по форме — ключ прежний, пересчёта нет
    assert set(SC.dop_vhod(tovar, kt)) == {'mesh', 'faces', 'names'}


def _upakovat_vhod(tovar, tmp_path, monkeypatch):
    """Запустить шаг «upak» без самой упаковки: что ему дали паковать (путь, габарит, числа шага)."""
    poluchil = {}

    def upakovat(src, dst, **kw):
        poluchil.update(gab=gabarit_sm(src), put=src)
        return {'status': 'ne_provereno', 'prichina': 'опыт', 'chisla': {}, 'vyhod': {}, 'detali': [], 'popytki': []}
    monkeypatch.setattr(SU, 'upakovat', upakovat)
    rez = SU.run(tovar, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t'))
    return poluchil, rez.chisla


@pytest.mark.parametrize('posle_pokraski', [False, True])
def test_upak_bez_chastej_stavit_razmer_kartochki(tovar_s_chastyami, monkeypatch, posle_pokraski):
    """Десять товаров к4 (14.12): форма «на глаз», частей нет — покраска либо не дала файла (вход упаковки — сырая после швов), либо дала в кадре сырой."""
    tmp_path, tovar, _chasti, syr, _post = tovar_s_chastyami
    shutil.rmtree(tmp_path / 'chasti')
    vhod = str(tmp_path / 'vhod.glb')
    m = trimesh.load(syr, force='mesh', process=False)
    (m if posle_pokraski else m.subdivide()).export(vhod)                                     # швы перестроили грани: тот же кадр, другая сетка
    tovar.fayly['glb_cvet'] = vhod
    do = K.sha_fayla(vhod)
    poluchil, chisla = _upakovat_vhod(tovar, tmp_path, monkeypatch)
    assert poluchil['gab'] == KARTA and chisla['поставлена_по_карточке'] is True
    assert K.sha_fayla(vhod) == do                                                             # файл прошлого шага не переписан


def test_upak_postavlennyj_vhod_i_bez_postavlennogo_ne_trogaet(tovar_s_chastyami, monkeypatch):
    tmp_path, tovar, _chasti, syr, post = tovar_s_chastyami
    tovar.fayly['glb_cvet'] = post                                                            # с частями цвет уже поставил — второй раз не растягиваем
    poluchil, chisla = _upakovat_vhod(tovar, tmp_path, monkeypatch)
    assert poluchil == {'gab': KARTA, 'put': post} and 'поставлена_по_карточке' not in chisla
    tovar.fayly.pop('glb_postavlen')                                                          # форма прошла — поставленного «на глаз» нет
    tovar.fayly['glb_cvet'] = syr
    poluchil, chisla = _upakovat_vhod(tovar, tmp_path, monkeypatch)
    assert poluchil['put'] == syr and 'поставлена_по_карточке' not in chisla


def test_upak_kadr_ne_opredelyon_ne_pakuet_molcha(tovar_s_chastyami, monkeypatch):
    """Вход ни в сыром, ни в поставленном кадре — размер неизвестен: «не проверено», а не модель в чужом размере (советник 14.12, otvet-26)."""
    tmp_path, tovar, _chasti, syr, _post = tovar_s_chastyami
    vhod = str(tmp_path / 'chuzhoj.glb')
    m = trimesh.load(syr, force='mesh', process=False)
    m.apply_scale(3.0)
    m.export(vhod)
    tovar.fayly['glb_cvet'] = vhod
    zvali = []
    monkeypatch.setattr(SU, 'upakovat', lambda *a, **k: zvali.append(a))
    rez = SU.run(tovar, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t'))
    assert (rez.status, rez.prichina) == ('ne_provereno', 'кадр сетки не определён — размер по карточке не поставлен')
    assert not zvali and not rez.vyhod


def test_upak_dop_vhod_tolko_pri_postavlennom(tovar_s_chastyami):
    tmp_path, tovar, _chasti, _syr, post = tovar_s_chastyami
    assert SU.dop_vhod(tovar, None) == {'postavlen': K.sha_fayla(post)}                        # новый поставленный файл переупакует — бесплатно
    tovar.fayly.pop('glb_postavlen')
    assert SU.dop_vhod(tovar, None) is None                                                    # остальные товары: хеш прежний


if __name__ == '__main__':
    sys_exit = pytest.main([__file__, '-q'])
    raise SystemExit(sys_exit)


@pytest.mark.parametrize('vhod_v', ['post', 'syr'])
def test_upak_postavlennyj_ne_affinen_syroj(tovar_s_chastyami, monkeypatch, vhod_v):
    """Постановка перестроила сетку (аффинного «сырая → поставленная» нет): вход в кадре поставленного пакуется как есть, вход в кадре сырой — «не проверено» с причиной."""
    tmp_path, tovar, _chasti, syr, post = tovar_s_chastyami
    drugaya = str(tmp_path / 'post-drugaya.glb')
    trimesh.load(post, force='mesh', process=False).subdivide().export(drugaya)
    tovar.fayly['glb_postavlen'] = drugaya
    tovar.fayly['glb_cvet'] = post if vhod_v == 'post' else syr
    poluchil = {}

    def upakovat(src, dst, **kw):
        poluchil.update(gab=gabarit_sm(src), put=src)
        return {'status': 'ne_provereno', 'prichina': 'опыт', 'chisla': {}, 'vyhod': {}, 'detali': [], 'popytki': []}
    monkeypatch.setattr(SU, 'upakovat', upakovat)
    rez = SU.run(tovar, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t'))
    if vhod_v == 'post':
        assert poluchil == {'gab': KARTA, 'put': post} and 'поставлена_по_карточке' not in rez.chisla
    else:
        assert not poluchil and rez.status == 'ne_provereno' and 'не аффинны' in rez.prichina

