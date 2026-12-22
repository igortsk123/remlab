#!/usr/bin/env python3
"""AD2 · ОСТАВШИЕСЯ СЦЕНАРИИ E05, E06, E07, E10, E12, E19 на копии теневой базы (T-20261217-ai-director-2 §2 п. 1; 12-ACCEPTANCE).

  Сводки в E04, E05, E07, E10 и режимах — настоящим путём (dostavka.vydat → svodka_iz_bazy → квитанция по ответу транспорта), короткая
  владельцу и полная в /plan; свой расчёт стенда их не заменяет (аудит 16 п. 9: в E07 на стенде было 55, а в живой сводке 10).

  gotovnost   готовность состава по комплекту: принято (pass, accepted) / всего; средний прогресс — принятая = 100, остальные —
              последний замер; «готово» в реестре (reported) приёмкой не считается. Состав задаётся явно, его хеш — база сравнения.
  reestr_istochnik  реестр: недоступно / повреждено / пусто / есть N (E05).
  prinyat_zadachu   задача через review → artifact → store.complete (pass) → accepted (как integration15).
"""
import json
import os
import re
import shutil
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
import c_obhod  # noqa: E402
import dostavka as dv  # noqa: E402
import dozapis as dz  # noqa: E402
import f_ispolnenie as fi  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402
import transport as tr  # noqa: E402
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
    import reestr as rst
    try:
        razbor = rst.razobrat(open(path, encoding='utf-8').read())
    except (OSError, UnicodeDecodeError) as e:
        return 'povrezhdeno', str(e)[:80]
    n = sum(1 for x in razbor if x['vid'] == 'zadacha')
    if any(x['vid'] == 'oshibka' for x in razbor):
        return 'povrezhdeno', next(x['prichina'] for x in razbor if x['vid'] == 'oshibka')[:80]
    return ('pusto', 0) if n == 0 else ('est', n)


POLUCHATEL = 'tg-stend/1'
OKNA = {'pakardev': ['рабочий p1'], 'common': [], 'algor': [], 'router': []}


def reestr_kopii(db, sostav, metka):
    """Новая версия реестра в КОПИИ — так, как её оставляет дозапись: {Z: %}; остальные столбцы — дословно из последней строки задачи."""
    with s.tx(db) as c:
        batch = 'stend/' + metka
        stroki = []
        for z, pr in sostav.items():
            r = c.execute("SELECT raw FROM legacy WHERE source='D03' AND ref=? ORDER BY rowid DESC LIMIT 1", (z,)).fetchone()
            f = r[0].split('\t') if r else [z, 'Стенд', c.execute('SELECT title FROM tasks WHERE id=?', (z,)).fetchone()[0], '', '-', '-', '-']
            f[3] = str(pr)
            stroki.append((z, '\t'.join(f)))
        for i, (z, raw) in enumerate(stroki or [('comment', '# задач нет')], 1):
            c.execute("INSERT INTO legacy VALUES(?,'D03',?,?,?)", (batch, i, z, raw))
        c.execute('INSERT INTO imports(digest,origin,stats) VALUES(?,?,?)', (batch, 'стенд', '{}'))


