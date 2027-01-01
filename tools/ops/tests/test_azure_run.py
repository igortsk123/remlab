"""Z172-n18 (1): диспетчер r → куда идёт команда (без ssh)."""
import importlib.util
import os
import signal
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
spec = importlib.util.spec_from_file_location('azure_run', os.path.join(HERE, '..', 'azure_run.py'))
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)


@pytest.fixture(autouse=True)
def _bez_byudzheta_cpu(monkeypatch):
    """Z3949: эти тесты проверяют выбор места и отказы, не очередь; бюджет CPU (na_azure_byudzhet) проверяет test_na_azure_byudzhet_z3949 — здесь без него, без записей в ~/remlab-logs"""
    monkeypatch.setenv('NA_AZURE_BEZ_BYUDZHETA', '1')


@pytest.mark.parametrize('cmd', [
    'git status', 'git log --oneline -3 origin/main', 'git grep -n foo -- tools', 'cat ~/remlab-logs/x.md | head -5', 'ls tools/ops && wc -l a.txt',
    'cd ~/remlab-wt/a && git diff --stat', 'printf "%s\\n" x >> hod.txt', 'git -c user.email=a commit -m x',
    'python3 tools/scout/memory-audit.py --check', 'python3 tools/ops/prepush_check.py --dry',
])
def test_legkoe_na_pakardev(cmd):
    assert A.reshit(cmd)[0] == 'pakardev', cmd


@pytest.mark.parametrize('cmd', [
    'pnpm test', 'pnpm -s typecheck', 'pnpm exec playwright test -c x.ts', 'pnpm e2e', 'npx vitest run', 'pytest -n 4 tools/scout/tests',
    'pytest tools/ops/tests', 'next dev -p 3000', 'pnpm build', 'tsc --noEmit', 'docker build -t x .', 'python3 experiment.py', 'node tools/foo.mjs',
    'bash tools/ops/prepush-check.sh', 'python3 tools/ops/prepush_check.py --base origin/main',
])
def test_tyazheloe_na_cpu1(cmd):
    assert A.reshit(cmd)[0] == 'cpu1', cmd


def test_smeshannoe_otkaz():
    k, p = A.reshit('sed -i s/a/b/ f.ts && pnpm test')
    assert k == 'otkaz' and 'раздели' in p
    assert A.reshit('git add -A && git commit -m x && pnpm -s typecheck')[0] == 'otkaz'


def test_neizvestnoe_na_cpu1_s_podskazkoj():
    k, p = A.reshit('strangetool --x')
    assert k == 'cpu1' and 'LEGKIE' in p


def test_azure_prinuditelno():
    assert A.reshit('git status', azure=True)[0] == 'cpu1'


def test_local_heavy_pravila():
    kw = dict(local_heavy=True, reason='T-1', mem_avail_gb=9, swap_used_gb=1)
    assert A.reshit('pnpm test', role='рабочий', **kw)[0] == 'otkaz'
    assert A.reshit('pnpm test', role='директор', **dict(kw, reason=' '))[0] == 'otkaz'
    assert A.reshit('pnpm test', role='директор', **dict(kw, mem_avail_gb=2))[0] == 'otkaz'
    assert A.reshit('pnpm test', role='директор', **dict(kw, swap_used_gb=9))[0] == 'otkaz'
    assert A.reshit('pnpm test', role='директор', **kw) == ('pakardev-tyazheloe', 'T-1')
    assert A.reshit('pnpm test', role='ведущий', **kw)[0] == 'pakardev-tyazheloe'


