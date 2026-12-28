"""Z180: `zadacha zakryt-po-sha` — закрыть принятое по SHA, уже лежащему в main (случай Z102: сделана, в main, а в журнале ОЧЕРЕДЬ с работой).
Настоящий git во временной папке: ветка main с коммитом A, боковая ветка с коммитом B (в main не влит)."""
import io
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))
import zhurnal_zadach as ZZ  # noqa: E402

DT = 'KLYUCH-DIREKTORA'
NOW = datetime(2026, 12, 28, 16, 0, tzinfo=timezone.utc)
PROVERKA = 'CI: зелёный на SHA в main · живое: N/A: правка кода, смотреть нечего'


def git(repo, *args):
    r = subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / 'repo'
    r.mkdir()
    git(r, 'init', '-q', '-b', 'main')
    (r / 'a.txt').write_text('a')
    git(r, 'add', 'a.txt')
    git(r, 'commit', '-q', '-m', 'A')
    a = git(r, 'rev-parse', 'HEAD')
    git(r, 'checkout', '-q', '-b', 'bok')
    (r / 'b.txt').write_text('b')
    git(r, 'add', 'b.txt')
    git(r, 'commit', '-q', '-m', 'B')
    b = git(r, 'rev-parse', 'HEAD')
    git(r, 'checkout', '-q', 'main')
    monkeypatch.setenv('ZHURNAL_ZADACH_REPO', str(r))
    monkeypatch.setenv('ZHURNAL_ZADACH_MAIN', 'main')
    return dict(r=r, a=a, b=b)


@pytest.fixture
def d(tmp_path):
    dd = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), dd, NOW)
    return dd


def D(cmd, d, z, id_, ver=None, **kw):
    a = dict(Z=z, id=id_, dt=DT, **kw)
    if ver is not None:
        a['ver'] = ver
    return ZZ.vypolnit(cmd, a, d, NOW)


def st(d, z='Z102'):
    return ZZ.sostoyanie(d)[0]['z'][z]


def ochered_s_rabotoj(d, tmp_path, z='Z102'):
    """Как Z102: назначена, принята, рабочий освободил — в журнале ОЧЕРЕДЬ, а работа (rabota > 0) была."""
    D('novaya', d, z, 'n0', 0, tekst='правка')
    D('ochered', d, z, 'o0', 1)
    p = tmp_path / 'b.md'
    p.write_text('[рабочий 1 common] Z102 · бриф', encoding='utf-8')
    o = D('naznacheno', d, z, 'nz1', 2, okno='common/rabochiy-1', brief=str(p))
    W = dict(Z=z, nz=o['nz'], poruchenie=o['poruchenie'], kto='р1')
    ZZ.vypolnit('prinyal', dict(W, id='p1', otpechatok=o['otpechatok'][:12]), d, NOW)
    ZZ.vypolnit('hod', dict(W, id='h1', tekst='сделал'), d, NOW)
    D('osvobodil', d, z, 'os1', st(d, z)['ver'], prover_do='2026-12-28T20:00Z', tekst='окно нужно другому')
    assert st(d, z)['status'] == 'OCHERED' and st(d, z)['rabota'] > 0
    return o


