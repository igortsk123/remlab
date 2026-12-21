#!/usr/bin/env python3
"""AD2 · ПРОВЕРКА «МОЖНО ЛИ» — ОДНА для всех платных действий (аудит 17 п. 4–5; аудит Astra P0-1…P0-4, Б1–Б3, Б7; владелец TG 4093).

Зачем: слова владельца про деньги (vladelec.py) и состояние журналов (dozapis.kontrol) должны не лежать в базе, а останавливать действие.
Раньше проверка была отдельной функцией, которую никто не вызывал (Astra Б3). Теперь проверка стоит ВНУТРИ комплектных resources.order и resources.claim
(`vhod_order`/`vhod_claim` этого модуля; обход невозможен — слово директора TG 4093 «❓29 да», хеши комплекта в test_ad2_kak_komplekt.py обновлены), а `mozhno` вызывают также выдача поручения
(`poruchenie.vydat(platnoe=…)`), выпуск указаний (`ukazaniya.vypustit(platnoe=…)`) и обе сводки (строка «платное стоит: причина»).

`mozhno(c, provajder, cel, summa, valyuta, …)` → dict(ok, prichiny, istochnik, srok, limit_operacii, limit_obshchij, mashin, potracheno, zarezervirovano,
kontrol). Ставит стоп (ok=False, причины списком), если ХОТЬ ЧТО-ТО неясно:
  • слова владельца: нет разрешения / отмена / срок / сумма не указана или отрицательная / сверх потолка (операции и общего) / неясное (`proverit`);
  • финансовое слово владельца, которое никто не разобрал (`finansovye_slova`) — по тому провайдеру, а если он не определён — по всем;
  • потраченное + зарезервированное + запрос больше общего потолка; расход неизвестен (резерв без верхней границы);
  • активных машин по цели уже столько, сколько разрешено;
  • перед запуском нужен остаток провайдера (не старше суток) и он меньше запроса;
  • контроль журналов (`ad2.kontrol`, пишет каждая дозапись): нет, старше 90 мин, срез не завершён, журнал недоступен/пуст при записях в базе, пропуски,
    потерянные правки, лишние записи, дубли, принятое начало файла изменилось.
Деньги — целые центы (USD); в операциях (`costs`, `r11.reserve`) — микро-доллары, 1 цент = 10 000.
"""
import json
import os
import sys
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402
import vladelec as v  # noqa: E402

PLATNYE = ('salad', 'clore', 'vercel')
SVEZHEST_KONTROLYA = timedelta(minutes=90)
MIKRO_V_CENT = 10_000
KIND_PLAT = 'ad2.plat'
OPERACII_ZHIVYE = ('queued', 'inflight', 'unknown')


def _nachala(c):
    """{(source, строка): начало текста} для слов владельца из журналов."""
    import import_tekushchee as imp
    return {(src, n): json.loads(raw).get('nachalo') for src, n, raw in
            c.execute(f"SELECT source,line,raw FROM legacy WHERE source IN ({','.join('?' * len(imp.ZHURNALY))}) AND raw LIKE '%\"msg\"%'", tuple(imp.ZHURNALY))}


def _provajder_slova(tekst):
    t = (tekst or '').lower()
    nashli = [p for p, slova in v.SLOVA_PROVAJDEROV.items() if any(x in t for x in slova)]
    return nashli[0] if len(nashli) == 1 else None


def finansovye_slova(c, provajder=None):
    """Слова владельца о деньгах, по которым нет ни события, ни разбора директором (штатная очередь ручной проверки; Astra В5, P0-3).
    Считаются только слова ПОСЛЕ начала контроля (самое раннее событие владельца в базе). provajder=None — все; иначе — слова этого провайдера
    и слова, чей провайдер не определён (они стоят платному по всем). → [dict(id, bot, chat, mid, rev, received, nachalo, provajder)]."""
    import import_tekushchee as imp
    ev = v.sobytiya(c)
    if not ev:
        return []
    nach = min(e['t'] for e in ev if e['bot'] not in ('provajder', 'direktor')) if any(e['bot'] not in ('provajder', 'direktor') for e in ev) else None
    if nach is None:
        return []
    razobrano = {}
    for e in ev:
        if e['bot'] not in ('provajder', 'direktor'):
            razobrano[(e['bot'], e['chat'], str(e['mid']))] = max(razobrano.get((e['bot'], e['chat'], str(e['mid'])), 0), e['rev'])
    for (raw,) in c.execute('SELECT details FROM history WHERE kind=?', (v.KIND_RESHENIE,)):
        d = json.loads(raw)
        b = c.execute('SELECT bot,chat,mid FROM inbox WHERE id=?', (d['msg'],)).fetchone()
        if b:
            razobrano[tuple(b)] = max(razobrano.get(tuple(b), 0), d['rev'] or 0)
    teksty = _nachala(c)
    out = []
    for i, bot, chat, mid, rev, ref, rec in c.execute("SELECT id,bot,chat,mid,rev,body_ref,received FROM inbox ORDER BY received, id"):
        if v.vremya(rec) <= nach or (bot, chat, mid) in razobrano and razobrano[(bot, chat, mid)] >= rev:
            continue
        txt = teksty.get((ref.split('/')[0], imp.stroka_ref(ref)))
        if not txt or not v.DENGI.search(txt):
            continue
        p = _provajder_slova(txt)
        if provajder is None or p in (None, provajder):
            out.append(dict(id=i, bot=bot, chat=chat, mid=int(mid), rev=rev, received=rec, nachalo=txt, provajder=p))
    return out


