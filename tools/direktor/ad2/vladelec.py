#!/usr/bin/env python3
"""AD2 · СОБЫТИЯ ВЛАДЕЛЬЦА: деньги, разрешения, ограничения, отмены (аудит 17 п. 4–5; владелец TG 4041: «пополнение денег — важно, отдельно»;
доработка по аудиту Astra — владелец TG 4093).

Зачем: после перезапуска или сжатия контекста директор не должен выполнить поручение, которое владелец уже отменил, и не должен
считать «пополнено» то, что было только намерением (21.12: 10:23 «закину» → 10:30 +10 долл. → 10:31 дозакраска 18 отменена, всё на к6 → 14:3x потолок 2 долл.).

Где лежит: НОВЫХ ТАБЛИЦ НЕТ (схема 001.sql и её отпечаток не меняются, живая база открывается как раньше) — событие = запись history
вида `ad2.vladelec` (history неизменяема: правка = новое событие со ссылкой `zamenyaet`). Источник — слово владельца в inbox
(бот + чат + номер + редакция = `msg`; время слова = inbox.received). Текстов слов здесь нет — только их номера.

Типы:
  namerenie       «закину», «хочу пополнить» — намерение; ничего не разрешает и ничего не значит для остатка
  popolnenie      сообщение владельца «пополнил» (summa+valyuta); это слова владельца, не подтверждение провайдера; тратить не разрешает
  razreshenie     владелец разрешил тратить на цель (cel; summa — потолок, None — только с `bez_predela=True`; srok — до когда)
  ogranichenie    условия к цели: usloviya = {limit_operacii, limit_obshchij (центы), mashin, balans_pered_zapuskom}; действуют вместе с разрешением
  otmena          владелец отменил или запретил цель (cel) либо конкретное разрешение (zamenyaet)
  podtverzhdenie  провайдер показал остаток (summa+valyuta+na_moment+источник): ЕДИНСТВЕННОЕ, из чего известен остаток; старше суток — «остаток неизвестен»

ОДНО состояние `sostoyanie(c, na)` — из него считаются проверка «можно ли» (`proverka.py`), краткая строка сводки, резюме, экспорт фактов:
так цифры в них не расходятся (Astra В13). Порядок — по времени слова владельца (потом бот, номер), а не по времени записи: события, внесённые
в обратном порядке или повторно, дают тот же итог. Отмена перекрывает более ранние разрешения той же цели; более позднее разрешение — новое
решение владельца; истёкшее новое разрешение старое НЕ оживляет. Неясное (отмена без цели, два разных потолка в одно время, противоположные
слова двух ботов в пределах минуты, слово переписано после записи, замена другого провайдера/типа/цели, ссылка на событие, которого нет,
финансовое слово без разбора) → `proverit` и платное по провайдеру приостанавливается.

Запись события — только действующим директором (`sessiya` = сессия из `project`; Astra В17). Ничего не шлёт, ничего не платит, сети нет.
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402

KIND = 'ad2.vladelec'
KIND_RESHENIE = 'ad2.vladelec.reshenie'
KIND_ARKHIV = 'ad2.arkhiv'                          # «архив до среза»: ОДНА запись на базу, граница очереди ручной проверки по порядку поступления (аудит-3 К1/К4)
KIND_VOZVRAT_RESHENIE = 'ad2.vozvrat.reshenie'      # директор разобрал «возврат прежнего текста» (`ad2.proverit` staraya_redakciya)
TIPY = ('namerenie', 'popolnenie', 'razreshenie', 'ogranichenie', 'otmena', 'podtverzhdenie')
KLASS = {'razreshenie': 'reshenie', 'otmena': 'reshenie'}   # решение по новой редакции слова снимает «переписано» только у события того же класса, провайдера и цели (аудит-4 п.7, аудит-5 п.3)
OTMENA_VSEGO = '*'                                # cel отмены «всё по провайдеру»
SVEZHEST_BALANSA = timedelta(hours=24)              # подтверждение провайдера старше — остаток неизвестен
OKNO_PROTIVORECHIYA = timedelta(seconds=60)         # противоположные слова разных ботов в пределах этого окна — ручная проверка
USLOVIYA = {'limit_operacii': int, 'limit_obshchij': int, 'mashin': int, 'balans_pered_zapuskom': bool}
SLOVA_PROVAJDEROV = {'salad': ('salad', 'салад'), 'clore': ('clore', 'клор'), 'vercel': ('vercel', 'версел')}
DENGI = re.compile(r'\$\s?\d|долл|usd|пополн|закин|кошел|баланс|оплат|платн|плат[иь]|деньг', re.I)


def vremya(x, chto='время'):
    """ISO-время с часовым поясом → UTC datetime; всё прочее — Conflict (Astra Б7: даты не пропускаются молча)."""
    try:
        d = datetime.fromisoformat(str(x).replace('Z', '+00:00'))
    except ValueError:
        raise s.Conflict(f'{chto}: «{x}» — не время ISO') from None
    s.check(d.tzinfo is not None, f'{chto}: «{x}» — без часового пояса (нужен UTC, «…Z»)')
    return d.astimezone(timezone.utc)


def seychas():
    return datetime.now(timezone.utc)


def _klyuch(msg, tip, provajder, cel, zamenyaet, istochnik=None, na_moment=None, posle_arkhiva=False, otpechatok=None):
    return s.sha(s.encode(['vladelec', msg, tip, provajder, cel, zamenyaet] + ([istochnik, na_moment] if istochnik else []) + (['posle_arkhiva'] if posle_arkhiva else []) +
                          (['otp', otpechatok] if otpechatok else [])))      # аудит-6 п.2: то же решение по слову с другим содержанием (расшифровка) — НОВОЕ событие, а не «то же событие иначе»


def _direktor(c, sessiya):
    t = s.token(c)
    s.check(sessiya and t[2] == sessiya, 'событие владельца вносит только действующий директор (сессия не совпала с project)')
    return t


def zapisat(c, msg, tip, provajder, **polya):
    """Нижняя запись — ТОЛЬКО события БЕЗ слова владельца (потолок директора, подтверждение провайдера). Денежное событие по слову пишется штатной `zapisat_slovom`
    (редакция и отпечаток слова обязательны; аудит-5 п.3) — сюда со словом `msg` не попасть (внутренний вызов — `_zapisat`)."""
    s.check(msg is None, 'денежное событие по слову владельца пишется только штатной командой zapisat_slovom по «бот/чат/номер/редакция@отпечаток» (vladelec.py zapisat --slovo …)')
    return _zapisat(c, None, tip, provajder, **polya)


def _zapisat(c, msg, tip, provajder, *, summa=None, valyuta=None, cel=None, srok=None, zamenyaet=None, na_moment=None, usloviya=None,
             bez_predela=False, istochnik=None, posle_arkhiva=False, otpechatok=None, osnovanie, sessiya):
    """Записать событие по слову владельца `msg` (id из inbox; у `podtverzhdenie` провайдера слова нет — вместо него `istochnik`: где прочитан остаток).
    posle_arkhiva — только у разрешения по слову ДО границы архива: директор перечитал это слово и неразобранные слова после него; без флага такое разрешение после архива не живёт.
    summa — целое в минимальных единицах валюты (центы). → ключ события. Повтор с теми же полями — без изменений; те же ключевые поля с другими
    значениями — Conflict (правка = новое событие через zamenyaet)."""
    _direktor(c, sessiya)
    s.check(tip in TIPY, f'тип события {tip!r}')
    s.check(provajder and provajder == provajder.strip().lower() and osnovanie and osnovanie.strip(), 'провайдер и основание обязательны')
    s.check(summa is None or (type(summa) is int and summa >= 0), 'сумма — целое неотрицательное число минимальных единиц')
    s.check(valyuta is None or re.fullmatch('[A-Z]{3}', valyuta), 'валюта — три заглавные буквы, «USD»')
    s.check((summa is None) == (valyuta is None) or (tip in ('ogranichenie', 'razreshenie') and summa is None and valyuta), 'сумма и валюта — вместе, валюта «USD»')
    s.check(type(bez_predela) is bool, 'bez_predela — да/нет')
    s.check(type(posle_arkhiva) is bool, 'posle_arkhiva — да/нет')
    if posle_arkhiva:
        gr = granica_arkhiva(c)
        s.check(tip == 'razreshenie' and msg and gr, 'posle_arkhiva — только у разрешения по слову и только когда архив до среза уже записан')
        s.check(c.execute('SELECT rowid FROM inbox WHERE id=?', (msg,)).fetchone()[0] <= gr[0], 'posle_arkhiva нужен только словам ДО границы архива (слово после границы вносится как обычно)')
    if tip == 'podtverzhdenie':
        s.check(msg is None and istochnik and istochnik.strip(), 'подтверждение провайдера: слова владельца нет, обязателен источник (где прочитан остаток)')
        s.check(summa is not None and na_moment, 'подтверждение провайдера — сумма, валюта и момент, на который она верна')
        s.check(vremya(na_moment, 'na_moment') <= seychas() + timedelta(minutes=5), 'момент подтверждения в будущем')
    elif tip == 'ogranichenie' and msg is None:                       # операционный потолок ДИРЕКТОРА (P-072: проба), не слово владельца — только ужесточает
        s.check(istochnik and istochnik.strip().lower().startswith('директор'), 'потолок директора: источник начинается со слова «директор» (P-072, только проба)')
        s.check(na_moment, 'потолок директора: нужен момент, с которого он действует (na_moment)')
        vremya(na_moment, 'na_moment')
    else:
        s.check(msg and c.execute('SELECT 1 FROM inbox WHERE id=?', (msg,)).fetchone(), 'слова владельца нет в inbox')
        s.check(istochnik is None, 'источник — только у подтверждения провайдера и потолка директора')
    if tip == 'popolnenie':
        s.check(summa, 'пополнение — с суммой')
    if tip in ('razreshenie', 'otmena', 'ogranichenie'):
        s.check(cel or zamenyaet, 'у разрешения, ограничения и отмены есть цель (cel) или заменяемое событие')
    if tip == 'razreshenie':
        s.check(summa is not None or bez_predela is True, 'разрешение без суммы — только явным bez_predela=True (отсутствие суммы НЕ значит «без предела»)')
        s.check(summa is None or not bez_predela, 'bez_predela и сумма вместе не бывают')
    else:
        s.check(not bez_predela, 'bez_predela — только у разрешения')
    if srok:
        vremya(srok, 'srok')
    if tip == 'ogranichenie':
        s.check(isinstance(usloviya, dict) and usloviya and set(usloviya) <= set(USLOVIYA), 'ограничение: словарь из limit_operacii, limit_obshchij, mashin, balans_pered_zapuskom')
        for k, val in usloviya.items():
            s.check(type(val) is USLOVIYA[k] and (type(val) is bool or val >= (1 if k == 'mashin' else 0)), f'условие {k}: неверное значение')
        s.check(valyuta or not {'limit_operacii', 'limit_obshchij'} & set(usloviya), 'пределы — с валютой (поле valyuta)')
    else:
        s.check(usloviya is None, 'usloviya — только у ограничения')
    if zamenyaet:
        z = c.execute("SELECT details FROM history WHERE kind=? AND subject=?", (KIND, zamenyaet)).fetchone()
        if z:                                                        # события может ещё не быть (дозапись шла в обратном порядке): тогда — на проверку
            _zamena_ok(json.loads(z[0]) | dict(klyuch=zamenyaet), dict(tip=tip, provajder=provajder, cel=cel, msg=msg), pri_zapisi=True)
    if msg and otpechatok is None:                                    # аудит-7 п.2: любое событие по слову хранит отпечаток слова на момент записи (без него разрешение недействительно)
        otpechatok = otpechatok_inbox(c, msg)
    k = _klyuch(msg, tip, provajder, cel, zamenyaet, istochnik, na_moment, posle_arkhiva, otpechatok)
    det = dict(msg=msg, tip=tip, provajder=provajder, summa=summa, valyuta=valyuta, cel=cel, srok=srok, zamenyaet=zamenyaet,
               na_moment=na_moment, osnovanie=osnovanie)
    for kk, vv in (('usloviya', usloviya), ('bez_predela', bez_predela or None), ('istochnik', istochnik), ('posle_arkhiva', posle_arkhiva or None), ('otpechatok', otpechatok)):
        if vv is not None:
            det[kk] = vv
    old = c.execute('SELECT details FROM history WHERE kind=? AND subject=?', (KIND, k)).fetchone()
    if old:
        s.check(json.loads(old[0]) == det, 'то же событие записано иначе — исправление вносится новым событием (zamenyaet)')
        return k
    s.audit(c, KIND, k, sessiya, msg or k, **det)
    if tip in ('otmena', 'ogranichenie', 'razreshenie'):
        import proverka                                              # то, что уже стоит в очереди и больше не проходит проверку, → review (Astra Б3: отмена после постановки)
        proverka.pereschitat_ochered(c, provajder)
    return k


def _zamena_ok(z, e, pri_zapisi=False):
    """Можно ли событию `e` (tip, provajder, cel) заменять или отменять событие `z`. → None, иначе причина. При записи — Conflict."""
    p = None
    if z['provajder'] != e['provajder']:
        p = 'замена события другого провайдера'
    elif e.get('msg') is None and e['tip'] == 'ogranichenie' and z.get('msg') is not None:
        p = 'потолок директора не заменяет решение владельца (аудит-3 К2): он только ужесточает рядом с ним'     # владелец → директор нельзя: решения владельца (со словом) директор не переписывает
    elif z['tip'] == 'otmena':
        p = 'отмену заменять нельзя — новое решение записывается новым словом владельца'
    elif e['tip'] == 'otmena':
        if z['tip'] != 'razreshenie':
            p = 'отменой по ссылке снимается только разрешение'
        elif e.get('cel') and z['cel'] and e['cel'] != z['cel'] and e['cel'] != OTMENA_VSEGO:
            p = f"отмена по ссылке называет цель «{e['cel']}», а снимаемое разрешение — на «{z['cel']}»"
    elif z['tip'] != e['tip'] or z['cel'] != e['cel']:
        p = 'замена другого типа или другой цели'
    if pri_zapisi and p:
        raise s.Conflict(p)
    return p


def _est_slovo(c, bot, chat, mid, rev):
    return c.execute('SELECT 1 FROM inbox WHERE bot=? AND chat=? AND mid=? AND rev>?', (bot, chat, mid, rev)).fetchone()


def _klyuch_pokrytiya(d, cel_po_klyuchu, bot, chat, mid):
    """Ключ покрытия слова (аудит-5 п.3): бот, чат, номер, ПРОВАЙДЕР, ЦЕЛЬ (у замены без цели — цель заменяемого события) и класс события."""
    cel = d.get('cel') or cel_po_klyuchu.get(d.get('zamenyaet'))
    return (bot, chat, str(mid), d['provajder'], cel, KLASS.get(d['tip'], d['tip']))


def sobytiya(c):
    """Все события в порядке слов владельца: [dict(+ klyuch, bot, chat, mid, rev, received, t, perepisano, rowid, arkhiv_mertvo)]. perepisano — у слова есть более новая
    редакция, по которой директор НЕ записал новое решение того же класса, того же провайдера и той же цели (аудит-5 п.3: пометка «не деньги» и решения по другой цели признак
    не снимают). arkhiv_mertvo — РАЗРЕШЕНИЕ записано по слову до границы архива (аудит-5 п.1): после архива оно недействительно, пока не внесено заново по слову после границы
    или с флагом `posle_arkhiva` (директор перечитал слово) уже ПОСЛЕ записи архива. Подтверждение провайдера — со временем `na_moment`."""
    out = []
    gr = granica_arkhiva(c)
    stroki = c.execute(
        """SELECT h.seq,h.subject,h.details,i.bot,i.chat,i.mid,i.rev,i.received,i.rowid FROM history h LEFT JOIN inbox i ON i.id=json_extract(h.details,'$.msg')
           WHERE h.kind=? ORDER BY h.seq""", (KIND,)).fetchall()
    cel_po_klyuchu = {k: json.loads(raw).get('cel') for _, k, raw, *_ in stroki}
    po_slovu = {}                                                     # ключ покрытия → самая новая редакция, по которой директор записал решение ЭТОГО класса по ЭТОМУ провайдеру и ЭТОЙ цели
    for seq, k, raw, bot, chat, mid, rev, rec, rid in stroki:
        if bot is not None:
            kk = _klyuch_pokrytiya(json.loads(raw), cel_po_klyuchu, bot, chat, mid)
            po_slovu[kk] = max(po_slovu.get(kk, 0), rev)
    vremena = _vremena_redakcij(c)
    protiv = protivorechiya_redakcij(c)
    stroki_j = None
    for seq, k, raw, bot, chat, mid, rev, rec, rid in stroki:
        e = json.loads(raw)
        mertvo = False
        otp_ustarel = False
        t = None
        if bot is None:
            bot, chat, mid, rev, rec, nov = ('direktor' if e['tip'] == 'ogranichenie' else 'provajder'), '-', 0, 1, e['na_moment'], False
        else:
            nov = bool(_est_slovo(c, bot, chat, mid, max(rev, po_slovu.get(_klyuch_pokrytiya(e, cel_po_klyuchu, bot, chat, mid), 0))))    # есть редакция новее без своего решения
            mertvo = bool(gr and e['tip'] == 'razreshenie' and not (seq > gr[1] and (rid > gr[0] or e.get('posle_arkhiva'))))
            if 'otpechatok' in e:                                     # аудит-6 п.2: слово получило расшифровку (или иначе изменилось) ПОСЛЕ записи решения — решение к нему не относится
                import proverka
                stroki_j = proverka.stroki_zhurnalov(c) if stroki_j is None else stroki_j
                tek = c.execute('SELECT body_ref FROM inbox WHERE id=?', (e['msg'],)).fetchone()
                otp_ustarel = not tek or e['otpechatok'] != proverka.otpechatok_slova(c, tek[0], stroki_j, e['msg'])
            elif e['tip'] == 'razreshenie':                           # аудит-7 п.2: разрешение прежнего формата (без отпечатка слова) недействительно, пока его не внесли заново по слову
                otp_ustarel = True
            vr = vremena.get((bot, chat, str(mid)), {})                   # аудит-6 п.3: внутри слова порядок — по номеру редакции: время не раньше времени прежних редакций
            t = max([x for r_, x in vr.items() if r_ <= rev] + [vremya(rec, 'время слова')])
        out.append(dict(e, klyuch=k, seq=seq, bot=bot, chat=chat, mid=int(mid), rev=rev, received=rec, t=t or vremya(rec, 'время слова'), perepisano=nov or otp_ustarel, rowid=rid,
                        arkhiv_mertvo=mertvo, otp_ustarel=otp_ustarel, protivorechie=(bot, chat, str(mid)) in protiv))
    svezhie = {(e['msg'], e['tip'], e['provajder'], e['cel']) for e in out if 'otpechatok' in e and not e['otp_ustarel']}
    out = [e for e in out if not (e['otp_ustarel'] and (e['msg'], e['tip'], e['provajder'], e['cel']) in svezhie)]    # то же решение внесено заново по слову с расшифровкой — прежняя запись заменена
    out.sort(key=lambda e: (e['t'], e['bot'], e['mid'], e['rev'], TIPY.index(e['tip']), e['cel'] or '', e['klyuch']))   # не по порядку записи: итог от него не зависит
    return out


def _vremena_redakcij(c):
    """{(бот, чат, номер): {редакция: время слова}} — по всем редакциям слов в базе."""
    out = {}
    for b, ch, m, r_, rc in c.execute('SELECT bot,chat,mid,rev,received FROM inbox'):
        out.setdefault((b, ch, str(m)), {})[r_] = vremya(rc, 'время слова')
    return out


def protivorechiya_redakcij(c):
    """{(бот, чат, номер)} слов, где номер редакции и время противоречат друг другу (аудит-6 п.3): редакция с БОЛЬШИМ номером датирована РАНЬШЕ прежней. Какая из них правда,
    неизвестно — стоп (очередь и `proverit`)."""
    out = set()
    for k, vr in _vremena_redakcij(c).items():
        lst = [vr[r_] for r_ in sorted(vr)]
        if any(b < a for a, b in zip(lst, lst[1:])):
            out.add(k)
    return out


def _novoe_p():
    return dict(razresheno=[], otmeneno=[], namereniya=[], popolneniya=[], ogranicheniya=[], istekshie=[], ostatok=None, ostatok_ustarel=None,
                proverit=[], statusy={}, arkhivnye=[])


def sostoyanie(c, na=None, provajder=None):
    """Единое состояние решений владельца на момент `na` (по умолчанию — сейчас, UTC). → {provajder: dict(razresheno, otmeneno, namereniya,
    popolneniya, ogranicheniya, istekshie, ostatok (свежий) | None, ostatok_ustarel (старше суток) | None, proverit, statusy={klyuch: статус})}.
    Статус: dejstvuet · otmeneno · zameneno · perekryto · prosrocheno · ne_podhodit. Остаток НЕ выводится из пополнений."""
    na = vremya(na, 'na') if na else seychas()
    vse = sobytiya(c)
    po = {e['klyuch']: e for e in vse}
    res = {}
    zameneny, igno = set(), set()

    def P(e):
        return res.setdefault(e['provajder'], _novoe_p())
    for e in vse:
        p = P(e)
        if e['perepisano']:
            p['proverit'].append(dict(sobytie=e['klyuch'], prichina='слово владельца переписано или получило расшифровку после записи события — перечитать и подтвердить' if e['otp_ustarel'] and 'otpechatok' in e
                                      else 'разрешение записано в прежнем формате (без отпечатка слова) — внести заново по слову с отпечатком' if e['otp_ustarel']
                                      else 'слово владельца переписано после записи события — перечитать и подтвердить'))
        if e['protivorechie']:
            p['proverit'].append(dict(sobytie=e['klyuch'], prichina='номер редакции слова и его время противоречат (новая редакция датирована раньше прежней) — какая правда, неизвестно'))
        if not e['zamenyaet']:
            continue
        z = po.get(e['zamenyaet'])
        if z is None:
            p['proverit'].append(dict(sobytie=e['klyuch'], prichina='замена ссылается на событие, которого в базе нет (записи пришли не по порядку?)'))
            igno.add(e['klyuch'])
            continue
        why = _zamena_ok(z, e) or ('замена раньше заменяемого слова' if e['t'] < z['t'] else None)
        if why:
            p['proverit'].append(dict(sobytie=e['klyuch'], prichina=why))
            igno.add(e['klyuch'])
            p['statusy'][e['klyuch']] = 'ne_podhodit'
        else:
            zameneny.add(z['klyuch'])
            p['statusy'][z['klyuch']] = 'otmeneno' if e['tip'] == 'otmena' else 'zameneno'
    cur, lim = {}, {}                                                    # cur[cel] — последнее решение (разрешение или отмена), lim[cel] — последнее ограничение
    for e in vse:
        p = P(e)
        k, t = e['klyuch'], e['tip']
        if k in igno:
            continue
        if k in zameneny and t != 'otmena':
            continue
        e = dict(e, cel=e['cel'] or (po[e['zamenyaet']]['cel'] if e['zamenyaet'] and e['zamenyaet'] in po else None))
        p['statusy'].setdefault(k, 'dejstvuet')
        if t == 'namerenie':
            p['namereniya'].append(e)
        elif t == 'popolnenie':
            p['popolneniya'].append(e)
        elif t == 'podtverzhdenie':
            if p['ostatok_ustarel'] is None or e['t'] >= p['ostatok_ustarel']['t']:
                p['ostatok_ustarel'] = e
        elif t == 'razreshenie':
            if e['arkhiv_mertvo']:                                              # аудит-5 п.1: разрешение по слову до границы архива после архива не живёт
                p['arkhivnye'].append(e)
                p['statusy'][k] = 'arkhiv'
                continue
            o = cur.get((e['provajder'], e['cel']))
            if o and o['tip'] == 'razreshenie' and o['received'] == e['received'] and (o['summa'], o['valyuta']) != (e['summa'], e['valyuta']):
                p['proverit'].append(dict(sobytie=k, prichina=f"два разных потолка на «{e['cel']}» в одно время"))
            _smenit(p, cur, e)
        elif t == 'ogranichenie':
            kl = (e['provajder'], e['cel'], e['bot'] == 'direktor')            # слово владельца и потолок директора действуют вместе (берётся меньшее)
            old = lim.get(kl)
            if old:
                p['statusy'][old['klyuch']] = 'perekryto'
            lim[kl] = e
        elif t == 'otmena':
            if not e['cel']:
                p['proverit'].append(dict(sobytie=k, prichina='отмена: цель не названа и заменяемого разрешения нет'))
                continue
            _smenit(p, cur, e)
    # одновременные противоположные решения РАЗНЫХ ботов (Astra В7, тест 7)
    for prov, p in res.items():
        resh = [e for e in vse if e['provajder'] == prov and e['tip'] in ('razreshenie', 'otmena') and e['klyuch'] not in igno]
        for i, a in enumerate(resh):
            for b in resh[i + 1:]:
                if a['bot'] != b['bot'] and abs(a['t'] - b['t']) <= OKNO_PROTIVORECHIYA and \
                        (a['cel'] == b['cel'] or OTMENA_VSEGO in (a['cel'], b['cel'])) and (a['tip'], a['summa']) != (b['tip'], b['summa']):
                    p['proverit'].append(dict(sobytie=b['klyuch'], prichina='противоположные слова двух ботов в пределах минуты — выбрать вручную'))
    for prov, p in res.items():
        vse_o = cur.get((prov, OTMENA_VSEGO))
        for (pr, cel), e in sorted(cur.items(), key=lambda x: x[1]['t']):
            if pr != prov:
                continue
            if e['tip'] == 'otmena':
                p['otmeneno'].append(e)
            elif vse_o and (vse_o['t'], vse_o['bot'], vse_o['mid']) > (e['t'], e['bot'], e['mid']):
                p['statusy'][e['klyuch']] = 'otmeneno'
            elif e['srok'] and vremya(e['srok'], 'srok') < na:
                p['istekshie'].append(e)
                p['statusy'][e['klyuch']] = 'prosrocheno'
            else:
                p['razresheno'].append(e)
        p['ogranicheniya'] = [e for (pr, _, _d), e in sorted(lim.items(), key=lambda x: x[1]['t']) if pr == prov]
        if p['ostatok_ustarel'] and na - p['ostatok_ustarel']['t'] <= SVEZHEST_BALANSA and p['ostatok_ustarel']['t'] <= na:
            p['ostatok'] = p['ostatok_ustarel']
    return res if provajder is None else ({provajder: res[provajder]} if provajder in res else {})


def _smenit(p, cur, e):
    old = cur.get((e['provajder'], e['cel']))
    if old and old['klyuch'] != e['klyuch']:
        p['statusy'][old['klyuch']] = 'otmeneno' if e['tip'] == 'otmena' else 'perekryto'
        if old['tip'] == 'otmena':
            p['statusy'][old['klyuch']] = 'perekryto'                      # более позднее разрешение перекрыло отмену — отмена в списке «отменено» не остаётся (Astra В11)
    cur[(e['provajder'], e['cel'])] = e


def deistvuyushchie(c, provajder=None, na=None):
    """Совместимое имя: состояние `sostoyanie` (раньше срок проверялся только при явном `na`, теперь — всегда, по умолчанию «сейчас»)."""
    return sostoyanie(c, na, provajder)


def usloviya_celi(p, cel):
    """Действующие ограничения по цели: {limit_operacii, limit_obshchij, mashin, balans_pered_zapuskom, valyuta} (нет — ключа нет)."""
    out = {}
    for e in p['ogranicheniya']:
        if e['cel'] == cel:
            for k, val in e['usloviya'].items():
                out[k] = (out.get(k, False) or val) if k == 'balans_pered_zapuskom' else min(out.get(k, val), val)    # слово владельца и потолок директора — берётся строже
            if e['valyuta']:                                                  # ограничение «только машины» без валюты чужую валюту не затирает (аудит-3, высокие)
                if out.get('valyuta') not in (None, e['valyuta']):
                    out['valyuta_konflikt'] = True                            # потолки в разных валютах не сравниваются — платное стоит
                out.setdefault('valyuta', e['valyuta'])
    return out


def razresheno(c, provajder, cel, summa, valyuta, na=None):
    """Часть проверки «можно ли», относящаяся к словам владельца. → dict(ok, prichiny, istochnik, srok, limit_operacii, limit_obshchij, mashin,
    balans_pered_zapuskom, valyuta). Сомнение — не ok, с причиной. Остаток, потраченное, журналы — `proverka.mozhno`."""
    n = vremya(na, 'na') if na else seychas()
    why = []
    r = dict(ok=False, prichiny=why, istochnik=None, srok=None, valyuta=valyuta)
    if type(summa) is not int or summa < 0:
        why.append('сумма запроса не указана или отрицательная — «без суммы» не значит «без предела»')
    if not valyuta or not re.fullmatch('[A-Z]{3}', valyuta):
        why.append('валюта запроса не указана')
    p = sostoyanie(c, na, provajder).get(provajder)
    if not p:
        why.append(f'по {provajder} нет ни одного слова владельца — спросить, не предполагать')
        return r
    for x in p['proverit']:
        why.append(f"по {provajder} неясно ({x['prichina']}) — платное приостановлено до проверки")
    try:
        import proverka
        ocher = proverka.neposmotrennye(c)
        for w in ocher[:3]:
            why.append(f"{'возврат прежней редакции' if w['vid'] == 'vozvrat' else 'слово владельца'} {w['bot']}/{w['chat']}/{w['mid']} (ред. {w['rev']}) не разобрано директором — платное стоит, пока очередь не разобрана (vladelec.py ochered)")
        if len(ocher) > 3:
            why.append(f'и ещё {len(ocher) - 3} непомеченных слов владельца')
    except ImportError:
        pass
    # последнее решение по цели: отмена или разрешение (позднее побеждает, отмена «всё» тоже)
    kand = [x for x in p['otmeneno'] if x['cel'] in (OTMENA_VSEGO, cel)] + [x for x in p['razresheno'] + p['istekshie'] if x['cel'] == cel]
    if not kand:
        mertvye = [x for x in p['arkhivnye'] if x['cel'] == cel]
        if mertvye:
            why.append(f"разрешение на «{cel}» записано по слову {mertvye[-1]['mid']} до архива — после архива не действует: внести заново по слову ПОСЛЕ границы архива "
                       f"или `zapisat --posle-arkhiva` с отпечатком (директор перечитал слово и неразобранные слова после него)")
        else:
            why.append(f"на «{cel}» разрешения владельца нет (пополнение и намерение разрешением не считаются)")
        return r
    last = max(kand, key=lambda x: (x['t'], x['bot'], x['mid']))
    if last['tip'] == 'otmena':
        why.append(f"цель «{cel}» отменена владельцем (слово {last['mid']})")
        return r
    if last in p['istekshie']:
        why.append(f"срок разрешения вышел ({last['srok']}); старое разрешение не оживает")
        return r
    r.update(istochnik=f"{last['bot']}/{last['chat']}/{last['mid']}", srok=last['srok'])
    u = usloviya_celi(p, cel)
    r.update({k: u[k] for k in ('limit_operacii', 'limit_obshchij', 'mashin', 'balans_pered_zapuskom') if k in u})
    if last['summa'] is not None and valyuta and valyuta != last['valyuta']:
        why.append(f"валюта разрешения {last['valyuta']}, запрос в {valyuta}")
    if last['summa'] is not None and type(summa) is int and summa > last['summa']:
        why.append(f"сверх разрешённого: потолок {last['summa'] / 100:g} {last['valyuta']} (слово {last['mid']})")
    if u.get('valyuta_konflikt'):
        why.append('ограничения по цели в разных валютах — потолки не сравниваются, платное стоит до ручного разбора')
    elif {'limit_operacii', 'limit_obshchij'} & set(u):                       # валюта проверяется у ОБОИХ потолков (раньше — только у потолка операции)
        if valyuta and u.get('valyuta') != valyuta:
            why.append(f"валюта ограничения {u.get('valyuta')}, запрос в {valyuta}")
        elif 'limit_operacii' in u and type(summa) is int and summa > u['limit_operacii']:
            why.append(f"сверх потолка на одну операцию: {u['limit_operacii'] / 100:g} {u['valyuta']} (ограничение)")
    r['ok'] = not why
    return r


def mozhno_platit(c, provajder, cel, summa, valyuta, na=None):
    """Тонкая обёртка: только слова владельца (потраченное, остаток и журналы — `proverka.mozhno`). → (да|нет, причина)."""
    r = razresheno(c, provajder, cel, summa, valyuta, na)
    return (True, f"разрешено словом {r['istochnik']}") if r['ok'] else (False, '; '.join(r['prichiny']))


def est_sobytiya(c, provajder):
    return bool(c.execute("SELECT 1 FROM history WHERE kind=? AND json_extract(details,'$.provajder')=?", (KIND, provajder)).fetchone())


def _summa(e, pole='summa'):
    return 'без предела' if e[pole] is None else f"{e[pole] / 100:g} {e['valyuta']}"


def _usl_tekst(e):
    u = e['usloviya']
    ch = []
    if 'limit_operacii' in u:
        ch.append(f"потолок {u['limit_operacii'] / 100:g} {e['valyuta']} на запуск")
    if 'limit_obshchij' in u:
        ch.append(f"всего не больше {u['limit_obshchij'] / 100:g} {e['valyuta']}")
    if 'mashin' in u:
        ch.append(f"машин {u['mashin']}")
    if u.get('balans_pered_zapuskom'):
        ch.append('баланс проверить перед запуском')
    return ', '.join(ch) + (' — потолок директора, не слово владельца' if e.get('bot') == 'direktor' else '')


def _ref(e):
    if e['bot'] == 'direktor':
        return f"{e['istochnik']}"
    return f"{e['bot']}/{e['chat']}/{e['mid']}"


def rezyume(c, na=None):
    """Короткий текст «что действует по деньгам» со ссылками на события (бот/чат/номер) — для сводки, вопроса, Memory Bank. Пусто — событий нет."""
    st = sostoyanie(c, na)
    if not st:
        return ''
    out = []
    for prov, p in sorted(st.items()):
        ost, old = p['ostatok'], p['ostatok_ustarel']
        if ost:
            chasti = ['остаток ' + _summa(ost) + f" на {ost['na_moment']} по данным провайдера"]
        elif old:
            chasti = [f"остаток неизвестен (последнее подтверждение провайдера {old['na_moment']} старше суток: {_summa(old)})"]
        else:
            chasti = ['остаток неизвестен (провайдер не читался)']
        chasti += [f"разрешено «{x['cel']}» до {_summa(x)}" + (f" до {x['srok']}" if x['srok'] else '') + f" [{_ref(x)}]" for x in p['razresheno']]
        chasti += [f"ограничение «{x['cel']}»: {_usl_tekst(x)} [{_ref(x)}]" for x in p['ogranicheniya'] if x['cel'] in {y['cel'] for y in p['razresheno']}]
        chasti += [f"просрочено «{x['cel']}» с {x['srok']} [{_ref(x)}]" for x in p['istekshie']]
        chasti += [f"отменено «{x['cel']}» [{_ref(x)}]" for x in p['otmeneno']]
        chasti += [f"со слов владельца пополнено {_summa(x)} [{_ref(x)}] — это не разрешение" for x in p['popolneniya']
                   if p['statusy'].get(x['klyuch']) == 'dejstvuet']
        chasti += [f"намерение [{_ref(x)}]" for x in p['namereniya'] if not any(q['t'] > x['t'] for q in p['popolneniya'])]
        chasti += [f"❗ проверить: {x['prichina']}" for x in p['proverit']]
        out.append(f'{prov}: ' + '; '.join(chasti))
    return '\n'.join(out)


def kratko(c, na=None):
    """Одна строка для сводки: что действует по деньгам — сумма, срок, пополнение и ограничения (Astra В12). Событий нет — пусто."""
    out = []
    for prov, p in sorted(sostoyanie(c, na).items()):
        ost, old = p['ostatok'], p['ostatok_ustarel']
        ch = [f"остаток {_summa(ost)} на {ost['na_moment'][:16]}" if ost else
              (f"остаток неизвестен (подтверждение {old['na_moment'][:16]} устарело)" if old else 'остаток неизвестен')]
        usl = {}                                                      # ВСЕ ограничения цели (слово владельца и потолок директора), не одно — проверка берёт строже из них
        for x in p['ogranicheniya']:
            usl.setdefault(x['cel'], []).append(x)
        for x in p['razresheno']:
            ch.append('разрешено «' + x['cel'] + '» до ' + _summa(x) + (' до ' + x['srok'][:16] if x['srok'] else '') +
                      ''.join(' · ' + _usl_tekst(u) for u in usl.get(x['cel'], [])))
        ch += ['просрочено «' + x['cel'] + '»' for x in p['istekshie']] + ['отменено «' + x['cel'] + '»' for x in p['otmeneno']]
        ch += [f"пополнено со слов {_summa(x)}" for x in p['popolneniya'] if p['statusy'].get(x['klyuch']) == 'dejstvuet']
        ch += ['❗ проверить'] if p['proverit'] else []
        out.append(prov + ' ' + ', '.join(ch))
    return ('💰 по словам владельца: ' + ' · '.join(out)) if out else ''


def voprosy_zakrytye(c, na=None):
    """Номера вопросов директора, закрытых владельцем (отмена с целью «vopros-N»): их нельзя отправлять повторно (Astra Б8, тест 11)."""
    out = set()
    for p in sostoyanie(c, na).values():
        for e in p['otmeneno']:
            m = re.fullmatch(r'vopros-(\d+)', e['cel'] or '')
            if m:
                out.add(int(m[1]))
    return out


NOMER_VOPROSA = re.compile(r'❓\s*[№#]?\s*((?:\d+[\s,и\\]*)+)')


def otfiltrovat_voprosy(c, voprosy, na=None):
    """Строки «❓ 118, 163 — …» до сборки текста: закрытые владельцем номера (отмена «vopros-N») выбрасываются, часть из одних закрытых пропадает целиком;
    остальное не трогается. Понимает «❓ 163», «❓ №163», «❓ #163» и несколько «❓» в одной строке («❓ 164 — A, ❓ 163 — B» — каждая часть отдельно).
    Фильтр стоит в сборке сводки (`kratkaya_iz_bazy`), поэтому действует и для `dostavka.py --vopros` (Astra Б8, тест 11). → (оставшиеся строки, снятые номера)."""
    zakryto = voprosy_zakrytye(c, na)
    ostalos, snyato = [], []
    for stroka in voprosy:
        if not zakryto:
            ostalos.append(stroka)
            continue
        chasti = re.split(r'(?=❓)', stroka)                          # «до первого ❓», «❓ часть 1», «❓ часть 2»…
        itog, izmeneno = [], False
        for ch in chasti:
            m = NOMER_VOPROSA.match(ch) if ch.startswith('❓') else None
            if not m:
                itog.append(ch)
                continue
            nomera = [int(x) for x in re.findall(r'\d+', m[1])]
            zhivye = [n for n in nomera if n not in zakryto]
            snyato += [n for n in nomera if n in zakryto]
            if not zhivye:
                izmeneno = True
                continue
            if len(zhivye) != len(nomera):
                izmeneno = True
                ch = ch[:m.start(1)] + ', '.join(map(str, zhivye)) + ' ' + ch[m.end(1):].lstrip()
            itog.append(ch)
        if izmeneno and not any(x.startswith("❓") for x in itog):     # все вопросы строки закрыты — строка пропадает целиком
            continue
        ostalos.append(re.sub(r'[\s,;·|]+$', '', ''.join(itog)) if izmeneno else stroka)
    return ostalos, snyato


# ---------- штатный разбор: финансовые слова, переписанные слова ----------

def otpechatok_inbox(c, msg):
    """Отпечаток содержания редакции слова `msg` (id из inbox) — по строке журнала, откуда оно принято; строки нет — ''. Директор видит его в `ochered`."""
    import proverka
    r = c.execute('SELECT body_ref FROM inbox WHERE id=?', (msg,)).fetchone()
    return proverka.otpechatok_slova(c, r[0], None, msg) if r else ''


def pometki_reshenij(c):
    """{(бот, чат, номер): самая новая редакция с ДЕЙСТВУЮЩЕЙ пометкой «не деньги»}. Пометка действует, только если записанный в ней отпечаток равен ТЕКУЩЕМУ
    отпечатку этой редакции (аудит-3 К1): пометка без отпечатка (старая пакетная) или по другому тексту под тем же номером не считается."""
    import proverka
    stroki = proverka.stroki_zhurnalov(c)
    out = {}
    for (raw,) in c.execute('SELECT details FROM history WHERE kind=?', (KIND_RESHENIE,)):
        d = json.loads(raw)
        b = c.execute('SELECT bot,chat,mid,rev,body_ref FROM inbox WHERE id=?', (d['msg'],)).fetchone()
        if not b or not d.get('otpechatok') or d['otpechatok'] != proverka.otpechatok_slova(c, b[4], stroki, d['msg']):
            continue
        k = (b[0], b[1], str(b[2]))
        out[k] = max(out.get(k, 0), d['rev'] if d.get('rev') is not None else b[3])
    return out


def reshit(c, msg, osnovanie, *, sessiya, otpechatok, rev=None):
    """Пометка слова «НЕ ДЕНЬГИ» (запись `ad2.vladelec.reshenie`): снимает слово с очереди ручной проверки. Только ТОЧНАЯ редакция `msg` (id слова в inbox — это
    бот+чат+номер+редакция) И её отпечаток содержания `otpechatok` (его показывает `ochered`; аудит-3 К1): отпечаток должен совпасть с текущим, иначе отказ —
    директор помечает то, что прочитал. Пакетной пометки «всё до даты» нет: каждое слово — отдельно названным номером. Подтверждение старой редакции на новую НЕ
    переносится. rev, если указан, должен совпасть с редакцией слова. «Деньги» — событие `zapisat` со ссылкой на слово."""
    _direktor(c, sessiya)
    r = c.execute('SELECT rev FROM inbox WHERE id=?', (msg,)).fetchone()
    s.check(osnovanie and osnovanie.strip() and r, 'основание и слово из inbox обязательны')
    s.check(rev is None or rev == r[0], f'пометка относится к редакции {r[0]} этого слова, не к {rev}: у каждой редакции своя пометка')
    s.check(otpechatok and otpechatok == otpechatok_inbox(c, msg),
            f'отпечаток редакции не сошёлся (дан {otpechatok!r}, у слова {otpechatok_inbox(c, msg)!r}): слово не прочитано в этой редакции — взять отпечаток из `ochered`')
    rev = r[0]
    k = s.sha(s.encode([msg, rev, otpechatok]))
    if not c.execute('SELECT 1 FROM history WHERE kind=? AND subject=?', (KIND_RESHENIE, k)).fetchone():       # повтор той же пометки базу не меняет
        s.audit(c, KIND_RESHENIE, k, sessiya, msg, msg=msg, rev=rev, otpechatok=otpechatok, osnovanie=osnovanie)
        import proverka
        proverka.pereschitat_vse(c)                                       # очередь стала короче — операции на ручной проверке возвращаются (резерв освобождается)


def razobrat(c, msg, osnovanie, *, sessiya, otpechatok):
    """Директор прочитал слово и решил: денежного решения нет (или оно записано `zapisat`) — слово уходит из очереди ручной проверки (точная редакция + отпечаток)."""
    reshit(c, msg, osnovanie, sessiya=sessiya, otpechatok=otpechatok)


def razobrat_vozvrat(c, ssylka, osnovanie, *, sessiya):
    """Директор разобрал «возврат прежнего текста» (`ad2.proverit` / staraya_redakciya): дозапись нашла в журнале прежнюю редакцию после новой — прочитано, что
    действует, решение (если нужно) записано `zapisat`. `ssylka` — предмет записи `ad2.proverit` (из `ochered`, вид `vozvrat`)."""
    _direktor(c, sessiya)
    s.check(osnovanie and osnovanie.strip(), 'основание обязательно')
    s.check(c.execute("SELECT 1 FROM history WHERE kind='ad2.proverit' AND subject=?", (ssylka,)).fetchone(), f'записи «возврат» {ssylka} в базе нет')
    if not c.execute('SELECT 1 FROM history WHERE kind=? AND subject=?', (KIND_VOZVRAT_RESHENIE, ssylka)).fetchone():
        s.audit(c, KIND_VOZVRAT_RESHENIE, ssylka, sessiya, ssylka, osnovanie=osnovanie)
        import proverka
        proverka.pereschitat_vse(c)


def granica_arkhiva(c):
    """Граница «архива до среза»: (rowid последнего слова в inbox на момент записи, seq записи) | None. Одна на базу; нет её — вся очередь открыта (закрыто по умолчанию)."""
    r = c.execute('SELECT seq,details FROM history WHERE kind=? ORDER BY seq LIMIT 1', (KIND_ARKHIV,)).fetchone()
    return (json.loads(r[1])['granica_rowid'], r[0]) if r else None


def arkhiv_do_sreza(c, srez, osnovanie, *, sessiya):
    """КАК ПРАВИЛЬНО ОБРАБОТАТЬ НАКОПЛЕННОЕ (старые слова, 190 штук на final-e): их НЕ помечают пачкой «не деньги» — их никто не читал. Их единственный легитимный
    выход из очереди — ОДНА запись «архив до среза» (раз за жизнь базы, повтор — отказ): директор берёт свежий ЗАВЕРШЁННЫЙ срез `srez`, дозаписывает его (`dozapis`:
    в базе нет пропусков и потерянных правок по всем журналам) и фиксирует границу — всё, что поступило в базу ДО этого момента (порядок записи inbox, не дата слова),
    «архив до среза»: не прочитано и не помечено, а отнесено к истории. АРХИВ ОБЕСЦЕНИВАЕТ РАЗРЕШЕНИЯ (аудит-5 п.1): любое разрешение, записанное по слову до границы, после архива
    не действует — отмены угадывать не надо, старое разрешение просто не живёт. Заново его вносят по слову ПОСЛЕ границы (`zapisat --slovo`) либо по старому слову с флагом
    `--posle-arkhiva` (директор перечитал слово; слова после него в этом чате остаются в очереди до разбора). Отмены и ограничения архив не трогает (они только закрывают).
    Слова, поступившие позже с любой — хоть прежней — датой, остаются в очереди и читаются по одному. В записи — число слов до границы и сколько из них «похожи на
    деньги» (начало слова и начала расшифровок — как в очереди; подсказка только сортирует очередь) — директор видит, что отнёс в архив. → (граница, всего, из них подсказка)."""
    import dozapis as dz
    import proverka
    _direktor(c, sessiya)
    s.check(osnovanie and osnovanie.strip(), 'основание обязательно')
    s.check(not granica_arkhiva(c), 'архив до среза уже записан — он один на базу; новое — только по одному слову')
    zav, prichina = dz.srez_zaversheno(srez)
    s.check(zav, f'срез не завершён: {prichina}')
    s.check(dz.vremya_snyatiya(srez) is not None, 'у среза нет записанного времени снятия (SNYATO) — архив до такого среза не фиксируется')
    for r in dz.kontrol(c, srez):
        s.check(r['status'] in ('ok', 'pust') and not r['propuski'] and not r['propuski_redakcij'] and not r['lishnie_v_baze'] and not r['dubli_v_baze']
                and r['prefiks_ok'] and not r['hvost_oborvan'], f"журнал {r['istochnik']} ({r['bot']}) не дозаписан до среза ({r['status']}) — сперва dozapis")
    return _zapisat_arkhiv(c, os.path.basename(os.path.abspath(srez)), osnovanie, sessiya)


def _zapisat_arkhiv(c, srez_imya, osnovanie, sessiya):
    """Сама запись границы (проверки среза — в `arkhiv_do_sreza`; отдельно — для тестов без настоящих срезов). → (граница, слов, из них «похожи на деньги»)."""
    import proverka
    _direktor(c, sessiya)
    s.check(not granica_arkhiva(c), 'архив до среза уже записан — он один на базу; новое — только по одному слову')
    gr = c.execute('SELECT COALESCE(max(rowid),0) FROM inbox').fetchone()[0]
    n = c.execute('SELECT count(*) FROM inbox').fetchone()[0]
    stroki = proverka.stroki_zhurnalov(c)
    fragmenty = proverka.fragmenty_slov(c)
    podsk = 0
    for i, ref in c.execute('SELECT id,body_ref FROM inbox'):
        import import_tekushchee as imp
        ev = stroki.get((ref.split('/')[0], imp.stroka_ref(ref))) or {}
        podsk += proverka.pohozhe_na_dengi(ev.get('nachalo') or '', fragmenty.get(i, ()))      # тот же счёт, что у очереди: начало слова И начала расшифровок (аудит-5, мелочи)
    s.audit(c, KIND_ARKHIV, 'arkhiv', sessiya, 'arkhiv', granica_rowid=gr, slov=n, pohozhe_na_dengi=podsk, osnovanie=osnovanie, srez=srez_imya)
    return gr, n, podsk


def najti_slovo(c, ssylka):
    """Слово владельца по полной ссылке «бот/чат/номер» или «бот/чат/номер/редакция» → id в inbox. Без редакции — ПОСЛЕДНЯЯ. Без чата («бот/номер») —
    только если у номера один чат, иначе Conflict со списком чатов: чат не угадывается (Astra В)."""
    p = ssylka.split('/')
    s.check(2 <= len(p) <= 4 and all(p) and (len(p) < 4 or p[3].isdigit()), f'слово «{ssylka}»: ссылка — бот/чат/номер[/редакция]')
    if len(p) == 2:                                                  # «бот/номер»: чат не угадывается — один чат у номера → он, несколько → отказ
        chaty = sorted({ch for (ch,) in c.execute('SELECT DISTINCT chat FROM inbox WHERE bot=? AND mid=?', (p[0], p[1]))})
        s.check(len(chaty) <= 1, f'слово {ssylka}: номер есть в чатах {", ".join(chaty)} — указать чат: бот/чат/номер')
        p = [p[0], chaty[0] if chaty else '', p[1]]
    bot, chat, mid = p[0], p[1], p[2]
    q = 'SELECT id FROM inbox WHERE bot=? AND chat=? AND mid=?' + (' AND rev=?' if len(p) == 4 else '') + ' ORDER BY rev DESC'
    r = c.execute(q, (bot, chat, mid) + ((int(p[3]),) if len(p) == 4 else ())).fetchone()
    s.check(r, f'слова {ssylka} в базе нет — сначала дозапись среза')
    return r[0]


# ---------- экспорт фактов ----------

NACHALO_BLOKA = '# --- выведено из базы AD2 (vladelec.py fakty) · править только событием в базе · начало ---'
KONEC_BLOKA = '# --- выведено из базы AD2 · конец ---'
STATUSY = {'dejstvuet': 'действует', 'otmeneno': 'отменено', 'zameneno': 'заменено', 'perekryto': 'перекрыто более поздним', 'prosrocheno': 'просрочено',
           'ne_podhodit': 'замена не подошла', 'arkhiv': 'не действует: слово до архива'}


def vyvesti_fakty(c, nachalo='', na=None):
    """Строки в формате файла фактов (`fakty-vladeltsa.tsv`: дата_время<TAB>TG<TAB>факт<TAB>до_когда), собранные ИЗ базы с СТАТУСОМ (Astra В13): файл —
    производный, не второй источник; править события — только записью в базу."""
    st = sostoyanie(c, na)
    statusy = {k: v for p in st.values() for k, v in p['statusy'].items()}
    out = []
    for e in sobytiya(c):
        t = e['received'][:16].replace('T', ' ')
        sv = (f" · {_summa(e)}" if e['summa'] is not None else '') + (f" · {_usl_tekst(e)}" if e['tip'] == 'ogranichenie' else '')
        gde = (e['istochnik'] if e['bot'] == 'direktor' else f"{e['bot']}/{e['chat']}/{e['mid']}") + ('' if e['rev'] == 1 else f" ред.{e['rev']}")
        out.append('\t'.join((t, '-' if e['bot'] == 'direktor' else str(e['mid']), f"{e['provajder']} · {e['tip']} · {e['cel'] or '-'}" + sv +
                              f" — [{STATUSY.get(statusy.get(e['klyuch']), 'на проверке')}] [{gde}] {e['osnovanie']}", e['srok'] or 'до отмены')))
    return nachalo + '\n'.join(out) + ('\n' if out else '')


def obnovit_fakty(path, c, na=None):
    """Переписать в файле блок между маркерами тем, что в базе; всё вне блока («прочие решения», ручные строки) остаётся как есть. → число строк."""
    t = open(path, encoding='utf-8').read() if os.path.exists(path) else ''
    blok = vyvesti_fakty(c, na=na)
    novyj = NACHALO_BLOKA + '\n' + blok + KONEC_BLOKA + '\n'
    if NACHALO_BLOKA in t and KONEC_BLOKA in t:
        a = t.index(NACHALO_BLOKA)
        b = t.index(KONEC_BLOKA) + len(KONEC_BLOKA) + 1
        t = t[:a] + novyj + t[b:]
    else:
        t = t + ('' if not t or t.endswith('\n') else '\n') + novyj
    open(path, 'w', encoding='utf-8').write(t)
    return blok.count('\n')




def zapisat_slovom(c, slovo, *, sessiya, **polya):
    """Штатная транзакционная запись ДЕНЕЖНОГО события по слову владельца (директор, одна команда на событие или пачка в одной транзакции). Слово — полная ссылка
    «бот/чат/номер/редакция@отпечаток» (аудит-4 п.8: редакция и отпечаток обязательны — правка слова между чтением и записью решение к себе не привяжет).
    Событие и есть пометка слова «деньги». Без слова (None) — только потолок директора и подтверждение провайдера. → ключ события."""
    msg = None
    if slovo:                                                        # аудит-4 п.8: денежное решение — только по ссылке С РЕДАКЦИЕЙ И ОТПЕЧАТКОМ: «бот/чат/номер/редакция@отпечаток»
        s.check('@' in slovo, f'{slovo!r}: денежное решение пишется по «бот/чат/номер/редакция@отпечаток» (отпечаток — из ochered); без редакции и отпечатка отказ')
        ssylka, otp = slovo.rsplit('@', 1)
        s.check(ssylka.count('/') == 3 and otp, f'{slovo!r}: редакция в ссылке и отпечаток обязательны — бот/чат/номер/редакция@отпечаток')
        msg = najti_slovo(c, ssylka)
        s.check(otp == otpechatok_inbox(c, msg), f'отпечаток редакции не сошёлся (дан {otp!r}, у слова {otpechatok_inbox(c, msg)!r}): слово изменилось или не прочитано в этой редакции — взять отпечаток из `ochered`')
    return _zapisat(c, msg, polya.pop('tip'), polya.pop('provajder'), sessiya=sessiya, otpechatok=otp if slovo else None, **polya)


def _sobrat_argumenty(x):
    p = {'tip': x.tip, 'provajder': x.provajder, 'summa': x.summa, 'valyuta': x.valyuta, 'cel': x.cel, 'srok': x.srok, 'zamenyaet': x.zamenyaet,
         'na_moment': x.na_moment, 'usloviya': json.loads(x.usloviya) if x.usloviya else None, 'bez_predela': bool(x.bez_predela), 'istochnik': x.istochnik,
         'osnovanie': x.osnovanie, 'posle_arkhiva': bool(x.posle_arkhiva)}
    return p


def _glavnaya():
    import argparse
    a = argparse.ArgumentParser(description='решения владельца по деньгам: чтение; пометка слов («деньги» — zapisat, «не деньги» — razobrat) — директором (--sessiya)')
    a.add_argument('db')
    a.add_argument('komanda', nargs='?', default='rezyume', choices=['rezyume', 'ochered', 'razobrat', 'vozvrat', 'arkhiv', 'fakty', 'zapisat'])
    a.add_argument('arg', nargs='*', help='razobrat: слова «бот/чат/номер/редакция@отпечаток» (отпечаток — из ochered; номера названы явно, диапазонов нет); '
                                          'vozvrat: ссылка записи «возврат» из ochered; arkhiv: папка свежего среза; fakty: файл')
    a.add_argument('--sessiya', help='сессия действующего директора — ОБЯЗАТЕЛЬНА для записи (молча подставлять действующую нельзя, аудит-3 В17)')
    a.add_argument('--osnovanie')
    g = a.add_argument_group('zapisat — денежное событие по слову владельца (одна транзакция)')
    g.add_argument('--slovo', help='бот/чат/номер/редакция@отпечаток (отпечаток — из ochered); без слова — только потолок директора (--tip ogranichenie --istochnik директор…) и подтверждение провайдера')
    g.add_argument('--tip', choices=TIPY)
    g.add_argument('--provajder')
    g.add_argument('--summa', type=int, help='целое, центы')
    g.add_argument('--valyuta')
    g.add_argument('--cel')
    g.add_argument('--srok')
    g.add_argument('--zamenyaet')
    g.add_argument('--na-moment', dest='na_moment')
    g.add_argument('--usloviya', help='JSON: {"limit_operacii":200,"limit_obshchij":200,"mashin":2,"balans_pered_zapuskom":true}')
    g.add_argument('--bez-predela', dest='bez_predela', action='store_true')
    g.add_argument('--istochnik')
    g.add_argument('--posle-arkhiva', dest='posle_arkhiva', action='store_true', help='разрешение по слову ДО границы архива: директор перечитал слово и неразобранные слова после него (без флага после архива не действует)')
    x = a.parse_args()
    if x.komanda in ('rezyume', 'ochered'):
        import proverka
        with s.tx(x.db, True) as c:
            if x.komanda == 'rezyume':
                print(rezyume(c) or 'событий владельца в базе нет')
            else:
                ocher = proverka.neposmotrennye(c)
                for w in ocher:                                     # текста слова здесь нет (владелец, аудит-3: «очередь не печатает содержание»): номер, редакция, отпечаток, длина строки
                    if w['vid'] == 'vozvrat':
                        print('возврат', w['id'], f"{w['bot']}/{w['chat']}/{w['mid']}", 'вернулась прежняя редакция', sep='\t')
                    else:
                        print('слово', w['id'], f"{w['bot']}/{w['chat']}/{w['mid']}/{w['rev']}@{w['otpechatok']}", w['received'], 'ПОХОЖЕ НА ДЕНЬГИ' if w['podskazka'] else '-',
                              w['provajder'] or '?', sep='\t')
                print('непомеченных слов:', len(ocher), '— платное стоит, пока очередь не пуста' if ocher else '— очередь пуста')
    else:
        with s.tx(x.db) as c:
            s.check(x.sessiya, 'запись директора: --sessiya обязательна (сессию действующего директора за вас не подставляем)')
            sess = x.sessiya
            if x.komanda == 'razobrat':
                for slovo in x.arg:
                    s.check('@' in slovo, f'{slovo!r}: нужно «бот/чат/номер/редакция@отпечаток» (отпечаток — из ochered)')
                    ssylka, otp = slovo.rsplit('@', 1)
                    s.check(ssylka.count('/') == 3, f'{slovo!r}: редакция в ссылке обязательна — бот/чат/номер/редакция@отпечаток')
                    reshit(c, najti_slovo(c, ssylka), x.osnovanie, sessiya=sess, otpechatok=otp)
                print('помечено «не деньги»:', len(x.arg))
            elif x.komanda == 'vozvrat':
                for ssylka in x.arg:
                    razobrat_vozvrat(c, ssylka, x.osnovanie, sessiya=sess)
                print('возвратов разобрано:', len(x.arg))
            elif x.komanda == 'arkhiv':
                s.check(len(x.arg) == 1, 'arkhiv: одна папка среза')
                print('архив до среза (граница, слов, похожих на деньги):', arkhiv_do_sreza(c, x.arg[0], x.osnovanie, sessiya=sess))
            elif x.komanda == 'zapisat':
                s.check(x.tip and x.provajder and x.osnovanie, 'zapisat: нужны --tip, --provajder, --osnovanie')
                polya = _sobrat_argumenty(x)
                print('событие:', zapisat_slovom(c, x.slovo, sessiya=sess, **polya))
            else:
                print('строк в блоке:', obnovit_fakty(x.arg[0], c))


if __name__ == '__main__':
    _glavnaya()
