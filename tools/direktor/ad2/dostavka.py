#!/usr/bin/env python3
"""AD2 · АДАПТЕР ДОСТАВКИ через того же бота (T-20261217-ai-director-2, §2 п. 3 perekluchenie.md; директор 17.12 23:06).

Второго приёмника нет: в Telegram AD2 не ходит. Выпуск замораживает и выдаёт текст сервис (dispatcher комплекта), отправляет его
действующая сессия директора своим ботом, номер сообщения бота возвращается квитанцией `dispatcher.receipt`.

    dostavka.py vydat      БАЗА --sessiya S --poluchatel БОТ/ЧАТ [--seychas ISO] [--papka P]
        наблюдение слота (если ещё нет) → release (freeze = сводка из базы) → claim_report (inflight) → текст в файл P/<слот>.md.
        Печатает JSON {vypusk, fayl (короткая сводка владельцу, 5–8 строк — её и замораживает выпуск), fayl_plan (полная — в /plan), strok};
        --vopros «❓ 118 · вопрос — советую …» (повторяемый, без номера задачи; номер можно не давать; формат строгий, в сообщение ≤ 3, прочие и не по формату — в /plan) — строки ❓
        директора в конец короткой сводки, место под них оставляется; счётчики (принято N из M, состав, не видно, решения, сбои) владельцу НЕ идут —
        в JSON `schetchiki`/`direktoru`, в журнал obhod-schetchiki.jsonl и в stderr «ДИРЕКТОРУ (AD2)» (Z104); выпуска нет (тихие часы, слот уже выпущен, прошлый не подтверждён) — {vypusk: null, pochemu}.
        --po-prosbe TG (Z76 п. 1) — по просьбе владельца: выпуск в любое время, в тихие часы тоже; номер TG — основание, пишется в журнал (ad2.vypusk_po_prosbe). Без ключа тихие часы режут выпуск, как раньше.
    dostavka.py kvitanciya БАЗА ВЫПУСК [НОМЕР] --poluchatel БОТ/ЧАТ [--transport ФАЙЛ]
        квитанция — из ответа транспорта (transport.py; аудит 16 п. 5): номер, чат, текст и попытку берёт из записи разговора сессии.
        Номер в команде — только для сверки: разошёлся — записан тот, что вернул бот. Ответа нет — выпуск unknown (код 4), а не «доставлен».
        ФАЙЛ — вывод `transport.py sobrat` с машины директора, если сессия не на этой машине.
    dostavka.py popravka   БАЗА ВЫПУСК --poluchatel БОТ/ЧАТ [--transport ФАЙЛ]
        прежняя квитанция с неверным номером: строка доставки остаётся, верный номер — отдельным событием ad2.popravka_kvitancii.
    dostavka.py temy-kvitanciya МАНИФЕСТ [--transport ФАЙЛ]
        Z165-n4 (группа): сверка сообщений в темы (чат + message_thread_id + текст) по записи разговора; подтверждённое запоминается — блок, что не менялся, в тему повторно не идёт.
        Получатель «auto» — по настройке gruppa-temy.tsv (gruppa.py); в группе короткий выпуск идёт БЕЗ «Детально» (общее сообщение), блоки направлений — файлами <слот>-tema-N.md, ответ vydat содержит gruppa.
    dostavka.py plan-zapisan БАЗА ВЫПУСК ФАЙЛ_ПЛАНА КУДА — полный план того же снимка в файл кнопки /plan (свой канал, не уведомление).
    dostavka.py ne-doshlo  БАЗА ВЫПУСК --osnovanie «…» — ответа транспорта так и нет: закрыть НЕподтверждённым (failed), завершения пойдут снова.
    dostavka.py ne-doshlo  БАЗА ВЫПУСК|poslednij --po-slovu-vladelca TG   — выпуск по слову владельца не отправляли: закрыть как «не доставлен» (queued/inflight/unknown), следующий выйдет;
                           без слова владельца — только unknown и --osnovanie «…».
    dostavka.py poteryan   БАЗА ВЫПУСК     — отправка была, ответа нет (unknown): новый выпуск не создаётся до квитанции.
    dostavka.py plan       БАЗА            — /plan = текст последнего ПОДТВЕРЖДЁННОГО выпуска (dispatcher.plan).

Полномочия: --sessiya должна совпасть с действующей сессией базы (mode=active); иначе отказ — старая сессия ничего не выпускает.
Получатель (dispatcher.TARGET) задаётся при запуске, файл комплекта не меняется; имитатор комплекта demo-bot/demo-owner — только в тестах.
"""
import argparse
import contextlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import gruppa as gr  # noqa: E402
import sqlite_vybor  # noqa: E402,F401  — до store
import bulletin  # noqa: E402
import d_repeticiya as rep  # noqa: E402
import dispatcher as d  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import otvety as ot  # noqa: E402
import pokazano as pk  # noqa: E402
import resheniya as rs  # noqa: E402
import sostav as sg  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402
import transport as tr  # noqa: E402
import voprosy as vp  # noqa: E402


