#!/usr/bin/env python3
"""Z513 · Страница «воронка партии» для владельца — из json замера `voronka_zamer.py` (Z480). Только чтение json и запись одного html-файла.

ЧТО ДЕЛАЕТ. Берёт `zamer.json` (версия `voronka-v1`), строит одну самодостаточную страницу: коротко (считается из цифр, не вписано руками), воронка по шагам
(прошло, доля, потеряно на шаге, причины потерь простыми словами), по магазинам и по типам товаров, «было → стало» при `--prev`, что НЕ измерено.
База, сеть, кэши, чужие файлы не читаются; в базу, на сайт и в чужие папки ничего не пишется. Внешних адресов, скриптов и шрифтов в странице нет — открывается из файла.
Страница по умолчанию с плашкой «ЧЕРНОВИК — не показывать владельцу»: показ решает директор, плашку снимает флаг `--bez-plashki`.
Замер сам себе противоречит (воронка растёт, причины не дают в сумме партию) — на странице красная строка «замер не сходится», а не молчаливо красивые цифры.

ЗАПУСК (вручную; в крон не подключён):
  python tools/scout/voronka_stranica.py --zamer <папка замера>/zamer.json --out <страница>.html [--prev <zamer.json прошлого прогона>] [--bez-plashki]
Код возврата: 0 — страница записана; 2 — вход не годится (нет файла, не тот формат, не та версия, нет полей).
"""
from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import sys

VERSIYA = 'voronka-v1'                      # та же, что у `voronka_zamer.VERSIYA`: другая версия — страница не строится
ETAPY = (
    ('1', 'Исходники проверены', 'есть адрес фото магазина'),
    ('2', 'Фото опознано', 'посчитан хеш фото'),
    ('3', 'Вырезка есть', 'файл вырезки есть и оценка годная'),
    ('4', 'Размеры из магазина', 'полные меры, единица определена'),
    ('5', 'Запускался или уже обработан', 'есть след генерации: поколение или статус модели (старая очередь и спрос запуском не считаются)'),
    ('6', 'Файл модели стоит на диске', 'файл существует (целостность не проверяется)'),
)
PRICHINY = {
    'E1: нет URL фото': 'в карточке товара нет адреса фото',
    'E2: нет хеша фото': 'фото не опознано: хеш считается не у всех товаров',
    'E3: нет вырезки в кэше': 'вырезку ещё не делали',
    'E3: нет оценки вырезки': 'вырезка есть, оценки нет',
    'E4: часть мер': 'у товара только часть размеров',
    'E4: размеров нет': 'размеров нет совсем',
    'E4: единица не определена (unresolved)': 'размеры есть, но не понятно, мм это или см',
    'E5: не в очереди и не обработан': 'товар не в очереди и не обработан',           # прежнее правило (замеры до Z4421)
    'E5: не запускался (спрос есть)': 'модель не запускали, хотя спрос есть (старая очередь не в счёт)',
    'E5: не запускался': 'модель не запускали, спроса нет',
    'E6: нет файла модели': 'файла модели нет (отбракована или не доделана)',
}
PROSHEL = 'прошёл 1–6'
NE_IZMEREN = (
    'Шаг «открывается на сайте» не измерен — его ведёт №2 (генерация, покраска, «годен» человека).',
    'Вырезка «есть» — значит файл есть и оценка годная; глазами её здесь не смотрели. Файл модели «стоит» — значит существует на диске; целостность GLB не проверялась.',
    'Партия — замороженная выборка, а не весь каталог: на весь каталог переносить по долям, не по счёту.',
    'Это замер по базе и файлам на момент, указанный сверху; позже цифры другие.',
)


class Netakoj(ValueError):
    """Вход не годится (формат, версия, поля)."""


def _int(x, chto: str) -> int:
    if isinstance(x, bool) or not isinstance(x, int):
        raise Netakoj(f'{chto}: ожидалось целое число, пришло {x!r}')
    return x


def _spisok6(x, chto: str) -> list[int]:
    if not isinstance(x, list) or len(x) != len(ETAPY):
        raise Netakoj(f'{chto}: ожидался список из {len(ETAPY)} чисел')
    return [_int(v, chto) for v in x]


def _podborka(d, chto: str) -> dict:
    if not isinstance(d, dict):
        raise Netakoj(f'{chto}: ожидался словарь')
    return {'n': _int(d.get('n'), chto + '.n'), 'nakopitelno': _spisok6(d.get('nakopitelno'), chto + '.nakopitelno'),
            'otdelno': _spisok6(d.get('otdelno'), chto + '.otdelno'), 'proshli_1_6': _int(d.get('proshli_1_6'), chto + '.proshli_1_6')}


