#!/usr/bin/env python3
"""Мерка регламента числами (T-20261127-175 (Б); Fable `reshenie-t175-93-katalog.md` § 2 = «ответ 27» плана T-175 § 5) — ОДНА команда, ШЕСТЬ строк. Только чтение, ничего не пишет и не шлёт.

ЗАЧЕМ. «Регламент работает» не должно держаться на словах директора: страж правил (`rules_guard.py`) показывает текущие нули, а мерка — числа с знаменателем и сроком, чтобы Fable принял
пункт «мерка регламента снята числами» по цифрам, а не по уверению. Источники — те же файлы и тот же код, что у стражей (счёт не дублируется, а ИМПОРТИРУЕТСЯ).

ШЕСТЬ СТРОК (цель — из таблицы Fable):
  1. групп с вышедшим сроком без решения — реестр правил (`rules_guard.deadlines`, тот же счёт, что у `rule_registry_audit`) · цель 0
  2. выключателей вне реестра: новых / вне реестра и списка всего / выключенных всего — сторож выключателей (`rule_switch_guard`) · цель 0 новых; выключенных не больше 20 к 2026-12-12
  3. сообщений владельца без разбора дольше 2 ч — журнал сообщений владельца (`zhurnal_vladeltsa`) · цель 0
  4. время от слова владельца до закрытия строки — МЕДИАНА только по строкам с адресом работы (P-/ADR-/задача/план) — тот же журнал (msg → zakryt) · цель меньше часа;
     «разобрано» без адреса — НЕ закрытие, а «прочитано» (Fable 28.11): в медиану не входит, печатается числом «закрыто словом «разобрано»: N из M»
  5. повторных поправок владельца по одному правилу/решению/уроку — считаем АДРЕСА: адрес правила P-, решения ADR-, урока, на который закрыты ≥ 2 сообщения за 14 дней, а два из них разделены
     ≥ `repeat_gap_min` минут (по приходу; настройка в rules-guard.json, по умолчанию 60) · цель 0. Ближе порога — один разговор, не повтор (`P-072` ×2 подряд — одна поправка); такие адреса и адреса с ≥ 2 сообщениями
     вообще — справкой рядом. Повторы по задаче, плану и прочим адресам — справкой рядом, на ✔/✗ не влияют; «разобрано» без адреса — числом как СЛЕПОЕ ПЯТНО строки 5, по похожести текста повторы не ищем (Fable 28.11)
  6. ложных блокировок гейта у чужих сессий — счётчика НЕТ → «не меряется: нет источника» + какой счётчик завести (не ноль и не прочерк)

У КАЖДОЙ СТРОКИ — знаменатель («из скольких») и срок/окно. Журнал сообщений живёт с 27.11: строки 3–5 считаются на малом числе — это печатается прямо в строке.

ТРИ РАЗНЫЕ «НЕ МЕРЯЕТСЯ» (код выхода различает):
  • «нет источника» (строка 6) — источника в природе ещё нет; предложен счётчик; код 0 (известный пробел, не поломка);
  • «нет данных» (журнал есть, но закрытых строк ещё 0 и т. п.) — код 0, причина в строке;
  • «источник сломан» (файла нет, не JSON, реестр не того вида, журнал нечитаем) — строка говорит причину, код 3: ноль из сломанного источника ничего не значит.
КОДЫ: 0 — мерка снята (пробелы «нет источника»/«нет данных» напечатаны); 3 — хоть один источник сломан; с `--check` ещё 1 — снятая строка не в цели (3 важнее 1).

  python tools/ops/merka_reglamenta.py                  # шесть строк + знаменатели
  python tools/ops/merka_reglamenta.py --check          # rc=1, если снятая строка не в цели
  python tools/ops/merka_reglamenta.py --json out.json  # + таблица в файл
Числа, сроки и пути — `tools/scout/rules/rules-guard.json` (journal_path, unreviewed_hours, repeat_gap_min) и константы-цели ниже (цели — из таблицы Fable, не настройка). Стандартная библиотека."""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import rule_registry_audit as RA  # noqa: E402  (london_today)
import rule_switch_guard as SG  # noqa: E402  (collect, is_off — все выключатели области сторожа)
import rules_guard as RG  # noqa: E402  (registry_problem, deadlines, switches, load_config — один источник счёта)
import zhurnal_vladeltsa as ZV  # noqa: E402  (read_events, fold, parse_ts — один источник формата журнала)

