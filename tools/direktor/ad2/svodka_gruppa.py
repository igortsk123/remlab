#!/usr/bin/env python3
"""AD2 · КОРОТКАЯ СВОДКА В ГРУППУ «ОБЩЕЕ» (Z180-n9, слово владельца TG 7701/7703, 28.12): «короткую, только по каждому направлению что идёт».

Вид — семь строк «N. Направление — что идёт (кто)»; проблема — «❗» в самой строке. Без процентов, без списков «✅ Z…», без разбора обходов. Текст ≤ 1200 знаков,
простой (без разметки): уходит в группу без темы (чат -1005835219050) как есть, `format: text`.

Вход (только чтение): реестр задач `zadachi.tsv` (9-е поле — номер направления, см. reestr.py), единый список направлений `napravleniya.tsv` (napravleniya6.kanon_spisok),
журнал задач (zhurnal_zadach.sostoyanie — кто держит задачу, закрыта ли, стоит ли). Базу AD2 и сеть не трогает, модель не вызывает, ничего не отправляет.

    svodka_gruppa.py tekst [--reestr ФАЙЛ] [--vyvod ФАЙЛ] [--esli-izmenilos]   печатает текст (и пишет в файл); --esli-izmenilos: текст как в последней ПОДТВЕРЖДЁННОЙ
                                                                              отправке — ничего не печатает, код 3 (не слать то же самое каждый час)
    svodka_gruppa.py kvitanciya <номер сообщения в группе> [--fayl ФАЙЛ]       записывает «ушло»: хеш последнего текста + номер сообщения + время (квитанция по сообщению)

Что считается «идёт»: открытая задача направления (в реестре < 100 % и в журнале не закрыта), сперва срочные (🔥/❗/«срочно»), потом те, что держит рабочий, потом по убыванию %.
(кто) — рабочие окна из журнала задач (pakardev/c6 → c6); у задач без окна — «в очереди». ❗ в строке: открытые задачи есть, а рабочего ни у одной нет («стоит»); журнал
показывает остановку (STOP); задачи ждут слова (ZHDU). Направление без задач — «задач пока нет». Открытые задачи без направления — одна строка «❗ без направления: N» (раскладка в реестре)."""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import napravleniya6 as n6  # noqa: E402
import reestr  # noqa: E402

MAKS_ZNAKOV = 1200                         # владелец: «короткую»; Telegram держит 4096, но читать длинное он не станет
MAKS_CHTO = 46                             # знаков на одну задачу в строке направления
REESTR = '~/.local/share/remlab/zadachi.tsv'
SOSTOYANIE = '~/.local/state/remlab/ad2/svodka-gruppa-sostoyanie.json'
PROBLEMA = '❗'


