#!/usr/bin/env python3
"""AD2 · G: РЕПЕТИЦИЯ ОТКАТА по kit/MIGRATION.md «Возврат» (T-20261217-ai-director-2 G). Только копии теневой базы.

  0. Резерв до переключения — штатный SQLite backup (MIGRATION п. 2), проверка копии.
  1. «Переключение» копии: active, новая сессия; в пути — выпуск отправлен (inflight) и выпуск в очереди.
  2. Сбой → заморозка выдачи: draining (триггер комплекта pause_queued: очередь → withdrawn/review). Записаны время, версия
     (epoch/instance), последняя успешная операция.
  3. Дельта после резерва — число событий history сверх резерва (что переносить вручную).
  4. Внешние эффекты — по журналу получателя (имитатор): ответ на inflight неизвестен → lost → квитанция получателя → confirmed.
     До этого активация отвергается («unfinished external action»).
  5. Восстановление базы из резерва в изолированную папку: integrity/fk/счёт; recovery → active с ТЕМ ЖЕ instance отвергнут
     (триггер комплекта: «handover» / «new instance required»), с новым instance и сессией — проходит (только на копии, для доказательства порядка).
  6. Новый путь выключен: копия оставлена в recovery; прежний исполнитель (директор algor) не трогался — AD2 не пишет живые файлы,
     не шлёт в tmux и Telegram (статическая проверка — tests/test_ad2_g_otkat.py).

    python g_otkat.py ТЕНЕВАЯ_БАЗА ПАПКА
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import d_repeticiya as rep  # noqa: E402
import dispatcher as d  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402


def otkaz(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001 — IntegrityError подменённого sqlite или Conflict
        return str(e)
    return None


def repeticiya(ten, papka):
    papka = Path(papka)
    papka.mkdir(parents=True, exist_ok=True)
    rezerv, rabochaya, vosst = papka / 'rezerv.sqlite', papka / 'pereklyuchena.sqlite', papka / 'vosstanovlena.sqlite'
    s.check(not rezerv.exists(), 'папка отката уже использована')
    it = {'rezerv_schet': rep.bekap(ten, rezerv)}
    with s.tx(rezerv, True) as c:
        seq0 = c.execute('SELECT max(seq) FROM history').fetchone()[0]
        inst0 = c.execute('SELECT instance FROM project').fetchone()[0]
    rep.bekap(rezerv, rabochaya)
    facts = {k: 'otkat' for k in d.SOURCES}
    at = lambda iso: datetime.fromisoformat(iso).astimezone(timezone.utc)   # noqa: E731
    with s.tx(rabochaya) as c:
        c.execute("UPDATE project SET mode='active',session='novyj-1',epoch=epoch+1")
        t = s.token(c)
        tekst = '\n'.join(sv.sobrat(c, at('2026-12-18T09:02:00+00:00')))
        d.observe(c, t, at('2026-12-18T09:02:00+00:00'), 'timer', facts)
        r1 = d.release(c, t, at('2026-12-18T09:03:00+00:00'), freeze=rep.freezer(tekst, at('2026-12-18T09:03:00+00:00')))
        d.claim_report(c, t, r1, at('2026-12-18T09:03:00+00:00'))                     # отправлено, ответа нет (inflight)
    # 2. сбой → заморозка
    with s.tx(rabochaya) as c:
        s.drain(c, t)
        it['zamorozka'] = dict(vremya='2026-12-18T09:04:00Z', epoch=t[1], instance=t[0][:8],
                               poslednyaya_uspeshnaya=c.execute("SELECT subject FROM history WHERE kind='sending' ORDER BY seq DESC LIMIT 1").fetchone()[0][-12:],
                               dostavki=dict(c.execute('SELECT state,count(*) FROM deliveries GROUP BY state').fetchall()))
    # 3. дельта после резерва
    with s.tx(rabochaya, True) as c:
        it['delta_sobytiy'] = c.execute('SELECT count(*) FROM history WHERE seq>?', (seq0,)).fetchone()[0]
    # 4. внешние эффекты по журналу получателя
    with s.tx(rabochaya) as c:
        c.execute("UPDATE project SET mode='recovery'")
    it['aktivaciya_do_sverki'] = otkaz(lambda: _aktivirovat(rabochaya, 'novaya-2', novyj_instance=True))
    with s.tx(rabochaya) as c:
        d.lost(c, r1)
        d.receipt(c, r1, d.TARGET, 'poluchatel-msg-1')                                # получатель подтвердил: сообщение было
        it['vneshnie_effekty'] = dict(c.execute('SELECT state,count(*) FROM deliveries GROUP BY state').fetchall())
    # 5. восстановление базы из резерва в изолированную папку
    it['vosst_schet'] = rep.bekap(rezerv, vosst)
    with s.tx(vosst) as c:
        c.execute("UPDATE project SET mode='recovery'")
    it['vosst_tot_zhe_instance'] = otkaz(lambda: _aktivirovat(vosst, 'vosst-1', novyj_instance=False))
    it['vosst_novyj_instance'] = otkaz(lambda: _aktivirovat(vosst, 'vosst-1', novyj_instance=True))
    with s.tx(vosst) as c:
        it['vosst_rezhim'] = c.execute('SELECT mode,instance<>? FROM project', (inst0,)).fetchone()
        c.execute("UPDATE project SET mode='recovery'")                               # 6. новый путь снова выключен
    with s.tx(rabochaya, True) as c:
        it['pereklyuchena_rezhim'] = c.execute('SELECT mode FROM project').fetchone()[0]
        s.check(c.execute('PRAGMA integrity_check').fetchall() == [('ok',)] and not c.execute('PRAGMA foreign_key_check').fetchall())
    with s.tx(ten, True) as c:
        it['tenevaya_rezhim'] = c.execute('SELECT mode FROM project').fetchone()[0]
    (papka / 'itog-otkata.json').write_text(json.dumps(it, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    return it


def _aktivirovat(db, sessiya, novyj_instance):
    with s.tx(db) as c:
        if novyj_instance:
            c.execute("UPDATE project SET mode='active',session=?,instance=?,epoch=epoch+1", (sessiya, s.uid()))
        else:
            c.execute("UPDATE project SET mode='active',session=?,epoch=epoch+1", (sessiya,))


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('ten'); a.add_argument('papka')
    x = a.parse_args()
    print(json.dumps(repeticiya(x.ten, x.papka), ensure_ascii=False, indent=1, default=str))
