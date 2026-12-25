"""Проба тура стенда и снимок кадров (Z101, 25.12): `infra/test-env/stend-tur-proba.sh` + `stend-kadry.cjs`.
Синтаксис · кадры: ПК 1440×900 и телефон 375×667, кука и ключ правки идут в браузер, но НЕ в вывод · настоящий браузер на локальной странице (если он есть).
Деньги и стенд не трогаются: Playwright подменён заглушкой или смотрит на локальный сервер."""
import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SH = ROOT / 'infra' / 'test-env' / 'stend-tur-proba.sh'
JS = ROOT / 'infra' / 'test-env' / 'stend-kadry.cjs'
NODE = shutil.which('node')
KUKA, KEY = 'KUKA-test-abc123', 'KEY-test-xyz789'
nuzhen_node = pytest.mark.skipif(NODE is None, reason='нет node')

ZAGLUSHKA = r"""
const fs = require('node:fs'), path = require('node:path');
const log = [];
const page = (o) => ({
  on() {}, url: () => 'https://x/try/ID/tour',
  async goto(u) { log.push({ goto: u }); return { status: () => 200 }; },
  async waitForSelector() {}, async waitForTimeout() {},
  async screenshot(a) { fs.writeFileSync(a.path, 'png'); },
  getByText() { return { first() { return { async count() { return 1; }, async click() { log.push({ click: true }); } }; } }; },
});
exports.chromium = { async launch() { return {
  async newContext(o) { const c = { o, cookies: [] }; log.push({ context: o });
    return { async addCookies(a) { c.cookies = a; log.push({ cookies: a }); }, async addInitScript() {}, async newPage() { return page(o); }, async close() {} }; },
  async close() { fs.writeFileSync(process.env.ZAGLUSHKA_LOG, JSON.stringify(log)); } }; } };
"""


def zapusk(tmp_path, nm, out, env_extra=None):
    env = {**os.environ, 'STEND_BASE_URL': 'https://192.168.0.44:8443', 'STEND_KUKA': KUKA, 'STEND_K': KEY, 'G1_NODE_MODULES': str(nm), **(env_extra or {})}
    return subprocess.run([NODE, str(JS), 'ID123', str(out)], capture_output=True, text=True, env=env, timeout=120)


def test_skripty_proby_sintaksis():
    assert SH.is_file() and JS.is_file()
    assert subprocess.run(['bash', '-n', str(SH)], capture_output=True, text=True).returncode == 0
    t = SH.read_text(encoding='utf-8')
    assert 'stend-kadry.cjs' in t and 'KADRY' in t and 'editKey' in t and 'a+rX' in t       # после done кадры снимаются сами; ключ правки — в логе
    assert '| sed "s#$TEST_ACCESS_TOKEN#***#g"' in t                                         # вывод браузерной части — через фильтр куки


@nuzhen_node
def test_kadry_cjs_sintaksis():
    assert subprocess.run([NODE, '--check', str(JS)], capture_output=True, text=True).returncode == 0
    r = subprocess.run([NODE, str(JS)], capture_output=True, text=True, env={**os.environ, 'STEND_BASE_URL': '', 'STEND_KUKA': '', 'STEND_K': '', 'G1_NODE_MODULES': ''})
    assert r.returncode == 2 and 'нужны' in r.stderr                                          # без окружения — отказ, не снимок


@nuzhen_node
def test_kadry_zaglushka_razmery_kuka_i_vyvod(tmp_path):
    nm = tmp_path / 'nm'
    (nm / '@playwright' / 'test').mkdir(parents=True)
    (nm / '@playwright' / 'test' / 'index.js').write_text(ZAGLUSHKA, encoding='utf-8')
    out = tmp_path / 'kadry'
    r = zapusk(tmp_path, nm, out, {'ZAGLUSHKA_LOG': str(tmp_path / 'log.json')})
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(p.name for p in out.iterdir()) == sorted(f'{p}-{s}.png' for p in ('pk', '375') for s in ('1-proverka', '2-tur-3d', '3-tur-plan2d'))
    log = json.loads((tmp_path / 'log.json').read_text())
    ctxs = [x['context'] for x in log if 'context' in x]
    assert [c['viewport'] for c in ctxs] == [{'width': 1440, 'height': 900}, {'width': 375, 'height': 667}] and ctxs[1].get('isMobile') is True
    assert all(c['ignoreHTTPSErrors'] for c in ctxs)
    ck = [x['cookies'][0] for x in log if 'cookies' in x]
    assert len(ck) == 2 and all(c['name'] == 'rt_k' and c['value'] == KUKA and c['domain'] == '192.168.0.44' and c['secure'] for c in ck)
    gotos = [x['goto'] for x in log if 'goto' in x]
    assert any('/check?' in g for g in gotos) and any('/tour?' in g for g in gotos) and all(f'k={KEY}' in g for g in gotos)
    assert KUKA not in r.stdout + r.stderr and KEY not in r.stdout + r.stderr                # кука и ключ — в браузер, не в вывод
    assert 'кадров 6 из 6' in r.stdout


@nuzhen_node
def test_kadry_oshibka_ne_pechataet_kuku(tmp_path):
    nm = tmp_path / 'nm'
    (nm / '@playwright' / 'test').mkdir(parents=True)
    (nm / '@playwright' / 'test' / 'index.js').write_text(ZAGLUSHKA.replace("async goto(u) {", f"async goto(u) {{ throw new Error('сбой {KUKA} и {KEY}');"), encoding='utf-8')
    r = zapusk(tmp_path, nm, tmp_path / 'kadry', {'ZAGLUSHKA_LOG': str(tmp_path / 'log.json')})
    assert r.returncode == 1 and 'НЕ вышло' in r.stdout and KUKA not in r.stdout + r.stderr and KEY not in r.stdout + r.stderr


def _brauzer_est():
    nm = ROOT / 'node_modules'
    if NODE is None or not (nm / '@playwright' / 'test').is_dir():
        return None
    p = subprocess.run([NODE, '-e', f"const c=require({json.dumps(str(nm / '@playwright' / 'test'))}).chromium;console.log(require('fs').existsSync(c.executablePath())?'да':'нет')"],
                       capture_output=True, text=True)
    return nm if p.stdout.strip() == 'да' else None


def test_kadry_nastoyashchij_brauzer(tmp_path):
    """Тот же скрипт с настоящим Chromium на локальной странице: шесть кадров, кука rt_k и ключ k дошли до сервера, в выводе их нет."""
    nm = _brauzer_est()
    if nm is None:
        pytest.skip('нет Playwright/Chromium в этой среде — заглушка выше проверяет остальное')
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get('Cookie', '')))
            b = '<html><body><h1>stend</h1><canvas width=50 height=50></canvas><button>План квартиры</button></body></html>'.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass

    srv = HTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        out = tmp_path / 'kadry'
        r = zapusk(tmp_path, nm, out, {'STEND_BASE_URL': f'http://127.0.0.1:{srv.server_port}'})
    finally:
        srv.shutdown()
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(list(out.glob('*.png'))) == 6 and all(p.stat().st_size > 500 for p in out.glob('*.png'))
    pages = [(p, c) for p, c in seen if '/try/ID123/' in p]
    assert pages and all(f'k={KEY}' in p and f'rt_k={KUKA}' in c for p, c in pages)
    assert KUKA not in r.stdout + r.stderr and KEY not in r.stdout + r.stderr
