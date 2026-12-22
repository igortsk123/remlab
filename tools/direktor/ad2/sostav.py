#!/usr/bin/env python3
"""AD2 · СОСТАВ ПРОЕКТА И ОБЩАЯ ГОТОВНОСТЬ (Z110 п. 5, аудит 17 раздел 2).

Общий процент — не доля принятых задач за день и не число из образца (68 %), а сумма ФИКСИРОВАННЫХ весов этапов, которые ПРОВЕРЕНЫ приёмкой:
  готовность = Σ вес этапа, у которого задача принята по текущей ревизии и событию accepted (`svodka_iz_bazy.priyomki`), от суммы всех весов (=100).
Направление — группа этапов; его % — доля принятых весов внутри него. Этап без принятия — 0 (частичного «60 %» у этапа нет: оно не проверяется).

Состав — файл, утверждённый владельцем/директором (в код не зашит; AD2_SOSTAV или ~/.local/state/remlab/ad2/sostav-proekta.json):
  {"utverzhdeno": {"kem": "...", "kogda": "ГГГГ-ММ-ДД", "tg": 1234},
   "prioritet": "что главное сейчас (необязательно)",
   "napravleniya": [{"id": "d1", "nazvanie": "...", "etapy": [{"z": "Z12", "chto": "этап простыми словами", "ves": 10}, ...]}]}
Правила: веса целые > 0, сумма всех = 100, номера задач (Zn) не повторяются, направление ≥ 1 этапа, `utverzhdeno` заполнено. Файла нет или он не по правилам —
«готовность пока не рассчитана» с причиной, число не придумывается. Отпечаток файла (sha) показывается в /plan как источник; смена отпечатка — событие
`ad2.sostav` в истории (когда веса изменили — видно).

Что считать принятым — поле состава `"prinyato_po"` (необязательное, Z104 22.12, решение директора; по умолчанию «priyomka»):
  "priyomka" — только приёмка AD2 (verdict pass + accepted), как выше;
  "reestr"   — ещё и задача, у которой в реестре 100 % (`prinyatye_po_rezhimu`). Нужен, пока приёмки в базе нет у задач, закрытых до AD2 (22.12: принято 2 из 109,
  остальные «legacy»/«ready» — готовность вышла 2 % при 83 % по реестру). Режим виден в /plan («как считается»), смена файла — событие `ad2.sostav`.
  Приёмки задним числом в базу НЕ пишем: запись «проверено» без проверки портит историю."""
import hashlib
import json
import os
import re

PUT = '~/.local/state/remlab/ad2/sostav-proekta.json'
REZHIMY = ('priyomka', 'reestr')


class Oshibka(ValueError):
    pass


def put():
    return os.path.expanduser(os.environ.get('AD2_SOSTAV') or PUT)


def razobrat(tekst):
    """→ sostav (dict) или Oshibka(причина)."""
    try:
        d = json.loads(tekst)
    except ValueError as e:
        raise Oshibka(f'файл состава не разобран ({e.__class__.__name__})') from e
    u = d.get('utverzhdeno') if isinstance(d, dict) else None
    if not isinstance(u, dict) or not all(u.get(k) for k in ('kem', 'kogda', 'tg')):
        raise Oshibka('состав не утверждён (нет utverzhdeno: kem, kogda, tg)')
    nap = d.get('napravleniya')
    if not isinstance(nap, list) or not nap:
        raise Oshibka('в составе нет направлений')
    videli, ids, summa = set(), set(), 0
    for n in nap:
        if not isinstance(n, dict) or not n.get('id') or not n.get('nazvanie') or n['id'] in ids:
            raise Oshibka('у направления нет id или названия, либо id повторяется')
        ids.add(n['id'])
        et = n.get('etapy')
        if not isinstance(et, list) or not et:
            raise Oshibka(f"в направлении {n['id']} нет этапов")
        for e in et:
            if not isinstance(e, dict) or not re.fullmatch('Z[0-9]+', str(e.get('z', ''))) or not str(e.get('chto', '')).strip():
                raise Oshibka(f"этап в {n['id']}: нужен номер задачи Zn и описание")
            v = e.get('ves')
            if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
                raise Oshibka(f"этап {e['z']}: вес — целое больше 0")
            if e['z'] in videli:
                raise Oshibka(f"этап {e['z']} повторяется")
            videli.add(e['z'])
            summa += v
    if summa != 100:
        raise Oshibka(f'сумма весов {summa}, нужно 100')
    if d.get('prinyato_po', 'priyomka') not in REZHIMY:
        raise Oshibka(f"prinyato_po — одно из {', '.join(REZHIMY)}")
    return d


