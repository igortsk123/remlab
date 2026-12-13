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
    assert SF.run(tovar, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='t')).vyhod == {}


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
    ('не сходятся обе', (50.0, 50.0, 90.0), 20.0, [200, 50, 90], 20.0)])
def test_sosednyaya_gran(nomer, telo, yaw, karta, itog):
    """Настоящие числа двух моделей mv (директор 13.12): берётся соседняя грань, обращённая к камере; где ближняя сходится или не сходятся обе — не трогаем."""
    V = trimesh.creation.box(extents=telo).vertices @ PO._yaw(math.radians(yaw))
    k, pometka, spor = PO.sosednyaya_gran(V, yaw, 0, karta, PO.DEFAULTS)
    assert (round((yaw + 90 * k + 180) % 360 - 180, 2), bool(pometka), spor) == (itog, itog != yaw, False), nomer


def test_sosednyaya_gran_kamera_smotrela_na_bokovinu():
    V = trimesh.creation.box(extents=(42.0, 33.0, 90.0)).vertices @ PO._yaw(math.radians(1.0))
    assert PO.sosednyaya_gran(V, 1.0, 0, [212, 82, 105], PO.DEFAULTS)[2] is True
