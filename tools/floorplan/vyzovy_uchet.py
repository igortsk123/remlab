#!/usr/bin/env python3
"""Клиент общего учёта вызовов чтения (Z195-Э2): ручка сервера `POST /api/trial/worker/call` (open → event → close). Решает сервер (`lib/trial/read-calls.ts`):
можно ли звать API (своя аренда, потолок переходов на задание, один открытый запрос), воркер лишь спрашивает и пишет. Ключей и текста листа в запросах нет.

Адрес и токен — те же, что у воркера (`TRIAL_API_URL`, `TRIAL_WORKER_TOKEN`); номер попытки и токен аренды ставит воркер (`TRIAL_UCHET_ATTEMPT`, `TRIAL_UCHET_LEASE`; токен воркера в очищенное окружение агента не попадает — там учёт ходит по токену аренды).
Нет любого из них — учёта нет (`iz_okruzheniya` → None): старый путь, экзамены и мерки идут как до Э2. Настроен, но не отвечает → `UchetNedostupen`, платный вызов не идёт.
Только стандартная библиотека."""
from __future__ import annotations

import json
import urllib.error
import urllib.request


class UchetNedostupen(Exception):
    """Сервер учёта не ответил (сеть, 5xx, не тот ответ): платить вслепую нельзя — потолок не проверить."""


class Uchet:
    def __init__(self, url: str, token: str | None = None, opener=urllib.request.urlopen, timeout: float = 15.0, lease: str | None = None):
        self.url = url.rstrip('/') + '/api/trial/worker/call'
        self.token = token
        self.lease = lease                      # токен аренды задания: им ходит `claude`-обёртка в очищенном окружении агента (токена воркера там нет)
        self.opener = opener
        self.timeout = timeout

    def _post(self, body: dict) -> dict:
        if self.lease and body.get('op') in ('event', 'close'):
            body = {**body, 'leaseToken': self.lease}     # ручка сверяет вызов с арендой, под которой он открыт
        headers = {'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + self.token} if self.token else {})}
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method='POST', headers=headers)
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
    """Учёт настроен: адрес сервера и токен аренды задания. Токен воркера — если есть (у самого воркера); в очищенном окружении агента его нет (`opus_agent.clean_env`),
    там хватает токена аренды. Иначе None — как до Э2."""
    url, lease = env.get('TRIAL_API_URL'), env.get('TRIAL_UCHET_LEASE')
    if not (url and lease):
        return None
    return Uchet(url, env.get('TRIAL_WORKER_TOKEN') or None, lease=lease)


def telo_otkrytiya(env, cid: str, data: str, path: str, transition: bool = False) -> dict:
    """Тело `open` — одно для API и подписки (один источник): кто вызвал, какое задание и попытка, отпечаток запроса (хеш входа), фаза, путь `api`/`subscription`. Текст листа и ключей в нём нет."""
    import hashlib
    return {
        'id': cid, 'jobId': env.get('TRIAL_OPUS_ZADANIE') or '', 'workerId': (env.get('TRIAL_WORKER_ID') or '')[:64], 'attempt': int(env.get('TRIAL_UCHET_ATTEMPT') or 0),
        'leaseToken': env.get('TRIAL_UCHET_LEASE') or '', 'key': hashlib.sha256(data.encode('utf-8')).hexdigest()[:32], 'phase': env.get('TRIAL_OPUS_FAZA') or '',
        'path': path, 'reason': (env.get('TRIAL_OPUS_PRICHINA') or '')[:300], 'transition': bool(transition)}
