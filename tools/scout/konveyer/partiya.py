"""Партия — это товары конвейера, а не одна команда (починка конвейеров № 2 и № 3, `konveyer-pochinka-1213.md`).

Ворота первой модели, «платное — из main», общий счёт денег и тариф проверяются вокруг `run.vypolnit`: мелкий прогон, поток по одному товару и прямой вызов
проходят их так же, как большая команда. Что прошло без ворот и не из main, копится по конвейеру в `<папка счёта>/<конвейер>/partiya.uchet`:
  • `bez_vorot` — товары платных прогонов после последнего «годна»; набралось `vorota_ot_tovarov` — нужны ворота (dop vorota=false — осознанно без);
  • `ne_main` — товары прогонов не из main (записаны по копиям кода, считаются вместе); набралось `vorota_ot_tovarov` — отказ (проба меньше по-прежнему можна, P-061).
    Записи копии, которой на диске больше нет, стираются: иначе старые пробы закрыли бы новые навсегда.
"""
from __future__ import annotations

import contextlib
import datetime
import fcntl
import json
import os
import zoneinfo

from . import pasport as P
from . import schet as SCH
from . import vorota as VR

UCHET = 'partiya.uchet'                 # не *.json: эти файлы папки счёта — брони `schet.dolya`


RASHOD_CLORE = '~/remlab-logs/clore/rashod.tsv'                  # тот же файл, что пишет драйвер Clore

class NeSMain(RuntimeError):
    pass


class TarifVyshe(RuntimeError):
    pass


def proverit_tarif(dop: dict) -> None:
    """Все ключи ступени (`gen_tier`, `k3_tier_formy`, `k3_tier_kraski`…): только low (владелец TG 5947 — повышение не работает)."""
    vyshe = sorted(f'{k}={v}' for k, v in (dop or {}).items() if 'tier' in k and str(v or 'low').strip().lower() != 'low')
    if vyshe:
        raise TarifVyshe(f'тариф только low (владелец TG 5947: повышение не работает) — уберите {", ".join(vyshe)}')


@contextlib.contextmanager
def _uchet(d: str):
    """Учёт под замком; записывается только при выходе без исключения — отказанный прогон в счёт не идёт."""
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, '.uchet.lock'), 'w') as zamok:
        fcntl.flock(zamok, fcntl.LOCK_EX)
        put = os.path.join(d, UCHET)
        try:
            with open(put, encoding='utf-8') as f:
                u = json.load(f)
        except FileNotFoundError:
            u = {}
        yield u
        P.zapisat_json_atomno(put, u)


def _stroka_rashoda(konvejer: str, papka: str, salad: float, clore: float, log) -> None:
    """Обе суммы прогона — комментарием в `rashod.tsv` Clore (строки по заказам пишет драйвер). Трат Clore не было — не пишем."""
    if not clore:
        return
    tekst = f'итог конвейера {konvejer} по папке {papka}: Salad {salad:.2f} долл., Clore {clore:.2f} долл. (Clore в потолок конвейера не входит)'
    log(tekst)
    put = os.path.expanduser(RASHOD_CLORE)
    try:
        os.makedirs(os.path.dirname(put), exist_ok=True)
        with open(put, 'a', encoding='utf-8') as f:
            f.write(f'# {datetime.datetime.now(zoneinfo.ZoneInfo("Europe/London")):%d.%m %H:%M}\t{tekst}\n')
    except OSError as e:
        log(f'rashod.tsv не записан: {type(e).__name__}')


@contextlib.contextmanager
def vorota_i_dengi(nomera: list, kontekst, konvejer: str, potolok_konvejera: float, vorota_ot: int, papka_scheta: str, kopiya: str,
                   ne_main: str, potracheno, papki, log, clore=lambda p: 0.0):
    """Вокруг платного прогона. `ne_main` — '' или причина «это не main»; `kopiya` — корень копии кода. Выставляет `kontekst.potolok` из общего счёта."""
    d = os.path.join(os.path.expanduser(papka_scheta), konvejer)
    with _uchet(d) as u:
        bez = sorted(set(u.get('bez_vorot') or []) | set(nomera))
        vetki = u.setdefault('ne_main', {})
        for net_kopii in [k for k in vetki if not os.path.isdir(k)]:
            del vetki[net_kopii]
        if ne_main:
            vetka = sorted(set(vetki.get(kopiya) or []) | set(nomera))
            vse = set(vetka).union(*vetki.values())                             # по всем копиям не из main; один товар в двух копиях — один
            if len(vse) >= vorota_ot:
                raise NeSMain(f'платная партия только с main (владелец TG 5677): {ne_main}; не из main по конвейеру уже {len(vse)} товаров (мелкие прогоны считаются вместе)')
            vetki[kopiya] = vetka
        else:
            vetki.pop(kopiya, None)
        u['bez_vorot'] = bez
    if ne_main:                                                         # проба из ветки можна (P-061: сперва 1 товар до вливания) — с пометкой в сводке
        log('проба не из main: ' + ne_main)
        kontekst.dop['proba_ne_s_main'] = ne_main
    if len(bez) >= vorota_ot:                                           # сперва первая модель на глаз
        kontekst.dop.setdefault('vorota', True)
    with SCH.dolya(papka_scheta, konvejer, kontekst.papka_progona, potolok_konvejera, kontekst.potolok, potracheno, papki, clore) as (potolok, stroka):
        log(stroka)
        kontekst.potolok = potolok
        try:
            yield
        finally:
            _stroka_rashoda(konvejer, kontekst.papka_progona, potracheno(kontekst.papka_progona), clore(kontekst.papka_progona), log)
    if kontekst.dop.get('vorota') and VR.godna(VR.otvet(kontekst.papka_progona)):
        with _uchet(d) as u:
            u['bez_vorot'] = []                                         # глаз посмотрел — счёт «без ворот» с нуля