CHTO_DELAT = {
    'unknown': 'отправка была, ясного ответа Telegram нет — не отправлять повторно; проверить глазами и повторить kvitanciya',
    'net_dannyh': 'записи разговора с этим выпуском на этой машине нет — снять transport.py sobrat на машине директора и передать --transport',
    'drugoj': 'владельцу ушёл другой текст — выпуск закрыт как недоставленный, завершения пойдут в следующий',
    'otkaz': 'Telegram отклонил сообщение — исправить разметку (format: text) и отправить тот же файл ещё раз',
    'ne_otpravlen': 'отправки этого текста нет — отправить файл выпуска как есть и повторить kvitanciya'}


def poluchatel(p):
    p = gr.razreshit(p)                                              # Z165-n4: «auto» — адрес по настройке (группа или запасной, личка)
    s.check(p and '/' in p and p != 'demo-bot/demo-owner' or os.environ.get('AD2_IMITATOR') == '1', 'получатель БОТ/ЧАТ; имитатор — только в тестах')
    d.TARGET = p


def token(c, sessiya):
    t = s.token(c)
    s.check(t[2] == sessiya, 'сессия не действующая — выпуск только у действующего директора')
    s.auth(c, t)
    return t


@contextlib.contextmanager
def bez_tihih_chasov(vkl):
    """Z76 п. 1: на время выпуска по просьбе владельца dispatcher.publication не режет тихие часы (слот считается так же). dispatcher.py — файл комплекта
    с хешем в test_ad2_kak_komplekt, править его нельзя: подменяем функцию модуля и возвращаем на место. Процесс — один обход, потоков нет."""
    if not vkl:
        yield
        return
    staraya = d.publication
    d.publication = lambda now: d.stamp(d.latest(now))
    try:
        yield
    finally:
        d.publication = staraya