def test_zakryvaet_ochered_s_rabotoj_esli_sha_v_main(d, tmp_path, repo):
    ochered_s_rabotoj(d, tmp_path)
    # обычные пути закрыть её не дают — это и была заметка директора
    with pytest.raises(ZZ.Otkaz, match='только из СДАЛ'):
        D('zakryt', d, 'Z102', 'z0', st(d)['ver'], sha=repo['a'], proverka=PROVERKA)
    with pytest.raises(ZZ.Otkaz, match='уже есть работа'):
        D('import_zakryt', d, 'Z102', 'iz0', st(d)['ver'], tekst='в реестре 100 %: сделано в main, см. коммит')
    r = D('zakryt_po_sha', d, 'Z102', 'zs1', st(d)['ver'], sha=repo['a'], proverka=PROVERKA)
    assert r['status'] == 'ZAKRYT' and r['sobytie'] == 'ЗАКРЫТ (по SHA в main)'
    z = st(d)
    assert z['status'] == 'ZAKRYT' and z['sha'] == repo['a']
    assert ZZ.proverit(d) == []                                           # цепочка цела, «закрыто без приёмки» не ругается: SHA записан
    assert ZZ.spisok(ZZ.sostoyanie(d)[0]) == {}                           # из открытых ушла
    ev = [json.loads(x) for x in open(ZZ.puti(d)['zhurnal'], encoding='utf-8')]
    assert ev[-1]['cmd'] == 'zakryt_po_sha' and ev[-1]['vetka'] == 'main' and ev[-1]['sha'] == repo['a']


def test_zakryvaet_i_novuyu_ochered(d, repo):
    D('novaya', d, 'Z5', 'n5', 0, tekst='мелочь')
    r = D('zakryt_po_sha', d, 'Z5', 'zs5', 1, sha=repo['a'], proverka=PROVERKA)
    assert r['status'] == 'ZAKRYT'


def test_sha_ne_v_main_otkaz_nichego_ne_pishet(d, tmp_path, repo):
    ochered_s_rabotoj(d, tmp_path)
    ver = st(d)['ver']
    chislo = len(open(ZZ.puti(d)['zhurnal'], encoding='utf-8').readlines())
    with pytest.raises(ZZ.Otkaz, match='НЕ в main') as ex:
        D('zakryt_po_sha', d, 'Z102', 'zs2', ver, sha=repo['b'], proverka=PROVERKA)   # коммит боковой ветки
    assert ex.value.kod == 7
    assert st(d)['status'] == 'OCHERED' and st(d)['ver'] == ver
    assert len(open(ZZ.puti(d)['zhurnal'], encoding='utf-8').readlines()) == chislo


def test_sha_neizvestnyj_ili_ne_40_hex(d, tmp_path, repo):
    ochered_s_rabotoj(d, tmp_path)
    v = st(d)['ver']
    with pytest.raises(ZZ.Otkaz, match='нет'):
        D('zakryt_po_sha', d, 'Z102', 'x1', v, sha='c' * 40, proverka=PROVERKA)       # такого коммита нет
    for plohoj in ('main', 'HEAD', repo['a'][:12], 'A' * 40):
        with pytest.raises(ZZ.Otkaz, match='40 hex'):
            D('zakryt_po_sha', d, 'Z102', 'x2' + plohoj[:3], v, sha=plohoj, proverka=PROVERKA)
    assert st(d)['status'] == 'OCHERED'


def test_net_vetki_main_otkaz_a_ne_tihoe_zakrytie(d, tmp_path, repo, monkeypatch):
    ochered_s_rabotoj(d, tmp_path)
    monkeypatch.setenv('ZHURNAL_ZADACH_MAIN', 'origin/main')                           # в этом репозитории удалённой ветки нет
    with pytest.raises(ZZ.Otkaz, match='нет ветки origin/main') as ex:
        D('zakryt_po_sha', d, 'Z102', 'zs3', st(d)['ver'], sha=repo['a'], proverka=PROVERKA)
    assert ex.value.kod == 7 and st(d)['status'] == 'OCHERED'


def test_net_repozitoriya_otkaz(d, tmp_path, repo, monkeypatch):
    ochered_s_rabotoj(d, tmp_path)
    monkeypatch.setenv('ZHURNAL_ZADACH_REPO', str(tmp_path / 'net-takoj-papki'))
    with pytest.raises(ZZ.Otkaz, match='нет ветки'):
        D('zakryt_po_sha', d, 'Z102', 'zs4', st(d)['ver'], sha=repo['a'], proverka=PROVERKA)
    assert st(d)['status'] == 'OCHERED'


