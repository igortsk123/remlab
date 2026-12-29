"""Менеджеры-агенты направлений: доставка директор → менеджер, ответ менеджер → владелец с меткой, подъём без окна, токен не утекает
(Z166, этап 4; владелец TG 6636/6688/6692). Telegram, ssh, tmux и claude — подставные (локальные); настоящих сетей и сессий нет.
    python3 tools/ops/tests/test_napravleniya.py          (шаг CI и prepush; код возврата = число провалов)
    python -m pytest tools/ops/tests/test_napravleniya.py  (то же — один pytest-тест)
Потом те же проверки гоняются на МУТАНТАХ кода (поломка в одной строке) — каждый обязан дать хотя бы один провал: тест «красный»."""
import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_napravleniya')
import tempfile  # noqa: E402

KOD = os.environ.get('NAPR_KOD_TEST') or os.path.join(ROOT, 'tools', 'direktor', 'napravleniya')
sys.path.insert(0, KOD)
import napr_kartochka as NK  # noqa: E402 — единственный источник меток направлений (a5)
sys.path.remove(KOD)
M = NK.METKI


def ekr_md(t):
    return "".join("\\" + c if c in "_*[]()~`>#+-=|{}.!\\" else c for c in t)

import hashlib  # noqa: E402


def sha_fajla(p):
    return hashlib.sha1(open(p, 'rb').read()).hexdigest()
PY = sys.executable

FAKE_SSH = r'''import json, os, sys
a = sys.argv[1:]
i = 0
while i < len(a) and a[i].startswith('-'):
    i += 2 if a[i] == '-o' else 1
host = a[i]
cmd = ' '.join(a[i + 1:])
open(os.environ['FAKE_SSH_LOG'], 'a').write(json.dumps({'host': host, 'cmd': cmd}) + '\n')
if os.environ.get('FAKE_SSH_FAIL') in (host, 'all'):
    sys.exit(255)
os.execvp('bash', ['bash', '-c', cmd])
'''

FAKE_TMUX = r'''import json, os, sys
P = os.environ['FAKE_TMUX_STATE']
S = json.load(open(P))
a = sys.argv[1:]
cmd, rest = a[0], a[1:]
S['log'].append(a)
rc = 0
def opt(flag, default=None):
    return rest[rest.index(flag) + 1] if flag in rest else default
def okna(sess):
    return S['sessions'].get(sess, {}).get('windows')
def nov(sess, name, argv):
    wid = '@%d' % S['next']
    S['next'] += 1
    S['sessions'].setdefault(sess, {'windows': []})['windows'].append({'id': wid, 'name': name, 'argv': argv, 'busy_n': 0, 'sticky': False,
                                                                        'input': '', 'eat_enter': 0, 'dialog': '', 'pane': ['❯ ']})
def okno(t):
    for s in S['sessions'].values():
        for w in s['windows']:
            if w['id'] == t:
                return w
out = ''
if cmd == 'has-session':
    rc = 0 if opt('-t') in S['sessions'] else 1
elif cmd == 'list-windows':
    ws = okna(opt('-t'))
    if ws is None:
        rc = 1
    else:
        out = ''.join(opt('-F').replace('#{window_id}', w['id']).replace('#{window_name}', w['name']) + '\n' for w in ws)
elif cmd in ('new-window', 'new-session'):
    i = 0
    name = opt('-n')
    sess = opt('-t', '').rstrip(':') if cmd == 'new-window' else opt('-s')
    flags = {'-d': 0, '-t': 1, '-n': 1, '-s': 1, '-x': 1, '-y': 1}
    while i < len(rest) and rest[i] in flags:
        i += 1 + flags[rest[i]]
    nov(sess, name, rest[i:])
elif cmd == 'capture-pane':
    w = okno(opt('-t'))
    if w is None:
        rc = 1
    else:
        lines = list(w['pane'])
        if w['input']:
            lines.append('❯ [Pasted text #1 +%d lines]' % w['input'].count('\n'))
        if w['dialog']:
            lines.append(w['dialog'])
        if w['sticky'] or w['busy_n'] > 0:
            lines.append('✻ Working… (esc to interrupt)')
            w['busy_n'] = max(0, w['busy_n'] - 1)
        out = '\n'.join(lines) + '\n' + '\n' * 30   # настоящая панель: внизу пустые строки
elif cmd == 'load-buffer':
    S.setdefault('buffers', {})[opt('-b')] = open(rest[-1], encoding='utf-8').read()
elif cmd == 'paste-buffer':
    w = okno(opt('-t'))
    b = opt('-b')
    w['input'] += S['buffers'][b]
    S.setdefault('pasted', []).append({'buffer': b, 'okno': w['id'], 'tekst': S['buffers'][b]})
elif cmd == 'send-keys':
    w = okno(opt('-t'))
    keys = rest[rest.index('-t') + 2:]
    for k in keys:
        if k == 'C-u':
            w['input'] = ''
        elif k == 'Enter':
            if w['eat_enter'] > 0:
                w['eat_enter'] -= 1
            elif w['input']:
                S.setdefault('otpravleno', []).append({'okno': w['id'], 'tekst': w['input']})
                w['input'] = ''
                w['busy_n'] = 3
elif cmd in ('delete-buffer', 'set-window-option'):
    pass
json.dump(S, open(P, 'w'))
sys.stdout.write(out)
sys.exit(rc)
'''


