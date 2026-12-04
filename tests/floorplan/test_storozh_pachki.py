"""Сторож пачки (T-20261204-33, владелец TG 4982–4986): 49 разных листов локально идут, 50-й — отказ с подсказкой про Salad; в Salad и в живом /try не мешает.
Листы — синтетика (картинки 8×8), счётчик каждого теста — в своей папке."""
import json
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
FP = ROOT / 'tools' / 'floorplan'
sys.path[:0] = [str(FP / 'etazhi'), str(FP)]
import storozh_pachki as SP  # noqa: E402


@pytest.fixture(autouse=True)
def svoj_schetchik(tmp_path, monkeypatch):
    monkeypatch.setattr(SP, 'PAPKA', str(tmp_path / 'pachka'))
    monkeypatch.setattr(SP, '_svoi', set())


def list_(n: int):
    g = np.zeros((8, 8), np.uint8)
    g.flat[0], g.flat[1] = n % 256, n // 256
    return g


def idut(n: int, etap: str = 'a', s: int = 0):
    for i in range(s, s + n):
        SP.list_idet(list_(i), etap)


def test_49_idut_50j_otkaz_s_podskazkoj():
    idut(49)
    idut(49)                                              # те же листы (варианты прогона) — не новые
    with pytest.raises(SP.TolkoSaladStop) as e:
        SP.list_idet(list_(49), 'a')
    tekst = str(e.value)
    assert 'только Salad' in tekst and 'tools/ops/salad_recount.py' in tekst
    with pytest.raises(SP.TolkoSaladStop):                # отказанный лист не записан — и дальше каждый новый отказ
        SP.list_idet(list_(77), 'a')
    SP.list_idet(list_(3), 'a')


def test_etapy_schitayutsya_otdelno():
    idut(49, 'podtyanut')
    idut(49, 'okna', s=100)
    with pytest.raises(SP.TolkoSaladStop):
        SP.list_idet(list_(500), 'okna')


def test_otkaz_ne_exception_chtoby_neobyazatelnyj_shag_ne_glotal():
    assert not issubclass(SP.TolkoSaladStop, Exception) and issubclass(SP.TolkoSalad, Exception)


DOCH = """
import sys, numpy as np
sys.path.insert(0, sys.argv[1])
import storozh_pachki as SP
SP.PAPKA = sys.argv[2]
for i in range(int(sys.argv[3]), int(sys.argv[3]) + int(sys.argv[4])):
    g = np.full((4, 4), i % 256, np.uint8)
    SP.list_idet(g, 'a')
    print(i, flush=True)
"""

PUL = """
import multiprocessing as mp, sys, numpy as np
sys.path.insert(0, sys.argv[1])
import storozh_pachki as SP
SP.PAPKA = sys.argv[2]

def odin(i):
    try:
        SP.list_idet(np.full((4, 4), i, np.uint8), 'a')
        return 'ok'
    except SP.TolkoSalad as e:
        return 'salad' if 'salad_recount.py' in str(e) else str(e)

if __name__ == '__main__':
    with mp.get_context('fork').Pool(4) as pool:
        r = pool.map(odin, range(60))
    print(r.count('ok'), r.count('salad'))
"""


def pusk(kod: str, *args, tmp_path: Path):
    f = tmp_path / 'doch.py'
    f.write_text(kod, encoding='utf-8')
    return subprocess.run([sys.executable, '-B', str(f), str(FP / 'etazhi'), SP.PAPKA, *map(str, args)], capture_output=True, text=True, timeout=120)


def test_odin_zapusk_dva_processa_odin_schet(tmp_path):
    a = pusk(DOCH, 0, 30, tmp_path=tmp_path)
    b = pusk(DOCH, 100, 30, tmp_path=tmp_path)            # второй процесс того же запуска продолжает счёт: 30 + 19, дальше отказ
    assert a.returncode == 0 and len(a.stdout.split()) == 30
    assert b.returncode == 1 and len(b.stdout.split()) == 19 and 'только Salad' in b.stderr


def test_pul_ne_visnet_i_schet_obshij(tmp_path):
    r = pusk(PUL, tmp_path=tmp_path)
    assert r.returncode == 0, r.stderr[-800:]
    assert r.stdout.split() == ['49', '11']


def komandy(monkeypatch, pervyj: list):
    monkeypatch.setattr(SP, '_komanda', lambda pid: pervyj if pid == 1 else ['python', '-u', '-c', 'exec(os.environ["KIT_WORKER_Z"])'])


def test_v_vorkere_salad_60_listov(monkeypatch):
    komandy(monkeypatch, ['python', '-u', '-c', 'KIT_WORKER_Z'])
    assert SP.v_salad()
    idut(60)


@pytest.mark.parametrize('pervyj', [['/usr/lib/systemd/systemd', '--system'], ['/sbin/init']])
def test_na_nashej_mashine_priznak_salad_ne_vystavit(monkeypatch, pervyj):
    komandy(monkeypatch, pervyj)                          # даже если в команде предка есть KIT_WORKER_Z
    monkeypatch.setenv('KIT_WORKER_Z', 'x')
    monkeypatch.setenv('RECOUNT_ROOT', '/x')
    assert not SP.v_salad()
    with pytest.raises(SP.TolkoSaladStop):
        idut(50)


