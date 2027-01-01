"""Z3949 · бюджет CPU cpu1 (na_azure_byudzhet.py): оценка стоимости, классы, очередь FIFO, возврат бюджета, чистка умерших, интеграция с azure_run.
Ожидания — событиями и таймаутами-потолками, а не по времени (cpu1 под нагрузкой)."""
import importlib.util
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.join(HERE, '..')
sys.path.insert(0, OPS)
import na_azure_byudzhet as B  # noqa: E402

POTOLOK = 60        # с: потолок ожидания события, не пауза


@pytest.fixture(autouse=True)
def sreda(tmp_path, monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET', str(tmp_path / 'byudzhet'))
    monkeypatch.setenv('NA_AZURE_ZHURNAL', str(tmp_path / 'zhurnal.jsonl'))
    monkeypatch.setenv('NA_AZURE_POLL_S', '0.02')
    monkeypatch.setenv('NA_AZURE_MSG_S', '0.05')
    monkeypatch.setenv('NA_AZURE_ZAEM', '0')                    # тесты Z3949 — про жёсткие пулы; заём (Z4243) — в test_na_azure_byudzhet_zaem.py
    for k in ('NA_AZURE_CPU', 'NA_AZURE_KLASS', 'NA_AZURE_PREPUSH', 'NA_AZURE_BEZ_BYUDZHETA', 'NA_AZURE_WAIT',
              'NA_AZURE_BYUDZHET_PREPUSH', 'NA_AZURE_BYUDZHET_PRIEMKA', 'NA_AZURE_BYUDZHET_REZERV'):
        monkeypatch.delenv(k, raising=False)
    yield


def zhurnal(tmp_path):
    p = tmp_path / 'zhurnal.jsonl'
    return [json.loads(ln) for ln in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


# ---------- бюджеты и классы ----------

def test_byudzhety_po_umolchaniyu_rezerv_32_summa_80_potolok_60():
    """директор 01.01 15:40: резерв 32 по умолчанию В КОДЕ (окна зовут azure_run.py без обёртки na-azure); пулы 80 > 64 ядер — общий предел 60 держит potolok()"""
    assert [B.byudzhet(p) for p in B.PULY] == [32, 16, 32] and sum(B.byudzhet(p) for p in B.PULY) == 80
    assert B.potolok() == 60


def test_byudzhet_iz_env(monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '6')
    assert B.byudzhet('rezerv') == 6
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', 'abc')
    assert B.byudzhet('rezerv') == 32


@pytest.mark.parametrize('okno,cmd,prepush,ozhid', [
    ('c1', 'bash tools/hooks/prepush.sh', False, 'prepush'),
    ('r7', 'pytest x.py', True, 'prepush'),
    ('priemka-1', 'pytest x.py', False, 'priemka'),
    ('r7', 'python tools/ops/mutanty_z1.py', False, 'priemka'),
    ('r7', 'pytest tools/ops/tests/test_a_mut.py', False, 'priemka'),
    ('r7', 'pytest x.py', False, 'rezerv'),
    ('c1', 'pnpm test', False, 'rezerv'),
])
def test_klass(okno, cmd, prepush, ozhid):
    assert B.klass(okno, cmd, prepush) == ozhid


def test_klass_env(monkeypatch):
    monkeypatch.setenv('NA_AZURE_KLASS', 'priemka')
    assert B.klass('r7', 'pytest x') == 'priemka'
    monkeypatch.setenv('NA_AZURE_PREPUSH', '1')
    assert B.klass('r7', 'pytest x') == 'prepush'


# ---------- стоимость ----------

@pytest.mark.parametrize('cmd,pul,cpu', [
    ('pytest tools/ops/tests/test_a.py -q', 'rezerv', 2),
    ('pytest -n 8 tests', 'prepush', 8),
    ('pytest -n8 tests', 'prepush', 8),
    ('pytest --numprocesses=6 tests', 'rezerv', 6),
    ('pytest --numprocesses 6 tests', 'rezerv', 6),
    ('pytest -n auto tests', 'rezerv', 32),          # auto — весь пул класса (env потом режет до стоимости)
    ('pytest -n 64 tests', 'rezerv', 32),            # больше бюджета класса не бывает: иначе не стартует никогда
    ('/home/remlab/venvs/scout/bin/python -m pytest -n 4 x', 'rezerv', 4),
    ('timeout -k 10s 600s pytest -n 4 x', 'rezerv', 4),
    ('vitest run', 'rezerv', 8),
    ('vitest run --maxWorkers=3', 'rezerv', 3),
    ('pnpm vitest run --maxWorkers 5', 'rezerv', 5),
    ('pnpm test', 'rezerv', 8),
    ('pnpm run e2e', 'rezerv', 8),
    ('pnpm exec playwright test', 'rezerv', 4),
    ('pnpm exec playwright test --workers=2', 'rezerv', 2),
    ('pnpm typecheck', 'rezerv', 2),
    ('pnpm build', 'rezerv', 4),
    ('pnpm lint', 'rezerv', 2),
    ('ruff check .', 'rezerv', 2),
    ('git status', 'rezerv', 2),                      # понятной тяжести нет — по умолчанию
    ('bash -c "pytest -n 6 a"', 'rezerv', 6),
    ("bash -c 'pytest -n 3 a && pnpm test'", 'rezerv', 8),
    ('cd x && bash -c "pytest -n 5 a; pytest -n 2 b"', 'rezerv', 5),
    ('pytest -n 3 a && pnpm test', 'rezerv', 8),      # составное — максимум (части идут по очереди)
    ('pytest -n 3 a && pytest -n 5 b; pnpm typecheck', 'rezerv', 5),
    ('bash tools/hooks/prepush.sh', 'prepush', 32),   # prepush без понятной стоимости — весь пул
    ('pytest -n 8 a', 'prepush', 8),
])
def test_otsenit(cmd, pul, cpu):
    assert B.otsenit(cmd, pul)[0] == cpu


def test_otsenit_yavno(monkeypatch):
    monkeypatch.setenv('NA_AZURE_CPU', '5')
    assert B.otsenit('pytest -n 12 a', 'rezerv') == (5, 'NA_AZURE_CPU')
    monkeypatch.setenv('NA_AZURE_CPU', '99')
    assert B.otsenit('x', 'priemka')[0] == 16


def test_otsenit_kriv_kavychki():
    assert B.otsenit("pytest -n 3 'a", 'rezerv')[0] == 3


def test_prefiks_env_rezhet_vnutrennie_puly():
    p = B.prefiks_env(6)
    assert p.startswith('export ') and p.endswith('; ')
    for imya in ('PYTEST_XDIST_AUTO_NUM_WORKERS', 'VITEST_MAX_WORKERS', 'VITEST_MAX_THREADS', 'OMP_NUM_THREADS'):
        assert f'{imya}=6' in p
    out = subprocess.run(['bash', '-c', p + 'echo $PYTEST_XDIST_AUTO_NUM_WORKERS $VITEST_MAX_WORKERS'], capture_output=True, text=True).stdout.split()
    assert out == ['6', '6']


# ---------- очередь и бюджет ----------

def _vzyat_v_potoke(okno, pul, cpu, rez, gotov, zhdat=POTOLOK):
    def rabota():
        rez.append(B.vzyat(okno, 'cmd', pul, cpu, zhdat, vyvod=open(os.devnull, 'w')))
        gotov.set()
    t = threading.Thread(target=rabota, daemon=True)
    t.start()
    return t


def _zhdet(pul, n, potolok=POTOLOK):
    """ждём, пока в очереди класса окажется n билетов"""
    t0 = time.time()
    while time.time() - t0 < potolok:
        if len(B._bilety(pul)) >= n:
            return
        time.sleep(0.01)
    raise AssertionError('билеты не появились')


def test_svobodno_beryotsya_srazu_i_otpuskaetsya(monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '4')
    d = B.vzyat('o1', 'c', 'rezerv', 3, 5)
    assert d and B.ispolzovano('rezerv') == 3
    d.otpustit()
    assert B.ispolzovano('rezerv') == 0 and not os.listdir(os.path.join(B.papka(), 'zanyato'))


def test_sverh_byudzhet_zhdet_i_beryotsya_posle_osvobozhdeniya(monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '4')
    a = B.vzyat('o1', 'a', 'rezerv', 3, 5)
    rez, gotov = [], threading.Event()
    t = _vzyat_v_potoke('o2', 'rezerv', 2, rez, gotov)
    _zhdet('rezerv', 1)
    assert not gotov.wait(0.3) and B.ispolzovano('rezerv') == 3          # 3+2 > 4 — не стартовал
    a.otpustit()
    assert gotov.wait(POTOLOK) and rez[0] is not None and B.ispolzovano('rezerv') == 2
    assert rez[0].ozhidanie_s > 0 and rez[0].zanyato_pri_vhode == 3
    rez[0].otpustit()
    t.join(POTOLOK)


def test_vmeste_pomeshchayutsya(monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '6')
    a = B.vzyat('o1', 'a', 'rezerv', 3, 5)
    b = B.vzyat('o2', 'b', 'rezerv', 3, 5)
    assert a and b and B.ispolzovano('rezerv') == 6
    a.otpustit(), b.otpustit()


def test_fifo_bolshoj_v_nachale_ne_propuskaet_malenkogo(monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '4')
    a = B.vzyat('o1', 'a', 'rezerv', 3, 5)
    rb, gb = [], threading.Event()
    tb = _vzyat_v_potoke('o2', 'rezerv', 4, rb, gb)        # большой встал первым
    _zhdet('rezerv', 1)
    rc, gc = [], threading.Event()
    tc = _vzyat_v_potoke('o3', 'rezerv', 1, rc, gc)        # маленький влезал бы (3+1 ≤ 4), но он позже большого
    _zhdet('rezerv', 2)
    assert not gc.wait(0.3) and not gb.wait(0.05)
    a.otpustit()
    assert gb.wait(POTOLOK) and B.ispolzovano('rezerv') == 4 and not gc.is_set()
    rb[0].otpustit()
    assert gc.wait(POTOLOK)
    rc[0].otpustit()
    tb.join(POTOLOK), tc.join(POTOLOK)


def test_klassy_nezavisimy(monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_PREPUSH', '2')
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '2')
    p = B.vzyat('c1', 'p', 'prepush', 2, 5)
    r = B.vzyat('o1', 'r', 'rezerv', 2, 5)                  # prepush занял весь свой пул — резерв не трогает
    assert p and r
    p.otpustit(), r.otpustit()


def test_nedozhdalis_vozvrashaet_None(monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '2')
    a = B.vzyat('o1', 'a', 'rezerv', 2, 5)
    assert B.vzyat('o2', 'b', 'rezerv', 1, 0.2, vyvod=open(os.devnull, 'w')) is None
    assert B._bilety('rezerv') == []                         # билет убран
    a.otpustit()


def test_umershij_derzhatel_osvobozhdaet_byudzhet(monkeypatch, tmp_path):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '2')
    kod = ("import sys; sys.path.insert(0, %r); import na_azure_byudzhet as B; "
           "d = B.vzyat('dead', 'x', 'rezerv', 2, 10); print('taken', flush=True); import time; time.sleep(120)") % OPS
    p = subprocess.Popen([sys.executable, '-c', kod], stdout=subprocess.PIPE, text=True, env=os.environ.copy())
    assert p.stdout.readline().strip() == 'taken'
    assert B.ispolzovano('rezerv') == 2
    rez, gotov = [], threading.Event()
    t = _vzyat_v_potoke('o2', 'rezerv', 2, rez, gotov)
    _zhdet('rezerv', 1)
    assert not gotov.wait(0.3)
    p.send_signal(signal.SIGKILL)                            # умер без уборки: замок снимает ядро
    p.wait(POTOLOK)
    assert gotov.wait(POTOLOK) and rez[0] is not None
    rez[0].otpustit()
    t.join(POTOLOK)


def test_mertvyj_bilet_ne_derzhit_ochered(monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '2')
    B._podgotovit()
    chuzhoj = os.path.join(B.papka(), 'ochered', f'{1:020d}-999999999-rezerv.json')     # pid не существует, билет «самый первый»
    with open(chuzhoj, 'w') as f:
        f.write('{}')
    d = B.vzyat('o1', 'a', 'rezerv', 1, 5)
    assert d is not None and not os.path.exists(chuzhoj)
    d.otpustit()


# ---------- pod_byudzhetom ----------

def test_pod_byudzhetom_vozvrashchaet_kod_pishet_zhurnal_i_otpuskaet(tmp_path):
    poluchili = []
    kod = B.pod_byudzhetom(lambda pref: poluchili.append(pref) or 7, 'o1', 'pytest -n 4 a', vyvod=open(os.devnull, 'w'))
    assert kod == 7 and 'PYTEST_XDIST_AUTO_NUM_WORKERS=4' in poluchili[0]
    assert B.ispolzovano('rezerv') == 0
    z = [x for x in zhurnal(tmp_path) if x['etap'] == 'byudzhet']
    assert len(z) == 1 and z[0]['kod'] == 7 and z[0]['klass'] == 'rezerv' and z[0]['cpu'] == 4 and z[0]['ozhidanie_s'] == 0
    assert z[0]['zanyato_pri_vhode'] == 0 and z[0]['v_ocheredi_pri_vhode'] == 0


def test_pod_byudzhetom_osvobozhdaet_pri_isklyuchenii(tmp_path):
    def padaet(pref):
        raise RuntimeError('упало')
    with pytest.raises(RuntimeError):
        B.pod_byudzhetom(padaet, 'o1', 'pytest -n 4 a', vyvod=open(os.devnull, 'w'))
    assert B.ispolzovano('rezerv') == 0
    assert [x for x in zhurnal(tmp_path) if x.get('oshibka') == 'RuntimeError']


def test_pod_byudzhetom_sigterm_osvobozhdaet(monkeypatch):
    def seb(pref):
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(5)
        return 0
    with pytest.raises(SystemExit) as e:
        B.pod_byudzhetom(seb, 'o1', 'pytest -n 4 a', vyvod=open(os.devnull, 'w'))
    assert e.value.code == 128 + signal.SIGTERM and B.ispolzovano('rezerv') == 0


def test_pod_byudzhetom_125_esli_ne_dozhdalis(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '2')
    monkeypatch.setenv('NA_AZURE_WAIT', '0.2')
    a = B.vzyat('o1', 'a', 'rezerv', 2, 5)
    vyzvana = []
    kod = B.pod_byudzhetom(lambda pref: vyzvana.append(1) or 0, 'o2', 'pytest -n 2 a')
    a.otpustit()
    assert kod == 125 and not vyzvana
    assert 'жду: Azure' in capsys.readouterr().err
    z = [x for x in zhurnal(tmp_path) if x['etap'] == 'byudzhet']
    assert z[-1]['kod'] == 125 and z[-1]['klass'] == 'rezerv'


def test_zhdet_pishet_strochku_ozhidaniya(monkeypatch, capsys):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '2')
    monkeypatch.setenv('NA_AZURE_MSG_S', '0.01')
    a = B.vzyat('o1', 'a', 'rezerv', 2, 5)
    B.vzyat('o2', 'b', 'rezerv', 1, 0.3)
    a.otpustit()
    err = capsys.readouterr().err
    assert 'жду CPU cpu1 (класс rezerv): нужно 1, занято 2/2' in err


