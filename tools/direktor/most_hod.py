#!/usr/bin/env python3
"""Мост hod.txt → журнал задач (план Astra-2/советника 8.1, очередь 2): рабочие уже пишут `~/remlab-logs/T-…/hod.txt` (медиана 12 мин), а в журнале у них 0 ХОД.
Строка с номером Z → событие ХОД по действующему поручению этой Z; простой тогда виден без новой привычки.

  zadacha most-hod --dt @~/.local/state/remlab/direktor.klyuch [--papka ~/remlab-logs] [--dni 2]

Идёт от лица директора (ключ `nz` выводится из ключа директора — рабочий ключ нигде не лежит): службе будильника ключ не нужен, мост зовёт директор (обход, раз в 10–15 мин).
Номер Z — из СТРОКИ (`Z113`, `Z60б`), иначе из имени папки (`T-…-z120`). Строка без Z и папка без Z — «нет Z» (список, ничего не пишется).
Время строки — «ГГГГ-ММ-ДД ЧЧ:ММ», «[Пн] ДД.ММ ЧЧ:ММ», «ЧЧ:ММ», «ДД.ММ» (UTC; в декабре Лондон = UTC); без времени — по файлу. Строка раньше поручения и старше `--dni` суток не берётся.
Z в статусе НАЗНАЧЕНА — сперва мост пишет ПРИНЯЛ (kto=most-hod, отпечаток из журнала): рабочий, который пишет ход, поручение видел. НОВАЯ/ОЧЕРЕДЬ/СДАЛ/ЗАКРЫТА… — строка пропускается.
Повтор прохода — 0 дублей: ID события = хеш (файл, время, текст); время строки без времени помнится с первой встречи (`most-hod-videno.json` рядом с журналом): дописали файл — старые строки не оживают. Ход считается по ЛЮБОЙ строке с этой Z (ревьюер тоже двигает задачу): ложное «хода нет» хуже ложного «ход есть»."""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zhurnal_zadach as ZZ  # noqa: E402

KTO = 'most-hod'
RX_Z = re.compile(r'(?<![A-Za-zА-Яа-я0-9])Z(\d+[а-я]?)(?![A-Za-z0-9])')
RX_PAPKA_Z = re.compile(r'(?:^|-)z(\d+[а-я]?)(?:-|$)', re.I)
RX_VREMYA = (
    (re.compile(r'^\s*(\d{4})-(\d{2})-(\d{2})[ T](\d{1,2}):(\d{2})'), 'ymd_hm'),
    (re.compile(r'^\s*(?:[A-Z][a-z]{2}\s+)?(\d{1,2})\.(\d{2})(?:\.(\d{4}))?\s+(\d{1,2}):(\d{2})'), 'dm_hm'),
    (re.compile(r'^\s*(\d{1,2}):(\d{2})\b'), 'hm'),
    (re.compile(r'^\s*(?:[^\s:]{1,20}:\s*)?(\d{1,2})\.(\d{2})\b'), 'dm'),
)


def vremya_stroki(s, mtime, now):
    """→ datetime UTC | None (строка не начинается ни с какой даты/времени — берём время файла)."""
    for rx, kind in RX_VREMYA:
        m = rx.match(s)
        if not m:
            continue
        g = m.groups()
        try:
            if kind == 'ymd_hm':
                return datetime(int(g[0]), int(g[1]), int(g[2]), int(g[3]), int(g[4]), tzinfo=timezone.utc)
            if kind == 'dm_hm':
                return datetime(int(g[2] or mtime.year), int(g[1]), int(g[0]), int(g[3]), int(g[4]), tzinfo=timezone.utc)
            if kind == 'hm':
                t = datetime(mtime.year, mtime.month, mtime.day, int(g[0]), int(g[1]), tzinfo=timezone.utc)
                return t - timedelta(days=1) if t > now + timedelta(minutes=5) else t
            t = datetime(mtime.year, int(g[1]), int(g[0]), 12, 0, tzinfo=timezone.utc)          # только дата: в день файла — время файла, иначе полдень
            return mtime if t.date() == mtime.date() else t
        except ValueError:
            continue
    return None


def plavaet(s):
    """Время строки зависит от времени ФАЙЛА (нет времени вовсе, только «ЧЧ:ММ» или только «ДД.ММ» за день файла): дописали файл — «время» всех таких строк сдвинулось бы."""
    for rx, kind in RX_VREMYA:
        if rx.match(s):
            return kind in ('hm', 'dm')
    return True


