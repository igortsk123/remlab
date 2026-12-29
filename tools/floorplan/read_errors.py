#!/usr/bin/env python3
"""Единые коды ошибок чтения (Z195-Э2, Астра § 4 п. 8). Таблица — `rules/read-errors.json`, одна на Python и TS (`lib/trial/read-errors.ts`); общие случаи — `tests/fixtures/read-errors-cases.json`.
Вид ошибки определяют HTTP-код и вид сбоя; слова текста — только у подписки (кода нет). Только стандартная библиотека."""
from __future__ import annotations

import json
from pathlib import Path

_RULES: dict | None = None


def rules() -> dict:
    global _RULES
    if _RULES is None:
        _RULES = json.loads((Path(__file__).resolve().parent / 'rules' / 'read-errors.json').read_text(encoding='utf-8'))
    return _RULES


def _code(e: dict) -> str:
    r = rules()
    kind, status = e.get('kind'), e.get('status')
    if kind and kind in r['by_kind']:
        return r['by_kind'][kind]
    if e.get('via') == 'api' and isinstance(status, int):
        if str(status) in r['by_status']:
            return r['by_status'][str(status)]
        if status >= r['server_from']:
            return 'api_server'
    if e.get('via') == 'subscription':
        t = (e.get('text') or '').lower()
        if any(w in t for w in r['sub_limit_words']):
            return 'sub_limit'
    return r['fallback']


def classify(e: dict) -> dict:
    """{code, action, alarm, sub_limit, request_sent} — те же поля, что у TS `classifyReadError`."""
    code = _code(e)
    row = rules()['codes'][code]
    return {'code': code, 'action': row['action'], 'alarm': row['alarm'], 'sub_limit': bool(row.get('sub_limit')), 'request_sent': row.get('request_sent', True) is not False}
