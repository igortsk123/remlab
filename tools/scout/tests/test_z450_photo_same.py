#!/usr/bin/env python3
"""Z450 (направление №7): «то же фото» вместо сравнения байтов — ворота Z191 (`pool_gate.photo_hold_reason` ← `mesh_queue.photo_hold`) и `cutout_sync.one`.

Зачем: divan.ru CDN пережимает фото на лету, байты одной ссылки плавают (59 ссылок × 3 загрузки, 30.12: у 36 плавали, все версии — одна картинка; 57 из 57 «хеш ≠ БД» —
то же фото, разница с вырезкой ≤ 6 из 255, настоящих замен 0). Хеш байтов давал ложное «устарело» (hesh_ne_tot) и «фото изменилось» (moved).
Здесь — на синтетических фото (без сети, без базы, без чужих картинок): 36 «плавающих» вариантов одного фото (JPEG качество 60…95) признаны тем же, 2 настоящие смены
(тот же предмет другого цвета; другой предмет) — нет; нет эталона — «не знаю» = как раньше.

  python tools/scout/tests/test_z450_photo_same.py      (pillow, numpy; torch не нужен)
"""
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

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(SCOUT, 'salad'))
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_z450_photo_same')   # временное теста — на диске, не в /tmp; папка убирается при выходе
import photo_same as PSM  # noqa: E402
import pool_gate as PG  # noqa: E402

FAILS = []


def ok(name, cond):
    print(('  ✓ ' if cond else '  ✗ ') + name)
    if not cond:
        FAILS.append(name)


def photo(colour=(176, 70, 84), kind='sofa', size=(480, 360), seed=1):
    """Синтетический «товар на белом»: диван (или тумба) с лёгкой текстурой; детерминированно."""
    rng = np.random.RandomState(seed)
    im = Image.new('RGB', size, (255, 255, 255))
    d = ImageDraw.Draw(im)
    if kind == 'sofa':
        d.rounded_rectangle((60, 140, 420, 280), 24, fill=colour)          # корпус
        d.rounded_rectangle((90, 80, 390, 170), 20, fill=tuple(int(c * 0.85) for c in colour))   # спинка
        d.rectangle((90, 280, 110, 320), fill=(120, 90, 60))
        d.rectangle((370, 280, 390, 320), fill=(120, 90, 60))
    else:
        d.rectangle((120, 90, 360, 300), fill=colour)                      # шкаф
        d.line((240, 90, 240, 300), fill=(40, 40, 40), width=3)
    a = np.asarray(im, dtype=np.int16)
    mask = (a.min(axis=2) < 250)
    noise = rng.randint(-4, 5, a.shape[:2])[:, :, None]                    # лёгкое зерно предмета (как у настоящих фото)
    a = np.where(mask[:, :, None], np.clip(a + noise, 0, 255), a)
    return Image.fromarray(a.astype(np.uint8))


def jpg(im, q):
    b = io.BytesIO()
    im.save(b, 'JPEG', quality=q)
    return b.getvalue()


def cutout_of(data, path):
    """Как в кэше: RGBA, пиксели предмета = пикселям фото (декодированный JPEG), обрезана по предмету."""
    im = Image.open(io.BytesIO(data)).convert('RGB')
    a = np.asarray(im)
    m = (a.min(axis=2) < 250)
    ys, xs = np.nonzero(m)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    rgba = np.dstack([a, (m * 255).astype(np.uint8)])[y0:y1, x0:x1]
    Image.fromarray(rgba, 'RGBA').save(path)
    return (int(x0), int(y0))


_td = tempfile.TemporaryDirectory(prefix='z450-photo-same-')
TD = _td.name

# ---------- 1. пиксели вырезки: 36 «плавающих» версий — то же фото, 2 настоящие смены — нет ----------
base = photo()
v0 = jpg(base, 90)
sha0 = hashlib.sha256(v0).hexdigest()
cut_path = os.path.join(TD, sha0 + '.png')
cutout_of(v0, cut_path)

qs = list(range(60, 96))
vers = [jpg(base, q) for q in qs]
ok('36 вариантов (JPEG качество 60…95): байты разные', len(qs) == 36 and len({hashlib.sha256(v).hexdigest() for v in vers}) >= 30)
res = [PSM.same_as_cutout(v, cut_path) for v in vers]
ok('все 36 «плавающих» — то же фото (разница ≤ 6 из 255)', all(r[0] for r in res))
ok('причина называет число', 'пиксели вырезки: разница' in res[0][1])

changed_colour = jpg(photo(colour=(40, 120, 170)), 90)      # тот же предмет, другой цвет — настоящая смена
other_item = jpg(photo(kind='cabinet', colour=(120, 100, 80)), 90)   # другой предмет в том же кадре
ok('смена 1: тот же предмет другого цвета — НЕ то же фото', not PSM.same_as_cutout(changed_colour, cut_path)[0])
ok('смена 2: другой предмет — НЕ то же фото', not PSM.same_as_cutout(other_item, cut_path)[0])
ok('другой размер кадра (меньше вырезки) — не то же, без падения',
   PSM.same_as_cutout(jpg(base.resize((100, 80)), 90), cut_path) == (False, 'вырезка в кадре не найдена (другой размер кадра)'))
