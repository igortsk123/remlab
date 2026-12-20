#!/usr/bin/env python3
"""Обрыв сети при выкладке копий на /rt/ — не «не хватает N моделей» (T-20261218-vorota-priced3d).
19.12 в 10:11 сеть оборвалась: rsync «connection unexpectedly closed», не ответили все HEAD, ночь написала «не хватает 114» —
хотя на проде не хватало двух. Правило: `publish_rt.sh` — rsync до 3 попыток с паузой; `rt_na_prode.py` — перед списком и после него
один HEAD на заведомо живой адрес /rt/, не ответил → «нет связи с продом» (код 75); `demo_rt.sh` в этом случае повторяет выкладку и
сверку один раз через RT_NET_PAUSE, и только живая сеть + настоящая нехватка даёт «не хватает N».
Без сети и без ssh: rsync и curl подменены в PATH, /rt/ — локальный HTTP-сервер. Запуск: python tools/assets/tests/test_rt_net_retry.py"""
import http.server
import json
import os
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_rt_net_retry')
import tempfile  # noqa: E402

import rt_na_prode as P  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
PUBLISH = os.path.join(HERE, '..', 'publish_rt.sh')
DEMO_RT = os.path.join(HERE, '..', 'demo_rt.sh')
FAILS = []


def ok(name, cond, extra=''):
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    if not cond:
        FAILS.append(name)


# ── 1. rt_na_prode.proverit: подменённый HEAD ────────────────────────────────────────────────────────────────────────
BASE = 'http://x/rt/'


def fake_head(alive_models, up=lambda n: True, base_code=404):
    """HEAD-заглушка: up(n) — есть ли сеть на n-м вызове; base — отвечает 404 (любой код = связь есть); модели из alive — 200."""
    calls = {'n': 0}

    def head(url, timeout=0):
        calls['n'] += 1
        if not up(calls['n']):
            return None
        if url == BASE:
            return base_code
        return 200 if url[len(BASE):-4] in alive_models else 404
    head.calls = calls
    return head


ids = ['1_1', '2_2', '3_3']
alive = {'1_1', '1_1-lite', '2_2', '2_2-lite'}
r = P.proverit(ids, BASE, fake_head(alive | {'3_3', '3_3-lite'}))
ok('сеть живая, всё на месте — пусто', r == [], r)
r = P.proverit(ids, BASE, fake_head(alive))
ok('сеть живая, нет модели 3_3 — «не хватает» ровно её двух адресов (даже при 404 на самом /rt/)', r == ['3_3', '3_3-lite'], r)
r = P.proverit(ids, BASE, fake_head(set(), up=lambda n: False))
ok('сети нет совсем — None («нет связи»), а не список из 6 адресов', r is None, r)
h = fake_head(set(), up=lambda n: False)
P.proverit(ids * 20, BASE, h)
ok('  и список не гоняется: один HEAD на связь, дальше стоп', h.calls['n'] == 1, h.calls)
r = P.proverit(ids, BASE, fake_head(alive, up=lambda n: n < 4))
ok('сеть оборвалась посреди списка — None, не «не хватает»', r is None, r)
r = P.proverit(ids, BASE, fake_head(alive | {'3_3', '3_3-lite'}, up=lambda n: n < 7))
ok('сеть пропала на последней модели — None', r is None, r)
r = P.proverit(ids, BASE, fake_head(alive, up=lambda n: n < 8))
ok('модели 3_3 нет, а сеть пропала после списка (последний HEAD на /rt/) — None, не «не хватает 2»', r is None, r)
# замечание Codex P1: ОДИН таймаут HEAD на модель при живой сети до и после не должен давать ложное «не хватает»
allm = alive | {'3_3', '3_3-lite'}
r = P.proverit(ids, BASE, fake_head(allm, up=lambda n: n != 3))
ok('один таймаут HEAD на модели (3-й вызов), сеть живая до и после — адрес повторён, «не хватает» пусто', r == [], r)
r = P.proverit(ids, BASE, fake_head(alive, up=lambda n: n != 3))
ok('  то же, но 3_3 правда нет — «не хватает» только её двух адресов', r == ['3_3', '3_3-lite'], r)