def zagruzit(path=None):
    """→ (sostav|None, sha|None, prichina|None). Нет файла — (None, None, 'файла состава нет')."""
    p = path or put()
    try:
        b = open(p, 'rb').read()
    except OSError:
        return None, None, 'файла состава проекта нет'
    h = hashlib.sha256(b).hexdigest()
    try:
        return razobrat(b.decode('utf-8')), h, None
    except (Oshibka, UnicodeDecodeError) as e:
        return None, h, str(e)


def prinyatye_po_rezhimu(sostav, prinyatye, zz):
    """Режим «reestr»: к принятым по приёмке добавляются задачи со 100 % в реестре (zz — строки реестра: id, pr); режим «priyomka» (по умолчанию) — как есть.
    Приёмку не подделываем: добавленные помечены {'po': 'reestr'}, настоящие принятые остаются как были."""
    if sostav.get('prinyato_po', 'priyomka') != 'reestr':
        return prinyatye
    return {**{z['id']: {'po': 'reestr'} for z in zz if z['pr'] >= 100}, **prinyatye}


def gotovnost(sostav, prinyatye, sut_v_baze):
    """sostav, prinyatye — {Zn: …} принятых по ревизии и событию, sut_v_baze — множество Zn, которые есть в базе →
    dict(obshchaya, napravleniya=[dict(id, nazvanie, pct, vesa, prinyato, etapy=[dict(z, chto, ves, prinyat, v_baze)])], ne_proveryaetsya=[Zn нет в базе])."""
    out, vse_ves, gotov = [], 0, 0
    for n in sostav['napravleniya']:
        et = [dict(z=e['z'], chto=e['chto'], ves=e['ves'], prinyat=e['z'] in prinyatye, v_baze=e['z'] in sut_v_baze) for e in n['etapy']]
        v = sum(e['ves'] for e in et)
        g = sum(e['ves'] for e in et if e['prinyat'])
        vse_ves += v
        gotov += g
        out.append(dict(id=n['id'], nazvanie=n['nazvanie'], pct=round(100 * g / v), vesa=v, prinyato=g, etapy=et))
    return dict(obshchaya=round(100 * gotov / vse_ves), napravleniya=out,
                ne_proveryaetsya=sorted(e['z'] for n in out for e in n['etapy'] if not e['v_baze']))


def zapomnit(c, sha, sost, prichina):
    """Пока отпечаток файла состава не менялся — ничего; сменился (или состав стал непригоден) — событие ad2.sostav с весами этапов: когда и как менялись веса, видно по истории."""
    if sha is None:
        return
    r = c.execute("SELECT json_extract(details, '$.sha') FROM history WHERE kind='ad2.sostav' ORDER BY seq DESC LIMIT 1").fetchone()
    if r and r[0] == sha:
        return
    import store as s
    vesa = {e['z']: e['ves'] for n in sost['napravleniya'] for e in n['etapy']} if sost else None
    s.audit(c, 'ad2.sostav', sha[:16], sha=sha, utverzhdeno=sost['utverzhdeno'] if sost else None, prichina=prichina, vesa=vesa)