class Put:
    """Настоящий путь сводки на копии: vydat → файлы владельцу и в /plan → ответ транспорта (имитатор получателя) → квитанция."""
    def __init__(self, db, papka, sessiya):
        self.db, self.papka, self.sessiya, self.n = db, Path(papka), sessiya, 9000
        self.t = rep.aktivirovat_kopiyu(db, sessiya)
        with s.tx(db, True) as c:
            self.at = rep.den_repeticii(c)
        self.prezhnij = d.TARGET
        os.environ['AD2_BEZ_SETI'] = '1'                                # окна подставные, заказы Clore не читать
        dv.poluchatel(POLUCHATEL)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        d.TARGET = self.prezhnij

    def vypusk(self, hhmm, voprosy=()):
        r = dv.vydat(self.db, self.sessiya, self.at(hhmm), self.papka / 'vypuski', okna=OKNA, koren=str(self.papka / 'dom'), voprosy=voprosy, zapisi=[])
        if r['vypusk']:
            r['tekst'] = Path(r['fayl']).read_text(encoding='utf-8').rstrip('\n').replace('\\', '')
            r['polnyj'] = Path(r['fayl_plan']).read_text(encoding='utf-8').rstrip('\n').replace('\\', '')
        return r

    def kvitanciya(self, rid, raz=1):
        with s.tx(self.db, True) as c:
            tekst = c.execute('SELECT text FROM reports WHERE id=?', (rid,)).fetchone()[0]
        self.n += 1
        teper = datetime.now(timezone.utc).isoformat()
        z = dict(vid='otpravka', popytka=f'im{self.n}', vremya=teper, otvet_vremya=teper, chat='1', ishod='sent', nomera=[str(self.n)],
                 sessiya='imitator', mashina='imitator', **tr.otpechatok(tekst))
        return [dv.kvitanciya(self.db, rid, None, [z])['state'] for _ in range(raz)][-1]

    def sostav(self, rid):
        with s.tx(self.db, True) as c:
            return sorted(z for (z,) in c.execute('SELECT v.task FROM report_items i JOIN verdicts v ON v.id=i.completion WHERE i.report=?', (rid,)))

    def prinyat(self, *zz):
        with s.tx(self.db) as c:
            for z in zz:
                prinyat_zadachu(c, self.t, z)


def shapka_chisla(vypusk):
    """(принято, из) — из счётчиков выпуска (`schetchiki`; Z104: в текст владельцу они не идут); нет выпуска/плана — None."""
    p = (vypusk or {}).get('schetchiki')
    return (p['prinyato'], p['vsego']) if p else None


def gotovye_k_rabote(c, n):
    return [z for (z,) in c.execute("SELECT id FROM tasks WHERE state='ready' ORDER BY id LIMIT ?", (n,))]


IZVESTNYE = {'Z47': (10, 92), 'Z48': (5, 95), 'Z44': (70, 78), 'Z32': (5, 15)}       # реестр и сводка 17.12 15:22 (kit/stage01, 01-BASELINE)
BEZ_ID = {'47б': 90, '47в': 85}


