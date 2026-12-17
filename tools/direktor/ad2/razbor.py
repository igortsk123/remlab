#!/usr/bin/env python3
"""AD2 · РАЗБОР ВХОДЯЩИХ (routing этапа 3; E01–E03; T-20261217-ai-director-2 §2 п. 1).

  prinyat     независимый вход (копия журнала или имитатор): ключ содержимого бот/чат/номер — та же доставка дважды не удваивает
              вход, тот же номер в другом чате — отдельная запись (store.receive комплекта).
  kandidaty   задачи-кандидаты слова — ТОЛЬКО по алиасу TG (номер сообщения в столбце TG реестра), не по совпадению числа в тексте
              («4096 пикселей» не закрывает сообщение 4096, E02). Кандидат — не решение.
  reshit      решение по слову: пункты (disposition task|rule|reply|clarify, задача, основание). task — только на существующую задачу
              (FK; Z99 нет — отказ, ничего не записано); основание обязательно. Повтор того же решения — без изменений.
  nerazobrano слова без routing: старое «закрыто» (legacy) не считается решением — оно показывается отдельно.

Решение пишет директор (один писатель, P-074); в тени — только предложения и проверки.
"""
import os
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


def nerazobrano(c):
    """→ [(msg_id, бот, номер, старое «закрыто» есть?)] слов без решения."""
    return [(i, b, int(m), bool(z)) for i, b, m, z in c.execute(
        """SELECT i.id,i.bot,i.mid,EXISTS(SELECT 1 FROM legacy l WHERE l.source='D05' AND l.ref=i.mid AND l.raw LIKE '%"zakryt"%')
           FROM inbox i WHERE NOT EXISTS(SELECT 1 FROM routing r WHERE r.msg=i.id) ORDER BY CAST(i.mid AS INTEGER)""")]
