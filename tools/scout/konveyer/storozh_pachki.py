#!/usr/bin/env python3
"""Сторож «пачка стоит» (владелец TG 4635, «ошибка → сразу защита»; директор 22.12).

Пачка конвейера (Clore/Salad) начата, в очереди есть товары, а живого драйвера нет больше `MIN_MIN` минут — это тревога директору:
строка в журнал пачки, файл тревоги для обхода и строка в окно директора. Автоперезапуска НЕТ: решает человек.
Потолка денег в условии нет (владелец TG 4636: на поиск машины порога нет); пачка, дошедшая до конца (`svodka.json`), — итог, не тревога.

  • очередь — товары списка, у которых в папке пачки нет паспорта с прошедшим шагом `gen`;
  • живой драйвер — процесс, в командной строке которого есть путь папки пачки (run.py, обёртка, clore_driver.py, trellis_trial.py);
  • «не больше N минут без драйвера» — время первого замера без драйвера хранится в `<папка>/storozh-pachki.json`; тревога одна на простой.

    python3 tools/scout/konveyer/storozh_pachki.py --papka ПАПКА --spisok ФАЙЛ [--min 10] [--tsikl 60] [--odin-raz]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
TOOLS = os.path.dirname(SCOUT)

MIN_MIN = 10.0
SVODKA = 'svodka.json'
SOSTOYANIE = 'storozh-pachki.json'
ZHURNAL = 'storozh-pachki.log'
PAPKA_TREVOG = '~/remlab-logs/trevogi'      # файлы `pachka-stoit-<папка>.txt` — их читает обход


def _json(put: str):
    try:
        with open(put, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _papka_tovara(papka: str, nomer: str) -> str:
    magazin, _, hesh = nomer.partition(':')
    return os.path.join(papka, f'{magazin}_{hesh}')


def ochered(papka: str, nomera: list) -> list:
    """Товары без прошедшего шага gen в паспорте папки пачки."""
    out = []
    for n in nomera:
        d = _json(os.path.join(_papka_tovara(papka, n), 'pasport.json')) or {}
        shagi = d.get('shagi') if isinstance(d.get('shagi'), list) else []
        if not any(s.get('imya') == 'gen' and s.get('status') == 'proshla' for s in shagi if isinstance(s, dict)):
            out.append(n)
    return out


def zhivoj_drajver(papka: str) -> bool:
    """Есть ли процесс, в командной строке которого путь папки пачки (кроме самого сторожа)."""
    ya = os.getpid()
    cel = os.path.realpath(papka)
    for d in os.listdir('/proc'):
        if not d.isdigit() or int(d) == ya:
            continue
        try:
            with open(f'/proc/{d}/cmdline', 'rb') as f:
                kom = f.read().decode('utf-8', 'replace').replace('\0', ' ')
        except OSError:
            continue
        if 'storozh_pachki' in kom:
            continue
        if papka in kom or cel in kom:
            return True
    return False


def _soobschit_direktoru(stroka: str) -> str:
    sys.path.insert(0, os.path.join(TOOLS, 'direktor'))
    try:
        import puls
        return puls.stroka_direktoru(stroka, shapka='[сторож пачки] ')
    except Exception as e:  # noqa: BLE001 — сообщение не ушло: тревога остаётся в журнале и файле
        return f'{type(e).__name__}: {str(e)[:120]}'


def proverit(papka: str, nomera: list, *, seychas: float | None = None, zhivoj=None, soobschit=None, min_min: float = MIN_MIN, papka_trevog: str = PAPKA_TREVOG) -> str:
    """Один замер. → 'itog' | 'rabotaet' | 'pusto' | 'zhdem' | 'trevoga' | 'trevoga-uzhe'. Ничего не запускает и не перезапускает."""
    if not os.path.isdir(papka):
        return 'ne-nachata'                                   # пачку ещё не запускали — сторожить нечего
    t = time.time() if seychas is None else seychas
    put_sost = os.path.join(papka, SOSTOYANIE)
    sost = _json(put_sost) or {}
    if os.path.exists(os.path.join(papka, SVODKA)):
        return 'itog'
    if (zhivoj or zhivoj_drajver)(papka):
        if sost:
            _zapisat(put_sost, {})
        return 'rabotaet'
    ost = ochered(papka, nomera)
    if not ost:
        return 'pusto'
    t0 = sost.get('bez_drajvera_s')
    if t0 is None:
        _zapisat(put_sost, {'bez_drajvera_s': t, 'trevoga': False})
        return 'zhdem'
    if t - t0 < min_min * 60:
        return 'zhdem'
    if sost.get('trevoga'):
        return 'trevoga-uzhe'
    stroka = (f'❗ пачка стоит: в {os.path.basename(papka.rstrip("/"))} товаров в очереди {len(ost)} ({", ".join(ost[:3])}{"…" if len(ost) > 3 else ""}), '
              f'живого драйвера нет {(t - t0) / 60:.0f} мин, итога (svodka.json) нет. Автоперезапуска нет — решает директор')
    with open(os.path.join(papka, ZHURNAL), 'a', encoding='utf-8') as f:
        f.write(f'{time.strftime("%d.%m %H:%M", time.gmtime(t))} {stroka}\n')
    kuda = os.path.expanduser(papka_trevog)
    os.makedirs(kuda, exist_ok=True)
    with open(os.path.join(kuda, f'pachka-stoit-{os.path.basename(papka.rstrip("/"))}.txt'), 'w', encoding='utf-8') as f:
        f.write(stroka + '\n')
    why = (soobschit or _soobschit_direktoru)(stroka)
    if why:
        with open(os.path.join(papka, ZHURNAL), 'a', encoding='utf-8') as f:
            f.write(f'   в окно директора не вставлено: {why}\n')
    _zapisat(put_sost, {'bez_drajvera_s': t0, 'trevoga': True})
    return 'trevoga'


def _zapisat(put: str, obj) -> None:
    tmp = put + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f)
    os.replace(tmp, put)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--papka', required=True)
    ap.add_argument('--spisok', required=True)
    ap.add_argument('--min', type=float, default=MIN_MIN)
    ap.add_argument('--tsikl', type=float, default=60.0, help='секунд между замерами')
    ap.add_argument('--odin-raz', action='store_true')
    a = ap.parse_args(argv)
    sys.path.insert(0, os.path.dirname(TOOLS))
    from tools.scout.konveyer import kontrakt as K
    nomera = K.chitat_spisok(a.spisok)
    while True:
        v = proverit(a.papka, nomera, min_min=a.min)
        print(f'{time.strftime("%d.%m %H:%M:%S")} {v}', flush=True)
        if a.odin_raz or v == 'itog':
            return 0 if v != 'trevoga' else 1
        time.sleep(a.tsikl)


if __name__ == '__main__':
    sys.exit(main())
