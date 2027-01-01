"""Z180-n13 (включение ведущих в темах): список включённых тем «# vedushchie» (пилот одной темы без смены адреса auto), доставка в живое окно ведущего
(сессия:окно в sessii.tsv), napr-vhod одной командой (текст, голос, фото), реакция 👀 «принято», gruppa.py nastroit --vedushchie. ssh, tmux, stt, Telegram — подставные."""
import http.server
import json
import os
import subprocess
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_napr_bot_send_tema import Api, TOKEN  # noqa: E402
from test_napr_prinyal import KOD, SSH, sozdat  # noqa: E402

GRUPPA_PY = os.path.join(KOD, '..', 'ad2', 'gruppa.py')
BOT = os.path.join(KOD, 'napr-bot-send')
CHAT = '-1005835219050'
TEMY = ('napravlenie\tmessage_thread_id\timya\n3\t7\t3. ЛК и API партнёра\n4\t8\t4. Покраска\n7\t18\t7. Конвейер товаров\n')
# окна ведущего: сессия common — одно окно remlab-c1; сессии work нет вовсе. Вызовы пишутся в tmux.log
TMUX_C1 = '''#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
open(os.environ['TMUX_LOG'], 'a').write(' '.join(a) + '\\n')
if a[0] == 'has-session':
    sys.exit(0 if a[-1] == 'common' else 1)
if a[0] == 'list-windows':
    t = a[a.index('-t') + 1]
    if t == 'common':
        print('@5 remlab-c1' if any('window_id' in x for x in a) else 'remlab-c1')
        sys.exit(0)
    sys.exit(1)
if a[0] == 'capture-pane':
    print('● работаю\\nesc to interrupt')
sys.exit(0)
'''
STT_OK = '#!/bin/bash\necho "перекрась диван в серый"\n'
STT_PLOHOJ = '#!/bin/bash\nexit 1\n'
BOT_ZAGLUSHKA = '#!/usr/bin/env python3\nimport os, sys\nopen(os.environ["BOT_LOG"], "a").write(" ".join(sys.argv[1:]) + "\\n")\n'


def gruppa_tsv(rezhim='gruppa', vedushchie=None):
    sh = f'# rezhim\t{rezhim}\n# chat_id\t{CHAT}\n# bot\ttg-remlab\n'
    if vedushchie is not None:
        sh += f'# vedushchie\t{vedushchie}\n'
    return sh + TEMY


@pytest.fixture()
def mir(tmp_path):
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    sozdat(bin_ / 'tmux', TMUX_C1)
    sozdat(bin_ / 'ssh', SSH)
    sozdat(tmp_path / 'stt', STT_OK)
    sozdat(tmp_path / 'bot', BOT_ZAGLUSHKA)
    (tmp_path / 'sessii.tsv').write_text('3\tcommon\tmenedzher-3\n4\tcommon\tcommon:remlab-c1\n7\tcommon\tmenedzher-7\n', encoding='utf-8')
    (tmp_path / 'gruppa.tsv').write_text(gruppa_tsv('lichka', '4'), encoding='utf-8')
    (tmp_path / 'tekst.md').write_text('Покажи итоги по дивану.\n', encoding='utf-8')
    (tmp_path / 'foto.jpg').write_bytes(b'\xff\xd8\xff\x00\x01binarnoe\xfe')
    (tmp_path / 'golos.ogg').write_bytes(b'OggS')
    env = dict(os.environ, PATH=f'{bin_}:{os.environ["PATH"]}', NAPR_SSH=str(bin_ / 'ssh'), NAPR_SELF='router', NAPR_REESTR=str(tmp_path / 'sessii.tsv'),
               NAPR_STATE_DIR=str(tmp_path / 'st'), NAPR_ZHURNAL=str(tmp_path), NAPR_VHOD=str(tmp_path / 'vhod'), NAPR_PAUSE='0', NAPR_WAIT_BUSY='0',
               NAPR_ACK_WAIT='0', NAPR_PRIJOM_PUT=os.path.join(KOD, 'napr-prijom'), NAPR_PRINYAL_PUT=os.path.join(KOD, 'napr-prinyal'), NAPR_PROEKT=str(tmp_path),
               NAPR_GRUPPA_TEMY=str(tmp_path / 'gruppa.tsv'), NAPR_STT=str(tmp_path / 'stt'), NAPR_BOT_PUT=str(tmp_path / 'bot'),
               TMUX_LOG=str(tmp_path / 'tmux.log'), BOT_LOG=str(tmp_path / 'bot.log'), HOME=str(tmp_path))
    return dict(env=env, tmp=tmp_path)


