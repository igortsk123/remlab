#!/usr/bin/env python3
"""AD2 · КОРОТКАЯ СВОДКА В ГРУППУ «ОБЩЕЕ» (Z180-n9/n10, слово владельца TG 7701/7703, 28.12): «короткую, только по каждому направлению что идёт».

Вид — семь строк «N. Направление — что идёт (кто)»; проблема — «❗» в самой строке. Без процентов, без списков «✅ Z…», без разбора обходов. Текст ≤ 1200 знаков,
простой (без разметки): уходит в группу без темы (чат -1005835219050) как есть, `format: text`.

Вход (только чтение): реестр задач `zadachi.tsv` (9-е поле — номер направления, см. reestr.py), единый список направлений `napravleniya.tsv` (napravleniya6.kanon_spisok),
журнал задач (zhurnal_zadach). Базу AD2 и сеть не трогает, модель не вызывает, ничего не отправляет.

    svodka_gruppa.py tekst [--reestr ФАЙЛ] [--vyvod ФАЙЛ] [--esli-izmenilos]   печатает текст (и пишет в файл); --esli-izmenilos: текст как в последней ПОДТВЕРЖДЁННОЙ
                                                                              отправке — ничего не печатает, код 3 (не слать то же самое каждый час)
    svodka_gruppa.py kvitanciya <номер сообщения в группе> [--fayl ФАЙЛ]       записывает «ушло»: хеш последнего текста + номер сообщения + время (квитанция по сообщению)

Что считается «идёт»: открытая задача направления (в реестре < 100 % и в журнале не закрыта); сперва срочные (🔥/❗/«срочно»), потом те, где за последние 6 ч кто-то работал,
потом по убыванию %. «Что» — последняя строка ХОД этой задачи из журнала (коротко: без времени, номера задачи, хешей и путей); ХОДа нет — «что делаем» реестра.
(кто) — Z180-n10 (если есть файл директора ~/.local/state/remlab/kto-napravleniya.tsv «N<TAB>окна» — берётся он, расчёта по этому направлению нет): НЕ окно закреплённой задачи, а последние выдачи и ходы: окно из «выдано» (naznacheno) за 6 ч и автор строки ХОД за 6 ч; нет ни того ни другого —
первое окно из поля «кто» реестра; нет и его — «в очереди». ❗ в строке: открытые задачи есть, а рабочего ни у одной нет («стоит»); журнал показывает остановку (STOP);
задача ждёт слова (ZHDU). Направление без задач — «задач пока нет». Открытые задачи без направления — одна строка «❗ без направления: N» (раскладка в реестре)."""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import napravleniya6 as n6  # noqa: E402
import reestr  # noqa: E402

MAKS_ZNAKOV = 1200                         # владелец: «короткую»; Telegram держит 4096, но читать длинное он не станет
MAKS_CHTO = 46                             # знаков на одну задачу в строке направления
CHASOV = 6                                 # «последние выдачи» — за сколько часов смотрим, кто работает (директор 28.12, Z180-n10)
REESTR = '~/.local/share/remlab/zadachi.tsv'
KTO_FAYL = '~/.local/state/remlab/kto-napravleniya.tsv'     # необязательно: «N<TAB>окна через пробел» — слово директора о том, кто сейчас в направлении (сильнее расчёта)
SOSTOYANIE = '~/.local/state/remlab/ad2/svodka-gruppa-sostoyanie.json'
PROBLEMA = '❗'
RAB = re.compile(r'(?<![\w/.\-])((?:[acdr]\d{1,2})|rab\d+)(?![\w\-/])')       # имя окна рабочего: a2, c3, d1, r13, rab2
NACHALO = re.compile(r'^\s*-?\s*(?:\[[^\]]*\]|[A-Z][a-z]{2} \d\d\.\d\d \d\d:\d\d|\d\d:\d\d)?\s*')   # «[19:30] », «Mon 28.12 19:20 », «14:31 »
ZNOM = re.compile(r'\bZ\d+(?:-n\d+)?')
HESH = re.compile(r'\b[0-9a-f]{7,40}\b')
PUTI = re.compile(r'(?<!\S)~?/\S+')
LEAD = re.compile(r'^[\s:·\-–—,.]*(?:ХОД\b|Z\d+(?:-n\d+)?(?!\d)|(?:[acdr]\d{1,2}|rab\d+)(?![\w\-/]))[\s:·\-–—,.]*')   # лишнее в начале фразы: ХОД, Zn, окно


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
    """«Что делаем» из реестра: 8-е поле, иначе начало сути до первого « — », « (», «;» или «:» (запасной вариант, когда у задачи нет строк ХОД)."""
    t = (z.get('dop') or '').strip()
    if not t:
        t = re.split(r'\s+[—–]\s+|\s\(|;|: ', z['sut'], 1)[0]
    return _obr(t, dl).rstrip('.')


