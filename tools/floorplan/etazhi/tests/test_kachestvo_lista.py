"""Качество листа программой (T-хвост-28.11/качество-листа, Fable otvet-72 п.4, п.7): синтетика ± и заморозка, $0, без сети и чужих папок.
Чистый лист (стены, подписи) → «хороший», без флагов; тот же лист размыть / повернуть на 8° / обрезать по стене / уменьшить вдвое → флаг появился;
−контроли: ослабленный порог — флага нет; лист из списка заморозки в выборку не попадает; сумма списка не сошлась — отказ.
Запуск: python tools/floorplan/etazhi/tests/test_kachestvo_lista.py (нужны numpy и opencv; оценщик доворота — tools/floorplan/cleanup.py)."""
import copy
import hashlib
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
check('повёрнут на 8°: флаг «повёрнут» (мягкий) → «граница», не «хороший»', bool(kR & {'skew', 'skew_strong'}) and dR['verdict'] == 'граница', '%s; угол %s' % (sorted(kR), dR['features']['skew_deg']))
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
check('граница: один мягкий флаг → «граница», не «плохой»', K.verdict(dict(f0, short_side=400), RULES)['verdict'] == 'граница')
check('два мягких флага → «плохой»', K.verdict(dict(f0, short_side=400, edge_run=0.9), RULES)['verdict'] == 'плохой')
check('жёсткий флаг один (перспектива ≥ 5°) → «плохой»', K.verdict(dict(f0, persp=6.0), RULES)['verdict'] == 'плохой')
check('повёрнут + перспектива-мягкая (два мягких) → «плохой»', K.verdict(dict(f0, skew_deg=9.0, persp=3.5), RULES)['verdict'] == 'плохой')

# заморозка: лист из списка в выборку не попадает; сумма не сошлась — отказ
with tempfile.TemporaryDirectory() as td:
    p1 = os.path.join(td, 'sotnya.txt')
    open(p1, 'w', encoding='utf-8').write('kazan-14813541 0123456789abcdef0123456789abcdef\nspb-10228580 fedcba9876543210fedcba9876543210\n')
    p2 = os.path.join(td, 'rezerv74.txt')
    body = 'kazan-10546377\n'
    open(p2, 'w', encoding='utf-8').write(body)
    open(p1, 'w', encoding='utf-8').write('kazan-14813541\nspb-10228580\n')
    with open(os.path.join(td, 'MD5SUMS.txt'), 'w', encoding='utf-8') as fo:      # формат боевой папки: как вывод md5sum
        for fn in ('sotnya.txt', 'rezerv74.txt'):
            fo.write(hashlib.md5(open(os.path.join(td, fn), 'rb').read()).hexdigest() + '  ' + fn + '\n')
    frozen = K.load_frozen(td)
    check('списки заморозки читаются: имена листов, суммы MD5SUMS.txt сошлись', frozen == {'kazan-14813541', 'spb-10228580', 'kazan-10546377'}, str(sorted(frozen)))
    rows = [{'лист': 'kazan-14813541'}, {'лист': 'kazan-14000001'}, {'лист': 'kazan-10546377'}, {'лист': 'omsk-14000002'}]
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
    check('dopisat: временных файлов рядом не осталось (атомарная запись)', sorted(os.listdir(td)) == ['kachestvo.tsv', 'walls'], str(sorted(os.listdir(td))))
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

print('\nИТОГО: %d проверок, красных %d' % (n, len(fails)))
sys.exit(1 if fails else 0)
