#!/usr/bin/env python3
"""Страница «ждут глаза» (`demo_glaz.py`): без браузера, настоящей галереи и витрины."""
import json
import os
import struct
import sys

SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402

remlab_tmp.use('test_demo_glaz')   # временное теста — на диске, не в /tmp; папка убирается при выходе
import tempfile  # noqa: E402

import demo_glaz as G  # noqa: E402

FAILS = []


def ok(cond, what):
    print(('ok   ' if cond else 'FAIL ') + what)
    if not cond:
        FAILS.append(what)


def put(path, text='x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


root = tempfile.mkdtemp()
out, gal, demo = (os.path.join(root, n) for n in ('out', 'gal', 'demo'))
os.environ.update(DEMO_DOPUSK_GALLERY=gal, DEMO_GLAZ_DEMO=demo, DEMO_GLAZ_OUT=out, DEMO_DOPUSK_WAIT=os.path.join(root, 'zhdut.json'))
put(os.path.join(gal, '1_a', 'model.glb'))
put(os.path.join(gal, '1_a', 'input.png'))
put(os.path.join(gal, '1_b', 'model.glb'))
put(os.path.join(demo, 'img', 'a.jpg'))
cards = [{'sid': '1_a', 'sha': 'aaa', 'msid': '1_a', 'role': 'стол', 'name': 'Стол <Овалис>', 'img': 'img/a.jpg', 'variants': ['set1']},
         {'sid': '1_b', 'sha': 'bbb', 'msid': '1_b', 'role': 'шкаф', 'name': 'Шкаф', 'img': None, 'variants': ['set2', 'set3']},
         {'sid': '1_c', 'sha': '-', 'msid': '1_c', 'role': 'ковёр', 'name': 'Ковёр', 'img': None, 'variants': ['set1']}]
seen = []


def render(items, dst):
    seen.extend(items)
    put(os.path.join(dst, '1_a-aaa.png'))                       # второй модели лист «не вышел»
    return {'1_b-bbb': {'ok': False, 'notes': ['съёмка не дошла до товара']}}


ok(G.main([]) == 1, 'списка «ждут» нет — код 1')
failed = G.build(cards, out, render=render)
page = open(os.path.join(out, 'index.html'), encoding='utf-8').read()
ok([x['id'] for x in seen] == ['1_a-aaa', '1_b-bbb'], 'рисуются только те, у кого есть модель')
ok(seen[0]['photo'].endswith(os.path.join('img', 'a.jpg')) and seen[1]['photo'] is None, 'фото на листе — самого товара, нет — пусто')
ok(G.gallery_file('1_a', 'model.glb') == seen[0]['glb'] and seen[0]['az'] == 0, 'без подкраски — сама модель, поворота нет')
ok('listy/1_a-aaa.png' in page and 'foto/1_a.jpg' in page and os.path.isfile(os.path.join(out, 'foto', '1_a.jpg')), 'лист и фото лежат рядом со страницей')
ok('Стол &lt;Овалис&gt;' in page and '<Овалис>' not in page, 'названия экранируются')
ok(failed == ['1_b'] and 'съёмка не дошла до товара' in page, 'не нарисованная модель названа и на странице, и в коде')
ok('Модели нет' in page and '--godno 1_c' in page and 'set2, set3' in page, 'без модели — по фото; команда «годен» и наборы на месте')
body = json.dumps({'materials': [{'pbrMetallicRoughness': {'baseColorFactor': [1, 0.5, 1, 1]}}, {}]}).encode()
body += b' ' * (-len(body) % 4)
tail = struct.pack('<II', 4, 0x004E4942) + b'BIN!'
with open(os.path.join(gal, '1_b', 'model.glb'), 'wb') as f:
    f.write(struct.pack('<4sIIII', b'glTF', 2, 20 + len(body) + len(tail), len(body), 0x4E4F534A) + body + tail)
seen.clear()
G.build([dict(cards[1], tint=[0.4, 0.4, 0.4], yaw=90)], out, render=render)
raw = open(seen[0]['glb'], 'rb').read()
size = struct.unpack_from('<I', raw, 12)[0]
mats = json.loads(raw[20:20 + size])['materials']
got = [m['pbrMetallicRoughness']['baseColorFactor'] for m in mats]
ok(got == [[0.4, 0.2, 0.4, 1], [0.4, 0.4, 0.4, 1]], 'подкраска сайта: цвет материала × tint')
ok(struct.unpack_from('<I', raw, 8)[0] == len(raw) and raw.endswith(tail) and size % 4 == 0, 'копия — целый glb с теми же данными')
ok(seen[0]['az'] == 270 and seen[0]['id'].startswith('1_b-bbb-t'), 'поворот учтён; у подкрашенного — свой лист')
seen.clear()
G.build(cards[:1], out, render=render)
ok(seen == [], 'готовый лист той же модели не перерисовывается')
G.build([dict(cards[0], sha='zzz')], out, render=lambda i, d: seen.extend(i) or {})
ok([x['id'] for x in seen] == ['1_a-zzz'], 'перекрашенная модель — новый лист, старый за неё не выдаётся')
with open(os.environ['DEMO_DOPUSK_WAIT'], 'w', encoding='utf-8') as f:
    json.dump([], f)
ok(G.main([]) == 0 and 'Никто не ждёт' in open(os.path.join(out, 'index.html'), encoding='utf-8').read(), 'пустой список — страница и код 0')

print(f'\nПАДЕНИЙ: {len(FAILS)}')
sys.exit(1 if FAILS else 0)
