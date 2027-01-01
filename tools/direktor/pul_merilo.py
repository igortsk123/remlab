#!/usr/bin/env python3
"""Z180-ochered-s23 (c7; Astra astra-vydacha-2-1230/otvet.md п.5): мерило общего пула окон за 30 минут / шесть обходов и ОТКАТ.

Что считает (после каждого боевого круга vydacha_pula; сухой круг журнал не пишет, откат не делает — только печатает, что сделал бы):
  • окон с объяснённым результатом — каждое окно круга имеет строку в итогах (цель 100 %);
  • выдано из назначенных расчётом (цель ≥ 90 %); при ≥ 8 назначениях за круг — выдано ≥ 7;
  • дубли (одна Z двум окнам за круг), петли (одна пара окно+Z выдана ≥ 2 раз за окно мерила; повторная выдача после возврата задачи на доработку — vozvrashchena между выдачами — НЕ петля, Z2288), вторые активные у окна (SQLite), назначения окну ведущего (цель — 0).
ОТКАТ (пул сам пишет `off` в vydacha-pul.txt — та же одна команда, что у директора; журнал и закрепления в SQLite НЕ трогаются; выдача идёт по-старому):
  первый дубль, назначение ведущему, вторая активная у окна, петля — сразу; два круга подряд без единой выдачи при включённой выдаче направлений, назначенной работе и свободных окнах (Z3913: назначение, не выданное из-за состояния окна — предел взятых, «не готово к вводу», — не в счёт: поле круга nevina).
Журнал — `~/.local/state/remlab/pul-zhurnal.jsonl` (PUL_ZHURNAL), по строке на круг: t, окон, с результатом, кандидатов, готовых, назначено, выдано, пары, ПРИЧИНЫ (Z180-ochered-s33): otkazy=[{okno, z, prichina}] — каждое невыданное назначение, otsev=[{okno, prichina}] — окна вне выдачи; запись «otkat» отсекает прежние круги (после повторного
включения счёт идёт заново, иначе старые круги откатили бы пул сразу).
Не доказано кодом: «подходящая работа» = назначение расчёта raspredelit (если расчёт не нашёл работы окну, это не считается невыдачей)."""
import json
import os
import sqlite3
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import raspredelenie_okon as R  # noqa: E402

ZHURNAL = '~/.local/state/remlab/pul-zhurnal.jsonl'
OKNO_MIN = 30
KRUGOV = 6
CHITAT_STROK = 400
DOLYA_VYDACH = 0.9
VOSEM = (8, 7)      # при ≥ 8 назначений за круг — не меньше 7 выдач
ZHURNAL_PRICHINA = 200      # Z180-ochered-s33: длина причины в журнале (текст отказа vzyat_z — одна-две фразы)
ZHURNAL_OTSEV = 60          # окон в отсеве за круг в журнале (журнал читают последние 400 строк)
V_STROKE = 3                # «не выдано N: …» в строке мерила — первые три


def put_zhurnala(put=None):
    return os.path.expanduser(put or os.environ.get('PUL_ZHURNAL') or ZHURNAL)


def vydannye(rows):
    return [r for r in rows if r.get('nazn') and r.get('z') and (r['itog'] == 'выдана' or str(r['itog']).startswith('ответ не получен'))]


def vtorye_aktivnye(c):
    return [r[0] for r in c.execute("SELECT ispolnitel FROM zadachi WHERE sost='vzyata' AND ispolnitel IS NOT NULL AND COALESCE(zhdet_prichina,'')='' GROUP BY ispolnitel HAVING COUNT(*)>1")]


