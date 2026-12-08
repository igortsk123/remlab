#!/usr/bin/env python3
"""T-20261208-28: фильтр фото «вырежется ли товар чисто» (photo_bg.cut_*) на 8 настоящих фото фида и выключатель в отборе под меши.

Фото — уменьшенные копии (длинная сторона 480) из разметки глазом 08.12. Без БД и сети; нужны numpy, pillow, opencv.
  python tools/scout/tests/test_photo_cut.py
"""
import copy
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
    'brak-televizor': (PB.REJECT, 'отдельный предмет'),             # телевизор над тумбой
    'brak-rossyp-detalej': (PB.REJECT, 'отдельный предмет'),
    'brak-obrezano': (PB.REJECT, 'упирается в края'),
}
for name, (want_v, word) in EXPECT.items():
    v, why, f = PB.cut_check(img(name), RULES)
    check(f'{name}: {want_v}', v == want_v and word in why, f'{v}: {why} {f}')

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
check('фон светлый не везде — сомнительное', PB.cut_verdict(dict(F, bg_light=0.85), RULES)[0] == PB.DOUBT)

# выключатель: в конфиге репо ВЫКЛ, спрос не меняется, фото не качаются
check('в репо фильтр выключен', RULES['enabled'] is False)


def no_fetch(url):
    raise AssertionError('выключенный фильтр пошёл за фото')


WANT = {'1:chist': {'role': 'диван', 'image_url': '//cdn/chistoe-divan'},
        '1:brak': {'role': 'тв-тумба', 'image_url': 'https://cdn/brak-televizor'},
        '1:kover': {'role': 'ковёр', 'image_url': 'https://cdn/brak-komnata'},
        '1:net': {'role': 'диван', 'image_url': 'https://cdn/net-takogo'}}
got, st = PB.cut_gate(WANT, RULES, fetcher=no_fetch)
check('выключен: тот же спрос', got is WANT and st['checked'] == 0)
check('выключен: mesh_queue.photo_gate ничего не меняет', MQ.photo_gate(WANT) is WANT)

on = copy.deepcopy(RULES)
on['enabled'] = True
on['cache'] = os.path.join(tempfile.mkdtemp(), 'cache.json')
calls = []


def fake_fetch(url):
    calls.append(url)
    return img(url.rsplit('/', 1)[1])


got, st = PB.cut_gate(WANT, on, fetcher=fake_fetch)
check('включён: брак убран, остальное на месте', sorted(got) == ['1:chist', '1:kover', '1:net'], sorted(got))
check('включён: счётчики', (st['checked'], st['rejected'], st['errors']) == (2, 1, 1), st)
check('роль без меша не проверяется', not any('brak-komnata' in u for u in calls), calls)
check('адрес без схемы дополняется https', 'https://cdn/chistoe-divan' in calls, calls)
calls.clear()
got2, _ = PB.cut_gate(WANT, on, fetcher=fake_fetch)
check('повтор берёт вердикт из кэша (качает только то, что не скачалось)', calls == ['https://cdn/net-takogo'] and got2.keys() == got.keys(), calls)
on2 = copy.deepcopy(on)
on2['verdict']['extra_ratio_reject'] = 9.0
calls.clear()
got3, _ = PB.cut_gate(WANT, on2, fetcher=fake_fetch)
check('сменили порог — кэш не используется, вердикт новый', '1:brak' in got3 and len(calls) == 3, (sorted(got3), calls))



def cut_off(url):
    if 'brak-televizor' in url:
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
check('прерванный прогон не теряет уже проверенное', 'https://cdn/chistoe-divan' not in calls and len(calls) == 2, calls)

on4 = copy.deepcopy(on)
on4['cache'] = os.path.join(FIX, 'chistoe-divan.jpg', 'cache.json')   # «папка» — это файл: записать некуда
got4, st4 = PB.cut_gate(WANT, on4, fetcher=fake_fetch)
check('кэш не записался — отбор всё равно работает', '1:brak' not in got4 and st4['rejected'] == 1, (sorted(got4), st4))

print(f'ИТОГ: провалов {len(fails)}')
sys.exit(1 if fails else 0)
