#!/usr/bin/env python3
"""AD2 · РАЗБОР 4 ПРОШЛЫХ ВЫПУСКОВ И ПРОСТОЕВ РАБОЧИХ (план советника 23.12, шаг 4; ~/remlab-logs/T-20261223-ad2-napravleniya/plan.md, часть 2).

ЗАЧЕМ. Директор ошибался и никто не видел: % упал, «стоит 21 ч» при живой работе, рабочий 30 мин ждал новой задачи. Здесь КОД сам смотрит назад — на 4 последних
выпуска, которые владелец реально получил (по квитанциям), и на снимки рабочих за последний час, — и даёт ОДНУ строку в сводку:
  «Разбор 4 обходов: ошибок 1 (% Z87 упал 92→88 в 14:30), простои: р4 25 мин — ждал диалог, р6 14 мин — лимит»;  находок нет — «… ошибок и простоев нет».
Модель не вызывается: всё проверяемое кодом.

ОТКУДА ДАННЫЕ (только чтение).
  • выпуски — `reports` + `deliveries` (state=confirmed) базы AD2: текст, время выпуска, «готовое» (снимок), % реестра на момент выпуска — из цикла `cycles` того же слота;
  • рабочие — `rabochie.sqlite` рядом с базой: `snimki` (состояние окна раз в минуту), `sobytiya` (SHA, тесты, ❓, принято), `slova` (слова владельца без закрытия);
  • ошибки, которые директор записал сам, — `~/.local/share/remlab/oshibki-direktora.tsv` (время UTC · вид · что и защита), за время этих выпусков.

ЧТО ИЩЕТ (каждая находка — своя функция и свой тест).
  upal            % задачи ниже, чем в прошлом выпуске (задача из реестра не пропала). События «переоценено» в базе нет — находка «проверить», не приговор;
  ne_dvizhetsya   % направления не менялся все 4 выпуска, а окно его задач было в ходе — «идёт, но не двигается»;
  nikto_ne_delaet то же, а окна в ходе не было — «никто не делает»;
  obeshchanie     в тексте выпуска «сегодня 17:00», «через 30 мин», «к вечеру», «ориентир 24.12 18:00» — время прошло, а задача (направление) не 100 %;
  lozhnoe_stoit   выпуск сказал «Z… стоит N ч», а в тот же час у задачи был ход (событие рабочего, окно в ходе, запись % в реестре);
  povtor_gotovogo при включённом «готовое — один раз» одно и то же «✅» пришло в двух выпусках подряд (проверка защиты рабочего 3);
  slovo           слово владельца без закрытия старше 10 мин на момент выпуска (закрытые не видны — закрытие не имеет времени, считаются только ещё открытые).
ПРОСТОИ. Окно, которое не в ходе дольше 15 мин подряд за последний час (разрыв снимков > 10 мин или «не видно» эпизод рвёт): ждёт диалог (разрешение) · ждёт ❓ ·
лимит · без задачи (сдал, очищено). Время — из меток снимков.

    razbor_obhodov.py БАЗА [--seychas ISO] [--rabochie ФАЙЛ] [--oshibki ФАЙЛ] [--podrobno] [--json]      печатает строку(и) разбора
Режим в сводке — пункт svodka_razbor (resheniya.PUNKTY): ten (по умолчанию) — владельцу ничего, строка идёт директору; vkl — строка в конце сводки; off — ничего."""
import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import napravleniya as ng  # noqa: E402
import napravleniya6 as n6  # noqa: E402

