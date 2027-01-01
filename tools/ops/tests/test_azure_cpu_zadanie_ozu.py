"""Z3947: копия кода задания на cpu1 — в ОЗУ (/dev/shm), а не на системном диске. «cpu1» — временная папка, «/dev/shm» и /proc/meminfo — подменены на временные."""
import os
import subprocess
import sys

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'cpu'))
sys.path.insert(0, os.path.dirname(__file__))
import cpu_zadanie as CZ  # noqa: E402
from test_azure_cpu_zadanie import Lokalno, sh  # noqa: E402


def _meminfo(put, gb):
    put.write_text(f'MemTotal:       {gb * 2 * 1048576} kB\nMemAvailable:   {gb * 1048576} kB\n')


@pytest.fixture
def mir(tmp_path, monkeypatch):
    kor, shm, rep = tmp_path / 'cpu1', tmp_path / 'shm', tmp_path / 'pakardev'
    for p in (kor, shm, rep):
        p.mkdir()
    mi = tmp_path / 'meminfo'
    _meminfo(mi, 91)
    monkeypatch.setattr(CZ, 'KOREN', str(kor))
    monkeypatch.setattr(CZ, 'SHM', str(shm))
    monkeypatch.setattr(CZ, 'MEMINFO', str(mi))
    monkeypatch.setattr(CZ, 'KOPII_V_OZU_PRINUD', True)
    monkeypatch.delenv('NA_AZURE_KOPII_NA_DISK', raising=False)
    sh(rep, 'init', '-q', '-b', 'main')
    (rep / 'a.txt').write_text('a1\n')
    sh(rep, 'add', '-A')
    sh(rep, 'commit', '-q', '-m', 'm1')
    sh(rep, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    return rep, kor, shm, mi


def svyaz(kor, okno, job):
    return kor / 'jobs' / okno / job


def v_ozu(shm, okno, job):
    return shm / CZ.SHM_KOPII / okno / job


def test_kopiya_v_ozu_ssylka_na_privychnom_meste(mir):
    rep, kor, shm, _ = mir
    pl = CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    real = v_ozu(shm, 'w1', 'j1')
    assert pl['v_ozu'] is True and pl['put'] == str(real)
    assert os.path.islink(svyaz(kor, 'w1', 'j1')) and os.path.realpath(svyaz(kor, 'w1', 'j1')) == str(real)
    assert (real / 'a.txt').read_text() == 'a1\n' and (svyaz(kor, 'w1', 'j1') / 'a.txt').read_text() == 'a1\n'
    assert sh(real, 'rev-parse', 'HEAD') == pl['head'] == pl['sha']
    assert (kor / 'jobs' / '.reestr' / 'w1__j1.json').is_file()


def test_pravki_legut_na_kopiyu_v_ozu(mir):
    rep, kor, shm, _ = mir
    (rep / 'a.txt').write_text('a-pravka\n')
    (rep / 'novyj.py').write_text('print(1)\n')
    pl = CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    real = v_ozu(shm, 'w1', 'j1')
    assert pl['v_ozu'] and (real / 'a.txt').read_text() == 'a-pravka\n' and (real / 'novyj.py').read_text() == 'print(1)\n' and pl['izmeneno_na_cpu1'] == 2


def test_malo_ozu_kopiya_na_diske_kak_ranshe(mir):
    rep, kor, shm, mi = mir
    _meminfo(mi, CZ.KOPII_MIN_OZU_GB - 1)
    pl = CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    d = svyaz(kor, 'w1', 'j1')
    assert pl['v_ozu'] is False and pl['put'] == str(d) and d.is_dir() and not os.path.islink(d) and (d / 'a.txt').read_text() == 'a1\n'
    assert not (shm / CZ.SHM_KOPII).exists()


def test_rovno_porog_ozu_eshche_v_ozu(mir):
    rep, kor, shm, mi = mir
    _meminfo(mi, CZ.KOPII_MIN_OZU_GB)
    assert CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())['v_ozu'] is True


