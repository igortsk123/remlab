#!/usr/bin/env python3
"""Запись шагов /try в базу и фактура задания (план try-skvoznoy-02, С1 «Запись шагов»; разведка try-S1 п.4, п.5).

`collect(wd, job_id)` — шаги ВЫЗОВОВ моделей задания в полях `generation_steps` (по одному на вызов, «шагов = вызовов»):
  • читатель подписей labels5 (снимок `reader_v2`, журнал `etazhi/run/vlm2/<лист>/calls.jsonl`, ответ — `raw-T-labels5.txt`);
  • читатель таблицы `labels6-try` и разбор слов человека (`etazhi/run/vlm6/<лист>/trace-try.jsonl` — уже в полях шага, этап 1а);
  • агент Opus по подписке (`etazhi/run/vetka-a/calls.jsonl`, строки `called: true`; ответ — `opus/answer.txt`).
Отказ без вызова (нет добавки, стоп) — не шаг, а строка в `meta.otkazy`. Правки человека и исход сторожа — в `meta` прогона (не вызовы).
Ключи, заголовки и картинки base64 вырезаются (`scrub`); длинные тексты режутся, всё тело ≤ BODY_MAX (как ручка сервера).

`faktura(wd, job_id, base)` — копия файлов задания за пределы 24 ч уборки воркера: `<base>/<id>/` (`TRIAL_FAKTURA_DIR`, по умолчанию
`~/remlab-logs/try-faktura`): лист, komnaty*.json, trace-try.jsonl (все шаги), result.json, plan-clean.json (план агента), ответы читателей, `faktura.json`
(список с sha256). Ничего не удаляет; сбой — None (запись шагов идёт без пути фактуры).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path

BODY_MAX = 2 * 1024 * 1024                    # = contracts/trial.ts:TRIAL_TRACE_MAX_BYTES
TEXT_MAX = 200_000                            # знаков одного текста шага; больше — обрезка с пометкой
FAKTURA_DEFAULT = '~/remlab-logs/try-faktura'
AGENT_MODEL = 'claude-opus-5-5'
_SECRET = [
    (re.compile(r'data:[\w/+.-]+;base64,[A-Za-z0-9+/=]{40,}'), 'data:…;base64,<вырезано>'),
    (re.compile(r'(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}'), 'Bearer <вырезано>'),
    (re.compile(r'(?i)("?(?:authorization|x-api-key|api[_-]?key|apikey|token|secret|password|cookie)"?\s*[:=]\s*)("[^"]*"|[^\s,}]+)'), r'\1"<вырезано>"'),
    (re.compile(r'\b(?:sk|pk|rk|vck|sk-ant|sk-or)-[A-Za-z0-9_-]{16,}'), '<ключ вырезан>'),
    (re.compile(r'\bAIza[0-9A-Za-z_-]{30,}'), '<ключ вырезан>'),
    (re.compile(r'\bgh[pousr]_[A-Za-z0-9]{30,}'), '<ключ вырезан>'),
]
_BAD_PARAM = re.compile(r'(?i)header|authorization|api[_-]?key|secret|cookie|password|^token|token$')   # max_tokens — число, не ключ


def scrub(t):
    if not isinstance(t, str):
        return t
    for rx, to in _SECRET:
        t = rx.sub(to, t)
    return t if len(t) <= TEXT_MAX else t[:TEXT_MAX] + f'\n…[обрезано: {len(t)} знаков]'


def _params(p):
    if not isinstance(p, dict):
        return None
    return {k: (_params(v) if isinstance(v, dict) else scrub(v) if isinstance(v, str) else v) for k, v in p.items() if not _BAD_PARAM.search(str(k))}


def _iso(t: float) -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(t)) + '.%03dZ' % int((t % 1) * 1000)


def _rows(p: Path) -> list:
    try:
        return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines() if x.strip()]
    except (OSError, ValueError):
        return []


def _read(p: Path):
    try:
        return p.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None


def sid_of(job_id: str) -> str:
    return 'try-' + re.sub(r'[^A-Za-z0-9_-]', '', job_id)[:16]          # = try_etazhi.Ctx.sid


# поля calls.jsonl от `uvelich.for_model` (кандидат v5): размер листа до/после, k и ПОЧЕМУ (правило 800 / проходы / не трогали), p10 зазора между стенами до/после, контраст
LIST_FOR_MODEL = ('razmer_do', 'razmer_posle', 'k', 'k_pochemu', 'p10_do', 'p10_posle', 'prokhody_n', 'shtrikh_sten', 'kontrast', 'kontrast_clip', 'kontrast_myagko')


def _step(name, kind, provider, model, *, pid=None, pver=None, ptext=None, params=None, inp=None, out=None, ok=True, ekind=None, emsg=None,
          ms=None, usd=None, t1=None):
    t1 = t1 or time.time()
    return {'stepName': name, 'kind': kind, 'provider': provider, 'model': model or '-', 'promptId': pid, 'promptVersion': pver, 'promptText': ptext,
            'params': params, 'inputText': inp, 'outputText': out, 'status': 'ok' if ok else 'error', 'errorKind': ekind, 'errorMessage': emsg,
            'latencyMs': int(ms) if ms is not None else None, 'costUsd': float(usd) if usd is not None else None,
            'startedAt': _iso(t1 - (ms or 0) / 1000.0), 'finishedAt': _iso(t1)}


def collect(wd, job_id: str) -> list:
    """Шаги вызовов моделей задания (порядок — по времени начала). Чистая функция чтения диска; ничего не бросает."""
    wd, sid = Path(wd), sid_of(job_id)
    run = wd / 'etazhi' / 'run'
    steps = []
    l5 = run / 'vlm2' / sid
    t5 = (l5 / 'calls.jsonl').stat().st_mtime if (l5 / 'calls.jsonl').exists() else None
    sheet = wd / 'sheet.png'
    sheet_in = json.dumps({'list': sid, 'kartinka': str(sheet), 'sha256': _sha(sheet)}, ensure_ascii=False) if sheet.exists() else None
    for r in _rows(l5 / 'calls.jsonl'):
        steps.append(_step('try_labels5', 'vision', 'vercel-gateway', 'google/gemini-3.8-flash', pid='labels5', pver='reader_v2 снимка', inp=sheet_in,
                           out=_read(l5 / 'raw-T-labels5.txt'), ok=r.get('json_ok', True) is not False, ekind=None if r.get('json_ok', True) is not False else 'json',
                           ms=float(r.get('sec') or 0) * 1000, usd=r.get('usd') or 0.0, t1=t5))
    for r in _rows(run / 'vlm6' / sid / 'trace-try.jsonl'):
        steps.append({**r, 'model': r.get('model') or '-', 'provider': r.get('provider') or '-', 'kind': r.get('kind') if r.get('kind') in ('vision', 'image', 'text') else 'text'})
    opus = run / sid / 'opus'
    ta = (run / 'vetka-a' / 'calls.jsonl').stat().st_mtime if (run / 'vetka-a' / 'calls.jsonl').exists() else None
    for r in _rows(run / 'vetka-a' / 'calls.jsonl'):
        if r.get('called') is False:
            continue
        info = {k: r.get(k) for k in ('text_sha256', 'img_sha256', 'img_bytes', 'version', 'вход') if r.get(k) is not None}
        lm = {k: r.get(k) for k in LIST_FOR_MODEL if k in r}              # лист ДЛЯ МОДЕЛИ (v5): размер до/после, p10 зазора до/после, k и почему (TG 2671)
        steps.append(_step('try_agent', 'vision', 'claude-subscription', r.get('model') or AGENT_MODEL, pid='etazhi-agent', pver=str(r.get('version') or ''),
                           params={'effort': r.get('effort'), 'attempts': r.get('attempts'), 'tokensIn': r.get('tokens_in'), 'tokensOut': r.get('tokens_out'),
                                   'usdList': r.get('usd_list'), **({'listForModel': lm} if lm else {})},
                           inp=json.dumps({**info, 'kartinka': str(opus.parent.parent.parent / 'plans' / sid / 'plan.png')}, ensure_ascii=False),
                           out=_read(opus / 'answer.txt') if r.get('ok') else None, ok=bool(r.get('ok')), ekind=None if r.get('ok') else 'agent',
                           emsg=None if r.get('ok') else str(r.get('error') or '')[:500], ms=float(r.get('sec') or 0) * 1000, usd=0.0, t1=ta))
    steps.sort(key=lambda s: str(s.get('startedAt') or ''))
    return [{**s, 'promptText': scrub(s.get('promptText')), 'inputText': scrub(s.get('inputText')), 'outputText': scrub(s.get('outputText')),
             'errorMessage': scrub(s.get('errorMessage')), 'params': _params(s.get('params'))} for s in steps]


def otkazy(wd, job_id: str) -> list:
    """Отказы агента без вызова (нет добавки, стоп пачки до вызова) — для meta прогона, не шаги."""
    return [{'error': str(r.get('error') or '')[:200], 'at': r.get('at')} for r in _rows(Path(wd) / 'etazhi' / 'run' / 'vetka-a' / 'calls.jsonl')
            if r.get('called') is False]


def fit_body(body: dict, limit: int = BODY_MAX) -> dict:
    """Тело выгрузки ≤ limit байт: режем самые длинные тексты шагов до тех пор, пока не влезет."""
    cut = TEXT_MAX
    while len(json.dumps(body, ensure_ascii=False).encode('utf-8')) > limit and cut > 500:
        cut //= 2
        for s in body.get('steps') or []:
            for k in ('promptText', 'inputText', 'outputText'):
                v = s.get(k)
                if isinstance(v, str) and len(v) > cut:
                    s[k] = v[:cut] + f'\n…[обрезано до {cut}]'
    return body


def _sha(p: Path) -> str | None:
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return None


def faktura(wd, job_id: str, steps: list | None = None, base: str | None = None) -> str | None:
    """Копия фактуры задания в `<base>/<id>/` (перезапись файлов последней попытки; ничего не удаляет). → путь папки или None."""
    try:
        wd, sid = Path(wd), sid_of(job_id)
        dst = Path(os.path.expanduser(base or os.environ.get('TRIAL_FAKTURA_DIR') or FAKTURA_DEFAULT)) / job_id
        dst.mkdir(parents=True, exist_ok=True)
        run = wd / 'etazhi' / 'run'
        files = {'list.png': wd / 'sheet.png', 'result.json': wd / 'result.json', 'error.json': wd / 'error.json',
                 'plan-clean.json': run / sid / 'opus' / 'plan-clean.json', 'guard.json': run / sid / 'opus' / 'guard.json',
                 'labels5.json': run / 'vlm2' / sid / 'labels5.json', 'labels6-try.json': run / 'vlm6' / sid / 'labels6-try.json',
                 # проверяльщик формы плана GPT (T-20261130-proverka-gpt): план Opus до правок, итог проверки, сырой ответ — только если шаг шёл
                 'plan-clean.opus.json': run / sid / 'opus' / 'plan-clean.opus.json', 'proverka-gpt-itog.json': run / sid / 'opus' / 'proverka-gpt' / 'itog.json',
                 'proverka-gpt-otvet.txt': run / sid / 'opus' / 'proverka-gpt' / 'otvet.txt',
                 # уровень размышления агента по качеству листа (T-20261130-effort-po-kachestvu): вердикт OpenCV, уровень, источник
                 'effort.json': wd / 'etazhi' / 'effort.json'}
        for p in sorted(wd.glob('komnaty*.json')):
            files[p.name] = p
        got = {}
        for name, src in files.items():
            if src.is_file():
                shutil.copyfile(src, dst / name)
                got[name] = _sha(dst / name)
        if steps is not None:
            (dst / 'trace-try.jsonl').write_text(''.join(json.dumps(s, ensure_ascii=False) + '\n' for s in steps), encoding='utf-8')
            got['trace-try.jsonl'] = _sha(dst / 'trace-try.jsonl')
        (dst / 'faktura.json').write_text(json.dumps({'zadanie': job_id, 'papka_zadaniya': str(wd), 'vremya': _iso(time.time()), 'fajly': got},
                                                     ensure_ascii=False, indent=1), encoding='utf-8')
        return str(dst)
    except OSError:
        return None