LONDON = ZoneInfo('Europe/London')
N_VYPUSKOV = 4
PROSTOJ_MIN = 15                     # окно не в ходе дольше — простой (директор 23.12)
PROSTOJ_OKNO_MIN = 60                # смотрим простои, закончившиеся не раньше часа назад
PROSTOJ_ISTORIYA_CH = 6              # эпизод ищется глубже окна часа, чтобы длинный простой не казался короче
RAZRYV_MIN = 10                      # снимки реже — эпизод прерван (машину не видно)
IDET_MIN = 3                         # последний снимок моложе — простой ещё идёт
DVIZHENIE_SNIMKOV = 15               # минут «в ходе» по задачам направления, чтобы считать «идёт»
HOD_OKNO_MIN = 60                    # «стоит» ложное, если в этот час до выпуска был ход
SLOVO_MIN = 10
SLOVO_OKNO_CH = 12
MAKS_V_STROKE = 2                    # находок в короткой строке; остальное — «… ещё N»
MAKS_PROSTOEV = 3
PUT_OSHIBOK = '~/.local/share/remlab/oshibki-direktora.tsv'
IDLE = ('zhdyot', 'pusto', 'dialog', 'limit')
RX_ZN = re.compile(r'\bZ\d+[а-я]?')
RX_STOIT = re.compile(r'\b(Z\d+[а-я]?)\b[^\n]*?стоит\s+(\d+)\s*ч')
RX_SEGODNYA = re.compile(r'(сегодня|завтра)\s+(\d{1,2}):(\d{2})')
RX_DATA = re.compile(r'(?<![\d.])(\d{1,2})\.(\d{2})\s+(\d{1,2}):(\d{2})')
RX_CHEREZ_MIN = re.compile(r'через\s+(\d+)\s*мин')
RX_CHEREZ_CH = re.compile(r'через\s+(\d+)\s*ч(?:ас\w*)?\b')
RX_VECHER = re.compile(r'к\s+вечеру')
VECHER = (18, 0)


def _utc(x):
    t = x if isinstance(x, datetime) else datetime.fromisoformat(str(x).strip().replace('Z', '+00:00'))
    return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _fmt(t):
    return _utc(t).strftime('%Y-%m-%dT%H:%M:%S')


def hhmm(t):
    return _utc(t).astimezone(LONDON).strftime('%H:%M')


def _nomer(z):
    m = re.search(r'\d+', z)
    return (int(m.group()) if m else 0, z)


def _snyat(t):
    return re.sub(r'\\(.)', r'\1', t)


def _obr(t, n):
    t = ' '.join(str(t).split())
    return t if len(t) <= n else t[:n - 1].rstrip() + '…'


def nahodka(vid, klyuch, kratko, podrobno=None):
    return dict(vid=vid, klyuch=klyuch, kratko=kratko, podrobno=podrobno or kratko)


# ── направления: прежние (состав проекта) или 6 владельца (napravleniya6=vkl) ──────────────────────────────────────────────────────────────

def sost_po_6(spisok, zz):
    """Z76-n31: «состав» разбора по 6 направлениям владельца — те же названия (шапка glavnye-zadachi.txt, napravleniya6.iz_bazy) и те же задачи (9-е поле реестра, n6.raskladka),
    что в блоке «по 6» выпуска; % направления — n6.pct (та же формула, что в «N. Название — X%»). → {'napravleniya': [{id, nazvanie, etapy:[{z}], pct(reestr)}]} той же формы, что sostav.zagruzit()."""
    po, _ = n6.raskladka(zz, spisok)
    out = []
    for n, nazv in spisok:
        ids = [z['id'] for z in po[n]]
        out.append(dict(id=f'n{n}', nazvanie=nazv, prochee=False, etapy=[dict(z=z) for z in ids], pct=_pct_po_6(ids)))
    return dict(napravleniya=out)


def _pct_po_6(ids):
    return lambda reestr: n6.pct([dict(pr=min(100, max(0, reestr.get(z, 0)))) for z in ids])     # нет в реестре того выпуска — 0, как в прежнем счёте


def _pct(nap, reestr):
    return nap['pct'](reestr) if 'pct' in nap else ng.pct_po_hodu(nap['etapy'], reestr, {})


