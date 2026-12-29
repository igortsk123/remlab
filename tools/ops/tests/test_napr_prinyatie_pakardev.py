"""Z180-n13в (проверка 7 тем 29.12): ведущие запускают napr-prinyal через r — отметка «принято» ложится на pakardev, а не на машину ведущего.
Отправитель (napr-otpravit / napr-vhod / napr-neprinyatye) должен видеть отметку и там, и там. Машины подставные: у каждого адреса ssh — свой HOME."""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_napr_prinyal import KOD, TMUX, sozdat  # noqa: E402

# подставной ssh: HOME зависит от адреса (машины разные), команда — как есть; вложенные ssh (router → pakardev → common) работают так же
SSH_PO_ADRESU = '''#!/bin/bash
while [ "$1" = "-o" ]; do shift 2; done
adres="${1//[^a-zA-Z0-9]/_}"
shift
[ -n "$NET_SVYAZI" ] && [ "$adres" = "$NET_SVYAZI" ] && exit 255
export HOME="$MASHINY/$adres"
mkdir -p "$HOME"
exec bash -c "$*"
'''
PAKARDEV = 'pakar_192_168_0_44'
COMMON = 'common_192_168_0_45'
OTMETKA = '.local/state/remlab/napravleniya/prinyato-3.tsv'


@pytest.fixture()
def mir(tmp_path):
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    sozdat(bin_ / 'tmux', TMUX)
    sozdat(bin_ / 'ssh', SSH_PO_ADRESU)
    mashiny = tmp_path / 'mashiny'
    for m in ('router', PAKARDEV, COMMON):
        (mashiny / m).mkdir(parents=True)
    (tmp_path / 'sessii.tsv').write_text('3\tcommon\tmenedzher-3\n', encoding='utf-8')
    (tmp_path / 'tekst.md').write_text('Проверь размеры диванов.\n', encoding='utf-8')
    env = dict(os.environ, PATH=f'{bin_}:{os.environ["PATH"]}', NAPR_SSH=str(bin_ / 'ssh'), NAPR_SELF='router', NAPR_REESTR=str(tmp_path / 'sessii.tsv'),
               NAPR_ZHURNAL=str(tmp_path), NAPR_VHOD=str(tmp_path / 'vhod'), NAPR_PAUSE='0', NAPR_WAIT_BUSY='0', NAPR_ACK_WAIT='0',
               NAPR_PRIJOM_PUT=os.path.join(KOD, 'napr-prijom'), NAPR_PRINYAL_PUT=os.path.join(KOD, 'napr-prinyal'), NAPR_PROEKT=str(tmp_path),
               MASHINY=str(mashiny), HOME=str(mashiny / 'router'))
    env.pop('NAPR_STATE_DIR', None)
    return dict(env=env, tmp=tmp_path, mashiny=mashiny)


def otmetka(mir, gde, k):
    p = mir['mashiny'] / gde / OTMETKA
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'{k}\t2026-12-29T07:52:00Z\n', encoding='utf-8')


def zapusti(mir, imya, *args):
    return subprocess.run([sys.executable, '-I', os.path.join(KOD, imya), *args], capture_output=True, text=True, env=mir['env'])


def otpravit(mir):
    return zapusti(mir, 'napr-otpravit', '3', str(mir['tmp'] / 'tekst.md'), '--queue')


def test_otmetka_tolko_na_pakardev_prinyato(mir):
    otmetka(mir, PAKARDEV, 1)
    r = otpravit(mir)
    assert r.returncode == 0, r.stderr
    assert 'НЕ ПОДТВЕРЖДЁН' not in r.stderr


def test_otmetka_na_mashine_vedushchego_po_prezhnemu(mir):
    otmetka(mir, COMMON, 1)
    r = otpravit(mir)
    assert r.returncode == 0, r.stderr


def test_otmetki_net_nigde_kod_17(mir):
    r = otpravit(mir)
    assert r.returncode == 17 and 'НЕ ПОДТВЕРЖДЁН' in r.stderr


def test_chuzhoj_nomer_na_pakardev_ne_schitaetsya(mir):
    otmetka(mir, PAKARDEV, 2)
    r = otpravit(mir)
    assert r.returncode == 17


def test_neprinyatye_ne_pokazyvaet_prinyatoe_na_pakardev(mir):
    assert otpravit(mir).returncode == 17
    assert 'приём не подтверждён' in zapusti(mir, 'napr-neprinyatye', '3').stdout
    otmetka(mir, PAKARDEV, 1)
    r = zapusti(mir, 'napr-neprinyatye', '3')
    assert 'приём не подтверждён' not in r.stdout, r.stdout


def test_net_svyazi_s_mashinoj_vedushchego_pomechaetsya_dazhe_esli_pakardev_otvechaet(mir):
    assert otpravit(mir).returncode == 17
    mir['env']['NET_SVYAZI'] = COMMON
    r = zapusti(mir, 'napr-neprinyatye', '3')
    assert 'связи с машиной нет' in r.stdout, r.stdout
