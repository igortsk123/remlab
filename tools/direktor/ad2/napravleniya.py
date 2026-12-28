#!/usr/bin/env python3
"""AD2 · НАПРАВЛЕНИЯ ВЛАДЕЛЬЦА: % по ходу, «принято N из M», ориентир, темп (план советника 23.12 «AD2 по направлениям», шаг 2).

Один источник — файл состава (`sostav.py`, `sostav-proekta.json`): у направления название, цель (`cel`, одна фраза владельцу), этапы с весами, ориентир
(`orientir`: `kogda` «ГГГГ-ММ-ДД ЧЧ:ММ» по Лондону, `kem` — сессия директора, `postavil` — когда поставил). Ручной `napravleniya.md` директора — ВЫВОД из файла (`md`).

  % направления     — средняя % его задач из реестра с весами этапов (двигается каждый час; принятая задача — 100); «принято N из M» — отдельно (приёмкой).
                      Общая готовность проекта — по-прежнему сумма весов ПРИНЯТЫХ этапов (sostav.gotovnost), эта правка её не трогает.
  ориентир          — ставит директор: `sostav.py orientir <№|id> "24.12 18:00" --sessiya …`. Код его не придумывает, только проверяет:
                      «по темпу — к ЧЧ:ММ» (рост % в час по последним ≤ 4 обходам = ≤ 5 циклам), «⚠ по темпу не успеваем к ориентиру» (по темпу позже ориентира больше чем на час),
                      «❗ ориентир прошёл ЧЧ:ММ, новый не поставлен» (ориентир в прошлом, а направление не на 100 %).
  прочее            — направление с `"prochee": true`: в коротком сообщении его нет (шаг 3), в /plan есть; в общей готовности участвует как обычное.
Модель не вызывается: всё считает код."""
import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sostav as sg  # noqa: E402

LONDON = ZoneInfo('Europe/London')
FORMAT = '%Y-%m-%d %H:%M'
OKNO_TEMPA = 5                       # циклов (4 интервала ≈ 4 обхода)
MIN_OKNO_CH = 0.5                    # окно короче — темпа нет
ZAPAS_CH = 1.0                       # по темпу позже ориентира больше чем на час — «не успеваем»
RX_VREMYA = re.compile(r'^\s*(?:(?P<den>сегодня|завтра)|(?P<d>\d{1,2})\.(?P<m>\d{2})(?:\.(?P<g>\d{4}))?|(?P<iso>\d{4}-\d{2}-\d{2}))\s+(?P<h>\d{1,2}):(?P<mi>\d{2})\s*$')


def _utc(x):
    d = datetime.fromisoformat(x) if isinstance(x, str) else x
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def razobrat_vremya(tekst, now):
    """«24.12 18:00» / «сегодня 17:00» / «завтра 09:30» / «2026-12-24 18:00» (по Лондону) → aware datetime Лондона; иначе sostav.Oshibka."""
    m = RX_VREMYA.match(tekst or '')
    if not m:
        raise sg.Oshibka(f'время ориентира «{tekst}» не понято: нужно «ДД.ММ ЧЧ:ММ», «сегодня ЧЧ:ММ» или «завтра ЧЧ:ММ»')
    sey = _utc(now).astimezone(LONDON)
    try:
        if m['den']:
            den = sey.date() + timedelta(days=1 if m['den'] == 'завтра' else 0)
            y, mo, d = den.year, den.month, den.day
        elif m['iso']:
            y, mo, d = (int(x) for x in m['iso'].split('-'))
        else:
            y, mo, d = int(m['g'] or sey.year), int(m['m']), int(m['d'])
        t = datetime(y, mo, d, int(m['h']), int(m['mi']), tzinfo=LONDON)
        if not m['g'] and not m['iso'] and not m['den'] and t < sey - timedelta(days=180):
            t = t.replace(year=t.year + 1)                         # «02.01» в конце декабря — следующий год
    except ValueError as e:
        raise sg.Oshibka(f'время ориентира «{tekst}» не существует') from e
    return t


def hranit(t):
    return t.astimezone(LONDON).strftime(FORMAT)


def iz_hranilishcha(x):
    return datetime.strptime(x, FORMAT).replace(tzinfo=LONDON)


