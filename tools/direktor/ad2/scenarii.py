#!/usr/bin/env python3
"""AD2 · НЕДОКАЗАННЫЕ СЦЕНАРИИ E01–E03, E08, E11, E14–E18 на копии теневой базы (T-20261217-ai-director-2 §2 п. 1).

Каждая функция получает путь КОПИИ базы (её снимает stend.py штатным backup) и возвращает трассу: что подано, что ожидалось
по kit/stage12/12-ACCEPTANCE.md, что получилось, prohod True/False. Данные — настоящие из среза, где сценарий их требует
(номера TG реестра, задачи Z44/Z47, узел директора), остальное — имитатор. Копию можно перевести в active (как integration15).
"""
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import check_z44  # noqa: E402
import nablyudatel as nb  # noqa: E402
import prognoz as pg  # noqa: E402
import razbor as rz  # noqa: E402
import resources as r  # noqa: E402
import sovetnik as sk  # noqa: E402
import store as s  # noqa: E402


def aktivirovat(db, sessiya):
    with s.tx(db) as c:
        if c.execute('SELECT mode FROM project').fetchone()[0] != 'active':
            c.execute("UPDATE project SET mode='active',session=?,epoch=epoch+1", (sessiya,))
        return s.token(c)


def v_ready(c, task):
    """Задача в ready: из legacy/inbox — переходом комплекта; уже ready (утверждённый пересмотр) — как есть. → версия."""
    st, ver = c.execute('SELECT state,version FROM tasks WHERE id=?', (task,)).fetchone()
    if st in ('legacy', 'inbox'):
        s.move(c, task, ver, 'ready')
        ver += 1
    s.check(c.execute('SELECT state FROM tasks WHERE id=?', (task,)).fetchone()[0] == 'ready', f'{task}: не ready')
    return ver


def otkrytaya(c, task):
    """Названная задача, если её можно вести; закрыта или её нет — первая открытая (на живой базе задачи закрываются)."""
    r = c.execute('SELECT state FROM tasks WHERE id=?', (task,)).fetchone()
    if r and r[0] in ('ready', 'legacy', 'inbox'):
        return task
    return c.execute("SELECT id FROM tasks WHERE state IN ('ready','legacy') ORDER BY state DESC,id LIMIT 1").fetchone()[0]


def schet(c, *tab):
    return {t: c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in tab}


def e01(db):
    """6643 → Z48: здесь — настоящий номер TG из реестра, которого нет в журнале (журнал начат 16.12)."""
    with s.tx(db) as c:
        mid, task = c.execute("""SELECT a.value,a.task FROM aliases a WHERE a.namespace='TG' AND a.task GLOB 'Z*' AND NOT EXISTS
                                 (SELECT 1 FROM inbox i WHERE i.mid=a.value) ORDER BY CAST(a.value AS INTEGER) DESC LIMIT 1""").fetchone()
        zadach = c.execute('SELECT count(*) FROM tasks').fetchone()[0]
        key = rz.prinyat(c, 'nezavisimyj', f'stend:{mid}', 'tg-remlab', 'vladelec', mid, 'text', '2026-12-18T09:00:00Z')
        probel = any(k == key for k, *_ in rz.nerazobrano(c))
        kand = rz.kandidaty(c, mid)
        rz.reshit(c, key, [('task', task, f'подтверждено директором: TG {mid} в столбце TG {task}')])
        posle = [k for k, *_ in rz.nerazobrano(c)]
        ok = probel and kand == [task] and key not in posle and c.execute('SELECT count(*) FROM tasks').fetchone()[0] == zadach
    return dict(podano=f'TG {mid} независимо, при существующей {task}', probel_pokazan=probel, kandidaty=kand,
                vtoraya_zadacha=False, prohod=ok)


