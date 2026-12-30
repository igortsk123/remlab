"""Z180-f2-napomni-raspisanie: расписание napr-napomni на router — обёртка napr-napomni-krona (замок, журнал, проба --suho) и строка crontab-router.txt.
napr-napomni в main с Z180-n16; здесь — что его запускает по расписанию и оставляет след. Настоящий crontab не трогается; ssh/tmux — подставные (фикстура mir)."""
import fcntl
import os
import re
import stat
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_napr_napomni import okruzhenie, slovo, vstavki  # noqa: E402,F401
from test_napr_vklyuchenie import KOD, mir  # noqa: E402,F401  — mir: фикстура pytest

KRONA = os.path.join(KOD, 'napr-napomni-krona')
CRONTAB = os.path.join(KOD, 'crontab-router.txt')


def podstavnaya(tmp, kod, vyvod='слов без ответа ≥ 2 ч: 0'):
    """Подставная napr-napomni: пишет свои ключи в args.log, печатает vyvod, выходит с кодом kod."""
    p = tmp / 'napr-fake'
    p.write_text(f'#!/bin/sh\necho "$@" >> {tmp}/args.log\nprintf "%b\\n" "{vyvod}"\nexit {kod}\n', encoding='utf-8')
    p.chmod(0o755)
    return p


def krona(tmp, *args, kom=None, **env):
    e = dict(os.environ, NAPR_NAPOMNI_LOG=str(tmp / 'log' / 'napr-napomni.log'), NAPR_NAPOMNI_LOCK=str(tmp / 'zamok'), HOME=str(tmp))
    if kom:
        e['NAPR_NAPOMNI_KOM'] = str(kom)
    e.update(env)
    return subprocess.run(['/bin/sh', KRONA, *args], capture_output=True, text=True, env=e, timeout=60)


def zhurnal(tmp):
    try:
        return (tmp / 'log' / 'napr-napomni.log').read_text(encoding='utf-8')
    except OSError:
        return ''


def test_stroka_crontab_raz_v_15_minut_i_ukazyvaet_na_gotovyj_skript():
    stroki = [s for s in open(CRONTAB, encoding='utf-8').read().splitlines() if s.strip() and not s.lstrip().startswith('#')]
    assert len(stroki) == 1
    pola = stroki[0].split(None, 5)
    assert pola[:5] == ['*/15', '*', '*', '*', '*'] and '%' not in stroki[0]      # «%» в crontab — перевод строки
    komanda = pola[5].split()[0]
    assert komanda == '/home/pakar/igor/remlab/tools/direktor/napravleniya/napr-napomni-krona'
    assert os.stat(KRONA).st_mode & stat.S_IXUSR and open(KRONA, encoding='utf-8').readline().startswith('#!/bin/sh')      # исполняемый, из репозитория (там то же имя)