def proverit_napravlenie(n, ids_etapov):
    """Необязательные поля направления (вызывается из sostav.razobrat): cel, prochee, glavnaya, net_zadach, orientir → sostav.Oshibka."""
    i = n['id']
    if 'cel' in n and not (isinstance(n['cel'], str) and n['cel'].strip()):
        raise sg.Oshibka(f'цель направления {i}: непустая фраза')
    if 'prochee' in n and not isinstance(n['prochee'], bool):
        raise sg.Oshibka(f'prochee в {i}: true или false')
    if 'net_zadach' in n and not (isinstance(n['net_zadach'], str) and n['net_zadach'].strip()):
        raise sg.Oshibka(f'net_zadach в {i}: причина словами')
    g = n.get('glavnaya')
    if g is not None and g not in ids_etapov and g not in n.get('bez_vesa', []):
        raise sg.Oshibka(f'glavnaya в {i}: {g} не этап и не bez_vesa этого направления')
    o = n.get('orientir')
    if o is not None:
        if not isinstance(o, dict) or not all(isinstance(o.get(k), str) and o.get(k).strip() for k in ('kogda', 'kem', 'postavil')):
            raise sg.Oshibka(f'orientir в {i}: kogda, kem, postavil — строки')
        for k in ('kogda', 'postavil'):
            try:
                iz_hranilishcha(o[k])
            except ValueError as e:
                raise sg.Oshibka(f'orientir в {i}: {k} — «ГГГГ-ММ-ДД ЧЧ:ММ»') from e


def pct_po_hodu(n_etapy, reestr, prinyatye):
    """Средняя % этапов с весами: принятая задача — 100, иначе % реестра (нет в реестре — 0). Нет этапов — None."""
    v = sum(e['ves'] for e in n_etapy)
    if not v:
        return None
    return round(sum(e['ves'] * (100 if e['z'] in prinyatye else min(100, max(0, reestr.get(e['z'], 0)))) for e in n_etapy) / v)


def seriya(n, cikly):
    """[(время UTC, %)] направления по прошлым циклам (cikly — [(slot_utc, snapshot-json)] от новых к старым; в снимке нет «reestr» — цикл пропускается)
    с нынешними весами; хронологически, не больше OKNO_TEMPA последних. Приёмка в прошлом не известна — берётся % реестра."""
    out = []
    for slot, snap in cikly:
        try:
            r = (json.loads(snap) if isinstance(snap, str) else snap).get('reestr')
        except ValueError:
            r = None
        if not isinstance(r, dict):
            continue
        p = pct_po_hodu(n['etapy'], r, {})
        if p is not None:
            out.append((_utc(slot), p))
        if len(out) == OKNO_TEMPA:
            break
    return list(reversed(out))


def temp(ser):
    """% в час по окну серии (от первой до последней точки) или None: точек меньше двух, окно короче MIN_OKNO_CH, % не растёт."""
    if len(ser) < 2:
        return None
    ch = (ser[-1][0] - ser[0][0]).total_seconds() / 3600
    if ch < MIN_OKNO_CH:
        return None
    v = (ser[-1][1] - ser[0][1]) / ch
    return v if v > 0 else None


def ocenka(n, pct, ser, now):
    """→ dict(status, ориентир, po_tempu, text): status — net (ориентира нет), gotovo (100 %), ok, ne_uspevaem, proshel."""
    o = n.get('orientir')
    t_o = iz_hranilishcha(o['kogda']) if o else None
    r = dict(status='net', orientir=t_o, po_tempu=None, text=None)
    if pct is None or pct >= 100:
        return {**r, 'status': 'gotovo'}
    sey = _utc(now)
    v = temp(ser)
    if v and ser:
        r['po_tempu'] = (ser[-1][0] + timedelta(hours=(100 - ser[-1][1]) / v)).astimezone(LONDON)
        if r['po_tempu'] < sey.astimezone(LONDON):
            r['po_tempu'] = sey.astimezone(LONDON)
    if t_o is None:
        return r
    if t_o <= sey:
        return {**r, 'status': 'proshel', 'text': f'❗ ориентир прошёл {kogda_tekst(t_o, now)}, новый не поставлен'}
    if r['po_tempu'] is not None and r['po_tempu'] > t_o + timedelta(hours=ZAPAS_CH):
        return {**r, 'status': 'ne_uspevaem', 'text': '⚠ по темпу не успеваем к ориентиру'}
    return {**r, 'status': 'ok'}


def kogda_tekst(t, now):
    """«сегодня 17:00» / «завтра 09:30» / «24.12 18:00» (по Лондону)."""
    t, sey = t.astimezone(LONDON), _utc(now).astimezone(LONDON)
    dn = (t.date() - sey.date()).days
    return ('сегодня ' if dn == 0 else 'завтра ' if dn == 1 else t.strftime('%d.%m ')) + t.strftime('%H:%M')


