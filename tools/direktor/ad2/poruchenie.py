#!/usr/bin/env python3
"""AD2 · ОДНА ЗАДАЧА ЦЕЛИКОМ под одним номером Zn (аудит 16 п. 8): слова владельца → поручение → «ПРИНЯЛ» рабочего → коммит →
проверка → приёмка → уведомление в сводке. Запускает ДИРЕКТОР, по шагу; сам модуль никому не пишет и окон не трогает.

  otkryt      слова владельца (номера) привязываются к Zn, у задачи появляется критерий приёмки (новая редакция), состояние ready.
  vydat       разрешение на ОДНУ выдачу (основание — слово владельца), назначение, бронь путей, операция «в пути». Печатает строку,
              которую директор отправляет рабочему. Бронь занята другим или уже есть живое назначение — отказ, ничего не записано.
              Z на входе (Z76 п. 5): первая строка брифа и строка рабочему — «[рабочий N машина] Z… · …» с номером этой задачи, иначе отказ (`proverit_poruchenie`).
  podtverdit  строка рабочего «ПРИНЯЛ <поручение> <отпечаток брифа>» в его hod.txt, написанная после выдачи, → квитанция, задача в работе.
              Строки нет — код 4, операция остаётся «в пути»: молчание рабочего подтверждением не считается.
  sdano       строка «СДАЛ <поручение> <SHA>» + сам коммит: потомок базы, изменены только забронированные пути → артефакт, на проверку.
  priyomka    тесты запускает этот код сам, в копии на сданном SHA: прошли — принято и бронь снята; нет — возврат, новая попытка.
              Принимает действующая сессия директора; рабочий сам себя не принимает.
  trassa      вся цепочка по связям базы и чего в ней не хватает (ничего не меняет).

Уведомление — обычная сводка (dostavka.py): принятая задача названа в тексте, когда в реестре у неё 100 %. Платного здесь нет: заказы —
f_ispolnenie.py на имитаторе. Время строк hod.txt — UTC, «ГГГГ-ММ-ДД ЧЧ:ММ …».

    python poruchenie.py otkryt     БАЗА Z96 --sessiya S --slova 5800,5801 --kriterii «…»
    python poruchenie.py vydat      БАЗА Z96 --sessiya S --rabochij «router/рабочий 1» --brief Ф --baza SHA --puti a,b --hod Ф --osnovanie «TG 5802»
    python poruchenie.py podtverdit БАЗА ПОРУЧЕНИЕ --sessiya S
    python poruchenie.py sdano      БАЗА ПОРУЧЕНИЕ --sessiya S --repo КОПИЯ
    python poruchenie.py priyomka   БАЗА ПОРУЧЕНИЕ --sessiya S --repo КОПИЯ --testy a,b --vyvod Ф
    python poruchenie.py trassa     БАЗА Z96
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402
import rabochie_uzel as U  # noqa: E402  (те же регулярки шапки, что у читателя записей рабочих: выдача и сторож понимают бриф одинаково)

DEJSTVIE = 'vydacha'


def proverit_poruchenie(tekst, z=None, *, novoe=True):
    """Z на входе выдачи (п. 5 плана Z76 «простой и проблемы суток», Astra: правка). Рабочий без номера задачи — окно, которого не видит ни сторож, ни реестр
    («нет Z» в 33 из 63 строк ночи 22→23.12). Разбор шапки — `rabochie_uzel.SHAPKA/SHAPKA_Z`, как у читателя записей.
    novoe=True — НОВОЕ поручение (бриф): первая непустая строка — «[рабочий N машина] Z… · фаза» (P-071), номер равен z (если задан); иначе Conflict.
    novoe=False — ввод в окно идущей задачи: слово директора без Z («[директор] …», продолжение прежней) и обычный ответ на ❓ проходят; а шапка НОВОГО брифа без Z — нет.
    Общего хука на tmux нет нарочно: он заблокировал бы ответы на ❓ и продолжение задачи; проверка стоит только там, где рождается поручение (`vydat`)."""
    pervaya = next((x for x in (tekst or '').lstrip('\ufeff').splitlines() if x.strip()), '')
    p = U.poruchenie(pervaya)
    brif = bool(p) and p[0] in ('brif', 'rol')                       # Z76-n31: «[директор → окно] Zn · …» с номером — тоже бриф; без номера и «[директор]» — слово директора
    if not novoe and not brif:
        return
    s.check(brif, 'бриф без шапки: первая строка должна быть «[рабочий N машина] Z… · фаза» (P-071)')
    mz = U.SHAPKA_Z.search(pervaya)
    s.check(mz, 'бриф без номера Z: первая строка должна быть «[рабочий N машина] Z… · фаза» (P-071) — задание без Z сторож и реестр не увидят')
    s.check(z is None or 'Z' + mz[2] == z, f'в шапке брифа Z{mz[2]}, а поручение выдаётся по {z}')


def token(c, sessiya):
    t = s.token(c)
    s.check(t[2] == sessiya, 'сессия не действующая — поручения только у действующего директора')
    s.auth(c, t)
    return t


def git(repo, *a):
    r = subprocess.run(['git', '-C', str(repo), *a], capture_output=True, text=True, timeout=60)
    s.check(r.returncode == 0, f'git {a[0]}: {r.stderr.strip()[-200:]}')
    return r.stdout.strip()


def otkryt(db, z, sessiya, slova, kriterii):
    """slova — номера сообщений владельца; уже записанные решения (clarify старой системы) остаются, задача — следующим пунктом."""
    s.check(slova and kriterii and kriterii.strip(), 'слова владельца и критерий обязательны')
    with s.tx(db) as c:
        token(c, sessiya)
        r = c.execute('SELECT state,version,rev,title FROM tasks WHERE id=?', (z,)).fetchone()
        s.check(r, f'{z} нет в базе — сначала реестр и обход')
        s.check(r[0] in ('legacy', 'inbox', 'ready'), f'{z} уже {r[0]}')
        for mid in slova:
            m = c.execute('SELECT id,bot FROM inbox i WHERE mid=? AND NOT EXISTS (SELECT 1 FROM inbox n WHERE n.bot=i.bot AND n.chat=i.chat '
                          'AND n.mid=i.mid AND n.rev>i.rev)', (mid,)).fetchall()
            m = [x for x in m if z in kandidaty(c, mid)] if len(m) > 1 else m
            s.check(len(m) == 1, f'сообщение {mid}: найдено {len(m)} — нужен ровно один вход')
            if c.execute('SELECT 1 FROM routing WHERE msg=? AND task=?', (m[0][0], z)).fetchone():
                continue
            n = c.execute('SELECT coalesce(max(item),0)+1 FROM routing WHERE msg=?', (m[0][0],)).fetchone()[0]
            c.execute("INSERT INTO routing VALUES(?,?,?,'task',?)", (m[0][0], n, z, f'директор {sessiya}: слово {mid} — задача {z}'))
            s.audit(c, 'routing', m[0][0], sessiya, z, item=n, disposition='task', task=z)
        ver = r[1]
        if r[0] != 'ready':
            s.move(c, z, ver, 'ready')
            ver += 1
        if c.execute('SELECT criteria FROM revisions WHERE task=? AND rev=?', (z, r[2])).fetchone()[0] != kriterii:
            s.revise(c, z, ver, r[3], kriterii, f'директор {sessiya}')
        return dict(zadacha=z, slova=list(slova), redakciya=c.execute('SELECT rev FROM tasks WHERE id=?', (z,)).fetchone()[0])


def kandidaty(c, mid):
    from razbor import kandidaty as k
    return k(c, mid)


def stroki(hod, slovo, por):
    """Строки hod.txt вида «ГГГГ-ММ-ДД ЧЧ:ММ … СЛОВО <поручение> <что>» → [(время, что, строка)]."""
    out = []
    for x in Path(hod).read_text(encoding='utf-8').splitlines() if os.path.isfile(hod) else []:
        m = re.match(r'(\d{4}-\d\d-\d\d \d\d:\d\d)\b.*(?<!\w)' + slovo + ' ' + re.escape(por) + r' ([0-9a-f]{8,40})\b', x)
        if m:
            out.append((datetime.fromisoformat(m[1]).replace(tzinfo=timezone.utc), m[2], x))
    return out


def vydat(db, z, sessiya, rabochij, brief, baza, puti, hod, osnovanie, *, platnoe, chasov=24):
    """platnoe — ОБЯЗАТЕЛЬНО (Astra Б3): (провайдер, цель, сумма_центы, валюта) — проверка «можно ли» до выдачи, не разрешено — отказ; или `proverka.BEZ_PLATNOGO`
    («net») — тогда в брифе не должно быть слов платных провайдеров."""
    s.check(puti and osnovanie and osnovanie.strip() and re.fullmatch(r'[0-9a-f]{40}', baza), 'пути, основание и полный SHA базы обязательны')
    tekst_brifa = Path(brief).read_bytes()
    otp = s.sha(tekst_brifa)
    with s.tx(db) as c:
        t = token(c, sessiya)
        import proverka
        tb = tekst_brifa.decode('utf-8', 'replace')
        proverka.proverit_platnoe(c, platnoe, proverka.deklaraciya_v_tekste(tb), tb, subekt=z, vid='бриф')       # платное — до всего остального; объявление «ПЛАТНОЕ:» в брифе = проверяемое действие (аудит-3 К3)
        r = c.execute('SELECT state,version,rev FROM tasks WHERE id=?', (z,)).fetchone()
        s.check(r and r[0] == 'ready', f'{z}: не ready — сначала otkryt')
        s.check(c.execute('SELECT 1 FROM routing WHERE task=?', (z,)).fetchone(), f'{z}: нет слова владельца')
        w = c.execute('SELECT status FROM workers WHERE id=?', (rabochij,)).fetchone()
        s.check(w and w[0] != 'offline', f'окна «{rabochij}» нет среди рабочих последнего обхода')
        proverit_poruchenie(tb, z)                                                                  # путь 1: файл брифа — Z в шапке; до первой записи, отказ откатывает транзакцию
        n = c.execute('SELECT count(*)+1 FROM assignments WHERE task=?', (z,)).fetchone()[0]
        por = f'{z}-r{r[2]}-{n}'
        rabochemu = stroka_rabochemu(z, por, rabochij, brief, hod, otp)                             # путь 2: строка рабочему — до первой записи; отказ откатывает транзакцию целиком
        c.execute("INSERT INTO assignments VALUES(?,?,?,?,?,?,'issued')", (por, z, r[2], rabochij, 'целиком', baza))
        for p in puti:
            c.execute("INSERT INTO reservations(assignment,repo,path) VALUES(?,'remlab',?)", (por, p))
        g = 'g-' + por
        c.execute('INSERT INTO grants VALUES(?,?,?,?,?,unixepoch()+?,0,1)', (g, DEJSTVIE, rabochij, osnovanie, t[3], chasov * 3600))
        srok = (datetime.now(timezone.utc) + timedelta(hours=chasov)).isoformat(timespec='minutes')
        op = s.issue(c, t, 'vydacha:' + por, z, r[1], g, DEJSTVIE, rabochij, s.encode(dict(poruchenie=por, brief=str(brief), otpechatok=otp, hod=str(hod))),
                     basis=osnovanie, forecast='рабочий ответит строкой ПРИНЯЛ', due=srok)
        s.claim(c, t, op)
        s.audit(c, 'poruchenie.vydano', por, sessiya, z, rabochij=rabochij, otpechatok=otp, operaciya=op)
    return dict(poruchenie=por, operaciya=op, rabochemu=rabochemu)


def stroka_rabochemu(z, por, rabochij, brief, hod, otp):
    """Строка, которую директор отправляет рабочему (путь 2): сама начинается с шапки «[рабочий N машина] Z… · выдача <поручение>» — читатель записей и сторож
    видят в ней задачу, а «ПРИНЯЛ <поручение>» рабочего возвращает к тому же Z (в номере поручения Z задачи). Проверяется той же функцией, что и файл брифа."""
    mashina, _, okno_ = str(rabochij).rpartition('/')
    imya = re.sub(r'^рабочий\s+', '', okno_.strip()) or okno_.strip()
    t = (f'[рабочий {imya}{" " + mashina if mashina else ""}] {z} · выдача {por}: бриф {brief} — прочитай и ответь строкой в {hod}: '
         f'«<дата время UTC> ПРИНЯЛ {por} {otp[:12]}»; сдача — «… СДАЛ {por} <SHA>»')
    proverit_poruchenie(t, z)
    return t


def nazn(c, por):
    """→ (задача, редакция, рабочий, база, состояние), payload выдачи, операция."""
    a = c.execute('SELECT task,rev,worker,base_sha,state FROM assignments WHERE id=?', (por,)).fetchone()
    s.check(a, f'поручения {por} нет')
    o = c.execute('SELECT id,payload_ref,status FROM operations WHERE intent=?', ('vydacha:' + por,)).fetchone()
    return a, json.loads(o[1]), o


def podtverdit(db, por, sessiya):
    with s.tx(db) as c:
        token(c, sessiya)
        a, p, o = nazn(c, por)
        if a[4] != 'issued':
            return dict(poruchenie=por, sostoyanie=a[4], podtverzhdeno=True)
        kogda = c.execute("SELECT at FROM history WHERE kind='poruchenie.vydano' AND subject=?", (por,)).fetchone()[0]
        vyd = datetime.fromisoformat(kogda).replace(second=0, microsecond=0)
        x = next((x for v, o_, x in stroki(p['hod'], 'ПРИНЯЛ', por) if v >= vyd and p['otpechatok'].startswith(o_)), None)
        if not x:
            return dict(poruchenie=por, sostoyanie='issued', podtverzhdeno=False, pochemu='строки ПРИНЯЛ с отпечатком этого брифа после выдачи нет')
        s.reconcile(c, o[0], 'hod.txt', por, 'confirmed', x[:300])
        for st in ('acked', 'running'):
            c.execute('UPDATE assignments SET state=? WHERE id=?', (st, por))
        s.move(c, a[0], c.execute('SELECT version FROM tasks WHERE id=?', (a[0],)).fetchone()[0], 'running')
        c.execute("INSERT INTO attempts VALUES(?,?,1,'started',NULL)", (por + '/1', por))
        s.audit(c, 'poruchenie.prinyato_rabochim', por, a[2], a[0], stroka=s.sha(x)[:16])
        return dict(poruchenie=por, sostoyanie='running', podtverzhdeno=True)


def sdano(db, por, sessiya, repo):
    with s.tx(db) as c:
        token(c, sessiya)
        a, p, _ = nazn(c, por)
        s.check(a[4] == 'running', f'поручение {a[4]}, а не в работе')
        popytka, nom = c.execute("SELECT id,number FROM attempts WHERE assignment=? AND state='started'", (por,)).fetchone()
        zz = stroki(p['hod'], 'СДАЛ', por)
        bylo = {x for (x,) in c.execute('SELECT ref FROM artifacts WHERE attempt LIKE ?', (por + '/%',))}
        s.check(zz, 'строки СДАЛ нет')
        sha = git(repo, 'rev-parse', '--verify', zz[-1][1] + '^{commit}')
        s.check(sha not in bylo, f'{sha[:9]} уже проверялся — нужна новая сдача')
        git(repo, 'merge-base', '--is-ancestor', a[3], sha)
        izm = git(repo, 'diff', '--name-only', a[3], sha).splitlines()
        puti = [x for (x,) in c.execute('SELECT path FROM reservations WHERE assignment=? AND released IS NULL', (por,))]
        chuzhie = [f for f in izm if not any(f == x or f.startswith(x + '/') for x in puti)]
        s.check(izm and not chuzhie, f'изменены не те файлы: {chuzhie[:5]}' if izm else 'в коммите нет изменений от базы')
        art = f'{popytka}/{sha[:9]}'
        c.execute('INSERT INTO artifacts VALUES(?,?,?,?,?,?,?)', (art, a[0], a[1], popytka, git(repo, 'rev-parse', sha + '^{tree}'), 'git', sha))
        c.execute("UPDATE attempts SET state='done',evidence=? WHERE id=?", (sha, popytka))
        c.execute("UPDATE assignments SET state='review' WHERE id=?", (por,))
        s.move(c, a[0], c.execute('SELECT version FROM tasks WHERE id=?', (a[0],)).fetchone()[0], 'review')
        s.audit(c, 'poruchenie.sdano', por, a[2], a[0], artefakt=art, sha=sha, fajlov=len(izm))
        return dict(poruchenie=por, artefakt=art, sha=sha, fajlov=len(izm), popytka=nom)


def priyomka(db, por, sessiya, repo, testy, vyvod):
    """Тесты — вне транзакции (база не ждёт), запись — одной транзакцией после них."""
    with s.tx(db, True) as c:
        token(c, sessiya)
        a, _, _ = nazn(c, por)
        s.check(a[4] == 'review', f'поручение {a[4]}, а не на проверке')
        s.check(a[2] != sessiya, 'рабочий не принимает сам себя')
        art, sha = c.execute('SELECT id,ref FROM artifacts WHERE attempt LIKE ? ORDER BY rowid DESC LIMIT 1', (por + '/%',)).fetchone()
    s.check(testy, 'какие тесты гонять — обязательно')
    s.check(git(repo, 'rev-parse', 'HEAD') == sha and not git(repo, 'status', '--porcelain'), f'копия не на сданном {sha[:9]} или грязная')
    r = subprocess.run([sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *testy], cwd=repo, capture_output=True, text=True, timeout=1800)
    Path(vyvod).write_text(f'дерево: {sha}\nтесты: {" ".join(testy)}\nкод: {r.returncode}\n{r.stdout}{r.stderr}', encoding='utf-8')
    itog = (r.stdout.strip().splitlines() or ['нет вывода'])[-1]
    ok = r.returncode == 0 and re.search(r'\d+ passed', itog) is not None and 'skipped' not in itog
    dokaz = s.encode(dict(sha=sha, testy=list(testy), itog=itog, kod=r.returncode, vyvod=s.sha(Path(vyvod).read_bytes())))
    with s.tx(db) as c:
        t = token(c, sessiya)
        ver = c.execute('SELECT version FROM tasks WHERE id=?', (a[0],)).fetchone()[0]
        krit = c.execute('SELECT criteria FROM revisions WHERE task=? AND rev=?', (a[0], a[1])).fetchone()[0]
        if ok:
            s.complete(c, t, a[0], ver, art, krit, dokaz)
            c.execute("UPDATE assignments SET state='done' WHERE id=?", (por,))
            c.execute('UPDATE reservations SET released=CURRENT_TIMESTAMP WHERE assignment=? AND released IS NULL', (por,))
        else:
            c.execute("INSERT INTO verdicts(id,task,rev,artifact,reviewer,criteria,evidence,result) VALUES(?,?,?,?,?,?,?,'return')",
                      (s.uid(), a[0], a[1], art, sessiya, krit, dokaz))
            s.move(c, a[0], ver, 'running')
            c.execute("UPDATE assignments SET state='running' WHERE id=?", (por,))
            n = c.execute('SELECT max(number)+1 FROM attempts WHERE assignment=?', (por,)).fetchone()[0]
            c.execute("INSERT INTO attempts VALUES(?,?,?,'started',NULL)", (f'{por}/{n}', por, n))
        s.audit(c, 'poruchenie.prinyato' if ok else 'poruchenie.vozvrat', por, sessiya, a[0], itog=itog, sha=sha)
    return dict(poruchenie=por, prinyato=ok, itog=itog, vyvod=str(vyvod))


def trassa(db, z):
    """Цепочка Zn по внешним ключам базы: каждое звено — или строки, или пусто; ne_hvataet — чего нет."""
    q = dict(
        soobshcheniya="SELECT i.mid,i.received,r.disposition FROM routing r JOIN inbox i ON i.id=r.msg WHERE r.task=:z ORDER BY i.received",
        redakcii="SELECT rev,at,origin FROM revisions WHERE task=:z ORDER BY rev",
        razreshenie="SELECT g.id,g.owner_ref,g.max_units FROM grants g WHERE g.id IN (SELECT o.permit FROM operations o JOIN decisions d ON d.id=o.decision WHERE d.task=:z)",
        vydacha="SELECT o.id,o.action,o.target,o.status,o.created FROM operations o JOIN decisions d ON d.id=o.decision WHERE d.task=:z ORDER BY o.created",
        podtverzhdenie="SELECT c.op,c.provider,c.outcome,c.observed FROM receipts c JOIN operations o ON o.id=c.op JOIN decisions d ON d.id=o.decision WHERE d.task=:z",
        popytki="SELECT p.id,p.state,p.evidence FROM attempts p JOIN assignments a ON a.id=p.assignment WHERE a.task=:z ORDER BY p.id",
        artefakty="SELECT id,ref,digest FROM artifacts WHERE task=:z ORDER BY rowid",
        proverki="SELECT result,reviewer,artifact,at,evidence FROM verdicts WHERE task=:z ORDER BY rowid",
        uvedomlenie="SELECT i.report,d.state,d.receipt FROM report_items i JOIN verdicts v ON v.id=i.completion JOIN deliveries d ON d.report=i.report WHERE v.task=:z")
    with s.tx(db, True) as c:
        st = c.execute('SELECT state,version,rev FROM tasks WHERE id=?', (z,)).fetchone()
        s.check(st, f'{z} нет')
        out = {k: c.execute(v, dict(z=z)).fetchall() for k, v in q.items()}
        out['sobytiya'] = c.execute('SELECT seq,at,kind,actor,subject FROM history WHERE correlation=? ORDER BY seq', (z,)).fetchall()
    net = [k for k in q if not out[k]]
    net += ['приёмка (pass)'] if not any(x[0] == 'pass' for x in out['proverki']) else []
    net += ['уведомление подтверждено'] if not any(x[1] == 'confirmed' for x in out['uvedomlenie']) else []
    return dict(zadacha=z, sostoyanie=st[0], redakciya=st[2], **out, ne_hvataet=net, celaya=not net)


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    for k, nado in (('otkryt', ('slova', 'kriterii')), ('vydat', ('rabochij', 'brief', 'baza', 'puti', 'hod', 'osnovanie', 'platnoe')), ('podtverdit', ()),
                    ('sdano', ('repo',)), ('priyomka', ('repo', 'testy', 'vyvod')), ('trassa', ())):
        p = sub.add_parser(k)
        p.add_argument('db'); p.add_argument('id')
        for n in (*nado, *(() if k == 'trassa' else ('sessiya',))):
            p.add_argument('--' + n, required=True)
    x = a.parse_args()
    sp = lambda v: [y.strip() for y in v.split(',') if y.strip()]  # noqa: E731
    r = {'otkryt': lambda: otkryt(x.db, x.id, x.sessiya, sp(x.slova), x.kriterii),
         'vydat': lambda: vydat(x.db, x.id, x.sessiya, x.rabochij, x.brief, x.baza, sp(x.puti), x.hod, x.osnovanie, platnoe=__import__('proverka').razobrat_platnoe(x.platnoe)),
         'podtverdit': lambda: podtverdit(x.db, x.id, x.sessiya), 'sdano': lambda: sdano(x.db, x.id, x.sessiya, x.repo),
         'priyomka': lambda: priyomka(x.db, x.id, x.sessiya, x.repo, sp(x.testy), x.vyvod), 'trassa': lambda: trassa(x.db, x.id)}[x.cmd]()
    print(json.dumps(r, ensure_ascii=False, indent=1))
    sys.exit(4 if r.get('podtverzhdeno') is False else 1 if r.get('prinyato') is False else 0)