def zagruzit(put: str) -> dict:
    """zamer.json → {'versiya','vremya','vyborka','itog'} с проверенными полями; иначе `Netakoj`."""
    try:
        doc = json.load(open(put, encoding='utf-8'))
    except OSError as ex:
        raise Netakoj(f"нет файла замера: {ex.strerror or ex}") from ex
    except ValueError as ex:
        raise Netakoj('замер не json') from ex
    if not isinstance(doc, dict) or doc.get('versiya') != VERSIYA:
        raise Netakoj(f'версия замера не {VERSIYA}: {doc.get("versiya") if isinstance(doc, dict) else "—"!r}')
    it = doc.get('itog')
    if not isinstance(it, dict):
        raise Netakoj('в замере нет раздела itog')
    itog = _podborka(it, 'itog')
    obryv = it.get('pervyj_obryv')
    if not isinstance(obryv, dict):
        raise Netakoj('itog.pervyj_obryv: ожидался словарь')
    itog['pervyj_obryv'] = {str(k): _int(v, 'pervyj_obryv') for k, v in obryv.items()}
    for imya in ('po_magazinam', 'po_tipam'):
        sub = it.get(imya)
        if not isinstance(sub, dict):
            raise Netakoj(f'itog.{imya}: ожидался словарь')
        itog[imya] = {str(k): _podborka(v, f'{imya}.{k}') for k, v in sub.items()}
    for k in ('ozhidayut_zapuska', 'ed_ugadana', 'ed_ugadana_sredi_E4', 'gotovo_bez_fajla'):
        itog[k] = _int(it.get(k, 0), k)
    return {'versiya': VERSIYA, 'vremya': str(doc.get('vremya', '')), 'vyborka': str(doc.get('vyborka_sha256', '')), 'itog': itog}


def proverit(itog: dict) -> list[str]:
    """Что в замере не сходится (пусто — сходится). Страница об этом говорит красной строкой."""
    err = []
    n, nak = itog['n'], itog['nakopitelno']
    if nak[0] > n:
        err.append(f'на первом шаге прошло {nak[0]}, а в партии {n}')
    for k in range(1, len(nak)):
        if nak[k] > nak[k - 1]:
            err.append(f'воронка растёт: шаг {k + 1} = {nak[k]} больше шага {k} = {nak[k - 1]}')
    if nak[-1] != itog['proshli_1_6']:
        err.append(f'«прошли 1–6» = {itog["proshli_1_6"]}, а в воронке на последнем шаге {nak[-1]}')
    summa = sum(itog['pervyj_obryv'].values())
    if summa != n:
        err.append(f'причины потерь в сумме дают {summa}, а в партии {n}')
    ob_proshlo = itog['pervyj_obryv'].get(PROSHEL, 0)
    if ob_proshlo != itog['proshli_1_6']:
        err.append(f'в причинах «{PROSHEL}» = {ob_proshlo}, а «прошли 1–6» = {itog["proshli_1_6"]}')
    return err


def e(x) -> str:
    return html.escape(str(x), quote=True)


def pc(chast: int, vsego: int) -> str:
    return (f'{100 * chast / vsego:.1f}'.replace('.', ',') + ' %') if vsego else '—'


def poteri(itog: dict) -> list[int]:
    """Потеряно на каждом из шести шагов (накопительно: от прошедших прежние шаги)."""
    nak, prev, out = itog['nakopitelno'], itog['n'], []
    for x in nak:
        out.append(prev - x)
        prev = x
    return out


def prichiny_shaga(itog: dict, k: int) -> list[tuple[int, str]]:
    """[(штук, причина простыми словами)] потерь, у которых первый обрыв на шаге k (1..6), по убыванию."""
    res = []
    for kl, c in itog['pervyj_obryv'].items():
        if kl.startswith(f'E{k}:') and c:
            tekst = PRICHINY.get(kl)
            if tekst is None and kl.startswith(f'E{k}: оценка: '):
                tekst = 'вырезка забракована оценкой («' + kl.split(': оценка: ', 1)[1] + '»)'
            res.append((c, tekst or kl))
    return sorted(res, key=lambda t: (-t[0], t[1]))


def kogda(vremya: str) -> str:
    try:
        return datetime.datetime.strptime(vremya, '%Y%m%d-%H%M%S').strftime('%d.%m.%Y %H:%M') + ' (UTC)'
    except ValueError:
        return vremya or 'время не указано'


def glavnyj_obryv_magazina(p: dict) -> str:
    n = p['n']
    nak = p['nakopitelno']
    prev, best, bk = n, 0, None
    for k, x in enumerate(nak):
        if prev - x > best:
            best, bk = prev - x, k
        prev = x
    return f'шаг {bk + 1} «{ETAPY[bk][1]}» (−{best})' if bk is not None else 'потерь нет'


