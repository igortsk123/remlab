#!/usr/bin/env python3
"""Z195-Э4: рубильник платного чтения планов НА СЕРВЕРЕ — одной командой директору/владельцу.
  chtenie_rubilnik.py status                      — состояние (включено / выключено, кто и почему)
  chtenie_rubilnik.py off "причина" [кто]         — выключить: сервер учёта отвечает `api_off`, воркер дома и запасной cpu1 платный вызов не открывают
  chtenie_rubilnik.py on [кто]                    — включить обратно
Подписка не затрагивается. Адрес сайта — REMLAB_INTERNAL_URL (по умолчанию http://127.0.0.1:3000 — изнутри сервера), токен — из окружения INTERNAL_API_TOKEN; токен не печатается.
Ручка — `/api/internal/read-switch` (снаружи Caddy её не отдаёт). Только стандартная библиотека."""
from __future__ import annotations

import json
import os
import sys
import urllib.request


def vyzvat(base: str, token: str, method: str, body: dict | None = None, opener=urllib.request.urlopen) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    req = urllib.request.Request(base.rstrip('/') + '/api/internal/read-switch', data=data, method=method,
                                 headers={'X-Internal-Token': token, 'Content-Type': 'application/json'})
    with opener(req, timeout=15) as r:
        return json.loads(r.read().decode('utf-8'))


def tekst(d: dict) -> str:
    if d.get('off'):
        return 'ВЫКЛЮЧЕНО: платное чтение стоит' + (f' — {d["reason"]}' if d.get('reason') else '') + (f' (поставил {d["by"]})' if d.get('by') else '')
    return 'включено: платное чтение работает'


def main(argv: list[str], env=os.environ, opener=urllib.request.urlopen, out=sys.stdout) -> int:
    token = env.get('INTERNAL_API_TOKEN', '')
    base = env.get('REMLAB_INTERNAL_URL', 'http://127.0.0.1:3000')
    if not token:
        print('нет INTERNAL_API_TOKEN в окружении', file=sys.stderr)
        return 2
    cmd = argv[0] if argv else 'status'
    try:
        if cmd == 'status':
            d = vyzvat(base, token, 'GET', opener=opener)
        elif cmd == 'off':
            d = vyzvat(base, token, 'POST', {'paidOff': True, 'reason': argv[1] if len(argv) > 1 else '', 'by': argv[2] if len(argv) > 2 else 'директор'}, opener)
        elif cmd == 'on':
            d = vyzvat(base, token, 'POST', {'paidOff': False, 'reason': '', 'by': argv[1] if len(argv) > 1 else 'директор'}, opener)
        else:
            print('команды: status | off "причина" [кто] | on [кто]', file=sys.stderr)
            return 2
    except Exception as e:  # noqa: BLE001  — без текста исключения: в нём может быть адрес
        print('сервер не ответил (%s)' % type(e).__name__, file=sys.stderr)
        return 1
    if d.get('ok') is not True:
        print('сервер отказал', file=sys.stderr)
        return 1
    print(tekst(d), file=out)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