def test_predel_kopij_v_ozu_potom_na_disk(mir, monkeypatch):
    rep, kor, shm, _ = mir
    monkeypatch.setattr(CZ, 'KOPII_PREDEL_MB', 1)                                   # предел 1 МБ
    p1 = CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    assert p1['v_ozu'] is True
    (v_ozu(shm, 'w1', 'j1') / 'big.bin').write_bytes(b'0' * (2 * 1024 * 1024))       # копия разрослась — больше предела
    p2 = CZ.podgotovit('w1', 'j2', None, str(rep), Lokalno())
    assert p2['v_ozu'] is False and svyaz(kor, 'w1', 'j2').is_dir() and not os.path.islink(svyaz(kor, 'w1', 'j2'))
    assert (svyaz(kor, 'w1', 'j2') / 'a.txt').read_text() == 'a1\n'


def test_vyklyuchatel_na_disk(mir, monkeypatch):
    rep, kor, shm, _ = mir
    monkeypatch.setenv('NA_AZURE_KOPII_NA_DISK', '1')
    pl = CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    assert pl['v_ozu'] is False and svyaz(kor, 'w1', 'j1').is_dir() and not os.path.islink(svyaz(kor, 'w1', 'j1'))


def test_bez_prinuzhdeniya_na_podmenennom_korne_vsegda_disk(mir, monkeypatch):
    rep, kor, shm, _ = mir
    monkeypatch.setattr(CZ, 'KOPII_V_OZU_PRINUD', False)                            # корень не боевой — в ОЗУ не кладём (тесты прочих файлов и разбор)
    pl = CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    assert pl['v_ozu'] is False and not (shm / CZ.SHM_KOPII).exists()


def test_na_boevom_korne_vkl_bez_prinuzhdeniya(monkeypatch):
    monkeypatch.setattr(CZ, 'KOPII_V_OZU_PRINUD', False)
    monkeypatch.setattr(CZ, 'KOREN', CZ.KOREN_BOEVOJ)
    monkeypatch.delenv('NA_AZURE_KOPII_NA_DISK', raising=False)
    assert CZ.kopii_v_ozu_vkl() is True
    monkeypatch.setenv('NA_AZURE_KOPII_NA_DISK', '1')
    assert CZ.kopii_v_ozu_vkl() is False


def test_ochistit_snimaet_kopiyu_v_ozu_ssylku_i_reestr(mir):
    rep, kor, shm, _ = mir
    tr = Lokalno()
    CZ.podgotovit('w1', 'j1', None, str(rep), tr)
    real = v_ozu(shm, 'w1', 'j1')
    assert real.is_dir()
    r = CZ.ochistit('w1', 'j1', tr)
    assert r['snyato'] is True
    assert not real.exists() and not os.path.lexists(svyaz(kor, 'w1', 'j1')) and not (kor / 'jobs' / '.reestr' / 'w1__j1.json').exists()
    assert 'na-azure-jobs' not in sh(kor / CZ.BAZA, 'worktree', 'list')


def test_ochistit_kogda_ozu_propala_posle_perezagruzki(mir):
    rep, kor, shm, _ = mir
    tr = Lokalno()
    CZ.podgotovit('w1', 'j1', None, str(rep), tr)
    subprocess.run(['rm', '-rf', str(v_ozu(shm, 'w1', 'j1'))], check=True)           # как после перезагрузки: /dev/shm пуст, ссылка повисла
    assert os.path.islink(svyaz(kor, 'w1', 'j1')) and not os.path.exists(svyaz(kor, 'w1', 'j1'))
    assert CZ.ochistit('w1', 'j1', tr)['snyato'] is True
    assert not os.path.lexists(svyaz(kor, 'w1', 'j1')) and not (kor / 'jobs' / '.reestr' / 'w1__j1.json').exists()
    assert 'na-azure-jobs' not in sh(kor / CZ.BAZA, 'worktree', 'list')


def test_ubrat_starye_snimaet_kopiyu_v_ozu(mir):
    rep, kor, shm, _ = mir
    tr = Lokalno()
    CZ.podgotovit('w1', 'j1', None, str(rep), tr)
    r = CZ.ubrat_starye(tr, chasov=1, seichas=CZ.time.time() + 3 * 3600)
    assert r['snyato'] == ['w1/j1'] and not v_ozu(shm, 'w1', 'j1').exists() and not os.path.lexists(svyaz(kor, 'w1', 'j1'))


