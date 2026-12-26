#!/usr/bin/env python3
"""Сводка трат /try для бота @remlabmoney_bot — по кнопке «Сводка» (владелец TG 5881/5886, T-20261216-traty-svodka).

Только чтение файлов воркера, ничего не выдумываем: чего источника нет — строка «нет данных».
  * запросы — `<TRIAL_WORK_DIR>/etazhi-runs.jsonl` (`{t, job}` на каждый запрос; строка с `shag` — старая запись убранного улучшателя, не запрос);
  * токены и учётки — `<job>/*/etazhi/run/vetka-a/calls.jsonl` (`tokens_in` = вход + кэш, `tokens_out`, `учётка`, `usd_list` — цена по прейскуранту;
    у подписки реальных денег нет); время вызова = время запроса (в `calls.jsonl` только ЧЧ:ММ:СС);
  * деньги по API Vercel — `trial-api/traty.jsonl` (`vid=vyzov`): в `calls.jsonl` у API-вызова `usd` = 0, поэтому учётку `api-vercel` считаем по `traty.jsonl`.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import api_opus  # noqa: E402

OKNA = ((900, '15 мин'), (3600, '1 ч'), (86400, '24 ч'))
API = 'api-vercel'
NET = 'нет данных'
DNI = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')


def papka(env=os.environ) -> Path:
    return Path(env.get('TRIAL_WORK_DIR') or os.path.expanduser('~/remlab-logs/trial'))


def _n(x) -> str:
    return '{:,}'.format(int(x)).replace(',', ' ')


def _usd(x: float) -> str:
    return '$%.3f' % x


def _lon(t: float, kak: str = '%H:%M') -> str:
    return datetime.fromtimestamp(t, ZoneInfo('Europe/London')).strftime(kak)


def _stroki(path: Path) -> list | None:
    """Строки jsonl; None — файла нет (это «нет данных», а не «ноль»)."""
    try:
        f = open(path, encoding='utf-8')
    except OSError:
        return None
    out = []
    with f:
        for ln in f:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict):
                out.append(r)
    return out


def zaprosy(env=os.environ) -> list | None:
    """Запросы /try по времени: [{'t', 'job'}]. Строки без номера задания и строки улучшателя (`shag`) — не запросы."""
    rows = _stroki(papka(env) / 'etazhi-runs.jsonl')
    if rows is None:
        return None
    poslednij: dict = {}
    for r in rows:
        if r.get('job') and not r.get('shag') and isinstance(r.get('t'), (int, float)):
            poslednij[r['job']] = max(poslednij.get(r['job'], 0.0), float(r['t']))        # одно задание, записанное дважды (повторный прогон) — один запрос, время последнего прогона
    return sorted(({'t': t, 'job': j} for j, t in poslednij.items()), key=lambda r: r['t'])


def vyzovy(job: str, env=os.environ) -> list:
    """Вызовы Opus задания (с токенами): строки `calls.jsonl`, где токены записаны. Нет папки/файла — пусто."""
    out = []
    for f in sorted((papka(env) / str(job)).glob('*/etazhi/run/vetka-a/calls.jsonl')):
        for r in _stroki(f) or []:
            if 'tokens_in' in r:
                out.append(r)
    return out


def _sum(vs: list) -> dict:
    return {'vyzovov': len(vs), 'vhod': sum(int(v.get('tokens_in') or 0) for v in vs), 'vyhod': sum(int(v.get('tokens_out') or 0) for v in vs),
            'spisok': sum(float(v.get('usd_list') or 0.0) for v in vs)}


def schitat(env=os.environ, now: float | None = None) -> dict:
    """Числа сводки. {'zaprosy': None|[...], 'okna': {секунд: {'zaprosov', 'bez_vyzovov', + _sum}}, 'uchetki': {имя: _sum}, 'api': {...}, 'poslednij': {...}|None}."""
    now = time.time() if now is None else now
    zs = zaprosy(env)
    res: dict = {'zaprosy': zs, 'okna': {}, 'uchetki': {}, 'api': None, 'poslednij': None}
    api = [r for r in api_opus.stroki_trat(env) if r.get('vid') == 'vyzov' and now - float(r.get('t') or 0.0) < 86400]
    res['api'] = {'vyzovov': len(api), 'vhod': sum(int(r.get('input') or 0) + int(r.get('cache_read') or 0) + int(r.get('cache_write') or 0) for r in api),
                  'vyhod': sum(int(r.get('output') or 0) for r in api), 'usd': sum(float(r.get('usd') or 0.0) for r in api)}
    if zs is None:
        return res
    vse = {z['job']: vyzovy(z['job'], env) for z in zs if now - z['t'] < 86400}
    for sek, _ in OKNA:
        v_okne = [z for z in zs if now - z['t'] < sek]
        vs = [x for z in v_okne for x in vse.get(z['job'], [])]
        res['okna'][sek] = dict(_sum(vs), zaprosov=len(v_okne), bez_vyzovov=sum(1 for z in v_okne if not vse.get(z['job'])))
    po_uchetkam: dict = {}
    for vs in vse.values():
        for x in vs:
            u = str(x.get('учётка') or 'без учётки')
            if u != API:                      # API считаем по traty.jsonl (там настоящие деньги), иначе будет дубль
                po_uchetkam.setdefault(u, []).append(x)
    res['uchetki'] = {u: _sum(vs) for u, vs in sorted(po_uchetkam.items())}
    if zs:
        z = zs[-1]
        vs = vse.get(z['job']) or vyzovy(z['job'], env)
        res['poslednij'] = dict(_sum(vs), t=z['t'], job=z['job'], uchetki=sorted({str(x.get('учётка') or 'без учётки') for x in vs}))
    return res


def stroka_direktoru(env=os.environ, now: float | None = None) -> str:
    """Суточная строка директору (Z120, слабое место 6): «за 24 ч: заданий N, вызовов по подписке M, по API K (переходов на API P), долл.». Тот же подсчёт, что у сводки владельцу
    (`schitat`); нет файла запросов — «заданий: нет данных», а не 0. Переходы на API — журнал выбора учёток (`uchetki.perehodov_za_sutki`, сутки UTC)."""
    now = time.time() if now is None else now
    d = schitat(env, now)
    a = d['api']
    if d['zaprosy'] is None:
        zad, podp = 'заданий: %s' % NET, 'по подписке: %s' % NET
    else:
        zad = 'заданий %d' % d['okna'][86400]['zaprosov']
        podp = 'вызовов по подписке %d' % sum(s['vyzovov'] for s in d['uchetki'].values())
    try:
        import uchetki
        per = ', переходов на API %d' % uchetki.perehodov_za_sutki(now)
    except Exception:  # noqa: BLE001 — журнал выбора учёток необязателен для строки
        per = ''
    return '/try за 24 ч (%s по Лондону): %s, %s, по API %d%s, %s' % (_lon(now), zad, podp, a['vyzovov'], per, _usd(a['usd']).replace('$', '') + ' долл.')


def main(argv: list | None = None) -> int:
    """`svodka_try.py --stroka [--direktoru]`: строка в stdout; с `--direktoru` — ещё в окно директора (`tools/direktor/stroka.py`, шапка «[/try за сутки] »).
    По расписанию её запускает тот, кому нужна суточная строка (таймер — не здесь)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if '--stroka' not in argv:
        print(tekst())
        return 0
    line = stroka_direktoru()
    print(line)
    if '--direktoru' in argv:
        import trevoga_okno                                    # не try_etazhi: он тянет конвейер мебели в отпечаток кода разбора листа (test_regress_cache)
        why = trevoga_okno.trevoga_direktoru(line, shapka='[/try за сутки] ')
        if why:
            print('в окно директора не вставлена: %s' % why, file=sys.stderr)
            return 1
    return 0


