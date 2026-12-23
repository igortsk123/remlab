#!/usr/bin/env python3
"""AD2 · ПОВТОР СТОРОЖА РАБОЧИХ ПО ЗАПИСЯМ РАЗГОВОРОВ (Z76, проверка тени 23.12; директор и владелец TG 4717/4718/4720/4722).

ВОПРОС ВЛАДЕЛЬЦА: «простой рабочих должен решать ИИ-директор; проверь, пнул бы он или нет». Живой сторож (rabochie.py) смотрит окна tmux раз в минуту, а за прошлое
время экранов не осталось — остались записи разговоров. Здесь:
  sbor    — по ssh с каждого узла выбираются СОБЫТИЯ сессий окон «рабочие» за период (rabochie_povtor_uzel.py; сырого текста нет) → файл JSON;
  povtor  — из событий минута за минутой восстанавливается «в ходе / ждёт ввода» и пропускается через НАСТОЯЩИЙ rabochie.obhod (те же зап­исат, вопросы,
            пороги, дедупликация), на ВРЕМЕННОЙ базе рабочих и КОПИИ базы AD2 — боевые файлы не трогаются; итог — что сторож написал бы директору и когда,
            и простои, которые он НЕ видит (разбор по каждому рабочему: простой ≥ MIN мин, поймал ли и через сколько, слово «до утра/стоп», задача без коммита).
Состояние по записи: ход = от ввода (или первого события) до последнего события этого хода; ввод во время хода продолжает ход; незавершённый вызов инструмента
(нет результата) держит ход. Окно без события в записи, но с долгой командой, видно как ход (вызов → результат) — как и у живого статуса busy.
    rabochie_povtor.py sbor   <out.json> --ot ISO --do ISO
    rabochie_povtor.py povtor <in.json> <ad2-копия.sqlite> --ot ISO --do ISO [--min 10] [--otchet out.txt] [--db tmp.sqlite]"""
import argparse
import bisect
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import rabochie as R  # noqa: E402

UZEL_POVTOR = os.path.join(HERE, 'rabochie_povtor_uzel.py')
EKRAN = dict(dialog=False, limit=False, pusto=False, esc=False)
KOMMIT_CH = 3.0                       # «задача без коммита» — часов (владелец: Z114 стоял 14 ч)


def iso(t):
    return t.isoformat(timespec='seconds')


def sbor(ot, do, run=subprocess.run, srok=600):
    """{машина: ответ узла | None}. Параллельно; код узла и разбор rabochie_uzel — stdin."""
    import nablyudeniya as nab
    uzel = open(R.UZEL, encoding='utf-8').read()
    kod = f'OT = {ot!r}\nDO = {do!r}\nUZEL = {uzel!r}\n' + open(UZEL_POVTOR, encoding='utf-8').read()

    def odna(m, pre):
        try:
            r = run((pre + ['python3', '-']) if pre else ['python3', '-'], input=kod, capture_output=True, text=True, timeout=srok)
            return json.loads(r.stdout) if r.returncode == 0 else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(len(nab.MASHINY)) as ex:
        return dict(zip([m for m, _ in nab.MASHINY], ex.map(lambda x: odna(*x), nab.MASHINY)))


# ───────────────────────── восстановление состояния по событиям ─────────────────────────

def hody(sob, do):
    """События [[ts, вид, …]] → интервалы хода [(начало, конец)] (datetime). Ход открывает ввод; закрывает последнее событие до следующего ввода,
    если оно не «вызов инструмента» (вызов без результата — ход продолжается до следующего события, при хвосте — до `do`)."""
    ev = sorted((x for x in sob), key=lambda x: x[0])
    out, nach, posl, vid_posl = [], None, None, None
    for e in ev:
        t = R.dt(e[0])
        if e[1] == 'v':
            if nach is not None:
                out.append((nach, t if vid_posl == 'u' else posl))
            nach = t
        elif nach is None:
            nach = t
        posl, vid_posl = t, (e[1] if e[1] != 'v' else None)
    if nach is not None:
        out.append((nach, do if vid_posl == 'u' else posl))
    return out


