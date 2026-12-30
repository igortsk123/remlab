"""Z180-f3-zamok-c1 (❓50, директор 30.12): замок заливки один — на pakardev; пул на router берёт его по ssh (vydacha_pula.ZamokSsh), c1 на pakardev — zalivka-zamok.
Настоящего ssh в тестах нет: `ssh` подменён скриптом, который выполняет присланную команду локально через sh (остальное — реальные flock и cat)."""
import os
import stat
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import vydacha_pula as VP  # noqa: E402

SKRIPT = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'bin', 'zalivka-zamok')

pytestmark = pytest.mark.skipif(subprocess.run(['bash', '-c', 'command -v flock'], capture_output=True).returncode != 0, reason='нет flock')

FAKE_SSH = '#!/bin/sh\n# фальшивый ssh: опции и адрес пропускаем, последний аргумент (команда) — в sh\nfor a; do c="$a"; done\nexec sh -c "$c"\n'
FAKE_SSH_UMER = '#!/bin/sh\necho "ssh: connect to host x port 22: Connection refused" >&2\nexit 255\n'
FAKE_SSH_MOLCHIT = '#!/bin/sh\nexec sleep 30\n'


def skript(tmp_path, tekst, imya='ssh'):
    p = tmp_path / imya
    p.write_text(tekst, encoding='utf-8')
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return [str(p)]


@pytest.fixture
def udal(tmp_path, monkeypatch):
    """«Удалённый» замок = файл в tmp_path; тот же файл — локальный ZALIVKA_ZAMOK для zalivka-zamok (так оно и есть на pakardev)."""
    f = tmp_path / 'pakardev' / 'zalivka.lock'
    monkeypatch.setenv('ZALIVKA_ZAMOK_UDAL', str(f))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(f))
    monkeypatch.delenv('ZALIVKA_ZAMOK_SSH', raising=False)
    monkeypatch.setenv('ZALIVKA_ZAMOK_HOST', str(tmp_path / 'net-takogo-fajla'))
    return f


def zapusk(*a):
    return subprocess.run([SKRIPT, *a], capture_output=True, text=True, timeout=30)


def test_udalyonnyj_zamok_vzyat_c1_poluchaet_75_otpustili_svobodno(tmp_path, udal):
    with VP.ZamokSsh('pakar@pakardev', ssh=skript(tmp_path, FAKE_SSH)) as z:
        assert z.vzyat and z.prichina is None
        r = zapusk('bash', '-c', f'echo oshibka > {tmp_path}/m')
        assert r.returncode == 75 and 'замок заливки занят' in r.stderr and not (tmp_path / 'm').exists()
    assert zapusk('true').returncode == 0      # вышли из with — ssh-сеанс закрыт, cat и flock ушли


def test_udalyonnyj_zamok_zanyat_c1_kruga_net_prichina_pusto(tmp_path, udal):
    r = subprocess.Popen([SKRIPT, 'bash', '-c', 'sleep 3'])      # c1 на pakardev держит замок
    time.sleep(0.5)
    try:
        with VP.ZamokSsh('pakar@pakardev', ssh=skript(tmp_path, FAKE_SSH)) as z:
            assert not z.vzyat and z.prichina is None      # занят — штатно, не ошибка
    finally:
        r.wait()
    with VP.ZamokSsh('pakar@pakardev', ssh=skript(tmp_path, FAKE_SSH)) as z:
        assert z.vzyat


def test_dva_kruga_po_ssh_odin_zamok(tmp_path, udal):
    ssh = skript(tmp_path, FAKE_SSH)
    with VP.ZamokSsh('pakar@pakardev', ssh=ssh) as a:
        with VP.ZamokSsh('pakar@pakardev', ssh=ssh) as b:
            assert a.vzyat and not b.vzyat


def test_ssh_upal_kod_255_krug_propuskaetsya_s_prichinoj(tmp_path, udal):
    with VP.ZamokSsh('pakar@pakardev', ssh=skript(tmp_path, FAKE_SSH_UMER)) as z:
        assert not z.vzyat and z.prichina and 'код 255' in z.prichina and 'Connection refused' in z.prichina


def test_ssh_molchit_krug_propuskaetsya_po_taj_mauta(tmp_path, udal):
    t = time.time()
    with VP.ZamokSsh('pakar@pakardev', ssh=skript(tmp_path, FAKE_SSH_MOLCHIT), tmo=1) as z:
        assert not z.vzyat and z.prichina and 'нет ответа' in z.prichina
    assert time.time() - t < 15


