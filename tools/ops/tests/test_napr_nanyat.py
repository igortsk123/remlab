"""Z180-n2 К3: napr-nanyat — ведущий направления нанимает рабочего: квота, память и лимиты машины, формат брифа, след и строка в hod.
ssh, tmux, claude и limit-tekst — подставные (локальные скрипты во временной папке); настоящих машин и сессий нет."""
import json
import os
import stat
import subprocess
import sys

import pytest

KOD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor', 'napravleniya')
NANYAT = os.path.join(KOD, 'napr-nanyat')
TMUX = '''#!/usr/bin/env python3
import json, os, sys
st = os.environ['FAKE_TMUX_STATE']
d = json.load(open(st)) if os.path.exists(st) else {'sessions': {}, 'cmds': []}
a = sys.argv[1:]
def save():
    json.dump(d, open(st, 'w'))
def opt(k):
    return a[a.index(k) + 1] if k in a else None
if a[0] == 'has-session':
    sys.exit(0 if opt('-t') in d['sessions'] else 1)
if a[0] == 'new-session':
    d['sessions'].setdefault(opt('-s'), []).append(opt('-n')); d['cmds'].append([opt('-s'), opt('-n'), a[-1]]); save(); sys.exit(0)
if a[0] == 'new-window':
    s = opt('-t').rstrip(':'); d['sessions'].setdefault(s, []).append(opt('-n')); d['cmds'].append([s, opt('-n'), a[-1]]); save(); sys.exit(0)
if a[0] == 'list-windows':
    for s, names in d['sessions'].items():
        for n in names:
            print(n)
    sys.exit(0)
sys.exit(0)
'''
SSH = '''#!/bin/bash
# подставной ssh: пропускает -o X, берёт хост и исполняет команду локально (stdin — как есть)
while [ "$1" = "-o" ]; do shift 2; done
shift
exec bash -c "$*"
'''
BRIF = '[рабочий {imya} {mashina}] Z{z} · проверка размеров 22 диванов\nСамодостаточный бриф. Границы: без sudo, rm, kill.\n'


def sozdat(p, tekst):
    p.write_text(tekst, encoding='utf-8')
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


@pytest.fixture()
def mir(tmp_path):
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    sozdat(bin_ / 'tmux', TMUX)
    sozdat(bin_ / 'ssh', SSH)
    (tmp_path / 'sessii.tsv').write_text('3\tcommon\tmenedzher-3\n7\tcommon\tmenedzher-7\n', encoding='utf-8')
    (tmp_path / 'meminfo').write_text('MemAvailable:    3145728 kB\n', encoding='utf-8')
    (tmp_path / 'limit.txt').write_text('• 5 часов — 16 %, сброс через 2 ч\n• неделя — 49 %, сброс 30 декабря\n', encoding='utf-8')
    env = dict(os.environ, PATH=f'{bin_}:{os.environ["PATH"]}', FAKE_TMUX_STATE=str(tmp_path / 'tmux.json'), NAPR_SSH=str(bin_ / 'ssh'),
               NAPR_SELF='router', NAPR_REESTR=str(tmp_path / 'sessii.tsv'), NAPR_STATE_DIR=str(tmp_path / 'st'), NAPR_ZHURNAL=str(tmp_path),
               NAPR_VHOD=str(tmp_path / 'vhod'), NAPR_MEMINFO=str(tmp_path / 'meminfo'), NAPR_LIMIT_CMD=f'cat {tmp_path / "limit.txt"}',
               NAPR_HOD=str(tmp_path / 'hod.txt'), NAPR_NANYAT_PUT=NANYAT, NAPR_CLAUDE='/bin/true', NAPR_PAUSE='0', HOME=str(tmp_path))
    return dict(env=env, tmp=tmp_path)


def brif(mir, imya='z142a', mashina='algor', z=142, tekst=None):
    f = mir['tmp'] / f'brif-{imya}.md'
    f.write_text(tekst if tekst is not None else BRIF.format(imya=imya, mashina=mashina, z=z), encoding='utf-8')
    return str(f)


def nanyat(mir, n='7', mashina='algor', imya='z142a', proba=False, tekst=None, z=142):
    return subprocess.run([sys.executable, '-I', NANYAT, *(['--proba'] if proba else []), n, mashina, imya, brif(mir, imya, mashina, z, tekst)], capture_output=True, text=True, env=mir['env'])


def tmux_sost(mir):
    p = mir['tmp'] / 'tmux.json'
    return json.load(open(p)) if p.exists() else {'sessions': {}, 'cmds': []}


def test_nanyat_otkryvaet_okno_rab_imya_pishet_sled_i_hod(mir):
    r = nanyat(mir)
    assert r.returncode == 0, r.stderr
    s = tmux_sost(mir)
    assert s['sessions'] == {'work': ['rab-z142a']}
    assert 'REMLAB_ROLE=рабочий' in s['cmds'][0][2] and '--model claude-sonnet-5-5' in s['cmds'][0][2] and '-n z142a' in s['cmds'][0][2]
    stroki = (mir['tmp'] / 'st' / 'nanyatye.tsv').read_text(encoding='utf-8').splitlines()
    assert len(stroki) == 1 and stroki[0].split('\t')[1:] == ['7', 'z142a', 'algor', 'rab-z142a', 'Z142']
    hod = (mir['tmp'] / 'hod.txt').read_text(encoding='utf-8')
    assert 'НАНЯТ рабочий z142a (algor, окно rab-z142a) на Z142' in hod and 'живых 1 из 2' in hod
    start = [p for p in (mir['tmp'] / 'vhod').iterdir() if 'rab-z142a-start' in p.name]
    assert start and 'проверка размеров 22 диванов' in start[0].read_text(encoding='utf-8')


