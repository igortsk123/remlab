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
im[100:500, 150:162] = (250, 250, 250)                              # белая кайма карточки полосой вдоль левой стороны и снизу (цвет фона): у прямого ковра снимается ЛИНИЕЙ
im[488:500, 150:650] = (250, 250, 250)
m, info = RM.rug_mask(im)
check('белая кайма вдоль сторон срезана по цвету прямой линией', not m[300, 156] and not m[494, 400] and m[300, 400] and m[300, 170], str(info))

# 15. родная кромка не срезается (правки 2: Hometex — чёрная рамка, Брера — тёмная рамка кругом): полоса своего цвета по всем сторонам — часть товара
im = card()
im[100:500, 150:650] = (20, 20, 20)                                  # чёрная резиновая рамка 12 px
im[112:488, 162:638] = (110, 55, 25)                                 # коричневое полотно
m, info = RM.rug_mask(im)
check('чёрная рамка по всем сторонам осталась в маске', m[300, 158] and m[108, 400] and m[492, 400] and m[300, 642], str(info))
check('сохранённая кромка записана в info', bool(info.get('кромка_сохранена')), str(info))
im = card()
im[100:500, 150:650] = (130, 140, 160)
im[100:500, 150:154] = (40, 45, 70)                                   # тёмная кромка 4 px слева и справа, рисунок есть: полосы вдоль
im[100:500, 646:650] = (40, 45, 70)
m, info = RM.rug_mask(im)
check('тёмная кромка слева/справа не срезана', m[300, 156] and m[300, 644] and info.get('срезано_по_сторонам_px', [0, 0])[:2] == [0, 0], str(info))
# но тень между фоном и ковром (светлее ковра, нейтральная, ровная) по-прежнему срезается
im = card()
im[100:500, 150:650] = (90, 70, 60)
im[100:500, 150:156] = (225, 225, 225)
m, info = RM.rug_mask(im)
check('светлая ровная полоса тени у края срезана', not m[300, 152] and m[300, 400], str(info))

# 16. прямоугольный: край прямой, светлый рисунок у края выемок не делает (Банги)
im = card()
im[100:500, 150:650] = (225, 165, 30)
for x0 in range(170, 640, 70):
    im[100:103, x0:x0 + 30] = (250, 248, 244)                           # светлые зубцы узора вплотную к верхнему краю, цвет почти как у фона
    im[497:500, x0 + 10:x0 + 40] = (250, 248, 244)
m, info = RM.rug_mask(im)
check('светлый рисунок у верхнего и нижнего края: выемок нет, край прямой', info.get('форма') == 'прямоугольный' and
      len({int(np.nonzero(m[:, x])[0].min()) for x in range(180, 620, 7)}) == 1 and len({int(np.nonzero(m[:, x])[0].max()) for x in range(180, 620, 7)}) == 1, str(info))

# 17. ряд значков одной высоты ВНУТРИ полотна (узор, не надпись; Юник Графитовый) — фото принимается
im = card()
im[100:500, 150:650] = (70, 65, 75)
for k in range(8):
    im[280:300, 220 + k * 50:236 + k * 50] = (150, 145, 155)
m, info = RM.rug_mask(im)
check('ряд значков внутри полотна — узор, не надпись: принято', info.get('ok') is True and not info.get('логотип'), str(info))
# и светлые полосы подгиба вдоль концов (край самого ковра, длинные) не «надпись поверх ковра»
im = card()
im[100:500, 150:650] = (70, 65, 75)
im[100:500, 160:180] = (130, 125, 135)
im[100:500, 620:640] = (130, 125, 135)
im[96:100, 150:160] = (130, 125, 135)
im[500:504, 640:650] = (130, 125, 135)
m, info = RM.rug_mask(im)
check('светлые полосы вдоль концов ковра — не надпись', info.get('ok') is True, str(info))
# 18. Hometex 17116078730466182208 / 6482108021195571541: на угол ковра заходит ОДНА буква из строки, остальные вне контура — фото не принято
im = card()
im[100:500, 150:650] = (236, 230, 220)
letters(im, 92, 104, n=4, step=18)                                         # последняя буква (x=146…160) задевает ковёр на 10 px
m, info = RM.rug_mask(im)
check('строка букв задевает угол ковра одной буквой: фото не принято', info.get('ok') is False and info.get('логотип') is True, str(info))