def test_zhivoj_try_ne_zadet(monkeypatch):
    prezhnij = SP._chitat
    cg = '0::/user.slice/user-1000.slice/user@1000.service/app.slice/remlab-trial-worker.service\n'
    monkeypatch.setattr(SP, '_chitat', lambda p: cg if p == '/proc/self/cgroup' else prezhnij(p))
    assert SP.zhivoj_try()
    idut(60)                                              # служба живёт долго и считает задание за заданием
    monkeypatch.setattr(SP, '_chitat', lambda p: cg.replace('remlab-trial-worker.service', 'tmux-spawn-1.scope') if p == '/proc/self/cgroup' else prezhnij(p))
    assert not SP.zhivoj_try()


@pytest.mark.parametrize('cepochka,ozhid', [
    # (pid, имя, терминал, команда) от себя вверх; ожидаемый корень
    ([(50, 'python', 0, ['python', 'x.py']), (40, 'bash', 0, ['bash', 'obshchaya.sh']), (30, 'bash', 0, ['/bin/bash', '-c', 'source s; ...']), (20, 'claude', 0, ['claude'])], 30),
    ([(50, 'python', 5, ['python', 'x.py']), (40, 'bash', 5, ['bash', 'obshchaya.sh']), (30, 'bash', 5, ['-bash']), (20, 'sshd', 0, ['sshd'])], 40),
    ([(50, 'python', 0, ['python', 'x.py']), (40, 'sh', 0, ['/bin/sh', '-c', 'cd x && python x.py']), (20, 'cron', 0, ['/usr/sbin/CRON'])], 40),
    ([(50, 'python', 5, ['python', 'x.py']), (20, 'tmux: server', 0, ['tmux'])], 50),
])
def test_koren_zapuska(monkeypatch, cepochka, ozhid):
    st, cmd = {}, {}
    for j, (pid, imya, tty, komanda) in enumerate(cepochka):
        vyshe = cepochka[j + 1][0] if j + 1 < len(cepochka) else 0
        st[pid], cmd[pid] = (imya, vyshe, tty, f't{pid}'), komanda
    monkeypatch.setattr(SP, '_komanda', lambda pid: cmd.get(pid, []))
    assert SP.koren(50, stat=st.get) == f'{ozhid}-t{ozhid}'


def test_stoit_v_podtyazhke_i_v_oknah(monkeypatch):
    import okna_tipovye as OT
    import podtyazhka as PT
    monkeypatch.setattr(SP, 'PREDEL', 3)
    for i in range(2):
        PT.ink_dt(np.full((16, 16), 200 + i, np.uint8))
    with pytest.raises(SP.TolkoSaladStop):
        PT.ink_dt(np.full((16, 16), 202, np.uint8))
    monkeypatch.setattr(SP, 'PREDEL', 1)
    with pytest.raises(SP.TolkoSaladStop):
        OT.primenit({}, list_(1), {})


def test_shag_ne_glotaet_otkaz_v_pule(monkeypatch, tmp_path):
    import cv2
    import okna_tipovye as OT
    import try_etazhi as TE

    def otkaz(*a, **k):
        raise SP.TolkoSalad('только Salad')
    monkeypatch.setattr(OT, 'primenit', otkaz)
    cv2.imwrite(str(tmp_path / 'sheet.png'), np.zeros((20, 20), np.uint8))
    (tmp_path / 'plan-clean.json').write_text(json.dumps({'levels': []}), encoding='utf-8')
    (tmp_path / 'fit.json').write_text(json.dumps({'scale_px_per_unit_cm': 1.0}), encoding='utf-8')
    ctx = types.SimpleNamespace(wd=tmp_path, sheet=tmp_path / 'sheet.png')
    with pytest.raises(SP.TolkoSalad):
        TE.okna_po_ryadu(ctx, {'plan': str(tmp_path / 'plan-clean.json'), 'fit': str(tmp_path / 'fit.json')}, None, {'enabled': True})


def test_imya_zhivoj_sluzhby_kak_fajl_yunita():
    yunity = [p.name for p in sorted((FP / 'systemd').glob('*.service')) if 'tools/floorplan/worker.py' in p.read_text(encoding='utf-8')]
    assert yunity == list(SP.ZHIVYE_SLUZHBY)
    assert Path(SP.YUNIT_ZHIVOGO_TRY) == FP / 'systemd' / SP.ZHIVYE_SLUZHBY[0]


@pytest.mark.parametrize('zhivoj,salad,ozhid', [(True, False, 'живой /try — не считаю'), (False, True, 'Salad — не считаю'), (False, False, 'считаю, запуск ')])
def test_odna_stroka_zhurnala_na_process(monkeypatch, capsys, zhivoj, salad, ozhid):
    monkeypatch.setattr(SP, '_skazal_pid', None)
    monkeypatch.setattr(SP, 'zhivoj_try', lambda: zhivoj)
    monkeypatch.setattr(SP, 'v_salad', lambda: salad)
    idut(3)
    err = capsys.readouterr().err
    assert err.count('сторож пачки: ') == 1 and f'сторож пачки: {ozhid}' in err
    if not zhivoj and not salad:
        assert SP.koren() in err
