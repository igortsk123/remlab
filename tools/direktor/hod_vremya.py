#!/usr/bin/env python3
"""Z180-n34 (директор → r14): время в ХОД ставит инструмент, а не агент; сторож ловит метки из будущего.

Беда (29.12): строки ХОД пишутся «на глаз» (`[23:42]` при часах 23:24), сторож простоя и утренний отчёт считают по метке.
Что здесь:
  zapis   — `hod_vremya.py zapis <текст…>` (обёртка `tools/direktor/bin/hod-zapis`): метку `[ЧЧ:ММ]` по Лондону ставит сам инструмент; время, написанное агентом
            в начале текста («[23:42]», «23:42», «Tue 29.12 23:42»), срезается (в stderr — что срезано и насколько оно расходилось с часами); перенос строки → « ⏎ »;
            одна запись = одна строка, дописывается одним write в O_APPEND.
  storozh — смотрит хвост ХОД: строка со временем впереди часов больше чем на 2 мин → пометка строкой в ХОД «⚠ ХОД-сторож …» (директор читает ХОД) — не чаще раза в час;
            состояние ~/.local/state/remlab/hod-storozh.json (метки уже названных строк, час последней пометки).
  schet   — счёт за день по готовому файлу: у строки время позже соседних следующих строк (файл дописывается по порядку) — «опорное» = медиана времён 8 следующих.
Формат ХОД смешанный: «[ЧЧ:ММ] …», «ЧЧ:ММ …», «Tue 29.12 ЧЧ:ММ …», «[28.12 23:22] …». Дату у «голых» меток восстанавливаем от конца: хвост кончается «сегодня»,
идём вверх; время вдруг на 6 ч больше предыдущего (при движении вверх) — перешли полночь, день −1; явная дата в строке ставит день сама.
Известный предел: метка «через полночь» (на часах 23:58, в строке [00:02]) читается как прошедшая — такую не ловим."""
import hashlib
import json
import os
import re
import statistics
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LONDON = ZoneInfo('Europe/London')
HOD_FAJL = os.path.expanduser(os.environ.get('HOD_FAJL') or '~/remlab-logs/T-20261225-proverka/hod.txt')
STATE = os.path.expanduser(os.environ.get('HOD_STOROZH_STATE') or '~/.local/state/remlab/hod-storozh.json')
PORIG_MIN = 2             # метка впереди часов дольше этого — «из будущего»
RAZ_MIN = 60              # пометка в ХОД — не чаще раза в час
HVOST = 600               # строк хвоста для сторожа
DALEKO_CH = 6             # впереди больше 6 ч — скорее ошибка разбора дня, чем метка: не считаем
KTO = re.compile(r'^(?:[acdrk]\d{1,2}(?:w\d)?|ИИ-директор|директор)$', re.I)
RX_NACHALO = re.compile(r'^\s*\[?(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+)?(?:(\d{1,2})\.(\d{2})\s+)?(\d{1,2}):(\d{2})(?::\d{2})?\]?(?=\s|$)')


def seychas():
    return datetime.now(timezone.utc).astimezone(LONDON)


def _aware(x):
    return x.astimezone(LONDON) if x.tzinfo else x.replace(tzinfo=LONDON)


def _data(den, mes, now):
    """ДД.ММ → дата не позже «завтра» относительно now (стык декабрь/январь — год назад)."""
    for god in (now.year, now.year - 1):
        try:
            d = datetime(god, mes, den, tzinfo=LONDON)
        except ValueError:
            return None
        if d <= now + timedelta(days=1):
            return d.date()
    return None


def kto_iz(tekst):
    for t in re.split(r'[\s,;:→·]+', tekst[:90]):
        if KTO.match(t):
            return t
    return '?'