def _centy(micros):
    return -(-micros // MIKRO_V_CENT)


def plat_sobytiya(c, provajder, cel=None):
    out = []
    for subj, raw in c.execute('SELECT subject,details FROM history WHERE kind=? ORDER BY seq', (KIND_PLAT,)):
        d = json.loads(raw)
        if d['provajder'] == provajder and (cel is None or d['cel'] == cel):
            out.append(dict(d, op=subj))
    return out


def raskhod(c, provajder, cel, isklyuchit_op=None):
    """(потрачено, зарезервировано, неизвестно) в центах по операциям, созданным через `order` этого модуля. Неизвестно — число операций, у которых
    нет верхней границы расхода (их нельзя вычесть из потолка)."""
    potracheno = zarez = neizv = 0
    for e in plat_sobytiya(c, provajder, cel):
        if e['op'] == isklyuchit_op:
            continue
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        platno = sum(n for n, in c.execute('SELECT micros FROM costs WHERE op=?', (e['op'],)))
        potracheno += _centy(platno) if platno > 0 else 0
        final = c.execute("SELECT 1 FROM history WHERE kind='r11.final' AND subject=?", (e['op'],)).fetchone()
        if st and st[0] in ('cancelled', 'failed') or final:
            continue
        if e.get('upper') is None:
            neizv += 1
        else:
            zarez += max(0, _centy(e['upper']) - (_centy(platno) if platno > 0 else 0))
    return potracheno, zarez, neizv


def mashin_zanyato(c, provajder, cel, isklyuchit_op=None):
    n = 0
    for e in plat_sobytiya(c, provajder, cel):
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        if e['op'] != isklyuchit_op and st and st[0] in OPERACII_ZHIVYE:
            n += 1
    return n


def kontrol_prichiny(c, na=None, dlya_peredachi=False):
    """Причины стопа по контролю журналов — последняя запись `ad2.kontrol`. Пусто — контроль свежий и чистый."""
    n = v.vremya(na, 'na') if na else v.seychas()
    row = c.execute("SELECT details,at FROM history WHERE kind='ad2.kontrol' ORDER BY seq DESC LIMIT 1").fetchone()
    if not row:
        return ['контроль журналов ни разу не записан — нужна дозапись свежего среза (dozapis.py)']
    d = json.loads(row[0])
    why = []
    vozrast = n - v.vremya(row[1], 'at')
    if vozrast > SVEZHEST_KONTROLYA:
        why.append(f'контроль журналов старый: срез {d["srez"]}, записан {row[1][:16]}Z — нужен свежий срез и дозапись')
    if not d.get('zaversheno'):
        why.append(f'срез {d["srez"]} не завершён: {d.get("prichina")}')
    for z in d['zhurnaly']:
        nazv = f"журнал {z['bot']}"
        if z['status'] in ('nedostupen', 'net_v_srese'):
            why.append(f'{nazv}: {"недоступен" if z["status"] == "nedostupen" else "нет в срезе"} — платное и передача стоят, пока журнал не прочитан')
        elif z['status'] == 'pust' and z['v_baze']:
            why.append(f'{nazv}: файл пуст, а в базе {z["v_baze"]} слов — журнал обнулён?')
        for k, t in (('propuski', 'не принято слов'), ('propuski_redakcij', 'потеряно правок'), ('lishnie_v_baze', 'лишних записей в базе'), ('dubli_v_baze', 'дублей в базе')):
            if z[k]:
                why.append(f'{nazv}: {t} — {z[k]}')
        if not z['prefiks_ok']:
            why.append(f'{nazv}: принятое начало файла изменилось (журнал переписан)')
        if dlya_peredachi and z['hvost_oborvan']:
            why.append(f'{nazv}: последняя строка не дописана')
    return why


def mozhno(c, provajder, cel, summa, valyuta, *, na=None, mashin=1, isklyuchit_op=None):
    """ОДНА проверка «можно ли» (см. шапку). summa — центы. Сомнение — стоп с причиной."""
    r = v.razresheno(c, provajder, cel, summa, valyuta, na)
    why = r['prichiny']
    pot, zar, neizv = raskhod(c, provajder, cel, isklyuchit_op)
    r.update(potracheno=pot, zarezervirovano=zar)
    if r['ok'] or r.get('istochnik'):
        p = v.sostoyanie(c, na, provajder).get(provajder)
        potolki = [x for x in (r.get('limit_obshchij'), _potolok_razresheniya(p, cel)) if x is not None]
        if neizv and potolki:
            why.append(f'есть {neizv} операц. без верхней границы расхода — общий потолок посчитать нельзя')
        elif potolki and type(summa) is int and pot + zar + summa > min(potolki):
            why.append(f'общий потолок {min(potolki) / 100:g} {valyuta}: потрачено {pot / 100:g} + в резерве {zar / 100:g} + запрос {summa / 100:g} — больше')
        zan = mashin_zanyato(c, provajder, cel, isklyuchit_op)
        if r.get('mashin') is not None and zan + mashin > r['mashin']:
            why.append(f'машин по «{cel}» уже {zan}, разрешено {r["mashin"]}')
        if r.get('balans_pered_zapuskom'):
            o = p['ostatok']
            if not o:
                why.append('перед запуском нужен остаток провайдера не старше суток — подтверждения нет или оно устарело')
            elif o['valyuta'] != valyuta or (type(summa) is int and o['summa'] < summa):
                why.append(f"остаток по провайдеру {o['summa'] / 100:g} {o['valyuta']} на {o['na_moment'][:16]} — меньше запроса")
    why += kontrol_prichiny(c, na)
    r['kontrol'] = not kontrol_prichiny(c, na)
    r['ok'] = not why
    return r


def tekst(r):
    return 'можно: ' + (r.get('istochnik') or '') if r['ok'] else 'стоп: ' + '; '.join(r['prichiny'])


def stop_obshchij(c, na=None):
    """Общие причины стопа платного без привязки к цели — для строки сводки: контроль журналов, неразобранные финансовые слова, неясное по провайдерам."""
    why = kontrol_prichiny(c, na)
    for w in finansovye_slova(c, None)[:3]:
        why.append(f"финансовое слово {w['bot']}/{w['mid']} не разобрано")
    for prov, p in v.sostoyanie(c, na).items():
        why += [f"{prov}: {x['prichina']}" for x in p['proverit'][:2]]
    return why


def _potolok_razresheniya(p, cel):
    for x in (p or {}).get('razresheno', []):
        if x['cel'] == cel and x['summa'] is not None:
            return x['summa']
    return None


# ---------- платные операции: проверка ВНУТРИ комплектных resources.order/claim (Z109, Astra Б3; слово директора TG 4093 «❓29 да») ----------

KIND_STEND = 'ad2.stend'


def pometit_stend(c):
    """ТОЛЬКО стенды репетиции и тесты на копиях/временных базах (f_ispolnenie.repeticiya, scenarii.e15): платное там — имитатор провайдера, проверка слов
    владельца не нужна. Метка пишется в `history`; в боевой базе её нет и вызывать это там нельзя (структурный тест: вызывают только эти два стенда)."""
    if not c.execute('SELECT 1 FROM history WHERE kind=?', (KIND_STEND,)).fetchone():
        s.audit(c, KIND_STEND, 'stend', 'stend', prichina='репетиция/стенд: платное — имитатор провайдера')


def _stend(c):
    return bool(c.execute('SELECT 1 FROM history WHERE kind=?', (KIND_STEND,)).fetchone())


def vhod_order(c, item, permit, provider, cel, upper, mashin=1):
    """Вызывается из resources.order до создания операции. Платная операция без проверки не создаётся. → dict для записи `ad2.plat` | None (стенд / повтор)."""
    if _stend(c):
        return None
    s.check(provider in PLATNYE and cel, 'платное: провайдер из списка и цель (cel) обязательны')
    prev = c.execute('SELECT id FROM operations WHERE intent=?', (s.sha(s.encode(['r11', item, permit])),)).fetchone()
    if prev and c.execute('SELECT 1 FROM history WHERE kind=? AND subject=?', (KIND_PLAT, prev[0])).fetchone():
        return None
    s.check(upper is not None and type(upper) is int and upper >= 0, 'платная операция без верхней границы расхода не создаётся')
    r = mozhno(c, provider, cel, _centy(upper), 'USD', mashin=mashin)
    s.check(r['ok'], 'платное не разрешено: ' + '; '.join(r['prichiny']))
    return dict(provajder=provider, cel=cel, upper=upper, summa=_centy(upper), istochnik=r['istochnik'])


def posle_order(c, t, op, vh):
    if vh and not c.execute('SELECT 1 FROM history WHERE kind=? AND subject=?', (KIND_PLAT, op)).fetchone():
        s.audit(c, KIND_PLAT, op, t[2], **vh)


def vhod_claim(c, op):
    """Вызывается из resources.claim до взятия в работу: проверка повторяется В МОМЕНТ взятия (слова владельца и журналы могли измениться)."""
    if _stend(c):
        return
    row = c.execute('SELECT target FROM operations WHERE id=?', (op,)).fetchone()
    s.check(row, 'операции нет')
    if row[0] in PLATNYE:
        e = c.execute('SELECT details FROM history WHERE kind=? AND subject=?', (KIND_PLAT, op)).fetchone()
        s.check(e, 'платная операция создана мимо проверки «можно ли» — не берётся')
        d = json.loads(e[0])
        r = mozhno(c, d['provajder'], d['cel'], d['summa'], 'USD', isklyuchit_op=op)
        s.check(r['ok'], 'платное не разрешено сейчас: ' + '; '.join(r['prichiny']))


def order(c, t, job, version, permit, item, provider, upper, *, cel, external=None, mashin=1):
    """Совместимое имя: то же, что resources.order с целью (проверка стоит внутри комплектной функции)."""
    import resources as r11
    return r11.order(c, t, job, version, permit, item, provider, upper, external=external, cel=cel, mashin=mashin)


def claim(c, t, op, *, external=None):
    import resources as r11
    return r11.claim(c, t, op, external=external)


def pereschitat_ochered(c, provajder, na=None):
    """После отмены/ограничения/нового слова владельца: операции провайдера в очереди, которым проверка уже отказывает, → `review` (триггер op_guard
    разрешает queued→review); взять их нельзя. → список (операция, причина)."""
    out = []
    for e in plat_sobytiya(c, provajder):
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        if st and st[0] == 'queued':
            r = mozhno(c, provajder, e['cel'], e['summa'], 'USD', na=na, isklyuchit_op=e['op'])
            if not r['ok']:
                c.execute("UPDATE operations SET status='review' WHERE id=? AND status='queued'", (e['op'],))
                s.audit(c, 'ad2.plat.stop', e['op'], 'proverka', provajder=provajder, cel=e['cel'], prichiny=r['prichiny'][:3])
                out.append((e['op'], r['prichiny'][0]))
    return out


def zavershit_srez(papka):
    """ТОЛЬКО для стендов и тестов: довести папку до завершённого среза, как srez.sh — недописанный хвост журналов отрезан (в базу он не входит),
    недостающие журналы принимающих ботов созданы пустыми (на базе без их слов это допустимо), SHA256SUMS записан последним. Боевой срез делает srez.sh."""
    import hashlib
    import import_tekushchee as imp
    os.makedirs(papka, exist_ok=True)
    for imya, _ in imp.ZHURNALY.values():
        p = os.path.join(papka, imya)
        if os.path.exists(p):
            raw = open(p, 'rb').read()
            open(p, 'wb').write(raw[:raw.rfind(b'\n') + 1])
        elif not os.path.exists(p + '.nedostupen'):
            open(p, 'wb').close()
    with open(os.path.join(papka, 'SHA256SUMS'), 'w', encoding='utf-8') as f:
        for imya in sorted(x for x in os.listdir(papka) if x != 'SHA256SUMS'):
            f.write(f"{hashlib.sha256(open(os.path.join(papka, imya), 'rb').read()).hexdigest()}  {imya}\n")
    return papka


def srez_iz_bazy(db, papka):
    """ТОЛЬКО для стендов: журналы, как они принесены в базу (legacy), → завершённый срез. Так стенд передаёт роль, не обходя проверку журналов."""
    import import_tekushchee as imp
    os.makedirs(papka, exist_ok=True)
    with s.tx(db, True) as c:
        for zs, (imya, _) in imp.ZHURNALY.items():
            rows = c.execute('SELECT raw FROM legacy WHERE source=? GROUP BY line ORDER BY line', (zs,)).fetchall()
            open(os.path.join(papka, imya), 'w', encoding='utf-8').write(''.join(r[0] + '\n' for r in rows))
    return zavershit_srez(papka)


if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser(description='можно ли платное действие (только чтение)')
    a.add_argument('db')
    a.add_argument('provajder')
    a.add_argument('cel')
    a.add_argument('summa', type=int, help='центы')
    a.add_argument('--valyuta', default='USD')
    a.add_argument('--na')
    x = a.parse_args()
    with s.tx(x.db, True) as c:
        r = mozhno(c, x.provajder, x.cel, x.summa, x.valyuta, na=x.na)
        print(tekst(r))
        sys.exit(0 if r['ok'] else 2)
