#!/usr/bin/env python3
"""«Состав» (T-20261208-38): тень на полу внутри вырезки уходит, всё остальное — байт-в-байт.

Фикстуры `fixtures/floor_shadow/` — диван №2 пробы (угловой, деревянная рейка-опора, серая студийная тень): фото, наша вырезка и маска
BiRefNet-matting (сеть в проверке не грузится — подменяется этой маской).

  python tools/scout/tests/test_floor_shadow.py      (numpy, pillow, scipy, opencv)
"""
import os
import sys
import types

try:
    import torch  # noqa: F401
except ImportError:                      # CI без torch: preprocess (через cutout_one) использует его только внутри функций
    sys.modules['torch'] = types.ModuleType('torch')

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SCOUT, 'salad'))
sys.path.insert(0, SCOUT)
import floor_shadow as FS  # noqa: E402

FIX = os.path.join(HERE, 'fixtures', 'floor_shadow')
FAILS = []


def ok(cond, msg):
    print(('  ✓ ' if cond else '  ✗ ') + msg)
    if not cond:
        FAILS.append(msg)


def sofa():
    photo = Image.open(os.path.join(FIX, 'sofa.photo.png')).convert('RGB')
    alpha = np.asarray(Image.open(os.path.join(FIX, 'sofa.cut.png')).convert('L'))
    matting = np.asarray(Image.open(os.path.join(FIX, 'sofa.matting.png')).convert('L'))
    shape = Image.fromarray(np.dstack([np.asarray(photo), alpha]), 'RGBA')
    return photo, shape, matting


def no_net(*_):
    raise AssertionError('сеть позвана там, где тени внутри нет')


def parts(photo, alpha):
    """Рейка (тёплое дерево) и тень (нейтрально-серое) в нижней четверти предмета: сколько точек каждой остаётся в маске."""
    rgb = np.asarray(photo).astype(np.int16)
    ys = np.where((alpha > 128).any(axis=1))[0]
    low = np.zeros(alpha.shape, bool)
    low[int(ys.max() - (ys.max() - ys.min()) * 0.25):] = True
    wood = low & (rgb[..., 0] - rgb[..., 2] > 35)
    mean = rgb.mean(axis=2)
    grey = low & (rgb.max(axis=2) - rgb.min(axis=2) <= 4) & (mean > 70) & (mean < 190)
    return wood, grey


def main():
    cfg = FS.load_rules()
    ok(cfg['enabled'] is True and len(cfg['matting_revision']) == 40, 'шаг включён (владелец TG 4933), ревизия matting закреплена')
    photo, shape, matting = sofa()
    old = np.asarray(shape)

    out, rep = FS.apply(photo, shape, 'диван', matting=lambda *_: matting)
    new = np.asarray(out)[..., 3]
    ok(rep.get('applied') is True and rep['removed_px'] > 1500, f'диван: тень внутри вырезки найдена и убрана ({rep})')
    wood, grey = parts(photo, old[..., 3])
    before, after = int((grey & (old[..., 3] > 128)).sum()), int((grey & (new > 128)).sum())
    ok(before > 1000 and after < before * 0.35, f'серая пластина тени ушла: было {before} точек, стало {after}')
    kept_before, kept_after, total = int((wood & (old[..., 3] > 128)).sum()), int((wood & (new > 128)).sum()), int(wood.sum())
    ok(kept_after >= kept_before and kept_after > total * 0.9, f'деревянная рейка цела: на фото {total}, было в вырезке {kept_before}, стало {kept_after}')
    ys = np.where((old[..., 3] > 128).any(axis=1))[0]
    top = int(ys.max() - (ys.max() - ys.min()) * cfg['zone_from_bottom'])
    ok(np.array_equal(new[:top], old[:top, :, 3]) and np.array_equal(np.asarray(out)[:top], old[:top]), 'выше нижней зоны вырезка не изменилась ни на байт')

    # без тени — та же вырезка (тот же объект), сеть не грузится
    plain = Image.new('RGB', (200, 160), (255, 255, 255))
    a = np.zeros((160, 200), np.uint8)
    a[40:130, 40:160] = 255
    px = np.asarray(plain).copy()
    px[a > 0] = (150, 90, 40)
    plain = Image.fromarray(px)
    cut = Image.fromarray(np.dstack([px, a]), 'RGBA')
    out2, rep2 = FS.apply(plain, cut, 'комод', matting=no_net)
    ok(out2 is cut and rep2 == {}, 'товар без тени: вырезка та же, отчёт пуст, сеть не звали')

    out3, rep3 = FS.apply(photo, shape, 'ковёр пушистый', matting=no_net)
    ok(out3 is shape and rep3 == {}, 'настенное и плоское (по первому слову роли) не проверяется')
    os.environ['CUTOUT_FLOOR_SHADOW'] = '0'
    out4, _ = FS.apply(photo, shape, 'диван', matting=no_net)
    os.environ.pop('CUTOUT_FLOOR_SHADOW')
    ok(out4 is shape, 'CUTOUT_FLOOR_SHADOW=0 выключает шаг')

    def broken(*_):
        raise OSError('нет весов')

    out5, rep5 = FS.apply(photo, shape, 'диван', matting=broken)
    ok(out5 is shape and rep5['applied'] is False and 'нет весов' in rep5['error'], 'сеть недоступна: вырезка прежняя, отказ виден в отчёте')

    # посторонний кусок из matting, не касающийся предмета, не возвращается
    stray = matting.copy()
    stray[-6:, :12] = 255
    out6 = np.asarray(FS.apply(photo, shape, 'диван', matting=lambda *_: stray)[0])[..., 3]
    ok(not (out6[-6:, :12] > 128).any(), 'отдельный посторонний кусок из matting не берётся')

    # фото комнаты (край кадра пёстрый) — не трогаем и сеть не зовём
    room = np.asarray(photo).copy()
    wall = np.random.default_rng(1).integers(60, 210, room.shape, dtype=np.uint8)
    side = np.asarray(shape)[..., 3] == 0
    side[:, 40:-40] = False
    side[:40] = np.asarray(shape)[:40, :, 3] == 0
    room[side] = wall[side]
    out7, rep7 = FS.apply(Image.fromarray(room), shape, 'диван', matting=no_net)
    ok(out7 is shape and rep7 == {}, 'снимок в комнате: тень не лечим, сеть не зовём')

    # matting принёс крупный посторонний кусок, прилипший к предмету — отказ, вырезка прежняя
    greedy = matting.copy()
    ys = np.where((old[..., 3] > 128).any(axis=1))[0]
    greedy[int(ys.max() - (ys.max() - ys.min()) * 0.3):] = 255
    out8, rep8 = FS.apply(photo, shape, 'диван', matting=lambda *_: greedy)
    ok(out8 is shape and rep8['applied'] is False and 'слишком много' in rep8['error'], f'matting добавил лишний предмет: вырезка прежняя ({rep8.get("error")})')

    # шаг стоит в единой цепочке вырезки
    import cutout_one as CO1
    seen = []
    real = FS.apply
    FS.apply = lambda src, shp, role=None, **_: (seen.append(role), (shp, {'applied': True, 'matting': 'x'}))[1]
    try:
        shp, info = CO1.cut_shape(plain, cut, role='комод')
    finally:
        FS.apply = real
    ok(seen == ['комод'] and info['floor_shadow']['applied'], 'cutout_one.cut_shape зовёт шаг и кладёт отчёт в info["floor_shadow"]')

    print(f'ИТОГ: упало {len(FAILS)}')
    return 1 if FAILS else 0


if __name__ == '__main__':
    sys.exit(main())
