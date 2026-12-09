#!/usr/bin/env python3
"""T-20261208-28: фильтр фото «вырежется ли товар чисто» (photo_bg.cut_*) на настоящих фото фида и выключатель в отборе под меши.

Фото — уменьшенные копии (длинная сторона 480) из разметки глазом 08.12. Без БД и сети; нужны numpy, pillow, opencv.
  python tools/scout/tests/test_photo_cut.py
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402

TMP_NAME = 'test_photo_cut'
remlab_tmp.use(TMP_NAME)

import tempfile  # noqa: E402

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import mesh_queue as MQ  # noqa: E402
import photo_bg as PB  # noqa: E402

FIX = os.path.join(HERE, 'fixtures', 'photo_cut')
fails = []


def check(name, cond, extra=''):
    print(('ok   ' if cond else 'FAIL ') + name + (f'  [{extra}]' if extra and not cond else ''))
    if not cond:
        fails.append(name)


def img(name):
    return Image.open(os.path.join(FIX, name + '.jpg'))


RULES = PB.cut_rules()
EXPECT = {
    'chistoe-divan': (PB.CLEAN, 'один предмет'),
    'chistoe-krovat-svetlaya': (PB.CLEAN, 'один предмет'),          # светлое на белом
    'chistoe-stul-tonkie-nozhki': (PB.CLEAN, 'один предмет'),       # тонкие ножки не распадаются на «предметы»
    'chistoe-divan-ten-do-kraya': (PB.CLEAN, 'один предмет'),       # мягкая тень до краёв — не «обрезано»
    'brak-komnata': (PB.REJECT, 'снимок в комнате'),                # комната с белыми полями сверху и снизу
    'obrezka-televizor': (PB.CROP, 'телевизор стоит отдельно'),     # тумба + отдельный телевизор — НЕ брак (владелец TG 4805)
    'brak-tv-v-stenke': (PB.REJECT, 'телевизор вплотную'),          # телевизор внутри стенки
    'brak-obrezano': (PB.REJECT, 'упирается в края'),
}
for name, (want_v, word) in EXPECT.items():
    v, why, f = PB.cut_check(img(name), RULES)
    check(f'{name}: {want_v}', v == want_v and word in why, f'{v}: {why} {f}')

v, why, _ = PB.cut_check(img('melochi-rossyp-detalej'), RULES)      # крепёж — не мебель, его отсекает список подкатегорий
check('россыпь мелких деталей фильтр фото не бракует', v != PB.REJECT, f'{v}: {why}')

# нормальные товары, которые фильтр браковал (найдено глазом по спросу): впритык к кадру и на студийном фоне — не брак
for name in ('vpritik-komod', 'vpritik-stol', 'studiya-kreslo'):
    v, why, _ = PB.cut_check(img(name), RULES)
    check(f'{name} — не брак', v != PB.REJECT, f'{v}: {why}')
grey = np.full((480, 640, 3), 185, np.uint8)                          # ровный серый фон без единой белой точки
grey[120:380, 180:460] = (90, 60, 40)
v, why, _ = PB.cut_check(Image.fromarray(grey), RULES)
check('товар на ровном сером фоне — не брак', v == PB.DOUBT and 'студийный' in why, f'{v}: {why}')
# бра и люстры на чёрном, цветном и сером фоне браковались как «снимок в комнате» (найдено глазом по очереди мешей, T-20261209-08):
# ровный фон ЛЮБОГО цвета — студия, а инфографика-карточка с фото комнаты и текстом на краях остаётся браком
for name in ('studiya-bra-chernyj', 'studiya-bra-cvetnoj', 'studiya-lyustra-seryj'):
    v, why, _ = PB.cut_check(img(name), RULES)
    check(f'{name} — не брак (ровный фон)', v == PB.DOUBT and 'студийный' in why, f'{v}: {why}')
v, why, _ = PB.cut_check(img('brak-infografika-stul'), RULES)
check('инфографика с комнатой и текстом — брак', v == PB.REJECT and 'снимок в комнате' in why, f'{v}: {why}')
black = np.zeros((480, 640, 3), np.uint8)                             # ровный чёрный фон, товар посередине
black[120:380, 180:460] = (200, 170, 120)
v, why, _ = PB.cut_check(Image.fromarray(black), RULES)
check('товар на ровном чёрном фоне — не брак', v == PB.DOUBT and 'студийный' in why, f'{v}: {why}')
rng = np.random.default_rng(7)
noisy = np.clip(np.full((480, 640, 3), 60, np.int16) + rng.integers(-70, 70, (480, 640, 3)), 0, 255).astype(np.uint8)   # пёстрый тёмный кадр, края в крапе
noisy[120:380, 180:460] = (200, 170, 120)
v, why, _ = PB.cut_check(Image.fromarray(noisy), RULES)
check('пёстрый тёмный кадр с предметами по краям — брак', v == PB.REJECT, f'{v}: {why}')
F2 = {'bg_light': 0.55, 'extra': 0, 'extra_ratio': 0.0, 'touch': 2, 'fg_share': 0.5, 'white_corners': 0, 'studio': False}
check('комната без белых углов — брак', PB.cut_verdict(dict(F2, touch_opposite=True), RULES)[0] == PB.REJECT)
check('впритык к противоположным краям — не брак',
      PB.cut_verdict(dict(F2, bg_light=0.86, white_corners=4, touch_opposite=True), RULES)[0] == PB.DOUBT)
check('обрезан по соседним краям — брак', PB.cut_verdict(dict(F2, bg_light=0.95, white_corners=4, touch_opposite=False), RULES)[0] == PB.REJECT)

# рамка товара: тумба остаётся, телевизор — снаружи
tv = np.array(img('obrezka-televizor').convert('RGB'))
h, w = tv.shape[:2]
_, _, f = PB.cut_check(Image.fromarray(tv), RULES)
x0, y0, x1, y1 = (round(c * s) for c, s in zip(f['box'], (w, h, w, h)))
ys, xs = np.where(tv.max(axis=2) < 60)
top = ys < h // 2                                                    # тёмное в верхней половине — экран
sx0, sx1, sy0, sy1 = xs[top].min(), xs[top].max() + 1, ys[top].min(), ys[top].max() + 1
check('рамка не захватывает телевизор', y0 >= sy1, (f['box'], sy1 / h))
check('рамка держит всю тумбу', x1 - x0 > 0.35 * w and y1 > 0.8 * h, f['box'])

# тот же телевизор опущен на тумбу и перекрывает её — отрезать нечем
over = tv.copy()
screen = tv[sy0:sy1, sx0:sx1].copy()
over[sy0:sy1, sx0:sx1] = 255
bottom = y0 + (y1 - y0) // 2
over[bottom - (sy1 - sy0):bottom, sx0:sx1] = screen
v, why, _ = PB.cut_check(Image.fromarray(over), RULES)
check('телевизор перекрывает товар — брак', v == PB.REJECT and 'телевизор вплотную' in why, f'{v}: {why}')

# прозрачный фон = белый: тот же товар в RGBA не становится браком
clear = np.array(img('chistoe-stul-tonkie-nozhki').convert('RGBA'))
clear[clear[:, :, :3].min(axis=2) > 245] = 0                       # белое → прозрачное чёрное
clear = Image.fromarray(clear)
check('прозрачный фон читается как белый', PB.cut_check(clear, RULES)[0] == PB.CLEAN)

v, why, _ = PB.cut_check(Image.new('RGB', (800, 800), 'white'), RULES)
check('пустой белый кадр — не «чистое»', v == PB.DOUBT and 'не найден' in why, f'{v}: {why}')

# вердикт — чистая функция над числами: «сомнительное» между чистым и браком
F = {'bg_light': 1.0, 'extra': 0, 'extra_ratio': 0.0, 'touch': 0}
check('касание одной стороны — сомнительное', PB.cut_verdict(dict(F, touch=1), RULES)[0] == PB.DOUBT)
check('мелкая отдельная деталь — сомнительное', PB.cut_verdict(dict(F, extra=1, extra_ratio=0.05), RULES)[0] == PB.DOUBT)
check('крупный лишний с просветом — обрезка', PB.cut_verdict(dict(F, extra=1, extra_ratio=0.4, gap=0.1), RULES)[0] == PB.CROP)
check('крупный лишний вплотную рядом — сомнительное', PB.cut_verdict(dict(F, extra=1, extra_ratio=0.4, gap=0.01), RULES)[0] == PB.DOUBT)
check('два предмета одной величины — не режем', PB.cut_verdict(dict(F, extra=1, extra_ratio=0.9, gap=0.1, twin=True), RULES)[0] == PB.DOUBT)
check('обрезка в комнате не спасает', PB.cut_verdict(dict(F, extra=1, extra_ratio=0.4, gap=0.1, bg_light=0.5), RULES)[0] == PB.REJECT)
check('фон светлый не везде — сомнительное', PB.cut_verdict(dict(F, bg_light=0.85), RULES)[0] == PB.DOUBT)

# выключатель: в конфиге репо ВЫКЛ, спрос не меняется, фото не качаются
check('в репо фильтр включён (директор после показа 200, TG 4881)', RULES['enabled'] is True)


def no_fetch(url):
    raise AssertionError('выключенный фильтр пошёл за фото')


WANT = {'1:chist': {'role': 'диван', 'image_url': '//cdn/chistoe-divan'},
        '1:brak': {'role': 'стенка', 'image_url': 'https://cdn/brak-tv-v-stenke'},
        '1:tumba': {'role': 'тв-тумба', 'image_url': 'https://cdn/obrezka-televizor'},
        '1:kover': {'role': 'ковёр', 'image_url': 'https://cdn/brak-komnata'},
        '1:net': {'role': 'диван', 'image_url': 'https://cdn/net-takogo'}}
OFF = copy.deepcopy(RULES)
OFF['enabled'] = False
got, st = PB.cut_gate(WANT, OFF, fetcher=no_fetch)
check('выключен: тот же спрос', got is WANT and st['checked'] == 0)
_off_path = os.path.join(tempfile.mkdtemp(), 'photo-cut-filter-off.json')
with open(_off_path, 'w', encoding='utf-8') as _f:
    json.dump(OFF, _f, ensure_ascii=False)
_saved_rules_path, PB.CUT_RULES = PB.CUT_RULES, _off_path
try:
    check('выключен: mesh_queue.photo_gate ничего не меняет', MQ.photo_gate(WANT) is WANT)
finally:
    PB.CUT_RULES = _saved_rules_path

on = copy.deepcopy(RULES)
on['enabled'] = True
on['cache'] = os.path.join(tempfile.mkdtemp(), 'cache.json')
calls = []


def fake_fetch(url):
    calls.append(url)
    return img(url.rsplit('/', 1)[1])


got, st = PB.cut_gate(WANT, on, fetcher=fake_fetch)
check('включён: брак убран, остальное на месте', sorted(got) == ['1:chist', '1:kover', '1:net', '1:tumba'], sorted(got))
check('включён: счётчики', (st['checked'], st['rejected'], st['crop'], st['errors']) == (3, 1, 1, 1), st)
check('с обрезкой — рамка в выходе, у прочих её нет',
      len(got['1:tumba'].get('cut_box') or []) == 4 and 'cut_box' not in got['1:chist'] and 'cut_box' not in WANT['1:tumba'], got['1:tumba'])
check('роль без меша не проверяется', not any('brak-komnata' in u for u in calls), calls)
check('адрес без схемы дополняется https', 'https://cdn/chistoe-divan' in calls, calls)
calls.clear()
got2, _ = PB.cut_gate(WANT, on, fetcher=fake_fetch)
check('повтор берёт вердикт и рамку из кэша (качает только то, что не скачалось)',
      calls == ['https://cdn/net-takogo'] and got2 == got, calls)
on2 = copy.deepcopy(on)
on2['measure']['screen_min_frame'] = 0.9                             # телевизор перестаём узнавать
calls.clear()
got3, _ = PB.cut_gate(WANT, on2, fetcher=fake_fetch)
check('сменили порог — кэш не используется, вердикт новый', '1:brak' in got3 and len(calls) == 4, (sorted(got3), calls))



def cut_off(url):
    if 'brak-tv' in url:
        raise KeyboardInterrupt                                      # прогон прервали на втором фото
    return fake_fetch(url)


on3 = copy.deepcopy(on)
on3['cache'] = os.path.join(tempfile.mkdtemp(), 'sub', 'cache.json')
on3['cache_every'] = 1
try:
    PB.cut_gate(WANT, on3, fetcher=cut_off)
except KeyboardInterrupt:
    pass
calls.clear()
PB.cut_gate(WANT, on3, fetcher=fake_fetch)
check('прерванный прогон не теряет уже проверенное', 'https://cdn/chistoe-divan' not in calls and len(calls) == 3, calls)

on4 = copy.deepcopy(on)
on4['cache'] = os.path.join(FIX, 'chistoe-divan.jpg', 'cache.json')   # «папка» — это файл: записать некуда
got4, st4 = PB.cut_gate(WANT, on4, fetcher=fake_fetch)
check('кэш не записался — отбор всё равно работает', '1:brak' not in got4 and st4['rejected'] == 1, (sorted(got4), st4))

print(f'ИТОГ: провалов {len(fails)}')
sys.exit(1 if fails else 0)
