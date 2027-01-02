#!/usr/bin/env python3
"""Клиент зрячего судьи к Azure OpenAI (Z4408): один chat/completions на развёртывание из rules.json. Ключ и адрес — только через env_keys
(AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY); значения не печатаются, в ошибки не попадают. Развёртывание не создаётся — нет (404) → отказ с понятной строкой.
429/5xx — повтор с растущей паузой (5·2^n, до 60 с). Ответ другой модели (поле model) → отказ."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'scout'))


class KlientFatal(RuntimeError):
    """Канал не настроен/нет доступа/нет развёртывания/другая модель — повторять бесполезно."""


def _env(name: str):
    import env_keys
    return env_keys.get(name)


def url(r: dict, endpoint: str) -> str:
    return f"{endpoint.rstrip('/')}/openai/deployments/{r['deployment']}/chat/completions?api-version={r['api_version']}"


def sdelat_chat(r: dict, timeout: int = 240, tries: int = 5, sleep=None):
    """→ функция chat(messages, response_format) → полный ответ API."""
    sleep = sleep or time.sleep
    endpoint, key = _env('AZURE_OPENAI_ENDPOINT'), _env('AZURE_OPENAI_API_KEY')
    if not endpoint or not key:
        raise KlientFatal('нет AZURE_OPENAI_ENDPOINT или AZURE_OPENAI_API_KEY в env_keys — доступ к luna не выдан')

    def chat(messages, response_format):
        body = json.dumps({'messages': messages, 'response_format': response_format, 'max_completion_tokens': 3000}).encode()
        for n in range(tries):
            req = urllib.request.Request(url(r, endpoint), data=body, headers={'api-key': key, 'Content-Type': 'application/json'})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    out = json.loads(resp.read())
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise KlientFatal(f'развёртывание «{r["deployment"]}» не найдено в {r["account"]} — не создаю, нужна заявка владельцу') from None
                if e.code in (401, 403):
                    raise KlientFatal(f'доступ отклонён (код {e.code})') from None
                if e.code in (429, 500, 502, 503, 504) and n < tries - 1:
                    sleep(min(60, 5 * 2 ** n))
                    continue
                raise KlientFatal(f'код ответа {e.code}') from None
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if n < tries - 1:
                    sleep(min(60, 5 * 2 ** n))
                    continue
                raise KlientFatal(f'сеть: {type(e).__name__}') from None
        m = str(out.get('model') or '')
        if not m.startswith(r['model']):
            raise KlientFatal(f'ответила модель «{m}», ждали «{r["model"]}» — не принимаю')
        return out
    return chat
