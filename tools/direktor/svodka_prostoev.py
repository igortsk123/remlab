#!/usr/bin/env python3
"""Z180-f3-svodka-prostoev (f3d; Astra pul2/high): простои рабочих окон по направлениям — раз в час одной строкой в ХОД «ПРОСТОИ по направлениям: №N минимум · работают · приоритетных · добавка ·
простой мин», отдельно УСТРАНИМЫЙ простой (готовая задача направления ждёт при свободном подходящем окне; цель ≤ 5 мин) и «пустая очередь» (окно свободно, готовых задач его направления нет).
Считает КОДОМ из состояния очереди и замеров обхода (окна, направление окна — как у выдачи), а не из текста ХОД. Без пинков: никому, кроме одной строки в ХОД раз в час, ничего не шлёт.

Как считается: каждый обход (≈5 мин) проходит по простаивающим окнам (vid=prostoj, не ведущие, машина не в пропуске), каждому дописывает прошедшие с прошлого замера минуты (не больше
SP_DT_MAX_MIN — пропущенные обходы не додумываем, число замеров печатается):
  • за окном взята задача очереди — «занято», в простой не идёт;
  • направление окна — napravlenie_vydachi (шапка в панели / история очереди / ХОД); не определено — «без направления» (отдельная цифра);
  • у направления есть готовая (gotova/vozvrashchena) задача — УСТРАНИМЫЙ простой, иначе — «пустая очередь» (если у направления вообще нет открытых задач — так и пишется).
Дольше всего окно ждёт при готовой работе — «ждёт до N мин» (since по окну, сбрасывается, когда окно занято или готовых нет); N > 5 — в строке ❗ «цель ≤ 5 мин не достигнута».
ОЗУ и лимит машин здесь не проверяются (это решает пул при выдаче); машина в `pinok-propusk.txt` в простой не идёт.
Состояние — ключ `sp` в состоянии обхода (pinki.json); печать — раз в SP_PECHAT_MIN после первого замера; при сбое записи в ХОД счётчики сохраняются до следующего обхода.
--suho / suho=True: считает на копии состояния и возвращает строку, ничего не пишет.

Z180-f3-pokazatel: СУТОЧНЫЙ показатель — раз в сутки (первый обход после 07:00 по Лондону) ещё одна строка в ХОД «ПОКАЗАТЕЛЬ ожидания за сутки: по направлениям — дольше всего ждала готовая
задача при свободном подходящем окне, число случаев дольше цели ≤5 мин; цель достигнута / не достигнута». Копится каждый обход в ключе `pk` состояния (не из текста ХОД; ключ `sp` каждый час
обнуляется, `pk` — только после печати). Пока пул окон выключен (`vydacha-pul.txt` не «on») — строка «пул выкл» без цифр. Сбой показателя не мешает почасовой строке и обходу."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402
import raspredelenie_okon as R  # noqa: E402

SP_DT_MAX_MIN = 10          # один замер добавляет не больше (обход раз в 5 мин; пропуск — не додумываем)
SP_PECHAT_MIN = 55          # строка в ХОД не чаще раза в 55 мин (обход каждые 5 мин → ровно раз в час)
SP_CEL_MIN = 5              # цель: готовая задача не ждёт свободного подходящего окна дольше 5 мин
HOD_ZAPIS_KOM = 'bash ~/igor/remlab/tools/direktor/bin/hod-zapis'      # на pakardev; текст — со стандартного ввода, метку времени ставит сам инструмент
NAPR = R.NAPR
PK_CHAS = 7                 # суточная строка — первый обход после 07:00 по Лондону


def novoe(teper):
    return dict(t0=teper, tlast=teper, zamerov=0, ust={}, pust={}, bez=0, zan=0, ozhid={}, mx={})


def pk_novoe(teper, pechat=None):
    return dict(t0=teper, tlast=teper, zamerov=0, mx={}, sluchaev={}, ep={}, pechat=pechat)


def pk_zamer(pk, okna, sp, teper):
    """К суточным счётчикам: дольше всего ожидание по направлению и число СЛУЧАЕВ (окно ждёт готовую задачу дольше цели; окно занято или готовых нет — случай кончился). `sp` — уже после zamer()."""
    ep = pk.setdefault('ep', {})
    zhivye = {o['okno'] for o in okna if o['klass'] == 'ustranimyj'}
    for k in [k for k in ep if k not in zhivye]:
        del ep[k]      # окно заняли или готовой работы не осталось — случай закончился
    for o in okna:
        if o['klass'] != 'ustranimyj':
            continue
        zhdet = (teper - sp['ozhid'].get(o['okno'], teper)) / 60.0
        e = ep.get(o['okno'])
        e = ep.setdefault(o['okno'], dict(sch=False))
        pk['mx'][o['napr']] = max(pk['mx'].get(o['napr'], 0.0), zhdet)
        if zhdet > SP_CEL_MIN and not e['sch']:
            e['sch'] = True
            pk['sluchaev'][o['napr']] = pk['sluchaev'].get(o['napr'], 0) + 1
    pk['tlast'] = teper
    pk['zamerov'] = pk.get('zamerov', 0) + 1
    return pk


def pk_stroka(pk, pul=True):
    """Строка в ХОД. Без слов, которые читает выдача/автосдача, и без номеров задач (только номера направлений)."""
    if not pul:
        return f'ПОКАЗАТЕЛЬ ожидания за сутки: пул окон выкл — считается после включения пула (цель ≤{SP_CEL_MIN} мин).'
    chasti = [f'№{n} дольше всего {pk["mx"][n]:.0f} мин, случаев дольше цели {pk["sluchaev"].get(n, 0)}' for n in NAPR if pk['mx'].get(n)]
    vse = sum(pk['sluchaev'].values())
    mx = max(list(pk['mx'].values()) or [0.0])
    cel = f'❗ цель ≤{SP_CEL_MIN} мин НЕ достигнута (случаев {vse})' if mx > SP_CEL_MIN else f'цель ≤{SP_CEL_MIN} мин достигнута'
    return (f'ПОКАЗАТЕЛЬ ожидания за сутки (за {(pk["tlast"] - pk["t0"]) / 60.0:.0f} мин, замеров {pk["zamerov"]}; готовая задача при свободном подходящем окне): '
            + ('; '.join(chasti) + '; остальные направления — без ожидания' if chasti else 'ожидания не было ни в одном направлении') + f'. Дольше всего {mx:.0f} мин — {cel}.')


def pk_pora(teper, pk):
    """True — пора печатать: после 07:00 по Лондону и сегодня ещё не печатали."""
    import datetime
    from zoneinfo import ZoneInfo
    d = datetime.datetime.fromtimestamp(teper, ZoneInfo('Europe/London'))
    return d.hour >= PK_CHAS and pk.get('pechat') != d.strftime('%Y-%m-%d')


def pk_den(teper):
    import datetime
    from zoneinfo import ZoneInfo
    return datetime.datetime.fromtimestamp(teper, ZoneInfo('Europe/London')).strftime('%Y-%m-%d')


def pokazatel(sost, okna, sp, zapusk_vyvod, teper, suho=False, pul=None):
    """Суточный показатель за один обход: копит и (раз в сутки после 07:00) пишет строку в ХОД. → dict(stroka, zapisano, oshibka). Любой сбой — в oshibka, не исключение."""
    res = dict(stroka=None, zapisano=False, oshibka=None)
    try:
        pul = R.pul_vkluchen() if pul is None else pul
        pk = sost.get('pk')
        if not isinstance(pk, dict) or not all(k in pk for k in ('t0', 'tlast', 'zamerov', 'mx', 'sluchaev', 'ep')):
            pk = pk_novoe(teper, (pk or {}).get('pechat') if isinstance(pk, dict) else None)
        if suho:
            pk = copy.deepcopy(pk)      # проба ничего не пишет
        else:
            sost['pk'] = pk
        if pul:
            pk_zamer(pk, okna, sp, teper)
        res['stroka'] = pk_stroka(pk, pul)
        if suho or not pk_pora(teper, pk):
            return res
        try:
            rc, out = zapusk_vyvod('pakardev', HOD_ZAPIS_KOM, res['stroka'])
        except Exception as e:      # noqa: BLE001
            rc, out = 1, f'{type(e).__name__}: {e}'
        if rc != 0:
            res['oshibka'] = f'суточный показатель: запись в ХОД не удалась (rc={rc}), счётчики сохранены: {str(out)[:120]}'
            return res
        sost['pk'] = pk_novoe(teper, pk_den(teper))      # сутки записаны — счёт заново
        res['zapisano'] = True
    except Exception as e:      # noqa: BLE001
        res['oshibka'] = f'суточный показатель: {type(e).__name__}: {e}'[:200]
    return res


def _kto(okno):
    return R.kto_norm(O.korotkoe(okno))


def klassifikatsiya(stroki, zadachi, ved, hod, hod_tekst, c, Q, teper, propusk=()):
    """→ [dict(okno, kto, minuty, klass 'ustranimyj'|'pusto'|'bez_napr'|'zanyato', napr|None)] по простаивающим не-ведущим окнам."""
    okna_ved = {(m, o) for m, o in (ved or {}).values()}
    vzyaty = {R.kto_norm(r.get('ispolnitel')) for r in zadachi if r.get('sost') == 'vzyata' and r.get('ispolnitel')}
    # Z180-ochered-s8: выдача обходом без ответа окна ≥10 мин — окно не «занято», а простаивает (иначе выдача «в пустоту» пряталась из простоев и меры)
    bez_otv = O.vydachi_bez_otveta(c, Q, hod_tekst, teper)
    for kto_b, zs in bez_otv.items():
        svoi = {r['z'] for r in zadachi if r.get('sost') == 'vzyata' and R.kto_norm(r.get('ispolnitel')) == kto_b}
        if svoi and svoi <= {x['z'] for x in zs}:      # все взятые окном задачи — без ответа (есть и живая взятая — окно занято по-настоящему)
            vzyaty.discard(kto_b)
    gotovo, gotova_s = {}, {}      # готовых по направлению; самая ранняя минута, с которой готовая работа уже ждёт
    posledn = {z: t for z, t in c.execute('SELECT z, MAX(t) FROM sobytiya GROUP BY z')}      # возврат/освобождение делает задачу готовой заново
    for r in zadachi:
        if r.get('sost') in R.GOTOVYE:
            n = R.napr_str(r.get('napr'))
            if n:
                gotovo[n] = gotovo.get(n, 0) + 1
                t = max(int(r.get('sozd_t') or 0), int(posledn.get(r['z']) or 0))
                gotova_s[n] = min(gotova_s.get(n, t), t)
    out = []
    for s in stroki:
        if s.get('vid') != 'prostoj' or s.get('minuty') is None or (s['mashina'], s['okno']) in okna_ved or s['mashina'] in propusk:
            continue
        kto = O.korotkoe(s['okno'])
        nm = f'{s["mashina"]} {s["okno"]}'
        if R.kto_norm(kto) in vzyaty:
            out.append(dict(okno=nm, kto=kto, minuty=s['minuty'], klass='zanyato', napr=None))
            continue
        bo = bez_otv.get(R.kto_norm(kto))
        if bo:      # выдача без ответа: простой по направлению задачи, которую окно не начало
            out.append(dict(okno=nm, kto=kto, minuty=s['minuty'], klass='bez_otveta', napr=str(bo[0]['napr']), z=bo[0]['z']))
            continue
        napr, src, _p = O.napravlenie_vydachi(s, ved, hod, hod_tekst, kto, c, teper, Q)
        if napr is None:
            out.append(dict(okno=nm, kto=kto, minuty=s['minuty'], klass='bez_napr', napr=None))
            continue
        napr = str(napr)
        o = dict(okno=nm, kto=kto, minuty=s['minuty'], klass='ustranimyj' if gotovo.get(napr) else 'pusto', napr=napr)
        if gotovo.get(napr):      # ждёт не дольше, чем окно свободно, и не дольше, чем готовая работа лежит (чужой глаз a16: отсчёт не с первого замера)
            o['zhdet_min'] = max(0.0, min(float(s['minuty']), (teper - gotova_s[napr]) / 60.0))
        out.append(o)
    return out


def zamer(sp, okna, teper):
    """Дописать в состояние `sp` минуты с прошлого замера (≤ SP_DT_MAX_MIN) по классификации окон; since — «ждёт при готовой работе»."""
    dt = max(0.0, min((teper - sp.get('tlast', teper)) / 60.0, float(SP_DT_MAX_MIN)))
    ozhid = sp.setdefault('ozhid', {})
    zhivy = set()
    for o in okna:
        dw = min(dt, float(o.get('minuty') or 0))      # окно свободно 1 мин — в простой +1 мин, а не весь шаг между замерами (чужой глаз a16)
        if o['klass'] == 'ustranimyj':
            sp['ust'][o['napr']] = sp['ust'].get(o['napr'], 0.0) + dw
            ozhid.setdefault(o['okno'], teper - o.get('zhdet_min', 0.0) * 60)
            zhivy.add(o['okno'])
            zhdet = (teper - ozhid[o['okno']]) / 60.0
            sp['mx'][o['napr']] = max(sp['mx'].get(o['napr'], 0.0), zhdet)
        elif o['klass'] == 'pusto':
            sp['pust'][o['napr']] = sp['pust'].get(o['napr'], 0.0) + dw
        elif o['klass'] == 'bez_otveta':
            bo = sp.setdefault('bo', {})
            bo[o['napr']] = bo.get(o['napr'], 0.0) + dw
        elif o['klass'] == 'bez_napr':
            sp['bez'] = sp.get('bez', 0.0) + dw
        else:
            sp['zan'] = sp.get('zan', 0.0) + dw
    for k in list(ozhid):
        if k not in zhivy:
            del ozhid[k]      # окно заняли / готовых не осталось — отсчёт ожидания заново
    sp['tlast'] = teper
    sp['zamerov'] = sp.get('zamerov', 0) + 1
    return sp


def stroka_hod(sp, tablica, konf=None, chasov_min=None):
    """Строка в ХОД: по направлению «№N минимум · работают · приоритетных · добавка · простой мин (устранимый … · пустая очередь …)» + итог."""
    chasti = []
    ust_vsego = pust_vsego = bo_vsego = 0.0
    for n in NAPR:
        t = tablica[n]
        u, p = sp['ust'].get(n, 0.0), sp['pust'].get(n, 0.0)
        b = sp.get('bo', {}).get(n, 0.0)      # Z180-ochered-s8: выдача без ответа окна — простой, не «занято»
        ust_vsego += u
        pust_vsego += p
        bo_vsego += b
        mx = sp['mx'].get(n, 0.0)
        ocher = ' · очередь пуста' if t['chasti'] == 0 else ''
        chasti.append(f'№{n} минимум {t["minimum"]} · работают {t["vzyato"]} · приоритетных {len(t["prioritetnye"])} · добавка +{t["dobavka"]} из {t["dobavka_max"]} · '
                      f'простой {u + p + b:.0f} мин (устранимый {u:.0f}{f", ждал до {mx:.0f}" if mx else ""}{f", без ответа на выдачу {b:.0f}" if b else ""})' + ocher)
    mx_vsego = max(list(sp['mx'].values()) or [0.0])
    cel = f'❗ цель ≤{SP_CEL_MIN} мин НЕ достигнута' if mx_vsego > SP_CEL_MIN else f'цель ≤{SP_CEL_MIN} мин достигнута'
    chas = (sp['tlast'] - sp['t0']) / 60.0
    return (f'ПРОСТОИ по направлениям за {chas:.0f} мин (замеров: {sp["zamerov"]}; минуты окон): ' + '; '.join(chasti) + f'. Устранимый простой всего {ust_vsego:.0f} мин '
            f'(готовая задача ждала при свободном подходящем окне; дольше всего {mx_vsego:.0f} мин, {cel}); пустая очередь отдельно {pust_vsego:.0f} мин; '
            f'без направления {sp.get("bez", 0.0):.0f} мин; заняты задачей (не простой) {sp.get("zan", 0.0):.0f} мин.'
            + (f' ❗ Окна не ответили на выдачу (задача взята обходом, окно не приступило ≥{O.VYDACHA_OTVET_MIN} мин — это простой, не «занято»): {bo_vsego:.0f} мин.' if bo_vsego else ''))


def pechat_okon(okna):
    nazv = dict(ustranimyj='устранимый простой', pusto='пустая очередь', bez_napr='без направления', zanyato='занято задачей', bez_otveta='без ответа на выдачу')
    return [f'  {o["okno"]} · простой {o["minuty"]} мин · {nazv[o["klass"]]}' + (f' · №{o["napr"]}' if o['napr'] else '') for o in okna]


def svodka_prostoev(stroki, ved, hod, hod_tekst, zapusk_vyvod, sost, teper, propusk=(), suho=False, Q=None, c=None, konf=None):
    """Один замер + (раз в час) строка в ХОД. → dict(stroka|None, okna, zapisano bool, oshibka|None, sp). Нет очереди (не router) — stroka None, okna []."""
    if Q is None or c is None:
        return dict(stroka=None, okna=[], zapisano=False, oshibka=None, sp=None)
    konf = konf or R.proverit_konfig({})
    zadachi = [dict(r) for r in Q.spisok(c)]
    okna = klassifikatsiya(stroki, zadachi, ved, hod, hod_tekst, c, Q, teper, propusk)
    sp = sost.get('sp')
    if not isinstance(sp, dict) or not all(k in sp for k in ('t0', 'tlast', 'ust', 'pust', 'mx', 'ozhid')):
        sp = novoe(teper)
    if suho:
        sp = copy.deepcopy(sp)      # проба ничего не пишет: считаем на копии
    else:
        sost['sp'] = sp
    zamer(sp, okna, teper)
    tablica = R.potrebnost(zadachi, konf)
    stroka = stroka_hod(sp, tablica, konf)
    mera = None      # Z180-ochered-s9: мера «система работает» (mera_prostoev.py); сбой меры не ломает замер простоев
    try:
        import mera_prostoev as MP
        mera = MP.izmerit(stroki, okna, ved, hod_tekst, teper, sost, propusk, suho)
        stroka = stroka + ' ' + mera['stroka']
    except Exception as e:      # noqa: BLE001
        mera = dict(oshibka=f'{type(e).__name__}: {e}'[:160])
    res = dict(stroka=stroka, okna=okna, zapisano=False, oshibka=None, sp=sp, mera=mera)
    res['pokazatel'] = pokazatel(sost, okna, sp, zapusk_vyvod, teper, suho=suho)      # Z180-f3-pokazatel: до почасовой записи — её исход показателю не мешает
    if suho or teper - sp['t0'] < SP_PECHAT_MIN * 60:
        return res
    try:
        rc, out = zapusk_vyvod('pakardev', HOD_ZAPIS_KOM, stroka)
    except Exception as e:      # noqa: BLE001
        rc, out = 1, f'{type(e).__name__}: {e}'
    if rc != 0:
        res['oshibka'] = f'запись в ХОД не удалась (rc={rc}), счётчики сохранены: {str(out)[:120]}'
        return res
    sost['sp'] = novoe(teper)      # час записан — счёт заново
    res['zapisano'] = True
    return res


def svodka_prostoev_obhoda(stroki, ved, hod, hod_tekst, zapusk_vyvod, sost, teper, propusk=(), suho=False):
    """Обёртка для main: очередь рабочих есть только на router; любой сбой — строка ошибки, обход идёт дальше. → (результат | None, ошибка | None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return None, None
        konf, _p = R.chitat_konfig()
        return svodka_prostoev(stroki, ved, hod, hod_tekst, zapusk_vyvod, sost, teper, propusk=propusk, suho=suho, Q=Q, c=(Q.otkryt_chtenie() if suho else Q.otkryt()), konf=konf), None
    except Exception as e:      # noqa: BLE001
        return None, f'{type(e).__name__}: {e}'[:200]
