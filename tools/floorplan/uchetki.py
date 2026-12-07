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

ВЫБОР. Счётчики (и свободная память машины — тем же ssh) опрашиваются параллельно, с таймаутом; не ответила — пропущена с причиной. Сброс окна уже прошёл — процент считается 0.
ПОРОГИ (совет 278; числа — `rules/uchetki.json`, функция `porog_dlya`): окно 5 ч — `porog.pyat_chasov` (90) и тормозит ТОЛЬКО свою учётку; неделя — `porog.nedelya` (97) или своё `nedelya` учётки,
а у машины с директором, советником или ботом (роли — `roli.tsv`) — не выше 100 − ρ × часы до сброса (`rezerv_rolej`). env `UCHETKI_FIVE_MAX` / `UCHETKI_WEEK_MAX` — только аварийный рычаг.
Из открытых первая — у кого меньше % 5 часов, потом неделя, потом порядок в файле.
ЗАКРЫТИЕ. Упала по лимиту посреди вызова — `zakryta_do` (сброс окна + 60 с) в `~/remlab-logs/uchetki/sostoyanie.json`; потом открывается сама. «overloaded» / 429 — потолок потоков учётки пополам.
ПОТОКИ (`potokov`): min(max_na_uchetku, ⌊(MemAvailable − запас) / gb_na_potok⌋) по памяти машины учётки. Место потока — `flock` на `sloty/<учётка>.<i>.lock` (между процессами); пачка оставляет одно
место лучшей учётки сайту. Нет свободного места — ждём и выбираем заново, не отказ.
ОШИБКА директору — одна, без повторов: все закрыты и ближайшее открытие дальше 5 ч, или не отвечает ни один счётчик. Все в паузе окна — строка журнала, не ошибка.
Нет ни одной открытой — «лучшей» отдаётся учётка с ближайшим открытием; потребитель паузится до него. Не ответила НИ ОДНА — отказ с причиной (счётчик обязателен).

Журнал выбора: `~/remlab-logs/uchetki/zhurnal.jsonl` (env `UCHETKI_LOG`) — время, режим, выбранная, порядок, запасы всех, причины пропусков, попытки. Ключей, токенов, аргументов вызова и текста запроса там нет.
Модель не зовётся нигде, кроме самого вызова claude потребителем (`--proverka` — только ssh, счётчик и `claude --version/--help`).

  python tools/floorplan/uchetki.py --tablica      # запасы всех учёток и кто выбран
  python tools/floorplan/uchetki.py --proverka     # доступ к каждой учётке: ssh, счётчик, программа и её ключи
  python tools/floorplan/uchetki.py --potoki       # сколько потоков пачке сейчас (JSON); звать перед каждым куском
