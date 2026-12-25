#!/usr/bin/env python3
"""ПОВТОР ДНЯ ПО МЕТКАМ — § 8 плана журнала-будильника (T-20261223-zhurnal-budilnik).

Что делает: берёт снимки окон рабочих за сутки (rabochie.sqlite, только чтение), находит паузы окон ≥ 15 мин (метки), восстанавливает по снимкам
журнал задач (допущения ниже), гоняет через него настоящий шаг будильника `epizody.shag` в режиме ten минута за минутой и сопоставляет:
по каждой паузе — причина → сигнал нового будильника (вид, через сколько минут) → доставка (строка директору в ten-журнале; старые тревоги trevogi) →
решение (слово директору сессии в паузе) → ПРИНЯЛ (окно снова в ходе) или повтор в срок. Отдельными числами: пропуски, ложные, строк директору в час.

Допущения восстановления (журнала за 23.12 не было — рабочие ещё не писали `zadacha`):
  A1. Задача появилась в окне → НАЗНАЧЕНА+ПРИНЯЛ в ту же минуту; ушла из окна → ОСВОБОДИЛ.
  A2. Окно в ходе (zanyat) → рабочий пишет ХОД не реже раза в 5 мин (лучший случай: так и будет, когда рабочие начнут писать).
  A3. Окно ждёт ввода с открытым ❓ (zhdyot_s) → ЖДУ «директор».
  A4. Очередь задач не восстановить — вид «раздай» (свободное окно при непустой очереди) не считается; паузы окон без задачи — отдельной строкой.
  A5. Фон/ожидание (metki) берутся как есть (знание задним числом): они только подавляют сигнал, как в боевом коде.
  A6. События окна из sobytiya: sha → ХОД (промежуточный SHA; СДАЛ из снимков не отличить, поэтому приёмка/ЗАКРЫТ не воспроизводятся), vopros → ЖДУ «директор».
  A9. Окно «не видно» (ne_vidno, около четверти снимков суток) считается идущим: рабочий пишет ХОД, как при zanyat; --ne-vidno-prostoj — наоборот (худший случай).
  A8. Первое слово директора в сессию окна после вопроса (porucheniya) — его ответ на вопрос (otvet + otvet_vstavlen).
  A7. Вторая окно с той же Z в журнал не попадает (журнал держит одно окно на Z): такие паузы считаются отдельной строкой «вне воспроизведения».
Ничего не пишет в боевые файлы: снимки читаются из копии в только-чтении, журнал и база шага — во временной папке.

  python3 tools/direktor/ad2/povtor_dnya.py --den 2026-12-23 [--baza ~/.local/state/remlab/ad2/rabochie.sqlite] [--oshibki …tsv] [--obhod-log …log] [--vyvod отчёт.md]
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, 'db'), HERE]
import epizody as E  # noqa: E402
import rabochie as R  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402
import okna_imena  # noqa: E402

PUSTYE = ('zhdyot', 'pusto')          # окно ждёт ввода (с вопросом или без) / очищено
MIN_PAUZA = 15                        # метка директора: пауза окна от 15 мин
RAZRYV_MIN = 3                        # дыра между снимками дольше — состояние неизвестно, пауза рвётся
KORMLENIE_MIN = 5                     # A2: ХОД не реже раза в 5 мин, пока окно в ходе
DT = 'povtor-dnya'
VIDY_OKNA = ('ne_prinyal', 'bez_hoda', 'okno_ushlo', 'vopros')     # виды, что про паузу окна: только им нужна пауза в метках (приёмка, забыта, раздай — другое)
RX_Z = re.compile(r'Z\d+')


def t_(s):
    return R.dt(s)


def iso(d):
    return d.astimezone(timezone.utc).isoformat(timespec='seconds')


def minut(a, b):
    return int((a - b).total_seconds() // 60)


# ── паузы по снимкам ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def snimki_dnya(c, den):
    return c.execute('SELECT ts, mashina, panel, okno, sessiya, sostoyanie, zadacha, zhdyot_s FROM snimki WHERE ts >= ? AND ts < ? ORDER BY mashina, okno, panel, ts',
                     (den, (datetime.strptime(den, '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d'))).fetchall()


def fon_okna(c):
    """{(машина, сессия): (с, по | None)} — фон/ожидание из метки сессии."""
    out = {}
    for m, s, f, k, ozh in c.execute('SELECT mashina, sessiya, fon_ts, fon_konec_ts, ozhid FROM metki WHERE fon_ts IS NOT NULL'):
        out[(m, s)] = (t_(f), t_(k) if k and not (ozh and ozh != '{}' and t_(f) > t_(k)) else None)
    return out


def pauzy(c, den, min_=MIN_PAUZA, razryv=RAZRYV_MIN):
    """Паузы окон ≥ min_ мин по снимкам суток: подряд идущие снимки окна в «ждёт/пусто», дыра > razryv мин рвёт. → [dict]."""
    fon = fon_okna(c)
    out, tek = [], None

    def zakryt(posl):
        nonlocal tek
        if tek:
            tek['konec'] = posl
            tek['minut'] = minut(t_(posl), t_(tek['nachalo']))
            if tek['minut'] >= min_:
                f = fon.get((tek['mashina'], tek['sessiya']))
                tek['fon'] = bool(f and f[0] <= t_(tek['konec']) and (f[1] is None or f[1] >= t_(tek['nachalo'])))
                tek['sost'] = sorted(tek['sost'])
                out.append(tek)
        tek = None
    kl, posl = None, None
    for ts, m, panel, okno, sid, st, z, zs in snimki_dnya(c, den):
        k = (m, okno, panel)
        if k != kl:
            zakryt(posl)
            kl = k
        elif tek and minut(t_(ts), t_(posl)) > razryv:
            zakryt(posl)
        if st in PUSTYE:
            if not tek:
                tek = dict(mashina=m, okno=okno, nachalo=ts, konec=ts, sessiya=sid, zadacha=z if RX_Z.fullmatch(z or '') else None, sost={st}, vopros=bool(zs), clear=False, fon=False, minut=0)
            else:
                tek['sost'].add(st)
                tek['zadacha'] = tek['zadacha'] or (z if RX_Z.fullmatch(z or '') else None)
                tek['vopros'] = tek['vopros'] or bool(zs)
                tek['clear'] = tek['clear'] or (sid != tek['sessiya'])
        else:
            zakryt(posl)
        posl = ts
    zakryt(posl)
    return sorted(out, key=lambda p: (p['nachalo'], p['mashina'], p['okno']))


# ── восстановление журнала и прогон шага ────────────────────────────────────────────────────────────────────────────────────────────────

class Zhurnal:
    """Собирает журнал задач ПО СНИМКАМ (допущения A1–A3) через настоящую команду переходов."""

    def __init__(self, d, brief, ne_vidno_v_hode=True):
        self.v_hode = ('zanyat', 'ne_vidno') if ne_vidno_v_hode else ('zanyat',)       # A2/A9: окно, которого не видно, считаем идущим
        self.d, self.brief, self.n = d, brief, 0
        self.otkazy, self.vtoroe = [], []
        ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), d, datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.okno_z, self.zz, self.hod, self.zhdu = {}, {}, {}, set()

    def _id(self):
        self.n += 1
        return f'p{self.n}'

    def D(self, cmd, z, now, **kw):
        zs = ZZ.sostoyanie(self.d)[0]['z'].get(z)
        try:
            return ZZ.vypolnit(cmd, dict(Z=z, id=self._id(), dt=DT, ver=zs['ver'] if zs else 0, **kw), self.d, now)
        except ZZ.Otkaz as ex:                                                          # переход, которого журнал не допускает, — в счёт, не в падение
            self.otkazy.append((iso(now), cmd, z, str(ex)[:120]))
            return None

    def rab(self, cmd, z, now, **kw):
        W = self.zz[z]
        try:
            return ZZ.vypolnit(cmd, dict(Z=z, nz=W['nz'], poruchenie=W['poruchenie'], kto='повтор', id=self._id(), **kw), self.d, now)
        except ZZ.Otkaz as ex:
            self.otkazy.append((iso(now), cmd, z, str(ex)[:120]))
            return None

    def sostoyanie(self, z):
        return (ZZ.sostoyanie(self.d)[0]['z'].get(z) or {}).get('status')

    def sobytie(self, now, okno, z, vid, znach):
        """A6: событие окна из таблицы sobytiya (то, что видел сборщик): sha → ХОД; vopros → ЖДУ директора (рабочий задал вопрос)."""
        if self.okno_z.get(okno) != z or self.sostoyanie(z) not in ('PRINYAL', 'HOD', 'ZHDU'):
            return
        if vid == 'sha' and znach:
            self.rab('hod', z, now)                                                    # промежуточный SHA — ход, не СДАЛ: СДАЛ из снимков не отличить
            self.hod[z] = now
            self.zhdu.discard(z)
        elif vid == 'vopros':
            self.rab('zhdu', z, now, kogo='директор', do=(now + timedelta(hours=1)).strftime('%Y-%m-%dT%H:%MZ'))
            self.zhdu.add(z)
            self.hod[z] = now

    def snimok(self, now, okno, st, z, zhdyot_s):
        z = z if RX_Z.fullmatch(z or '') else None
        prev = self.okno_z.get(okno)
        if prev and self.sostoyanie(prev) in ('ZAKRYT', 'OTMENENA'):                   # задача закрыта — окно свободно
            self.okno_z.pop(okno, None)
            self.zhdu.discard(prev)
            prev = None
        if prev and prev != z:                                                       # A1: задача ушла из окна
            if self.sostoyanie(prev) in ('NAZNACHENA', 'PRINYAL', 'HOD', 'ZHDU', 'STOP', 'SDAL'):
                self.D('osvobodil', prev, now, prover_do=(now + timedelta(hours=2)).strftime('%Y-%m-%dT%H:%MZ'))
            self.okno_z.pop(okno, None)
            self.zhdu.discard(prev)
            prev = None
        if not z:
            return
        if not prev:
            if z in self.okno_z.values():                                              # журнал держит одно окно на задачу: второе окно той же Z в журнал не попадает
                self.vtoroe.append((okno, iso(now)))
                return
            if self.sostoyanie(z) is None:
                self.D('novaya', z, now, tekst='восстановлено по снимкам')
            if self.sostoyanie(z) not in ('NOVAYA', 'OCHERED'):
                return
            o = self.D('naznacheno', z, now, okno=okno, brief=self.brief)
            self.zz[z] = dict(nz=o['nz'], poruchenie=o['poruchenie'])
            self.rab('prinyal', z, now, otpechatok=o['otpechatok'][:12])
            self.okno_z[okno] = z
            self.hod[z] = now
            return
        if zhdyot_s:                                                                   # A3
            if z not in self.zhdu and self.sostoyanie(z) in ('PRINYAL', 'HOD', 'ZHDU'):
                self.rab('zhdu', z, now, kogo='директор', do=(now + timedelta(hours=1)).strftime('%Y-%m-%dT%H:%MZ'))
                self.zhdu.add(z)
        elif st in self.v_hode and self.sostoyanie(z) in ('PRINYAL', 'HOD', 'ZHDU'):         # A2
            if z in self.zhdu or minut(now, self.hod[z]) >= KORMLENIE_MIN:
                self.rab('hod', z, now)
                self.hod[z] = now
                self.zhdu.discard(z)


def povtor(c_src, den, tmp, ne_vidno_v_hode=True):
    """Гонит шаг будильника по снимкам суток. → dict(epizody, strok, pauzy)."""
    os.makedirs(tmp, exist_ok=True)
    d = os.path.join(tmp, 'zz')
    brief = os.path.join(tmp, 'brief.md')
    open(brief, 'w', encoding='utf-8').write('[повтор] восстановленный бриф')
    ten_log = os.path.join(tmp, 'ten.jsonl')
    rab = R.otkryt(os.path.join(tmp, 'rabochie.sqlite'))
    E.zagruzit(rab)
    for t in ('metki', 'sessii'):                                                      # A5
        for r in c_src.execute(f'SELECT * FROM {t}').fetchall():
            rab.execute(f'INSERT OR REPLACE INTO {t} VALUES({",".join("?" * len(r))})', r)
    rab.commit()
    zh = Zhurnal(d, brief, ne_vidno_v_hode)
    po_ts = {}
    for r in snimki_dnya(c_src, den):
        po_ts.setdefault(r[0], []).append(r)
    sob = c_src.execute("SELECT uvideno, mashina, okno, zadacha, vid, znach FROM sobytiya WHERE uvideno >= ? AND uvideno < ? AND vid IN ('sha','vopros') ORDER BY uvideno",
                        (den, (datetime.strptime(den, '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d'))).fetchall()
    slova = {}
    for p in chitat_porucheniya(c_src, den):
        slova.setdefault((p['mashina'], p['sessiya']), []).append(t_(p['ts']))
    si = 0
    for ts in sorted(po_ts):
        now = t_(ts)
        for _ in range(len(sob)):
            if si >= len(sob) or t_(sob[si][0]) > now:
                break
            u, m_, o_, z_, v_, zn_ = sob[si]
            si += 1
            zh.sobytie(t_(u), f'{m_}/{o_}', z_, v_, zn_)
        for _, m, panel, okno, sid, st, z, zs in po_ts[ts]:
            rab.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (ts, m, panel, okno, sid, st, z, None, zs))
            rab.execute('INSERT OR REPLACE INTO mashiny VALUES(?,?,1,NULL)', (m, ts))
            if okna_imena.OKNO_RAB.fullmatch(okno or ''):
                zh.snimok(now, f'{m}/{okno}', st, z, zs)
        for ep in E.stroki_ep(rab, "WHERE sostoyanie='otkryt' AND vid='vopros'"):           # A8: первое слово директора в сессию окна после вопроса — его ответ
            sl = next((p for p in slova.get((ep['okno'].split('/')[0], ep['sessiya']), []) if t_(ep['start_ts']) < p <= now), None)
            if sl and ep['z']:
                if zh.D('otvet', ep['z'], sl, epizod=E.eid(ep['klyuch']), tekst='повтор дня: слово директора в окно'):
                    zh.D('otvet_vstavlen', ep['z'], sl, epizod=E.eid(ep['klyuch']), otvet_id=f'p{zh.n}')
        with rab:
            E.shag(rab, d, R.vedomost(rab), now, 'ten', ten_log=ten_log)
    eps = E.stroki_ep(rab, 'ORDER BY start_ts, klyuch')
    strok = [json.loads(x) for x in open(ten_log, encoding='utf-8')] if os.path.isfile(ten_log) else []
    rab.close()
    return dict(epizody=eps, strok=strok, otkazy=zh.otkazy, vtoroe=zh.vtoroe)


# ── сопоставление ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def pervyj_signal(strok):
    """{id эпизода: время первой строки директору}."""
    out = {}
    for s in strok:
        for e in s.get('epizody') or []:
            out.setdefault(e, s['ts'])
    return out


def bylo_idle(snim, okno, now, svezho=timedelta(minutes=3)):
    """Окно стояло (ждёт/пусто) в ближайшем снимке не позже now? Снимка нет за последние 3 мин — неизвестно (считаем «не стояло»: ложный)."""
    posl = None
    for ts, idle in snim.get(okno, []):
        if ts > now:
            break
        posl = (ts, idle)
    return bool(posl and now - posl[0] <= svezho and posl[1])


def snimki_okon(c, den):
    """{машина/окно: [(время, стоит?)]} по снимкам суток; несколько панелей окна — стоит, если все стоят."""
    tmp = {}
    for ts, m, panel, okno, sid, st, z, zs in snimki_dnya(c, den):
        d_ = tmp.setdefault(f'{m}/{okno}', {})
        t = t_(ts)
        d_[t] = d_.get(t, True) and st in PUSTYE
    return {k: sorted(v.items()) for k, v in tmp.items()}


def sopostavit(paus, eps, strok, trevogi, porucheniya, vtoroe=(), snim=None):
    """Каждой паузе — цепочка; эпизоды без паузы — ложные. → (цепочки, ложные)."""
    snim = snim or {}
    sig = pervyj_signal(strok)
    ispolz = set()
    cepochki = []
    for p in paus:
        okno = f"{p['mashina']}/{p['okno']}"
        kand = []
        for e in eps:
            ts = sig.get(E.eid(e['klyuch']))
            if e['okno'] == okno and ts and t_(p['nachalo']) <= t_(ts) <= t_(p['konec']) + timedelta(minutes=2):
                kand.append((t_(ts), e))
        kand.sort(key=lambda x: x[0])
        for _, e in kand:
            ispolz.add(e['klyuch'])
        sigl = None
        if kand:
            ts0, e0 = kand[0]
            sigl = dict(vid=e0['vid'], eid=E.eid(e0['klyuch']), ts=iso(ts0), zaderzhka=minut(ts0, t_(p['nachalo'])), vseh=len(kand))
        starye = [x for x in trevogi if x['okno_klyuch'] == okno and t_(p['nachalo']) <= t_(x['ts']) <= t_(p['konec']) + timedelta(minutes=2)]
        reshenie = next((x for x in porucheniya if x['sessiya'] == p['sessiya'] and x['mashina'] == p['mashina'] and t_(p['nachalo']) <= t_(x['ts']) <= t_(p['konec']) + timedelta(minutes=2)), None)
        if sigl:
            itog = 'сигнал есть' + (' — поздно (метка 15 мин)' if sigl['zaderzhka'] > MIN_PAUZA else '')
        elif p['fon']:
            itog = 'фон: молчит по правилу'
        elif not p['zadacha']:
            itog = 'окно без задачи (раздай: очередь не восстановить)'
        elif any(o == okno and t_(p['nachalo']) <= t_(ts) <= t_(p['konec']) for o, ts in vtoroe):
            itog = 'вторая окно той же Z: журнал держит одно окно на задачу (вне воспроизведения)'
        elif p['minut'] < E.POROG['vopros' if p['vopros'] else 'bez_hoda']:
            itog = f'короче порога ({E.POROG["vopros" if p["vopros"] else "bez_hoda"]} мин): по замыслу молчит'
        else:
            itog = 'ПРОПУСК'
        cepochki.append(dict(pauza=p, signal=sigl, starye=[dict(vid=x['vid'], porog=x['porog'], ts=x['ts']) for x in starye],
                             reshenie=reshenie['ts'] if reshenie else None, itog=itog))
    bez_pauzy = [e for e in eps if e['klyuch'] not in ispolz and sig.get(E.eid(e['klyuch'])) and e['okno'] and e['vid'] in VIDY_OKNA]
    lozhnye, korotkie = [], []
    for e in bez_pauzy:
        idle = bylo_idle(snim, e['okno'], t_(sig[E.eid(e['klyuch'])]))
        (korotkie if idle else lozhnye).append(dict(e, signal_ts=sig[E.eid(e['klyuch'])], idle=idle))
    return cepochki, lozhnye, korotkie


def chitat_trevogi(c, den):
    """Старые тревоги (trevogi): как их видел директор в тот день. Ключ тревоги несёт окно после «|»."""
    out = []
    for k, ts, vid, porog, obekt, rezh in c.execute("SELECT klyuch, ts, vid, porog, obekt, rezhim FROM trevogi WHERE ts >= ? AND ts < ?",
                                                    (den, (datetime.strptime(den, '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d'))):
        out.append(dict(klyuch=k, ts=ts, vid=vid, porog=porog, obekt=obekt, rezhim=rezh, okno_klyuch=_okno_iz(obekt, k)))
    return out


def _okno_iz(obekt, klyuch):
    for s in (obekt or '', klyuch or ''):
        m = re.search(r'(common|router|algor|pakardev)[/ :·]+(' + okna_imena.RAB + ')', s)
        if m:
            return f'{m[1]}/{m[2]}'
    return ''


def chitat_porucheniya(c, den):
    return [dict(mashina=m, sessiya=s, ts=t, vid=v, zadacha=z) for m, s, t, v, z in
            c.execute("SELECT mashina, sessiya, ts, vid, zadacha FROM porucheniya WHERE ts >= ? AND ts < ? ORDER BY ts",
                      (den, (datetime.strptime(den, '%Y-%m-%d') + timedelta(days=1)).strftime('%Y-%m-%d')))]


# ── метки директора: строки oshibki-direktora.tsv / obhod-direktora.log ─────────────────────────────────────────────────────────────────────

RX_DIAP = re.compile(r'(\d{1,2}):(\d{2})\s*[→\-–>]+\s*(\d{1,2}):(\d{2})')
RX_OKNO = re.compile('(' + okna_imena.RAB_V_TEKSTE + r')(?:\s*\((router|algor|common|pakardev)\))?', re.I)
RX_VID = re.compile(r'простой|не увидел|/clear|Z114|ждал|стоял', re.I)
RX_VID_METKI = re.compile(r'простой|окно|задерж', re.I)       # столбец «вид» таблицы ошибок: про простой окон (не «пуш», «правило», «неточно владельцу»)


def metki_oshibok(tsv, den):
    """Строки таблицы ошибок директора за сутки: dict(ts, vid, tekst, okno, mashina, ot, do). Время «ЧЧ:ММ→ЧЧ:ММ» в скобках — отрезок простоя."""
    out = []
    if not tsv or not os.path.isfile(tsv):
        return out
    for ln in open(tsv, encoding='utf-8'):
        f = ln.rstrip('\n').split('\t')
        if len(f) < 3 or not f[0].startswith(den) and not f[0].replace(' ', 'T').startswith(den):
            continue
        tekst = f[2]
        if not RX_VID_METKI.search(f[1]):
            continue
        d = RX_DIAP.search(tekst)
        o = RX_OKNO.search(tekst)
        out.append(dict(ts=f[0], vid=f[1], tekst=tekst[:240], okno=o[1].lower() if o else None, mashina=(o[2] or '').lower() if o else '',
                        ot=f'{int(d[1]):02d}:{d[2]}' if d else None, do=f'{int(d[3]):02d}:{d[4]}' if d else None))
    return out


def metki_loga(log, den, maks=60):
    """Строки обхода директора за сутки со словами «простой / не увидел / /clear / Z114»: (время UTC ЧЧ:ММ, начало текста)."""
    out = []
    if not log or not os.path.isfile(log):
        return out
    for ln in open(log, encoding='utf-8', errors='replace'):
        m = re.match(r'(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})', ln)
        if m and m[1] == den and RX_VID.search(ln):
            out.append(dict(vremya=m[2], tekst=ln[len(m[0]):].strip()[:220]))
    return out[:maks]


def pauzy_metki(m, paus):
    """Паузы, что пересекают отрезок метки директора (по окну, если оно разобрано, иначе — любые)."""
    if not m['ot']:
        return []
    ot, do = m['ot'], m['do']
    res = []
    for p in paus:
        a, b = p['nachalo'][11:16], p['konec'][11:16]
        if m['okno'] and p['okno'].lower() != m['okno']:
            continue
        if m['mashina'] and p['mashina'] != m['mashina']:
            continue
        if a <= do and b >= ot:
            res.append(p)
    return res


# ── отчёт ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def stroki_v_chas(strok):
    po = {}
    for s in strok:
        po[s['ts'][:13]] = po.get(s['ts'][:13], 0) + 1
    return po


def chisla(cepochki, lozhnye, korotkie, strok, eps):
    zad = [x for x in cepochki if x['pauza']['zadacha'] and not x['pauza']['fon']]
    propusk = [x for x in zad if x['itog'] == 'ПРОПУСК']
    drugie = {}
    for x in zad:
        if not x['signal'] and x['itog'] != 'ПРОПУСК':
            k_ = x['itog'].split(':')[0].split(' (')[0]
            drugie[k_] = drugie.get(k_, 0) + 1
    pozdno = [x for x in zad if x['signal'] and x['signal']['zaderzhka'] > MIN_PAUZA]
    poch = stroki_v_chas(strok)
    vid_e = {E.eid(e['klyuch']): e['vid'] for e in eps}
    okna_s = [x for x in strok if any(vid_e.get(i) in VIDY_OKNA for i in x['epizody'])]       # строка, что подняли эпизоды окон; прочие — приёмка, раздай, срок перепроверки
    poch_o = stroki_v_chas(okna_s)
    videli, pervye = set(), []                                                                 # строки, что принесли директору НОВЫЙ эпизод окна: остальное — 15-минутные повторы до квитанции
    for x in okna_s:
        novye = [i for i in x['epizody'] if vid_e.get(i) in VIDY_OKNA and i not in videli]
        videli.update(x['epizody'])
        if novye:
            pervye.append(x)
    poch_p = stroki_v_chas(pervye)
    zad_min = sorted(x['signal']['zaderzhka'] for x in zad if x['signal'])
    otpr = [e for e in eps if e['okno']]
    return dict(pauz=len(cepochki), s_zadachey=len(zad), fon=sum(1 for x in cepochki if x['pauza']['fon']), bez_zadachi=sum(1 for x in cepochki if not x['pauza']['zadacha'] and not x['pauza']['fon']),
                s_signalom=sum(1 for x in zad if x['signal']), propuskov=len(propusk), bez_signala_po_zamyslu=sorted(drugie.items()), pozdno=len(pozdno), lozhnyh=len(lozhnye), korotkih=len(korotkie), epizodov_okon=len(otpr),
                lozhnyh_dolya=(round(100 * len(lozhnye) / len(otpr)) if otpr else 0),
                strok_vsego=len(strok), strok_v_chas_max=max(poch.values(), default=0), strok_v_chas_sred=round(len(strok) / 24, 1),
                strok_pervye=len(pervye), strok_pervye_v_chas_max=max(poch_p.values(), default=0), strok_okna=len(okna_s), strok_okna_v_chas_max=max(poch_o.values(), default=0), strok_okna_v_chas_sred=round(len(okna_s) / 24, 1),
                strok_po_vidam=sorted({v: sum(1 for x in strok if any(vid_e.get(i) == v for i in x['epizody'])) for v in set(vid_e.values())}.items()),
                zaderzhka_mediana=zad_min[len(zad_min) // 2] if zad_min else None)


def kriterii(n):
    return dict(propuskov_0=n['propuskov'] == 0, lozhnyh_do_10=n['lozhnyh_dolya'] <= 10, strok_pervye_v_chas_do_4=n['strok_pervye_v_chas_max'] <= 4, strok_okna_v_chas_do_4=n['strok_okna_v_chas_max'] <= 4, strok_vsego_v_chas_do_4=n['strok_v_chas_max'] <= 4)


def otchet(den, paus, cepochki, lozhnye, korotkie, strok, eps, metki, log_metki, n):
    k = kriterii(n)
    L = [f'# Повтор дня {den} по меткам (§ 8) · режим ten · допущения A1–A9 — в шапке `tools/direktor/ad2/povtor_dnya.py`', '',
         f'**Числа.** Пауз окон ≥ {MIN_PAUZA} мин: {n["pauz"]} (с задачей, без фона: {n["s_zadachey"]}; фон: {n["fon"]}; без задачи: {n["bez_zadachi"]}).',
         f'- Пропуски (пауза с задачей в журнале, дольше порога вида, без сигнала): **{n["propuskov"]}** (критерий vkl: 0 — {"✔" if k["propuskov_0"] else "✘"}); с сигналом: {n["s_signalom"]}; без сигнала не по ошибке будильника: {n["bez_signala_po_zamyslu"]}',
         f'- Поздно (сигнал позже {MIN_PAUZA} мин от начала паузы): **{n["pozdno"]}** · медиана задержки: {n["zaderzhka_mediana"]} мин',
         f'- Ложные (сигнал, когда окно работало или снимка нет; без паузы вообще): **{n["lozhnyh"]}** из {n["epizodov_okon"]} эпизодов окон = {n["lozhnyh_dolya"]} %; ещё {n["korotkih"]} — по короткой паузе (окно стояло, но меньше {MIN_PAUZA} мин) (критерий ≤ 10 % — {"✔" if k["lozhnyh_do_10"] else "✘"})',
         f'- Строк с НОВЫМ эпизодом окна (первое сообщение о нём): {n["strok_pervye"]} за сутки; в час — максимум **{n["strok_pervye_v_chas_max"]}** (критерий ≤ 4 — {"✔" if k["strok_pervye_v_chas_do_4"] else "✘"}); в повторах директор квитанцией (zadacha kvit) гасит: в повторе дня квитанций нет, значит следующая строка — верхняя граница',
         f'- Строк директору от эпизодов окон ВМЕСТЕ с 15-минутными повторами без квитанций: {n["strok_okna"]} за сутки; в час — максимум **{n["strok_okna_v_chas_max"]}**, в среднем {n["strok_okna_v_chas_sred"]} (критерий ≤ 4 — {"✔" if k["strok_okna_v_chas_do_4"] else "✘"})',
         f'- Строк вообще (с приёмкой, раздай, сроком перепроверки): {n["strok_vsego"]}; в час — максимум **{n["strok_v_chas_max"]}**, в среднем {n["strok_v_chas_sred"]} (≤ 4 — {"✔" if k["strok_vsego_v_chas_do_4"] else "✘"}); по видам (строк с видом): {n["strok_po_vidam"]}', '']
    L += ['## Метки директора (oshibki-direktora.tsv)', '']
    for m in metki:
        pm = pauzy_metki(m, paus)
        L.append(f'- {m["ts"]} · {m["vid"]} · {m["tekst"]}')
        if m['ot']:
            L.append('  - ' + ('; '.join(f'{p["mashina"]}/{p["okno"]} {p["nachalo"][11:16]}–{p["konec"][11:16]} ({p["minut"]} мин, {p["zadacha"] or "без задачи"})' for p in pm) if pm else 'по снимкам такой паузы нет (или окно в метке не разобрано)'))
        else:
            L.append('  - отрезок времени в метке не указан — вручную')
    L += ['', f'## Строки обхода со словами «простой / не увидел / /clear / Z114» ({len(log_metki)})', '']
    L += [f'- {x["vremya"]} {x["tekst"]}' for x in log_metki] or ['- нет']
    L += ['', '## По каждой паузе: причина → сигнал → доставка → решение → ПРИНЯЛ', '']
    for x in cepochki:
        p = x['pauza']
        s = x['signal']
        L.append(f'- **{p["mashina"]}/{p["okno"]}** {p["nachalo"][11:16]}–{p["konec"][11:16]} ({p["minut"]} мин; {",".join(p["sost"])}; {p["zadacha"] or "без задачи"}'
                 f'{"; ❓ открыт" if p["vopros"] else ""}{"; /clear" if p["clear"] else ""}{"; фон" if p["fon"] else ""})')
        L.append(f'  - сигнал: {(s["vid"] + " " + s["ts"][11:16] + f" (+{s["zaderzhka"]} мин)") if s else "нет"} · старые тревоги: '
                 f'{", ".join(f"{t["vid"]}/{t["porog"]} {t["ts"][11:16]}" for t in x["starye"]) or "нет"} · решение: {(x["reshenie"] or "—")[11:16] if x["reshenie"] else "—"} · итог: {x["itog"]}')
    L += ['', '## Ложные эпизоды', '']
    L += [f'- {e["vid"]} {e["okno"]} {e["z"] or ""} (сигнал {e["signal_ts"][11:16]}): {e["tekst"][:160]}' for e in lozhnye] or ['- нет']
    L += ['', f'## Сигналы по короткой паузе (окно стояло, но меньше {MIN_PAUZA} мин на момент проверки; не ложные)', '']
    L += [f'- {e["vid"]} {e["okno"]} {e["z"] or ""} (сигнал {e["signal_ts"][11:16]}): {e["tekst"][:120]}' for e in korotkie[:40]] or ['- нет']
    L += [f'- … ещё {len(korotkie) - 40}'] if len(korotkie) > 40 else []
    return '\n'.join(L) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--den', required=True)
    ap.add_argument('--baza', default=os.path.expanduser(R.PUT))
    ap.add_argument('--oshibki', default=os.path.expanduser('~/.local/share/remlab/oshibki-direktora.tsv'))
    ap.add_argument('--obhod-log', default=os.path.expanduser('~/.local/state/remlab/obhod-direktora.log'))
    ap.add_argument('--vyvod')
    ap.add_argument('--porog', action='append', default=[], metavar='ВИД=МИН', help='что-если: другой порог вида (например vopros=10); только в этом запуске, боевые пороги не меняются')
    ap.add_argument('--ne-vidno-prostoj', action='store_true', help='A9 наоборот: окно «не видно» считать простоем, ХОД не писать (худший случай)')
    ap.add_argument('--tmp')
    a = ap.parse_args(argv)
    for p_ in a.porog:
        v_, _, m_ = p_.partition('=')
        if v_ not in E.POROG or not m_.isdigit():
            ap.error(f'--porog {p_}: ждём ВИД=МИН, вид из {sorted(E.POROG)}')
        E.POROG[v_] = int(m_)
    src = sqlite3.connect(f'file:{a.baza}?mode=ro', uri=True)
    tmp = a.tmp or tempfile.mkdtemp(prefix='povtor-dnya-')
    os.makedirs(tmp, exist_ok=True)
    try:
        paus = pauzy(src, a.den)
        itog = povtor(src, a.den, tmp, not a.ne_vidno_prostoj)
        cep, loz, kor = sopostavit(paus, itog['epizody'], itog['strok'], chitat_trevogi(src, a.den), chitat_porucheniya(src, a.den), itog['vtoroe'], snimki_okon(src, a.den))
        n = chisla(cep, loz, kor, itog['strok'], itog['epizody'])
        txt = otchet(a.den, paus, cep, loz, kor, itog['strok'], itog['epizody'], metki_oshibok(a.oshibki, a.den), metki_loga(a.obhod_log, a.den), n)
    finally:
        src.close()
        if not a.tmp:
            shutil.rmtree(tmp, ignore_errors=True)       # временная папка этого запуска (создана выше) — не боевые файлы
    if a.vyvod:
        open(a.vyvod, 'w', encoding='utf-8').write(txt)
        open(os.path.splitext(a.vyvod)[0] + '.json', 'w', encoding='utf-8').write(json.dumps(dict(chisla=n, kriterii=kriterii(n)), ensure_ascii=False, indent=1))
    print(txt)
    return 0


if __name__ == '__main__':
    sys.exit(main())