def zapusti(mir, imya, *args, **env):
    return subprocess.run([sys.executable, '-I', os.path.join(KOD, imya), *args], capture_output=True, text=True, env=dict(mir['env'], **env))


def vhod(mir, *dop, thread='8', msg='601', **env):
    return zapusti(mir, 'napr-vhod', '--thread', thread, '--msg', msg, '--ot', 'владелец', *dop, '--queue', **env)


def zapis(mir, msg='601', chat=CHAT):
    return json.load(open(mir['tmp'] / 'st' / 'vhod-vladelca' / f'{chat}_{msg}.json', encoding='utf-8'))


def vstavki(mir):
    return [p.read_text(encoding='utf-8') for p in sorted((mir['tmp'] / 'vhod').iterdir()) if p.name.endswith('-marshrut.txt')]


def tmux_log(mir):
    try:
        return (mir['tmp'] / 'tmux.log').read_text(encoding='utf-8')
    except OSError:
        return ''


def bot_log(mir):
    try:
        return (mir['tmp'] / 'bot.log').read_text(encoding='utf-8')
    except OSError:
        return ''


# ───────────── список включённых тем ─────────────
def test_pilot_odna_tema_rezhim_lichka_ostalnye_ne_idut(mir):
    zapusti(mir, 'napr-prinyal', '4', '1')
    assert vhod(mir, '--tekst', 'проверка').returncode == 0
    assert zapis(mir)['status'] == 'prinyato' and zapis(mir)['n'] == '4'
    r = vhod(mir, '--tekst', 'проверка', thread='7', msg='602')                    # тема №3 не включена
    assert r.returncode == 3 and not (mir['tmp'] / 'st' / 'vhod-vladelca' / f'{CHAT}_602.json').exists()


@pytest.mark.parametrize('vedushchie, rezhim, ozhidaem', [
    (None, 'gruppa', 0),            # строки нет, режим gruppa — как до n13: все темы
    (None, 'lichka', 3),            # строки нет, личный режим — ничего
    ('net', 'gruppa', 3),           # выключено явно даже при режиме gruppa
    ('vse', 'lichka', 0),           # все темы без смены режима
    ('4,7', 'lichka', 0),
    ('3', 'gruppa', 3),             # в списке только №3: №4 не идёт даже при режиме gruppa
])
def test_vklyuchenie_tem_tablica(mir, vedushchie, rezhim, ozhidaem):
    (mir['tmp'] / 'gruppa.tsv').write_text(gruppa_tsv(rezhim, vedushchie), encoding='utf-8')
    zapusti(mir, 'napr-prinyal', '4', '1')
    assert vhod(mir, '--tekst', 'проверка').returncode == ozhidaem


# ───────────── окно существующего ведущего ─────────────
def test_dostavka_v_zhivoe_okno_vedushchego_bez_podema_menedzhera(mir):
    zapusti(mir, 'napr-prinyal', '4', '1')
    assert vhod(mir, '--tekst', 'проверка').returncode == 0
    log = tmux_log(mir)
    assert 'new-window' not in log and 'new-session' not in log and 'list-windows -t common' in log and 'paste-buffer' in log and '-t @5' in log
    assert 'napr-otvet 4' in vstavki(mir)[0]