def test_na_pakardev_sessiya_rabochie(mir):
    mir['env']['NAPR_SELF'] = 'pakardev'
    r = nanyat(mir, mashina='pakardev', imya='z136b', z=136)
    assert r.returncode == 0, r.stderr
    assert tmux_sost(mir)['sessions'] == {'rabochie': ['rab-z136b']}


def test_kvota_dva_zhivyh_tretij_otkaz_30(mir):
    assert nanyat(mir, imya='aa1').returncode == 0
    assert nanyat(mir, imya='aa2').returncode == 0
    r = nanyat(mir, imya='aa3')
    assert r.returncode == 30 and 'живых 2 из 2' in r.stderr
    assert tmux_sost(mir)['sessions']['work'] == ['rab-aa1', 'rab-aa2']
    assert len((mir['tmp'] / 'st' / 'nanyatye.tsv').read_text(encoding='utf-8').splitlines()) == 2


def test_kvota_chuzhogo_napravleniya_ne_schitaetsya_i_zakrytye_tozhe(mir):
    assert nanyat(mir, n='3', imya='ab1').returncode == 0
    assert nanyat(mir, n='3', imya='ab2').returncode == 0
    assert nanyat(mir, n='7', imya='cd1').returncode == 0          # у №7 живых 0 — квота своя
    s = json.load(open(mir['tmp'] / 'tmux.json'))
    s['sessions']['work'].remove('rab-ab1')                         # рабочий закрыт — окна нет
    json.dump(s, open(mir['tmp'] / 'tmux.json', 'w'))
    assert nanyat(mir, n='3', imya='ab3').returncode == 0           # закрытый не считается


def test_nehvatka_pamyati_14_okna_net(mir):
    (mir['tmp'] / 'meminfo').write_text('MemAvailable:     524288 kB\n', encoding='utf-8')
    r = nanyat(mir)
    assert r.returncode == 14 and tmux_sost(mir)['sessions'] == {} and not (mir['tmp'] / 'st' / 'nanyatye.tsv').exists()


@pytest.mark.parametrize('limit,kod', [('• 5 часов — 85 %\n• неделя — 10 %\n', 33), ('• 5 часов — 10 %\n• неделя — 98 %\n', 34), ('ничего\n', 35),
                                       ('• 5 часов — 79 %\n• неделя — 96 %\n', 0)])
def test_limity_mashiny(mir, limit, kod):
    (mir['tmp'] / 'limit.txt').write_text(limit, encoding='utf-8')
    r = nanyat(mir)
    assert r.returncode == kod, r.stderr
    assert (tmux_sost(mir)['sessions'] != {}) == (kod == 0)


@pytest.mark.parametrize('tekst', ['просто текст без шапки\n', '[рабочий другой algor] Z1 · x\nтело\n', '[рабочий z142a common] Z1 · x\nтело\n',
                                   '[рабочий z142a algor] задача без номера\nтело\n'])
def test_plohoj_brif_31(mir, tekst):
    r = nanyat(mir, tekst=tekst)
    assert r.returncode == 31 and tmux_sost(mir)['sessions'] == {}


def test_neizvestnaya_mashina_32_plohoe_imya_i_napravlenie(mir):
    assert nanyat(mir, mashina='mars').returncode == 32
    assert nanyat(mir, imya='Плохое Имя').returncode == 31
    r = nanyat(mir, n='9')
    assert r.returncode == 2 and 'нет направления 9' in r.stderr


def test_okno_s_takim_imenem_uzhe_est_36(mir):
    assert nanyat(mir, imya='dup1').returncode == 0
    r = nanyat(mir, n='3', imya='dup1')
    assert r.returncode == 36 and tmux_sost(mir)['sessions']['work'] == ['rab-dup1']


def test_proba_proverki_est_okna_i_sleda_net(mir):
    r = nanyat(mir, proba=True)
    assert r.returncode == 0 and 'проверки пройдены' in r.stdout and 'proba ok' in r.stdout
    assert tmux_sost(mir)['sessions'] == {} and not (mir['tmp'] / 'st').exists() and not (mir['tmp'] / 'hod.txt').exists()


def test_proba_tozhe_otkazyvaet_pri_plohih_limitah(mir):
    (mir['tmp'] / 'limit.txt').write_text('• 5 часов — 90 %\n• неделя — 10 %\n', encoding='utf-8')
    assert nanyat(mir, proba=True).returncode == 33


def test_net_svyazi_s_mashinoj_20(mir):
    sozdat(mir['tmp'] / 'bin' / 'ssh', '#!/bin/bash\nexit 255\n')
    r = nanyat(mir)
    assert r.returncode == 20 and 'нет связи' in r.stderr


def test_kvota_pri_nedostupnoj_mashine_schitaet_zhivymi(mir):
    assert nanyat(mir, imya='ee1').returncode == 0
    assert nanyat(mir, imya='ee2').returncode == 0
    sozdat(mir['tmp'] / 'bin' / 'ssh', '#!/bin/bash\nexit 255\n')
    r = nanyat(mir, imya='ee3')
    assert r.returncode == 30 and 'связи с машиной нет' in r.stderr


def test_v_kode_net_zapreshchyonnogo():
    src = open(os.path.join(KOD, 'napr.py'), encoding='utf-8').read()
    nanyat_src = src[src.index('# ───────────────────────────── ведущий нанимает'):src.index('def cmd_spisok')]
    assert all(w not in nanyat_src for w in ('sudo', 'rm -', 'kill', 'git push', '.env', 'azure', 'salad', 'clore'))
