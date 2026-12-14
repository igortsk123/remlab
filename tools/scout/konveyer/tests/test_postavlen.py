"""Форма не принята — дальше всё равно идёт модель с размером карточки и поворотом (`glb_postavlen`, совет 329 В1); выбор соседней грани (директор 13.12).
Настоящих моделей не нужно: сетка — коробка, постановка подменена."""
import json
import math
import os
import sys

import numpy as np
import pytest
import trimesh

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tools', 'scout')]
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_postavlen')
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402
from tools.scout.konveyer import postanovka as PO  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402
from tools.scout.konveyer import shag_forma as SF  # noqa: E402

NOMER = '112923:12032785772088559221'
KARTA = [200.0, 75.0, 90.0]
PAPKA_SHAGOV = os.path.join(ROOT, 'tools', 'scout', 'konveyer')


def shagi(imya):
    with open(os.path.join(PAPKA_SHAGOV, imya), encoding='utf-8') as f:
        return json.load(f)


def korobka(put, razmer, yaw_grad):
    """Сырая сетка «нейросети»: коробка, повёрнутая в плане так, что постановка с поворотом `yaw_grad` ставит её ровно."""
    m = trimesh.creation.box(extents=razmer)
    m.vertices = m.vertices @ PO._yaw(math.radians(yaw_grad))
    m.export(put)
    return str(put)


