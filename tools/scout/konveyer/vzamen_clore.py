"""Salad не дал машину (no_machine после `zhdat_mashinu_min`) → та же пачка САМА уходит на Clore (P-072, владелец TG 2938/2940).

Одно место для всех конвейеров: `run.py` отдаёт сюда ответ пакетных шагов на машине (`gen`, `forma_t2`, `chasti`). Clore не заказывается, когда в кошельке меньше `koshelek_min_usd`
(rules/clore.json): строка в журнал и директору «❓ пополнить», товары «ждёт ресурса».
"""
from __future__ import annotations

import dataclasses
import os
import sys
import time

from . import pamyat as PM

_SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DIREKTOR = os.path.join(os.path.dirname(_SCOUT), 'direktor')
ZHURNAL = 'clore-vzamen.log'


def bez_mashiny(rez) -> bool:
    return rez is not None and rez.status != 'proshla' and bool(PM.NET_MASHINY.search(rez.prichina or ''))


def vzamen_shagi() -> list:
    """Какие пакетные шаги уходят на Clore сами (rules/clore.json `vzamen_shagi`). Части — только с лёгким образом `chasti_baza`: образ 17 ГБ там не встаёт (директор 14.12)."""
    from . import shag_gen as G
    return list(G.nastrojki_ploshchadki('clore').get('vzamen_shagi', list(KLYUCHI)))


def porog_usd() -> float:
    from . import shag_gen as G            # здесь, а не сверху: run.py грузят и на ноде Salad, где кода gen нет
    return float(G.nastrojki_ploshchadki('clore')['koshelek_min_usd'])


def koshelek_usd(dop: dict) -> float:
    """Остаток кошелька Clore, долл. Ключ читает сам `clore_api` и никуда не печатается."""
    f = dop.get('koshelek_clore')
    if f is not None:
        return float(f() if callable(f) else f)
    clore = os.path.join(_SCOUT, 'clore')
    if clore not in sys.path:
        sys.path.insert(0, clore)
    import clore_api as CA
    return float(CA.Clore(CA.chitat_klyuch()).wallets().get('USD-Blockchain') or 0)


def soobschit(dop: dict, stroka: str) -> str:
    """Строка директору в его окно (та же вставка, что у пульса). → '' — ушла, иначе причина."""
    f = dop.get('stroka_direktoru')
    if f is not None:
        return f(stroka) or ''
    if _DIREKTOR not in sys.path:
        sys.path.insert(0, _DIREKTOR)
    try:
        import puls
        return puls.stroka_direktoru(stroka)
    except Exception as e:  # noqa: BLE001 — сообщение не ушло — прогон не падает, строка остаётся в журнале
        return f'{type(e).__name__}: {str(e)[:120]}'


