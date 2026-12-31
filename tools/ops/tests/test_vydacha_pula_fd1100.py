"""Z1998 (c7, 31.12): ZamokSsh не падает, когда номер дескриптора канала ssh >= 1024.
Корень: select.select() не принимает такие номера (`ValueError: filedescriptor out of range in select()`); на cpu1 `push-na-cpu1-v3.sh` поднимает ulimit -n до 524288,
и в воркере pytest-xdist номера каналов выходят за 1024 — prepush сборных падал на test_zalivka_zamok_ssh.py. Лимит v3 не трогаем: чинится код (selectors).
Проверка идёт в дочернем процессе (свой лимит, чужие тесты не задеваются): забиваем номера до 1100, открываем ZamokSsh с фальшивым ssh и смотрим номер канала.
Мутант: копия vydacha_pula.py с возвращённым select.select — тест обязан увидеть ValueError."""
import os
import resource
import stat
import subprocess
import sys

import pytest

DIREKTOR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
FAKE_SSH = '#!/bin/sh\nfor a; do c="$a"; done\nexec sh -c "$c"\n'
FAKE_SSH_MOLCHIT = '#!/bin/sh\nexec sleep 30\n'

DETSKIJ = r'''
import os, resource, sys
napravo, ssh, tmo = sys.argv[1:4]
mn, mx = resource.getrlimit(resource.RLIMIT_NOFILE)
hotim = 4096 if mx == resource.RLIM_INFINITY else min(mx, 4096)
if hotim < 1200:
    print('SKIP')
    sys.exit(77)
resource.setrlimit(resource.RLIMIT_NOFILE, (hotim, mx))
derzhim = []
while True:
    fd = os.open(os.devnull, os.O_RDONLY)
    derzhim.append(fd)
    if fd >= 1100:
        break
sys.path[:0] = napravo.split(os.pathsep)
import vydacha_pula as VP
with VP.ZamokSsh('pakar@pakardev', ssh=[ssh], tmo=float(tmo)) as z:
    print('FD', z.p.stdout.fileno() if z.p else None, 'VZYAT', z.vzyat, 'PRICHINA', z.prichina)
'''

pytestmark = pytest.mark.skipif(subprocess.run(['bash', '-c', 'command -v flock'], capture_output=True).returncode != 0, reason='нет flock')


def _skript(tmp_path, tekst, imya):
    p = tmp_path / imya
    p.write_text(tekst, encoding='utf-8')
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def _zapusk(tmp_path, monkeypatch, ssh_tekst, tmo, puti):
    monkeypatch.setenv('ZALIVKA_ZAMOK_UDAL', str(tmp_path / 'udal' / 'zalivka.lock'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'udal' / 'zalivka.lock'))
    ssh = _skript(tmp_path, ssh_tekst, 'ssh')
    r = subprocess.run([sys.executable, '-c', DETSKIJ, os.pathsep.join(puti), ssh, str(tmo)], capture_output=True, text=True, timeout=60)
    if r.returncode == 77:
        pytest.skip('жёсткий лимит дескрипторов < 1200: проверить номер ≥ 1024 нельзя')
    return r


def test_zamok_beretsya_pri_nomere_deskriptora_bolshe_1024(tmp_path, monkeypatch):
    r = _zapusk(tmp_path, monkeypatch, FAKE_SSH, 10, [DIREKTOR])
    assert r.returncode == 0, r.stderr[-600:]
    stroka = [x for x in r.stdout.splitlines() if x.startswith('FD ')][-1].split()
    assert int(stroka[1]) >= 1024, 'проверка бессмысленна: номер канала меньше 1024 (%s)' % stroka[1]
    assert stroka[3] == 'True', r.stdout


def test_molchashchij_ssh_pri_nomere_bolshe_1024_dayot_tajmaut_a_ne_oshibku(tmp_path, monkeypatch):
    r = _zapusk(tmp_path, monkeypatch, FAKE_SSH_MOLCHIT, 1, [DIREKTOR])
    assert r.returncode == 0, r.stderr[-600:]
    assert 'VZYAT False' in r.stdout and 'нет ответа за 1.0 с' in r.stdout, r.stdout


def test_mutant_select_select_padaet_na_nomere_bolshe_1024(tmp_path, monkeypatch):
    """Возвращаем старый select.select в копию модуля — проверка обязана это поймать (иначе тест ничего не стережёт)."""
    src = open(os.path.join(DIREKTOR, 'vydacha_pula.py'), encoding='utf-8').read()
    novoe = ('        with selectors.DefaultSelector() as sel:\n'
             '            sel.register(self.p.stdout, selectors.EVENT_READ)\n'
             '            r = sel.select(self.tmo)\n')
    assert src.count(novoe) == 1, 'в vydacha_pula.py нет ожидаемого блока selectors — обновить мутант'
    mut = src.replace(novoe, '        r, _, _ = select.select([self.p.stdout], [], [], self.tmo)\n').replace('import selectors\n', 'import select\nimport selectors\n')
    mdir = tmp_path / 'mutant'
    mdir.mkdir()
    (mdir / 'vydacha_pula.py').write_text(mut, encoding='utf-8')
    r = _zapusk(tmp_path, monkeypatch, FAKE_SSH, 10, [str(mdir), DIREKTOR])
    assert r.returncode != 0 and 'filedescriptor out of range in select' in r.stderr, (r.returncode, r.stdout[-300:], r.stderr[-300:])
