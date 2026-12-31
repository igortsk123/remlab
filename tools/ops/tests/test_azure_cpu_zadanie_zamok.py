"""Z3366: подготовка копии на cpu1 под одним замком базы, MIRROR сверяется внутри замка, mirror только вперёд, один повтор полным пакетом.
«cpu1» — временная папка, команды выполняются локальным bash (как в test_azure_cpu_zadanie.py): без сети и Azure."""
import fcntl
import os
import re
import subprocess
import sys

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'cpu'))
sys.path.insert(0, os.path.dirname(__file__))
import cpu_zadanie as CZ  # noqa: E402
from test_azure_cpu_zadanie import Lokalno, kopiya, mir, sh  # noqa: E402,F401  (mir — фикстура)

PREREQ = 'fatal: some prerequisite commits exist in the object store, but are not connected to the repository history'


def baza(kor):
    return str(kor / CZ.BAZA)


def mirror(kor):
    r = subprocess.run(['git', '-C', baza(kor), 'rev-parse', '-q', '--verify', 'refs/mirror/main'], capture_output=True, text=True)
    return r.stdout.strip() or None


def novyj_kommit(rep, tekst):
    (rep / 'a.txt').write_text(tekst)
    sh(rep, 'commit', '-qam', tekst.strip())
    sh(rep, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    return sh(rep, 'rev-parse', 'HEAD')


def zamok_komanda(cmd):
    return 'flock -w' in cmd and 'worktree add' in cmd


class SdvigMirror(Lokalno):
    """Перед первой замковой командой «другое окно» двигает refs/mirror/main в базе на `kuda` (объекты берёт из rep)."""

    def __init__(self, rep, kor, kuda):
        super().__init__()
        self.rep, self.kor, self.kuda, self.sdelano = rep, kor, kuda, False

    def run(self, cmd, timeout=900):
        if zamok_komanda(cmd) and not self.sdelano:
            self.sdelano = True
            subprocess.run(['git', '-C', baza(self.kor), 'fetch', '-q', str(self.rep), f'{self.kuda}:refs/tmp/drugoe'], check=True)
            subprocess.run(['git', '-C', baza(self.kor), 'update-ref', 'refs/mirror/main', self.kuda], check=True)
        return super().run(cmd, timeout)


class NeConnected(Lokalno):
    """Первые `n` замковых команд отвечают «prerequisite commits … not connected» (ничего не выполняя); дальше — как обычно."""

    def __init__(self, n):
        super().__init__()
        self.n, self.otkazov = n, 0

    def run(self, cmd, timeout=900):
        if zamok_komanda(cmd) and self.otkazov < self.n:
            self.otkazov += 1
            self.vyzovy.append(cmd)
            return 128, PREREQ + '\n'
        return super().run(cmd, timeout)


def test_t1_mirror_sdvinuli_pod_zamkom_pereschityvaem_ot_novogo(mir):
    rep, kor = mir
    CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    m1 = mirror(kor)
    m2 = novyj_kommit(rep, 'a2\n')
    m3 = novyj_kommit(rep, 'a3\n')
    tr = SdvigMirror(rep, kor, m2)                                  # пока окно строило пакет от ^m1, другое окно сдвинуло mirror на m2
    pl = CZ.podgotovit('w2', 'j2', None, str(rep), tr)
    assert pl['head'] == m3 and pl['popytok'] == 2 and pl['bundle_polnyj'] is False
    assert (kopiya(kor, 'w2', 'j2') / 'a.txt').read_text() == 'a3\n'
    assert sum(1 for c in tr.vyzovy if zamok_komanda(c)) == 2 and 'MIRROR_SDVINUL' not in ''.join(tr.vyzovy[-1:])
    assert mirror(kor) == m3 and m1 != m3                           # итог: вперёд, на main этого окна


def test_t2_not_connected_na_pervom_fetch_vtoroj_polnym_paketom(mir):
    rep, kor = mir
    CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    sha = novyj_kommit(rep, 'a2\n')
    tr = NeConnected(1)
    pl = CZ.podgotovit('w2', 'j2', None, str(rep), tr)
    assert pl['head'] == sha and pl['popytok'] == 2 and pl['bundle_polnyj'] is True
    assert (kopiya(kor, 'w2', 'j2') / 'a.txt').read_text() == 'a2\n' and tr.otkazov == 1
    assert not list((kor / 'jobs-in').iterdir())                    # каталог входа убран


def test_t3_dvojnoj_sboj_oshibka_bez_sleda(mir):
    rep, kor = mir
    CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    novyj_kommit(rep, 'a2\n')
    tr = NeConnected(99)
    with pytest.raises(CZ.Oshibka, match='копия не создана'):
        CZ.podgotovit('w2', 'j2', None, str(rep), tr)
    assert tr.otkazov == 2                                          # первый пакет и ОДИН повтор, третьего нет
    assert not kopiya(kor, 'w2', 'j2').exists() and not list((kor / 'jobs-in').iterdir())


def test_t3b_polnyj_paket_ne_povtoryaetsya_esli_uzhe_polnyj(mir):
    rep, kor = mir
    tr = NeConnected(99)                                            # mirror в базе ещё нет → первый же пакет полный
    with pytest.raises(CZ.Oshibka, match='копия не создана'):
        CZ.podgotovit('w', 'j', None, str(rep), tr)
    assert tr.otkazov == 1


def test_t4_mirror_ne_idyot_nazad_i_vbok(mir):
    rep, kor = mir
    m1 = sh(rep, 'rev-parse', 'HEAD')
    m2 = novyj_kommit(rep, 'a2\n')
    CZ.podgotovit('wa', 'ja', None, str(rep), Lokalno())
    assert mirror(kor) == m2
    sh(rep, 'update-ref', 'refs/remotes/origin/main', m1)           # другое окно с более старым origin/main
    CZ.podgotovit('wb', 'jb', m1, str(rep), Lokalno())
    assert mirror(kor) == m2                                        # назад не прыгнул
    sh(rep, 'checkout', '-q', '-b', 'bok', m1)
    (rep / 'b.txt').write_text('bok\n')
    sh(rep, 'commit', '-qam', 'bok')
    bok = sh(rep, 'rev-parse', 'HEAD')
    sh(rep, 'update-ref', 'refs/remotes/origin/main', bok)          # main «в бок»: не потомок текущего mirror
    CZ.podgotovit('wc', 'jc', bok, str(rep), Lokalno())
    assert mirror(kor) == m2 and (kopiya(kor, 'wc', 'jc') / 'b.txt').read_text() == 'bok\n'
    sh(rep, 'checkout', '-q', 'main')
    m5 = novyj_kommit(rep, 'a5\n')                                  # вперёд: потомок m2 — двигается
    CZ.podgotovit('wd', 'jd', m5, str(rep), Lokalno())
    assert mirror(kor) == m5


def test_t5_komanda_pod_flock_s_tajmautom_900_i_snyatie_tozhe(mir):
    rep, kor = mir
    tr = Lokalno()
    CZ.podgotovit('w', 'j', None, str(rep), tr)
    zam = [c for c in tr.vyzovy if 'worktree add' in c]
    assert len(zam) == 1 and 'flock -w 900 9' in zam[0] and CZ.ZAMOK_FAJL in zam[0]
    assert zam[0].index('flock') < zam[0].index('fetch') < zam[0].index('worktree add') < zam[0].index('update-ref refs/mirror/main')
    CZ.ochistit('w', 'j', tr)
    sn = [c for c in tr.vyzovy if 'worktree remove' in c]
    assert len(sn) == 1 and 'flock -w 900 9' in sn[0] and sn[0].index('flock') < sn[0].index('worktree remove')


def test_t6_zamok_zanyat_zhdyom_i_otkaz_kodom_zamka(mir, monkeypatch):
    rep, kor = mir
    CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())            # база и файл замка есть
    monkeypatch.setattr(CZ, 'ZAMOK_S', 1)
    with open(os.path.join(baza(kor), CZ.ZAMOK_FAJL), 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)                               # «другое окно» держит замок
        with pytest.raises(CZ.Oshibka, match='жду: Azure — база занята'):
            CZ.podgotovit('w2', 'j2', None, str(rep), Lokalno())
        assert not kopiya(kor, 'w2', 'j2').exists() and not list((kor / 'jobs-in').iterdir())
        with pytest.raises(CZ.Oshibka, match='база занята'):
            CZ.ochistit('w1', 'j1', Lokalno())
        assert kopiya(kor, 'w1', 'j1').exists()                     # занято — чужую копию не трогаем
    CZ.podgotovit('w2', 'j2', None, str(rep), Lokalno())            # замок отпущен — работает