def head_dead_model(dead):
    """/rt/ отвечает, а один адрес модели НИКОГДА не отвечает (None) — вердикта о нём нет."""
    calls = []

    def head(url, timeout=0):
        calls.append(url)
        if url == BASE:
            return 404
        return None if url.endswith(dead + '.glb') else 200
    head.calls = calls
    return head


h = head_dead_model('2_2-lite')
r = P.proverit(ids, BASE, h)
ok('адрес модели не отвечает ни с повторами, а /rt/ отвечает — None («нет связи, повторить»), не «не хватает 2_2-lite»', r is None, r)
ok('  адрес повторён RT_HEAD_RETRIES раз (всего 1 + 2 попытки)', h.calls.count(BASE + '2_2-lite.glb') == 1 + P.RETRIES, h.calls)

# ── 2. скрипты целиком: подмена rsync/curl в PATH, /rt/ — локальный сервер ───────────────────────────────────────────────
W = tempfile.mkdtemp(prefix='net-retry-')
FB = os.path.join(W, 'bin')
os.makedirs(FB)


def write_exe(path, text):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    os.chmod(path, 0o755)


# rsync: считает вызовы; первые FAKE_RSYNC_FAIL падают кодом 12 (как оборванный канал); успешный вызов поднимает «сеть» (флаг)
write_exe(os.path.join(FB, 'rsync'),
          '#!/bin/bash\n'
          'n=$(( $(cat "$FAKE_DIR/rsync.n" 2>/dev/null || echo 0) + 1 )); echo $n > "$FAKE_DIR/rsync.n"\n'
          '[ "$n" -le "${FAKE_RSYNC_FAIL:-0}" ] && { echo "rsync: connection unexpectedly closed (0 bytes received so far) [sender]" >&2; exit 12; }\n'
          '[ -n "${FAKE_UP_FLAG:-}" ] && : > "$FAKE_UP_FLAG"\n'
          'exit 0\n')
write_exe(os.path.join(FB, 'curl'), '#!/bin/bash\nprintf 200\n')              # проба publish_rt.sh: «200 на /rt/<модель>»
# python для скриптов: проверку прода (rt_na_prode.py) гоняем настоящим, остальное (runtime_mesh, галерея) — заглушка «всё хорошо»
write_exe(os.path.join(FB, 'py'),
          '#!/bin/bash\ncase "$1" in *rt_na_prode.py) exec "' + sys.executable + '" "$@";; *) exit 0;; esac\n')


class Site(http.server.BaseHTTPRequestHandler):
    models = set()
    up_flag = None                                       # путь: пока файла нет — сервер «оборван» (соединение закрывается молча)
    drop = set()                                         # адреса, на которые сервер молча рвёт соединение (как таймаут одного HEAD)

    def do_HEAD(self):
        if (self.up_flag and not os.path.exists(self.up_flag)) or self.path in self.drop:
            self.close_connection = True
            self.connection.close()
            return
        name = self.path[len('/rt/'):-4] if self.path.endswith('.glb') else None
        self.send_response(200 if name in self.models else 404)
        self.end_headers()

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE_URL = f'http://127.0.0.1:{srv.server_address[1]}/rt/'
DEAD_URL = 'http://127.0.0.1:9/rt/'                      # порт 9 (discard) закрыт — соединение отклонено сразу


