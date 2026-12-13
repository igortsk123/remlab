"""ВОРОТА «ПЕРВАЯ МОДЕЛЬ» — один код для всех конвейеров (план `konveyer-75-vse-01.md` § «Что сделать» п. 4, З20): `run.py --vorota`.

Первый товар, чью модель делает нейросеть, проходит все шаги до листа. Лист — в `<папка>/vorota.json`; прогон ждёт `<папка>/vorota-otvet.txt`:
Решает ПЕРВОЕ слово ответа: «годна», «го», «ок», «да», «принято», «+» — идут остальные (но если дальше есть «брак» или «стоп» — не понял); «брак», «нет», «стоп» — стоп; другое —
строка «не понял ответ, жду» и ждём дальше; 20 минут без понятного ответа — стоп. Остальные товары до ответа не запускаются и денег не тратят.
Повтор той же команды: «годна» — ворота пройдены; иначе начинает с ворот (прежний ответ переименован, первый товар из кэша стоит 0).
"""
from __future__ import annotations

import glob
import os
import re
import time

from . import pasport as P

OTVET = 'vorota-otvet.txt'
ZAPROS = 'vorota.json'
ZHDAT_S = 1200                       # тишина дольше — выходим, машину и деньги не держим
SHAG_OPROSA_S = 15
NEUDACH_PODRYAD = 3                  # столько платных товаров без листа — ворота не из чего открыть, дальше не тратим
DA = frozenset(('годна', 'годен', 'годно', 'го', 'ок', 'окей', 'ok', 'да', 'принято', 'принята', 'принят', '+'))


class VorotaStop(RuntimeError):
    pass


def otvet(papka: str) -> str:
    try:
        with open(os.path.join(papka, OTVET), encoding='utf-8') as f:
            return f.readline().strip().lower()
    except OSError:
        return ''


def reshenie(t: str) -> str:
    """Ответ человека: 'da' — годна, 'net' — стоп, '' — не понял (ждём). Решает первое слово: «годна, замечаний нет» — годна, «нет, брак ножек» — стоп. Согласие, а дальше «брак»/«стоп» — не понял."""
    s = re.findall(r'\+|[^\W_]+', t.lower())
    pervoe = s[0] if s else ''
    brak = lambda x: x.startswith(('брак', 'забрак'))
    if pervoe in DA:
        return '' if any(x == 'стоп' or brak(x) for x in s[1:]) else 'da'     # «ок, но брак в цвете» — ни пускать, ни ронять: переспросить
    if pervoe in ('нет', 'стоп') or brak(pervoe):
        return 'net'
    return ''


def godna(t: str) -> bool:
    return reshenie(t) == 'da'


def projti(nomera: list, papka: str, odin, log=print, spat=time.sleep, chasy=time.time, zhdat_s: float = ZHDAT_S) -> None:
    """`odin(номер)` прогоняет один товар и отдаёт (путь листа | None, модель сделана кодом, платили ли). Возврат — ворота открыты, иначе `VorotaStop`."""
    t = otvet(papka)
    if godna(t):
        log('ворота «первая модель»: пройдены раньше (ответ «годна»)')
        return
    if t:                                                             # прежний отказ не должен останавливать повтор после починки
        n = len(glob.glob(os.path.join(papka, OTVET + '.bylo-*')))
        os.replace(os.path.join(papka, OTVET), os.path.join(papka, f'{OTVET}.bylo-{n + 1}'))
    neudach, nomer, list_ = 0, None, None
    for n in nomera:
        put, kodom, platil = odin(n)
        if put and not kodom:
            nomer, list_ = n, put
            break
        neudach += bool(platil and not put)
        if neudach >= NEUDACH_PODRYAD:
            raise VorotaStop(f'ворота: {neudach} платных товара без модели — разберите причину, остальные не запускал')
    if nomer is None:
        log('ворота «первая модель»: ни одной модели нейросети с листом — смотреть нечего, идём обычным порядком')
        return
    P.zapisat_json_atomno(os.path.join(papka, ZAPROS), {'nomer': nomer, 'list': list_, 'zhdu_do_s_epohi': round(chasy() + zhdat_s)})
    log(f'ворота «первая модель»: {nomer}, лист {list_} — жду {os.path.join(papka, OTVET)} («годна»/«ок»/«+» или «брак: причина»), {zhdat_s / 60:.0f} мин')
    konec, neponyatnyj = chasy() + zhdat_s, ''
    while True:
        t = otvet(papka)
        r = reshenie(t)
        if r == 'da':
            log('ворота «первая модель»: годна — идут остальные')
            return
        if r == 'net':
            raise VorotaStop(f'ворота: первая модель не принята ({t[:200]}) — остальные не запускал')
        if t and t != neponyatnyj:                                    # одна строка на каждый новый непонятный ответ, не на каждый опрос
            neponyatnyj = t
            log(f'ворота «первая модель»: не понял ответ «{t[:200]}», жду — первой строкой «годна» или «брак: причина»')
        if chasy() >= konec:
            hvost = f' (последний не понял: «{neponyatnyj[:200]}»)' if neponyatnyj else ''
            raise VorotaStop(f'ворота: {zhdat_s / 60:.0f} мин без ответа{hvost} — остальные не запускал; повтор той же команды начнёт с ворот')
        spat(SHAG_OPROSA_S)
