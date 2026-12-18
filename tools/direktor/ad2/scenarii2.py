#!/usr/bin/env python3
"""AD2 · ОСТАВШИЕСЯ СЦЕНАРИИ E05, E06, E07, E10, E12, E19 на копии теневой базы (T-20261217-ai-director-2 §2 п. 1; 12-ACCEPTANCE).

  gotovnost   готовность состава по комплекту: принято (pass, accepted) / всего; средний прогресс — принятая = 100, остальные —
              последний замер; «готово» в реестре (reported) приёмкой не считается. Состав задаётся явно, его хеш — база сравнения.
  reestr_istochnik  реестр: недоступно / повреждено / пусто / есть N (E05).
  prinyat_zadachu   задача через review → artifact → store.complete (pass) → accepted (как integration15).
"""
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import d_repeticiya as rep  # noqa: E402
import dispatcher as d  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import razbor as rz  # noqa: E402
import store as s  # noqa: E402
from scenarii import aktivirovat  # noqa: E402

VERSIYA = re.compile(r'(?<![\w.])v(1\d)(\+\d+)?(?![\w])')


def prinyat_zadachu(c, t, task, dokazatelstvo='стенд: проверка по критерию'):
    st, ver, crit = c.execute('SELECT t.state,t.version,r.criteria FROM tasks t JOIN revisions r ON r.task=t.id AND r.rev=t.rev WHERE t.id=?',
                              (task,)).fetchone()
    for nxt in {'legacy': ('ready', 'running', 'review'), 'inbox': ('ready', 'running', 'review'), 'ready': ('running', 'review'),
                'running': ('review',), 'review': ()}[st]:
        s.move(c, task, ver, nxt)
        ver += 1
    rev = c.execute('SELECT rev FROM tasks WHERE id=?', (task,)).fetchone()[0]
    art = f'art-{task}-{ver}'
    c.execute('INSERT INTO artifacts VALUES(?,?,?,NULL,?,?,?)', (art, task, rev, s.sha(art), 'stend', art))
    return s.complete(c, t, task, ver, art, crit, dokazatelstvo)


def gotovnost(c, sostav):
    prin, pr = 0, []
    for z in sostav:
        st = c.execute('SELECT state FROM tasks WHERE id=?', (z,)).fetchone()[0]
        if st == 'accepted':
            prin += 1
            pr.append(100)
        else:
            v = c.execute("SELECT value FROM observations WHERE task=? AND metric='progress_pct' AND status='measured' ORDER BY rowid DESC LIMIT 1",
                          (z,)).fetchone()
            pr.append(int(v[0]) if v else None)
    izm = [x for x in pr if x is not None]
    return dict(baza=s.sha(s.encode(sorted(sostav)))[:12], prinyato=f'{prin}/{len(sostav)}',
                srednij=round(sum(izm) / len(izm), 1) if len(izm) == len(sostav) and sostav else None,
                gotovo_100=prin == len(sostav) and bool(sostav))


def reestr_istochnik(path):
    if not os.path.isfile(path):
        return 'nedostupno', None
    n = 0
    try:
        for line in open(path, encoding='utf-8'):
            if not line.strip() or line.startswith('#'):
                continue
            z, _, _, pr, _, _, _ = line.rstrip('\n').split('\t')
            if not re.fullmatch(r'Z\d+', z) or not 0 <= int(pr) <= 100:
                raise ValueError(z)
            n += 1
    except ValueError as e:
        return 'povrezhdeno', str(e)[:80]
    return ('pusto', 0) if n == 0 else ('est', n)


def e05(db, papka):
    papka = Path(papka)
    papka.mkdir(parents=True, exist_ok=True)
    (papka / 'pusto.tsv').write_text('# только шапка\n', encoding='utf-8')
    (papka / 'slomano.tsv').write_text('Z1\tраздел\tсуть\tсто\tкто\t1\t-\n', encoding='utf-8')
    sluchai = {k: reestr_istochnik(str(papka / f)) for k, f in (('pusto', 'pusto.tsv'), ('slomano', 'slomano.tsv'), ('net', 'net.tsv'))}
    t = aktivirovat(db, 'stend-e05')
    with s.tx(db) as c:
        tri = [z for (z,) in c.execute("SELECT id FROM tasks WHERE state IN ('ready','inbox') ORDER BY id LIMIT 3")]
        do = gotovnost(c, tri)
        for z in tri:
            prinyat_zadachu(c, t, z)
        posle = gotovnost(c, tri)
        legacy100 = [z for (z, r) in c.execute("SELECT l.ref,l.raw FROM legacy l WHERE l.source='D03' AND l.ref GLOB 'Z*'")
                     if r.split('\t')[3] == '100'][:3]
        rep100 = gotovnost(c, legacy100)
    ok = (sluchai['pusto'][0], sluchai['slomano'][0], sluchai['net'][0]) == ('pusto', 'povrezhdeno', 'nedostupno') and \
        not do['gotovo_100'] and posle['gotovo_100'] and not rep100['gotovo_100']
    return dict(sluchai=sluchai, tri_zadachi=tri, do=do, posle_priyomki=posle, reported_100_bez_priyomki=rep100, prohod=ok)