def test_net_okna_vedushchego_kod_16_nichego_ne_podnimaem(mir):
    (mir['tmp'] / 'sessii.tsv').write_text('4\tcommon\twork:remlab-c1\n', encoding='utf-8')                  # сессии work подставной tmux не знает
    r = vhod(mir, '--tekst', 'проверка')
    assert r.returncode == 16 and 'new-window' not in tmux_log(mir) and 'new-session' not in tmux_log(mir)
    assert 'не найдено' in r.stderr
    assert zapis(mir)['status'] == 'ozhidaet'                                                              # слово не потеряно: в очереди


def test_obychnyj_menedzher_bez_dvoetochiya_po_staromu(mir):
    (mir['tmp'] / 'gruppa.tsv').write_text(gruppa_tsv('lichka', '3'), encoding='utf-8')
    zapusti(mir, 'napr-prinyal', '3', '1')
    vhod(mir, '--tekst', 'проверка', thread='7')
    assert 'list-windows -t work' in tmux_log(mir) and 'list-windows -t common' not in tmux_log(mir)


def test_marshrut_napryamuyu_tozhe_po_spisku(mir):
    zapusti(mir, 'napr-prinyal', '4', '1')
    (mir['tmp'] / 'tekst.md').write_text('проверка\n', encoding='utf-8')
    r7 = zapusti(mir, 'napr-marshrut', '--thread', '7', '--msg', '611', str(mir['tmp'] / 'tekst.md'), '--queue')
    r8 = zapusti(mir, 'napr-marshrut', '--thread', '8', '--msg', '612', str(mir['tmp'] / 'tekst.md'), '--queue')
    assert r7.returncode == 3 and r8.returncode == 0, r8.stderr


# ───────────── napr-vhod: текст, голос, фото ─────────────
def test_golos_cherez_stt_s_pometkoj(mir):
    zapusti(mir, 'napr-prinyal', '4', '1')
    r = vhod(mir, '--golos', str(mir['tmp'] / 'golos.ogg'))
    assert r.returncode == 0, r.stderr
    assert '🎤 перекрась диван в серый' in vstavki(mir)[0]


def test_golos_ne_raspoznan_dostavlyaetsya_s_pometkoj_i_faylom(mir):
    sozdat(mir['tmp'] / 'stt', STT_PLOHOJ)
    zapusti(mir, 'napr-prinyal', '4', '1')
    r = vhod(mir, '--golos', str(mir['tmp'] / 'golos.ogg'))
    assert r.returncode == 0
    t = vstavki(mir)[0]
    assert 'расшифровать не удалось' in t and f'📎 вложение (на common): {mir["tmp"]}/napravleniya/vlozheniya/' in t


def test_foto_kopiya_na_mashinu_vedushchego_bajt_v_bajt(mir):
    zapusti(mir, 'napr-prinyal', '4', '1')
    r = vhod(mir, '--tekst', 'вот диван', '--foto', str(mir['tmp'] / 'foto.jpg'))
    assert r.returncode == 0, r.stderr
    kopiya = mir['tmp'] / 'napravleniya' / 'vlozheniya' / f'{CHAT}_601-foto.jpg'
    assert kopiya.read_bytes() == (mir['tmp'] / 'foto.jpg').read_bytes()
    polnyj = f'{mir["tmp"]}/napravleniya/vlozheniya/{CHAT}_601-foto.jpg'      # полный путь с машины ведущего (её $HOME), не «~/…»
    assert f'📎 вложение (на common): {polnyj}' in vstavki(mir)[0]
    assert '~/napravleniya' not in vstavki(mir)[0]
    assert zapis(mir)['vlozheniya'] == [f'(на common): {polnyj}']


# молчит ТОЛЬКО команда копирования вложения (путь не печатается); остальные вызовы (окно, отметка приёма) — как обычно
SSH_BEZ_VYVODA = ('#!/usr/bin/env bash\nnast="$(dirname "$0")/ssh-nastoyashchij"\n'
                  'case "$*" in *napravleniya/vlozheniya*) "$nast" "$@" > /dev/null ;; *) exec "$nast" "$@" ;; esac\n')


