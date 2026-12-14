"""Кривые рейки на фасаде — пометка «глазом» (шкаф-купе 93965:14065369684880576403: волнистые рейки дверей). Рейки — краской по плоскому фасаду."""
import numpy as np
import trimesh
from PIL import Image

from tools.scout.konveyer import postanovka as PO
from tools.scout.konveyer import rejki as RK

KAR = {'role': 'шкаф-купе', 'card_cm': [160.0, 220.0, 60.0]}
SH, VY = 1600, 2200                                            # мм: пиксель текстуры = 1 мм


def _fayl(tmp_path, volna_mm=0.0, naklon=0.0, svetlyj=False):
    """Фасад 160 × 220 см: тёмный, две горизонтальные и одна вертикальная рейки 2,5 см; `volna_mm` — размах волны, `naklon` — подъём рейки (доля длины)."""
    img = np.full((VY, SH), 40, np.uint8)
    x, y = np.arange(100, 1500), np.arange(700, 1800)
    for y0 in (400, 2000):
        os_ = y0 + volna_mm * np.sin(x / 300 * 2 * np.pi) + naklon * (x - 800)
        for c, s in zip(x, np.round(os_).astype(int)):
            img[s - 12:s + 13, c] = 210
    for r, s in zip(y, np.round(800 + volna_mm * np.sin(y / 300 * 2 * np.pi)).astype(int)):
        img[r, s - 12:s + 13] = 210
    if svetlyj:
        img = 255 - img
    V = np.array([[-0.8, 0, 0], [0.8, 0, 0], [0.8, 2.2, 0], [-0.8, 2.2, 0]])
    uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)
    mat = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(img).convert('RGB'))
    m = trimesh.Trimesh(V, [[0, 1, 2], [0, 2, 3]], visual=trimesh.visual.TextureVisuals(uv=uv, material=mat), process=False)
    put = str(tmp_path / 'fasad.glb')
    m.export(put)
    return put


def test_volnistye_rejki_vidny(tmp_path):
    for svetlyj in (False, True):                              # светлые на тёмном и тёмные на светлом
        shag, tekst = RK.proverit(_fayl(tmp_path, volna_mm=8.0, svetlyj=svetlyj), KAR, PO.DEFAULTS)
        assert shag['status'] == 'ne_proshla' and shag['chisla']['krivyh'] >= 3, shag
        assert 'кривые рейки' in tekst and 'смотрит глаз' in tekst


def test_pryamye_i_naklonnye_rejki_ne_metim(tmp_path):
    for kw in ({}, {'naklon': 0.02}):
        shag, tekst = RK.proverit(_fayl(tmp_path, **kw), KAR, PO.DEFAULTS)
        assert shag['status'] == 'proshla' and shag['chisla']['reek'] >= 3 and tekst is None, (kw, shag)


def test_ne_korpus_i_bez_kraski(tmp_path):
    assert RK.proverit(_fayl(tmp_path, volna_mm=8.0), {**KAR, 'role': 'диван'}, PO.DEFAULTS) == ({'status': 'ne_primenimo'}, None)
    put = str(tmp_path / 'bez.glb')
    trimesh.creation.box(extents=(1.6, 2.2, 0.6)).export(put)
    shag, tekst = RK.proverit(put, KAR, PO.DEFAULTS)
    assert shag['status'] == 'ne_provereno' and tekst is None, shag


def test_do_kalibrovki_rejki_tolko_chislo(tmp_path, monkeypatch):
    """Порог в 1 пиксель не калиброван: кривые рейки пишутся числом, товар не останавливают (otvet-58)."""
    import types

    from tools.scout.konveyer import shag_forma as SF
    put = _fayl(tmp_path, volna_mm=8.0)
    for vklyucheno in (False, True):
        pravila = {**PO.rules(), 'rejki_reshaet_glaz': vklyucheno}
        import postanovka as PK
        monkeypatch.setattr(PK, 'rules', lambda p=pravila: p)
        zvali = []
        monkeypatch.setattr(SF, '_reshaet_glaz', lambda *a: zvali.append(a))
        rez = types.SimpleNamespace(vyhod={'glb_postavlen': put}, chisla={}, status=SF.PROSHLA)
        SF.proverka_reek(rez, KAR, None)
        assert rez.chisla['rejki']['status'] == 'ne_proshla' and bool(zvali) is vklyucheno and bool(rez.chisla.get('glazom')) is vklyucheno, (vklyucheno, rez.chisla)
    assert not PO.DEFAULTS.get('rejki_reshaet_glaz')


def test_korpusnaya_po_nachalu_roli():
    R = PO.DEFAULTS
    assert all(PO.korpusnaya(r, R) for r in ('шкаф для одежды', 'Шкаф-купе', 'тумба прикроватная', 'тв-тумба', 'пенал', 'стеллаж', 'буфет'))
    assert not any(PO.korpusnaya(r, R) for r in ('диван', 'стол', '', None))
    for rol in ('стеллаж', 'прихожая'):                                  # открытые: края полок — не нарост (овальный стеллаж 9044530246550714802)
        assert PO.vystupy(None, None, {'role': rol, 'card_cm': [100, 80, 40]}, R)[0] == {'status': 'ne_primenimo'}
