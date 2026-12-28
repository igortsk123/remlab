"""Z180-n2 сквозная проверка доставки (приёмка Astra: «Telegram → постоянная запись → ведущий → подтверждение приёма → ответ в исходную тему»).
Вся цепочка настоящим кодом: napr-marshrut → napr-otpravit/prijom (окно менеджера — подставной tmux) → napr-prinyal → napr-otvet → napr-bot-send → Telegram
(подставной локальный сервер, токен ненастоящий). Для каждого из семи направлений: слово из его темы доходит до ЕГО ведущего, ответ уходит в ТУ ЖЕ тему."""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_napr_bot_send_tema import Api, GRUPPA, TOKEN  # noqa: E402,F401
from test_napr_prinyal import KOD, SSH, sozdat  # noqa: E402
import http.server  # noqa: E402
import threading  # noqa: E402

BOT = os.path.join(KOD, 'napr-bot-send')
TEMY = {1: 5, 2: 6, 3: 7, 4: 8, 5: 9, 6: 10, 7: 18}
TSV = ('# rezhim\tgruppa\n# chat_id\t' + GRUPPA + '\n# bot\ttg-remlab\nnapravlenie\tmessage_thread_id\timya\n'
       + ''.join(f'{n}\t{t}\t{n}. тема\n' for n, t in TEMY.items()))
TMUX = '''#!/usr/bin/env python3
import sys
a = sys.argv[1:]
if a[0] == 'has-session':
    sys.exit(0)
if a[0] == 'list-windows':
    for n in range(1, 8):
        print(('@%d menedzher-%d' % (n, n)) if any('window_id' in x for x in a) else 'menedzher-%d' % n)
    sys.exit(0)
if a[0] == 'capture-pane':
    print('● работаю\\nesc to interrupt')
sys.exit(0)
'''


@pytest.fixture()
def mir(tmp_path):
    Api.zaprosy, Api.otvety = [], []
    srv = http.server.HTTPServer(('127.0.0.1', 0), Api)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    sozdat(bin_ / 'tmux', TMUX)
    sozdat(bin_ / 'ssh', SSH)
    kanal = tmp_path / 'kanal'
    kanal.mkdir()
    (kanal / '.env').write_text(f'TELEGRAM_BOT_TOKEN={TOKEN}\n', encoding='utf-8')
    (kanal / 'access.json').write_text(json.dumps({'allowFrom': ['95903801']}), encoding='utf-8')
    (tmp_path / 'sessii.tsv').write_text(''.join(f'{n}\tcommon\tmenedzher-{n}\n' for n in range(1, 8)), encoding='utf-8')
    (tmp_path / 'gruppa.tsv').write_text(TSV, encoding='utf-8')
    env = dict(os.environ, PATH=f'{bin_}:{os.environ["PATH"]}', NAPR_SSH=str(bin_ / 'ssh'), NAPR_SELF='router', NAPR_REESTR=str(tmp_path / 'sessii.tsv'),
               NAPR_STATE_DIR=str(tmp_path / 'st'), NAPR_ZHURNAL=str(tmp_path), NAPR_VHOD=str(tmp_path / 'vhod'), NAPR_PAUSE='0', NAPR_WAIT_BUSY='0',
               NAPR_ACK_WAIT='0', NAPR_PRIJOM_PUT=os.path.join(KOD, 'napr-prijom'), NAPR_PRINYAL_PUT=os.path.join(KOD, 'napr-prinyal'), NAPR_PROEKT=str(tmp_path),
               NAPR_GRUPPA_TEMY=str(tmp_path / 'gruppa.tsv'), NAPR_BOT_PUT=BOT, NAPR_KANAL=str(kanal), NAPR_API_URL=f'http://127.0.0.1:{srv.server_port}',
               HOME=str(tmp_path))
    yield dict(env=env, tmp=tmp_path)
    srv.shutdown()


def zapusti(mir, imya, *args):
    return subprocess.run([sys.executable, '-I', os.path.join(KOD, imya), *args], capture_output=True, text=True, env=mir['env'])


def slovo_vladelca(mir, tema, msg, tekst='Проверь размеры диванов.'):
    f = mir['tmp'] / f'slovo-{msg}.md'
    f.write_text(tekst + '\n', encoding='utf-8')
    return zapusti(mir, 'napr-marshrut', '--thread', str(TEMY[tema]), '--msg', str(msg), '--ot', 'владелец', str(f), '--queue')