def test_tolko_iz_novaya_ochered(d, tmp_path, repo):
    o = ochered_s_rabotoj(d, tmp_path)
    p = tmp_path / 'b2.md'
    p.write_text('[рабочий 2 common] Z102 · бриф', encoding='utf-8')
    D('naznacheno', d, 'Z102', 'nz2', st(d)['ver'], okno='common/rabochiy-2', brief=str(p))
    with pytest.raises(ZZ.Otkaz, match='без поручения'):                               # у задачи живой рабочий
        D('zakryt_po_sha', d, 'Z102', 'zs5', st(d)['ver'], sha=repo['a'], proverka=PROVERKA)
    D('osvobodil', d, 'Z102', 'os2', st(d)['ver'], prover_do='2026-12-28T20:00Z', tekst='снова свободна')
    D('zakryt_po_sha', d, 'Z102', 'zs6', st(d)['ver'], sha=repo['a'], proverka=PROVERKA)
    with pytest.raises(ZZ.Otkaz, match='без поручения'):                               # уже закрыта
        D('zakryt_po_sha', d, 'Z102', 'zs7', st(d)['ver'], sha=repo['a'], proverka=PROVERKA)
    with pytest.raises(ZZ.Otkaz):                                                       # старый ключ рабочего не годится
        ZZ.vypolnit('hod', dict(Z='Z102', id='hh', nz=o['nz'], tekst='я'), d, NOW)


def test_sdannuyu_zakryvaet_priemka_a_ne_eta_komanda(d, tmp_path, repo):
    D('novaya', d, 'Z1', 'n1', 0, tekst='проба')
    p = tmp_path / 'b.md'
    p.write_text('[рабочий 1 common] Z1 · бриф', encoding='utf-8')
    o = D('naznacheno', d, 'Z1', 'nz', 1, okno='common/rabochiy-1', brief=str(p))
    W = dict(Z='Z1', nz=o['nz'], poruchenie=o['poruchenie'], kto='р1')
    ZZ.vypolnit('prinyal', dict(W, id='p1', otpechatok=o['otpechatok'][:12]), d, NOW)
    ZZ.vypolnit('sdal', dict(W, id='s1', sha=repo['a']), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='без поручения'):
        D('zakryt_po_sha', d, 'Z1', 'zs', st(d, 'Z1')['ver'], sha=repo['a'], proverka=PROVERKA)


def test_proverka_obyazatelna_i_ne_pustaya(d, tmp_path, repo):
    ochered_s_rabotoj(d, tmp_path)
    v = st(d)['ver']
    with pytest.raises(ZZ.Otkaz, match='proverka'):
        D('zakryt_po_sha', d, 'Z102', 'pr0', v, sha=repo['a'])
    with pytest.raises(ZZ.Otkaz, match='не короче'):
        D('zakryt_po_sha', d, 'Z102', 'pr1', v, sha=repo['a'], proverka='ок')
    with pytest.raises(ZZ.Otkaz):                                                       # без меток CI/живое — как у обычного закрытия
        D('zakryt_po_sha', d, 'Z102', 'pr2', v, sha=repo['a'], proverka='всё хорошо, смотрел сам')
    assert st(d)['status'] == 'OCHERED'


def test_tolko_direktor_i_ver(d, tmp_path, repo):
    o = ochered_s_rabotoj(d, tmp_path)
    with pytest.raises(ZZ.Otkaz):                                                       # без ключа директора
        ZZ.vypolnit('zakryt_po_sha', dict(Z='Z102', id='d0', sha=repo['a'], proverka=PROVERKA, ver=st(d)['ver']), d, NOW)
    with pytest.raises(ZZ.Otkaz):                                                       # ключ рабочего — не ключ директора
        ZZ.vypolnit('zakryt_po_sha', dict(Z='Z102', id='d1', dt=o['nz'], sha=repo['a'], proverka=PROVERKA, ver=st(d)['ver']), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='перечитай') as ex:                              # устаревшая версия
        D('zakryt_po_sha', d, 'Z102', 'd2', 1, sha=repo['a'], proverka=PROVERKA)
    assert ex.value.kod == 3
    with pytest.raises(ZZ.Otkaz, match='--ver'):
        D('zakryt_po_sha', d, 'Z102', 'd3', sha=repo['a'], proverka=PROVERKA)
    assert st(d)['status'] == 'OCHERED'


