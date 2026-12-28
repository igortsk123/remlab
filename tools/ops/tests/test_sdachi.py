"""Z172-n4: защита сданных коммитов (tools/direktor/sdachi.py + дополнение сторожа dostavka_storozh.py).
Настоящий git во временных папках (origin, основной репо, отдельный клон-«копия»); живых журналов, репо и ~/remlab-wt тесты не видят.
Проверяем: сданный коммит закрепляется ссылкой и переживает удаление ветки и gc; SHA, которого нет в основном репо, находится в отдельной копии и подтягивается;
SHA, которого нет нигде, даёт тревогу (раньше строка молча терялась); инвентаризация находит недоставленное, не трогает копии и не поднимает тревог; настоящая строка READY снимает пометку."""
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'direktor'))
import dostavka_storozh as DS  # noqa: E402
import sdachi as SD  # noqa: E402

NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
ENV = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')


def g(cwd, *a):
    return subprocess.run(['git', '-C', str(cwd), *a], capture_output=True, text=True, check=True, env=ENV).stdout.strip()


def kommit(w, imya, tekst, zagolovok):
    (w / imya).write_text(tekst)
    g(w, 'add', '.')
    g(w, 'commit', '-q', '-m', zagolovok)
    return g(w, 'rev-parse', 'HEAD')


def klon(org, kuda):
    subprocess.run(['git', 'clone', '-q', str(org), str(kuda)], check=True, capture_output=True)
    return kuda


@pytest.fixture
def mir(tmp_path, monkeypatch):
    org = tmp_path / 'origin.git'
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(org)], check=True)
    repo = klon(org, tmp_path / 'repo')
    kommit(repo, 'a.txt', 'a\n', 'база')
    g(repo, 'push', '-q', 'origin', 'HEAD:main')
    g(repo, 'fetch', '-q', 'origin')
    wtk = tmp_path / 'wt'
    wtk.mkdir()
    monkeypatch.setenv('SDACHI_WT', str(wtk))
    monkeypatch.setenv('DOSTAVKA_ZHURNAL', str(tmp_path / 'zhivoj.json'))
    monkeypatch.setenv('DOSTAVKA_STEND', str(tmp_path / 'net-stenda'))
    monkeypatch.setenv('PUSH_OCHERED', str(tmp_path / 'net-ocheredi.json'))
    monkeypatch.setattr(SD, 'REPO', str(repo))
    return dict(org=org, repo=repo, wtk=wtk, tmp=tmp_path)


@pytest.fixture
def zh(mir):
    return DS.Zhurnal(str(mir['tmp'] / 'dz.json'))


def sobytie(sha, z='Z144', minut=180, tekst='READY'):
    t = NOW - timedelta(minutes=minut)
    return (t, 'hod.txt', f'Mon 28.12 {t:%H:%M} {z} a1: {tekst} {sha}', [sha], z)


def pr(zh, mir, hod, **kw):
    return DS.obnovit(zh, repo=str(mir['repo']), now=NOW, hod=hod, ochered={}, stend=None, **kw)


# ── разбор строки ──

def test_sha_iz_stroki():
    assert SD.sha_iz_stroki('[16:11] c1 Z172-n4 ГОТОВО ч.1: SHA cde4676254b8 (ветка x)') == ['cde4676254b8']
    assert SD.sha_iz_stroki('READY SHA: 5C14F1B3E') == ['5c14f1b3e']
    assert SD.sha_iz_stroki('ХОД: делаю SHA cde4676') == []                       # не сдача
    assert SD.sha_iz_stroki('ГОТОВО, тесты 1625 passed') == []                     # нет SHA
    assert SD.z_iz_stroki('[16:11] c1 Z172-n4 ГОТОВО') == 'Z172' and SD.z_iz_stroki('без номера') is None
    assert SD.kto_iz_stroki('[16:11] c1 Z177 ГОТОВО') == 'c1'
    assert SD.sha_pohozhie('READY 5c14f1b3e5d0') == ['5c14f1b3e5d0']


# ── закрепление ──

def test_zakrepit_perezhivaet_udalenie_vetki_i_gc(mir):
    repo = mir['repo']
    g(repo, 'checkout', '-q', '-b', 'rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: работа')
    S = SD.Sdachi(repo=str(repo))
    ref = S.zakrepit(sha, 'Z144')
    assert ref == f'refs/remlab/sdacha/Z144-{sha[:12]}' and g(repo, 'rev-parse', ref) == sha
    g(repo, 'checkout', '-q', 'main')
    g(repo, 'branch', '-q', '-D', 'rab')
    g(repo, 'reflog', 'expire', '--expire=now', '--all')
    g(repo, 'gc', '-q', '--prune=now')
    assert g(repo, 'cat-file', '-t', sha) == 'commit'                              # без ссылки gc бы его съел
    assert S.zakrepit(sha, 'Z144') == ref                                          # повтор безвреден