def _zapisat(kontekst, log, stroka: str) -> None:
    log(f'   {stroka}')
    try:
        with open(os.path.join(kontekst.papka_progona, ZHURNAL), 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%d.%m %H:%M")} {stroka}\n')
    except OSError:
        pass


# у «частей» площадка — свой ключ: `ploshchadka` у к3/к4 = clore относится к покраске, части при этом идут на Salad
RAZRESHENIE = 'vzamen_clore'       # ключ dop: ровно true — тогда Salad-отказ без машины уходит на Clore; нет ключа или не true — ответ Salad остаётся как есть
KLYUCHI = {'gen': 'ploshchadka', 'forma_t2': 'ploshchadka', 'chasti': 'chasti_ploshchadka'}
# подменный драйвер в dop — ключ у каждого шага свой: clore_v_pasporta подменяет `zapusk` (формы из готовых файлов), а части идут на настоящем Salad
KRYUKI = {'gen': 'zapusk', 'forma_t2': 'zapusk', 'chasti': 'chasti_zapusk'}


def zamenit(f_paket, tovary: list, kontekst, otvet: dict, log=print, shag: str = 'gen') -> dict:
    """`otvet` — {номер: Rezultat} первого вызова шага `shag`. → он же; товары без машины Salad заменены ответом того же пакетного шага на Clore."""
    try:
        return _zamenit(f_paket, tovary, kontekst, otvet, log, shag)
    except Exception as e:  # noqa: BLE001 — сбой замены не стирает уже оплаченные ответы Salad
        log(f'   ❗ замена на Clore не прошла: {type(e).__name__}: {str(e)[:150]}')
        return otvet


def _zamenit(f_paket, tovary: list, kontekst, otvet: dict, log, shag: str) -> dict:
    dop, klyuch = kontekst.dop or {}, KLYUCHI[shag]
    if dop.get(RAZRESHENIE) is not True:        # по умолчанию замены НЕТ: Clore платный и по слову директора (29.12, 17:30 — прогон к1 сам ушёл на Clore); включает только явное true в dop
        return otvet
    if kontekst.suho or str(dop.get(klyuch) or '') == 'clore':
        return otvet
    if dop.get(KRYUKI[shag]) and 'koshelek_clore' not in dop:    # настоящих машин при подменном драйвере ЭТОГО шага не заказывают
        return otvet
    idut = [t for t in tovary if bez_mashiny(otvet.get(t.nomer))]
    if not idut:
        return otvet
    if shag not in vzamen_shagi():
        _zapisat(kontekst, log, f'Salad машину не дал; замена на Clore для «{shag}» выключена (rules/clore.json vzamen_shagi) — товаров ждёт Salad: {len(idut)}')
        return otvet
    visyat = [t for t in idut if otvet[t.nomer].chisla.get('ne_pogashena')]
    if visyat:                                           # группа Salad могла остаться жить — с заказом Clore платили бы за обе (otvet-62 §4)
        _zapisat(kontekst, log, f'❗ {PM.NE_POGASHENA} — Clore не заказываю (платили бы за обе), ждут Salad: {len(visyat)}')   # директору уже сказал сам шаг
        idut = [t for t in idut if t not in visyat]
        if not idut:
            return otvet
    porog = porog_usd()
    try:
        usd, pochemu = koshelek_usd(dop), ''
    except Exception as e:  # noqa: BLE001 — не знаем остаток — не заказываем
        usd, pochemu = None, f'кошелёк не прочитан ({type(e).__name__}: {str(e)[:100]})'
    if usd is None or usd < porog:
        tekst = pochemu or f'в кошельке {usd:.2f} долл., порог {porog:g}'
        stroka = f'❓ пополнить кошелёк Clore: {tekst}; Salad машину не дал, товаров ждёт ресурса: {len(idut)}; папка {kontekst.papka_progona}'
        _zapisat(kontekst, log, stroka)
        net = soobschit(dop, stroka)
        if net:
            _zapisat(kontekst, log, f'❗ строка директору не ушла: {net}')
        for t in idut:
            r = otvet[t.nomer]
            otvet[t.nomer] = dataclasses.replace(r, prichina=f'{r.prichina}; Clore не заказан: {tekst}')
        return otvet
    _zapisat(kontekst, log, f'Salad машину не дал — та же пачка ({len(idut)} товаров) уходит на Clore; в кошельке {usd:.2f} долл.')
    vtoroj = dataclasses.replace(kontekst, dop={**dop, klyuch: 'clore'}, clore_platno=kontekst.potolok > 0)
    try:
        novye = f_paket(idut, vtoroj)
    except Exception as e:  # noqa: BLE001 — сбой Clore не стирает ответ Salad
        _zapisat(kontekst, log, f'❗ Clore не запустился: {type(e).__name__}: {str(e)[:150]}')
        return otvet
    for t in idut:
        n, r = (novye or {}).get(t.nomer), otvet[t.nomer]
        if n is None or str(n.prichina).startswith('не подключено'):       # на Clore этой дороги нет (несколько фото) — ждёт Salad
            continue
        n.dollary = round(n.dollary + r.dollary, 6)
        n.chisla = {**n.chisla, 'vzamen': 'Salad не дал машину → Clore'}
        if n.status != 'proshla':
            n.prichina = f'после отказа Salad — на Clore: {n.prichina}'
        otvet[t.nomer] = n
    zameneny = [otvet[t.nomer] for t in idut if otvet[t.nomer].chisla.get('vzamen')]
    usd_z = sum(r.dollary_clore for r in zameneny)
    ne_vstali = [r for r in zameneny if r.chisla.get('zhdut_salad')]
    if ne_vstali:
        stroka = f'❗ {PM.ZHDUT_SALAD}: установка на Clore не прошла (GitHub, HF или PyG) — товаров {len(ne_vstali)}; папка {kontekst.papka_progona}'
        _zapisat(kontekst, log, stroka)
        net = soobschit(dop, stroka)
        if net:
            _zapisat(kontekst, log, f'❗ строка директору не ушла: {net}')
    if kontekst.dop is not None:                                        # строка отчёта прогона (директор, по otvet-37)
        kontekst.dop['clore_po_zamene'] = round(float(kontekst.dop.get('clore_po_zamene') or 0) + usd_z, 4)
    _zapisat(kontekst, log, f'из них Clore по замене: {usd_z:.2f} долл. (товаров {len(zameneny)})')
    return otvet
