"""T-20261213-salad-prov: точка вызова в run.py — слот не дали за N мин, оставшиеся товары шага одной пачкой уходят на Salad; что не посчитано — дома, как раньше.
    python3 tools/scout/konveyer/tests/test_run_na_salad.py          (или pytest)"""
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_run_na_salad')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pamyat as PM  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402
from tools.scout.konveyer import shag_salad as SL  # noqa: E402

N1 = '112923:10588882839817258224'
N2 = '99272:10883900372479286161'


def test_slot_ne_dali_pachka_na_salad_i_doschet_doma(tmp_path, monkeypatch):
    monkeypatch.delenv('KONVEYER_PAMYAT', raising=False)                              # conftest выключает слоты в тестах — тут они нужны
    doma, zhdali, pachki = [], [], []
    mod = types.ModuleType('x_cvet_proba')

    def run(tovar, kontekst):
        doma.append(tovar.nomer)
        os.makedirs(tovar.papka, exist_ok=True)
        out = tovar.novyj_put('glb')
        with open(out, 'w', encoding='utf-8') as f:
            f.write('дома')
        return K.Rezultat('proshla', vyhod={'glb': out})
    mod.run = run
    monkeypatch.setitem(sys.modules, 'x_cvet_proba', mod)
    monkeypatch.setattr(PM.Slot, 'vzyat', lambda self: zhdali.append(self.zhdat_s) or ('занято' if self.zhdat_s == 7 else ''))
    monkeypatch.setattr(PM, 'v_processe', lambda *a: None)
    monkeypatch.setattr(SL, 'nastrojka', lambda rs, k: {'zhdat_slota_s': 7})

    def paket(imya, rs, tovary, kontekst, n, nomera=(), log=print):
        pachki.append([t.nomer for t in tovary])
        os.makedirs(tovary[0].papka, exist_ok=True)
        out = tovary[0].novyj_put('glb')
        with open(out, 'w', encoding='utf-8') as f:
            f.write('salad')
        return {N1: K.Rezultat('proshla', vyhod={'glb': out}, dollary=0.02), N2: None}
    monkeypatch.setattr(SL, 'paket', paket)
    cfg = {'poryadok': ['cvet'], 'obyazatelnye': ['cvet'], 'shagi': {'cvet': {'modul': 'x_cvet_proba', 'vhod': [], 'pamyat_gb': 2.0, 'versiya': '1'}}}
    kontekst = K.Kontekst(papka_progona=str(tmp_path), dop={'chistka': False, 'peredelka': False})
    R.vypolnit_tovary([N1, N2], kontekst, cfg, log=lambda *a: None)
    assert pachki == [[N1, N2]] and doma == [N2]                                      # первый посчитан на Salad, второй — дома
    assert zhdali == [7, None], zhdali                                                # сперва короткое ожидание, для досчёта — обычное
    assert kontekst.potracheno == pytest.approx(0.02)
    with open(os.path.join(K.papka_tovara(str(tmp_path), N1), 'glb.glb'), encoding='utf-8') as f:
        assert f.read() == 'salad'


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))