@pytest.mark.parametrize('plokhoj', ['pakar@host; rm x', 'a b', '$(x)', '`x`', '-oProxyCommand=x y'])
def test_plokhoj_adres_ne_zapuskaet_ssh(tmp_path, udal, plokhoj):
    metka = tmp_path / 'zapushchen'
    ssh = skript(tmp_path, f'#!/bin/sh\necho x > {metka}\nexec sh -c "$@"\n')
    with VP.ZamokSsh(plokhoj, ssh=ssh) as z:
        assert not z.vzyat and 'не разобран' in z.prichina
    assert not metka.exists()


def test_umer_nash_process_zamok_otpuskaetsya_sam(tmp_path, udal):
    """Процесс, взявший замок по ssh, погиб (stdin закрыт) → удалённый cat и flock ушли, c1 не залипает."""
    kod = ('import os, sys, time\nsys.path.insert(0, %r)\nimport vydacha_pula as VP\n'
           'z = VP.ZamokSsh("pakar@pakardev", ssh=[%r]).__enter__()\nprint("VZYAT" if z.vzyat else "NET", flush=True)\ntime.sleep(60)\n') % (
        os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'direktor')), skript(tmp_path, FAKE_SSH)[0])
    p = subprocess.Popen([sys.executable, '-I', '-c', kod], stdout=subprocess.PIPE, text=True, env=dict(os.environ))
    assert p.stdout.readline().strip() == 'VZYAT'
    assert zapusk('true').returncode == 75
    p.kill()
    p.wait()
    for _ in range(50):
        if zapusk('true').returncode == 0:
            break
        time.sleep(0.2)
    assert zapusk('true').returncode == 0


def test_tihij_obryv_seti_zamok_otpuskaetsya_po_taj_mautu_cat(tmp_path, udal):
    """ssh-сеанс жив, но stdin не закрывается (тихий обрыв сети) — удалённый cat уходит сам через derzhat секунд, замок не залипает."""
    with VP.ZamokSsh('pakar@pakardev', ssh=skript(tmp_path, FAKE_SSH), derzhat=1) as z:
        assert z.vzyat and zapusk('true').returncode == 75
        for _ in range(40):
            if zapusk('true').returncode == 0:
                break
            time.sleep(0.2)
        assert zapusk('true').returncode == 0      # сеанс всё ещё «открыт», замка уже нет


def test_derzhat_po_umolchaniyu_900_i_idyot_v_komandu(tmp_path, udal):
    zapisano = tmp_path / 'komanda'
    ssh = skript(tmp_path, f'#!/bin/sh\nfor a; do c="$a"; done\nprintf %s "$c" > {zapisano}\nexec sh -c "$c"\n')
    with VP.ZamokSsh('pakar@pakardev', ssh=ssh) as z:
        assert z.vzyat and z.derzhat == 900
    assert 'exec timeout 900 cat' in zapisano.read_text(encoding='utf-8')


def test_host_zamka_iz_env_iz_fajla_i_pusto(tmp_path, monkeypatch):
    monkeypatch.delenv('ZALIVKA_ZAMOK_SSH', raising=False)
    f = tmp_path / 'host.txt'
    monkeypatch.setenv('ZALIVKA_ZAMOK_HOST', str(f))
    assert VP.host_zamka() == ''                      # нет файла — замок на этой машине
    f.write_text('pakar@192.168.0.44\nвторая строка не читается\n', encoding='utf-8')
    assert VP.host_zamka() == 'pakar@192.168.0.44'
    f.write_text('', encoding='utf-8')
    assert VP.host_zamka() == ''                      # откат: пустой файл
    monkeypatch.setenv('ZALIVKA_ZAMOK_SSH', 'x@y')
    assert VP.host_zamka() == 'x@y'                   # env сильнее файла


def test_zamok_kruga_lokalnyj_kogda_hosta_net_i_udalyonnyj_kogda_est(tmp_path, monkeypatch):
    monkeypatch.delenv('ZALIVKA_ZAMOK_SSH', raising=False)
    monkeypatch.setenv('ZALIVKA_ZAMOK_HOST', str(tmp_path / 'net'))
    assert type(VP.zamok_kruga()) is VP.Zamok
    (tmp_path / 'h').write_text('pakar@pakardev\n', encoding='utf-8')
    monkeypatch.setenv('ZALIVKA_ZAMOK_HOST', str(tmp_path / 'h'))
    assert type(VP.zamok_kruga()) is VP.ZamokSsh