def test_povtor_s_tem_zhe_id_bez_dublya(d, tmp_path, repo):
    ochered_s_rabotoj(d, tmp_path)
    v = st(d)['ver']
    D('zakryt_po_sha', d, 'Z102', 'zs8', v, sha=repo['a'], proverka=PROVERKA)
    r = D('zakryt_po_sha', d, 'Z102', 'zs8', v, sha=repo['a'], proverka=PROVERKA)
    assert r['povtor'] is True
    ev = [json.loads(x) for x in open(ZZ.puti(d)['zhurnal'], encoding='utf-8')]
    assert [e['cmd'] for e in ev].count('zakryt_po_sha') == 1


def test_novaya_poverh_zakrytoj_po_sha_i_import_po_reestru_ne_prohodit(d, tmp_path, repo):
    ochered_s_rabotoj(d, tmp_path)
    D('zakryt_po_sha', d, 'Z102', 'zs9', st(d)['ver'], sha=repo['a'], proverka=PROVERKA)
    D('novaya', d, 'Z102', 'n9', st(d)['ver'], tekst='новая работа по той же Z')
    assert st(d)['status'] == 'NOVAYA'
    with pytest.raises(ZZ.Otkaz, match='уже есть работа или закрытие'):                 # импорт по реестру после ЗАКРЫТ по SHA всё равно не пройдёт
        D('import_zakryt', d, 'Z102', 'iz9', st(d)['ver'], tekst='в реестре 100 %: сделано в main, коммит')


def test_komanda_stroki_zakryt_po_sha(d, tmp_path, repo):
    """Через настоящую командную строку: `zadacha zakryt-po-sha Z --sha … --proverka …`; ключ — @env:."""
    ochered_s_rabotoj(d, tmp_path)
    os.environ['T_DT_ZPS'] = DT
    out = io.StringIO()
    rc = ZZ.main(['zakryt-po-sha', 'Z102', '--sha', repo['a'], '--proverka', PROVERKA, '--id', 'cli1', '--ver', str(st(d)['ver']), '--dt', '@env:T_DT_ZPS',
                  'принято, в main'], d=d, now=NOW, out=out)
    assert rc == 0, out.getvalue()
    assert json.loads(out.getvalue())['status'] == 'ZAKRYT'
    out2 = io.StringIO()
    rc2 = ZZ.main(['zakryt-po-sha', 'Z102', '--sha', repo['b'], '--proverka', PROVERKA, '--id', 'cli2', '--ver', str(st(d)['ver']), '--dt', '@env:T_DT_ZPS'], d=d, now=NOW, out=out2)
    assert rc2 == 2                                                                      # уже закрыта: отказ, код 2 (не 7)


def test_lishnie_klyuchi_otkaz(d, tmp_path, repo):
    ochered_s_rabotoj(d, tmp_path)
    os.environ['T_DT_ZPS'] = DT
    rc = ZZ.main(['zakryt-po-sha', 'Z102', '--sha', repo['a'], '--proverka', PROVERKA, '--id', 'cli3', '--ver', str(st(d)['ver']), '--dt', '@env:T_DT_ZPS', '--okno', 'x/y'],
                 d=d, now=NOW, out=io.StringIO())
    assert rc == 2 and st(d)['status'] == 'OCHERED'                                      # ключ, который команда не берёт, не теряется молча
