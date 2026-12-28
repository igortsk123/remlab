"""Z180-n6 (повторная приёмка Astra 28.12, 🔴 условие 4): дубль при перезапуске. Раньше: ведущему передали, до записи итога директор упал — запись осталась «ozhidaet» и
повтор вставил то же сообщение второй раз. Теперь: 1) запись «peredaetsya» (с №) пишется ДО отправки; 2) получатель (napr-prijom на машине ведущего) помнит постоянный
идентификатор «чат+сообщение» (--id) в dostavleno-N.tsv и повтор в окно не вставляет. tmux и ssh — подставные; число вставок = число paste-buffer."""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_napr_prinyal import KOD, SSH, TMUX, sozdat  # noqa: E402
from test_napr_marshrut import CHAT, TSV, marshrut, zapis, zapusti  # noqa: E402

TMUX_LOG = TMUX.replace("a = sys.argv[1:]\n", "a = sys.argv[1:]\nif a and a[0] == 'paste-buffer':\n    open(os.environ['TMUX_LOG'], 'a').write('paste\\n')\n", 1)
UMIRAET_POSLE_VSTAVKI = '''#!/bin/bash
while [ "$1" = "-o" ]; do shift 2; done
shift
bash -c "$*"
case "$(ps -o comm= -p $PPID)" in python*) kill -9 $PPID;; esac       # убить только отправителя (на router→pakardev→common ssh вложен: внутренний родитель — bash)
'''                                                                           # команда на машине ведущего выполнена (вставка в окно), а отправитель (родитель ssh) убит до записи итога


@pytest.fixture()
def mir(tmp_path):
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    sozdat(bin_ / 'tmux', TMUX_LOG)
    sozdat(bin_ / 'ssh', SSH)
    (tmp_path / 'sessii.tsv').write_text('3\tcommon\tmenedzher-3\n', encoding='utf-8')
    (tmp_path / 'gruppa.tsv').write_text(TSV, encoding='utf-8')
    (tmp_path / 'tekst.md').write_text('Проверь размеры диванов.\n', encoding='utf-8')
    env = dict(os.environ, PATH=f'{bin_}:{os.environ["PATH"]}', NAPR_SSH=str(bin_ / 'ssh'), NAPR_SELF='router', NAPR_REESTR=str(tmp_path / 'sessii.tsv'),
               NAPR_STATE_DIR=str(tmp_path / 'st'), NAPR_ZHURNAL=str(tmp_path), NAPR_VHOD=str(tmp_path / 'vhod'), NAPR_PAUSE='0', NAPR_WAIT_BUSY='0',
               NAPR_ACK_WAIT='0', NAPR_PRIJOM_PUT=os.path.join(KOD, 'napr-prijom'), NAPR_PRINYAL_PUT=os.path.join(KOD, 'napr-prinyal'), NAPR_PROEKT=str(tmp_path),
               NAPR_GRUPPA_TEMY=str(tmp_path / 'gruppa.tsv'), HOME=str(tmp_path), TMUX_LOG=str(tmp_path / 'tmux.log'))
    return dict(env=env, tmp=tmp_path)


def vstavok(mir):
    p = mir['tmp'] / 'tmux.log'
    return len(p.read_text(encoding='utf-8').split()) if p.exists() else 0


def prijom(mir, *args, tekst='привет\n'):
    return subprocess.run([sys.executable, '-I', os.path.join(KOD, 'napr-prijom'), '3', '--queue', *args], input=tekst, capture_output=True, text=True, env=mir['env'])


def zhurnal(mir):
    return [json.loads(x) for x in (mir['tmp'] / '3-perepiska.jsonl').read_text(encoding='utf-8').splitlines()]


def test_prijom_s_tem_zhe_id_vstavlyaet_odin_raz(mir):
    r1 = prijom(mir, '--id', 'c1_501')
    assert r1.returncode == 0 and 'NAPR-ITOG dostavleno' in r1.stdout and vstavok(mir) == 1
    r2 = prijom(mir, '--id', 'c1_501')
    assert r2.returncode == 0 and 'NAPR-ITOG povtor' in r2.stdout and vstavok(mir) == 1                  # второй раз — не вставлено
    assert prijom(mir, '--id', 'c1_502').returncode == 0 and vstavok(mir) == 2                              # другое сообщение — своя вставка
    assert open(mir['tmp'] / 'st' / 'dostavleno-3.tsv', encoding='utf-8').read().count('\n') == 2


def test_prijom_bez_id_kak_prezhde_kazhdyj_raz_vstavlyaet(mir):
    assert prijom(mir).returncode == 0 and prijom(mir).returncode == 0 and vstavok(mir) == 2