def test_razreshit_repo_kopiya_i_net(mir):
    repo, org = mir['repo'], mir['org']
    kop = klon(org, mir['wtk'] / 'kopiya-1')
    sha_kopii = kommit(kop, 'k.txt', 'k\n', 'только в копии')
    S = SD.Sdachi(repo=str(repo))
    assert S.razreshit(g(repo, 'rev-parse', 'HEAD')[:9])[1] == str(repo)
    assert S.razreshit(sha_kopii[:10]) == (sha_kopii, str(kop))
    assert S.razreshit('deadbeef1234') is None and S.razreshit('zz') is None


def test_zakrepit_podtyagivaet_iz_kopii(mir):
    kop = klon(mir['org'], mir['wtk'] / 'kopiya-1')
    sha = kommit(kop, 'k.txt', 'k\n', 'только в копии')
    S = SD.Sdachi(repo=str(mir['repo']))
    assert S.git(['cat-file', '-e', sha + '^{commit}'])[0] != 0
    ref = S.zakrepit(sha, 'Z9', str(kop))
    assert ref and g(mir['repo'], 'rev-parse', ref) == sha


# ── сторож: закрепление, поиск в копии, «не найден» ──

def test_sdacha_zakreplyaetsya_pri_registracii(mir, zh):
    repo = mir['repo']
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: работа')
    pr(zh, mir, [sobytie(sha)])
    zp = zh.chitat()[sha]
    assert zp['ref'] == f'refs/remlab/sdacha/Z144-{sha[:12]}' and g(repo, 'rev-parse', zp['ref']) == sha


def test_sha_tolko_v_kopii_nahoditsya_i_zakreplyaetsya(mir, zh):
    kop = klon(mir['org'], mir['wtk'] / 'kopiya-1')
    sha = kommit(kop, 'k.txt', 'k\n', 'только в копии')
    out = pr(zh, mir, [sobytie(sha[:10])])
    zp = zh.chitat()[sha]
    assert zp['ref'] and g(mir['repo'], 'cat-file', '-t', sha) == 'commit'
    assert any('READY без очереди' in m for m in out)                              # дальше — обычная жизнь сдачи
    assert not any(k.startswith('?') for k in zh.chitat())


def test_sha_ne_najden_trevoga_ne_srazu_i_ne_povtoryaetsya(mir, zh):
    assert pr(zh, mir, [sobytie('deadbeef1234', minut=2)]) == []                    # <5 мин — ждём
    zh.pravit(lambda zz: zz['?deadbeef1234'].update(ready=(NOW - timedelta(minutes=30)).isoformat()))
    out = pr(zh, mir, [])
    assert len(out) == 1 and 'нет ни в репо, ни в копиях' in out[0] and 'Z144' in out[0]
    assert pr(zh, mir, []) == []                                                    # повтор не чаще 3 ч


def test_sha_ne_najden_otkaz_otpravki_ne_teryaetsya(mir, zh):
    assert pr(zh, mir, [sobytie('deadbeef1234')], otpr=lambda m: 'нет окна') == []
    assert len(pr(zh, mir, [])) == 1


def test_ne_najden_ne_meshaet_drugim_sdacham(mir, zh):
    pr(zh, mir, [sobytie('deadbeef1234')])
    kop = klon(mir['org'], mir['wtk'] / 'kopiya-1')
    sha = kommit(kop, 'k.txt', 'k\n', 'появилась')
    pr(zh, mir, [sobytie(sha[:12])])
    assert '?deadbeef1234' in zh.chitat() and sha in zh.chitat()


# ── инвентаризация ──

def test_inventar_nahodit_nedostavlennoe_i_ne_trogaet_kopii(mir):
    repo = mir['repo']
    g(repo, 'checkout', '-q', '-b', 'z144-rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: работа')
    g(repo, 'checkout', '-q', 'main')
    (repo / 'gryaz.txt').write_text('x')                                            # грязная копия: инвентаризация её не трогает
    res = SD.Sdachi(repo=str(repo)).inventar()
    assert [e['tip'] for e in res] == [sha] and res[0]['z'] == 'Z144' and res[0]['zakrepleno'] is False
    assert (repo / 'gryaz.txt').read_text() == 'x' and res[0]['gryazno'] == []     # ветка без копии — грязи нет
    assert g(repo, 'for-each-ref', 'refs/remlab') == ''                             # без --zakrepit ничего не пишет