def vydat(db, sessiya, now, papka, *, okna=None, koren=None, voprosy=(), zapisi=None, po_prosbe=None, slova=None):
    """po_prosbe — номер TG просьбы владельца (Z76 п. 1): выпуск в любое время, тихие часы не режут; основание — в журнал (ad2.vypusk_po_prosbe).
    Без ключа — как раньше: до quiet_from и не раньше resume."""
    if po_prosbe is not None:
        po_prosbe = str(po_prosbe).strip()
        s.check(po_prosbe and len(po_prosbe) <= 40 and po_prosbe.splitlines() == [po_prosbe], 'по просьбе владельца — нужен номер TG (--po-prosbe 5667)')
    with s.tx(db, True) as c:
        t = token(c, sessiya)
    slot = d.stamp(d.latest(now))
    proshlyj = sverit_proshlyj(db, slot, zapisi)
    with s.tx(db, True) as c:
        est = c.execute('SELECT 1 FROM cycles WHERE profile=? AND slot_utc=?', (d.PROFILE, slot)).fetchone()
    if not est:
        nab.sobrat(db, now, okna=okna, koren=koren, token=t)
    with s.tx(db) as c:
        token(c, sessiya)
        proch = {}
        sost_, sha_, prichina_ = sg.zagruzit()
        sg.zapomnit(c, sha_, sost_, prichina_)                          # смена файла состава (весов) — событие ad2.sostav
        voprosy, k_zapisi, zametki_q = vp.rasschitat(c, list(voprosy), now, slova=ot.prochitat() if slova is None else slova)        # Z110 п. 6: открытые вопросы идут в каждый выпуск, пока не отвечены; запись — когда выпуск создан
        gotovoe = rs.rezhimy()['svodka_gotovoe']
        gotovoe = gotovoe if gotovoe in ('off', 'vkl') else 'ten'                   # Z76 (Astra к1 п.7, A23): off — выпуск без тени (раньше off превращался в ten и писал строку тени); всё прочее — ten, как раньше. Пункт svodka_gotovoe (pokazano.py): ten — текст прежний, считается и пишется в журнал; vkl — готовое один раз
        pokaz = {}
        tekst = '\n'.join(sv.kratkaya_iz_bazy(c, now, voprosy, proch=proch, poluchatel=d.TARGET, shablon=True, gotovoe=gotovoe, pokaz=pokaz))   # владельцу: строка на задачу, ≤ MAKS_STROK (Z104); счётчики — в proch
        # полное — в /plan: тот же снимок, свой состав и своё подтверждение (plan-zapisan); чтение /plan — не уведомление
        snimok = s.sha(s.encode([slot, nab.posl_batch(c, 'D03')]))[:8]
        eshche_q = proch['voprosy_plan'] + proch['voprosy_ne_po_formatu']
        if proch['voprosy_plan']:                                   # Z165-n3 (28.12 11:02: ❓467–470 директор подал, в сообщение они не вошли — места заняли открытые 454/460/461, а директору ни слова)
            nom = lambda L: ', '.join(re.findall(r'❓\s*(\d+)', ' '.join(L)))     # noqa: E731
            v_soobshch = [x for x in tekst.replace('\\', '').splitlines() if x.startswith('❓')]
            zametki_q = list(zametki_q) + [f'❓ {nom(proch["voprosy_plan"])} владельцу в сообщение НЕ вошли — только в /plan: в сообщении не больше {sv.MAKS_VOPROSOV} вопросов, новые '
                                           f'(с большими номерами) первыми; сейчас в сообщении {nom(v_soobshch)}, а в /plan остались прежние. Чтобы вернуть их владельцу — закрой лишнее (dostavka.py vopros-snyat) или подай заново с новым номером']
        polnyj = '\n'.join(sv.kratkaya_iz_bazy(c, now, voprosy, proch={}, poluchatel=d.TARGET, shablon='plan')       # тот же вид + «как считается»…
                          + [''] + sv.sobrat(c, now, md=True, schetchiki=False, poluchatel=d.TARGET)                        # …и все задачи по разделам (по ним сверяет c_obhod.sverka)
                          + ([sv.esc('❓ ещё вопросы владельцу (в сообщение не вошли):', True)] + [sv.esc(x, True) for x in eshche_q] if eshche_q else [])
                          + [sv.esc(f'снимок {now.astimezone(sv.LONDON):%d.%m %H:%M} · {snimok}', True)]) + '\n'
        nastr = gr.prochitat()
        gs = gr.sobrat(tekst, polnyj, str(papka), nastr) if gr.eto_gruppa(d.TARGET, nastr) else None      # Z165-n4: получатель — группа: общее без «Детально», блоки направлений — по темам
        if gs:
            tekst = gs['obshchee']
        sostav = dict(snimok=snimok, gotovye=sorted(sv.gotovye_v_tekste(tekst)), plan_sha=s.sha(polnyj), plan_gotovye=sorted(sv.gotovye_v_tekste(polnyj)),
                      schet=proch['plan'],                                  # счётчики плана дня — в снимок выпуска (аудит), не в текст
                      pokazano=pokaz.get('vyvedeny', []) if gotovoe == 'vkl' else [],   # «готовое один раз»: что ВОШЛО в текст (показанным станет по квитанции)
                      pokazano_otkryto=pokaz.get('otkryto', []))                    # …и что в этом выпуске ещё открыто (снимает прежнее «показано» — возврат)
        if not po_prosbe and not bulletin.P['resume'] <= f'{now.astimezone(sv.LONDON):%H:%M}' < bulletin.P['quiet_from']:
            return dict(vypusk=None, pochemu=f"тихие часы с {bulletin.P['quiet_from']} (P-073): обычной сводки нет, аварию директор пишет сам; по просьбе владельца — --po-prosbe <номер TG>", proshlyj=proshlyj)
        if gotovoe == 'vkl' and pokaz.get('nulevaya') and 'nulevaya_klyuchi' in pokaz:      # ❓2 плана: при первом выпуске после включения всё принятое — уже показано
            pk.zapisat_nulevuyu(c, d.TARGET, pokaz['nulevaya_klyuchi'])
        with bez_tihih_chasov(po_prosbe):
            rid = d.release(c, t, now, freeze=rep.freezer(tekst, now, gotovye=set(sostav['gotovye']), dop=sostav))
        if rid and po_prosbe:
            s.audit(c, 'ad2.vypusk_po_prosbe', rid, tg=po_prosbe, vremya=f'{now.astimezone(sv.LONDON):%d.%m %H:%M}')      # основание выпуска вне обычных часов
        if not rid:
            zhdet = c.execute("""SELECT x.state,r.id FROM deliveries x JOIN reports r ON r.id=x.report WHERE r.recipient=?
                                 AND x.state IN ('queued','inflight','unknown')""", (d.TARGET,)).fetchone()
            return dict(vypusk=None, pochemu=f'прошлый выпуск не подтверждён ({zhdet[0]}): {zhdet[1]} — dostavka.py kvitanciya' if zhdet
                        else 'нет выпуска: тихие часы или слот уже выпущен', proshlyj=proshlyj)
        vp.zapisat(c, k_zapisi)
        if pokaz.get('ten'):
            proch['direktoru'] = list(proch['direktoru']) + [zhurnal_teni(pokaz['ten'], now, rid)]
        # файлы — до выдачи: не записались (нет места) — выпуск не «отправляется», а откатывается целиком
        Path(papka).mkdir(parents=True, exist_ok=True)
        fayl = Path(papka) / (slot.replace(':', '') + '.md')
        fayl.write_text(tekst + '\n', encoding='utf-8')
        fayl_plan = Path(papka) / (slot.replace(':', '') + '-plan.md')
        fayl_plan.write_text(polnyj, encoding='utf-8')
        v_gruppu = gr.zapisat_temy(str(papka), slot, rid, now.isoformat(), gs, nastr) if gs else None
        with bez_tihih_chasov(po_prosbe):
            s.check(d.claim_report(c, t, rid, now), 'выпуск просрочен')
    napr = list(proch['direktoru']) + zametki_q + [f'вопрос не по формату «❓ N · вопрос — советую …» (номер, без номера задачи): владельцу не ушёл (он в /plan): {x[:90]}'
                                                  for x in proch['voprosy_ne_po_formatu']]
    return dict(vypusk=rid, fayl=str(fayl), strok=len(tekst.splitlines()), fayl_plan=str(fayl_plan), proshlyj=proshlyj,
                schetchiki=proch['plan'], direktoru=napr, voprosov_v_plan=len(eshche_q), **({'gruppa': v_gruppu} if v_gruppu else {}))