def run(script, args, fail=0, flag=None, models=(), base=BASE_URL, extra=None):
    d = tempfile.mkdtemp(prefix='run-', dir=W)
    out = os.path.join(d, 'rt')
    os.makedirs(out)
    open(os.path.join(out, '1_1.glb'), 'wb').write(b'glTF')
    man = os.path.join(d, 'runtime-meshes.json')
    open(man, 'w').write(json.dumps({'meshes': {}}))
    data = os.path.join(d, 'demo-data.json')
    open(data, 'w').write(json.dumps({'variants': [{'id': 'living-a', 'items': [{'role': 'диван', 'sku': {'msid': '1_1'}},
                                                                                {'role': 'комод', 'sku': {'msid': '2_2'}}]}]}))
    Site.models = set(models)
    Site.up_flag = flag
    env = {**os.environ, 'PATH': FB + os.pathsep + os.environ['PATH'], 'PY': os.path.join(FB, 'py'), 'FAKE_DIR': d,
           'FAKE_RSYNC_FAIL': str(fail), 'FAKE_UP_FLAG': flag or '', 'RT_RSYNC_PAUSE': '0', 'RT_NET_PAUSE': '0',
           'RT_BASE': base, 'RT_HEAD_TIMEOUT': '5', 'RT_OUT': out, 'RT_MANIFEST': man, 'RT_TABLE_OUT': os.path.join(d, 'tab.json'),
           'DEMO_DATA': data, 'RT_QUEUE': os.path.join(d, 'no-queue.txt'), 'REMLAB_TMP': d, **(extra or {})}
    p = subprocess.run(['bash', script] + args, env=env, capture_output=True, text=True, timeout=120, cwd=REPO)
    n = int(open(os.path.join(d, 'rsync.n')).read()) if os.path.exists(os.path.join(d, 'rsync.n')) else 0
    return p.returncode, p.stdout + p.stderr, n, out