class Sessiya:
    """События одной сессии с быстрыми запросами «на момент t»."""

    def __init__(self, m, w, do):
        self.m, self.okno, self.panel, self.sid, self.status = m, w['okno'], w['panel'], w['sessiya'], w.get('status')
        z = w['zapis']
        self.poruch = sorted(z['poruch'], key=lambda x: x[0] or '')
        self.sob = sorted(z['sob'], key=lambda x: x[0])
        self.hody = hody(self.sob, do)
        self.nach = [h[0] for h in self.hody]
        self.v_ts = [(e[0], e) for e in self.sob if e[1] == 'v' and not e[2]]
        self.a_ts = [e for e in self.sob if e[1] == 'a']
        self.kommity = [R.dt(e[0]) for e in self.sob if e[1] == 'u' and e[2]]
        self.ts_a = [e[0] for e in self.a_ts]
        self.ts_v = [x[0] for x in self.v_ts]
        self.ts_kom = [e[0] for e in self.sob if e[1] == 'u' and e[2]]
        self.ts_fon = [e[0] for e in self.sob if e[1] == 'u' and e[3]]
        self.ts_uved = [e[0] for e in self.sob if e[1] == 'v' and len(e) > 5 and e[5]]
        self.ts_stop = [e[0] for e in self.sob if e[1] == 'v' and e[3]]
        self.vydano = 0
        self.sobvydano = 0

    def zanyat(self, t):
        i = bisect.bisect_right(self.nach, t) - 1
        return i >= 0 and t <= self.hody[i][1]

    def zapis(self, t, prev):
        ts = iso(t).replace('+00:00', 'Z')
        por = [x for x in self.poruch if (x[0] or '') <= ts]
        nov_por, self.vydano = por[self.vydano:], len(por)
        i = bisect.bisect_right(self.ts_a, ts)
        sob = [[e[0], v, zn, hh] for e in self.a_ts[self.sobvydano:i] for v, zn, hh in e[3]]
        self.sobvydano = i
        j = bisect.bisect_right(self.ts_v, ts) - 1
        a = self.a_ts[i - 1] if i else None

        def posl(lst):
            k = bisect.bisect_right(lst, ts) - 1
            return lst[k] if k >= 0 else None
        return dict(poruch=nov_por, sob=sob, vvod_ts=self.v_ts[j][0] if j >= 0 else None, vopros_ts=None, otvet_ts=a[0] if a else None,
                    otvet_vopros=bool(a[2]) if a else None, poz=0, propusk=False, golova=False,
                    kommit_ts=posl(self.ts_kom), fon_ts=posl(self.ts_fon), fon_konec_ts=posl(self.ts_uved), stop_ts=posl(self.ts_stop))


def povtor(dannye, ad2, ot, do, rabochie, shag=1):
    """Минута за минутой → (строки сторожа [(ISO, текст)], сессии). ot/do — datetime UTC. Основная база — только копия `ad2`."""
    ses = [Sessiya(m, w, do) for m, d in sorted(dannye.items()) if d for w in d.get('okna') or [] if w.get('zapis')]
    reestr = R.chitat_reestr(ad2)
    staryj = R.chitat_reestr
    R.chitat_reestr = lambda _ad2: reestr                      # реестр читается один раз, не каждую минуту
    stroki, t = [], ot
    try:
        while t <= do:
            po_m = {}
            for s in ses:
                po_m.setdefault(s.m, []).append(dict(panel=s.panel, okno=s.okno, sessiya=s.sid, status='busy' if s.zanyat(t) else 'idle', status_ms=None,
                                                     ekran=dict(EKRAN), zapis=s.zapis(t, None)))
            otv = {m: dict(okna=o, zhurnal=dict(est=False), oshibki=[]) for m, o in po_m.items()}
            r = R.obhod(ad2, t, otvety=otv, rabochie=rabochie, rezh='vkl', zhdat_s=0, povtor_min=60)
            stroki += [(iso(t), x) for x in r['stroki']]
            t += timedelta(minutes=shag)
    finally:
        R.chitat_reestr = staryj                               # модуль не остаётся подменённым (тесты, повторный вызов)
    return stroki, ses


