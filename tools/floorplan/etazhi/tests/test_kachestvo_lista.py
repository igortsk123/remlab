"""Качество листа программой (T-хвост-28.11/качество-листа, Fable otvet-72 п.4, п.7): синтетика ± и заморозка, $0, без сети и чужих папок.
Чистый лист (стены, подписи) → «хороший», без флагов; тот же лист размыть / повернуть на 8° / обрезать по стене / уменьшить вдвое → флаг появился;
−контроли: ослабленный порог — флага нет; лист из списка заморозки в выборку не попадает; сумма списка не сошлась — отказ.
Запуск: python tools/floorplan/etazhi/tests/test_kachestvo_lista.py (нужны numpy и opencv; оценщик доворота — tools/floorplan/cleanup.py)."""
import copy
import hashlib
import json
import os
import sys
import tempfile

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import kachestvo_lista as K  # noqa: E402

fails = []
n = 0


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + info) if info else ''))
    if not ok:
        fails.append(name)


def sheet():
    """чистый лист 1400×960: наружные стены 8 точек, перегородки, подписи комнат крупным шрифтом; фон бумаги 245 с лёгким шумом"""
    rng = np.random.RandomState(7)
    img = np.full((960, 1400, 3), 245, np.uint8)
    x0, y0, x1, y1 = 150, 110, 1250, 850
    cv2.rectangle(img, (x0, y0), (x1, y1), (20, 20, 20), 8)
    for (a, b, c, d) in ((520, y0, 520, 520), (x0, 520, 900, 520), (900, y0, 900, y1), (520, 520, 520, y1), (900, 600, x1, 600)):
        cv2.line(img, (a, b), (c, d), (20, 20, 20), 8)
    k = 0
    for (cx, cy) in ((200, 260), (580, 260), (950, 260), (200, 680), (580, 680), (960, 700), (960, 400), (300, 150), (700, 150), (1050, 150)):
        cv2.putText(img, '%d.%d' % (12 + k, 3 + k), (cx, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (20, 20, 20), 2, cv2.LINE_AA)
        k += 1
    noise = rng.normal(0, 1.5, img.shape)
    return np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)


def keys(img, rules=None):
    d = K.classify_image(img, rules or K.load_rules())
    return d, {x['key'] for x in d['flags']}


RULES = K.load_rules()
base = sheet()
d0, k0 = keys(base)
check('чистый лист: вердикт «хороший», флагов нет', d0['verdict'] == 'хороший' and not k0, '%s %s' % (d0['verdict'], d0['reasons']))
f0 = d0['features']
check('чистый лист: признаки разумны (знаков ≥ 8, высота знака ≥ 7, штрих ≥ 3)', f0['n_glyphs'] >= 8 and f0['glyph_h'] >= 7 and f0['stroke'] >= 3,
      'знаков %s, высота %s, штрих %s' % (f0['n_glyphs'], f0['glyph_h'], f0['stroke']))

# размыть
blur = cv2.GaussianBlur(base, (0, 0), 3.5)
dB, kB = keys(blur)
check('размытый: флаг размытия, лист «плохой»', bool(kB & {'blur', 'blur_strong'}) and dB['verdict'] == 'плохой', '%s; edge_w %s' % (sorted(kB), dB['features']['edge_w_px']))
check('размытие: переход чернил шире исходного', dB['features']['edge_w_px'] > 2 * f0['edge_w_px'], '%s → %s' % (f0['edge_w_px'], dB['features']['edge_w_px']))

# повернуть на 8°
M = cv2.getRotationMatrix2D((700, 480), 8.0, 1.0)
rot = cv2.warpAffine(base, M, (1400, 960), flags=cv2.INTER_CUBIC, borderValue=(245, 245, 245))
dR, kR = keys(rot)
check('повёрнут на 8°: флаг «повёрнут» (мягкий, как в ред.1) → «граница», не «хороший»',
      bool(kR & {'skew', 'skew_strong'}) and dR['verdict'] == 'граница' and all(x['kind'] == 'soft' for x in dR['flags']),
      '%s; угол %s; %s' % (sorted(kR), dR['features']['skew_deg'], dR['verdict']))
check('повёрнут на 8°: угол оценён оценщиком доворота 7…9°', dR['features']['skew_deg'] is not None and 7.0 <= dR['features']['skew_deg'] <= 9.0, str(dR['features']['skew_deg']))

# обрезать по стене: края кадра идут по наружным стенам сверху и слева
cut = base[106:, 146:]
dC, kC = keys(cut)
check('обрезан по стене: флаг «обрезан»', 'cut' in kC, '%s; кромка %s' % (sorted(kC), dC['features']['edge_run']))

# уменьшить вдвое
half = cv2.resize(base, (700, 480), interpolation=cv2.INTER_AREA)
dH, kH = keys(half)
check('уменьшен вдвое: флаг «лист мелкий»', 'small_sheet' in kH, '%s; сторона %s' % (sorted(kH), dH['features']['short_side']))
check('уменьшен вдвое: высота знака упала', dH['features']['glyph_h'] < f0['glyph_h'], '%s → %s' % (f0['glyph_h'], dH['features']['glyph_h']))

# 3D/рендер: градиентная заливка с текстурой и неровный фон
rng = np.random.RandomState(3)
r3 = base.copy().astype(np.float32)
yy, xx = np.mgrid[0:960, 0:1400]
r3 *= (0.45 + 0.55 * (xx / 1400.0))[..., None]                       # тень поперёк листа
r3 += rng.normal(0, 14, r3.shape)                                       # зерно/текстура пола
r3 = np.clip(r3, 0, 255).astype(np.uint8)
d3, k3 = keys(r3)
check('рендер с тенью и текстурой: флаг «не чертёж»', 'not_drawing' in k3, '%s; текстура %s, фон %s' % (sorted(k3), d3['features']['tex_share'], d3['features']['bg_range']))

# два плана рядом
two = np.full((960, 2800, 3), 245, np.uint8)
two[:, :1400] = base
two[:, 1400:] = base
dT, kT = keys(two)
check('два плана рядом: флаг «не один план»', 'multi_plan' in kT, '%s; второй %s' % (sorted(kT), dT['features']['second_share']))

