"""ВОРОТА «ПЕРВАЯ МОДЕЛЬ» — один код для всех конвейеров (план `konveyer-75-vse-01.md` § «Что сделать» п. 4, З20): `run.py --vorota`.

Первый товар, чью модель делает нейросеть, проходит все шаги до листа. Лист — в `<папка>/vorota.json`; прогон ждёт `<папка>/vorota-otvet.txt`:
«годна» — идут остальные; «брак: …» — стоп; 20 минут тишины — стоп. Остальные товары до ответа не запускаются и денег не тратят.
Повтор той же команды: «годна» — ворота пройдены; иначе начинает с ворот (прежний ответ переименован, первый товар из кэша стоит 0).
"""
from __future__ import annotations

import glob
import os
import time

from . import pasport as P

OTVET = 'vorota-otvet.txt'
ZAPROS = 'vorota.json'
ZHDAT_S = 1200                       # тишина дольше — выходим, машину и деньги не держим
SHAG_OPROSA_S = 15
NEUDACH_PODRYAD = 3                  # столько платных товаров без листа — ворота не из чего открыть, дальше не тратим


class VorotaStop(RuntimeError):
    pass


def otvet(papka: str) -> str:
    try:
        with open(os.path.join(papka, OTVET), encoding='utf-8') as f:
            return f.readline().strip().lower()
    except OSError:
        return ''


def godna(t: str) -> bool:
    return t.startswith(('годна', 'годен', 'годно'))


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
    log(f'ворота «первая модель»: {nomer}, лист {list_} — жду {os.path.join(papka, OTVET)} («годна» или «брак: причина»), {zhdat_s / 60:.0f} мин')
    konec = chasy() + zhdat_s
    while True:
        t = otvet(papka)
        if godna(t):
            log('ворота «первая модель»: годна — идут остальные')
            return
        if t:
            raise VorotaStop(f'ворота: первая модель не принята ({t[:200]}) — остальные не запускал')
        if chasy() >= konec:
            raise VorotaStop(f'ворота: {zhdat_s / 60:.0f} мин без ответа — остальные не запускал; повтор той же команды начнёт с ворот')
        spat(SHAG_OPROSA_S)