OFF_MAX = 20                                   # выключенных не больше … (Fable: «выключенных не больше 20 к 12.12»)
OFF_DEADLINE = datetime.date(2026, 12, 12)
MEDIAN_TARGET_MIN = 60                         # «меньше часа»
REPEAT_DAYS = 14                               # «0 за две недели»
REPEAT_GAP_MIN = 60                            # по умолчанию; настройка — `repeat_gap_min` в rules-guard.json (там и пояснение): два сообщения на один адрес ближе этого — один разговор, не повтор (Fable 28.11)
MAIN_KINDS = ('правило/решение', 'урок')       # повторы только по этим видам адреса идут в главное число и ✔/✗ строки 5 (Fable 28.11)
CODE_ADDR = re.compile(r'^(P-\d{3}|ADR-\d{4})\b')   # адрес правила / решения в `adres` закрытой строки журнала
GATE_LOG = '~/.local/state/remlab/gate-blocks.jsonl'   # счётчика ещё НЕТ: путь и формат — предложение (см. GATE_PROPOSAL); если файл появится, строка 6 начнёт мериться
GATE_PROPOSAL = ('завести счётчик: Stop-хук `tools/session-reminder.mjs` при каждом {"decision":"block"} дописывает строку в `%s` — '
                 '{"t":"block","ts":ISO,"session":id,"own":true|false|null,"role":"директор|другая","reason":"…"}; ложная блокировка = блок с own=false (сессию остановили за чужие файлы); '
                 'знаменатель — все блоки за 14 дней; цель 0' % GATE_LOG)

OK, NOT_OK, NO_SOURCE, NO_DATA, BROKEN = 'ok', 'мимо цели', 'нет источника', 'нет данных', 'источник сломан'


def _fmt_dt(d: datetime.datetime) -> str:
    return d.astimezone(ZV.LONDON).strftime('%d.%m %H:%M')


def _dur(sec: float) -> str:
    m = sec / 60.0
    if m < 90:
        return '%d мин' % round(m)
    h = m / 60.0
    return '%.1f ч' % h if h < 48 else '%.1f сут' % (h / 24.0)


def row(n: int, name: str, status: str, value: str, denom: str, target: str, note: str = '', **extra) -> dict:
    return dict({'n': n, 'name': name, 'status': status, 'value': value, 'denominator': denom, 'target': target, 'note': note}, **extra)


def broken(n: int, name: str, why: str, target: str) -> dict:
    return row(n, name, BROKEN, 'не меряется: источник сломан — %s' % why, '—', target)


# ── источники ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def load_journal(path: str):
    """→ (rows, error, info). rows — свёртка журнала кодом журнала (fold); error — причина, если журнал не читается (нет файла / нет доступа / не UTF-8); info — {'events','bad','path'}."""
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        return None, 'журнала нет: %s' % path, {'path': path}
    try:
        events = ZV.read_events(path)
        with open(path, encoding='utf-8') as f:
            nonblank = sum(1 for ln in f if ln.strip())
    except (OSError, ValueError) as e:
        return None, 'журнал не прочитан: %s: %s' % (type(e).__name__, str(e)[:80]), {'path': path}
    bad = max(0, nonblank - len(events))
    if nonblank and not events:
        return None, 'журнал не разобран: %d непустых строк, ни одна не JSON-объект' % nonblank, {'path': path, 'bad': bad}
    return ZV.fold(events), None, {'events': len(events), 'bad': bad, 'path': path}