def london(now=None):
    """Лондонское время (зима UTC, лето +1): zoneinfo, если есть; иначе UTC (зимой то же самое)."""
    now = now or datetime.now(timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return now.astimezone(ZoneInfo('Europe/London'))
    except Exception:  # noqa: BLE001
        return now


def put(p):
    return os.path.expanduser(p)


def _obr(t, n):
    """Обрезка по границе слова (не посреди слова): «…» только если что-то отброшено."""
    t = ' '.join((t or '').replace('🔥', '').split())
    if len(t) <= n:
        return t
    k = t.rfind(' ', 0, n - 1)
    return t[:k if k >= n // 2 else n - 1].rstrip(' ,;:—-') + '…'


def chto(z, dl=MAKS_CHTO):
    """«Что делаем» простыми словами: 8-е поле реестра, иначе начало сути до первого « — », « (», «;» или «:»."""
    t = (z.get('dop') or '').strip()
    if not t:
        t = re.split(r'\s+[—–]\s+|\s\(|;|: ', z['sut'], 1)[0]
    return _obr(t, dl).rstrip('.')


def ispolnitel(zh):
    """Рабочее окно задачи по журналу: 'pakardev/c6' → 'c6'; нет — None."""
    okno = (zh or {}).get('okno')
    if not okno:
        return None
    r = str(okno).rsplit('/', 1)[-1].strip()
    return (r[len('remlab-'):] if r.startswith('remlab-') else r) or None


def zhurnal_zadach_chitat():
    """{Zn: {status, okno}} из журнала задач; не читается — {} (сводка тогда без «кто» и без ❗ о простое: честно — «нет данных» — см. tekst(zh=None))."""
    try:
        import zhurnal_zadach as j
        st, _ = j.sostoyanie()
        return {k: dict(status=v.get('status'), okno=v.get('okno')) for k, v in st['z'].items()}
    except Exception:  # noqa: BLE001
        return None


def zadachi_iz_reestra(tekst_reestra):
    """Список dict(id, sut, dop, pr, napr, razdel, kto) исправных строк реестра."""
    out = []
    for x in reestr.razobrat(tekst_reestra):
        if x['vid'] == 'zadacha':
            out.append(dict(id=x['z'], sut=x['sut'], dop=x['dop'] or '', pr=int(x['pct']), napr=(x['napr'] or '').strip(), razdel=x['razdel'], kto=x['kto']))
    return out


def otkryta(z, zh):
    if zh is not None and (zh.get(z['id']) or {}).get('status') in ('ZAKRYT', 'OTMENENA'):
        return False
    return z['pr'] < 100


def stroka_napravleniya(n, nazv, zz, zh, lim=2, dl=MAKS_CHTO):
    """Строка направления; (текст, есть_проблема). Нет задач — «задач пока нет»; все закрыты — «всё принято»."""
    if not zz:
        return f'{n}. {nazv} — задач пока нет', False
    otkr = [z for z in zz if otkryta(z, zh)]
    if not otkr:
        return f'{n}. {nazv} — всё принято', False
    st = lambda z: ((zh or {}).get(z['id']) or {}).get('status')       # noqa: E731
    def klyuch(z):
        return (not n6.srochnaya(z), 0 if (zh and ispolnitel((zh or {}).get(z['id']))) else 1, -z['pr'], z['id'])
    otkr.sort(key=klyuch)
    pokaz = otkr[:lim]
    chast = '; '.join(chto(z, dl) for z in pokaz) + (f' … ещё {len(otkr) - lim}' if len(otkr) > lim else '')
    rab = []
    for z in otkr:
        r = ispolnitel((zh or {}).get(z['id']))
        if r and r not in rab:
            rab.append(r)
    bed = []
    if zh is not None:
        if not rab:
            bed.append('стоит без рабочего')
        if any(st(z) == 'STOP' for z in otkr):
            bed.append('остановлено')
        if any(st(z) == 'ZHDU' for z in otkr):
            bed.append('ждёт ответа')
    kto = ', '.join(rab[:3]) + (f' и ещё {len(rab) - 3}' if len(rab) > 3 else '') if rab else ('в очереди' if zh is not None else 'нет данных о рабочих')
    s = f'{n}. {nazv} — {chast} ({kto})'
    return (s + f' {PROBLEMA} ' + ', '.join(bed)) if bed else s, bool(bed)


def tekst(zz, spisok, zh, now=None, maks=MAKS_ZNAKOV):
    """Текст сводки ≤ maks знаков. Не умещается — по одной задаче в строке, потом короче «что»; шапка и строка «без направления» остаются."""
    now = london(now)
    shapka = f'Коротко по направлениям · {now:%d.%m %H:%M}'
    po, bez = n6.raskladka(zz, spisok)
    bez = [z for z in bez if otkryta(z, zh)]
    for lim, dl in ((2, MAKS_CHTO), (1, MAKS_CHTO), (1, 32), (1, 22)):
        stroki = [stroka_napravleniya(n, nazv, po[n], zh, lim, dl)[0] for n, nazv in spisok]
        hvost = [f'{PROBLEMA} без направления: {len(bez)} (раскладка в реестре, 9-е поле)'] if bez else []
        t = '\n'.join([shapka, ''] + stroki + hvost)
        if len(t) <= maks:
            return t
    return t[:maks - 1].rstrip() + '…'                              # последняя страховка; на реальных данных не нужна


def sha8(t):
    return hashlib.sha256(t.encode('utf-8')).hexdigest()[:8]


def _sost_put():
    return put(os.environ.get('AD2_SVODKA_GRUPPA') or SOSTOYANIE)


def sostoyanie():
    try:
        return json.load(open(_sost_put(), encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def telo(t):
    """Хеш без шапки со временем: тот же смысл в другую минуту — не «изменилось»."""
    return '\n'.join(t.splitlines()[1:])


def izmenilos(t):
    return sostoyanie().get('sha8') != sha8(telo(t))


def zapisat_kvitanciyu(t, nomer, now=None):
    p = _sost_put()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    d = dict(sha8=sha8(telo(t)), nomer=str(nomer), vremya=f'{london(now):%d.%m %H:%M}')
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(d, fh, ensure_ascii=False)
    os.replace(tmp, p)
    return d


def sobrat(reestr_put=None, now=None):
    r = put(reestr_put or os.environ.get('AD2_REESTR') or REESTR)
    zz = zadachi_iz_reestra(open(r, encoding='utf-8').read())
    spisok = n6.kanon_spisok()
    if not spisok:
        raise n6.Oshibka('нет файла направлений napravleniya.tsv')
    return tekst(zz, spisok, zhurnal_zadach_chitat(), now)


def main(argv=None):
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    t = sub.add_parser('tekst')
    t.add_argument('--reestr')
    t.add_argument('--vyvod')
    t.add_argument('--esli-izmenilos', action='store_true', dest='izm')
    k = sub.add_parser('kvitanciya')
    k.add_argument('nomer')
    k.add_argument('--fayl', help='файл текста, который ушёл (из tekst --vyvod); без него — текст собирается заново')
    k.add_argument('--reestr')
    ar = a.parse_args(argv)
    try:
        tx = open(put(ar.fayl), encoding='utf-8').read().rstrip('\n') if getattr(ar, 'fayl', None) else sobrat(ar.reestr)
    except (n6.Oshibka, OSError) as e:
        print(f'❗ сводка в группу не собрана: {e}', file=sys.stderr)
        return 2
    if ar.cmd == 'kvitanciya':
        if not re.fullmatch(r'\d{1,12}', ar.nomer):
            print('номер сообщения — число', file=sys.stderr)
            return 2
        print(json.dumps(zapisat_kvitanciyu(tx, ar.nomer), ensure_ascii=False))
        return 0
    if ar.izm and not izmenilos(tx):
        return 3
    if ar.vyvod:
        with open(put(ar.vyvod), 'w', encoding='utf-8') as fh:
            fh.write(tx + '\n')
    print(tx)
    return 0


if __name__ == '__main__':
    sys.exit(main())