def korotko(itog: dict) -> list[str]:
    n, nak = itog['n'], itog['nakopitelno']
    pot = poteri(itog)
    pr = itog['proshli_1_6']
    out = [f'Из {n} товаров до «файл модели стоит» дошли {pr} ({pc(pr, n)}). Это уже сделанное, а не «само».']
    top = sorted(range(len(pot)), key=lambda k: (-pot[k], k))[:2]
    if pot[top[0]] > 0:
        a, b = top
        t = f'Главная потеря — шаг {a + 1} «{ETAPY[a][1]}»: теряется {pot[a]} из {n}.'
        if pot[b] > 0:
            t += f' Второй — шаг {b + 1} «{ETAPY[b][1]}»: {pot[b]}. Вместе {pot[a] + pot[b]} из {n - pr} потерянных.'
        out.append(t)
    m = itog['po_magazinam']
    nol = [s for s, p in m.items() if p['n'] > 0 and p['proshli_1_6'] == 0]
    if m:
        luchshie = sorted((s for s, p in m.items() if p['proshli_1_6'] > 0), key=lambda s: (-m[s]['proshli_1_6'], s))[:2]
        t = ''
        if nol:
            t += 'Целиком не идут: ' + ', '.join(f'{s} (0 из {m[s]["n"]})' for s in sorted(nol, key=lambda s: (-m[s]['n'], s))) + '. '
        if luchshie:
            t += 'Сделано в основном у: ' + ', '.join(f'{s} ({m[s]["proshli_1_6"]} из {m[s]["n"]})' for s in luchshie) + '.'
        if t:
            out.append(t.strip())
    out.append(f'Ждут запуска (прошли шаги 1–4, модели нет): {itog["ozhidayut_zapuska"]} из {n} — их можно отдавать на генерацию без подготовки.')
    out.append('Шаг «открывается на сайте» не измерен — его ведёт №2.')
    return out


