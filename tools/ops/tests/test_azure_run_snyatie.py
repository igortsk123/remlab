"""Z3848: копия на cpu1 снимается после прогона ВСЕГДА — повторы, сигналы локального azure_run, страховка на самой cpu1, итоги перед снятием.
«cpu1» — локальный bash (как в test_azure_run.py): без сети и Azure."""
import os
import signal
import subprocess
import sys
import tarfile
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_run import A, _chisto, _est_kopii, mir  # noqa: E402,F401  (mir — фикстура)

Z = A.Z


@pytest.fixture(autouse=True)
def bystro(monkeypatch, tmp_path):
    monkeypatch.setattr(A, 'SNYATIE_PAUZY', (0, 0, 0))
    monkeypatch.setattr(Z, 'MIN_SVOBODNO_GB', 0)              # проверка диска при доставке — не предмет этих тестов (на cpu1 бывает 13 ГБ при пороге 15)
    monkeypatch.setattr(A, 'OTKAZY', str(tmp_path / 'otk.log'))
    monkeypatch.setattr(A, 'ITOGI', str(tmp_path / 'itogi'))
    monkeypatch.delenv('NA_AZURE_OSTAVIT', raising=False)


def test_obryv_ssh_pri_snyatii_povtor_snimaet(mir, monkeypatch, capfd):
    rep, kor, scratch = mir
    nastoyashchaya, vyzovy = Z.ochistit, []

    def ochistit(okno, job, tr, *a, **kw):
        vyzovy.append(1)
        if len(vyzovy) < 3:                                   # kex_exchange_identification: read: Connection reset by peer
            raise Z.Oshibka('снять не вышло: kex_exchange_identification: read: Connection reset by peer')
        return nastoyashchaya(okno, job, tr, *a, **kw)
    monkeypatch.setattr(Z, 'ochistit', ochistit)
    assert A.na_cpu1('exit 4', 'o1', str(rep)) == 4
    assert len(vyzovy) == 3 and _chisto(kor, 'o1')
    assert 'не снята' not in capfd.readouterr().err


def test_vse_tri_popytki_upali_odno_preduprezhdenie_i_kod_ne_menyaetsya(mir, monkeypatch, capfd):
    rep, kor, scratch = mir
    vyzovy = []
    monkeypatch.setattr(Z, 'ochistit', lambda *a, **kw: vyzovy.append(1) or (_ for _ in ()).throw(RuntimeError('ssh: Connection closed')))
    assert A.na_cpu1('exit 7', 'o1', str(rep)) == 7
    err = capfd.readouterr().err
    assert len(vyzovy) == 3 and err.count('не снята') == 1 and 'Connection closed' in err
    assert 'копия не снята' in open(A.OTKAZY).read()


def test_uzhe_snyata_strahovkoj_ne_oshibka_i_bez_povtorov(mir, monkeypatch, capfd):
    rep, kor, scratch = mir
    vyzovy = []
    monkeypatch.setattr(Z, 'ochistit', lambda *a, **kw: vyzovy.append(1) or (_ for _ in ()).throw(Z.Oshibka('o1/x нет в реестре — чужое или уже снято, не трогаю')))
    assert A.na_cpu1('true', 'o1', str(rep)) == 0
    assert len(vyzovy) == 1 and 'не снята' not in capfd.readouterr().err


def test_hvost_protsessov_zanyato_potom_snimaetsya_na_povtore(mir, monkeypatch, capfd):
    rep, kor, scratch = mir
    monkeypatch.setattr(A, 'SNYATIE_PAUZY', (0, 4))           # фоновый «хвост» живёт 2 с — вторая попытка через 4 с уже чистая
    assert A.na_cpu1('nohup sleep 2 >/dev/null 2>&1 &', 'o3', str(rep)) == 0
    assert _chisto(kor, 'o3') and 'не снята' not in capfd.readouterr().err


def test_ostavit_po_slovu_ne_snimaet_i_strahovku_ne_stavit(mir, monkeypatch):
    rep, kor, scratch = mir
    monkeypatch.setenv('NA_AZURE_OSTAVIT', '1')
    monkeypatch.setattr(A, 'STRAHOVKA_VSEGDA', True)
    assert A.strahovka_cpu1(str(kor / 'jobs' / 'o1' / 'abcdef0123-1-abcdef')) == ''
    assert A.na_cpu1('true', 'o1', str(rep)) == 0 and len(_est_kopii(kor, 'o1')) == 1


