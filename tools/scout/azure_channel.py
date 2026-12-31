#!/usr/bin/env python3
"""Канал Azure OpenAI для обогащения каталога (Z1646, владелец TG 1290: «через Azure, строго теми же моделями»). КОД ВЫКЛЮЧЕН: рубильник `rules/enrich-azure.json:vklyucheno` = false;
пробу и пакет запускает директор.

ЧТО ДЕЛАЕТ. Один вызов chat/completions в аккаунт Azure OpenAI (`remlab-openai-sc`, Sweden Central) на развёртывание, имя которого ровно `gpt-5.6-luna` (модель `gpt-5.6-luna 2026-07-09` —
та же, что обогатила 24 240 товаров; `gpt-6-luna` НЕ подставляется). Эскалация `gpt-5.6-terra` этим каналом не идёт.

НИЧЕГО МОЛЧА НЕ ПОДМЕНЯЕТСЯ:
  • развёртывания нет (404) → `AzureFatal` с понятной строкой, прогон останавливается; запасной канал (Vercel/OpenAI) НЕ включается;
  • ответ пришёл от другой модели (поле `model` ≠ развёртывание/развёртывание-версия) или поля нет → `AzureFatal` (ответ не принимается);
  • нет ключа/адреса (env_keys: AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY), 401/403 → `AzureFatal`;
  • 429/500/502/503/504 → повтор с растущей паузой (5·2^n с, до 60 с), как в `llm_gateway`; не вышло за `tries` — `AzureError` (карточка пропускается, прогон идёт).
Значения ключей и адреса не печатаются и в ошибки не попадают.

Учёт — `openai_budget` (канал `azure`: тариф и потолок дня из `rules/enrich-azure.json`, отдельно от $5 OpenAI). Метка в записи товара — `payload.meta` (`payload_meta`).

  from azure_channel import chat, enabled
  out = chat(messages, response_format=…, reasoning_effort='low')    # → полный ответ API, модель проверена
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules', 'enrich-azure.json')
MODEL = 'gpt-5.6-luna'            # единственная модель канала: развёртывание с этим именем и модель этой версии
RETRY_CODES = (429, 500, 502, 503, 504)


class AzureError(RuntimeError):
    """Сбой одного вызова (повторы кончились, плохой ответ): карточку пропускаем, прогон идёт."""


class AzureFatal(AzureError):
    """Сбой канала целиком (нет развёртывания, другая модель, нет ключа/доступа): повторять и менять канал нельзя — прогон останавливается."""


def rules() -> dict:
    try:
        with open(RULES, encoding='utf-8') as f:
            r = json.load(f)
        return r if isinstance(r, dict) else {}
    except (OSError, ValueError):
        return {}


def enabled(model: str = MODEL) -> bool:
    """Рубильник: только явное `true` и только для модели канала (эскалация terra и прочие модели идут прежними путями)."""
    return model == MODEL and rules().get('vklyucheno') is True


def _env(name: str) -> str | None:
    import env_keys
    return env_keys.get(name)


def deployment(r: dict | None = None) -> str:
    return str((r or rules()).get('deployment') or MODEL)


def model_version(r: dict | None = None) -> str:
    return str((r or rules()).get('model_version') or '')


def payload_meta(model: str = MODEL) -> dict | None:
    """Метка канала для `payload.meta` товара: канал, развёртывание, версия модели. Не азурный путь (выключено/другая модель) — None."""
    if not enabled(model):
        return None
    r = rules()
    return {'channel': 'azure', 'deployment': deployment(r), 'model_version': model_version(r), 'account': str(r.get('account') or '')}


def url(r: dict, endpoint: str) -> str:
    return f"{endpoint.rstrip('/')}/openai/deployments/{deployment(r)}/chat/completions?api-version={r.get('api_version') or ''}"


def proverit_model(resp: dict, r: dict) -> None:
    """Ответ — от НАШЕЙ модели: `model` равна развёртыванию или «развёртывание-версия». Иначе (в т.ч. поля нет) — AzureFatal."""
    m = str((resp or {}).get('model') or '').strip()
    dep, ver = deployment(r), model_version(r)
    ok = {dep} | ({f'{dep}-{ver}'} if ver else set())
    if m not in ok:
        raise AzureFatal(f'Azure: ответ от модели «{m or "не указана"}», ожидалась «{dep}»'
                         + (f' (версия {ver})' if ver else '') + ' — ответ не принят, модель не подменяю')


def _err_body(e: urllib.error.HTTPError) -> str:
    try:
        return e.read()[:500].decode(errors='replace')
    except Exception:  # noqa: BLE001 — тело ошибки необязательно
        return ''


def zhurnal_vkl(r: dict | None = None) -> bool:
    """Z2786: журнал КАЖДОЙ отправки (включая повторы) — рубильник `zhurnal_otpravok` в rules/enrich-azure.json, по умолчанию ВЫКЛ (ключа нет = выкл).
    Почему выкл: включённый журнал пишет оценку расхода за запросы, ушедшие и не получившие ответа (таймаут), — счёт дня `spent_today('azure')` растёт, потолок срабатывает раньше,
    а Azure за оборванный клиентом запрос может и не списывать (не измерено). Это меняет учёт, поэтому включает только директор."""
    return (r if r is not None else rules()).get('zhurnal_otpravok') is True


def _ushlo(e: BaseException) -> bool:
    """Запрос мог дойти до Azure, ответа нет (таймаут, обрыв после отправки) — такой расход мы не видим. Отказ до отправки (нет соединения, DNS) — не ушло."""
    pr = getattr(e, 'reason', e)
    return isinstance(pr, (TimeoutError, ConnectionResetError, ConnectionAbortedError, BrokenPipeError)) or type(pr).__name__ == 'RemoteDisconnected'


def chat(messages: list, timeout: int = 240, tries: int = 6, sleep=None, zhurnal=None, **extra) -> dict:
    """Один вызов канала с повтором на 429/5xx. Рубильник здесь НЕ проверяется — его смотрит вызывающий (`enabled()`); проба директора идёт мимо него осознанно.
    sleep — пауза между повторами (None → time.sleep на момент вызова; в тестах подменяется).
    zhurnal (Z2786) — необязательный обратный вызов `zhurnal(povtor=N, ishod='429'|'taimaut'|'set', ushlo=bool)` на КАЖДУЮ неудавшуюся отправку (N — номер попытки с 0; в теле запроса не участвует).
    None (по умолчанию) — поведение прежнее; кто его включает и когда — `zhurnal_vkl()`."""
    sleep = sleep or time.sleep
    r = rules()
    endpoint, key = _env('AZURE_OPENAI_ENDPOINT'), _env('AZURE_OPENAI_API_KEY')
    if not endpoint or not key:
        raise AzureFatal('Azure: нет AZURE_OPENAI_ENDPOINT или AZURE_OPENAI_API_KEY (env_keys) — канал не настроен')
    if not r.get('api_version'):
        raise AzureFatal('Azure: в rules/enrich-azure.json нет api_version — канал не настроен')
    body = {'messages': messages, **extra}
    for attempt in range(tries):
        req = urllib.request.Request(url(r, endpoint), data=json.dumps(body).encode(),
                                     headers={'api-key': key, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                out = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            txt = _err_body(e)
            if e.code == 404:
                raise AzureFatal(f'Azure: развёртывание «{deployment(r)}» не найдено в аккаунте {r.get("account") or "?"} — модель не подменяю, '
                                 f'создать развёртывание с этим именем (код ответа 404)') from None
            if e.code in (401, 403):
                raise AzureFatal(f'Azure: доступ отклонён (код {e.code}) — проверь ключ и права на аккаунт') from None
            if e.code in RETRY_CODES and zhurnal:
                zhurnal(povtor=attempt, ishod=str(e.code), ushlo=False)      # сервер ответил отказом: токены не считал
            if e.code in RETRY_CODES and attempt < tries - 1:
                sleep(min(60, 5 * 2 ** attempt))
                continue
            raise AzureError(f'Azure: код ответа {e.code}' + (f' ({txt[:120]})' if e.code not in RETRY_CODES and txt else '')) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if zhurnal:
                _tm = isinstance(getattr(e, 'reason', e), TimeoutError)
                zhurnal(povtor=attempt, ishod='taimaut' if _tm else ('obryv' if _ushlo(e) else 'set'), ushlo=_ushlo(e))
            if attempt < tries - 1:
                sleep(min(60, 5 * 2 ** attempt))
                continue
            raise AzureError(f'Azure: сеть — {type(e).__name__}') from None
        proverit_model(out, r)
        return out
    raise AzureError('Azure: не ответил')


def cena(usage: dict | None, r: dict | None = None) -> float | None:
    """Стоимость ответа по тарифу Azure из правил (за 1M токенов); тарифа нет (null) — None: цену не выдумываем."""
    r = r or rules()
    p = r.get('prices') or {}
    if p.get('input_per_1m') is None or p.get('output_per_1m') is None:
        return None
    u = usage or {}
    pt = int(u.get('prompt_tokens') or u.get('input_tokens') or 0)
    ct = int(u.get('completion_tokens') or u.get('output_tokens') or 0)
    return round(pt / 1e6 * float(p['input_per_1m']) + ct / 1e6 * float(p['output_per_1m']), 6)