def stroka_orientira(n, o, now):
    """«ориентир сегодня 17:00 (по темпу 17:40)» — для строки направления; ориентира нет — «ориентира нет»."""
    if o['orientir'] is None:
        return 'ориентира нет'
    s = f"ориентир {kogda_tekst(o['orientir'], now)}"
    if o['po_tempu'] is not None and o['status'] != 'gotovo':
        s += f" (по темпу {o['po_tempu'].strftime('%H:%M') if o['po_tempu'].date() == o['orientir'].date() else kogda_tekst(o['po_tempu'], now)})"
    return s


def glavnaya(n, zz_po_id, prinyatye):
    """Главная задача направления для «что дальше»: поле glavnaya, иначе открытая (не принята, < 100 %) с наибольшим весом; всё закрыто — None."""
    if n.get('glavnaya'):
        return n['glavnaya']
    otkr = [e for e in n['etapy'] if e['z'] not in prinyatye and zz_po_id.get(e['z'], {}).get('pr', 0) < 100]
    return max(otkr, key=lambda e: e['ves'])['z'] if otkr else None


def md(sost, gotov, rows, cikly, now):
    """Текст `napravleniya.md` (вывод из файла состава): «№ | направление | % | ориентир | что сделано / что дальше | цель». rows — строки реестра [dict(id, pr, chto, kto)]."""
    po_id = {z['id']: z for z in rows}
    L = ['# Направления remlab — % и ориентир (вывод из sostav-proekta.json; руками не править — править ориентир: sostav.py orientir)',
         '# формат: № | направление | % | ориентир | что дальше | цель']
    for k, (n, g) in enumerate(((n, g) for n, g in zip(sost['napravleniya'], gotov['napravleniya']) if not n.get('prochee')), 1):
        pct = g['pct_hod']
        o = ocenka(n, pct, seriya(n, cikly), now)
        gl = glavnaya(n, po_id, set(e['z'] for e in g['etapy'] if e['prinyat']))
        dalshe = (po_id.get(gl, {}).get('chto') or po_id.get(gl, {}).get('kto') or '').strip() if gl else ('все задачи закрыты' if g['vsego_n'] else n.get('net_zadach', 'задач нет'))
        dalshe = re.sub(r'\s+', ' ', dalshe)[:140]
        pr = f" (принято {g['prinyato_n']} из {g['vsego_n']}" + (f", готово — ждёт приёмки {g['gotovo_n']}" if g.get('gotovo_n') else '') + ')' if g['vsego_n'] else '' 
        L.append(' | '.join([str(k), n['nazvanie'], '—' if pct is None else str(pct), stroka_orientira(n, o, now) + (f" · {o['text']}" if o['text'] else ''),
                             (dalshe or 'нет описания') + pr, n.get('cel', '—')]))
    return '\n'.join(L) + '\n'


def cikly_iz_bazy(c):
    """Последние циклы базы [(slot_utc, snapshot)] от новых к старым — для темпа; нет базы или цикла — []."""
    if c is None:
        return []
    try:
        return c.execute('SELECT slot_utc, snapshot FROM cycles ORDER BY slot_utc DESC LIMIT ?', (OKNO_TEMPA + 3,)).fetchall()
    except Exception:  # noqa: BLE001 — сводка не падает из-за темпа
        return []


def _obr(t, n):
    t = ' '.join(str(t).split())
    if len(t) <= n:
        return t
    k = t.rfind(' ', 0, n - 1)
    return t[:k if k > 0 else n - 2].rstrip(' ,;:—.') + ' …'


UROVNI = 3                                                          # 0 — полный блок, 1 — без «Новое», 2 — одна строка на направление


def novoe(n, po_id, prezhde):
    """Подписи задач направления (этапы и bez_vesa), закончившихся с прошлого выпуска: в прошлом выпуске < 100 %, сейчас 100 %. Нет прошлого выпуска — пусто."""
    if not prezhde:
        return []
    chto = {e['z']: e['chto'] for e in n['etapy']}
    out = []
    for zid in [e['z'] for e in n['etapy']] + list(n.get('bez_vesa', [])):
        z = po_id.get(zid)
        if z and z['pr'] >= 100 and isinstance(prezhde.get(zid), int) and prezhde[zid] < 100:
            out.append(_obr(chto.get(zid) or z.get('chto') or zid, 60))
    return out