def test_zapusk_pishet_stroku_v_zhurnal_i_dopisyvaet(mir):
    tmp = mir['tmp']
    f = podstavnaya(tmp, 0)
    assert krona(tmp, kom=f).returncode == 0 and krona(tmp, kom=f).returncode == 0
    ln = zhurnal(tmp).splitlines()
    assert len(ln) == 2 and all(re.match(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ rc=0 слов без ответа ≥ 2 ч: 0$', s) for s in ln)
    assert (tmp / 'args.log').read_text() == '\n\n'      # без ключей — как есть


def test_suho_idet_kak_proba_i_pomechaetsya_v_zhurnale(mir):
    tmp = mir['tmp']
    assert krona(tmp, '--suho', kom=podstavnaya(tmp, 0)).returncode == 0
    assert (tmp / 'args.log').read_text().split() == ['--proba'] and 'rc=0 (проба) слов' in zhurnal(tmp)
    krona(tmp, '--proba', kom=podstavnaya(tmp, 0))
    assert zhurnal(tmp).count('(проба)') == 2


def test_sboj_kod_vozvrata_i_pervye_5_strok_v_zhurnal(mir):
    tmp = mir['tmp']
    r = krona(tmp, kom=podstavnaya(tmp, 3, 'a\\nb\\nc\\nd\\ne\\nf\\ng'))
    assert r.returncode == 3
    ln = zhurnal(tmp).splitlines()
    assert 'rc=3 СБОЙ' in ln[0] and [s.strip() for s in ln[1:]] == list('abcde')      # 5 строк, не 7


def test_stderr_i_sboj_i_propusk_dopisyvayutsya_k_staromu_zhurnalu(mir):
    tmp = mir['tmp']
    krona(tmp, kom=podstavnaya(tmp, 0))
    f = tmp / 'napr-oshibka'
    f.write_text('#!/bin/sh\necho "ssh: нет связи" >&2\nexit 7\n', encoding='utf-8')
    f.chmod(0o755)
    assert krona(tmp, kom=f).returncode == 7
    ln = zhurnal(tmp).splitlines()
    assert len(ln) == 3 and 'rc=0' in ln[0] and 'rc=7' in ln[1] and ln[2].strip() == 'ssh: нет связи'      # stderr — в журнал, старая строка цела
    zamok = open(tmp / 'zamok', 'w')
    fcntl.flock(zamok, fcntl.LOCK_EX)
    try:
        krona(tmp, kom=f)
    finally:
        zamok.close()
    ln = zhurnal(tmp).splitlines()
    assert len(ln) == 4 and 'rc=0' in ln[0] and 'пропуск' in ln[3]      # пропуск не затирает журнал


def test_zamok_prezhnij_zapusk_idet_propusk_bez_vyzova(mir):
    tmp = mir['tmp']
    uderzhivaet = open(tmp / 'zamok', 'w')
    fcntl.flock(uderzhivaet, fcntl.LOCK_EX)      # «прошлый запуск» держит замок
    try:
        r = krona(tmp, kom=podstavnaya(tmp, 0))
        assert r.returncode == 0 and 'пропуск: прошлый запуск ещё идёт' in zhurnal(tmp) and not (tmp / 'args.log').exists()
    finally:
        uderzhivaet.close()
    assert krona(tmp, kom=podstavnaya(tmp, 0)).returncode == 0 and (tmp / 'args.log').exists()      # замок свободен — работает


def test_bolshoj_zhurnal_ukorachivaetsya_do_500_strok(mir):
    tmp = mir['tmp']
    (tmp / 'log').mkdir()
    (tmp / 'log' / 'napr-napomni.log').write_text('x' * 99 + '\n' * 1 + ('y' * 99 + '\n') * 10100, encoding='utf-8')      # > 1 МБ
    krona(tmp, kom=podstavnaya(tmp, 0))
    ln = zhurnal(tmp).splitlines()
    assert len(ln) == 501 and ln[-1].endswith('слов без ответа ≥ 2 ч: 0') and ln[0].startswith('yyy')
    krona(tmp, kom=podstavnaya(tmp, 0))
    assert len(zhurnal(tmp).splitlines()) == 502      # меньше 1 МБ — не режет


def test_nastoyashchij_napr_napomni_probe_ne_shlet_a_zapusk_shlet_odin_raz(mir):
    tmp = mir['tmp']
    slovo(mir, '701', 3)
    n0 = len(vstavki(mir))
    env = dict(mir['env'], **okruzhenie(mir), NAPR_NAPOMNI_LOG=str(tmp / 'log' / 'napr-napomni.log'), NAPR_NAPOMNI_LOCK=str(tmp / 'zamok'))
    def zapusk(*a):
        return subprocess.run(['/bin/sh', KRONA, *a], capture_output=True, text=True, env=env, timeout=60)
    assert zapusk('--suho').returncode == 0
    assert len(vstavki(mir)) == n0 and 'rc=0 (проба) слов без ответа ≥ 2 ч: 1' in zhurnal(tmp)      # проба видит слово, но не шлёт и не помечает
    assert zapusk().returncode == 0 and len(vstavki(mir)) == n0 + 1
    assert zapusk().returncode == 0 and len(vstavki(mir)) == n0 + 1 and zhurnal(tmp).splitlines()[-1].endswith('слов без ответа ≥ 2 ч: 0')