def test_foto_skopirovano_no_put_ne_poluchen_eto_nedostavka(mir):
    """Z4317: машина ведущего не напечатала полный путь — вложение не считается доставленным (строка «~/…» ведущего путала)."""
    sozdat(mir['tmp'] / 'bin' / 'ssh-nastoyashchij', SSH)
    sozdat(mir['tmp'] / 'bin' / 'ssh', SSH_BEZ_VYVODA)
    zapusti(mir, 'napr-prinyal', '4', '1')
    r = vhod(mir, '--tekst', 'вот диван', '--foto', str(mir['tmp'] / 'foto.jpg'))
    assert r.returncode == 0, r.stderr
    assert 'полный путь не получен' in r.stderr
    t = vstavki(mir)[0]
    assert '⚠ вложение foto.jpg до тебя не дошло' in t and '📎' not in t
    assert zapis(mir)['vlozheniya'] == []



def ssh_pechataet(fajl_vyvoda):
    """Z4317: ssh-подмена — копирование вложения идёт по-настоящему, но вместо его вывода машина «печатает» содержимое fajl_vyvoda (баннер, чужой путь, «~/…»)."""
    return ('#!/usr/bin/env bash\nnast="$(dirname "$0")/ssh-nastoyashchij"\n'
            f'case "$*" in *napravleniya/vlozheniya*) "$nast" "$@" > /dev/null; rc=$?; cat "{fajl_vyvoda}"; exit $rc ;; *) exec "$nast" "$@" ;; esac\n')


def foto_s_vyvodom(mir, vyvod):
    fajl = mir['tmp'] / 'ssh-vyvod.txt'
    fajl.write_text(vyvod, encoding='utf-8')
    sozdat(mir['tmp'] / 'bin' / 'ssh-nastoyashchij', SSH)
    sozdat(mir['tmp'] / 'bin' / 'ssh', ssh_pechataet(fajl))
    zapusti(mir, 'napr-prinyal', '4', '1')
    r = vhod(mir, '--tekst', 'вот диван', '--foto', str(mir['tmp'] / 'foto.jpg'))
    assert r.returncode == 0, r.stderr
    return r, vstavki(mir)[0]


@pytest.mark.parametrize('vyvod', [f'~/napravleniya/vlozheniya/{CHAT}_601-foto.jpg\n', f'napravleniya/vlozheniya/{CHAT}_601-foto.jpg\n'])
def test_put_ne_ot_kornya_eto_nedostavka(mir, vyvod):
    """Z4317 (p17 M05): «~/…» и относительный путь — ровно исходный дефект: ведущий на другой машине файл не найдёт."""
    r, t = foto_s_vyvodom(mir, vyvod)
    assert 'полный путь не получен' in r.stderr
    assert '⚠ вложение foto.jpg до тебя не дошло' in t and '📎' not in t
    assert zapis(mir)['vlozheniya'] == []


def test_put_ot_kornya_no_chuzhoj_eto_nedostavka(mir):
    """Z4317 (p17 M06): путь от «/», но не на …/napravleniya/vlozheniya/<имя файла> — не наш файл."""
    r, t = foto_s_vyvodom(mir, f'{mir["tmp"]}/napravleniya/drugoe/{CHAT}_601-foto.jpg\n')
    assert 'полный путь не получен' in r.stderr
    assert '📎' not in t and zapis(mir)['vlozheniya'] == []


def test_shum_pered_putem_berem_poslednyuyu_stroku(mir):
    """Z4317 (p17 M07/M08): баннер ssh перед путём — в письмо идёт только последняя строка (полный путь), без шума."""
    polnyj = f'{mir["tmp"]}/napravleniya/vlozheniya/{CHAT}_601-foto.jpg'
    r, t = foto_s_vyvodom(mir, f'Welcome to common\nLast login: today\n{polnyj}\n')
    assert f'📎 вложение (на common): {polnyj}' in t
    assert 'Welcome' not in t and 'Last login' not in t
    assert zapis(mir)['vlozheniya'] == [f'(на common): {polnyj}']

