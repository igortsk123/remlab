"""Явный `--potolok` доходит до драйвера Clore остатком потолка папки; без ключа драйвер потолка не получает (TG 6165 / TG 2671)."""
import os
import sys

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import pamyat as PM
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


def _vidit_drajver(tmp_path) -> str:
    log = tmp_path / 'env.txt'
    with open(log, 'w') as f:
        PM.zapustit([sys.executable, '-c', "import os; print(os.environ.get('CLORE_POTOLOK_SERII'))"], stdout=f, env=dict(os.environ, CLORE_POTOLOK_SERII='9.000'))
    return log.read_text().strip()


def test_ostatok_svezhij_na_kazhdom_zapuske(tmp_path, monkeypatch):
    monkeypatch.delenv('CLORE_POTOLOK_SERII', raising=False)
    trata = {'salad': 0.05}
    monkeypatch.setattr(R, 'potracheno_v_papke', lambda p: trata['salad'])
    monkeypatch.setattr(R, 'potracheno_clore_v_papke', lambda p: 0.0)
    with R.potolok_clore_v_srede(K.Kontekst(papka_progona=str(tmp_path), potolok=1.0, potolok_serii=1.0)):
        assert _vidit_drajver(tmp_path) == '0.950'
        with open(os.environ['CLORE_POTOLOK_ZHURNAL'], 'a') as f:      # машина отработала, паспорта ещё не переписаны
            f.write('0.300\n')
        assert _vidit_drajver(tmp_path) == '0.650'
        trata['salad'] = 0.50                                           # паспорта переписаны — берётся большее, без двойного счёта
        assert _vidit_drajver(tmp_path) == '0.500'
    assert PM.PERED_ZAPUSKOM == [] and 'CLORE_POTOLOK_ZHURNAL' not in os.environ