def e06(db, koren_pustoj, koren_est=None):
    with s.tx(db, True) as c:
        raw = c.execute("SELECT raw FROM legacy WHERE source='D03' AND ref='Z48' ORDER BY rowid DESC LIMIT 1").fetchone()
        gde = raw[0].split('\t')[6] if raw else 'T-20261216-k5-100'
        do = dict(c.execute("SELECT 'op',count(*) FROM operations UNION ALL SELECT 'as',count(*) FROM assignments").fetchall())

    def ne_otvechaet(*a, **k):
        raise TimeoutError('ssh')
    st = [nab.hod_istochnik(gde, koren=koren_est), nab.hod_istochnik(gde, koren=koren_pustoj), nab.hod_istochnik(gde, host='uzel', run=ne_otvechaet)]
    with s.tx(db, True) as c:
        posle = dict(c.execute("SELECT 'op',count(*) FROM operations UNION ALL SELECT 'as',count(*) FROM assignments").fetchall())
    ok = [x['status'] for x in st] == ['najden', 'net_fayla', 'uzel_nedostupen'] and do == posle
    return dict(gde_Z48=gde, statusy=[x['status'] for x in st], put=st[0]['put'], povtornyh_vydach=0 if do == posle else 'ЕСТЬ', prohod=ok)


def e07(db):
    t = aktivirovat(db, 'stend-e07')
    with s.tx(db) as c:
        a, b, tret = [z for (z,) in c.execute("SELECT id FROM tasks WHERE state='ready' ORDER BY id LIMIT 3")]
        for z, v in ((a, 10), (b, 90), (tret, 30)):
            rev = c.execute('SELECT rev FROM tasks WHERE id=?', (z,)).fetchone()[0]
            c.execute("INSERT INTO observations VALUES(?,?,?,NULL,'progress_pct',?,'measured','stend','0')", (f'e07/{z}', z, rev, str(v)))
        s1 = gotovnost(c, [a, b])
        prinyat_zadachu(c, t, b)
        s2 = gotovnost(c, [a, b])
        s3 = gotovnost(c, [a, b, tret])
    ok = (s1['prinyato'], s1['srednij'], s2['prinyato'], s2['srednij']) == ('0/2', 50.0, '1/2', 55.0) and s3['baza'] != s2['baza']
    return dict(do=s1, posle=s2, s_tretej=s3, prohod=ok)


def e10(db):
    t = aktivirovat(db, 'stend-e10')
    d.TARGET = 'tg-stend/1'
    at = lambda hhmm: datetime.fromisoformat(f'2026-12-18T{hhmm}:00+00:00')  # noqa: E731
    with s.tx(db) as c:
        a, b = [z for (z,) in c.execute("SELECT id FROM tasks WHERE state='ready' ORDER BY id LIMIT 2")]
        va = prinyat_zadachu(c, t, a)
        d.observe(c, t, at('09:02'), 'timer', {k: 'stend' for k in d.SOURCES})
        s1 = d.release(c, t, at('09:03'), freeze=rep.freezer('S1', at('09:03')))
        d.claim_report(c, t, s1, at('09:03'))
        vb = prinyat_zadachu(c, t, b)                                  # B принята до квитанции S1
    with s.tx(db) as c:
        for _ in range(2):
            d.receipt(c, s1, d.TARGET, '8001')
        d.observe(c, t, at('09:17'), 'timer', {k: 'stend' for k in d.SOURCES})
        s2 = d.release(c, t, at('09:18'), freeze=rep.freezer('S2', at('09:18')))
        sost = lambda r: [v for (v,) in c.execute('SELECT completion FROM report_items WHERE report=?', (r,))]  # noqa: E731
        st1, st2 = sost(s1), sost(s2)
        podtv = c.execute("SELECT count(*) FROM history WHERE kind='delivered' AND subject=?", (s1,)).fetchone()[0]
    ok = st1 == [va] and st2 == [vb] and podtv == 1
    return dict(S1=[a] if st1 == [va] else st1, S2=[b] if st2 == [vb] else st2, s1_podtverzhdeno_raz=podtv, prohod=ok)