def prichiny_kruga(rows, suho=False):
    """Z180-ochered-s33: ПРИЧИНЫ круга — раньше журнал хранил только числа («назначено 2, выдано 0» без объяснения).
    → (otkazy, otsev): otkazy — каждое НЕвыданное назначение расчёта [{okno, z, prichina}] (текст отказа vzyat_z: предел s17/s28, «для aN», автор, пауза s20, «уже взята», запрет пары, не дошла…);
    otsev — окна, не ставшие кандидатами или не получившие назначения [{okno, prichina}] (простой < порога, ведущий, занят, пауза, «пул не назначил»). Выданные и «ответ не получен» — не отказ.
    В сухом круге «сухо: выдал бы» — не отказ (в боевом — отказ: выдача направлений не включена тоже причина)."""
    vyd = {id(r) for r in vydannye(rows)}
    otkazy, otsev = [], []
    for r in rows:
        itog = str(r.get('itog') or '')
        if r.get('nazn'):
            if id(r) in vyd or (suho and itog.startswith('сухо:')):
                continue
            otkazy.append(dict(okno=r['okno'], z=r.get('z_nazn') or r.get('z'), prichina=itog[:ZHURNAL_PRICHINA]))
        elif r.get('molch') and not r.get('z'):
            otsev.append(dict(okno=r['okno'], prichina=itog[:ZHURNAL_PRICHINA]))
    return otkazy, otsev[:ZHURNAL_OTSEV]


def vozvrashchennye(c, ot, teper):
    """Z2288: задачи, возвращённые на доработку (событие vozvrashchena) за (ot, teper]: законная повторная выдача тому же окну — не петля. Нет базы/таблицы — []."""
    if c is None:
        return []
    try:
        return sorted({r[0] for r in c.execute("SELECT z FROM sobytiya WHERE dejstvie='vozvrashchena' AND t>? AND t<=?", (int(ot), int(teper)))})
    except sqlite3.Error:
        return []


SNYATIE_DEJSTVIYA = ('osvobozhdena', 'sdana', 'vozvrashchena', 'snyata')      # Z4407: события, после которых Z снова свободна (окно её отдало, сдало, вернули, сняли)


def dubli_nastoyashchie(c, dubli):
    """Z4407 (01.01 21:15, Z4045): «дубль» — одна Z двум окнам ОДНОВРЕМЕННО. Круг идёт минуты, а повтор (POVTOR_V_KRUGE) пересчитывает свободное заново: если первое окно за это время Z отдало
    (освободило за 12 с: «зависимость не принята»), вторая выдача законна — это не дубль, и пул из-за неё не выключается. Порядок — по id событий (t выдачи = время начала круга, а освобождение пишется настоящим временем).
    Настоящий дубль: между двумя подряд выдачами (vzyata) одной Z нет ни одного события из SNYATIE_DEJSTVIYA. Нет базы/таблицы или сбой чтения — все дубли остаются (защита не слабее, чем была).
    dubli — {Z: сколько раз выдана в этом круге}. → отсортированный список настоящих дублей."""
    if c is None or not dubli:
        return sorted(dubli or [])
    res = []
    for z, k in dubli.items():
        try:
            ev = c.execute("SELECT id, dejstvie FROM sobytiya WHERE z=? AND dejstvie IN ('vzyata', 'osvobozhdena', 'sdana', 'vozvrashchena', 'snyata') ORDER BY id", (z,)).fetchall()
        except sqlite3.Error:
            res.append(z)
            continue
        vyd = [i for i, (_, d) in enumerate(ev) if d == 'vzyata']
        if len(vyd) < 2:      # в журнале очереди нет двух выдач — не доказано, что Z уходила отдавшему; считаем дублем
            res.append(z)
            continue
        if any(not any(ev[k][1] in SNYATIE_DEJSTVIYA for k in range(a + 1, b)) for a, b in zip(vyd[-k:], vyd[-k + 1:])):
            res.append(z)
    return sorted(res)


def zapis_kruga(rows, stroki, ved, svodka, c, teper, suho=False, ot=None):
    """→ dict записи журнала по итогам круга. ot — время прошлого круга журнала (None — окно мерила назад): возвраты на доработку считаются с него (Z2288)."""
    nm_okon = {f'{s["mashina"]} {s["okno"]}' for s in stroki}
    okna_ved = {f'{m} {o}' for m, o in (ved or {}).values()}
    vyd = vydannye(rows)
    zs = Counter(r['z'] for r in vyd)
    otkazy, otsev = prichiny_kruga(rows, suho)
    vyd_id = {id(r) for r in vyd}
    nevina = sum(1 for r in rows if r.get('nazn') and r.get('okno_ne_gotovo') and id(r) not in vyd_id)      # Z3913: назначения, не выданные из-за состояния окна (предел взятых, «не готово к вводу») — не вина пула
    return dict(t=int(teper), nevina=nevina, okon=len(nm_okon), s_rez=len(nm_okon & {r['okno'] for r in rows}), kand=svodka.get('kandidatov', 0), gotovyh=svodka.get('gotovyh', 0),
                nazn=svodka.get('nazn', 0), vkl=bool(svodka.get('vkl')), vydano=len(vyd),
                dubli=dubli_nastoyashchie(c, {z: k for z, k in zs.items() if k > 1}), ved=sorted(r['okno'] for r in vyd if r['okno'] in okna_ved), vtoraya=vtorye_aktivnye(c),
                pary=sorted(f'{r["okno"]} {r["z"]}' for r in vyd), otkazy=otkazy, otsev=otsev,
                vozvr=vozvrashchennye(c, int(teper) - OKNO_MIN * 60 if ot is None else ot, teper))


