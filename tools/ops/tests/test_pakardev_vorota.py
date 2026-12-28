"""Z172-n15: ворота тяжёлого на pakardev (`tools/ops/pakardev_vorota.py`) и сторож памяти (`pamyat_storozh.py`)."""
import os
import subprocess
import sys

import pytest

OPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, OPS)
import pakardev_vorota as V  # noqa: E402
import pamyat_storozh as P  # noqa: E402

ENV = {}


@pytest.mark.parametrize('cmd', [
    'pnpm next start -p 3000', 'next dev', 'pnpm dev', 'pnpm exec playwright test', 'pnpm e2e', 'pnpm vitest run x', 'pnpm test',
    '~/venvs/ci-ops/bin/python -m pytest -q -n 4 tools', 'pytest -n auto', 'pytest -n4 tests', 'python3 tools/ops/prepush_check.py --base origin/main'])
def test_tyazheloe_na_pakardev_otkaz(cmd):
    rc, msg = V.reshit(['--min-gb', '3', '--', *cmd.split()], 'pakardev', 'рабочий', ENV)
    assert rc == 126 and 'cpu1' in msg and 'remlab@51.12.86.134' in msg


@pytest.mark.parametrize('cmd', ['sleep 1', 'python3 tools/x.py', '~/venvs/ci-ops/bin/python -m pytest -q tools/ops/tests/test_a.py', 'pnpm typecheck', 'git status'])
def test_legkoe_na_pakardev_prohodit(cmd):
    assert V.reshit(['--', *cmd.split()], 'pakardev', 'рабочий', ENV) == (0, '')


def test_na_cpu1_otkryto():
    assert V.reshit(['--', 'pnpm', 'e2e'], 'remlab-cpu1', 'рабочий', ENV) == (0, '')


def test_flag_na_pakardev_tolko_direktoru():
    a = ['--na-pakardev', '--', 'pnpm', 'e2e']
    assert V.reshit(a, 'pakardev', 'директор', ENV) == (0, '')
    rc, msg = V.reshit(a, 'pakardev', 'рабочий', ENV)
    assert rc == 126 and 'только для директора' in msg
    assert V.reshit(a, 'pakardev', '', ENV)[0] == 126


def test_vorota_vyklyuchaemy_i_status_ne_trogaem():
    assert V.reshit(['--', 'pnpm', 'e2e'], 'pakardev', 'рабочий', {'HEAVY_SLOT_VOROTA': '0'}) == (0, '')
    assert V.reshit(['--status'], 'pakardev', 'рабочий', ENV) == (0, '')


def test_heavy_slot_sh_otkazyvaet_i_ne_ostavlyaet_lishnego(tmp_path):
    """Через настоящий heavy-slot.sh: отказ rc 126 до очереди; лёгкое идёт в очередь (во временной папке)."""
    sh = os.path.join(OPS, 'heavy-slot.sh')
    env = dict(os.environ, HEAVY_SLOT_HOST='pakardev', REMLAB_ROLE='рабочий', HOME=str(tmp_path), HEAVY_SLOT_DIR=str(tmp_path / 'hs'))
    r = subprocess.run(['bash', sh, 'x', '--min-gb', '0.1', '--', 'pnpm', 'e2e'], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 126 and 'cpu1' in r.stderr
    assert 'pnpm e2e' in (tmp_path / 'remlab-logs' / 'heavy-slot-otkazy.log').read_text(encoding='utf-8')


MEM_OK = {'SwapTotal': 14 * 2.0 ** 30, 'SwapFree': 12 * 2.0 ** 30, 'MemAvailable': 6 * 2.0 ** 30}
MEM_PLOHO = {'SwapTotal': 14 * 2.0 ** 30, 'SwapFree': 1.5 * 2.0 ** 30, 'MemAvailable': 4 * 2.0 ** 30}
SN = [('a6-stend', 'next-server', 5 * 2.0 ** 30), ('a6-stend', 'next-server', 5.7 * 2.0 ** 30), ('r12-d1', 'vitest', 1 * 2.0 ** 30), ('прочее', 'node', 0.2 * 2.0 ** 30)]


def test_reshenie_porogi():
    assert P.reshenie(MEM_OK)[0] is False
    tr, sw, vsego, dost, pr = P.reshenie(MEM_PLOHO)
    assert tr and round(sw, 1) == 12.5 and 'подкачка 12,5' in pr[0]
    assert P.reshenie({'SwapTotal': 14 * 2.0 ** 30, 'SwapFree': 14 * 2.0 ** 30, 'MemAvailable': 1.5 * 2.0 ** 30})[4][0].startswith('доступно 1,5')
    assert P.reshenie({'SwapTotal': 0, 'SwapFree': 0, 'MemAvailable': 2 * 2.0 ** 30})[0] is False       # ровно порог — не тревога


def test_tablica_okno_gb():
    t = P.tablica(SN)
    assert t[0][0] == 'a6-stend' and round(t[0][1], 1) == 10.7 and t[0][2] == 2 and t[0][3] == 'next-server'


def test_povtor_ne_chashche_15_min_i_norma():
    s1, st = P.prohod(MEM_PLOHO, SN, 1_000_000, {})
    assert s1 and '❗' in s1 and 'a6-stend 10,7 ГБ (2 процессов' in s1 and st['alarm']
    s2, st = P.prohod(MEM_PLOHO, SN, 1_000_000 + 14 * 60, st)
    assert s2 is None and st['alarm']
    s3, st = P.prohod(MEM_PLOHO, SN, 1_000_000 + 15 * 60, st)
    assert s3 and '❗' in s3
    s4, st = P.prohod(MEM_OK, SN, 1_000_000 + 16 * 60, st)
    assert s4 and '✅' in s4 and 'в норме' in s4 and st['alarm'] is False
    s5, st = P.prohod(MEM_OK, SN, 1_000_000 + 17 * 60, st)
    assert s5 is None


def test_main_pishet_v_podstavlennyj_hod(tmp_path, monkeypatch):
    monkeypatch.setenv('PAMYAT_HOD', str(tmp_path / 'hod.txt'))
    monkeypatch.setenv('PAMYAT_STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(P, 'meminfo', lambda text=None: MEM_PLOHO)
    monkeypatch.setattr(P, 'snimok', lambda proc='/proc': SN)
    assert P.main([]) == 0
    assert 'сторож-памяти ❗' in (tmp_path / 'hod.txt').read_text(encoding='utf-8')
    assert P.main(['--proba']) == 0                         # проба ничего не пишет
    assert (tmp_path / 'hod.txt').read_text(encoding='utf-8').count('❗') == 1