def zhurnal_teni(t, now, rid, put=None):
    """Тень пункта svodka_gotovoe: текст владельцу прежний; здесь — что изменилось бы при включении (строка директору + журнал `svodka-gotovoe-ten.jsonl`, одна строка JSON на выпуск)."""
    f = put or rs.put('svodka-gotovoe-ten.jsonl', 'AD2_SVODKA_GOTOVOE_TEN')
    try:
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(dict(vremya=now.isoformat(timespec='seconds'), vypusk=rid, **t), ensure_ascii=False) + '\n')
        gde = f'журнал {f}'
    except OSError as e:                                           # выпуск уже заморожен — журнал его не отменяет
        gde = f'журнал не записан ({type(e).__name__})'
    return (f"ДИРЕКТОРУ (AD2): тень «готовое один раз» (svodka_gotovoe): строк {t['bylo']} → {t['stalo']}; убралось {len(t['skryto'])}, "
            f"добавилось {len(t['dobavleno'])}; {gde}")


def zhurnal_schetchikov(r, now, put=None):
    """Z104: счётчики обхода — в журнал директору, не в сообщение владельцу. Одна строка JSON на выпуск; нет выпуска — ничего."""
    if not r.get('vypusk'):
        return None
    f = put or rs.put('obhod-schetchiki.jsonl', 'AD2_SCHETCHIKI')
    z = dict(vremya=now.isoformat(timespec='seconds'), vypusk=r['vypusk'], plan=r.get('schetchiki'), direktoru=r.get('direktoru'),
             voprosov_v_plan=r.get('voprosov_v_plan'))
    try:                                                           # выпуск уже заморожен и записан — журнал его не отменяет
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(z, ensure_ascii=False) + '\n')
    except OSError as e:
        print(f'ДИРЕКТОРУ (AD2): журнал счётчиков не записан ({type(e).__name__}): {f}', file=sys.stderr)
        return None
    return z


def okno(c, rid):
    """Когда выпуск выдан и когда выдан следующий: отправка этого выпуска — между ними."""
    r = c.execute("SELECT seq,at FROM history WHERE kind='sending' AND subject=? ORDER BY seq DESC LIMIT 1", (rid,)).fetchone()
    s.check(r, 'выпуск не выдавался на отправку')
    do = c.execute("SELECT at FROM history WHERE kind='sending' AND seq>? ORDER BY seq LIMIT 1", (r[0],)).fetchone()
    return tr.t(r[1]), tr.t(do[0]) if do else None


def sverit(db, rid, zapisi=None):
    """Решение транспорта по выпуску (база не меняется)."""
    with s.tx(db, True) as c:
        r = c.execute('SELECT text,recipient FROM reports WHERE id=?', (rid,)).fetchone()
        s.check(r and r[1] == d.TARGET, 'нет такого выпуска этому получателю')
        ot, do = okno(c, rid)
    return tr.reshit(rid, r[0], d.TARGET.split('/')[1], tr.sobrat(ot, do) if zapisi is None else zapisi, ot, do)