def chitat(teper, put=None, minut=OKNO_MIN, krugov=KRUGOV):
    """Круги журнала за последние `minut` минут (не больше krugov), строго после последнего отката; нет файла/битые строки — пусто/пропуск."""
    try:
        with open(put_zhurnala(put), encoding='utf-8') as f:
            stroki = f.read().splitlines()[-CHITAT_STROK:]
    except OSError:
        return []
    res = []
    for ln in stroki:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if 'otkat' in d:
            res = []
        elif isinstance(d.get('t'), int) and d['t'] >= int(teper) - minut * 60:
            res.append(d)
    return res[-krugov:]


def zapisat(d, put=None):
    p = put_zhurnala(put)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(d, ensure_ascii=False) + '\n')


def proverka(zap, ran, c=None):
    """zap — круг сейчас, ran — прежние круги окна мерила (по времени). → (причины отката [строки], мерило dict).
    Z3560: c — очередь; повторная выдача пары (окно, «<Z>-priemka[N]»), когда это окно держит/держало проверку той же Z старым путём (priemka-vzyata), — НЕ петля: пара уходит в карантин отдельно (m['starye_pary']), пул не выключается."""
    vse = list(ran) + [zap]
    prich = []
    if zap['dubli']:
        prich.append('дубль: ' + ', '.join(zap['dubli']) + ' выдана нескольким окнам за один круг')
    if zap['ved']:
        prich.append('выдача окну ведущего: ' + ', '.join(zap['ved']))
    if zap['vtoraya']:
        prich.append('у окна две активные задачи: ' + ', '.join(zap['vtoraya']))
    # Z2288: пара (окно, Z), выданная ≥ 2 раз, — петля, КРОМЕ повторной выдачи после возврата Z на доработку (vozvrashchena между двумя выдачами); возвраты — поле vozvr круга
    vidana, povtor = {}, set()
    for r in vse:
        vozv = set(r.get('vozvr') or [])
        for p in vidana:
            if p.rsplit(' ', 1)[-1] in vozv:
                vidana[p] = False
        for p in r.get('pary', []):
            if vidana.get(p):
                povtor.add(p)
            vidana[p] = True
    petli = sorted(povtor)
    starye = []
    if c is not None and petli:
        import ochered_rabochih as Q
        starye = [p for p in petli if Q.proveryal_starym_putem_okno(c, pary_karantina([p])[0][0], pary_karantina([p])[0][1])]
        petli = [p for p in petli if p not in starye]
    if petli:
        prich.append('петля (пара окно+Z выдана повторно): ' + ', '.join(petli[:3]))
    if len(vse) >= 2 and all(r.get('vkl') and r.get('nazn', 0) - r.get('nevina', 0) > 0 and r.get('vydano', 0) == 0 for r in vse[-2:]):      # Z3913: назначения, упавшие на состоянии окна (nevina), круг «без выдач» не делают
        prich.append('два круга подряд без выдач при свободных окнах и назначенной работе')
    okon = sum(r['okon'] for r in vse)
    nazn = sum(r['nazn'] for r in vse)
    vyd = sum(r['vydano'] for r in vse)
    m = dict(krugov=len(vse), okon=okon, s_rez=sum(r['s_rez'] for r in vse), nazn=nazn, vydano=vyd, dubli=len(zap['dubli']), petel=len(petli), vtoryh=len(zap['vtoraya']), ved=len(zap['ved']))
    m['dolya_rez'] = (m['s_rez'] / okon) if okon else 1.0
    m['dolya_vyd'] = (vyd / nazn) if nazn else None
    nenorma = []
    if m['dolya_rez'] < 1:
        nenorma.append(f'окон с объяснённым результатом {m["dolya_rez"] * 100:.0f} % < 100 %')
    if m['dolya_vyd'] is not None and m['dolya_vyd'] < DOLYA_VYDACH:
        nenorma.append(f'выдано {m["dolya_vyd"] * 100:.0f} % назначенного < 90 %')
    if any(r['nazn'] >= VOSEM[0] and r['vydano'] < VOSEM[1] for r in vse):
        nenorma.append(f'при {VOSEM[0]}+ назначениях выдано меньше {VOSEM[1]}')
    m['nenorma'] = nenorma
    m['starye_pary'] = starye      # Z3560: повторы «окно держит проверку этой Z старым путём» — не петля, в карантин с пометкой
    m['petli_pary'] = petli      # Z2715: пары «<машина> <окно> <Z>» — их krug ставит в карантин, а не выключает пул
    m['otkazy'] = list(zap.get('otkazy') or [])      # Z180-ochered-s33: невыданные назначения ЭТОГО круга — в строку мерила
    return prich, m


