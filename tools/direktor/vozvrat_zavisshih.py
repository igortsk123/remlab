#!/usr/bin/env python3
"""Z180-f3-vozvrat-zavisshih (r14; находка проверок Astra, условие 2): возврат КОДОМ задачи, которую обход взял за окном (метка выдачи) и не довёл до окна.

Зачем. Выдача закрепляет задачу за окном одной записью в базе, а строку окну шлёт ПОСЛЕ. Если обход погиб жёстко (kill, обрыв питания) между этими шагами, задача осталась «взята»
за окном, которое о ней не знает: двойной выдачи и потери нет, но окно простаивает, а возвращал её только человек (`zastoyalis` + `osvobodit`).

Что делает. Для каждой задачи в состоянии «взята» (без пометки «жду») возвращает её в готовые (`osvobodit`, автор «obhod»), если ВСЁ верно:
  1. последнее событие задачи — «взята» с меткой выдачи (`Q.METKA_VYDACHA`, задачу взял обход, а не окно само) и автор события = нынешний исполнитель; после него ни шага, ни «жду», ни сдачи;
  2. с этого события прошло ≥ `VOZVRAT_MIN` мин (20);
  3. тишина в ХОД: за это время нет ни одной строки с именем окна (целым словом) и ни одной с номером Z — строка «ВЫДАЧА окно: Z…», которую обход пишет после удачной отправки, и любая строка самого окна
     означают, что окно в курсе: такую НЕ трогаем (если строка не дошла — это не «зависшая», а «ответ не получен», про неё ведущему уже написано);
  4. окно найдено среди окон обхода и сейчас стоит без работы (`vid=prostoj`); окна нет в списке (панель не прочитана / машина не отвечает) или оно в работе — не трогаем (ложный возврат хуже простоя);
  5. ХОД прочитан (пустой текст — выходим, как прежняя выдача).
Направление должно быть включено в `vydacha-napr.txt` (так же, как выдача): нет — только строка «сухо: вернул бы». `suho=True` — очередь только на чтение, ничего не пишется.
Возвращённую задачу в том же круге может взять любое подходящее окно (выдача идёт следом). Откат: метка выдачи есть только у задач, выданных кодом; `vydacha-vkl off` их и так освобождает.
Паузы «60 мин» после возврата НЕТ (её не требовалось и в коде её нет). Зацикливания не будет и без неё: выдача снова берёт возвращённую задачу новым событием «взята» — отсчёт 20 мин идёт заново, а при удачной
отправке выдача пишет в ХОД «ВЫДАЧА окно: Z…» — эта строка глушит возврат. Повтор «выдала → процесс погиб → вернули» возможен только при повторных жёстких гибелях и не чаще раза в 20 мин.
Оговорка: «тишина» оценивается по хвосту ХОД, который читает обход (≈1500 строк, около 5 часов при нынешнем темпе); задача, зависшая дольше, считается тихой, даже если окно писало о ней раньше."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402

VOZVRAT_MIN = 20


def _tishina(hod_tekst, kto, z, seichas, minut):
    """True — за последние `minut` мин в ХОД нет строк с именем окна и с номером Z."""
    rx_kto = re.compile(r'(?<![\w-])' + re.escape(kto) + r'(?![\w-])', re.I)
    rx_z = re.compile(r'(?<![\w-])' + re.escape(z) + r'(?![\w-])', re.I)
    for ln in (hod_tekst or '').splitlines():
        ln = ln.strip()
        m = O.HOD_VREMYA.match(ln)
        if not m:
            continue
        if (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 > minut:
            continue
        if rx_kto.search(ln) or rx_z.search(ln):
            return False
    return True


def vozvrat_zavisshih(stroki, hod_tekst, teper, Q, c, vkl=None, suho=False, minut=VOZVRAT_MIN):
    """→ [dict(okno, z, napr, minut, itog, hod)]: по строке на каждую найденную зависшую (в suho — «сухо: вернул бы»)."""
    if not hod_tekst:
        return []
    razresheno = vkl if vkl is not None else O.vydacha_vkl()
    seichas = O.minuta_londona(teper)
    rows = []
    okna = {}
    for s in stroki:
        okna.setdefault(Q.kto_norm(O.korotkoe(s['okno'])), s)
    for r in c.execute("SELECT * FROM zadachi WHERE sost='vzyata' AND COALESCE(zhdet_prichina,'')='' ORDER BY id"):
        kto = Q.kto_norm(r['ispolnitel'])
        ev = c.execute("SELECT * FROM sobytiya WHERE z=? ORDER BY id DESC LIMIT 1", (r['z'],)).fetchone()
        if not ev or ev['dejstvie'] != 'vzyata' or (ev['tekst'] or '') != Q.METKA_VYDACHA or Q.kto_norm(ev['kto']) != kto:
            continue
        prosh = (int(teper) - int(ev['t'])) // 60
        if prosh < minut:
            continue
        if not _tishina(hod_tekst, kto, r['z'], seichas, min(prosh + 1, 24 * 60 - 1)):
            continue
        s = okna.get(kto)
        if s is None or s.get('vid') != 'prostoj':
            continue
        napr = str(r['napr'])
        row = dict(okno=kto, z=r['z'], napr=napr, minut=prosh, itog='', hod=None)
        rows.append(row)
        pochemu = f'взята обходом {prosh} мин назад, в ХОД про окно и про задачу тишина, окно стоит без работы'
        vklyucheno = bool(razresheno) and ('all' in razresheno or napr in razresheno)
        if suho or not vklyucheno:
            row['itog'] = f'сухо: вернул бы {r["z"]} ({pochemu})' + ('' if suho else f' — направление {napr} не включено (vydacha-napr)')
            continue
        try:
            Q.osvobodit(c, r['z'], 'obhod', f'возврат: {pochemu}', teper=int(teper))
        except Q.OcheredError as e:
            row['itog'] = f'не возвращена: {e}'
            continue
        row['itog'] = 'возвращена в готовые'
        row['hod'] = f'ВОЗВРАТ {kto}: {r["z"]} — {pochemu}; снова готова, ведущему ничего не нужно'
    return rows


def vozvrat_obhoda(stroki, hod_tekst, teper, suho=False):
    """Обёртка для main: очередь — только на router; любой сбой — в строку, обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        return vozvrat_zavisshih(stroki, hod_tekst, teper, Q, (Q.otkryt_chtenie() if suho else Q.otkryt()), suho=suho), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]