# ложные срабатывания, найденные на показе 28.11: тонкая рамка страницы и бледная сетка — не «обрезан» и не «размыт»; лист на 45° — не «косо» (угол неопределён)
grid = base.copy()
grid[::20, :] = np.minimum(grid[::20, :], 225)
grid[:, ::20] = np.minimum(grid[:, ::20], 225)
cv2.rectangle(grid, (0, 0), (1399, 959), (70, 70, 70), 1)
dG, kG = keys(grid)
check('рамка страницы (1 точка) и бледная сетка: нет флагов «обрезан» и «размыт»', not (kG & {'cut', 'blur', 'blur_strong'}), '%s; кромка %s, переход %s' % (sorted(kG), dG['features']['edge_run'], dG['features']['edge_w_px']))
canvas = np.full((1400, 1400, 3), 245, np.uint8)
small = cv2.resize(base, (980, 672), interpolation=cv2.INTER_AREA)
canvas[364:1036, 210:1190] = small
r45 = cv2.warpAffine(canvas, cv2.getRotationMatrix2D((700, 700), 45.0, 1.0), (1400, 1400), flags=cv2.INTER_CUBIC, borderValue=(245, 245, 245))
d45, k45 = keys(r45)
check('лист на 45° (угол неопределён): флагов «косо» нет', not (k45 & {'skew', 'skew_strong'}), '%s; угол %s' % (sorted(k45), d45['features']['skew_deg']))

# −контроли: ослабили порог — флага нет
weak = copy.deepcopy(RULES)
weak['flags']['skew_strong']['min_deg'] = 30.0
weak['flags']['skew']['min_deg'] = 30.0
check('−контроль: порог угла 30° — «косо» на 8° не срабатывает', not (set(x['key'] for x in K.flags(dR['features'], weak)) & {'skew', 'skew_strong'}))
off = copy.deepcopy(RULES)
off['flags']['small_sheet']['enabled'] = False
check('−контроль: флаг выключен (enabled=false) — молчит', 'small_sheet' not in {x['key'] for x in K.flags(dH['features'], off)})
check('граница: один мягкий флаг (тонкий штрих) → «граница», не «плохой»', K.verdict(dict(f0, stroke=4.0), RULES)['verdict'] == 'граница')
check('два мягких флага (под углом + тонкий штрих) → «плохой», главная причина одна', (lambda d: d['verdict'] == 'плохой' and d['main'] == 'под углом')(
    K.verdict(dict(f0, persp=3.5, stroke=4.0), RULES)))
check('обрезан — справка (композиция, не резкость): сам лист плохим не делает', (lambda d: d['verdict'] == 'хороший' and d['flags'] and all(x['kind'] == 'info' for x in d['flags']))(K.verdict(dict(f0, edge_run=0.9), RULES)))
check('жёсткий флаг один (сильное размытие) → «плохой»', K.verdict(dict(f0, edge_w=4.0, blur_ratio=1.5), RULES)['verdict'] == 'плохой')

# ред.3 (линейка — разметка владельца): флаги ред.1 возвращены, «лист мелкий» и «почти нет знаков» — справка
check('перспектива ≥ 7° (порог «снято под углом» подобран по A) → жёсткий флаг → «плохой»', K.verdict(dict(f0, persp=8.0), RULES)['verdict'] == 'плохой')
check('перспектива 6° (ниже подобранного порога жёсткого) — только мягкий «чуть под углом» → «граница»', K.verdict(dict(f0, persp=6.0), RULES)['verdict'] == 'граница')
check('повёрнут ≥ 5° + перспектива ≥ 3° (два мягких) → «плохой»', K.verdict(dict(f0, skew_deg=9.0, persp=3.5), RULES)['verdict'] == 'плохой')
check('одна мягкая перспектива 3,5° → «граница»', K.verdict(dict(f0, persp=3.5), RULES)['verdict'] == 'граница')
check('текст мелкий (знаки 5 точек, сторона листа большая) → мягкий → «граница»', K.verdict(dict(f0, glyph_h=5.0, n_glyphs=40), RULES)['verdict'] == 'граница')
for nm, ff in (('короткая сторона 400 («лист мелкий» — справка)', dict(f0, short_side=400)), ('мало знаков 5 («почти нет знаков» — справка)', dict(f0, n_glyphs=5, glyph_h=0.0))):
    dd = K.verdict(ff, RULES)
    check('справка не влияет на вердикт: %s → «хороший»' % nm, dd['verdict'] == 'хороший' and dd['flags'] and all(x['kind'] == 'info' for x in dd['flags']), str(dd['flags']))
check('−контроль: тот же лист с одной стороной 400 И мелкими знаками → «заведомо мелко» → «плохой»', K.verdict(dict(f0, short_side=400, glyph_h=5.0, n_glyphs=40), RULES)['verdict'] == 'плохой')
# не чертёж: нужны полутона (рендер/3D дают много серого, резкий чёрно-белый чертёж с шумом бумаги — мало)
nd_on = K.flags(dict(f0, tex_share=0.1, bg_range=0.5, tone_share=0.5), RULES)
nd_off = K.flags(dict(f0, tex_share=0.1, bg_range=0.5, tone_share=0.1), RULES)
check('не чертёж: текстура + неровный фон + полутона 50 % → флаг', 'not_drawing' in {x['key'] for x in nd_on})
check('−контроль: те же текстура и фон, но полутонов 10 % (резкий ч/б чертёж) → флага нет', 'not_drawing' not in {x['key'] for x in nd_off})
check('несколько планов и чернила вне главного — справка: содержание кадра, лист плохим не делают (в том числе вдвоём)',
      all(K.verdict(ff, RULES)['verdict'] == 'хороший' for ff in (dict(f0, n_big=2, second_share=0.4, main_share=0.8), dict(f0, n_big=2, second_share=0.4, main_share=0.5))))

# жёсткая ступень «заведомо мелко»: короткая сторона < 500 И знаки < 7 при ≥ 20 знаках
ds = K.verdict(dict(f0, short_side=450, glyph_h=5.5, n_glyphs=40), RULES)
check('заведомо мелко: сторона 450 и знаки 5,5 точки → «плохой», главная «мелко»', ds['verdict'] == 'плохой' and ds['main'] == 'мелко' and 'small_certain' in {x['key'] for x in ds['flags']}, str(ds['flags']))
check('−контроль: сторона 450, но знаки 12 → не «заведомо» (хороший)', K.verdict(dict(f0, short_side=450, glyph_h=12.0, n_glyphs=40), RULES)['verdict'] == 'хороший')
check('−контроль: знаки 5,5, но сторона 900 → не «заведомо» (только мягкий «текст мелкий» → граница)', 'small_certain' not in {x['key'] for x in K.verdict(dict(f0, short_side=900, glyph_h=5.5, n_glyphs=40), RULES)['flags']})
check('−контроль: сторона 450, знаки 5,5, но знаков меньше 20 (не судим) → без «заведомо»', 'small_certain' not in {x['key'] for x in K.verdict(dict(f0, short_side=450, glyph_h=5.5, n_glyphs=12), RULES)['flags']})

# одна главная причина; зависимые от размытия гасятся
dm = K.verdict(dict(f0, edge_w=4.0, blur_ratio=1.5, n_big=3, second_share=0.4, main_share=0.5), RULES)
km = {x['key'] for x in dm['flags']}
check('размыто: «не один план» и «чернила вне главного» погашены, главная — «размыто»', dm['verdict'] == 'плохой' and dm['main'] == 'размыто' and not (km & {'multi_plan', 'ink_outside'}), '%s %s' % (dm['main'], sorted(km)))
dn = K.verdict(dict(f0, n_big=3, second_share=0.4, main_share=0.5), RULES)
check('−контроль: без размытия те же признаки не гасятся (остаются справкой, лист «хороший»)', dn['verdict'] == 'хороший' and 'multi_plan' in {x['key'] for x in dn['flags']}, str(dn['flags']))