def razobrat(stroki, now=None, kotva=None):
    """Строки ХОД (в порядке файла) → [{'n': номер в списке (с 1), 'dt': aware(London), 'yavno': есть дата, 'kto': …, 'tekst': …}]; строки без метки в начале пропускаются.
    kotva — когда файл дописывали в последний раз (mtime): день последней голой метки берём от неё, а не от «сейчас» — иначе тихая ночь (последняя строка вчера 22:30, сейчас 18:00)
    даст вчерашней строке сегодняшнюю дату и «будущее» на 4,5 ч."""
    now = _aware(now) if now else seychas()
    den = (_aware(kotva) if kotva else now).date()
    pred = None
    out = []
    for i in range(len(stroki) - 1, -1, -1):
        m = RX_NACHALO.match(stroki[i])
        if not m:
            continue
        d, mo, h, mi = m.groups()
        h, mi = int(h), int(mi)
        if h > 23 or mi > 59:
            continue
        t = h * 60 + mi
        yavno = d is not None
        if yavno:
            dd = _data(int(d), int(mo), now)
            if dd is None:
                continue
            den = dd
        elif pred is not None and t > pred + DALEKO_CH * 60:
            den = den - timedelta(days=1)
        pred = t
        dt = datetime(den.year, den.month, den.day, h, mi, tzinfo=LONDON)
        out.append({'n': i + 1, 'dt': dt, 'yavno': yavno, 'kto': kto_iz(stroki[i][m.end():]), 'tekst': stroki[i][m.end():].strip()})
    out.reverse()
    return out


def iz_budushchego(zapisi, now=None, porog_min=PORIG_MIN):
    """Записи, метка которых впереди часов больше чем на porog_min мин (и не дальше DALEKO_CH ч) → [(запись, на_сколько_минут)]."""
    now = _aware(now) if now else seychas()
    res = []
    for z in zapisi:
        r = (z['dt'] - now).total_seconds() / 60
        if porog_min < r <= DALEKO_CH * 60:
            res.append((z, int(r)))
    return res


def dostovernoe_vremya(z, now=None):
    """Время записи для расчётов (простой, утренний отчёт): метка из будущего не позже часов — строка не может быть написана раньше, чем «сейчас» хотя бы к моменту чтения."""
    now = _aware(now) if now else seychas()
    return min(z['dt'], now)


# ───────────────────────────── запись ─────────────────────────────
def ochistit_tekst(tekst):
    """→ (текст без начальной метки времени, срезанная метка|None); переносы строк → « ⏎ »."""
    t = str(tekst).replace('\r', '').strip().replace('\n', ' ⏎ ')
    m = RX_NACHALO.match(t)
    srezano = None
    if m:
        srezano = t[:m.end()].strip()
        t = t[m.end():].lstrip()
    return t, srezano


