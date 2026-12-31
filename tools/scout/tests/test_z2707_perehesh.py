#!/usr/bin/env python3
"""Z2707 (направление №7, Z2656): «нет эталона» → перехеш фото вместо ожидания 30 суток (cutout_sync.one / run_jobs).

Зачем: 226 товаров комнат одного магазина каждую ночь получали «moved» с причиной «нет эталона» (хеш записан до кэша photo-phash, готовой вырезки по
sha нет): `one` возвращал moved, а sha в базе обновлялся только когда хеш старше 30 суток. Теперь пары «sku, адрес» копятся, в конце `run_jobs` один раз
зовётся `photo_hash._hash_rows` (единственный писатель sha) — следующий прогон видит новый sha и режет как обычно. Правило общее: без ID магазина.

Без сети и без базы (fetch, db, _hash_rows подменены; фото синтетические):

  python tools/scout/tests/test_z2707_perehesh.py      (pillow, numpy; torch не нужен)
"""
import hashlib
import io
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
remlab_tmp.use('test_z2707_perehesh')   # временное теста — на диске, не в /tmp; папка убирается при выходе
import cutout_sync as CS  # noqa: E402
import photo_hash as PH  # noqa: E402
import photo_same as PSM  # noqa: E402

FAILS = []


def ok(name, cond):
    print(('  ✓ ' if cond else '  ✗ ') + name)
    if not cond:
        FAILS.append(name)