PROGONY_HRANIT_CH = 36
OKNO_NABLYUDENIYA_CH = 24
DYRA_MAKS_CH = 3


def progony_put(d):
    return os.path.join(d, 'most-hod-progony.json')


def progon_zapisat(d, now):
    """Каждый проход моста оставляет отметку (Astra, п.4): «сутки наблюдения» считаются с фактической работы моста, а не по возрасту одной старой записи ХОД.
    Хранится первый проход и проходы последних PROGONY_HRANIT_CH часов."""
    now = ZZ.utc(now)
    try:
        with open(progony_put(d), encoding='utf-8') as f:
            r = json.load(f)
        if not isinstance(r, dict):
            r = {}
    except (OSError, ValueError):
        r = {}
    ts = [x for x in r.get('progony', []) if isinstance(x, str)]
    ts = [x for x in ts if datetime.fromisoformat(x) > now - timedelta(hours=PROGONY_HRANIT_CH)] + [now.isoformat()]
    r = dict(pervyj=r.get('pervyj') or now.isoformat(), progony=ts)
    put = progony_put(d)
    tmp = put + f'.tmp{os.getpid()}'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(r, f)
    os.replace(tmp, put)


def poslednij_progon(d):
    """Время последнего прохода моста (datetime UTC) | None — отметок нет/файл битый."""
    try:
        with open(progony_put(d), encoding='utf-8') as f:
            r = json.load(f)
        return max(datetime.fromisoformat(x) for x in r['progony'] if isinstance(x, str))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def nablyudenie_sutki(d, now, chasov=OKNO_NABLYUDENIYA_CH, dyra_ch=DYRA_MAKS_CH):
    """Мост работает сутки подряд: первый проход старше `chasov` ч, и за последние `chasov` ч нет перерыва между проходами (и до «сейчас») длиннее `dyra_ch` ч. Нет файла/битый — нет."""
    now = ZZ.utc(now)
    try:
        with open(progony_put(d), encoding='utf-8') as f:
            r = json.load(f)
        pervyj = datetime.fromisoformat(r['pervyj'])
        ts = sorted(datetime.fromisoformat(x) for x in r['progony'])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if pervyj > now - timedelta(hours=chasov):
        return False
    nach = now - timedelta(hours=chasov)
    tochki = [nach] + [t for t in ts if nach < t <= now] + [now]
    return all((b - a) <= timedelta(hours=dyra_ch) for a, b in zip(tochki, tochki[1:]))


def videno_put(d):
    return os.path.join(d or ZZ.DIR, 'most-hod-videno.json')           # d=None — боевой каталог журнала (команда `zadacha` без своего каталога); раньше TypeError в os.path.join


def videno_zagruzit(d):
    try:
        with open(videno_put(d), encoding='utf-8') as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def videno_sohranit(d, videno):
    put = videno_put(d)
    tmp = put + f'.tmp{os.getpid()}'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(videno, f, ensure_ascii=False)
    os.replace(tmp, put)


def chitat_stroki(path, now, videno=None):
    """Строки файла с временем. Строка, чьё время берётся по файлу (`plavaet`), получает его ОДИН раз — при первой встрече — и дальше помнится в `videno` (ключ — файл, текст, какая по счёту
    такая же строка): дописывание файла старые строки «не освежает» (иначе у них новые ID: фиктивные ХОД, ПРИНЯЛ, снятое ЖДУ)."""
    try:
        mtime = datetime.fromtimestamp(os.path.getmtime(path), timezone.utc)
        tekst = open(path, encoding='utf-8', errors='replace').read()
    except OSError:
        return []
    out = []
    povtory = {}
    for i, s in enumerate(tekst.splitlines(), 1):
        if not s.strip():
            continue
        s = s.strip()
        t = vremya_stroki(s, mtime, now) or mtime
        if videno is not None and plavaet(s):
            povtory[s] = povtory.get(s, 0) + 1
            k = ZZ.sha(f'{path}|{povtory[s]}|{s}')[:20]
            if k in videno:
                t = datetime.fromisoformat(videno[k])
            else:
                videno[k] = t.isoformat()
        out.append(dict(i=i, s=s, t=t))
    return out


