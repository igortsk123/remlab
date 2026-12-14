"""Явный `--potolok` доходит до драйвера Clore остатком потолка папки; без ключа драйвер потолка не получает (TG 6165 / TG 2671)."""
import os

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R


def test_yavnyj_potolok_uhodit_v_sredu_ostatkom(tmp_path, monkeypatch):
    monkeypatch.delenv('CLORE_POTOLOK_SERII', raising=False)
    monkeypatch.setattr(R, 'potracheno_v_papke', lambda p: 0.05)
    monkeypatch.setattr(R, 'potracheno_clore_v_papke', lambda p: 0.10)
    with R.potolok_clore_v_srede(K.Kontekst(papka_progona=str(tmp_path), potolok=0.4, potolok_serii=0.4)):
        assert os.environ['CLORE_POTOLOK_SERII'] == '0.250'
    assert 'CLORE_POTOLOK_SERII' not in os.environ


def test_bez_klyucha_potolka_net(tmp_path, monkeypatch):
    monkeypatch.delenv('CLORE_POTOLOK_SERII', raising=False)
    with R.potolok_clore_v_srede(K.Kontekst(papka_progona=str(tmp_path), potolok=15.0)):
        assert 'CLORE_POTOLOK_SERII' not in os.environ