# ---------- видимость ----------

def test_status_pokazyvaet_idushchie_i_ochered(monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '2')
    a = B.vzyat('o1', 'pytest a', 'rezerv', 2, 5)
    rez, gotov = [], threading.Event()
    t = _vzyat_v_potoke('o2', 'rezerv', 1, rez, gotov)
    _zhdet('rezerv', 1)
    s = B.status()
    assert s['rezerv']['zanyato'] == 2 and s['rezerv']['byudzhet'] == 2
    assert [z['okno'] for z in s['rezerv']['idut']] == ['o1'] and [z['okno'] for z in s['rezerv']['ochered']] == ['o2']
    assert s['prepush']['zanyato'] == 0 and s['priemka']['ochered'] == []
    assert B.main(['--status']) == 0
    a.otpustit()
    assert gotov.wait(POTOLOK)
    rez[0].otpustit()
    t.join(POTOLOK)


def test_status_cli_json(tmp_path):
    out = subprocess.run([sys.executable, os.path.join(OPS, 'na_azure_byudzhet.py'), '--status', '--json'], capture_output=True, text=True,
                         env=os.environ.copy())
    assert out.returncode == 0 and set(json.loads(out.stdout)) == set(B.PULY)


# ---------- интеграция с azure_run ----------

def _azure_run():
    spec = importlib.util.spec_from_file_location('azure_run_z3949', os.path.join(OPS, 'azure_run.py'))
    A = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(A)
    return A


