#!/usr/bin/env python3
"""AD2 · СВОБОДНЫЕ РАБОЧИЕ БЕЗ ЗАДАЧИ (Z137 · (б)+(в); план Astra `T-20261226-nochnye-ozhidaniya/plan-astra-2.md`, владелец TG 5728 (б)(в), «395 согласен» TG 5734).

ЗАЧЕМ. 26.12 c6 и rab2 простаивали без задачи, пока владелец не спросил (TG 5696); директор узнал о простое от владельца. Прежний сторож (`rabochie.prostoi_stroki`)
говорил «простаивает» только с 30-й минуты, а пустую очередь не считал вовсе. Здесь — обязательство директора: свободный рабочий — красная строка с 5-й минуты, даже при пустой очереди.

ЧТО. Рабочий СВОБОДЕН, если окно ждёт ввода (`zhdyot`) или очищено (`pusto`), не ждёт ответа директора, не ждёт своей фоновой команды, и у него нет открытой задачи
(нет номера или задача уже не открыта в журнале задач/реестре). «Сдал и ждёт приёмки» с открытой задачей — не свободен (иначе поток ложных красных).
  • Начало простоя `svoboden_s` — ПОСТОЯННОЕ (таблица `svobodnye` в файле рабочих): после перезапуска AD2 и потери снимков не обнуляется; сверх того для `zhdyot`
    берётся более раннее начало по снимкам (`rabochie.prostoj_s`).
  • 5 мин — красная строка директору (с готовыми задачами, если есть; пусто — «очередь пуста: подготовить работу или записать причину»).
  • 10 мин без назначения — строка повторно и ЭСКАЛАЦИЯ СОВЕТНИКУ (в режиме vkl — вставка в окно советника; иначе только строка с пометкой).
  • Закрытие: окно стало в ходе/получило задачу → «назначено»; окно ушло → «окно пропало»; явное освобождение до срока (`osvobodit`) — тревог нет до срока.
  • СВЕРКА (в): независимо от выдачи тревог — любой свободный дольше 5 мин без записи тревоги в журнале тревог = «неисправность будильника» (строка директору).
  • Сводка: «🔴 Свободно 2 без задачи — c6 12 мин, rab2 8 мин. Директор уведомлён 08:05 UTC, назначения нет.» и список `рабочий / свободен с / минут / предложено / реакция / назначено`.

Режим — тот же `workers_v2` (off/ten/vkl): в ten тревоги пишутся с пометкой «[тень: не отправлено]» и ключами тени, совет не вызывается.

    svobodnye.py spisok [--rabochie FILE]                                    список свободных сейчас и закрытых за сутки
    svobodnye.py osvobodit <машина> <окно> --do ISO --prichina "почему"     обоснованное освобождение до срока (директор)
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE]

SVOBODEN_MIN = (5, 10)           # красная строка директору · повтор + советник
SVOBODNYE_SOST = ('zhdyot', 'pusto')
SOVETNIK_OKNO = ('common', 'common:sovetnik-remlab')
HRANIT_DNEJ = 30
SHEMA = """
CREATE TABLE IF NOT EXISTS svobodnye(
  epizod TEXT PRIMARY KEY, mashina TEXT NOT NULL, panel TEXT NOT NULL, okno TEXT NOT NULL, sessiya TEXT,
  svoboden_s TEXT NOT NULL, trevoga_ts TEXT, povtor_ts TEXT, sovetnik_ts TEXT, predlozheno TEXT,
  zakryto_ts TEXT, prichina_zakr TEXT, do_ts TEXT, prichina_osv TEXT);
