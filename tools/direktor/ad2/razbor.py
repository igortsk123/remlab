#!/usr/bin/env python3
"""AD2 · РАЗБОР ВХОДЯЩИХ (routing этапа 3; E01–E03; T-20261217-ai-director-2 §2 п. 1).

  prinyat     независимый вход (копия журнала или имитатор): ключ содержимого бот/чат/номер — та же доставка дважды не удваивает
              вход, тот же номер в другом чате — отдельная запись (store.receive комплекта).
  kandidaty   задачи-кандидаты слова — ТОЛЬКО по алиасу TG (номер сообщения в столбце TG реестра), не по совпадению числа в тексте
              («4096 пикселей» не закрывает сообщение 4096, E02). Кандидат — не решение.
  reshit      решение по слову: пункты (disposition task|rule|reply|clarify, задача, основание). task — только на существующую задачу
              (FK; Z99 нет — отказ, ничего не записано); основание обязательно. Повтор того же решения — без изменений.
  nerazobrano слова без routing: старое «закрыто» (legacy) не считается решением — оно показывается отдельно. Считается последняя
              редакция слова: правка сообщения открывает его заново, прежняя редакция с её решением остаётся в истории.
  clarify     разбивка «уточнить» по уникальным сообщениям и причинам (аудит 16 п. 2): журнал → причина → сколько.

Решение пишет директор (один писатель, P-074); в тени — только предложения и проверки.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402


def prinyat(c, source, delivery, bot, chat, mid, kind, received):
    s.check(str(mid).isdigit() and int(mid) > 0, 'номер сообщения')
    return s.receive(c, source, delivery, bot, str(chat), str(mid), 1, kind, f'{bot}/{chat}/{mid}', received)


def kandidaty(c, mid):
    return [t for (t,) in c.execute("SELECT DISTINCT task FROM aliases WHERE namespace='TG' AND value=? ORDER BY task", (str(mid),))]


def reshit(c, msg, punkty):
    """punkty: [(disposition, task|None, basis)]. Одна транзакция вызывающего; ошибка — откат всего."""
    s.check(punkty, 'нет пунктов')
    for n, (disp, task, basis) in enumerate(punkty, 1):
        s.check(disp in ('task', 'rule', 'reply', 'clarify') and basis and basis.strip(), 'исход и основание обязательны')
        s.check((disp == 'task') == (task is not None), 'task ↔ задача')
        prev = c.execute('SELECT disposition,task,basis FROM routing WHERE msg=? AND item=?', (msg, n)).fetchone()
        if prev:
            s.check(prev == (disp, task, basis), 'решение уже другое — новая редакция входа, не правка')
            continue
        c.execute('INSERT INTO routing VALUES(?,?,?,?,?)', (msg, n, task, disp, basis))
        s.audit(c, 'routing', msg, item=n, disposition=disp, task=task)


ZADACHA = re.compile(r'(?<![\w])Z(\d+)(?![\d])')


def punkty_zakrytiya(c, adres, ref):
    """Закрытие старой системы (zhurnal-vladeltsa zakryt) → пункты routing. «план … · Zn …» → task Zn (есть в базе) или clarify
    (Zn нет — открыто, как велит комплект); «разобрано <пояснение>» → reply. Основание — адрес и строка журнала."""
    osn = f'закрыто старой системой ({ref}): {adres}'[:400]
    if adres.startswith('разобрано'):
        return [('reply', None, osn)]
    nomera = list(dict.fromkeys('Z' + n for n in ZADACHA.findall(adres)))
    if not nomera:
        return [('clarify', None, osn + ' — задача не названа')]
    return [('task', z, osn) if c.execute('SELECT 1 FROM tasks WHERE id=?', (z,)).fetchone() else ('clarify', None, osn + f' — {z} нет в базе')
            for z in nomera]


def privyazat_zakrytiya(c, batch=None):
    """Привязка закрытий журнала (legacy D05 «zakryt») к сообщениям inbox: по последнему закрытию каждого (бот, номер).
    batch — только закрытия этого среза (дозапись); None — все (разовая привязка старых записей). Решение уже есть и такое же — пропуск;
    другое — не переписывается (routing комплекта неизменяем), счёт «perekryto». Чата в строке закрытия нет: номер в нескольких чатах —
    не привязывается («neodnoznachno»); закрывается последняя редакция, записанная до закрытия. → счётчики."""
    import json
    from import_tekushchee import ZHURNALY, bot_zhurnala, stroka_ref
    q = (f"SELECT raw, ref, line, source FROM legacy WHERE source IN ({','.join('?' * len(ZHURNALY))}) AND raw LIKE '%\"zakryt\"%'"
         + (' AND batch=?' if batch else '') + ' ORDER BY rowid')
    posl = {}
    for raw, ref, line, src in c.execute(q, (*ZHURNALY, batch) if batch else tuple(ZHURNALY)):
        e = json.loads(raw)
        posl[(bot_zhurnala(src, e['bot']), str(e['id']))] = (e.get('adres') or '', f'{src}/{line}', line)   # журнал pakardev — свой бот (20.12)
    sch = dict(privyazano=0, uzhe=0, perekryto=0, net_soobshcheniya=0, neodnoznachno=0, task=0, reply=0, clarify=0)
    for (bot, mid), (adres, ref, line) in posl.items():
        red = [x for x in c.execute('SELECT id,chat,rev,body_ref FROM inbox WHERE bot=? AND mid=? ORDER BY rev DESC', (bot, mid))]
        if not red:
            sch['net_soobshcheniya'] += 1
            continue
        if len({x[1] for x in red}) > 1:
            sch['neodnoznachno'] += 1
            continue
        m = next((x for x in red if x[2] == 1 or stroka_ref(x[3]) < line), red[-1])
        punkty = punkty_zakrytiya(c, adres, ref)
        bylo = c.execute('SELECT disposition,task,basis FROM routing WHERE msg=? ORDER BY item', (m[0],)).fetchall()
        if bylo:
            sch['uzhe' if bylo == [tuple(p) for p in punkty] else 'perekryto'] += 1
            continue
        reshit(c, m[0], punkty)
        sch['privyazano'] += 1
        for p in punkty:
            sch[p[0]] += 1
    return sch


def nerazobrano(c):
    """→ [(msg_id, бот, номер, старое «закрыто» есть?)] слов без решения."""
    from import_tekushchee import zakryt_sql
    return [(i, b, int(m), bool(z)) for i, b, m, z in c.execute(
        f"""SELECT i.id,i.bot,i.mid,EXISTS(SELECT 1 FROM legacy l WHERE {zakryt_sql()})
           FROM inbox i WHERE NOT EXISTS(SELECT 1 FROM routing r WHERE r.msg=i.id AND r.disposition<>'clarify')
           AND NOT EXISTS(SELECT 1 FROM inbox n WHERE n.bot=i.bot AND n.chat=i.chat AND n.mid=i.mid AND n.rev>i.rev)
           ORDER BY CAST(i.mid AS INTEGER)""")]                     # clarify — открыто (kit 04 §5)


def clarify(c):
    """→ {soobshchenij: уникальных сообщений, punktov: строк, prichiny: {журнал: {причина: уникальных сообщений}}}."""
    from import_tekushchee import istochnik_bota
    vse, prichiny = set(), {}
    punktov = 0
    for msg, bot, basis in c.execute("""SELECT i.bot||'/'||i.chat||'/'||i.mid, i.bot, r.basis FROM routing r JOIN inbox i ON i.id=r.msg
                                        WHERE r.disposition='clarify'"""):
        punktov += 1
        vse.add(msg)
        hvost = basis.rsplit(' — ', 1)[-1]
        p = hvost if hvost == 'задача не названа' else 'задачи нет в базе' if hvost.endswith('нет в базе') else 'другое'
        prichiny.setdefault(istochnik_bota(bot), {}).setdefault(p, set()).add(msg)
    return dict(soobshchenij=len(vse), punktov=punktov, prichiny={k: {p: len(m) for p, m in sorted(v.items())} for k, v in sorted(prichiny.items())})


if __name__ == '__main__':
    import argparse
    import json
    a = argparse.ArgumentParser(description="разовая привязка закрытий журнала (старых записей) к routing")
    a.add_argument('cmd', choices=['privyazat', 'nerazobrano', 'clarify']); a.add_argument('db')
    x = a.parse_args()
    with s.tx(x.db, x.cmd != 'privyazat') as c:
        if x.cmd == 'clarify':
            print(json.dumps(clarify(c), ensure_ascii=False))
            sys.exit(0)
        if x.cmd == 'privyazat':
            print(json.dumps(privyazat_zakrytiya(c), ensure_ascii=False))
        n = nerazobrano(c)
        print(json.dumps(dict(nerazobrano=len(n), iz_nih_staroe_zakryto=sum(1 for *_, z in n if z)), ensure_ascii=False))