def test_azure_run_beryot_byudzhet_i_rezhet_puly(monkeypatch, tmp_path):
    A = _azure_run()
    poluchili = []
    monkeypatch.setattr(A, 'dlya_cpu1', lambda cmd, cwd=None: ('/x', '', cmd))
    monkeypatch.setattr(A, 'na_cpu1', lambda cmd, okno, kg=None, pod='': poluchili.append((cmd, B.ispolzovano('rezerv'))) or 0)
    assert A.main(['--azure', '--okno', 'o1', '--', 'pnpm test']) == 0
    cmd, zanyato = poluchili[0]
    assert cmd.startswith('export ') and 'VITEST_MAX_WORKERS=8' in cmd and cmd.endswith('pnpm test')
    assert zanyato == 8                                      # на время прогона бюджет занят
    assert B.ispolzovano('rezerv') == 0
    z = [x for x in zhurnal(tmp_path) if x['etap'] == 'byudzhet']
    assert z and z[-1]['cpu'] == 8 and z[-1]['klass'] == 'rezerv' and z[-1]['okno'] == 'o1'


def test_azure_run_prepush_flag_daet_klass_prepush(monkeypatch, tmp_path):
    A = _azure_run()
    monkeypatch.setattr(A, 'dlya_cpu1', lambda cmd, cwd=None: ('/x', '', cmd))
    monkeypatch.setattr(A, 'na_cpu1', lambda cmd, okno, kg=None, pod='': B.ispolzovano('prepush'))
    assert A.main(['--azure', '--prepush', '--okno', 'c1', '--', 'pytest -n 8 tests']) == 8
    assert [x for x in zhurnal(tmp_path) if x['etap'] == 'byudzhet'][-1]['klass'] == 'prepush'


