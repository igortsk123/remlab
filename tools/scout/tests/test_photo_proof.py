"""Доказательство фото товара с мешем, сторож мёртвых фото, воронка роли (совет 299, T-20261210). Синтетика: сети и базы нет.

  1) те же байты → `sha`; то же имя файла → `filename`; обезличенное имя («big.jpg», «1.jpg») доказательством не считается.
  2) тот же кадр пережатый/уменьшенный → `phash`; другой предмет → не доказано; та же форма другого цвета → `review`, не `phash`.
  3) кадра меша нет → `no_frame`; два кадра — доказывать надо оба.
  4) пишется только `sha`: через `page_photo` (compare-and-set, меш есть, копия и revert) + хеш фото; без режима не запускается.
  5) сторож: > порога → `DIGEST:!`; ниже — без тревоги; «не смог проверить» в долю не входит; мало проверенных → отдельная строка.
  6) воронка: числа и наборы банка в одной строке; сбой запроса — строка о сбое, не падение.
    python tools/scout/tests/test_photo_proof.py"""
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, SCOUT)
from PIL import Image, ImageDraw  # noqa: E402

import page_photo as PP  # noqa: E402
import photo_dead_watch as DW  # noqa: E402
import photo_proof as PF  # noqa: E402
import role_funnel as RF  # noqa: E402

fails = 0


def ok(name, cond):
    global fails
    fails += 0 if cond else 1
    print(('OK  ' if cond else 'FAIL') + ' ' + name)


def lamp(colour=(40, 40, 40), side=600, shade=True, fmt='PNG', q=95):
    im = Image.new('RGB', (600, 600), 'white')
    d = ImageDraw.Draw(im)
    if shade:   # торшер: ножка, абажур, основание
        d.rectangle([290, 140, 310, 540], fill=colour)
        d.polygon([(220, 60), (380, 60), (420, 200), (180, 200)], fill=colour)
        d.ellipse([220, 520, 380, 560], fill=colour)
    else:       # другой предмет: низкий широкий столик
        d.rectangle([60, 330, 540, 380], fill=colour)
        d.rectangle([90, 380, 120, 520], fill=colour)
        d.rectangle([480, 380, 510, 520], fill=colour)
    b = io.BytesIO()
    im.resize((side, side)).save(b, fmt, quality=q)
    return b.getvalue()


rules = PP.load_rules()
P = rules['proof']
ok('пороги из правил: 8 / 16', P['phash_same_max'] == 8 and P['phash_review_max'] == 16)
src = lamp()
sig = PF.signature(src)
frame = [{'sha': sig['sha'][:16], 'sig': sig}]
old = 'https://s/photos/100/271/1002710111/1002710111_1.jpg'
new = 'https://c/dam/data/aaaa/240072'

ok('те же байты — sha', PF.prove(sig, old, new, frame, P)['verdict'] == 'sha')
r = PF.prove(PF.signature(lamp(shade=False)), old, 'https://c/x/1002710111_1.jpg', frame, P)
ok(f'то же имя файла, другой предмет — только кандидат на проверку ({r})', r['verdict'] == 'filename' and r['verdict'] not in PF.PROVEN
   and r['image'] in ('review', 'differs'))
r = PF.prove(PF.signature(lamp(side=380, fmt='JPEG', q=70)), old, 'https://c/x/1002710111_1.jpg', frame, P)
ok(f'то же имя и та же картинка — доказано картинкой ({r})', r['verdict'] == 'phash')
r = PF.prove(PF.signature(lamp(shade=False)), old, 'https://c/x/1002710111_1.jpg', [{'sha': 'ffff', 'sig': None}], P)
ok(f'то же имя, кадра меша нет — кандидат, не доказано ({r})', r['verdict'] == 'filename' and r['image'] == 'no_frame')
ok('обезличенное имя не доказательство', not PF.same_name('https://a/x/big.jpg', 'https://b/y/big.jpg', P['min_stem'])
   and not PF.same_name('https://a/1.jpg', 'https://b/1.jpg', P['min_stem']))
r = PF.prove(PF.signature(lamp(side=380, fmt='JPEG', q=70)), old, new, frame, P)
ok(f'пережатый и уменьшенный — phash ({r})', r['verdict'] == 'phash' and r['dist'] <= 8)
r = PF.prove(PF.signature(lamp(shade=False)), old, new, frame, P)
ok(f'другой предмет не доказан ({r})', r['verdict'] in ('differs', 'review'))
r = PF.prove(PF.signature(lamp(colour=(200, 30, 30))), old, new, frame, {**P, 'colour_same_max': 3})
ok(f'та же форма другого цвета — review, не phash ({r})', r['verdict'] == 'review')
pink, gray = PF.signature(lamp(colour=(210, 150, 160))), PF.signature(lamp(colour=(170, 170, 170)))
r = PF.prove(gray, old, new, [{'sha': pink['sha'][:16], 'sig': pink}], P)
ok(f'одна форма, розовый и серый — не доказано ({r})', r['verdict'] not in PF.PROVEN)


def pole(head):   # тонкий торшер на большом белом кадре: по всему кадру такие неразличимы
    im = Image.new('RGB', (900, 900), 'white')
    d = ImageDraw.Draw(im)
    d.rectangle([447, 150, 453, 800], fill=(40, 40, 40))
    d.ellipse([410, 790, 490, 810], fill=(40, 40, 40))
    for x, y, rr in head:
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=(40, 40, 40))
    b = io.BytesIO()
    im.save(b, 'PNG')
    return b.getvalue()


