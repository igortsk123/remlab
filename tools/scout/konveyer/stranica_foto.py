"""Лист «чего не хватает в фото» для товаров пути «одно фото» (`konveyer-dorabotka-02.md` § 4.6, T-20261212-11). Только чтение, 0 денег.

    python3 -m tools.scout.konveyer.stranica_foto --progon <папка> [--progon …] --vyhod <папка страницы> --vyrezki <папка> [--kartochki <json>]

Товары — по паспортам (последний заполненный путь `put.put` = odno). Кадры и причины отказа каждого — от тех же ворот ракурсов, что у шага `put`
(`views_gate.product_views`: вердикты глазом из `rules/views-gate.json` уже учтены). Своих правил годности здесь нет.
"""
import argparse
import collections
import glob
import os
import re
import sys

from . import stranica as S

SCOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if SCOUT not in sys.path:
    sys.path.insert(0, SCOUT)

PRICHINY = (  # (начало причины ворот, код, словами)
    ('нет вырезки', 'interer', 'интерьер или фон: товар не вырезается'),
    ('не прошёл правило альфы', 'net_vyrezki', 'нет чистой вырезки (например, крупный план детали)'),
    ('вырезка касается рамки', 'obrezan', 'товар касается края кадра (обрезан)'),
    ('пусто после снятия тени', 'pusto', 'пустой кадр'),
    ('повтор того же угла', 'tot_zhe_ugol', 'тот же ракурс, что уже есть'),
)
GRUPPY = (
    ('odin_kadr', 'В карточке одно фото', 'Добавить в MCP ещё хотя бы один ракурс: сбоку или сзади, товар целиком, двери и ящики закрыты, на чистом фоне.'),
    ('odin_godnyj', 'Фото несколько, годится одно', 'Нужен ещё один ракурс целиком, двери и ящики закрыты, на чистом фоне. Под каждым кадром — почему не подошёл.'),
    ('ni_odnogo', 'Годных фото нет', 'Ни один кадр карточки не прошёл проверку: нужен ракурс целиком, двери и ящики закрыты, на чистом фоне.'),
    ('uzhe_dva', 'Годных уже два и больше', 'По нынешним правилам эти товары идут по нескольким фото: в MCP добавлять нечего.'),
    ('net_foto', 'Фото нет', 'У нас нет ни одного кадра этого товара.'),
    ('ne_provereno', 'Кадры не проверены', 'У нас нет списка кадров этого товара.'),
)


def kod_otkaza(prichina: str) -> tuple[str, str]:
    """Причина ворот → (код, словами). Всё, что не из кода ворот, — вердикт глазом: его текст как есть."""
    for nachalo, kod, slovami in PRICHINY:
        if prichina.startswith(nachalo):
            return kod, slovami
    return 'glaz', S.chistaya(re.sub(r'^вердикт .*?\d\d:\d\d(?: \(глазом\))?:\s*', '', prichina), 160)   # кто и когда смотрел — не для листа


def gruppa(kadrov: int, godnyh: int, izvestno: bool) -> str:
    if not izvestno:
        return 'ne_provereno'
    if not kadrov:
        return 'net_foto'
    if godnyh >= 2:
        return 'uzhe_dva'
    if kadrov == 1:
        return 'odin_kadr'
    return 'odin_godnyj' if godnyh == 1 else 'ni_odnogo'


def prinyat_vruchnuyu(kadry_: list[dict], put: dict) -> None:
    """Паспорт прогона записал «vN годен, правило … ошиблось» (обход ворот) → этот кадр годен: иначе лист просил бы фото, которое уже есть."""
    m = re.search(r'\b(v\d+) годен, правило', str(put.get('prichina') or '')) if put.get('obhod') else None
    for x in kadry_:
        if m and x['view'].rsplit('.', 1)[0] == m.group(1):
            x.update(godnyj=True, kod='', slovami='проверка ошиблась, кадр принят вручную')


def put_odno(vse: dict) -> list[str]:
    out = []
    for k, spisok in vse.items():
        puti = [(d.get('put') or {}).get('put') for _, d in spisok]
        if next((p for p in reversed(puti) if p), None) == 'odno':
            out.append(k)
    return sorted(out)


def kadry_tovara(nomer: str, row: dict | None, foto_karty: str | None) -> tuple[list[dict], bool]:
    """→ ([{view, path, godnyj, kod, slovami}], кадры известны). `row` — запись inputs.json вырезки, как у шага put (магазин без ракурсов → фото карточки)."""
    import views_gate as VG
    r = VG.rules()
    pv = VG.product_views(nomer, row, r)
    godnye = {u['view'] for u in pv['usable']}
    if godnye == {'card'}:
        return ([{'view': 'card', 'path': foto_karty, 'godnyj': True, 'kod': '', 'slovami': ''}] if foto_karty else []), True
    otv = {x['view']: x['reason'] for x in pv['rejected']}
    out = []
    for p in sorted(glob.glob(os.path.join(VG.foto_dir(r), pv['key'], 'v*.png'))):
        v = os.path.basename(p)
        if v not in godnye and v not in otv:
            continue                                                  # файл есть, в списке MCP его нет — это не кадр карточки
        kod, slovami = ('', '') if v in godnye else kod_otkaza(otv[v])
        out.append({'view': v, 'path': p, 'godnyj': v in godnye, 'kod': kod, 'slovami': slovami})
    return out, pv['known']


