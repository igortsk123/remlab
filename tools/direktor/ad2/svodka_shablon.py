#!/usr/bin/env python3
"""AD2 · СВОДКА ВЛАДЕЛЬЦУ ПО ОБРАЗЦУ (Z110 п. 4–5; образец владельца TG 5846/5847, дополнения 3959/3960/4001/4037).

    📊 RemLab | Статус на 14:38, понедельник
    Готовность направлений: 68% (вне состава открыто N задач)                   ← из состава с фиксированными весами и принятых этапов (sostav.py), иначе «пока не рассчитана»
    Работников: 6 / 👷 по серверам                   ← только свежие данные (последний цикл ≤ SVEZHO_CH); нет — «нет свежих данных»
    ⛔️ Что мешает работе                             ← деньги/стоят/выкладка; Salad и Clore без данных — «нет свежих данных»
    ❓ вопросы владельцу (в конце блока, постоянный номер)
    🎯 Главный приоритет
    Детально: «N. Направление | P%», работники по серверам, 2–3 простых предложения (готово · сейчас · мешает)

Состава нет (или он не утверждён) — «готовность пока не рассчитана», «Детально» — строки задач Z104 (`svodka_iz_bazy.kratkaya`). /plan (`podrobno=True`) —
то же + этапы с весами + «как считается» (формула, источник, отпечаток файла состава, не проверяемые этапы). Счётчики «принято N из M по плану дня» не используются."""
import json
import os
import re
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE]
import svodka_iz_bazy as sv  # noqa: E402  — импортируется лениво из sv.kratkaya_iz_bazy, когда sv уже загружен
import sostav as sg  # noqa: E402
import napravleniya as ng  # noqa: E402
import napravleniya6 as n6  # noqa: E402
import pokazano as pk  # noqa: E402  — «готовое показать один раз» (пункт svodka_gotovoe)

DNI_POLNYE = ['понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье']
NET_DANNYH = 'нет свежих данных'
NIKTO = 'сейчас никто не назначен'             # данные свежие, живых назначений на задачи направления нет (Z127, разбор сводки 16:32: «Показ /try 100 %» + «нет свежих данных» сбивало)
ZHIVYE = ('issued', 'acked', 'running', 'review')                  # назначения, по которым рабочий занят задачей
MAKS_CHTO = 90


def zagolovok(now):
    loc = now.astimezone(sv.LONDON)
    return f'📊 RemLab | Статус на {loc:%H:%M}, {DNI_POLNYE[loc.weekday()]}'


def obrezat(t, n=MAKS_CHTO):
    t = ' '.join(str(t).split())
    return t if len(t) <= n else t[:t.rfind(' ', 0, n - 1)].rstrip(' ,;:—') + ' …'


def tsikl(c, now):
    """(snapshot-источники, свежо) последнего цикла: свежо — цикл не старше SVEZHO_CH от now. Нет цикла — ({}, False)."""
    r = c.execute('SELECT snapshot,slot_utc FROM cycles ORDER BY slot_utc DESC LIMIT 1').fetchone()
    if not r:
        return {}, False
    vozrast = (now - datetime.fromisoformat(r[1])).total_seconds() / 3600
    return json.loads(r[0]).get('sources', {}), vozrast <= sv.SVEZHO_CH


def rabotniki(c, now):
    """{машина: число рабочих окон | None — нет свежих данных}. None у всех, если цикл старый или машина в последнем цикле не прочитана."""
    src, svezho = tsikl(c, now)
    out = {}
    for imya, _ in sv.MASHINY:
        if not svezho or f'{imya} ?' in src.get('workers', ''):
            out[imya] = None
        else:
            out[imya] = c.execute("SELECT count(*) FROM workers WHERE node=? AND status<>'offline' AND session GLOB 'рабочий*'", (imya,)).fetchone()[0]
    return out


