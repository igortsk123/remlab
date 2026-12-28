"""Z180-n2 (приёмка Astra P1): доставка в окно ≠ приём. Сообщение директора кончается командой napr-prinyal N k; napr-otpravit ждёт отметку именно
этого №k на машине менеджера; нет отметки — код 17 и запись в журнале; napr-neprinyatye показывает такие сообщения. ssh и tmux — подставные."""
import json
import os
import stat
import subprocess
import sys

import pytest

KOD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor', 'napravleniya')
TMUX = '''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[0] == 'has-session':
    sys.exit(0)
if a[0] == 'list-windows':
    if any('window_id' in x for x in a):
        print('@1 menedzher-3')
    else:
        print('menedzher-3')
    sys.exit(0)
if a[0] == 'capture-pane':
    print('● работаю\\nesc to interrupt')
    sys.exit(0)
sys.exit(0)
'''
SSH = '''#!/bin/bash
while [ "$1" = "-o" ]; do shift 2; done
shift
exec bash -c "$*"
'''


def sozdat(p, tekst):
    p.write_text(tekst, encoding='utf-8')
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


@pytest.fixture()
def mir(tmp_path):
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    sozdat(bin_ / 'tmux', TMUX)
    sozdat(bin_ / 'ssh', SSH)
    (tmp_path / 'sessii.tsv').write_text('3\tcommon\tmenedzher-3\n', encoding='utf-8')
    (tmp_path / 'tekst.md').write_text('Проверь размеры диванов.\n', encoding='utf-8')
    env = dict(os.environ, PATH=f'{bin_}:{os.environ["PATH"]}', NAPR_SSH=str(bin_ / 'ssh'), NAPR_SELF='router', NAPR_REESTR=str(tmp_path / 'sessii.tsv'),
               NAPR_STATE_DIR=str(tmp_path / 'st'), NAPR_ZHURNAL=str(tmp_path), NAPR_VHOD=str(tmp_path / 'vhod'), NAPR_PAUSE='0', NAPR_WAIT_BUSY='0',
               NAPR_ACK_WAIT='0', NAPR_PRIJOM_PUT=os.path.join(KOD, 'napr-prijom'), NAPR_PRINYAL_PUT=os.path.join(KOD, 'napr-prinyal'), NAPR_PROEKT=str(tmp_path),
               HOME=str(tmp_path))
    return dict(env=env, tmp=tmp_path)


def zapusti(mir, imya, *args, **env):
    return subprocess.run([sys.executable, '-I', os.path.join(KOD, imya), *args], capture_output=True, text=True, env=dict(mir['env'], **env))


def otpravit(mir, **env):
    return zapusti(mir, 'napr-otpravit', '3', str(mir['tmp'] / 'tekst.md'), '--queue', **env)


def zhurnal(mir):
    return [json.loads(x) for x in (mir['tmp'] / '3-perepiska.jsonl').read_text(encoding='utf-8').splitlines()]


def test_bez_otmetki_kod_17_i_zapis(mir):
    r = otpravit(mir)
    assert r.returncode == 17 and 'ПРИЁМ №1 НЕ ПОДТВЕРЖДЁН' in r.stderr and 'доставлено: ' in r.stdout
    assert [z['itog'] for z in zhurnal(mir)] == ['dostavleno', 'ne-podtverzhdeno']


def test_v_soobshchenii_komanda_prinyatiya(mir):
    otpravit(mir)
    vhod = [p for p in (mir['tmp'] / 'vhod').iterdir()]
    assert vhod and f'napr-prinyal 3 1' in vhod[0].read_text(encoding='utf-8')


def test_otmetka_etogo_nomera_daet_0(mir):
    r = zapusti(mir, 'napr-prinyal', '3', '1')
    assert r.returncode == 0 and 'принято №1' in r.stdout
    r = otpravit(mir)
    assert r.returncode == 0 and 'приём подтверждён менеджером: №1' in r.stdout
    assert [z['itog'] for z in zhurnal(mir)] == ['dostavleno', 'prinyato']


def test_otmetka_drugogo_nomera_ne_podtverzhdaet(mir):
    zapusti(mir, 'napr-prinyal', '3', '5')                           # менеджер отметил другое сообщение — №1 не считается принятым
    zapusti(mir, 'napr-prinyal', '4', '1')                           # и другое направление — тоже нет
    assert otpravit(mir).returncode == 17


def test_neprinyatye_pokazyvaet_i_ischezaet_posle_otmetki(mir):
    otpravit(mir)
    r = zapusti(mir, 'napr-neprinyatye')
    assert r.returncode == 0 and '№1' in r.stdout and 'приём не подтверждён' in r.stdout
    zapusti(mir, 'napr-prinyal', '3', '1')
    assert 'неподтверждённых нет' in zapusti(mir, 'napr-neprinyatye').stdout


def test_prinyal_neverny_vyzov_2(mir):
    assert zapusti(mir, 'napr-prinyal', '3').returncode == 2 and zapusti(mir, 'napr-prinyal', 'x', '1').returncode == 2


def test_proverka_mozhno_otklyuchit_tolko_yavno(mir):
    assert otpravit(mir, NAPR_ACK_WAIT='-1').returncode == 0
    assert otpravit(mir).returncode == 17                               # по умолчанию проверка включена


def test_net_svyazi_s_mashinoj_ne_podtverzhdeno(mir):
    assert otpravit(mir).returncode == 17
    sozdat(mir['tmp'] / 'bin' / 'ssh', '#!/bin/bash\nexit 255\n')
    r = zapusti(mir, 'napr-neprinyatye')
    assert '№1' in r.stdout and 'связи с машиной нет' in r.stdout