def sobrat(progony: list[str], out: str, kartochki: dict | None = None, kadry=kadry_tovara, vyrezki: str | None = None) -> dict:
    kartochki = kartochki or {}
    vhody = (S.chitat_json(os.path.join(vyrezki, 'inputs.json')) or {}) if vyrezki else {}
    vse, _ = S.chitat_progony(progony)
    os.makedirs(os.path.join(out, 'foto-kadry'), exist_ok=True)
    gr = {g: [] for g, _, _ in GRUPPY}
    prichiny = collections.Counter()
    nomera = put_odno(vse)
    for k in nomera:
        kart = kartochki.get(k) or {}
        spisok, izvestno = kadry(k, vhody.get(k), S.foto_tovara(k, vse[k], vyrezki))
        prinyat_vruchnuyu(spisok, next((d['put'] for _, d in reversed(vse[k]) if (d.get('put') or {}).get('put')), {}))
        godnyh = sum(x['godnyj'] for x in spisok)
        g = gruppa(len(spisok), godnyh, izvestno)
        cells = ''
        for x in spisok:
            imya = f'foto-kadry/{k.replace(":", "_", 1)}-{x["view"].rsplit(".", 1)[0]}.jpg'
            S.foto_jpg(x['path'], os.path.join(out, imya), 260)
            if x['godnyj']:
                podpis = '<b class=ok>годен</b>' + (f'<br>{S.esc(x["slovami"])}' if x['slovami'] else '')
            else:
                prichiny[x['kod']] += 1
                podpis = f'<b class=no>не годен · {S.esc(x["kod"])}</b><br>{S.esc(x["slovami"])}'
            cells += f'<figure><a href="{imya}"><img src="{imya}" alt="кадр {S.esc(x["view"])}" loading=lazy></a><figcaption>{podpis}</figcaption></figure>'
        gr[g].append(f'<div class=row><div class=h><b>{S.esc(kart.get("name") or k)}</b><span class=id>{S.esc(kart.get("role") or "")} · …{k[-6:]}</span></div>'
                     f'<div class=s>кадров: {len(spisok)}, годных: {godnyh}</div><div class=kadry>{cells}</div></div>')
    kol = {g: len(v) for g, v in gr.items() if v}
    css = (S.CSS + '.kadry{display:flex;flex-wrap:wrap;gap:8px}figure{margin:0;width:200px;font-size:12px;color:#444}figure img{width:100%;max-height:220px;object-fit:contain}'
           '.ok{color:#070}.no{color:#a00}@media(max-width:480px){figure{width:calc(50% - 4px)}}')
    svod = ''.join(f'<li>{S.esc(next((s for _, c, s in PRICHINY if c == kod), "отвергнут глазом"))}: <b>{n}</b></li>' for kod, n in prichiny.most_common())
    head = (f'<h1>Чего не хватает в фото: {len(nomera)} товаров, которые идут по одному фото</h1><div class=s><a href="./">← итог по всем товарам</a></div>'
            + (f'<div class=s>Почему не подошли кадры (считаны кадры, не товары):</div><ul>{svod}</ul>' if svod else ''))
    body = ''.join(f'<section><h2>{S.esc(t)} — {len(gr[g])}</h2><p class=help>{S.esc(h)}</p>{"".join(gr[g])}</section>' for g, t, h in GRUPPY if gr[g])
    with open(os.path.join(out, 'foto.html'), 'w', encoding='utf-8') as f:
        f.write(f'{S.HEAD}<title>Чего не хватает в фото</title><style>{css}</style></head><body>{head}{body}</body></html>')
    return {'n': len(nomera), 'gruppy': kol, 'prichiny': dict(prichiny)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='Лист «чего не хватает в фото» (путь «одно фото»)')
    ap.add_argument('--progon', action='append', required=True)
    ap.add_argument('--vyhod', required=True)
    ap.add_argument('--kartochki', action='append')
    ap.add_argument('--vyrezki', required=True, help='папка фото товаров без фона с inputs.json (как у шага put)')
    a = ap.parse_args(argv)
    if not S.chitat_json(os.path.join(a.vyrezki, 'inputs.json')):
        ap.error(f'не читается {os.path.join(a.vyrezki, "inputs.json")}: без него магазины без ракурсов остались бы без кадра')
    res = sobrat(a.progon, a.vyhod, S.chitat_kartochki(a.kartochki), vyrezki=a.vyrezki)
    print(res)
    return 0 if res['n'] else 1


if __name__ == '__main__':
    sys.exit(main())