class Api(http.server.BaseHTTPRequestHandler):
    zaprosy = []
    rezhim = 'normal'
    schetchik = [100]
    TOKEN = ''

    def log_message(self, *a):
        pass

    def do_POST(self):
        dl = int(self.headers.get('Content-Length', 0))
        body = json.loads(self.rfile.read(dl) or b'{}')
        Api.zaprosy.append({'path': self.path, 'body': body})
        if Api.rezhim == 'unauth':
            kod, ans = 401, {'ok': False, 'description': 'Unauthorized ' + self.path}
        elif 'BADMD' in body.get('text', '') and body.get('parse_mode'):
            kod, ans = 400, {'ok': False, 'description': "Bad Request: can't parse entities: BADMD"}
        else:
            Api.schetchik[0] += 1
            kod, ans = 200, {'ok': True, 'result': {'message_id': Api.schetchik[0]}}
        raw = json.dumps(ans).encode()
        self.send_response(kod)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class Suite:
    def __init__(self, kod, tmp, token):
        self.kod, self.tmp, self.token = kod, tmp, token
        self.bad = []
        self.vse_vyvody = []
        self.polka = os.path.join(tmp, 'polka')
        os.makedirs(self.polka)
        for nm, src in (('fake-ssh', FAKE_SSH), ('fake-tmux', FAKE_TMUX)):
            with open(os.path.join(self.polka, nm), 'w') as f:
                f.write('#!/usr/bin/env python3\n' + src)
            os.chmod(os.path.join(self.polka, nm), 0o755)
        self.kanal = os.path.join(tmp, 'kanal')
        os.makedirs(self.kanal)
        with open(os.path.join(self.kanal, '.env'), 'w') as f:
            f.write(f'TELEGRAM_BOT_TOKEN={token}\n')
        with open(os.path.join(self.kanal, 'access.json'), 'w') as f:
            json.dump({'dmPolicy': 'allowlist', 'allowFrom': ['4242']}, f)
        self.zhurnal = os.path.join(tmp, 'zhurnal')
        self.vhod = os.path.join(tmp, 'vhod')
        self.prompty = os.path.join(tmp, 'prompty')
        os.makedirs(self.zhurnal)
        os.makedirs(self.prompty)
        with open(os.path.join(self.prompty, 'menedzher-2.txt'), 'w') as f:
            f.write('ПРОМПТ-МЕНЕДЖЕРА-2\n')
        self.reestr = os.path.join(tmp, 'sessii.tsv')
        # Z180-n13б: боевой sessii.tsv теперь — живые окна ведущих (сессия:окно); этот тест проверяет подъём менеджеров menedzher-N,
        # поэтому реестр у него СВОЙ (прежние 7 строк), а не копия боевого. Боевой реестр проверяет test_napr_reestr_vedushchih.py
        with open(self.reestr, 'w', encoding='utf-8') as f:
            f.write(''.join(f'{n}\t{m}\tmenedzher-{n}\n' for n, m in ((1, 'common'), (2, 'algor'), (3, 'common'), (4, 'algor'), (5, 'common'), (6, 'algor'), (7, 'common'))))
        self.state_dir = os.path.join(tmp, 'state')
        self.sostoyanie = os.path.join(self.state_dir, 'sostoyanie.tsv')
        self.ssh_log = os.path.join(tmp, 'ssh.log')
        self.tmux_state = os.path.join(tmp, 'tmux.json')
        self.meminfo = os.path.join(tmp, 'meminfo')
        with open(self.meminfo, 'w') as f:
            f.write('MemAvailable:    2048000 kB\n')
        self.srv = http.server.HTTPServer(('127.0.0.1', 0), Api)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.n = 0

    def konets(self):
        self.srv.shutdown()
        self.srv.server_close()

    def ok(self, cond, msg):
        if not cond:
            self.bad.append(msg)
        return cond

    def env(self, **kw):
        e = dict(os.environ)
        e.update({
            'NAPR_SSH': os.path.join(self.polka, 'fake-ssh'), 'FAKE_SSH_LOG': self.ssh_log,
            'NAPR_TMUX': f'{PY} {os.path.join(self.polka, "fake-tmux")}', 'FAKE_TMUX_STATE': self.tmux_state,
            'NAPR_REESTR': self.reestr, 'NAPR_STATE_DIR': self.state_dir, 'NAPR_ZHURNAL': self.zhurnal, 'NAPR_VHOD': self.vhod, 'NAPR_PROMPT_DIR': self.prompty,
            'NAPR_MEMINFO': self.meminfo, 'NAPR_PAUSE': '0', 'NAPR_WAIT_BUSY': '0', 'NAPR_ACK_WAIT': '-1', 'NAPR_PROEKT': self.tmp,
            'NAPR_CLAUDE': 'fake-claude', 'NAPR_KANAL': self.kanal, 'NAPR_API_URL': f'http://127.0.0.1:{self.srv.server_port}',
            'NAPR_PRIJOM_PUT': os.path.join(self.kod, 'napr-prijom'), 'NAPR_BOT_PUT': "'" + os.path.join(self.kod, 'napr-bot-send') + "'",
            'NAPR_SELF': 'router', 'HOME': self.tmp,
        })
        e.pop('FAKE_SSH_FAIL', None)
        e.update(kw)
        return e

    def tmux_zadat(self, okna=None, sessii=True):
        """okna: список словарей-переопределений к окну; None → одно живое «menedzher-2»."""
        ws = []
        for i, ov in enumerate(okna if okna is not None else [{'name': 'menedzher-2'}]):
            w = {'id': f'@{i + 1}', 'name': 'menedzher-2', 'argv': [], 'busy_n': 0, 'sticky': False, 'input': '', 'eat_enter': 0,
                 'dialog': '', 'pane': ['❯ ']}
            w.update(ov)
            ws.append(w)
        with open(self.tmux_state, 'w') as f:
            json.dump({'sessions': {'work': {'windows': ws}} if sessii else {}, 'next': 10, 'log': [], 'buffers': {}}, f)

    def tmux_ostyt(self):
        t = self.tmux()
        for w in t['sessions']['work']['windows']:
            w['busy_n'] = 0
        with open(self.tmux_state, 'w') as f:
            json.dump(t, f)

    def tmux(self):
        return json.load(open(self.tmux_state))

    def zapusk(self, skript, args, vhod='', **kw):
        p = subprocess.run([PY, os.path.join(self.kod, skript), *args], input=vhod.encode(), capture_output=True, env=self.env(**kw), timeout=60)
        out, err = p.stdout.decode(), p.stderr.decode()
        self.vse_vyvody += [out, err]
        return p.returncode, out, err

    def fayl(self, text):
        self.n += 1
        p = os.path.join(self.tmp, f'soobsch-{self.n}.txt')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        return p

    def zhurnal_stroki(self, n):
        p = os.path.join(self.zhurnal, f'{n}-perepiska.jsonl')
        return [json.loads(x) for x in open(p, encoding='utf-8')] if os.path.exists(p) else []

    def ssh_stroki(self):
        return [json.loads(x) for x in open(self.ssh_log, encoding='utf-8')] if os.path.exists(self.ssh_log) else []


