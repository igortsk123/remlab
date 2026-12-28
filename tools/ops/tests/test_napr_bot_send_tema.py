"""Z180-n2 К1: napr-bot-send --tema N — ответ ведущего в ТЕМУ группы (message_thread_id из gruppa-temy.tsv). Telegram подставной (локальный сервер), токен ненастоящий."""
import http.server
import json
import os
import subprocess
import sys
import threading

import pytest

KOD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor', 'napravleniya')
BOT = os.path.join(KOD, 'napr-bot-send')
TOKEN = '123456:ABC-TEST-TOKEN-NOT-REAL'
GRUPPA = '-1005835219050'
TEMY = '# rezhim\tgruppa\n# chat_id\t' + GRUPPA + '\n# bot\ttg-remlab\nnapravlenie\tmessage_thread_id\timya\n1\t5\t1. ИИ директор\n3\t7\t3. ЛК и API партнёра\n7\t18\t7. Конвейер товаров\n'


class Api(http.server.BaseHTTPRequestHandler):
    zaprosy = []
    otvety = []      # очередь заготовленных (код, тело); пусто — 200 ok

    def do_POST(self):
        dl = int(self.headers.get('Content-Length', 0))
        Api.zaprosy.append(json.loads(self.rfile.read(dl).decode('utf-8')))
        kod, body = Api.otvety.pop(0) if Api.otvety else (200, {'ok': True, 'result': {'message_id': 100 + len(Api.zaprosy)}})
        raw = json.dumps(body).encode('utf-8')
        self.send_response(kod)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


@pytest.fixture()
def mir(tmp_path):
    Api.zaprosy, Api.otvety = [], []
    srv = http.server.HTTPServer(('127.0.0.1', 0), Api)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    kanal = tmp_path / 'kanal'
    kanal.mkdir()
    (kanal / '.env').write_text(f'TELEGRAM_BOT_TOKEN={TOKEN}\n', encoding='utf-8')
    (kanal / 'access.json').write_text(json.dumps({'allowFrom': ['95903801']}), encoding='utf-8')
    env = dict(os.environ, NAPR_KANAL=str(kanal), NAPR_API_URL=f'http://127.0.0.1:{srv.server_port}', HOME=str(tmp_path),
               NAPR_GRUPPA_TEMY=str(tmp_path / 'gruppa-temy.tsv'))
    yield dict(env=env, tmp=tmp_path)
    srv.shutdown()


def zapusk(mir, *argv, text='ответ ведущего. Готово.'):
    return subprocess.run([sys.executable, '-I', BOT, '--napr', '3', '--metka', '🗂 ЛК', *argv], input=text, capture_output=True, text=True, env=mir['env'])


def test_tema_gruppy_chat_gruppy_i_nomer_temy(mir):
    (mir['tmp'] / 'gruppa-temy.tsv').write_text(TEMY, encoding='utf-8')
    r = zapusk(mir, '--tema', '3')
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d['ok'] and d['adres'] == 'gruppa' and d['tema'] == 7 and d['chat'] == GRUPPA
    assert [(z['chat_id'], z['message_thread_id']) for z in Api.zaprosy] == [(GRUPPA, 7)]
    assert TOKEN not in r.stdout + r.stderr


def test_tema_7_konvejer_tovarov_thread_18(mir):
    (mir['tmp'] / 'gruppa-temy.tsv').write_text(TEMY, encoding='utf-8')
    r = subprocess.run([sys.executable, '-I', BOT, '--napr', '7', '--metka', '🛒 Конвейер товаров', '--tema', '7'], input='привет', capture_output=True, text=True, env=mir['env'])
    assert r.returncode == 0 and Api.zaprosy[0]['message_thread_id'] == 18


def test_net_fajla_gruppy_lichnyj_chat_bez_temy(mir):
    r = zapusk(mir, '--tema', '3')
    assert r.returncode == 0
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d['adres'] == 'lichka' and d['tema'] is None and d['chat'] == '95903801'
    assert 'message_thread_id' not in Api.zaprosy[0] and Api.zaprosy[0]['chat_id'] == '95903801'


