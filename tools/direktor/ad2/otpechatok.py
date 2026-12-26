#!/usr/bin/env python3
"""AD2 · ОТПЕЧАТОК ЗАПУЩЕННОГО КОДА (Z140): что за код на самом деле выполняет сводка, сторож и будильник.

Каждая из трёх точек входа (ad2-obhod.sh → «svodka», rabochie.py storozh → «storozh», budilnik.py → «budilnik») при старте вызывает `zapisat(<компонент>)`.
Отпечаток считается по ФАКТИЧЕСКИ загруженному коду — по пути самого этого файла (realpath), а не по указателю current и не по git HEAD:
процесс, запущенный вчера из старого выпуска или из основной копии, оставит отпечаток старого выпуска / «не из выпуска» и сверка `version_check` его увидит.

  ~/.local/state/remlab/ad2/otpechatki/<komponent>.json
    komponent, vypusk (номер выпуска по манифесту), fakt (номер, пересчитанный по файлам на диске СЕЙЧАС), celost (ok | narushena | net-manifesta | net-vypusk),
    kommit, koren (каталог выпуска | None — запуск не из выпуска), kod (каталог ad2, откуда реально идёт код), cherez (путь, как его вызвали), iz_vypuska, pid, start_ticks, start, ts

Запись отпечатка не должна ронять компонент: любая ошибка — одна строка в stderr, компонент идёт дальше (пропавший отпечаток увидит сверка).
CLI: otpechatok.py zapisat <компонент> [--pid N] · otpechatok.py k-vypusku <файл выпуска сводки> (кладёт рядом строку отпечатка; владельцу её не показывают)."""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]
KOMPONENTY = ('svodka', 'storozh', 'budilnik')


def papka():
    if os.environ.get('AD2_OTPECHATKI'):
        return os.environ['AD2_OTPECHATKI']
    import vypusk
    return os.path.join(vypusk.sostoyanie_papka(), 'otpechatki')


def koren_vypuska(kod):
    """Ближайший каталог вверх от kod, где лежит MANIFEST.json; нет — код не из выпуска."""
    d = os.path.realpath(kod)
    while True:
        if os.path.isfile(os.path.join(d, 'MANIFEST.json')):
            return d
        roditel = os.path.dirname(d)
        if roditel == d:
            return None
        d = roditel


def tiki_starta(pid):
    """Время старта процесса в тиках ядра (поле 22 /proc/<pid>/stat): вместе с PID отличает тот же процесс от другого с тем же номером."""
    try:
        with open(f'/proc/{int(pid)}/stat', encoding='utf-8', errors='replace') as f:
            return int(f.read().rsplit(')', 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def zhiv(pid, tiki):
    """Процесс с этим PID и этим временем старта ещё работает."""
    t = tiki_starta(pid) if pid else None
    return t is not None and (tiki is None or t == tiki)


def snyat(komponent, pid=None, kod=None, now=None, cherez=None):
    kod = kod or HERE
    now = now or datetime.now(timezone.utc)
    pid = int(pid or os.getpid())
    koren = koren_vypuska(kod)
    o = dict(komponent=komponent, vypusk=None, fakt=None, celost='net-manifesta', kommit=None, koren=koren, kod=os.path.realpath(kod), cherez=cherez or os.path.abspath(kod),
             iz_vypuska=koren is not None, pid=pid, start_ticks=tiki_starta(pid), start=now.isoformat(timespec='seconds'), ts=int(now.timestamp()))
    if koren:
        try:
            import vypusk
            ok, bad, m, fakt = vypusk.proverit(koren)
            o.update(vypusk=(m or {}).get('id'), fakt=fakt, kommit=(m or {}).get('kommit'), celost='ok' if ok else 'narushena')
            if bad:
                o['problemy'] = bad[:5]
        except ImportError:
            o['celost'] = 'net-vypusk'
    return o


def zapisat(komponent, pid=None, kod=None, now=None, papka_=None):
    """Записать отпечаток; не падает. → dict | None."""
    try:
        o = snyat(komponent, pid, kod, now)
        d = papka_ or papka()
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, f'{komponent}.json')
        with open(f + f'.{os.getpid()}.tmp', 'w', encoding='utf-8') as fh:
            json.dump(o, fh, ensure_ascii=False)
        os.replace(f + f'.{os.getpid()}.tmp', f)
        return o
    except Exception as e:  # noqa: BLE001 — отпечаток не должен ронять компонент; пропажу увидит сверка
        print(f'otpechatok: не записан ({komponent}): {type(e).__name__}: {e}'[:200], file=sys.stderr)
        return None


def prochitat(komponent, papka_=None):
    try:
        with open(os.path.join(papka_ or papka(), f'{komponent}.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def stroka(o):
    """Строка отпечатка для файла выпуска сводки."""
    if not o:
        return 'AD2-отпечаток: нет'
    return (f'AD2-отпечаток: {o["komponent"]} · выпуск {(o.get("vypusk") or "НЕ ИЗ ВЫПУСКА")[:12]} · коммит {(o.get("kommit") or "-")[:9]} · целость {o.get("celost")} · '
            f'{o.get("kod")} · pid {o.get("pid")} · старт {o.get("start")}')


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    z = sub.add_parser('zapisat')
    z.add_argument('komponent', choices=KOMPONENTY)
    z.add_argument('--pid', type=int)
    k = sub.add_parser('k-vypusku')
    k.add_argument('fajl')
    x = ap.parse_args(argv)
    if x.cmd == 'zapisat':
        zapisat(x.komponent, x.pid)
        return 0
    try:
        o = prochitat('svodka')
        with open(x.fajl + '.otpechatok', 'w', encoding='utf-8') as f:                    # рядом с файлом выпуска, не внутри него: владельцу уходит только сам файл
            f.write(stroka(o) + '\n')
    except OSError as e:
        print(f'otpechatok: не записан рядом с {x.fajl}: {e}'[:200], file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