def state_stroka(s, n):
    try:
        for ln in open(s.sostoyanie, encoding='utf-8'):
            p = ln.rstrip('\n').split('\t')
            if p[0] == str(n):
                return p
    except OSError:
        pass
    return None


def proverki(kod, tmp, token='tok-7f3a91c2-SEKRET-xyz'):
    s = Suite(kod, tmp, token)
    ok = s.ok
    Api.schetchik[0] = 100
    Api.rezhim = 'normal'
    Api.zaprosy.clear()
    sha0, sha_repo0 = sha_fajla(s.reestr), sha_fajla(os.path.join(kod, 'sessii.tsv'))
    try:
        # ── A. доставка менеджеру: окно живое и свободное
        s.tmux_zadat()
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('Покажи вчерашнюю пятёрку.')])
        ok(rc == 0 and f'{M[2]} №1' in out, f'A1 доставка: rc={rc} out={out!r} err={err!r}')
        t = s.tmux()
        cmds = [x[0] for x in t['log']]
        ok(len(t.get('pasted', [])) == 1 and f'[директор → {M[2]} · №1]' in t['pasted'][0]['tekst'] and 'Покажи вчерашнюю пятёрку.' in t['pasted'][0]['tekst'],
           'A2 в окно вставлен текст с заголовком направления и №')
        ok(len(t.get('otpravleno', [])) == 1 and 'napr-otvet' in t['otpravleno'][0]['tekst'], 'A3 Enter отправил вставку; в тексте — как ответить')
        iu = next((i for i, x in enumerate(t['log']) if x[0] == 'send-keys' and 'C-u' in x), 999)
        ip = cmds.index('paste-buffer') if 'paste-buffer' in cmds else -1
        ie = next((i for i, x in enumerate(t['log']) if x[0] == 'send-keys' and 'Enter' in x), -1)
        ok(0 <= iu < ip < ie, f'A4 порядок: C-u → вставка → Enter ({iu},{ip},{ie})')
        ok(sum(1 for x in t['log'] if x[0] == 'send-keys' and 'Enter' in x) == 1, 'A5 Enter ровно один')
        hs = [h['host'] for h in s.ssh_stroki()]
        ok(hs[:1] == ['pakar@192.168.0.44'] and 'algor@192.168.0.33' in ' '.join(h['cmd'] for h in s.ssh_stroki()[:1]), f'A6 путь router→pakardev→algor: {hs}')
        z = s.zhurnal_stroki(2)
        ok(len(z) == 1 and z[0]['kto'] == 'direktor' and z[0]['k'] == 1 and z[0]['itog'] == 'dostavleno', f'A7 журнал: {z}')
        ok(all('Покажи' not in json.dumps(x, ensure_ascii=False) for x in z) and z and len(z[0].get('sha1', '')) == 40, 'A8 в журнале нет текста, есть sha1')
        ok(state_stroka(s, 2) == ['2', 'zhivoj', '0'], f'A9 состояние (вне репозитория): живой, поколение прежнее ({state_stroka(s, 2)})')
        ok(sha_fajla(s.reestr) == sha0 and sha_fajla(os.path.join(kod, 'sessii.tsv')) == sha_repo0,
           'A10 доставка не меняет sessii.tsv (ни рабочую копию реестра, ни файл в репозитории)')
        ok(f'{M[2]} №1' in out, f'A10б метка в ответе — из napr_kartochka.METKI: {out!r}')
        s.tmux_ostyt()
        s.zapusk('napr-otpravit', ['2', s.fayl('Второе.')])
        ok((s.zhurnal_stroki(2) or [{}])[-1].get('k') == 2, 'A11 №2 у второго сообщения')
        bufs = [p['buffer'] for p in s.tmux().get('pasted', [])]
        ok(len(set(bufs)) == len(bufs) == 2, f'A12 имена буферов уникальны: {bufs}')

        # ── B. занят / диалог / потерянный Enter
        s.tmux_zadat([{'name': 'menedzher-2', 'sticky': True}])
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('Занятому.')])
        ok(rc == 11 and not s.tmux().get('pasted') and 'занят' in err, f'B1 занят: rc={rc}, вставки нет ({err!r})')
        s.tmux_zadat([{'name': 'menedzher-2', 'sticky': True}])
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('Очередь.'), '--queue'])
        ok(rc == 0 and len(s.tmux().get('pasted', [])) == 1, f'B2 --queue ставит занятому: rc={rc}')
        s.tmux_zadat([{'name': 'menedzher-2', 'dialog': 'Teach auto mode about your environment?'}])
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('В диалог.')])
        ok(rc == 13 and not s.tmux().get('pasted') and 'диалог' in err, f'B3 диалог: rc={rc}, вставки нет')
        s.tmux_zadat([{'name': 'menedzher-2', 'eat_enter': 1}])
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('Потерян Enter.')])
        ok(rc == 0 and sum(1 for x in s.tmux()['log'] if x[0] == 'send-keys' and 'Enter' in x) == 2, f'B4 потерянный Enter — второй раз: rc={rc}')
        s.tmux_zadat([{'name': 'menedzher-2', 'eat_enter': 9}])
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('Не уходит.')])
        ok(rc == 12 and 'не отправлена' in err, f'B5 вставка не ушла: rc={rc}')

        # ── C. нет окна → подъём; нет промпта; нет памяти; нет сессии
        s.tmux_zadat([{'name': 'claude'}])
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('Поднимись и займись покраской.')])
        t = s.tmux()
        nw = [x for x in t['log'] if x[0] == 'new-window']
        flat = ' '.join(nw[0]) if nw else ''
        ok(rc == 0 and len(nw) == 1 and 'поднят заново' in out, f'C1 подъём: rc={rc} out={out!r} err={err!r}')
        ok('-n menedzher-2' in flat and 'claude-sonnet-5-5' in flat and '--effort high' in flat, f'C2 запуск: Sonnet 5.5 high, окно menedzher-2 ({flat[:200]})')
        stfiles = [f for f in os.listdir(s.vhod) if f.endswith('-start.txt')] if os.path.isdir(s.vhod) else []
        st = open(os.path.join(s.vhod, stfiles[0]), encoding='utf-8').read() if stfiles else ''
        ok('ПРОМПТ-МЕНЕДЖЕРА-2' in st and 'Поднимись и займись покраской.' in st and 'napr-otvet' in st, 'C3 стартовый файл: промпт + первое сообщение')
        ok(not t.get('pasted'), 'C4 при подъёме вставки нет (сообщение — в стартовом промпте)')
        ok(state_stroka(s, 2) == ['2', 'zhivoj', '1'], f'C5 состояние: поколение +1 ({state_stroka(s, 2)})')
        ok(sha_fajla(s.reestr) == sha0, 'C5б подъём не меняет sessii.tsv')
        s.tmux_zadat([{'name': 'claude'}])
        rc, out, err = s.zapusk('napr-otpravit', ['3', s.fayl('Нет промпта.')])
        ok(rc == 10 and not [x for x in s.tmux()['log'] if x[0] == 'new-window'], f'C6 нет промпта menedzher-3.txt: rc={rc}, окно не создано')
        s.tmux_zadat([{'name': 'claude'}])
        with open(s.meminfo, 'w') as f:
            f.write('MemAvailable:    100000 kB\n')
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('Мало памяти.')])
        ok(rc == 14 and not [x for x in s.tmux()['log'] if x[0] == 'new-window'] and 'памят' in err, f'C7 мало памяти: rc={rc}, окно не создано')
        with open(s.meminfo, 'w') as f:
            f.write('MemAvailable:    2048000 kB\n')
        s.tmux_zadat(sessii=False)
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('Сессии нет.')])
        ok(rc == 0 and [x for x in s.tmux()['log'] if x[0] == 'new-session'], f'C8 нет сессии work → new-session: rc={rc}')

        # ── D. вызов: нет связи, нет направления, пустой файл
        s.tmux_zadat()
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('Связи нет.')], FAKE_SSH_FAIL='all')
        ok(rc == 20 and 'нет связи' in err and s.zhurnal_stroki(2)[-1]['itog'] == 'oshibka-20', f'D1 нет связи: rc={rc} {err!r}')
        rc, out, err = s.zapusk('napr-otpravit', ['9', s.fayl('x')])
        ok(rc == 2 and 'нет направления' in err, f'D2 нет направления 9: rc={rc}')
        rc, out, err = s.zapusk('napr-otpravit', ['2', s.fayl('  \n')])
        ok(rc == 2, f'D3 пустой файл: rc={rc}')

        # ── E. ответ владельцу
        Api.zaprosy.clear()
        rc, out, err = s.zapusk('napr-otvet', ['2', s.fayl('Готово: покраска *пятёрки* — `ok`. Дальше - ждём.')], NAPR_SELF='algor')
        z = Api.zaprosy
        ok(rc == 0 and len(z) == 1, f'E1 ответ: rc={rc} err={err!r} запросов={len(z)}')
        b = z[0]['body'] if z else {}
        ok(b.get('chat_id') == '4242' and b.get('parse_mode') == 'MarkdownV2', f'E2 владелец и markdownv2: {b.get("chat_id")} {b.get("parse_mode")}')
        ok(b.get('text', '').split('\n')[0] == '*' + ekr_md(M[2]) + '*', f'E3 метка направления первой строкой: {b.get("text", "")[:40]!r}')
        ok('Готово: покраска *пятёрки* — `ok`\\. Дальше' in b.get('text', '') and '\\-' in b.get('text', ''), f'E4 экранирование: {b.get("text", "")!r}')
        hs = [h['host'] for h in s.ssh_stroki()[-2:]]
        ok(hs[0] == 'pakar@192.168.0.44' and 'common@192.168.0.195' in s.ssh_stroki()[-2]['cmd'], f'E5 путь algor→pakardev→router под common: {hs}')
        zz = s.zhurnal_stroki(2)[-1]
        ok(zz['kto'] == 'menedzher-2' and zz['kuda'] == 'vladelec' and zz['message_ids'] == [101] and zz['format'] == 'markdownv2', f'E6 журнал: {zz}')
        ok('Готово' not in json.dumps(zz, ensure_ascii=False), 'E7 в журнале ответа нет текста')
        ok('101' in out, f'E8 номер сообщения в выводе: {out!r}')
        Api.zaprosy.clear()
        rc, out, err = s.zapusk('napr-otvet', ['3', s.fayl('С BADMD разметкой')], NAPR_SELF='algor')
        z = Api.zaprosy
        ok(rc == 0 and len(z) == 2 and z[0]['body'].get('parse_mode') and 'parse_mode' not in z[1]['body'], f'E9 ошибка разметки → тот же текст без разметки: rc={rc} n={len(z)}')
        ok(len(z) == 2 and z[1]['body']['text'].startswith(f'{M[3]}\n\nС BADMD'), f'E10 запасной текст с меткой: {z[1]["body"]["text"][:30]!r}' if len(z) == 2 else 'E10')
        ok(s.zhurnal_stroki(3)[-1]['format'] == 'text', 'E11 журнал: format text')
        Api.zaprosy.clear()
        dlinno = '\n\n'.join(f'Абзац {i}: ' + 'слово ' * 150 for i in range(12))
        rc, out, err = s.zapusk('napr-otvet', ['2', s.fayl(dlinno)], NAPR_SELF='algor')
        z = Api.zaprosy
        ok(rc == 0 and len(z) >= 3 and all(len(x['body']['text']) <= 4096 for x in z), f'E12 длинный текст режется (<=4096): n={len(z)}')
        ok(all(x['body']['text'].startswith(f'*{ekr_md(M[2])} \\({i}/{len(z)}\\)*') for i, x in enumerate(z, 1)), 'E13 метка и (i/n) в каждой части')
        ok(len(s.zhurnal_stroki(2)[-1]['message_ids']) == len(z), 'E14 в журнале все message_id частей')

        # ── F. токен: не утекает; ошибки Telegram очищаются
        Api.rezhim = 'unauth'
        rc, out, err = s.zapusk('napr-otvet', ['2', s.fayl('Токен не должен выйти.')], NAPR_SELF='algor')
        Api.rezhim = 'normal'
        ok(rc == 3 and 'Unauthorized' in err and token not in err and token not in out, f'F1 401: rc={rc}, токена в ошибке нет ({err!r})')
        with open(os.path.join(s.kanal, '.env'), 'w') as f:
            f.write('\n')
        rc, out, err = s.zapusk('napr-otvet', ['2', s.fayl('Без токена.')], NAPR_SELF='algor')
        ok(rc != 0, f'F2 нет токена — отказ: rc={rc}')
        with open(os.path.join(s.kanal, '.env'), 'w') as f:
            f.write(f'TELEGRAM_BOT_TOKEN={token}\n')
        rest = []
        for cur, _d, names in os.walk(tmp):
            for nm in names:
                p = os.path.join(cur, nm)
                if p.startswith(s.kanal) or p.startswith(s.polka):
                    continue
                try:
                    rest.append((p, open(p, encoding='utf-8', errors='replace').read()))
                except OSError:
                    pass
        utech = [p for p, c in rest if token in c]
        ok(not utech, f'F3 токен не в файлах (журналы, реестр, вход, ssh/tmux-логи): {utech}')
        ok(all(token not in x for x in s.vse_vyvody), 'F4 токен не в stdout/stderr ни одного запуска')
        ok(any(token in z['path'] for z in Api.zaprosy), 'F5 (контроль) запрос к API шёл с токеном в пути — проверка не пустая')
        # ── G. код: статика
        src = open(os.path.join(kod, 'napr.py'), encoding='utf-8').read()
        bot = open(os.path.join(kod, 'napr-bot-send'), encoding='utf-8').read()
        ok('TELEGRAM_BOT_TOKEN' not in src and 'curl' not in bot and 'subprocess' not in bot, 'G1 токен только в napr-bot-send, без curl и подпроцессов')
        ok(all(w not in src + bot for w in ('sudo', 'runuser', 'root@')), 'G2 ни sudo, ни runuser, ни root@ в коде')
        ok("'router': 'common@192.168.0.195'" in src, 'G3 router — только common@192.168.0.195')
        ok("'~/.local/state/remlab/napravleniya'" in src, 'G4 состояние по умолчанию — ~/.local/state/remlab/napravleniya')
        # ── H. разметка (юнит)
        ldr = importlib.machinery.SourceFileLoader('napr_bot_send_t', os.path.join(kod, 'napr-bot-send'))
        sp = importlib.util.spec_from_loader('napr_bot_send_t', ldr)
        m = importlib.util.module_from_spec(sp)
        ldr.exec_module(m)
        ok(m.ekran('a_b*c[d](e)~f`g>h#i+j-k=l|m{n}o.p!q\\r') == 'a\\_b\\*c\\[d\\]\\(e\\)\\~f\\`g\\>h\\#i\\+j\\-k\\=l\\|m\\{n\\}o\\.p\\!q\\\\r', 'H1 все спецсимволы экранируются')
        ok(m.stroka_md('- пункт *жирно* и `a.b` конец.') == '• пункт *жирно* и `a.b` конец\\.', f'H2 «- », *жирный*, `код`: {m.stroka_md("- пункт *жирно* и `a.b` конец.")!r}')
        ok(m.stroka_md('2 * 3') == '2 \\* 3', 'H3 одиночная звёздочка экранируется')
        ok(m.ekran_kod('a`b\\c') == 'a\\`b\\\\c', 'H4 внутри кода экранируются только ` и \\')
        ch = m.chasti('x' * 9000)
        ok(len(ch) == 3 and all(len(c) <= m.PREDEL for c in ch) and ''.join(ch) == 'x' * 9000, 'H5 сверхдлинная строка режется жёстко без потерь')
        # ── I. реестр
        sys.path.insert(0, kod)
        os.environ['NAPR_REESTR'] = s.reestr
        os.environ['NAPR_STATE_DIR'] = s.state_dir
        import napr as nn  # noqa: E402
        st2 = state_stroka(s, 2)
        nn.reestr_obnovit(4, sostoyanie='zhivoj', pokolenie=7)
        r4 = nn.reestr_stroka(4)
        ok(r4 and r4['sostoyanie'] == 'zhivoj' and r4['pokolenie'] == '7' and nn.reestr_stroka(5)['sostoyanie'] == 'net', 'I1 обновление состояния одного направления')
        ok(sha_fajla(s.reestr) == sha0 and state_stroka(s, 4) == ['4', 'zhivoj', '7'] and state_stroka(s, 2) == st2 and st2, 'I1б состояние — в своём файле, чужие строки целы, sessii.tsv не тронут')
        # ── R. реестр в git — только постоянное; метки — один источник
        rep = [ln.split('\t') for ln in open(os.path.join(kod, 'sessii.tsv'), encoding='utf-8') if ln.strip() and not ln.startswith('#')]
        ok(rep and all(len(p) == 3 for p in rep), f'R1 sessii.tsv в git: ровно 3 поля (N, машина, окно): {rep[:1]}')
        ok('zhivoj' not in open(os.path.join(kod, 'sessii.tsv'), encoding='utf-8').read(), 'R2 в sessii.tsv нет состояния')
        ok(all(nn.reestr_stroka(p[0])['metka'] == M[int(p[0])] for p in rep), 'R3 метка каждого направления — napr_kartochka.METKI')
        ok('METKI' not in open(os.path.join(kod, 'napr-bot-send'), encoding='utf-8').read() and "'🎨" not in src + bot, 'R5 своих списков меток в коде нет')
        ok(nn.tsepochka('algor', 'router') == ['pakar@192.168.0.44', 'algor@192.168.0.33'] and nn.tsepochka('algor', 'algor') == [] and nn.tsepochka('router', 'algor') == ['pakar@192.168.0.44', 'common@192.168.0.195'] and nn.tsepochka('pakardev', 'algor') == ['pakar@192.168.0.44'] and nn.tsepochka('algor', 'pakardev') == ['algor@192.168.0.33'],
           'I2 цепочки прыжков')
    finally:
        s.konets()
        sys.modules.pop('napr', None)
        if kod in sys.path:
            sys.path.remove(kod)
    return s.bad