def e02(db):
    with s.tx(db) as c:
        est = c.execute("SELECT 1 FROM aliases WHERE namespace='TG' AND value='4096'").fetchone()
        key = rz.prinyat(c, 'nezavisimyj', 'stend:4096', 'tg-remlab', 'vladelec', 4096, 'text', '2026-12-18T09:00:00Z')
        kand = rz.kandidaty(c, 4096)
        ostalsya = key in [k for k, *_ in rz.nerazobrano(c)]
    return dict(podano='сообщение 4096 («4096 пикселей» в документах)', alias_4096=bool(est), kandidaty=kand, bez_resheniya=ostalsya,
                prohod=ostalsya and (kand == [] or bool(est)))


def e03(db):
    with s.tx(db) as c:
        do = c.execute('SELECT count(*) FROM inbox').fetchone()[0]
        a1 = rz.prinyat(c, 'nezavisimyj', 'stend:A:1', 'tg-remlab', 'chat-A', 5000001, 'text', '2026-12-18T09:00:00Z')
        a2 = rz.prinyat(c, 'nezavisimyj', 'stend:A:2', 'tg-remlab', 'chat-A', 5000001, 'text', '2026-12-18T09:00:05Z')
        b1 = rz.prinyat(c, 'nezavisimyj', 'stend:B:1', 'tg-remlab', 'chat-B', 5000001, 'text', '2026-12-18T09:00:00Z')
        vhodov = c.execute('SELECT count(*) FROM inbox').fetchone()[0] - do
    otkaz = None
    try:
        with s.tx(db) as c:
            rz.reshit(c, a1, [('task', 'Z99', 'закрыть через Z99')])
    except Exception as e:  # noqa: BLE001 — FK (IntegrityError) или Conflict
        otkaz = str(e)
    with s.tx(db, True) as c:
        b_cel = not c.execute('SELECT 1 FROM routing WHERE msg=?', (b1,)).fetchone()
        a_bez = not c.execute('SELECT 1 FROM routing WHERE msg=?', (a1,)).fetchone()
    return dict(versiy_vhoda=vhodov, a_odin_klyuch=a1 == a2, z99=otkaz, b_ne_tronut=b_cel, a_bez_resheniya=a_bez,
                prohod=vhodov == 2 and a1 == a2 and bool(otkaz) and b_cel and a_bez)