def test_main_proba_i_otkaz(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(A, 'OTKAZY', str(tmp_path / 'otk.log'))
    assert A.main(['--proba', '--', 'pnpm', 'test']) == 0
    assert capsys.readouterr().out.startswith('cpu1')
    assert A.main(['--', 'sed -i s/a/b/ f && pnpm test']) == 126
    assert 'отказ' in (tmp_path / 'otk.log').read_text()
    assert A.main([]) == 127


def test_cpu1_nedostupen_ne_vozvrashchaet_na_pakardev(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(A, 'OTKAZY', str(tmp_path / 'otk.log'))
    monkeypatch.setattr(A, 'dostavit', lambda okno, koren=None: (_ for _ in ()).throw(RuntimeError('нет связи')))
    called = []
    monkeypatch.setattr(A, 'lokalno', lambda c, v=True: called.append(c) or 0)
    assert A.main(['--', 'pnpm test']) == 125
    assert not called and 'НЕ возвращается' in capsys.readouterr().err


def test_lokalno_v_gruppe(monkeypatch):
    seen = {}
    monkeypatch.setattr(A.subprocess, 'call', lambda a, env=None: seen.update(a=a) or 0)
    monkeypatch.setattr(A.os.path, 'exists', lambda p: True)
    A.lokalno('git status')
    assert seen['a'][:4] == ['systemd-run', '--user', '--scope', '-q'] and 'MemoryMax=3G' in seen['a'] and 'MemorySwapMax=512M' in seen['a']


# ── доставка кода на cpu1 (Z172-n18): «cpu1» = локальная папка, ssh подменён на bash ───────────────────────────────────────────────────
import subprocess  # noqa: E402
from pathlib import Path  # noqa: E402


def _git(p, *a):
    return subprocess.run(['git', '-C', str(p), *a], capture_output=True, text=True, check=True,
                          env=dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')).stdout.strip()


@pytest.fixture
def fon(tmp_path):
    """Команда «фоновый сервер»: живёт, пока тест не проверит (sleep 300 — не зависит от нагрузки cpu1), PID пишется ВНЕ копии, по окончании теста гасится.
    Раньше `nohup sleep 4` на загруженной cpu1 успевал кончиться до снятия копии — ложный красный (Z3893)."""
    pidf = tmp_path / 'fon.pid'
    komanda = f'nohup sleep 300 >/dev/null 2>&1 & echo $! > {pidf}'
    yield komanda
    try:
        os.kill(int(pidf.read_text().strip()), signal.SIGTERM)
    except (FileNotFoundError, ValueError, ProcessLookupError):
        pass


@pytest.fixture
def mir(tmp_path, monkeypatch):
    fake = tmp_path / 'fakessh'
    fake.write_text('#!/bin/bash\nexec bash -c "${@: -1}"\n')
    fake.chmod(0o755)
    kor = tmp_path / 'cpu1'
    kor.mkdir()
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    monkeypatch.setattr(A, 'CPU1', [str(fake), '-i', 'k', 'h'])
    monkeypatch.setattr(A, 'KOREN', str(kor))
    monkeypatch.setattr(A, 'MIN_SVOBODNO_GB', 0)
    monkeypatch.setattr(A.Z, 'MIN_SVOBODNO_GB', 0)          # порог диска проверяет cpu_zadanie (а не azure_run): «cpu1» в тесте — настоящая cpu1, на ней бывает 14 ГБ при пороге 15 → ложный 125 (Z3893)
    monkeypatch.setattr(A, 'LOGS_PAKARDEV', str(tmp_path / 'net-logs'))     # настоящий диск pakardev в тест не едет
    monkeypatch.setenv('CPU_ZADANIE_TMP', str(scratch))
    rep = tmp_path / 'rep'
    rep.mkdir()
    _git(rep, 'init', '-q', '-b', 'main')
    (rep / 'a.txt').write_text('a1\n')
    (rep / 'b.txt').write_text('b1\n')
    (rep / '.env').write_text('S=1\n')
    _git(rep, 'add', '-f', '-A')
    _git(rep, 'commit', '-q', '-m', 'm1')
    _git(rep, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    monkeypatch.chdir(rep)
    return rep, kor, scratch


def test_dostavka_unikalnye_papki_pravki_udaleniya_novye_bez_sekretov(mir):
    rep, kor, scratch = mir
    (rep / 'a.txt').write_text('a2\n')
    os.remove(rep / 'b.txt')
    (rep / '.env').write_text('S=2-novoe\n')                  # правка отслеживаемого секрета — не едет
    (rep / '.env.local').write_text('T=1\n')
    (rep / 'node_modules').mkdir()
    (rep / 'node_modules' / 'x.js').write_text('x\n')
    (rep / 'novyj.py').write_text('print(1)\n')
    k1, k2 = A.dostavit('okno1'), A.dostavit('okno1')
    assert k1 != k2 and k1.startswith(str(kor / 'jobs' / 'okno1') + '/')
    for k in (k1, k2):
        d = kor / 'jobs' / 'okno1' / os.path.basename(k)
        assert (d / 'a.txt').read_text() == 'a2\n' and not (d / 'b.txt').exists() and (d / 'novyj.py').read_text() == 'print(1)\n'
        assert (d / '.env').read_text() == 'S=1\n' and not (d / '.env.local').exists() and not (d / 'node_modules').exists()
    assert not list((kor / 'jobs-in').iterdir()) and not list(scratch.iterdir())        # вход на cpu1 и временное у pakardev убраны
    assert len(list((kor / 'jobs' / '.reestr').glob('okno1__*.json'))) == 2                # обе копии — в реестре cpu_zadanie (по нему уборка)


def test_dostavka_plohoe_okno_do_obrashcheniya_k_cpu1(mir, monkeypatch):
    monkeypatch.setattr(A, 'CPU1', ['/nonexistent-ssh'])
    for okno in ('../x', 'a b', ';rm -rf /', '', '-x', 'a' * 49):
        with pytest.raises(RuntimeError, match='окно'):
            A.dostavit(okno)


def test_dostavka_sboj_nalozheniya_snimaet_kopiyu(mir, monkeypatch):
    rep, kor, scratch = mir
    orig = A.Z._git
    monkeypatch.setattr(A.Z, '_git', lambda papka, *a, **kw: b'garbage not a patch\n' if a[:1] == ('diff',) else orig(papka, *a, **kw))
    with pytest.raises(RuntimeError, match='не легли'):
        A.dostavit('okno1')
    assert not list((kor / 'jobs' / 'okno1').iterdir()) and not list((kor / 'jobs-in').iterdir()) and not list(scratch.iterdir())
    assert not list((kor / 'jobs' / '.reestr').iterdir())
    assert _git(kor / 'jobs-baza.git', 'for-each-ref', 'refs/jobs/') == '' and '\n' not in _git(kor / 'jobs-baza.git', 'worktree', 'list')


def test_cpu_kopiya_tot_zhe_istochnik():
    import cpu_kopiya
    assert cpu_kopiya.isklyuchen is A.Z.isklyuchen and cpu_kopiya.IMYA_RX is A.Z.IMYA_RX      # правила «что не едет» — одни (cpu_zadanie)


def test_isklyucheniya_sekrety_i_kesh():
    K = A.Z
    for plohoe in ('.env', 'a/.env.local', 'x/k.pem', 'a/node_modules/x.js', 'venv-x/z', 'a/.cache/y', 'id_rsa', '.claude/settings.json', 'app/prod.env'):
        assert K.isklyuchen(plohoe), plohoe
    for horoshee in ('a.txt', 'tools/x.py', 'env_example.md', 'docs/keys.md'):
        assert K.isklyuchen(horoshee) is None, horoshee


# ── свежий глаз a1 (28.12): ловушки разбора команды ─────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('cmd', [
    'git commit -m "fix; pnpm test later"',          # «;» и «pnpm test» в тексте коммита: коммит уходил на cpu1 и терялся
    "git commit -q -m 'Z172: vitest и pytest -n 4 — починка'",
    'git log --format="%h;%s" -3',                    # «;» в кавычках резал команду, «%s"» — «незнакомая» → cpu1
    'grep -E "foo|bar" app/x.ts',                     # «|» в кавычках
    'grep -n "Остановлен; ключ" lib/lk/gate.ts | head -3',
    'cat a.txt 2>/dev/null | wc -l',
    'FOO=1 BAR="a b" git status',
    'python3 /tmp/a1-pravka.py',                      # скрипт вне репозитория: на cpu1 его нет — pakardev в группе памяти
    'python3 -c "print(1)"',
    'node -e "console.log(1)"',
    'pnpm memory:project-audit',                      # скрипт package.json → node tools/memory-project-audit.mjs → лёгкое
    'pnpm -v',
    'docker ps --format "{{.Names}}"',
    'docker exec a1-z177-pg psql -U remlab -c "select 1"',
    'psql postgres://x@127.0.0.1:55813/remlab -c "select 1"',
    'env | grep -c PATH',
    "echo 'a && pnpm test' > /dev/null",
    'git status && printf "%s\\n" "строка; с | символами" >> hod.txt',
    'ls $(git rev-parse --show-toplevel)/tools',
    'printf "%s\\n" "$((1 + 2))"',
])
def test_lovushki_legkoe(cmd):
    assert A.reshit(cmd) == ('pakardev', ''), cmd


@pytest.mark.parametrize('cmd', [
    'timeout 600 python3 tools/scout/x.py',           # было: «timeout» в LEGKIE → тяжёлое на pakardev
    'env CI=1 python3 tools/x.py',                    # было: «env» в LEGKIE
    'nice -n 10 node tools/x.mjs',
    'nohup python3 tools/x.py',
    'cat $(python3 tools/gen.py)',                    # было: подстановку не смотрели → pakardev
    'echo `node tools/x.mjs`',
    'diff <(python3 tools/a.py) b.txt',
    'ls tools | xargs -n1 python3 tools/x.py',        # было: «xargs» в LEGKIE
    'find tools -name "*.py" -exec python3 {} \\;',
    'bash -c "pnpm -s typecheck"',
    'bash -lc "cd tools && pytest ops/tests"',
    'pnpm typecheck', 'pnpm run e2e', 'pnpm vitest run tests/unit/a', 'pnpm --filter x test', 'npm test', 'npm ci',
    'TEST_DATABASE_URL=postgres://x npx vitest run tests/unit/access-db',
    '/home/pakar/venvs/ci-ops/bin/python -m pytest tools/ops/tests -q',
    'python3 -m pytest tools/ops/tests -q',
    'pnpm test 2>&1 | tail -20',
    'pnpm test > /tmp/a1.log 2>&1; grep -c FAIL /tmp/a1.log',
    'pnpm test | tee /tmp/a1.log',                    # лог в /tmp — не правка рабочей копии (было: отказ из-за tee)
    'docker compose up -d',
    'cd tools && pytest ops/tests',
])
def test_lovushki_tyazheloe(cmd):
    assert A.reshit(cmd)[0] == 'cpu1', cmd


@pytest.mark.parametrize('cmd', [
    'git add -A && python3 tools/build.py',           # было: целиком на cpu1 — git add в копии cpu1
    'python3 /tmp/a1-pravka.py && pnpm test',
    'python3 -c "open(\'x\',\'w\').write(\'1\')" && pnpm -s typecheck',
    'echo x >> hod.txt; npx vitest run',
    'printf "%s\\n" x >> ~/remlab-logs/T/hod.txt && pnpm test',    # журнал pakardev не должен писаться на cpu1
    'pnpm test | tee test-log.txt',
    'sed -ni s/a/b/ f.ts && pnpm test',
    'rm -f x.txt && strangetool',
    'git commit -m "x" && pnpm test',
])
def test_lovushki_otkaz_smeshannoe(cmd):
    k, p = A.reshit(cmd)
    assert k == 'otkaz' and 'раздели' in p, (cmd, p)


def test_neponyatnye_kavychki_otkaz():
    k, p = A.reshit('grep "abc file && pnpm test')
    assert k == 'otkaz' and 'кавычк' in p


def test_leksemy_kavychki_napravleniya_podstanovki():
    lx, podst = A.leksemy("a 'b;c' \"d|e\" 2>/dev/null >&2 $(f g) `h` x\\;y")
    assert [z for v, z, _ in lx if v == 'w'] == ['a', 'b;c', 'd|e', '/dev/null', '2', 'PODSTANOVKA', 'PODSTANOVKA', 'x;y']
    assert podst == ['f g', 'h']
    assert A.leksemy("echo '$(rm x)'")[1] == []                      # в одинарных кавычках — не подстановка
    assert A.leksemy('echo "$(pytest)"')[1] == ['pytest']
    segs, _ = A.segmenty_l('echo a > f.txt 2>&1 && cat < in.txt')
    assert segs == [(['echo', 'a'], ['f.txt']), (['cat'], [])]


def test_bez_obertok():
    assert A.bez_obertok(['timeout', '-k', '5', '600', 'python3', 'x.py']) == ['python3', 'x.py']
    assert A.bez_obertok(['A=1', 'env', '-u', 'X', 'B=2', 'nice', '-n', '5', 'node', 'y']) == ['node', 'y']
    assert A.bez_obertok(['xargs', '-I', '{}', '-P', '4', 'pytest', '{}']) == ['pytest', '{}']
    assert A.bez_obertok(['env']) == []


def test_skript_iz_drugoj_kopii_otkaz(tmp_path):
    drug = tmp_path / 'drug'
    (drug / 'tools').mkdir(parents=True)
    (drug / '.git').write_text('gitdir: /x\n')                       # копия-worktree: .git — файл
    k, p = A.reshit(f'python3 {drug}/tools/x.py', koren=str(tmp_path / 'svoya'))
    assert k == 'otkaz' and f'cd {drug} && python3 tools/x.py' in p
    assert A.reshit(f'python3 {drug}/tools/x.py', koren=str(drug))[0] == 'cpu1'


def test_dlya_cpu1_vedushchij_cd_i_podpapka(tmp_path):
    rep = tmp_path / 'rep'
    (rep / 'tools' / 'ops').mkdir(parents=True)
    (rep / '.git').mkdir()
    assert A.dlya_cpu1(f'cd {rep} && pnpm test', cwd=str(tmp_path)) == (str(rep), '', 'pnpm test')
    assert A.dlya_cpu1(f"cd '{rep}/tools' ; pytest ops", cwd=str(tmp_path)) == (str(rep), 'tools', 'pytest ops')
    assert A.dlya_cpu1('pytest ops/tests', cwd=str(rep / 'tools')) == (str(rep), 'tools', 'pytest ops/tests')     # r из подпапки — та же подпапка на cpu1
    assert A.dlya_cpu1('cd ops && pytest tests', cwd=str(rep / 'tools')) == (str(rep), 'tools/ops', 'pytest tests')
    for plohaya in (f'pnpm test && cd {tmp_path} && pytest', 'pnpm test; cd ~ ; pytest', 'pnpm test && cd - && x'):
        with pytest.raises(A.Otkaz, match='посреди команды'):
            A.dlya_cpu1(plohaya, cwd=str(rep))
    with pytest.raises(A.Otkaz, match='не копия git'):
        A.dlya_cpu1(f'cd {tmp_path} && pnpm test', cwd=str(rep))
    with pytest.raises(A.Otkaz, match='нет на pakardev'):
        A.dlya_cpu1(f'cd {tmp_path}/net && pnpm test', cwd=str(rep))


def test_main_pustaya_dlinnaya_bez_znacheniya(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(A, 'OTKAZY', str(tmp_path / 'otk.log'))
    called = []
    monkeypatch.setattr(A, 'lokalno', lambda c, v=True: called.append(c) or 0)
    assert A.main(['--']) == 127 and A.main(['--', '  ']) == 127                       # было: пустая команда → bash -c '' → 0
    assert A.main(['--okno', '--', 'git status']) == 127                               # было: IndexError
    assert A.main(['--', 'echo ' + 'я' * 40_000]) == 126 and 'файл' in capsys.readouterr().err
    assert not called


def test_main_ne_git_papka_otkaz_126_a_ne_125(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(A, 'OTKAZY', str(tmp_path / 'otk.log'))
    monkeypatch.setattr(A, 'CPU1', ['/nonexistent-ssh'])
    monkeypatch.chdir(tmp_path)
    assert A.main(['--', 'pnpm test']) == 126 and 'не копия git' in capsys.readouterr().err


def test_cpu1_nedostupen_nastoyashchij_ssh_125(mir, monkeypatch, capsys):
    rep, kor, scratch = mir
    monkeypatch.setattr(A, 'OTKAZY', str(scratch.parent / 'otk.log'))
    monkeypatch.setattr(A, 'CPU1', ['false'])                                          # как AZURE_RUN_HOST=неверный: ssh не дошёл
    called = []
    monkeypatch.setattr(A, 'lokalno', lambda c, v=True: called.append(c) or 0)
    assert A.main(['--okno', 'o1', '--', 'pnpm test']) == 125
    assert not called and 'НЕ возвращается' in capsys.readouterr().err


def test_na_cpu1_kod_vozvrata_cd_i_preduprezhdenie_o_pravke(mir, capfd, monkeypatch, fon):
    monkeypatch.setenv('NA_AZURE_OSTAVIT', '1')                                         # здесь копию читаем после запуска (Z2298: иначе она снимается)
    rep, kor, scratch = mir
    (rep / 'tools').mkdir()
    (rep / 'tools' / 't.txt').write_text('t\n')
    assert A.na_cpu1('exit 3', 'o1', str(rep)) == 3
    assert A.na_cpu1('cd / && test -d /proc', 'o1', str(rep)) == 0                       # cd внутри команды не ломает проверку после
    assert 'изменила файлы' not in capfd.readouterr().err
    assert A.na_cpu1('pwd > gde.txt && echo x >> t.txt', 'o2', str(rep), 'tools') == 0
    err = capfd.readouterr().err
    assert 'изменила файлы' in err and 'НЕ вернутся' in err and 'gde.txt' in err and 't.txt' in err
    d = sorted((kor / 'jobs' / 'o2').iterdir())[0]
    assert (d / 'tools' / 'gde.txt').read_text().strip() == str(d / 'tools')            # команда шла в подпапке копии
    assert not (rep / 'tools' / 'gde.txt').exists()
    assert A.na_cpu1(fon, 'o3', str(rep)) == 0              # фоновый «сервер» пережил команду
    err = capfd.readouterr().err
    assert 'остались процессы' in err and 'sleep 300' in err
    assert A.na_cpu1('timeout 1 sleep 3 & wait $!', 'o3', str(rep)) == 124 and 'остались' not in capfd.readouterr().err


# ── Z2298: копия этого запуска снимается с cpu1 сразу после команды ─────────────────────────────────────────────────────────────────────

def _est_kopii(kor, okno):
    d = kor / 'jobs' / okno
    return list(d.iterdir()) if d.exists() else []


def _chisto(kor, okno):
    """после запуска: ни папки job, ни записи реестра, ни ссылки refs/jobs, ни worktree в базе."""
    baza = kor / 'jobs-baza.git'
    return (not _est_kopii(kor, okno) and not list((kor / 'jobs' / '.reestr').iterdir())
            and _git(baza, 'for-each-ref', 'refs/jobs/') == '' and '\n' not in _git(baza, 'worktree', 'list'))


def test_na_cpu1_snimaet_kopiyu_pri_lyubom_kode(mir):
    rep, kor, scratch = mir
    assert A.na_cpu1('true', 'o1', str(rep)) == 0 and _chisto(kor, 'o1')
    assert A.na_cpu1('exit 3', 'o1', str(rep)) == 3 and _chisto(kor, 'o1')               # код команды не теряется
    assert A.na_cpu1('timeout 1 sleep 3 & wait $!', 'o1', str(rep)) == 124 and _chisto(kor, 'o1')


def test_na_cpu1_ostavit_po_slovu(mir, monkeypatch, capfd):
    rep, kor, scratch = mir
    monkeypatch.setenv('NA_AZURE_OSTAVIT', '1')
    assert A.na_cpu1('echo hi', 'o1', str(rep)) == 0
    assert len(_est_kopii(kor, 'o1')) == 1 and len(list((kor / 'jobs' / '.reestr').iterdir())) == 1
    assert 'оставлена' in capfd.readouterr().err
    monkeypatch.setenv('NA_AZURE_OSTAVIT', '0')                                          # только «1» оставляет
    assert A.na_cpu1('echo hi', 'o2', str(rep)) == 0 and not _est_kopii(kor, 'o2')


def test_na_cpu1_snimaet_tolko_svoyu_kopiyu(mir):
    rep, kor, scratch = mir
    chuzhaya = A.dostavit('chuzhoe', str(rep))                                           # другое окно, лежит на cpu1
    assert A.na_cpu1('true', 'o1', str(rep)) == 0
    assert os.path.isdir(chuzhaya) and len(list((kor / 'jobs' / '.reestr').iterdir())) == 1


def test_na_cpu1_sboj_snyatiya_ne_menyaet_kod(mir, monkeypatch, capfd):
    rep, kor, scratch = mir
    monkeypatch.setattr(A.Z, 'ochistit', lambda *a, **kw: (_ for _ in ()).throw(A.Z.Oshibka('нет связи')))
    monkeypatch.setattr(A, 'OTKAZY', str(scratch.parent / 'otk.log'))
    assert A.na_cpu1('exit 7', 'o1', str(rep)) == 7
    err = capfd.readouterr().err
    assert 'не снята' in err and 'нет связи' in err


def test_na_cpu1_zanyato_processami_ne_snimaet_no_ne_oshibka(mir, monkeypatch, capfd, fon):
    rep, kor, scratch = mir
    monkeypatch.setattr(A, 'OTKAZY', str(scratch.parent / 'otk.log'))
    monkeypatch.setattr(A, 'SNYATIE_PAUZY', (0, 0))                                       # Z3848: повторы есть; сервер живёт дольше них
    assert A.na_cpu1(fon, 'o3', str(rep)) == 0              # фоновый «сервер» живёт в копии (fon — Z3893)
    err = capfd.readouterr().err
    assert 'не снята' in err and 'работают процессы' in err and len(_est_kopii(kor, 'o3')) == 1


def test_na_cpu1_obryv_i_taimaut_vse_ravno_snimayut(mir, monkeypatch):
    rep, kor, scratch = mir
    for isk in (subprocess.TimeoutExpired('ssh', 1), KeyboardInterrupt(), OSError('обрыв')):
        snyato = []
        monkeypatch.setattr(A, 'snyat_kopiyu', lambda okno, kor_, s=snyato: s.append((okno, kor_)) or True)
        monkeypatch.setattr(A.subprocess, 'call', lambda *a, _i=isk, **kw: (_ for _ in ()).throw(_i))
        with pytest.raises(type(isk)):
            A.na_cpu1('true', 'o1', str(rep))
        assert len(snyato) == 1 and snyato[0][0] == 'o1' and snyato[0][1].startswith(str(kor / 'jobs' / 'o1') + '/')


def test_dostavka_sboj_posle_podgotovki_snimaet_kopiyu(mir, monkeypatch):
    rep, kor, scratch = mir
    monkeypatch.setattr(A, '_dopolnit', lambda k: (_ for _ in ()).throw(subprocess.TimeoutExpired('ssh', 60)))
    with pytest.raises(subprocess.TimeoutExpired):
        A.dostavit('o1', str(rep))
    assert _chisto(kor, 'o1')


def test_dva_okna_dve_papki(mir):
    rep, kor, scratch = mir
    k1, k2 = A.dostavit('a1-okno', str(rep)), A.dostavit('d1-okno', str(rep))
    assert k1.startswith(str(kor / 'jobs' / 'a1-okno') + '/') and k2.startswith(str(kor / 'jobs' / 'd1-okno') + '/')
    assert _git(kor / 'jobs-baza.git', 'worktree', 'list').count('\n') == 2


# ── страж derzhat_kodom на cpu1: имена ~/remlab-logs pakardev едут в копию, команда видит их через DERZHAT_KODOM_SPISOK ──

def test_spisok_logs_dva_urovnya_tolko_imena(tmp_path):
    lg = tmp_path / 'logs'
    (lg / 'T-1' / 'pod').mkdir(parents=True)
    (lg / 'T-1' / 'a.txt').write_text('sekret-soderzhimoe')
    (lg / 'f.log').write_text('x')
    (lg / 'T-1' / 'pod' / 'glubzhe.txt').write_text('x')
    s = A.spisok_logs(str(lg))
    assert s.splitlines() == ['T-1', 'T-1/a.txt', 'T-1/pod', 'f.log'] and 'sekret' not in s
    assert A.spisok_logs(str(tmp_path / 'net')) == ''


def test_dostavka_vezyot_spisok_logs_i_komanda_ego_vidit(mir, monkeypatch, tmp_path):
    rep, kor, scratch = mir
    lg = tmp_path / 'logs'
    (lg / 'etazhi-walls' / 'zamorozheno-spiski').mkdir(parents=True)
    monkeypatch.setattr(A, 'LOGS_PAKARDEV', str(lg))
    k = A.dostavit('okno1')
    assert (Path(k) / A.SPISOK_LOGS).read_text() == 'etazhi-walls\netazhi-walls/zamorozheno-spiski\n'
    r = subprocess.run(A.CPU1 + [A.komanda_cpu1('printf %s "$DERZHAT_KODOM_SPISOK"', k)], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout == f'{k}/{A.SPISOK_LOGS}', (r.stdout, r.stderr)       # список — не «изменённый файл» копии
    assert "изменила файлы" not in r.stderr, r.stderr
    ig = subprocess.run(["git", "-C", str(Path(A.__file__).resolve().parents[2]), "check-ignore", "-q", A.SPISOK_LOGS])
    assert ig.returncode == 0, "в репо список логов должен быть в .gitignore — иначе снимок копии на cpu1 видит его новым файлом"


def test_dostavka_bez_papki_logov_bez_spiska(mir, monkeypatch):
    monkeypatch.delenv('DERZHAT_KODOM_SPISOK', raising=False)    # под na-azure обёртка сама выставляет переменную; тест проверяет только «без папки логов — без списка»
    rep, kor, scratch = mir
    k = A.dostavit('okno1')
    assert not (Path(k) / A.SPISOK_LOGS).exists()
    r = subprocess.run(A.CPU1 + [A.komanda_cpu1('printf %s "${DERZHAT_KODOM_SPISOK:-net}"', k)], capture_output=True, text=True)
    assert r.stdout == 'net', r.stdout