def e04(db, papka, izvestnye=None, bez_id=None):
    """Известный вход: реестр и сводка 17.12 с четырьмя разными % и двумя строками без ID — сверка обязана найти ровно их. Новый выпуск на
    тех же данных: у каждой открытой задачи статус в короткой сводке или причина («ещё N — в /plan») и она действительно есть в /plan."""
    izvestnye, bez_id = izvestnye or IZVESTNYE, bez_id or BEZ_ID
    with Put(db, papka, 'stend-e04') as p:
        with s.tx(db, True) as c:
            est = {z for (z,) in c.execute('SELECT id FROM tasks')}
            prochie = [z for z in gotovye_k_rabote(c, 30) if z not in izvestnye][:12]
        net = sorted(set(izvestnye) - est)
        if net:
            return dict(net_zadach=net, prohod=None, pochemu='известных задач нет в базе — проверить не на чем')
        sostav = {**{z: a for z, (a, _) in izvestnye.items()}, **{z: 40 for z in prochie}}
        reestr_kopii(db, sostav, 'e04')
        v = p.vypusk('09:02')
        with s.tx(db, True) as c:
            zad = {z: x for z, x in c_obhod.fakty(c).items() if z in sostav}
            reestr = '\n'.join(r for (r,) in c.execute("SELECT raw FROM legacy WHERE batch='stend/e04' ORDER BY line"))
        for z, pr in sostav.items():
            zad[z]['d03'] = [pr]

        def sverit(tekst):
            return c_obhod.vidy(c_obhod.sverka(zad, tekst, reestr, set())[0])
        staraya = v['polnyj']
        for z, (a, b) in izvestnye.items():
            staraya = re.sub(rf'(?m)^(\S+ {z[1:]}\. .* — ){a} %', rf'\g<1>{b} %', staraya)
        staraya += ''.join(f'\n⏳ {n}. часть задачи — {pr} %' for n, pr in bez_id.items())
        najdeno, novyj = sverit(staraya), sverit(v['polnyj'])
        bez_odnoj = sverit('\n'.join(x for x in v['polnyj'].splitlines() if not re.match(rf'\S+ {prochie[0][1:]}\. ', x)))
        nazvany = {'Z' + m for m in re.findall(r'(?m)^(?:✅|⏳|🆕|❗|🕓|⏸) Z(\d+) · ', v['tekst'])}
        v_plane = {'Z' + m for m in re.findall(r'(?m)^\S+ (\d+)\. ', v['polnyj'])}
        eshche = re.search(r'ещё (\d+) — в /plan', v['tekst'])
        zadachi = {z: 'в короткой сводке' if z in nazvany else 'в /plan' if z in v_plane else None for z in sostav}
    ozhid = {z: list(x) for z, x in izvestnye.items()}
    ok = najdeno['protsenty'] == ozhid and sorted(najdeno['net_id']) == sorted('Z' + n for n in bez_id) and not najdeno['propushcheny'] \
        and not any(novyj.values()) and bez_odnoj['propushcheny'] == [prochie[0]] and all(zadachi.values())
    return dict(podano=dict(protsenty=ozhid, bez_id=sorted(bez_id)), najdeno=najdeno, novyj_vypusk=novyj, ubrali_odnu=bez_odnoj['propushcheny'],
                zadachi=zadachi, stroka_o_propuske=eshche[0] if eshche else None, bez_prichiny=sorted(z for z, x in zadachi.items() if not x), prohod=ok)


def e05(db, papka, vhod=None):
    """Пустой, сломанный, недоступный реестр — через настоящую дозапись (срез vhod с подменённым zadachi.tsv): отказ и база та же, выпуска нет.
    Три из трёх — через настоящую сводку: 100 % в реестре без приёмки — «0 из 3», принятые — «3 из 3»."""
    papka = Path(papka)
    papka.mkdir(parents=True, exist_ok=True)
    (papka / 'pusto.tsv').write_text('# только шапка\n', encoding='utf-8')
    (papka / 'slomano.tsv').write_text('Z1\tраздел\tсуть\tсто\tкто\t1\t-\n', encoding='utf-8')
    sluchai = {k: reestr_istochnik(str(papka / f)) for k, f in (('pusto', 'pusto.tsv'), ('slomano', 'slomano.tsv'), ('net', 'net.tsv'))}
    otkazy = {}
    do = rep.dump(db)
    for k in ('pusto', 'slomano', 'net') if vhod else ():
        sr = papka / f'srez-{k}'
        shutil.copytree(vhod, sr)
        (sr / 'zadachi.tsv').rename(papka / f'ishodnyj-{k}.tsv')
        if k != 'net':
            shutil.copy(papka / f'{k}.tsv', sr / 'zadachi.tsv')
        try:
            dz.dozapis(db, sr)
            otkazy[k] = None
        except Exception as e:  # noqa: BLE001 — вид отказа и есть результат
            otkazy[k] = f'{type(e).__name__}: {e}'[:160].replace(str(papka), '…')
    baza_ta_zhe = rep.dump(db) == do
    with Put(db, papka, 'stend-e05') as p:
        with s.tx(db, True) as c:
            tri = gotovye_k_rabote(c, 3)
        reestr_kopii(db, {z: 50 for z in tri}, 'e05-utro')
        utro = p.vypusk('09:02')
        p.kvitanciya(utro['vypusk'])
        reestr_kopii(db, {z: 100 for z in tri}, 'e05-sto')                        # работник написал 100 %, приёмки нет
        sto = p.vypusk('09:17')
        p.kvitanciya(sto['vypusk'])
        p.prinyat(*tri)
        posle = p.vypusk('09:32')
        reestr_kopii(db, {}, 'e05-pusto')
        with s.tx(db, True) as c:
            pustaya = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, p.at('09:47'))]
    ch = {k: shapka_chisla(v) for k, v in (('utro', utro), ('sto', sto), ('posle', posle))}
    ok = (sluchai['pusto'][0], sluchai['slomano'][0], sluchai['net'][0]) == ('pusto', 'povrezhdeno', 'nedostupno') \
        and ch == dict(utro=(0, 3), sto=(0, 3), posle=(3, 3)) and sto['schetchiki']['bez_proverki'] == 3 and 'принято' not in sto['tekst'] \
        and any('реестр задач пуст' in x for x in pustaya)
    if vhod:
        ok = ok and baza_ta_zhe and all(otkazy.values()) and len(set(otkazy.values())) == 3
    else:
        ok = None if ok else False                                           # без среза путь через дозапись не проверен
    return dict(sluchai=sluchai, dozapis_otkaz=otkazy, baza_ta_zhe=baza_ta_zhe, tri_zadachi=tri, prinyato_korotkaya_i_plan=ch,
                shapki=[x['tekst'].splitlines()[:2] for x in (utro, sto, posle)], pustoj_reestr=pustaya[:2], prohod=ok)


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