def test_foto_ne_nashlos_slovo_vse_ravno_dostavleno_s_predupregdeniem(mir):
    zapusti(mir, 'napr-prinyal', '4', '1')
    r = vhod(mir, '--tekst', 'вот диван', '--foto', str(mir['tmp'] / 'net-takogo.jpg'))
    assert r.returncode == 0
    t = vstavki(mir)[0]
    assert 'вложение net-takogo.jpg до тебя не дошло' in t and 'вот диван' in t
    assert '⚠ вложение net-takogo.jpg до тебя не дошло' in r.stderr                                            # хук по этой строке ставит foto=ne-doshlo


def test_vhod_bez_soderzhaniya_i_bez_nomera_kod_2(mir):
    assert zapusti(mir, 'napr-vhod', '--thread', '8', '--msg', '601').returncode == 2
    assert zapusti(mir, 'napr-vhod', '--thread', '8', '--tekst', 'x').returncode == 2


def test_general_chuzhoj_chat_i_otklyuchennaya_tema_kod_3_foto_ne_kopiruetsya(mir):
    assert vhod(mir, '--tekst', 'x', thread='0').returncode == 3
    assert vhod(mir, '--tekst', 'x', '--chat', '-1009999999999').returncode == 3
    r = vhod(mir, '--tekst', 'x', '--foto', str(mir['tmp'] / 'foto.jpg'), thread='7')
    assert r.returncode == 3 and not (mir['tmp'] / 'napravleniya').exists()


def test_povtor_vhoda_ne_dublit_v_okno(mir):
    zapusti(mir, 'napr-prinyal', '4', '1')
    assert vhod(mir, '--tekst', 'проверка').returncode == 0
    r = vhod(mir, '--tekst', 'проверка')
    assert r.returncode == 0 and len(vstavki(mir)) == 1


# ───────────── реакция «принято» ─────────────
def test_reakciya_posle_prinyatiya_odin_raz(mir):
    zapusti(mir, 'napr-prinyal', '4', '1')
    assert vhod(mir, '--tekst', 'проверка', NAPR_REAKCIYA='1').returncode == 0
    assert bot_log(mir).strip() == f'--reakciya {CHAT} 601' and zapis(mir)['reakciya'] == 'ok'
    vhod(mir, '--tekst', 'проверка', NAPR_REAKCIYA='1')                                                    # повтор — реакцию заново не ставим
    assert bot_log(mir).count('--reakciya') == 1


def test_reakciya_ne_stavitsya_bez_prinyatiya_i_vyklyuchaetsya(mir):
    r = vhod(mir, '--tekst', 'проверка', NAPR_REAKCIYA='1')                                                # отметки нет → 17
    assert r.returncode == 17 and bot_log(mir) == ''
    zapusti(mir, 'napr-prinyal', '4', '2')
    vhod(mir, '--tekst', 'проверка', msg='602', NAPR_REAKCIYA='0')
    assert bot_log(mir) == ''


def test_reakciya_po_umolchaniyu_vyklyuchena(mir):
    # владелец 29.12 (TG 393): «перестань мне лайки ставить» — без NAPR_REAKCIYA=1 реакцию не ставим вообще, слово при этом принято
    zapusti(mir, 'napr-prinyal', '4', '1')
    r = vhod(mir, '--tekst', 'проверка')
    assert r.returncode == 0 and zapis(mir)['status'] == 'prinyato'
    assert bot_log(mir) == '' and 'reakciya' not in zapis(mir)
    zapusti(mir, 'napr-prinyal', '4', '2')
    vhod(mir, '--tekst', 'проверка', msg='603', NAPR_REAKCIYA='да')                                        # не «1» — тоже не ставим
    assert bot_log(mir) == ''