def test_inventar_ne_pokazyvaet_dostavlennoe_i_cherry_pick(mir):
    repo = mir['repo']
    g(repo, 'checkout', '-q', '-b', 'a1')
    sha = kommit(repo, 'b.txt', 'b\n', 'работа')
    g(repo, 'checkout', '-q', 'main')
    kommit(repo, 'c.txt', 'c\n', 'чужой коммит')
    g(repo, 'push', '-q', 'origin', 'HEAD:main')
    g(repo, 'fetch', '-q', 'origin')
    g(repo, 'cherry-pick', sha)                                                     # тот же патч, другой SHA — доставлено по patch-id
    g(repo, 'push', '-q', 'origin', 'HEAD:main')
    g(repo, 'fetch', '-q', 'origin')
    assert SD.Sdachi(repo=str(repo)).inventar() == []


def test_inventar_zakrepit_zavodit_zapis_s_pometkoj_i_tihaya(mir, zh):
    repo = mir['repo']
    g(repo, 'checkout', '-q', '-b', 'z144-rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: работа')
    g(repo, 'checkout', '-q', 'main')
    S = SD.Sdachi(repo=str(repo))
    res = S.inventar(zakrepit=True, zh=zh, nova=DS.nova_zapis)
    assert res[0]['zakrepleno'] and res[0]['v_zhurnale']
    zp = zh.chitat()[sha]
    assert zp['pometka'] == 'inventar' and zp['ref'].startswith('refs/remlab/sdacha/Z144-')
    assert g(repo, 'rev-parse', zp['ref']) == sha
    zh.pravit(lambda zz: zz[sha].update(ready=(NOW - timedelta(days=9)).isoformat()))   # давнее любого порога: тревожить нельзя
    assert pr(zh, mir, []) == [] and DS.stroka_obhoda(zh, now=NOW) == ''
    assert S.inventar(zakrepit=True, zh=zh, nova=DS.nova_zapis)[0]['zakrepleno']        # повтор не дублирует
    assert len(zh.chitat()) == 1


def test_nastoyashchij_ready_snimaet_pometku_inventar(mir, zh):
    repo = mir['repo']
    g(repo, 'checkout', '-q', '-b', 'z144-rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z144: работа')
    g(repo, 'checkout', '-q', 'main')
    SD.Sdachi(repo=str(repo)).inventar(zakrepit=True, zh=zh, nova=DS.nova_zapis)
    out = pr(zh, mir, [sobytie(sha, z='Z144', minut=60)])
    zp = zh.chitat()[sha]
    assert zp['pometka'] == '' and zp['ready'] == (NOW - timedelta(minutes=60)).isoformat()
    assert any('READY без очереди' in m for m in out)


def test_inventar_dni_otsekaet_staroe(mir):
    repo = mir['repo']
    g(repo, 'checkout', '-q', '-b', 'staraya')
    (repo / 'b.txt').write_text('b')
    g(repo, 'add', '.')
    subprocess.run(['git', '-C', str(repo), 'commit', '-q', '-m', 'старое'], check=True,
                   env=dict(ENV, GIT_AUTHOR_DATE='2026-01-01T00:00:00Z', GIT_COMMITTER_DATE='2026-01-01T00:00:00Z'))
    g(repo, 'checkout', '-q', 'main')
    S = SD.Sdachi(repo=str(repo))
    assert len(S.inventar()) == 1 and S.inventar(dni=14) == []


def test_cli_inventar_i_zakrepit(mir, capsys):
    repo = mir['repo']
    g(repo, 'checkout', '-q', '-b', 'z7-rab')
    sha = kommit(repo, 'b.txt', 'b\n', 'Z7: работа')
    g(repo, 'checkout', '-q', 'main')
    assert SD.main(['inventar']) == 0
    assert 'не доставлено в origin/main: 1' in capsys.readouterr().out
    assert SD.main(['inventar', '--zakrepit']) == 0 and g(repo, 'for-each-ref', 'refs/remlab').count(sha) == 1
    assert SD.main(['zakrepit', 'Z7', sha[:9]]) == 0 and SD.main(['zakrepit', 'Z7', 'deadbeef1234']) == 3