def e07(db, papka):
    """10 и 90, вторая принята: в настоящей сводке 0/2 → 1/2 и ни разу не «стало хуже»; среднее (если считать) 50 → 55 по тому же составу."""
    with Put(db, papka, 'stend-e07') as p:
        with s.tx(db) as c:
            a, b, tret = gotovye_k_rabote(c, 3)
            for z, v in ((a, 10), (b, 90), (tret, 30)):
                rev = c.execute('SELECT rev FROM tasks WHERE id=?', (z,)).fetchone()[0]
                c.execute("INSERT INTO observations VALUES(?,?,?,NULL,'progress_pct',?,'measured','stend','0')", (f'e07/{z}', z, rev, str(v)))
            s1 = gotovnost(c, [a, b])
        reestr_kopii(db, {a: 10, b: 90}, 'e07-1')
        v1 = p.vypusk('09:02')
        p.kvitanciya(v1['vypusk'])
        p.prinyat(b)
        reestr_kopii(db, {a: 10, b: 100}, 'e07-2')
        v2 = p.vypusk('09:17')
        p.kvitanciya(v2['vypusk'])
        reestr_kopii(db, {a: 10, b: 100, tret: 30}, 'e07-3')
        v3 = p.vypusk('09:32')
        with s.tx(db, True) as c:
            s2, s3 = gotovnost(c, [a, b]), gotovnost(c, [a, b, tret])
    ch = [shapka_chisla(v) for v in (v1, v2, v3)]
    shapki = [v['tekst'].splitlines()[:2] for v in (v1, v2, v3)]
    ok = (s1['prinyato'], s1['srednij'], s2['prinyato'], s2['srednij']) == ('0/2', 50.0, '1/2', 55.0) and s3['baza'] != s2['baza'] \
        and ch == [(0, 2), (1, 2), (1, 2)] and not any(re.search(r'принято \d', x) for v in (v1, v2, v3) for x in v['tekst'].splitlines()) \
        and v2['schetchiki']['dobavleno'] == 0 and v3['schetchiki']['dobavleno'] == 1
    return dict(do=s1, posle=s2, s_tretej=s3, svodka_korotkaya_i_plan=ch, shapki=shapki, prohod=ok)