# ── выпуски ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def vypuski_iz_bazy(c, n=N_VYPUSKOV, poluchatel=None):
    """Последние n подтверждённых выпусков, хронологически: dict(id, at, tekst, gotovye, pokazano, reestr|None). Текст — без экранирования MarkdownV2."""
    q = ("SELECT r.id, r.created, r.text, r.snapshot FROM reports r JOIN deliveries d ON d.report=r.id WHERE d.state='confirmed'"
         + (' AND r.recipient=?' if poluchatel else '') + ' ORDER BY r.created DESC, r.id DESC LIMIT ?')
    out = []
    for rid, created, text, snap in c.execute(q, ((poluchatel, n) if poluchatel else (n,))).fetchall():
        try:
            s = json.loads(snap)[2]
            s = s if isinstance(s, dict) else {}
        except (ValueError, IndexError, TypeError):
            s = {}
        try:
            at = _utc(s.get('at') or created)
        except (TypeError, ValueError):
            continue
        out.append(dict(id=rid, at=at, tekst=_snyat(text), gotovye=set(s.get('gotovye') or ()), pokazano=list(s.get('pokazano') or ()),
                        reestr=_reestr_cikla(c, '/'.join(rid.split('/')[:2]))))
    return list(reversed(out))


def _reestr_cikla(c, cid):
    r = c.execute('SELECT snapshot FROM cycles WHERE id=?', (cid,)).fetchone()
    try:
        d = json.loads(r[0]).get('reestr') if r and r[0] else None
        return {z: int(p) for z, p in d.items()} if isinstance(d, dict) else None
    except (ValueError, TypeError, AttributeError):
        return None


def reestr_poslednij(c):
    r = c.execute('SELECT snapshot FROM cycles ORDER BY slot_utc DESC LIMIT 1').fetchone()
    try:
        d = json.loads(r[0]).get('reestr') if r and r[0] else None
        return {z: int(p) for z, p in d.items()} if isinstance(d, dict) else {}
    except (ValueError, TypeError, AttributeError):
        return {}


# ── находки по выпускам ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def nayti_upal(vyp):
    """% задачи ниже, чем в прошлом выпуске (задачи, пропавшей из реестра, нет — не падение)."""
    out = []
    for a, b in zip(vyp, vyp[1:]):
        if a['reestr'] is None or b['reestr'] is None:
            continue
        for z in sorted(set(a['reestr']) & set(b['reestr']), key=_nomer):
            if b['reestr'][z] < a['reestr'][z]:
                out.append(nahodka('upal', f'{z}/{b["id"]}', f"% {z} упал {a['reestr'][z]}→{b['reestr'][z]} в {hhmm(b['at'])}",
                                   f"% {z} упал {a['reestr'][z]}→{b['reestr'][z]} между выпусками {hhmm(a['at'])} и {hhmm(b['at'])}: проверить, переоценка это или ошибка"))
    return out


