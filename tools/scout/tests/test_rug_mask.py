"""Маска ковра по фото магазина (T-20261211-kovry; владелец TG 5131: вырезка съела светлый рисунок ковра) на синтетике: светлый рисунок у края,
круглый, фигурный, кайма двух цветов, пёстрая кайма, сторож, цвета с фото, подключение в cut_checks.
    python tools/scout/tests/test_rug_mask.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, SCOUT)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from scipy import ndimage  # noqa: E402

import cut_checks as CC  # noqa: E402
import rug_mask as RM  # noqa: E402

fails = 0


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    fails += 0 if cond else 1


def card(bg=(255, 255, 255)):
    return np.full((600, 800, 3), bg, np.uint8)


def no_holes(m):
    return not (ndimage.binary_fill_holes(m) & ~m).any()


# 1. прямоугольный ковёр, светлый рисунок вплотную к краю (его съедала прежняя маска: светлое ~ фон, связано с краем)
im = card()
im[100:500, 150:650] = (150, 140, 135)                       # тёмный ковёр
im[100:500, 150:210] = (232, 228, 220)                       # светлая широкая полоса у левого края (светлее ковра, но не цвет фона)
im[250:300, 150:650] = (236, 232, 226)                       # светлая полоса поперёк до обоих краёв
m, info = RM.rug_mask(im)
check('светлая полоса у края и поперёк: ковёр целиком, дыр нет', no_holes(m) and m[275, 400] and m[275, 160] and m[300, 180], str(info))
check('светлый рисунок: форма — прямоугольный, принято', info['форма'] == 'прямоугольный' and info['ok'], str(info))
check('фон снаружи не захвачен', not m[50, 400] and not m[550, 400] and not m[300, 100] and not m[300, 700])

# 2. светлый узор у края (угол ковра светлее фона не бывает, но светлый на тёмном краю): угловая плашка
im = card()
im[100:500, 150:650] = (90, 90, 120)
im[100:180, 150:260] = (238, 238, 238)                       # светлая плашка в углу ковра
m, info = RM.rug_mask(im)
check('светлая плашка в углу ковра внутри контура', m[120, 170] and no_holes(m), str(info))

# 3. круглый ковёр
im = card()
yy, xx = np.mgrid[:600, :800]
disk = ((xx - 400) / 220.0) ** 2 + ((yy - 300) / 220.0) ** 2 <= 1
im[disk] = (120, 100, 90)
im[(((xx - 400) / 60.0) ** 2 + ((yy - 300) / 60.0) ** 2 <= 1)] = (250, 250, 250)           # светлое пятно в центре
m, info = RM.rug_mask(im)
check('круглый: форма круглый, центр заполнен, углы нет', info['форма'] == 'круглый' and m[300, 400] and not m[100, 200] and no_holes(m), str(info))

# 4. фигурный (L): оболочка не нужна, дыра внутри закрыта
im = card()
im[60:560, 150:350] = (80, 120, 90)
im[380:560, 150:750] = (80, 120, 90)
im[430:470, 220:280] = (238, 238, 238)                      # светлая «дыра» внутри
m, info = RM.rug_mask(im)
check('фигурный: форма фигурный, внешний угол L пуст, дыра закрыта', info['форма'] == 'фигурный' and not m[150, 500] and m[450, 250] and no_holes(m), str(info))

# 5. кайма двух цветов: белые углы, кремовые бока (одна медиана ловила только белое)
im = card()
im[:, :100] = (247, 246, 244)
im[:, 700:] = (247, 246, 244)
im[100:500, 150:650] = (221, 217, 206)
m, info = RM.rug_mask(im)
check('белые углы и кремовые бока — оба фон, ковёр отделён', not m[300, 40] and not m[300, 760] and m[300, 400] and info['форма'] == 'прямоугольный', str(info))

# 6. пёстрая кайма — ковёр во весь кадр: не трогаем
rng = np.random.default_rng(1)
im = rng.integers(0, 255, (600, 800, 3), dtype=np.uint8)
m, info = RM.rug_mask(im)
check('пёстрая кайма: кадр целиком, принято', m.all() and info['форма'] == 'весь кадр' and info['ok'], str(info))

# 7. сторож: контур мал (ковёр сливается с фоном) — не принято, маска = кадр
im = card()
im[280:320, 380:420] = (200, 200, 200)
m, info = RM.rug_mask(im)
check('сторож: слишком малый контур — не принято', (not info['ok']) and m.all(), str(info))

# 8. сторож дыр: сырая маска рваная (много просветов внутри контура) — не принято
im = card()
im[100:500, 150:650] = (90, 90, 120)
for y in range(110, 490, 30):
    for x in range(160, 640, 30):
        im[y:y + 12, x:x + 12] = (255, 255, 255)           # замкнутые просветы цвета фона
m, info = RM.rug_mask(im, {'holes_max': 0.05})
check('сторож дыр: доля дыр выше порога — не принято', (not info['ok']) and 'дыр' in info['причина'], str(info))
m, info = RM.rug_mask(im)
check('при боевом пороге те же просветы закрыты заливкой — дыр нет', info['ok'] and no_holes(m), str(info))

# 9. фон не отделился (ковёр почти весь кадр)
im = card()
im[3:597, 3:797] = (110, 100, 100)
m, info = RM.rug_mask(im)
check('ковёр почти во весь кадр: маска — кадр целиком', m.all(), str(info))

# 10. подключение в cut_checks: выключатель и цвета с фото
check('is_rug: только ковёр и только при включении', CC.is_rug('ковёр', {'rug': {'enabled': True}}) and not CC.is_rug('ковёр', {'rug': {'enabled': False}})
      and not CC.is_rug('диван', {'rug': {'enabled': True}}) and not CC.is_rug('ковёр', {}))
check('боевой конфиг: правило ковра включено', CC.load_rules().get('rug', {}).get('enabled') is True)
im = card()
im[100:500, 150:650] = (150, 140, 135)
shape = Image.fromarray(np.dstack([np.full((600, 800, 3), 7, np.uint8), np.zeros((600, 800), np.uint8)]), 'RGBA')   # вырезка сети пуста
out, info = CC.apply_rug(Image.fromarray(im), shape, {'rug': {'enabled': True}})
px = np.asarray(out)
check('apply_rug: непрозрачно внутри контура, цвет с фото, не из вырезки', tuple(px[300, 400]) == (150, 140, 135, 255) and px[50, 50, 3] == 0, str(px[300, 400]))
bad = Image.fromarray(np.random.default_rng(2).integers(0, 255, (600, 800, 3), dtype=np.uint8))
out2, info2 = CC.apply_rug(bad, shape, {'rug': {'enabled': True}})
check('apply_rug: пёстрая кайма — вырезка как есть', out2 is shape, str(info2))

# 11. мера выеденного
sq = np.zeros((100, 100), bool)
sq[10:90, 10:90] = True
cut = sq.copy()
cut[10:40, 10:30] = False
check('solidity_loss: целый прямоугольник ≈ 0, с откусом заметно больше', RM.solidity_loss(sq) < 0.005 and RM.solidity_loss(cut) > 0.03)

# 12. надпись магазина (TG 5131, Hometex): строка тёмных букв у угла фото
def letters(img, x0, y0, n=5, hh=18, step=24, col=(70, 60, 55)):
    for i in range(n):                                                # «буквы»: тонкие штрихи, не заливка
        x = x0 + i * step
        img[y0:y0 + hh, x:x + 3] = col
        img[y0:y0 + 3, x:x + 14] = col
        img[y0 + hh - 3:y0 + hh, x:x + 14] = col


im = card()
im[100:500, 150:650] = (236, 230, 220)                              # светлый ковёр на белом фоне
letters(im, 120, 105, step=16)                                               # строка букв: частью за левым краем, частью поверх ковра
m, info = RM.rug_mask(im)
check('надпись у края ковра и поверх него: фото не принято (берём следующее)', info.get('ok') is False and info.get('логотип') is True, str(info))
im = card()
im[100:500, 150:650] = (236, 230, 220)
im[103:106, 88:152] = (70, 60, 55)                                   # подчёркивание: надпись соединена с ковром, значит попадает в контур
letters(im, 88, 85, n=4, step=16)                                            # строка букв выше ковра и рядом с ним, на ковёр не заходит
m, info = RM.rug_mask(im)
ys, xs = np.nonzero(m)
check('надпись рядом, не на ковре: в контур не входит, стороны прямые', info.get('ok') is True and info.get('мелочи_вне_контура', 0) >= 1 and xs.min() >= 148 and ys.min() >= 98
      and not m[40, 60] and m[300, 400], str(info))
im = card()
im[100:500, 150:650] = (236, 230, 220)
im[96:104, 540:600] = (236, 230, 220)                                # выступ у края (бирка того же цвета) — стороны прямые по длинным краям
m, info = RM.rug_mask(im)
rows = np.nonzero(m.any(1))[0]
check('выступ у края: прямая сторона, не оболочка по выбросу', info.get('форма') == 'прямоугольный' and rows.min() >= 99, str(info))

# 13. срез каймы по факту цвета фона (Диалог: белая кайма по углам и справа внизу)
im = card()
im[100:500, 150:650] = (150, 140, 135)
im[100:112, 150:162] = (250, 250, 250)                              # белая кайма карточки в углу ковра (цвет фона)
im[488:500, 638:650] = (250, 250, 250)
m, info = RM.rug_mask(im)
check('белая кайма по углам срезана по цвету', not m[104, 154] and not m[494, 644] and m[300, 400], str(info))

# 14. скорость: большое фото считается на уменьшенном
big = np.full((2400, 3200, 3), 255, np.uint8)
big[400:2000, 600:2600] = (150, 140, 135)
import time as _t  # noqa: E402
t0 = _t.time()
m, info = RM.rug_mask(big)
check('большое фото: маска нужного размера и быстро', m.shape == big.shape[:2] and _t.time() - t0 < 20 and m[1200, 1600], f'{_t.time() - t0:.1f} с')

print('\nИТОГ:', 'ВСЁ ЗЕЛЁНОЕ' if not fails else f'{fails} упало')
sys.exit(1 if fails else 0)