def stroki_rabotnikov(rab, v_hode=None, svobodno=None):
    """Образец: «Работников: N» и по строке на машину. Нет данных ни по одной — «Работников: нет свежих данных».
    v_hode (Z104 п. 1) — сколько из них реально в ходе (окно занято задачей, по ведомости рабочих); None — не знаем, в строке не пишем:
    N — окна с живой сессией, а не «работают» (остальные ждут ввода).
    svobodno (Z135, слово владельца TG 5696) — сколько окон без задачи (считает rabochie.okna_svobodno); None — не знаем, не пишем: «(в ходе M, свободно K)»."""
    izvestno = {m: n for m, n in rab.items() if n is not None}
    if not izvestno:
        return [f'Работников: {NET_DANNYH}'] + [f'👷 {m} — {NET_DANNYH}' for m in rab]
    vsego = sum(izvestno.values())
    chasti = ([f'в ходе {v_hode}'] if v_hode is not None else []) + ([f'свободно {svobodno}'] if svobodno is not None else [])
    return [f'Работников: {vsego}' + (f' ({", ".join(chasti)})' if chasti else '') + (f' (по {", ".join(m for m, n in rab.items() if n is None)} — {NET_DANNYH})' if len(izvestno) < len(rab) else '')] \
        + [f'👷 {m} — ' + (str(n) if n is not None else NET_DANNYH) for m, n in rab.items() if n is None or n]


def rabotniki_napravleniya(c, now, zadachi_id):
    """По назначениям базы (assignments), не по догадке: {машина: число} живых назначений на задачи направления у не-offline рабочих; нет свежего цикла
    или назначений — None («нет свежих данных»: AD2 о таком назначении не знает, а не «никого нет»)."""
    _, svezho = tsikl(c, now)
    if not svezho or not zadachi_id:
        return None
    q = ','.join('?' * len(zadachi_id))
    r = c.execute(f"""SELECT w.node,count(DISTINCT w.id) FROM assignments a JOIN workers w ON w.id=a.worker
                      WHERE a.task IN ({q}) AND a.state IN {ZHIVYE} AND w.status<>'offline' GROUP BY w.node ORDER BY w.node""", list(zadachi_id)).fetchall()
    out = dict(r)
    d = okna_rabochih(c, now)                                         # Z76: окна рабочих кодом — только при workers_v2=vkl; тень сводку не меняет
    if d:                                                             # по машине — большее из двух (одно старое назначение не глушит ведомость окон)
        nov = {}
        for z in zadachi_id:
            for m, k in d['naznach'].get(z, {}).items():
                nov[m] = nov.get(m, 0) + k
        out = {m: max(out.get(m, 0), nov.get(m, 0)) for m in set(out) | set(nov)}
    return dict(sorted(out.items())) or None


def okna_rabochih(c, now):
    """rabochie.dlya_svodki для базы c (файл рабочих — рядом с ней): None — режим не vkl, снимок не свежий или файл не читается."""
    if c is None:
        return None
    try:
        import rabochie
        baza = next((f for _, n, f in c.execute('PRAGMA database_list') if n == 'main'), None)
        return rabochie.dlya_svodki(baza, now) if baza else None
    except Exception:  # noqa: BLE001 — сводка не падает из-за рабочих
        return None


def prioritet(c, sostav_d):
    """«Главный приоритет»: из утверждённого состава, иначе — первая в последнем списке приоритетов директора; нет — None (не придумывается)."""
    if sostav_d and str(sostav_d.get('prioritet', '')).strip():
        return obrezat(sostav_d['prioritet'], 160)
    r = c.execute("""SELECT t.title FROM priorities p JOIN tasks t ON t.id=p.task
                     WHERE p.ordering=(SELECT max(ordering) FROM priorities) ORDER BY p.rank LIMIT 1""").fetchone()
    return obrezat(r[0], 160) if r else None