def forma(tmp_path, monkeypatch, pri_neproverennom=True, kod='dyra'):
    src = korobka(tmp_path / 'glb_syroy.glb', (0.98, 0.42, 0.52), 23.0)
    (tmp_path / 'rgba.png').write_bytes(b'x')
    po = {'status': 'brak', 'prichiny': [{'kod': kod, 'tekst': 'в модели провал там, где в фото предмет'}], 'glazom': [], 'ne_provereno': [], 'shagi': {}, 'zametki': [],
          'M': PO._yaw(math.radians(23.0)), 'shift': np.zeros(3), 'telo': None}
    monkeypatch.setattr(PO, 'postanovka', lambda *a, **k: dict(po))
    monkeypatch.setattr(SF, 'kartochka', lambda *a, **k: {'card_cm': KARTA, 'role': 'стол', 'name': 'Стол', 'istochnik': 'mcp', 'params': None})
    tovar = K.Tovar(NOMER, str(tmp_path), {'glb_syroy': src, 'rgba': str(tmp_path / 'rgba.png')})
    tovar.postavlen_pri_neproverennom = pri_neproverennom
    return tovar, SF.run(tovar, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t')).proverit()


def gabarit_sm(put):
    b = trimesh.load(put, force='scene').bounds
    return [round(float(x) * 100) for x in b[1] - b[0]]


@pytest.mark.parametrize('cfg', ['shagi.json', 'shagi-k3.json', 'shagi-k4.json'])
def test_brak_po_siluetu_upak_poluchaet_model_s_razmerom_i_povorotom(tmp_path, monkeypatch, cfg):
    """Габарит по осям равен карточке (2,00 × 0,75 × 0,90 м) только у модели с поворотом 0° — сырая повёрнута на 23° и не растянута."""
    tovar, rez = forma(tmp_path, monkeypatch)
    assert rez.status != 'proshla' and set(rez.vyhod) == {'glb_postavlen'} and rez.chisla['postavlen'] == 'postanovka', rez
    c = shagi(cfg)
    tovar.fayly.update(rez.vyhod)
    R._podstavit_vhody(tovar, c['shagi']['upak'], c)
    assert tovar.fayly['glb_cvet'] == rez.vyhod['glb_postavlen'] and gabarit_sm(tovar.fayly['glb_cvet']) == [200, 75, 90]


def test_net_povorota_ostayotsya_syraya(tmp_path, monkeypatch):
    src = korobka(tmp_path / 's.glb', (0.98, 0.42, 0.52), 0.0)
    assert SF.postavlennyj(src, str(tmp_path / 'p.glb'), {'put': str(tmp_path / 'net.glb')}, KARTA) == ''
    assert SF.postavlennyj(src, str(tmp_path / 'p.glb'), {'put': str(tmp_path / 'net.glb'), 'M': np.eye(3)}, [200, None, 90]) == ''
    assert not (tmp_path / 'p.glb').exists()


def test_platnyj_shag_po_forme_pri_neproverennom_vhod_ne_menyaet(tmp_path, monkeypatch):
    """к3/к4: за формой платные части (по `glb_forma` или `glb_shvy` из неё) — при «не проверено» поставленный файл не пишем, иначе повтор пересчитал бы их за деньги."""
    for cfg, mozhno in (('shagi.json', True), ('shagi-k3.json', False), ('shagi-k4.json', False)):
        c = shagi(cfg)
        (tmp_path / cfg).mkdir()
        assert R.Sostoyanie(NOMER, K.Kontekst(papka_progona=str(tmp_path / cfg), versiya_koda='t'), c, log=lambda *a: None).tovar.postavlen_pri_neproverennom == mozhno
    monkeypatch.setattr(SF, 'vypolnit', lambda *a, **k: ('ne_provereno', 'глазом', {'karta_sm': KARTA}))
    monkeypatch.setattr(SF, 'kartochka', lambda *a, **k: {'card_cm': KARTA, 'role': 'стол', 'name': '', 'istochnik': 'mcp', 'params': None})
    (tmp_path / 'r.png').write_bytes(b'x')
    tovar = K.Tovar(NOMER, str(tmp_path), {'glb_syroy': korobka(tmp_path / 's.glb', (0.98, 0.42, 0.52), 0.0), 'rgba': str(tmp_path / 'r.png')})
    tovar.postavlen_pri_neproverennom = False
    monkeypatch.setattr(SF, 'postavlennyj', lambda src, put, hran, karta: (open(put, 'wb').write(b'x'), 'postanovka')[1])   # постановка удалась — важно, что за платным шагом файл больше не придерживается
    rez = SF.run(tovar, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t'))
    assert set(rez.vyhod) == {'glb_postavlen'}                                   # 6а: файл пишется всегда (страница берёт его раньше сырой), вход частей отсекает run._bez_postavlen


@pytest.mark.parametrize('cfg, idut_bez_postavlen, s_postavlen', [
    ('shagi-k3.json', ['chasti'], ['dozalivka', 'cvet', 'upak', 'list']),
    ('shagi-k4.json', ['shvy', 'chasti'], ['cvet', 'upak', 'list']),
])
def test_na_glaz_k3_k4_postavlen_est_klyuch_chasti_ne_menyaetsya(tmp_path, cfg, idut_bez_postavlen, s_postavlen):
    """6а: форма «не проверено» (на глаз) → у к3/к4 поставленный файл есть и идёт на страницу; шаги ДО платных частей и сами части читают прежний вход (ключ частей не меняется);
    шаги после них — как при браке."""
    c = shagi(cfg)
    (tmp_path / 'g').mkdir()
    st = R.Sostoyanie(NOMER, K.Kontekst(papka_progona=str(tmp_path / 'g'), versiya_koda='t'), c, log=lambda *a: None)
    syroj = korobka(tmp_path / 'syroj.glb', (0.98, 0.42, 0.52), 0.0)
    post = korobka(tmp_path / 'post.glb', (2.0, 0.75, 0.9), 0.0)
    rez = K.Rezultat('ne_provereno', prichina='глазом', vyhod={'glb_postavlen': post}).proverit()
    st.pas.zapisat_shag('forma', rez, 'a' * 64, ['put', 'gen', 'forma'])
    for imya in idut_bez_postavlen:
        assert R._bez_postavlen(st.pas, _s_fajlami(st, syroj, post), imya, c) is True, imya
    for imya in s_postavlen:
        assert R._bez_postavlen(st.pas, _s_fajlami(st, syroj, post), imya, c) is False, imya
    t = _s_fajlami(st, syroj, post)
    R._podstavit_vhody(t, c['shagi'][idut_bez_postavlen[-1]], c, True)
    vhody = [t.fayly[f] for f in c['shagi'][idut_bez_postavlen[-1]]['vhod'] if f in t.fayly and f.startswith('glb_')]
    assert post not in vhody and syroj in vhody                                  # вход частей — сырая, как до 6а


def _s_fajlami(st, syroj, post):
    t = K.Tovar(NOMER, st.tovar.papka, {'glb_syroy': syroj, 'glb_postavlen': post})
    t.postavlen_pri_neproverennom = False
    return t


def test_brak_formy_posle_6a_vhod_prezhnij():
    """К1: за формой нет платного — `_bez_postavlen` всегда False, поставленный идёт входом, как в test_brak_po_siluetu_..."""
    c = shagi('shagi.json')
    t = K.Tovar(NOMER, '/tmp/x', {'glb_syroy': 's', 'glb_postavlen': 'p'})
    assert R._bez_postavlen(None, t, 'cvet', c) is False


def test_neproverennoe_otdayot_tolko_postavlennyj_i_pasport_peredayot_ego_dalshe(tmp_path):
    fajl = korobka(tmp_path / 'glb_postavlen.glb', (2.0, 0.75, 0.9), 0.0)
    with pytest.raises(K.KontraktError):
        K.Rezultat('ne_provereno', prichina='x', vyhod={'glb_forma': fajl}).proverit()
    pas = P.Pasport.otkryt(str(tmp_path), NOMER, 't')
    pas.zapisat_shag('forma', K.Rezultat('ne_provereno', prichina='глазом', vyhod={'glb_postavlen': fajl}).proverit(), 'a' * 64, ['put', 'gen', 'forma'])
    assert pas.fayly()['glb_postavlen'] == fajl


@pytest.mark.parametrize('nomer, telo, yaw, karta, itog', [
    ('112923:649887378626656061', (42.6, 33.8, 89.8), 20.96, [212, 82, 105], -69.04),      # ближняя — торец (325 %), соседняя 4 %
    ('112923:16191645528894522337', (66.4, 42.6, 82.6), 16.16, [219, 111, 158], -73.84),   # 72 % против 11 %
    ('ближняя сходится', (98.5, 42.1, 52.1), 22.69, [200, 75, 90], 22.69),
    ('не сходятся обе, соседняя ненамного лучше', (50.0, 50.0, 90.0), 20.0, [100, 50, 90], 20.0),
    ('не сходятся обе, соседняя намного ближе', (50.0, 50.0, 90.0), 20.0, [200, 50, 90], -70.0)])
def test_sosednyaya_gran(nomer, telo, yaw, karta, itog):
    """Настоящие числа двух моделей mv (директор 13.12): берётся соседняя грань, обращённая к камере; где ближняя сходится или соседняя лучше меньше чем на vglub_vyigrysh — не трогаем (пересмотр к1 13.12: кушетка стояла боком при обеих мимо карточки)."""
    V = trimesh.creation.box(extents=telo).vertices @ PO._yaw(math.radians(yaw))
    k, pometka = PO.sosednyaya_gran(V, yaw, 0, karta, PO.DEFAULTS)
    assert (round((yaw + 90 * k + 180) % 360 - 180, 2), bool(pometka)) == (itog, itog != yaw), nomer


@pytest.mark.parametrize('yaw, povernut', [(-0.48, False), (9.5, False), (-9.5, False), (10.5, True), (-10.5, True)])
def test_sosednyaya_gran_anfas_ne_krutit(yaw, povernut):
    """Кресло 112923:5797944114757567751 (сырая модель 77,7×59,3×96,9 против карточки 132×75×88, фото анфас): на 90° ради карточки не поворачиваем, расхождение — брак
    по пропорциям у мерок. На фото в три четверти (отворот больше anfas_grad) соседняя грань берётся, как раньше."""
    karta = [132.0, 75.0, 88.0]
    V = trimesh.creation.box(extents=(77.7, 59.3, 96.9)).vertices @ PO._yaw(math.radians(yaw))
    k, pometka = PO.sosednyaya_gran(V, yaw, 0, karta, PO.DEFAULTS)
    assert (k != 0, 'взята соседняя' in pometka, 'пропорции не сходятся' in pometka) == (povernut, povernut, not povernut)


def test_sosednyaya_gran_bez_pereda_krutit_i_anfas():
    """Пуф 112923:9516552720674323005 (сырая 73×41,8×98,4 против карточки 88×44×66, фото анфас): переда у него нет — поворот по карточке остаётся."""
    V = trimesh.creation.box(extents=(73.0, 41.8, 98.4)).vertices @ PO._yaw(math.radians(0.1))
    assert PO.sosednyaya_gran(V, 0.1, 0, [88.0, 44.0, 66.0], PO.DEFAULTS, True)[0] != 0
    assert PO.sosednyaya_gran(V, 0.1, 0, [88.0, 44.0, 66.0], PO.DEFAULTS)[0] == 0


@pytest.mark.parametrize('rol, nuzhna', [('пуф', True), ('банкетка', True), ('столик', True), ('столик журнальный', True), ('столик кофейный', True),
                                         ('столик приставной', True), ('столик прикроватный', False), ('столик туалетный', False),
                                         ('столик компьютерный', False), ('столик письменный', False), ('тумба прикроватная', False)])
def test_simmetriya_tumbochki_ne_stolik(rol, nuzhna):
    """Советник 25: «столик» в simmetriya_roli по началу слова брал и тумбочку-столик — у неё ящик, дверца или зеркало, а коробка в плане после 180° совпадает с собой."""
    with open(os.path.join(ROOT, 'tools', 'scout', 'rules', 'forma-postanovka.json'), encoding='utf-8') as f:
        pravila = json.load(f)
    assert PO.simmetriya_nuzhna(rol, pravila) is nuzhna


def test_stolik_prikrovatnyj_korobkoj_anfas_ne_krutitsya():
    """Коробка совпадает сама с собой после 180°, но у тумбочки-столика перёд есть: анфас на соседнюю грань не крутим; у пуфа той же формы — крутим."""
    V = trimesh.creation.box(extents=(73.0, 41.8, 98.4)).vertices @ PO._yaw(math.radians(0.1))
    for rol, povernut in (('пуф', True), ('столик прикроватный', False)):
        bez_pereda = PO.simmetriya_nuzhna(rol, PO.DEFAULTS)                            # коробка симметрична — решает только тип
        assert (PO.sosednyaya_gran(V, 0.1, 0, [88.0, 44.0, 66.0], PO.DEFAULTS, bez_pereda)[0] != 0) is povernut, rol