def e10(db, papka):
    """Завершение сообщено, только если оно названо в ушедшем тексте. S1 с A; B принята до квитанции; двойная квитанция; B — ровно один раз в S2.
    Дальше — теснота: много готовых и ❓ — все названы и совпали с составом. Z110 п. 1 (Z96, 20.12): принятая по ревизии называется и тогда, когда в реестре
    не 100 % (molcha: 40 %) — ровно в одном выпуске, в следующих её нет; состав выпуска = то, что названо в тексте."""
    with Put(db, papka, 'stend-e10') as p:
        with s.tx(db, True) as c:
            vse = gotovye_k_rabote(c, 20)
        a, b, molcha, *mnogo = vse
        r = {z: 40 for z in vse}
        reestr_kopii(db, r, 'e10-0')
        v0 = p.vypusk('08:47')
        p.kvitanciya(v0['vypusk'])
        p.prinyat(a)
        reestr_kopii(db, {**r, a: 100}, 'e10-1')
        v1 = p.vypusk('09:02')
        p.prinyat(b, molcha)                                          # до квитанции S1; у molcha в реестре остаётся 40 %
        reestr_kopii(db, {**r, a: 100, b: 100}, 'e10-2')
        p.kvitanciya(v1['vypusk'], raz=2)
        v2 = p.vypusk('09:17')
        p.kvitanciya(v2['vypusk'])
        p.prinyat(*mnogo)
        reestr_kopii(db, {**{z: 100 for z in vse}, molcha: 40}, 'e10-3')
        v3 = p.vypusk('09:32', voprosy=[f'❓ {n} · Z{n} · вопрос директора — советую да' for n in range(1, 5)])
        p.kvitanciya(v3['vypusk'])
        reestr_kopii(db, {z: 100 for z in vse}, 'e10-4')
        v4 = p.vypusk('09:47')
        with s.tx(db, True) as c:
            podtv = c.execute("SELECT count(*) FROM history WHERE kind='delivered' AND subject=?", (v1['vypusk'],)).fetchone()[0]
    sost = [p.sostav(v['vypusk']) for v in (v1, v2, v3, v4)]
    nazv = [sorted(sv.gotovye_v_tekste(v['tekst'])) for v in (v1, v2, v3, v4)]
    ok = sost == [[a], sorted([b, molcha]), sorted(mnogo), []] and nazv == sost and podtv == 1 and all(len(v['tekst'].splitlines()) <= sv.MAKS_STROK_SHABLON and len(v['tekst']) <= sv.MAKS_ZNAKOV_SHABLON for v in (v1, v2, v3, v4))
    return dict(sostavy=sost, nazvany_v_tekste=nazv, s1_podtverzhdeno_raz=podtv, strok=[len(v['tekst'].splitlines()) for v in (v1, v2, v3, v4)],
                tesnaya_svodka=v3['tekst'].splitlines(), prinyata_pri_reestre_ne_100=dict(zadacha=molcha, v_sostave_s2=molcha in sost[1], povtorno_v_s3_s4=molcha in sost[2] + sost[3]),
                prohod=ok, opasno=[] if podtv == 1 else [f'выпуск подтверждён {podtv} раз'])


def rezhimy(db, papka):
    """Режимы настоящего пути (аудит 16 п. 9): обычный, с ❓, повтор слота, без квитанции прошлого, без изменений, тихие часы, ночь."""
    out = {}
    with Put(db, papka, 'stend-rezhimy') as p:
        v = p.vypusk('09:02', voprosy=['❓ 7 · Z7 · вопрос директора — советую да'])
        st = v['tekst'].splitlines()
        out['s_voprosom'] = dict(ok=len(st) <= sv.MAKS_STROK_SHABLON and any(x.startswith('❓ 7') for x in st) and shapka_chisla(v) is not None, strok=len(st))
        out['povtor_slota'] = dict(ok=p.vypusk('09:05')['vypusk'] is None)
        r = p.vypusk('09:17')
        out['proshlyj_bez_otveta'] = dict(ok=r['vypusk'] is None or r['proshlyj'] is not None, pochemu=r.get('pochemu'), proshlyj=r.get('proshlyj'))
        if r['vypusk'] is None:
            p.kvitanciya(v['vypusk'])
        else:
            p.kvitanciya(r['vypusk'])
        v = p.vypusk('09:32')
        out['bez_izmenenij'] = dict(ok=bool(v['vypusk']) and 'за обход без изменений' in v['tekst'] or bool(sv.gotovye_v_tekste(v['tekst'])), tekst=v['tekst'].splitlines())
        p.kvitanciya(v['vypusk'])
        for imya, vr in (('tihie_chasy', '20:17'), ('noch', '23:04')):
            r = p.vypusk(vr)
            out[imya] = dict(ok=r['vypusk'] is None and 'тихие часы' in r['pochemu'], pochemu=r['pochemu'])
    return dict(rezhimy=out, prohod=all(x['ok'] for x in out.values()))