shifted = Image.new('RGB', base.size, (255, 255, 255))
shifted.paste(base.crop((0, 0, 440, 340)), (30, 18))        # предмет сдвинут в кадре — вырезку находим по месту, не по нулевому сдвигу
ok('предмет сдвинут в кадре — то же фото (вырезка найдена)', PSM.same_as_cutout(jpg(shifted, 90), cut_path)[0])
ok('нет файла вырезки — «нет вырезки-эталона»', PSM.same_as_cutout(v0, os.path.join(TD, 'нет.png')) == (False, 'нет вырезки-эталона'))

# ---------- 2. unchanged: эталоны по порядку — вырезка, затем хеши кэша, затем «не знаю» ----------
ok('эталон — вырезка: версия то же', PSM.unchanged(vers[0], sha0, TD, cache={})[0])
ok('эталон — вырезка: смена — нет', not PSM.unchanged(changed_colour, sha0, TD, cache={})[0])
sha_h = hashlib.sha256('другой sha без вырезки'.encode()).hexdigest()
cache = {sha_h: PSM.hashes(v0)}
ok('нет вырезки, есть хеши кэша: версия то же', PSM.unchanged(vers[5], sha_h, TD, cache=cache)[0])
ok('нет вырезки, есть хеши кэша: смена цвета — нет', not PSM.unchanged(changed_colour, sha_h, TD, cache=cache)[0])
ok('нет вырезки, есть хеши кэша: другой предмет — нет', not PSM.unchanged(other_item, sha_h, TD, cache=cache)[0])
ok('нет ни вырезки, ни хеша → «нет эталона» (как раньше: сменилось)', PSM.unchanged(v0, 'f' * 64, TD, cache={}) == (False, 'нет эталона'))
ok('sha пуст → «нет эталона», без падения', PSM.unchanged(v0, '', TD, cache={}) == (False, 'нет эталона'))

# ---------- 3. ворота: hesh_ne_tot снимается ТОЛЬКО когда та же картинка ----------
H1, H2 = 'a' * 64, 'b' * 64
frame = (800, 800)
calls = []


def same_yes(a, b):
    calls.append((a, b))
    return True


ok('прежнее поведение (same_pic=None): ключ ≠ карточка → hesh_ne_tot', PG.photo_hold_reason(H1, H2, True, 'ok', frame, 512) == 'hesh_ne_tot')
ok('ключ ≠ карточка, картинка та же → пускаем', PG.photo_hold_reason(H1, H2, True, 'ok', frame, 512, same_yes) is None and calls == [(H1, H2)])
ok('ключ ≠ карточка, картинка другая → hesh_ne_tot', PG.photo_hold_reason(H1, H2, True, 'ok', frame, 512, lambda a, b: False) == 'hesh_ne_tot')
calls.clear()
ok('ключ = карточка → same_pic не зовём', PG.photo_hold_reason(H1, H1, True, 'ok', frame, 512, same_yes) is None and not calls)
ok('та же картинка, но маски нет → всё равно «ждёт маску» (net_maski)', PG.photo_hold_reason(H1, H2, False, '', frame, 512, same_yes) == 'net_maski')
ok('та же картинка, вердикт collage → collage; кадр мал → kadr_mal',
   PG.photo_hold_reason(H1, H2, True, 'collage', frame, 512, same_yes) == 'collage' and PG.photo_hold_reason(H1, H2, True, 'ok', (400, 900), 512, same_yes) == 'kadr_mal')
ok('нет хеша карточки → net_hesha раньше всего', PG.photo_hold_reason(H1, '', True, 'ok', frame, 512, same_yes) == 'net_hesha')
ok('same_by_sha: нет хеша у стороны → False (закрыто)', not PSM.same_by_sha({H1: PSM.hashes(v0)}, H1, H2) and not PSM.same_by_sha({}, H1, H2))
ok('same_by_sha: оба хеша есть, картинка та же → True', PSM.same_by_sha({H1: PSM.hashes(v0), H2: PSM.hashes(vers[3])}, H1, H2))
ok('same_by_sha: оба есть, другая картинка → False', not PSM.same_by_sha({H1: PSM.hashes(v0), H2: PSM.hashes(changed_colour)}, H1, H2))

# ---------- 4. mesh_queue.photo_hold: кэш хешей подключён, чтение только ----------
import mesh_queue as MQ  # noqa: E402

cache_path = os.path.join(TD, 'phash.json')
json.dump({H1: PSM.hashes(v0), H2: PSM.hashes(vers[7]), 'c' * 64: PSM.hashes(changed_colour)}, open(cache_path, 'w'))
seen = []