def predlozheniya(napr, po_id, stoit, rab_napr_ok, *, gotovo=True):
    """2–3 простых предложения: что готово · что делаем сейчас · что мешает (или «нет свежих данных»). po_id — {Zn: задача реестра}.
    gotovo=False (пункт svodka_gotovoe=vkl, pokazano.py): готовое владельцу уже показано один раз строкой «✅ Сделано» — «Готово: …» не повторяется."""
    prin = [e for e in napr['etapy'] if e['prinyat']]
    out = (['Готово: ' + '; '.join(obrezat(e['chto'], 60) for e in prin[-2:]) + '.' if prin else 'Принятых этапов пока нет.'] if gotovo else [])
    ne_prinyaty = [(e, po_id.get(e['z'])) for e in napr['etapy'] if not e['prinyat']]
    otkr = [(e, z) for e, z in ne_prinyaty if z and z['pr'] < 100]
    zhdut_priemki = [e for e, z in ne_prinyaty if z and z['pr'] >= 100]
    if zhdut_priemki and not otkr:
        out.append('Ждёт приёмки: ' + '; '.join(obrezat(e['chto'], 60) for e in zhdut_priemki[:2]) + '.')
    elif otkr:
        out.append('Сейчас: ' + '; '.join(obrezat(z.get('chto') or e['chto'], 70) for e, z in otkr[:2]) + '.')
        mesh = [(e, z) for e, z in otkr if z['id'] in stoit and not sv.ZHDYOT.search(z.get('kto', ''))]
        zhdut = [(e, z) for e, z in otkr if sv.ZHDYOT.search(z.get('kto', ''))]
        if mesh:
            e, z = max(mesh, key=lambda x: stoit[x[1]['id']])
            out.append(f"Мешает: {obrezat(e['chto'], 50)} стоит {round(stoit[z['id']])} ч" + (f" (последнее: {z['stoit_ist']})." if z.get('stoit_ist') else '.'))
        elif zhdut:
            e, z = zhdut[0]
            out.append('Ждёт: ' + obrezat(sv.hvost_zadachi(z, None).removeprefix('ждёт: ') or 'внешнего', 70) + '.')
        elif not any(z.get('svezho') for _, z in otkr):
            out.append(f'Ход работ: {NET_DANNYH}.')
    if all(e['prinyat'] for e in napr['etapy']):
        out.append('Все этапы состава приняты, но в работе задачи вне состава.' if napr.get('vne') else 'Все этапы направления приняты.')
    elif not otkr and not zhdut_priemki:
        out.append(f'Задач этих этапов в реестре нет — {NET_DANNYH}.')
    elif zhdut_priemki and otkr:
        out.append('Ждёт приёмки: ' + '; '.join(obrezat(e['chto'], 60) for e in zhdut_priemki[:2]) + '.')
    return out[:3]


def kak_schitaetsya(g, sost_d, sha):
    """Строки /plan: формула, источник, что считается проверенным."""
    vsego = sum(e['ves'] for n in g['napravleniya'] for e in n['etapy'])
    gotov = sum(e['ves'] for n in g['napravleniya'] for e in n['etapy'] if e['prinyat'])
    chisl = sum(1 for n in g['napravleniya'] for e in n['etapy'] if e['tverdo'])
    vseh = sum(len(n['etapy']) for n in g['napravleniya'])
    u = sost_d['utverzhdeno']
    out = ['Как считается готовность:',
           f'• сумма весов принятых этапов из {vsego}: {gotov} из {vsego} → {g["obshchaya"]}% (этапов принято {chisl} из {vseh});',
           ('• в процент идёт этап со 100 % в реестре или с приёмкой текущей ревизии (режим состава «по реестру»), а «принято» — только приёмка или ЗАКРЫТ в журнале; остальное — «готово, ждёт приёмки»; частичного % у этапа нет;'
            if sost_d.get('prinyato_po') == 'reestr' else
            '• этап считается принятым только по приёмке текущей ревизии задачи (событие «принято»), не по % в реестре; частичного % у этапа нет;'),
           f'• состав и веса: файл, утверждён {u["kem"]} {u["kogda"]} (TG {u["tg"]}), отпечаток {sha[:8]}; веса не меняются без нового утверждения.']
    if g['ne_proveryaetsya']:
        out.append('• не проверяется (задачи нет в базе): ' + ', '.join(g['ne_proveryaetsya']))
    if g['vne_bez_napr'] or any(n['vne'] for n in g['napravleniya']):
        out.append('• открытые задачи вне состава в % не входят (их вес не утверждён), но направление с ними и общая готовность не показывают 100 %; '
                   'к направлению задачу относит поле состава bez_vesa или раздел реестра одного направления.')
    return out