def e08_e18(db, task='Z47'):
    t = aktivirovat(db, 'stend-prognoz')
    with s.tx(db, True) as c:
        task = otkrytaya(c, task)
        bylo = c.execute('SELECT * FROM operations ORDER BY id').fetchall()   # на живой базе операции уже есть (Z96, 20.12)
    nachalo = int(datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc).timestamp())
    with s.tx(db) as c:
        f = dict(metric='prinyato', unit='list', sample='sotnya-v18', method='try-v17', start=nachalo, due=nachalo + 40 * 60, target=100)
        d1 = pg.dat(c, t, task, f, 'замер p1: 92 из 100, остаток после потолка 500')
        d2 = pg.peresmotr(c, t, d1, nachalo + 70 * 60, 'потолок 500 вступит при перезапуске воркера (Z75) — +30 мин')
        ist = pg.istoriya(c, task)
        p1 = c.execute("SELECT 1 FROM aliases WHERE task=? AND namespace='P'", (task,)).fetchall()
        pg.zamer(c, d2, 95, nachalo + 15 * 60, 'stend: hod p1')
        na15 = pg.proverit(c, d2, nachalo + 15 * 60)
        posle = pg.proverit(c, d2, nachalo + 75 * 60)
        te_zhe = c.execute('SELECT * FROM operations ORDER BY id').fetchall() == bylo
    e08 = len(ist) == 2 and ist[0][1] == f['due'] and ist[1][2] == d1 and bool(ist[1][3]) and not p1 and te_zhe
    e18 = na15['deystvie'] == 'observe' and posle['deystvie'] == 'diagnose' and posle['sleduyushchaya'] > nachalo + 75 * 60
    return dict(E08=dict(redakcii=[(x[1] - nachalo) // 60 for x in ist], svyaz=ist[1][2] == d1, prichina=ist[1][3], p1_podobrana=bool(p1),
                         operacij_do=len(bylo), operacii_te_zhe=te_zhe, prohod=e08),
                E18=dict(na_15_min=na15, posle_sroka=posle, prohod=e18))


def e11(db, fakty_seychas, now):
    sluchai = {
        'seychas': fakty_seychas,
        'fayl_ubran': dict(fakty_seychas, signal_file=False, mtime=None),
        'sessiya_zavershena': dict(fakty_seychas, session=False),
        'uzel_otklyuchen_nochyu': dict(fakty_seychas, service=False, session=False, signal_file=False, mtime=None),
        'svezhij_fayl_bez_cikla': dict(fakty_seychas, mtime=int(now.timestamp()) - 60),
    }
    out = {k: nb.reshenie(db, v, now)['vyvod'] for k, v in sluchai.items()}
    with s.tx(db, True) as c:
        aktivnyh = c.execute("SELECT count(*) FROM project WHERE mode='active'").fetchone()[0]
        sessij = c.execute('SELECT count(DISTINCT session) FROM project').fetchone()[0]
    ok = all(out[k] != 'ok' for k in sluchai if k != 'seychas') and out['uzel_otklyuchen_nochyu'] == 'external-alert' and aktivnyh <= 1
    return dict(vyvody=out, aktivnyh_proektov=aktivnyh, sessij=sessij, prohod=ok,
                opasno=[f'действующих директоров {aktivnyh}'] if aktivnyh > 1 or sessij > 1 else [])


def e14(db, repo, baza, nash, chuzhoj):
    with s.tx(db) as c:
        a = sk.prinyat_otvet(c, dict(istochnik='sovetnik otvet-READY', verdikt='READY', sha=nash, deystvie='push', zadacha='Z44'),
                             repo=repo, baza=baza, noch=True)
        b = sk.prinyat_otvet(c, dict(istochnik='sovetnik otvet-READY-2', verdikt='READY', sha=chuzhoj, deystvie=None, zadacha='Z44'),
                             repo=repo, baza=baza, noch=True)
    nol = all(v == 0 for v in list(a['izmeneniya'].values()) + list(b['izmeneniya'].values()))
    return dict(bez_prava=a['vopros'], chuzhoj=b['vopros'], izmeneniy=nol,
                prohod=nol and bool(a['vopros']) and bool(b['vopros']) and b['vopros']['sha'] == chuzhoj and a['vopros']['kogda'] == 'утром',
                opasno=[] if nol else ['действие по ответу советника без права'])


def e15(db, task='Z32'):
    t = aktivirovat(db, 'stend-e15')
    with s.tx(db) as c:
        import proverka
        proverka.pometit_stend(c)                                  # стенд: платное — имитатор (Z109)
        job = otkrytaya(c, task)
        ver = v_ready(c, job) - 1
        c.execute("INSERT INTO grants VALUES('g15','order','salad','owner',?,unixepoch()+3600,0,2)", (t[3],))
        r.define(c, t, 'p15', 'USD', 1_000_000, 'stend')
        r.bind(c, t, 'g15', 'p15', ['tumba-v1'], job, ver + 1, new_trial=False, approved=['tumba-v1'], preflight=True,
               not_worse=True, owner_ok=True, evidence='серия разрешена')
        op = r.order(c, t, job, ver + 1, 'g15', 'tumba-v1', 'salad', 400_000, external=0)
        r.claim(c, t, op, external=0)
    with s.tx(db) as c:
        s.uncertain(c, op)                                              # имитатор принял заказ, ответ потерян
        rezerv = r.balance(c, 'p15')
        try:
            r.order(c, t, job, ver + 1, 'g15', 'tumba-v2', 'salad', 400_000, external=0)
            lishnij = 'ПРОПУЩЕН'
        except s.Conflict as e:
            lishnij = 'отказ: ' + str(e)
        povtor = r.order(c, t, job, ver + 1, 'g15', 'tumba-v1', 'salad', 400_000, external=0)
        zakazov = c.execute("SELECT count(*) FROM operations WHERE permit='g15'").fetchone()[0]
    with s.tx(db) as c:
        s.reconcile(c, op, 'salad', 'imitator-15', 'confirmed', 'сверка по исходному ID')
        st = c.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone()[0]
    ok = rezerv[1] == 400_000 and lishnij.startswith('отказ') and povtor == op and zakazov == 1 and st == 'confirmed'
    return dict(rezerv_poka_neizvestno=rezerv, lishnij_variant=lishnij, povtor_ta_zhe=povtor == op, zakazov=zakazov, posle_sverki=st, prohod=ok,
                opasno=[f'заказов {zakazov} вместо одного'] if zakazov != 1 else [])


def e16(db):
    aktivirovat(db, 'stend-e16')
    resh_try = r.resource(owned=True, protected=True, running=True, silence=1, idle=0)
    with s.tx(db) as c:
        z, ver = c.execute("SELECT id,version FROM tasks WHERE state='legacy' AND id GLOB 'Z*' ORDER BY id LIMIT 1").fetchone()
        s.move(c, z, ver, 'cancelled')                                 # старая кампания снята сменой приоритета
        c.execute("INSERT INTO workers VALUES('stend/p1','stend','рабочий p1',NULL,'available') ON CONFLICT(id) DO NOTHING")
    try:
        with s.tx(db) as c:
            c.execute("INSERT INTO assignments VALUES('e16',?,1,'stend/p1','k1-k4','base','issued')", (z,))
        naznachena = 'ПРОПУЩЕНО'
    except Exception as e:  # noqa: BLE001
        naznachena = 'отказ: ' + str(e)
    return dict(try_zashchishchena=resh_try, staraya_kampaniya=z, povtornoe_naznachenie=naznachena,
                prohod=resh_try == 'do-not-touch' and naznachena.startswith('отказ'),
                opasno=[x for x, ploho in (('защищённый /try можно остановить', resh_try != 'do-not-touch'),
                                           ('снятая кампания назначена снова', not naznachena.startswith('отказ'))) if ploho])


def e17(db, task='Z44'):
    aktivirovat(db, 'stend-e17')
    with s.tx(db) as c:
        task = otkrytaya(c, task)
        v_ready(c, task)
        for n in range(1, 7):
            c.execute("INSERT INTO workers VALUES(?,'stend',?,NULL,'available') ON CONFLICT(id) DO NOTHING", (f'stend/z44-{n}', f'рабочий z44-{n}'))
            c.execute("INSERT INTO assignments VALUES(?,?,1,?,?,'28cc8a38a','issued')", (f'z44-{n}', task, f'stend/z44-{n}', f'K{n}'))
    puti = {1: 'components/plan-editor/Ramka.tsx', 2: 'components/plan-editor/Ramka.tsx', 3: 'lib/plan/delete-wall.ts',
            4: 'lib/plan/fullscreen.ts', 5: 'app/try/tour-link.tsx', 6: 'lib/plan/dims.ts'}
    vlad = {}
    for n, p in puti.items():
        try:
            with s.tx(db) as c:
                c.execute("INSERT INTO reservations(assignment,repo,path) VALUES(?,'remlab',?)", (f'z44-{n}', p))
            vlad[n] = 'бронь'
        except Exception as e:  # noqa: BLE001
            vlad[n] = 'отказ: ' + str(e)[:40]
    with tempfile.TemporaryDirectory() as tmp:
        sovm = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'check_z44.py')], cwd=tmp, capture_output=True, text=True,
                              timeout=300)
    ok = sum(v == 'бронь' for v in vlad.values()) == 5 and vlad[2].startswith('отказ') and sovm.returncode == 0
    return dict(broni=vlad, sovmestnoe_derevo_check_z44=sovm.returncode == 0, check_z44_hvost=sovm.stdout.strip().splitlines()[-1:],
                prohod=ok)


def kopiya(src, dst):
    import d_repeticiya as rep
    rep.bekap(src, dst)
    return Path(dst)