def stroka_merila(m, suho):
    dv = 'нет назначений' if m['dolya_vyd'] is None else f'{m["dolya_vyd"] * 100:.0f} %'
    ok = m.get('otkazy') or []
    prich = (f' · не выдано {len(ok)}: ' + '; '.join(f'{o["okno"]} {o["z"]} {o["prichina"][:90]}' for o in ok[:V_STROKE]) + (' …' if len(ok) > V_STROKE else '')) if ok else ''
    return (f'мерило пула{" (сухо — журнал не пишется)" if suho else ""}: {m["krugov"]} кр. за ≤{OKNO_MIN} мин · окон с объяснённым результатом {m["dolya_rez"] * 100:.0f} % · выдано {m["vydano"]} из {m["nazn"]} назначенных ({dv}) · '
            f'дублей {m["dubli"]}, петель {m["petel"]}, вторых активных {m["vtoryh"]}, назначений ведущим {m["ved"]}' + prich + (' · НИЖЕ НОРМЫ: ' + '; '.join(m['nenorma']) if m['nenorma'] else ''))


def vykl_pul(put=None):
    """`off` в vydacha-pul.txt (временный файл + переименование). → '' или текст ошибки."""
    p = os.path.expanduser(put or R.VKL)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + f'.tmp{os.getpid()}'
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write('off\n')
        os.replace(tmp, p)
        return ''
    except OSError as e:
        return f'{type(e).__name__}: {e}'[:120]


PREFIKS_PETLI = 'петля (пара'      # начало причины петли в proverka(): по нему krug отличает её от прочих аварий
KARANTIN_MIN = 60                  # Z2715: минут карантина пары (окно, Z) после повторной выдачи


def pary_karantina(petli):
    """Z2715: 'router рабочие:r13 Z2691-priemka' → ('r13', 'Z2691-priemka') (машина и «рабочие:» отбрасываются; Z — последнее слово)."""
    import ochered_rabochih as Q
    res = []
    for p in petli:
        okno, _, z = str(p).rpartition(' ')
        res.append((Q.kto_norm(okno.rsplit(' ', 1)[-1]), z))
    return res


