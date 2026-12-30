#!/usr/bin/env python3
"""Z180-ochered-s9 (a12; план №1 шаг 9, исп. c6 → a12): мера «система работает» — сколько рабочих окон стоят дольше 10 мин БЕЗ обоснованной причины.

Считает КОДОМ из замера обхода и очереди (окна и их классификация — `svodka_prostoev.klassifikatsiya`), ничего не шлёт сама: возвращает число, строку и решение, а запись
в ХОД директору делает обход (`obhod_rabochie.pisat_direktoru`). `--suho` / suho=True: считает на копии состояния, ничего не пишет.

Что считается простоем без причины (окно vid=prostoj, стоит дольше MP_MIN мин): «пустая очередь» (у направления нет готовых задач), «слабый адрес» (направление окна не определено),
«устранимый» (готовая задача направления ждёт при свободном окне), «выдача без начала работы» (в ХОД есть ВЫДАЧА/ВЗЯЛ про окно, а окно по-прежнему стоит: считаем ФАКТИЧЕСКОЕ начало
работы — по виду окна, а не по отправленной команде).
Что НЕ считается: окна ведущих; окно с взятой задачей очереди (в т.ч. приёмка задачей); подтверждённая приёмка (своя строка окна в ХОД «ВЗЯЛ … приёмк…» за последние MP_PRIEMKA_MIN
мин); «ЖДУ … до ЧЧ:ММ» (ожидание до срока, `obhod_rabochie.zhdu_do`); машина в `pinok-propusk.txt` (лимит/пропуск машины). Знаменатель — рабочие окна без ведущих и пропущенных машин.
Норма 0–2 (из ~29). ≥3 два обхода подряд — «будить» директора; ≥6 за один обход — «сразу». Суточный показатель — по дню Лондона: замеров, среднее, максимум, сколько раз ≥3 и ≥6.
Состояние — словарь `mp` (ключ в состоянии обхода pinki.json)."""
import collections
import copy
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402

MP_MIN = 10                 # окно стоит дольше 10 мин
MP_NORMA = 2                # норма: 0–2
MP_PODRYAD = 3              # ≥3 два обхода подряд — будить директора
MP_SRAZU = 6                # ≥6 за один обход — сразу
MP_PRIEMKA_MIN = 30         # «ВЗЯЛ … приёмк…» от самого окна за последние 30 мин — приёмка подтверждена
MP_ZAMER_MIN_S = 120        # замеры чаще 2 мин — один обход (повторный вызов не двигает счётчики)
MP_DIR_RAZ_MIN = 30         # ❗ директору не чаще раза в 30 мин (обход ставит raz_min)
MP_SPISOK_MAX = 12          # в строку — не больше стольких окон (остальные «и ещё N»)

PRICHINY = dict(pusto='пустая очередь', bez_napr='слабый адрес (направление не определено)', ustranimyj='готовая задача ждёт', vydacha='выдача без начала работы')


def den_londona(teper):
    from zoneinfo import ZoneInfo
    return datetime.datetime.fromtimestamp(teper, ZoneInfo('Europe/London')).strftime('%Y-%m-%d')