# «нет цифр»: грубая оценка по числу знаков — справка; точный ответ читателя подписей — мягкий флаг
dg = K.verdict(dict(f0, n_glyphs=10), RULES)
check('нет цифр (грубо): мало знаков → только справка → «хороший», в причине слово «грубая»', dg['verdict'] == 'хороший' and 'грубая' in dg['reasons'] and all(x['kind'] == 'info' for x in dg['flags']), dg['reasons'])
de = K.verdict(dict(f0, n_glyphs=60), RULES, 0)
check('нет цифр (точно): читатель подписей нашёл 0 → флаг есть, слово «точный»', 'no_digits' in {x['key'] for x in de['flags']} and 'точный' in de['reasons'], de['reasons'])
dp = K.verdict(dict(f0, n_glyphs=10), RULES, 7)
check('читатель нашёл 7 подписей → грубая оценка не применяется', 'no_digits' not in {x['key'] for x in dp['flags']} and dp['verdict'] == 'хороший', str(dp['flags']))

# пометка «предварительно» у плохого; у остальных пусто
check('плохой по виду — пометка «плохой по виду — предварительно», у хорошего/границы пометки нет', ds['note'] == 'плохой по виду — предварительно' and dg['note'] == '' and K.verdict(f0, RULES)['note'] == '')

# чёрные поля скриншота срезаются: поля ≠ «обрезан» и ≠ «чернила вне главного»
bars = cv2.copyMakeBorder(base, 0, 0, 120, 120, cv2.BORDER_CONSTANT, value=(0, 0, 0))
bars = cv2.copyMakeBorder(bars, 90, 90, 0, 0, cv2.BORDER_CONSTANT, value=(0, 0, 0))
dBr, kBr = keys(bars)
check('чёрные поля скриншота: срезаны (bars_px > 0), ложного «обрезан»/«чернила вне главного» нет, лист «хороший»',
      min(dBr['features']['bars_px']) > 50 and not (kBr & {'cut', 'ink_outside', 'multi_plan'}) and dBr['verdict'] == 'хороший', '%s %s %s' % (dBr['features']['bars_px'], sorted(kBr), dBr['verdict']))
nostrip = copy.deepcopy(RULES)
nostrip['border_strip']['enabled'] = False
dBn = K.classify_image(bars, nostrip)
check('−контроль: срез выключен — поля считаются чернилами (флагов больше или признаки хуже)', dBn['features']['bars_px'] == [0, 0, 0, 0] and
      ({x['key'] for x in dBn['flags']} - kBr or dBn['features']['edge_run'] > dBr['features']['edge_run']), '%s %s' % (sorted({x['key'] for x in dBn['flags']}), dBn['features']['edge_run']))
check('чистый лист: чёрных полей нет (bars_px = 0)', f0['bars_px'] == [0, 0, 0, 0], str(f0['bars_px']))

# инверсный лист (T-v98-kod-c, владелец TG 2288): фон тёмный, стены светлые → признак `inverse` (медиана фона < 0,3, справка); обращение листа — только за флагом, по умолчанию выкл
dark = 255 - base                                      # тот же лист «наоборот»: фон ≈ 10, стены и подписи ≈ 235
dI, kI = keys(dark)
check('инверсный лист: флаг «inverse», медиана фона < 0,3', 'inverse' in kI and dI['features']['bg_median'] < 0.3, '%s; фон %s' % (sorted(kI), dI['features']['bg_median']))
check('инверсный лист: «inverse» — справка (kind=info), сам вердикт не меняет',
      all(x['kind'] == 'info' for x in dI['flags'] if x['key'] == 'inverse') and K.verdict(dict(dI['features']), RULES)['verdict'] == K.verdict(dict(dI['features'], bg_median=0.9), RULES)['verdict'])
check('−контроль: обычный светлый лист — «inverse» нет, медиана фона ≥ 0,3', 'inverse' not in k0 and f0['bg_median'] >= 0.3, str(f0['bg_median']))
tight = copy.deepcopy(RULES)
tight['flags']['inverse']['max_bg_median'] = 0.0
check('−контроль: порог 0 — тёмный лист не помечается', 'inverse' not in {x['key'] for x in K.flags(dI['features'], tight)})
check('порог 0,3 записан в правилах с «откуда» (бриф, совет 98), а не в коде', RULES['flags']['inverse']['max_bg_median'] == 0.3 and 'T-v98-kod-c' in RULES['flags']['inverse']['_why'])
check('обращение листа по умолчанию ВЫКЛ: rules.invert_sheet.enabled = false, лист не обращён (inverted = false)', RULES['invert_sheet']['enabled'] is False and dI['features']['inverted'] is False)
on = copy.deepcopy(RULES)
on['invert_sheet']['enabled'] = True
dIon = K.classify_image(dark, on)
check('флаг обращения включён: тёмный лист обращён целиком (255 − x = исходный светлый лист), чернила и стены те же, что у светлого (±5 %)',
      dIon['features']['inverted'] is True and abs(dIon['features']['ink_share'] - f0['ink_share']) <= 0.05 * f0['ink_share'] and dIon['features']['bars_px'] == [0, 0, 0, 0]
      and abs(dIon['features']['stroke'] - f0['stroke']) <= 0.05 * f0['stroke'],
      'ink_share: светлый %s, тёмный как есть %s, тёмный обращён %s' % (f0['ink_share'], dI['features']['ink_share'], dIon['features']['ink_share']))
check('−контроль: без флага чернила тёмного листа считаются мимо — не совпадают со светлым оригиналом (расхождение > 20 %)',
      abs(dI['features']['ink_share'] - f0['ink_share']) > 0.2 * f0['ink_share'], '%s против %s' % (dI['features']['ink_share'], f0['ink_share']))
dLon = K.classify_image(base, on)
check('−контроль: флаг обращения включён, но лист светлый — не обращается, признаки те же', dLon['features']['inverted'] is False and dLon['features']['ink_share'] == f0['ink_share'])
check('признак `inverse` старых таблиц: нет bg_median в признаках (кэш feat116.json) — флага нет, ошибки нет', 'inverse' not in {x['key'] for x in K.flags({k: v for k, v in f0.items() if k != 'bg_median'}, RULES)})

