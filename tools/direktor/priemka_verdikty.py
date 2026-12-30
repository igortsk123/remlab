#!/usr/bin/env python3
"""Z180-ochered-s10 (c6; план n1 п.10): вердикты приёмки — ведущему пачкой и эскалации, автопринятия по молчанию НЕТ.
ВЕРДИКТ = сданная («на приёмке») задача «<Z>-priemka[N]» (приёмку создаёт обход, ochered_rabochih.eto_priemka), у которой исходная Z всё ещё «на приёмке»: приёмщик сказал
«✔ PASS» / «CHANGES REQUIRED: …», а prinyat/vernut ведущий направления ещё не сделал. Возраст — от события «sdana» приёмки.
ВТОРОЙ ИСТОЧНИК (Z180-ochered-s11): закрытые проверки s5 (таблица priemka_proverka, status zakryta; vzyat_priemku → priemka_verdikt) — те же пачка, служебная и эскалации 10/20 мин; возраст от zakryta_t, итог из JSON
(PASS/CHANGES → PASS/CHANGES REQUIRED); ключ служебной задачи «verd sluzh s5:<Z>:<t>»; по одной Z — самый свежий вердикт из двух источников. Нет таблицы — только путь s3.
Что делает обход (раз в круг, очередь ТОЛЬКО на чтение; состояние — то же, что у пинков, ключи «verd …»):
  • пачка (≥ PACHKA_MIN мин с прошлой): ОДНА строка ведущему направления на все его ждущие вердикты — «ждут N вердиктов: Z… PASS 3 мин, Z… CHANGES REQUIRED 12 мин»;
  • служебная (вердикт старше SLUZH_MIN): ОДНА строка «[служебная задача] прими N вердиктов…» ведущему — по каждому вердикту один раз (ключ «verd sluzh <приёмка>:<время сдачи>»),
    новая служебная только если появился ещё не названный старый вердикт;
  • директору (старше DIR_MIN): ОДНА строка ❗ в ХОД на направление (не чаще DIR_RAZ_MIN — как остальные ❗ директору);
  • счётчик «вердикты приёмки ждут: N (старше 10 мин: M, старше 20 мин: K)» — в сводку обхода.
Сухо (--suho / проба): ничего не отправляется, состояние и очередь не пишутся. Ведущий не определён — строка «ведущий не определён», вердикт остаётся (в директору по 20 мин всё равно уйдёт).
Любой сбой чтения очереди — строка ошибки, обход идёт дальше. Модуль очередь не меняет никогда (ни prinyat, ни vernut, ни добавления)."""
import json
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402

PACHKA_MIN = 5
SLUZH_MIN = 10
DIR_MIN = 20
MAX_H = 48      # вердикт старше — не наш (брошенная задача), не шумим
DIR_RAZ_MIN = 30
KOROTKO = 8      # сколько вердиктов называть поимённо в строке; остальные — «и ещё N»


def itog_verdikta(tekst):
    """«✔ PASS …» → PASS; «CHANGES REQUIRED …» → CHANGES REQUIRED; иначе «?» (приёмщик сдал без вердикта словом)."""
    t = (tekst or '').strip()
    if re.match(r'^\W*PASS\b', t, re.I):
        return 'PASS'
    if re.match(r'^\W*CHANGES\s+REQUIRED\b', t, re.I):
        return 'CHANGES REQUIRED'
    return '?'


