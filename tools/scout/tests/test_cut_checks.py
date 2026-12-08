"""Автопроверки вырезки (T-20261208-36; владелец TG 4825) на синтетике: заполнение плоских сплошных по силуэту фото,
просветы, куски, край кадра, выключатели.
    python tools/scout/tests/test_cut_checks.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, SCOUT)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import cut_checks as CC  # noqa: E402

fails = 0


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    fails += 0 if cond else 1


R = CC.load_rules()
check('боевой конфиг читается, все выключатели выключены (поведение конвейера прежнее)',
      R['holes']['fix_enabled'] is False and R['look']['enabled'] is False)
check('нет файла или битый — пустой конфиг, плоских типов нет', CC.load_rules('/nonexistent.json') == {} and not CC.is_flat('ковёр', {}))


def card(bg=(255, 255, 255)):
    return np.full((600, 800, 3), bg, np.uint8)


# зеркало: белое стекло в тонкой раме, сеть оставила только часть рамы
yy, xx = np.mgrid[:600, :800]
r = np.hypot(yy - 300, xx - 400)
mirror = card()
mirror[r <= 200] = (253, 253, 253)               # стекло почти как фон
mirror[(r <= 200) & (r > 194)] = (110, 110, 90)  # рама
ring = (r <= 200) & (r > 194)
alpha = np.where(ring & ~((xx > 400) & (yy > 300)), 255, 0).astype(np.uint8)   # четверть рамы потеряна
mir = {**R, 'holes': {**R['holes'], 'bg_tolerance': 1.0}}
out, info = CC.fill_flat(mirror, alpha, mir)
disk = (r <= 196)
check('зеркало: стекло внутри рамы восстановлено (≥ 99 % круга)', float((out[disk] > 127).mean()) >= 0.99, str(float((out[disk] > 127).mean())))
check('зеркало: фон за рамой не добавлен', not (out[r > 204] > 127).any())
check('маска только расширяется', bool((out >= alpha).all()) and info['filled_px'] > 0)

# ковёр: из прямоугольника вырван кусок, открытый к краю предмета (fill holes по маске его не видит)
rug = card()
rug[120:480, 100:700] = (200, 195, 190)
a = np.zeros((600, 800), np.uint8)
a[120:480, 100:700] = 255
a[250:480, 380:600] = 0
check('вырванный кусок не замкнут — по просветам маски его не видно', CC.holes_share(a) == 0.0)
out, _ = CC.fill_flat(rug, a, R)
check('ковёр: вырванный кусок восстановлен по силуэту фото', float((out[122:478, 102:698] > 127).mean()) >= 0.999)

# целый ковёр с тенью карточки: шаг по силуэту не идёт, тень не прирастает; замкнутый шов внутри закрыт
shaded = rug.copy()
shaded[480:488, 100:700] = (235, 235, 235)
whole = np.zeros((600, 800), np.uint8)
whole[120:480, 100:700] = 255
whole[300:302, 200:600] = 40
out, info = CC.fill_flat(shaded, whole, R)
check('целая маска: тень не добавлена', not (out[481:488] > 127).any() and info['rebuilt'] is False, str(info))
check('целая маска: шов внутри контура закрыт', bool((out[300:302, 200:600] == 255).all()))
torn = a.copy()
out, info = CC.fill_flat(shaded, torn, R)
check('разорванная маска: достроена, тень карточки снята', info['rebuilt'] is True and not (out[482:488, 150:650] > 127).any(), str(info))

# предохранитель: фон не отделяется
out, info = CC.fill_flat(np.full((600, 800, 3), 80, np.uint8) + (np.indices((600, 800)).sum(0) % 90)[..., None].astype(np.uint8), a, R)
check('фон не отделился — маска не тронута', info.get('skipped') and bool((out == a).all()), str(info))

# цвет добавленного — с фото
shape = Image.fromarray(np.dstack([np.zeros((600, 800, 3), np.uint8), a]), 'RGBA')
filled, info = CC.apply_flat(Image.fromarray(rug), shape, R)
px = filled.getpixel((500, 350))
check('apply_flat: добавленные точки берут цвет фото и непрозрачны', px == (200, 195, 190, 255), str(px))

# полупрозрачный шов: уплотнён, посчитан, цвет с фото; почти плотное (254) цвет вырезки не меняет
seam = np.zeros((600, 800), np.uint8)
seam[120:480, 100:700] = 254
seam[300:302, 200:600] = 150
filled, info = CC.apply_flat(Image.fromarray(rug), Image.fromarray(np.dstack([np.zeros((600, 800, 3), np.uint8), seam]), 'RGBA'), R)
check('полупрозрачный шов уплотнён и посчитан', filled.getpixel((400, 301)) == (200, 195, 190, 255) and info['filled_px'] == 800, f'{filled.getpixel((400, 301))} {info}')
check('почти плотные точки цвет не меняют', filled.getpixel((400, 200)) == (0, 0, 0, 255), str(filled.getpixel((400, 200))))

# роли
check('плоские — ковёр, зеркало, картина; стеллаж и стул — нет',
      all(CC.is_flat(x, R) for x in ('ковёр', 'зеркало', 'картина')) and not any(CC.is_flat(x, R) for x in ('стеллаж', 'стул', 'стенка', None, '')))

# просветы, куски, край
frame = np.zeros((600, 800), np.uint8)
frame[100:500, 100:700] = 255
frame[200:400, 200:600] = 0
check('просвет внутри контура посчитан', abs(CC.holes_share(frame) - (200 * 400) / (400 * 600)) < 0.01)
two = np.zeros((600, 800), np.uint8)
two[300:500, 100:400] = 255
two[100:200, 450:650] = 255
two[10:13, 10:13] = 255
check('два крупных куска, крошка не считается', CC.pieces(two, 0.05) == 2)
check('край кадра не задет', CC.edges_touched(two) == [])
two[0:100, 300:350] = 255
check('край кадра задет — назван', CC.edges_touched(two) == ['верх'])
check('поводы посмотреть: стеллаж — просветы; ковёр — просветы не считаются',
      any('просветы' in s for s in CC.look(frame, 'стеллаж', R)) and not any('просветы' in s for s in CC.look(frame, 'ковёр', R)))
check('крупное отброшенное вырезкой (suspect) — повод посмотреть; мелочь — нет',
      any('отбросила' in s for s in CC.look(a, 'комод', R, {'suspect': True, 'dropped_share': 0.05})) and CC.look(a, 'комод', R, {'suspect': False, 'dropped_components': 5}) == [])
check('цельный предмет вдали от края — поводов нет', CC.look(a, 'комод', R) == [])

# тень под товаром (владелец TG 4865): серая полоса у низа, которой не было в маске сети
sofa = card()
sofa[200:400, 150:650] = (120, 70, 40)
sofa[400:420, 200:600] = (150, 150, 150)
body = np.zeros((600, 800), np.uint8)
body[200:400, 150:650] = 255
with_shadow = body.copy()
with_shadow[400:408, 200:600] = 255
check('тень: серая полоса под предметом замечена', CC.shadow_left(sofa, with_shadow, R, net=body)[1] > 50)
check('тень: полоса, которую сама сеть считает предметом, не помечается', CC.shadow_left(sofa, with_shadow, R, net=with_shadow)[1] == 0)
check('тень: без полосы пометки нет', CC.shadow_left(sofa, body, R)[1] == 0)
asked = []
CC.look(body, 'диван', R, rgb=sofa, net=lambda: asked.append(1) or body)
check('маску сети не спрашиваем, пока цвет ничего не заподозрил', not asked)
check('тень — повод посмотреть', any('тень' in s for s in CC.look(with_shadow, 'диван', R, rgb=sofa, net=lambda: body)))

check('тень на фото: пятно под предметом найдено, даже когда вырезка его уже убрала', CC.photo_shadow(sofa, body, R)[1] > 50)
clean = card()
clean[200:400, 150:650] = (120, 70, 40)
check('тени на фото нет: чистый белый у низа', CC.photo_shadow(clean, body, R)[1] == 0)
pale = card()
pale[200:408, 150:650] = (225, 225, 225)
pale_mask = np.zeros((600, 800), np.uint8)
pale_mask[200:408, 150:650] = 255
check('светлая серая мебель без тени — не тень, и в вырезке пометки нет', CC.photo_shadow(pale, pale_mask, R)[1] == 0 and not any('тень' in s for s in CC.look(pale_mask, 'диван', R, rgb=pale)))

print('итог:', 'OK' if not fails else f'ПРОВАЛОВ {fails}')
sys.exit(1 if fails else 0)