"""
from __future__ import annotations

import concurrent.futures as cf
import fcntl
import json
import math
import os
import re
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_DEFAULT = os.path.join(HERE, 'rules', 'uchetki.json')
LOG_DEFAULT = '~/remlab-logs/uchetki/zhurnal.jsonl'
SOSTOYANIE_DEFAULT = '~/remlab-logs/uchetki/sostoyanie.json'      # zakryta_do, урезанный потолок потоков, что уже сказано директору; env UCHETKI_SOSTOYANIE
SLOTY_DEFAULT = '~/remlab-logs/uchetki/sloty'                     # места потоков (flock); env UCHETKI_SLOTY
# запасные значения; рабочие числа и «почему» — rules/uchetki.json. Разделы pamyat / rezerv_rolej / direktor ДЕЙСТВУЮТ, только если есть в файле правил
OBSHCHIE_DEFAULT = (90, 97)                                      # 5 ч, неделя
REZERV_DEFAULT = {'rho': 0.5, 'potolok': 97, 'roli_fajl': '~/.local/state/limity/roli.tsv', 'kritichnye': ['директор', 'советник', 'бот']}
PAMYAT_DEFAULT = {'gb_na_potok': 0.5, 'zapas_rol': 1.0, 'zapas': 0.5, 'max_na_uchetku': 8, 'zhdat_mesta_s': 120, 'shag_mesta_s': 20}
POSLE_SBROSA_S = 60                                               # запас после сброса окна
PEREGRUZ_NA_S = 3600                                              # на сколько урезается потолок потоков после «overloaded» / 429
OSHIBKA_POSLE_S = 5 * 3600                                        # ближайшее открытие дальше — это встали по неделе, а не пауза окна
PEREGRUZ_RX = re.compile(r'(overloaded|\b429\b)', re.I)
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=30', '-o', 'ServerAliveCountMax=6']
TRANSPORT_RC = 255                                   # ssh не дошёл до машины
NE_NA_MESTE_RC = (126, 127)                          # по ssh: программу на той стороне не запустить / не нашли (так же, как OSError здесь)
ZAPUSK_DEFAULT = {'povtorov': 3, 'pauza_s': 5}       # повтор запуска пропавшей программы; рабочие числа и «почему» — rules/uchetki.json#zapusk
# Длинный текст ошибки: начало и КОНЕЦ (тип исключения Python — в последней строке). Всего не длиннее ~1900 знаков: сервер /try берёт первые 2000 знаков `detail` (worker.py)
GOLOVA_ZNAKOV, KONEC_ZNAKOV = 300, 1500
ZAPAS_ZNAKOV = 100                                   # не длиннее начала+конца на столько — не резать: уже укороченный текст с приставкой потребителя второй раз не режется
sleep = time.sleep                                   # подменяется в тестах
NEED_FLAGS = ('--tools', '--effort', '--setting-sources', '--strict-mcp-config', '--no-session-persistence', '--system-prompt', '--input-format', '--output-format')


class NoAccount(Exception):
    """Ни одна учётка не ответила / нет включённых: причина — в тексте."""


def hvost(s) -> str:
    """Текст ошибки без потери конца: слишком длинный — начало, пометка о пропуске, конец; иначе как есть. Один источник для opus_agent и try_etazhi."""
    s = str(s or '')
    if len(s) <= GOLOVA_ZNAKOV + KONEC_ZNAKOV + ZAPAS_ZNAKOV:
        return s
    return '%s\n…[пропущено %d знаков]…\n%s' % (s[:GOLOVA_ZNAKOV], len(s) - GOLOVA_ZNAKOV - KONEC_ZNAKOV, s[-KONEC_ZNAKOV:])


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
    for key, name, dflt in (('pyat_chasov', 'UCHETKI_FIVE_MAX', 100), ('nedelya', 'UCHETKI_WEEK_MAX', 100), ('predpochtenie_pyat_chasov', None, 100), ('predpochtenie_nedelya', None, 100)):
        v = (env.get(name) if name else None) or p.get(key, dflt)
        try:
            v = int(v)
            if not 1 <= v <= 100:
                raise ValueError(v)
        except (TypeError, ValueError):
            raise NoAccount('порог «%s» = %r — ждали целое 1…100' % (name or key, v))
        out.append(v)
    return tuple(out)  # type: ignore[return-value]


# ── пороги одной учётки (один источник для всех потребителей) ──────────────────────────────────────────────

def obshchie_porogi(rules: dict | None = None, env=None) -> tuple[int, int]:
    """(5 ч, неделя) из файла правил без поправок на учётку; env UCHETKI_FIVE_MAX / UCHETKI_WEEK_MAX — аварийный рычаг. Файла правил нет — OBSHCHIE_DEFAULT."""
    try:
        rules = rules or load_rules()
    except NoAccount:
        return OBSHCHIE_DEFAULT
    return thresholds(rules, env)[:2]


def roli(rules: dict) -> dict:
    """{машина: {роли}} из `roli.tsv` (правит директор). Раздела `rezerv_rolej` нет или файл не читается — пусто."""
    r = rules.get('rezerv_rolej')
    if not r:
        return {}
    put = os.path.expanduser(os.environ.get('UCHETKI_ROLI') or r.get('roli_fajl') or REZERV_DEFAULT['roli_fajl'])
    out = {}
    try:
        with open(put, encoding='utf-8') as f:
            for ln in f:
                p = ln.split(None, 1)
                if len(p) == 2 and not p[0].startswith('#'):
                    out[p[0]] = {x.strip() for x in p[1].split(',') if x.strip()}
    except OSError as e:
        journal({'режим': 'роли', 'ошибка': 'не прочитаны: %s' % e})
    return out


def kritichnaya(imya: str, rules: dict, vse_roli: dict | None = None) -> bool:
    r = dict(REZERV_DEFAULT, **(rules.get('rezerv_rolej') or {}))
    vse_roli = roli(rules) if vse_roli is None else vse_roli
    return bool(vse_roli.get(imya, set()) & set(r['kritichnye']))


def porog_dlya(imya: str | None = None, rules: dict | None = None, env=None, now: float | None = None, sbros7: int | None = None, vse_roli: dict | None = None) -> tuple[int, int]:
    """(порог 5 ч, порог недели) учётки `imya`; без имени — общие. Неделя: своё `nedelya` учётки или общее; у машины с директором/советником/ботом — не выше min(потолок, 100 − ρ × часы
    до сброса недели `sbros7`). env `UCHETKI_WEEK_MAX` — аварийный рычаг: важнее и своего числа, и резерва."""
    env = os.environ if env is None else env
    if imya is None:
        return obshchie_porogi(rules, env)
    rules = rules or load_rules()
    pyat, nedelya = thresholds(rules, env)[:2]
    if env.get('UCHETKI_WEEK_MAX'):
        return pyat, nedelya
    a = next((x for x in rules['uchetki'] if x['name'] == imya), {})
    nedelya = int(a.get('nedelya') or nedelya)
    if sbros7 and rules.get('rezerv_rolej') and kritichnaya(imya, rules, vse_roli):
        r = dict(REZERV_DEFAULT, **rules['rezerv_rolej'])
        chasov = max(0.0, (sbros7 - (time.time() if now is None else now)) / 3600.0)
        nedelya = min(nedelya, int(r['potolok']), int(math.floor(100 - float(r['rho']) * chasov)))
    return pyat, nedelya


def otkroetsya_po_nedele(imya: str, p7: int, sbros7: int, rules: dict, now: float, vse_roli: dict) -> float:
    """когда учётка, закрытая по неделе, откроется: сброс недели; с резервом ролей — раньше, когда порог 100 − ρ × часы поднимется выше расхода."""
    if rules.get('rezerv_rolej') and kritichnaya(imya, rules, vse_roli):
        r = dict(REZERV_DEFAULT, **rules['rezerv_rolej'])
        if p7 < int(r['potolok']) and float(r['rho']) > 0:
            return min(float(sbros7), max(now, sbros7 - (99 - p7) / float(r['rho']) * 3600.0))
    return float(sbros7)


# ── состояние между процессами: «закрыта до», урезанный потолок, что уже сказано ──────────────────────────

def s_pamyatyu(rules: dict) -> bool:
    """действуют ли потоки по памяти, места и «закрыта до» (раздел `pamyat` в файле правил)."""
    return isinstance(rules.get('pamyat'), dict)


def put_sostoyaniya() -> str:
    return os.path.expanduser(os.environ.get('UCHETKI_SOSTOYANIE') or SOSTOYANIE_DEFAULT)


def sostoyanie() -> dict:
    try:
        with open(put_sostoyaniya(), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def pravit_sostoyanie(fn) -> None:
    """изменить файл состояния под замком (его пишут несколько процессов); сбой записи вызову не мешает."""
    put = put_sostoyaniya()
    try:
        os.makedirs(os.path.dirname(put), exist_ok=True)
        with open(put + '.lock', 'a') as zamok:
            fcntl.flock(zamok, fcntl.LOCK_EX)
            d = sostoyanie()
            fn(d)
            with open(put + '.tmp', 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(put + '.tmp', put)
    except OSError as e:
        sys.stderr.write('uchetki: состояние не записано: %s\n' % e)


def zakryt(imya: str, do: float, prichina: str) -> None:
    pravit_sostoyanie(lambda d: d.setdefault('zakryta_do', {}).__setitem__(imya, {'do': int(do), 'prichina': prichina[:200]}))


def zakryta_do(now: float) -> dict:
    """{учётка: до какого времени закрыта} — только ещё действующие записи."""
    return {k: v['do'] for k, v in (sostoyanie().get('zakryta_do') or {}).items() if isinstance(v, dict) and v.get('do', 0) > now}


def potokov(imya: str, rules: dict | None = None, mem_gb: float | None = None, now: float | None = None, vse_roli: dict | None = None) -> int:
    """сколько одновременных вызовов тянет машина учётки СЕЙЧАС по свободной памяти. Память неизвестна — 1. Открыта ли учётка, решает `decide` (закрытой потоки не выдаются)."""
    rules = rules or load_rules()
    p = dict(PAMYAT_DEFAULT, **(rules.get('pamyat') or {}))
    now = time.time() if now is None else now
    if mem_gb is None:
        n = 1
    else:
        zapas = p['zapas_rol'] if kritichnaya(imya, rules, vse_roli) else p['zapas']
        n = int(max(0.0, mem_gb - float(zapas)) / float(p['gb_na_potok']))
    n = min(n, int(p['max_na_uchetku']))
    urezan = (sostoyanie().get('potolok') or {}).get(imya)
    if urezan and urezan.get('do', 0) > now:
        n = min(n, int(urezan['n']))
    return n


def urezat_potolok(imya: str, bylo: int, now: float) -> None:
    pravit_sostoyanie(lambda d: d.setdefault('potolok', {}).__setitem__(imya, {'n': max(1, bylo // 2), 'do': int(now + PEREGRUZ_NA_S)}))


def vzyat_mesto(imya: str, n: int, potrebitel: str = 'pachka', luchshaya: bool = False):
    """свободное место потока учётки → открытый файл с замком (закрыть = освободить) или None. Сайт берёт с конца; пачка на лучшей учётке последнее место не занимает
    (если мест всего одно — занимает: иначе пачка встала бы совсем)."""
    if n <= 0:
        return None
    papka = os.path.expanduser(os.environ.get('UCHETKI_SLOTY') or SLOTY_DEFAULT)
    os.makedirs(papka, exist_ok=True)
    nomera = range(n - 1, -1, -1) if potrebitel == 'sayt' else range(n - 1 if luchshaya and n > 1 else n)
    for i in nomera:
        f = open(os.path.join(papka, '%s.%d.lock' % (imya, i)), 'a')
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            f.close()
    return None


def zhdat_mesta_s(rules: dict | None = None) -> int:
    """сколько вызов сам ждёт свободного места (на это же время потребитель удлиняет свой таймаут)."""
    try:
        rules = rules or load_rules()
    except NoAccount:
        return 0
    return int(dict(PAMYAT_DEFAULT, **rules['pamyat'])['zhdat_mesta_s']) if s_pamyatyu(rules) else 0


# ── счётчики ───────────────────────────────────────────────────────────────────────────────────────────────

def limit_cmd(acct: dict, pamyat: bool = False) -> list[str]:
    if acct.get('host'):                                  # память — тем же ssh, что и счётчик (совет 278 §3); счётчик последним: код возврата — его
        pre = 'grep MemAvailable /proc/meminfo; ' if pamyat else ''
        return SSH + [acct['host'], pre + shlex.quote(acct['limit']) + ' --chisla']
    return [os.path.expanduser(acct['limit']), '--chisla']


def mem_zdes() -> float | None:
    try:
        with open(os.environ.get('UCHETKI_MEMINFO') or '/proc/meminfo', encoding='utf-8') as f:
            for ln in f:
                if ln.startswith('MemAvailable:'):
                    return int(ln.split()[1]) / 1048576.0
    except (OSError, ValueError, IndexError):
        pass
    return None


def read_state(acct: dict, run=subprocess.run, timeout: int = 25, pamyat: bool = False) -> tuple[tuple, float | None]:
    """`limit-tekst --chisla` учётки (и свободная память её машины, ГБ) → ((п5, сброс5, п7, сброс7), память | None). Не ответила/мусор — ValueError с причиной."""
    try:
        p = run(limit_cmd(acct, pamyat), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ValueError('счётчик не ответил за %d с' % timeout)
    except OSError as e:
        raise ValueError('счётчик не запустился: %s' % e)
    mem, ostalnoe = None, []
    for ln in (p.stdout or '').splitlines():
        if ln.startswith('MemAvailable:'):
            try:
                mem = int(ln.split()[1]) / 1048576.0
            except (ValueError, IndexError):
                pass
        else:
            ostalnoe.append(ln)
    try:
        a = [int(x) for x in ' '.join(ostalnoe).split()]
        if p.returncode != 0 or len(a) != 4:
            raise ValueError
    except ValueError:
        raise ValueError('счётчик ответил не «п5 сброс5 п7 сброс7» (rc=%s): %r %r' % (p.returncode, (p.stdout or '')[:60], (p.stderr or '')[:80]))
    if pamyat and not acct.get('host'):
        mem = mem_zdes()
    return tuple(a), mem


def read_numbers(acct: dict, run=subprocess.run, timeout: int = 25) -> tuple[int, int, int, int]:
    """только числа лимита."""
    return read_state(acct, run, timeout)[0]


def survey(rules: dict, run=subprocess.run, now: float | None = None) -> list[dict]:
    """Опрос всех включённых учёток параллельно. → [{'name','ok','nums','p5','p7','error'}] в порядке файла. p5/p7 — с учётом прошедшего сброса (окно сбросилось — 0)."""
    now = time.time() if now is None else now
    accts = enabled(rules)
    tmo = int(rules.get('tajmaut_schetchika_s') or 25)

    def one(a):
        s = {'name': a['name'], 'ok': False, 'nums': None, 'p5': None, 'p7': None, 'mem_gb': None, 'error': None}
        try:
            n, s['mem_gb'] = read_state(a, run, tmo, s_pamyatyu(rules))
        except ValueError as e:
            s['error'] = str(e)
            return s
        s.update(ok=True, nums=n, p5=0 if n[1] <= now else n[0], p7=0 if n[3] <= now else n[2])
        return s
    if not accts:
        return []
    with cf.ThreadPoolExecutor(max_workers=len(accts)) as ex:
        return list(ex.map(one, accts))


def decide(states: list[dict], th: tuple[int, int, int, int], now: float | None = None, rules: dict | None = None, env=None) -> tuple[list[str], dict]:
    """→ (порядок открытых учёток, {имя: причина пропуска}). Открытая: ответила, 5 ч ниже порога, неделя ниже СВОЕГО порога (`porog_dlya`, если даны правила), не «закрыта до».
    Порядок: сперва те, что ниже предпочтения, потом остальные; внутри — 5 ч, неделя, место в файле. Закрытым проставляет `otkroetsya` и `po_chemu` ('okno' | 'nedelya')."""
    five_max, week_max, soft5, soft7 = th
    now = time.time() if now is None else now
    env = os.environ if env is None else env
    vse_roli = roli(rules) if rules else {}
    zakr = zakryta_do(now) if rules and s_pamyatyu(rules) else {}
    cand, skipped = [], {}
    for i, s in enumerate(states):
        if not s['ok']:
            skipped[s['name']] = s['error']
            continue
        week = porog_dlya(s['name'], rules, env, now, s['nums'][3], vse_roli)[1] if rules else week_max
        po5 = s['p5'] >= five_max
        po7 = s['p7'] >= week
        zd = zakr.get(s['name'], 0)
        if not (po5 or po7 or zd):
            cand.append((((s['p5'] >= soft5) or (s['p7'] >= soft7), s['p5'], s['p7'], i), s['name']))
            continue
        skipped[s['name']] = ('5 часов %d %% ≥ %d %%' % (s['p5'], five_max) if po5 else
                              'неделя %d %% ≥ %d %%' % (s['p7'], week) if po7 else 'закрыта после лимита до %s UTC' % hm(zd))
        t7 = otkroetsya_po_nedele(s['name'], s['p7'], s['nums'][3], rules, now, vse_roli) if po7 and rules else (s['nums'][3] if po7 else 0)
        s['otkroetsya'] = max(s['nums'][1] if po5 else 0, t7, zd)
        s['po_chemu'] = 'nedelya' if po7 else 'okno'
    cand.sort()
    return [n for _, n in cand], skipped


def zapasy(states: list[dict]) -> dict:
    return {s['name']: ({'p5': s['p5'], 'p7': s['p7'], 'sbros5': s['nums'][1], 'sbros7': s['nums'][3]} if s['ok'] else {'oshibka': s['error']}) for s in states}


def blocked_best(states: list[dict], th: tuple[int, int, int, int]) -> dict:
    """Открытых нет: лучшая из ответивших — та, что откроется раньше (потребитель паузится до этого)."""
    ok = [s for s in states if s['ok']]
    if not ok:
        raise NoAccount('ни одна учётка не ответила: ' + '; '.join('%s — %s' % (s['name'], s['error']) for s in states))
    return min(ok, key=lambda s: s.get('otkroetsya', 0))


def pick(rules: dict | None = None, env=None, run=subprocess.run, now: float | None = None) -> dict:
    """Выбор перед вызовом. → {'order': [открытые], 'best': состояние лучшей, 'skipped', 'zapasy', 'states', 'blocked': bool, 'potoki': {имя: мест} | None}. Нет ответивших — NoAccount."""
    rules = rules or load_rules()
    now = time.time() if now is None else now
    th = thresholds(rules, env)
    states = survey(rules, run, now)
    if not states:
        raise NoAccount('в файле правил нет включённых учёток')
    order, skipped = decide(states, th, now, rules, env)
    blocked = not order
    best = blocked_best(states, th) if blocked else next(s for s in states if s['name'] == order[0])
    potoki = None
    if s_pamyatyu(rules):
        vse_roli = roli(rules)
        potoki = {s['name']: potokov(s['name'], rules, s['mem_gb'], now, vse_roli) for s in states if s['name'] in order}
    return {'order': order, 'best': best, 'skipped': skipped, 'zapasy': zapasy(states), 'states': states, 'blocked': blocked, 'potoki': potoki}


def chisla_dlya_vorot(r: dict, rules: dict, env=None) -> tuple[int, int, int, int]:
    """(п5, сброс5, п7, сброс7) лучшей учётки для стражей потребителей. Открытых нет — окно, из-за которого она закрыта, не ниже общего порога (иначе страж пропустил бы учётку,
    закрытую резервом ролей или «закрыта до»: показываем 100 %), а время сброса — когда она откроется."""
    b = r['best']
    p5, r5, p7, r7 = b['nums']
    if r['blocked']:
        five, week = obshchie_porogi(rules, env)
        do = int(b.get('otkroetsya') or 0)
        if b.get('po_chemu') == 'nedelya':
            p7, r7 = (p7 if p7 >= week else 100), do or r7
        else:
            p5, r5 = (p5 if p5 >= five else 100), do or r5
    return p5, r5, p7, r7


# ── ошибка директору: одна, без повторов ───────────────────────────────────────────────────────────────────

def soobshchit(rules: dict, tekst: str, run=subprocess.run) -> bool:
    """строка в окно директора (`direktor` в файле правил: host + окно tmux). Нет раздела — не шлём. В тестах настоящая отправка запрещена."""
    d = rules.get('direktor')
    if not d or (run is subprocess.run and os.environ.get('PYTEST_CURRENT_TEST')):
        return False
    okno = shlex.quote(d['okno'])
    cmd = 'tmux load-buffer -b uchetki - && tmux paste-buffer -d -b uchetki -t %s && sleep 1 && tmux send-keys -t %s Enter' % (okno, okno)
    try:
        return run(SSH + [d['host'], cmd], input=tekst, capture_output=True, text=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def prostoj(r: dict | None, oshibka: str | None, rules: dict, run=subprocess.run, now: float | None = None) -> None:
    """встали ли чтения по-настоящему: не ответил ни один счётчик, или открытых нет и ближайшее открытие дальше 5 ч → ОДНО сообщение директору; все в паузе окна — только журнал.
    Открытая учётка появилась — признак «уже сказано» снимается."""
    if not rules.get('direktor'):
        return
    now = time.time() if now is None else now
    if r is not None and not r['blocked']:
        if sostoyanie().get('skazano'):
            pravit_sostoyanie(lambda d: d.pop('skazano', None))
        return
    if r is None:
        klyuch, tekst = 'schetchiki', '[учётки] ❗ чтения встали: не отвечает ни один счётчик лимита — %s' % (oshibka or '')[:300]
    else:
        do = r['best'].get('otkroetsya') or 0
        if do - now <= OSHIBKA_POSLE_S:
            journal({'режим': 'ход', 'все_в_паузе_до': hm(do) + ' UTC', 'пропущены': r['skipped']})
            return
        klyuch = 'nedelya'
        tekst = '[учётки] ❗ чтения встали: все учётки закрыты, ближайшее открытие %s UTC — %s' % (hm(do), '; '.join('%s: %s' % kv for kv in r['skipped'].items())[:300])
    moya = []

    def zanyat(d):                                      # отметка «говорю я» — под замком: из нескольких процессов строку шлёт один
        if d.get('skazano') != klyuch:
            d['skazano'] = klyuch
            moya.append(True)
    pravit_sostoyanie(zanyat)
    if not moya:
        return
    ushlo = soobshchit(rules, tekst, run)
    if not ushlo:
        pravit_sostoyanie(lambda d: d.pop('skazano', None))     # не дошло — скажет следующий
    journal({'режим': 'ошибка директору', 'текст': tekst, 'дошло': ushlo})


def zhdat_do_okna(r: dict, now: float) -> int | None:
    """открытых нет, но ждать недолго (окно 5 ч) → до какого времени; встали по неделе — None."""
    do = r['best'].get('otkroetsya') or 0
    return int(do) + POSLE_SBROSA_S if 0 < do - now <= OSHIBKA_POSLE_S else None


def best_numbers(rules: dict | None = None, env=None, run=subprocess.run, now: float | None = None, log=True) -> tuple[int, int, int, int]:
    """Числа лучшей учётки — для ворот и счётчика потребителей. Нет ответивших — ValueError (потребитель: без счётчика не гоним)."""
    try:
        rules = rules or load_rules()
        r = pick(rules, env, run, now)
    except NoAccount as e:
        if log:
            journal({'режим': 'счётчик', 'ошибка': str(e)})
            if rules:
                prostoj(None, str(e), rules, run, now)
        raise ValueError(str(e))
    if log:
        journal({'режим': 'счётчик', 'выбрана': r['best']['name'], 'порядок': r['order'], 'запасы': r['zapasy'], 'пропущены': r['skipped'], 'без_запаса': r['blocked']})
        prostoj(r, None, rules, run, now)
    return chisla_dlya_vorot(r, rules, env)


def est_mesto(potrebitel: str = 'sayt', rules: dict | None = None, env=None, run=subprocess.run, now: float | None = None) -> str | None:
    """None — есть открытая учётка со свободным местом; иначе причина (для ворот /try). Нет ответивших — ValueError."""
    try:
        rules = rules or load_rules()
        r = pick(rules, env, run, now)
    except NoAccount as e:
        if rules:
            prostoj(None, str(e), rules, run, now)
        raise ValueError(str(e))
    prostoj(r, None, rules, run, now)
    if r['blocked']:
        return 'нет открытой учётки (ближайшее открытие %s UTC): %s' % (hm(r['best'].get('otkroetsya') or 0), '; '.join('%s — %s' % kv for kv in r['skipped'].items()))
    if r['potoki'] is None:
        return None
    for i, name in enumerate(r['order']):
        m = vzyat_mesto(name, r['potoki'][name], potrebitel, i == 0)
        if m:
            m.close()
            return None
    return 'у открытых учёток нет свободного места (мест: %s)' % ', '.join('%s %d' % kv for kv in r['potoki'].items())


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
    """Итог одной попытки: 'ok' | 'limit' (лимит подписки — идём дальше) | 'transport' (ssh не дошёл — идём дальше) | 'fail' (прочий сбой — отдаём потребителю как есть)."""
    parsed = oa.parse_stream(p.stdout)
    if oa.limit_hit(parsed):
        return 'limit'
    if not parsed['result'] and oa.LIMIT_RX.search(p.stderr or ''):
        return 'limit'
    if acct.get('host') and p.returncode == TRANSPORT_RC and not parsed['result']:
        return 'transport'
    if p.returncode != 0 or not parsed['result'] or parsed['result'].get('is_error'):
        return 'fail'
    return 'ok'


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


def posle_neudachi(imya: str, kind: str, r: dict, p, oa, now: float) -> bool:
    """неудачная попытка: «overloaded»/429 — урезать потолок потоков (→ True); лимит подписки — «закрыта до» сброса (из события лимита, иначе из счётчика) + 60 с."""
    parsed = oa.parse_stream(p.stdout)
    rate = parsed.get('rate') or {}
    res = parsed.get('result') or {}
    tekst = '%s %s' % ((res.get('result') if res.get('is_error') else '') or '', p.stderr or '')
    if str(rate.get('status') or 'allowed').startswith('allowed') and PEREGRUZ_RX.search(tekst):
        urezat_potolok(imya, (r['potoki'] or {}).get(imya, 1), now)
        return True
    if kind != 'limit':
        return False
    z = r['zapasy'].get(imya) or {}
    nedelnyj = 'seven' in str(rate.get('rateLimitType') or '') or 'weekly' in tekst.lower()
    try:
        sbros = float(rate.get('resetsAt') or 0)
    except (TypeError, ValueError):
        sbros = 0.0
    sbros = sbros if sbros > now else float(z.get('sbros7' if nedelnyj else 'sbros5') or 0)
    if sbros > now:
        zakryt(imya, sbros + POSLE_SBROSA_S, tekst.strip() or 'лимит')
    return False


def _otkaz(tekst: str, ev: dict | None, stderr: str) -> tuple[int, str, str]:
    """ответ обёртки без вызова модели: результат-ошибка (и строка `uchetka`) вместо потока claude."""
    out = json.dumps({'type': 'result', 'is_error': True, 'result': tekst}, ensure_ascii=False) + '\n'
    return 1, out + (json.dumps(ev, ensure_ascii=False) + '\n' if ev else ''), stderr


def _sobytie(r: dict, vzyata, tries: list) -> dict:
    return {'type': 'uchetka', 'uchetka': vzyata, 'zapasy': r['zapasy'], 'propushcheny': r['skipped'], 'popytki': tries}


def run_claude(args: list[str], data: str | None, rules: dict | None = None, env=None, run=subprocess.run, now: float | None = None) -> tuple[int, str, str]:
    """Один вызов claude с перебором. → (rc, stdout, stderr). Лимит/ssh-обрыв/нет программы (после повторов) — следующая учётка; прочий сбой и успех — сразу потребителю.
    Все места потоков заняты — ждём `shag_mesta_s` и выбираем заново. В строке `uchetka` поле `zhdat_do` = «лимит ненадолго: подожди и повтори тот же лист», без него отказ по лимиту
    окончательный. Запрос вызова в журнал не пишется."""
    import opus_agent as oa
    rules = rules or load_rules()
    env = os.environ if env is None else env
    teper = (lambda: time.time()) if now is None else (lambda: now)
    potrebitel = env.get('UCHETKI_POTREBITEL') or 'pachka'
    rec, zhdali = {'режим': 'вызов'}, 0
    while True:
        try:
            r = pick(rules, env, run, now)
        except NoAccount as e:
            prostoj(None, str(e), rules, run, now)
            rec['ошибка'] = str(e)
            journal(rec)
            return _otkaz('usage limit: нет доступной учётки — %s' % e, None, str(e))
        prostoj(r, None, rules, run, now)
        by = {a['name']: a for a in enabled(rules)}
        rec.update(порядок=r['order'], запасы=r['zapasy'], пропущены=r['skipped'], без_запаса=r['blocked'])
        if r['blocked']:                               # открытых нет: честный отказ с причиной (потребитель, как и раньше, ждёт сброса)
            why = '; '.join('%s — %s' % (k, v) for k, v in r['skipped'].items())
            rec['итог'] = 'нет запаса'
            journal(rec)
            ev = _sobytie(r, None, [])
            do = zhdat_do_okna(r, teper()) if s_pamyatyu(rules) else None
            if do:                                     # все в паузе окна — не стоп пачки: потребитель ждёт и повторяет тот же лист
                ev['zhdat_do'] = do
            return _otkaz('usage limit: ни у одной учётки нет запаса (%s)' % why, ev, why)
        tries, p, vzyata, zanyato, peregruz = [], None, None, 0, False
        for i, name in enumerate(r['order']):
            a = by[name]
            mesto = None
            if r['potoki'] is not None:
                mesto = vzyat_mesto(name, r['potoki'][name], potrebitel, i == 0)
                if mesto is None:
                    zanyato += 1
                    continue
            try:
                q, mimo, why = zapustit(a, args, rules, env, run, input=data, capture_output=True, text=True, timeout=None, preexec_fn=_die_with_parent)
            finally:
                if mesto:
                    mesto.close()
            if q is None:
                tries.append({'uchetka': name, 'itog': 'net_programmy', 'rc': None, 'zapuskov': mimo, 'oshibka': why})
                continue
            p, vzyata = q, name
            kind = attempt_kind(a, p, oa)
            tries.append(dict({'uchetka': name, 'itog': kind, 'rc': p.returncode}, **({'ne_zapuskalas': mimo, 'oshibka': why} if mimo else {})))
            if kind != 'ok' and s_pamyatyu(rules):
                peregruz = posle_neudachi(name, kind, r, p, oa, teper()) or peregruz
            if kind in ('ok', 'fail'):
                break
        if tries or not zanyato:
            break
        pm = dict(PAMYAT_DEFAULT, **rules['pamyat'])            # все места заняты — это не отказ: ждём и выбираем заново
        if zhdali >= pm['zhdat_mesta_s']:
            rec.update(итог='нет свободного места', ждали_с=zhdali)
            journal(rec)
            why = 'usage limit: нет свободного места потока ни у одной учётки'
            return _otkaz(why, dict(_sobytie(r, None, []), zhdat_do=int(teper() + pm['shag_mesta_s'])), why)
        sleep(pm['shag_mesta_s'])
        zhdali += pm['shag_mesta_s']
    rec.update(выбрана=vzyata, попытки=tries)
    ev = _sobytie(r, vzyata, tries)
    if p is None:                                      # не запустилась нигде: отказ с причиной (без слов про лимит — это не он)
        why = ne_zapustilas(tries)
        rec['ошибка'] = why
        journal(rec)
        return _otkaz(why, ev, why)
    if s_pamyatyu(rules) and tries[-1]['itog'] == 'limit':     # лимит у всех, до кого дошли: освободится место, спадёт перегрузка или скоро откроется окно — ждать, а не стоп пачки
        t = teper()
        blizko = [v for v in zakryta_do(t).values() if v - t <= OSHIBKA_POSLE_S]
        if zanyato or peregruz:
            ev['zhdat_do'] = int(t + dict(PAMYAT_DEFAULT, **rules['pamyat'])['shag_mesta_s'])
        elif blizko:
            ev['zhdat_do'] = int(min(blizko))
    journal(rec)
    out = p.stdout or ''
    return p.returncode, out + ('' if out.endswith('\n') or not out else '\n') + json.dumps(ev, ensure_ascii=False) + '\n', p.stderr or ''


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

def main_claude(argv: list[str]) -> int:
    """`uchetki_claude.py <ключи claude>` — вместо claude. Вход (JSON сообщения) — со stdin, ответ — в stdout (+ строка `uchetka`)."""
    try:
        if '-p' in argv:
            rc, out, err = run_claude(argv, sys.stdin.buffer.read().decode('utf-8'))
        else:
            rc, out, err = run_plain(argv)
    except NoAccount as e:
        sys.stderr.write('uchetki: %s\n' % e)
        return 2
    sys.stdout.buffer.write(out.encode('utf-8'))
    sys.stdout.buffer.flush()
    sys.stderr.buffer.write(err.encode('utf-8', 'replace'))
    return rc


def main_limit(argv: list[str]) -> int:
    """`uchetki_limit.py --chisla` — вместо limit-tekst: «п5 сброс5 п7 сброс7» лучшей учётки."""
    if argv and argv[0] == '--chisla':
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
    print('пороги общие: 5 ч < %d %%, неделя < %d %% (у машин с директором/советником/ботом — ниже, на их запас до сброса)' % th[:2])
    for s in r['states']:
        mark = '→ ' if s['name'] == r['best']['name'] else '  '
        if s['ok']:
            print('%s%-9s 5 ч %3d %% (сброс %s UTC) · неделя %3d %% (сброс %s UTC)%s' % (mark, s['name'], s['p5'], hm(s['nums'][1]), s['p7'], hm(s['nums'][3]),
                                                                                 ' · пропущена: ' + r['skipped'][s['name']] if s['name'] in r['skipped'] else ''))
        else:
            print('%s%-9s НЕ ОТВЕТИЛА: %s' % (mark, s['name'], s['error']))
    print('порядок: %s%s' % (' → '.join(r['order']) or '—', ' (запаса нет нигде — лучшая по ближайшему открытию)' if r['blocked'] else ''))
    if r['potoki'] is not None:
        print('мест потоков: %s' % (', '.join('%s %d' % kv for kv in r['potoki'].items()) or '—'))
    return 0


def main_potoki() -> int:
    """`uchetki.py --potoki` — для пачек (пересчитывать перед каждым куском): JSON {"vsego", "po_uchetkam", "zhdat_do"}; пачке на лучшей учётке одно место меньше (оно сайту)."""
    try:
        rules = load_rules()
        r = pick(rules)
    except NoAccount as e:
        print(json.dumps({'vsego': 0, 'po_uchetkam': {}, 'oshibka': str(e)}, ensure_ascii=False))
        return 2
    prostoj(r, None, rules)
    po = dict(r['potoki'] or {})
    if r['order'] and po.get(r['order'][0], 0) > 1:
        po[r['order'][0]] -= 1
    print(json.dumps({'vsego': sum(po.values()), 'po_uchetkam': po, 'zhdat_do': zhdat_do_okna(r, time.time()) if r['blocked'] else None}, ensure_ascii=False))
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
    sys.exit(main_proverka() if mode == '--proverka' else main_potoki() if mode == '--potoki' else main_tablica() if mode in ('--tablica', '') else main_limit(sys.argv[1:]))