MAKS_ZADACH_V_NAPRAVLENII = 3
MAKS_VNE = 6                                                                  # номеров «вне состава» в коротком сообщении; полный список — в /plan


def spisok_z(zz_, maks=None):
    """«Z112, Z113» · с пределом — «Z90, Z99, … ещё 3 — в /plan»."""
    if maks is None or len(zz_) <= maks:
        return ', '.join(zz_)
    return ', '.join(zz_[:maks]) + f' … ещё {len(zz_) - maks} — в /plan'
ZNAK_ZADACHI = re.compile(r'^\S+ (Z\d+[а-я]?) · ')


def po_napravleniyam(out, g, sost, zz, prezhde, now, c, podrobno, skryt=(), bez_novogo=False, hvost=()):
    """Строки «Детально» по направлениям (napravleniya.bloki) + строка «вне состава». Короткий текст — самый полный уровень, что влезает в
    MAKS_STROK_SHABLON строк и MAKS_ZNAKOV_SHABLON знаков вместе с уже собранным `out` (с экранированием); /plan — полный уровень без предела."""
    cikly = ng.cikly_iz_bazy(c)
    vne = [f"Вне состава, направление не назначено: {spisok_z(g['vne_bez_napr'], MAKS_VNE)}"] if g['vne_bez_napr'] else []                      # в /plan её печатает «По задачам» (сюда /plan не доходит)
    if podrobno:
        return ng.bloki(sost, g, zz, cikly, now, prezhde, 0)
    for u in range(1 if bez_novogo else 0, ng.UROVNI):                             # bez_novogo — «✅ Сделано» (pokazano.py) уже сказало об этом
        bl = ng.bloki(sost, g, zz, cikly, now, prezhde, u, skryt) + (([''] if vne else []) + vne) + ((['']) + list(hvost) if hvost else [])   # hvost — «Разбор 4 обходов» (razbor.py): считается в предел
        vse = out + bl
        if len(vse) <= sv.MAKS_STROK_SHABLON and sum(len(sv.esc(x, True)) + 1 for x in vse) <= sv.MAKS_ZNAKOV_SHABLON:
            break                                                                  # на последнем уровне — что есть (одна строка на направление)
    return bl


def zagolovok_gotovnosti(g):
    """Решение директора 25.12 (владелец TG 5570: «86 % странно»): число — только по направлениям состава, и рядом честно, сколько открытых задач в него НЕ входит.
    «Готовность направлений: 86% (вне состава открыто 10 задач)»; вне состава ничего нет — скобки не пишем."""
    n = sum(len(x['vne']) for x in g['napravleniya']) + len(g['vne_bez_napr'])
    k = n % 100
    slovo = 'задача' if n % 10 == 1 and k != 11 else 'задачи' if 2 <= n % 10 <= 4 and not 12 <= k <= 14 else 'задач'
    return f'*Готовность направлений: {g["obshchaya"]}%' + (f' (вне состава открыто {n} {slovo})' if n else '') + '*'