# заморозка: лист из списка в выборку не попадает; сумма не сошлась — отказ
with tempfile.TemporaryDirectory() as td:
    p1 =os.path.join(td, 'sotnya.txt')
    open(p1, 'w', encoding='utf-8').write('kazan-14813541 0123456789abcdef0123456789abcdef\nspb-10228580 fedcba9876543210fedcba9876543210\n')
    p2 = os.path.join(td, 'rezerv74.txt')
    body = 'kazan-14000003\n'
    open(p2, 'w', encoding='utf-8').write(body)
    open(p1, 'w', encoding='utf-8').write('kazan-14813541\nspb-10228580\n')
    with open(os.path.join(td, 'MD5SUMS.txt'), 'w', encoding='utf-8') as fo:      # формат боевой папки: как вывод md5sum
        for fn in ('sotnya.txt', 'rezerv74.txt'):
            fo.write(hashlib.md5(open(os.path.join(td, fn), 'rb').read()).hexdigest() + '  ' + fn + '\n')
    frozen = K.load_frozen(td)
    check('списки заморозки читаются: имена листов, суммы MD5SUMS.txt сошлись', frozen == {'kazan-14813541', 'spb-10228580', 'kazan-14000003'}, str(sorted(frozen)))
    rows = [{'лист': 'kazan-14813541'}, {'лист': 'kazan-14000001'}, {'лист': 'kazan-14000003'}, {'лист': 'omsk-14000002'}]
    left = K.exclude_frozen(rows, frozen)
    check('выборка: замороженные листы выброшены, прочие остались', [r['лист'] for r in left] == ['kazan-14000001', 'omsk-14000002'])
    try:
        K.pick_sample(rows, frozen)
        raised = False
    except ValueError:
        raised = True
    check('−контроль: замороженный лист в выборке → ошибка кода, не молчаливый пропуск', raised)
    check('выборка без замороженных проходит', len(K.pick_sample(left, frozen)) == 2)
    open(p2, 'a', encoding='utf-8').write('kazan-1\n')           # файл изменили, сумма прежняя
    try:
        K.load_frozen(td)
        bad = False
    except ValueError:
        bad = True
    check('сумма списка не сошлась → отказ', bad)
check('нет папки заморозки → пустое множество (признаки считаются, выборку не строим)', K.load_frozen('/нет/такой/папки') == set())

# режим «только новые» (dopisat): новый лист дописан; повторный запуск — 0; дубль_от и лист без картинки пропущены; старые строки не тронуты
import csv  # noqa: E402
with tempfile.TemporaryDirectory() as td:
    setdir = os.path.join(td, 'walls', 'set')
    os.makedirs(setdir)
    idx = os.path.join(setdir, 'index.csv')
    tsv = os.path.join(td, 'kachestvo.tsv')
    nofrozen = os.path.join(td, 'нет-заморозки')

    def put(name, img):
        os.makedirs(os.path.join(setdir, name), exist_ok=True)
        cv2.imwrite(os.path.join(setdir, name, 'plan.png'), img)

    def write_index(names, dups=()):
        with open(idx, 'w', encoding='utf-8', newline='') as fo:
            w = csv.writer(fo)
            w.writerow(['city', 'id', 'папка', 'plan_file', 'дубль_от', 'качество', 'вид_листа'])
            for nm in names:
                c, i = nm.split('-')
                w.writerow([c, i, 'set', 'plan.png', 'kazan-1' if nm in dups else '', 'чистая', ''])

    put('kazan-1', base)
    put('kazan-2', half)
    put('kazan-3', base)
    write_index(['kazan-1', 'kazan-2', 'kazan-3', 'kazan-4'], dups=('kazan-3',))     # kazan-3 — дубль, у kazan-4 нет картинки
    idx_bytes = open(idx, 'rb').read()
    n1 = K.dopisat(idx, tsv, nofrozen)
    rows1 = list(csv.DictReader(open(tsv, encoding='utf-8'), delimiter='\t'))
    check('dopisat: новые листы дописаны (kazan-1, kazan-2), дубль_от и лист без картинки пропущены', n1 == 2 and [r['лист'] for r in rows1] == ['kazan-1', 'kazan-2'], str([r['лист'] for r in rows1]))
    check('dopisat: вердикты те же, что у classify_image (хороший / мелкий лист)', rows1[0]['вердикт'] == d0['verdict'] and 'small_sheet' in rows1[1]['флаги'], '%s / %s' % (rows1[0]['вердикт'], rows1[1]['флаги']))
    bytes1 = open(tsv, 'rb').read()
    n2 = K.dopisat(idx, tsv, nofrozen)
    check('dopisat: повторный запуск подряд — 0 новых, файл не тронут', n2 == 0 and open(tsv, 'rb').read() == bytes1)
    put('kazan-5', blur)
    write_index(['kazan-1', 'kazan-2', 'kazan-3', 'kazan-4', 'kazan-5'], dups=('kazan-3',))
    idx_bytes = open(idx, 'rb').read()
    n3 = K.dopisat(idx, tsv, nofrozen)
    bytes3 = open(tsv, 'rb').read()
    rows3 = list(csv.DictReader(open(tsv, encoding='utf-8'), delimiter='\t'))
    check('dopisat: новый лист дописан в конец, старые строки байт в байт', n3 == 1 and bytes3.startswith(bytes1) and [r['лист'] for r in rows3] == ['kazan-1', 'kazan-2', 'kazan-5'], str([r['лист'] for r in rows3]))
    check('dopisat: размытый новый лист посчитан как плохой', rows3[2]['вердикт'] == 'плохой', rows3[2]['вердикт'])
    check('dopisat: index.csv только читается (байты те же)', open(idx, 'rb').read() == idx_bytes)
    check('dopisat: временных файлов рядом не осталось (атомарная запись); добавилась только карточка RUN.json', sorted(os.listdir(td)) == ['RUN.json', 'kachestvo.tsv', 'walls'], str(sorted(os.listdir(td))))
    card = json.load(open(os.path.join(td, 'RUN.json'), encoding='utf-8'))
    check('карточка прогона: RUN.json в папке таблицы, закончена, статус ok (прогон прошёл)', card.get('status') == 'ok' and bool(card.get('finished_utc')), str(card.get('status')))
    full = os.path.join(td, 'full.tsv')
    K.run(idx, full, nofrozen)
    check('dopisat даёт те же строки, что полный прогон run (без пересчёта старых)', open(full, 'rb').read() == bytes3)
    badtsv = os.path.join(td, 'chuzhoy.tsv')
    open(badtsv, 'w', encoding='utf-8').write('лист\tдругое\nkazan-1\tx\n')
    try:
        K.dopisat(idx, badtsv, nofrozen)
        refused = False
    except ValueError:
        refused = True
    check('−контроль: заголовок не наш → отказ, файл не тронут', refused and open(badtsv, encoding='utf-8').read() == 'лист\tдругое\nkazan-1\tx\n')
    card2 = json.load(open(os.path.join(td, 'RUN.json'), encoding='utf-8'))
    check('−контроль: прогон отказал (чужой заголовок) → карточка fail, а не ok, причина записана', card2.get('status') == 'fail' and 'ValueError' in (card2.get('note') or ''), '%s %s' % (card2.get('status'), card2.get('note')))
    oldtsv = os.path.join(td, 'staryj.tsv')
    old_hdr = '\t'.join(K.COLS[:-2])               # заголовок редакции 1 (без «главная», «пометка»)
    open(oldtsv, 'w', encoding='utf-8').write(old_hdr + '\n')
    try:
        K.dopisat(idx, oldtsv, nofrozen)
        refused_old = False
    except ValueError as e:
        refused_old = 'редакция 2' in str(e)
    check('−контроль: таблица ред.1 (старый заголовок) → отказ с подсказкой про полный прогон, файл не тронут', refused_old and open(oldtsv, encoding='utf-8').read() == old_hdr + '\n')
    check('таблица ред.2: два последних столбца — «главная», «пометка»; у плохого заполнены', K.COLS[-2:] == ['главная', 'пометка'] and rows3[2]['главная'] != '' and rows3[2]['пометка'] == 'плохой по виду — предварительно',
          '%s %s' % (K.COLS[-2:], rows3[2]['главная']))
    lab = os.path.join(td, 'podpisi.tsv')
    open(lab, 'w', encoding='utf-8').write('лист\tподписей\nkazan-1\t0\nkazan-2\t9\n')
    check('читатель подписей: файл --podpisi читается (лист → число)', K.load_labels(lab) == {'kazan-1': 0, 'kazan-2': 9} and K.load_labels(None) is None, str(K.load_labels(lab)))

