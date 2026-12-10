#!/usr/bin/env python3
"""«Готовая альфа магазина» divan.ru (plans/divan-mcp-01.md, фаза 2): правило по умолчанию ВЫКЛ; включено — PNG с прозрачным фоном вместо сети, тень снята порогом;
сеть, не divan.ru и фото интерьера — прежний путь; метка происхождения `divan-mcp-alpha` без записи в cutout-mask-sources.json вход формы не пускает.

  python tools/scout/tests/test_divan_alpha.py      (pillow, numpy, scipy, opencv; torch не нужен)
"""
import base64
import hashlib
import io
import json
import os
import sys
import tempfile
import types

try:
    import torch  # noqa: F401
except ImportError:                      # CI без torch: preprocess (через cutout_one) использует его только внутри функций
    sys.modules['torch'] = types.ModuleType('torch')

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SCOUT, 'salad'))
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_divan_alpha')   # временное теста — на диске, не в /tmp; папка убирается при выходе (T-20261107-13)
import divan_alpha as DA  # noqa: E402
import cutout_origin as CO  # noqa: E402
import cutout_one as CO1  # noqa: E402

FAILS = []


def ok(name, cond):
    print(('  ✓ ' if cond else '  ✗ ') + name)
    if not cond:
        FAILS.append(name)


TOK = base64.urlsafe_b64encode(b's3://divan/product/6269652.png').decode().rstrip('=')
URL = f'https://cdn.servicecdn.ru/@wmp-core/img/v1/rs:fit:800:600:1:1:ce:0:0/g:ce:0:0/bg:ffffff/q:85/{TOK}.jpg'
CFG = {'enabled': True, 'threshold': 96, 'rule_version': 'v2', 'shadow_core': 235, 'shadow_reach': 6, 'border_transparent_min': 0.90, 'transparent_share_min': 0.02}