def addr_key(adres):
    """Ключ повтора по адресу закрытия или None, если адреса работы нет: «разобрано …» (Fable 28.11: это «прочитано», не закрытие).
    P-NNN / ADR-NNNN — по коду, прочие (задача T-…, план …, урок …, ответ владельцу) — по первым двум словам."""
    a = ' '.join(str(adres or '').split())
    if not a or a.startswith('разобрано'):
        return None
    m = CODE_ADDR.match(a)
    return m.group(1) if m else ' '.join(a.split()[:2])


def addr_kind(key: str) -> str:
    if CODE_ADDR.match(key):
        return 'правило/решение'
    head = key.split()[0].lower()
    return head if head in ('задача', 'план', 'урок') else 'другое'      # «урок N» — по префиксу (журнал такой адрес пока не принимает: на живом ноль, Fable 28.11)


def _ts(r: dict, key: str = 'ts'):
    try:
        return ZV.parse_ts(r[key]) if r.get(key) else None
    except (ValueError, TypeError):
        return None


# ── строки ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def row1(root: str, today: datetime.date) -> dict:
    name, target = 'групп с вышедшим сроком без решения', 'цель 0'
    reg = RG._load(os.path.join(root, 'tools', 'scout', 'rules', 'rule-registry.json'))
    err = RG.registry_problem(reg)
    if err:
        return broken(1, name, 'реестр правил: %s' % err, target)
    dl = RG.deadlines(reg, today)
    over = [d for d in dl if d['days_left'] < 0]
    nxt = sorted((d for d in dl if d['days_left'] >= 0), key=lambda d: d['days_left'])
    near = ('; ближайший срок: %s — %s (через %d дн.)' % (nxt[0]['what'], nxt[0]['decide_by'].isoformat(), nxt[0]['days_left'])) if nxt else ''
    items = '; '.join('%s — %s, прошло %d дн.' % (d['what'], d['decide_by'].isoformat(), -d['days_left']) for d in over)
    return row(1, name, OK if not over else NOT_OK, str(len(over)), 'из %d сроков живых пробных правил (групп и правил со своим сроком) на %s%s' % (len(dl), today.isoformat(), near), target,
               items, count=len(over), total=len(dl))


def row2(root: str, today: datetime.date) -> dict:
    name, target = 'выключателей вне реестра: новых / вне реестра и списка всего / выключенных всего', 'цель 0 новых; выключенных не больше %d к %s' % (OFF_MAX, OFF_DEADLINE.isoformat())
    rules = os.path.join(root, 'tools', 'scout', 'rules')
    reg = RG._load(os.path.join(rules, 'rule-registry.json'))
    rerr = RG.registry_problem(reg)
    if rerr:
        return broken(2, name, 'реестр правил: %s (без него все выключатели «новые» — ложь)' % rerr, target)
    sw = RG.switches(root)
    if sw['broken']:
        return broken(2, name, 'сторож выключателей: %s' % sw['broken'], target)
    cfg = SG._load(os.path.join(rules, 'switch-settings.json'))
    allsw, _unc, _errs = SG.collect(root, cfg)
    off_all = sum(1 for v in allsw.values() if SG.is_off(v))
    unc = sw['uncovered']
    off_unc = sum(1 for u in unc if SG.is_off(u['value']))
    new = len(sw['new']) + len(sw['unclassified'])
    guard = SG.guard(root, os.path.join(rules, 'rule-registry.json'), os.path.join(rules, 'switch-settings.json'), os.path.join(rules, 'switch-guard-threshold.json'))
    in_reg, in_set = guard['in_registry'], guard['in_settings']
    days = (OFF_DEADLINE - today).days
    late = today > OFF_DEADLINE
    off_ok = off_all <= OFF_MAX
    ok = new == 0 and (off_ok or not late)
    note = ''
    if not off_ok:
        note = 'выключенных %d > %d: %s' % (off_all, OFF_MAX, ('срок %s прошёл' % OFF_DEADLINE.isoformat()) if late else ('до срока %s осталось %d дн. — к цели сокращать' % (OFF_DEADLINE.isoformat(), days)))
    if sw['new']:
        note = (note + '; ' if note else '') + 'новые: ' + ', '.join(sw['new'][:6]) + ('…' if len(sw['new']) > 6 else '')
    return row(2, name, OK if ok else NOT_OK, '%d / %d / %d' % (new, len(unc), off_all),
               'из %d выключателей в области сторожа (в реестре %d, в списке настроек %d, вне обоих %d — из них выключено %d; старый долг до порога %s); «выключен» — false или режим off/dry/observe/shadow' % (len(allsw), in_reg, in_set, len(unc), off_unc, sw['max']),
               target, note, new=new, outside=len(unc), off_total=off_all, switches=len(allsw))