def row(sku, cur):
    return [sku, cur, '1', 'ok', '800', '800', H1]


def fake_db(rows):
    def db(sql, quiet=True):
        seen.append(sql)
        return rows
    return db


real = (MQ.db, PSM.CACHE)
try:
    PSM.CACHE = cache_path
    MQ.db = fake_db([row('1:a', H2), row('1:b', 'c' * 64), row('1:c', 'd' * 64)])
    held = MQ.photo_hold({'1:a': H1, '1:b': H1, '1:c': H1})
    ok('photo_hold: другие байты, та же картинка (1:a) — не держим', '1:a' not in held)
    ok('photo_hold: настоящая смена (1:b) и нет хеша (1:c) — hesh_ne_tot', held.get('1:b') == 'hesh_ne_tot' and held.get('1:c') == 'hesh_ne_tot')
    ok('photo_hold по-прежнему только чтение', seen and all(s.lower().lstrip().startswith('select') for s in seen))
    PSM.CACHE = os.path.join(TD, 'нет-такого-кэша.json')
    held = MQ.photo_hold({'1:a': H1})
    ok('кэша хешей нет → как раньше (hesh_ne_tot, не «пускаем»)', held == {'1:a': 'hesh_ne_tot'})
finally:
    MQ.db, PSM.CACHE = real

# ---------- 5. cutout_sync.one: байты ≠ sha, картинка та же → считаем под прежним sha; смена/нет эталона → moved ----------
import cutout_sync as CS  # noqa: E402

GOOD_INFO = {'photo': {'object_wh': [120, 120], 'object_share': 0.6, 'object_rel_side': 0.9, 'object_xy': [8, 8]}}


def run_one(fetched, sha, cache_dir, role='подушка'):
    sqls = []
    saved = (CS.CACHE, CS.fetch, CS.BACKENDS, CS.chain, CS.db, CS.PS.after_assessment, CS.DA_CFG, PSM.CACHE)
    CS.CACHE, CS.fetch = cache_dir, (lambda url, timeout=40: fetched)
    CS.BACKENDS = {CS.BACKEND: lambda r: Image.new('L', Image.open(io.BytesIO(r)).size, 255)}
    CS.chain = lambda src, net, role=None: (Image.new('RGBA', (136, 136), (160, 60, 70, 255)), dict(GOOD_INFO))
    CS.db = lambda sql, *a, **k: sqls.append(sql) or []
    CS.PS.after_assessment = lambda role, sku, s, raw, dst, info: None
    CS.DA_CFG = {'enabled': False}
    PSM.CACHE = os.path.join(TD, 'пусто.json')
    try:
        return CS.one(('112923:1', role, 'https://cdn0.divan.ru/x.jpg', sha)), sqls
    finally:
        CS.CACHE, CS.fetch, CS.BACKENDS, CS.chain, CS.db, CS.PS.after_assessment, CS.DA_CFG, PSM.CACHE = saved


cs_dir = os.path.join(TD, 'cutouts')
os.makedirs(cs_dir)
cutout_of(v0, os.path.join(cs_dir, sha0 + '.png'))
cutout_of(v0, os.path.join(cs_dir, sha0 + '.png'))   # эталон каждый раз заново (прошлый прогон перезаписывает его своей заглушкой)
(r, sqls) = run_one(vers[10], sha0, cs_dir)
ok('one: байты ≠ sha, пиксели вырезки те же → ok (раньше moved)', r == ('ok', None))
ok('one: оценка записана под ПРЕЖНИМ sha карточки', any('insert into photo_assessment' in s and sha0 in s for s in sqls))
ok('one: вырезка сохранена под прежним sha', os.path.exists(os.path.join(cs_dir, sha0 + '.png')))
cutout_of(v0, os.path.join(cs_dir, sha0 + '.png'))   # эталон каждый раз заново (прошлый прогон перезаписывает его своей заглушкой)
(r, sqls) = run_one(changed_colour, sha0, cs_dir)
ok('one: настоящая смена фото → moved, в базу не пишем', r[0] == 'moved' and not any('insert' in s for s in sqls) and 'пиксели вырезки' in r[1])
cutout_of(v0, os.path.join(cs_dir, sha0 + '.png'))   # эталон каждый раз заново (прошлый прогон перезаписывает его своей заглушкой)
(r, sqls) = run_one(vers[10], sha_h, cs_dir)
ok('one: эталона нет (ни вырезки, ни хеша) → moved как раньше', r[0] == 'moved' and 'нет эталона' in r[1] and not sqls)
cutout_of(v0, os.path.join(cs_dir, sha0 + '.png'))   # эталон каждый раз заново (прошлый прогон перезаписывает его своей заглушкой)
(r, sqls) = run_one(v0, sha0, cs_dir)
ok('one: байты те же → обычный путь ok (эталон не нужен)', r == ('ok', None))

print(f'test_z450_photo_same: ошибок {len(FAILS)}')
sys.exit(1 if FAILS else 0)