try:
    # publish_rt.sh
    rc, out, n, _ = run(PUBLISH, [], fail=2)
    ok('publish_rt.sh: два обрыва rsync подряд — третья попытка проходит, код 0', rc == 0 and n == 3 and 'попытка 2 из 3 неудачна' in out, (rc, n, out[-400:]))
    rc, out, n, _ = run(PUBLISH, [], fail=99)
    ok('publish_rt.sh: сеть не вернулась — ровно 3 попытки, код rsync (12), строка «3 из 3»', rc == 12 and n == 3 and '3 из 3 попыток неудачны' in out, (rc, n, out[-400:]))
    ok('  и «готово: …» после неудачи не печатается', 'готово:' not in out, out[-300:])
    rc, out, n, _ = run(PUBLISH, [])
    ok('publish_rt.sh: обычный путь — одна попытка, «готово», код 0', rc == 0 and n == 1 and 'готово: ' in out and 'попытка' not in out, (rc, n, out[-300:]))
    rc, out, n, _ = run(PUBLISH, [], fail=99, extra={'RT_RSYNC_TRIES': '5'})
    ok('  число попыток — из RT_RSYNC_TRIES', rc == 12 and n == 5, (rc, n))
    # замечание Codex P2 (дважды): мусор и огромное число в RT_RSYNC_TRIES раньше давали бесконечный повтор (`[ -ge ]` с числом
    # больше 64 бит — ошибка внутри `if`). Теперь число попыток — только цифры 1–10, иначе 3 (строка в журнал); цикл конечный
    for bad_val in ('abc', '0', '-1', '2x', '03', '11', '100', '9999999999999999999', '99999999999999999999999999', '1 2', '０５'):
        rc, out, n, _ = run(PUBLISH, [], fail=99, extra={'RT_RSYNC_TRIES': bad_val})
        ok(f'publish_rt.sh: RT_RSYNC_TRIES={bad_val} — строка «не годится… беру 3», ровно 3 попытки, код rsync, конец без зависания',
           rc == 12 and n == 3 and 'RT_RSYNC_TRIES=' in out and 'беру 3' in out and '3 из 3 попыток неудачны' in out, (rc, n, out[-300:]))
    for good in ('1', '2', '10'):
        rc, out, n, _ = run(PUBLISH, [], fail=99, extra={'RT_RSYNC_TRIES': good})
        ok(f'  RT_RSYNC_TRIES={good} (в пределах 1–10) — берётся как есть, без предупреждения', rc == 12 and n == int(good) and 'не годится' not in out, (rc, n, out[-200:]))
    rc, out, n, _ = run(PUBLISH, [], fail=99, extra={'RT_RSYNC_TRIES': '1'})
    ok('  RT_RSYNC_TRIES=1 — одна попытка, без повтора и без паузы', rc == 12 and n == 1 and 'повтор через' not in out, (rc, n, out[-200:]))
    rc, out, n, _ = run(PUBLISH, [], fail=1, extra={'RT_RSYNC_TRIES': ''})
    ok('  пустое значение — как не задано (3 попытки), без предупреждения', rc == 0 and n == 2 and 'не годится' not in out, (rc, n, out[-200:]))
    # пауза: только цифры 0–999 с, иначе 20 с (проверяем при одной попытке — паузы не будет, тест не ждёт)
    for bad_val in ('x', '-5', '1.5', '1000', '9999999999999999999'):
        rc, out, n, _ = run(PUBLISH, [], fail=99, extra={'RT_RSYNC_TRIES': '1', 'RT_RSYNC_PAUSE': bad_val})
        ok(f'publish_rt.sh: RT_RSYNC_PAUSE={bad_val} — «не годится… беру 20», выкладка не падает из-за паузы',
           rc == 12 and n == 1 and 'RT_RSYNC_PAUSE=' in out and 'беру 20' in out, (rc, n, out[-300:]))

    # demo_rt.sh
    both = ['1_1', '1_1-lite', '2_2', '2_2-lite']
    rc, out, n, _ = run(DEMO_RT, [], models=both)
    ok('demo_rt.sh: сеть живая, всё на проде — «не хватает 0», код 0', rc == 0 and 'не хватает 0' in out and 'нет связи' not in out, (rc, out[-500:]))
    rc, out, n, _ = run(DEMO_RT, [], models=['1_1', '1_1-lite'])
    ok('demo_rt.sh: сеть живая, модели 2_2 на проде правда нет — «не хватает 2 2_2 2_2-lite», код 1, WARN:demo_rt_missing',
       rc == 1 and 'не хватает 2 2_2 2_2-lite' in out and 'WARN:demo_rt_missing' in out and 'нет связи' not in out and n == 1, (rc, n, out[-500:]))
    rc, out, n, _ = run(DEMO_RT, [], fail=999, base=DEAD_URL)
    ok('demo_rt.sh: сети нет совсем — код 75, «нет связи с продом», WARN:demo_rt_net, слова «не хватает» нет',
       rc == 75 and 'нет связи с продом' in out and 'WARN:demo_rt_net' in out and 'не хватает' not in out, (rc, out[-600:]))
    ok('  выкладка и сверка прошли дважды (повтор через паузу): rsync 2 блока × 3 попытки = 6', n == 6, n)
    flag = os.path.join(W, 'net-up.flag')
    if os.path.exists(flag):
        os.remove(flag)
    rc, out, n, _ = run(DEMO_RT, [], fail=3, flag=flag, models=both)
    ok('demo_rt.sh: обрыв в первом блоке, сеть вернулась к повтору — второй блок проходит: «не хватает 0», код 0, не «114»',
       rc == 0 and 'нет связи с продом — повторю' in out and 'не хватает 0' in out and 'WARN:demo_rt' not in out and n == 4, (rc, n, out[-700:]))
    Site.drop = {'/rt/2_2-lite.glb'}
    rc, out, n, _ = run(DEMO_RT, [], models=both)
    ok('demo_rt.sh: /rt/ отвечает, а один адрес модели не отвечает вовсе — код 75 «нет связи», не «не хватает 1»',
       rc == 75 and 'нет связи с продом' in out and 'не хватает' not in out and 'WARN:demo_rt_net' in out, (rc, out[-500:]))
    Site.drop = set()
finally:
    srv.shutdown()

print('---')
print('провалов:', len(FAILS))
sys.exit(1 if FAILS else 0)