def product_png(w=200, h=150, shadow=True):
    """Красный «предмет» с прозрачным фоном и мягкой тенью (α=60) под ним."""
    im = Image.new('RGBA', (w, h), (255, 255, 255, 0))
    px = im.load()
    for x in range(w // 4, 3 * w // 4):
        for y in range(h // 5, 3 * h // 4):
            px[x, y] = (200, 30, 30, 255)
        if shadow:
            for y in range(3 * h // 4, 3 * h // 4 + 8):
                px[x, y] = (20, 20, 20, 60)
    return im


def to_png(im):
    b = io.BytesIO()
    im.save(b, 'PNG')
    return b.getvalue()


def to_jpg(im):
    b = io.BytesIO()
    im.convert('RGB').save(b, 'JPEG')
    return b.getvalue()


# 1. правило: по умолчанию выключено, файл в репозитории — тот, что ждёт директор
rules = DA.load_rules()
ok('правило divan-alpha.json есть и по умолчанию ВЫКЛ', rules.get('enabled') is False and not DA.enabled(rules))
ok('порог 96, поле версии и пороги краёв заданы', rules.get('threshold') == 96 and rules.get('rule_version') and 0 < rules.get('border_transparent_min') <= 1)
ok('метка источника в модуле и в cutout_origin одна и та же', DA.MASK_SOURCE == CO.MASK_SOURCE_DIVAN and CO.MASK_SOURCE_DIVAN in CO.MASK_SOURCES)
os.environ['DIVAN_ALPHA'] = '0'
ok('DIVAN_ALPHA=0 выключает даже при enabled=true', not DA.enabled(CFG))
del os.environ['DIVAN_ALPHA']

# 2. адрес PNG по токену образа
ok('png_url: тот же образ, 2400 px, .png', DA.png_url(URL, CFG) == f'https://cdn.servicecdn.ru/@wmp-core/img/v1/rs:fit:2400:2400/{TOK}.png')

# 3. тень и вырезка
shape, meta = DA.native_cut(to_png(product_png()), CFG)
ok('тень α=60 снята, предмет цел', shape.getpixel((100, 3 * 150 // 4 + 3))[3] == 0 and shape.getpixel((100, 60))[3] == 255)
cut, info = CO1.chain_native(shape, meta)
ok('обрезка по предмету, вердикт маски есть', cut.width < shape.width and cut.height < shape.height and 'verdict' in info and info['collage']['verdict'] is False)
ok('photo: размеры кадра и смещение — в системе координат PNG', info['photo']['frame_wh'] == [200, 150] and info['photo']['object_xy'][0] <= 50 and info['alpha_source']['source'] == 'divan-mcp-alpha')
ok('порог 160 против 96 даёт другую ревизию метки', DA.mask_revision({**CFG, 'threshold': 160}) != DA.mask_revision(CFG) and DA.mask_revision(CFG) == 'v2-thr96-c235-r6')

# 3б. плотная тень шире края (α=180 переживает порог 96) — снимается; мягкий край предмета (α=150, 2 px) — остаётся
dense = product_png(shadow=False)
dpx = dense.load()
for x in range(60, 140):
    for y in range(3 * 150 // 4, 3 * 150 // 4 + 20):
        dpx[x, y] = (20, 20, 20, 180)                  # тень толщиной 20 px (в кадре 200 px reach=1 → полоса 3 px)
    for y in (3 * 150 // 4 - 1,):
        dpx[x, y] = (200, 30, 30, 150)                 # мягкая кромка предмета: вплотную к плотному — остаётся
big = Image.new('RGBA', (2400, 1800), (255, 255, 255, 0))
big.alpha_composite(dense.resize((2400, 1800), Image.NEAREST))
sh_d, _m = DA.native_cut(to_png(big), CFG)
ok('плотная тень α=180 шире края снята (кадр 2400)', sh_d.getpixel((1200, int(1800 * 0.75) + 150))[3] == 0)
ok('мягкая кромка (2 px от плотного) осталась, дальше полосы (11 px) — снята', sh_d.getpixel((1200, 1333))[3] > 0 and sh_d.getpixel((1200, 1343))[3] == 0 and sh_d.getpixel((1200, 600))[3] == 255)

# 3в. «сперва только партия 75»: правило из репозитория ограничено файлом токенов, сбой файла — никому
rr = DA.load_rules()
toks = [ln.split('#')[0].strip() for ln in open(os.path.join(os.path.dirname(DA.RULES_PATH), rr['only_tokens_file']), encoding='utf-8') if ln.split('#')[0].strip()]
ok('файл партии 75: 61 токен, каждый — образ divan.ru', len(toks) == 61 and all(DA.image_token('https://cdn.servicecdn.ru/x/' + t + '.jpg') == t for t in toks))
ok('токен из партии допущен, чужой — нет', DA.token_allowed(rr, toks[0]) and not DA.token_allowed(rr, None))
ok('нет ключа only_tokens_file — весь divan.ru; файл не читается — никому', DA.token_allowed(CFG, TOK) and not DA.token_allowed({**CFG, 'only_tokens_file': 'net-takogo.txt'}, TOK))
ALIEN = base64.urlsafe_b64encode(b's3://divan/product/0000000000-not-in-batch.png').decode().rstrip('=')
URL_ALIEN = f'https://cdn.servicecdn.ru/@wmp-core/img/v1/rs:fit:800:600/{ALIEN}.jpg'
ok('токен не из партии не допущен', not DA.token_allowed(rr, ALIEN))
ok('native_for: чужой токен при ограничении — None, PNG не запрашивали', DA.native_for(URL_ALIEN, lambda u: (_ for _ in ()).throw(AssertionError('сеть')), {**CFG, 'only_tokens_file': rr['only_tokens_file']}) is None)

# 4. фото интерьера и предмет без альфы — не вырезка
inter = Image.new('RGBA', (200, 150), (180, 170, 160, 255))
ok('фото интерьера (края непрозрачны) → None', DA.native_cut(to_png(inter), CFG) is None)
ok('RGB без альфы → None', DA.native_cut(to_png(inter.convert('RGB')), CFG) is None)

# 5. метка происхождения: источник допущен только записью в cutout-mask-sources.json
sh, cu, inf, origin = CO1.make_input(b'', 'стул', native=(to_png(product_png()), shape, meta))
ok('make_input(native): метка с источником divan-mcp-alpha, шагов нет', origin['mask']['source'] == 'divan-mcp-alpha' and origin['steps'] == [] and origin['mask']['revision'] == 'v2-thr96-c235-r6')
ok('make_input(native): photo_sha256 — хеш PNG, pixels_sha256 — хеш вырезки', origin['photo_sha256'] == hashlib.sha256(to_png(product_png())).hexdigest() and origin['pixels_sha256'] == CO.pixels_sha256(sh))
no_divan = [x for x in CO.allowed_sources() if x['source'] != 'divan-mcp-alpha']
ok('без записи divan-mcp-alpha в списке допущенных вход формы ОТКАЗЫВАЕТ', any('источник маски' in e for e in CO.check(origin, no_divan)))
ok('запись divan-mcp-alpha в cutout-mask-sources.json есть, с причиной, и её ревизия = ревизия правила divan-alpha.json (дрейф порога/ядра/полосы ловит этот тест)',
   any(x['source'] == 'divan-mcp-alpha' and x.get('why') and x['revision'] == DA.mask_revision(DA.load_rules()) and x['repo'] == DA.MASK_REPO for x in CO.allowed_sources()))
ok('метка, собранная по правилу из репозитория, проходит проверку со списком из репозитория', CO.check(CO.build(b'x', (), shape=shape, mask_source='divan-mcp-alpha', mask_repo=DA.MASK_REPO, mask_revision=DA.mask_revision(DA.load_rules()))) == [])
allowed = CO.allowed_sources() + [{'source': 'divan-mcp-alpha', 'repo': DA.MASK_REPO, 'revision': 'v2-thr96-c235-r6'}]
ok('с записью в списке допущенных — метка чистая', CO.check(origin, allowed) == [])
ok('другой порог (ревизия) допущенной записи не равен', CO.check({**origin, 'mask': {**origin['mask'], 'revision': 'v1-thr24'}}, allowed) != [])
try:
    CO.build(b'x', (), pixels='0' * 64, mask_source='divan-mcp-alpha')
    ok('build без mask_repo/mask_revision отказывает', False)
except ValueError:
    ok('build без mask_repo/mask_revision отказывает', True)

# 6. cutout_sync.one: подключение к ночной оценке (БД, сеть и тень паспортов подменены)
import cutout_sync as CS  # noqa: E402

jpg = to_jpg(product_png())
sha = hashlib.sha256(jpg).hexdigest()
png_bytes = to_png(product_png())
calls = {'fetch': [], 'sql': [], 'ps': [], 'net': 0}


def fake_fetch(u, timeout=40):
    calls['fetch'].append(u)
    return png_bytes if u.endswith('.png') else jpg


def fake_db(sql):
    calls['sql'].append(sql)
    return []


def fake_net(raw):
    calls['net'] += 1
    return Image.new('RGBA', Image.open(io.BytesIO(raw)).size, (0, 0, 0, 0))


real = (CS.fetch, CS.db, CS.PS.after_assessment, CS.BACKENDS['fal'], CS.DA_CFG, CS.CACHE)
_td = tempfile.TemporaryDirectory(prefix='divan-alpha-test-')    # сам прибирается при выходе
tmp = _td.name
CS.fetch, CS.db, CS.PS.after_assessment = fake_fetch, fake_db, lambda role, sku, s, raw, dst, info: calls['ps'].append((raw, info))
CS.BACKENDS['fal'] = fake_net
CS.CACHE = tmp
try:
    CS.DA_CFG = {**CFG, 'enabled': False}
    r = CS.one(('112923:1', 'стул', URL, sha))
    ok('правило выкл → прежний путь (сеть вызвана, PNG не запрашивали)', calls['net'] == 1 and not any(u.endswith('.png') for u in calls['fetch']) and r[0] in ('ok', 'fail'))
    calls.update(fetch=[], sql=[], ps=[], net=0)
    CS.DA_CFG = dict(CFG)
    r = CS.one(('112923:1', 'стул', URL, sha))
    ok('правило вкл + divan.ru → вырезка из PNG, сеть не вызвана', r == ('ok', None) and calls['net'] == 0 and calls['fetch'][-1].endswith(f'{TOK}.png'))
    ok('backend в отчёте — divan-mcp-alpha, сторожа паспорта получили PNG', '"backend": "divan-mcp-alpha"' in calls['sql'][0] and calls['ps'] and calls['ps'][0][0] == png_bytes)
    ok('вырезка сохранена в кэш под sha фото', os.path.exists(os.path.join(tmp, sha + '.png')))
    calls.update(fetch=[], sql=[], ps=[], net=0)
    png_bytes = to_png(inter)
    r = CS.one(('112923:1', 'стул', URL, sha))
    ok('вкл, но в PNG не вырезка → прежний путь (сеть вызвана)', calls['net'] == 1 and '"backend": "fal"' in calls['sql'][0])
    calls.update(fetch=[], sql=[], ps=[], net=0)
    CS.DA_CFG = dict(CFG)
    r = CS.one(('112923:1', 'стул', 'https://other.example/a.jpg', hashlib.sha256(jpg).hexdigest()))
    ok('вкл, чужой магазин → прежний путь, PNG не запрашивали', calls['net'] == 1 and not any(u.endswith('.png') for u in calls['fetch']))
finally:
    CS.fetch, CS.db, CS.PS.after_assessment, CS.BACKENDS['fal'], CS.DA_CFG, CS.CACHE = real

print(f'test_divan_alpha: ошибок {len(FAILS)}')
sys.exit(1 if FAILS else 0)