def nayti_dvizhenie(vyp, sost, rab, now, n=N_VYPUSKOV, naznach=None):
    """Направление, чей % не менялся все n выпусков: окно его задач в ходе — «идёт, но не двигается»; не было — «никто не делает». Нужны все n выпусков с реестром.
    naznach (Z76-n31, только по 6 направлениям; rabochie.dlya_svodki()['naznach'] = {Z: {машина: окон}}) — кто назначен на задачу СЕЙЧАС (в т. ч. по журналу задач, окно algor, которое
    снимки не опознали по Z): назначен — «идёт», а не «никто не делает». Минуты хода по-прежнему из снимков (назначения — только на сейчас, истории хода у них нет)."""
    if sost is None or rab is None or len(vyp) < n or any(v['reestr'] is None for v in vyp):
        return []
    s0 = _fmt(vyp[0]['at'])
    out = []
    for nap in sost['napravleniya']:
        if nap.get('prochee') or not nap['etapy']:
            continue
        ser = [_pct(nap, v['reestr']) for v in vyp]
        if None in ser or len(set(ser)) != 1 or ser[0] >= 100:
            continue
        zs = [e['z'] for e in nap['etapy']]
        k = rab.execute(f"SELECT count(DISTINCT ts) FROM snimki WHERE sostoyanie='zanyat' AND zadacha IN ({','.join('?' * len(zs))}) AND substr(ts,1,19)>=?",
                        (*zs, s0)).fetchone()[0]
        seychas = sorted({m for z in zs for m in ((naznach or {}).get(z) or {})})
        nazv = _obr(nap['nazvanie'], 30)
        if k >= DVIZHENIE_SNIMKOV or seychas:
            out.append(nahodka('ne_dvizhetsya', nap['id'], f"«{nazv}» {ser[0]}% с {hhmm(vyp[0]['at'])}: идёт, но не двигается",
                               f"«{nap['nazvanie']}» {ser[0]}% во всех {n} выпусках с {hhmm(vyp[0]['at'])}; окна по её задачам в ходе {k} мин"
                               + (f"; сейчас назначены: {', '.join(seychas)}" if seychas else '')))
        else:
            out.append(nahodka('nikto_ne_delaet', nap['id'], f"«{nazv}» {ser[0]}% с {hhmm(vyp[0]['at'])}: никто не делает",
                               f"«{nap['nazvanie']}» {ser[0]}% во всех {n} выпусках с {hhmm(vyp[0]['at'])}; окна по её задачам в ходе только {k} мин"))
    return out


def srok_v_stroke(stroka, at):
    """(срок UTC, фраза) первого обещания в строке выпуска или None. Время «сегодня/завтра/к вечеру» — по Лондону на день выпуска."""
    loc = _utc(at).astimezone(LONDON)

    def den(dn, h, mi):
        d = loc.date() + timedelta(days=dn)
        return datetime(d.year, d.month, d.day, int(h), int(mi), tzinfo=LONDON).astimezone(timezone.utc)
    nayd = []
    for rx, f in ((RX_SEGODNYA, lambda m: den(0 if m[1] == 'сегодня' else 1, m[2], m[3])),
                  (RX_DATA, lambda m: _data(loc, m)),
                  (RX_CHEREZ_MIN, lambda m: _utc(at) + timedelta(minutes=int(m[1]))),
                  (RX_CHEREZ_CH, lambda m: _utc(at) + timedelta(hours=int(m[1]))),
                  (RX_VECHER, lambda m: den(0, *VECHER))):
        m = rx.search(stroka)
        if m:
            try:
                nayd.append((m.start(), f(m), m.group(0)))
            except ValueError:
                continue
    if not nayd:
        return None
    _, t, fraza = min(nayd, key=lambda x: x[0])
    return t, fraza


def _data(loc, m):
    return datetime(loc.year, int(m[2]), int(m[1]), int(m[3]), int(m[4]), tzinfo=LONDON).astimezone(timezone.utc)


def nayti_obeshchaniya(vyp, sost, reestr, now):
    """Срок из текста выпуска прошёл, а задача (направление) не на 100 %. Одна находка на задачу/направление — по самому раннему выпуску."""
    now = _utc(now)
    out, videli = [], set()
    for v in vyp:
        for stroka in v['tekst'].splitlines():
            r = srok_v_stroke(stroka, v['at'])
            if not r or r[0] >= now:
                continue
            obj = None
            for z in RX_ZN.findall(stroka):
                if z in reestr and reestr[z] < 100:
                    obj = (z, z, reestr[z])
                    break
            if obj is None and sost:
                tela = re.sub(r'^\s*\d+\.\s*', '', stroka)
                for nap in sost['napravleniya']:
                    if nap.get('prochee') or not nap['etapy'] or not tela.startswith(nap['nazvanie']):
                        continue
                    p = _pct(nap, reestr)
                    if p is not None and p < 100:
                        obj = (nap['id'], f"«{_obr(nap['nazvanie'], 30)}»", p)
                    break
            if obj is None or obj[0] in videli:
                continue
            videli.add(obj[0])
            out.append(nahodka('obeshchanie', obj[0], f"срок «{r[1]}» из выпуска {hhmm(v['at'])} прошёл: {obj[1]} {obj[2]}%",
                               f"в выпуске {hhmm(v['at'])} указан срок «{r[1]}» ({hhmm(r[0])}), он прошёл, {obj[1]} — {obj[2]}%"))
    return out