def test_sboj_vstavki_id_ne_zapisyvaet_i_potom_dostavlyaetsya(mir):
    sozdat(mir['tmp'] / 'bin' / 'tmux', TMUX_LOG.replace("print('● работаю\\nesc to interrupt')", "print('пусто')"))      # окно не показало «занят» — вставка не подтверждена (код 12)
    assert prijom(mir, '--id', 'c1_503').returncode == 12 and not (mir['tmp'] / 'st' / 'dostavleno-3.tsv').read_text(encoding='utf-8').strip()
    sozdat(mir['tmp'] / 'bin' / 'tmux', TMUX_LOG)
    r = prijom(mir, '--id', 'c1_503')
    assert r.returncode == 0 and 'NAPR-ITOG dostavleno' in r.stdout                                          # сбой не «съел» сообщение


def test_perezapusk_mezhdu_dostavkoj_i_podtverzhdeniem_rovno_odna_dostavka(mir):
    """Отправитель убит сразу после вставки в окно (до записи итога и отметки приёма) → повтор после перезапуска: ровно одна доставка."""
    ssh = mir['tmp'] / 'bin' / 'ssh'
    sozdat(ssh, UMIRAET_POSLE_VSTAVKI)
    r = marshrut(mir)
    assert r.returncode == -9 and vstavok(mir) == 1                                                          # доставлено, итог не записан
    z = zapis(mir)
    assert z['status'] == 'peredaetsya' and z['k'] == 1 and z['id'] == f'{CHAT}_501'                         # «передано» записано ДО отправки
    assert not (mir['tmp'] / '3-perepiska.jsonl').exists()                                                   # журнал директора пуст: № 1 не потрачен
    assert '501' in zapusti(mir, 'napr-marshrut', '--spisok').stdout                                         # очередь неподтверждённых его видит
    sozdat(ssh, SSH)                                                                                         # директор перезапущен; Telegram прислал то же сообщение, и добивает очередь
    zapusti(mir, 'napr-prinyal', '3', '1')                                                                   # ведущий отметил приём №1
    r2 = marshrut(mir)
    assert r2.returncode == 0 and vstavok(mir) == 1                                                          # ВТОРОЙ вставки нет
    assert zapis(mir)['status'] == 'prinyato' and zapis(mir)['k'] == 1 and zapis(mir)['popytok'] == 2
    z_dir = [z for z in zhurnal(mir) if z['kto'] == 'direktor']
    assert [(z['k'], z['itog']) for z in z_dir] == [(1, 'dostavleno-ranee')]                                 # № потрачен один раз; итог честный: уже было вставлено
    assert 'неподтверждённых сообщений владельца нет' in zapusti(mir, 'napr-marshrut', '--spisok').stdout


def test_perezapusk_povtor_cherez_ochered_povtor(mir):
    sozdat(mir['tmp'] / 'bin' / 'ssh', UMIRAET_POSLE_VSTAVKI)
    assert marshrut(mir).returncode == -9 and vstavok(mir) == 1
    sozdat(mir['tmp'] / 'bin' / 'ssh', SSH)
    zapusti(mir, 'napr-prinyal', '3', '1')
    r = zapusti(mir, 'napr-marshrut', '--povtor', '--queue')
    assert r.returncode == 0 and 'осталось в очереди: 0' in r.stdout and vstavok(mir) == 1 and zapis(mir)['status'] == 'prinyato'


def test_otpravitel_umer_do_vstavki_soobshchenie_vsyo_ravno_dojdyot_odin_raz(mir):
    sozdat(mir['tmp'] / 'bin' / 'ssh', '#!/bin/bash\ncase "$(ps -o comm= -p $PPID)" in python*) kill -9 $PPID;; esac\n')                                       # убит ДО выполнения команды на машине ведущего
    assert marshrut(mir).returncode == -9 and vstavok(mir) == 0 and zapis(mir)['status'] == 'peredaetsya'
    sozdat(mir['tmp'] / 'bin' / 'ssh', SSH)
    zapusti(mir, 'napr-prinyal', '3', '1')
    assert marshrut(mir).returncode == 0 and vstavok(mir) == 1 and zapis(mir)['status'] == 'prinyato'       # потери нет: «передано» не значит «вставлено»


def test_dva_raznyh_soobshcheniya_dve_vstavki_i_dva_nomera(mir):
    zapusti(mir, 'napr-prinyal', '3', '1')
    zapusti(mir, 'napr-prinyal', '3', '2')
    assert marshrut(mir, msg='501').returncode == 0 and marshrut(mir, msg='502').returncode == 0
    assert vstavok(mir) == 2 and (zapis(mir, '501')['k'], zapis(mir, '502')['k']) == (1, 2)


def test_otpravit_neverny_id_otkaz(mir):
    r = subprocess.run([sys.executable, '-I', os.path.join(KOD, 'napr-otpravit'), '3', str(mir['tmp'] / 'tekst.md'), '--id', 'a b;rm'], capture_output=True, text=True, env=mir['env'])
    assert r.returncode == 2 and 'использование' in r.stderr
    r = subprocess.run([sys.executable, '-I', os.path.join(KOD, 'napr-otpravit'), '3', str(mir['tmp'] / 'tekst.md'), '--k'], capture_output=True, text=True, env=mir['env'])
    assert r.returncode == 2
