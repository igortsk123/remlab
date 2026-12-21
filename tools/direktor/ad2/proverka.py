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
OPERACII_ZANYATY = ('queued', 'inflight', 'unknown', 'confirmed')     # машина занята до r11.stopped, в том числе после квитанции «confirmed» (Astra Н3)


def _nachala(c):
    """{(source, строка): начало текста} для слов владельца из журналов."""
    import import_tekushchee as imp
    return {(src, n): json.loads(raw).get('nachalo') for src, n, raw in
            c.execute(f"SELECT source,line,raw FROM legacy WHERE source IN ({','.join('?' * len(imp.ZHURNALY))}) AND raw LIKE '%\"msg\"%'", tuple(imp.ZHURNALY))}


def _provajder_slova(tekst):
    t = (tekst or '').lower()
    nashli = [p for p, slova in v.SLOVA_PROVAJDEROV.items() if any(x in t for x in slova)]
    return nashli[0] if len(nashli) == 1 else None


def neposmotrennye(c):
    """Очередь ручной проверки (Astra Н2; слово директора 21.12): КАЖДОЕ слово владельца, которое директор не пометил, — «деньги» (событие `ad2.vladelec`
    со ссылкой на слово, `vladelec.zapisat`) или «не деньги» (`vladelec.razobrat`, запись `ad2.vladelec.reshenie`). Пока в очереди есть хоть одно слово — платное
    стоит по ВСЕМ провайдерам (закрыто по умолчанию). Считаются слова новее начала контроля (самое раннее событие владельца в базе); пометка относится к ТОЧНОЙ
    редакции слова — новая правка снова в очереди. Регулярка денежных слов (`vladelec.DENGI`) здесь не решает ничего: она лишь ставит `podskazka` — на что директору
    посмотреть первым. Нейросеть не участвует. → [dict(id, bot, chat, mid, rev, received, nachalo, podskazka, provajder)] по времени слова."""
    import import_tekushchee as imp
    ev = v.sobytiya(c)
    ot_vladelca = [e for e in ev if e['bot'] not in ('provajder', 'direktor')]
    if not ot_vladelca:
        return []
    nach = min(e['t'] for e in ot_vladelca)
    pomecheno = {}                                                    # (бот, чат, номер) → редакции с пометкой «деньги»/«не деньги»
    for e in ot_vladelca:
        pomecheno.setdefault((e['bot'], e['chat'], str(e['mid'])), set()).add(e['rev'])
    for (raw,) in c.execute('SELECT details FROM history WHERE kind=?', (v.KIND_RESHENIE,)):
        d = json.loads(raw)
        b = c.execute('SELECT bot,chat,mid,rev FROM inbox WHERE id=?', (d['msg'],)).fetchone()
        if b:
            pomecheno.setdefault(tuple(b[:3]), set()).add(d['rev'] if d.get('rev') is not None else b[3])
    teksty = _nachala(c)
    out = []
    for i, bot, chat, mid, rev, ref, rec in c.execute("SELECT id,bot,chat,mid,rev,body_ref,received FROM inbox ORDER BY received, id"):
        if v.vremya(rec) <= nach or max(pomecheno.get((bot, chat, mid), (0,))) >= rev:   # пометка новой редакции покрывает старые, не наоборот
            continue
        txt = teksty.get((ref.split('/')[0], imp.stroka_ref(ref))) or ''
        out.append(dict(id=i, bot=bot, chat=chat, mid=int(mid), rev=rev, received=rec, nachalo=txt, podskazka=bool(v.DENGI.search(txt)), provajder=_provajder_slova(txt)))
    return out


def finansovye_slova(c, provajder=None):
    """Совместимое имя: очередь `neposmotrennye` (провайдер не фильтрует — непомеченное слово останавливает платное по всем)."""
    return neposmotrennye(c)


