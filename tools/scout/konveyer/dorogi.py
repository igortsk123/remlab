"""Дороги конвейера и где они оборваны (чек-лист приёмки п.12, владелец TG 5465/5467; совет 318 P2). Только паспорта, без денег и нейросети.

Дорога — путь товара до модели: «одно фото», «несколько фото», «кодом», сверх того «части» (там, где в паспортах есть шаг chasti).
Шаг дороги ОБОРВАН, когда ни один её товар его не прошёл и хотя бы у одного он «не проверено» или «не подключено» по своей причине — не следом за отказом выше.
Брак (`ne_proshla`) дорогу не обрывает: он виден числом «дошли».
"""
from __future__ import annotations

from collections import Counter

DOROGI = ('одно фото', 'несколько фото', 'кодом')
CHASTI = 'части'
PUT = {'odno': 'одно фото', 'mv': 'несколько фото', 'kod': 'кодом'}      # поле паспорта put.put
SLEDOM = ('не запускался:', 'нет входа от предыдущих шагов')             # причина не своя, а шагом выше
NET_DOROGI = {'ne_primenima': 'не применима', 'net_kartochki': 'нет карточки'}  # put.net_dorogi.vid (Z289): модель не нужна / товара нет в products
KONEC = 'upak'                                                           # шаг прошёл — товар дошёл до модели
PRICHINA_ZNAKOV = 90


def _zapisi(pasport: dict) -> dict:
    return {z.get('imya'): z for z in pasport.get('shagi') or [] if z.get('imya')}


def _obryv(zapisi: list) -> tuple | None:
    """Записи одного шага по товарам дороги → (сколько товаров, самая частая причина) или None (шаг пройден кем-то или своей причины нет)."""
    if any(z.get('status') == 'proshla' for z in zapisi):
        return None
    prichiny = [str(z.get('prichina') or 'причина не названа') for z in zapisi
                if 'не подключ' in str(z.get('prichina') or '') or (z.get('status') == 'ne_provereno' and not str(z.get('prichina') or '').startswith(SLEDOM))]
    if not prichiny:
        return None
    return len(prichiny), Counter(prichiny).most_common(1)[0][0][:PRICHINA_ZNAKOV]


def _proshel(zapis: dict | None) -> bool:
    """Шаг дал модель: прошёл, или ему нечего делать по своей причине («модель из кода — сжимать нечего»), а не следом за «не меш» выше (`шаг …`)."""
    z = zapis or {}
    return z.get('status') == 'proshla' or (z.get('status') == 'ne_primenyaetsya' and not str(z.get('prichina') or '').startswith('шаг '))


def _ne_doshel(zapisi: dict) -> bool:
    """Модель отдана взамен настоящей («не дошёл: покраска — …» у к3 и к4: форма без краски) — дорога до модели этим товаром не доказана."""
    return any(str(z.get('prichina') or '').startswith('не дошёл:') for z in zapisi.values())


def _probnyj(zapisi: dict) -> bool:
    """Пробный паспорт `--suho`: платный шаг не запускали — дорогой этот товар ещё не шёл, «оборвана» по нему не пишем."""
    return any(str(z.get('prichina') or '').startswith(('нужна машина (--suho)', 'нужен пересчёт (--suho)')) for z in zapisi.values())


