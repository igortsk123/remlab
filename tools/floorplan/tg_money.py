#!/usr/bin/env python3
"""Бот @remlabmoney_bot: после каждого запроса /try через API — всем подписчикам, сколько токенов и денег ушло (владелец TG 3106).

Подписчики — кто нажал /start (`getUpdates`; /stop и блокировка бота — отписка), список в `~/remlab-logs/trial-api/bot.json`, не в коде.
Траты — из журнала `traty.jsonl` (`api_opus.py`); баланс — `GET /v1/credits` шлюза Vercel. Токен бота читается из
`.memory_bank/_secrets/remlabmoney-bot.env` и никуда не печатается. Живёт отдельным фоновым потоком воркера (`start_fon`): чтение /try от бота не зависит.

  python3 tools/floorplan/tg_money.py --podpischiki   # собрать нажавших /start и показать их число
  python3 tools/floorplan/tg_money.py --obhod         # один проход: подписчики и неотправленные отчёты

Кнопка «Сводка» (и команда /svodka): подписчику — сводка трат /try (`svodka_try.py`: запросы за 15 мин / 1 ч / 24 ч, токены, учётки, API с долл., последний запрос).
Telegram хранит нажатия /start для бота 24 часа — воркер собирает их каждые 30 секунд; нажавшему раньше первого запуска — нажать ещё раз.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import api_opus  # noqa: E402
import svodka_try  # noqa: E402

TOKEN_VAR = 'REMLABMONEY_BOT_TOKEN'
CREDITS_URL = 'https://ai-gateway.vercel.sh/v1/credits'
SBOR_S = 600          # как часто собирать /start без поводов
TISHINA_S = 900       # задание без отметки конца (таблица без «Далее», обрыв): отчёт после такой тишины
SHAG_S = 30           # пауза потока после сбоя
PAUZA_S = 1           # пауза между проходами, когда всё хорошо (сам проход ждёт сообщений до ZHDAT_S)
ZHDAT_S = 20          # долгий опрос getUpdates: Telegram отвечает сразу, как придёт нажатие, иначе через ZHDAT_S (владелец TG 5956: «долго собиралась»)
PEREHOD_POVTOR_S = 300    # сообщение о переходе на API не дошло никому — повтор не раньше
KNOPKA = 'Сводка'         # кнопка под полем ввода (владелец TG 5881/5886); нажатие приходит обычным сообщением «Сводка», как и команда /svodka
KLAVIATURA = {'keyboard': [[{'text': KNOPKA}]], 'resize_keyboard': True, 'is_persistent': True}


class TgOshibka(Exception):
    """Отказ Telegram: метод и код (HTTP) либо причина сбоя связи — без адреса: в тексте urllib бывает адрес с токеном (см. `prichina`)."""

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


def prichina(e: BaseException, tok: str = '') -> str:
    """Причина сбоя связи для журнала: «ИмяКласса: текст» (например, «URLError: <urlopen error [Errno -3] Temporary failure in name resolution>»),
    а не одно имя класса. Токен и любой `bot<число>:<ключ>` вычёркиваются, длина ≤ 150."""
    t = ' '.join(('%s: %s' % (type(e).__name__, e)).split())
    if tok:
        t = t.replace(tok, '***')
    return re.sub(r'bot\d+:[\w-]+', 'bot***', t)[:150]


def tg(tok: str, method: str, params: dict, opener=urllib.request.urlopen, srok: float = 15):
    req = urllib.request.Request('https://api.telegram.org/bot%s/%s' % (tok, method), data=json.dumps(params).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        with opener(req, timeout=srok) as r:
            d = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise TgOshibka(method, e.code) from None
    except (OSError, ValueError) as e:
        raise TgOshibka(method, prichina(e, tok)) from None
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


def sobrat_podpischikov(st: dict, tok: str, opener=urllib.request.urlopen, zhdat: int = 0) -> list:
    """Нажавшие /start — в подписчики, /stop и блокировка — из них. → чаты подписчиков, попросивших сводку (кнопка «Сводка» или /svodka): чужим не отвечаем."""
    chats = list(st['chats'])
    prosyat: list = []
    for u in tg(tok, 'getUpdates', {'offset': st['offset'], 'timeout': zhdat, 'allowed_updates': ['message', 'my_chat_member']}, opener, zhdat + 15) or []:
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
        elif (cmd == '/svodka' or str(m.get('text') or '').strip().lower() == KNOPKA.lower()) and cid in chats and cid not in prosyat:
            prosyat.append(cid)
        elif cid in chats and m.get('text') and cmd not in ('/start', '/stop', '/svodka'):
            sys.stderr.write('tg_money: непонятное сообщение подписчика: %r\n' % str(m.get('text'))[:40])        # чем отвечать нечем — но след в журнале остаётся
    st['chats'] = chats
    return [c for c in prosyat if c in chats]


def po_zadaniyam(rows: list) -> dict:
    """{задание: {'vyzovy': [...], 'konec': последняя отметка конца build/all, 'podpisi': цена подписей}}."""
    out: dict = {}
    for r in rows:
        z = out.setdefault(str(r.get('zadanie') or ''), {'vyzovy': [], 'konec': 0.0, 'podpisi': 0.0})
        if r.get('vid') == 'vyzov':
            z['vyzovy'].append(r)
        elif r.get('vid') == 'konec':
            z['podpisi'] = max(z['podpisi'], float(r.get('podpisi_usd') or 0.0))
            if r.get('phase') in ('build', 'all'):
                z['konec'] = max(z['konec'], float(r.get('t') or 0.0))
    return out


def gotovye(zad: dict, st: dict, now: float) -> list:
    """Задания с неотправленными вызовами: фаза кончилась после последнего вызова или тихо TISHINA_S."""
    out = []
    for job, z in zad.items():
        v = z['vyzovy']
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


def otvetit_svodkoj(tok: str, chats: list, env=os.environ, now: float | None = None, opener=urllib.request.urlopen, key_get=api_opus.klyuch) -> int:
    """Сводка трат /try (`svodka_try.tekst`) — в каждый попросивший чат, с кнопкой. Любой сбой подсчёта — в ответе строкой, бот не падает. → сколько ушло."""
    try:
        msg = svodka_try.tekst(env, now, balans(opener, key_get))
    except Exception as e:  # noqa: BLE001 — сводка не должна ронять поток бота
        msg = 'Сводка /try: не посчиталась (%s)' % type(e).__name__
    n = 0
    for cid in chats:
        try:
            tg(tok, 'sendMessage', {'chat_id': cid, 'text': msg, 'reply_markup': KLAVIATURA}, opener)
            n += 1
        except TgOshibka as e:
            sys.stderr.write('tg_money: %s\n' % e)
    sys.stderr.write('tg_money: сводка по просьбе — ушла в %d из %d чатов (%d зн.)\n' % (n, len(chats), len(msg)))    # след в worker.log: без него успех не виден
    return n


def obhod(env=os.environ, now: float | None = None, opener=urllib.request.urlopen, key_get=api_opus.klyuch, zhdat: int = 0, sboi: list | None = None) -> dict:
    """Один проход: собрать подписчиков (если пора), разослать отчёты по готовым заданиям. → {'подписчиков', 'отчётов'}.
    `sboi` — список, куда проход кладёт причину, если getUpdates не ответил, а подписчики известны (отчёты при этом уходят): поток по нему ждёт SHAG_S
    и пишет одну строку на новую причину (19–20.12 без этого при пропаже DNS набралось 71 924 строки в секунду). Без списка — строка в stderr, как раньше."""
    now = time.time() if now is None else now
    tok = token(env)
    if not tok:
        return {'подписчиков': 0, 'отчётов': 0}
    st = sostoyanie(env)
    zad = po_zadaniyam(api_opus.stroki_trat(env))
    jobs = gotovye(zad, st, now) if now >= st['povtor_ne_ranshe'] else []
    sent = 0
    try:
        prosyat: list = []
        st['sobrano'] = now                                  # getUpdates — каждый проход (30 с): кнопка «Сводка» отвечает сразу; запрос бесплатный
        try:
            prosyat = sobrat_podpischikov(st, tok, opener, zhdat)
        except TgOshibka as e:
            if not st['chats']:                              # слать некому — отчёт не помечаем отправленным
                raise
            if sboi is None:
                sys.stderr.write('tg_money: %s\n' % e)          # новых не собрали — шлём уже известным
            else:
                sboi.append(str(e))                          # поток сам решит: подождать и записать причину один раз
        if prosyat:
            otvetit_svodkoj(tok, prosyat, env, now, opener, key_get)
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
                        tg(tok, 'sendMessage', {'chat_id': cid, 'text': msg, 'reply_markup': KLAVIATURA}, opener)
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
            st['otchitano'][job] = len(z['vyzovy'])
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
                tg(tok, 'sendMessage', {'chat_id': cid, 'text': msg, 'reply_markup': KLAVIATURA}, opener)
                doshlo += 1
            except TgOshibka as e:
                sys.stderr.write('tg_money: %s\n' % e)
        st['popytka' if not doshlo else 't'] = now
        (d / 'perehod.json').write_text(json.dumps(st), encoding='utf-8')
        return 'otpravleno' if doshlo else 'sboj'


_fon: threading.Thread | None = None


def shag(env, log, bylo) -> tuple:
    """Один шаг потока: проход + решение о паузе. → (пауза, прежняя причина для следующего шага).
    Сбой — и исключение прохода, и «getUpdates не ответил при известных подписчиках» (проход его не бросает, а кладёт в `sboi`): пауза SHAG_S, а не PAUZA_S —
    иначе строка в секунду (19–20.12: 71 924 строки). В журнал — одна строка на новую причину, с текстом причины."""
    sboi: list = []
    try:
        obhod(env, zhdat=ZHDAT_S, sboi=sboi)             # getUpdates «долгим опросом»: нажатие «Сводка» приходит сразу, а не в ближайший 30-секундный шаг
        why = sboi[-1] if sboi else None
    except Exception as e:  # noqa: BLE001 — бот не должен мешать воркеру; текст исключения без адресов
        why = str(e) if isinstance(e, TgOshibka) else prichina(e, token(env) or '')
    if why is None:
        return PAUZA_S, None
    if why != bylo:                                      # одна строка на новую причину, а не каждые 30 с
        log('бот трат: ' + why)
    return SHAG_S, why                                   # сбой — не молотить запросами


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
        try:                                                 # «Сводка» в меню команд бота (кнопка «/»): видна сразу, не ждёт первого отчёта
            tg(token(env), 'setMyCommands', {'commands': [{'command': 'svodka', 'description': 'Сводка трат /try'}]})
        except Exception as e:  # noqa: BLE001 — меню не обязательно
            log('бот трат: меню команд не поставилось: ' + (str(e) if isinstance(e, TgOshibka) else type(e).__name__))
        while True:
            pauza, bylo = shag(env, log, bylo)
            time.sleep(pauza)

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
