#!/usr/bin/env python3
"""Клиент общего учёта вызовов чтения (Z195-Э2): ручка сервера `POST /api/trial/worker/call` (open → event → close). Решает сервер (`lib/trial/read-calls.ts`):
можно ли звать API (своя аренда, потолок переходов на задание, один открытый запрос), воркер лишь спрашивает и пишет. Ключей и текста листа в запросах нет.

Адрес и токен — те же, что у воркера (`TRIAL_API_URL`, `TRIAL_WORKER_TOKEN`); номер попытки и токен аренды ставит воркер (`TRIAL_UCHET_ATTEMPT`, `TRIAL_UCHET_LEASE`).
Нет любого из них — учёта нет (`iz_okruzheniya` → None): старый путь, экзамены и мерки идут как до Э2. Настроен, но не отвечает → `UchetNedostupen`, платный вызов не идёт.
Только стандартная библиотека."""
from __future__ import annotations

import json
import urllib.error
import urllib.request


class UchetNedostupen(Exception):
    """Сервер учёта не ответил (сеть, 5xx, не тот ответ): платить вслепую нельзя — потолок не проверить."""


class Uchet:
    def __init__(self, url: str, token: str, opener=urllib.request.urlopen, timeout: float = 15.0):
        self.url = url.rstrip('/') + '/api/trial/worker/call'
        self.token = token
        self.opener = opener
        self.timeout = timeout

    def _post(self, body: dict) -> dict:
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method='POST',
                                     headers={'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'})
        try:
            with self.opener(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            if e.code == 409:                                   # аренда потеряна: не сбой связи, а ответ
                return {'ok': False, 'code': 'lease_lost'}
            raise UchetNedostupen('учёт вызовов: HTTP %d' % e.code) from e
        except (OSError, ValueError) as e:
            raise UchetNedostupen('учёт вызовов: %s' % type(e).__name__) from e

    def open(self, call: dict) -> dict:
        return self._post({'op': 'open', **call})

    def event(self, cid: str, kind: str, detail: dict | None = None) -> dict:
        return self._post({'op': 'event', 'id': cid, 'kind': kind, **({'detail': detail} if detail else {})})

    def close(self, cid: str, **kw) -> dict:
        return self._post({'op': 'close', 'id': cid, **{k: v for k, v in kw.items() if v is not None}})


def iz_okruzheniya(env) -> Uchet | None:
    """Учёт настроен: адрес сервера, токен воркера и токен аренды задания в окружении. Иначе None — как до Э2."""
    url, token, lease = env.get('TRIAL_API_URL'), env.get('TRIAL_WORKER_TOKEN'), env.get('TRIAL_UCHET_LEASE')
    if not (url and token and lease):
        return None
    return Uchet(url, token)
