"""Наклонённая по главной плоскости модель «годной» не выходит; ровная и мягкая — не трогаются; принятая человеком — годна."""
import math
import os
import sys
import types

import pytest
import trimesh

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE))):
    sys.path.insert(0, p)

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import reshenie_cheloveka as RC  # noqa: E402
from tools.scout.konveyer import shag_forma as F  # noqa: E402


def stol(tmp_path, grad):
    m = trimesh.creation.box(extents=(1.0, 0.06, 0.6))
    m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(grad), (0, 0, 1)))
    put = str(tmp_path / 'glb_forma.glb')
    m.export(put)
    return put


@pytest.mark.parametrize('rol, grad, status', [('Журнальный стол', 12, 'ne_proshla'), ('Журнальный стол', 0, F.PROSHLA), ('Подушка', 12, F.PROSHLA)])
def test_proverka_naklona(tmp_path, rol, grad, status):
    rez = K.Rezultat(status=F.PROSHLA, chisla={}, vyhod={'glb_forma': stol(tmp_path, grad)})
    F.proverka_naklona(rez, {'role': rol, 'name': ''}, types.SimpleNamespace(postavlen_pri_neproverennom=True), status_glazom='ne_proshla')
    assert rez.status == status, rez.chisla
    assert ('решает глаз' in rez.prichina) == (status != F.PROSHLA)


@pytest.mark.parametrize('vid, status', [('ok', F.PROSHLA), ('brak', 'ne_proshla'), (None, 'ne_proshla')])
def test_reshenie_cheloveka_glavnee(tmp_path, monkeypatch, vid, status):
    monkeypatch.setattr(RC, 'naiti', lambda *a, **k: vid and {'vid': vid, 'kto': 'директор', 'pochemu': 'как на фото', 'stroka': {}})
    rez = K.Rezultat(status='ne_proshla', prichina='пропорции', chisla={}, vyhod={'glb_forma': stol(tmp_path, 0)})
    F.po_resheniyu_cheloveka(rez, types.SimpleNamespace(fayly={}, nomer='1:2'), types.SimpleNamespace(dop={'put_shagov': 'shagi-k2.json'}))
    assert rez.status == status and 'пропорции' in rez.prichina


@pytest.mark.parametrize('pri_neproverennom', [True, False])
def test_reshaet_glaz_ne_lomaet_dogovor_i_pri_platnom_shage_za_formoj(tmp_path, pri_neproverennom):
    # к3/к4 (за формой платный шаг): прошедшая форма с наклоном уходит на глаз — файл обязан стать glb_postavlen, его вход у платных шагов отсекает run._bez_postavlen
    put = stol(tmp_path, 12)
    rez = K.Rezultat(status=F.PROSHLA, chisla={}, vyhod={'glb_forma': put})
    tovar = types.SimpleNamespace(postavlen_pri_neproverennom=pri_neproverennom, novyj_put=lambda imya: str(tmp_path / f'{imya}.glb'))
    F.proverka_naklona(rez, {'role': 'Журнальный стол', 'name': ''}, tovar)
    assert rez.status == 'ne_provereno' and list(rez.vyhod) == ['glb_postavlen'] and os.path.isfile(rez.vyhod['glb_postavlen'])
    assert set(rez.vyhod) <= set(K.MOZHNO_BEZ_PROVERKI)
