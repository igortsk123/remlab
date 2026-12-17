#!/usr/bin/env python3
"""Запасной канал подписей листа /try: Claude Sonnet по подписке вместо Gemini через шлюз Vercel (владелец TG 7310/7312, 17.12).

Включается только тогда, когда шлюз ответил «нет денег» (`llm_gateway.chat`: NoCredits на всех каналах) и в окружении задания стоит
`LLM_GATEWAY_PODPISKA=sonnet` (его кладёт `try_etazhi._env`). Вызов — `claude -p --model sonnet --effort medium`, как у Opus-агента: перебор учёток по запасу
(`uchetki_claude.py`), окружение без ключей, пустая папка запуска, платного ключа нет (`apiKeySource` не проверяем отдельно: из окружения убраны все ключи).
Ответ — в виде ответа chat/completions (`choices[0].message.content`, `usage.cost` = 0), чтобы читатели подписей (`reader_v2`, `reader_labels6_try`) не менялись.
Промпт, картинка и разбор ответа — те же, что у Gemini; другая только модель."""
import base64
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.append(HERE)

MODEL = 'sonnet'
EFFORT = 'medium'
TIMEOUT = 600
MAX_OUT = 32000


class PodpiskaFail(RuntimeError):
    """Claude по подписке не ответил (нет учётки/лимит/сбой программы): причина — в тексте."""


def vkl(env=os.environ) -> bool:
    return str(env.get('LLM_GATEWAY_PODPISKA', '')).strip().lower() == MODEL


def est_kartinka(messages: list) -> bool:
    return any(isinstance(m.get('content'), list) and any(p.get('type') == 'image_url' for p in m['content']) for m in messages)


def soobshchenie(messages: list) -> dict:
    """Сообщения chat/completions → одно сообщение потока `claude -p` (текст и картинки в том же порядке)."""
    content = []
    for m in messages:
        c = m.get('content')
        if isinstance(c, str):
            content.append({'type': 'text', 'text': c})
            continue
        for p in c or []:
            if p.get('type') == 'text':
                content.append({'type': 'text', 'text': p['text']})
            elif p.get('type') == 'image_url':
                url = p['image_url']['url']
                head, b64 = url.split(',', 1)
                mt = head[5:].split(';')[0] or 'image/jpeg'
                base64.b64decode(b64[:64] + '=' * (-len(b64[:64]) % 4))           # не data-URI с base64 — сразу ошибка
                content.append({'type': 'image', 'source': {'type': 'base64', 'media_type': mt, 'data': b64}})
    return {'type': 'user', 'message': {'role': 'user', 'content': content}}


def chat(messages: list, max_tokens: int = MAX_OUT, timeout: int = TIMEOUT) -> dict:
    import opus_agent as oa
    env, _ = oa.clean_env()
    env['CLAUDE_CODE_MAX_OUTPUT_TOKENS'] = str(min(int(max_tokens or MAX_OUT), MAX_OUT))
    cwd = oa.CWD
    os.makedirs(cwd, exist_ok=True)
    cmd = [oa.find_claude(), '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose', '--model', MODEL, '--tools', '',
           '--effort', EFFORT, '--setting-sources', '', '--strict-mcp-config', '--no-session-persistence', '--system-prompt', oa.SYSTEM]
    try:
        p = subprocess.run(cmd, input=json.dumps(soobshchenie(messages), ensure_ascii=False) + '\n', capture_output=True, text=True, cwd=cwd, env=env, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise PodpiskaFail('таймаут %d с' % timeout) from e
    parsed = oa.parse_stream(p.stdout)
    hit = oa.limit_hit(parsed)
    if hit:
        raise PodpiskaFail('лимит подписки: ' + str(hit))
    res = parsed['result']
    if p.returncode != 0 or not res or res.get('is_error'):
        raise PodpiskaFail('сбой программы rc=%s: %s' % (p.returncode, oa.uchetki.hvost((res or {}).get('result') or p.stderr or 'нет result')))
    raw = res.get('result') or ''
    if not raw.strip():
        raise PodpiskaFail('пустой ответ')
    u = res.get('usage') or {}
    return {'choices': [{'message': {'content': raw}, 'finish_reason': 'length' if res.get('stop_reason') == 'max_tokens' else 'stop'}],
            'usage': {'cost': 0.0, 'prompt_tokens': u.get('input_tokens'), 'completion_tokens': u.get('output_tokens'), 'total_tokens': None},
            'kanal': 'claude-podpiska-sonnet', 'usd_list': round(res.get('total_cost_usd') or 0.0, 5)}