# скрипт подбора порогов (Дополнение 2 к брифу ред.3): процедура детерминирована, двигает пороги, не виды, файл A — по md5
import kachestvo_lista_podbor as PB  # noqa: E402
check('подбор: сетка включает оба края и шаг', PB._grid(2.0, 3.0, 0.25) == [2.0, 2.25, 2.5, 2.75, 3.0])
synth = []
for i in range(10):      # 10 листов: «плохие» — два мягких (пересечение порога thin_stroke и small_text), «годные» — чистые
    synth.append({'лист': 'b%d' % i, 'ответ': 'плохой', 'группа': '116-ред1-плохой', 'f': dict(f0, stroke=2.0, glyph_h=5.0, n_glyphs=40)})
    synth.append({'лист': 'g%d' % i, 'ответ': 'годный', 'группа': '60-ред1-хороший', 'f': dict(f0)})
v1 = PB.fit(synth, RULES)
v2 = PB.fit(synth, RULES)
check('подбор: два запуска дают одни пороги (детерминизм)', v1 == v2, str(v1))
nm, tpp, prec = PB.score(synth, PB.with_values(RULES, v1))
check('подбор: на разделимых данных точность 100 %, все «плохие» названы', (nm, tpp, prec) == (10, 10, 1.0), str((nm, tpp, prec)))
kinds0 = {k: v['kind'] for k, v in RULES['flags'].items()}
kinds1 = {k: v['kind'] for k, v in PB.with_values(RULES, v1)['flags'].items()}
check('подбор: виды флагов не меняются, двигаются только пороги', kinds0 == kinds1)
with tempfile.TemporaryDirectory() as td:
    bad = os.path.join(td, 'A.tsv')
    open(bad, 'w', encoding='utf-8').write('лист\tответ_владельца\tгруппа\nx\tплохой\t116-ред1-плохой\n')
    try:
        PB.load_a(bad)
        rejected = False
    except SystemExit:
        rejected = True
    check('подбор: не тот файл A (md5) отвергнут', rejected)

# ───────── ред.5 (29.11, T-kachestvo-red5, ответ советника 95): флаг «фото», виды флагов, переход в точках разбора ─────────
def draw_sheet(S, paper=245, noise=1.5, fill=None, seed=7):
    """тот же чертёж, что sheet(), в S раз крупнее (стены, шрифт, координаты); paper — яркость фона, fill — серая заливка комнат"""
    rng = np.random.RandomState(seed)
    W, H = int(1400 * S), int(960 * S)
    img = np.full((H, W, 3), paper, np.uint8)
    x0, y0, x1, y1 = int(150 * S), int(110 * S), int(1250 * S), int(850 * S)
    if fill is not None:
        cv2.rectangle(img, (x0, y0), (x1, y1), fill, -1)
    th = max(1, int(round(8 * S)))
    cv2.rectangle(img, (x0, y0), (x1, y1), (20, 20, 20), th)
    for (a, b, c, d) in ((520, 110, 520, 520), (150, 520, 900, 520), (900, 110, 900, 850), (520, 520, 520, 850), (900, 600, 1250, 600)):
        cv2.line(img, (int(a * S), int(b * S)), (int(c * S), int(d * S)), (20, 20, 20), th)
    k = 0
    for (cx, cy) in ((200, 260), (580, 260), (950, 260), (200, 680), (580, 680), (960, 700), (960, 400), (300, 150), (700, 150), (1050, 150)):
        cv2.putText(img, '%d.%d' % (12 + k, 3 + k), (int(cx * S), int(cy * S)), cv2.FONT_HERSHEY_SIMPLEX, 0.9 * S, (20, 20, 20), max(1, int(round(2 * S))), cv2.LINE_AA)
        k += 1
    if noise:
        img = np.clip(img.astype(np.float32) + rng.normal(0, noise, img.shape), 0, 255).astype(np.uint8)
    return img


def photo_of(img):
    return K.classify_image(img, RULES)['features']['photo_score']


f0ph = dict(f0, flat_share=0.5)          # заготовка признаков с НЕровным фоном: порог photo_score проверяем отдельно от исключения ред.6 (ровный светлый фон)


check('ред.5: признаки «фото» у чистого листа посчитаны (top1, white_share, photo_score), сумма большая', all(f0[c] is not None for c in ('top1', 'white_share', 'photo_score')) and f0['photo_score'] >= 0.6 and 'photo' not in k0,
      'top1 %s, белого %s, сумма %s' % (f0['top1'], f0['white_share'], f0['photo_score']))