def hod_v_chase(rab, z, t1, reestr_prezhde=None, reestr_teper=None):
    """Был ли у задачи ход за HOD_OKNO_MIN до t1: событие рабочего, окно в ходе или другой % в реестре, чем в прошлом выпуске. → описание или None."""
    a, b = _fmt(t1 - timedelta(minutes=HOD_OKNO_MIN)), _fmt(t1)
    if rab is not None:
        if rab.execute('SELECT 1 FROM sobytiya WHERE zadacha=? AND substr(uvideno,1,19)>=? AND substr(uvideno,1,19)<=? LIMIT 1', (z, a, b)).fetchone():
            return 'событие рабочего'
        if rab.execute("SELECT 1 FROM snimki WHERE zadacha=? AND sostoyanie='zanyat' AND substr(ts,1,19)>=? AND substr(ts,1,19)<=? LIMIT 1", (z, a, b)).fetchone():
            return 'окно в ходе'
    if reestr_prezhde is not None and reestr_teper is not None and z in reestr_prezhde and z in reestr_teper and reestr_prezhde[z] != reestr_teper[z]:
        return 'изменился % в реестре'
    return None


def nayti_lozhnoe_stoit(vyp, rab):
    """Выпуск сказал «Z… стоит N ч», а в тот час был ход. Одна находка на задачу — по самому позднему выпуску."""
    if rab is None:
        return []
    nayd = {}
    for i, v in enumerate(vyp):
        prezhde = vyp[i - 1]['reestr'] if i else None
        for m in RX_STOIT.finditer(v['tekst']):
            z = m.group(1)
            pochemu = hod_v_chase(rab, z, v['at'], prezhde, v['reestr'])
            if pochemu:
                nayd[z] = nahodka('lozhnoe_stoit', z, f"ложное «стоит» по {z} в {hhmm(v['at'])}: в тот час был ход",
                                  f"выпуск {hhmm(v['at'])} сказал «{z} стоит {m.group(2)} ч», а в тот час был ход ({pochemu})")
    return [nayd[z] for z in sorted(nayd, key=_nomer)]


def nayti_povtor(vyp, gotovoe_vkl):
    """При включённом «готовое — один раз» (и если прошлый выпуск показал готовое) то же «✅» в двух выпусках подряд — защита не держится."""
    if not gotovoe_vkl:
        return []
    out = []
    for a, b in zip(vyp, vyp[1:]):
        dvazhdy = sorted(a['gotovye'] & b['gotovye'], key=_nomer) if a['pokazano'] else []
        if dvazhdy:
            out.append(nahodka('povtor_gotovogo', f'{b["id"]}', f"готовое повторено в двух выпусках подряд ({hhmm(b['at'])}): {', '.join(dvazhdy[:3])}"))
    return out


def nayti_slova(vyp, rab):
    """Слово владельца ещё без закрытия, а на момент выпуска ему было больше SLOVO_MIN мин (не старше SLOVO_OKNO_CH ч). Одна находка на слово — по первому выпуску."""
    if rab is None:
        return []
    out, videli = [], set()
    for bot, sid, ts in rab.execute('SELECT bot, id, msg_ts FROM slova WHERE zakryt_off IS NULL AND msg_ts IS NOT NULL ORDER BY msg_ts').fetchall():
        try:
            t = _utc(ts)
        except (TypeError, ValueError):
            continue
        for v in vyp:
            if (bot, sid) not in videli and t <= v['at'] - timedelta(minutes=SLOVO_MIN) and t >= v['at'] - timedelta(hours=SLOVO_OKNO_CH):
                videli.add((bot, sid))
                out.append(nahodka('slovo', f'{bot}/{sid}', f"слово владельца {hhmm(t)} без ответа к выпуску {hhmm(v['at'])} ({int((v['at'] - t).total_seconds() // 60)} мин)"))
    return out