def e12(db):
    now = datetime(2026, 12, 18, 23, 4, tzinfo=timezone.utc)          # ночной слот
    vypusti = threading.Event()
    vremya = {}

    def medlennyj_uzel():
        vypusti.wait(timeout=10)
        vremya['uzel'] = time.monotonic()
        return {'algor': None, 'pakardev': ['рабочий p1']}
    res = {}
    th = threading.Thread(target=lambda: res.setdefault('cikl', nab.sobrat(db, now, okna=medlennyj_uzel, clore=False)))
    th.start()
    time.sleep(0.3)
    with s.tx(db) as c:
        key = rz.prinyat(c, 'nezavisimyj', 'stend:e12', 'tg-remlab', 'vladelec', 9000001, 'text', now.isoformat())
    vremya['vhod'] = time.monotonic()
    vypusti.set()
    th.join(timeout=30)
    povtor = nab.sobrat(db, now.replace(minute=6), okna={'algor': None, 'pakardev': []}, clore=False)   # сторож в том же слоте
    with s.tx(db, True) as c:
        seq_vhod = c.execute("SELECT seq FROM history WHERE kind='received' AND subject=?", (key,)).fetchone()[0]
        seq_cikl = c.execute("SELECT seq FROM history WHERE kind='cycle.result' AND subject=?", (res['cikl']['cycle'],)).fetchone()[0]
        ciklov = c.execute('SELECT count(*) FROM cycles WHERE slot_utc=?', (res['cikl']['cycle'].split('/', 1)[1],)).fetchone()[0]
    f = res['cikl']['facts']
    poyasneno = all(v.strip() for v in f.values()) and f['workers'].startswith('missing:')
    ok = vremya['vhod'] < vremya['uzel'] and seq_vhod < seq_cikl and ciklov == 1 and not povtor['novyj'] and poyasneno
    return dict(vhod_do_uzla=vremya['vhod'] < vremya['uzel'], seq=[seq_vhod, seq_cikl], ciklov_v_slote=ciklov, istochniki=f, prohod=ok)


def versii(teksty):
    """{источник: [версии промпта]} — упоминания vNN(+N) рядом со словами о промпте/живом/основном."""
    out = {}
    for src, t in teksty.items():
        for line in t.splitlines():
            if re.search(r'промпт|живой|живом|основн|prompt', line, re.I):
                for m in VERSIYA.finditer(line):
                    out.setdefault(src, set()).add('v' + m[1] + (m[2] or ''))
    return {k: sorted(v) for k, v in out.items()}


def e19(db, project_state, zhivoy_fn):
    with s.tx(db, True) as c:
        teksty = {src: '\n'.join(r for (r,) in c.execute('SELECT raw FROM legacy WHERE source=? ORDER BY rowid', (src,)))
                  for src in ('D03', 'D06', 'D08')}
    teksty['project-state.md'] = Path(project_state).read_text(encoding='utf-8') if os.path.isfile(project_state) else ''
    zayavki = versii(teksty)
    raznye = sorted({v for vs in zayavki.values() for v in vs})
    skryto = dict(status='konflikt' if len(raznye) > 1 else ('odna' if raznye else 'net'), versii=raznye, prod=None)
    snap, sha = zhivoy_fn()
    # версия — из реестра активных промптов ВНУТРИ снимка (AKTIVNYE.json); имя папки — только запасной путь:
    # 18.12 снимок назван по коммиту (20261218-0259-19eea4c37), и E19 по имени папки провалился
    akt = Path(snap, 'tools', 'floorplan', 'prompty', 'AKTIVNYE.json')
    versiya, istochnik = None, None
    if akt.is_file():
        o = json.loads(akt.read_text(encoding='utf-8')).get('opus') or {}
        versiya, istochnik = o.get('versiya'), f'AKTIVNYE.json opus sha256={str(o.get("sha256"))[:12]}'
    if not versiya:
        m = re.search(r'prompt-[a-z]+-(v\d+)', snap)
        versiya, istochnik = (m[1], 'имя папки снимка') if m else (None, None)
    otkryto = dict(status='podtverzhdeno' if versiya else 'ne_ustanovleno', sreda='/try (воркер pakardev, снимок ZHIVOY)',
                   versiya=versiya, istochnik=istochnik, ssylka=f'{snap} sha256(SHA256SUMS)={sha[:12]}')
    ok = skryto['status'] == 'konflikt' and skryto['prod'] is None and otkryto['status'] == 'podtverzhdeno'
    return dict(zayavki=zayavki, bez_konfiguracii=skryto, s_konfiguraciej=otkryto, prohod=ok)


def zhivoy_iz_repo():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'ops'))
    import zhivoy
    return zhivoy.verify(files=False)        # только чтение: путь снимка и sha256 его SHA256SUMS (сверка указателя)
