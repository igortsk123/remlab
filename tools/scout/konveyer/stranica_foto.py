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

PRICHINY = (  # (начало причины ворот, код для счёта, словами для листа)
    ('нет вырезки', 'interer', 'вокруг комната, товар не отделить от фона'),
    ('не прошёл правило альфы', 'net_vyrezki', 'фон не убирается начисто (часто это крупный план)'),
    ('вырезка касается рамки', 'obrezan', 'товар обрезан краем кадра'),
    ('пусто после снятия тени', 'pusto', 'пустое фото'),
    ('повтор того же угла', 'tot_zhe_ugol', 'такой же ракурс уже есть'),
)
GLAZOM = (  # вердикт глазом пишут для себя — на лист идут только эти слова
    (r'дверц|ящик|ярус', 'открыты дверцы или ящики'),
    (r'лежа', 'на фото товар лежит'),
)
GRUPPY = (
    ('odin_kadr', 'В карточке одно фото', 'Нужно ещё хотя бы одно: сбоку или сзади, товар целиком, двери и ящики закрыты, фон чистый.'),
    ('odin_godnyj', 'Фото несколько, подходит одно', 'Нужно ещё одно: товар целиком, двери и ящики закрыты, фон чистый. Под каждым фото — почему не подошло.'),
    ('ni_odnogo', 'Подходящих фото нет', 'Нужно фото: товар целиком, двери и ящики закрыты, фон чистый.'),
    ('uzhe_dva', 'Фото уже хватает', 'Добавлять ничего не нужно.'),
    ('net_foto', 'Фото нет', 'У нас нет ни одного фото этого товара.'),
    ('ne_provereno', 'Фото не проверены', 'У нас нет списка фото этого товара.'),
)


def kod_otkaza(prichina: str) -> tuple[str, str]:
    """Причина ворот → (код, словами). Всё, что не из кода ворот, — вердикт глазом."""
    for nachalo, kod, slovami in PRICHINY:
        if prichina.startswith(nachalo):
            return kod, slovami
    return 'glaz', next((slovami for obr, slovami in GLAZOM if re.search(obr, prichina)), 'не подходит для модели')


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
            x.update(godnyj=True, kod='', slovami='проверили глазами')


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
    prichiny, slovami = collections.Counter(), collections.Counter()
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
                podpis = '<b class=ok>подходит</b>' + (f'<br>{S.esc(x["slovami"])}' if x['slovami'] else '')
            else:
                prichiny[x['kod']] += 1
                slovami[x['slovami']] += 1
                podpis = f'<b class=no>не подходит</b><br>{S.esc(x["slovami"])}'
            cells += f'<figure><a href="{imya}"><img src="{imya}" alt="фото товара" loading=lazy></a><figcaption>{podpis}</figcaption></figure>'
        gr[g].append(f'<div class=row><div class=h><b>{S.esc(kart.get("name") or k)}</b><span class=id>{S.esc(kart.get("role") or "")}</span></div>'
                     f'<div class=s>фото: {len(spisok)}, подходит: {godnyh}</div><div class=kadry>{cells}</div></div>')
    kol = {g: len(v) for g, v in gr.items() if v}
    css = (S.CSS + '.kadry{display:flex;flex-wrap:wrap;gap:8px}figure{margin:0;width:200px;font-size:12px;color:#444}figure img{width:100%;max-height:220px;object-fit:contain}'
           '.ok{color:#070}.no{color:#a00}@media(max-width:480px){figure{width:calc(50% - 4px)}}')
    svod = ''.join(f'<li>{S.esc(t)}: <b>{n}</b></li>' for t, n in slovami.most_common())
    head = (f'<h1>Каких фото не хватает: {len(nomera)} товаров с одним подходящим фото или без него</h1><div class=s><a href="./">← все товары</a></div>'
            + (f'<div class=s>Почему фото не подошли (сколько фото):</div><ul>{svod}</ul>' if svod else ''))
    body = ''.join(f'<section><h2>{S.esc(t)} — {len(gr[g])}</h2><p class=help>{S.esc(h)}</p>{"".join(gr[g])}</section>' for g, t, h in GRUPPY if gr[g])
    with open(os.path.join(out, 'foto.html'), 'w', encoding='utf-8') as f:
        f.write(f'{S.HEAD}<title>Каких фото не хватает</title><style>{css}</style></head><body>{head}{body}</body></html>')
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