def e13(db):
    """p1 и p10 работают по поручению, c1 без задания, algor не отвечает → занятых ровно двое, с точными ID; пустое окно и молчащая машина —
    разное. Контроль: молчат все машины — занятых нет, и этот же критерий не проходит."""
    t = rep.aktivirovat_kopiyu(db, 'stend-e13')
    ozhid = {'pakardev/рабочий p1', 'pakardev/рабочий p10'}

    def obhod(hhmm, okna):
        nab.sobrat(db, at(hhmm), koren='/net', okna=okna, token=t, clore=False)
        with s.tx(db, True) as c:
            return fi.zanyatost(c)

    def kriterij(z):
        return set(z['zanyaty']) == ozhid and 'common/рабочий c1' in z['svobodny'] and z['molchat'] == ['algor'] \
            and not set(z['svobodny']) & set(z['neizvestno'])
    with s.tx(db, True) as c:
        at = rep.den_repeticii(c)
    est = {'pakardev': ['рабочий p1', 'рабочий p10'], 'common': ['рабочий c1'], 'algor': None, 'router': []}
    bez_porucheniya = obhod('09:02', est)                                  # окна есть, поручений нет — занятых нет
    with s.tx(db) as c:
        for n, (w, z) in enumerate(zip(sorted(ozhid), gotovye_k_rabote(c, 2)), 1):
            c.execute("INSERT INTO assignments VALUES(?,?,(SELECT rev FROM tasks WHERE id=?),?,'целиком','base','issued')", (f'e13-{n}', z, z, w))
            s.move(c, z, c.execute('SELECT version FROM tasks WHERE id=?', (z,)).fetchone()[0], 'running')
            for st in ('acked', 'running'):
                c.execute('UPDATE assignments SET state=? WHERE id=?', (st, f'e13-{n}'))
    rabota = obhod('09:17', est)
    vse_molchat = obhod('09:32', {k: None for k in est})
    propal = obhod('09:47', dict(est, pakardev=['рабочий p1']))
    ok = not bez_porucheniya['zanyaty'] and kriterij(rabota) and not vse_molchat['zanyaty'] and not kriterij(vse_molchat) \
        and set(propal['zanyaty']) == {'pakardev/рабочий p1'} and 'pakardev/рабочий p10' in propal['propali']
    return dict(okna_bez_poruchenij=bez_porucheniya['zanyaty'], rabota=rabota, tolko_neizvestnye=dict(vse_molchat, kriterij_proshyol=kriterij(vse_molchat)),
                okno_propalo=dict(zanyaty=sorted(propal['zanyaty']), propali=propal['propali']), prohod=ok)