"""


def _R():
    import rabochie as r        # лениво: rabochie сам подключает этот модуль
    return r


def gotovo(c):
    c.executescript(SHEMA)


def _iso(t):
    return t.isoformat(timespec='seconds')


def klyuch_okna(v):
    return f"{v['mashina']}/{v['panel']}/{v.get('sessiya') or ''}"


def svoboden(c, v, now, otkrytye=None):
    """(свободен?, начало простоя ISO | None). otkrytye — множество номеров открытых задач (журнал задач/реестр) | None — неизвестно (тогда свободен только «без номера»)."""
    R = _R()
    if v['sostoyanie'] not in SVOBODNYE_SOST or not v.get('sessiya') or v.get('zhdyot_s'):
        return False, None
    if v['sostoyanie'] == 'zhdyot' and R.fon_sost(c, v, now)[0]:
        return False, None
    zad = v.get('zadacha')
    if zad and (otkrytye is None or zad in otkrytye):
        return False, None
    s_ = R.prostoj_s(c, v) if v['sostoyanie'] == 'zhdyot' else None
    return True, s_


def _zakryt_ushedshih(c, ved, now):
    """Эпизоды, чьё окно уже не свободно: назначено / окно пропало. Машина, которую узел не прочитал, — эпизод остаётся (не «окна нет»)."""
    nevidno = {v['mashina'] for v in ved if v['sostoyanie'] == 'uzel'}
    po_klyuchu = {klyuch_okna(v): v for v in ved}
    for ep, m, panel, sid in c.execute('SELECT epizod, mashina, panel, sessiya FROM svobodnye WHERE zakryto_ts IS NULL').fetchall():
        v = po_klyuchu.get(f'{m}/{panel}/{sid or ""}')
        if v is not None and v['sostoyanie'] in SVOBODNYE_SOST:
            continue            # всё ещё ждёт/пусто: свободен ли — решает основной проход (может, получил задачу)
        if (v is None and m in nevidno) or (v is not None and v['sostoyanie'] == 'uzel'):
            continue
        pr = 'okno_propalo' if v is None or v['sostoyanie'] == 'propalo' else ('naznacheno' if v['sostoyanie'] == 'zanyat' else f"stalo_{v['sostoyanie']}")
        c.execute('UPDATE svobodnye SET zakryto_ts=?, prichina_zakr=? WHERE epizod=?', (_iso(now), pr, ep))


def stroki(c, ved, now, rezh, ten, otkrytye=None, ochered=None, sovetniku=None):
    """Основной проход сторожа (раз в минуту): новые эпизоды, закрытие ушедших, красные строки с 5 и 10 мин. ochered — список (задача, бриф) готовых работ | None;
    sovetniku(текст) → bool — доставка советнику (вызывается только в режиме vkl, раз на эпизод)."""
    R = _R()
    gotovo(c)
    out = []
    c.execute('DELETE FROM svobodnye WHERE zakryto_ts IS NOT NULL AND zakryto_ts < ?', (_iso(now - timedelta(days=HRANIT_DNEJ)),))
    _zakryt_ushedshih(c, ved, now)
    for v in ved:
        sv, s_ = svoboden(c, v, now, otkrytye)
        if not sv:
            continue
        kl = klyuch_okna(v)
        t = c.execute('SELECT epizod, svoboden_s, do_ts, trevoga_ts FROM svobodnye WHERE mashina=? AND panel=? AND sessiya=? AND zakryto_ts IS NULL',
                      (v['mashina'], v['panel'], v.get('sessiya') or '')).fetchone()
        if t is None:
            nach = min(x for x in (s_, _iso(now)) if x)            # постоянное начало: по снимкам, если они старше; иначе — когда впервые увидели
            ep = f'{kl}/{nach}'
            c.execute('INSERT OR IGNORE INTO svobodnye(epizod, mashina, panel, okno, sessiya, svoboden_s) VALUES(?,?,?,?,?,?)',
                      (ep, v['mashina'], v['panel'], v['okno'], v.get('sessiya') or '', nach))
            t = (ep, nach, None, None)
        ep, nach, do_ts, _ = t
        if do_ts and do_ts > _iso(now):
            continue            # явное освобождение до срока
        mn = int((now - R.dt(nach)).total_seconds() // 60)
        por = R.eskalaciya(c, 'svoboden', ep, [p for p in SVOBODEN_MIN if mn >= p], now, rezh)
        if not por:
            continue
        gde = f"{v['mashina']} · {v['okno']}"
        pred = (f"готовое: {ochered[0][0]} (бриф {ochered[0][1]})" if ochered else
                'очередь пуста — подготовить работу или записать причину, что работы нет' if ochered is not None else
                'выдать работу или записать причину, что её нет (очередь код не смотрел)')
        hh = nach[11:16]
        if por == SVOBODEN_MIN[0]:
            out.append(f'🔴 {gde} свободен без задачи {mn} мин (с {hh} UTC) — {pred} — порог {por} мин{ten}')
            c.execute('UPDATE svobodnye SET trevoga_ts=?, predlozheno=? WHERE epizod=?', (_iso(now), pred, ep))
        else:
            ok = False
            if rezh == 'vkl' and sovetniku:
                try:
                    ok = bool(sovetniku(f'🔴 {gde} свободен без задачи {mn} мин, директор не назначил работу — {pred}. Подскажи директору, что выдать.'))
                except Exception:  # noqa: BLE001 — сбой доставки советнику не должен ронять сторож
                    ok = False
            out.append(f'🔴🔴 {gde} свободен без задачи уже {mn} мин (с {hh} UTC), назначения нет — повторно директору; советнику '
                       + ('передано' if ok else 'не передано' + ('' if rezh == 'vkl' else ' (тень)')) + f' — порог {por} мин{ten}')
            c.execute('UPDATE svobodnye SET povtor_ts=?, sovetnik_ts=? WHERE epizod=?', (_iso(now), _iso(now) if ok else None, ep))
    out += sverka(c, ved, now, rezh, ten, otkrytye)
    return out


def sverka(c, ved, now, rezh, ten, otkrytye=None):
    """(в) Независимая сверка: каждый свободный дольше 5 мин должен иметь запись тревоги в журнале тревог (`trevogi`, ключ вида svoboden/…/5/режим).
    Нет записи — неисправность самого будильника (строка раз на эпизод)."""
    R = _R()
    out = []
    for v in ved:
        sv, _ = svoboden(c, v, now, otkrytye)
        if not sv:
            continue
        r = c.execute('SELECT epizod, svoboden_s, do_ts FROM svobodnye WHERE mashina=? AND panel=? AND sessiya=? AND zakryto_ts IS NULL',
                      (v['mashina'], v['panel'], v.get('sessiya') or '')).fetchone()
        if r is None:
            continue
        ep, nach, do_ts = r
        if do_ts and do_ts > _iso(now):
            continue
        mn = int((now - R.dt(nach)).total_seconds() // 60)
        if mn < SVOBODEN_MIN[0] + 1:      # минута на сам проход
            continue
        est = c.execute('SELECT 1 FROM trevogi WHERE vid=? AND obekt=? AND porog=? AND klyuch LIKE ?', ('svoboden', ep, SVOBODEN_MIN[0], f'%/{rezh}')).fetchone()
        if not est and R.trevoga(c, 'svoboden_sboj', ep, 0, now, rezh):
            out.append(f"❗ неисправность будильника: {v['mashina']} · {v['okno']} свободен {mn} мин, а записи тревоги нет — свободных не заметили{ten}")
    return out


def spisok(c, now, tolko_chtenie=False):
    """[{rabochij, svoboden_s, minut, predlozheno, reakciya, naznacheno}] — открытые эпизоды и закрытые за сутки; для сводки и «как увидим».
    tolko_chtenie — база открыта только на чтение (сводка): таблицу не создаём, нет её — ошибка вызывающему."""
    R = _R()
    if not tolko_chtenie:
        gotovo(c)
    out = []
    gran = _iso(now - timedelta(days=1))
    for ep, m, okno, nach, tr, pov, sov, pred, zk, pr, do_ts in c.execute(
            'SELECT epizod, mashina, okno, svoboden_s, trevoga_ts, povtor_ts, sovetnik_ts, predlozheno, zakryto_ts, prichina_zakr, do_ts FROM svobodnye '
            'WHERE zakryto_ts IS NULL OR zakryto_ts >= ? ORDER BY svoboden_s', (gran,)).fetchall():
        konec = R.dt(zk) if zk else now
        out.append(dict(rabochij=f'{m} · {okno}', svoboden_s=nach, minut=int((konec - R.dt(nach)).total_seconds() // 60), predlozheno=pred or '—',
                        reakciya=('советнику передано' if sov else 'повтор директору' if pov else 'директору сказано' if tr else '—'),
                        naznacheno=(pr if zk else 'нет'), do=do_ts, otkryt=not zk, zakryto=zk))
    return out


def svodka_stroka(sp, now=None):
    """«🔴 Свободно 2 без задачи — c6 12 мин, rab2 8 мин. Директору сказано, назначения нет.» | None — свободных нет.
    now — время обхода (срок освобождения сверяется с ним, не с часами; приёмка r7 п. 5); без него — часы (командная строка)."""
    now = now or datetime.now(timezone.utc)
    otkr = [x for x in sp if x['otkryt'] and not (x.get('do') and x['do'] > _iso(now))]
    if not otkr:
        return None
    imena = ', '.join(f"{x['rabochij'].split(' · ')[-1]} {x['minut']} мин" for x in otkr)
    uved = [x for x in otkr if x['reakciya'] != '—']
    kogda = ''
    return f'🔴 Свободно {len(otkr)} без задачи — {imena}. ' + ('Директору сказано, ' if uved else 'Директору ещё не сказано, ') + f'назначения нет{kogda}.'


def osvobodit(c, mashina, okno, do_ts, prichina):
    """Обоснованное освобождение: до срока тревог по окну нет. Действует на ОТКРЫТЫЙ эпизод окна (он появляется на первом проходе после освобождения рабочего,
    ≤ 1 мин) → число обновлённых эпизодов; 0 — окно сейчас не свободно, освобождать нечего."""
    gotovo(c)
    if not prichina or not prichina.strip():
        raise ValueError('нужна причина')
    n = c.execute('UPDATE svobodnye SET do_ts=?, prichina_osv=? WHERE mashina=? AND okno=? AND zakryto_ts IS NULL', (do_ts, prichina.strip(), mashina, okno)).rowcount
    return n


def dostavit_sovetniku(tekst, run=None):
    """Строка советнику вставкой в его окно (как строка директору: puls.skript). → True — вставлена."""
    import subprocess
    import puls
    run = run or subprocess.run
    mashina, okno = SOVETNIK_OKNO
    try:
        r = run(puls.komanda(mashina, puls.skript(okno, 'stroka', shapka='[сторож свободных AD2] ')), input=tekst, capture_output=True, encoding='utf-8', errors='replace', timeout=90)
    except (KeyError, OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def main(argv=None):
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('spisok')
    s.add_argument('--rabochie')
    o = sub.add_parser('osvobodit')
    o.add_argument('mashina')
    o.add_argument('okno')
    o.add_argument('--do', required=True)
    o.add_argument('--prichina', required=True)
    o.add_argument('--rabochie')
    x = a.parse_args(argv)
    R = _R()
    c = R.otkryt(x.rabochie or R.put())
    with c:
        if x.cmd == 'spisok':
            sp = spisok(c, datetime.now(timezone.utc))
            print('\n'.join(f"{e['rabochij']} | с {e['svoboden_s'][11:16]} | {e['minut']} мин | {e['predlozheno']} | {e['reakciya']} | {e['naznacheno']}" for e in sp) or 'свободных нет')
        else:
            print('освобождено окон:', osvobodit(c, x.mashina, x.okno, x.do, x.prichina))
    return 0


if __name__ == '__main__':
    sys.exit(main())