def klyuch_kvitancii(c, rid, n, mashina):
    """Ключ квитанции выпуска. Номер сообщения у каждого бота свой (бот машины — свой чат с владельцем), поэтому один и тот же номер у выпусков РАЗНЫХ машин — не повтор
    (разбор 26.12: «номер 5799 уже у другого выпуска» — 5799 держал выпуск 20.12 бота другой машины, обход встал). Обычный ключ — [получатель, номер]. Он занят выпуском той же
    машины — Conflict, как прежде (тот же бот не выдаёт номер дважды). Занят выпуском другой машины или старой записью без машины (событие транспорта её не называет) —
    ключ [получатель, номер, машина]: читатели берут [1], прежние ключи не правятся. Машины нет — прежняя строгость."""
    prostoj = s.encode([d.TARGET, n])
    zan = c.execute('SELECT report FROM deliveries WHERE receipt=? AND report<>?', (prostoj, rid)).fetchone()
    if not zan:
        return prostoj
    s.check(mashina, f'номер {n} уже у другого выпуска')
    ev = c.execute("SELECT details FROM history WHERE subject=? AND kind='ad2.transport' ORDER BY seq DESC LIMIT 1", (zan[0],)).fetchone()
    ta = json.loads(ev[0]).get('mashina') if ev else None
    s.check(ta != mashina, f'номер {n} уже у другого выпуска')
    klyuch = s.encode([d.TARGET, n, mashina])
    s.check(not c.execute('SELECT 1 FROM deliveries WHERE receipt=? AND report<>?', (klyuch, rid)).fetchone(), f'номер {n} уже у другого выпуска')
    return klyuch


def zapisat(c, rid, v, *, peredan=None, pozdno=False):
    """Перенести решение транспорта в состояние доставки. pozdno — выпуск прошлого слота: не отправлялся или отклонён → failed."""
    sost = c.execute('SELECT state FROM deliveries WHERE report=?', (rid,)).fetchone()[0]
    z = v['zapis'] or {}
    sobytie = dict(ishod=v['ishod'], sovpalo=v['sovpalo'], peredan=peredan, **{k: z.get(k) for k in ('nomera', 'popytka', 'sessiya', 'mashina', 'otvet_vremya')})
    sobytie.update(otpravleno=kontrolnaya_summa(c, rid, z))                # Z110 п. 2: сумма и размеры ИМЕННО отправленного текста — в историю, рядом с суммой выпуска
    if v['ishod'] == 'confirmed':
        n = z['nomera'][0]
        klyuch = klyuch_kvitancii(c, rid, n, z.get('mashina'))
        bylo = sost
        if klyuch == s.encode([d.TARGET, n]):
            d.receipt(c, rid, d.TARGET, n)
        else:                                                                # тот же номер у выпуска другой машины: те же проверки, что в d.receipt, ключ с машиной
            s.check(c.execute('SELECT recipient FROM reports WHERE id=?', (rid,)).fetchone() == (d.TARGET,))
            s.ack(c, rid, klyuch)
        if bylo != 'confirmed':
            s.audit(c, 'ad2.transport', rid, **sobytie)
            if v['povtory']:
                s.audit(c, 'ad2.povtor_otpravki', rid, nomera=v['povtory'])
        return 'confirmed'
    s.check(sost in ('inflight', 'unknown'), f'выпуск уже {sost}')
    if v['ishod'] == 'drugoj' or (pozdno and v['ishod'] in ('otkaz', 'ne_otpravlen')):
        c.execute("UPDATE deliveries SET state='failed' WHERE report=?", (rid,))
        s.audit(c, 'ad2.transport', rid, **sobytie)
        return 'failed'
    if v['ishod'] in ('unknown', 'net_dannyh') and sost == 'inflight':
        d.lost(c, rid)
        s.audit(c, 'ad2.transport', rid, **sobytie)
        return 'unknown'
    return sost


def kontrolnaya_summa(c, rid, z):
    """Z110 п. 2 (разбор №5771/№5776 по архиву аудита 17: в отправленном не оказалось строки «❗ AD2: шаг … упал» выпуска; квитанция при этом подтверждена номером).
    Для каждой подтверждаемой отправки в событие `ad2.transport` пишется: sha отправленного текста (по параметру вызова бота — запись транспорта), sha выпуска, размеры
    до разметки и после неё, число строк выпуска, не вошедших в отправленное, и их отпечатки. История append-only: прежние события не правятся. Нет записи — пусто."""
    if not z or not z.get('sha'):
        return None
    tekst = c.execute('SELECT text FROM reports WHERE id=?', (rid,)).fetchone()[0]
    nash = tr.otpechatok(tekst)
    ne_voshlo = [x for x in nash['stroki'] if x not in z['stroki']]
    return dict(sha=z['sha'], sha_vypuska=nash['sha'], sovpal=z['sha'] == nash['sha'], bajty=z.get('bajty'), bajty_vid=z.get('bajty_vid'),
                bajty_vypuska=nash['bajty'], bajty_vid_vypuska=nash['bajty_vid'], strok=len(z['stroki']), strok_vypuska=len(nash['stroki']),
                ne_voshlo=len(ne_voshlo), ne_voshlo_otpechatki=ne_voshlo[:10])


