"""Z3807: временные файлы теста на cpu1 — в ОЗУ (/dev/shm/na-azure/<окно>-<job>), а не на журналируемый ext4 `/`.
«cpu1» — локальный bash (как в test_azure_run.py); /dev/shm подменён временной папкой, сети и Azure нет."""
import os
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_run import A, mir  # noqa: E402,F401  (mir — фикстура)

Z = A.Z


@pytest.fixture
def shm(tmp_path, monkeypatch):
    kat = tmp_path / 'shm'
    kat.mkdir()
    monkeypatch.setattr(Z, 'SHM', str(kat))
    monkeypatch.setattr(Z, 'SHM_MIN_SVOBODNO_GB', 0)         # места в тестовой папке хватает: порог проверяем отдельным тестом
    monkeypatch.setattr(Z, 'MIN_SVOBODNO_GB', 0)             # проверка диска при доставке копии — не предмет этих тестов (на cpu1 бывает 14 ГБ при пороге 15)
    monkeypatch.delenv('NA_AZURE_BEZ_SHM', raising=False)
    return kat


def zapusk(kor, cmd):
    return subprocess.run(A.CPU1 + [A.komanda_cpu1(cmd, kor)], capture_output=True, text=True)


def test_tmpdir_v_ozu_na_vremya_komandy_i_snyat_posle(mir, shm):
    rep, kor, scratch = mir
    k = A.dostavit('okno1')
    job = os.path.basename(k)
    ozhid = f'{shm}/na-azure/okno1-{job}'
    r = zapusk(k, 'printf "%s|%s|%s|%s|" "$TMPDIR" "$TEMP" "$TMP" "$PYTEST_DEBUG_TEMPROOT"; [ -d "$TMPDIR" ] && echo est')
    assert r.returncode == 0, r.stderr
    assert r.stdout == f'{ozhid}|{ozhid}|{ozhid}|{ozhid}|est\n', r.stdout
    assert not os.path.exists(ozhid), 'каталог в ОЗУ должен сниматься самим запуском'
    assert os.path.isdir(f'{shm}/na-azure') and not os.listdir(f'{shm}/na-azure')


def test_kod_vozvrata_sohranyaetsya_i_katalog_snyat_pri_oshibke(mir, shm):
    rep, kor, scratch = mir
    k = A.dostavit('okno1')
    r = zapusk(k, 'touch "$TMPDIR/musor"; exit 7')
    assert r.returncode == 7, r.stderr
    assert os.listdir(f'{shm}/na-azure') == []


def test_katalog_snyat_dazhe_esli_komandu_prervali_signalom(mir, shm):
    rep, kor, scratch = mir
    k = A.dostavit('okno1')
    r = zapusk(k, 'touch "$TMPDIR/musor"; kill -TERM $PPID; sleep 1')
    assert os.listdir(f'{shm}/na-azure') == [], r.stderr


def test_malo_mesta_v_ozu_tmpdir_ne_perenositsya(mir, shm, monkeypatch):
    rep, kor, scratch = mir
    monkeypatch.setattr(Z, 'SHM_MIN_SVOBODNO_GB', 10 ** 9)   # заведомо больше, чем есть
    monkeypatch.setenv('TMPDIR', '/tmp')
    k = A.dostavit('okno1')
    r = zapusk(k, 'printf "%s" "${TMPDIR:-net}"')
    assert r.returncode == 0 and r.stdout == '/tmp', (r.stdout, r.stderr)
    assert 'остаются на диске' in r.stderr and 'МБ' in r.stderr
    assert not os.path.exists(f'{shm}/na-azure')


def test_bez_shm_po_yavnomu_slovu(mir, shm, monkeypatch):
    rep, kor, scratch = mir
    monkeypatch.setenv('NA_AZURE_BEZ_SHM', '1')
    monkeypatch.setenv('TMPDIR', '/tmp')
    k = A.dostavit('okno1')
    r = zapusk(k, 'printf "%s" "$TMPDIR"')
    assert r.stdout == '/tmp' and not os.path.exists(f'{shm}/na-azure')


