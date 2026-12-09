#!/usr/bin/env python3
"""Кромка, съеденная чистками (T-20261208-42): белая ножка на белом фоне снова целая; нечего возвращать — вырезка байт-в-байт.

Фикстуры `fixtures/cut_kromki/` — консоль №68 пробы (дуб и белый, белые тонкие ножки на белом фоне): фото и сырая маска BiRefNet.
Цепочка идёт настоящая (`cutout_one.cut_shape`), сеть не нужна.

  python tools/scout/tests/test_edge_keep.py      (numpy, pillow, scipy, opencv)
"""
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SCOUT, 'salad'))
sys.path.insert(0, SCOUT)
sys.path.insert(0, os.path.dirname(SCOUT))      # tools/ — remlab_tmp
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_edge_keep')
try:
    import torch  # noqa: F401
except ImportError:                      # CI без torch: preprocess использует его только внутри функций
    sys.modules['torch'] = types.ModuleType('torch')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import cutout_one as CO1  # noqa: E402
import edge_keep as EK  # noqa: E402

FIX = os.path.join(HERE, 'fixtures', 'cut_kromki')
FAILS = []


def ok(cond, msg):
    print(('  ✓ ' if cond else '  ✗ ') + msg)
    if not cond:
        FAILS.append(msg)


def console():
    photo = Image.open(os.path.join(FIX, 'console.photo.png')).convert('RGB')
    net = photo.convert('RGBA')
    net.putalpha(Image.open(os.path.join(FIX, 'console.net.png')).convert('L'))
    return photo, net


def chain(photo, net, on):
    os.environ['CUTOUT_EDGE_KEEP'] = '1' if on else '0'
    shape, info = CO1.cut_shape(photo, net, role='консоль')
    os.environ.pop('CUTOUT_EDGE_KEEP', None)
    return np.asarray(shape), shape, info


def square(side=120, colour=(236, 236, 236), net_alpha=255):
    """Светлый квадрат на белом: фото, маска сети, вырезка = та же маска."""
    rgb = np.full((side, side, 3), 252, np.uint8)
    rgb[30:90, 30:90] = colour
    alpha = np.zeros((side, side), np.uint8)
    alpha[30:90, 30:90] = 255
    net = Image.fromarray(np.dstack([rgb, np.where(alpha > 0, net_alpha, 0).astype(np.uint8)]), 'RGBA')
    return rgb, net, alpha