def row3(rows, err, info, now: datetime.datetime, hours: float) -> dict:
    name, target = 'сообщений владельца без разбора дольше %g ч' % hours, 'цель 0'
    if err:
        return broken(3, name, err, target)
    pend = ZV.pending(rows)
    old = [r for r in pend if _ts(r) and (now - _ts(r)).total_seconds() >= hours * 3600]
    stamps = [t for t in (_ts(r) for r in rows) if t]
    span = ('с %s (Лондон) по %s, %s' % (_fmt_dt(min(stamps)), _fmt_dt(now), _dur((now - min(stamps)).total_seconds()))) if stamps else 'сообщений нет'
    small = ' · МАЛОЕ ЧИСЛО: журнал идёт недавно, «0 из %d» — не доказательство порядка' % len(rows) if len(rows) < 30 else ''
    items = '; '.join('%s №%s: %s (ждёт %s)' % (r['bot'], r['id'], str(r.get('nachalo', ''))[:40], _dur((now - _ts(r)).total_seconds())) for r in old[:5])
    return row(3, name, OK if not old else NOT_OK, str(len(old)), 'из %d сообщений в журнале (%s); сейчас без разбора %d всего%s' % (len(rows), span, len(pend), small), target, items,
               count=len(old), total=len(rows), pending=len(pend))


