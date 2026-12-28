"""Z150-n6: ochered-shablon-v2.sh (пробы --suho на временном репозитории, подставной gh) и проверка «зелёный SHA появился на стенде за 15 мин» в dostavka_storozh.
Ничего живого: репозиторий, копии, gh и push-chain — временные; пуша и ожидания CI нет."""
import json
import os
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'direktor'))
import dostavka_storozh as DS  # noqa: E402

SH = ROOT / 'tools' / 'direktor' / 'ochered-shablon-v2.sh'
NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
ENV = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')


def g(cwd, *a):
    return subprocess.run(['git', '-C', str(cwd), *a], capture_output=True, text=True, check=True, env=ENV).stdout.strip()


@pytest.fixture(autouse=True)
def _izolyaciya(tmp_path, monkeypatch):
    """Z150-n7: живое состояние стенда (applied.json), журнал и файл блока сводки тесты не видят."""
    monkeypatch.setenv('DOSTAVKA_STEND_STATE', str(tmp_path / 'net-sostoyaniya'))
    monkeypatch.setenv('DOSTAVKA_STEND', str(tmp_path / 'net-stenda'))
    monkeypatch.setenv('AD2_DOSTAVKA_SVODKA', str(tmp_path / 'blok.json'))


@pytest.fixture
def mir(tmp_path):
    org = tmp_path / 'o.git'
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(org)], check=True)
    w = tmp_path / 'repo'
    subprocess.run(['git', 'clone', '-q', str(org), str(w)], check=True, capture_output=True)
    (w / 'a').write_text('a')
    g(w, 'add', '.')
    g(w, 'commit', '-q', '-m', 'база')
    g(w, 'push', '-q', 'origin', 'HEAD:main')
    g(w, 'fetch', '-q', 'origin')
    return w


def fake_gh(tmp_path, otvet, kod=0):
    p = tmp_path / 'gh'
    p.write_text(f'#!/bin/bash\necho "$@" >> {tmp_path}/gh.log\necho "{otvet}"\nexit {kod}\n')
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def run_sh(mir, tmp_path, pair, gh, suho=True, extra=None):
    env = dict(os.environ, OCHERED_REPO=str(mir), OCHERED_WT_ROOT=str(tmp_path / 'wts'), OCHERED_PUSH_CHAIN='/bin/false', OCHERED_KOD=str(ROOT / 'tools/direktor'),
               OCHERED_GH=gh, DOSTAVKA_ZHURNAL=str(tmp_path / 'dz.json'), PUSH_OCHERED=str(tmp_path / 'po.json'), **(extra or {}))
    return subprocess.run(['bash', str(SH)] + (['--suho'] if suho else []) + [pair], capture_output=True, text=True, env=env, timeout=120)


def test_sintaksis_i_net_90_sekund_i_zagolovka():
    s = '\n'.join(x for x in SH.read_text(encoding='utf-8').splitlines() if not x.lstrip().startswith('#'))             # только код, без комментариев
    assert subprocess.run(['bash', '-n', str(SH)]).returncode == 0
    assert 'sleep 90' not in s and 'git log --format=%B' not in s and '--commit "$head"' in s and 'merge-base --is-ancestor "$posle" origin/main' in s


def test_suho_kommit_ne_v_main_i_vorota_po_head(mir, tmp_path):
    g(mir, 'checkout', '-q', '-b', 'rab')
    (mir / 'b').write_text('b')
    g(mir, 'add', '.')
    g(mir, 'commit', '-q', '-m', 'Z1')
    sha = g(mir, 'rev-parse', 'HEAD')
    wt = tmp_path / 'wts' / 'cp'
    g(mir, 'worktree', 'add', '-q', '--detach', str(wt), sha)
    r = run_sh(mir, tmp_path, f'cp:{sha}', fake_gh(tmp_path, 'completed success'))
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'CI на ' in r.stdout and 'НЕ в main' in r.stdout and '--suho: проба закончена' in r.stdout
    head = g(mir, 'rev-parse', 'origin/main')
    assert f'--commit {head}' in (tmp_path / 'gh.log').read_text()                          # ворота — по HEAD main
    assert not (tmp_path / 'dz.json').exists() and not (tmp_path / 'po.json').exists()      # --suho ничего не пишет


def test_suho_kommit_v_main_po_sha(mir, tmp_path):
    sha = g(mir, 'rev-parse', 'HEAD')
    wt = tmp_path / 'wts' / 'cp'
    g(mir, 'worktree', 'add', '-q', '--detach', str(wt), sha)
    r = run_sh(mir, tmp_path, f'cp:{sha}', fake_gh(tmp_path, 'completed success'))
    assert 'В MAIN' in r.stdout and 'по SHA' in r.stdout and r.returncode == 0


def test_otkaz_api_stop_5_i_stroka_v_zhurnal(mir, tmp_path):
    sha = g(mir, 'rev-parse', 'HEAD')
    wt = tmp_path / 'wts' / 'cp'
    g(mir, 'worktree', 'add', '-q', '--detach', str(wt), sha)
    r = run_sh(mir, tmp_path, f'cp:{sha}', fake_gh(tmp_path, '', kod=1), suho=False)
    assert r.returncode == 5 and 'СТОП (код 5)' in r.stdout and 'очередь готова' not in r.stdout
    d = json.load(open(tmp_path / 'dz.json'))['zapisi']
    assert d[sha]['stop'].startswith('gh run list не ответил')
    z = json.load(open(tmp_path / 'po.json'))['zapisi'][0]
    assert z['sha'] == sha and z['status'] == 'ne_proshel'


