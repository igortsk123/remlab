"""Решение директора «форма годна — красить» в воротах к3 (T-20261212-18, совет 333): `--dop k3_forma_godna {номер: sha_glb}` — только на тот самый файл формы."""
from __future__ import annotations

import os
import re
import json
import types

import pytest

pytest.importorskip('numpy')
pytest.importorskip('trimesh')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_gen_k3 as S  # noqa: E402

NOMER = 'd:1'


def _ktx(godna=None, **dop):
    if godna:
        dop['k3_forma_godna'] = {NOMER: godna}
    return types.SimpleNamespace(dop=dop)


def _forma(tmp_path, iou):
    p = tmp_path / 'forma.glb'
    p.write_bytes(b'forma')
    with open(str(p) + '.poza.json', 'w', encoding='utf-8') as f:
        json.dump({'az': 0, 'el': 0, 'iou': iou, 'iou_rovno': iou, 'fov_kadra': 40, 'iou_bez_perspektivy': iou}, f)
    return str(p)


def _tovar(tmp_path):
    (tmp_path / 'rgba.png').write_bytes(b'rgba')
    (tmp_path / 'inputs.json').write_text(json.dumps({NOMER: {}}), encoding='utf-8')
    return types.SimpleNamespace(nomer=NOMER, papka=None, popytka=None, fayl=lambda imya: str(tmp_path / 'rgba.png'),
                                 novyj_put=lambda imya: str(tmp_path / 'out' / f'{imya}.glb'))


@pytest.fixture(autouse=True)
def bez_modeli(monkeypatch):
    monkeypatch.setattr(S.PUT, 'popytka_tovara', lambda t: {'seed': 0, 'foto': 0})
    monkeypatch.setattr(S, '_brak_s_modelyu', lambda x: 'brak')
    monkeypatch.setattr(S, '_po_staroj_merke', lambda x: None)


def test_bez_resheniya_kluch_tovara_prezhnij(tmp_path):
    t = _tovar(tmp_path)
    assert set(S.vneshnij_vhod(t, _ktx())) == {'sha', 'forma'}
    assert S.vneshnij_vhod(t, _ktx('a' * 16))['godna'] == 'a' * 16


def test_brak_po_merke_snimaet_tolko_tot_zhe_sha(tmp_path):
    forma = _forma(tmp_path, iou=0.5)
    sha = K.sha_fayla(forma)
    t = _tovar(tmp_path)
    dop = {'k3_forma': {NOMER: forma}, 'vyrezki': str(tmp_path)}
    assert S._podgotovit(t, _ktx(**dop)) == 'brak'
    assert S._podgotovit(t, _ktx('0' * 64, **dop)) == 'brak'
    assert S._podgotovit(t, _ktx(sha[:8], **dop)) == 'brak'          # коротко — не решение
    for godna in (sha, sha[:12]):
        x = S._podgotovit(t, _ktx(godna, **dop))
        assert x['godna'] and x['forma'] == forma and x['row'] == {}, x


def test_godnaya_po_merke_bez_resheniya_kak_ranshe(tmp_path):
    forma = _forma(tmp_path, iou=0.99)
    x = S._podgotovit(_tovar(tmp_path), _ktx(k3_forma={NOMER: forma}, vyrezki=str(tmp_path)))
    assert not x['godna'] and x['forma'] == forma


def test_v_komnatu_pishet_kto_reshil(tmp_path, monkeypatch):
    forma = _forma(tmp_path, iou=0.5)

    def v_komnatu(pokr, forma_, dst):
        with open(dst, 'wb') as f:
            f.write(b'glb')
        return {'ok': True, 'nevyazka': 0.0}

    monkeypatch.setattr(S.Z, 'v_komnatu', v_komnatu)
    x = {'tovar': _tovar(tmp_path), 'forma': forma, 'pokr': forma, 'dollary': 0.01}
    assert S._v_komnatu(x) == 'brak'
    r = S._v_komnatu({**x, 'godna': True})
    assert r.status == 'proshla' and r.chisla['reshil'].startswith('решил директор') and 'IoU' in r.chisla['reshil']


def test_vorker_prinimaet_formu_k3_v_zaprose():
    """Форма к3 до 42 МБ уходит на покраску в base64 (≈56 МБ): при пределе 40 МБ воркер отвечал 413 и рвал связь (Clore, 13.12)."""
    put = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'salad', 'trellis', 'worker_trellis.py')
    with open(put, encoding='utf-8') as f:
        mb = int(re.search(r'^MAX_BODY = (\d+) \* 2 \*\* 20', f.read(), re.M)[1])
    assert mb >= 96