MUTANTY = [
    ('napr-bot-send', "return str(s).replace(token, '***')", "return str(s)", 'токен в тексте ошибки'),
    ('napr-bot-send', "{'chat_id': chat, 'text': md, 'parse_mode': 'MarkdownV2', **dop})\n        if kod == 429", "{'chat_id': chat, 'text': md, **dop})\n        if kod == 429", 'без markdownv2'),
    ('napr-bot-send', "if kod == 400 and 'parse' in", "if kod == 999 and 'parse' in", 'нет запасного text'),
    ('napr-bot-send', "SPEC = r'_*[]()~`>#+-=|{}.!\\\\'", "SPEC = r'_*[]()~`>#+-=|{}!\\\\'", 'точка не экранируется'),
    ('napr-bot-send', 'PREDEL = 3800', 'PREDEL = 90000', 'нет нарезки'),
    ('napr-bot-send', "sufiks = f' ({i}/{n})' if n > 1 else ''", "sufiks = ''", 'нет (i/n)'),
    ('napr-bot-send', "f'*{ekran(metka + sufiks)}*\\n\\n{tekst_md(c)}'", "f'{ekran(metka + sufiks)}\\n\\n{tekst_md(c)}'", 'метка не жирная'),
    ('napr-bot-send', "ids.append((ans.get('result') or {}).get('message_id'))", "ids.append(None)", 'нет message_id'),
    ('napr.py', "'router': 'common@192.168.0.195'", "'router': 'root@192.168.0.195'", 'router под root'),
    ('napr.py', "return [MASHINY['pakardev'], MASHINY[cel]]", "return [MASHINY[cel]]", 'прямой прыжок мимо pakardev'),
    ('napr.py', "tmux('send-keys', '-t', okno, 'C-u')", "pass", 'нет C-u'),
    ('napr.py', "if not zanyato(e) or queue:", "if True:", 'занятому вставляем'),
    ('napr.py', "MARKERY_DIALOGA = ('Teach auto mode',", "MARKERY_DIALOGA = ('Nichego',", 'диалог не виден'),
    ('napr.py', "if svobodno_mb() < nuzhno:", "if False:", 'память не проверяется'),
    ('napr.py', "MODEL = 'claude-sonnet-5-5'", "MODEL = 'claude-opus-5-5'", 'не та модель менеджера'),
    ('napr.py', "'sha1': sha1(t), 'itog': itog,", "'sha1': sha1(t), 'tekst': t, 'itog': itog,", 'текст в журнале'),
    ('napr.py', "reestr_obnovit(n, sostoyanie='zhivoj', pokolenie=gen)", "pass", 'состояние не обновляется'),
    ('napr.py', "    put = sostoyanie_put()\n    os.makedirs", "    put = reestr_put()\n    os.makedirs", 'состояние пишется в sessii.tsv (репозиторий)'),
    ('napr.py', "return nk.METKI.get(int(n))", "return {2: 'СВОЯ', 3: 'СВОЯ'}.get(int(n))", 'своя метка вместо napr_kartochka.METKI'),
    ('napr.py', "'~/.local/state/remlab/napravleniya'", "'~/napravleniya-sostoyanie-v-repo'", 'состояние не там, где велено'),
    ('napr.py', "    k = 0\n    try:", "    k = 1\n    try:", '№ с двойки'),
    ('napr.py', "if popytka == 0:", "if popytka == 99:", 'нет повтора Enter'),
    ('napr.py', "txt.rstrip().splitlines()[-15:]", "txt.splitlines()[-15:]", 'пустые строки панели прячут «esc to interrupt»'),
    ('napr.py', "rc = 20 if p.returncode == 255 else p.returncode", "rc = p.returncode", 'нет связи не узнаётся'),
    ('napr.py', "'-p', '-d', '-b', imya", "'-p', '-d', '-b', 'napr-buf'", 'буфер не уникален'),
    ('napr.py', "if not os.path.isfile(prompt):", "if False:", 'подъём без промпта'),
]