# ── простои рабочих ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _prichina(sost, zhdyot_s):
    return 'dialog' if sost == 'dialog' else 'limit' if sost == 'limit' else 'vopros' if (sost == 'zhdyot' and zhdyot_s) else 'bez_zadachi'


def prostoi(rab, now, porog=PROSTOJ_MIN):
    """Окна, которые были не в ходе дольше porog мин подряд и простой закончился не раньше часа назад: [dict(okno, mashina, prichina, minut, idet, s_)], длинные первыми."""
    now = _utc(now)
    rows = rab.execute('SELECT mashina, panel, okno, sostoyanie, zhdyot_s, ts FROM snimki WHERE substr(ts,1,19)>=? ORDER BY mashina, panel, ts',
                       (_fmt(now - timedelta(hours=PROSTOJ_ISTORIYA_CH)),)).fetchall()
    eps, cur = [], None
    for m, pa, okno, st, zs, ts in rows:
        try:
            t = _utc(ts)
        except (TypeError, ValueError):
            continue
        if cur and (cur['m'], cur['pa']) == (m, pa) and st in IDLE and (t - cur['last']).total_seconds() <= RAZRYV_MIN * 60:
            cur.update(last=t, st=st, zs=zs, okno=okno)
            continue
        cur = None
        if st in IDLE:
            cur = dict(m=m, pa=pa, okno=okno, first=t, last=t, st=st, zs=zs)
            eps.append(cur)
    out = []
    for e in eps:
        mn = int((e['last'] - e['first']).total_seconds() // 60)
        if mn >= porog and e['last'] >= now - timedelta(minutes=PROSTOJ_OKNO_MIN):
            out.append(dict(okno=e['okno'], mashina=e['m'], prichina=_prichina(e['st'], e['zs']), minut=mn,
                            idet=e['last'] >= now - timedelta(minutes=IDET_MIN), s_=e['first']))
    return sorted(out, key=lambda x: (-x['minut'], x['mashina'], x['okno']))


# ── ошибки, записанные директором ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def oshibki_direktora(put, s, do):
    """Строки файла «время UTC · вид · что» за [s, do]. Нет файла — []."""
    try:
        f = open(os.path.expanduser(put), encoding='utf-8')
    except OSError:
        return []
    out = []
    with f:
        for line in f:
            p = line.rstrip('\n').split('\t', 2)
            if len(p) < 2:
                continue
            try:
                t = _utc(p[0])
            except (TypeError, ValueError):
                continue
            if _utc(s) <= t <= _utc(do):
                out.append(dict(ts=t, vid=p[1].strip(), tekst=(p[2].strip() if len(p) > 2 else '')))
    return out


# ── всё вместе ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def razbor(c, rab, now, *, sost=None, reestr=None, gotovoe_vkl=False, put_oshibok=None, poluchatel=None, n=N_VYPUSKOV, napr6=None, zz=None, naznach=None):
    """→ dict(vypuskov, oshibki=[находки], prostoi=[…], direktor=[строки файла], rabochie_est, ne_vidno=[что не прочиталось]). Любая часть при сбое — в ne_vidno, остальные работают.
    napr6 + zz (Z76-n31; пункт napravleniya6=vkl: список [(№, название)] из шапки и задачи реестра с полем napr) — направления выпуска те же 6, что в блоке «по 6»; sost тогда не нужен.
    Без napr6 — прежнее поведение (направления состава проекта d1–d6). naznach — rabochie.dlya_svodki()['naznach'] (только по 6)."""
    now = _utc(now)
    ne_vidno = []
    if napr6 and zz is not None:
        try:
            sost = sost_po_6(napr6, zz)
        except Exception as e:  # noqa: BLE001 — не разложилось: прежние направления, остальное работает
            ne_vidno.append(f'napravleniya6: {type(e).__name__}')
            napr6 = None
    else:
        napr6 = None
    vyp = vypuski_iz_bazy(c, n, poluchatel)
    reestr = reestr if reestr is not None else reestr_poslednij(c)
    oshibki, pr, dr = [], [], []
    if len(vyp) >= 2:
        for imya, f in (('upal', lambda: nayti_upal(vyp)), ('dvizhenie', lambda: nayti_dvizhenie(vyp, sost, rab, now, n, naznach if napr6 else None)),
                        ('obeshchaniya', lambda: nayti_obeshchaniya(vyp, sost, reestr, now)), ('lozhnoe_stoit', lambda: nayti_lozhnoe_stoit(vyp, rab)),
                        ('povtor', lambda: nayti_povtor(vyp, gotovoe_vkl)), ('slova', lambda: nayti_slova(vyp, rab))):
            try:
                oshibki += f()
            except Exception as e:  # noqa: BLE001 — одна проверка не срывает остальные
                ne_vidno.append(f'{imya}: {type(e).__name__}')
        try:
            dr = oshibki_direktora(put_oshibok or os.environ.get('AD2_OSHIBKI_DIREKTORA') or PUT_OSHIBOK, vyp[0]['at'], now)
        except Exception as e:  # noqa: BLE001
            ne_vidno.append(f'oshibki_direktora: {type(e).__name__}')
    if rab is not None:
        try:
            pr = prostoi(rab, now)
        except Exception as e:  # noqa: BLE001
            ne_vidno.append(f'prostoi: {type(e).__name__}')
    return dict(vypuskov=len(vyp), oshibki=oshibki, prostoi=pr, direktor=dr, rabochie_est=rab is not None, ne_vidno=ne_vidno)


PRICHINY_IDET = dict(dialog='ждёт диалог', vopros='ждёт ❓', limit='лимит', bez_zadachi='без задачи')
PRICHINY_BYLO = dict(dialog='ждал диалог', vopros='ждал ❓', limit='лимит', bez_zadachi='был без задачи')


def _obhodov(n):
    return f'{n} обходов'                                                          # «Разбор 2/3/4 обходов» — родительный множественного; строка есть только от двух выпусков


def _spisok(x, maks, kak=lambda v: v):
    s = '; '.join(kak(v) for v in x[:maks])
    return s + (f' … ещё {len(x) - maks}' if len(x) > maks else '')


def stroki(r, podrobno=False):
    """Строка(и) для владельца (podrobno=False — одна) или для директора и /plan (podrobno=True — по строке на находку). Выпусков меньше двух — разбирать нечего: []."""
    if r['vypuskov'] < 2:
        return []
    zag = f"Разбор {_obhodov(r['vypuskov'])}:"
    pr_txt = lambda p: f"{p['okno']} {p['minut']} мин — {(PRICHINY_IDET if p['idet'] else PRICHINY_BYLO)[p['prichina']]}"  # noqa: E731
    if podrobno:
        out = [zag + ('' if (r['oshibki'] or r['prostoi'] or r['direktor']) else ' ошибок и простоев нет')]
        out += [f"• {x['podrobno']}" for x in r['oshibki']]
        out += [f"• простой: {p['okno']} ({p['mashina']}) {p['minut']} мин с {hhmm(p['s_'])} — {(PRICHINY_IDET if p['idet'] else PRICHINY_BYLO)[p['prichina']]}" for p in r['prostoi']]
        out += [f"• директор записал в {hhmm(x['ts'])} ({x['vid']}): {_obr(x['tekst'], 140)}" for x in r['direktor']]
        out += [f'• не прочиталось: {x}' for x in r['ne_vidno']]
        if not r['rabochie_est']:
            out.append('• рабочих не видно — простои и «стоит» не проверены')
        return out
    chasti = []
    if r['oshibki']:
        chasti.append(f"ошибок {len(r['oshibki'])} ({_spisok(r['oshibki'], MAKS_V_STROKE, lambda x: x['kratko'])})")
    if r['prostoi']:
        chasti.append('простои: ' + _spisok(r['prostoi'], MAKS_PROSTOEV, pr_txt).replace('; ', ', '))
    if r['direktor']:
        chasti.append(f"директор записал ошибок: {len(r['direktor'])}")
    s = zag + ' ' + (', '.join(chasti) if chasti else 'ошибок и простоев нет')
    if not r['rabochie_est']:
        s += ' (рабочих не видно — простои не проверены)'
    return [s]


def napr6_iz_bazy(c):
    """Для CLI: (список 6 направлений, задачи реестра) при napravleniya6=vkl и читаемой шапке, иначе (None, None) — прежнее поведение. Раскладка — как в svodka_iz_bazy (поле napr)."""
    try:
        import resheniya
        import nablyudeniya as nab
        if resheniya.rezhimy().get('napravleniya6', 'ten') != 'vkl':
            return None, None
        spisok, _ = n6.iz_bazy(c)
        if not spisok:
            return None, None
        zz = [dict(id=z, pr=int(f[3]), napr=(f[8].strip() if len(f) > 8 else '')) for z, f, _ in nab.zadachi(c)[1]]
        return spisok, zz
    except Exception:  # noqa: BLE001
        return None, None


def dlya_svodki(c, now, sost, *, reestr=None, gotovoe_vkl=False, put_oshibok=None, poluchatel=None, napr6=None, zz=None, naznach=None):
    """Для сводки: razbor по базе c (файл рабочих — рядом, только чтение); любая ошибка — None, выпуск не срывается.
    napr6/zz/naznach — см. razbor (Z76-n31): при napravleniya6=vkl сводка передаёт 6 направлений владельца; без них — прежние направления состава."""
    rab = None
    try:
        import rabochie
        baza = next((f for _, nm, f in c.execute('PRAGMA database_list') if nm == 'main'), None)
        p = rabochie.put(baza) if baza else None
        if p and os.path.isfile(p):
            rab = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
            if rab.execute('SELECT versiya FROM shema').fetchone() != (rabochie.SHEMA_VERSIYA,):
                rab.close()
                rab = None
        try:
            return razbor(c, rab, now, sost=sost, reestr=reestr, gotovoe_vkl=gotovoe_vkl, put_oshibok=put_oshibok, poluchatel=poluchatel, napr6=napr6, zz=zz, naznach=naznach)
        finally:
            if rab is not None:
                rab.close()
    except Exception:  # noqa: BLE001
        return None


def main(argv=None):
    import store as s
    import sostav as sg
    a = argparse.ArgumentParser(description='разбор 4 прошлых выпусков и простоев рабочих (только чтение)')
    a.add_argument('db'); a.add_argument('--seychas'); a.add_argument('--rabochie'); a.add_argument('--oshibki')
    a.add_argument('--podrobno', action='store_true'); a.add_argument('--json', action='store_true')
    x = a.parse_args(argv)
    now = _utc(x.seychas) if x.seychas else datetime.now(timezone.utc)
    sost, _, _ = sg.zagruzit()
    with s.tx(x.db, True) as c:
        import rabochie
        p = x.rabochie or rabochie.put(x.db)
        rab = sqlite3.connect(f'file:{p}?mode=ro', uri=True) if os.path.isfile(p) else None
        napr6, zz = napr6_iz_bazy(c)                                       # Z76-n31: napravleniya6=vkl — те же 6 направлений, что в выпуске
        r = razbor(c, rab, now, sost=sost, put_oshibok=x.oshibki, napr6=napr6, zz=zz)
    if x.json:
        print(json.dumps(r, ensure_ascii=False, default=str, indent=1))
    else:
        print('\n'.join(stroki(r, x.podrobno)) or 'выпусков меньше двух — разбирать нечего')
    return 0


if __name__ == '__main__':
    sys.exit(main())
