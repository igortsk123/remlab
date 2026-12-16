#!/usr/bin/env python3
"""Бот @remlabmoney_bot: после каждого запроса /try через API — всем подписчикам, сколько токенов и денег ушло (владелец TG 3106).

Подписчики — кто нажал /start (`getUpdates`; /stop и блокировка бота — отписка), список в `~/remlab-logs/trial-api/bot.json`, не в коде.
Траты — из журнала `traty.jsonl` (`api_opus.py`); баланс — `GET /v1/credits` шлюза Vercel. Токен бота читается из
`.memory_bank/_secrets/remlabmoney-bot.env` и никуда не печатается. Живёт отдельным фоновым потоком воркера (`start_fon`): чтение /try от бота не зависит.

  python3 tools/floorplan/tg_money.py --podpischiki   # собрать нажавших /start и показать их число
  python3 tools/floorplan/tg_money.py --obhod         # один проход: подписчики и неотправленные отчёты

Telegram хранит нажатия /start для бота 24 часа — воркер собирает их каждые 10 минут; нажавшему раньше первого запуска — нажать ещё раз.
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import api_opus  # noqa: E402

TOKEN_VAR = 'REMLABMONEY_BOT_TOKEN'
CREDITS_URL = 'https://ai-gateway.vercel.sh/v1/credits'
SBOR_S = 600          # как часто собирать /start без поводов
TISHINA_S = 900       # задание без отметки конца (таблица без «Далее», обрыв): отчёт после такой тишины
SHAG_S = 30           # шаг фонового потока
PEREHOD_POVTOR_S = 300    # сообщение о переходе на API не дошло никому — повтор не раньше


class TgOshibka(Exception):
    """Отказ Telegram: только метод и код — в тексте urllib бывает адрес с токеном."""

    def __init__(self, method: str, code):
        super().__init__('telegram %s: %s' % (method, code))
        self.code = code


def token(env=os.environ) -> str | None:
    p = Path(env.get('REMLABMONEY_ENV_FILE') or HERE.parents[1] / '.memory_bank' / '_secrets' / 'remlabmoney-bot.env')
    try:
        for ln in p.read_text(encoding='utf-8').splitlines():
            k, sep, v = ln.strip().removeprefix('export ').partition('=')
            if sep and k.strip() == TOKEN_VAR:
                return v.strip().strip('"\'') or None
    except OSError:
        pass
    return None


def tg(tok: str, method: str, params: dict, opener=urllib.request.urlopen):
    req = urllib.request.Request('https://api.telegram.org/bot%s/%s' % (tok, method), data=json.dumps(params).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        with opener(req, timeout=15) as r:
            d = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise TgOshibka(method, e.code) from None
    except (OSError, ValueError) as e:
        raise TgOshibka(method, type(e).__name__) from None
    if not d.get('ok'):
        raise TgOshibka(method, d.get('error_code'))
    return d.get('result')


def sostoyanie(env=os.environ) -> dict:
    try:
        st = json.loads((api_opus.dir_trat(env) / 'bot.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        st = {}
    for k, v in (('offset', 0), ('chats', []), ('otchitano', {}), ('oshibka_soobshchena', []), ('sobrano', 0), ('povtor_ne_ranshe', 0)):
        st.setdefault(k, v)
    return st


def sohranit(st: dict, env=os.environ) -> None:
    d = api_opus.dir_trat(env)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / 'bot.json.tmp'
    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, d / 'bot.json')


def sobrat_podpischikov(st: dict, tok: str, opener=urllib.request.urlopen) -> None:
    chats = list(st['chats'])
    for u in tg(tok, 'getUpdates', {'offset': st['offset'], 'timeout': 0, 'allowed_updates': ['message', 'my_chat_member']}, opener) or []:
        st['offset'] = max(st['offset'], int(u.get('update_id', 0)) + 1)
        m = u.get('message') or u.get('my_chat_member') or {}
        cid = (m.get('chat') or {}).get('id')
        if cid is None:
            continue
        cmd = str(m.get('text') or '').split(' ')[0].split('@')[0]
        kicked = (m.get('new_chat_member') or {}).get('status') == 'kicked'
        if cmd == '/start' and cid not in chats:
            chats.append(cid)
        elif (cmd == '/stop' or kicked) and cid in chats:
            chats.remove(cid)
    st['chats'] = chats


def po_zadaniyam(rows: list) -> dict:
    """{задание: {'vyzovy': [...], 'konec': последняя отметка конца build/all, 'podpisi': цена подписей}}."""
    out: dict = {}
    for r in rows:
        z = out.setdefault(str(r.get('zadanie') or ''), {'vyzovy': [], 'konec': 0.0, 'podpisi': 0.0, 'podpiska': 0})
        if r.get('vid') == 'vyzov':
            z['vyzovy'].append(r)
        elif r.get('vid') == 'konec':
            z['podpisi'] = max(z['podpisi'], float(r.get('podpisi_usd') or 0.0))
            if r.get('phase') in ('build', 'all'):
                z['konec'] = max(z['konec'], float(r.get('t') or 0.0))
                if r.get('put') == 'podpiska':
                    z['podpiska'] += 1
    return out


def gotovye(zad: dict, st: dict, now: float) -> list:
    """Задания с неотправленными вызовами: фаза кончилась после последнего вызова или тихо TISHINA_S."""
    out = []
    for job, z in zad.items():
        v = z['vyzovy']
        if not v:                                    # по подписке вызовов шлюзу нет: отчёт — по отметке конца запроса
            if z['podpiska'] > st['otchitano'].get(job, 0):
                out.append(job)
            continue
        if len(v) <= st['otchitano'].get(job, 0):
            continue
        last = max(float(x.get('t') or 0.0) for x in v)
        if z['konec'] >= last or now - last >= TISHINA_S:
            out.append(job)
    return out


def balans(opener=urllib.request.urlopen, key_get=api_opus.klyuch) -> dict | None:
    """Остаток и всего потрачено по шлюзу Vercel (бесплатный запрос). Не вышло — None: отчёт уходит без этой строки."""
    try:
        key = key_get()
        if not key:
            return None
        with opener(urllib.request.Request(CREDITS_URL, headers={'Authorization': 'Bearer %s' % key}), timeout=15) as r:
            d = json.loads(r.read())
        return {'balance': float(d['balance']), 'total_used': float(d['total_used'])}
    except Exception:  # noqa: BLE001 — баланс — добавка к отчёту, не условие
        return None


def _n(x: int) -> str:
    return '{:,}'.format(x).replace(',', ' ')


def tekst(job: str, z: dict, s: int, zad: dict, bal: dict | None) -> str:
    """Отчёт по вызовам задания начиная с s-го (прежние уже посчитаны в прошлом сообщении)."""
    if not z['vyzovy']:
        return tekst_podpiski(job, z, bal)
    v = z['vyzovy'][s:]
    opus = sum(float(x.get('usd') or 0.0) for x in v)
    podpisi = z['podpisi'] if s == 0 else 0.0
    vhod = sum(x.get('input', 0) + x.get('cache_read', 0) + x.get('cache_write', 0) for x in v)
    lines = ['/try через API Vercel', 'Запрос %s' % (job[:8] or '—'),
             'Opus 5.5 (%s): вход %s ток., выход %s ток. — $%.3f' % (v[-1].get('effort'), _n(vhod), _n(sum(x.get('output', 0) for x in v)), opus)]
    bad = [x for x in v if not x.get('ok')]
    if bad:
        lines.append('Вызовов %d, с ошибкой %d: %s' % (len(v), len(bad), str(bad[-1].get('oshibka'))[:150]))
    if podpisi:
        lines.append('Подписи листа (Gemini): $%.3f' % podpisi)
    lines.append('Итого за запрос: $%.3f' % (opus + podpisi))
    s_vyzovami = [q for q in zad.values() if q['vyzovy']]
    vsego = sum(float(x.get('usd') or 0.0) for q in s_vyzovami for x in q['vyzovy']) + sum(q['podpisi'] for q in s_vyzovami)
    lines.append('Всего по /try через API: $%.2f (запросов: %d)' % (vsego, len(s_vyzovami)))
    if bal:
        lines.append('Vercel: остаток $%.2f, всего потрачено по шлюзу $%.2f' % (bal['balance'], bal['total_used']))
    return '\n'.join(lines)


def tekst_podpiski(job: str, z: dict, bal: dict | None) -> str:
    """Запрос прошёл по подписке: Opus шлюзу не стоил, из денег — только подписи листа (Gemini)."""
    lines = ['/try по подписке (шлюз Vercel не использовался)', 'Запрос %s' % (job[:8] or '—'), 'Opus 5.5: по подписке — по шлюзу $0.000']
    if z['podpisi']:
        lines.append('Подписи листа (Gemini): $%.3f' % z['podpisi'])
    lines.append('Итого за запрос: $%.3f' % z['podpisi'])
    if bal:
        lines.append('Vercel: остаток $%.2f, всего потрачено по шлюзу $%.2f' % (bal['balance'], bal['total_used']))
    return '\n'.join(lines)


def obhod(env=os.environ, now: float | None = None, opener=urllib.request.urlopen, key_get=api_opus.klyuch) -> dict:
    """Один проход: собрать подписчиков (если пора), разослать отчёты по готовым заданиям. → {'подписчиков', 'отчётов'}."""
    now = time.time() if now is None else now
    tok = token(env)
    if not tok:
        return {'подписчиков': 0, 'отчётов': 0}
    st = sostoyanie(env)
    zad = po_zadaniyam(api_opus.stroki_trat(env))
    jobs = gotovye(zad, st, now) if now >= st['povtor_ne_ranshe'] else []
    sent = 0
    try:
        if jobs or now - st['sobrano'] >= SBOR_S:
            st['sobrano'] = now
            try:
                sobrat_podpischikov(st, tok, opener)
            except TgOshibka as e:
                if not st['chats']:                          # слать некому — отчёт не помечаем отправленным
                    raise
                sys.stderr.write('tg_money: %s\n' % e)          # новых не собрали — шлём уже известным
        for job in jobs:
            z = zad[job]
            s = st['otchitano'].get(job, 0)
            potracheno = any(x.get('usd') for x in z['vyzovy'][s:])
            povtornaya_oshibka = not potracheno and job in st['oshibka_soobshchena']      # «нет денег» каждые 30 минут не повторяем
            if st['chats'] and not povtornaya_oshibka:
                msg = tekst(job, z, s, zad, balans(opener, key_get))
                doshlo = 0
                for cid in list(st['chats']):
                    try:
                        tg(tok, 'sendMessage', {'chat_id': cid, 'text': msg}, opener)
                        doshlo += 1
                    except TgOshibka as e:
                        if e.code == 403:                    # бота заблокировали — отписываем
                            st['chats'].remove(cid)
                        else:
                            sys.stderr.write('tg_money: %s\n' % e)
                if not doshlo and st['chats']:               # не дошло никому — повторим позже, не каждые 30 с
                    st['povtor_ne_ranshe'] = now + SBOR_S
                    break
                sent += 1
                if not potracheno:
                    st['oshibka_soobshchena'] = (st['oshibka_soobshchena'] + [job])[-200:]
            st['otchitano'][job] = len(z['vyzovy']) or z['podpiska']
    finally:
        sohranit(st, env)
    return {'подписчиков': len(st['chats']), 'отчётов': sent}


def tekst_perehoda(why: str, env=os.environ, now: float | None = None, bal: dict | None = None) -> str:
    """Сообщение «учёток нет — включён шлюз Vercel» с расходом по шлюзу до сих пор (за сутки и всего)."""
    now = time.time() if now is None else now
    v = [r for r in api_opus.stroki_trat(env) if r.get('vid') == 'vyzov']
    sutki = [r for r in v if now - float(r.get('t') or 0.0) < 86400]
    lines = ['/try: учёток нет — включён шлюз Vercel (платно)', 'Причина: %s' % str(why)[:300],
             'Расход по шлюзу: за сутки $%.2f (запросов: %d), всего $%.2f' % (sum(float(r.get('usd') or 0.0) for r in sutki), len(sutki),
                                                                         sum(float(r.get('usd') or 0.0) for r in v))]
    if bal:
        lines.append('Vercel: остаток $%.2f' % bal['balance'])
    lines.append('Отчёт по каждому запросу придёт отдельно. На подписку вернусь сам, когда учётка освободится.')
    return '\n'.join(lines)


def perehod(why: str, env=os.environ, now: float | None = None, opener=urllib.request.urlopen, key_get=api_opus.klyuch) -> str:
    """Сообщение подписчикам бота трат, что /try ушёл на шлюз Vercel: не чаще раза в `soobshchenie_raz_v_s` (3600), счёт — по файлу `perehod.json` под замком (задания идут
    параллельно). Не дошло никому — час не считается, повтор не раньше `PEREHOD_POVTOR_S`. → 'otpravleno' | 'rano' | 'net_bota' | 'nikomu' | 'sboj'."""
    tok = token(env)
    if not tok:
        return 'net_bota'
    now = time.time() if now is None else now
    raz = float(api_opus.rules().get('soobshchenie_raz_v_s', 3600))
    d = api_opus.dir_trat(env)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / 'perehod.lock', 'a') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            st = json.loads((d / 'perehod.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            st = {}
        if now - float(st.get('t') or 0.0) < raz or now - float(st.get('popytka') or 0.0) < PEREHOD_POVTOR_S:
            return 'rano'
        chats = list(sostoyanie(env)['chats'])
        if not chats:
            return 'nikomu'
        msg = tekst_perehoda(why, env, now, balans(opener, key_get))
        doshlo = 0
        for cid in chats:
            try:
                tg(tok, 'sendMessage', {'chat_id': cid, 'text': msg}, opener)
                doshlo += 1
            except TgOshibka as e:
                sys.stderr.write('tg_money: %s\n' % e)
        st['popytka' if not doshlo else 't'] = now
        (d / 'perehod.json').write_text(json.dumps(st), encoding='utf-8')
        return 'otpravleno' if doshlo else 'sboj'


_fon: threading.Thread | None = None


def start_fon(log=print, env=os.environ) -> threading.Thread | None:
    """Фоновый поток воркера. Нет токена — не запускаем. Любой сбой остаётся внутри потока."""
    global _fon
    if _fon and _fon.is_alive():
        return _fon
    if not token(env):
        log('бот трат: токена нет — рассылки нет')
        return None

    def loop():
        bylo = None
        while True:
            try:
                obhod(env)
                bylo = None
            except Exception as e:  # noqa: BLE001 — бот не должен мешать воркеру; текст исключения без адресов
                why = str(e) if isinstance(e, TgOshibka) else type(e).__name__
                if why != bylo:                              # одна строка на новую причину, а не каждые 30 с
                    log('бот трат: ' + why)
                    bylo = why
            time.sleep(SHAG_S)

    _fon = threading.Thread(target=loop, name='tg-money', daemon=True)
    _fon.start()
    return _fon


def main(argv: list) -> int:
    tok = token()
    if not tok:
        print('нет токена бота')
        return 2
    try:
        if argv[:1] == ['--podpischiki']:
            st = sostoyanie()
            sobrat_podpischikov(st, tok)
            sohranit(st)
            print('подписчиков: %d' % len(st['chats']))
            return 0
        if argv[:1] == ['--obhod']:
            print(json.dumps(obhod(), ensure_ascii=False))
            return 0
    except TgOshibka as e:
        print(e)
        return 1
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