def tekst(env=os.environ, now: float | None = None, bal: dict | None = None) -> str:
    now = time.time() if now is None else now
    d = schitat(env, now)
    lines = ['Сводка /try, %s (%s по Лондону)' % (_lon(now), DNI[datetime.fromtimestamp(now, ZoneInfo('Europe/London')).weekday()])]
    if d['zaprosy'] is None:
        lines.append('Запросы: %s (нет файла etazhi-runs.jsonl)' % NET)
        lines.append('Токены и учётки: %s' % NET)
    else:
        for sek, nazv in OKNA:
            o = d['okna'][sek]
            s = 'За %s: запросов %d' % (nazv, o['zaprosov'])
            if o['vyzovov']:
                s += ', вызовов Opus %d, вход %s ток., выход %s ток.' % (o['vyzovov'], _n(o['vhod']), _n(o['vyhod']))
            elif o['zaprosov']:
                s += ', токены: %s' % NET
            if o['zaprosov'] and o['bez_vyzovov'] and o['vyzovov']:
                s += ' (у %d запросов вызова Opus нет — идут или без Opus)' % o['bez_vyzovov']
            lines.append(s)
        z1, z24 = d['okna'][3600]['zaprosov'], d['okna'][86400]['zaprosov']
        lines.append('Темп в час: %s (за 1 ч), %s (за 24 ч)' % (('%.1f' % z1).replace('.', ','), ('%.1f' % (z24 / 24)).replace('.', ',')))
        lines.append('По учёткам за 24 ч:')
        for u, s in d['uchetki'].items():
            lines.append('• подписка %s: вызовов %d, вход %s, выход %s; денег нет (по прейскуранту %s)' % (u, s['vyzovov'], _n(s['vhod']), _n(s['vyhod']), _usd(s['spisok'])))
        if not d['uchetki']:
            lines.append('• по подписке вызовов за 24 ч нет')
        a = d['api']
        lines.append('• API Vercel: вызовов %d, вход %s, выход %s — %s' % (a['vyzovov'], _n(a['vhod']), _n(a['vyhod']), _usd(a['usd'])))
        p = d['poslednij']
        if p:
            lines.append('Последний запрос: %s (%s), %s — %s' % (_lon(p['t']), 'сегодня' if now - p['t'] < 86400 else _lon(p['t'], '%d.%m'), p['job'][:8],
                         ('учётка %s, вызовов %d, вход %s, выход %s' % (', '.join(p['uchetki']), p['vyzovov'], _n(p['vhod']), _n(p['vyhod']))) if p['vyzovov']
                         else 'вызовов Opus нет (идёт или без Opus)'))
        else:
            lines.append('Последний запрос: %s (запросов в файле нет)' % NET)
    lines.append(('Vercel: остаток $%.2f, всего потрачено по шлюзу $%.2f' % (bal['balance'], bal['total_used'])) if bal else 'Vercel: баланс — %s' % NET)
    return '\n'.join(lines)


if __name__ == '__main__':
    sys.exit(main())