def dorogi(pasporta: list, reshenie=None, obyavleny: list | None = None) -> list[dict]:
    """Паспорта товаров одного конвейера → [{doroga, tovarov, doshlo, obryvy: [{shag, tovarov, prichina}]}]; дорога без товаров тоже в списке (tovarov 0).
    `reshenie(паспорт)` → 'ok'|'brak'|None — решение человека о форме (`reshenie_cheloveka.dlya_dorog`): шаг «форма», оставленный программой на глаз, им закрыт."""
    gruppy = {d: [] for d in DOROGI}
    est_chasti, s_chastyami, poryadok = False, [], []
    for p in pasporta:
        z = _zapisi(p)
        poryadok += [i for i in z if i not in poryadok]
        d = PUT.get((p.get('put') or {}).get('put'))
        if d and not _probnyj(z):
            if reshenie and (z.get('forma') or {}).get('status') == 'ne_provereno' and (slovo := reshenie(p)):
                z = {**z, 'forma': {**z['forma'], 'status': 'proshla' if slovo == 'ok' else 'ne_proshla'}}
            gruppy[d].append(z)
        if 'chasti' in z:
            est_chasti = True
            if z['chasti'].get('status') != 'ne_primenyaetsya' and not str(z['chasti'].get('prichina') or '').startswith(SLEDOM):
                s_chastyami.append(z)
    vse_zapisi = [_zapisi(p) for p in pasporta]
    put_rabotaet = any((z.get('put') or {}).get('status') in ('proshla', 'ne_primenyaetsya') for z in vse_zapisi)
    out = []
    for doroga, tovary in [*gruppy.items(), *([(CHASTI, s_chastyami)] if est_chasti else [])]:
        obryvy = []
        for shag in (['chasti'] if doroga == CHASTI else poryadok):
            if shag == 'put' and put_rabotaet:                      # вход общий для всех дорог: кого-то он пропустил — значит подключён
                continue
            o = _obryv([z[shag] for z in tovary if shag in z])
            if o:
                obryvy.append({'shag': shag, 'tovarov': o[0], 'prichina': o[1]})
                break                                               # первый оборванный шаг — дальше всё следом за ним
        konec = 'chasti' if doroga == CHASTI else KONEC
        net = obyavleny is not None and not tovary and any(PUT[i] == doroga for i in PUT if i not in obyavleny)
        out.append({**({'net': 'конвейер берёт одно фото' if doroga == PUT['mv'] else 'такой дороги у конвейера нет'} if net else {}),
                    'doroga': doroga, 'tovarov': len(tovary), 'doshlo': sum(_proshel(z.get(konec)) and not _ne_doshel(z) for z in tovary), 'obryvy': obryvy})
    return out


def net_dorogi(pasporta: list) -> dict:
    """Z406: товары, которым дорога не нужна («N/A: причина», запись Z289 `put.net_dorogi.vid`) → {вид: сколько}. Дорогой не считаются, «дошли» не меняют."""
    c = Counter()
    for p in pasporta:
        n = (p.get('put') or {}).get('net_dorogi')
        if isinstance(n, dict) and n.get('vid'):
            c[str(n['vid'])] += 1
    return dict(c)


def oborvannye(spisok: list) -> list[dict]:
    """Плоский список обрывов для сводки прогона: [{doroga, shag, tovarov, iz, prichina}]."""
    return [{'doroga': d['doroga'], 'shag': o['shag'], 'tovarov': o['tovarov'], 'iz': d['tovarov'], 'prichina': o['prichina']} for d in spisok for o in d['obryvy']]


def vosklicaniya(spisok: list, imena: dict | None = None) -> list[str]:
    """Те же ❗, что на странице (`stroka`), коротко — для `schet.txt`."""
    out = []
    for d in spisok:
        if d['tovarov'] and d['obryvy']:
            o = d['obryvy'][0]
            out.append(f'❗ дорога «{d["doroga"]}» оборвана на шаге {(imena or {}).get(o["shag"], o["shag"])} ({o["tovarov"]})')
        elif d['tovarov'] and not d['doshlo']:
            out.append(f'❗ дорога «{d["doroga"]}»: не дошёл ни один из {d["tovarov"]}')
    return out


def stroka(spisok: list, net: dict | None = None) -> str:
    """Одна строка на конвейер — для страницы и лога. `net` — `net_dorogi(паспорта)`: «N/A: причина» отдельной графой, к «дошли» не прибавляется."""
    chasti = []
    for d in spisok:
        if not d['tovarov']:
            chasti.append(f'{d["doroga"]} — ' + (f'N/A: {d["net"]}' if d.get('net') else 'товаров не было'))
        elif d['obryvy']:
            o = d['obryvy'][0]
            chasti.append(f'❗ {d["doroga"]} — ОБОРВАНА на шаге {o["shag"]} ({o["tovarov"]} из {d["tovarov"]}: {o["prichina"]}), дошли {d["doshlo"]}')
        elif not d['doshlo']:                                       # п.12: дорога доказана, только когда по ней дошёл хоть один настоящий товар
            chasti.append(f'❗ {d["doroga"]} — не дошёл ни один из {d["tovarov"]}')
        else:
            chasti.append(f'{d["doroga"]} — дошли {d["doshlo"]} из {d["tovarov"]}')
    if net:
        chasti.append('N/A: ' + ', '.join(f'{NET_DOROGI.get(v, v)} {n}' for v, n in sorted(net.items())))
    return 'Дороги: ' + ' · '.join(chasti)
