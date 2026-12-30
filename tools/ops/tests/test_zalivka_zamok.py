"""Z180-f3-pravki-naznacheniya (замечание c7 3): tools/direktor/bin/zalivka-zamok — единая блокировка заливки (тот же zalivka.lock, что берёт выдача пула)."""
import os
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import vydacha_pula as VP  # noqa: E402

SKRIPT = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'bin', 'zalivka-zamok')

pytestmark = pytest.mark.skipif(subprocess.run(['bash', '-c', 'command -v flock'], capture_output=True).returncode != 0, reason='нет flock')


@pytest.fixture
def zamok(tmp_path, monkeypatch):
    p = tmp_path / 'sostoyanie' / 'zalivka.lock'
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(p))
    return p


def zapusk(*a):
    return subprocess.run([SKRIPT, *a], capture_output=True, text=True, timeout=30)


def test_zamok_svoboden_komanda_zapuskaetsya_i_kod_ee(zamok, tmp_path):
    r = zapusk('bash', '-c', f'echo vypolneno > {tmp_path}/m; exit 3')
    assert r.returncode == 3 and (tmp_path / 'm').read_text().strip() == 'vypolneno' and zamok.exists()      # каталог замка создаёт сам


def test_zamok_zanyat_vydachej_komanda_ne_zapuskaetsya_kod_75(zamok, tmp_path):
    with VP.Zamok() as z:
        assert z.vzyat
        r = zapusk('bash', '-c', f'echo oshibka > {tmp_path}/m')
    assert r.returncode == 75 and 'замок заливки занят' in r.stderr and not (tmp_path / 'm').exists()
    assert zapusk('true').returncode == 0      # выдача отпустила — свободно


def test_zhdat_do_sekund_zamok_zanyat_75_cherez_pauzu(zamok):
    with VP.Zamok():
        t = time.time()
        r = zapusk('-w', '1', 'true')
    assert r.returncode == 75 and 0.8 <= time.time() - t < 10


def test_zhdat_zamok_otpustili_komanda_idyot(zamok, tmp_path):
    p = subprocess.Popen([SKRIPT, 'bash', '-c', 'sleep 1'], env=dict(os.environ))
    time.sleep(0.3)
    r = zapusk('-w', '10', 'bash', '-c', f'echo ok > {tmp_path}/m')
    p.wait()
    assert r.returncode == 0 and (tmp_path / 'm').exists()


def test_bez_komandy_kod_2(zamok):
    r = zapusk()
    assert r.returncode == 2 and 'usage' in r.stderr
