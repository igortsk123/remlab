#!/usr/bin/env python3
"""Z195-Э4 (план vyzyvalshchik-01 п. 9): строка расходов на чтение планов за сутки на экране «📊 Статистика» бота Azure.
Источник — внутренняя ручка сайта `GET /api/internal/read-spend` (общий учёт вызовов `read_calls`: число вызовов, деньги, по источнику «API / подписка», сбои, потери)
и состояние серверного рубильника платного чтения. Бот при нажатии никуда не ходит: `zagruzit`/`dobavit` вызывает писатель файла счётчика (`vnesh`, раз в 10 минут),
экран читает раздел `vnesh['chtenie']`. Токен сервера в файл и в текст не попадает. Только стандартная библиотека."""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timezone

STAROST_S = 40 * 60        # как у Salad/Clore: раздел старше 40 минут (тик раз в 10) — «устарели»


def _chislo(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _istochnik(d) -> dict:
    d = d if isinstance(d, dict) else {}
    return {'calls': int(_chislo(d.get('calls'))), 'usd': _chislo(d.get('usd'))}


def zagruzit(url: str, token: str, opener=urllib.request.urlopen, now: float | None = None) -> dict:
    """Раздел для файла счётчика. Любой сбой — `ok: False` с причиной (без текста исключения: в нём может оказаться адрес или токен)."""
    at = float(now if now is not None else datetime.now(timezone.utc).timestamp())
    req = urllib.request.Request(url.rstrip('/') + '/api/internal/read-spend', headers={'X-Internal-Token': token})
    try:
        with opener(req, timeout=10) as r:
            d = json.loads(r.read().decode('utf-8'))
    except Exception as e:  # noqa: BLE001
        return {'ok': False, 'at': at, 'prichina': 'сайт не ответил (%s)' % type(e).__name__}
    if not isinstance(d, dict) or d.get('ok') is not True:
        return {'ok': False, 'at': at, 'prichina': 'сайт отказал в ответе'}
    src = d.get('bySource') if isinstance(d.get('bySource'), dict) else {}
    return {'ok': True, 'at': at, 'hours': int(_chislo(d.get('hours')) or 24), 'calls': int(_chislo(d.get('calls'))), 'usd': _chislo(d.get('usd')),
            'failed': int(_chislo(d.get('failed'))), 'lost': int(_chislo(d.get('lost'))), 'api': _istochnik(src.get('api')), 'podpiska': _istochnik(src.get('subscription')),
            'vykl': d.get('paidOff') is True, 'prichina_vykl': str(d.get('paidOffReason') or '')[:200]}


def dobavit(vnesh: dict, url: str, token: str, opener=urllib.request.urlopen, now: float | None = None) -> dict:
    """Дописать раздел `chtenie` в словарь файла счётчика (остальные разделы не трогает)."""
    vnesh['chtenie'] = zagruzit(url, token, opener, now)
    return vnesh


def _d2(x) -> str:
    return f'{float(x):.2f}'.replace('.', ',')


def stroka(vnesh: dict | None, sejchas: datetime) -> str:
    """Строка для экрана: честное «нет данных» / «устарели» / «не прочитано», а не ноль."""
    c = vnesh.get('chtenie') if isinstance(vnesh, dict) else None
    if not isinstance(c, dict) or 'at' not in c:
        return 'нет данных (счётчик не записал расход чтения планов)'
    try:
        t = datetime.fromtimestamp(float(c['at']), timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return 'нет данных (время записи не читается)'
    kogda = t.strftime('%d.%m %H:%M')
    if c.get('ok') is not True:
        return f'❗ не прочитано ({c.get("prichina") or "сайт не ответил"}; на {kogda} UTC) — расход неизвестен'
    api, pod = c.get('api') or {}, c.get('podpiska') or {}
    tekst = (f'за {int(c.get("hours") or 24)} ч — {int(c.get("calls") or 0)} вызовов (API {int(api.get("calls") or 0)} · подписка {int(pod.get("calls") or 0)}) · '
             f'≈{_d2(c.get("usd") or 0)} долл. · сбоев {int(c.get("failed") or 0)} · потеряно {int(c.get("lost") or 0)}')
    if c.get('vykl'):
        tekst = '⛔ платное чтение ВЫКЛЮЧЕНО' + (f' ({c["prichina_vykl"]})' if c.get('prichina_vykl') else '') + ' — ' + tekst
    if (sejchas.astimezone(timezone.utc) - t).total_seconds() > STAROST_S:
        tekst = f'данные устарели (на {kogda} UTC): ' + tekst
    return tekst