def test_azure_run_bez_byudzheta_po_env(monkeypatch, tmp_path):
    A = _azure_run()
    monkeypatch.setenv('NA_AZURE_BEZ_BYUDZHETA', '1')
    poluchili = []
    monkeypatch.setattr(A, 'dlya_cpu1', lambda cmd, cwd=None: ('/x', '', cmd))
    monkeypatch.setattr(A, 'na_cpu1', lambda cmd, okno, kg=None, pod='': poluchili.append(cmd) or 0)
    assert A.main(['--azure', '--okno', 'o1', '--', 'pnpm test']) == 0
    assert poluchili == ['pnpm test'] and not zhurnal(tmp_path)


def test_azure_run_sverh_byudzheta_ne_startuet(monkeypatch):
    A = _azure_run()
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '8')
    monkeypatch.setenv('NA_AZURE_WAIT', '0.2')
    vyzvana = []
    monkeypatch.setattr(A, 'dlya_cpu1', lambda cmd, cwd=None: ('/x', '', cmd))
    monkeypatch.setattr(A, 'na_cpu1', lambda *a, **k: vyzvana.append(1) or 0)
    zan = B.vzyat('o0', 'a', 'rezerv', 8, 5)
    assert A.main(['--azure', '--okno', 'o1', '--', 'pnpm test']) == 125 and not vyzvana
    zan.otpustit()
    assert A.main(['--azure', '--okno', 'o1', '--', 'pnpm test']) == 0 and vyzvana
