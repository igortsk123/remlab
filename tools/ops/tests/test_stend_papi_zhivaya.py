"""Z120 · живая проверка API партнёра на стенде (`infra/test-env/stend-papi-zhivaya.sh`) — против подставного стенда.

Скрипт запускает директор (`sudo -u remlab-test`), он заводит двух тестовых партнёров, берёт ключ сайта из кабинета, ставит заказ и ждёт ответа воркера.
Здесь стенд подставной (http.server в потоке): проверяем, что вся цепочка проходит, красное видно, а ключ владельца, кука стенда, код входа,
ключ сайта и секрет подписи не попадают ни в вывод, ни в адрес запроса.
"""
import hashlib
import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SKRIPT = ROOT / 'infra' / 'test-env' / 'stend-papi-zhivaya.sh'
KADRY = ROOT / 'infra' / 'test-env' / 'stend-papi-kadry.cjs'
OWN = 'o' * 40
KUKA = 'kukaSTENDA0123456789'
KOD = '481516'
SEKRET = 'whsec_sekretPODPISI'


def stend(lomat=()):
    """Подставной стенд: состояние и класс обработчика. lomat — что сломать: 'izolyaciya', 'povtor'."""
    S = {'n': 0, 'keys': {}, 'plans': {}, 'polls': {}, 'partners': 0, 'puti': [], 'vydano': []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b'', ctype='application/json', headers=()):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get('Content-Length') or 0)
            return self.rfile.read(n) if n else b''

        def _kto(self):
            a = self.headers.get('Authorization') or ''
            return S['keys'].get(a[7:]) if a.startswith('Bearer ') else None

        def do_GET(self):
            p = self.path
            S['puti'].append(p)
            if p.startswith('/admin/enter'):
                ok = p.endswith('o=' + OWN)
                return self._send(303 if ok else 404, headers=[('Set-Cookie', 'lk_admin=ADM123; Path=/; HttpOnly'), ('Location', '/admin/partners')] if ok else [])
            if p == '/api/lk/plans':
                return self._send(200, {'plans': [{'id': i} for i, pl in S['plans'].items()] if 'izolyaciya' in lomat else []})
            if not p.startswith('/api/partner/v1/'):
                return self._send(404, {'error': 'nf'})
            kto = self._kto()
            if not kto:
                return self._send(401, {'error': 'unauthorized'})
            rest = p[len('/api/partner/v1/'):]
            if rest == 'limit':
                return self._send(200, {'mode': 'test', 'remaining': 4, 'total': 5, 'reserved': 1})
            if rest.startswith('proba'):
                b = os.urandom(1 << 20)
                return self._send(200, b, 'application/octet-stream', [('X-Proba-Sha256', hashlib.sha256(b).hexdigest())])
            parts = rest.split('?')[0].split('/')
            pid = parts[1] if len(parts) > 1 else ''
            pl = S['plans'].get(pid)
            if not pl or (pl['who'] != kto and 'izolyaciya' not in lomat):
                return self._send(404, {'error': 'not_found'})
            if len(parts) == 2:
                S['polls'][pid] = S['polls'].get(pid, 0) + 1
            gotov = S['polls'].get(pid, 0) >= 2
            st = ('failed' if pl['ref'] == 'stend-002' else 'ready') if gotov else 'queued'
            if len(parts) == 2:
                d = {'id': pid, 'status': st}
                if st == 'ready':
                    d.update(finishedAt='2026-12-25T10:00:00Z', expiresAt='2027-01-24T10:00:00Z')
                if st == 'failed':
                    d.update(error='not_plan', message='не планировка')
                return self._send(200, d)
            if not gotov:
                return self._send(409, {'error': 'not_ready'})
            if 'format=png' in p:
                return self._send(400, {'error': 'bad_format'})
            if 'format=svg' in p:
                return self._send(200, b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>', 'image/svg+xml')
            return self._send(200, {'units': 'mm', 'floors': [{'walls': [1, 2], 'openings': [1], 'rooms': [{'type': 'kitchen', 'areaM2': 9.1}]}]})

        def do_POST(self):
            p, b = self.path, self._body()
            S['puti'].append(p)
            if p == '/api/admin/partners':
                S['partners'] += 1
                return self._send(201, {'ok': True, 'id': f'proverka-api-{S["partners"]}', 'remaining': json.loads(b)['size']})
            if p.endswith('/access'):
                return self._send(200, {'ok': True, 'code': KOD} if json.loads(b)['action'] == 'code' else {'ok': True})
            if p == '/api/lk/login/verify':
                if json.loads(b).get('code') != KOD:
                    return self._send(401, {'error': 'bad'})
                S['n'] += 1
                return self._send(200, {'ok': True}, headers=[('Set-Cookie', f'lk_partner=LK{S["n"]}; Path=/; HttpOnly')])
            if p == '/api/lk/keys':
                k = 'rl_test_' + os.urandom(12).hex()
                S['vydano'].append(k)
                S['keys'][k] = self.headers.get('Cookie', '').split('lk_partner=')[-1].split(';')[0]
                return self._send(200, {'ok': True, 'key': k})
            if p.startswith('/api/partner/v1/'):
                kto = self._kto()
                if not kto:
                    return self._send(401, {'error': 'unauthorized'})
                if p.endswith('/ping'):
                    return self._send(202, {'eventId': 'msg_1', 'type': 'ping'})
                ref = b.split(b'name="externalRef"\r\n\r\n')[1].split(b'\r\n')[0].decode()
                fsha = hashlib.sha256(b.split(b'name="file"')[1].split(b'\r\n\r\n', 1)[1].rsplit(b'\r\n--', 1)[0]).hexdigest()
                if ref.startswith('+'):
                    return self._send(400, {'error': 'bad_ref'})
                for pid, pl in S['plans'].items():
                    if pl['ref'] == ref and 'povtor' not in lomat:
                        return self._send(200, {'id': pid, 'status': 'queued'}) if pl['f'] == fsha else self._send(422, {'error': 'ref_conflict'})
                pid = f'job{len(S["plans"]) + 1}'
                S['plans'][pid] = {'ref': ref, 'f': fsha, 'who': kto}
                return self._send(201, {'id': pid, 'externalRef': ref, 'status': 'queued', 'remaining': 4})
            return self._send(404, {'error': 'nf'})

        def do_PUT(self):
            S['puti'].append(self.path)
            u = json.loads(self._body())['url']
            return self._send(400, {'error': 'bad_url'}) if '192.168.' in u else self._send(200, {'ok': True, 'secret': SEKRET})

    return S, H


def progon(tmp_path, lomat=(), own=OWN, neplan=True):
    S, H = stend(lomat)
    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        env_f = tmp_path / 'stend.env'
        env_f.write_text(f'TEST_ACCESS_TOKEN={KUKA}\nTRIAL_OWN_KEY={own}\n', encoding='utf-8')
        zaglushka = tmp_path / 'stend.sh'
        zaglushka.write_text('#!/bin/bash\necho "psql заглушка: $1"\n', encoding='utf-8')
        plan, ne = tmp_path / 'plan.jpg', tmp_path / 'ne-plan.jpg'
        plan.write_bytes(b'\xff\xd8\xff\xe0plan' + bytes(range(256)) * 8)
        ne.write_bytes(b'\xff\xd8\xff\xe0foto' + bytes(range(255, -1, -1)) * 8)
        (tmp_path / 'tmp').mkdir()
        env = {'PATH': os.environ['PATH'], 'HOME': str(tmp_path), 'TMPDIR': str(tmp_path / 'tmp'),
               'STEND_URL': f'http://127.0.0.1:{srv.server_address[1]}', 'STEND_ENV': str(env_f), 'STEND_SH': str(zaglushka),
               'KADRY_DIR': str(tmp_path / 'kadry'), 'KADRY_JS': str(tmp_path / 'net.cjs'), 'ZHDAT_MIN': '1', 'OPROS_S': '0'}
        argv = ['bash', str(SKRIPT), str(plan)] + ([str(ne)] if neplan else [])
        r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=120)
    finally:
        srv.shutdown()
        srv.server_close()
    return r, S