check('ред.5: три новых числа и переход в точках разбора — в столбцах таблицы', all(c in K.FEATURE_COLS for c in ('top1', 'white_share', 'photo_score', 'edge_w')))
white = draw_sheet(1.0, paper=255, noise=0)
q30 = cv2.imdecode(cv2.imencode('.jpg', white, [cv2.IMWRITE_JPEG_QUALITY, 30])[1], cv2.IMREAD_COLOR)
dQ, kQ = keys(q30)
check('ред.5: белый лист с чёрными линиями, JPEG q=30 → не фото', 'photo' not in kQ and dQ['features']['photo_score'] >= 0.6, 'сумма %s; %s' % (dQ['features']['photo_score'], sorted(kQ)))
q30n = cv2.imdecode(cv2.imencode('.jpg', base, [cv2.IMWRITE_JPEG_QUALITY, 30])[1], cv2.IMREAD_COLOR)
check('ред.5: тот же чертёж с шумом бумаги, JPEG q=30 → не фото', 'photo' not in keys(q30n)[1], 'сумма %s' % photo_of(q30n))
ph_rng = np.random.RandomState(11)
yy2, xx2 = np.mgrid[0:960, 0:1400]
fotoish = np.clip(base.astype(np.float32) - (70.0 * xx2 / 1400.0)[..., None] + ph_rng.normal(0, 2.0, base.shape), 0, 255).astype(np.uint8)
dF, kF = keys(fotoish)
check('ред.5/6: тот же лист с плавным перепадом освещения на 70 уровней и шумом σ=2 → фото (флаг photo, жёсткий, «плохой», главная «фото»; ред.6: перепад 30 уровней — ровный, 70 — тень)',
      'photo' in kF and dF['verdict'] == 'плохой' and dF['main'] == 'фото' and [x['kind'] for x in dF['flags'] if x['key'] == 'photo'] == ['hard'],
      'сумма %s; %s; %s' % (dF['features']['photo_score'], sorted(kF), dF['main']))
gray_fill = draw_sheet(1.0, paper=255, noise=0, fill=(190, 190, 190))
dGf, kGf = keys(gray_fill)
check('ред.5: серая ровная заливка комнат → не фото', 'photo' not in kGf, 'сумма %s' % dGf['features']['photo_score'])
blue = draw_sheet(1.0, paper=255, noise=0)
blue = np.where(blue > 200, np.array([235, 200, 150], np.uint8), blue).astype(np.uint8)       # голубая подложка (BGR), белого нет совсем
dBl, kBl = keys(blue)
check('ред.5: голубая подложка без белого → не фото (одна плоская заливка: top1 высокий)', 'photo' not in kBl and dBl['features']['white_share'] < 0.05 and dBl['features']['top1'] > 0.6,
      'top1 %s, белого %s' % (dBl['features']['top1'], dBl['features']['white_share']))
# −контроль: чертёж с широкой тёмной рамкой — неровный фон (photo_bg срабатывает, но это только справка), а фото — нет
framed = cv2.copyMakeBorder(white[110:850, 150:1250], 160, 160, 160, 160, cv2.BORDER_CONSTANT, value=(255, 255, 255))
framed[:200, :] = 90
framed[-200:, :] = 90
dFr, kFr = keys(framed)
check('ред.5 −контроль: чистый чертёж с широкой тёмной рамкой: photo_bg срабатывает (справка), photo — нет, лист «хороший»',
      'photo_bg' in kFr and 'photo' not in kFr and dFr['verdict'] == 'хороший' and all(x['kind'] == 'info' for x in dFr['flags'] if x['key'] == 'photo_bg'),
      '%s; bg_range %s; сумма %s; %s' % (sorted(kFr), dFr['features']['bg_range'], dFr['features']['photo_score'], dFr['verdict']))
tiny = np.full((30, 30, 3), 255, np.uint8)
dTn = K.classify_image(tiny, RULES)
check('ред.5: фона меньше 1000 точек — признак не считается (None), флага «фото» нет', dTn['features']['photo_score'] is None and 'photo' not in {x['key'] for x in dTn['flags']})

# виды флагов и пороги ред.5
KINDS5 = {'photo': 'hard', 'not_drawing': 'hard', 'perspective_strong': 'hard', 'small_certain': 'hard', 'blur_strong': 'hard',
          'perspective': 'soft', 'small_text': 'soft', 'blur': 'soft', 'thin_stroke': 'soft', 'skew': 'soft', 'skew_strong': 'soft',
          'photo_bg': 'info', 'no_text': 'info', 'no_digits': 'info', 'cut': 'info', 'multi_plan': 'info', 'ink_outside': 'info', 'small_sheet': 'info'}
check('ред.5: виды флагов — по таблице ❓4 ответа 95', all(RULES['flags'][k]['kind'] == v for k, v in KINDS5.items()), str({k: RULES['flags'][k]['kind'] for k in KINDS5 if RULES['flags'][k]['kind'] != KINDS5[k]}))
check('ред.5: порог «фото» 0,30; пороги перспективы, мелкого текста, блеклости фона не двигались',
      RULES['flags']['photo']['max_score'] == 0.30 and RULES['flags']['perspective']['min_worst'] == 3.0 and RULES['flags']['small_text']['min_glyph_h'] == 7.0 and RULES['flags']['photo_bg']['min_bg_range'] == 0.5
      and RULES['flags']['blur']['min_edge_w'] == 2.2 and RULES['flags']['blur_strong']['min_edge_w'] == 3.25)
check('ред.5: порядок главной причины: not_drawing → photo → blur_strong → …', RULES['main_order'][:3] == ['not_drawing', 'photo', 'blur_strong'] and RULES['groups']['photo'] == 'фото')
check('ред.5: photo_score 0,29 → фото, 0,31 → нет, 0,30 → нет (порог строгий «<»)', ['photo' in {x['key'] for x in K.flags(dict(f0ph, photo_score=s), RULES)} for s in (0.29, 0.31, 0.30)] == [True, False, False])
check('ред.5: признак не посчитан (None) → флага нет', 'photo' not in {x['key'] for x in K.flags(dict(f0ph, photo_score=None), RULES)})
check('ред.5: один флаг «фото» без других → «плохой», причина словом владельца «фото», пометка «предварительно»',
      (lambda d: d['verdict'] == 'плохой' and d['main'] == 'фото' and d['note'] == 'плохой по виду — предварительно' and [x['key'] for x in d['flags']] == ['photo'])(K.verdict(dict(f0ph, photo_score=0.1), RULES)))
check('ред.5: «фото» + «не чертёж» → главная «не чертёж» (3D-рендер подписан как не чертёж, не как фото)',
      K.verdict(dict(f0ph, photo_score=0.1, tex_share=0.1, bg_range=0.6, tone_share=0.5), RULES)['main'] == 'не чертёж')
check('ред.5: «фото» + «размыто сильно» → главная «фото»', K.verdict(dict(f0ph, photo_score=0.1, edge_w=4.0, blur_ratio=1.5), RULES)['main'] == 'фото')
check('ред.5: фото бумаги по bg_range 0,7 (прежний photo_bg) — справка: лист «хороший», в причине «справка:»', (lambda d: d['verdict'] == 'хороший' and 'справка: фото бумаги' in d['reasons'])(K.verdict(dict(f0, bg_range=0.7), RULES)))
check('ред.5: перспектива 3,5° и мелкий текст — по одному «граница» (мягкие), вдвоём «плохой»',
      K.verdict(dict(f0, persp=3.5), RULES)['verdict'] == 'граница' and K.verdict(dict(f0, glyph_h=5.0, n_glyphs=40), RULES)['verdict'] == 'граница'
      and K.verdict(dict(f0, persp=3.5, glyph_h=5.0, n_glyphs=40), RULES)['verdict'] == 'плохой')