def sverit_proshlyj(db, slot, zapisi=None):
    """Перед новым выпуском — сверка незакрытого прошлого: не подтверждён номером транспорта — не считается доставленным."""
    with s.tx(db, True) as c:
        r = c.execute("""SELECT r.id FROM deliveries x JOIN reports r ON r.id=x.report WHERE r.recipient=? AND x.state IN ('inflight','unknown')""",
                      (d.TARGET,)).fetchone()
    if not r:
        return None
    v = sverit(db, r[0], zapisi)
    with s.tx(db) as c:
        return dict(vypusk=r[0], ishod=v['ishod'], stalo=zapisat(c, r[0], v, pozdno=r[0].split('/')[1] < slot))


def kvitanciya(db, rid, nomer=None, zapisi=None):
    nomer = str(nomer).strip() if nomer is not None else None
    s.check(nomer is None or nomer.isdigit(), 'номер сообщения бота — число')
    v = sverit(db, rid, zapisi)
    with s.tx(db) as c:
        bylo = c.execute('SELECT state,receipt FROM deliveries WHERE report=?', (rid,)).fetchone()
        if bylo[0] == 'confirmed':
            s.check(nomer in (None, json.loads(bylo[1])[1]), 'квитанция уже есть, номер другой — dostavka.py popravka')
            return dict(state='confirmed', nomer=json.loads(bylo[1])[1], ishod='уже подтверждён')
        stalo = zapisat(c, rid, v, peredan=nomer)
        fakt = v['zapis']['nomera'][0] if v['zapis'] and v['zapis']['nomera'] else None
        return dict(state=stalo, nomer=fakt, ishod=v['ishod'], sovpalo=v['sovpalo'], peredan=nomer, povtory=v['povtory'])


def popravka(db, rid, zapisi=None):
    """Квитанция с неверным номером: доставку не трогаем, верный номер — отдельным событием (один раз)."""
    v = sverit(db, rid, zapisi)
    s.check(v['ishod'] == 'confirmed', f'ответа транспорта с этим текстом нет ({v["ishod"]}) — поправлять нечем')
    z = v['zapis']
    with s.tx(db) as c:
        r = c.execute("SELECT receipt FROM deliveries WHERE report=? AND state='confirmed'", (rid,)).fetchone()
        s.check(r, 'выпуск не подтверждён — это kvitanciya, не popravka')
        bylo, fakt = json.loads(r[0])[1], z['nomera'][0]
        if tr_nomer(c, rid, r[0]) != fakt:
            s.audit(c, 'ad2.popravka_kvitancii', rid, bylo=bylo, fakt=fakt, popytka=z['popytka'], sessiya=z['sessiya'], mashina=z['mashina'],
                    otvet_vremya=z.get('otvet_vremya'))
        return dict(bylo=bylo, fakt=fakt)


def tr_nomer(c, rid, receipt):
    """Действующий номер сообщения выпуска: поправка старше квитанции."""
    p = c.execute("SELECT details FROM history WHERE kind='ad2.popravka_kvitancii' AND subject=? ORDER BY seq DESC LIMIT 1", (rid,)).fetchone()
    return json.loads(p[0])['fakt'] if p else (json.loads(receipt)[1] if receipt else None)


def temy_kvitanciya(manifest, zapisi=None):
    """Z165-n4: сообщения в темы группы — сверка с записью разговора (чат + message_thread_id + тот же текст). Подтверждённый блок запоминается
    (gruppa-sostoyanie.json рядом с выпуском): следующий выпуск шлёт тему, только если блок изменился. База не меняется. → список dict(n, thread_id, ishod, nomera)."""
    with open(manifest, encoding='utf-8') as fh:
        m = json.load(fh)
    papka = os.path.dirname(os.path.abspath(manifest))
    ot = tr.t(m['vremya'])
    zap = tr.sobrat(ot) if zapisi is None else zapisi
    itog = []
    for x in m['temy']:
        if not x['izmenilos'] or not x['fayl']:
            continue
        with open(x['fayl'], encoding='utf-8') as fh:
            r = tr.reshit_temu(fh.read(), m['chat_id'], str(x['thread_id']), zap, ot)
        if r['ishod'] == 'confirmed':
            gr.zapomnit(papka, x['n'], x['sha'], m['rid'], thread=x['thread_id'], chat=m['chat_id'])
        itog.append(dict(n=x['n'], thread_id=x['thread_id'], ishod=r['ishod'], nomera=(r['zapis'] or {}).get('nomera', [])))
    for k in m.get('bez_temy') or []:                      # направление без темы: блок ушёл в общем сообщении — в итоге оно видно, а не молча пропало
        itog.append(dict(n=k, thread_id=None, ishod='v_obshchem', nomera=[]))
    return itog