def test_krasnyj_ci_stop_4_krome_pochinki(mir, tmp_path):
    sha = g(mir, 'rev-parse', 'HEAD')
    wt = tmp_path / 'wts' / 'cp'
    g(mir, 'worktree', 'add', '-q', '--detach', str(wt), sha)
    r = run_sh(mir, tmp_path, f'cp:{sha}', fake_gh(tmp_path, 'completed failure'), suho=False)
    assert r.returncode == 4 and 'пушить только починку' in r.stdout
    rs = run_sh(mir, tmp_path, f'cp:{sha}', fake_gh(tmp_path, 'completed failure'), suho=True)
    assert rs.returncode == 0 and 'было бы СТОП, код 4' in rs.stdout


def test_push_ne_proshel_kod_3_i_ne_v_main(mir, tmp_path):
    g(mir, 'checkout', '-q', '-b', 'rab')
    (mir / 'b').write_text('b')
    g(mir, 'add', '.')
    g(mir, 'commit', '-q', '-m', 'Z1')
    sha = g(mir, 'rev-parse', 'HEAD')
    g(mir, 'worktree', 'add', '-q', '--detach', str(tmp_path / 'wts' / 'cp'), sha)
    r = run_sh(mir, tmp_path, f'cp:{sha}', fake_gh(tmp_path, 'completed success'), suho=False)         # push-chain = /bin/false → rc=1
    assert r.returncode == 3 and 'очередь готова' not in r.stdout
    z = json.load(open(tmp_path / 'po.json'))['zapisi'][0]
    assert z['sha'] == sha and z['sha_posle'] == sha and z['status'] == 'konflikt'


def test_stop_zhurnal_daet_trevogu_direktoru(tmp_path):
    zh = DS.Zhurnal(str(tmp_path / 'z.json'))
    DS.stop(zh, 'ochered', 'gh run list не ответил (API)', now=NOW)
    out = DS.obnovit(zh, repo=str(tmp_path), now=NOW + timedelta(minutes=1), hod=[], ochered={}, stend=None)
    assert out and 'очередь пушей остановлена' in out[0]
    assert DS.obnovit(zh, repo=str(tmp_path), now=NOW + timedelta(minutes=2), hod=[], ochered={}, stend=None) == []        # повтор не чаще 3 ч


def test_stend_iz_otveta_health(tmp_path):
    (tmp_path / 'infra/test-env').mkdir(parents=True)
    (tmp_path / 'infra/test-env/stend.sh').write_text('x')
    sha = 'a' * 40

    def run_ok(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout=f'какой-то шум\n{{"ok": true, "version": "{sha}"}}\n', stderr='')
    assert DS.stend_iz_otveta(str(tmp_path), run=run_ok) == sha

    def run_bad(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, stdout='ОТКАЗ: нет сокета стенда', stderr='')
    assert DS.stend_iz_otveta(str(tmp_path), run=run_bad) is None
    assert DS.stend_iz_otveta(str(tmp_path / 'net')) is None


def _g(cwd, *a):
    return g(cwd, *a)


def test_zelenyj_sha_ne_poyavilsya_na_stende_za_15_min(mir, tmp_path):
    base = g(mir, 'rev-parse', 'HEAD')
    (mir / 'b').write_text('b')
    g(mir, 'add', '.')
    g(mir, 'commit', '-q', '-m', 'Z144')
    sha = g(mir, 'rev-parse', 'HEAD')
    g(mir, 'push', '-q', 'origin', 'HEAD:main')
    g(mir, 'fetch', '-q', 'origin')
    zh = DS.Zhurnal(str(tmp_path / 'z.json'))
    ev = [(NOW - timedelta(minutes=5), 'h', 'READY ' + sha, [sha], 'Z144')]
    kw = dict(repo=str(mir), hod=ev, ochered={})
    assert DS.obnovit(zh, now=NOW, stend=base, **kw) == []                                           # сторож впервые увидел сдачу в main
    assert DS.obnovit(zh, now=NOW + timedelta(minutes=10), stend=base, **kw) == []                  # 10 мин — рано
    out = DS.obnovit(zh, now=NOW + timedelta(minutes=16), stend=base, **kw)
    assert len(out) == 1 and 'не на стенде' in out[0] and base[:9] in out[0]
    assert DS.obnovit(zh, now=NOW + timedelta(minutes=20), stend=sha, **kw) == []                   # правка появилась на стенде — тихо
    z = zh.chitat()[sha]
    assert z['na_stende'] is True and z['stend'] == sha and z['stend_ts']


def test_stend_molchit_trevoga_net_otveta(mir, tmp_path):
    (mir / 'b').write_text('b')
    g(mir, 'add', '.')
    g(mir, 'commit', '-q', '-m', 'Z144')
    sha = g(mir, 'rev-parse', 'HEAD')
    g(mir, 'push', '-q', 'origin', 'HEAD:main')
    g(mir, 'fetch', '-q', 'origin')
    zh = DS.Zhurnal(str(tmp_path / 'z.json'))
    ev = [(NOW - timedelta(minutes=5), 'h', 'READY ' + sha, [sha], 'Z144')]
    DS.obnovit(zh, repo=str(mir), now=NOW, hod=ev, ochered={}, stend=None)
    out = DS.obnovit(zh, repo=str(mir), now=NOW + timedelta(minutes=16), hod=ev, ochered={}, stend=None)
    assert len(out) == 1 and 'стенд не отвечает' in out[0]