def nomer_z(stroka, papka):
    m = RX_Z.search(stroka)
    if m:
        return 'Z' + m.group(1)
    m = RX_PAPKA_Z.search(os.path.basename(papka))
    return 'Z' + m.group(1) if m else None


def nachalo_poruchenij(ev):
    """{Z: время последнего НАЗНАЧЕНА} — строки раньше этого к действующему поручению не относятся."""
    nach = {}
    for e in ev:
        if e.get('cmd') == 'naznacheno' and e.get('Z'):
            nach[e['Z']] = datetime.fromisoformat(e['ts'].replace('Z', '+00:00'))
    return nach


def projti(korni, dt, d, now, dni=2):
    """→ dict(hod, prinyal, povtor, bez_z [папки], propusheno {Z: статус}, otkazy [строки])."""
    now = ZZ.utc(now)
    ot = now - timedelta(days=dni)
    ev, _ = ZZ.chitat(d)
    st = ZZ.svernut(ev)
    nach = nachalo_poruchenij(ev)
    try:
        progon_zapisat(d, now)
    except OSError:
        pass                                                                   # отметка прохода не должна ломать сам мост
    itog = dict(hod=0, prinyal=0, povtor=0, bez_z=[], propusheno={}, otkazy=[])
    papki = []
    for kor in korni:
        try:
            papki += [os.path.join(kor, n) for n in sorted(os.listdir(kor)) if n.startswith('T-')]
        except OSError:
            continue
    videno = videno_zagruzit(d)
    videno0 = dict(videno)
    zapisi = []
    for pap in papki:
        f = os.path.join(pap, 'hod.txt')
        if not os.path.isfile(f) or datetime.fromtimestamp(os.path.getmtime(f), timezone.utc) < ot:
            continue
        strok = [x for x in chitat_stroki(f, now, videno) if ot <= x['t'] <= now + timedelta(minutes=5)]
        if strok and not any(nomer_z(x['s'], pap) for x in strok):
            itog['bez_z'].append(os.path.basename(pap))
            continue
        for x in strok:
            z = nomer_z(x['s'], pap)
            if z:
                zapisi.append((x['t'], f, x['i'], z, x['s']))
    zapisi.sort()
    if videno != videno0:
        videno_sohranit(d, videno)
    for t, f, i, z, s in zapisi:
        zs = st['z'].get(z)
        stat = zs['status'] if zs else None
        if stat not in ('NAZNACHENA', *ZZ.RABOCHIE) or not zs.get('por'):
            itog['propusheno'][z] = stat or 'нет в журнале'
            continue
        if t < nach.get(z, t):
            continue
        nz = ZZ.nz_dlya(dt, zs['por'])
        try:
            if stat == 'NAZNACHENA':
                p = ZZ.vypolnit('prinyal', dict(Z=z, nz=nz, poruchenie=zs['por'], otpechatok=zs['otp'][:12], kto=KTO, id=f'most-prinyal-{zs["por"]}'), d, t, otkuda='most_hod', zapisano=now)
                itog['prinyal'] += not p.get('povtor')
                st = ZZ.svernut(ZZ.chitat(d)[0])
            idh = 'most-hod-' + ZZ.sha(f'{f}|{t.isoformat()}|{s}')[:16]
            o = ZZ.vypolnit('hod', dict(Z=z, nz=nz, poruchenie=zs['por'], tekst=s[:ZZ.TEKST_MAKS - 5], kto=KTO, id=idh), d, t, otkuda='most_hod', zapisano=now)
            itog['povtor' if o.get('povtor') else 'hod'] += 1
        except ZZ.Otkaz as ex:
            itog['otkazy'].append(f'{z} {os.path.basename(os.path.dirname(f))}:{i}: {str(ex)[:120]}')
    return itog


def komanda(x, d, now, out):
    d = d or ZZ.DIR
    st, _ = ZZ.sostoyanie(d)
    ZZ._proverit_dt(st, x)
    papka = os.path.expanduser(getattr(x, 'papka', None) or '~/remlab-logs')
    dni = int(getattr(x, 'dni', None) or 2)
    now = ZZ.utc(now or datetime.now(timezone.utc))
    itog = projti([papka], x.dt.strip(), d, now, dni)
    for p in itog['bez_z']:
        print(f'❗ нет Z: в {p}/hod.txt строки без номера задачи — ХОД не записан (добавь Z в строку или в имя папки)', file=sys.stderr)
    print(json.dumps(itog, ensure_ascii=False), file=out)
    return 0