soft_photo = copy.deepcopy(RULES)
soft_photo['flags']['photo']['kind'] = 'soft'
check('ред.5 −контроль: при мягком виде «фото» тот же лист — «граница»; при жёстком — «плохой»', K.verdict(dict(f0ph, photo_score=0.1), soft_photo)['verdict'] == 'граница' and K.verdict(dict(f0ph, photo_score=0.1), RULES)['verdict'] == 'плохой')
weak_photo = copy.deepcopy(RULES)
weak_photo['flags']['photo']['max_score'] = 0.05
check('ред.5 −контроль: порог «фото» ослаблен до 0,05 — лист с суммой 0,1 не фото', 'photo' not in {x['key'] for x in K.flags(dict(f0ph, photo_score=0.1), weak_photo)})

# переход чернил — в точках разбора (ответ 95 ❓3): резкий лист длиннее ~3700 точек — не «размыто»; тот же размытый — «сильно размыто»
big = draw_sheet(2.86, paper=255, noise=0)
dBg, kBg = keys(big)
check('ред.5: резкий план 4000 точек → ни «размыто», ни «сильно размыто» (масштаб 0,6 не раздувает «пол» меры)', not (kBg & {'blur', 'blur_strong'}) and dBg['features']['scale'] < 0.7,
      'сторона %s, масштаб %s, переход %s (в исходнике %s)' % (max(dBg['features']['w'], dBg['features']['h']), dBg['features']['scale'], dBg['features']['edge_w'], dBg['features']['edge_w_px']))
dBb, kBb = keys(cv2.GaussianBlur(big, (0, 0), 3.5))
check('ред.5: тот же план 4000 точек, размытый σ=3,5 → «сильно размыто»', 'blur_strong' in kBb and dBb['verdict'] == 'плохой', 'переход %s; %s' % (dBb['features']['edge_w'], sorted(kBb)))
check('ред.5: переход считается по edge_w (2,04 точки разбора; в исходнике 3,27) → без флага; −контроль: тот же edge_w_px без edge_w прежним порогом дал бы флаг',
      not ({'blur', 'blur_strong'} & {x['key'] for x in K.flags(dict(f0, edge_w=2.04, edge_w_px=3.27, blur_ratio=1.0), RULES)}) and 'blur_strong' in {x['key'] for x in K.flags(dict(f0, edge_w=3.3, edge_w_px=2.0, blur_ratio=1.0), RULES)})

# ───────── ред.6 (29.11, T-kachestvo-red5-fon): ровный светлый фон (кремовый/цветной) с чёрными чернилами — не «фото» ─────────
def cream_sheet(seed=21, sigma=3.0, bgr=(205, 228, 240), grad=0.0):
    """чёрно-белый чертёж на кремовом фоне (BGR bgr, серый ≈ 229) с шумом σ (шум JPEG раскладывает фон по оттенкам: доля белого ≈ 0, top1 мал); grad — плавный перепад яркости слева направо"""
    s = draw_sheet(1.0, paper=255, noise=0)
    img = np.where(s > 200, np.array(bgr, np.uint8), s).astype(np.float32)
    rng = np.random.RandomState(seed)
    if grad:
        img = img - (grad * np.mgrid[0:s.shape[0], 0:s.shape[1]][1] / float(s.shape[1]))[..., None]
    return np.clip(img + rng.normal(0, sigma, img.shape), 0, 255).astype(np.uint8)


cr = cream_sheet()
dCr, kCr = keys(cr)
fCr = dCr['features']
check('ред.6: ровный кремовый скан (серый ≈ 229, шум σ=3): сумма «фото» мала (< 0,30) — раньше это был «фото» — но флага photo нет, лист «хороший»',
      fCr['photo_score'] < 0.30 and 'photo' not in kCr and dCr['verdict'] == 'хороший' and fCr['flat_share'] >= 0.97 and fCr['bg_level'] >= 222 and fCr['ink_contrast'] >= 170,
      'сумма %s, ровность %s, фон %s, контраст %s; %s %s' % (fCr['photo_score'], fCr['flat_share'], fCr['bg_level'], fCr['ink_contrast'], sorted(kCr), dCr['verdict']))
no_flat = copy.deepcopy(RULES)
no_flat['flags']['photo']['flat_scan']['enabled'] = False
dCr0, kCr0 = keys(cr, no_flat)
check('ред.6 −контроль: тот же кремовый скан при выключенном исключении (enabled=false, как ред.5) → «фото», «плохой», главная «фото»',
      'photo' in kCr0 and dCr0['verdict'] == 'плохой' and dCr0['main'] == 'фото', '%s %s' % (sorted(kCr0), dCr0['verdict']))
dSh, kSh = keys(cream_sheet(grad=90.0))
check('ред.6: тот же кремовый лист с тенью/градиентом освещения на 90 уровней → «фото» (ровность < 97 %): тень не прощается',
      'photo' in kSh and dSh['features']['flat_share'] < 0.97, 'ровность %s; %s' % (dSh['features']['flat_share'], sorted(kSh)))
dDk, kDk = keys(cream_sheet(bgr=(150, 170, 180)))
check('ред.6: ровный, но тёмный фон (серый ≈ 170 < 222, как фото при слабом свете) → «фото» (порог светлоты)',
      'photo' in kDk and dDk['features']['bg_level'] < 222, 'фон %s; %s' % (dDk['features']['bg_level'], sorted(kDk)))
pale = cream_sheet()
pale = np.where(pale < 100, 115, pale).astype(np.uint8)          # чернила осветлены до серого 115: контраст ≈ 114 < 170
dPl, kPl = keys(pale)
check('ред.6: ровный светлый фон, но бледные чернила (серый ≈ 115, контраст < 170) → «фото» (порог контраста чернил)',
      'photo' in kPl and dPl['features']['ink_contrast'] is not None and dPl['features']['ink_contrast'] < 170, 'контраст %s; %s' % (dPl['features']['ink_contrast'], sorted(kPl)))
check('ред.6: три новых числа — в столбцах таблицы; пороги — в правилах (_why есть)', all(c in K.FEATURE_COLS for c in ('flat_share', 'bg_level', 'ink_contrast')) and '_why' in RULES['flags']['photo']['flat_scan'])
check('ред.6: flat_scan — граница строгая «≥» по каждому порогу, не посчитанное число → исключения нет',
      [K.flat_scan(dict(f0, flat_share=a, bg_level=b, ink_contrast=c), RULES['flags']) for a, b, c in ((0.97, 222, 170), (0.9699, 222, 170), (0.97, 221.9, 170), (0.97, 222, 169.9), (None, 222, 170), (0.97, 222, None))]
      == [True, False, False, False, False, False])

