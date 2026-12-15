#!/usr/bin/env python3
"""СТРАНИЦА «ждут глаза» для /demo: что сборка не пустила в наборы, потому что этого никто не смотрел (`demo_dopusk.py`).

По каждому предмету: лист «фото товара | модель с шести сторон» (`tools/assets/sides_sheet.py`, тот же просмотрщик, что у
сайта) — с той же подкраской (`tint`) и поворотом (`yaw`), что в витрине, набор, куда он шёл, и команда «годен». Ничего не выкладывает и список допущенных не меняет.

  demo_glaz.py [--out ПАПКА]     # по умолчанию ~/scout-scenes/demo-zhdut-glaza/index.html
  Рисует Chromium — тяжёлое, под tools/ops/heavy-slot.sh.
Код 0 — страница готова и все листы нарисованы; 1 — списка «ждут» нет или какой-то модели лист не нарисовался (названы).
"""
import argparse
import hashlib
import html
import json
import os
import shutil
import struct
import sys

import atomic_io as _AIO
import demo_dopusk as D

HERE = os.path.dirname(os.path.abspath(__file__))
CSS = ('body{font:16px/1.4 sans-serif;margin:16px;background:#fff;color:#111}section{border-top:1px solid #ddd;padding:12px 0}'
       'img{max-width:100%;height:auto;border:1px solid #eee}img.kat{max-width:320px}code{background:#f3f3f3;padding:2px 6px}')


def out_dir() -> str:
    return D._path('DEMO_GLAZ_OUT', '~/scout-scenes/demo-zhdut-glaza')


def demo_dir() -> str:
    return D._path('DEMO_GLAZ_DEMO', '~/scout-scenes/flat215-demo')


def gallery_file(msid: str, name: str) -> str:
    return os.path.join(D._path('DEMO_DOPUSK_GALLERY', '~/scout-scenes/mesh-pilot-gallery'), msid or '', name)


def sheet_name(card: dict) -> str:
    name = f'{card["sid"]}-{card["sha"]}'           # перекрашенная модель — новый лист, старый не выдаётся за неё
    if card.get('tint'):
        name += '-t' + hashlib.sha256(json.dumps(card['tint']).encode()).hexdigest()[:6]     # и другая подкраска — тоже
    return name


def tinted(glb: str, tint: list, dst: str) -> str:
    """Копия модели с подкраской сайта: цвет материала (линейный) × tint — как `mesh_color_check.tint_shift`."""
    with open(glb, 'rb') as f:
        data = f.read()
    size, kind = struct.unpack_from('<II', data, 12)
    assert data[:4] == b'glTF' and kind == 0x4E4F534A, f'не glb: {glb}'
    doc = json.loads(data[20:20 + size])
    for m in doc.get('materials') or []:
        pbr = m.setdefault('pbrMetallicRoughness', {})
        base = pbr.get('baseColorFactor') or [1, 1, 1, 1]
        pbr['baseColorFactor'] = [min(1.0, base[i] * tint[i]) for i in range(3)] + [base[3]]
    body = json.dumps(doc, separators=(',', ':')).encode()
    body += b' ' * (-len(body) % 4)
    rest = data[20 + size:]
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, 'wb') as f:
        f.write(struct.pack('<4sIIII', b'glTF', 2, 20 + len(body) + len(rest), len(body), kind) + body + rest)
    return dst


def sides(items: list, out: str) -> dict:
    sys.path.insert(0, os.path.join(HERE, '..', 'assets'))
    import sides_sheet
    return sides_sheet.batch(items, out)


def _catalog_photo(card: dict, out: str):
    """Копия фото из витрины рядом со страницей; нет файла — None."""
    rel = str(card.get('img') or '')
    src = os.path.join(demo_dir(), rel)
    if not rel or not os.path.isfile(src):
        return None
    name = os.path.join('foto', card['sid'] + os.path.splitext(rel)[1])
    os.makedirs(os.path.join(out, 'foto'), exist_ok=True)
    shutil.copyfile(src, os.path.join(out, name))
    return name


def build(cards: list, out: str, render=sides) -> list:
    """→ имена предметов с моделью, чей лист не нарисовался."""
    os.makedirs(os.path.join(out, 'listy'), exist_ok=True)
    items = []
    for c in cards:
        glb = gallery_file(c.get('msid'), 'model.glb')
        if c['sha'] == '-' or not os.path.isfile(glb) or os.path.isfile(os.path.join(out, 'listy', sheet_name(c) + '.png')):
            continue
        # фото САМОГО товара из витрины; вход модели — только запасной: у общей модели семьи на нём другой цвет
        photo = next((p for p in (os.path.join(demo_dir(), str(c.get('img') or '-')), gallery_file(c['msid'], 'input.png'),
                                  gallery_file(c['msid'], 'cutout.png')) if os.path.isfile(p)), None)
        if c.get('tint'):
            glb = tinted(glb, c['tint'], os.path.join(out, 'glb', sheet_name(c) + '.glb'))
        items.append({'id': sheet_name(c), 'glb': glb, 'photo': photo, 'az': -float(c.get('yaw') or 0) % 360})
    times = render(items, os.path.join(out, 'listy')) if items else {}
    failed, rows = [], []
    for c in cards:
        e = lambda v: html.escape(str(v or ''), quote=True)
        sheet = os.path.join('listy', sheet_name(c) + '.png')
        has = os.path.isfile(os.path.join(out, sheet))
        if c['sha'] == '-':
            body = '<p>Модели нет (плоскость или ткань) — смотреть по фото.</p>'
        elif has:
            body = f'<p><a href="{e(sheet)}"><img src="{e(sheet)}" alt="модель с шести сторон"></a></p>'
        else:
            why = '; '.join((times.get(sheet_name(c)) or {}).get('notes') or ['файла модели нет'])
            body = f'<p><b>Модель не нарисована:</b> {e(why)}</p>'
            failed.append(c['sid'])
        foto = _catalog_photo(c, out)
        kat = f'<p><img class="kat" src="{e(foto)}" alt="фото товара"></p>' if foto else '<p>Фото каталога нет.</p>'
        godno = (f'<p>Годен: <code>python3 tools/scout/demo_dopusk.py --godno {e(c["sid"])}</code>, затем закоммитить список. '
                 'Брак: запись <code>redo</code> в журнале решений.</p>')
        rows.append(f'<section><h2>{e(c.get("role"))} — {e(c.get("name"))}</h2><p>{e(c["sid"])} · наборы: '
                    f'{e(", ".join(c.get("variants") or []))}</p>{kat}{body}{godno}</section>')
    head = f'Ждут глаза для /demo: {len(cards)}'
    _AIO.write_text(os.path.join(out, 'index.html'),
                    f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                    f'<title>{head}</title><style>{CSS}</style></head><body><h1>{head}</h1>{"".join(rows) or "<p>Никто не ждёт.</p>"}</body></html>\n')
    return failed


def main(argv: list) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--out', default=None)
    a = ap.parse_args(argv)
    cards = D._read(D.wait_path(), None)
    if cards is None:
        print(f'demo_glaz: списка «ждут глаза» нет ({D.wait_path()}) — он появляется при сборке /demo')
        return 1
    out = a.out or out_dir()
    failed = build(cards, out, render=sides)
    print(f'demo_glaz: ждут {len(cards)}, страница {os.path.join(out, "index.html")}' + (f'; без листа: {", ".join(failed)}' if failed else ''))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