def bloki(sost, g, zz, cikly, now, prezhde=None, uroven=0, skryt=()):
    """Вид сводки по направлениям (шаг 3 плана советника): на направление до 4 строк —
      «N. Название — 80% · ориентир сегодня 17:00 (по темпу 17:40) · принято 2 из 4»;
      «Делаем: … Цель: …» (что делаем — из 8-й колонки реестра главной задачи, цель — из файла);
      «❗ ориентир прошёл …» / «⚠ по темпу не успеваем …» (если есть);
      «Новое: закончено …» (только то, что закончилось с прошлого выпуска; уровень 0).
    Скрытое направление «прочее» не показывается. uroven 1 — без «Новое», 2 — одна строка (тревога ориентира — в её конце)."""
    po_id = {z['id']: z for z in zz}
    out = []
    k = 0
    for n, gn in zip(sost['napravleniya'], g['napravleniya']):
        if n.get('prochee'):
            continue
        k += 1
        if n['id'] in skryt:                                        # закрытое направление уже показано строкой «готово один раз» (pokazano.py); номера не сдвигаются
            continue
        pct = gn['pct_hod']
        o = ocenka(n, pct, seriya(n, cikly), now)
        pr = f" · принято {gn['prinyato_n']} из {gn['vsego_n']}" + (f" · готово, ждёт приёмки {gn['gotovo_n']}" if gn.get('gotovo_n') else '') if gn['vsego_n'] else '' 
        if pct is None:
            s1 = f"{k}. {n['nazvanie']} — задач пока нет"
        else:
            s1 = f"{k}. {n['nazvanie']} — {pct}% · {stroka_orientira(n, o, now)}{pr}"
        if uroven >= 2:
            out.append(s1 + (f" · {o['text']}" if o['text'] else ''))
            continue
        out.append(s1)
        gl = glavnaya(n, po_id, {e['z'] for e in gn['etapy'] if e['prinyat']})
        if gl:
            z = po_id.get(gl, {})
            et = next((e['chto'] for e in n['etapy'] if e['z'] == gl), gl)
            dalshe = z.get('chto') or et
        elif pct is None:
            dalshe = n.get('net_zadach', 'задач нет')
        else:
            dalshe = 'всё принято' if gn['prinyato_n'] == gn['vsego_n'] else 'ждёт приёмки'
        dalshe = _obr(dalshe, 110).rstrip('.')
        out.append(f'Делаем: {dalshe}.' + (f" Цель: {_obr(n['cel'], 80).rstrip('.')}." if n.get('cel') else ''))
        if o['text']:
            out.append(o['text'])
        nov = novoe(n, po_id, prezhde) if uroven == 0 else []
        if nov:
            out.append('Новое: закончено ' + '; '.join(nov[:2]) + (f' … ещё {len(nov) - 2}' if len(nov) > 2 else '') + '.')
    return out


def najti(sost, kto):
    """№ (с 1, по порядку в файле) или id → индекс направления; не нашли — sostav.Oshibka."""
    nap = sost['napravleniya']
    if re.fullmatch(r'\d+', kto or '') and 1 <= int(kto) <= len(nap):
        return int(kto) - 1
    for i, n in enumerate(nap):
        if n['id'] == kto:
            return i
    raise sg.Oshibka(f'направление «{kto}» не найдено (номер 1–{len(nap)} или id)')


def postavit_orientir(put, kto, tekst, sessiya, now):
    """Записывает ориентир направления в файл состава (атомарно, права файла сохраняются; до записи состав разбирается заново). Прошедшее время — отказ.
    Событие `ad2.sostav` с новым отпечатком AD2 запишет сам при следующей сводке (sostav.zapomnit)."""
    if not (sessiya or '').strip():
        raise sg.Oshibka('нужна --sessiya: кто поставил ориентир')
    try:
        d = json.loads(open(put, encoding='utf-8').read())
    except (OSError, ValueError) as e:
        raise sg.Oshibka(f'файл состава не прочитан ({e.__class__.__name__})') from e
    i = najti(d, kto)
    t = razobrat_vremya(tekst, now)
    if t <= _utc(now):
        raise sg.Oshibka(f'ориентир {hranit(t)} уже прошёл: нужно будущее время')
    d['napravleniya'][i]['orientir'] = dict(kogda=hranit(t), kem=sessiya.strip(), postavil=hranit(_utc(now)))
    sg.razobrat(json.dumps(d, ensure_ascii=False))                 # файл после правки должен остаться пригодным
    mode = os.stat(put).st_mode & 0o777
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(put) or '.', prefix='.sostav-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=1) + '\n')
        os.chmod(tmp, mode)
        os.replace(tmp, put)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return d['napravleniya'][i]