def test_nehoroshee_imya_kopii_ne_sozdayot_kataloga(shm):
    s = A.shm_prelyudiya('/home/remlab/jobs/okno/../..')
    assert 'не годится' in s and 'mkdir' not in s
    assert str(shm) not in s


def test_ubirayut_tolko_svoj_katalog_i_ne_vyhodyat_za_na_azure(mir, shm):
    rep, kor, scratch = mir
    k = A.dostavit('okno1')
    cuzhoj = shm / 'na-azure' / 'drugoe-zadanie'
    cuzhoj.mkdir(parents=True)
    (cuzhoj / 'f').write_text('x')
    zapusk(k, 'true')
    assert (cuzhoj / 'f').read_text() == 'x', 'чужой каталог в ОЗУ не трогаем'


def test_uborka_kopii_snimaet_katalog_v_ozu_etoj_kopii(mir, shm):
    """Страховка: запуск оборван жёстко (kill -9 ssh) — каталог остался; штатное снятие копии убирает ЕГО, и только его."""
    rep, kor, scratch = mir
    k = A.dostavit('okno1')
    job = os.path.basename(k)
    svoj = shm / 'na-azure' / f'okno1-{job}'
    cuzhoj = shm / 'na-azure' / 'okno2-drugoj'
    svoj.mkdir(parents=True)
    cuzhoj.mkdir(parents=True)
    (svoj / 'f').write_text('x')
    assert A.snyat_kopiyu('okno1', k) is True
    assert not svoj.exists() and cuzhoj.exists()


@pytest.mark.vneshnee_nastoyashchee                         # нужен настоящий setsid (conftest ставит заглушку)
def test_odin_trap_snimaet_katalog_v_ozu_i_zovet_strahovku_snyatiya(mir, shm, monkeypatch):
    """Z3909 (сведение Z3807 и Z3848): у скрипта один trap EXIT — bash держит только последний, второй затёр бы первый.
    Каталог в ОЗУ снят И страховка (cpu_zadanie ochistit --lokalno для этой копии) вызвана — оба на одном выходе."""
    rep, kor, scratch = mir
    monkeypatch.setattr(A, 'STRAHOVKA_VSEGDA', True)
    monkeypatch.setattr(A, 'STRAHOVKA_S', 0)
    monkeypatch.setattr(A, 'STRAHOVKA_NICE', 0)
    (kor / 'bin').mkdir()
    metka = kor / 'metka.txt'
    (kor / 'bin' / 'cpu_zadanie.py').write_text(f'import sys\nopen({str(metka)!r}, "a").write(" ".join(sys.argv[1:]) + "\\n")\n')
    k = A.dostavit('okno1', str(rep))
    skript = A.komanda_cpu1('touch "$TMPDIR/musor"', k)
    assert 'setsid -f' in skript and 'rm -rf' in skript, 'оба действия должны быть в скрипте'
    r = subprocess.run(A.CPU1 + [skript], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert os.listdir(f'{shm}/na-azure') == [], 'каталог в ОЗУ снят'
    for _ in range(300):
        if metka.exists():
            break
        time.sleep(0.1)
    assert metka.exists(), 'страховка не вызвана: ' + repr(r.stderr[-400:])
    assert metka.read_text().strip() == f'ochistit --lokalno --okno okno1 --job {os.path.basename(k)}'


def test_shm_dir_proveryaet_imena():
    assert Z.shm_dir('okno1', 'job-1').endswith('/na-azure/okno1-job-1')
    for plohoe in ('../x', 'a/b', '', '.x'):
        with pytest.raises(Z.Oshibka):
            Z.shm_dir(plohoe, 'j')
        with pytest.raises(Z.Oshibka):
            Z.shm_dir('o', plohoe)
