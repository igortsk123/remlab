#!/usr/bin/env python3
"""Z180-ochered-s3 (r14; план n1 п.3): приёмка ЗАДАЧАМИ. Сданная задача (на приёмке) без решения ≥ PRIEMKA_MIN мин → код кладёт в очередь НАПРАВЛЕНИЯ СДАВШЕГО задачу «<Z>-priemka»
с брифом «[приёмка] <Z> · фаза приёмки …» (первая строка — для сторожа окон; в брифе кто и когда сдал, SHA/результат из сдачи, что делать). Свободное окно берёт её как любую готовую
(пул окон или `ochered-rabochih vzyat`); вердикт ✔ / CHANGES REQUIRED — строкой ведущему направления, приняет (prinyat/vernut) ведущий.

Правила (все проверены тестами):
  • создаётся только для задачи в состоянии «на приёмке» (принятая и возвращённая — нет), которую сдали не раньше PRIEMKA_MAX_H и не позже PRIEMKA_MIN мин назад;
  • без дублей: если «<Z>-priemka…» создана после последней сдачи Z — второй не будет (в любом состоянии, даже принятая); после возврата и новой сдачи Z — новая «-priemka2», «-priemka3»…;
  • приёмка приёмки не создаётся (имя «…-priemka[N]»);
  • исполнитель своей задачи приёмку не берёт: очередь (`vzyat`, `vzyat_z`) и расчёт пула (`ne_okno`) его пропускают;
  • приоритет = приоритету сданной задачи; не более PRIEMKA_ZA_KRUG новых за круг;
  • включено только для направлений из `vydacha-napr.txt` (как выдача); иначе / --suho — только строка «сухо: создал бы …», очередь открывается на чтение.
Откат: `ochered-rabochih snyat <Z>-priemka …` по каждой созданной (создаёт их автор события «obhod») либо `vydacha-vkl off`; поведение остальной очереди модуль не меняет."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obhod_rabochie as O  # noqa: E402

PRIEMKA_MIN = 15
PRIEMKA_MAX_H = 48
PRIEMKA_ZA_KRUG = 20
KTO = 'obhod'


def _brief(z, napr, kto_sdal, t_sdachi, rezultat, teper):
    minut = max(0, int((teper - t_sdachi) // 60))
    return (f'[приёмка] {z} · фаза приёмки (сдал {kto_sdal} {minut} мин назад)\n'
            f'Принять сданную задачу {z} (направление {napr}) по .claude/rules/review-checklist.md: SHA/отчёт — из сдачи ниже, проверки на итоговом дереве, живое смотреть самой.\n'
            f'Вердикт «✔ PASS» или «CHANGES REQUIRED: что именно» — строкой ведущему направления {napr} (и в ХОД); prinyat/vernut делает ведущий. Исполнителю {kto_sdal} эта задача не выдаётся.\n'
            f'Сдача: {(rezultat or "(результат не записан)")[:600]}')


def nuzhnye(c, Q, teper, minut=PRIEMKA_MIN, maks_chasov=PRIEMKA_MAX_H):
    """→ [dict(z, napr, prioritet, kto, t, rezultat, imya)] — сданные без приёмки, которым пора. Ничего не пишет."""
    out = []
    for r in c.execute("SELECT * FROM zadachi WHERE sost='na_priemke' ORDER BY id").fetchall():
        z = r['z']
        if re.search(r'-priemka\d*$', z):
            continue      # приёмка приёмки не бывает
        ev = c.execute("SELECT t, kto, tekst FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (z,)).fetchone()
        if not ev:
            continue
        vozr = teper - ev['t']
        if vozr < minut * 60 or vozr > maks_chasov * 3600:
            continue
        # «<Z>-priemka», «<Z>-priemka2»…: если какая-то создана после последней сдачи — эту сдачу уже приняли в работу
        imena = c.execute("SELECT z, sozd_t FROM zadachi WHERE z=? OR z GLOB ?", (z + '-priemka', z + '-priemka[0-9]*')).fetchall()
        imena = [x for x in imena if re.fullmatch(re.escape(z) + r'-priemka\d*', x['z'])]
        if any(int(x['sozd_t']) >= int(ev['t']) for x in imena):
            continue
        zanyato = {x['z'] for x in imena}
        n, imya = 1, z + '-priemka'
        while imya in zanyato:
            n += 1
            imya = f'{z}-priemka{n}'
        out.append(dict(z=z, napr=int(r['napr']), prioritet=int(r['prioritet']), kto=Q.kto_norm(r['ispolnitel'] or ev['kto']), t=int(ev['t']), rezultat=ev['tekst'] or r['rezultat'] or '', imya=imya))
    return out


def priemka_zadachami(c, Q, teper, vkl=None, suho=False, minut=PRIEMKA_MIN):
    """→ [dict(z, imya, napr, kto, itog)]. Пишет в очередь только когда не suho и направление включено."""
    razresheno = vkl if vkl is not None else O.vydacha_vkl()
    rows = []
    for x in nuzhnye(c, Q, int(teper), minut=minut)[:PRIEMKA_ZA_KRUG]:
        row = dict(z=x['z'], imya=x['imya'], napr=str(x['napr']), kto=x['kto'], itog='')
        rows.append(row)
        vklyucheno = bool(razresheno) and ('all' in razresheno or str(x['napr']) in razresheno)
        if suho or not vklyucheno:
            row['itog'] = f'сухо: создал бы {x["imya"]} (сдала {x["kto"]}, №{x["napr"]})' + ('' if suho else f' — направление {x["napr"]} не включено (vydacha-napr)')
            continue
        try:
            Q.dobavit(c, x['imya'], x['napr'], kto=KTO, prioritet=x['prioritet'], tekst=_brief(x['z'], x['napr'], x['kto'], x['t'], x['rezultat'], teper), teper=int(teper))
        except Q.OcheredError as e:
            row['itog'] = f'не создана: {e}'
            continue
        row['itog'] = f'создана {x["imya"]}'
    return rows


def priemka_obhoda(teper, suho=False):
    """Обёртка для main: очередь только на router; любой сбой — строка ошибки, обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        return priemka_zadachami(Q.otkryt_chtenie() if suho else Q.otkryt(), Q, teper, suho=suho), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]