def stroka_hoda(tekst, now=None):
    """→ (строка «[ЧЧ:ММ] текст», срезанная агентом метка|None, на сколько минут срезанная метка расходилась с часами|None)."""
    now = _aware(now) if now else seychas()
    t, srez = ochistit_tekst(tekst)
    rashozh = None
    if srez:
        m = RX_NACHALO.match(srez)
        h, mi = int(m.group(3)), int(m.group(4))
        d = datetime(now.year, now.month, now.day, h, mi, tzinfo=LONDON)
        if m.group(1):
            dd = _data(int(m.group(1)), int(m.group(2)), now)
            if dd:
                d = datetime(dd.year, dd.month, dd.day, h, mi, tzinfo=LONDON)
        rashozh = int((d - now).total_seconds() // 60)
    return f'[{now.strftime("%H:%M")}] {t}', srez, rashozh


def dopisat(tekst, fajl=None, now=None):
    """Дописать запись одной строкой (O_APPEND, один write) → (строка, срезанная метка, расхождение, мин)."""
    fajl = os.path.expanduser(fajl or HOD_FAJL)
    s, srez, rashozh = stroka_hoda(tekst, now)
    fd = os.open(fajl, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o664)
    try:
        os.write(fd, (s + '\n').encode('utf-8'))
    finally:
        os.close(fd)
    return s, srez, rashozh


# ───────────────────────────── сторож ─────────────────────────────
def _chitat_hvost(fajl, n=HVOST):
    try:
        with open(os.path.expanduser(fajl), 'rb') as f:
            f.seek(0, os.SEEK_END)
            razmer = f.tell()
            f.seek(max(0, razmer - 400_000))
            return f.read().decode('utf-8', 'replace').split('\n')[-n:]
    except OSError:
        return []


def _klyuch(z):
    return hashlib.sha1(f'{z["dt"].isoformat()} {z["tekst"][:80]}'.encode('utf-8')).hexdigest()[:12]


def _sost():
    try:
        return json.load(open(STATE, encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _sost_zapisat(d):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + '.tmp'
    json.dump(d, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False)
    os.replace(tmp, STATE)


def storozh(fajl=None, now=None, zapisyvat=True, raz_min=RAZ_MIN, porog_min=PORIG_MIN):
    """Хвост ХОД → строка из будущего → пометка в ХОД (не чаще раза в raz_min мин; названные раньше строки не повторяем). → {'nashli': [...], 'pometka': строка|None}."""
    now = _aware(now) if now else seychas()
    fajl = fajl or HOD_FAJL
    try:
        kotva = datetime.fromtimestamp(os.stat(os.path.expanduser(fajl)).st_mtime, LONDON)
    except OSError:
        kotva = None
    if kotva and kotva > now:
        kotva = now
    zapisi = razobrat(_chitat_hvost(fajl), now, kotva)
    bud = iz_budushchego(zapisi, now, porog_min)
    sost = _sost()
    nazvany = set(sost.get('nazvany', []))
    novye = [(z, r) for z, r in bud if _klyuch(z) not in nazvany]
    res = {'nashli': [(z['kto'], z['dt'].strftime('%H:%M'), r, z['tekst'][:70]) for z, r in bud], 'pometka': None}
    if not novye:
        return res
    posl = float(sost.get('pometka_t', 0) or 0)
    if now.timestamp() - posl < raz_min * 60 or not zapisyvat:
        return res
    chasti = '; '.join(f'{z["kto"]} [{z["dt"].strftime("%H:%M")}] на {r} мин вперёд («{z["tekst"][:50]}»)' for z, r in novye[:5])
    tekst = (f'⚠ ХОД-сторож: на часах {now.strftime("%H:%M")}, метка времени впереди часов у {len(novye)} строк: {chasti}. '
             f'Считать по записи, не по метке; писать в ХОД — `hod-zapis` (метку ставит сам).')
    s, _, _ = dopisat(tekst, fajl, now)
    sost['pometka_t'] = now.timestamp()
    sost['nazvany'] = (list(nazvany) + [_klyuch(z) for z, _ in novye])[-400:]
    _sost_zapisat(sost)
    res['pometka'] = s
    return res


# ───────────────────────────── счёт за день ─────────────────────────────
def schet(stroki, den='29.12', porog_min=PORIG_MIN, okno=8):
    """Счёт по готовому файлу: строки дня den, у которых метка впереди медианы времён следующих `okno` строк больше чем на порог → [(n, метка, опорное, кто, текст)]."""
    now = seychas()
    zapisi = razobrat(stroki, now.replace(day=int(den[:2]), month=int(den[3:5]), hour=23, minute=59))
    zapisi = [z for z in zapisi if z['dt'].strftime('%d.%m') == den]
    res = []
    for k, z in enumerate(zapisi):
        sled = [x['dt'].timestamp() / 60 for x in zapisi[k + 1:k + 1 + okno]]
        if len(sled) < 5:
            continue
        ref = statistics.median(sled)
        r = z['dt'].timestamp() / 60 - ref
        if r > porog_min:
            res.append((z['n'], z['dt'].strftime('%H:%M'), datetime.fromtimestamp(ref * 60, LONDON).strftime('%H:%M'), z['kto'], z['tekst'][:90]))
    return res


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    kom, a = a[0], a[1:]
    if kom == 'zapis':
        tekst = ' '.join(a) if a else sys.stdin.read()
        if not tekst.strip():
            print('hod-zapis: пустой текст', file=sys.stderr)
            return 2
        s, srez, rashozh = dopisat(tekst)
        print(s[:200])
        if srez:
            print(f'hod-zapis: время в тексте «{srez}» срезано, метку поставил инструмент'
                  + (f' (написанное расходилось с часами на {rashozh} мин)' if rashozh and abs(rashozh) > PORIG_MIN else ''), file=sys.stderr)
        return 0
    if kom == 'storozh':
        r = storozh(zapisyvat='--bez-zapisi' not in a)
        for x in r['nashli']:
            print('из будущего:', *x)
        print('пометка:', r['pometka'] or '—')
        return 0
    if kom == 'schet':
        fajl = next((x for x in a if not x.startswith('--')), HOD_FAJL)
        den = next((x.split('=', 1)[1] for x in a if x.startswith('--den=')), seychas().strftime('%d.%m'))
        rows = schet(open(os.path.expanduser(fajl), encoding='utf-8', errors='replace').read().split('\n'), den)
        print(f'за {den}: строк из будущего {len(rows)}')
        for r in rows:
            print(*r)
        return 0
    print(f'неизвестная команда {kom}', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
