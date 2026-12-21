#!/usr/bin/env python3
"""Проба СТАРТА контейнера к6 без видеокарты — бесплатно, на сборщике GitHub Actions (`.github/workflows/probe-k6-start.yml`; Z99, ❓8 директора 21.12).

Зачем: на Salad контейнер к6 v2 доходит до «Instance Running» и сразу `Exited:255`, по кругу; логов контейнера Salad не отдаёт.
Здесь — ТА ЖЕ команда и ТО ЖЕ окружение, что драйвер кладёт в группу Salad: ключи драйвера берутся из команды конвейера 6
(`shag_gen.komanda` по `shag_gen_k6.NASTROJKI`), тело группы — из `trellis_trial.build_body` с теми же аргументами, что в `trellis_trial.run`.
Секретов нет: HF_TOKEN пустой, вход в реестр (auth) пустой — образ скачивает `docker pull` шагом раньше.

  python3 probe_k6_start.py gen --out DIR [--image IMG] [--storage-gib N]   # команда и окружение в DIR (env.json, probe.env, komanda.json), размеры переменных
  python3 probe_k6_start.py run --out DIR [--timeout 900] [--kontrol]        # контейнер по файлам gen через API Docker; печать вывода и кода выхода

`run` идёт через API Docker (сокет), а не `docker run --env-file`: строку env-файла длиннее 64 КиБ docker не читает, а части кода воркера (TRIAL_WORKER_Z0…, по 100 000) длиннее.
`--kontrol` — вторая проба «что дальше»: код воркера не переменной, а файлом `/probe/worker_trellis.py`; подготовка (pip) и запуск — те же.

Предел Linux: одна строка окружения «ИМЯ=значение» не длиннее MAX_ARG_STRLEN (128 КиБ) — иначе ни одна программа в контейнере не запускается (execve → E2BIG).
`gen` печатает размер каждой переменной и вывод по пределу.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import socket
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
for _p in (HERE, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import trellis_trial as T  # noqa: E402

PREDEL_STROKI = 131072          # MAX_ARG_STRLEN (32 страницы по 4 КиБ): «ИМЯ=значение\0» длиннее — execve отвечает E2BIG
PREDEL_ENV_FAJLA = 60000        # docker --env-file читает строку не длиннее 64 КиБ (bufio.Scanner); длиннее — только через API
SEKRETY = ('TOKEN', 'KEY', 'SECRET', 'PASSWORD', 'PASS')
SOKET = '/var/run/docker.sock'
KONTROL_KOD = "__file__='/probe/worker_trellis.py';exec(compile(open(__file__).read(),__file__,'exec'))"   # __file__ задан — ребёнок воркера берёт этот же файл (child_script)


def argv_konvejera(image: str | None = None, storage_gib: float | None = None) -> list:
    """Команда драйвера ровно как у конвейера 6: `shag_gen.komanda` по настройкам `shag_gen_k6.NASTROJKI` (+ диск машины, если задан)."""
    from tools.scout.konveyer import shag_gen as G
    from tools.scout.konveyer import shag_gen_k6 as K6
    dop = dict(K6.NASTROJKI)
    if image:
        dop['gen_image'] = image
    if storage_gib:
        dop['gen_storage_gib'] = storage_gib
    start, _stop = G.komanda('odno', dop, '/tmp/probe-vhod', ['probe'], '/tmp/probe-out', 'probe', 1.0, 'fit')
    return start


def klyuchi_drajvera(argv: list) -> argparse.Namespace:
    """Те ключи `trellis_trial.main`, из которых складывается тело группы; имена и умолчания — как там."""
    ap = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    ap.add_argument('--model', default='trellis2')
    ap.add_argument('--image')
    ap.add_argument('--tier', default='low')
    ap.add_argument('--worker-env', action='append', default=[])
    ap.add_argument('--debug-cuda', action='store_true')
    ap.add_argument('--storage-gib', type=float, default=None)
    ap.add_argument('--suffix', default='probe')
    a, _ = ap.parse_known_args(argv)
    return a


def telo(argv: list) -> dict:
    """Тело группы Salad — тем же вызовом, что `trellis_trial.run` (HF_TOKEN и auth пустые)."""
    a = klyuchi_drajvera(argv)
    wenv = T.parse_worker_env(a.worker_env, a.debug_cuda)
    if wenv is None:
        raise SystemExit(f'--worker-env {a.worker_env}: драйвер такие не принимает')
    return T.build_body(f'trial-{a.model}-{a.suffix}', a.image, a.tier, a.model, '', a.image.split('@')[-1][:19], {}, None,
                        extra_env=wenv, storage_gib=a.storage_gib)


def razmery(env: dict) -> list:
    """Размер строки окружения каждой переменной («ИМЯ=значение\\0», байт) — от большей к меньшей."""
    out = [{'imya': k, 'bajt': len(k.encode()) + 1 + len(str(v).encode()) + 1} for k, v in env.items()]
    for r in out:
        r['za_predelom'] = r['bajt'] > PREDEL_STROKI
    return sorted(out, key=lambda r: -r['bajt'])


def sekrety(env: dict) -> list:
    """Непустые переменные с секретным именем: в пробу их класть нельзя."""
    return [k for k, v in env.items() if v and any(s in k.upper() for s in SEKRETY)]


def gen(out: str, image: str | None = None, storage_gib: float | None = None, say=print) -> dict:
    argv = argv_konvejera(image, storage_gib)
    body = telo(argv)
    c = body['container']
    env = {k: str(v) for k, v in c['environment_variables'].items()}
    plohie = sekrety(env)
    if plohie:
        raise SystemExit(f'в окружении секреты {plohie} — проба их не берёт')
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'env.json'), 'w', encoding='utf-8') as f:
        json.dump(env, f, ensure_ascii=False)
    dlinnye = []
    with open(os.path.join(out, 'probe.env'), 'w', encoding='utf-8') as f:      # docker --env-file: всё, что он может прочитать
        for k, v in sorted(env.items()):
            if len(k) + 1 + len(v) > PREDEL_ENV_FAJLA or '\n' in v:
                dlinnye.append(k)
                continue
            f.write(f'{k}={v}\n')
    rz = razmery(env)
    kom = {'image': c['image'], 'command': c.get('command'), 'argv_drajvera': argv, 'resources': c.get('resources'),
           'env_dlinnye': dlinnye, 'razmery': rz}
    with open(os.path.join(out, 'komanda.json'), 'w', encoding='utf-8') as f:
        json.dump(kom, f, ensure_ascii=False, indent=1)
    if T.KD.EP.est(env, T.WORKER_Z):                  # для --kontrol: тот же код воркера файлом (склейка частей — как на машине)
        with open(os.path.join(out, 'worker_trellis.py'), 'wb') as f:
            f.write(T.worker_iz_env(env))
    say('ключи драйвера (как у конвейера 6):', ' '.join(argv[2:]))
    say('образ:', c['image'])
    say('команда группы:', json.dumps([x if len(x) < 300 else x[:120] + f'… ({len(x)} симв.)' for x in (c.get('command') or [])], ensure_ascii=False))
    say('окружение (строка «ИМЯ=значение», байт; предел Linux на одну строку', PREDEL_STROKI, '):')
    for r in rz:
        say(f'  {r["imya"]:<30} {r["bajt"]:>8}' + ('   <-- БОЛЬШЕ ПРЕДЕЛА: execve в контейнере ответит E2BIG, ни одна программа не стартует' if r['za_predelom'] else ''))
    za = [r['imya'] for r in rz if r['za_predelom']]
    say('ВЫВОД ПО ПРЕДЕЛУ:', f'переменные больше {PREDEL_STROKI} байт: {za} — контейнер не может запустить даже bash' if za else 'все переменные в пределе')
    return kom


# ——— API Docker через сокет (только стандартная библиотека) ———
class _Unix(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__('localhost', timeout=timeout)
        self._path = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._path)
        self.sock = s


def docker_api(method: str, path: str, body=None, timeout: float = 120, raw: bool = False, sock: str = SOKET):
    c = _Unix(sock, timeout)
    data = json.dumps(body).encode() if body is not None else None
    c.request(method, path, body=data, headers={'Content-Type': 'application/json'} if data is not None else {})
    r = c.getresponse()
    b = r.read()
    c.close()
    if raw:
        return r.status, b
    try:
        return r.status, (json.loads(b) if b.strip() else {})
    except ValueError:
        return r.status, {'message': b.decode(errors='replace')}


def razobrat_logi(b: bytes) -> str:
    """Поток логов Docker без TTY — кадры по 8 байт заголовка (поток, 0, 0, 0, длина); не кадры — как есть."""
    out, i = [], 0
    while i + 8 <= len(b) and b[i] in (0, 1, 2) and b[i + 1:i + 4] == b'\0\0\0':
        n = int.from_bytes(b[i + 4:i + 8], 'big')
        out.append(b[i + 8:i + 8 + n])
        i += 8 + n
    return (b''.join(out) if i == len(b) else b).decode(errors='replace')


def zayavka(kom: dict, env: dict, out: str, kontrol: bool = False) -> dict:
    """Тело POST /containers/create: entrypoint = command[0], аргументы = command[1:] (команда Salad заменяет ENTRYPOINT и CMD образа), без видеокарты."""
    cmd = list(kom['command'])
    env = dict(env)
    binds = []
    if kontrol:
        cmd[-1] = KONTROL_KOD
        for k in T.KD.EP.klyuchi(env, T.WORKER_Z):
            env.pop(k)
        binds = [os.path.abspath(os.path.join(out, 'worker_trellis.py')) + ':/probe/worker_trellis.py:ro']
    host = {'Binds': binds}
    shm = (kom.get('resources') or {}).get('shm_size')
    if shm:
        host['ShmSize'] = int(shm) * 2 ** 20                    # у Salad shm_size — МиБ
    return {'Image': kom['image'], 'Entrypoint': cmd[:1], 'Cmd': cmd[1:], 'Env': [f'{k}={v}' for k, v in env.items()], 'HostConfig': host,
            'Tty': False, 'AttachStdout': False, 'AttachStderr': False}


def health(ip: str) -> str:
    try:
        with urllib.request.urlopen(f'http://{ip}:{T.PORT}/health', timeout=5) as r:
            return f'{r.status} {r.read()[:300].decode(errors="replace")}'
    except Exception as e:  # noqa: BLE001
        return f'нет ответа ({type(e).__name__}: {str(e)[:120]})'


def run(out: str, timeout_s: float = 900, kontrol: bool = False, say=print, api=docker_api, sleep=time.sleep, clock=time.time) -> int:
    kom = json.load(open(os.path.join(out, 'komanda.json'), encoding='utf-8'))
    env = json.load(open(os.path.join(out, 'env.json'), encoding='utf-8'))
    imya = 'probe-k6-kontrol' if kontrol else 'probe-k6'
    api('DELETE', f'/containers/{imya}?force=1')
    z = zayavka(kom, env, out, kontrol)
    say(f'=== проба {"КОНТРОЛЬ (код воркера файлом)" if kontrol else "ТОЧНО КАК SALAD"}: entrypoint {z["Entrypoint"]}, аргументов {len(z["Cmd"])}, переменных {len(z["Env"])}, без видеокарты, предел {timeout_s:.0f} с')
    code, r = api('POST', f'/containers/create?name={imya}', z)
    if code >= 300:
        say(f'СОЗДАНИЕ КОНТЕЙНЕРА: HTTP {code} — {r.get("message")}')
        return 2
    cid = r['Id']
    t0 = clock()
    code, r = api('POST', f'/containers/{cid}/start')
    if code >= 300:
        say(f'СТАРТ КОНТЕЙНЕРА ОТКАЗАН: HTTP {code} — {r.get("message")}')
    last_h = ''
    while code < 300:
        _, st = api('GET', f'/containers/{cid}/json')
        s = st.get('State') or {}
        if not s.get('Running'):
            break
        if clock() - t0 >= timeout_s:
            say(f'предел {timeout_s:.0f} с — останавливаю (контейнер жив)')
            api('POST', f'/containers/{cid}/kill')
            break
        ip = ((st.get('NetworkSettings') or {}).get('IPAddress')) or ''
        h = health(ip) if ip else 'нет адреса'
        if h != last_h:
            say(f't+{clock() - t0:.0f} с /health: {h}')
            last_h = h
        sleep(15)
    _, st = api('GET', f'/containers/{cid}/json')
    s = st.get('State') or {}
    _, logi = api('GET', f'/containers/{cid}/logs?stdout=1&stderr=1&timestamps=1', raw=True)
    say('--- вывод контейнера ---')
    say(razobrat_logi(logi or b'') or '(пусто)')
    say('--- конец вывода ---')
    say(f'ИТОГ: код выхода {s.get("ExitCode")}, ошибка Docker: {s.get("Error") or "нет"}, OOM: {s.get("OOMKilled")}, '
        f'шёл {clock() - t0:.0f} с, статус {s.get("Status")}')
    api('DELETE', f'/containers/{cid}?force=1')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('rezhim', choices=['gen', 'run'])
    ap.add_argument('--out', required=True)
    ap.add_argument('--image', default=None, help='образ по digest; не задан — образ конвейера 6 (shag_gen.K6_IMAGE)')
    ap.add_argument('--storage-gib', type=float, default=None)
    ap.add_argument('--timeout', type=float, default=900)
    ap.add_argument('--kontrol', action='store_true')
    a = ap.parse_args()
    if a.rezhim == 'gen':
        gen(a.out, a.image, a.storage_gib)
        return 0
    return run(a.out, a.timeout, a.kontrol)


if __name__ == '__main__':
    sys.exit(main())