def verdikty(c, Q, teper, maks_chasov=MAX_H):
    """→ [dict(z, priemka, napr, itog, t, min, kto)] — вердикты, которые ждут ведущего; по одной (самой новой) на исходную Z, старейшие первыми. Ничего не пишет."""
    po_z = {}
    for r in c.execute("SELECT z, napr FROM zadachi WHERE sost='na_priemke' ORDER BY id").fetchall():
        m = re.fullmatch(r'(.+)-priemka(\d*)', r['z'])
        if not m or not Q.eto_priemka(c, r['z']):
            continue
        osn = c.execute('SELECT z, sost, napr FROM zadachi WHERE z=?', (m.group(1),)).fetchone()
        if osn is None or osn['sost'] != 'na_priemke':
            continue      # ведущий уже принял/вернул исходную — вердикт никого не ждёт
        ev = c.execute("SELECT t, kto, tekst FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (r['z'],)).fetchone()
        sd = c.execute("SELECT t FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (osn['z'],)).fetchone()
        if not ev or (sd and int(ev['t']) < int(sd['t'])):
            continue      # вердикт про прежнюю сдачу — после возврата Z сдана заново, ждёт новой приёмки
        vozr = teper - int(ev['t'])
        if vozr > maks_chasov * 3600:
            continue
        nom = int(m.group(2) or 1)
        d = dict(z=osn['z'], priemka=r['z'], napr=int(osn['napr']), itog=itog_verdikta(ev['tekst']), t=int(ev['t']), min=max(0, int(vozr // 60)), kto=Q.kto_norm(ev['kto'] or ''), nom=nom, istochnik='s3')
        if osn['z'] not in po_z or nom > po_z[osn['z']]['nom']:
            po_z[osn['z']] = d
    for d in verdikty_s5(c, Q, teper, maks_chasov):      # Z180-ochered-s11: второй источник — закрытые проверки s5; по одной Z остаётся самый свежий вердикт
        if d['z'] not in po_z or d['t'] >= po_z[d['z']]['t']:
            po_z[d['z']] = d
    return sorted(po_z.values(), key=lambda d: (d['t'], d['z']))


def itog_s5(verdikt_json):
    """Итог из JSON вердикта priemka_proverka: PASS | CHANGES → 'PASS' | 'CHANGES REQUIRED'; битый/пустой JSON или иной итог — «?» (как слово без вердикта у s3)."""
    try:
        itog = str(json.loads(verdikt_json or '')['itog']).strip().upper()
    except (ValueError, TypeError, KeyError):
        return '?'
    return {'PASS': 'PASS', 'CHANGES': 'CHANGES REQUIRED'}.get(itog, '?')


def verdikty_s5(c, Q, teper, maks_chasov=MAX_H):
    """Z180-ochered-s11: вердикты по пути s5 — проверка priemka_proverka status='zakryta', исходная Z ещё «на приёмке», версия проверки = id ПОСЛЕДНЕГО события «sdana» этой Z (вернули и сдали заново —
    вердикт про прежнюю версию не считается). Возраст — от zakryta_t, итог — из JSON вердикта. Ключ служебной задачи — «s5:<Z>» (не пересекается с ключами s3). Нет таблицы (старая база,
    сухая проба только на чтение) — пусто, без падения: остаётся один путь s3. Ничего не пишет."""
    try:
        rows = c.execute("SELECT p.z, p.versiya, p.proveryayushchij, p.zakryta_t, p.verdikt, z.napr FROM priemka_proverka p JOIN zadachi z ON z.z=p.z "
                         "WHERE p.status='zakryta' AND z.sost='na_priemke' ORDER BY p.id").fetchall()
    except sqlite3.OperationalError:
        return []
    out = {}
    for p in rows:
        if p['zakryta_t'] is None or Q.eto_priemka(c, p['z']):
            continue
        sd = c.execute("SELECT id FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (p['z'],)).fetchone()
        if not sd or int(sd['id']) != int(p['versiya']):
            continue      # вердикт про прежнюю сдачу — после возврата Z сдана заново
        vozr = teper - int(p['zakryta_t'])
        if vozr > maks_chasov * 3600:
            continue
        d = dict(z=p['z'], priemka='s5:' + p['z'], napr=int(p['napr']), itog=itog_s5(p['verdikt']), t=int(p['zakryta_t']), min=max(0, int(vozr // 60)), kto=Q.kto_norm(p['proveryayushchij'] or ''), nom=0, istochnik='s5')
        if p['z'] not in out or d['t'] >= out[p['z']]['t']:
            out[p['z']] = d
    return list(out.values())


def schetchik(vs):
    """→ (всего, старше SLUZH_MIN, старше DIR_MIN)"""
    return len(vs), sum(1 for v in vs if v['min'] >= SLUZH_MIN), sum(1 for v in vs if v['min'] >= DIR_MIN)


def stroka_schetchika(vs):
    n, a, b = schetchik(vs)
    return f'вердикты приёмки ждут: {n} (старше {SLUZH_MIN} мин: {a}, старше {DIR_MIN} мин: {b})'


def _perechen(vs):
    chast = [f'{v["z"]} {v["itog"]} {v["min"]} мин' for v in vs[:KOROTKO]]
    return ', '.join(chast) + (f' и ещё {len(vs) - KOROTKO}' if len(vs) > KOROTKO else '')


def reshit(vs, sost, teper):
    """Чистая функция: что надо сказать СЕЙЧАС. → [dict(vid, napr, tekst, kl, zs)]; vid: 'pachka' (ведущему) | 'sluzhebnaya' (ведущему) | 'direktoru' (kl — ключ состояния ХОД).
    Состояние не меняет: отметки ставит вызывающий после успешной отправки (не дошло — повторится в следующий круг)."""
    rows = []
    for napr in sorted({v['napr'] for v in vs}):
        mine = [v for v in vs if v['napr'] == napr]
        # служебная: вердикты старше SLUZH_MIN, о которых ещё не говорили служебной
        novye = [v for v in mine if v['min'] >= SLUZH_MIN and not sost.get(_kl_sluzh(v))]
        if novye:
            rows.append(dict(vid='sluzhebnaya', napr=napr, zs=[v['z'] for v in novye], kl=[_kl_sluzh(v) for v in novye],
                             tekst=f'[служебная задача] №{napr}: прими {len(novye)} {_slovo(len(novye))} приёмки — {_perechen(novye)}. По каждой: прочитай вердикт в сдаче «<Z>-priemka», затем prinyat (PASS) или vernut (CHANGES REQUIRED). '
                                   'Сами вердикты не принимаются по молчанию.'))
        # пачка: раз в PACHKA_MIN мин, если не сказали служебную в этот же круг (служебная уже содержит перечень)
        if not novye and teper - float(sost.get(f'verd pachka {napr}', 0) or 0) >= PACHKA_MIN * 60:
            rows.append(dict(vid='pachka', napr=napr, zs=[v['z'] for v in mine], kl=f'verd pachka {napr}',
                             tekst=f'[вердикты приёмки] №{napr}: ждут решения {len(mine)} {_slovo(len(mine))}: {_perechen(mine)}. prinyat / vernut — ваши, по молчанию не принимается.'))
        starye = [v for v in mine if v['min'] >= DIR_MIN]
        if starye:
            rows.append(dict(vid='direktoru', napr=napr, zs=[v['z'] for v in starye], kl=f'verd-dir {napr}',
                             tekst=f'❗ №{napr}: {len(starye)} {_slovo(len(starye))} приёмки ждут ведущего больше {DIR_MIN} мин (старейший {starye[0]["z"]} — {starye[0]["min"]} мин): {_perechen(starye)}'))
    return rows


def _slovo(n):
    return 'вердикт' if n % 10 == 1 and n % 100 != 11 else 'вердикта' if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else 'вердиктов'


def _kl_sluzh(v):
    return f'verd sluzh {v["priemka"]}:{v["t"]}'


def verdikty_kruga(vs, ved, zapusk, sost, teper, suho=False):
    """Отправка по reshit(). → [dict(vid, napr, zs, tekst, itog)]. suho — ничего не шлёт и не отмечает. Пачка и служебная — ведущему направления (komanda_pinka, «занято» не мешает), директору — ХОД."""
    out = []
    dir_stroki = []
    for r in reshit(vs, sost, teper):
        if r['vid'] == 'direktoru':
            dir_stroki.append((r['kl'], r['tekst'], r))
            continue
        adr = ved.get(str(r['napr']))
        if not adr:
            out.append(dict(r, itog='ведущий не определён'))
            continue
        if suho:
            out.append(dict(r, itog='сухо: отправил бы'))
            continue
        rc = zapusk(adr[0], O.komanda_pinka(adr[1], r['tekst'], zanyato_ok=True), '')
        if rc == 0:
            for k in (r['kl'] if isinstance(r['kl'], list) else [r['kl']]):
                sost[k] = teper
            if r['vid'] == 'sluzhebnaya':
                sost[f'verd pachka {r["napr"]}'] = teper      # служебная уже перечислила всё — пачка этого круга не нужна
        out.append(dict(r, itog='отправлено ведущему' if rc == 0 else f'не дошло (код {rc})'))
    if dir_stroki:
        if suho:
            out += [dict(r, itog='сухо: записал бы в ХОД') for _, _, r in dir_stroki]
        else:
            itogi = O.pisat_direktoru([(kl, tx) for kl, tx, _ in dir_stroki], zapusk, sost, teper, raz_min=DIR_RAZ_MIN)
            out += [dict(r, itog=it[1]) for (_, _, r), it in zip(dir_stroki, itogi)]
    return out


def verdikty_obhoda(ved, zapusk, sost, teper, suho=False):
    """Обёртка для main: очередь — только на router и только на чтение; любой сбой — строка ошибки, обход идёт дальше. → (строки, счётчик-строка, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None, None
        vs = verdikty(Q.otkryt_chtenie(), Q, teper)
        return verdikty_kruga(vs, ved, zapusk, sost, teper, suho=suho), stroka_schetchika(vs), None
    except Exception as e:      # noqa: BLE001
        return [], None, f'{type(e).__name__}: {e}'[:200]
