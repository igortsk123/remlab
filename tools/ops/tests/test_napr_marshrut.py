"""Z180-n2 К4 (приёмка Astra: «авто-маршрут до запуска»): napr-marshrut — сообщение владельца из темы группы → направление по gruppa-temy.tsv →
ведущему, с постоянной записью до доставки, без дублей при повторе и с очередью на недоставленное/неотмеченное. ssh и tmux — подставные."""
import json
import os
import stat
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_napr_prinyal import KOD, SSH, TMUX, sozdat  # noqa: E402

CHAT = '-1005835219050'
TSV = f'# rezhim\tgruppa\n# chat_id\t{CHAT}\n# bot\ttg-remlab\nnapravlenie\tmessage_thread_id\timya\n3\t7\t3. ЛК и API партнёра\n7\t18\t7. Конвейер товаров\n'


@pytest.fixture()
def mir(tmp_path):
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    sozdat(bin_ / 'tmux', TMUX)
    sozdat(bin_ / 'ssh', SSH)
    (tmp_path / 'sessii.tsv').write_text('3\tcommon\tmenedzher-3\n', encoding='utf-8')
    (tmp_path / 'gruppa.tsv').write_text(TSV, encoding='utf-8')
    (tmp_path / 'tekst.md').write_text('Проверь размеры диванов.\n', encoding='utf-8')
    env = dict(os.environ, PATH=f'{bin_}:{os.environ["PATH"]}', NAPR_SSH=str(bin_ / 'ssh'), NAPR_SELF='router', NAPR_REESTR=str(tmp_path / 'sessii.tsv'),
               NAPR_STATE_DIR=str(tmp_path / 'st'), NAPR_ZHURNAL=str(tmp_path), NAPR_VHOD=str(tmp_path / 'vhod'), NAPR_PAUSE='0', NAPR_WAIT_BUSY='0',
               NAPR_ACK_WAIT='0', NAPR_PRIJOM_PUT=os.path.join(KOD, 'napr-prijom'), NAPR_PRINYAL_PUT=os.path.join(KOD, 'napr-prinyal'), NAPR_PROEKT=str(tmp_path),
               NAPR_GRUPPA_TEMY=str(tmp_path / 'gruppa.tsv'), HOME=str(tmp_path))
    return dict(env=env, tmp=tmp_path)


def zapusti(mir, imya, *args, **env):
    return subprocess.run([sys.executable, '-I', os.path.join(KOD, imya), *args], capture_output=True, text=True, env=dict(mir['env'], **env))


def marshrut(mir, *dop, thread='7', msg='501', **env):
    a = []
    if thread is not None:
        a += ['--thread', thread]
    return zapusti(mir, 'napr-marshrut', *a, '--msg', msg, '--ot', 'владелец', *dop, str(mir['tmp'] / 'tekst.md'), '--queue', **env)


def zapis(mir, msg='501'):
    return json.load(open(mir['tmp'] / 'st' / 'vhod-vladelca' / f'{CHAT}_{msg}.json', encoding='utf-8'))


def zhurnal(mir):
    return [json.loads(x) for x in (mir['tmp'] / '3-perepiska.jsonl').read_text(encoding='utf-8').splitlines()]


def test_tema_7_idet_napravleniyu_3_i_zapis_prinyato(mir):
    zapusti(mir, 'napr-prinyal', '3', '1')
    r = marshrut(mir)
    assert r.returncode == 0, r.stderr
    z = zapis(mir)
    assert z['status'] == 'prinyato' and z['n'] == '3' and z['thread'] == '7' and z['msg'] == '501' and z['k'] == 1 and 'диванов' in z['tekst']
    vhod = [p.read_text(encoding='utf-8') for p in (mir['tmp'] / 'vhod').iterdir() if p.name.endswith('-marshrut.txt')]
    assert vhod and f'чат {CHAT}, сообщение 501, тема 7' in vhod[0] and 'napr-otvet 3' in vhod[0]


def test_general_bez_temy_i_chuzhoj_chat_ne_marshrutiziruyutsya_kod_3(mir):
    assert marshrut(mir, thread=None).returncode == 3
    assert marshrut(mir, thread='0').returncode == 3
    assert marshrut(mir, thread='999').returncode == 3                          # темы нет в таблице
    assert marshrut(mir, '--chat', '-1009999999999').returncode == 3
    assert not (mir['tmp'] / 'st' / 'vhod-vladelca').exists() and not (mir['tmp'] / '3-perepiska.jsonl').exists()