def test_t7_novaya_baza_bez_avto_gc(mir):
    rep, kor = mir
    CZ.podgotovit('w', 'j', None, str(rep), Lokalno())
    r = subprocess.run(['git', '-C', baza(kor), 'config', '--get', 'gc.auto'], capture_output=True, text=True)
    assert r.stdout.strip() == '0'                                  # свежесозданная база не запускает gc/repack сама
    kod = open(os.path.join(KORNI, 'tools', 'azure', 'cpu', 'cpu_zadanie.py'), encoding='utf-8').read()
    assert not re.search(r'git\b[^\n]*\b(gc|repack|prune)\b(?!\.auto| --)', kod.replace('worktree prune', ''))     # в коде нет gc/repack/prune базы (worktree prune — только внутри замка)


def test_t8_bitye_refs_jobs_snimayutsya_pod_zamkom_zhivye_ostayutsya(mir):
    rep, kor = mir
    CZ.podgotovit('w1', 'j1', None, str(rep), Lokalno())
    zhivaya = subprocess.run(['git', '-C', baza(kor), 'for-each-ref', '--format=%(refname)', 'refs/jobs'], capture_output=True, text=True).stdout.split()
    assert zhivaya                                                   # у первого окна есть живая ссылка
    for imya in ('c8-z2784/0d09c39010-1-aaaaaa', 'p1/87956fe5b3-2-bbbbbb'):
        d = os.path.join(baza(kor), 'refs', 'jobs', imya)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, 'code'), 'w') as f:
            f.write('' if imya.startswith('c8') else 'a' * 40 + '\n')    # c8: пустой файл (как на cpu1, 0 байт); p1: sha, объекта нет
    novyj_kommit(rep, 'a2\n')
    CZ.podgotovit('w2', 'j2', None, str(rep), Lokalno())             # раньше такая ссылка роняла бы fetch; теперь снимается
    r = subprocess.run(['git', '-C', baza(kor), 'for-each-ref', '--format=%(refname)', 'refs/jobs'], capture_output=True, text=True)
    est = r.stdout.split()
    assert not any('c8-z2784' in x or '/p1/' in x for x in est) and 'broken' not in r.stderr
    assert all(z in est for z in zhivaya) and any('/w2/' in x for x in est)
    assert (kopiya(kor, 'w2', 'j2') / 'a.txt').read_text() == 'a2\n'