def hod_koroko(t, dl=MAKS_CHTO):
    """Строка ХОД → короткая фраза: без времени, автора, номера задачи, слова ХОД, хешей коммитов и путей; первое предложение, по границе слова. Пусто — ''."""
    t = NACHALO.sub('', t or '', 1)
    m = ZNOM.search(t[:70])
    if m:
        t = t[m.end():]
    t = PUTI.sub('', HESH.sub('', t)).replace('%%', '%')
    while LEAD.match(t):
        t = LEAD.sub('', t, 1)
    t = re.split(r'(?<=[.!?])\s', t, 1)[0] if re.search(r'[.!?]\s', t) else t
    return _obr(re.sub(r'\s+', ' ', t).strip(' ,;:·—-'), dl).rstrip('.')


def okno_korotko(okno):
    """'algor/remlab-a2' → a2, 'router/r13' → r13; не имя рабочего (most-hod и т. п.) — None."""
    r = str(okno or '').rsplit('/', 1)[-1].strip()
    r = r[len('remlab-'):] if r.startswith('remlab-') else r
    return r if RAB.fullmatch(r) else None


def ispolnitel(zh):
    return okno_korotko((zh or {}).get('okno'))


def avtor_hoda(t, z=None):
    """Автор строки ХОД. С номером задачи z — строго «окно, затем номер ЭТОЙ задачи» в начале строки («[19:30] c1 Z172-n7 …», «Mon 28.12 19:20 a2: Z167-n56 …»): пишущий о чужой
    задаче или ведущий со сводкой в «кто» не попадает. Без z — первое имя окна в первых 40 знаках после времени. Нет — None."""
    t1 = NACHALO.sub('', t or '', 1)
    if z:
        m = re.match(r'(?:[^\w]{0,3})((?:[acdr]\d{1,2})|rab\d+):?\s+' + re.escape(z) + r'(?!\d)', t1)
        return m.group(1) if m else None
    m = RAB.search(t1[:40])
    return m.group(1) if m else None


def zhurnal_zadach_chitat(now=None, chasov=CHASOV):
    """{Zn: dict(status, kto=[окна по свежести, свежее в конце], hod=последняя строка ХОД | None)} из журнала задач; «кто» — выдачи (naznacheno) и авторы строк ХОД за `chasov` ч.
    Журнал не читается — None (сводка честно пишет «нет данных о рабочих», а не «стоит»)."""
    try:
        import zhurnal_zadach as j
        ev, _ = j.chitat()
        st, _ = j.sostoyanie()
        now = now or datetime.now(timezone.utc)
        ot = (now - timedelta(hours=chasov)).strftime('%Y-%m-%dT%H:%M:%SZ')
        out = {k: dict(status=v.get('status'), kto=[], hod=None) for k, v in st['z'].items()}
        for e in ev:
            z = out.get(e.get('Z'))
            if z is None:
                continue
            c = e.get('cmd')
            if c == 'hod':
                z['hod'] = e.get('tekst')
            if (e.get('ts') or '') < ot:
                continue
            w = okno_korotko(e.get('okno')) if c == 'naznacheno' else (avtor_hoda(e.get('tekst'), e.get('Z')) if c == 'hod' else None)
            if w:
                z['kto'] = [x for x in z['kto'] if x != w] + [w]
        return out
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