def karantin_petli(petli, tx, teper, put=None, ne_petlya=False):
    """Z2715 (директор 18:33): петля пары (окно, Z) → пара в карантин на KARANTIN_MIN мин (файл pul-karantin.json), ❗ строка ХОД, журнал сбрасывается (как после отката: те же две выдачи не поймают пару снова),
    пул остаётся включённым и выдаёт остальным; карантин читают vzyat/vzyat_z/vzyat_priemku и расчёт пула (ochered_rabochih.proverivshie_okna). Не записался файл — выключаем пул, как до Z2715 (защита не слабее)."""
    import ochered_rabochih as Q
    pary = pary_karantina(petli)
    osh = Q.karantin_dobavit(pary, teper, KARANTIN_MIN)
    if osh:
        osh2 = vykl_pul()
        return [dict(okno='пул: откат', napr='?', z=None, itog=f'карантин не записан ({osh}), пул выключен: {tx}',
                     hod=f'❗ ПУЛ: петля {tx}; карантин не записан ({osh})' + (f', выключить тоже не удалось ({osh2})' if osh2 else ', пул выключен') + '. Включить после разбора: printf on > ~/.local/state/remlab/vydacha-pul.txt', pusta=False)]
    zapisat(dict(otkat=int(teper), prichina=tx, karantin=[f'{o} {z}' for o, z in pary]), put)
    spisok = ', '.join(f'{o} {z}' for o, z in pary)
    nach = 'карточка приёмки выдана окну, которое уже проверяет/проверило эту сдачу старым путём (priemka-vzyata) — НЕ петля' if ne_petlya else 'пара (окно, Z) выдана повторно'
    return [dict(okno='пул: карантин', napr='?', z=None, itog=f'ПАРА В КАРАНТИНЕ {KARANTIN_MIN} мин: {spisok} ({tx})',
                 hod=f'❗ ПУЛ: {nach} — в карантин на {KARANTIN_MIN} мин: {spisok}. Пул НЕ выключен, остальным выдаёт; пара не назначается ни в круге, ни в vzyat-priemku, через {KARANTIN_MIN} мин снимается сама. '
                     f'Причина: {tx}. Разобрать, почему пара вернулась (журнал {ZHURNAL}).', pusta=False)]


def krug(rows, stroki, ved, svodka, c, teper, suho, put=None):
    """Итоги круга для obhod: → [dict-строки] (мерило + при откате ❗ в ХОД). В боевом круге пишет журнал и при причине выключает пул."""
    ran = chitat(teper, put)
    zap = zapis_kruga(rows, stroki, ved, svodka, c, teper, suho=suho, ot=ran[-1]['t'] if ran else None)
    prich, m = proverka(zap, ran, c)
    itog = stroka_merila(m, suho)
    out = [dict(okno='пул: мерило', napr='?', z=None, itog=itog, hod=None, pusta=False)]
    if not suho:
        zapisat(zap, put)
    starye = []
    if m.get('starye_pary') and not suho:      # Z3560: не петля — пару в карантин, пул не трогаем (даже когда есть другая авария: та решается ниже как обычно)
        starye = karantin_petli(m['starye_pary'], f'повторная выдача пары по проверке старым путём: {", ".join(m["starye_pary"][:3])}', teper, put, ne_petlya=True)
    elif m.get('starye_pary'):
        out.append(dict(okno='пул: откат', napr='?', z=None, itog=f'в боевом режиме пара ушла бы в карантин (проверка взята старым путём, не петля): {", ".join(m["starye_pary"][:3])}', hod=None, pusta=False))
    if not prich:
        return out + starye
    out += starye
    tx = '; '.join(prich)
    drugie = [p for p in prich if not p.startswith(PREFIKS_PETLI)]
    karantin = bool(m.get('petli_pary')) and not drugie      # Z2715: только петля пары — пул НЕ выключаем, пару в карантин; другие аварии — откат, как раньше
    if suho:
        out.append(dict(okno='пул: откат', napr='?', z=None, itog=(f'в боевом режиме пара ушла бы в карантин на {KARANTIN_MIN} мин: {tx}' if karantin else f'в боевом режиме пул выключился бы сам: {tx}'), hod=None, pusta=False))
        return out
    if karantin:
        return out + karantin_petli(m['petli_pary'], tx, teper, put)
    osh = vykl_pul()
    if osh:
        out.append(dict(okno='пул: откат', napr='?', z=None, itog=f'ОТКАТ НУЖЕН, но vydacha-pul.txt не записан ({osh}): {tx}', hod=f'❗ ПУЛ: нужен откат, но выключить не удалось ({osh}): {tx} — выключите вручную: printf off > ~/.local/state/remlab/vydacha-pul.txt', pusta=False))
        return out
    zapisat(dict(otkat=int(teper), prichina=tx), put)
    out.append(dict(okno='пул: откат', napr='?', z=None, itog=f'ПУЛ ВЫКЛЮЧЕН САМ: {tx}',
                    hod=f'❗ ПУЛ ВЫКЛЮЧЕН САМ (откат по мерилу, Astra п.5): {tx}. Выдача идёт по-старому; журнал {ZHURNAL} и закрепления в очереди сохранены. Включить снова — после разбора: printf on > ~/.local/state/remlab/vydacha-pul.txt',
                    pusta=False))
    return out