def photo(colour=(176, 70, 84)):
    """Синтетический «товар на белом»: диван с лёгким зерном; детерминированно."""
    rng = np.random.RandomState(1)
    im = Image.new('RGB', (480, 360), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((60, 140, 420, 280), 24, fill=colour)
    d.rounded_rectangle((90, 80, 390, 170), 20, fill=tuple(int(c * 0.85) for c in colour))
    a = np.asarray(im, dtype=np.int16)
    mask = (a.min(axis=2) < 250)
    noise = rng.randint(-4, 5, a.shape[:2])[:, :, None]
    return Image.fromarray(np.where(mask[:, :, None], np.clip(a + noise, 0, 255), a).astype(np.uint8))


def jpg(im, q):
    b = io.BytesIO()
    im.save(b, 'JPEG', quality=q)
    return b.getvalue()


def cutout_of(data, path):
    im = Image.open(io.BytesIO(data)).convert('RGB')
    a = np.asarray(im)
    m = (a.min(axis=2) < 250)
    ys, xs = np.nonzero(m)
    rgba = np.dstack([a, (m * 255).astype(np.uint8)])[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    Image.fromarray(rgba, 'RGBA').save(path)


TD = tempfile.mkdtemp(prefix='z2707-')
CUTS = os.path.join(TD, 'cutouts')
os.makedirs(CUTS)
v_old = jpg(photo(), 90)                       # байты, по которым записан sha в базе
v_new = jpg(photo(), 75)                       # CDN пережал: байты другие, картинка та же
v_other = jpg(photo(colour=(40, 120, 170)), 90)   # настоящая смена: другой цвет
sha_old = hashlib.sha256(v_old).hexdigest()
sha_new = hashlib.sha256(v_new).hexdigest()
sha_noref = 'e' * 64                           # по нему нет ни вырезки, ни хеша кэша
GOOD = {'photo': {'object_wh': [120, 120], 'object_share': 0.6, 'object_rel_side': 0.9, 'object_xy': [8, 8]}}
URL = 'https://cdn.example/x.jpg'


class Stubs:
    """Подмена сети, базы и источника маски; всё возвращается в `__exit__`. `rehash_calls` — вызовы `PH._hash_rows`."""

    def __init__(self, fetched, hash_rows=None):
        self.fetched, self.hash_rows = fetched, hash_rows
        self.rehash_calls, self.sqls = [], []

    def __enter__(self):
        self.saved = (CS.CACHE, CS.fetch, CS.BACKENDS, CS.chain, CS.db, CS.PS.after_assessment, CS.DA_CFG, PSM.CACHE, PH._hash_rows)
        CS.CACHE, CS.fetch = CUTS, (lambda url, timeout=40: self.fetched)
        CS.BACKENDS = {CS.BACKEND: lambda r: Image.new('L', Image.open(io.BytesIO(r)).size, 255)}
        CS.chain = lambda src, net, role=None: (Image.new('RGBA', (136, 136), (160, 60, 70, 255)), dict(GOOD))
        CS.db = lambda sql, *a, **k: self.sqls.append(sql) or []
        CS.PS.after_assessment = lambda role, sku, s, raw, dst, info: None
        CS.DA_CFG = {'enabled': False}
        PSM.CACHE = os.path.join(TD, 'пусто.json')

        def fake(rows, dry):
            self.rehash_calls.append((list(rows), dry))
            if self.hash_rows:
                return self.hash_rows(rows, dry)
            return {'targets': len(rows), 'hashed': len(rows), 'failed': 0}
        PH._hash_rows = fake
        return self

    def __exit__(self, *a):
        CS.CACHE, CS.fetch, CS.BACKENDS, CS.chain, CS.db, CS.PS.after_assessment, CS.DA_CFG, PSM.CACHE, PH._hash_rows = self.saved


def fresh_cut():
    cutout_of(v_old, os.path.join(CUTS, sha_old + '.png'))      # эталон заново: прошлый прогон перезаписывает его заглушкой


# ---------- 1. one: что попадает в список на перехеш ----------
fresh_cut()
with Stubs(v_new) as s:
    r = CS.one(('1:1', 'диван', URL, sha_noref))
    ok('one: «нет эталона» → moved, как и раньше', r[0] == 'moved' and 'нет эталона' in r[1])
    ok('one: пара «sku, адрес» попала в список на перехеш', CS.REHASH == [('1:1', URL)])
    CS.REHASH.clear()
fresh_cut()
with Stubs(v_new) as s:
    r = CS.one(('1:2', 'диван', URL, sha_old))
    ok('one: эталон есть, картинка та же → ok, в список не попала', r == ('ok', None) and not CS.REHASH)
fresh_cut()
with Stubs(v_other) as s:
    r = CS.one(('1:3', 'диван', URL, sha_old))
    ok('one: эталон есть, картинка другая (настоящая смена) → moved, в список НЕ попала', r[0] == 'moved' and 'нет эталона' not in r[1] and not CS.REHASH)
with Stubs(v_old) as s:
    r = CS.one(('1:4', 'диван', URL, sha_old))
    ok('one: байты те же → обычный путь ok, в список не попала', r == ('ok', None) and not CS.REHASH)
with Stubs(OSError) as s:
    CS.fetch = lambda url, timeout=40: (_ for _ in ()).throw(OSError('404'))
    r = CS.one(('1:5', 'диван', URL, sha_noref))
    ok('one: фото не скачалось → fail, в список не попала', r[0] == 'fail' and not CS.REHASH)

# ---------- 2. run_jobs: один вызов _hash_rows на пачку ----------
with Stubs(v_new) as s:
    jobs = [('1:1', 'диван', URL, sha_noref), ('1:1', 'диван', URL, sha_noref), ('1:6', 'диван', URL + '2', 'd' * 64)]
    st = CS.run_jobs(jobs, ' (тест)')
    ok('run_jobs: _hash_rows вызван РОВНО один раз', len(s.rehash_calls) == 1)
    rows, dry = s.rehash_calls[0]
    ok('run_jobs: без повторов по sku (2 пары из 3 работ), dry=False', sorted(map(tuple, rows)) == [('1:1', URL), ('1:6', URL + '2')] and dry is False)
    ok('run_jobs: итог несёт число перехешированных', st['rehash'] == 2 and st['moved'] == 3)
    ok('run_jobs: список после прогона пуст (не течёт в следующий)', CS.REHASH == [])
fresh_cut()
with Stubs(v_new) as s:
    st = CS.run_jobs([('1:2', 'диван', URL, sha_old)], ' (тест)')
    ok('run_jobs: «та же картинка» — _hash_rows не вызван', not s.rehash_calls and st['rehash'] == 0 and st['ok'] == 1)
fresh_cut()
with Stubs(v_other) as s:
    st = CS.run_jobs([('1:3', 'диван', URL, sha_old)], ' (тест)')
    ok('run_jobs: «другая картинка» — _hash_rows не вызван', not s.rehash_calls and st['moved'] == 1)

CS.REHASH.append(('9:9', URL))                  # хвост от прошлого, оборванного прогона не должен уйти в этот
fresh_cut()
with Stubs(v_new) as s:
    st = CS.run_jobs([('1:2', 'диван', URL, sha_old)], ' (тест)')
    ok('run_jobs: хвост списка от прошлого прогона не перехешируется', not s.rehash_calls and st['rehash'] == 0)
CS.REHASH.clear()

# ---------- 3. сбои перехеша не роняют прогон ----------
def boom(rows, dry):
    raise RuntimeError('нет базы')


with Stubs(v_new, hash_rows=boom) as s:
    st = CS.run_jobs([('1:1', 'диван', URL, sha_noref)], ' (тест)')
    ok('run_jobs: исключение из _hash_rows не роняет прогон', st['moved'] == 1 and st['rehash'] == 0)
with Stubs(v_new, hash_rows=lambda rows, dry: {'targets': len(rows), 'hashed': 0, 'failed': len(rows)}) as s:
    st = CS.run_jobs([('1:1', 'диван', URL, sha_noref)], ' (тест)')
    ok('run_jobs: все отказы скачивания (404) → rehash 0, прогон идёт', st['rehash'] == 0 and st['moved'] == 1)

# настоящий _hash_rows с мёртвым адресом: считает отказ, не бросает
saved = (PH.fetch, PH.db)
PH.fetch = lambda url, *a, **k: (_ for _ in ()).throw(OSError('HTTP 404'))
PH.db = lambda sql, *a, **k: []
try:
    r = PH._hash_rows([['1:9', URL]], False)
finally:
    PH.fetch, PH.db = saved
ok('настоящий _hash_rows: мёртвый адрес → failed 1, без падения', r['failed'] == 1 and r['hashed'] == 0)

# ---------- 4. до / после на «базе» из словаря: застрявший товар выходит за один прогон ----------
DB = {'1:1': sha_noref}                        # «хеш в базе»: байты v_new другие, эталона нет


def rehash_db(rows, dry):
    for sku, url in rows:
        DB[sku] = hashlib.sha256(v_new).hexdigest()      # как upsert_sql: sha текущих байтов
    return {'targets': len(rows), 'hashed': len(rows), 'failed': 0}


with Stubs(v_new, hash_rows=rehash_db) as s:
    runs = []
    for night in (1, 2, 3):
        st = CS.run_jobs([('1:1', 'диван', URL, DB['1:1'])], ' (тест)')
        runs.append((st['moved'], st['ok']))
ok('до правки сценарий «каждую ночь moved» воспроизводим: ночь 1 — moved 1', runs[0] == (1, 0))
ok('после перехеша ночь 2 — ok (режем как обычно), ночь 3 — ok', runs[1] == (0, 1) and runs[2] == (0, 1))
ok('sha в «базе» = sha свежих байтов', DB['1:1'] == sha_new)

print(f'test_z2707_perehesh: ошибок {len(FAILS)}')
sys.exit(1 if FAILS else 0)
