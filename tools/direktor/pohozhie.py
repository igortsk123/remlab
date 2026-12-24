#!/usr/bin/env python3
"""Поиск похожей задачи ПЕРЕД заведением новой (владелец 24.12, TG 5355/5356: «показать «уже есть Zn» вместо новой»).

Ищет по словам — без модели, без сети: текст нового слова/задачи против
  • журнала задач (текст каждой Z, и закрытых тоже),
  • реестра zadachi.tsv (раздел, суть, «что делаем»; закрытые 100 % тоже — «уже было сделано»).
Слова приводятся к основе (ё→е, нижний регистр, первые 4 буквы слов длиннее четырёх (стены/стену/стена → «стен»)), служебные и номера отбрасываются. Совпадение — не меньше 3 общих основ и не меньше 60 %
основ запроса (короткий запрос из 2 слов — оба слова совпали). Ссылка на существующую Zn прямо в тексте («часть Z116») — это уже «есть» без подсчёта слов.
Чистые функции: ничего не пишет."""
import os
import re

MIN_OBSHCHIH = 3
DOLYA = 0.6
STOP = frozenset('''это что как для при над под или его ещё еще все всё где когда если чтобы через после перед там тут они она оно нам вам мне тебе тебя нас вас
чуть уже ещё ему ней них там был была были быть есть нет надо нужно можно только сам сами свой свои тоже даже просто очень более менее часть пока потом сейчас сегодня
тогда чтоб также чем кто кого кому ком зачем почему которые который которая которое какой какая какие какое этот эта эти этих того этой этом'''.split())
RX_SLOVO = re.compile(r'[a-zа-я0-9]+')
RX_Z = re.compile(r'\bz(\d{1,4})\b')
REESTR_PO_UMOLCHANIYU = os.path.expanduser('~/.local/share/remlab/zadachi.tsv')


def osnovy(tekst):
    """Текст → множество основ (слова ≥3 букв, не служебные, не чистые числа; коды вида k6t, p75 — остаются)."""
    out = set()
    for w in RX_SLOVO.findall(str(tekst or '').lower().replace('ё', 'е')):
        if w in STOP or w.isdigit() or RX_Z.fullmatch(w) or (len(w) < 3 and not any(ch.isdigit() for ch in w)):
            continue
        out.add(w[:4] if len(w) > 4 else w)
    return out


def nomera_z(tekst):
    return {'Z' + n for n in RX_Z.findall(str(tekst or '').lower())}


def reestr_stroki(put):
    """zadachi.tsv → {Z: (раздел, суть, %, «что делаем»)}; нечитаемая строка пропускается (проверку формата ведёт ad2/reestr.py, тут только чтение)."""
    out = {}
    try:
        f = open(put, encoding='utf-8')
    except (OSError, TypeError):
        return out
    with f:
        for ln in f:
            p = ln.rstrip('\n').split('\t')
            if len(p) < 4 or not re.fullmatch(r'Z\d+', p[0]):
                continue
            pct = re.sub(r'\D', '', p[3])
            out[p[0]] = (p[1], p[2], int(pct) if pct else 0, p[7] if len(p) > 7 else '')
    return out


def iskat(tekst, st_z=None, reestr=None, isklyuchit=(), skolko=3):
    """→ [dict(Z, ocenka, obshchih [основы], chto, status)] по убыванию; пусто — похожих нет.
    st_z — свёртка журнала {Z: {status, tekst}} (или None), reestr — {Z: (раздел, суть, %, что делаем)} (или None)."""
    q = osnovy(tekst)
    pryamye = nomera_z(tekst)
    kand = {}
    for z, zs in (st_z or {}).items():
        kand.setdefault(z, dict(chto=zs.get('tekst') or '', status=zs.get('status') or 'нет статуса'))
    for z, (razdel, sut, pct, dop) in (reestr or {}).items():
        k = kand.setdefault(z, dict(chto='', status=None))
        k['chto'] = ' · '.join(x for x in (razdel, sut, dop) if x) + ' ' + (k['chto'] if k['chto'] and k['chto'] != 'импорт из zadachi.tsv' else '')
        k['reestr_pct'] = pct
    out = []
    for z, k in kand.items():
        if z in isklyuchit:
            continue
        d = osnovy(k['chto'])
        obsh = q & d
        if z in pryamye:
            out.append(dict(Z=z, ocenka=1.0, obshchih=sorted(obsh), pryamo=True))
        elif len(obsh) >= MIN_OBSHCHIH and len(obsh) / max(1, len(q)) >= DOLYA or (len(q) == 2 and len(obsh) == 2):
            out.append(dict(Z=z, ocenka=round(len(obsh) / max(1, len(q)), 2), obshchih=sorted(obsh)))
        else:
            continue
        out[-1].update(chto=(k['chto'] or '').strip()[:140], status=k.get('status'), reestr_pct=k.get('reestr_pct'))
    out.sort(key=lambda r: (-r['ocenka'], -len(r['obshchih']), int(r['Z'][1:])))
    return out[:skolko]


def stroka(r):
    s = f"уже есть {r['Z']}"
    if r.get('status') or r.get('reestr_pct') is not None:
        s += ' (' + ', '.join(x for x in (r.get('status') and str(r['status']), r.get('reestr_pct') is not None and f"{r['reestr_pct']} %") if x) + ')'
    return s + f": {r['chto']} — общие слова: {', '.join(r['obshchih']) or 'номер задачи в тексте'}"


def put_reestra(d=None):
    """Реестр задач: ZADACHI_TSV из окружения; иначе — стандартный путь только при живом каталоге журнала (в тестах, где каталог задан, реестр не читается)."""
    return os.environ.get('ZADACHI_TSV') or (REESTR_PO_UMOLCHANIYU if d is None else None)