def priemka_v_hod(hod_tekst, imya, teper, minut=MP_PRIEMKA_MIN):
    """Окно (автор строки) за последние minut мин написало в ХОД «ВЗЯЛ … приёмк…» — приёмка подтверждена самим окном; СДАЛ/ВЕРДИКТ/PASS после неё — снимает (приёмка кончилась)."""
    seichas = O.minuta_londona(teper)
    akt = False
    for ln in (hod_tekst or '').splitlines():
        m = O.HOD_VREMYA.match(ln.strip())
        if not m or (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 > minut:
            continue
        tek = ln.strip()[m.end():]
        avtor = re.match(r'\W*(?:ХОД\s+)?([\w-]+)', tek)
        if not (avtor and avtor.group(1).lower() == imya.lower()):
            continue
        up = tek.upper().replace('Ё', 'Е')
        if 'ВЗЯЛ' in up and 'ПРИЕМК' in up:
            akt = True
        elif akt and any(w in up for w in ('СДАЛ', 'ВЕРДИКТ', 'PASS', 'ПРИНЯТО', 'CHANGES')):
            akt = False
    return akt


def mera_okon(stroki, okna, ved, hod_tekst, teper, propusk=()):
    """→ dict(n, vsego, spisok [dict(okno, kto, minuty, prichina)], iskl {причина исключения: число}). Чистая функция: состояния не трогает."""
    okna_ved = {(m, o) for m, o in (ved or {}).values()}
    vsego = sum(1 for s in stroki if (s['mashina'], s['okno']) not in okna_ved and s['mashina'] not in propusk)
    spisok, iskl = [], collections.Counter()
    for o in okna:
        if float(o.get('minuty') or 0) <= MP_MIN:
            continue
        kto = o['kto']
        if o['klass'] == 'zanyato':
            iskl['взята задача очереди (в т.ч. приёмка задачей)'] += 1
            continue
        if O.zhdu_do(hod_tekst, kto, teper):
            iskl['ждёт до срока («ЖДУ … до ЧЧ:ММ»)'] += 1
            continue
        if priemka_v_hod(hod_tekst, kto, teper):
            iskl['приёмка подтверждена (ВЗЯЛ в ХОД)'] += 1
            continue
        pr = PRICHINY[o['klass']]
        if O.hod_pro_okno(hod_tekst, kto, teper, minut=MP_MIN + 5) and o['klass'] != 'zanyato':
            pr = PRICHINY['vydacha']      # команда ушла, а окно всё стоит — выдача не подтверждена работой
        spisok.append(dict(okno=o['okno'], kto=kto, minuty=int(o['minuty']), prichina=pr))
    spisok.sort(key=lambda x: -x['minuty'])
    return dict(n=len(spisok), vsego=vsego, spisok=spisok, iskl=dict(iskl))


def novoe(den):
    return dict(den=den, zamerov=0, summa=0, mx=0, tri=0, shest=0, podryad=0, tlast=0.0, vchera=None)


def reshenie(mp, n, teper):
    """Один обход: обновляет mp (замеры, подряд, сутки) и → None | 'budit' (≥3 два обхода подряд) | 'srazu' (≥6 за обход). Повторный вызов в пределах MP_ZAMER_MIN_S — None, счётчики те же."""
    den = den_londona(teper)
    if mp.get('den') != den:      # новый день Лондона: вчерашний итог остаётся на одну строку, счёт заново
        vch = None
        if mp.get('zamerov'):
            vch = dict(den=mp.get('den'), zamerov=mp['zamerov'], sred=round(mp['summa'] / mp['zamerov'], 1), mx=mp['mx'], tri=mp['tri'], shest=mp['shest'])
        mp.clear()
        mp.update(novoe(den))
        mp['vchera'] = vch
    if teper - float(mp.get('tlast') or 0) < MP_ZAMER_MIN_S and mp.get('zamerov'):
        return None
    mp['tlast'] = teper
    mp['zamerov'] += 1
    mp['summa'] += n
    mp['mx'] = max(mp['mx'], n)
    if n >= MP_SRAZU:
        mp['shest'] += 1
    if n >= MP_PODRYAD:
        mp['tri'] += 1
        mp['podryad'] += 1
    else:
        mp['podryad'] = 0
    if n >= MP_SRAZU:
        return 'srazu'
    if n >= MP_PODRYAD and mp['podryad'] >= 2:
        return 'budit'
    return None


def stroka_sutok(mp):
    if not mp.get('zamerov'):
        return ''
    s = (f'за сутки (день Лондона {mp["den"]}): замеров {mp["zamerov"]}, среднее {mp["summa"] / mp["zamerov"]:.1f}, максимум {mp["mx"]}, '
         f'≥{MP_PODRYAD} — {mp["tri"]} раз, ≥{MP_SRAZU} — {mp["shest"]} раз')
    v = mp.get('vchera')
    if v:
        s += f'; вчера ({v["den"]}): замеров {v["zamerov"]}, среднее {v["sred"]}, максимум {v["mx"]}, ≥{MP_PODRYAD} — {v["tri"]}, ≥{MP_SRAZU} — {v["shest"]}'
    return s


def stroka_mery(m, mp, resh):
    """Строка в сводку обхода и в часовую строку ХОД."""
    sp = '; '.join(f'{x["kto"]} {x["minuty"]} мин ({x["prichina"]})' for x in m['spisok'][:MP_SPISOK_MAX])
    if len(m['spisok']) > MP_SPISOK_MAX:
        sp += f'; и ещё {len(m["spisok"]) - MP_SPISOK_MAX}'
    iskl = '; '.join(f'{k} {v}' for k, v in sorted(m['iskl'].items()))
    sev = ('❗ СРАЗУ (≥%d)' % MP_SRAZU) if resh == 'srazu' else ('❗ БУДИТЬ (≥%d два обхода подряд)' % MP_PODRYAD) if resh == 'budit' else ('норма' if m['n'] <= MP_NORMA else 'выше нормы')
    s = f'МЕРА «система работает»: {m["n"]} из {m["vsego"]} окон стоят >{MP_MIN} мин без обоснованной причины ({sev}; норма 0–{MP_NORMA})'
    if sp:
        s += ' — ' + sp
    if iskl:
        s += f'. Не в счёт: {iskl}'
    suto = stroka_sutok(mp)
    return s + ('. ' + suto if suto else '') + '.'


def stroka_direktoru(m, resh):
    sp = '; '.join(f'{x["kto"]} {x["minuty"]} мин ({x["prichina"]})' for x in m['spisok'][:MP_SPISOK_MAX])
    kogda = f'≥{MP_SRAZU} окон за один обход' if resh == 'srazu' else f'≥{MP_PODRYAD} окон два обхода подряд'
    return (f'❗ мера «система работает» вне нормы ({kogda}): {m["n"]} из {m["vsego"]} окон стоят >{MP_MIN} мин без обоснованной причины — {sp}; '
            f'ведущим: выдать задачи из плана или погасить окна')


def izmerit(stroki, okna, ved, hod_tekst, teper, sost, propusk=(), suho=False):
    """Один замер меры для обхода. sost — состояние обхода (ключ `mp`); suho — на копии, ничего не пишется.
    → dict(n, vsego, spisok, iskl, reshenie None|'budit'|'srazu', stroka, dir|None, mp)."""
    mp = sost.get('mp') if isinstance(sost.get('mp'), dict) and all(k in sost['mp'] for k in ('den', 'zamerov', 'summa', 'podryad')) else novoe(den_londona(teper))
    if suho:
        mp = copy.deepcopy(mp)
    else:
        sost['mp'] = mp
    m = mera_okon(stroki, okna, ved, hod_tekst, teper, propusk)
    resh = reshenie(mp, m['n'], teper)
    m.update(reshenie=resh, stroka=stroka_mery(m, mp, resh), dir=stroka_direktoru(m, resh) if resh else None, mp=mp)
    return m