def postavit_prioritet(put, tekst, sessiya, now):
    """«🎯 Главный приоритет» сводки (Z165-n3, 28.12: стоял приоритет ночи 27→28.12): поле `prioritet` файла состава, атомарно, права файла сохраняются, файл после правки
    разбирается заново. Пустой текст — отказ; «-» — убрать поле (тогда приоритет берётся из последнего списка приоритетов директора). Событие `ad2.sostav` AD2 запишет сам."""
    if not (sessiya or '').strip():
        raise sg.Oshibka('нужна --sessiya: кто поставил приоритет')
    tekst = ' '.join((tekst or '').split())
    if not tekst:
        raise sg.Oshibka('приоритет не может быть пустым (убрать — «-»)')
    try:
        d = json.loads(open(put, encoding='utf-8').read())
    except (OSError, ValueError) as e:
        raise sg.Oshibka(f'файл состава не прочитан ({e.__class__.__name__})') from e
    if tekst == '-':
        d.pop('prioritet', None)
        d.pop('prioritet_kem', None)
    else:
        d['prioritet'] = tekst[:160]
        d['prioritet_kem'] = dict(kem=sessiya.strip(), postavil=hranit(_utc(now)))
    sg.razobrat(json.dumps(d, ensure_ascii=False))
    mode = os.stat(put).st_mode & 0o777
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(put) or '.', prefix='.sostav-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=1) + '\n')
        os.chmod(tmp, mode)
        os.replace(tmp, put)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return d.get('prioritet')


def main(argv=None, now=None):
    ap = argparse.ArgumentParser(prog='sostav.py', description='направления владельца: ориентир, главный приоритет и вывод napravleniya.md')
    sub = ap.add_subparsers(dest='cmd', required=True)
    pr = sub.add_parser('prioritet', help='поставить «Главный приоритет» сводки (одна фраза ≤160 знаков; «-» — убрать)')
    pr.add_argument('tekst')
    pr.add_argument('--sessiya', required=True)
    pr.add_argument('--sostav', default=None, help='файл состава (по умолчанию AD2_SOSTAV или ~/.local/state/remlab/ad2/sostav-proekta.json)')
    o = sub.add_parser('orientir', help='поставить ориентир направлению')
    o.add_argument('kto', help='№ (с 1) или id направления')
    o.add_argument('kogda', help='«24.12 18:00», «сегодня 17:00», «завтра 09:30» (Лондон)')
    o.add_argument('--sessiya', required=True)
    o.add_argument('--sostav', default=None, help='файл состава (по умолчанию AD2_SOSTAV или ~/.local/state/remlab/ad2/sostav-proekta.json)')
    m = sub.add_parser('md', help='вывести napravleniya.md из файла состава и базы')
    m.add_argument('--db', default=os.path.expanduser('~/.local/state/remlab/ad2/ad2.sqlite'))
    m.add_argument('--sostav', default=None)
    m.add_argument('--v', default=None, help='записать в этот файл (иначе — на экран)')
    a = ap.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    try:
        if a.cmd == 'prioritet':
            p = postavit_prioritet(a.sostav or sg.put(), a.tekst, a.sessiya, now)
            print(f'главный приоритет: {p}' if p else 'приоритет убран из состава (берётся из списка приоритетов директора)')
            return 0
        if a.cmd == 'orientir':
            n = postavit_orientir(a.sostav or sg.put(), a.kto, a.kogda, a.sessiya, now)
            print(f"ориентир «{n['nazvanie']}»: {n['orientir']['kogda']} (Лондон), поставил {n['orientir']['kem']}")
            return 0
        import store as s
        import svodka_iz_bazy as sv
        sost, _, prichina = sg.zagruzit(a.sostav)
        if not sost:
            print('состав не пригоден: ' + str(prichina), file=sys.stderr)
            return 2
        with s.tx(a.db, True) as c:
            _, rows_raw = sv.zadachi(c)
            rows = [dict(id=z, razdel=f[1], pr=int(f[3]), kto=f[4], chto=(f[7].strip() if len(f) > 7 else '')) for z, f, _ in rows_raw]
            pri = sv.priyomki(c, now)
            gotov = sg.gotovnost(sost, sg.prinyatye_po_rezhimu(sost, pri['prinyatye'], rows), set(r['id'] for r in rows), rows)
            cikly = cikly_iz_bazy(c)
        t = md(sost, gotov, rows, cikly, now)
        if a.v:
            open(a.v, 'w', encoding='utf-8').write(t)
        else:
            print(t, end='')
        return 0
    except sg.Oshibka as e:
        print(f'отказ: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