def zhurnal(mir, n):
    p = mir['tmp'] / f'{n}-perepiska.jsonl'
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


@pytest.mark.parametrize('n', [1, 2, 3, 4, 5, 6, 7])
def test_cepochka_do_konca_dlya_kazhdogo_napravleniya(mir, n):
    # 1. слово владельца из темы направления → запись и доставка ведущему (приём ещё не отмечен)
    r = slovo_vladelca(mir, n, 500 + n)
    assert r.returncode == 17, r.stdout + r.stderr                                   # доставлено в окно, приёма нет — не «успех»
    assert [z['itog'] for z in zhurnal(mir, n) if z['kto'] == 'direktor'] == ['dostavleno']
    assert all(not zhurnal(mir, m) for m in range(1, 8) if m != n)                  # чужим ведущим не ушло
    assert f'{500 + n}' in zapusti(mir, 'napr-neprinyatye').stdout + zapusti(mir, 'napr-marshrut', '--spisok').stdout
    # 2. ведущий отмечает приём именно этого сообщения; повтор директора (--povtor) закрывает запись и не дублирует доставку
    assert zapusti(mir, 'napr-prinyal', str(n), '1').returncode == 0
    assert zapusti(mir, 'napr-marshrut', '--povtor').returncode == 0
    zap = json.load(open(mir['tmp'] / 'st' / 'vhod-vladelca' / f'{GRUPPA}_{500 + n}.json', encoding='utf-8'))
    assert zap['status'] == 'prinyato' and zap['n'] == str(n) and zap['thread'] == str(TEMY[n])
    assert len([z for z in zhurnal(mir, n) if z['kto'] == 'direktor' and z['itog'] == 'dostavleno']) == 1
    # 3. ответ ведущего — настоящим napr-otvet через napr-bot-send на подставной Telegram: в ту же тему той же группы
    otv = mir['tmp'] / 'otvet.md'
    otv.write_text('Размеры проверил. Готово.\n', encoding='utf-8')
    r = zapusti(mir, 'napr-otvet', str(n), str(otv))
    assert r.returncode == 0, r.stderr
    assert f'в тему группы {TEMY[n]}' in r.stdout
    assert [(z['chat_id'], z['message_thread_id']) for z in Api.zaprosy] == [(GRUPPA, TEMY[n])]
    assert TOKEN not in r.stdout + r.stderr


def test_net_priema_ne_teryaetsya_i_otvet_idet_v_svoyu_temu_bez_peremeshivaniya(mir):
    for n in (3, 7):                                                                  # два направления одновременно
        assert slovo_vladelca(mir, n, 600 + n).returncode == 17
    sp = zapusti(mir, 'napr-marshrut', '--spisok').stdout
    assert '603' in sp and '607' in sp
    zapusti(mir, 'napr-prinyal', '7', '1')                                           # приняло только №7
    zapusti(mir, 'napr-marshrut', '--povtor')
    sp = zapusti(mir, 'napr-marshrut', '--spisok').stdout
    assert '603' in sp and '607' not in sp                                           # №3 остаётся в списке — не принято, не потеряно
    otv = mir['tmp'] / 'o.md'
    otv.write_text('Готово.\n', encoding='utf-8')
    assert zapusti(mir, 'napr-otvet', '7', str(otv)).returncode == 0
    assert zapusti(mir, 'napr-otvet', '3', str(otv)).returncode == 0
    assert [z['message_thread_id'] for z in Api.zaprosy] == [18, 7]


def test_otvet_bez_temy_v_tablice_ne_uhodit_v_lichku_i_ne_teryaetsya(mir):
    (mir['tmp'] / 'gruppa.tsv').write_text(TSV.replace('7\t18\t7. тема\n', ''), encoding='utf-8')       # темы №7 в таблице нет
    otv = mir['tmp'] / 'o.md'
    otv.write_text('Готово.\n', encoding='utf-8')
    r = zapusti(mir, 'napr-otvet', '7', str(otv))
    assert r.returncode != 0 and Api.zaprosy == []                                    # в группу без темы не пишем
    assert [z['itog'] for z in zhurnal(mir, 7) if z['kuda'] == 'vladelec'] == ['oshibka-2']