# 19. выбор маски на сайте и в туре (приёмка 66 Г): не принято / выключено — ПРЕЖНЯЯ маска, всё фото — только если и она мала
on, off = {'rug': {'enabled': True}}, {'rug': {'enabled': False}}
im = card()
im[100:500, 150:650] = (236, 230, 220)
letters(im, 92, 104, n=4, step=18)                                         # как в п. 18: фото не принято сторожем
m, info = RM.site_mask(im, on)
old, cover = RM.legacy_mask(im)
check('ковёр с буквами: сторож не принял — прежняя маска, не всё фото, белые поля вне кадра ковра', info['маска'] == 'прежняя' and np.array_equal(m, old) and m.mean() < 0.6 and not m[20, 20] and not m[580, 780], str(info))
im = card()
im[100:500, 150:650] = (150, 140, 135)
m_on, i_on = RM.site_mask(im, on)
m_off, i_off = RM.site_mask(im, off)
check('выключатель true: принятая фото — новая маска', i_on['маска'] == 'новая' and m_on[300, 400], str(i_on))
check('выключатель false: прежняя маска, новая не считается', i_off['маска'] == 'прежняя' and 'rug_mask' not in i_off and np.array_equal(m_off, RM.legacy_mask(im)[0]), str(i_off))
check('rug_enabled: тот же флаг, что у is_rug', RM.rug_enabled(on) and not RM.rug_enabled(off) and not RM.rug_enabled({}) and CC.is_rug('ковёр', on) == RM.rug_enabled(on))
im = card()
im[280:330, 380:430] = (150, 140, 135)                                     # ковёр мал на карточке: и прежняя маска < 30 % — всё фото, как всегда
m, info = RM.site_mask(im, off)
check('и прежняя маска < 30 % — всё фото', info['маска'] == 'всё фото' and m.all(), str(info))
m, info = RM.site_mask(im, on)
check('включено, не принято, прежняя < 30 % — всё фото', info['маска'] == 'всё фото' and m.all(), str(info))
src_dr = open(os.path.join(SCOUT, 'draft_render.py'), encoding='utf-8').read()
body = src_dr[src_dr.index('def _paste_rug'):src_dr.index('def _paste_rug') + 4000]
check('_paste_rug берёт маску через site_mask (один выключатель на оба пути), а не rug_mask напрямую', 'site_mask(' in body and '_RM.rug_mask(' not in body)

# 20. Ска 3997104765396791777: светлая кремовая кромка карточки слева (≈10 px, зерно бумаги), ковёр тёмный — кромка срезается целиком
im = card()
im[60:540, 60:740] = (50, 45, 25)
rng = np.random.RandomState(5)
im[60:540, 60:71] = np.clip(np.array((215, 215, 200)) + rng.randint(-14, 15, (480, 11, 3)), 0, 255)
m, info = RM.rug_mask(im)
check('светлая кромка слева срезана (тёмный ковёр)', info.get('ok') is True and not m[300, 62] and m[300, 90], str(info))
# 21. «Тут Рядом Легко Синий» 5357692069031462360: скруглённые углы тёмного ковра на белом — белые уголки в маску не входят, сторона и сам ковёр целы
im = card()
yy, xx = np.mgrid[0:600, 0:800]
rr = 30
body = (yy >= 110) & (yy < 490) & (xx >= 30) & (xx < 770)
cx = np.clip(xx, 30 + rr, 770 - 1 - rr)
cy = np.clip(yy, 110 + rr, 490 - 1 - rr)
body &= (xx - cx) ** 2 + (yy - cy) ** 2 <= rr * rr
im[body] = (60, 75, 100)
m, info = RM.rug_mask(im)
check('скруглённые углы: белый уголок не в маске, центр ковра в маске', info.get('ok') is True and not m[112, 34] and not m[487, 34] and m[300, 400], str(info))
# 22. светлый ковёр с рисунком в углу на белом фоне (контраст мал): углы не режем — рисунок у угла остаётся
im = card()
im[100:500, 150:650] = (225, 222, 215)
im[100:140, 150:190] = (200, 190, 180)
m, info = RM.rug_mask(im)
check('светлый ковёр: рисунок в углу не срезан', info.get('ok') is True and m[110, 160], str(info))

# 14. скорость: большое фото считается на уменьшенном
big = np.full((2400, 3200, 3), 255, np.uint8)
big[400:2000, 600:2600] = (150, 140, 135)
import time as _t  # noqa: E402
t0 = _t.time()
m, info = RM.rug_mask(big)
check('большое фото: маска нужного размера и быстро', m.shape == big.shape[:2] and _t.time() - t0 < 20 and m[1200, 1600], f'{_t.time() - t0:.1f} с')

print('\nИТОГ:', 'ВСЁ ЗЕЛЁНОЕ' if not fails else f'{fails} упало')
sys.exit(1 if fails else 0)