def _median(xs):
    s = sorted(xs)
    k = len(s)
    return None if not k else (s[k // 2] if k % 2 else (s[k // 2 - 1] + s[k // 2]) / 2.0)


def row4(rows, err, info, now: datetime.datetime) -> dict:
    name, target = 'время «пришло → закрыто» — медиана', 'цель меньше %d мин' % MEDIAN_TARGET_MIN
    if err:
        return broken(4, name, err, target)
    # Fable 28.11: «разобрано» без адреса работы — НЕ закрытие, а «прочитано». Медиана — только по строкам с настоящим адресом; «разобрано» — числом рядом
    closed, cheap = [], 0
    for r in rows:
        a, b = _ts(r), _ts(r, 'closed_ts')
        if r.get('adres') and a and b:
            if addr_key(r['adres']) is None:
                cheap += 1
            else:
                closed.append(max(0.0, (b - a).total_seconds()))
    pend = ZV.pending(rows)
    ages = [(now - _ts(r)).total_seconds() for r in pend if _ts(r)]
    said = 'закрыто словом «разобрано» (прочитано, без адреса работы): %d из %d' % (cheap, len(rows))
    if not closed:
        return row(4, name, NO_DATA, 'не меряется: нет данных — закрытых с адресом работы 0 из %d' % len(rows), 'в журнале %d сообщений; %s; ждут разбора %d; закрытие с адресом — `zhurnal-vladeltsa zakryt`' % (len(rows), said, len(pend)), target,
                   cheap=cheap, closed=0, total=len(rows))
    med = _median(closed)
    allm = _median(closed + ages)
    small = ' · МАЛОЕ ЧИСЛО: %d закрытых с адресом — медиана шаткая' % len(closed) if len(closed) < 30 else ''
    # честно: «по закрытым» занижает (самые долгие ещё открыты) — рядом оценка по всем, где ждущие считаются возрастом на сейчас (нижняя граница их срока)
    return row(4, name, OK if med < MEDIAN_TARGET_MIN * 60 else NOT_OK, _dur(med), 'по %d закрытым с адресом работы (P-/ADR-/урок/задача/план) из %d сообщений%s; %s; ждут ещё %d (самое старое %s); медиана с ждущими по возрасту — %s (закрытые занижают: долгие ещё открыты)'
               % (len(closed), len(rows), small, said, len(pend), _dur(max(ages)) if ages else '—', _dur(allm)), target, '', median_sec=med, closed=len(closed), total=len(rows), cheap=cheap)


def talks(msgs, gap_sec: float):
    """→ (разговоров, наибольший разрыв между соседними по приходу сообщениями, сек). Разговор = цепочка сообщений, где каждое пришло позже предыдущего меньше чем через gap_sec;
    разрыв ≥ gap_sec открывает новый разговор. Сообщения без времени прихода в разрывы не входят."""
    ts = sorted(t for t in (_ts(r) for r in msgs) if t)
    gaps = [(b - a).total_seconds() for a, b in zip(ts, ts[1:])]
    return 1 + sum(1 for g in gaps if g >= gap_sec), (max(gaps) if gaps else 0.0)


def row5(rows, err, info, now: datetime.datetime, gap_min: float = REPEAT_GAP_MIN) -> dict:
    name, target = 'повторных поправок владельца по одному правилу/решению/уроку', 'цель 0 за %d дн.' % REPEAT_DAYS
    if err:
        return broken(5, name, err, target)
    if not isinstance(gap_min, (int, float)) or isinstance(gap_min, bool) or gap_min <= 0:
        return broken(5, name, 'настройка repeat_gap_min в rules-guard.json — не положительное число (%r)' % (gap_min,), target)
    gap_sec = float(gap_min) * 60.0
    # Fable 28.11 (третий ответ): считаем АДРЕСА, не сообщения. Повтор = два сообщения на один адрес с разрывом ≥ gap_min (иначе один разговор: `P-072` ×2 подряд — одна поправка).
    # Главное число и ✔/✗ — адресов правила/решения/урока с повтором через ≥ gap_min; рядом справкой — адресов с ≥2 сообщениями вообще, и повторы по задаче/плану/прочим.
    # Fable 28.11 (второй ответ): главное число и ✔/✗ — ТОЛЬКО повторы по правилу P-, решению ADR-, уроку; повторы по задаче, плану и прочим адресам — справкой рядом, на ✔/✗ не влияют.
    # «разобрано» без адреса — числом как слепое пятно, по похожести текста не считаем
    since = now - datetime.timedelta(days=REPEAT_DAYS)
    closed = [r for r in rows if r.get('adres') and (_ts(r, 'closed_ts') or now) >= since]
    by, blind = {}, 0
    for r in closed:
        key = addr_key(r['adres'])
        if key is None:
            blind += 1
        else:
            by.setdefault(key, []).append(r)
    rep = {k: v for k, v in by.items() if len(v) >= 2}
    stamps = [t for t in (_ts(r) for r in rows) if t]
    days = (now - min(stamps)).total_seconds() / 86400.0 if stamps else 0.0
    small = ' · МАЛОЕ ЧИСЛО: журнал идёт %.1f сут из %d — «0» ещё ничего не доказывает' % (days, REPEAT_DAYS) if days < REPEAT_DAYS else ''
    multi = {k: v for k, v in rep.items() if addr_kind(k) in MAIN_KINDS}                 # адресов правила/решения/урока с ≥2 сообщениями (справка)
    ref = {k: v for k, v in rep.items() if k not in multi}                               # то же по задаче/плану/прочим (справка)
    info_t = {k: talks(v, gap_sec) for k, v in multi.items()}
    main = {k: v for k, v in multi.items() if info_t[k][0] >= 2}                         # повтор через ≥ gap_min — в счёте
    one = {k: v for k, v in multi.items() if k not in main}                              # ≥2 сообщений, но один разговор
    kinds_main, kinds_ref = {}, {}
    for k in main:
        kinds_main[addr_kind(k)] = kinds_main.get(addr_kind(k), 0) + 1
    for k in ref:
        kinds_ref[addr_kind(k)] = kinds_ref.get(addr_kind(k), 0) + 1

    def split(kinds, order):
        return ', '.join('%s %d' % (kd, kinds[kd]) for kd in order if kd in kinds) or 'нет'

    def lst(d, with_gap=False):
        return '; '.join('%s ×%d (№%s%s)' % (k, len(v), ','.join(str(r['id']) for r in v[:5]), (', наибольший разрыв %s' % _dur(info_t[k][1])) if with_gap else '') for k, v in sorted(d.items()))
    parts = []
    if main:
        parts.append('в счёте: ' + lst(main, True))
    if one:
        parts.append('справка, один разговор (разрыв < %g мин), на ✔/✗ не влияет: %s' % (gap_min, lst(one, True)))
    if ref:
        parts.append('справка, не влияет на ✔/✗: ' + lst(ref))
    note = '; '.join(parts)
    return row(5, name, OK if not main else NOT_OK, str(len(main)),
               'из %d закрытых строк за %d дн. (с адресом работы %d); в счёте — адресов правила/решения/урока, где два сообщения разделены ≥ %g мин (ближе — один разговор): %d (%s)%s; '
               'СПРАВКА рядом (на ✔/✗ не влияет): адресов правила/решения/урока с ≥2 сообщениями вообще — %d (из них один разговор — %d); повторы по задаче/плану/прочим — %d (%s); '
               'СЛЕПОЕ ПЯТНО: закрыто словом «разобрано» без адреса %d из %d — повторы среди них не считаются (по похожести текста не ищем)'
               % (len(closed), REPEAT_DAYS, len(closed) - blind, gap_min, len(main), split(kinds_main, ('правило/решение', 'урок')), small, len(multi), len(one), len(ref), split(kinds_ref, ('задача', 'план', 'другое')), blind, len(closed)),
               target, note, count=len(main), multi_count=len(multi), one_talk=len(one), ref_count=len(ref), closed=len(closed), blind=blind, gap_min=gap_min, by_kind=kinds_main, ref_by_kind=kinds_ref)


def row6(now: datetime.datetime) -> dict:
    name, target = 'ложных блокировок гейта у чужих сессий', 'цель 0'
    path = os.path.expanduser(os.environ.get('GATE_BLOCKS_LOG') or GATE_LOG)
    if not os.path.isfile(path):
        return row(6, name, NO_SOURCE, 'не меряется: нет источника', 'знаменателя нет — гейт блокировки нигде не считает', target, GATE_PROPOSAL)
    try:
        evs = [json.loads(ln) for ln in open(path, encoding='utf-8') if ln.strip()]
    except (OSError, ValueError) as e:
        return broken(6, name, 'счётчик гейта не прочитан: %s: %s' % (type(e).__name__, str(e)[:80]), target)
    since = now - datetime.timedelta(days=REPEAT_DAYS)
    blocks = []
    for e in evs:
        try:
            t = ZV.parse_ts(e['ts'])
        except (KeyError, ValueError, TypeError):
            continue
        if isinstance(e, dict) and e.get('t') == 'block' and t >= since:
            blocks.append(e)
    false = [e for e in blocks if e.get('own') is False]
    unknown = sum(1 for e in blocks if e.get('own') is None)
    return row(6, name, OK if not false else NOT_OK, str(len(false)), 'из %d блокировок гейта за %d дн. (ещё «не знаю чьи правки» own=null — %d)' % (len(blocks), REPEAT_DAYS, unknown), target, count=len(false), total=len(blocks))


# ── сборка и печать ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def measure(root: str = ROOT, journal: str | None = None, now: datetime.datetime | None = None, today: datetime.date | None = None, config: str | None = None) -> dict:
    now = now or datetime.datetime.now(datetime.timezone.utc)
    today = today or now.astimezone(ZV.LONDON).date()
    try:
        cfg = RG.load_config(config) if config else RG.load_config(os.path.join(root, 'tools', 'scout', 'rules', 'rules-guard.json'))
    except SystemExit as e:                 # load_config печатает «нет файла настроек» через SystemExit — для мерки это сломанный источник, не падение
        cfg = None
        cfg_err = str(e)
    hours = float(cfg['unreviewed_hours']) if cfg else 2.0
    gap_min = cfg.get('repeat_gap_min', REPEAT_GAP_MIN) if cfg else REPEAT_GAP_MIN       # порог «один разговор / повтор» — в rules-guard.json; нет ключа/файла — 60
    jpath = journal or os.environ.get('OWNER_JOURNAL') or (cfg['journal_path'] if cfg else ZV.DEFAULT_PATH)
    rows, jerr, jinfo = load_journal(jpath)
    out = [row1(root, today), row2(root, today), row3(rows, jerr, jinfo, now, hours), row4(rows, jerr, jinfo, now), row5(rows, jerr, jinfo, now, gap_min), row6(now)]
    if cfg is None:
        out[2]['note'] = (out[2]['note'] + '; ' if out[2]['note'] else '') + 'настройки стража не читаются (%s) — порог 2 ч взят по умолчанию' % cfg_err
    return {'now': now.isoformat(), 'today': today.isoformat(), 'journal': jinfo, 'rows': out}


def exit_code(res: dict, check: bool = False) -> int:
    if any(r['status'] == BROKEN for r in res['rows']):
        return 3
    if check and any(r['status'] == NOT_OK for r in res['rows']):
        return 1
    return 0


def render(res: dict) -> str:
    mark = {OK: '✔', NOT_OK: '✗', NO_SOURCE: '·', NO_DATA: '·', BROKEN: '❗'}
    now = datetime.datetime.fromisoformat(res['now'])
    lines = ['мерка регламента · %s (Лондон) · журнал сообщений владельца: %s' % (_fmt_dt(now), res['journal'].get('path', '?'))]
    for r in res['rows']:
        lines.append('%d. %s %s: %s  [%s]' % (r['n'], mark[r['status']], r['name'], r['value'], r['target']))
        lines.append('     знаменатель: %s' % r['denominator'])
        if r['note']:
            lines.append('     %s' % r['note'])
    broke = [r for r in res['rows'] if r['status'] == BROKEN]
    gaps = [r['n'] for r in res['rows'] if r['status'] in (NO_SOURCE, NO_DATA)]
    lines.append('ИТОГ: снято %d из 6; не в цели %d; пробелы (нет источника / нет данных) %s; источник сломан %s' % (
        sum(1 for r in res['rows'] if r['status'] in (OK, NOT_OK)), sum(1 for r in res['rows'] if r['status'] == NOT_OK), gaps or 'нет', [r['n'] for r in broke] or 'нет'))
    return '\n'.join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--check', action='store_true', help='rc=1, если снятая строка не в цели (3 — источник сломан — важнее)')
    ap.add_argument('--json', default='', metavar='ФАЙЛ')
    ap.add_argument('--root', default=ROOT)
    ap.add_argument('--journal', default=None, help='вместо journal_path из настроек (тесты)')
    ap.add_argument('--now', default='', help='ISO-время «сейчас» (тесты)')
    ap.add_argument('--config', default=None)
    a = ap.parse_args(argv)
    now = ZV.parse_ts(a.now) if a.now else None
    res = measure(a.root, a.journal, now, None, a.config)
    print(render(res))
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(res, f, ensure_ascii=False, indent=1, default=str)
    rc = exit_code(res, a.check)
    for r in res['rows']:
        if r['status'] == BROKEN:
            print('ОШИБКА источника, строка %d: %s' % (r['n'], r['value']), file=sys.stderr)
    return rc


if __name__ == '__main__':
    sys.exit(main())