def plan_zapisan(db, rid, iz, kuda):
    """Полный план выпуска — в файл кнопки /plan: только тот, чей отпечаток в снимке. Событие своего канала; уведомлением не считается."""
    data = Path(iz).read_bytes()
    with s.tx(db, True) as c:
        r = c.execute('SELECT snapshot FROM reports WHERE id=?', (rid,)).fetchone()
        s.check(r, 'нет такого выпуска')
        sn = json.loads(r[0])[2]
    s.check(sn.get('plan_sha') == s.sha(data.decode()), 'файл плана не от этого выпуска')
    vrem = Path(str(kuda) + '.novyj')
    vrem.write_bytes(data)
    os.replace(vrem, kuda)
    with s.tx(db) as c:
        s.audit(c, 'ad2.plan_zapisan', rid, snimok=sn['snimok'], sha=sn['plan_sha'], put=str(kuda))
    return dict(snimok=sn['snimok'], put=str(kuda))


def ne_doshlo(db, rid, osnovanie='', po_slovu=None):
    """Закрыть выпуск как НЕ доставленный (state failed), чтобы следующий мог выйти.
    Обычно: только unknown (ответа Telegram нет) и нужно своё основание. Z180-n10 `po_slovu` — номер TG слова владельца («сводку в личку не слать»): выпуск, который по его слову
    не отправляли, закрывается в любом из queued / inflight / unknown (раньше inflight сперва переводили в unknown командой poteryan, а зависший unknown закрывался только с основанием
    вручную); основание по умолчанию — «не отправлен по слову владельца TG N», событие `ad2.zakryt_po_slovu_vladelca` с номером TG. `rid` = «poslednij» — последний незакрытый выпуск
    (сам вернёт его номер). Подтверждённый (confirmed) не закрывается никогда. Возвращает номер выпуска."""
    if po_slovu is not None:
        po_slovu = str(po_slovu).strip()
        s.check(po_slovu.isdigit() and len(po_slovu) <= 12, 'номер TG слова владельца — число')
        osnovanie = osnovanie.strip() or f'не отправлен по слову владельца TG {po_slovu}'
        sostoyaniya = ('queued', 'inflight', 'unknown')
    else:
        s.check(osnovanie.strip(), 'нужно основание')
        sostoyaniya = ('unknown',)
    q = ','.join('?' * len(sostoyaniya))
    with s.tx(db) as c:
        if rid == 'poslednij':
            r = c.execute(f'SELECT report FROM deliveries WHERE state IN ({q}) ORDER BY rowid DESC LIMIT 1', sostoyaniya).fetchone()
            s.check(r, 'незакрытых выпусков нет')
            rid = r[0]
        s.check(c.execute(f"UPDATE deliveries SET state='failed' WHERE report=? AND state IN ({q})", (rid, *sostoyaniya)).rowcount == 1,
                'закрывать можно только ' + ' / '.join(sostoyaniya) + (' (подтверждённый не закрывается)' if po_slovu is not None else ''))
        if po_slovu is not None:
            s.audit(c, 'ad2.zakryt_po_slovu_vladelca', rid, tg=po_slovu, osnovanie=osnovanie[:300])
        else:
            s.audit(c, 'ad2.zakryt_nepodtverzhdennym', rid, osnovanie=osnovanie[:300])
    return rid


def vopros_snyat(db, sessiya, nomer, osnovanie):
    """Директор снимает свой вопрос (Z110 п. 6): он больше не идёт владельцу, номер не переиспользуется. Основание обязательно; снимать можно только известный открытый номер."""
    s.check(osnovanie.strip(), 'нужно основание')
    with s.tx(db) as c:
        token(c, sessiya)
        x = vp.sostoyanie(c).get(nomer)
        s.check(x and not x['snyat'], f'вопрос {nomer} не открыт')
        s.audit(c, 'ad2.vopros_snyat', f'vopros-{nomer}', nomer=nomer, osnovanie=osnovanie[:300])


def poteryan(db, rid):
    with s.tx(db) as c:
        d.lost(c, rid)


def plan(db):
    with s.tx(db, True) as c:
        return d.plan(c)