a, b2 = PF.signature(pole([(450, 150, 40)])), PF.signature(pole([(420, 220, 22), (480, 340, 22), (420, 460, 22)]))
r = PF.prove(b2, old, new, [{'sha': a['sha'][:16], 'sig': a}], P)
ok(f'два разных тонких торшера не доказаны ({r})', r['verdict'] not in PF.PROVEN)
ok('кадра нет — no_frame', PF.prove(sig, old, new, [], P)['verdict'] == 'no_frame'
   and PF.prove(PF.signature(lamp(side=380)), old, new, [{'sha': 'ffff', 'sig': None}], P)['verdict'] == 'no_frame')
two = frame + [{'sha': 'ffff', 'sig': PF.signature(lamp(shade=False))}]
ok('два кадра — доказывать оба', PF.prove(PF.signature(lamp(side=380)), old, new, two, P)['verdict'] not in PF.PROVEN)
rgba = io.BytesIO()
Image.new('RGBA', (10, 10), (0, 0, 0, 0)).save(rgba, 'PNG')
ok('прозрачный фон — белый', PF.signature(rgba.getvalue())['rgb'][0][0] == [255.0, 255.0, 255.0])
ok('не картинка — пусто', PF.signature(b'<html>') == {})

code = open(os.path.join(SCOUT, 'photo_proof.py'), encoding='utf-8').read()
ok('своего SQL записи нет — только page_photo и photo_hash', not re.search(r'\b(update\s+products|insert\s+into|delete\s+from)\b', code, re.I))
res = [{'sku': '1:a', 'verdict': 'sha', 'old_hd': 'https://o/1', 'new_hd': 'https://n/1', 'new_sha': 'ab' * 32},
       {'sku': '1:b', 'verdict': 'phash', 'old_hd': 'https://o/2', 'new_hd': 'https://n/2', 'new_sha': 'cd' * 32},
       {'sku': '1:c', 'verdict': 'review', 'old_hd': 'https://o/3', 'new_hd': 'https://n/3', 'new_sha': 'ef' * 32},
       {'sku': '1:d', 'verdict': 'filename', 'old_hd': 'https://o/4', 'new_hd': 'https://n/4', 'new_sha': 'ab' * 32}]
ok('к записи только sha', [r['sku'] for r in PF.sha_replaces(res)] == ['1:a'])
q = PP.update_sql(PF.sha_replaces(res), held=True)
ok('compare-and-set по старому адресу и только с мешем', 'p.image_url_hd = n.old_hd' in q and f'and {PP.HELD_SQL}' in q and f'not {PP.HELD_SQL}' not in q)
ok('у page_photo по умолчанию по-прежнему только без меша', f'not {PP.HELD_SQL}' in PP.update_sql(PF.sha_replaces(res)))
seen = []
real_apply, real_psql = PP.apply, PP.psql
PP.apply = lambda reps, out, held=False: seen.append(('apply', len(reps), held)) or len(reps)
PP.psql = lambda sql, tuples=True: seen.append(('sql', sql)) or ([['1', 'a', 'https://n/1']] if sql.startswith('select') else [])
try:
    got = PF.apply_sha(res, '/nonexistent')
finally:
    PP.apply, PP.psql = real_apply, real_psql
ok(f'запись: одна строка + хеш ({got})', got == {'к_записи': 1, 'записано': 1, 'хешей': 1} and seen[0] == ('apply', 1, True)
   and 'product_photo_current' in seen[-1][1] and 'https://n/1' in seen[-1][1] and 'https://n/2' not in seen[-1][1])
try:
    PF.main(['--shop', 'x', '--out', '/nonexistent'])
    ok('без режима не запускается', False)
except SystemExit as e:
    ok('без режима не запускается', e.code == 2)

cfg = rules['dead_watch']


def fetcher(codes):
    seq = list(codes)

    def opener(url, headers, timeout, max_bytes):
        c = seq[int(url.rsplit('/', 1)[1])]
        return c, (b'\xff\xd8\xff' if c == 200 else b'')

    return PP.Fetcher({**rules, 'retries': 0}, None, opener=opener, sleep=lambda s: None)


def watch(codes):
    return DW.check('shop', [f'https://s/{i}' for i in range(len(codes))], fetcher(codes), rules)


r = watch([404] * 20 + [200] * 30)
ok('40 % мёртвых — тревога', r['alarm'] and DW.line(r).startswith('DIGEST:!'))
r = watch([404] * 10 + [200] * 40)
ok('20 % — без тревоги', not r['alarm'] and not DW.line(r).startswith('DIGEST'))
r = watch([503] * 45 + [404] * 5)
ok('мало проверенных — не тревога, но строка', not r['alarm'] and r['blind'] and DW.line(r).startswith('DIGEST:фото'))
r = watch([503] * 20 + [200] * 30)
ok('«не смог» не входит в долю', r['known'] == 30 and r['dead'] == 0)
ok('порог и выборка из правил', cfg['max_dead_share'] == 0.3 and cfg['sample'] == 50)

sets = [{'items': {'торшер': 1}}, {'items': {}}, {}]
out = RF.report(['торшер'], sets, query=lambda q: [['267', '163', '130', '1', '4']])
ok('воронка одной строкой', out == ['WARN:role_funnel: «торшер»: каталог 267 → в наличии 163 → меш готов 130 → фото проверено живо 1, допущено отбором 4 (с непроверенными) → в наборах банка 1 из 3'])


def boom(q):
    raise RuntimeError('нет базы')


ok('сбой запроса не роняет сборку', 'не посчиталась' in RF.report(['торшер'], sets, query=boom)[0])

print('ИТОГ: ошибок', fails)
sys.exit(1 if fails else 0)