def test_ochistit_ne_snimaet_zanyatuyu_kopiyu_v_ozu(mir):
    rep, kor, shm, _ = mir
    tr = Lokalno()
    CZ.podgotovit('w1', 'j1', None, str(rep), tr)
    real = v_ozu(shm, 'w1', 'j1')
    p = subprocess.Popen(['sleep', '30'], cwd=str(real))                              # процесс сидит в НАСТОЯЩЕЙ папке (cwd в /proc — без ссылок)
    try:
        with pytest.raises(CZ.Oshibka, match='работают процессы'):
            CZ.ochistit('w1', 'j1', tr)
        assert real.is_dir() and os.path.islink(svyaz(kor, 'w1', 'j1'))
    finally:
        p.terminate()
        p.wait()


def test_povtor_job_id_otkaz_dazhe_esli_ssylka_povisla(mir):
    rep, kor, shm, _ = mir
    tr = Lokalno()
    CZ.podgotovit('w1', 'j1', None, str(rep), tr)
    subprocess.run(['rm', '-rf', str(v_ozu(shm, 'w1', 'j1'))], check=True)
    with pytest.raises(CZ.Oshibka, match='уже есть'):
        CZ.podgotovit('w1', 'j1', None, str(rep), tr)


def test_dva_okna_dve_kopii_v_ozu_ne_meshayut(mir):
    rep, kor, shm, _ = mir
    tr = Lokalno()
    CZ.podgotovit('w1', 'j1', None, str(rep), tr)
    CZ.podgotovit('w2', 'j1', None, str(rep), tr)
    (v_ozu(shm, 'w1', 'j1') / 'a.txt').write_text('ИСПОРЧЕНО\n')
    assert (v_ozu(shm, 'w2', 'j1') / 'a.txt').read_text() == 'a1\n'
    CZ.ochistit('w1', 'j1', tr)
    assert v_ozu(shm, 'w2', 'j1').is_dir() and not v_ozu(shm, 'w1', 'j1').exists()


def test_imena_shm_kopiya_proveryayutsya():
    assert CZ.shm_kopiya('okno1', 'job-1').endswith('/na-azure-jobs/okno1/job-1')
    for plohoe in ('', '..', 'a/b', '../x'):
        with pytest.raises(CZ.Oshibka):
            CZ.shm_kopiya(plohoe, 'j')
        with pytest.raises(CZ.Oshibka):
            CZ.shm_kopiya('o', plohoe)


# ---------- Z4237: само ЗНАЧЕНИЕ порога — 30 ГБ свободной ОЗУ (тесты выше берут его из той же константы KOPII_MIN_OZU_GB, что и код: мутант «30→0» выживал) ----------

def test_porog_ozu_znachenie_30_gb_chislom(mir):
    """порог закреплён числом: 30 ГБ (решение Z3947); правка константы без правки этого теста — красный"""
    assert CZ.KOPII_MIN_OZU_GB == 30


@pytest.mark.parametrize('gb, v_ozu_ozhidaetsya', [(29, False), (30, True), (31, True)])
def test_porog_ozu_29_na_disk_30_i_31_v_ozu(mir, gb, v_ozu_ozhidaetsya):
    rep, kor, shm, mi = mir
    _meminfo(mi, gb)                                   # свободно gb ГБ — число в тесте, не константа кода
    pl = CZ.podgotovit('w1', f'j{gb}', None, str(rep), Lokalno())
    assert pl['v_ozu'] is v_ozu_ozhidaetsya
    assert os.path.islink(svyaz(kor, 'w1', f'j{gb}')) is v_ozu_ozhidaetsya


def test_porog_ozu_29_9_gb_tozhe_na_disk(mir):
    """MemAvailable 29,9 ГБ (31 353 445 кБ) округляется вниз до 29 — ниже порога 30: копия на диске"""
    rep, kor, shm, mi = mir
    mi.write_text('MemTotal:       67108864 kB\nMemAvailable:   31353445 kB\n')
    pl = CZ.podgotovit('w1', 'j299', None, str(rep), Lokalno())
    assert pl['v_ozu'] is False and not os.path.islink(svyaz(kor, 'w1', 'j299'))
