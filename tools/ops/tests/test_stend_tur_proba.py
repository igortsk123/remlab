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
// каждое действие страницы пишется в журнал по порядку: порядок шагов — предмет теста (проверка → «Всё верно» → canvas → вкладка плана)
const loc = (what) => { const l = {
  first() { return l; },
  async count() { if (what.startsWith('dlg')) return process.env.ZAGLUSHKA_DIALOG ? 1 : 0; return 1; },
  async click() { if (process.env.ZAGLUSHKA_BEZ_KNOPKI && what.startsWith('role')) throw new Error('нет кнопки'); log.push({ click: what }); },
  async waitFor() { if (process.env.ZAGLUSHKA_BEZ_KNOPKI && what.startsWith('role')) throw new Error('нет кнопки'); log.push({ waitfor: what }); },
}; return l; };
const page = (o) => ({
  on() {}, url: () => 'https://x/try/ID/tour',
  async goto(u) { log.push({ goto: u }); return { status: () => 200 }; },
  async waitForSelector(s) { log.push({ wait: s }); }, async waitForTimeout() {},
  async screenshot(a) { log.push({ shot: path.basename(a.path) }); fs.writeFileSync(a.path, 'png'); },
  getByRole(role, op) { return loc('role:' + role + ':' + op.name); },
  getByText(t) { return loc('text:' + t); },
  locator(s) { return loc('dlg:' + s); },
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
    assert len(gotos) == 2 and all('/try/ID123/tour?' in g and f'k={KEY}' in g for g in gotos)   # страницы /check нет (404): и проверка, и тур — /tour
    assert KUKA not in r.stdout + r.stderr and KEY not in r.stdout + r.stderr                # кука и ключ — в браузер, не в вывод
    assert 'кадров 6 из 6' in r.stdout


CONFIRM = 'role:button:/Всё верно/'
PORYADOK = ['goto', 'shot:%s-1-proverka.png', CONFIRM + ' click', 'wait:canvas', 'shot:%s-2-tur-3d.png', 'text:План квартиры click', 'shot:%s-3-tur-plan2d.png']


def _klyuchevye(log):
    """Журнал заглушки → по профилям список ключевых шагов: переход, кадры, нажатие «Всё верно», ожидание canvas, вкладка плана."""
    profili, cur = [], None
    for x in log:
        if 'context' in x:
            cur = []
            profili.append(cur)
        elif cur is None:
            continue
        elif 'goto' in x:
            cur.append('goto')
        elif 'shot' in x:
            cur.append('shot:' + x['shot'])
        elif 'click' in x and x['click'] in (CONFIRM, 'text:План квартиры'):
            cur.append(x['click'] + ' click')
        elif x.get('wait') == 'canvas':
            cur.append('wait:canvas')
    return profili


@nuzhen_node
def test_kadry_poryadok_shagov(tmp_path):
    """25.12: 3D и вкладка «План квартиры» есть только ПОСЛЕ «Всё верно» — порядок: тур до подтверждения (кадр 1) → «Всё верно» → canvas (кадр 2) → вкладка плана (кадр 3)."""
    nm = tmp_path / 'nm'
    (nm / '@playwright' / 'test').mkdir(parents=True)
    (nm / '@playwright' / 'test' / 'index.js').write_text(ZAGLUSHKA, encoding='utf-8')
    r = zapusk(tmp_path, nm, tmp_path / 'kadry', {'ZAGLUSHKA_LOG': str(tmp_path / 'log.json')})
    assert r.returncode == 0, r.stdout + r.stderr
    profili = _klyuchevye(json.loads((tmp_path / 'log.json').read_text()))
    assert profili == [[s % 'pk' if '%s' in s else s for s in PORYADOK], [s % '375' if '%s' in s else s for s in PORYADOK]]
    assert r.stdout.count('нажата «Всё верно»') == 2


@nuzhen_node
def test_kadry_bez_knopki_ne_snimaet_3d_i_plan(tmp_path):
    """Нет кнопки «Всё верно» — кадры 3D и плана не снимаются «как есть», а честно «НЕ вышло» (код 1)."""
    nm = tmp_path / 'nm'
    (nm / '@playwright' / 'test').mkdir(parents=True)
    (nm / '@playwright' / 'test' / 'index.js').write_text(ZAGLUSHKA, encoding='utf-8')
    out = tmp_path / 'kadry'
    r = zapusk(tmp_path, nm, out, {'ZAGLUSHKA_LOG': str(tmp_path / 'log.json'), 'ZAGLUSHKA_BEZ_KNOPKI': '1'})
    assert r.returncode == 1 and r.stdout.count('НЕ вышло') == 6 and 'кадров 0 из 6' in r.stdout
    assert not list(out.glob('*.png')) and '«Всё верно» не нажата' in r.stdout


@nuzhen_node
def test_kadry_dialog_peresborki_ne_nazhimaetsya(tmp_path):
    """Страница просит диалог пересборки (очередь воркера) — скрипт его не нажимает: 3D-кадр «НЕ вышло», в журнале нет клика по диалогу."""
    nm = tmp_path / 'nm'
    (nm / '@playwright' / 'test').mkdir(parents=True)
    (nm / '@playwright' / 'test' / 'index.js').write_text(ZAGLUSHKA, encoding='utf-8')
    r = zapusk(tmp_path, nm, tmp_path / 'kadry', {'ZAGLUSHKA_LOG': str(tmp_path / 'log.json'), 'ZAGLUSHKA_DIALOG': '1'})
    log = json.loads((tmp_path / 'log.json').read_text())
    assert r.returncode == 1 and 'не нажимаю' in r.stdout and 'кадр pk-2-tur-3d.png: НЕ вышло' in r.stdout
    assert not [x for x in log if str(x.get('click', '')).startswith('dlg')]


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
            if '/tour' not in self.path:                                                            # страницы /check нет — 404, как на стенде
                self.send_response(404)
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            # как на стенде: до «Всё верно» — только лист и план с кнопками; canvas (3D) и вкладка «План квартиры» появляются ПОСЛЕ подтверждения
            b = ('<html><body><h1>Ваша планировка</h1><button>✎ Исправить</button>'
                 '<button id=ok>✓ Всё верно<span style="display:none">, подтвердить</span></button><div id=r></div>'
                 '<script>document.getElementById("ok").onclick=function(){document.getElementById("r").innerHTML='
                 '"<canvas width=50 height=50></canvas><button id=pl>План квартиры</button>";'
                 'document.getElementById("pl").onclick=function(){document.body.insertAdjacentHTML("beforeend","<p id=p2>2D</p>")}}</script>'
                 '</body></html>').encode('utf-8')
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
    assert all('/tour' in p for p, c in pages), 'ходит только на /tour (страницы /check нет)'
    assert 'нажата «Всё верно»' in r.stdout
    assert KUKA not in r.stdout + r.stderr and KEY not in r.stdout + r.stderr
