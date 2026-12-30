#!/usr/bin/env python3
"""T-20261130-uchetki-perebor — перебор учёток Claude (pakardev, algor, common, router) по запасу лимита (владелец 30.11, TG 2373/2376/2377).

ЗАЧЕМ. Вызовы модели по подписке (чтение листа агентом /try, разбор комментариев, экзамены/мерки) шли через ОДНУ учётку: кончился лимит — всё встало до сброса,
хотя у других машин лимит есть. Теперь перед каждым вызовом смотрим счётчики всех включённых учёток и берём ту, у которой запас больше всего.

ОДИН ИСТОЧНИК ИСТИНЫ — `tools/floorplan/rules/uchetki.json`: список учёток (имя, включена ли, как вызвать claude и `limit-tekst --chisla`), пороги. Учётку выключают там (`enabled`: false).

КАК ПОДКЛЮЧЕНО (код потребителей не знает про учётки — они зовут «программу claude» и «счётчик лимита»):
  • `uchetki_claude.py` — вместо программы claude (`OPUS_AGENT_CLAUDE`): выбирает учётку, запускает на ней тот же claude с теми же ключами и входом; упал по лимиту (или учётка не
    ответила по ssh) — сразу следующая по порядку, не пауза. К потоку ответа добавляет строку `{"type":"uchetka",…}` (какая учётка и запасы всех; `opus_agent.parse_stream` её
    кладёт в строку журнала вызова). Программы нет на месте (не запустилась — это не ответ агента; автообновление переустанавливает её на ходу) — повтор запуска, потом следующая
    учётка (`zapustit`, числа — `rules/uchetki.json#zapusk`);
  • `uchetki_limit.py` — вместо `limit-tekst` (`OPUS_AGENT_LIMIT_CMD`): печатает «п5 сброс5 п7 сброс7» ЛУЧШЕЙ учётки — по нему считают и `opus_agent.gate`, и ворота /try (`try_etazhi.queue_busy`), и
    `try_komment`: ворота и вызов смотрят на одну и ту же логику, а не на две.
  • без этих переменных `opus_agent` и `try_etazhi.limit_numbers` берут их же по умолчанию (перебор — поведение по умолчанию).

ВЫБОР. Счётчики опрашиваются параллельно, с таймаутом; не ответила — пропущена с причиной. Сброс окна уже прошёл — процент считается 0. Не берётся учётка с 5 ч ≥ `pyat_chasov` или неделей ≥ `nedelya`
(по умолчанию 100/100; env `UCHETKI_FIVE_MAX`, `UCHETKI_WEEK_MAX`). Из остальных первая — у кого меньше % 5 часов, при равенстве — меньше % недели, затем порядок в файле. Поправка
`predpochtenie_pyat_chasov` (70) и `predpochtenie_nedelya` (97) — пороги стражей самого `opus_agent` (пауза с 70 % за 5 часов, стоп пачки с 97 % за неделю): учётки, которые проходят ОБА,
идут раньше остальных — иначе страж встал бы на учётке с малым процентом одного окна, хотя другая его бы прошла (100/100 — поправка выключена, чистый порядок «5 часов, потом неделя»). Нет ни одной подходящей — «лучшей» отдаётся учётка с ближайшим сбросом того, что её остановило: потребитель, как и раньше, паузится до сброса
и пишет причину. Не ответила НИ ОДНА — отказ с причиной (счётчик обязателен).

Журнал выбора: `~/remlab-logs/uchetki/zhurnal.jsonl` (env `UCHETKI_LOG`) — время, режим, выбранная, порядок, запасы всех, причины пропусков, попытки. Ключей, токенов, аргументов вызова и текста запроса там нет.
Модель не зовётся нигде, кроме самого вызова claude потребителем (`--proverka` — только ssh, счётчик и `claude --version/--help`).

  python tools/floorplan/uchetki.py --tablica      # запасы всех учёток и кто выбран
  python tools/floorplan/uchetki.py --proverka     # доступ к каждой учётке: ssh, счётчик, программа и её ключи
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import re
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_DEFAULT = os.path.join(HERE, 'rules', 'uchetki.json')
LOG_DEFAULT = '~/remlab-logs/uchetki/zhurnal.jsonl'
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=30', '-o', 'ServerAliveCountMax=6']
TRANSPORT_RC = 255                                   # ssh не дошёл до машины
NE_NA_MESTE_RC = (126, 127)                          # по ssh: программу на той стороне не запустить / не нашли (так же, как OSError здесь)
ZAPUSK_DEFAULT = {'povtorov': 3, 'pauza_s': 5}       # повтор запуска пропавшей программы; рабочие числа и «почему» — rules/uchetki.json#zapusk
# Длинный текст ошибки: начало и КОНЕЦ (тип исключения Python — в последней строке). Всего не длиннее ~1900 знаков: сервер /try берёт первые 2000 знаков `detail` (worker.py)
GOLOVA_ZNAKOV, KONEC_ZNAKOV = 300, 1500
ZAPAS_ZNAKOV = 100                                   # не длиннее начала+конца на столько — не резать: уже укороченный текст с приставкой потребителя второй раз не режется
sleep = time.sleep                                   # подменяется в тестах
NEED_FLAGS = ('--tools', '--effort', '--setting-sources', '--strict-mcp-config', '--no-session-persistence', '--system-prompt', '--input-format', '--output-format')


# Начало ответа `run_claude`, когда учётки нет: по нему `main_claude` узнаёт «нет учётки» и переходит на шлюз Vercel (T-20261215-try-api, владелец TG 3624/3625)
OTVET_NET_UCHETKI = 'usage limit: нет доступной учётки'
OTVET_NET_ZAPASA = 'usage limit: ни у одной учётки нет запаса'


VHOD_TTL_S_DEFAULT = 1800                            # сколько учётку с просроченным входом не берём (правила `vhod_prosrochen_min`); вход чинит человек — пока не починил, зря не звоним
VHOD_TREVOGA_RAZ_S = 3600                            # тревога директору об одной учётке — не чаще раза в час
VHOD_SKIP = 'вход просрочен'


class NoAccount(Exception):
    """Ни одна учётка не ответила / нет включённых: причина — в тексте."""


# ── просроченный вход учётки (владелец TG 8103) ──────────────────────────────────────────────────────────────

def vhod_file() -> str:
    return os.path.join(os.path.dirname(os.path.expanduser(os.environ.get('UCHETKI_LOG') or LOG_DEFAULT)), 'vhod-prosrochen.json')


def vhod_read() -> dict:
    try:
        with open(vhod_file(), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def vhod_write(d: dict) -> None:
    path = vhod_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(path + '.tmp', path)
    except OSError as e:
        sys.stderr.write('uchetki: пометка входа не записана: %s\n' % e)


def vhod_ttl(rules: dict) -> float:
    try:
        return float(rules.get('vhod_prosrochen_min', VHOD_TTL_S_DEFAULT / 60)) * 60
    except (TypeError, ValueError):
        return float(VHOD_TTL_S_DEFAULT)


def vhod_marked(rules: dict, now: float) -> dict:
    """{имя учётки: когда помечена} — у кого вход просрочен и пометка ещё действует."""
    ttl = vhod_ttl(rules)
    return {k: v['t'] for k, v in vhod_read().items() if isinstance(v, dict) and now - float(v.get('t') or 0) < ttl}


def vhod_clear(name: str) -> None:
    d = vhod_read()
    if name in d:
        del d[name]
        vhod_write(d)


def vhod_alarm(line: str) -> None:
    """Строка директору: в журнал тревог и (без ожидания) в его окно через `tools/direktor/stroka.py`. Выключается `TRIAL_TREVOGA_OKNO=0`. Ничего не бросает."""
    try:
        f = os.environ.get('TRIAL_TREVOGA_FILE') or os.path.join(os.path.expanduser('~'), 'remlab-logs', 'trevogi-direktora.log')   # тот же путь, что `try_etazhi.trevoga_file` (импортировать его нельзя: тянет страницу тура в отпечаток кода чтения)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, 'a', encoding='utf-8') as fh:
            fh.write(line + '\n')
        if os.environ.get('TRIAL_TREVOGA_OKNO') == '0':
            return
        stroka = os.path.join(os.path.dirname(HERE), 'direktor', 'stroka.py')
        subprocess.Popen([sys.executable, stroka, '--shapka', '[учётки] ', line], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception as e:  # noqa: BLE001 — тревога добавка, вызов не роняем
        sys.stderr.write('uchetki: тревога о входе не ушла: %s\n' % type(e).__name__)


def vhod_mark(name: str, rules: dict, now: float | None = None) -> bool:
    """Пометить учётку «вход просрочен» и, если директору о ней ещё не писали за час, отправить «учётка X: вход просрочен». → была ли отправлена тревога."""
    now = time.time() if now is None else now
    d = vhod_read()
    old = d.get(name) if isinstance(d.get(name), dict) else {}
    trevoga = now - float(old.get('trevoga') or 0) >= VHOD_TREVOGA_RAZ_S
    d[name] = {'t': now, 'trevoga': now if trevoga else old.get('trevoga')}
    vhod_write(d)
    if trevoga:
        vhod_alarm('[%s UTC] учётка %s: вход просрочен — нужен новый вход (claude /login на её машине); пока берём остальные учётки' % (time.strftime('%Y-%m-%d %H:%M', time.gmtime(now)), name))
    return trevoga


def hvost(s) -> str:
    """Текст ошибки без потери конца: слишком длинный — начало, пометка о пропуске, конец; иначе как есть. Один источник для opus_agent и try_etazhi."""
    s = str(s or '')
    if len(s) <= GOLOVA_ZNAKOV + KONEC_ZNAKOV + ZAPAS_ZNAKOV:
        return s
    return '%s\n…[пропущено %d знаков]…\n%s' % (s[:GOLOVA_ZNAKOV], len(s) - GOLOVA_ZNAKOV - KONEC_ZNAKOV, s[-KONEC_ZNAKOV:])


# ── карантин учётки (владелец TG 4826, 23.12: «балансировщик должен переключать в случае ЛЮБОЙ ошибки на другую учётку») ───────────────────────
# Любая неудача вызова — следующая учётка в этом же вызове (run_claude). Карантин — чтобы следующие вызовы не начинались с заведомо мёртвой: ставится сразу при «подписка не оплачена»
# и после неудачи, если ДРУГАЯ учётка этот же вызов выполнила (значит, виновата учётка, а не запрос). Все в карантине — учётки нет: задание /try идёт на API сразу, не ждёт (владелец TG 4848).
KARANTIN_TTL_MIN_DEFAULT = 30
KARANTIN_SKIP = 'карантин'


def karantin_file() -> str:
    return os.path.join(os.path.dirname(os.path.expanduser(os.environ.get('UCHETKI_LOG') or LOG_DEFAULT)), 'karantin.json')


def karantin_read() -> dict:
    try:
        with open(karantin_file(), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def karantin_write(d: dict) -> None:
    path = karantin_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(path + '.tmp', path)
    except OSError as e:
        sys.stderr.write('uchetki: карантин не записан: %s\n' % e)


def karantin_ttl(rules: dict) -> float:
    try:
        return float(rules.get('karantin_min', KARANTIN_TTL_MIN_DEFAULT)) * 60
    except (TypeError, ValueError):
        return KARANTIN_TTL_MIN_DEFAULT * 60.0


def karantin_marked(rules: dict, now: float) -> dict:
    """{имя учётки: {'t', 'why'}} — кто в карантине, срок ещё не вышел."""
    ttl = karantin_ttl(rules)
    return {k: v for k, v in karantin_read().items() if isinstance(v, dict) and now - float(v.get('t') or 0) < ttl}


def karantin_clear(name: str) -> None:
    d = karantin_read()
    if name in d:
        del d[name]
        karantin_write(d)


def karantin_mark(name: str, why: str, rules: dict, now: float | None = None, alarm: bool = False) -> bool:
    """Учётку — в карантин на `karantin_min` минут с причиной. alarm — ещё и строка директору (не чаще раза в час на учётку). → была ли отправлена тревога."""
    now = time.time() if now is None else now
    d = karantin_read()
    old = d.get(name) if isinstance(d.get(name), dict) else {}
    trevoga = alarm and now - float(old.get('trevoga') or 0) >= VHOD_TREVOGA_RAZ_S
    d[name] = {'t': now, 'why': str(why)[:200], 'trevoga': now if trevoga else old.get('trevoga')}
    karantin_write(d)
    if trevoga:
        vhod_alarm('[%s UTC] учётка %s: %s — в карантин на %d мин, вызовы идут на остальные' % (time.strftime('%Y-%m-%d %H:%M', time.gmtime(now)), name, why, karantin_ttl(rules) // 60))
    return trevoga


# Прочий сбой («fail», не оплата/вход/лимит/ssh) при том, что другая учётка этот же вызов выполнила, — не повод сразу выключать учётку (директор 23.12, совет советника): один сбой может быть
# случайным. Карантин — после `SBOJ_DO_KARANTINA_DEFAULT` сбоев за `SBOJ_OKNO_MIN_DEFAULT` минут (правила `sboj_do_karantina`, `sboj_okno_min`) и НИКОГДА последней живой учётке
# (живая = включена, не в карантине, вход не просрочен). «Подписка не оплачена» — как было: карантин сразу + тревога.
SBOJ_OKNO_MIN_DEFAULT = 10
SBOJ_DO_KARANTINA_DEFAULT = 2


def sboi_file() -> str:
    return os.path.join(os.path.dirname(os.path.expanduser(os.environ.get('UCHETKI_LOG') or LOG_DEFAULT)), 'sboi.json')


def sboi_read() -> dict:
    try:
        with open(sboi_file(), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def sboi_write(d: dict) -> None:
    path = sboi_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(path + '.tmp', path)
    except OSError as e:
        sys.stderr.write('uchetki: сбои не записаны: %s\n' % e)


def sboj_chisla(rules: dict) -> tuple[float, int]:
    """(окно в секундах, сколько сбоев до карантина) — из правил, иначе по умолчанию."""
    try:
        okno = float(rules.get('sboj_okno_min', SBOJ_OKNO_MIN_DEFAULT)) * 60
    except (TypeError, ValueError):
        okno = SBOJ_OKNO_MIN_DEFAULT * 60.0
    try:
        skolko = max(1, int(rules.get('sboj_do_karantina', SBOJ_DO_KARANTINA_DEFAULT)))
    except (TypeError, ValueError):
        skolko = SBOJ_DO_KARANTINA_DEFAULT
    return okno, skolko


def sboj_zapisat(name: str, rules: dict, now: float) -> int:
    """Записать прочий сбой учётки; → сколько сбоев у неё в окне (включая этот)."""
    okno, _ = sboj_chisla(rules)
    d = sboi_read()
    ts = [float(t) for t in (d.get(name) or []) if isinstance(t, (int, float)) and 0 <= now - float(t) < okno] + [now]
    d[name] = ts
    sboi_write({k: v for k, v in d.items() if isinstance(v, list) and (k == name or any(isinstance(t, (int, float)) and now - float(t) < okno for t in v))})
    return len(ts)


def sboi_clear(name: str) -> None:
    d = sboi_read()
    if name in d:
        del d[name]
        sboi_write(d)


def zhivye(rules: dict, now: float) -> list[str]:
    """Учётки, на которые можно звонить: включены, не в карантине, вход не просрочен."""
    kar, vh = karantin_marked(rules, now), vhod_marked(rules, now)
    return [a['name'] for a in enabled(rules) if a['name'] not in kar and a['name'] not in vh]


def karantin_po_sboju(name: str, why: str, rules: dict, now: float) -> str:
    """Прочий сбой учётки при ответившей другой: записать сбой; карантин — на втором за окно и не последней живой. → 'карантин' | 'сбой N из M' | 'последняя живая'."""
    n = sboj_zapisat(name, rules, now)
    okno, nado = sboj_chisla(rules)
    if n < nado:
        return 'сбой %d из %d за %d мин — карантина пока нет' % (n, nado, okno // 60)
    if not [x for x in zhivye(rules, now) if x != name]:
        return 'последняя живая учётка — карантин не ставим'
    karantin_mark(name, why, rules, now)
    return 'карантин'


# ── правила ────────────────────────────────────────────────────────────────────────────────────────────────

def load_rules(path: str | None = None) -> dict:
    path = path or os.environ.get('UCHETKI_RULES') or RULES_DEFAULT
    try:
        with open(path, encoding='utf-8') as f:
            r = json.load(f)
    except (OSError, ValueError) as e:
        raise NoAccount('файл правил учёток %s не читается: %s' % (path, e))
    names = [a.get('name') for a in r.get('uchetki') or []]
    if not names or len(set(names)) != len(names) or not all(isinstance(n, str) and n for n in names):
        raise NoAccount('в %s нет списка учёток или имена пусты/повторяются' % path)
    for a in r['uchetki']:
        for k in ('claude', 'limit'):
            if not a.get(k):
                raise NoAccount('учётка %s: нет поля «%s» в %s' % (a['name'], k, path))
        if a.get('host') and not (a.get('home') and a.get('cwd')):
            raise NoAccount('учётка %s по ssh: нужны «home» и «cwd» в %s' % (a['name'], path))
        for k in ('emkost_5ch', 'emkost_nedelya'):
            if k in a and not (type(a[k]) in (int, float) and a[k] > 0):
                raise NoAccount('учётка %s: «%s» = %r — ждали число больше 0 в %s' % (a['name'], k, a[k], path))
    zapusk_porog(r)                                  # битые числа повтора — сразу, а не в момент, когда программа пропала
    return r


def zapusk_porog(rules: dict) -> tuple[int, float]:
    """(сколько раз повторить запуск, пауза в секундах) из `zapusk`; поля нет — ZAPUSK_DEFAULT. Битое значение — NoAccount (не молча)."""
    z = dict(ZAPUSK_DEFAULT, **(rules.get('zapusk') or {}))
    n, s = z['povtorov'], z['pauza_s']
    if not (type(n) is int and 0 <= n <= 20 and type(s) in (int, float) and 0 <= s <= 60):
        raise NoAccount('zapusk = %r — ждали povtorov целое 0…20 и pauza_s 0…60' % (z,))
    return n, float(s)


def enabled(rules: dict) -> list[dict]:
    return [a for a in rules['uchetki'] if a.get('enabled', True) is True]


def thresholds(rules: dict, env=None) -> tuple[int, int, int, int]:
    """(5 ч, неделя, предпочтение 5 ч, предпочтение недели). env UCHETKI_FIVE_MAX / UCHETKI_WEEK_MAX — важнее файла. Битое значение — NoAccount (не молча)."""
    env = os.environ if env is None else env
    p = rules.get('porog') or {}
    out = []
    # предпочтение 5 ч = порог стража, КОТОРЫЙ ДЕЙСТВУЕТ в этом прогоне: `OPUS_AGENT_FIVE_PAUSE` (/try кладёт туда свой порог ворот, opus_agent.five_pause) важнее файла
    for key, name, dflt in (('pyat_chasov', 'UCHETKI_FIVE_MAX', 100), ('nedelya', 'UCHETKI_WEEK_MAX', 100), ('predpochtenie_pyat_chasov', 'OPUS_AGENT_FIVE_PAUSE', 100), ('predpochtenie_nedelya', None, 100)):
        v = (env.get(name) if name else None) or p.get(key, dflt)
        try:
            v = int(v)
            if not 1 <= v <= 100:
                raise ValueError(v)
        except (TypeError, ValueError):
            raise NoAccount('порог «%s» = %r — ждали целое 1…100' % (name or key, v))
        out.append(v)
    return tuple(out)  # type: ignore[return-value]


# ── счётчики ───────────────────────────────────────────────────────────────────────────────────────────────

def limit_cmd(acct: dict) -> list[str]:
    if acct.get('host'):
        return SSH + [acct['host'], shlex.quote(acct['limit']) + ' --chisla']
    return [os.path.expanduser(acct['limit']), '--chisla']


def read_numbers(acct: dict, run=subprocess.run, timeout: int = 25) -> tuple[int, int, int, int]:
    """`limit-tekst --chisla` учётки → (п5, сброс5, п7, сброс7). Не ответила/мусор — ValueError с причиной."""
    try:
        p = run(limit_cmd(acct), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ValueError('счётчик не ответил за %d с' % timeout)
    except OSError as e:
        raise ValueError('счётчик не запустился: %s' % e)
    try:
        a = [int(x) for x in (p.stdout or '').split()]
        if p.returncode != 0 or len(a) != 4:
            raise ValueError
    except ValueError:
        raise ValueError('счётчик ответил не «п5 сброс5 п7 сброс7» (rc=%s): %r %r' % (p.returncode, (p.stdout or '')[:60], (p.stderr or '')[:80]))
    return tuple(a)  # type: ignore[return-value]


def survey(rules: dict, run=subprocess.run, now: float | None = None) -> list[dict]:
    """Опрос всех включённых учёток параллельно. → [{'name','ok','nums','p5','p7','error','emkost_5ch','emkost_nedelya'}] в порядке файла (ёмкость — из rules/uchetki.json, нет — 1). p5/p7 — с учётом прошедшего сброса (окно сбросилось — 0)."""
    now = time.time() if now is None else now
    accts = enabled(rules)
    tmo = int(rules.get('tajmaut_schetchika_s') or 25)

    def one(a):
        s = {'name': a['name'], 'ok': False, 'nums': None, 'p5': None, 'p7': None, 'error': None,
             'emkost_5ch': a.get('emkost_5ch', 1), 'emkost_nedelya': a.get('emkost_nedelya', 1)}
        try:
            n = read_numbers(a, run, tmo)
        except ValueError as e:
            s['error'] = str(e)
            return s
        s.update(ok=True, nums=n, p5=0 if n[1] <= now else n[0], p7=0 if n[3] <= now else n[2])
        return s
    if not accts:
        return []
    with cf.ThreadPoolExecutor(max_workers=len(accts)) as ex:
        return list(ex.map(one, accts))


def decide(states: list[dict], th: tuple[int, int, int, int], now: float | None = None) -> tuple[list[str], dict]:
    """→ (порядок подходящих учёток, {имя: причина пропуска}). Подходящая: ответила, 5 ч < порога, неделя < порога. Порядок: сперва те, что ниже предпочтения (и по 5 ч, и по неделе),
    потом остальные; внутри — 5 ч, неделя, место в файле."""
    five_max, week_max, soft5, soft7 = th
    cand, skipped = [], {}
    for i, s in enumerate(states):
        if not s['ok']:
            skipped[s['name']] = s['error']
        elif s['p5'] >= five_max:
            skipped[s['name']] = '5 часов %d %% ≥ %d %%' % (s['p5'], five_max)
        elif s['p7'] >= week_max:
            skipped[s['name']] = 'неделя %d %% ≥ %d %%' % (s['p7'], week_max)
        else:
            cand.append((((s['p5'] >= soft5) or (s['p7'] >= soft7), s['p5'], s['p7'], i), s['name']))
    cand.sort()
    return [n for _, n in cand], skipped


def zapasy(states: list[dict]) -> dict:
    return {s['name']: ({'p5': s['p5'], 'p7': s['p7'], 'sbros5': s['nums'][1], 'sbros7': s['nums'][3]} if s['ok'] else {'oshibka': s['error']}) for s in states}


def blocked_best(states: list[dict], th: tuple[int, int, int, int]) -> dict:
    """Подходящих нет: лучшая из ответивших — та, у которой ближайший сброс того, что её остановило (потребитель паузится до сброса)."""
    five_max, week_max = th[0], th[1]
    ok = [s for s in states if s['ok']]
    if not ok:
        raise NoAccount('ни одна учётка не ответила: ' + '; '.join('%s — %s' % (s['name'], s['error']) for s in states))
    def until(s):
        return max(s['nums'][1] if s['p5'] >= five_max else 0, s['nums'][3] if s['p7'] >= week_max else 0)
    return min(ok, key=until)


OTKAZ_ZADANIJ_TTL_S = 3600


def otkaz_zadanij_file() -> str:
    return os.path.join(os.path.dirname(os.path.expanduser(os.environ.get('UCHETKI_LOG') or LOG_DEFAULT)), 'otkaz-zadanij.json')


def otkaz_zadaniya(env=None, now: float | None = None) -> str | None:
    """Живая проверка «все учётки отказали → API» на ОДНОМ настоящем задании (Z120, владелец TG 4901: текущий /try ломаться не должен). Файл `otkaz-zadanij.json` рядом с журналом:
    `{"<номер задания>": {"t": время, "why": причина}}`. Вызов, чьё окружение несёт этот номер (`TRIAL_OPUS_ZADANIE` — его ставит воркер задания; у экзаменов, мерок, ворот и чужих
    заданий его нет или другой), видит «учёток нет» — дальше всё как при настоящем отказе: задание идёт по API. Карантин, пометки входа, рубильник и сами учётки НЕ трогаются.
    Метка живёт час и безвредна без номера; нет файла, битый файл, нет номера — None. → причина или None."""
    env = os.environ if env is None else env
    zid = str(env.get('TRIAL_OPUS_ZADANIE') or '').strip()
    if not zid:
        return None
    try:
        with open(otkaz_zadanij_file(), encoding='utf-8') as f:
            rec = json.load(f).get(zid)
        if not isinstance(rec, dict) or (time.time() if now is None else now) - float(rec.get('t') or 0) > OTKAZ_ZADANIJ_TTL_S:
            return None
        return 'проба отказа для задания %s: %s' % (zid, str(rec.get('why') or 'Z120')[:100])
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def pick(rules: dict | None = None, env=None, run=subprocess.run, now: float | None = None) -> dict:
    """Выбор перед вызовом. → {'order': [имена подходящих], 'best': состояние лучшей, 'skipped', 'zapasy', 'states', 'blocked': bool}. Нет ответивших — NoAccount."""
    rules = rules or load_rules()
    now = time.time() if now is None else now
    th = thresholds(rules, env)
    states = survey(rules, run, now)
    if not states:
        raise NoAccount('в файле правил нет включённых учёток')
    order, skipped = decide(states, th, now)
    for name, t in vhod_marked(rules, now).items():     # вход просрочен — не берём, пока пометка действует (иначе каждый вызов начинался бы с заведомой неудачи)
        if name in order:
            order.remove(name)
            skipped[name] = '%s (с %s UTC)' % (VHOD_SKIP, time.strftime('%H:%M', time.gmtime(t)))
    kar = karantin_marked(rules, now)                   # карантин (оплата, прочий сбой при ответе другой учётки): не берём; все в карантине — «учётки нет» (/try → API)
    for n in [n for n in order if n in kar]:
        order.remove(n)
        skipped[n] = '%s: %s (с %s UTC)' % (KARANTIN_SKIP, kar[n].get('why') or 'сбой', time.strftime('%H:%M', time.gmtime(float(kar[n]['t']))))
    otk = otkaz_zadaniya(env, now)                      # живая проверка Z120: «учёток нет» только для помеченного задания, остальные вызовы и сами учётки не затронуты
    if otk:
        for n in order:
            skipped[n] = otk
        order = []
    blocked = not order
    best = blocked_best(states, th) if blocked else next(s for s in states if s['name'] == order[0])
    return {'order': order, 'best': best, 'skipped': skipped, 'zapasy': zapasy(states), 'states': states, 'blocked': blocked}


def net_uchetok(rules: dict | None = None, env=None, run=subprocess.run, now: float | None = None) -> str | None:
    """None — есть учётка с запасом (вызов пойдёт по подписке); иначе причина «учётки нет»: ни одна не ответила / у всех кончился запас. Тот же `pick`, что выбирает вызов."""
    try:
        r = pick(rules, env, run, now)
    except NoAccount as e:
        return str(e)
    if r['blocked']:
        return 'ни у одной учётки нет запаса (%s)' % '; '.join('%s — %s' % (k, v) for k, v in r['skipped'].items())
    return None


def best_numbers(rules: dict | None = None, env=None, run=subprocess.run, now: float | None = None, log=True) -> tuple[int, int, int, int]:
    """Числа лучшей учётки — для ворот и счётчика потребителей. Нет ответивших — ValueError (потребитель: без счётчика не гоним)."""
    try:
        r = pick(rules, env, run, now)
    except NoAccount as e:
        if log:
            journal({'режим': 'счётчик', 'ошибка': str(e)})
        raise ValueError(str(e))
    if log:
        journal({'режим': 'счётчик', 'выбрана': r['best']['name'], 'порядок': r['order'], 'запасы': r['zapasy'], 'пропущены': r['skipped'], 'без_запаса': r['blocked']})
    return r['best']['nums']


# ── вызов claude ───────────────────────────────────────────────────────────────────────────────────────────

def claude_cmd(acct: dict, args: list[str], env=None) -> list[str]:
    """Локальная учётка — программа с теми же ключами (окружение чистит вызывающий, opus_agent.clean_env). По ssh — как claude-common.sh: чистое окружение (env -i),
    пустая папка вне проекта, предел ответа CLAUDE_CODE_MAX_OUTPUT_TOKENS передаётся."""
    env = os.environ if env is None else env
    if not acct.get('host'):
        return [os.path.expanduser(acct['claude'])] + list(args)
    user = acct['host'].split('@')[0]
    mot = env.get('CLAUDE_CODE_MAX_OUTPUT_TOKENS')
    envs = ['HOME=' + acct['home'], 'USER=' + user, 'LOGNAME=' + user, 'PATH=%s/.local/bin:/usr/local/bin:/usr/bin:/bin' % acct['home'], 'LANG=C.UTF-8']
    if mot:
        envs.append('CLAUDE_CODE_MAX_OUTPUT_TOKENS=' + mot)
    ob = acct.get('obertka')                              # claude-po-ssh.sh (ответ 125 п.3, как в claude-common.sh с 30.11 20:40): оборвалась ssh — гасит claude на той стороне, сирот нет
    prog = (shlex.quote(ob) + ' ' if ob else '') + shlex.quote(acct['claude'])
    remote = 'mkdir -p %s && cd %s && exec env -i %s %s %s' % (shlex.quote(acct['cwd']), shlex.quote(acct['cwd']), ' '.join(shlex.quote(e) for e in envs),
                                                                prog, ' '.join(shlex.quote(a) for a in args))
    return SSH + [acct['host'], remote]


def _die_with_parent():
    """Потомок (ssh/claude) гибнет вместе с обёрткой: `opus_agent` по таймауту убивает обёртку, а без этого ssh-вызов дожёвывал бы подписку на удалённой машине. Не Linux — молча без."""
    try:
        import ctypes
        ctypes.CDLL('libc.so.6', use_errno=True).prctl(1, 9)       # PR_SET_PDEATHSIG, SIGKILL
    except (OSError, AttributeError):
        pass


def attempt_kind(acct: dict, p, oa) -> str:
    """Итог одной попытки: 'ok' | 'vhod' (вход учётки просрочен) | 'platezh' (подписка не оплачена — карантин) | 'limit' (лимит подписки) | 'transport' (ssh не дошёл)
    | 'fail' (прочий сбой). Всё, кроме 'ok', — следующая учётка (владелец TG 4826: любая ошибка → другая учётка)."""
    parsed = oa.parse_stream(p.stdout)
    if oa.vhod_prosrochen(parsed, p.stderr):
        return 'vhod'
    if oa.platezh_prosrochen(parsed, p.stderr):
        return 'platezh'
    if oa.limit_hit(parsed):
        return 'limit'
    if not parsed['result'] and oa.LIMIT_RX.search(p.stderr or ''):
        return 'limit'
    if acct.get('host') and p.returncode == TRANSPORT_RC and not parsed['result']:
        return 'transport'
    if p.returncode != 0 or not parsed['result'] or parsed['result'].get('is_error'):
        return 'fail'
    return 'ok'


VREMENNO_RX = re.compile(r'overload|\b(?:429|5\d\d)\b|time[- ]?out|timed out|connection|econn|enotfound|network|temporar|try again|unavailable|rate.?limit|too many requests|capacity|internal server|bad gateway|service', re.I)


def tekst_oshibki(p, oa) -> str:
    """Текст ошибки из результата (is_error) — без stderr; пусто, если результата-ошибки нет."""
    res = oa.parse_stream(p.stdout)['result'] or {}
    return ' '.join(str(res.get('result') or '').split())[:200] if res.get('is_error') else ''


def oshibka_zaprosa(tries: list[dict]) -> str | None:
    """Ошибка самого запроса, а не учётки (директор 23.12): две ПОСЛЕДНИЕ попытки подряд — прочий сбой с одним и тем же текстом ошибки, и это не временный сбой сервиса
    (перегрузка, 5xx, таймаут, сеть, лимит частоты). Тогда на API не идём — тот же запрос и там упадёт, а заплатим; честный отказ с этим текстом. Нет текста (пустой ответ) — не ошибка запроса."""
    if len(tries) < 2:
        return None
    a, b = tries[-2], tries[-1]
    if a.get('itog') != 'fail' or b.get('itog') != 'fail':
        return None
    norm = lambda s: re.sub(r'[0-9a-f]{8,}|\d+', '#', (s or '').lower()).strip()
    ta, tb = a.get('tekst') or '', b.get('tekst') or ''
    if not ta or norm(ta) != norm(tb) or VREMENNO_RX.search(ta):
        return None
    return tb


def prichina(p, oa) -> str:
    """Короткая причина неудачной попытки: текст ошибки результата или конец stderr (без запроса и ключей)."""
    parsed = oa.parse_stream(p.stdout)
    res = parsed['result'] or {}
    txt = str(res.get('result') or '') if res.get('is_error') else ''
    txt = txt or (p.stderr or '').strip()[-200:] or 'rc=%s без ответа' % p.returncode
    return ' '.join(txt.split())[:200]


def zapustit(acct: dict, args: list[str], rules: dict, env, run, **kw) -> tuple:
    """Запустить claude учётки; программы нет на месте — ждать и повторить. → (итог или None, сколько запусков не вышло, причина последнего). Любой вышедший запуск
    (успех, лимит, сбой самого claude) отдаётся сразу: повторяется только «не запустилась»."""
    povtorov, pauza = zapusk_porog(rules)
    why = None
    for i in range(povtorov + 1):
        if i:
            sleep(pauza)
        try:
            p = run(claude_cmd(acct, args, env), **kw)
        except OSError as e:                          # FileNotFoundError, PermissionError, ETXTBSY, Exec format error
            why = '%s: %s' % (type(e).__name__, e)
            continue
        if acct.get('host') and p.returncode in NE_NA_MESTE_RC and not (p.stdout or '').strip():
            why = 'rc=%s: %s' % (p.returncode, (p.stderr or '').strip()[-200:])
            continue
        return p, i, why
    return None, povtorov + 1, why


def ne_zapustilas(tries: list[dict]) -> str:
    """Причина по учёткам, где программа не запустилась ни разу."""
    return 'программа claude не запустилась: ' + '; '.join('%s — %s (запусков %d)' % (t['uchetka'], t['oshibka'], t['zapuskov']) for t in tries if t['itog'] == 'net_programmy')


def _ostalos(env, now: float | None = None) -> float | None:
    """Секунд до крайнего часа вызова (srok_vniz) | None — часа нет или модуль не лёг рядом (старый снимок): срок не ограничиваем, как до Z120."""
    try:
        import srok_vniz
    except ImportError:
        return None
    return srok_vniz.ostalos(env, now)


def run_claude(args: list[str], data: str | None, rules: dict | None = None, env=None, run=subprocess.run, now: float | None = None) -> tuple[int, str, str]:
    """Один вызов claude с перебором. → (rc, stdout, stderr). Лимит/ssh-обрыв/нет программы (после повторов) — следующая учётка; прочий сбой и успех — сразу потребителю.
    Запрос вызова в журнал не пишется."""
    import opus_agent as oa
    rules = rules or load_rules()
    env = os.environ if env is None else env
    rec = {'режим': 'вызов'}
    try:
        r = pick(rules, env, run, now)
    except NoAccount as e:
        rec['ошибка'] = str(e)
        journal(rec)
        return 1, json.dumps({'type': 'result', 'is_error': True, 'result': OTVET_NET_UCHETKI + ' — %s' % e}, ensure_ascii=False) + '\n', str(e)
    by = {a['name']: a for a in enabled(rules)}
    order = r['order']
    rec.update(порядок=order, запасы=r['zapasy'], пропущены=r['skipped'], без_запаса=r['blocked'])
    if r['blocked']:                                   # запаса нет нигде: честный отказ с причиной (потребитель, как и раньше, ждёт сброса)
        why = '; '.join('%s — %s' % (k, v) for k, v in r['skipped'].items())
        rec['итог'] = 'нет запаса'
        journal(rec)
        ev = {'type': 'uchetka', 'uchetka': None, 'zapasy': r['zapasy'], 'propushcheny': r['skipped'], 'popytki': []}
        return 1, json.dumps({'type': 'result', 'is_error': True, 'result': OTVET_NET_ZAPASA + ' (%s)' % why}, ensure_ascii=False) + '\n' + json.dumps(ev, ensure_ascii=False) + '\n', why
    tries, p, vzyata = [], None, None
    for name in order:
        a = by[name]
        if tries:                                      # срок вниз (Z120): прежняя учётка упала, а до крайнего часа вызова мало — следующую не начинаем, потребитель уходит на API
            left, need = _ostalos(env, now), float(rules.get('srok_min_uchetke_s') or 0)
            if left is not None and need and left < need:
                tries.append({'uchetka': name, 'itog': 'net_vremeni', 'prichina': 'осталось %d с до срока вызова, на чтение нужно не меньше %d с' % (left, need)})
                break
        q, mimo, why = zapustit(a, args, rules, env, run, input=data, capture_output=True, text=True, timeout=None, preexec_fn=_die_with_parent)
        if q is None:
            tries.append({'uchetka': name, 'itog': 'net_programmy', 'rc': None, 'zapuskov': mimo, 'oshibka': why, 'prichina': 'программа claude не запустилась'})
            continue
        p, vzyata = q, name
        kind = attempt_kind(a, p, oa)
        tries.append(dict({'uchetka': name, 'itog': kind, 'rc': p.returncode}, **({'ne_zapuskalas': mimo, 'oshibka': why} if mimo else {})))
        if kind != 'ok':
            tries[-1]['prichina'] = prichina(p, oa)
        if kind == 'fail':
            tries[-1]['tekst'] = tekst_oshibki(p, oa)
            if oshibka_zaprosa(tries):                 # две подряд — одно и то же не про учётку: дальше не перебираем (запрос виноват, а не учётки)
                break
        if kind == 'vhod':                             # вход просрочен: пометка до конца действия, тревога директору, сразу следующая учётка
            tries[-1]['trevoga'] = vhod_mark(name, rules, now)
        elif kind == 'platezh':                        # подписка не оплачена (23.12, algor): карантин сразу, тревога директору, следующая учётка
            tries[-1]['trevoga'] = karantin_mark(name, 'подписка не оплачена (past due)', rules, now, alarm=True)
        elif kind == 'ok':
            vhod_clear(name)
            karantin_clear(name)
            sboi_clear(name)
            for t in tries[:-1]:                       # ответила другая учётка → прочий сбой прежних — скорее их беда, а не запроса: запись сбоя; карантин — на втором за 10 мин и не последней живой
                if t['itog'] == 'fail':
                    t['karantin'] = karantin_po_sboju(t['uchetka'], t['prichina'], rules, now)
            break
    rec.update(выбрана=vzyata, попытки=tries)
    bad = [t for t in tries if t['itog'] != 'ok']
    zapros = None if any(t['itog'] == 'ok' for t in tries) else oshibka_zaprosa(tries)
    if zapros:
        rec['ошибка_запроса'] = zapros
    svodka = '; '.join('%s — %s' % (t['uchetka'], t.get('prichina') or t['itog']) for t in bad)       # какая учётка и почему пропущена: в stderr потребителю (его журнал) и в журнал выбора
    if bad:
        rec['пропущены_в_вызове'] = svodka
    if tries and tries[-1]['itog'] in ('vhod', 'platezh') and not any(t['itog'] == 'ok' for t in tries):   # дошли до конца списка, последняя тоже мёртвая: понятный отказ (как «учётки нет» — /try пойдёт на шлюз Vercel)
        vh = [t['uchetka'] for t in tries if t['itog'] == 'vhod']
        pl = [t['uchetka'] for t in tries if t['itog'] == 'platezh']
        why = '; '.join(x for x in ('вход просрочен у учёток: %s (нужен новый вход)' % ', '.join(vh) if vh else '', 'подписка не оплачена у учёток: %s' % ', '.join(pl) if pl else '') if x)
        rec['ошибка'] = why
        journal(rec)
        ev = {'type': 'uchetka', 'uchetka': None, 'zapasy': r['zapasy'], 'propushcheny': r['skipped'], 'popytki': tries}
        return 1, json.dumps({'type': 'result', 'is_error': True, 'result': OTVET_NET_UCHETKI + ' — ' + why}, ensure_ascii=False) + '\n' + json.dumps(ev, ensure_ascii=False) + '\n', why
    ev = {'type': 'uchetka', 'uchetka': vzyata, 'zapasy': r['zapasy'], 'propushcheny': r['skipped'], 'popytki': tries}
    if zapros:
        ev['zapros'] = zapros                          # признак для vse_otkazali: на API не идём
    if p is None:                                      # не запустилась нигде: отказ с причиной (без слов про лимит — это не он)
        why = ne_zapustilas(tries)
        rec['ошибка'] = why
        journal(rec)
        return 1, json.dumps({'type': 'result', 'is_error': True, 'result': why}, ensure_ascii=False) + '\n' + json.dumps(ev, ensure_ascii=False) + '\n', why
    journal(rec)
    out = p.stdout or ''
    err = p.stderr or ''
    if bad:                                            # потребитель кладёт stderr в свой журнал / текст отказа: видно, какие учётки пропущены и почему
        err = (err + ('' if err.endswith('\n') or not err else '\n') + 'uchetki: пропущены в этом вызове — %s; ответила: %s' % (svodka, vzyata if tries[-1]['itog'] == 'ok' else 'никто'))
    if zapros:
        err += ('' if err.endswith('\n') or not err else '\n') + 'uchetki: ошибка самого запроса, не учётки (две учётки подряд: %s) — на API не идём, честный отказ\n' % zapros
    return p.returncode, out + ('' if out.endswith('\n') or not out else '\n') + json.dumps(ev, ensure_ascii=False) + '\n', err


def run_plain(args: list[str], rules: dict | None = None, env=None, run=subprocess.run) -> tuple[int, str, str]:
    """Вызов без `-p` (`--version` и т. п.): лучшая учётка; перебор — только если у неё нет программы (после повторов). Модель не зовётся."""
    rules = rules or load_rules()
    r = pick(rules, env, run)
    by = {a['name']: a for a in enabled(rules)}
    tries = []
    for name in [r['best']['name']] + [n for n in r['order'] if n != r['best']['name']]:
        p, mimo, why = zapustit(by[name], args, rules, env, run, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        if mimo:
            tries.append({'uchetka': name, 'itog': 'net_programmy' if p is None else 'ok', 'zapuskov' if p is None else 'ne_zapuskalas': mimo, 'oshibka': why})
        if p is not None:
            if tries:
                journal({'режим': 'запуск', 'выбрана': name, 'попытки': tries})
            return p.returncode, p.stdout or '', p.stderr or ''
    why = ne_zapustilas(tries)
    journal({'режим': 'запуск', 'выбрана': None, 'попытки': tries, 'ошибка': why})
    return 1, '', why


# ── журнал ─────────────────────────────────────────────────────────────────────────────────────────────────

def journal(rec: dict) -> None:
    """Строка журнала выбора. Сбой записи не мешает вызову (пишем в stderr)."""
    path = os.path.expanduser(os.environ.get('UCHETKI_LOG') or LOG_DEFAULT)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(rec, t=time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())), ensure_ascii=False) + '\n')
    except OSError as e:
        sys.stderr.write('uchetki: журнал не записан: %s\n' % e)


# ── точки входа ────────────────────────────────────────────────────────────────────────────────────────────

def otvet_net_uchetki(out: str) -> str | None:
    """Ответ `run_claude` — «учётки нет» (не ответила ни одна / у всех нет запаса)? → текст причины из ответа, иначе None."""
    try:
        res = str(json.loads(out.split('\n', 1)[0]).get('result') or '')
    except (ValueError, AttributeError):
        return None
    return res if res.startswith((OTVET_NET_UCHETKI, OTVET_NET_ZAPASA)) else None


def vse_otkazali(out: str) -> str | None:
    """Ответ `run_claude`: перебор был (в строке `uchetka` есть попытки) и НИ ОДНА учётка не ответила (оплата, вход, лимит, ssh, нет программы, прочий сбой) → сводка «учётка — причина»;
    иначе None. По ней задание /try уходит на API сразу (владелец TG 4848: при ЛЮБОЙ ошибке подписочных учёток — API, не ждать)."""
    for ln in out.splitlines():
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get('type') == 'uchetka':
            if ev.get('zapros'):                       # ошибка самого запроса (две учётки подряд одно и то же): API не поможет, платить нельзя
                return None
            tr = [t for t in (ev.get('popytki') or []) if isinstance(t, dict)]
            if tr and not any(t.get('itog') == 'ok' for t in tr):
                return '; '.join('%s — %s' % (t.get('uchetka'), t.get('prichina') or t.get('itog')) for t in tr)
    return None


PEREHOD_ITOG = 'нет учётки — шлюз Vercel'                         # итог в журнале выбора: вызов ушёл на API (и по вызову, и на старте задания)


def perehodov_za_sutki(now: float | None = None) -> int:
    """Сколько раз за текущие сутки (UTC) вызов ушёл на API: строки журнала выбора с итогом `PEREHOD_ITOG` и сегодняшней датой. Читаем хвост (до 4 МБ); нет журнала — 0.
    Расход смотрят по этому числу и по суточной ленте трат API (`TRIAL_API_DIR`); в строке «ушло на API» оно стоит рядом с причиной (р3, приёмка z87, 23.12)."""
    day = time.strftime('%Y-%m-%d', time.gmtime(time.time() if now is None else now))
    path = os.path.expanduser(os.environ.get('UCHETKI_LOG') or LOG_DEFAULT)
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 4_000_000))
            raw = f.read().decode('utf-8', 'replace')
    except OSError:
        return 0
    return sum(1 for ln in raw.splitlines() if PEREHOD_ITOG in ln and ('"t": "%s ' % day) in ln)


def perehod_na_api(argv: list[str], data: str, why: str) -> int:
    """Учётки нет — тот же вызов через шлюз Vercel (`api_opus`), строка в журнал выбора, сообщение владельцу в Telegram (не чаще раза в час). На подписку — со следующего вызова,
    как только учётка освободится: решение берётся на каждый вызов, ничего не запоминается."""
    import api_opus
    potolok = api_opus.potolok_perehodov(why)                          # не больше N переходов на API на одно задание: сверх — честный отказ, не платим
    if potolok:
        journal({'режим': 'вызов', 'итог': 'отказ: потолок API на задание', 'ошибка': potolok[2]})
        sys.stderr.write('uchetki: %s\n' % potolok[2])
        return api_opus.otdat(*potolok)
    journal({'режим': 'вызов', 'итог': PEREHOD_ITOG, 'ошибка': why})
    sys.stderr.write('uchetki: ушло на API: %s (вызовов на API за сутки: %d)\n' % (why, perehodov_za_sutki()))                    # строка в журнал воркера/раннера: куда ушло и почему (владелец TG 4848)
    api_opus.soobshchit_perehod(why)
    return api_opus.otdat(*api_opus.vyzov(argv, data, perehod=True))


def _itog_podpiski(rc: int, out: str) -> dict:
    """Итог вызова по подписке для общего учёта: {ok, errorCode, requestSent, tokensIn, tokensOut}. Денег по подписке нет — usd не шлём."""
    import read_errors
    res, acc = None, None
    for ln in out.splitlines():
        try:
            j = json.loads(ln)
        except ValueError:
            continue
        if isinstance(j, dict) and j.get('type') == 'result':
            res = j
        elif isinstance(j, dict) and j.get('type') == 'uchetka' and isinstance(j.get('uchetka'), str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,40}', j['uchetka']):
            acc = j['uchetka']                          # какая из наших подписок ответила (имя из rules/uchetki.json, не ключ) — для владельца в «Админ → Загрузки» (Z177-n82)
    if otvet_net_uchetki(out):                          # ни одна учётка не взята: запроса к модели не было
        return {'ok': False, 'errorCode': 'sub_no_account', 'requestSent': False}
    otkaz = vse_otkazali(out)
    if otkaz:                                           # перебор был и никто не ответил: код — по тексту причин (лимит окна/недели → sub_limit)
        return {'ok': False, 'errorCode': read_errors.classify({'via': 'subscription', 'text': otkaz})['code'], 'requestSent': True}
    ok = rc == 0 and isinstance(res, dict) and not res.get('is_error')
    if ok:
        u = res.get('usage') or {}
        return {'ok': True, 'tokensIn': int(u.get('input_tokens') or 0), 'tokensOut': int(u.get('output_tokens') or 0), 'requestSent': True, **({'account': acc} if acc else {})}
    return {'ok': False, 'errorCode': read_errors.classify({'via': 'subscription', 'text': str((res or {}).get('result') or '')[:300]})['code'], 'requestSent': True}


def vyzov_s_uchetom(argv: list[str], data: str, env=None, uchet=None) -> tuple[int, str, str]:
    """`run_claude` + запись вызова по ПОДПИСКЕ в общий учёт сервера (`read_calls`, path=subscription): расход чтений виден «подписка или API» (Z195-Э4, итоги ЭТАЖИ-ТЕСТ1).
    Учёт не настроен (экзамены, мерки) — как раньше. Сервер учёта недоступен или не принял запись — чтение ИДЁТ (подписка бесплатна, останавливать нечем), без записи; в отличие от API.
    Номер записи этого вызова — `VYZOV_ID` (тот же `read_calls.id`: журнал выбора учёток может ссылаться на него одним полем)."""
    global VYZOV_ID
    import uuid
    import api_opus
    import read_errors
    import vyzovy_uchet as VU
    env = os.environ if env is None else env
    uchet = VU.iz_okruzheniya(env) if uchet is None else uchet
    cid = None
    if uchet is not None and api_opus.KONTROL not in data:     # контрольный вызов (preflight) — не чтение листа, не пишем
        c = uuid.uuid4().hex
        try:
            if uchet.open(VU.telo_otkrytiya(env, c, data, 'subscription')).get('ok'):
                cid = c
            else:
                sys.stderr.write('uchetki: сервер учёта не принял запись вызова подписки, чтение идёт без записи\n')
        except VU.UchetNedostupen as e:
            sys.stderr.write('uchetki: учёт вызовов недоступен (open), чтение идёт без записи: %s\n' % e)
    if cid is None:
        return run_claude(argv, data)
    VYZOV_ID = cid
    api_opus._uchet_op(uchet, 'event', cid, 'request_sent')
    try:
        rc, out, err = run_claude(argv, data)
    except BaseException as e:                         # вызов не вернулся (нет учётки, обрыв): запись закрываем, ошибку отдаём дальше
        net = isinstance(e, NoAccount)
        api_opus._uchet_op(uchet, 'close', cid, ok=False, requestSent=not net,
                           errorCode='sub_no_account' if net else read_errors.classify({'via': 'subscription', 'text': type(e).__name__})['code'])
        raise
    api_opus._uchet_op(uchet, 'close', cid, **_itog_podpiski(rc, out))
    return rc, out, err


VYZOV_ID: str | None = None                            # номер последней записи вызова подписки в общем учёте (`read_calls.id`)


def main_claude(argv: list[str]) -> int:
    """`uchetki_claude.py <ключи claude>` — вместо claude. Вход (JSON сообщения) — со stdin, ответ — в stdout (+ строка `uchetka`).
    Задание /try, у которого учётки нет (не ответила ни одна / нет запаса), идёт по API Vercel само (`api_opus.mozhno_bez_uchetok`)."""
    import api_opus
    if api_opus.beret_na_sebya(argv):      # задание /try помечено рубильником «api» — вместо подписки шлюз Vercel (владелец TG 3100/3104)
        return api_opus.main_claude(argv)
    data = None
    try:
        if '-p' in argv:
            data = sys.stdin.buffer.read().decode('utf-8')
            rc, out, err = vyzov_s_uchetom(argv, data)      # Z195-Э4: тот же вызов + запись в общий учёт (path=subscription)
            why = otvet_net_uchetki(out) or vse_otkazali(out)       # rc не смотрим: пустой ответ с rc=0 — тоже отказ учётки
            if why and api_opus.mozhno_bez_uchetok(argv):
                return perehod_na_api(argv, data, why)
        else:
            rc, out, err = run_plain(argv)
    except NoAccount as e:
        if data is not None and api_opus.mozhno_bez_uchetok(argv):
            return perehod_na_api(argv, data, str(e))
        sys.stderr.write('uchetki: %s\n' % e)
        return 2
    sys.stdout.buffer.write(out.encode('utf-8'))
    sys.stdout.buffer.flush()
    sys.stderr.buffer.write(err.encode('utf-8', 'replace'))
    return rc


def main_limit(argv: list[str]) -> int:
    """`uchetki_limit.py --chisla` — вместо limit-tekst: «п5 сброс5 п7 сброс7» лучшей учётки."""
    if argv and argv[0] == '--chisla':
        import api_opus
        if api_opus.v_zadanii_api():       # путь по API: окна подписки ни при чём
            print(0, 0, 0, 0)
            return 0
        try:
            print(*best_numbers())
        except ValueError as e:
            sys.stderr.write('uchetki: %s\n' % e)
            return 2
        return 0
    return main_tablica()


def hm(ts: int) -> str:
    return time.strftime('%d.%m %H:%M', time.gmtime(ts)) if ts else '—'


def main_tablica() -> int:
    rules = load_rules()
    try:
        r = pick(rules)
    except NoAccount as e:
        print('нет ответивших учёток: %s' % e)
        return 2
    th = thresholds(rules)
    print('пороги: 5 ч < %d %%, неделя < %d %% · сперва те, у кого 5 ч < %d %% и неделя < %d %%' % th)
    for s in r['states']:
        mark = '→ ' if s['name'] == r['best']['name'] else '  '
        if s['ok']:
            print('%s%-9s 5 ч %3d %% (сброс %s UTC) · неделя %3d %% (сброс %s UTC)%s' % (mark, s['name'], s['p5'], hm(s['nums'][1]), s['p7'], hm(s['nums'][3]),
                                                                                 ' · пропущена: ' + r['skipped'][s['name']] if s['name'] in r['skipped'] else ''))
        else:
            print('%s%-9s НЕ ОТВЕТИЛА: %s' % (mark, s['name'], s['error']))
    print('порядок: %s%s' % (' → '.join(r['order']) or '—', ' (запаса нет нигде — лучшая по ближайшему сбросу)' if r['blocked'] else ''))
    return 0


def main_proverka() -> int:
    """Доступ к каждой учётке (и выключенной): ssh, счётчик, программа и нужные ей ключи. Модель не зовётся."""
    rules = load_rules()
    for a in rules['uchetki']:
        row = {'name': a['name'], 'enabled': a.get('enabled', True)}
        try:
            row['schetchik'] = list(read_numbers(a))
        except ValueError as e:
            row['schetchik'] = 'НЕТ: %s' % e
        for key, args in (('versiya', ['--version']), ('help', ['--help'])):
            try:
                p = subprocess.run(claude_cmd(a, args), capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
                row[key] = (p.stdout or '').strip() if key == 'versiya' else p.stdout or ''
                if p.returncode != 0:
                    row[key] = 'НЕТ: rc=%s %s' % (p.returncode, (p.stderr or '')[:80])
            except (OSError, subprocess.SubprocessError) as e:
                row[key] = 'НЕТ: %s' % e
        h = row.pop('help')
        row['klyuchi'] = 'все есть' if not h.startswith('НЕТ') and all(f in h for f in NEED_FLAGS) else 'НЕТ: ' + (h if h.startswith('НЕТ') else ', '.join(f for f in NEED_FLAGS if f not in h))
        print(json.dumps(row, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    sys.exit(main_proverka() if mode == '--proverka' else main_tablica() if mode in ('--tablica', '') else main_limit(sys.argv[1:]))