def main():
    cfg = EK.load_rules()
    ok(cfg['enabled'] is True, 'настройка включена (слово владельца, голос 4948)')

    # ── №68: белая ножка консоли на белом фоне ──
    photo, net = console()
    a, _, ia = chain(photo, net, on=False)
    b, _, ib = chain(photo, net, on=True)
    back = (b[..., 3] > 127) & (a[..., 3] <= 127)
    ok('edge_keep' not in ia, 'выключено (CUTOUT_EDGE_KEEP=0) — отчёта шага нет')
    ok((ib.get('edge_keep') or {}).get('applied') is True, f'№68: шаг сработал ({ib.get("edge_keep")})')
    ok(int(back.sum()) >= 40, f'№68: возвращено точек кромки {int(back.sum())} (≥ 40)')
    leg = (slice(183, 190), slice(118, 133))          # щель поперёк белой ножки под столешницей
    ok(int(back[leg].sum()) >= 12, f'№68: щель в белой ножке закрыта ({int(back[leg].sum())} точек)')
    changed = np.any(a != b, axis=2)
    net_a = np.asarray(net)[..., 3]
    ok(bool((net_a[changed] >= cfg['net_sure']).all()), 'тронуты только точки, где сеть уверена в товаре')
    ok(bool((b[..., 3] >= a[..., 3]).all()), 'шаг ничего не отнимает')
    ok(np.array_equal(b[..., :3][back], np.asarray(photo)[back]), 'цвет возвращённых точек — из фото')

    # ── нечего возвращать — тот же объект ──
    rgb, net, alpha = square()
    src = Image.fromarray(rgb, 'RGB')
    shape = Image.fromarray(np.dstack([rgb, alpha]), 'RGBA')
    info = {'studio': {'applied': True, 'bg': [252, 252, 252]}}
    out, rep = EK.apply(src, net, shape, 'комод', info, cfg)
    ok(out is shape and rep == {}, 'вырезка равна маске сети — тот же объект, отчёт пустой')

    # ── выкус в светлом боку — закрывается ──
    bitten = alpha.copy()
    bitten[50:62, 80:90] = 0
    cut = Image.fromarray(np.dstack([rgb, bitten]), 'RGBA')
    out, rep = EK.apply(src, net, cut, 'комод', info, cfg)
    ok(rep.get('applied') and np.array_equal(np.asarray(out)[..., 3], alpha), f'выкус в боку светлой вещи закрыт ({rep})')

    # ── сеть не уверена — не возвращаем ──
    _, unsure, _ = square(net_alpha=150)
    out, rep = EK.apply(src, unsure, cut, 'комод', info, cfg)
    ok(out is cut and rep == {}, 'сеть не уверена (α 150) — вырезка прежняя')

    # ── тонкая светлая кайма у тёмной вещи — не возвращаем ──
    drgb, dnet, dalpha = square(colour=(40, 40, 40))
    drgb[30:90, 88:90] = (240, 240, 240)
    trimmed = dalpha.copy()
    trimmed[30:90, 88:90] = 0
    dcut = Image.fromarray(np.dstack([drgb, trimmed]), 'RGBA')
    out, rep = EK.apply(Image.fromarray(drgb, 'RGB'), dnet, dcut, 'комод', info, cfg)
    ok(out is dcut and rep == {}, f'снятая светлая кайма у тёмной вещи остаётся снятой ({rep})')

    # ── настенное/плоское и неровный фон — не трогаем ──
    out, rep = EK.apply(src, net, cut, 'картина', info, cfg)
    ok(out is cut and rep == {}, 'картина — шаг не работает')
    out, rep = EK.apply(src, net, cut, 'стенка', info, cfg)
    ok(out is cut and rep == {}, 'стенка (декор на полках) — возврат не работает')
    out, rep = EK.apply(src, net, cut, 'комод', {'studio': {'applied': False}}, cfg)
    ok(out is cut and rep == {}, 'не студийный фон — шаг не работает')

    # ── белая кайма вокруг рамы картины — снимается; у вещи без контрастного края и у других типов — нет ──
    art = np.full((220, 200, 3), 244, np.uint8)
    art[40:180, 50:150] = (180, 150, 120)                 # деревянная рама
    art[46:174, 56:144] = (238, 238, 238)                 # светлое полотно
    loose = np.zeros((220, 200), np.uint8)
    loose[32:188, 42:158] = 255                           # маска захватила полосу фона 8 px вокруг рамы
    tight = np.zeros((220, 200), np.uint8)
    tight[40:180, 50:150] = 255                           # сеть видит раму точно
    thin = np.zeros((220, 200), np.uint8)
    thin[37:183, 47:153] = 255                            # вырезка наросла полосой фона 3 px сверх сети
    frame_src = Image.fromarray(art, 'RGB')
    frame_net = Image.fromarray(np.dstack([art, tight]), 'RGBA')
    frame_cut = Image.fromarray(np.dstack([art, thin]), 'RGBA')
    out, rep = EK.apply(frame_src, frame_net, frame_cut, 'картина', {}, cfg)
    ok(rep.get('halo_px', 0) > 1000 and np.array_equal(np.asarray(out)[..., 3], tight), f'кайма вокруг рамы снята, рама и полотно целы ({rep})')
    out, rep = EK.apply(frame_src, frame_net, frame_cut, 'комод', {}, cfg)
    ok(out is frame_cut and rep == {}, 'то же у комода — кайму не снимаем (тип не из halo_roles)')
    dark_art = art.copy()
    dark_art[37:183, 47:153][thin[37:183, 47:153] > tight[37:183, 47:153]] = (60, 60, 60)     # сверх сети — не фон, а часть товара
    dark_cut = Image.fromarray(np.dstack([dark_art, thin]), 'RGBA')
    out, rep = EK.apply(Image.fromarray(dark_art, 'RGB'), frame_net, dark_cut, 'картина', {}, cfg)
    ok(out is dark_cut and rep == {}, f'сверх сети не цвет фона — не трогаем ({rep})')
    big = Image.fromarray(np.dstack([art, loose]), 'RGBA')
    small = np.zeros((220, 200), np.uint8)
    small[60:160, 70:130] = 255
    out, rep = EK.apply(frame_src, Image.fromarray(np.dstack([art, small]), 'RGBA'), big, 'картина', {}, cfg)
    ok(out is big and rep == {}, f'сеть видит лишь часть (сверх неё слишком много) — не трогаем ({rep})')

    print('ИТОГ:','всё прошло' if not FAILS else f'упало {len(FAILS)}: {FAILS}')
    return 1 if FAILS else 0


if __name__ == '__main__':
    sys.exit(main())