def kratkaya(zz, prezhde, stoit, now, *, voprosy, dengi, vykladka, dostavka=(), rab, prinyatye, sut_v_baze, sost, sha, prichina, prior, ne_vidno, soobshch,
             c=None, podrobno=False, nepolnye=(), pokaz=None, po_napr=False, razbor=(), v_hode=None, svobodno=None, svobodnye_stroka=None, napr6=None, napr6_oshibka=None, prostoi=None, rab_voprosy=None):
    """Сводка по образцу (чистая; c — только для назначений по направлениям). → список строк (до экранирования).
    pokaz (pokazano.py, пункт svodka_gotovoe) — словарь-приёмник: на входе `rezhim` ('vkl' — готовое показывается один раз и убирается; иначе текст прежний, только запись),
    `uzhe` (ключи, показанные по квитанциям), `nulevaya` (True — нулевая точка ещё не записана: всё принятое сейчас считается показанным); на выходе `vyvedeny`, `otkryto`, `vse`,
    `zakryto`, `nulevaya_klyuchi`. /plan (podrobno) и состава нет — pokaz не действует.
    po_napr (шаг 3 плана советника, пункт svodka_napravleniya=vkl) — «Детально» по направлениям (napravleniya.bloki), «по задачам» — в /plan.
    razbor (шаг 4, пункт svodka_razbor=vkl; razbor.stroki) — строка «Разбор 4 обходов: …» в конце сводки (в /plan — по строке на находку).
    napr6 (пункт napravleniya6=vkl; napravleniya6.spisok_iz_shapki) — шесть направлений владельца: «Детально» по ним вместо прежних d1–d6, общий % готовности — как был;
    napr6_oshibka — список не прочитался: вид прежний и одна строка «❗ …»; prostoi (rabochie.prostoi_okon) — «Простои с причиной» (None — нет свежих данных); rab_voprosy (rabochie.rab_zhdut, ≥10 мин, свежий снимок) — «❓ без ответа директора» первой строкой потерь (владелец TG 5914)."""
    out = [f'*{zagolovok(now)}*']
    if sost:
        prinyatye = sg.prinyatye_po_rezhimu(sost, prinyatye, zz)                  # режим состава «reestr» (Z104): 100 % в реестре тоже принято
    g = sg.gotovnost(sost, prinyatye, sut_v_baze, zz) if sost else None          # zz — открытые задачи вне состава видны (Z76 этап 0)
    out.append(zagolovok_gotovnosti(g) if g else 'Готовность проекта: пока не рассчитана')
    if napr6_oshibka:
        out.append(f'❗ список направлений не прочитан: {napr6_oshibka}')
    gp = None                                                                    # решение «показано один раз» (None — прежний вид)
    chast = sv.kratkaya(zz, prezhde, stoit, now, (), maks=10 ** 6, soobshch=soobshch)[1:]
    gotovye = [x for x in chast if x.startswith('✅')]
    if pokaz is not None and g and not podrobno:
        uzhe = set(pokaz.get('uzhe') or ())
        if pokaz.get('nulevaya'):
            pokaz['nulevaya_klyuchi'] = pk.reshit(g, prinyatye, set())['vse']
            uzhe |= pokaz['nulevaya_klyuchi']
        gp = pk.reshit(g, prinyatye, uzhe, sv.gotovye_v_tekste('\n'.join(gotovye)))
        pokaz.update(vyvedeny=gp['vyvedeny'], otkryto=gp['otkryto'], vse=gp['vse'], zakryto=gp['zakryto'], sdelano=gp['sdelano'], vozvrat=gp['vozvrat'], skryt=sorted(gp['skryt']))
        if pokaz.get('rezhim') != 'vkl':
            gp = None
    if napr6 and zz is not None:                                                 # Z180-n2 К6: «из M» — число направлений владельца (napravleniya.tsv), а не этапов состава d1–d6
        zak, vsego = n6.zakryto(zz, napr6)
        if zak and not podrobno:
            out.append(f'Закрыто направлений: {zak} из {vsego} — в /plan')
    elif gp and gp['zakryto']:
        out.append(f"Закрыто направлений: {gp['zakryto']} из {len(g['napravleniya'])} — в /plan")
    out += [''] + stroki_rabotnikov(rab, v_hode, svobodno) + ([svobodnye_stroka] if svobodnye_stroka else []) + ['']      # Z137 (в): кто именно свободен и сколько минут
    mesh = ['⛔️ Что мешает работе']
    mesh += [f"• {kratko_z(z)} — стоит {round(stoit[z['id']])} ч" + (f" (последнее: {z['stoit_ist']})" if z.get('stoit_ist') else '') for z in zz
             if z['id'] in stoit and z['pr'] < 100 and not z.get('prinyata') and not sv.ZHDYOT.search(z.get('kto', ''))][:3]
    mesh += [x for x in (dengi or '').split('\n') if x.strip()] + ([vykladka] if vykladka else [])
    d = okna_rabochih(c, now)                                       # TG 4533: рабочий ждёт директора ≥ 15 мин — владельцу (только vkl)
    mesh += [f'• {o} ({m}) ждёт директора {mn} мин' + (f' · {z}' if z else '') for m, o, mn, z, *_ in (d or {}).get('zhdut', [])][:3]
    if (d or {}).get('limit_uchetki'):                              # Z166 п. 2: учётка на 100 % недели — рабочие машины стоят, их задачи без исполнителя
        import rabochie
        mesh += [rabochie.stroka_limita_uchetki(*x) for x in d['limit_uchetki']]
    mesh += list(nepolnye)                                          # «❗ Не видно рабочих на …: «стоит N ч» может быть неполным» — честная строка, а не спокойный вид
    mesh += [f'❗ {x}' for x in ne_vidno if x.startswith('Salad не прочитался')]   # «Salad не прочитался: причина» — своей строкой (Z111, 22.12)
    ne_vidno = [x for x in ne_vidno if not x.startswith('Salad не прочитался')]
    if ne_vidno:
        mesh.append(f'{NET_DANNYH.capitalize()}: ' + ', '.join(ne_vidno))
    out += mesh + (['Ничего не мешает.'] if len(mesh) == 1 else []) + ['']
    if dostavka:                                                    # Z150-n7: путь сдач до тест-сайта (dostavka_svodka.py) — отдельным блоком, не «мешает»
        out += list(dostavka) + ['']
    if voprosy:
        out += list(voprosy) + ['']
    if prior:
        out += [f'🎯 Главный приоритет: {prior}', '']
    if g:
        po_id = {z['id']: z for z in zz}
        po_zadache = {m[1]: x for x in chast for m in [ZNAK_ZADACHI.match(x)] if m}      # готовые строки задач: что · % · дальше/ждёт/стоит
        novoe = (gp['sdelano'] + gp['vozvrat']) if gp else []                            # «✅ Сделано», «↩ Снова открыта» — один раз (pokazano.py)
        out += gotovye + novoe + ([''] if gotovye or novoe else []) + ['Детально:']
        if napr6:                                                                     # «по 6» владельца (TG 5841): блоки по шапке и 9-му полю реестра, вместо d1–d6
            out += n6.stroki(zz, napr6, rab_napravleniya(c, now), podrobno, srochnye=v_rabote(c, now)) + [''] + (n6.prostoi(prostoi, rab_voprosy) if prostoi is not None else [f'Потери: {NET_DANNYH}'])
            if not podrobno:
                return out + ([''] + list(razbor) if razbor else [])
            out += ['', 'По задачам (состав готовности, как считается):']
            out += kak_schitaetsya(g, sost, sha)
            return out + ([''] + list(razbor) if razbor else [])                        # Z76-n31: в /plan по 6 направлениям разбор был потерян (строки по находкам — как в прежних видах)
        if po_napr:                                                                   # шаг 3 плана советника: вид по направлениям, «по задачам» — в /plan
            out += po_napravleniyam(out, g, sost, zz, prezhde, now, c, podrobno, skryt=gp['skryt'] if gp else (), bez_novogo=bool(gp),   # «Сделано» уже есть — «Новое» не дублируем
                                    hvost=() if podrobno else razbor)
            if not podrobno:
                return out
            out += ['', 'По задачам:']
        for i, n in enumerate(g['napravleniya'], 1):
            if gp and n['id'] in gp['skryt']:                                            # закрытое направление — показано строкой выше (или раньше), блок не рисуется; номера не сдвигаются
                continue
            ids = [e['z'] for e in n['etapy']] + list(n.get('vne') or [])   # задачи вне состава этого направления — тоже его рабочие (круг 2 Astra А6)
            out.append(f"{i}. {n['nazvanie']} | {n['pct']}%" + (f" · состав неполон: {spisok_z(n['vne'])}" if n['vne'] else ''))
            rn = rabotniki_napravleniya(c, now, ids) if c is not None else None
            out.append('👷 ' + (' · '.join(f'{m} — {k}' for m, k in rn.items()) if rn else (NIKTO if c is not None and tsikl(c, now)[1] else NET_DANNYH)))   # Z127: цикл свежий, назначений нет — «никто», а не «нет данных»
            pr = predlozheniya(n, po_id, stoit, rn is not None, gotovo=not gp)
            if pr:
                out.append(' '.join(pr))
            otkr = [po_zadache[z] for z in [e['z'] for e in n['etapy'] if not e['prinyat']] + list(n.get('vne') or []) if z in po_zadache and not po_zadache[z].startswith('✅')]   # Z76 (Astra к1 п.6): задача вне состава («состав неполон: Z116») показывает свою строку — ход/сдано/ждёт, а не выпадает
            lim = len(otkr) if podrobno else MAKS_ZADACH_V_NAPRAVLENII
            out += otkr[:lim] + ([f'… ещё {len(otkr) - lim} — в /plan'] if len(otkr) > lim else [])
            if podrobno:
                out += [f"• {'принят' if e['prinyat'] else 'не принят'} — {e['z']} · {obrezat(e['chto'], 70)} (вес {e['ves']})" for e in n['etapy']]
            out.append('')
        if g['vne_bez_napr']:
            out += [f"Вне состава, направление не назначено: {spisok_z(g['vne_bez_napr'], None if podrobno else MAKS_VNE)}", '']
        if podrobno:
            out += kak_schitaetsya(g, sost, sha)
        else:
            while out and out[-1] == '':
                out.pop()
        if razbor:                                                                 # короткий вид без направлений (старый) и /plan; в коротком по направлениям — уже внутри po_napravleniyam
            out += [''] + list(razbor)
    else:
        if podrobno:
            out += [f'Готовность пока не рассчитана: {prichina}.']
        out += ['Детально:'] + chast
    return out


def v_rabote(c, now):
    """Z166 п. 5: задачи, у которых сейчас есть исполнитель (живое окно; при vkl — и журнал задач) — в «Делаем» идут раньше почти законченных."""
    d = okna_rabochih(c, now)
    return set((d or {}).get('naznach') or ())


def rab_napravleniya(c, now):
    """Строка «👷 …» по направлению для napravleniya6.stroki: по назначениям базы (как в прежнем виде по направлениям)."""
    def f(ids):
        rn = rabotniki_napravleniya(c, now, ids) if c is not None else None
        return '👷 ' + (' · '.join(f'{m} — {k}' for m, k in rn.items()) if rn else (NIKTO if c is not None and tsikl(c, now)[1] else NET_DANNYH))
    return f


def kratkaya_z(z):
    return f"Z{z['id'].lstrip('Zz')} · {sv.kratko(z['sut'])}"


kratko_z = kratkaya_z