def main(argv=None):
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    v = sub.add_parser('vydat'); v.add_argument('db'); v.add_argument('--sessiya', required=True); v.add_argument('--poluchatel', required=True)
    v.add_argument('--seychas'); v.add_argument('--papka', default='vypuski')
    v.add_argument('--po-prosbe', dest='po_prosbe', metavar='TG', help='выпуск по просьбе владельца в любое время (в тихие часы тоже); номер TG основания пишется в журнал')
    v.add_argument('--vopros', action='append', default=[], help='строка ❓ директора (повторяемый) — в конец короткой сводки')
    k = sub.add_parser('kvitanciya'); k.add_argument('db'); k.add_argument('rid'); k.add_argument('nomer', nargs='?')
    po = sub.add_parser('popravka'); po.add_argument('db'); po.add_argument('rid')
    for q in (k, po):
        q.add_argument('--poluchatel', required=True); q.add_argument('--transport', help='вывод transport.py sobrat с машины директора')
    z = sub.add_parser('plan-zapisan'); z.add_argument('db'); z.add_argument('rid'); z.add_argument('fayl_plan'); z.add_argument('kuda')
    n = sub.add_parser('ne-doshlo'); n.add_argument('db'); n.add_argument('rid', help='номер выпуска или «poslednij» — последний незакрытый'); n.add_argument('--osnovanie', default='')
    n.add_argument('--po-slovu-vladelca', dest='po_slovu', metavar='TG', help='выпуск не отправляли по слову владельца (номер TG): закрывается и в queued/inflight/unknown')
    p = sub.add_parser('poteryan'); p.add_argument('db'); p.add_argument('rid')
    vs = sub.add_parser('vopros-snyat'); vs.add_argument('db'); vs.add_argument('nomer', type=int); vs.add_argument('--sessiya', required=True); vs.add_argument('--osnovanie', required=True)
    pl = sub.add_parser('plan'); pl.add_argument('db')
    tk = sub.add_parser('temy-kvitanciya'); tk.add_argument('manifest', help='<слот>-temy.json из ответа vydat (gruppa.manifest)'); tk.add_argument('--transport', help='вывод transport.py sobrat')
    x = a.parse_args(argv)
    if x.cmd == 'vydat':
        poluchatel(x.poluchatel)
        now = datetime.fromisoformat(x.seychas) if x.seychas else datetime.now(timezone.utc)
        r = vydat(x.db, x.sessiya, now, x.papka, voprosy=x.vopros, po_prosbe=x.po_prosbe)
        zhurnal_schetchikov(r, now)
        for t in r.get('direktoru') or []:
            print('ДИРЕКТОРУ (AD2):', t, file=sys.stderr)                  # не в сводку владельцу
        print(json.dumps(r, ensure_ascii=False))
    elif x.cmd == 'kvitanciya':
        poluchatel(x.poluchatel)
        for popytka in range(6):                                   # ответ бота попадает в запись разговора не мгновенно
            r = sverit(x.db, x.rid, tr.iz_fajla(x.transport) if x.transport else None)
            if x.transport or r['ishod'] in ('confirmed', 'drugoj') or popytka == 5:
                break
            time.sleep(1)
        r = kvitanciya(x.db, x.rid, None if x.nomer == '-' else x.nomer, tr.iz_fajla(x.transport) if x.transport else None)
        print(json.dumps(r, ensure_ascii=False))
        if r['peredan' if 'peredan' in r else 'nomer'] not in (None, r['nomer']):
            print(f"❗ номер в команде {r['peredan']}, а бот вернул {r['nomer']} — записан номер бота", file=sys.stderr)
        if r['state'] != 'confirmed':
            print('❗ НЕ подтверждено: ' + CHTO_DELAT[r['ishod']], file=sys.stderr)
            return 4
    elif x.cmd == 'temy-kvitanciya':
        r = temy_kvitanciya(x.manifest, tr.iz_fajla(x.transport) if x.transport else None)
        print(json.dumps(r, ensure_ascii=False))
        ne = [y['n'] for y in r if y['ishod'] != 'confirmed']
        if ne:
            print(f'❗ в темы {ne} отправка не подтверждена: проверить глазами и повторить temy-kvitanciya; не подтверждённая тема уйдёт в следующем выпуске снова', file=sys.stderr)
            return 4
    elif x.cmd == 'popravka':
        poluchatel(x.poluchatel)
        print(json.dumps(popravka(x.db, x.rid, tr.iz_fajla(x.transport) if x.transport else None), ensure_ascii=False))
    elif x.cmd == 'plan-zapisan':
        print(json.dumps(plan_zapisan(x.db, x.rid, x.fayl_plan, x.kuda), ensure_ascii=False))
    elif x.cmd == 'ne-doshlo':
        print(json.dumps(dict(vypusk=ne_doshlo(x.db, x.rid, x.osnovanie, x.po_slovu), state='failed'), ensure_ascii=False))
    elif x.cmd == 'poteryan':
        poteryan(x.db, x.rid)
    elif x.cmd == 'vopros-snyat':
        vopros_snyat(x.db, x.sessiya, x.nomer, x.osnovanie)
    else:
        r = plan(x.db)
        print(r[1] if r else '(подтверждённых выпусков нет)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