def test_sigterm_lokalnogo_azure_run_kopiya_vse_ravno_snimaetsya(mir, monkeypatch):
    rep, kor, scratch = mir
    monkeypatch.setattr(A, 'SNYATIE_PAUZY', (0, 4))           # дети убитого ssh-клиента ещё держат копию ≤3 с
    poluchen = []
    staryj = signal.signal(signal.SIGTERM, lambda s, f: poluchen.append(s))   # страховка теста: без обработчика в коде SIGTERM не убьёт сам pytest
    dostavit = A.dostavit

    def dostavit_i_potom_signal(*a, **kw):                    # сигнал — когда копия уже на cpu1, обработчик стоит, команда идёт
        r = dostavit(*a, **kw)
        threading.Timer(1.0, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
        return r
    monkeypatch.setattr(A, 'dostavit', dostavit_i_potom_signal)
    try:
        rc = A.na_cpu1('sleep 3', 'o1', str(rep))
    finally:
        signal.signal(signal.SIGTERM, staryj)
    assert rc == 128 + signal.SIGTERM and _chisto(kor, 'o1')
    assert signal.getsignal(signal.SIGTERM) is staryj, 'обработчики сигналов возвращены'


def test_itogi_log_i_xml_sohranyayutsya_do_snyatiya(mir):
    rep, kor, scratch = mir
    assert A.na_cpu1('echo log1 > a.log; echo x > rez.xml; echo kod > c.py', 'o1', str(rep)) == 0 and _chisto(kor, 'o1')
    tgz = [f for f in os.listdir(A.ITOGI) if f.startswith('o1-') and f.endswith('.tgz')]
    assert len(tgz) == 1
    with tarfile.open(os.path.join(A.ITOGI, tgz[0])) as t:
        assert sorted(t.getnames()) == ['a.log', 'rez.xml']


def test_itogi_net_novyh_logov_net_fajla(mir):
    rep, kor, scratch = mir
    assert A.na_cpu1('echo kod > c.py', 'o1', str(rep)) == 0
    assert not os.path.exists(A.ITOGI) or os.listdir(A.ITOGI) == []


def test_itogi_bolshe_potolka_ne_sohranyayutsya(mir, monkeypatch):
    rep, kor, scratch = mir
    monkeypatch.setattr(A, 'ITOGI_MAKS_BAJT', 10)
    assert A.na_cpu1('echo log1 > a.log', 'o1', str(rep)) == 0 and _chisto(kor, 'o1')
    assert not os.path.exists(A.ITOGI) or os.listdir(A.ITOGI) == []


def test_strahovka_tekst_i_usloviya(mir, monkeypatch):
    rep, kor, scratch = mir
    put = str(kor / 'jobs' / 'okno1' / 'abcdef0123-1798770000-a1b2c3')
    assert A.strahovka_cpu1(put) == '', 'на временном корне (тесты) страховка выключена'
    monkeypatch.setattr(A, 'STRAHOVKA_VSEGDA', True)
    s = A.strahovka_cpu1(put)
    assert s.startswith('trap ') and s.endswith(' EXIT; ') and 'setsid -f' in s and 'ionice -c2 -n7' in s
    assert 'ochistit --lokalno --okno okno1 --job abcdef0123-1798770000-a1b2c3' in s and 'нет в реестре' in s
    assert f'sleep {A.STRAHOVKA_S}' in s
    assert A.strahovka_cpu1(str(kor / 'jobs' / '..' / 'x')) == '' and A.strahovka_cpu1('/x/ok o/a b') == ''
    monkeypatch.setattr(A, 'STRAHOVKA_VSEGDA', False)
    monkeypatch.setattr(A, 'KOREN', A.KOREN_BOEVOJ)
    assert A.strahovka_cpu1('/home/remlab/jobs/okno1/abcdef0123-1798770000-a1b2c3').startswith('trap ')


@pytest.mark.vneshnee_nastoyashchee                         # нужен настоящий setsid (conftest ставит заглушку); ssh — подставной из mir
@pytest.mark.parametrize('cmd,kod', [('true', 0), ('exit 7', 7)])
def test_strahovka_srabatyvaet_na_vyhode_skripta_na_cpu1(mir, monkeypatch, cmd, kod):
    """Скрипт запуска кончился (с любым кодом) → сам, без ssh pakardev, зовёт cpu_zadanie ochistit --lokalno для ЭТОЙ копии."""
    rep, kor, scratch = mir
    monkeypatch.setattr(A, 'STRAHOVKA_VSEGDA', True)
    monkeypatch.setattr(A, 'STRAHOVKA_S', 0)
    monkeypatch.setattr(A, 'STRAHOVKA_NICE', 0)               # на загруженной cpu1 nice 19 голодает дольше ожидания теста
    (kor / 'bin').mkdir()
    metka = kor / 'metka.txt'
    (kor / 'bin' / 'cpu_zadanie.py').write_text(f'import sys\nopen({str(metka)!r}, "a").write(" ".join(sys.argv[1:]) + "\\n")\n')
    k = A.dostavit('okno1', str(rep))
    r = subprocess.run(A.CPU1 + [A.komanda_cpu1(cmd, k)], capture_output=True, text=True)
    assert r.returncode == kod, r.stderr
    for _ in range(300):
        if metka.exists():
            break
        time.sleep(0.1)
    assert metka.exists(), 'страховка на cpu1 не вызвала ochistit: ' + repr(r.stderr[-400:])
    assert metka.read_text().strip() == f'ochistit --lokalno --okno okno1 --job {os.path.basename(k)}'