def test_rezhim_lichka_ne_marshrutiziruet(mir):
    (mir['tmp'] / 'gruppa.tsv').write_text(TSV.replace('# rezhim\tgruppa', '# rezhim\tlichka'), encoding='utf-8')
    assert marshrut(mir).returncode == 3


def test_ne_dostavleno_ostayotsya_v_ocheredi_i_povtor_dobivaet(mir):
    ssh = mir['tmp'] / 'bin' / 'ssh'
    rabochij = ssh.read_text(encoding='utf-8')
    sozdat(ssh, '#!/bin/bash\nexit 255\n')                                      # машина менеджера недоступна
    r = marshrut(mir)
    assert r.returncode == 20 and zapis(mir)['status'] == 'ozhidaet' and zapis(mir)['popytok'] == 1     # запись есть, потери нет
    assert '501' in zapusti(mir, 'napr-marshrut', '--spisok').stdout
    sozdat(ssh, rabochij)
    zapusti(mir, 'napr-prinyal', '3', '1')                                           # № закреплён за сообщением (Z180-n6): повтор идёт с тем же №1, а не со следующим
    r2 = zapusti(mir, 'napr-marshrut', '--povtor', '--queue')
    assert r2.returncode == 0 and 'осталось в очереди: 0' in r2.stdout and zapis(mir)['status'] == 'prinyato' and zapis(mir)['popytok'] == 2 and zapis(mir)['k'] == 1
    assert 'нет' in zapusti(mir, 'napr-marshrut', '--spisok').stdout


def test_povtor_odnogo_i_togo_zhe_soobshcheniya_ne_dubliruetsya(mir):
    zapusti(mir, 'napr-prinyal', '3', '1')
    assert marshrut(mir).returncode == 0
    r = marshrut(mir)
    assert r.returncode == 0 and 'уже принято' in r.stdout
    assert [z['itog'] for z in zhurnal(mir) if z['kto'] == 'direktor'] == ['dostavleno']          # в окно ушло один раз


def test_bez_otmetki_priema_ne_dubliruetsya_i_potom_zakryvaetsya(mir):
    assert marshrut(mir).returncode == 17 and zapis(mir)['status'] == 'bez-priema'
    r = marshrut(mir)                                                               # то же сообщение пришло повторно (перезапуск директора)
    assert r.returncode == 17 and 'повторно не отправляю' in r.stdout
    assert len([z for z in zhurnal(mir) if z['kto'] == 'direktor' and z['itog'] == 'dostavleno']) == 1
    assert '501' in zapusti(mir, 'napr-marshrut', '--spisok').stdout
    zapusti(mir, 'napr-prinyal', '3', '1')                                          # менеджер отметил приём
    assert zapusti(mir, 'napr-marshrut', '--povtor').returncode == 0 and zapis(mir)['status'] == 'prinyato'


def test_vlozheniya_v_tekste_i_dva_raznyh_soobshcheniya_dve_zapisi(mir):
    assert marshrut(mir, '--vlozhenie', '/tmp/foto1.jpg', '--vlozhenie', '/tmp/golos.ogg').returncode == 17
    assert marshrut(mir, msg='502').returncode == 17
    assert zapis(mir, '501')['vlozheniya'] == ['/tmp/foto1.jpg', '/tmp/golos.ogg'] and zapis(mir, '502')['status'] == 'bez-priema'
    vhod = ''.join(p.read_text(encoding='utf-8') for p in (mir['tmp'] / 'vhod').iterdir() if p.name.endswith('-marshrut.txt'))
    assert '📎 вложение: /tmp/foto1.jpg' in vhod and '📎 вложение: /tmp/golos.ogg' in vhod


def test_neverny_vyzov_2(mir):
    assert zapusti(mir, 'napr-marshrut', '--thread', '7').returncode == 2                      # нет --msg и файла
    assert zapusti(mir, 'napr-marshrut', '--msg', 'abc', str(mir['tmp'] / 'tekst.md')).returncode == 2
