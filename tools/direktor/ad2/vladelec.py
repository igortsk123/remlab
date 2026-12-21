#!/usr/bin/env python3
"""AD2 · СОБЫТИЯ ВЛАДЕЛЬЦА: деньги, разрешения, отмены (аудит 17 п. 4–5; владелец TG 4041: «пополнение денег — важно, отдельно»).

Зачем: после перезапуска или сжатия контекста директор не должен выполнить поручение, которое владелец уже отменил, и не должен
считать «пополнено» то, что было только намерением (21.12: 10:23 «закину» → 10:30 +10 долл. → 10:31 дозакраска 18 отменена, всё на к6).

Где лежит: НОВЫХ ТАБЛИЦ НЕТ (схема 001.sql и её отпечаток не меняются, живая база открывается как раньше) — событие = запись history
вида `ad2.vladelec` (history неизменяема: правка = новое событие со ссылкой `zamenyaet`). Источник — само слово владельца в inbox
(бот + чат + номер + редакция = `msg`; время слова = inbox.received). Текстов слов здесь нет — только их номера.

Типы (пять, как в аудите):
  namerenie       «закину», «хочу пополнить» — намерение; ничего не разрешает и ничего не значит для остатка
  popolnenie      сообщение владельца «пополнил» (summa+valyuta); это слова владельца, не подтверждение провайдера; тратить не разрешает
  razreshenie     владелец разрешил тратить на цель (cel; summa — потолок, None — без предела; srok — до когда)
  otmena          владелец отменил или запретил цель (cel) либо конкретное событие (zamenyaet)
  podtverzhdenie  провайдер показал остаток/операцию (summa+valyuta+na_moment): ЕДИНСТВЕННОЕ, из чего известен остаток

Порядок — по времени слова владельца (потом по номеру), а не по времени записи: события, внесённые в обратном порядке или повторно, дают тот же итог.
Отмена перекрывает более ранние разрешения той же цели; более позднее разрешение — новое решение владельца и действует. Повтор доставки
или записи — тот же ключ, без изменений. Неясное (отмена без цели, два разных потолка в одну секунду, слово переписано после записи
события, чужой провайдер) → `proverit` и платное по этому провайдеру приостанавливается (`mozhno_platit` → нет).

Ничего не шлёт, ничего не платит, сети нет: только чтение/запись в базу вызывающего.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402

KIND = 'ad2.vladelec'
TIPY = ('namerenie', 'popolnenie', 'razreshenie', 'otmena', 'podtverzhdenie')
OTMENA_VSEGO = '*'        # cel отмены «всё по провайдеру»


def _klyuch(msg, tip, provajder, cel, zamenyaet):
    return s.sha(s.encode(['vladelec', msg, tip, provajder, cel, zamenyaet]))


def zapisat(c, msg, tip, provajder, *, summa=None, valyuta=None, cel=None, srok=None, zamenyaet=None, na_moment=None,
            osnovanie, kto='direktor'):
    """Записать событие по слову владельца `msg` (id из inbox). summa — целое в минимальных единицах валюты (центы). → ключ события.
    Повтор с теми же полями — без изменений; те же ключевые поля с другими значениями — Conflict (правка = новое событие через zamenyaet)."""
    s.check(tip in TIPY, f'тип события {tip!r}')
    s.check(provajder and provajder == provajder.strip().lower() and osnovanie and osnovanie.strip(), 'провайдер и основание обязательны')
    s.check(summa is None or (type(summa) is int and summa >= 0), 'сумма — целое число минимальных единиц')
    s.check((summa is None) == (valyuta is None) and (valyuta is None or re.fullmatch('[A-Z]{3}', valyuta)), 'сумма и валюта — вместе, валюта «USD»')
    s.check(c.execute('SELECT 1 FROM inbox WHERE id=?', (msg,)).fetchone(), 'слова владельца нет в inbox')
    if tip == 'popolnenie':
        s.check(summa, 'пополнение — с суммой')
    if tip in ('razreshenie', 'otmena'):
        s.check(cel or zamenyaet, 'у разрешения и отмены есть цель (cel) или заменяемое событие')
    if tip == 'podtverzhdenie':
        s.check(summa is not None and na_moment, 'подтверждение провайдера — сумма, валюта и момент, на который она верна')
    if zamenyaet:
        s.check(c.execute("SELECT 1 FROM history WHERE kind=? AND subject=?", (KIND, zamenyaet)).fetchone(), 'заменяемого события нет')
    k = _klyuch(msg, tip, provajder, cel, zamenyaet)
    det = dict(msg=msg, tip=tip, provajder=provajder, summa=summa, valyuta=valyuta, cel=cel, srok=srok, zamenyaet=zamenyaet,
               na_moment=na_moment, osnovanie=osnovanie)
    old = c.execute('SELECT details FROM history WHERE kind=? AND subject=?', (KIND, k)).fetchone()
    if old:
        s.check(json.loads(old[0]) == det, 'то же событие записано иначе — исправление вносится новым событием (zamenyaet)')
        return k
    s.audit(c, KIND, k, kto, msg, **det)
    return k


def sobytiya(c):
    """Все события в порядке слов владельца: [dict(+ klyuch, bot, chat, mid, rev, received, perepisano)]. perepisano — у слова есть более новая редакция."""
    out = []
    for seq, k, raw, bot, chat, mid, rev, rec in c.execute(
            """SELECT h.seq,h.subject,h.details,i.bot,i.chat,i.mid,i.rev,i.received FROM history h JOIN inbox i ON i.id=json_extract(h.details,'$.msg')
               WHERE h.kind=? ORDER BY h.seq""", (KIND,)):
        e = json.loads(raw)
        nov = c.execute('SELECT 1 FROM inbox WHERE bot=? AND chat=? AND mid=? AND rev>?', (bot, chat, mid, rev)).fetchone()
        out.append(dict(e, klyuch=k, seq=seq, bot=bot, chat=chat, mid=int(mid), rev=rev, received=rec, perepisano=bool(nov)))
    out.sort(key=lambda e: (e['received'], e['mid'], TIPY.index(e['tip']), e['cel'] or '', e['klyuch']))   # не по порядку записи: итог от него не зависит
    return out


def _tsel_sovpadaet(cel_otmeny, cel_razresheniya):
    return cel_otmeny in (OTMENA_VSEGO, cel_razresheniya)


def deistvuyushchie(c, provajder=None, na=None):
    """Что действует сейчас. → {provajder: dict(razresheno=[…], otmeneno=[…], namereniya=[…], popolneniya=[…], ostatok=…|None, proverit=[…])}.
    na — момент проверки (ISO UTC, для срока разрешения); по умолчанию срок не проверяется. Остаток НЕ выводится из пополнений."""
    res = {}
    vse = sobytiya(c)
    po_klyuchu = {e['klyuch']: e for e in vse}
    zameneny = {e['zamenyaet'] for e in vse if e['zamenyaet']}                 # событие, на которое ссылается другое (замена/отмена), своего веса не имеет
    for e in vse:
        p = res.setdefault(e['provajder'], dict(razresheno=[], otmeneno=[], namereniya=[], popolneniya=[], ostatok=None, proverit=[]))
        if e['perepisano']:
            p['proverit'].append(dict(sobytie=e['klyuch'], prichina='слово владельца переписано после записи события — перечитать'))
        t = e['tip']
        if e['klyuch'] in zameneny:
            continue
        if t == 'namerenie':
            p['namereniya'].append(e)
        elif t == 'popolnenie':
            p['popolneniya'].append(e)
        elif t == 'podtverzhdenie':
            if p['ostatok'] is None or e['na_moment'] >= p['ostatok']['na_moment']:
                p['ostatok'] = e
        elif t == 'razreshenie':
            dub = [x for x in p['razresheno'] if x['cel'] == e['cel'] and x['received'] == e['received'] and (x['summa'], x['valyuta']) != (e['summa'], e['valyuta'])]
            if dub:
                p['proverit'].append(dict(sobytie=e['klyuch'], prichina=f"два разных потолка на «{e['cel']}» в одно время"))
            p['razresheno'].append(e)
        elif t == 'otmena':
            zam = po_klyuchu.get(e['zamenyaet'])
            cel = e['cel'] or (zam and zam['cel'])
            if not cel:
                p['proverit'].append(dict(sobytie=e['klyuch'], prichina='отмена: цель не названа и заменяемого разрешения нет'))
            else:
                p['razresheno'] = [x for x in p['razresheno'] if not _tsel_sovpadaet(cel, x['cel'])]
                p['otmeneno'] = [x for x in p['otmeneno'] if x['cel'] != cel] + [dict(e, cel=cel)]
    for p in res.values():
        if na:
            p['razresheno'] = [x for x in p['razresheno'] if not x['srok'] or x['srok'] >= na]
    return res if provajder is None else {provajder: res[provajder]} if provajder in res else {}


def mozhno_platit(c, provajder, cel, summa, valyuta, na=None):
    """Можно ли начинать платное действие по цели. → (да|нет, причина). Без события-разрешения — нет; неясное по провайдеру — нет; сверх потолка — нет.
    Пополнение и намерение разрешением не считаются; остаток не проверяется (его знает только провайдер — podtverzhdenie)."""
    p = deistvuyushchie(c, provajder, na).get(provajder)
    if not p:
        return False, f'по {provajder} нет ни одного слова владельца — спросить, не предполагать'
    if p['proverit']:
        return False, f"по {provajder} неясно ({p['proverit'][0]['prichina']}) — платное приостановлено до проверки"
    for x in p['otmeneno']:
        if x['cel'] in (OTMENA_VSEGO, cel) and not any(r['cel'] == cel and (r['received'], r['mid']) > (x['received'], x['mid']) for r in p['razresheno']):
            return False, f"цель «{cel}» отменена владельцем (слово {x['mid']})"
    r = next((x for x in reversed(p['razresheno']) if x['cel'] == cel), None)
    if not r:
        return False, f"на «{cel}» разрешения владельца нет (пополнение и намерение разрешением не считаются)"
    if r['summa'] is not None and (valyuta != r['valyuta'] or summa > r['summa']):
        return False, f"сверх разрешённого: потолок {r['summa']} {r['valyuta']} (слово {r['mid']})"
    return True, f"разрешено словом {r['mid']}"


def est_sobytiya(c, provajder):
    return bool(c.execute("SELECT 1 FROM history WHERE kind=? AND json_extract(details,'$.provajder')=?", (KIND, provajder)).fetchone())


def _summa(e):
    return 'без предела' if e['summa'] is None else f"{e['summa'] / 100:g} {e['valyuta']}"


def rezyume(c, na=None):
    """Короткий текст «что действует по деньгам» со ссылками на события (бот/чат/номер) — для сводки, вопроса, Memory Bank. Пусто — событий нет."""
    st = deistvuyushchie(c, na=na)
    if not st:
        return ''
    out = []
    for prov, p in sorted(st.items()):
        ref = lambda e: f"{e['bot']}/{e['chat']}/{e['mid']}"   # noqa: E731
        ost = p['ostatok']
        chasti = [('остаток ' + _summa(ost) + f" на {ost['na_moment']} по данным провайдера") if ost else 'остаток неизвестен (провайдер не читался)']
        chasti += [f"разрешено «{x['cel']}» до {_summa(x)}" + (f" до {x['srok']}" if x['srok'] else '') + f" [{ref(x)}]" for x in p['razresheno']]
        chasti += [f"отменено «{x['cel']}» [{ref(x)}]" for x in p['otmeneno']]
        chasti += [f"со слов владельца пополнено {_summa(x)} [{ref(x)}] — это не разрешение" for x in p['popolneniya']]
        chasti += [f"намерение [{ref(x)}]" for x in p['namereniya'] if not any(q['received'] > x['received'] for q in p['popolneniya'])]
        chasti += [f"❗ проверить: {x['prichina']}" for x in p['proverit']]
        out.append(f'{prov}: ' + '; '.join(chasti))
    return '\n'.join(out)


def kratko(c, na=None):
    """Одна строка для сводки: что действует по деньгам (без ссылок). Событий нет — пусто (строка не выводится)."""
    out = []
    for prov, p in sorted(deistvuyushchie(c, na=na).items()):
        ch = ['остаток ' + _summa(p['ostatok']) if p['ostatok'] else 'остаток неизвестен']
        ch += ['разрешено «' + x['cel'] + '»' for x in p['razresheno']] + ['отменено «' + x['cel'] + '»' for x in p['otmeneno']]
        ch += ['❗ проверить'] if p['proverit'] else []
        out.append(prov + ' ' + ', '.join(ch))
    return ('💰 по словам владельца: ' + ' · '.join(out)) if out else ''


def vyvesti_fakty(c, nachalo=''):
    """Строки в формате ручного файла фактов (`fakty-vladeltsa.tsv`: дата_время<TAB>TG<TAB>факт<TAB>до_когда), собранные ИЗ базы: файл — производный,
    не второй источник; править события — только записью в базу."""
    out = []
    for e in sobytiya(c):
        t = e['received'][:16].replace('T', ' ')
        out.append('\t'.join((t, str(e['mid']), f"{e['provajder']} · {e['tip']} · {e['cel'] or '-'}" + (f" · {_summa(e)}" if e['summa'] is not None else '')
                              + f" — {e['osnovanie']}", e['srok'] or 'до отмены')))
    return nachalo + '\n'.join(out) + ('\n' if out else '')


if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser(description='действующие решения владельца по деньгам (только чтение)')
    a.add_argument('db')
    x = a.parse_args()
    with s.tx(x.db, True) as c:
        print(rezyume(c) or 'событий владельца в базе нет')