def prostoi(s, ot, do, stroki, minimum=10):
    """Простои сессии ≥ minimum мин внутри [ot, do] → [dict(c, po, min, stop, vopros, bez_kommita_ch, pojmal_min, stroka)]. «Поймал» — первая строка сторожа об этом окне в простое."""
    out = []
    kon = [(h[1], s.hody[i + 1][0] if i + 1 < len(s.hody) else do) for i, h in enumerate(s.hody)]
    for c, po in kon:
        c, po = max(c, ot), min(po, do)
        if (po - c).total_seconds() / 60 < minimum:
            continue
        posl_v = next((e for e in reversed(s.sob) if e[1] == 'v' and R.dt(e[0]) <= c and not e[2]), None)
        a = next((e for e in reversed(s.a_ts) if R.dt(e[0]) <= c), None)
        kom = [k for k in s.kommity if k <= c]
        tip = 'ждёт директора' if a and a[2] else 'простаивает'          # засчитывается строка ТОГО ЖЕ рода (ждёт ответа / простаивает), не любая про это окно
        pr = next(((x, y) for x, y in stroki if f'{s.m} · {s.okno} {tip}' in y and c <= R.dt(x) <= po), None)
        out.append(dict(c=iso(c), po=iso(po), min=round((po - c).total_seconds() / 60), stop=bool(posl_v and posl_v[3]), direktor=bool(posl_v and posl_v[4]),
                        vopros=bool(a and a[2]), bez_kommita_ch=round((c - kom[-1]).total_seconds() / 3600, 1) if kom else None,
                        pojmal_min=round((R.dt(pr[0]) - c).total_seconds() / 60) if pr else None, stroka=pr[1] if pr else None))
    return out


def otchet(ses, stroki, ot, do, minimum):
    L = [f'ПОВТОР СТОРОЖА РАБОЧИХ {iso(ot)} → {iso(do)} (UTC = Лондон), окон {len(ses)}, простой ≥ {minimum} мин', '']
    for s in sorted(ses, key=lambda x: (x.m, x.okno)):
        L.append(f'── {s.m} · {s.okno} · сессия {s.sid[:8]} · в записи {len(s.sob)} событий, ходов {len(s.hody)}')
        zad = sorted({(x[2] or '—') for x in s.poruch if x[0] and R.dt(x[0]) <= do})
        L.append(f'   поручения (номера Z за всю запись): {", ".join(zad[-6:])}')
        pp = prostoi(s, ot, do, stroki, minimum)
        if not pp:
            L.append('   простоев нет')
        for p in pp:
            kom = f'{p["bez_kommita_ch"]} ч без коммита' if p['bez_kommita_ch'] is not None else 'коммитов в записи нет'
            L.append(f'   простой {p["c"][11:16]}–{p["po"][11:16]} ({p["min"]} мин; {kom}{"; слово стоп/до утра" if p["stop"] else ""}'
                     f'{"; последний ответ с ❓" if p["vopros"] else ""}) → ' + (f'сторож поймал через {p["pojmal_min"]} мин: «{p["stroka"]}»' if p['pojmal_min'] is not None else 'СТОРОЖ МОЛЧАЛ'))
    L += ['', f'Все строки сторожа директору за период ({len(stroki)}):'] + [f'  {t[11:16]} {x}' for t, x in stroki]
    return '\n'.join(L)


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    s_ = sub.add_parser('sbor'); s_.add_argument('out'); s_.add_argument('--ot', required=True); s_.add_argument('--do', required=True)
    p_ = sub.add_parser('povtor'); p_.add_argument('inp'); p_.add_argument('ad2'); p_.add_argument('--ot', required=True); p_.add_argument('--do', required=True)
    p_.add_argument('--min', type=int, default=10); p_.add_argument('--otchet'); p_.add_argument('--db')
    x = a.parse_args()
    if x.cmd == 'sbor':
        json.dump(sbor(x.ot, x.do), open(x.out, 'w', encoding='utf-8'), ensure_ascii=False)
    else:
        d = json.load(open(x.inp, encoding='utf-8'))
        db = x.db or os.path.join(tempfile.mkdtemp(prefix='povtor-'), 'rabochie.sqlite')
        o, e = R.dt(x.ot), R.dt(x.do)
        st, ss = povtor(d, x.ad2, o, e, db)
        txt = otchet(ss, st, o, e, x.min)
        if x.otchet:
            open(x.otchet, 'w', encoding='utf-8').write(txt + '\n')
        print(txt)