# ───────── ред.7 (30.11, T-20261130-foto-cvetnoj-plan, слово владельца TG 2742): цветной нарисованный план с градиентной заливкой — не «фото» ─────────
def gold_plan(angle=0.0, gray=False, seed=5, sigma=0.7):
    """цветной нарисованный план: тот же чертёж стен, комнаты — золотая заливка с переливом, снаружи — тёмно-зелёный перелив (как лист застройщика FgdM8);
    angle — повернуть лист (стены уходят с осей); gray — те же переливы без цвета (серая бумага в тенях); sigma — шум JPEG"""
    s = draw_sheet(1.0, paper=255, noise=0)
    H, W = s.shape[:2]
    xx = np.arange(W, dtype=np.float32)[None, :] / W
    yy = np.arange(H, dtype=np.float32)[:, None] / H
    t = np.clip(0.55 * xx + 0.45 * yy, 0, 1)[..., None]
    gold = np.array((55, 150, 205), np.float32) * (1 - t) + np.array((125, 210, 240), np.float32) * t
    green = np.array((22, 70, 28), np.float32) * (1 - t) + np.array((45, 120, 55), np.float32) * t
    inside = np.zeros((H, W), bool)
    inside[110:850, 150:1250] = True
    img = np.where(inside[..., None], gold, green)
    if gray:
        img = np.repeat(img.mean(axis=2, keepdims=True), 3, axis=2)
    ink = (s.min(axis=2) < 100)
    img = np.where(ink[..., None], np.array((15, 35, 15), np.float32), img)
    if angle:
        m = cv2.getRotationMatrix2D((W / 2.0, H / 2.0), angle, 1.0)
        img = cv2.warpAffine(img, m, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    rng = np.random.RandomState(seed)
    return np.clip(img + rng.normal(0, sigma, img.shape), 0, 255).astype(np.uint8)


def test_drawn_fill_good_gold_plan_is_silent():
    """пара R-TRY-KACHESTVO-DRAWN, «хороший молчит»: золотой нарисованный план с переливом — сумма «фото» мала (< 0,30, по ред.6 это «фото»), флага photo нет (насыщенная заливка, осевые стены, без перспективы, резкие края)"""
    d, k = keys(gold_plan())
    f = d['features']
    assert f['photo_score'] is not None and f['photo_score'] < 0.30, f['photo_score']
    assert 'photo' not in k, sorted(k)
    assert K.drawn_fill(f, RULES['flags']), (f['sat_share'], f['axis_edge'], f['persp'], f['edge_w'])


def test_drawn_fill_bad_rotated_plan_is_caught():
    """пара R-TRY-KACHESTVO-DRAWN, «плохой ловится»: тот же план, повёрнутый на 22° (стены ушли с осей, доля осевых прямых мала), — «снимок», флаг photo остаётся"""
    d, k = keys(gold_plan(angle=22.0))
    f = d['features']
    assert f['axis_edge'] is not None and f['axis_edge'] < 0.65, f['axis_edge']
    assert 'photo' in k, sorted(k)


for _fn in (test_drawn_fill_good_gold_plan_is_silent, test_drawn_fill_bad_rotated_plan_is_caught):
    try:
        _fn()
        check('ред.7 (пара R-TRY-KACHESTVO-DRAWN): %s' % _fn.__name__, True)
    except AssertionError as e:
        check('ред.7 (пара R-TRY-KACHESTVO-DRAWN): %s' % _fn.__name__, False, str(e))
gp = gold_plan()
dGp, kGp = keys(gp)
fGp = dGp['features']
check('ред.7: золотой план — признаки видны в вердикте (сумма «фото» < 0,30; цвет ≥ 0,5; оси ≥ 0,65; перспектива < 2; переход ≤ 2,4), вердикт «хороший»',
      fGp['photo_score'] < 0.30 and fGp['sat_share'] >= 0.5 and fGp['axis_edge'] >= 0.65 and fGp['persp'] < 2.0 and fGp['edge_w'] <= 2.4 and dGp['verdict'] == 'хороший',
      'сумма %s, цвет %s, оси %s, перспектива %s, переход %s; %s %s' % (fGp['photo_score'], fGp['sat_share'], fGp['axis_edge'], fGp['persp'], fGp['edge_w'], sorted(kGp), dGp['verdict']))
no_drawn = copy.deepcopy(RULES)
no_drawn['flags']['photo']['drawn_fill']['enabled'] = False
dGp0, kGp0 = keys(gp, no_drawn)
check('ред.7 −контроль: тот же золотой план при выключенном исключении (enabled=false, как ред.6) → «фото», «плохой», главная «фото»',
      'photo' in kGp0 and dGp0['verdict'] == 'плохой' and dGp0['main'] == 'фото', '%s %s %s' % (sorted(kGp0), dGp0['verdict'], dGp0['main']))
dGy, kGy = keys(gold_plan(gray=True))
check('ред.7: те же переливы без цвета (серая бумага в тенях, насыщенного цвета нет) → «фото» остаётся (порог цвета)',
      'photo' in kGy and dGy['features']['sat_share'] < 0.5, 'цвет %s; %s' % (dGy['features']['sat_share'], sorted(kGy)))
check('ред.7: drawn_fill — граница по каждому порогу («≥» для цвета и осей, «<» для перспективы, «≤» для перехода), не посчитанное число → исключения нет',
      [K.drawn_fill(dict(fGp, sat_share=a, axis_edge=b, persp=c, edge_w=d), RULES['flags']) for a, b, c, d in
       ((0.5, 0.65, 1.99, 2.4), (0.4999, 0.65, 0.0, 2.0), (0.9, 0.6499, 0.0, 2.0), (0.9, 0.9, 2.0, 2.0), (0.9, 0.9, 0.0, 2.41), (None, 0.9, 0.0, 2.0), (0.9, None, 0.0, 2.0), (0.9, 0.9, None, 2.0), (0.9, 0.9, 0.0, 0.0))]
      == [True, False, False, False, False, False, False, False, False])
check('ред.7: «axis_edge» — в столбцах таблицы; пороги drawn_fill — в правилах (_why есть); чистый чертёж на белом (сумма фото выше 0,30) исключение не трогает',
      'axis_edge' in K.FEATURE_COLS and '_why' in RULES['flags']['photo']['drawn_fill'] and 'photo' not in k0)

# md5 правил ред.7 (имя константы прежнее; ред.6 была 78350861…): правка видов/порогов без осознанной смены этой суммы (и без новой страницы глазам владельца) — красный
RULES_MD5_RED5 = '2210c6617042c8a1591f2d97f159ddec'
_md5 = hashlib.md5(open(K.RULES_PATH, 'rb').read()).hexdigest()
check('md5 правил ред.5 (rules/kachestvo-lista.json) = %s' % RULES_MD5_RED5, _md5 == RULES_MD5_RED5, _md5)

print('\nИТОГО: %d проверок, красных %d' % (n, len(fails)))
sys.exit(1 if fails else 0)