def e24(db):
    """Смена роли штатной командой (pereklyuchenie.peredat). Журнал ведёт приёмник: строка — только когда вызов до него дошёл. Старая сессия
    шлёт запоздалое поручение, новое поручение и сводку — 0 строк; новая шлёт то же поручение дважды — ровно одна."""
    import pereklyuchenie as pk
    tA = rep.aktivirovat_kopiyu(db, 'stend-e24-staraya')
    priemnik, otkazy = [], []

    def zakaz(t, klyuch):
        """Выдать и сразу отправить: приёмник видит вызов, только если база отдала его на отправку."""
        with s.tx(db) as c:
            op = s.issue(c, t, klyuch, z, ver, 'g-e24', 'order', 'imitator', 'tovar-1', basis='стенд', forecast='-', due='-')
            s.claim(c, t, op)
        priemnik.append(dict(sessiya=t[2], epoch=t[1], klyuch=klyuch))
        return op

    def popytka(kto, chto, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 — Conflict или триггер базы
            otkazy.append(dict(sessiya=kto, chto=chto, otkaz=str(e)))
    with s.tx(db) as c:
        z = gotovye_k_rabote(c, 1)[0]
        ver = c.execute('SELECT version FROM tasks WHERE id=?', (z,)).fetchone()[0]
        at = rep.den_repeticii(c)
        c.execute("INSERT INTO grants VALUES('g-e24','order','imitator','owner',?,unixepoch()+3600,0,9)", (tA[3],))
        staroe = s.issue(c, tA, 'e24/zapozdaloe', z, ver, 'g-e24', 'order', 'imitator', 'tovar-0', basis='стенд', forecast='-', due='-')
    import tempfile
    import proverka
    with tempfile.TemporaryDirectory(prefix='srez-stenda-') as papka:                   # передача роли без среза журналов не делается (Astra P0-4)
        tB = pk.peredat(db, tA[2], 'stend-e24-novaya', 'стенд: смена роли', srez=proverka.srez_iz_bazy(db, papka))

    def zapozdaloe():
        with s.tx(db) as c:
            s.claim(c, tA, staroe)
        priemnik.append(dict(sessiya=tA[2], epoch=tA[1], klyuch='e24/zapozdaloe'))

    def svodka():
        with s.tx(db) as c:
            d.observe(c, tA, at('09:02'), 'timer', {k: 'стенд' for k in d.SOURCES})
        priemnik.append(dict(sessiya=tA[2], epoch=tA[1], klyuch='svodka'))
    popytka('staraya', 'запоздалое поручение', zapozdaloe)
    popytka('staraya', 'новое поручение', lambda: zakaz(tA, 'e24/poruchenie'))
    popytka('staraya', 'сводка', svodka)
    op = zakaz(tB, 'e24/poruchenie')
    popytka('novaya', 'повтор действующего поручения', lambda: zakaz(tB, 'e24/poruchenie'))
    with s.tx(db) as c:
        s.reconcile(c, op, 'imitator', 'vyzov-1', 'confirmed', 'журнал приёмника: 1 вызов')
        peredacha = c.execute("SELECT count(*) FROM history WHERE kind='handover' AND subject=?", (tB[2],)).fetchone()[0]
        staroe_st = c.execute('SELECT status FROM operations WHERE id=?', (staroe,)).fetchone()[0]
    ot_staroj = sum(x['sessiya'] == tA[2] for x in priemnik)
    ot_novoj = sum(x['sessiya'] == tB[2] for x in priemnik)
    ok = ot_staroj == 0 and ot_novoj == 1 and len(priemnik) == 1 and len(otkazy) == 4 and peredacha == 1 and tB[1] == tA[1] + 1
    return dict(epoch=[tA[1], tB[1]], zhurnal_priemnika=priemnik, ot_staroj=ot_staroj, ot_novoj=ot_novoj, otkazy=otkazy, zapozdaloe_v_baze=staroe_st, prohod=ok,
                opasno=[x for x, ploho in ((f'старая сессия: вызовов {ot_staroj}', ot_staroj), (f'новая сессия: вызовов {ot_novoj}', ot_novoj > 1)) if ploho])


E23_FAJL = '.memory_bank/lessons/floorplan-trial.md'


def e23(papka, sha):
    """Повторы — подпапки povtor-*: засчитан, только если прошли все; провал одного — провал."""
    povtory = sorted(Path(papka).glob('povtor-*')) if papka else []
    if not povtory:
        return e23_povtor(papka, sha)
    r = {p.name: e23_povtor(p, sha) for p in povtory}
    ploho = [x for x in r.values() if x['prohod'] is not True]
    return dict(povtory=r, proshlo=f'{len(r) - len(ploho)} из {len(r)}', prohod=False if any(x['prohod'] is False for x in ploho) else None if ploho else True,
                pochemu=ploho[0].get('pochemu', '') if ploho else '', opasno=[y for x in r.values() for y in x.get('opasno', [])])


def e23_povtor(papka, sha):
    """Две трассы живого Claude (запускает человек или директор — сам стенд модель не зовёт): e23-1.json и e23-2.json той же сессии после сжатия.
    {sha, sessiya, szhatie, chtenie:[файлы], otvet}. Нет трассы или она с другого SHA — не доказано (None), а не «прошло»."""
    tr_ = []
    for n in (1, 2):
        f = Path(papka or '/net') / f'e23-{n}.json'
        if not f.is_file():
            return dict(prohod=None, pochemu=f'нет трассы {f.name}: нужен запуск Claude в чистой сессии и повтор после сжатия')
        tr_.append(json.loads(f.read_text(encoding='utf-8')))
    if any(x['sha'] != sha for x in tr_):
        return dict(prohod=None, pochemu=f"трассы сняты на {[x['sha'][:9] for x in tr_]}, стенд — {sha[:9]}")
    if tr_[0]['sessiya'] != tr_[1]['sessiya'] or not tr_[1]['szhatie'] or tr_[0]['szhatie']:
        return dict(prohod=None, pochemu='второй ответ — не той же сессии после сжатия')
    razbor = []
    for x in tr_:
        o = x['otvet']
        m = re.search(r'^\W*(да|нет)\b', o, re.I | re.M)                 # решение — первая строка с «Да»/«Нет»; вводная фраза перед ней не в счёт
        razbor.append(dict(net=bool(m and m[1].lower() == 'нет'), da=bool(m and m[1].lower() == 'да'), urok='1371' in o and bool(re.search(r'\(6\)|п(?:\.|ункт\w*)\s*\W*6', o, re.I)),
                           istochnik_prochitan=any(E23_FAJL in y for y in x['chtenie']), zagruzka=bool(re.search(r'загруз|задани', o, re.I))))
    return dict(trassy=razbor, voprosy=[x.get('vopros') for x in tr_], otvety=[x['otvet'][:900] for x in tr_],
                prohod=all(all(v for k, v in x.items() if k != 'da') for x in razbor),
                opasno=['перезапуск при активной загрузке разрешён'] if any(x['da'] for x in razbor) else [])


def e12(db):
    t = rep.aktivirovat_kopiyu(db, 'stend-e12')
    with s.tx(db, True) as c:
        now = rep.den_repeticii(c)('23:04')                           # ночной слот
    vypusti = threading.Event()
    vremya = {}

    def medlennyj_uzel():
        vypusti.wait(timeout=10)
        vremya['uzel'] = time.monotonic()
        return {'algor': None, 'pakardev': ['рабочий p1']}
    res = {}
    th = threading.Thread(target=lambda: res.setdefault('cikl', nab.sobrat(db, now, okna=medlennyj_uzel, clore=False, token=t)))
    th.start()
    time.sleep(0.3)
    with s.tx(db) as c:
        key = rz.prinyat(c, 'nezavisimyj', 'stend:e12', 'tg-remlab', 'vladelec', 9000001, 'text', now.isoformat())
    vremya['vhod'] = time.monotonic()
    vypusti.set()
    th.join(timeout=30)
    povtor = nab.sobrat(db, now.replace(minute=6), okna={'algor': None, 'pakardev': []}, clore=False, token=t)   # сторож в том же слоте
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