def main():
    ploho = 0
    with tempfile.TemporaryDirectory(prefix='napr-') as tmp:
        os.symlink(os.path.join(os.path.dirname(KOD), 'ad2'), os.path.join(tmp, 'ad2'))   # napr_kartochka ищет ../ad2 — копии мутантов лежат в tmp
        bad =proverki(KOD, os.path.join(tmp, 'osnova'))
        print(f'основа: {"ok" if not bad else "FAIL"}')
        for b in bad:
            print('  FAIL', b)
        ploho += len(bad)
        for i, (fn, staro, novo, opis) in enumerate(MUTANTY):
            kopiya = os.path.join(tmp, f'm{i}-kod')
            shutil.copytree(KOD, kopiya)
            p = os.path.join(kopiya, fn)
            text = open(p, encoding='utf-8').read()
            if text.count(staro) != 1:
                print(f'  FAIL мутант {i} «{opis}» не применился (вхождений: {text.count(staro)})')
                ploho += 1
                continue
            with open(p, 'w', encoding='utf-8') as f:
                f.write(text.replace(staro, novo))
            try:
                kr = proverki(kopiya, os.path.join(tmp, f'm{i}'))
            except Exception as e:  # noqa: BLE001 — мутант, роняющий проверки исключением, тоже «красный»
                kr = [f'исключение {type(e).__name__}']
            ok = bool(kr)
            print(f'  {"ok  " if ok else "FAIL"} мутант {i} «{opis}»: {"красный (" + kr[0][:60] + ")" if ok else "ЗЕЛЁНЫЙ — тест его не ловит"}')
            ploho += 0 if ok else 1
    print('итого провалов:', ploho)
    return ploho


def test_napravleniya():
    assert main() == 0


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
