"""Z172-n18 п.5: отдельная копия git на cpu1 на каждое задание. «cpu1» — временная папка, команды выполняются локальным bash (без сети и без Azure)."""
import os
import shutil
import subprocess
import sys
import time

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'cpu'))
import cpu_zadanie as CZ  # noqa: E402


def sh(papka, *a):
    r = subprocess.run(['git', '-C', str(papka), *a], capture_output=True, text=True, check=True,
                       env=dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t'))
    return r.stdout.strip()


class Lokalno:
    """cpu1 = локальный bash; пути /home/remlab подменены на временную папку через CZ.KOREN."""

    def __init__(self):
        self.vyzovy = []
        self.faily = []

    def run(self, cmd, timeout=900):
        self.vyzovy.append(cmd)
        r = subprocess.run(['bash', '-c', cmd], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def put(self, lokalno, udalenno):
        self.faily.append((os.path.basename(udalenno), os.path.dirname(udalenno), os.path.getsize(lokalno)))
        shutil.copy(lokalno, udalenno)


@pytest.fixture
def mir(tmp_path, monkeypatch):
    kor = tmp_path / 'cpu1'
    kor.mkdir()
    monkeypatch.setattr(CZ, 'KOREN', str(kor))
    rep = tmp_path / 'pakardev'
    rep.mkdir()
    sh(rep, 'init', '-q', '-b', 'main')
    (rep / 'a.txt').write_text('a1\n')
    (rep / 'b.txt').write_text('b1\n')
    (rep / 'sub').mkdir()
    (rep / 'sub' / 'c.txt').write_text('c1\n')
    (rep / 'run.sh').write_text('echo 1\n')
    os.chmod(rep / 'run.sh', 0o755)
    (rep / 'bin.dat').write_bytes(bytes(range(256)) * 20)
    sh(rep, 'add', '-A')
    sh(rep, 'commit', '-q', '-m', 'm1')
    sh(rep, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    return rep, kor


def kopiya(kor, okno, job):
    return kor / 'jobs' / okno / job


def test_kod_po_sha_v_svoej_papke_detach_i_reestr(mir):
    rep, kor = mir
    sha = sh(rep, 'rev-parse', 'HEAD')
    pl = CZ.podgotovit('win1', 'job-a', None, str(rep), Lokalno())
    d = kopiya(kor, 'win1', 'job-a')
    assert pl['head'] == sha and pl['izmeneno_na_cpu1'] == 0 and (d / 'sub' / 'c.txt').read_text() == 'c1\n'
    assert sh(d, 'rev-parse', 'HEAD') == sha and subprocess.run(['git', '-C', str(d), 'symbolic-ref', '-q', 'HEAD'], capture_output=True).returncode != 0     # detached
    assert os.access(d / 'run.sh', os.X_OK)
    assert (kor / 'jobs' / '.reestr' / 'win1__job-a.json').is_file() and not list((kor / 'jobs-in').iterdir())        # каталог входа убран


def test_dva_zadaniya_ne_zatirayut_drug_druga(mir):
    rep, kor = mir
    sha1 = sh(rep, 'rev-parse', 'HEAD')
    (rep / 'a.txt').write_text('a2\n')
    sh(rep, 'commit', '-qam', 'm2')
    sha2 = sh(rep, 'rev-parse', 'HEAD')
    tr = Lokalno()
    CZ.podgotovit('win1', 'j1', sha1, str(rep), tr)
    CZ.podgotovit('win2', 'j2', sha2, str(rep), tr)
    CZ.podgotovit('win1', 'j3', sha2, str(rep), tr)
    assert [(kopiya(kor, w, j) / 'a.txt').read_text() for w, j in (('win1', 'j1'), ('win2', 'j2'), ('win1', 'j3'))] == ['a1\n', 'a2\n', 'a2\n']
    (kopiya(kor, 'win2', 'j2') / 'a.txt').write_text('ИСПОРЧЕНО\n')                                                 # правка в одной копии
    assert (kopiya(kor, 'win1', 'j1') / 'a.txt').read_text() == 'a1\n' and (kopiya(kor, 'win1', 'j3') / 'a.txt').read_text() == 'a2\n'
    assert sh(kor / CZ.BAZA, 'worktree', 'list').count('\n') == 3                                                      # база + три копии: 4 строки


def test_nezakommichennoe_pravki_udaleniya_dvoichnye_novye(mir):
    rep, kor = mir
    (rep / 'a.txt').write_text('a-pravka\n')
    os.remove(rep / 'b.txt')
    (rep / 'bin.dat').write_bytes(bytes(reversed(range(256))) * 20)
    (rep / 'novyj.py').write_text('print(1)\n')
    (rep / 'sub' / 'novyj2.txt').write_text('n2\n')
    pl = CZ.podgotovit('w', 'j', None, str(rep), Lokalno())
    d = kopiya(kor, 'w', 'j')
    assert (d / 'a.txt').read_text() == 'a-pravka\n' and not (d / 'b.txt').exists() and (d / 'bin.dat').read_bytes() == bytes(reversed(range(256))) * 20
    assert (d / 'novyj.py').read_text() == 'print(1)\n' and (d / 'sub' / 'novyj2.txt').read_text() == 'n2\n'
    assert pl['novyh_failov'] == 2 and pl['izmeneno_na_cpu1'] == 5                                                      # a, b, bin, +2 новых


def test_drugoj_sha_ne_poluchaet_chuzhie_pravki_golovy(mir):
    rep, kor = mir
    sha1 = sh(rep, 'rev-parse', 'HEAD')
    (rep / 'a.txt').write_text('a2\n')
    sh(rep, 'commit', '-qam', 'm2')
    (rep / 'a.txt').write_text('a3-ne-zakommicheno\n')
    (rep / 'novyj.py').write_text('x\n')
    pl = CZ.podgotovit('w', 'staryj', sha1, str(rep), Lokalno())
    d = kopiya(kor, 'w', 'staryj')
    assert (d / 'a.txt').read_text() == 'a1\n' and not (d / 'novyj.py').exists() and pl['izmeneno_na_cpu1'] == 0 and 'не взяты' in pl['pravki']


def test_sekrety_i_kesh_ne_edut_dazhe_esli_otslezhivayutsya(mir):
    rep, kor = mir
    (rep / '.env').write_text('S=1\n')
    sh(rep, 'add', '-f', '.env')
    sh(rep, 'commit', '-qm', 'tracked env')                                                                            # секрет уже в истории — это вне нашей власти
    (rep / '.env').write_text('S=2-novoe\n')                                                                           # правка отслеживаемого секрета
    (rep / '.env.local').write_text('T=1\n')
    (rep / 'k.pem').write_text('KEY\n')
    (rep / 'node_modules').mkdir()
    (rep / 'node_modules' / 'x.js').write_text('x\n')
    (rep / 'a').mkdir()
    (rep / 'a' / '.cache').mkdir()
    (rep / 'a' / '.cache' / 'y').write_text('y\n')
    (rep / 'venv-x').mkdir()
    (rep / 'venv-x' / 'z').write_text('z\n')
    (rep / 'big.bin').write_bytes(b'0' * (CZ.MAKS_FAJL_MB * 1024 * 1024 + 1))
    os.symlink('/etc/passwd', rep / 'lnk')
    (rep / 'ok.txt').write_text('ok\n')
    pl = CZ.podgotovit('w', 'j', None, str(rep), Lokalno())
    d = kopiya(kor, 'w', 'j')
    assert (d / 'ok.txt').exists()
    for n in ('.env.local', 'k.pem', 'node_modules', 'a/.cache', 'venv-x', 'big.bin', 'lnk'):
        assert not (d / n).exists(), n
    assert (d / '.env').read_text() == 'S=1\n'                                                                         # правка секрета не поехала: осталась закоммиченная версия
    assert pl['novyh_failov'] == 1 and sum(pl['propushcheno'].values()) >= 5 and 'ссылка' in pl['propushcheno']


def test_vtoroe_zadanie_shlyot_tolko_novoe_zerkalo_main(mir):
    rep, kor = mir
    tr = Lokalno()
    p1 = CZ.podgotovit('w', 'j1', None, str(rep), tr)
    assert p1['bundle_polnyj'] is True and p1['bundle_bajt'] > 0
    (rep / 'a.txt').write_text('a-v2\n')
    sh(rep, 'commit', '-qam', 'm2')
    p2 = CZ.podgotovit('w', 'j2', None, str(rep), tr)
    assert p2['bundle_polnyj'] is False and p2['bundle_bajt'] < p1['bundle_bajt']                                      # уже имеющееся на cpu1 не едет
    sha = sh(rep, 'rev-parse', 'HEAD')
    p3 = CZ.podgotovit('w2', 'j3', sha, str(rep), tr)
    assert p3['head'] == sha and p3['bundle_polnyj'] is False


def test_unikalnye_imena_vhoda_i_bundle(mir):
    rep, kor = mir
    tr = Lokalno()
    CZ.podgotovit('w', 'j', None, str(rep), tr)
    CZ.ochistit('w', 'j', tr)
    CZ.podgotovit('w', 'j', None, str(rep), tr)
    vhody = [k for n, k, _ in tr.faily if n == 'reestr.json']
    assert len(vhody) == 2 and vhody[0] != vhody[1] and all(os.path.basename(v).startswith('w__j__') for v in vhody)         # один и тот же job — два разных каталога входа


def test_est_takoe_zadanie_i_malo_mesta_otkaz_bez_sleda(mir, monkeypatch):
    rep, kor = mir
    tr = Lokalno()
    CZ.podgotovit('w', 'j', None, str(rep), tr)
    with pytest.raises(CZ.Oshibka, match='уже есть'):
        CZ.podgotovit('w', 'j', None, str(rep), tr)
    monkeypatch.setattr(CZ, 'MIN_SVOBODNO_GB', 10 ** 7)
    with pytest.raises(CZ.Oshibka, match='мало места'):
        CZ.podgotovit('w', 'drugoj', None, str(rep), tr)
    assert not kopiya(kor, 'w', 'drugoj').exists()


def test_plohie_imena_do_lyubogo_obrashcheniya_k_cpu1(mir):
    rep, kor = mir

    class Nel:
        def run(self, *a, **k):
            raise AssertionError('к cpu1 обращаться нельзя')
        put = run
    for okno, job in (('../x', 'j'), ('w', 'a b'), ('.reestr', 'j'), ('w', ';rm -rf /'), ('', 'j'), ('w', '-x'), ('w', 'a' * 49)):
        with pytest.raises(CZ.Oshibka):
            CZ.podgotovit(okno, job, None, str(rep), Nel())
        with pytest.raises(CZ.Oshibka):
            CZ.ochistit(okno, job, Nel())


def test_proba_nichego_ne_otpravlyaet_i_ne_trogaet_ssylki(mir):
    rep, kor = mir
    (rep / 'new.txt').write_text('n\n')
    refs_do = sh(rep, 'for-each-ref')
    pl = CZ.podgotovit('w', 'j', None, str(rep), None, proba=True)
    assert pl['proba'] and pl['novyh_failov'] == 1 and pl['put'] == str(kor / 'jobs' / 'w' / 'j')
    assert sh(rep, 'for-each-ref') == refs_do and not (kor / 'jobs').exists()


def test_neudachnoe_nalozhenie_snimaet_kopiyu(mir):
    rep, kor = mir
    (rep / 'a.txt').write_text('a-pravka\n')

    class Lomaet(Lokalno):
        def put(self, lokalno, udalenno):
            if udalenno.endswith('pravki.patch'):
                with open(lokalno, 'rb') as f, open(udalenno, 'wb') as g:
                    g.write(f.read()[:-40] + b'GARBAGE')                                                              # испорченный патч
                return
            super().put(lokalno, udalenno)
    with pytest.raises(CZ.Oshibka, match='копия снята'):
        CZ.podgotovit('w', 'j', None, str(rep), Lomaet())
    assert not kopiya(kor, 'w', 'j').exists() and not (kor / 'jobs' / '.reestr' / 'w__j.json').exists() and not list((kor / 'jobs-in').iterdir())
    assert sh(kor / CZ.BAZA, 'for-each-ref', 'refs/jobs/') == ''


def test_sboj_peredachi_ne_ostavlyaet_kataloga_vhoda(mir):
    rep, kor = mir

    class Rvyot(Lokalno):
        def put(self, lokalno, udalenno):
            raise CZ.Oshibka('сеть оборвалась')
    with pytest.raises(CZ.Oshibka, match='сеть оборвалась'):
        CZ.podgotovit('w', 'j', None, str(rep), Rvyot())
    assert not list((kor / 'jobs-in').iterdir()) and not kopiya(kor, 'w', 'j').exists()


def test_ochistit_snimaet_kopiyu_ssylki_reestr_i_ne_trogaet_zanyatuyu(mir):
    rep, kor = mir
    tr = Lokalno()
    CZ.podgotovit('w', 'j1', None, str(rep), tr)
    CZ.podgotovit('w', 'j2', None, str(rep), tr)
    d1, d2 = kopiya(kor, 'w', 'j1'), kopiya(kor, 'w', 'j2')
    zanyat = subprocess.Popen(['sleep', '30'], cwd=d2)
    try:
        time.sleep(0.2)
        with pytest.raises(CZ.Oshibka, match='работают процессы'):
            CZ.ochistit('w', 'j2', tr)
        assert d2.exists()
    finally:
        zanyat.terminate()
        zanyat.wait()
    assert CZ.ochistit('w', 'j1', tr)['snyato'] and not d1.exists() and d2.exists()
    assert not (kor / 'jobs' / '.reestr' / 'w__j1.json').exists() and (kor / 'jobs' / '.reestr' / 'w__j2.json').exists()
    refs = sh(kor / CZ.BAZA, 'for-each-ref', 'refs/jobs/')
    assert 'w/j1/' not in refs and 'w/j2/code' in refs
    with pytest.raises(CZ.Oshibka, match='нет в реестре'):
        CZ.ochistit('w', 'j1', tr)                                                                                     # повторно/чужое — не трогаем
    assert [z['job'] for z in CZ.spisok(tr)] == ['j2']


def test_v_kode_net_obshchego_checkout():
    src = open(os.path.join(KORNI, 'tools', 'azure', 'cpu', 'cpu_zadanie.py'), encoding='utf-8').read()
    assert "'checkout'" not in src and '"checkout"' not in src and ' checkout ' not in src.split('"""')[2]


# ── a1 (28.12): суточная уборка, копии старого диспетчера, установка на cpu1 ──────────────────────────────────────────────────────
def _data(kor, okno, job, kogda):
    f = kor / 'jobs' / '.reestr' / f'{okno}__{job}.json'
    z = __import__('json').loads(f.read_text())
    z['sozdano'] = kogda
    f.write_text(__import__('json').dumps(z) + '\n')


def test_ubrat_starye_tolko_starshe_sutok_i_bez_processov(mir):
    rep, kor = mir
    tr = Lokalno()
    for okno, job in (('w1', 'staroe'), ('w1', 'svezhee'), ('w2', 'zanyato'), ('w2', 'bitoe')):
        CZ.podgotovit(okno, job, None, str(rep), tr)
    _data(kor, 'w1', 'staroe', '2026-01-01T00:00:00Z')
    _data(kor, 'w2', 'zanyato', '2026-01-01T00:00:00Z')
    _data(kor, 'w2', 'bitoe', 'вчера')
    p = subprocess.Popen(['sleep', '60'], cwd=kopiya(kor, 'w2', 'zanyato'))      # 60, не 4: на загруженной cpu1 за 4 с процесс успевал уйти (Z3366)
    try:
        itog = CZ.ubrat_starye(tr, 24)
    finally:
        p.terminate()
        p.wait()
    assert itog['snyato'] == ['w1/staroe']
    assert any(x.startswith('w2/zanyato') and 'процессы' in x for x in itog['ostavleno']) and any(x.startswith('w2/bitoe') and 'даты' in x for x in itog['ostavleno'])
    assert not kopiya(kor, 'w1', 'staroe').exists() and kopiya(kor, 'w1', 'svezhee').is_dir() and kopiya(kor, 'w2', 'zanyato').is_dir()
    assert not (kor / 'jobs' / '.reestr' / 'w1__staroe.json').exists()
    assert CZ.ubrat_starye(tr, 24)['snyato'] == ['w2/zanyato']                     # процесс ушёл — снимается в следующий раз


def test_ochistit_kopiyu_starogo_dispetchera_bez_reestra(mir):
    rep, kor = mir
    tr = Lokalno()
    sha = sh(rep, 'rev-parse', 'HEAD')
    sh(kor, 'init', '-q', '--bare', 'base.git')
    sh(kor / 'base.git', 'fetch', '-q', str(rep), 'HEAD:refs/jobs/old/j1')
    (kor / 'jobs' / 'old').mkdir(parents=True)
    sh(kor / 'base.git', 'worktree', 'add', '-q', '--detach', str(kopiya(kor, 'old', 'j1')), sha)
    with pytest.raises(CZ.Oshibka, match='нет в реестре'):
        CZ.ochistit('old', 'j1', tr)                                                # без явного слова — не трогаем
    with pytest.raises(CZ.Oshibka, match='нет в базе'):
        CZ.ochistit('old', 'j2', tr, baza='base.git', bez_reestra=True)
    with pytest.raises(CZ.Oshibka, match='база'):
        CZ.ochistit('old', 'j1', tr, baza='../x', bez_reestra=True)
    assert CZ.ochistit('old', 'j1', tr, baza='base.git', bez_reestra=True)['snyato']
    assert not kopiya(kor, 'old', 'j1').exists() and sh(kor / 'base.git', 'for-each-ref', 'refs/jobs/') == ''
    assert '\n' not in sh(kor / 'base.git', 'worktree', 'list')
    assert CZ.main(['ochistit', '--okno', 'old', '--job', 'j1', '--lokalno', '--baza', 'base.git']) == 2      # --baza без --bez-reestra


def test_ustanovit_uborku_odna_stroka_crona_chuzhie_ne_trogaet(mir, tmp_path, monkeypatch):
    rep, kor = mir
    b = tmp_path / 'bin'
    b.mkdir()
    (b / 'crontab').write_text('#!/bin/bash\nif [ "$1" = "-l" ]; then cat "$CRONTAB_F" 2>/dev/null || exit 1; elif [ "$1" = "-" ]; then t=$(cat); printf "%s\\n" "$t" > "$CRONTAB_F"; fi\n')
    (b / 'crontab').chmod(0o755)
    monkeypatch.setenv('PATH', f'{b}:{os.environ["PATH"]}')
    monkeypatch.setenv('CRONTAB_F', str(tmp_path / 'cron.txt'))
    (tmp_path / 'cron.txt').write_text('*/5 * * * * /home/remlab/zagruzka-zapis.sh\n')
    tr = Lokalno()
    CZ.ustanovit_uborku(tr)
    CZ.ustanovit_uborku(tr, 12)                                                     # повтор — строка заменяется, не добавляется
    t = (tmp_path / 'cron.txt').read_text().splitlines()
    assert t[0] == '*/5 * * * * /home/remlab/zagruzka-zapis.sh' and len(t) == 2
    assert 'ubrat-starye --lokalno --chasov 12' in t[1] and t[1].endswith(CZ.CRON_METKA) and str(kor / 'bin' / 'cpu_zadanie.py') in t[1]
    assert (kor / 'bin' / 'cpu_zadanie.py').read_bytes() == open(CZ.__file__, 'rb').read()


def test_main_ubrat_starye_lokalno_json(mir, capsys):
    rep, kor = mir
    CZ.podgotovit('w1', 'j', None, str(rep), Lokalno())
    assert CZ.main(['ubrat-starye', '--lokalno', '--json']) == 0
    assert __import__('json').loads(capsys.readouterr().out) == {'snyato': [], 'ostavleno': []}