def bez_sekretov(r, S):
    vyvod = r.stdout + r.stderr
    for s in [OWN, KUKA, KOD, SEKRET, *S['vydano']]:
        assert s not in vyvod, f'в выводе секрет {s[:4]}…'


def test_sintaksis():
    assert subprocess.run(['bash', '-n', str(SKRIPT)]).returncode == 0
    assert os.access(SKRIPT, os.X_OK), 'бит исполнения'
    if shutil.which('node'):                                                      # Z447: нет node в образе — проверку .mjs пропускаем, bash -n остаётся
        assert subprocess.run(['node', '--check', str(KADRY)]).returncode == 0


def test_vsya_cepochka_zelenaya_i_bez_sekretov(tmp_path):
    r, S = progon(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'ИТОГ: всё зелёное' in r.stdout and 'ПЛОХО' not in r.stdout
    for stroka in ('вход владельца — 303', 'код из 6 цифр (не печатаю)', 'внутренний адрес — отказ — 400', '2.1 заказ stend-001 принят — 201',
                   '2.2 повтор того же заказа — 200', '2.3 тот же номер, другой файл — 422', '2.4 номер с телефоном — 400', '2.5 без ключа — 401',
                   'Б: GET /plans/<А> — 404', 'в кабинете Б задания А нет', 'stend-001 готово', '3.4 format=png — 400',
                   'stend-002 отказ: error=not_plan', 'sha256 тела = X-Proba-Sha256', 'psql заглушка: psql'):
        assert stroka in r.stdout, stroka
    bez_sekretov(r, S)
    assert len(S['vydano']) == 2 and S['partners'] == 2
    assert (tmp_path / 'kadry' / 'stend-001.svg').read_bytes().startswith(b'<svg')
    assert json.loads((tmp_path / 'kadry' / 'stend-001-vector.json').read_text())['units'] == 'mm'
    ostatki = [p for p in (tmp_path / 'tmp').rglob('*') if p.is_file() and p.stat().st_size]
    assert not ostatki, f'во временной папке остались непустые файлы (куки, ключи): {ostatki}'


@pytest.mark.parametrize('lomat, krasnoe', [
    (('izolyaciya',), 'ПЛОХО: Б: GET /plans/<А> — код 200'),
    (('povtor',), 'ПЛОХО: 2.2 повтор того же заказа — код 201'),
])
def test_krasnoe_vidno(tmp_path, lomat, krasnoe):
    r, S = progon(tmp_path, lomat)
    assert r.returncode == 1 and krasnoe in r.stdout and 'ИТОГ: красных' in r.stdout, r.stdout
    bez_sekretov(r, S)


def test_chuzhoj_klyuch_vladelca_dalshe_ne_idet(tmp_path):
    r, S = progon(tmp_path, own='x' * 40)
    assert r.returncode == 1 and 'вход владельца — код 404' in r.stdout and 'нет куки lk_admin' in r.stdout, r.stdout
    assert S['partners'] == 0, 'без входа владельца партнёров не заводит'


def test_bez_vtorogo_fajla_shagi_otkaza_propushcheny(tmp_path):
    r, S = progon(tmp_path, neplan=False)
    assert r.returncode == 0 and '2.3' not in r.stdout and 'stend-002' not in r.stdout, r.stdout


def test_net_sekretov_v_argv_i_net_rm():
    t = SKRIPT.read_text(encoding='utf-8')
    assert 'Authorization: Bearer' not in t.replace('header = "Authorization: Bearer %s"', ''), 'ключ сайта — только в файле -K'
    assert '?o=$TRIAL_OWN_KEY' not in t and 'url = "%s/admin/enter?o=%s"' in t, 'ключ владельца — только в файле -K'
    for plohoe in ('rm ', 'kill ', '<<'):
        assert plohoe not in t, plohoe