def test_sboj_reakcii_ne_menyaet_itog_dostavki(mir):
    sozdat(mir['tmp'] / 'bot', '#!/usr/bin/env python3\nimport sys\nsys.exit(3)\n')
    zapusti(mir, 'napr-prinyal', '4', '1')
    r = vhod(mir, '--tekst', 'проверка', NAPR_REAKCIYA='1')
    assert r.returncode == 0 and zapis(mir)['status'] == 'prinyato' and zapis(mir)['reakciya'] == 'kod-3'


# ───────────── napr-bot-send: темы и реакция ─────────────
@pytest.fixture()
def telegram(tmp_path):
    Api.zaprosy, Api.otvety = [], []
    srv = http.server.HTTPServer(('127.0.0.1', 0), Api)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    kanal = tmp_path / 'kanal'
    kanal.mkdir()
    (kanal / '.env').write_text(f'TELEGRAM_BOT_TOKEN={TOKEN}\n', encoding='utf-8')
    (kanal / 'access.json').write_text(json.dumps({'allowFrom': ['95903801']}), encoding='utf-8')
    env = dict(os.environ, NAPR_KANAL=str(kanal), NAPR_API_URL=f'http://127.0.0.1:{srv.server_port}', HOME=str(tmp_path), NAPR_GRUPPA_TEMY=str(tmp_path / 'g.tsv'))
    yield dict(env=env, tmp=tmp_path)
    srv.shutdown()


def otvet(tg, napr, tema):
    return subprocess.run([sys.executable, '-I', BOT, '--napr', napr, '--metka', 'метка', '--tema', tema], input='ответ', capture_output=True, text=True, env=tg['env'])


def test_bot_send_pilot_tema_v_gruppu_ostalnye_v_lichku(telegram):
    (telegram['tmp'] / 'g.tsv').write_text(gruppa_tsv('lichka', '4'), encoding='utf-8')
    a = json.loads(otvet(telegram, '4', '4').stdout.strip().splitlines()[-1])
    b = json.loads(otvet(telegram, '3', '3').stdout.strip().splitlines()[-1])
    assert a['adres'] == 'gruppa' and a['tema'] == 8 and b['adres'] == 'lichka' and b['tema'] is None
    assert [(z['chat_id'], z.get('message_thread_id')) for z in Api.zaprosy] == [(CHAT, 8), ('95903801', None)]


def test_bot_send_net_vyklyuchaet_dazhe_pri_rezhime_gruppa(telegram):
    (telegram['tmp'] / 'g.tsv').write_text(gruppa_tsv('gruppa', 'net'), encoding='utf-8')
    assert json.loads(otvet(telegram, '4', '4').stdout.strip().splitlines()[-1])['adres'] == 'lichka'


def test_bot_send_bez_stroki_i_rezhim_lichka_otvet_v_lichku(telegram):
    (telegram['tmp'] / 'g.tsv').write_text(gruppa_tsv('lichka'), encoding='utf-8')
    assert json.loads(otvet(telegram, '4', '4').stdout.strip().splitlines()[-1])['adres'] == 'lichka'


def test_bot_send_bez_stroki_vedushchie_po_rezhimu_kak_ranshe(telegram):
    (telegram['tmp'] / 'g.tsv').write_text(gruppa_tsv('gruppa'), encoding='utf-8')
    assert json.loads(otvet(telegram, '7', '7').stdout.strip().splitlines()[-1])['tema'] == 18


def test_bot_send_reakciya_otpravlyaet_setMessageReaction_bez_novogo_soobshcheniya(telegram):
    r = subprocess.run([sys.executable, '-I', BOT, '--reakciya', CHAT, '601'], capture_output=True, text=True, env=telegram['env'])
    assert r.returncode == 0, r.stderr
    assert Api.zaprosy == [{'chat_id': CHAT, 'message_id': 601, 'reaction': [{'type': 'emoji', 'emoji': '👀'}]}]
    assert TOKEN not in r.stdout + r.stderr