def test_rezhim_lichka_v_fajle_ne_shlyot_v_gruppu(mir):
    (mir['tmp'] / 'gruppa-temy.tsv').write_text(TEMY.replace('# rezhim\tgruppa', '# rezhim\tlichka'), encoding='utf-8')
    assert zapusk(mir, '--tema', '3').returncode == 0
    assert Api.zaprosy[0]['chat_id'] == '95903801' and 'message_thread_id' not in Api.zaprosy[0]


def test_bez_tema_prezhnee_povedenie_dazhe_v_rezhime_gruppy(mir):
    (mir['tmp'] / 'gruppa-temy.tsv').write_text(TEMY, encoding='utf-8')
    assert zapusk(mir).returncode == 0
    assert Api.zaprosy[0]['chat_id'] == '95903801' and 'message_thread_id' not in Api.zaprosy[0]


def test_gruppa_a_temy_net_kod_2_i_nichego_ne_shlyotsya(mir):
    (mir['tmp'] / 'gruppa-temy.tsv').write_text(TEMY, encoding='utf-8')
    r = subprocess.run([sys.executable, '-I', BOT, '--napr', '4', '--metka', 'x', '--tema', '4'], input='текст', capture_output=True, text=True, env=mir['env'])
    assert r.returncode == 2 and 'нет темы' in r.stderr and Api.zaprosy == []


def test_plohoj_nomer_temy_kod_2(mir):
    r = zapusk(mir, '--tema', 'x')
    assert r.returncode == 2 and Api.zaprosy == []


def test_zapasnoj_text_tozhe_v_temu(mir):
    (mir['tmp'] / 'gruppa-temy.tsv').write_text(TEMY, encoding='utf-8')
    Api.otvety = [(400, {'ok': False, 'description': "Bad Request: can't parse entities"})]
    r = zapusk(mir, '--tema', '3')
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert r.returncode == 0 and d['format'] == 'text' and len(Api.zaprosy) == 2
    assert all(z['message_thread_id'] == 7 for z in Api.zaprosy) and 'parse_mode' not in Api.zaprosy[1]


def test_dlinnyj_otvet_vse_chasti_v_temu(mir):
    (mir['tmp'] / 'gruppa-temy.tsv').write_text(TEMY, encoding='utf-8')
    r = zapusk(mir, '--tema', '3', text='\n\n'.join(['абзац ' + 'я' * 1500] * 6))
    assert r.returncode == 0 and len(Api.zaprosy) >= 3 and {z['message_thread_id'] for z in Api.zaprosy} == {7}


def test_napr_py_peredayot_tema_v_komandu(monkeypatch, tmp_path):
    sys.path.insert(0, KOD)
    import napr  # noqa: E402
    zapisano = {}
    monkeypatch.setattr(napr, 'zapusk', lambda cel, komanda, vhod='', taimaut=240: zapisano.update(cel=cel, k=komanda) or (0, '{"ok": true, "message_ids": [5], "format": "markdownv2", "adres": "gruppa", "tema": 7}\n', ''))
    monkeypatch.setenv('NAPR_REESTR', str(tmp_path / 'sessii.tsv'))
    monkeypatch.setenv('NAPR_STATE_DIR', str(tmp_path / 'st'))
    monkeypatch.setenv('NAPR_ZHURNAL', str(tmp_path))
    (tmp_path / 'sessii.tsv').write_text('3\tcommon\tmenedzher-3\n', encoding='utf-8')
    f = tmp_path / 'otvet.txt'
    f.write_text('текст', encoding='utf-8')
    assert napr.cmd_otvet(['3', str(f)]) == 0
    assert zapisano['cel'] == 'router' and ' --napr 3 ' in zapisano['k'] and zapisano['k'].endswith('--tema 3')