def tablica_voronki(itog: dict, prev: dict | None) -> str:
    n, nak = itog['n'], itog['nakopitelno']
    pot = poteri(itog)
    s = ['<table><tr><th>#</th><th>Шаг</th><th>Прошло</th><th>Доля</th><th class="b"></th><th>Потеряно на шаге</th>' + ('<th>Было → стало</th>' if prev else '') + '<th>Почему</th></tr>',
         f'<tr><td>0</td><td>Партия</td><td>{n}</td><td class="n">100 %</td><td class="b"></td><td>—</td>' + ('<td></td>' if prev else '') + '<td>—</td></tr>']
    for k, (nom, nazv, poyas) in enumerate(ETAPY):
        shirina = (100 * nak[k] // n) if n else 0
        why = '; '.join(f'<b>{c}</b> — {e(t)}' for c, t in prichiny_shaga(itog, k + 1)) or '—'
        bylo = ''
        if prev:
            a = prev['nakopitelno'][k]
            bylo = f'<td>{a} → {nak[k]}' + ('' if a == nak[k] else f' ({nak[k] - a:+d})') + '</td>'
        s.append(f'<tr><td>{nom}</td><td>{e(nazv)}<div class="s">{e(poyas)}</div></td><td>{nak[k]}</td><td class="n">{pc(nak[k], n)}</td>'
                 f'<td class="b"><i style="width:{shirina}%"></i></td><td>{"<b>" + str(pot[k]) + "</b>" if pot[k] else "0"}</td>{bylo}<td>{why}</td></tr>')
    s.append('<tr><td>7</td><td>Открывается на сайте</td><td colspan="' + str(4 + (1 if prev else 0)) + '">не измерен — ведёт №2</td><td>—</td></tr>')
    s.append('</table>')
    return '\n'.join(s)


def tablica_podborok(itog: dict, imya: str, zagolovok: str) -> str:
    sub = itog[imya]
    shapka = ''.join(f'<th>{k + 1}</th>' for k in range(len(ETAPY)))
    s = [f'<table><tr><th>{e(zagolovok)}</th><th>Товаров</th>{shapka}<th>Прошли 1–6</th><th>Главный обрыв</th></tr>']
    for nm, p in sorted(sub.items(), key=lambda kv: (-kv[1]['n'], kv[0])):
        yach = ''.join(f'<td>{x}</td>' for x in p['nakopitelno'])
        nol = ' class="nol"' if p['n'] and p['proshli_1_6'] == 0 else ''
        s.append(f'<tr{nol}><td>{e(nm)}</td><td>{p["n"]}</td>{yach}<td><b>{p["proshli_1_6"]}</b></td><td>{e(glavnyj_obryv_magazina(p))}</td></tr>')
    s.append('</table>')
    return '\n'.join(s)


CSS = ('body{font:16px/1.5 system-ui,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;color:#222}h1{font-size:24px}h2{font-size:19px;margin-top:28px}'
       'table{border-collapse:collapse;width:100%;font-size:14px}th,td{border:1px solid #d5d5d5;padding:5px 8px;text-align:left;vertical-align:top}th{background:#f3f3f3}'
       '.t{overflow-x:auto}.s{color:#777;font-size:12px}.b{width:120px}.b i{display:block;height:10px;background:#3a7bd5}tr.nol td{background:#fdf3f3}'
       '.draft{background:#fff3cd;border:1px solid #e0c36a;padding:8px 12px;margin-bottom:12px}.err{background:#fde2e2;border:1px solid #d77;padding:8px 12px;margin:12px 0}'
       '.meta{color:#666;font-size:13px}.n{white-space:nowrap}'
       '@media(max-width:600px){.b{display:none}th,td{padding:4px 5px}table{font-size:13px}h1{font-size:21px}}')


def stranica(doc: dict, prev: dict | None = None, plashka: bool = True) -> str:
    itog = doc['itog']
    n = itog['n']
    oshibki = proverit(itog)
    p = []
    p.append('<!DOCTYPE html>\n<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
             f'<title>Воронка партии — {n} товаров</title><style>{CSS}</style></head><body>')
    if plashka:
        p.append('<div class="draft">ЧЕРНОВИК · не показывать владельцу до слова директора (Z513)</div>')
    p.append(f'<h1>Воронка партии: сколько из {n} товаров доходит до модели и что мешает</h1>')
    p.append(f'<p class="meta">Замер: {e(kogda(doc["vremya"]))} · выборка {e(doc["vyborka"][:12] or "—")} · версия {e(doc["versiya"])} · только чтение, ничего не менялось.</p>')
    if oshibki:
        p.append('<div class="err"><b>⚠ Замер не сходится</b> — цифрам ниже верить нельзя, пока не пересчитан:<ul>' + ''.join(f'<li>{e(x)}</li>' for x in oshibki) + '</ul></div>')
    p.append('<h2>Коротко</h2><ol>' + ''.join(f'<li>{e(x)}</li>' for x in korotko(itog)) + '</ol>')
    p.append('<h2>Воронка (накопительно: каждый следующий шаг — только из прошедших прежние)</h2><div class="t">' + tablica_voronki(itog, prev) + '</div>')
    otd = ' · '.join(f'{k + 1}: {x}' for k, x in enumerate(itog['otdelno']))
    p.append(f'<p class="meta">По отдельности (сколько прошло шаг сам по себе, не глядя на прежние): {e(otd)}.</p>')
    p.append('<h2>По магазинам (накопительно: сколько товаров дошло до каждого шага)</h2><div class="t">' + tablica_podborok(itog, 'po_magazinam', 'Магазин') + '</div>')
    p.append('<h2>По типам товаров</h2><div class="t">' + tablica_podborok(itog, 'po_tipam', 'Тип') + '</div>')
    p.append('<h2>Что ещё видно</h2><ul>'
             f'<li>Ждут запуска (прошли шаги 1–4, модели нет): <b>{itog["ozhidayut_zapuska"]}</b> из {n}.</li>'
             f'<li>Единица измерения «угадана» (по правдоподобию, не от магазина): у {itog["ed_ugadana"]} из {n}, среди прошедших шаг 4 — {itog["ed_ugadana_sredi_E4"]}.</li>'
             f'<li>Готово по паспорту, а файла на диске нет: {itog["gotovo_bez_fajla"]}.</li></ul>')
    p.append('<h2>Не измерено и ограничения</h2><ul>' + ''.join(f'<li>{e(x)}</li>' for x in NE_IZMEREN) + '</ul>')
    p.append('</body></html>\n')
    return '\n'.join(p)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='Z513: страница «воронка партии» из zamer.json (только чтение json, запись одного html)')
    ap.add_argument('--zamer', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--prev', help='zamer.json прошлого прогона — добавит колонку «было → стало»')
    ap.add_argument('--bez-plashki', action='store_true', help='без плашки «ЧЕРНОВИК» (только по слову директора)')
    a = ap.parse_args(argv)
    try:
        doc = zagruzit(a.zamer)
        prev = zagruzit(a.prev)['itog'] if a.prev else None
    except Netakoj as ex:
        print(f'ОШИБКА: {ex}', file=sys.stderr)
        return 2
    tekst = stranica(doc, prev, plashka=not a.bez_plashki)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or '.', exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write(tekst)
    bad = proverit(doc['itog'])
    print(f'страница записана: {a.out} ({len(tekst)} байт)' + (f'; ⚠ замер не сходится: {len(bad)}' if bad else ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
