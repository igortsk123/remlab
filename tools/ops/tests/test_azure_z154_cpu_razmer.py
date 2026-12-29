"""Z171-n8: цена часа и суточный предел CPU-машины — от ФАКТИЧЕСКОГО размера ВМ (ARM), по одной таблице сторожа (`remlab_guard.CPU_RAZMERY`), не числом в скрипте.
Скрипт `tools/azure/cpu/azure_z154_cpu.py` грузится по пути с заглушками `azure_sozdat`/`azure_z154` (в Azure не ходит)."""
import importlib.util
import os
import sys
import types

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
STOROZH = os.path.join(KORNI, 'tools', 'azure', 'storozh')
sys.path.insert(0, STOROZH)
import remlab_guard as G  # noqa: E402

D8, D16, D32 = 'Standard_D8as_v5', 'Standard_D16as_v5', 'Standard_D32as_v5'


@pytest.fixture
def cpu(monkeypatch):
    vmsize = {'v': D16}
    zhurnal, ostanovki = [], []
    S = types.ModuleType('azure_sozdat')
    S.log = lambda m: zhurnal.append(m)
    S.put_resurs_prefiks = lambda: '/subscriptions/x/resourceGroups/RemLab'
    S.call = lambda metod, put, telo=None, api=None: (200, {'properties': {'hardwareProfile': {'vmSize': vmsize['v']}}}, {}) if vmsize['v'] != 'oshibka' else (500, {}, {})
    monkeypatch.setitem(sys.modules, 'azure_sozdat', S)
    monkeypatch.setitem(sys.modules, 'azure_z154', types.ModuleType('azure_z154'))
    monkeypatch.setenv('REMLAB_GUARD_DIR', STOROZH)
    spec = importlib.util.spec_from_file_location('azure_z154_cpu_pod_testom', os.path.join(KORNI, 'tools', 'azure', 'cpu', 'azure_z154_cpu.py'))
    M = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(M)
    sost = {}
    M.chitat_sost = lambda: sost
    M.pisat_sost = lambda s: None
    M.pitanie = lambda: 'VM running'
    M.adres = lambda: ''
    M.stop = lambda: ostanovki.append(1)
    return types.SimpleNamespace(M=M, vmsize=vmsize, zhurnal=zhurnal, ostanovki=ostanovki, sost=sost)


def test_razmer_chitaetsya_iz_arm(cpu):
    assert cpu.M.razmer_vm() == D16
    cpu.vmsize['v'] = D32
    assert cpu.M.razmer_vm() == D32
    cpu.vmsize['v'] = 'oshibka'
    assert cpu.M.razmer_vm() is None


def test_cena_i_predel_na_oboih_razmerah(cpu):
    assert cpu.M.cena_i_predel(D16) == (0.736, 20.0, 130.0)
    assert cpu.M.cena_i_predel(D32) == (1.472, 40.0, 260.0)
    assert cpu.M.cena_i_predel(D8) == (0.368, 10.0, 65.0)


def test_razmer_ne_prochitan_ili_neizvesten_beryom_samyj_dorogoj(cpu):
    assert cpu.M.cena_i_predel(None) == cpu.M.cena_i_predel('Standard_D64as_v5') == (1.472, 40.0, 260.0)


def test_net_tablicy_zapasnye_potolki_samogo_dorogogo(cpu, monkeypatch):
    monkeypatch.setenv('REMLAB_GUARD_DIR', '/net/takoj/papki')
    monkeypatch.setattr(cpu.M.os.path, 'isfile', lambda p: False)
    assert cpu.M.cena_i_predel(D16) == (1.472, 40.0, 260.0)
    assert any('таблица размеров не найдена' in z for z in cpu.zhurnal)


def test_prostoj_pri_predele_razmera_tolko_trevoga_ne_gasit(cpu):
    """Z182-n11 (слово владельца TG 6418–6422: cpu1 работает постоянно, при деньгах — только ❗). 1600 мин работы за сутки: D16 — 1600/60 × 0,736 + 0,6 = 20,2 ≥ 20 → ❗ в журнал,
    НО машину не гасим; D32 — 39,9 < 40 → тихо. Предел по-прежнему по размеру (раньше при ≥ предела вызывался stop())."""
    import datetime
    for razmer, trevoga in ((D16, True), (D32, False), (D8, True)):
        cpu.vmsize['v'] = razmer
        cpu.ostanovki.clear()
        cpu.zhurnal.clear()
        cpu.sost.clear()
        cpu.sost.update(den=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d'), minut=1595)       # +5 в prostoj() → 1600
        cpu.M.prostoj()
        assert cpu.ostanovki == [], razmer                                       # ни при каком размере не гасит по деньгам
        assert any(z.startswith('❗ прикидка трат за сутки') and 'НЕ гашу' in z for z in cpu.zhurnal) is trevoga, razmer


def test_prostoj_potolok_ne_gasit_dazhe_bez_zashchity_do(cpu, tmp_path, monkeypatch):
    """Защита «не гасить до» (cpu-z154-ne-gasit-do.txt) больше не нужна для потолка: он не гасит вовсе; файл влияет только на простой."""
    import datetime
    monkeypatch.setattr(cpu.M, 'NE_GASIT_PUT', str(tmp_path / 'net-takogo.txt'))
    cpu.vmsize['v'] = D16
    cpu.sost.clear()
    cpu.sost.update(den=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d'), minut=3000)
    cpu.M.prostoj()
    assert cpu.ostanovki == []


def test_prostoj_razmer_ne_prochitan_beryot_dorogoj_i_pishet_v_zhurnal(cpu):
    cpu.vmsize['v'] = 'oshibka'
    cpu.sost.clear()
    cpu.M.prostoj()
    assert any('размер машины не прочитан' in z for z in cpu.zhurnal)
