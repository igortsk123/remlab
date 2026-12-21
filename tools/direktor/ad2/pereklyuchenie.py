#!/usr/bin/env python3
"""AD2 · ПЕРЕКЛЮЧЕНИЕ И ВОЗВРАТ (kit/MIGRATION.md «Порядок переключения», «Возврат»; T-20261217-ai-director-2). Запускает директор.

  proverit   БАЗА [--stend itog.json]  условия: режим shadow, нет операций и выпусков в пути (queued/inflight/unknown), позиция журнала
             записана, свежий срез (< 20 мин), пересмотр legacy сделан (есть ready), вердикт стенда без провалов. → список препятствий.
  aktivirovat БАЗА --sessiya S --osnovanie "TG 7580"   shadow → active: новая сессия, epoch+1 (триггер комплекта authority_guard);
             только если proverit пуст; событие history `pereklyuchenie` с основанием. Не «слепой флаг»: старый токен после этого не действует.
  peredat    БАЗА --staraya S --novaya N --osnovanie "…"   смена действующего директора: drain старой + handover новой (epoch+1),
             одной транзакцией; в пути выпусков/операций быть не должно (20.12, algor → pakardev).
  zamorozit  БАЗА --sessiya S     active → draining (store.drain; триггер pause_queued снимает очередь выпусков и операций).
  vozvrat    БАЗА                 → recovery: AD2 выключен; снова включить — только новым instance (триггеры комплекта).
  sostoyanie БАЗА                 режим, epoch, сессия, выпуски по состояниям, операции в пути.
  sverka     БАЗА --sessiya S --poluchatel БОТ/ЧАТ --papka P   ОДИН ИСПОЛНИТЕЛЬ — первый шаг каждого обхода (ad2-obhod.sh, аудит 16
             п. 1): база active и сессия — та самая; машина в имени сессии = «Директор:» плана (kto.py); место и пробная запись у базы
             и папки. Не сошлось — обход не начинается (старая сессия не дописывает базу). Предупреждения (не держат): получатель не
             тот, что у прошлых выпусков; роли лимитов (roli.tsv) называют другого директора. Базу не меняет.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402

MESTO_MB = 500          # меньше — обход не начинать: оборванный на середине срез хуже пропущенного (20.12: /mnt/hdd занят на 99 %)
ROLI = '~/.local/state/limity/roli.tsv'


def direktor_roli(path):
    """Машины с ролью «директор» в счёте лимитов; файла нет — None."""
    try:
        with open(path, encoding='utf-8') as f:
            return [x.split('\t')[0] for x in f.read().splitlines() if not x.startswith('#') and '\t' in x
                    and 'директор' in x.split('\t')[1].split(',')]
    except OSError:
        return None


def mesto(papka, mb=None):
    """Причина, почему в папку нельзя писать, или None: свободного меньше предела либо пробная запись не прошла."""
    mb = mb if mb is not None else int(os.environ.get('AD2_MESTO_MB', MESTO_MB))
    try:
        svob = shutil.disk_usage(papka).free >> 20
        if svob < mb:
            return f'мало места у {papka}: {svob} МБ < {mb}'
        with tempfile.TemporaryFile(dir=papka) as f:
            f.write(b'0' * 65536)
            f.flush()
            os.fsync(f.fileno())
    except OSError as e:
        return f'запись в {papka} не прошла: {e}'
    return None


def sverka(db, sessiya, poluchatel, papka, *, plan=None, roli=None):
    """→ (препятствия, предупреждения, состояние)."""
    sys.path.insert(0, os.path.dirname(HERE))
    import kto as KTO
    bad = [x for x in (mesto(os.path.dirname(os.path.abspath(db))), mesto(papka)) if x]
    pred = []
    try:
        with s.tx(db) as c:                                          # BEGIN IMMEDIATE: запись возможна; сама ничего не пишет
            mode, epoch, dejstv = c.execute('SELECT mode,epoch,session FROM project').fetchone()
            v_puti = c.execute("""SELECT (SELECT count(*) FROM deliveries WHERE state IN ('queued','inflight','unknown')),
                                  (SELECT count(*) FROM operations WHERE status IN ('inflight','unknown'))""").fetchone()
            prezhnij = c.execute("""SELECT r.recipient FROM reports r JOIN deliveries d ON d.report=r.id WHERE d.state='confirmed'
                                    ORDER BY r.rowid DESC LIMIT 1""").fetchone()
    except Exception as e:  # noqa: BLE001 — база занята, порчена или диск полон: обход не начинать
        return bad + [f'база не пишется: {e}'], pred, {}
    if mode != 'active':
        bad.append(f'режим базы {mode}, не active')
    if dejstv != sessiya:
        bad.append(f'действующая сессия — {dejstv}, а обход запустила {sessiya}: старая сессия ничего не пишет')
    mashina = sessiya.split('-', 1)[0]
    if mashina in KTO.MASHINY:
        try:
            po_planu = KTO.iz_plana(plan or os.path.join(os.environ.get('REMLAB_REPO') or os.path.expanduser('~/igor/remlab'),
                                                         '.memory_bank', 'plan-zadach.md'))
            if po_planu != mashina:
                bad.append(f'директор по плану — {po_planu}, а сессия базы — {sessiya}: передача не закончена (pereklyuchenie.py peredat)')
            r = direktor_roli(os.path.expanduser(roli or ROLI))
            if r is not None and r != [po_planu]:
                pred.append(f'роли лимитов (roli.tsv): директор {",".join(r) or "не назван"}, по плану — {po_planu}')
        except KTO.NeOpredelen as e:
            bad.append(f'директор по плану не определён: {e}')
    else:
        pred.append(f'в имени сессии {sessiya} нет машины — сверить с планом нечем')
    if prezhnij and prezhnij[0] != poluchatel:
        pred.append(f'получатель {poluchatel}, прошлые выпуски — {prezhnij[0]}')
    return bad, pred, dict(mode=mode, epoch=epoch, sessiya=dejstv, vypuskov_v_puti=v_puti[0], operacij_v_puti=v_puti[1])


def sostoyanie(db):
    with s.tx(db, True) as c:
        mode, epoch, sess = c.execute('SELECT mode,epoch,session FROM project').fetchone()
        return dict(mode=mode, epoch=epoch, sessiya=sess,
                    vypuski=dict(c.execute('SELECT state,count(*) FROM deliveries GROUP BY state').fetchall()),
                    operacii_v_puti=c.execute("SELECT count(*) FROM operations WHERE status IN ('queued','inflight','unknown')").fetchone()[0],
                    statusy=dict(c.execute('SELECT state,count(*) FROM tasks GROUP BY state').fetchall()))


def proverit(db, stend=None, *, svezhest_min=20):
    bad = []
    with s.tx(db, True) as c:
        if c.execute('SELECT mode FROM project').fetchone()[0] != 'shadow':
            bad.append('режим не shadow')
        n = c.execute("SELECT count(*) FROM operations WHERE status IN ('queued','inflight','unknown')").fetchone()[0]
        if n:
            bad.append(f'операций в пути {n}')
        n = c.execute("SELECT count(*) FROM deliveries WHERE state IN ('queued','inflight','unknown')").fetchone()[0]
        if n:
            bad.append(f'выпусков в пути {n}')
        if not c.execute("SELECT 1 FROM history WHERE kind='ad2.poziciya'").fetchone():
            bad.append('позиция журнала не записана (не было дозаписи)')
        if not c.execute("SELECT 1 FROM tasks WHERE state='ready'").fetchone():
            bad.append('пересмотр legacy не сделан (нет ready)')
        at = c.execute("SELECT max(at) FROM history WHERE kind IN ('ad2.dozapis','snapshot_imported')").fetchone()[0]
    if at:
        vozr = (datetime.now(timezone.utc) - datetime.fromisoformat(at.replace('Z', '+00:00'))).total_seconds() / 60
        if vozr > svezhest_min:
            bad.append(f'последний срез {int(vozr)} мин назад (> {svezhest_min}) — сначала srez.sh + dozapis.py')
    if stend:
        it = json.load(open(stend, encoding='utf-8'))
        if it.get('ne_proshli'):
            bad.append('стенд: провалы ' + ','.join(it['ne_proshli']))
    return bad


def aktivirovat(db, sessiya, osnovanie, stend=None):
    s.check(sessiya and sessiya != 'unassigned' and osnovanie and osnovanie.strip(), 'сессия и основание обязательны')
    bad = proverit(db, stend)
    s.check(not bad, 'переключение запрещено: ' + '; '.join(bad))
    with s.tx(db) as c:
        c.execute("UPDATE project SET mode='active',session=?,epoch=epoch+1", (sessiya,))
        s.audit(c, 'pereklyuchenie', sessiya, osnovanie=osnovanie, token=s.token(c))
        return s.token(c)


def peredat(db, staraya, novaya, osnovanie, prichina='owner', srez=None, svezhest_min=30):
    """Смена ДЕЙСТВУЮЩЕГО директора (20.12: algor → pakardev) штатно по комплекту: заморозка старой сессии (store.drain, очередь
    выпусков снята) и передача новой (dispatcher.transfer → store.handover: epoch+1, триггер authority_guard) — одной транзакцией.
    srez — папка последнего среза, ОБЯЗАТЕЛЬНА (аудит 17 п. 1; Astra Б4, P0-4): проверка идёт ВНУТРИ транзакции передачи и её результат пишется событием
    `ad2.peredacha_kontrol` вместе с передачей. Срез должен быть свежим (SHA256SUMS не старше `svezhest_min` минут) и завершённым (хеши файлов сходятся),
    у КАЖДОГО принимающего журнала владельца (algor, pakardev, common): файл есть и не помечен недоступным, принятое начало не изменилось, всё из файла уже в
    базе (нет пропусков и потерянных правок), в базе нет лишнего и дублей, последняя строка дописана; пустой файл допустим, только если в базе по нему
    пусто. Любое «нет» — отказ, ничего не меняя.
    Старый токен после этого не действует. Только из active, старая сессия названа верно, в пути нет выпусков и операций (их квитанции —
    у старой сессии). Событие history `pereklyuchenie` с основанием, как у aktivirovat. → новый токен."""
    import dispatcher as d
    s.check(novaya and novaya not in ('unassigned', staraya) and osnovanie and osnovanie.strip(), 'новая сессия и основание обязательны')
    s.check(srez, 'передача роли без среза журналов не делается: нужна папка последнего среза (srez.sh) — Astra P0-4')
    with s.tx(db) as c:
        t = s.token(c)
        s.check(c.execute('SELECT mode FROM project').fetchone() == ('active',), 'передача — только из active')
        s.check(t[2] == staraya, f'действующая сессия {t[2]}, не {staraya}')
        n = c.execute("SELECT (SELECT count(*) FROM deliveries WHERE state IN ('inflight','unknown'))"
                      " + (SELECT count(*) FROM operations WHERE status IN ('inflight','unknown'))").fetchone()[0]
        s.check(not n, f'в пути выпусков/операций {n} — сперва квитанции старой сессии')
        plokho, svodka = kontrol_peredachi(c, srez, svezhest_min)
        s.check(not plokho, 'передача роли: ' + '; '.join(plokho) + ' — сперва срез и дозапись')
        s.audit(c, 'ad2.peredacha_kontrol', novaya, staraya, srez=os.path.basename(os.path.abspath(srez)), zhurnaly=svodka)
        s.drain(c, t)
        nov = d.transfer(c, t, novaya, eligible=True, isolated=True, reason=prichina)
        s.audit(c, 'pereklyuchenie', novaya, osnovanie=osnovanie, prezhnyaya=staraya, token=nov)
        return nov


def kontrol_peredachi(c, srez, svezhest_min=30):
    """Проверка среза для передачи роли на соединении `c` (внутри транзакции передачи). → ([причины отказа], [состояние журналов])."""
    import dozapis as dz
    import time
    why = []
    zav, prichina = dz.srez_zaversheno(srez)
    if not zav:
        why.append(f'срез {os.path.basename(os.path.abspath(srez))} не завершён: {prichina}')
    else:
        t_snyato = dz.vremya_snyatiya(srez)                      # время СНЯТИЯ (файл SNYATO, манифест и имя папки — раннее из них), не время копирования/записи
        if t_snyato is None:
            why.append('у среза нет записанного времени снятия (файл SNYATO) — нужен свежий срез, снятый srez.sh')
        elif (time.time() - t_snyato.timestamp()) / 60 > svezhest_min:
            why.append(f'срез снят {int((time.time() - t_snyato.timestamp()) // 60)} мин назад (> {svezhest_min}) — нужен свежий')
    rows = dz.kontrol(c, srez)
    for r in rows:
        nazv = f"журнал {r['istochnik']} ({r['bot']}) "
        if r['status'] == 'nedostupen':
            why.append(nazv + 'недоступен' + f" (последний номер в базе {r['poslednij_baza']}, в источнике {r['poslednij_istochnik']})")
        elif r['status'] == 'net_v_srese':
            why.append(nazv + 'нет в срезе — принимающий бот без журнала')
        else:
            if r['status'] == 'pust' and r['v_baze']:
                why.append(nazv + f"пуст, а в базе {r['v_baze']} слов — журнал обнулён?")
            if r['propuski']:
                why.append(nazv + f"отстаёт на {r['propuski']} слов (последний номер в базе {r['poslednij_baza']}, в источнике {r['poslednij_istochnik']})")
            for k, tx in (('propuski_redakcij', 'потеряно правок'), ('lishnie_v_baze', 'лишних записей в базе'), ('dubli_v_baze', 'дублей в базе')):
                if r[k]:
                    why.append(nazv + f'{tx}: {r[k]}')
            if not r['prefiks_ok']:
                why.append(nazv + 'принятое начало файла изменилось (журнал переписан)')
            if r['hvost_oborvan']:
                why.append(nazv + 'последняя строка не дописана')                       # и платное стоит по тому же (proverka.kontrol_prichiny, аудит-3 В2)
    return why, rows


def zamorozit(db, sessiya):
    with s.tx(db) as c:
        t = s.token(c)
        s.check(t[2] == sessiya, 'заморозить может только действующая сессия')
        s.drain(c, t)


def vozvrat(db):
    with s.tx(db) as c:
        c.execute("UPDATE project SET mode='recovery'")
        s.audit(c, 'vozvrat', 'project')


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    for name in ('proverit', 'aktivirovat', 'peredat', 'zamorozit', 'vozvrat', 'sostoyanie', 'sverka'):
        p = sub.add_parser(name)
        p.add_argument('db')
        if name == 'peredat':
            p.add_argument('--staraya', required=True)
            p.add_argument('--novaya', required=True)
            p.add_argument('--osnovanie', required=True)
            p.add_argument('--prichina', default='owner', choices=['owner', 'limit', 'silence30'])
            p.add_argument('--srez', required=True, help='папка последнего среза: журналы владельца должны быть доступны и дописаны')
        if name in ('proverit', 'aktivirovat'):
            p.add_argument('--stend')
        if name == 'sverka':
            p.add_argument('--poluchatel', required=True)
            p.add_argument('--papka', required=True)
        if name in ('aktivirovat', 'zamorozit', 'sverka'):
            p.add_argument('--sessiya', required=True)
        if name == 'aktivirovat':
            p.add_argument('--osnovanie', required=True)
    x = a.parse_args()
    if x.cmd == 'sverka':
        bad, pred, sost = sverka(x.db, x.sessiya, x.poluchatel, x.papka)
        for p in pred:
            print('предупреждение: ' + p, file=sys.stderr)
        for p in bad:
            print('ОБХОД НЕ НАЧАТ: ' + p, file=sys.stderr)
        print(json.dumps(dict(prepyatstviya=bad, preduprezhdeniya=pred, **sost), ensure_ascii=False))
        sys.exit(1 if bad else 0)
    if x.cmd == 'proverit':
        bad = proverit(x.db, x.stend)
        print('можно переключать' if not bad else 'НЕЛЬЗЯ: ' + '; '.join(bad))
        sys.exit(1 if bad else 0)
    elif x.cmd == 'aktivirovat':
        print('AD2 включён:', aktivirovat(x.db, x.sessiya, x.osnovanie, x.stend))
    elif x.cmd == 'peredat':
        print('AD2 передан:', peredat(x.db, x.staraya, x.novaya, x.osnovanie, x.prichina, x.srez))
    elif x.cmd == 'zamorozit':
        zamorozit(x.db, x.sessiya)
    elif x.cmd == 'vozvrat':
        vozvrat(x.db)
    print(json.dumps(sostoyanie(x.db), ensure_ascii=False))
