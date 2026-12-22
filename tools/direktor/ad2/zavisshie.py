#!/usr/bin/env python3
"""AD2-5 · п. 2: ЗАВИСШИЕ ЗАДАЧИ И БЕЗОПАСНЫЕ УКАЗАНИЯ АГЕНТАМ (plan-ad2-5.md §2; советник 18.12 §149; P-069/P-070).

Факты: открытое поручение — последняя строка «директор → pN» в hod.txt задачи реестра (< 100 %), после неё нет строки pN об итоге
(«сдал», «готово», «SHA», «жду слова»…); у рабочего — задача с самым свежим hod.txt. Время — mtime файла (форматы строк разные).
Окно «рабочие:рабочий pN» — ukazaniya.sostoyanie (занят / диалог / фокус / чужой текст / свободен).
Решения:
  • зависла = открыто, хода нет N мин (днём 30, ночью 23–07 по Лондону 60), окно свободно → указание: 1-е (а), 2-е (б);
    после 2 — эскалация директору один раз и тишина до нового поручения (п. 3: ≤ 2 на поручение);
  • вопрос рабочего («❓», «вопрос», «жду ответа») без строки директора 20 мин → строка директору (код не отвечает);
  • рабочий свободен ≥ N мин без поручения, в реестре есть задача без исполнителя с брифом → ПРЕДЛОЖЕНИЕ строкой директору
    (советник §149: рабочему код сам не пишет).
Режим п. 2 (resheniya.rezhimy): ten — только журнал решений «кому что сказал бы»; predlozhenie — + строки директору; vkl — указания
отправляются (операция комплекта по разрешению `razreshit`). Строки директору — `stroki-direktoru.jsonl` (AD2_STROKI) и в сводку.
П. 3 (контроль) — ukazaniya.kontrol тем же обходом, в тени — тоже (для меры ложных срабатываний: `itog-teni`).

    python zavisshie.py obhod <база> [--slot S]     python zavisshie.py itog-teni <база> --ot 2026-12-18T18:00
    python zavisshie.py razreshit <база> --do-chasov 24 --shtuk 40 --osnovanie "TG 8045"
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import resheniya as rs  # noqa: E402
import store as s  # noqa: E402
import ukazaniya as uk  # noqa: E402
from nablyudeniya import papka, zadachi  # noqa: E402

DIR = re.compile(r'директор\s*→\s*[pр](\d+)\b')
AVTOR = re.compile(r'^\W*(?:\d{1,2}\.\d{1,2}\.?\s+)?(?:\[?\d{1,2}:\d{2}(?::\d{2})?\]?\s*)?[pр](\d+)\b')   # «16:47 p1:», «[06:09] p4:», «р7 →»
OTCHET = re.compile(r'сдал|сдан|готово|итог|\bSHA\b|жду (?:слова|ответа|решения|LIVE|«)|принято', re.I)
VOPROS = re.compile(r'❓(?!\s*\d)|\bвопрос\b(?!\s+директора)|жду ответа', re.I)   # «❓5/❓6 директора:» — ответ на вопросы директора (проба 18.12)
ISPOLNITEL = re.compile(r'(?<![\w])[pрr]\d+\b|рабочий|директор|владелец', re.I)
LONDON = ZoneInfo('Europe/London')
VOPROS_MIN = 20


def porog(now):
    h = now.astimezone(LONDON).hour
    return 60 if h >= 23 or h < 7 else 30


def hsh(t):
    return hashlib.sha256(t.encode()).hexdigest()[:12]


def porucheniya(rows, koren):
    """→ {pN: dict(z, hod, mtime, dir_stroka, otkryto, vopros, posl)} — по самой свежей задаче рабочего."""
    out = {}
    for z, f, _ in rows:
        if int(f[3]) >= 100:
            continue
        p = papka(f[6])
        if not p:
            continue
        hod = os.path.join(koren, p[2:], 'hod.txt')
        try:
            mt = os.stat(hod).st_mtime
            lines = [x.rstrip('\n') for x in open(hod, encoding='utf-8', errors='replace') if x.strip()]
        except OSError:
            continue
        posl_dir = {}
        for i, x in enumerate(lines):
            m = DIR.search(x)
            if m and not AVTOR.match(x):
                posl_dir['p' + m[1]] = i
        for rab, i in posl_dir.items():
            if rab in out and out[rab]['mtime'] >= mt:
                continue
            svoi = [x for x in lines[i + 1:] if (a := AVTOR.match(x)) and 'p' + a[1] == rab]
            posl = svoi[-1] if svoi else ''
            out[rab] = dict(z=z, hod=hod, mtime=mt, dir_stroka=lines[i], dir_hash=hsh(lines[i]), posl=posl,
                            otkryto=not any(OTCHET.search(x) for x in svoi),
                            vopros=bool(posl) and lines[-1] == posl and bool(VOPROS.search(posl)))
    return out


def svobodnaya_zadacha(rows, koren):
    """Первая задача реестра < 100 % без исполнителя в «кто», с брифом в «где» (P-069: только из реестра, не придумывать)."""
    for z, f, _ in rows:
        if int(f[3]) >= 100 or ISPOLNITEL.search(f[4]):
            continue
        g = f[6].strip().split()[0] if f[6].strip() else ''
        if g.startswith('~/remlab-logs/') and g.endswith('.md') and os.path.isfile(os.path.join(koren, g[2:])):
            return z, g
    return None


def chislo_ukazanij(c, poruchenie, ten):
    """Указаний по поручению — отдельно в тени и вживую (теневые не съедают лимит после включения)."""
    return c.execute("SELECT count(*) FROM history WHERE kind='ukazanie.ad2' AND json_extract(details,'$.poruchenie')=?"
                     " AND json_extract(details,'$.ten')=?", (poruchenie, int(ten))).fetchone()[0]


def bylo(c, kind, klyuch):
    return c.execute('SELECT 1 FROM history WHERE kind=? AND subject=?', (kind, klyuch)).fetchone() is not None


def stroka_direktoru(c, klyuch, tekst, deystvie, rab):
    """Строка директору (один раз на ключ). В тени — только журнал; иначе — файл строк для сводки."""
    if bylo(c, 'ad2.stroka', klyuch):
        return False
    s.audit(c, 'ad2.stroka', klyuch, tekst=tekst, ten=deystvie == 'ten', rab=rab)
    if deystvie != 'ten':
        f = rs.put('stroki-direktoru.jsonl', 'AD2_STROKI')
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(dict(vremya=datetime.now(timezone.utc).isoformat(timespec='seconds'), rab=rab, tekst=tekst),
                                ensure_ascii=False) + '\n')
    return True


def obhod(db, *, koren=None, okna=None, pane=None, now=None, slot=None, run=subprocess.run, pauza=2.0):
    """Один обход пп. 2–3. → dict(rezhim, deystvie, resheniya=[(rab, что, почему)], stroki=[…], kontrol=[…])."""
    rezhim = rs.rezhimy()['p2']
    if rezhim == 'off':
        return dict(rezhim=rezhim, resheniya=[], stroki=[], kontrol=[])
    koren = koren or os.path.expanduser('~')
    now = now or datetime.now(timezone.utc)
    ts = now.timestamp()
    n_min = porog(now)
    okna = uk.okna(run=run) if okna is None else okna
    pane = pane or (lambda o: uk.panel(o, run=run))
    ekrany = {rab: pane(o) for rab, o in okna.items()}
    sost = {rab: uk.sostoyanie(e) for rab, e in ekrany.items()}
    resheniya, stroki = [], []
    with s.tx(db) as c:
        _, rows = zadachi(c)
        por = porucheniya(rows, koren)
        mtime = lambda h: os.stat(h).st_mtime if os.path.exists(h) else None  # noqa: E731
        kontrol = uk.kontrol(c, sost, mtime, ts) if rs.rezhimy()['p3'] != 'off' else []
        for klyuch, rab, itog, ten in kontrol:
            rs.zapisat(c, 'p3', f'{rab}: указание {itog}', 'контроль 15 мин', klyuch,
                       'не откатывается' if not ten else 'тень — ничего не отправлялось', ten=ten)
        zhdut = {u['rab'] for u in (json.loads(d) for (d,) in c.execute("SELECT details FROM history WHERE kind='ukazanie.ad2'"))
                 if not u['itog_srazu'] and not bylo(c, 'ukazanie.itog', u['klyuch'])}       # ждёт подтверждения (п. 3)
        for rab, p in sorted(por.items()):
            vozrast = (ts - p['mtime']) / 60
            hhmm = datetime.fromtimestamp(p['mtime'], timezone.utc).astimezone(LONDON).strftime('%H:%M')
            hod_rel = '~/' + os.path.relpath(p['hod'], koren)
            poruchenie = f"{rab}:{p['z']}:{p['dir_hash']}"
            if p['vopros'] and vozrast >= VOPROS_MIN:
                t = f"{rab} ({p['z']}) ждёт ответа {int(vozrast)} мин: «{p['posl'][:120]}»"
                if stroka_direktoru(c, f"vopros:{rab}:{hsh(p['posl'])}", t, rezhim, rab):
                    stroki.append(t)
                    rs.zapisat(c, 'p2', t, f'вопрос рабочего без ответа {VOPROS_MIN} мин — директору, код не отвечает', hod_rel,
                               'не откатывается (строка директору)', ten=rezhim == 'ten')
                continue
            if not p['otkryto'] or vozrast < n_min or sost.get(rab) != 'svoboden' or rab in zhdut:
                continue
            k = chislo_ukazanij(c, poruchenie, rezhim != 'vkl')
            if k >= uk.LIMIT:
                t = f"{rab} ({p['z']}): хода нет {int(vozrast)} мин после {k} указаний — нужен директор"
                if stroka_direktoru(c, 'eskalaciya:' + poruchenie, t, rezhim, rab):
                    s.audit(c, 'ukazanie.eskalaciya', poruchenie, rab=rab, ten=rezhim == 'ten')
                    stroki.append(t)
                    rs.zapisat(c, 'p3', t, f'не больше {uk.LIMIT} указаний на поручение — эскалация', hod_rel,
                               'не откатывается (строка директору)', ten=rezhim == 'ten')
                continue
            shablon = 'a' if k == 0 else 'b'
            t = uk.tekst(shablon, rab, hhmm=hhmm, hod=hod_rel)
            klyuch = f'{poruchenie}:{k + 1}'
            itog, op = 'ten', None
            if rezhim == 'predlozhenie':
                stroka_direktoru(c, 'predl:' + klyuch, f'предлагаю {rab}: «{t}»', rezhim, rab)
                stroki.append(f'предлагаю {rab}: «{t}»')
                itog = 'predlozhenie'
            elif rezhim == 'vkl':
                op, otkaz = uk.vypustit(c, klyuch, p['z'], dict(rab=rab, shablon=shablon, tekst=t, platnoe='net'), f"зависла: {int(vozrast)} мин без хода",
                                        (now + timedelta(minutes=uk.K_MIN)).isoformat(timespec='seconds'), platnoe='net')       # напоминание зависшему — без платного (проверка текста в vypustit)
                if otkaz:
                    itog = 'otkaz'
                    stroka_direktoru(c, 'otkaz:' + klyuch, f'{rab}: указание не отправлено — {otkaz}', rezhim, rab)
                    stroki.append(f'{rab}: указание не отправлено — {otkaz}')
                else:
                    itog, _ = uk.otpravit(rab, okna[rab], shablon, run=run, pauza=pauza, hhmm=hhmm, hod=hod_rel)
                    if itog != 'ushlo':
                        uk.kvitanciya(c, op, 'failed', itog)
                        stroka_direktoru(c, 'neushlo:' + klyuch, f'{rab}: указание не ушло ({itog}) — без повтора', rezhim, rab)
                        stroki.append(f'{rab}: указание не ушло ({itog}) — без повтора')
            s.audit(c, 'ukazanie.ad2', klyuch, klyuch=klyuch, rab=rab, z=p['z'], poruchenie=poruchenie, shablon=shablon, tekst=t,
                    hod=p['hod'], ts=ts, ten=rezhim != 'vkl', op=op, itog_srazu=itog not in ('ten', 'ushlo'), slot=slot,
                    okno=sost.get(rab), vozrast=int(vozrast))
            resheniya.append((rab, t, itog))
            rs.zapisat(c, 'p2', f'{rab} ({p["z"]}): «{t}»', f'зависла: открытое поручение, хода нет {int(vozrast)} мин (порог {n_min}), окно свободно',
                       f"{hod_rel} · поручение «{p['dir_stroka'][:80]}»", 'не откатывается (сообщение рабочему)' if itog == 'ushlo' else 'ничего не отправлялось',
                       ten=itog != 'ushlo')
        svobodnye = [rab for rab in sorted(okna) if sost.get(rab) == 'svoboden' and not (rab in por and por[rab]['otkryto'])
                     and (uk.prostoj_min(ekrany[rab], now) or 0) >= n_min]
        if svobodnye:
            sz = svobodnaya_zadacha(rows, koren)
            if sz:
                t = f"свободны {', '.join(svobodnye)} (≥ {n_min} мин); по реестру без исполнителя: {sz[0]}, бриф {sz[1]} — дать?"
                if stroka_direktoru(c, f"sled:{sz[0]}:{now.astimezone(LONDON):%Y%m%d}", t, rezhim if rezhim != 'vkl' else 'predlozhenie', None):
                    stroki.append(t)
                    rs.zapisat(c, 'p2', t, 'свободный рабочий и задача реестра с брифом — только предложение (советник §149)', sz[1],
                               'не откатывается (строка директору)', ten=rezhim == 'ten')
    return dict(rezhim=rezhim, porog=n_min, resheniya=resheniya, stroki=stroki, kontrol=kontrol, sostoyaniya=sost)


def itog_teni(db, ot):
    """Мера для включения (а)/(б) (советник §149): теневые указания, после которых рабочий сам написал ход за 20 мин (значит работал)."""
    with s.tx(db, read=True) as c:
        uk_ = [json.loads(d) for (d,) in c.execute("SELECT details FROM history WHERE kind='ukazanie.ad2' AND at>=?", (ot,))]
        itogi = {json.loads(d)['klyuch']: json.loads(d)['itog'] for (d,) in c.execute("SELECT details FROM history WHERE kind='ukazanie.itog'")}
    zan = [u for u in uk_ if u.get('okno') == 'zanyat']
    sam = [u for u in uk_ if itogi.get(u['klyuch']) == 'podtverzhdeno']
    return dict(vsego=len(uk_), zanyatyh_v_zavisshih=len(zan), otvetil_sam=len(sam),
                mozhno_vklyuchat_ab=not zan, spisok=[(u['rab'], u['z'], u['vozrast'], itogi.get(u['klyuch'], '—')) for u in uk_])


def razreshit(db, chasov, shtuk, osnovanie):
    """Разрешение директора на указания (grants ukazanie/rabochie): срок и число на всё время. Отзыв — revoked=1 (комплект)."""
    s.check(osnovanie and osnovanie.strip() and 0 < shtuk <= 200 and 0 < chasov <= 48, 'основание, штук ≤ 200, часов ≤ 48')
    with s.tx(db) as c:
        t = s.token(c)
        g = 'g-ukaz-' + s.uid()[:8]
        c.execute('INSERT INTO grants VALUES(?,?,?,?,?,unixepoch()+?,0,?)', (g, uk.DEJSTVIE, uk.CEL, osnovanie, t[3], int(chasov * 3600), shtuk))
        rs.zapisat(c, 'p5', f'разрешение {g}: указания рабочим, {shtuk} шт., {chasov} ч', 'разрешение директора', osnovanie,
                   f"UPDATE grants SET revoked=1 WHERE id='{g}'", ten=False)
    return g


if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('obhod'); o.add_argument('db'); o.add_argument('--slot')
    i = sub.add_parser('itog-teni'); i.add_argument('db'); i.add_argument('--ot', required=True)
    r = sub.add_parser('razreshit'); r.add_argument('db'); r.add_argument('--do-chasov', type=float, required=True)
    r.add_argument('--shtuk', type=int, required=True); r.add_argument('--osnovanie', required=True)
    x = a.parse_args()
    if x.cmd == 'obhod':
        print(json.dumps(obhod(x.db, slot=x.slot), ensure_ascii=False))
    elif x.cmd == 'itog-teni':
        print(json.dumps(itog_teni(x.db, x.ot), ensure_ascii=False))
    else:
        print(razreshit(x.db, x.do_chasov, x.shtuk, x.osnovanie))
