#!/usr/bin/env python3
"""Z180-ochered-s18 (c7; директор 20:18): окну, которое ВЗЯЛО задачу и ≥ 60 мин не пишет про неё в ХОД, обход шлёт одну служебную строку «пометь ждёт или сдай».

Зачем. Взятая (`sost=vzyata`) задача без пометки «жду» занимает место окна (индекс u_okno_aktivnaya) и считается «в работе», хотя ведущий по ХОД её не видит:
окно может простаивать, держа задачу молча. Возврат невзятой за 20 мин (`vozvrat_zavisshih`, метка выдачи) этого случая не покрывает — там окно НЕ знает о задаче;
здесь окно знает, но молчит. Код ничего не освобождает и не снимает — только будит окно строкой с тремя выходами: `zhdet` / `sdat` / `osvobodit`.

Машины из `pinok-propusk.txt` (`propusk`: лимит недели ≥ 97 %, ночное правило) не пингуем — как лестницу и выдачу: окно такой машины попадает в счётчик, но строка не шлётся (`машина в propusk — не пишу`).
Имя окна в ХОД: целым словом само имя (`a5w1`) или без суффикса `wN` (`a5`) — окна a5w1/a5w2 пишут в ХОД как «a5».

Условия (все сразу):
  1. задача `vzyata`, `zhdet_prichina` пуст; с её последнего события (взятие, шаг и т. п.) прошло ≥ `BEZ_RABOTY_MIN` мин (60);
  2. в ХОД за последние 60 мин нет ни одной строки, где целым словом есть и имя окна, и номер Z (любая: ВЗЯЛ, шаг, СДАЛ, ВЫДАЧА, вопрос);
  3. окно найдено среди окон обхода и стоит без работы (`vid=prostoj`); занятое, пропавшее с панели и ведущее направления (`ved`) — тишина;
  4. на пару окно+Z прошлая строка была ≥ `RAZ_MIN` мин назад (30); отметка — `sost['vbr <окно> <Z>']`, ставится только при удачной отправке;
  5. ХОД прочитан (пустой — выходим: ложный пинок хуже тишины).
Сброс: пара перестала быть «взятой без работы» (zhdet, сдача, освобождение, строка окна в ХОД) — отметка снимается, следующая такая же ситуация снова даёт строку сразу.
`suho=True` — очередь только на чтение, окну ничего не шлёт, `sost` не трогает.
Число пар «взята без работы» (включая те, где окно занято и строка не нужна) отдаётся в сводку директора: `schetchik()`."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402

BEZ_RABOTY_MIN = 60
RAZ_MIN = 30
PREFIKS = 'vbr '


def _imena_okna(kto):
    """Имена, под которыми окно пишет в ХОД: своё и без суффикса wN (a5w1 → a5)."""
    return {kto, re.sub(r'w\d+$', '', kto)}


def _est_stroka_okna(hod_tekst, kto, z, seichas, minut):
    """True — за последние `minut` мин в ХОД есть строка, где целым словом и имя окна (своё или без суффикса wN), и Z."""
    rx_kto = re.compile(r'(?<![\w-])(?:' + '|'.join(re.escape(n) for n in sorted(_imena_okna(kto))) + r')(?![\w-])', re.I)
    rx_z = re.compile(r'(?<![\w-])' + re.escape(z) + r'(?![\w-])', re.I)
    for ln in (hod_tekst or '').splitlines():
        ln = ln.strip()
        m = O.HOD_VREMYA.match(ln)
        if not m:
            continue
        if (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 > minut:
            continue
        if rx_kto.search(ln) and rx_z.search(ln):
            return True
    return False


def tekst_okna(kto, z, minut):
    return (f'[служебная] {z} взята вами {minut} мин назад, а в ХОД про неё от вас нет строки. Пометьте одно из двух: '
            f'жду — `ochered-rabochih zhdet {z} --kto {kto} <причина>`; или закончили — `ochered-rabochih sdat {z} --kto {kto} <результат>` '
            f'(не ваша или не сделаете — `ochered-rabochih osvobodit {z} --kto {kto}`). Работаете — одной строкой в ХОД «шаг {z} · что делаете». '
            f'Перед zhdet и osvobodit (10 мин и дольше) — `ochered-rabochih shag {z} --kto {kto} <что сделано, где результат, что дальше>`: без шага очередь откажет.')


def vzyata_bez_raboty(stroki, ved, hod_tekst, teper, Q, c, sost, zapusk=None, suho=False, minut=BEZ_RABOTY_MIN, raz_min=RAZ_MIN, propusk=()):
    """→ [dict(okno, z, napr, minut, pishem, itog)]: по строке на каждую пару «взята без работы» (pishem — окну надо писать); окну пишет, если не suho."""
    if not hod_tekst:
        return []
    seichas = O.minuta_londona(teper)
    vedushchie = {Q.kto_norm(O.korotkoe(v[1])) for v in (ved or {}).values() if v and len(v) > 1}
    okna = {}
    for s in stroki:
        okna.setdefault(Q.kto_norm(O.korotkoe(s['okno'])), s)
    rows = []
    derzhim = set()      # ключи пар, которые и сейчас «взяты без работы» (остальные отметки сбрасываем)
    for r in c.execute("SELECT * FROM zadachi WHERE sost='vzyata' AND COALESCE(zhdet_prichina,'')='' ORDER BY id"):
        kto = Q.kto_norm(r['ispolnitel'])
        ev = c.execute("SELECT t FROM sobytiya WHERE z=? ORDER BY id DESC LIMIT 1", (r['z'],)).fetchone()
        poslednee = int(ev['t']) if ev else 0      # любой шаг, жду, сдача и взятие — события; отдельный shag_t не нужен
        if not poslednee:
            continue
        prosh = (int(teper) - poslednee) // 60
        if prosh < minut:
            continue
        if _est_stroka_okna(hod_tekst, kto, r['z'], seichas, minut):
            continue
        klyuch = f'{PREFIKS}{kto} {r["z"]}'
        derzhim.add(klyuch)
        row = dict(okno=kto, z=r['z'], napr=str(r['napr']), minut=prosh, pishem=False, itog='')
        rows.append(row)
        s = okna.get(kto)
        if kto in vedushchie:
            row['itog'] = 'окно-ведущий — не пишу'
        elif s is None:
            row['itog'] = 'окна нет на панели — не пишу'
        elif s.get('mashina') in propusk:
            row['itog'] = 'машина в propusk — не пишу'
        elif s.get('vid') != 'prostoj':
            row['itog'] = 'окно занято — не пишу'
        elif teper - float(sost.get(klyuch, 0) or 0) < raz_min * 60:
            row['itog'] = f'писали меньше {raz_min} мин назад'
        else:
            row['pishem'] = True
            if suho or zapusk is None:
                row['itog'] = 'сухо: написал бы окну'
            else:
                rc = zapusk(s['mashina'], O.komanda_pinka(s['okno'], tekst_okna(kto, r['z'], prosh)), '')
                if rc == 0:
                    sost[klyuch] = teper
                    row['itog'] = 'написано окну'
                else:
                    row['itog'] = f'не дошло (код {rc})'
    if not suho:
        for k in [k for k in sost if isinstance(k, str) and k.startswith(PREFIKS) and k not in derzhim]:
            del sost[k]
    return rows


def schetchik(rows):
    """Строка для сводки директора: число пар «взята без работы 60+ мин»."""
    n = len(rows or [])
    return 'взятых без работы 60+ мин: ' + (f'{n} ({", ".join(r["okno"] + " " + r["z"] for r in rows[:6])}' + (' …' if n > 6 else '') + ')' if n else 'нет')


def vzyata_obhoda(stroki, ved, hod_tekst, zapusk, sost, teper, suho=False, propusk=()):
    """Обёртка для main: очередь — только на router и только на чтение; любой сбой — в строку, обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        return vzyata_bez_raboty(stroki, ved, hod_tekst, teper, Q, Q.otkryt_chtenie(), sost, zapusk=zapusk, suho=suho, propusk=propusk), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]
