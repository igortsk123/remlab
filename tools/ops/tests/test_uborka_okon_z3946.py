"""Z3946 · uborka_okon.sh / uborka_okon.py: что снимается, что нет — на временном дереве (git настоящий, процессы настоящие)."""
import importlib.util
import os
import subprocess
import sys
import tarfile
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.join(HERE, '..')
YADRO = os.path.join(OPS, 'uborka_okon.sh')
STAROE = time.time() - 72 * 3600
GIT_ENV = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}


# Z3946 (возврат ведущего): граница директора — a2 (с n41k и blender), стенд a6-stend-*, папки блока Б (снимаются только со словом хозяев)
ZASHCHITA_D = ('a2', 'a6-stend-pg', 'a6-stend-x', 'd1-3f-run', 'd1-n91z', 'a6-demo', 'a16-priemka', 'z209', 'pr-zashchita-1')


def git(*a, cwd=None):
    return subprocess.run(['git', *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout


def sostarit(put):
    """всё внутри — старше 72 ч (и сами папки)"""
    for kor, dirs, files in os.walk(put):
        for x in dirs + files:
            os.utime(os.path.join(kor, x), (STAROE, STAROE), follow_symlinks=False)
    os.utime(put, (STAROE, STAROE))


def papka(koren, imya, fajly=('a.py', 'b.log')):
    d = koren / imya
    d.mkdir()
    for f in fajly:
        (d / f).write_text('x = 1\n')
    return d


def yadro(*a):
    return subprocess.run(['bash', YADRO, *a], capture_output=True, text=True, env=GIT_ENV, timeout=300)


@pytest.fixture
def repo(tmp_path):
    """основной репозиторий с origin (голым) — для копий и клонов"""
    golyj = tmp_path / 'origin.git'
    git('init', '-q', '--bare', '-b', 'main', str(golyj))
    osn = tmp_path / 'osn'
    git('clone', '-q', str(golyj), str(osn))
    (osn / 'f.txt').write_text('1\n')
    git('add', '.', cwd=osn)
    git('commit', '-qm', 'c1', cwd=osn)
    git('push', '-q', 'origin', 'HEAD:main', cwd=osn)
    return osn, golyj


# ---------- cpu1 ----------

@pytest.fixture
def cpu1(tmp_path, repo):
    osn, golyj = repo
    k = tmp_path / 'home'
    k.mkdir()
    papka(k, 'r7')                                     # старое окно, не git — снимается с архивом кода
    papka(k, 'tmp-abc')                                # tmp-* — снимается
    papka(k, 'a4-z183b')                               # окно с задачей — снимается
    for imya in ('z167-n1', 'z116n8', 'a5wx', 'c4-n59', 'a3-p67-q', 'n41', 'a3-n44', 'jobs', 'jobs-baza.git', 'repo', 'venvs', 'remlab-logs', 'arhiv-x', 'foo', 'mnt') + ZASHCHITA_D:
        papka(k, imya)                                 # защищённые и чужие имена — не трогаются
    (k / 'a2' / 'n41k').mkdir()                        # внутри a2 — n41k и blender: защищена вся папка a2
    (k / 'a2' / 'blender').mkdir()
    vl = papka(k, 'r9')                                # есть вложенный .git — вручную
    (vl / 'sub').mkdir()
    git('init', '-q', str(vl / 'sub'))
    git('clone', '-q', str(golyj), str(k / 'a8-q1'))    # чистый клон без своих коммитов — снимается
    git('clone', '-q', str(golyj), str(k / 'a8-q2'))    # клон со своим коммитом — нет
    (k / 'a8-q2' / 'g.txt').write_text('2\n')
    git('add', '.', cwd=k / 'a8-q2')
    git('commit', '-qm', 'svoj', cwd=k / 'a8-q2')
    git('clone', '-q', str(golyj), str(k / 'a8-q3'))    # тоже свой коммит, но bundle есть — снимается
    (k / 'a8-q3' / 'g.txt').write_text('3\n')
    git('add', '.', cwd=k / 'a8-q3')
    git('commit', '-qm', 'svoj', cwd=k / 'a8-q3')
    (k / 'arhiv-a8').mkdir()
    git('bundle', 'create', str(k / 'arhiv-a8' / 'a8-q3.bundle'), '--all', cwd=k / 'a8-q3')
    os.symlink(str(k / 'r7'), str(k / 'r6'))            # ссылка — не трогается
    papka(k, 'a16-n59', ('run.py',))
    (k / 'a16-n59' / 'sub').mkdir()
    (k / 'a16-n59' / 'sub' / 'kreslo.GLB').write_bytes(b'glTF')   # 3D-данные в окне — не в архив кода, значит не трогаем
    sostarit(k)
    papka(k, 'r8')                                     # свежее окно — нет
    return k


def test_zashchita_cpu1_shablon_derzhit_vse_imena_direktora():
    """Шаблон ZASHCHITA сам (а не побочные проверки): каждое имя границы директора защищено, обычное окно — нет."""
    import re
    stroka = next(s for s in open(YADRO, encoding='utf-8') if s.strip().startswith("ZASHCHITA='^(z116n8"))
    shablon = re.search(r"ZASHCHITA='(.+)'", stroka).group(1)
    for n in ZASHCHITA_D + ('pr-zashchita-2', 'a6-stend-pg-2', 'a2', 'z116n8', '.skryto'):
        assert re.match(shablon, n), n
    for n in ('a20', 'a3', 'r7', 'a6-z1', 'd1-a', 'a4-z183b', 'tmp-abc', 'z2090'):
        assert not re.match(shablon, n), n


def test_cpu1_suho_nichego_ne_udalyaet(cpu1):
    do = sorted(os.listdir(cpu1))
    r = yadro('--vid', 'cpu1', '--koren', str(cpu1))
    assert r.returncode == 0, r.stderr
    assert sorted(os.listdir(cpu1)) == do and not (cpu1 / 'uborka-okon.log').exists()
    for n in ('r7', 'tmp-abc', 'a4-z183b', 'a8-q1', 'a8-q3'):
        assert f'проба: {n} ' in r.stdout, n
    assert 'suho cpu1' in r.stdout and '— 5 (' in r.stdout


def test_cpu1_primenit(cpu1):
    r = yadro('--vid', 'cpu1', '--koren', str(cpu1), '--primenit')
    assert r.returncode == 0, r.stderr
    est = set(os.listdir(cpu1))
    for n in ('r7', 'tmp-abc', 'a4-z183b', 'a8-q1', 'a8-q3'):
        assert n not in est, n
    for n in ('z167-n1', 'z116n8', 'a5wx', 'c4-n59', 'a3-p67-q', 'n41', 'a3-n44', 'jobs', 'jobs-baza.git', 'repo', 'venvs', 'remlab-logs', 'arhiv-x',
              'foo', 'mnt', *ZASHCHITA_D, 'r8', 'r9', 'a8-q2', 'r6', 'a16-n59'):
        assert n in est, n
    assert 'ПРОПУСК a16-n59: 3D-данные' in r.stdout
    assert 'ПРОПУСК r8: файл новее 24 ч' in r.stdout
    assert 'ПРОПУСК r9: внутри git' in r.stdout
    assert 'ПРОПУСК a8-q2: коммиты вне remotes' in r.stdout
    tgz = [f for f in os.listdir(cpu1 / 'arhiv-uborka') if f.startswith('r7-')]
    assert len(tgz) == 1
    with tarfile.open(cpu1 / 'arhiv-uborka' / tgz[0]) as t:
        assert t.getnames() == ['r7/a.py']                    # код — да, лог — нет
    zh = (cpu1 / 'uborka-okon.log').read_text()
    assert zh.count(' снято /') == 5 and 'итог: primenit cpu1' in zh


def test_cpu1_process_derzhit(cpu1):
    p1 = subprocess.Popen(['sleep', '120'], cwd=str(cpu1 / 'r7'))                            # cwd внутри
    p2 = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)', str(cpu1 / 'tmp-abc')])   # путь в командной строке
    try:
        time.sleep(0.5)
        r = yadro('--vid', 'cpu1', '--koren', str(cpu1), '--primenit')
    finally:
        p1.kill(), p2.kill()
        p1.wait(), p2.wait()
    assert 'ПРОПУСК r7: процесс внутри' in r.stdout and 'ПРОПУСК tmp-abc: процесс внутри' in r.stdout
    assert (cpu1 / 'r7').is_dir() and (cpu1 / 'tmp-abc').is_dir() and not (cpu1 / 'a4-z183b').exists()


def test_cpu1_porog_chasov(cpu1):
    r = yadro('--vid', 'cpu1', '--koren', str(cpu1), '--chasy', '100', '--primenit')
    assert 'снято 0' in r.stdout and (cpu1 / 'r7').is_dir()


@pytest.mark.parametrize('klyuchi', [['--vid', 'x'], ['--vid', 'cpu1', '--chasy', '2'], ['--vid', 'cpu1', '--chasy', 'abc'], ['--vid', 'cpu1', '--koren', '/'],
                                     ['--vid', 'cpu1', '--koren', '/net/takoj'], ['--vid', 'cpu1', '--chto']])
def test_plohie_klyuchi(klyuchi, tmp_path):
    if '--koren' not in klyuchi:
        klyuchi = klyuchi + ['--koren', str(tmp_path)]
    assert yadro(*klyuchi).returncode == 2


# ---------- pakardev ~/remlab-wt ----------

@pytest.fixture
def wt(tmp_path, repo):
    osn, _ = repo
    k = tmp_path / 'remlab-wt'
    k.mkdir()
    git('worktree', 'add', '-q', '-b', 'b1', str(k / 'r16-z1'), cwd=osn)                  # чистая, ветка есть — снимается
    git('worktree', 'add', '-q', '-b', 'b2', str(k / 'remlab-p21-z2'), cwd=osn)           # имя remlab-* в wt не защищено — снимается
    git('worktree', 'add', '-q', '-b', 'b3', str(k / 'r16-z3'), cwd=osn)                  # грязная — нет
    (k / 'r16-z3' / 'f.txt').write_text('izm\n')
    git('worktree', 'add', '-q', '--detach', str(k / 'r16-z4'), cwd=osn)                  # отсоединённая со своим коммитом — нет
    (k / 'r16-z4' / 'h.txt').write_text('4\n')
    git('add', '.', cwd=k / 'r16-z4')
    git('commit', '-qm', 'svoj', cwd=k / 'r16-z4')
    git('worktree', 'add', '-q', '--detach', str(k / 'r16-z5'), cwd=osn)                  # отсоединённая на коммите ветки main — снимается
    papka(k, '_tmp-a14')                                                                   # не git — в wt не трогается
    sostarit(k)
    git('worktree', 'add', '-q', '-b', 'b6', str(k / 'r16-z6'), cwd=osn)                  # свежая — нет
    return k, osn


def test_wt_primenit(wt):
    k, osn = wt
    r = yadro('--vid', 'wt', '--koren', str(k), '--primenit', '--zhurnal', str(k.parent / 'zh.log'))
    assert r.returncode == 0, r.stderr
    est = set(os.listdir(k))
    assert {'r16-z3', 'r16-z4', 'r16-z6', '_tmp-a14'} <= est, est
    assert not ({'r16-z1', 'remlab-p21-z2', 'r16-z5'} & est), est
    assert 'ПРОПУСК r16-z3: изменения в копии' in r.stdout
    assert 'ПРОПУСК r16-z4: HEAD ни в одной ветке' in r.stdout
    assert 'ПРОПУСК r16-z6: файл новее 48 ч' in r.stdout
    vetki = git('branch', '--format=%(refname:short)', cwd=osn).split()
    assert {'b1', 'b2', 'b3'} <= set(vetki)                                                  # ветки остаются
    spisok = git('worktree', 'list', cwd=osn)
    assert 'r16-z1' not in spisok and 'r16-z3' in spisok
    assert (k.parent / 'zh.log').read_text().count(' снято /') == 3


def test_wt_suho(wt):
    k, _ = wt
    do = sorted(os.listdir(k))
    r = yadro('--vid', 'wt', '--koren', str(k), '--zhurnal', str(k.parent / 'zh.log'))
    assert sorted(os.listdir(k)) == do and not (k.parent / 'zh.log').exists()
    assert 'suho wt' in r.stdout and '— 3 (' in r.stdout


# ---------- обёртка uborka_okon.py ----------

@pytest.fixture
def U(tmp_path, monkeypatch):
    monkeypatch.setenv('UBORKA_OKON_ZHURNAL', str(tmp_path / 'zh-obertka.log'))
    monkeypatch.setenv('UBORKA_OKON_ZAMOK', str(tmp_path / 'z.lock'))
    spec = importlib.util.spec_from_file_location('uborka_okon_z3946', os.path.join(OPS, 'uborka_okon.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_obertka_oba_cherez_yadro(U, cpu1, wt, monkeypatch, tmp_path, capsys):
    k, _ = wt
    monkeypatch.setattr(U, 'KOREN_CPU1', str(cpu1))
    monkeypatch.setattr(U, 'KOREN_WT', str(k))
    monkeypatch.setattr(U, 'cpu1_ssh', lambda: ['bash', '-c'])                # «ssh» — локальный bash с тем же stdin
    assert U.main(['--primenit']) == 0
    out = capsys.readouterr().out
    assert '== cpu1 (код 0)' in out and '== pakardev (код 0)' in out
    assert not (cpu1 / 'r7').exists() and not (k / 'r16-z1').exists()
    zh = (tmp_path / 'zh-obertka.log').read_text()
    assert 'cpu1 код 0: primenit cpu1' in zh and 'pakardev код 0: primenit wt' in zh


def test_obertka_suho_po_umolchaniyu(U, cpu1, monkeypatch, tmp_path):
    monkeypatch.setattr(U, 'KOREN_CPU1', str(cpu1))
    monkeypatch.setattr(U, 'cpu1_ssh', lambda: ['bash', '-c'])
    assert U.main(['--gde', 'cpu1']) == 0
    assert (cpu1 / 'r7').is_dir() and not (tmp_path / 'zh-obertka.log').exists()


def test_obertka_cpu1_nedostupen(U, monkeypatch, tmp_path):
    monkeypatch.setattr(U, 'cpu1_ssh', lambda: ['bash', '-c', 'exit 255', 'x'])
    assert U.main(['--gde', 'cpu1', '--primenit']) == 125
    assert 'cpu1 код 125' in (tmp_path / 'zh-obertka.log').read_text()


def test_obertka_zamok(U, tmp_path, capsys):
    import fcntl
    fd = os.open(str(tmp_path / 'z.lock'), os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        assert U.main(['--gde', 'pakardev']) == 0
    finally:
        os.close(fd)
    assert 'уже идёт' in capsys.readouterr().out


def test_obertka_ssh_iz_azure_run(U):
    s = U.cpu1_ssh()
    assert s[0] == 'ssh' and 'BatchMode=yes' in s