def _centy(micros):
    return -(-micros // MIKRO_V_CENT)


def plat_sobytiya(c, provajder, cel=None):
    out = []
    for subj, raw in c.execute('SELECT subject,details FROM history WHERE kind=? ORDER BY seq', (KIND_PLAT,)):
        d = json.loads(raw)
        if d['provajder'] == provajder and (cel is None or d['cel'] == cel):
            out.append(dict(d, op=subj))
    return out


def raskhod(c, provajder, cel, isklyuchit_op=None, valyuta=None):
    """(потрачено, зарезервировано, неизвестно) в центах по операциям, созданным через `order` этого модуля. Неизвестно — число операций, у которых
    нет верхней границы расхода (их нельзя вычесть из потолка)."""
    potracheno = zarez = neizv = 0
    for e in plat_sobytiya(c, provajder, cel):
        if e['op'] == isklyuchit_op:
            continue
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        platno = sum(n for n, in c.execute('SELECT micros FROM costs WHERE op=? AND currency=?', (e['op'], e.get('valyuta', 'USD'))))   # в валюте операции (пул)
        potracheno += _centy(platno) if platno > 0 else 0
        final = c.execute("SELECT 1 FROM history WHERE kind='r11.final' AND subject=?", (e['op'],)).fetchone()
        if st and st[0] in ('cancelled', 'failed') or final:
            continue
        if e.get('upper') is None or (valyuta and e.get('valyuta', 'USD') != valyuta):      # другая валюта, чем запрос, — сложить нельзя: как неизвестный расход
            neizv += 1
        else:
            zarez += max(0, _centy(e['upper']) - (_centy(platno) if platno > 0 else 0))
    return potracheno, zarez, neizv


def mashin_zanyato(c, provajder, cel, isklyuchit_op=None):
    """Сколько машин по цели занято (Astra Н3). Машина занята от постановки до `r11.stopped` — `confirmed` (машина взята и работает) ТОЖЕ занята; число машин
    берётся из события операции (`mashin`), а не «одна на операцию». Отменённая/проваленная без запуска и операция на ручной проверке (`review`) машину не держат."""
    n = 0
    for e in plat_sobytiya(c, provajder, cel):
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        ostanovlena = c.execute("SELECT 1 FROM history WHERE kind='r11.stopped' AND subject=?", (e['op'],)).fetchone()
        if e['op'] != isklyuchit_op and st and st[0] in OPERACII_ZANYATY and not ostanovlena:
            n += e.get('mashin', 1)
    return n


def kontrol_prichiny(c, na=None, dlya_peredachi=False):
    """Причины стопа по контролю журналов — последняя запись `ad2.kontrol`. Пусто — контроль свежий и чистый."""
    n = v.vremya(na, 'na') if na else v.seychas()
    rows = c.execute("SELECT details,at FROM history WHERE kind='ad2.kontrol' ORDER BY seq").fetchall()
    if not rows:
        return ['контроль журналов ни разу не записан — нужна дозапись свежего среза (dozapis.py)']
    # Astra Н1: свежесть — по времени СНЯТИЯ среза (`snyato`, манифест), не по времени записи контроля: повтор старого среза право не возвращает.
    # Берётся контроль самого свежего СНЯТОГО среза; запись без времени снятия (до этой доработки) свежей не бывает.
    def snyato(r):
        t = json.loads(r[0]).get('snyato')
        return v.vremya(t, 'snyato') if t else None
    s_vremenem = [(snyato(r), i, r) for i, r in enumerate(rows) if snyato(r)]
    if not s_vremenem:
        return ['контроль журналов записан без времени снятия среза — нужна дозапись свежего среза (dozapis.py)']
    t_snyato, _, row = max(s_vremenem, key=lambda x: (x[0], x[1]))
    d = json.loads(row[0])
    why = []
    vozrast = n - t_snyato
    if t_snyato > n + timedelta(minutes=5):
        why.append(f'срез {d["srez"]} снят в будущем ({d["snyato"]}) — время среза недостоверно')
    if vozrast > SVEZHEST_KONTROLYA:
        why.append(f'контроль журналов старый: срез {d["srez"]} снят {d["snyato"][:16]}Z ({int(vozrast.total_seconds() // 60)} мин назад, допустимо {int(SVEZHEST_KONTROLYA.total_seconds() // 60)}) — '
                   f'нужен свежий срез и дозапись; повтор старого среза свежести не возвращает')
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
    pot, zar, neizv = raskhod(c, provajder, cel, isklyuchit_op, valyuta)
    r.update(potracheno=pot, zarezervirovano=zar)
    r['preduprezhdeniya'] = stend_na_boevoj(c)                          # метка стенда на боевой базе — ИГНОР с ❗ (Astra Н4): проверка идёт как обычно, предупреждение видно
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


BEZ_PLATNOGO = 'net'


def razobrat_platnoe(zapis):
    """CLI: «провайдер:цель:центы:валюта» → кортеж для `mozhno`; «net» — платного действия нет."""
    if zapis == BEZ_PLATNOGO:
        return BEZ_PLATNOGO
    p = zapis.split(':')
    s.check(len(p) == 4 and p[2].isdigit(), 'платное: провайдер:цель:сумма_в_центах:валюта, например salad:k6:200:USD — или «net»')
    return (p[0], p[1], int(p[2]), p[3])


def proverit_platnoe(c, platnoe, *teksty):
    """ОБЯЗАТЕЛЬНАЯ проверка «можно ли» для поручений и указаний (Astra Б3; слово директора 21.12): `platnoe` — не по умолчанию, а ВСЕГДА названо:
    кортеж (провайдер, цель, сумма_центы, валюта) → общая проверка `mozhno`, не прошла — Conflict; или явное `BEZ_PLATNOGO` («net») — тогда в тексте поручения/указания
    не должно быть слов платных провайдеров (`vladelec.SLOVA_PROVAJDEROV`): упомянут — Conflict, платное действие надо назвать. → результат `mozhno` | None."""
    if platnoe == BEZ_PLATNOGO:
        t = ' '.join(str(x) for x in teksty).lower()
        nashli = [p for p, slova in v.SLOVA_PROVAJDEROV.items() if any(x in t for x in slova)]
        s.check(not nashli, f'в тексте упомянут платный провайдер ({", ".join(nashli)}), а платное действие не названо — указать (провайдер, цель, сумма, валюта)')
        return None
    s.check(isinstance(platnoe, (tuple, list)) and len(platnoe) == 4, 'платное действие поручения/указания надо назвать: (провайдер, цель, сумма_центы, валюта) или явно «net»')
    r = mozhno(c, *platnoe)
    s.check(r['ok'], 'платное действие не разрешено: ' + '; '.join(r['prichiny']))
    return r


def tekst(r):
    osn = 'можно: ' + (r.get('istochnik') or '') if r['ok'] else 'стоп: ' + '; '.join(r['prichiny'])
    return osn + ''.join('\n' + x for x in r.get('preduprezhdeniya') or [])             # ❗ про метку стенда на боевой — видно и при «можно», и при «стоп»


def stop_obshchij(c, na=None):
    """Общие причины стопа платного без привязки к цели — для строки сводки: контроль журналов, неразобранные финансовые слова, неясное по провайдерам."""
    why = kontrol_prichiny(c, na)
    ocher = neposmotrennye(c)
    if ocher:
        why.append(f"слов владельца без пометки директора: {len(ocher)} (первое {ocher[0]['bot']}/{ocher[0]['chat']}/{ocher[0]['mid']}) — «деньги» или «не деньги», vladelec.py ochered")
    why += stend_na_boevoj(c)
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
BOEVAYA_UMOLCH = '~/.local/state/remlab/ad2/ad2.sqlite'


def put_bazy(c):
    """Настоящий путь файла базы этого соединения (PRAGMA database_list); у базы в памяти — пусто."""
    for _, imya, fajl in c.execute('PRAGMA database_list'):
        if imya == 'main' and fajl:
            return os.path.realpath(fajl)
    return ''


def boevaya(c):
    """База — БОЕВАЯ (живая теневая база директора: AD2_BOEVAYA_BAZA или ~/.local/state/remlab/ad2/ad2.sqlite). Копии боя (репетиции, приёмка) — другие файлы."""
    return put_bazy(c) == os.path.realpath(os.path.expanduser(os.environ.get('AD2_BOEVAYA_BAZA') or BOEVAYA_UMOLCH))


def metka_stenda(c):
    """Метка стенда ЭТОЙ базы: запись ad2.stend с id экземпляра базы (project.instance) — чужая метка (из другого экземпляра) не действует."""
    inst = c.execute('SELECT instance FROM project').fetchone()[0]
    return any(json.loads(raw).get('instance') == inst for (raw,) in c.execute('SELECT details FROM history WHERE kind=?', (KIND_STEND,)))


def pometit_stend(c):
    """ТОЛЬКО стенды репетиции и тесты на копиях/временных базах (f_ispolnenie.repeticiya, scenarii.e15): платное там — имитатор провайдера, проверка слов
    владельца не нужна. Метка пишется в history вместе с id экземпляра базы и действует только на базе-стенде (Astra Н4); на БОЕВОЙ базе не пишется
    вовсе (Conflict), а уже стоящая там метка игнорируется с ❗ (stend_na_boevoj)."""
    s.check(not boevaya(c), 'метка стенда на боевой базе не ставится')
    if not metka_stenda(c):
        s.audit(c, KIND_STEND, 'stend', 'stend', prichina='репетиция/стенд: платное — имитатор провайдера', instance=c.execute('SELECT instance FROM project').fetchone()[0],
                rezhim=c.execute('SELECT mode FROM project').fetchone()[0])


def _stend(c):
    """Платное идёт без проверки слов владельца ТОЛЬКО если: на базе есть метка стенда ЭТОГО экземпляра и база не боевая."""
    return metka_stenda(c) and not boevaya(c)


def stend_na_boevoj(c):
    """❗ Метка стенда лежит в боевой базе: она игнорируется, проверка слов владельца идёт как обычно. → [текст] | []."""
    if boevaya(c) and c.execute('SELECT 1 FROM history WHERE kind=?', (KIND_STEND,)).fetchone():
        return ['❗ в боевой базе стоит метка стенда — игнорируется, платное проверяется как обычно; метку внёс чужой код — разобрать']
    return []


def valyuta_operacii(c, permit):
    """Валюта операции — валюта ПУЛА заказа (resources.define), не всегда USD (Astra В)."""
    import resources as r11
    scope = r11.read(c, 'scope', permit)
    pool = r11.read(c, 'pool', scope['pool']) if scope else None
    s.check(pool, 'платное: пул заказа не найден — валюта неизвестна')
    return pool['currency']


def vhod_order(c, item, permit, provider, cel, upper, mashin=1):
    """Вызывается из resources.order до создания операции. Платная операция без проверки не создаётся. → dict для записи `ad2.plat` | None (стенд / повтор)."""
    if _stend(c):
        return None
    s.check(provider in PLATNYE and cel, 'платное: провайдер из списка и цель (cel) обязательны')
    prev = c.execute('SELECT id FROM operations WHERE intent=?', (s.sha(s.encode(['r11', item, permit])),)).fetchone()
    if prev and c.execute('SELECT 1 FROM history WHERE kind=? AND subject=?', (KIND_PLAT, prev[0])).fetchone():
        return None
    s.check(upper is not None and type(upper) is int and upper >= 0, 'платная операция без верхней границы расхода не создаётся')
    s.check(type(mashin) is int and mashin >= 1, 'платное: число машин — целое от 1')
    valyuta = valyuta_operacii(c, permit)
    r = mozhno(c, provider, cel, _centy(upper), valyuta, mashin=mashin)
    s.check(r['ok'], 'платное не разрешено: ' + '; '.join(r['prichiny']))
    return dict(provajder=provider, cel=cel, upper=upper, summa=_centy(upper), valyuta=valyuta, mashin=mashin, istochnik=r['istochnik'])      # число машин и валюта — в событии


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
        r = mozhno(c, d['provajder'], d['cel'], d['summa'], d.get('valyuta', 'USD'), mashin=d.get('mashin', 1), isklyuchit_op=op)    # те же валюта и число машин, что при заказе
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
            r = mozhno(c, provajder, e['cel'], e['summa'], e.get('valyuta', 'USD'), na=na, mashin=e.get('mashin', 1), isklyuchit_op=e['op'])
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
    import dozapis as dz
    for imya in dz.OBYAZATELNYE:                                     # обязательные файлы среза (реестр, главные, блокнот…): у стенда без них — пустые
        if not os.path.exists(os.path.join(papka, imya)):
            open(os.path.join(papka, imya), 'wb').close()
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
    a.add_argument('--mashin', type=int, default=1, help='сколько машин запрашивается (по умолчанию одна)')
    x = a.parse_args()
    with s.tx(x.db, True) as c:
        r = mozhno(c, x.provajder, x.cel, x.summa, x.valyuta, na=x.na, mashin=x.mashin)
        print(tekst(r))
        sys.exit(0 if r['ok'] else 2)