def kto_zadachi(z, zh):
    """Окна рабочих задачи: журнал за 6 ч (свежее первым); нет — имена окон в начале поля «кто» реестра (до трёх: «c2 В (common), r12 Г (router)» → c2 r12; «Z163 раздано a1–a4» → a1 a4)."""
    j = list(reversed(((zh or {}).get(z['id']) or {}).get('kto') or []))
    if j:
        return j
    out = []
    for r in RAB.findall((z.get('kto') or '')[:60]):
        if r not in out:
            out.append(r)
    return out[:3]


def kto_slovo(p=None):
    """{N: [окна]} из файла директора KTO_FAYL (AD2_KTO_NAPR); нет файла или строка не разобрана — пусто для неё (молча подменять расчёт нечем, расчёт остаётся)."""
    out = {}
    try:
        for ln in open(put(p or os.environ.get('AD2_KTO_NAPR') or KTO_FAYL), encoding='utf-8'):
            ch = ln.rstrip('\n').split('\t')
            if ln.startswith('#') or len(ch) < 2 or not ch[0].strip().isdigit():
                continue
            out[int(ch[0])] = [w for w in ch[1].split() if RAB.fullmatch(w)]
    except OSError:
        pass
    return out


def stroka_napravleniya(n, nazv, zz, zh, lim=2, dl=MAKS_CHTO, slovo=None):
    """Строка направления; (текст, есть_проблема). Нет задач — «задач пока нет»; все закрыты — «всё принято»."""
    if not zz:
        return f'{n}. {nazv} — задач пока нет', False
    otkr = [z for z in zz if otkryta(z, zh)]
    if not otkr:
        return f'{n}. {nazv} — всё принято', False
    st = lambda z: ((zh or {}).get(z['id']) or {}).get('status')       # noqa: E731
    otkr.sort(key=lambda z: (not n6.srochnaya(z), 0 if kto_zadachi(z, zh) else 1, -z['pr'], z['id']))
    pokaz = otkr[:lim]
    fraza = lambda z: hod_koroko(((zh or {}).get(z['id']) or {}).get('hod'), dl) or chto(z, dl)      # noqa: E731
    chast = '; '.join(fraza(z) for z in pokaz) + (f' … ещё {len(otkr) - lim}' if len(otkr) > lim else '')
    rab = list((slovo or {}).get(n) or [])
    for z in ([] if rab else otkr):
        for r in kto_zadachi(z, zh):
            if r not in rab:
                rab.append(r)
    bed = []
    if zh is not None:
        if not rab:
            bed.append('стоит без рабочего')
        if any(st(z) == 'STOP' for z in otkr):
            bed.append('остановлено')
        if any(st(z) == 'ZHDU' for z in otkr):
            bed.append('ждёт ответа')
    kto = ' '.join(rab[:5]) + (f' и ещё {len(rab) - 5}' if len(rab) > 5 else '') if rab else ('в очереди' if zh is not None else 'нет данных о рабочих')
    s = f'{n}. {nazv} — {chast} ({kto})'
    return (s + f' {PROBLEMA} ' + ', '.join(bed)) if bed else s, bool(bed)


def tekst(zz, spisok, zh, now=None, maks=MAKS_ZNAKOV, slovo=None):
    """Текст сводки ≤ maks знаков. Не умещается — по одной задаче в строке, потом короче «что»; шапка и строка «без направления» остаются."""
    now = london(now)
    shapka = f'Коротко по направлениям · {now:%d.%m %H:%M}'
    po, bez = n6.raskladka(zz, spisok)
    bez = [z for z in bez if otkryta(z, zh)]
    for lim, dl in ((2, MAKS_CHTO), (1, MAKS_CHTO), (1, 32), (1, 22)):
        stroki = [stroka_napravleniya(n, nazv, po[n], zh, lim, dl, slovo)[0] for n, nazv in spisok]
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
    return tekst(zz, spisok, zhurnal_zadach_chitat(), now, slovo=kto_slovo())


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