def test_bot_send_reakciya_otkaz_telegram_kod_3_i_nevernyj_vyzov_kod_2(telegram):
    Api.otvety = [(400, {'ok': False, 'description': f'Bad Request: REACTION_INVALID {TOKEN}'})]
    r = subprocess.run([sys.executable, '-I', BOT, '--reakciya', CHAT, '601'], capture_output=True, text=True, env=telegram['env'])
    assert r.returncode == 3 and TOKEN not in r.stdout + r.stderr
    assert subprocess.run([sys.executable, '-I', BOT, '--reakciya', 'abc', '601'], capture_output=True, text=True, env=telegram['env']).returncode == 2
    assert subprocess.run([sys.executable, '-I', BOT, '--reakciya', CHAT], capture_output=True, text=True, env=telegram['env']).returncode == 2


# ───────────── gruppa.py: настройка списка и адрес auto не меняется ─────────────
def gruppa(tmp, *a):
    env = dict(os.environ, HOME=str(tmp), AD2_GRUPPA_TEMY=str(tmp / 'g.tsv'))
    return subprocess.run([sys.executable, '-I', GRUPPA_PY, *a], capture_output=True, text=True, env=env)


def test_gruppa_nastroit_vedushchie_i_adres_auto_ostaetsya_lichnym(tmp_path):
    (tmp_path / 'g.tsv').write_text(gruppa_tsv('lichka'), encoding='utf-8')
    r = gruppa(tmp_path, 'nastroit', '--vedushchie', '4')
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)['vedushchie'] == '4'
    assert gruppa(tmp_path, 'adresat').stdout.strip() == 'tg-remlab/95903801'                              # AD2 пилотом не затронут
    assert '# vedushchie\t4' in (tmp_path / 'g.tsv').read_text(encoding='utf-8') and '4\t8\t4. Покраска' in (tmp_path / 'g.tsv').read_text(encoding='utf-8')


def test_gruppa_vedushchie_smena_net_i_ubrat(tmp_path):
    (tmp_path / 'g.tsv').write_text(gruppa_tsv('lichka', '4'), encoding='utf-8')
    assert json.loads(gruppa(tmp_path, 'nastroit', '--vedushchie', '4,1').stdout)['vedushchie'] == '4,1'
    assert json.loads(gruppa(tmp_path, 'nastroit', '--vedushchie', 'net').stdout)['vedushchie'] == 'net'
    r = gruppa(tmp_path, 'nastroit', '--vedushchie', '-')
    assert json.loads(r.stdout)['vedushchie'] is None and 'vedushchie' not in (tmp_path / 'g.tsv').read_text(encoding='utf-8')
    assert (tmp_path / 'g.tsv.bak-gruppa').exists()


@pytest.mark.parametrize('plokho', ['0', '8', '4;5', 'vse,4', 'все', '4,'])
def test_gruppa_vedushchie_plohoe_znachenie_otkaz_fajl_ne_menyaetsya(tmp_path, plokho):
    (tmp_path / 'g.tsv').write_text(gruppa_tsv('lichka', '4'), encoding='utf-8')
    do = (tmp_path / 'g.tsv').read_text(encoding='utf-8')
    assert gruppa(tmp_path, 'nastroit', '--vedushchie', plokho).returncode != 0
    assert (tmp_path / 'g.tsv').read_text(encoding='utf-8') == do


def test_gruppa_otkat_pilota_odnoj_komandoj_i_polnyj_otkat(tmp_path):
    (tmp_path / 'g.tsv').write_text(gruppa_tsv('gruppa', 'vse'), encoding='utf-8')
    gruppa(tmp_path, 'nastroit', '--rezhim', 'lichka', '--vedushchie', 'net')                             # полный откат: лично и ни одна тема не идёт
    assert json.loads(gruppa(tmp_path, 'pokazat').stdout)['rezhim'] == 'lichka'
    assert gruppa(tmp_path, 'adresat').stdout.strip() == 'tg-remlab/95903801'
