"""Уборка копий и pytest-of-* (`tools/ops/uborka_kopij.py`) на временном репозитории: снимает только влитое, чистое, старое и никем не занятое.
  python -m pytest tools/ops/tests/test_uborka_kopij.py -q
"""
import io
import json
import os
import subprocess
import sys
import time

import pytest

OPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, OPS)
import uborka_kopij as U  # noqa: E402


def git(cwd, *a):
    subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a], cwd=cwd, check=True, capture_output=True, text=True)


def sostarit(koren, chasov=100):
    t = time.time() - chasov * 3600
    for dp, dn, fn in os.walk(koren):
        for x in fn + dn:
            os.utime(os.path.join(dp, x), (t, t), follow_symlinks=False)
    os.utime(koren, (t, t))


@pytest.fixture
def stend(tmp_path, monkeypatch):
    for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('GIT_COMMITTER_DATE', '2026-01-01T00:00:00')
    monkeypatch.setenv('REMLAB_VLADELEC', str(tmp_path / 'reestr.json'))
    repo = tmp_path / 'repo'
    repo.mkdir()
    git(repo, 'init', '-q', '-b', 'main')
    (repo / '.gitignore').write_text('vyhod/\nnode_modules/\n')
    (repo / 'kod.txt').write_text('1\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'a', '--date=2026-01-01T00:00:00')
    p = {'starshe_h': 48.0, 'pytest_starshe_h': 24.0, 'pytest_korni': [str(tmp_path / 'tmp')], 'zhurnal': str(tmp_path / 'zh' / 'uborka.log'), 'base': 'main'}

    def kopiya(imya, vetka=None):
        d = tmp_path / imya
        git(repo, 'worktree', 'add', '-q', *(['-b', vetka] if vetka else ['--detach']), str(d))
        return d

    def pusk(primenit, snap=(), sluzhby=''):
        out = io.StringIO()
        rc = U.ubrat(str(repo), primenit, p, fetch=False, out=out, snap=list(snap), v_sluzhbah=sluzhby)
        return rc, out.getvalue()

    return tmp_path, repo, p, kopiya, pusk


def test_snimaet_tolko_bezopasnoe(stend):
    tmp, repo, p, kopiya, pusk = stend
    vlitaya = kopiya('vlitaya', 'f1')
    (vlitaya / 'node_modules').mkdir()
    (vlitaya / 'node_modules' / 'a.js').write_text('x')
    ne_vlitaya = kopiya('ne-vlitaya', 'f2')
    (ne_vlitaya / 'kod.txt').write_text('2\n')
    git(ne_vlitaya, 'commit', '-q', '-am', 'b', '--date=2026-01-01T00:00:00')
    gryaznaya = kopiya('gryaznaya')
    (gryaznaya / 'kod.txt').write_text('3\n')
    novyj_fajl = kopiya('neotslezh')
    (novyj_fajl / 'zametka.txt').write_text('x')
    s_modelyu = kopiya('s-modelyu')
    (s_modelyu / 'vyhod').mkdir()
    (s_modelyu / 'vyhod' / 'm.glb').write_bytes(b'x')
    s_readme = kopiya('s-metkoj')
    (s_readme / 'vyhod').mkdir()
    (s_readme / 'vyhod' / 'README.md').write_text('это хранить')
    tamary = kopiya('tamara-wt')
    zanyataya = kopiya('zanyataya')
    v_sluzhbe = kopiya('v-sluzhbe')
    for d in (vlitaya, ne_vlitaya, gryaznaya, novyj_fajl, s_modelyu, s_readme, tamary, zanyataya, v_sluzhbe):
        sostarit(d)
    molodaya = kopiya('molodaya')
    snap = [{'pid': 1, 'cwd': str(zanyataya), 'cmd': 'bash', 'fds': [], 'pypath': [], 'holder': False}]
    sluzhby = f'[Service]\nWorkingDirectory={v_sluzhbe}\n'

    rc, out = pusk(False, snap, sluzhby)
    assert rc == 0 and f'снял бы {vlitaya}' in out and out.count('снял бы /') == 1, out
    assert vlitaya.is_dir()                                        # сухой режим ничего не трогает
    for slovo in ('коммиты ещё не в main 1', 'есть изменённые файлы 1', 'есть неотслеживаемые файлы 1', 'ценное среди игнорируемых 2',
                  'защита: имя пути 1', 'процесс внутри 1', 'названа в службе, кроне или скрипте прогона 1', 'моложе 48 ч 1'):
        assert slovo in out, (slovo, out)

    rc, out = pusk(True, snap, sluzhby)
    assert rc == 0 and not vlitaya.exists(), out
    assert all(d.is_dir() for d in (ne_vlitaya, gryaznaya, novyj_fajl, s_modelyu, s_readme, tamary, zanyataya, v_sluzhbe, molodaya))
    subprocess.run(['git', 'rev-parse', '--verify', '-q', 'f1'], cwd=repo, check=True, capture_output=True)     # ветка осталась
    stroki = open(p['zhurnal'], encoding='utf-8').read().splitlines()
    assert len(stroki) == 2 and 'сухо' in stroki[0] and 'снято 1' in stroki[1]


def test_kopiya_na_vtorom_diske_po_ssylke(stend):
    tmp, repo, p, kopiya, pusk = stend
    staroe = kopiya('perenesennaya')
    novoe = tmp / 'hdd' / 'perenesennaya'
    novoe.parent.mkdir()
    staroe.rename(novoe)
    staroe.symlink_to(novoe)
    sostarit(novoe)
    rc, out = pusk(True)
    assert rc == 0 and not novoe.exists() and not os.path.lexists(staroe), out


def test_pytest_papki(stend):
    tmp, repo, p, kopiya, pusk = stend
    koren = tmp / 'tmp' / 'T-1' / 'pytest-of-u'
    for imya in ('pytest-1', 'pytest-2', 'pytest-3'):
        (koren / imya / 'x').mkdir(parents=True)
    sostarit(koren / 'pytest-1', 30)
    sostarit(koren / 'pytest-2', 30)
    snap = [{'pid': 1, 'cwd': str(koren / 'pytest-2' / 'x'), 'cmd': 'pytest', 'fds': [], 'pypath': [], 'holder': False}]
    pusk(False, snap)
    assert (koren / 'pytest-1').is_dir()
    rc, out = pusk(True, snap)
    assert rc == 0 and not (koren / 'pytest-1').exists() and (koren / 'pytest-2').is_dir() and (koren / 'pytest-3').is_dir(), out


def test_papka_ischezla_po_hodu(stend, monkeypatch):
    tmp, repo, p, kopiya, pusk = stend
    koren = tmp / 'tmp' / 'pytest-of-u'
    for imya in ('pytest-1', 'pytest-2'):
        (koren / imya).mkdir(parents=True)
    sostarit(koren)
    kopiya('propala')
    nastoyashchaya = U.WP.newest_write

    def propala(path, floor):
        if os.path.basename(path) in ('pytest-1', 'propala'):
            raise FileNotFoundError(path)
        return nastoyashchaya(path, floor)

    monkeypatch.setattr(U.WP, 'newest_write', propala)
    sostarit(tmp / 'propala')
    rc, out = pusk(True)
    assert rc == 0 and (koren / 'pytest-1').is_dir() and not (koren / 'pytest-2').exists(), out
    assert 'изменилась по ходу проверки 1' in out and (tmp / 'propala').is_dir(), out


def test_zhivye_progony(stend):
    tmp, repo, p, kopiya, pusk = stend
    (tmp / 'logs' / 'konveyer-75').mkdir(parents=True)
    (tmp / 'logs' / 'T-1').mkdir()
    po_imeni = kopiya('konveyer-75-wt')
    po_vetke = kopiya('staroe-imya', f"t-{time.strftime('%Y%m%d')}-x")
    v_skripte = kopiya('kod-progona')
    (tmp / 'logs' / 'konveyer-75' / 'pusk.sh').write_text(f'cd {v_skripte} && python3 x.py\n')
    v_zadache = kopiya('logs/T-1/wt')
    svobodnaya = kopiya('svobodnaya')
    for d in (po_imeni, po_vetke, v_skripte, v_zadache, svobodnaya):
        sostarit(d)
    p.update(ne_trogat=['konveyer-75', 't-{segodnya}'], skripty_progonov=[str(tmp / 'logs' / 'konveyer-75')], korni_zadach=[str(tmp / 'logs')])
    snap = [{'pid': 1, 'cwd': str(tmp / 'logs' / 'T-1'), 'cmd': 'bash', 'fds': [], 'pypath': [], 'holder': False}]
    rc, out = pusk(True, snap)
    assert rc == 0 and not svobodnaya.exists() and all(d.is_dir() for d in (po_imeni, po_vetke, v_skripte, v_zadache)), out
    assert 'живой прогон или задача сегодняшнего дня 2' in out and 'живой процесс в папке задачи 1' in out, out


def test_tolko_iz_spiska(stend):
    tmp, repo, p, kopiya, pusk = stend
    odna, drugaya = kopiya('odna'), kopiya('drugaya')
    for d in (odna, drugaya):
        sostarit(d)
    spisok = tmp / 'spisok.tsv'
    spisok.write_text(f'что\tпуть\nкопия\t{odna}\n', encoding='utf-8')
    cfg = tmp / 'cfg.json'
    cfg.write_text(json.dumps({'uborka': {**p, 'ne_trogat': [], 'skripty_progonov': [], 'korni_zadach': []}}), encoding='utf-8')
    assert U.main(['--primenit', '--repo', str(repo), '--config', str(cfg), '--spisok', str(spisok), '--no-fetch']) == 0
    assert not odna.exists() and drugaya.is_dir()


def test_kirillica_sredi_ignoriruemyh(stend):
    tmp, repo, p, kopiya, pusk = stend
    (repo / '.git' / 'info' / 'exclude').write_text('*.glb\n')
    fajl, papka = kopiya('kir-fajl'), kopiya('kir-papka')
    (fajl / 'фото.glb').write_bytes(b'x')
    (papka / 'выход').mkdir()
    (papka / 'выход' / 'm.glb').write_bytes(b'x')
    for d in (fajl, papka):
        sostarit(d)
    rc, out = pusk(True)
    assert rc == 0 and (fajl / 'фото.glb').is_file() and (papka / 'выход' / 'm.glb').is_file(), out
    assert 'ценное среди игнорируемых 2' in out, out


def test_put_iz_git_ne_najden(tmp_path):
    assert 'не найден' in U.cennoe_vnutri(str(tmp_path / 'net-takogo'))


def test_krupnyj_ignoriruemyj_fajl(tmp_path, monkeypatch):
    monkeypatch.setenv('REMLAB_VLADELEC', str(tmp_path / 'reestr.json'))
    f = tmp_path / 'kadr.bin'
    f.write_bytes(b'x' * 2048)
    assert 'крупный файл' in U.cennoe_vnutri(str(f), big_mb=0.001) and U.cennoe_vnutri(str(f)) == ''


def test_pravila_v_repozitorii():
    p = U.pravila(U.PRAVILA)
    assert p['starshe_h'] >= 48 and p['pytest_starshe_h'] >= 24 and p['base'] == 'origin/main'
    with open(U.PRAVILA, encoding='utf-8') as f:
        assert 'uborka' in json.load(f)
