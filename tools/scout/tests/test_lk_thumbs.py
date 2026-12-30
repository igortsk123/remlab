#!/usr/bin/env python3
"""Z240: миниатюры для ЛК (`lk_thumbs.py`) на подставных данных — сеть подменена, базы нет; нужен pillow.
  python tools/scout/tests/test_lk_thumbs.py
"""
import io
import json
import os
import random
import re
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402

remlab_tmp.use('test_lk_thumbs')

import tempfile  # noqa: E402

from PIL import Image  # noqa: E402

import lk_thumbs as LK  # noqa: E402

fails = []
SLEEPS = []
LK.SLEEP = SLEEPS.append    # паузы не ждём, но считаем


def check(name, cond, extra=''):
    print(('ok   ' if cond else 'FAIL ') + name + (f'  [{extra}]' if extra and not cond else ''))
    if not cond:
        fails.append(name)


def png(w, h, mode='RGB', color=(200, 30, 30)):
    b = io.BytesIO()
    Image.new(mode, (w, h), color).save(b, 'PNG')
    return b.getvalue()


def noise(w, h, seed=1):
    rnd = random.Random(seed)
    im = Image.frombytes('RGB', (w, h), bytes(rnd.getrandbits(8) for _ in range(w * h * 3)))
    b = io.BytesIO()
    im.save(b, 'PNG')
    return b.getvalue()


def row(sku, hd='', img='', sha=None):
    return {'sku': sku, 'hd': hd, 'img': img, 'sha': sha, 'shop': sku.split(':')[0]}


def webp_size(path):
    return Image.open(path).size


# ---- адреса ----
check('hd, потом запасной; // → https',
      LK.candidates('//a.ru/x.jpg', '//b.ru/y.jpg') == [('hd', 'https://a.ru/x.jpg'), ('img', 'https://b.ru/y.jpg')])
check('hd с divan CDN пропущен, остаётся Гдеслон',
      LK.candidates('https://cdn0.divan.ru/p/1.jpg', '//imgng.gdeslon.ru/y/big.jpg') == [('img', 'https://imgng.gdeslon.ru/y/big.jpg')])
check('нет адресов — пусто', LK.candidates('', '') == [])
check('одинаковые hd и img — один адрес', len(LK.candidates('https://a.ru/1', 'https://a.ru/1')) == 1)

# ---- картинка ----
b, q, size, heavy = LK.to_webp(png(900, 600), 320, 240, 72)
check('m: вписано в 320×240 с пропорцией 3:2', size == (320, 213) and Image.open(io.BytesIO(b)).format == 'WEBP', str(size))
check('маленький исходник не увеличивается', LK.to_webp(png(50, 40), 320, 240, 72)[2] == (50, 40))
b, q, size, heavy = LK.to_webp(png(100, 100, 'RGBA', (255, 0, 0, 0)), 96, 72, 70)
px = Image.open(io.BytesIO(b)).convert('RGB').getpixel((5, 5))
check('прозрачность — на белый', min(px) > 240, str(px))
b, q, size, heavy = LK.to_webp(noise(600, 450), 320, 240, 72)
check('шумная картинка: потолок 20 КБ держится качеством вниз', len(b) <= LK.CEILING or heavy, f'{len(b)} q={q}')
b2, q2, _, heavy2 = LK.to_webp(noise(600, 450), 320, 240, 72, ceiling=500)
check('не влезло даже на низком качестве — heavy и файл всё равно есть', heavy2 and q2 == 40 and len(b2) > 500)
try:
    LK.to_webp(b'<html>not an image</html>', 96, 72, 70)
    check('не картинка — BadSource', False)
except LK.BadSource as e:
    check('не картинка — BadSource ne_kartinka', e.why == 'ne_kartinka')
check('h12 — 12 знаков и зависит от байтов', len(LK.h12(b'a')) == 12 and LK.h12(b'a') != LK.h12(b'b'))

# ---- один товар ----
d = tempfile.mkdtemp()
data = png(900, 600)
rec = LK.build_one(row('1:a', hd='https://x.ru/a.jpg', sha='abc'), d, lambda u: data)
check('ok: статус, источник, хеш, размеры', rec['st'] == 'ok' and rec['src'] == 'hd' and rec['h'] == LK.h12(data) and rec['sha'] == 'abc'
      and rec['bs'] <= LK.CEILING and rec['bm'] <= LK.CEILING and (rec['w'], rec['hh']) == (320, 213), str(rec))
check('файлы s/<h12>.webp (96×72 в рамке) и m/<h12>.webp',
      webp_size(os.path.join(d, 's', rec['h'] + '.webp'))[0] == 96 and webp_size(os.path.join(d, 'm', rec['h'] + '.webp'))[0] == 320)
check('временных .part не осталось', not [f for _, _, fs in os.walk(d) for f in fs if f.endswith('.part')])

SLEEPS.clear()
calls = []


def hd_404(u):
    calls.append(u)
    if 'hd' in u:
        raise LK.BadSource('http404')
    return data


rec = LK.build_one(row('1:b', hd='https://x.ru/hd.jpg', img='https://y.ru/img.jpg'), d, hd_404)
check('hd 404 → берём запасной', rec['st'] == 'ok' and rec['src'] == 'img' and len(calls) == 2, str(rec))

rec = LK.build_one(row('1:c', hd='https://x.ru/404.jpg'), d, lambda u: (_ for _ in ()).throw(LK.BadSource('http404')))
check('404 без запасного: ne_otkrylos, файла нет, причина в записи',
      rec['st'] == 'ne_otkrylos' and 'h' not in rec and rec['why'] == 'hd:http404', str(rec))

rec = LK.build_one(row('1:d'), d, lambda u: 1 / 0)
check('нет адреса: net_foto без обращения к сети', rec['st'] == 'net_foto' and rec['why'] == 'net_adresa')
rec = LK.build_one(row('1:e', hd='https://cdn0.divan.ru/p.jpg'), d, lambda u: 1 / 0)
check('только адрес divan CDN: net_foto «адрес не годен», сети нет', rec['st'] == 'net_foto' and rec['why'] == 'adres_ne_goden')

SLEEPS.clear()
rec = LK.build_one(row('1:f', hd='https://x.ru/limit.jpg'), d, lambda u: (_ for _ in ()).throw(LK.BadSource('http429')))
check('429: пауза 60 с и пропуск адреса', LK.BACKOFF in SLEEPS and rec['st'] == 'ne_otkrylos' and rec['why'] == 'hd:http429', f'{SLEEPS} {rec}')

SLEEPS.clear()
asked = []


def blocked_site(u):
    asked.append(u)
    raise LK.BadSource('http403')


g = LK.HostGuard()
recs = [LK.build_one(row(f'5:{i}', hd=f'https://gipfel.test/{i}.jpg'), d, blocked_site, guard=g) for i in range(8)]
check('сайт с 403 подряд: после 3 отказов остальные пропущены без запросов', len(asked) == 3 and recs[7]['why'] == 'hd:host_blok', f'{len(asked)} {recs[7]}')
check('пауза 60 с только пока сайт не признан закрытым (2 раза, не 8)', SLEEPS.count(LK.BACKOFF) == 2, str(SLEEPS))
g = LK.HostGuard()
g.fail('a.ru')
g.fail('a.ru')
g.ok('a.ru')
check('удачный ответ сбрасывает счёт отказов', g.fail('a.ru') and 'a.ru' not in g.blocked)
rec = LK.build_one(row('5:z', hd='https://dead.test/1', img='https://img.test/1'), d, lambda u: (_ for _ in ()).throw(LK.BadSource('http404')))
check('причина хранит ВСЕ адреса: hd и запасной', rec['why'] == 'hd:http404|img:http404', str(rec))

rec = LK.build_one(row('1:g', hd='https://x.ru/html'), d, lambda u: b'<html>captcha</html>')
check('вместо картинки страница: ne_otkrylos «ne_kartinka»', rec['st'] == 'ne_otkrylos' and rec['why'] == 'hd:ne_kartinka', str(rec))

# ---- проход ----
d = tempfile.mkdtemp()
rows = [row('1:a', hd='https://x.ru/a'), row('1:b', hd='https://x.ru/b404'), row('2:c')]


def fake(u):
    if u.endswith('b404'):
        raise LK.BadSource('http404')
    return data


res = LK.run(rows, d, fake, pause=0)
man = LK.load_manifest(d)
check('проход: 1 ок, 1 не открылось, 1 нет фото', res == {'ok': 1, 'ne_otkrylos': 1, 'net_foto': 1}, str(res))
check('заглушка net-foto.svg записана и это svg', open(os.path.join(d, LK.ZAGLUSHKA), encoding='utf-8').read().startswith('<svg'))
check('манифест: у 404 нет хеша, у ok есть оба файла',
      'h' not in man['1:b'] and all(os.path.exists(os.path.join(d, k, man['1:a']['h'] + '.webp')) for k in 'sm'))

n_calls = []
res = LK.run(rows, d, lambda u: n_calls.append(u) or data, pause=0)
check('повтор: готовое не качаем (продолжение после обрыва), неоткрывшиеся пробуем снова',
      res.get('propusk_gotovo') == 1 and len(n_calls) == 1 and res.get('ok') == 1, f'{res} {n_calls}')

res = LK.run([row('1:a', hd='https://x.ru/a', sha='NEW')], d, lambda u: n_calls.append(u) or png(500, 500), pause=0)
check('смена source_sha: перекачиваем, новое имя файла', res == {'ok': 1} and LK.load_manifest(d)['1:a']['h'] != man['1:a']['h'], str(res))

# не больше 4 соединений на магазин и магазины идут параллельно
live, peak, lk = {}, {}, threading.Lock()


def slow(u):
    shop = u.split('/')[2]
    with lk:
        live[shop] = live.get(shop, 0) + 1
        peak[shop] = max(peak.get(shop, 0), live[shop])
    import time
    time.sleep(0.03)
    with lk:
        live[shop] -= 1
    return data


many = [row(f'{s}:{i}', hd=f'https://shop{s}.ru/{i}') for s in (1, 2) for i in range(24)]
LK.run(many, tempfile.mkdtemp(), slow, pause=0)
check('≤4 соединений на магазин', max(peak.values()) <= LK.PER_SHOP and min(peak.values()) >= 2, str(peak))

# ---- сухо и образец ----
def no_net(u):
    raise AssertionError('сухой режим полез в сеть')


rows = [row('1:a', hd='https://x.ru/a', img='https://g.ru/a'), row('1:b', hd='https://cdn0.divan.ru/b', img='https://g.ru/b'), row('2:c')]
before = set()
s = LK.suho(rows)
check('сухо: счёт по магазинам, divan CDN пропущен, без адреса — «нет»',
      s['товаров'] == 3 and s['магазины']['1']['hd_divan_cdn_пропущен'] == 1 and s['магазины']['2']['источник нет'] == 1, str(s))

rows = [row(f'{s}:{i}', hd=f'https://shop{s}.ru/{i}') for s in (1, 2, 3) for i in range(5)] + [row('4:x')]
pk = LK.pick_obrazec(rows, 7)
check('образец: по кругу по магазинам, без товаров без адреса, повторяемо',
      [r['sku'] for r in pk] == ['1:0', '2:0', '3:0', '1:1', '2:1', '3:1', '1:2'] and pk == LK.pick_obrazec(rows, 7), str([r['sku'] for r in pk]))
SLEEPS.clear()
d = tempfile.mkdtemp()
tab = LK.obrazec(rows, 4, d, lambda u: data)
check('образец: 4 строки, пауза 1 с между запросами, файлы на месте',
      len(tab) == 4 and SLEEPS.count(1.0) == 4 and all(t['st'] == 'ok' for t in tab) and os.path.exists(os.path.join(d, LK.MANIFEST)), str(SLEEPS))

# ---- чтение и защита ----
p = os.path.join(tempfile.mkdtemp(), 'plan.tsv')
with open(p, 'w', encoding='utf-8') as f:
    f.write('99272:1\thttps://a.ru/1\t//g.ru/1\tsha1\n# комментарий\n\n112923:2\t\t//g.ru/2\t\n')
r = LK.read_tsv(p)
check('TSV: два товара, пустой sha — None, магазин из sku',
      len(r) == 2 and r[1]['sha'] is None and r[0]['shop'] == '99272' and r[1]['hd'] == '', str(r))
check('план из базы — только чтение', 'begin read only' in LK.PLAN_SQL and not re.search(r'\b(insert|update|delete|drop|alter)\b', LK.PLAN_SQL, re.I))
src = open(os.path.join(SCOUT, 'lk_thumbs.py'), encoding='utf-8').read()
_code = src[src.index('import argparse'):]
_pub = _code[_code.index('# ---------- выкладка на сайт (Z343)'):_code.index('# ---------- сухой режим и образец')]
_rest = '\n'.join(ln for ln in _code.replace(_pub, '').splitlines() if "'--publish'" not in ln)
check('в модуле нет записи в базу и на прод (rsync/scp/ssh) — вне блока --publish (Z343), там только rsync, без scp',
      not re.search(r'\b(rsync|scp|ssh)\b|insert into|update products', _rest) and not re.search(r'\bscp\b|insert into|update products', _pub))

# ---- Z312: ночной шаг --tick ----
import datetime  # noqa: E402

T0 = datetime.datetime(2026, 12, 30, 2, 0, 0, tzinfo=datetime.timezone.utc)


def day(n):
    return T0 + datetime.timedelta(days=n)


def tick(rows, d, fetch, n=0):
    return LK.run(rows, d, fetch, pause=0, tick=True, now=day(n))


good = png(700, 500)


def boom(code):
    def f(u):
        raise LK.BadSource(code)
    return f


# новое → делаем; повтор → готовое пропускаем; смена фото + сбой → прежняя миниатюра держится, но не вечно
d = tempfile.mkdtemp()
r1 = [row('1:a', hd='https://x.ru/a', sha='S1')]
res = tick(r1, d, lambda u: good, 0)
check('tick: новый товар сделан', res.get('ok') == 1 and LK.load_manifest(d)['1:a']['st'] == 'ok', str(res))
h_old = LK.load_manifest(d)['1:a']['h']
res = tick(r1, d, boom('http500'), 1)
check('tick: готовое пропущено, в сеть не ходим', res.get('propusk_gotovo') == 1 and 'ok' not in res, str(res))
r2 = [row('1:a', hd='https://x.ru/a', sha='S2')]
res = tick(r2, d, boom('http404'), 2)
m = LK.load_manifest(d)['1:a']
check('tick: фото сменилось, новое не открылось → прежняя миниатюра держится (stale), причина записана',
      m['st'] == 'ok' and m['stale'] is True and m['h'] == h_old and 'http404' in m['why'] and res.get('ok_staroe') == 1
      and all(os.path.exists(os.path.join(d, k, h_old + '.webp')) for k in 'sm'), str(m))
res = tick(r2, d, boom('http404'), 3)
check('tick: после сбоя 404 повтор не раньше чем через 7 суток', res.get('propusk_zhdet') == 1 and 'ok_staroe' not in res, str(res))
res = tick(r2, d, boom('http404'), 9)
check('tick: на 7-е сутки пробуем снова, держим прежнюю (ещё < 14 суток от успеха)', res.get('ok_staroe') == 1, str(res))
res = tick(r2, d, boom('http404'), 16)
m = LK.load_manifest(d)['1:a']
check('tick: прежней > 14 суток — статус неудачи, не stale', m['st'] == 'ne_otkrylos' and not m.get('stale') and res.get('ne_otkrylos') == 1, str(m))
res = tick(r2, d, lambda u: good, 30)
m = LK.load_manifest(d)['1:a']
check('tick: фото открылось — новая миниатюра, пометок нет', m['st'] == 'ok' and not m.get('stale') and 'why' not in m and m['h'] == LK.h12(good), str(m))

# сроки повторов по причинам
d = tempfile.mkdtemp()
rw = [row('1:n', hd='https://x.ru/n'), row('1:t', hd='https://x.ru/t'), row('1:f', hd='https://x.ru/f')]
res0 = tick(rw, d, boom('http404'), 0)
check('tick: первый проход: все три пробуем и все не открылись', res0.get('ne_otkrylos') == 3, str(res0))
seen = []


def spy(u):
    seen.append(u.rsplit('/', 1)[1])
    raise LK.BadSource('http404')


tick(rw, d, spy, 1)
check('tick: через сутки 404 ждёт (7), 502/403 в этом тесте записаны как 404 — тоже ждут', seen == [], str(seen))
man = LK.load_manifest(d)
man['1:t']['why'] = 'hd:http502'
man['1:f']['why'] = 'hd:http403|img:host_blok'
LK.save_manifest(d, man)
seen.clear()
tick(rw, d, spy, 1.5)
check('tick: через 1,5 суток 502 пробуем (сутки), 403 (3 суток) и 404 (7) — нет', seen == ['t'], str(seen))
seen.clear()
tick(rw, d, spy, 3.5)
check('tick: через 3,5 суток — 403 (3 суток) да; 502, пробованный на 1,5 и теперь записанный как 404 (7 суток), и 404 — нет', sorted(set(seen)) == ['f'], str(seen))
seen.clear()
tick(rw, d, spy, 20)
check('tick: через 20 суток все три', sorted(set(seen)) == ['f', 'n', 't'], str(seen))

# пустой адрес: ждём, пока адрес появится
d = tempfile.mkdtemp()
tick([row('2:z')], d, boom('x'), 0)
res = tick([row('2:z')], d, boom('x'), 5)
check('tick: net_foto без адреса не дёргаем, пока адреса нет', res.get('propusk_zhdet') == 1 and LK.load_manifest(d)['2:z']['st'] == 'net_foto', str(res))
res = tick([row('2:z', hd='https://x.ru/z')], d, lambda u: good, 5)
check('tick: адрес появился — делаем в тот же день', res.get('ok') == 1, str(res))

# ушедшие из плана остаются в манифесте, файлы целы, число в итоге
res = tick([row('9:q', hd='https://x.ru/q')], d, lambda u: good, 6)
man = LK.load_manifest(d)
check('tick: товары вне плана — не удаляем, считаем (net_v_plane)', res.get('net_v_plane') == 1 and '2:z' in man and man['2:z']['st'] == 'ok'
      and os.path.exists(os.path.join(d, 's', man['2:z']['h'] + '.webp')), str(res))

# замок, соединения, пустой план
d = tempfile.mkdtemp()
with LK.tick_lock(d) as first:
    with LK.tick_lock(d) as second:
        check('tick: второй --tick на той же папке не стартует', first is True and second is False)
with LK.tick_lock(d) as again:
    check('tick: замок снят после выхода', again is True)
try:
    LK.run([], d, per_shop=5)
    check('per_shop > 4 — отказ', False)
except ValueError:
    check('per_shop > 4 — отказ', True)
check('rows_from_plan: как read_tsv', LK.rows_from_plan([['1:a', 'h', 'i', 's'], ['2:b', '', '', '']]) == [row('1:a', 'h', 'i', 's'), row('2:b')])
sys.argv = ['lk_thumbs.py', '--tick', os.path.join(d, 'pusto.tsv'), '--out', d]
open(os.path.join(d, 'pusto.tsv'), 'w').close()
check('tick: пустой план — rc=1, манифест не тронут', LK.main() == 1 and not os.path.exists(os.path.join(d, LK.MANIFEST)))
check('--tick не пишет в базу и не публикует: PLAN_SQL прежний, в модуле нет rm/unlink/remove файлов',
      not re.search(r'os\.(remove|unlink|rmdir)|shutil\.rmtree', src))

# ---------- Z343: --publish (рубильник ВЫКЛ, rsync без удаления) ----------
import contextlib  # noqa: E402
import subprocess  # noqa: E402


def mk_out(ok_files=True, zaglushka=True, manifest=True):
    d = tempfile.mkdtemp()
    for k in ('s', 'm'):
        os.makedirs(os.path.join(d, k))
        if ok_files:
            open(os.path.join(d, k, 'aaa.webp'), 'wb').write(b'x')
    if zaglushka:
        open(os.path.join(d, LK.ZAGLUSHKA), 'w').write('<svg/>')
    if manifest:
        LK.save_manifest(d, {'1:a': {'h': 'aaa', 'st': 'ok'}, '1:b': {'st': 'ne_otkrylos', 'why': 'http404'}})
    return d


def rules_file(val):
    p = os.path.join(tempfile.mkdtemp(), 'lk-thumbs.json')
    open(p, 'w').write(val if isinstance(val, str) else json.dumps(val))
    return p


class Rs:
    """Подставной subprocess.run: запоминает команды, отдаёт заданный код."""
    def __init__(self, rc=0, out='Number of regular files transferred: 1,234\nTotal transferred file size: 10,485,760 bytes\n', err=''):
        self.calls, self.rc, self.out, self.err = [], rc, out, err

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        return subprocess.CompletedProcess(cmd, self.rc, self.out, self.err)


STEND = 'remlab-test@192.168.0.44:/mnt/test-sreda/stend/test/lk-thumbs/'   # стенд из белого списка (Z380)


def run_publish(d, rules, suho=False, rs=None, dest=STEND):
    rs = rs or Rs()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = LK.publish(d, suho=suho, dest=dest, rules=rules, run_fn=rs)
    return rc, rs, buf.getvalue()


check('publish: рубильник — только `true`; нет файла, «true» строкой, false, битый JSON, не словарь — выключено',
      not LK.publish_on('/нет/такого.json') and not LK.publish_on(rules_file({'publish': 'true'})) and not LK.publish_on(rules_file({'publish': False}))
      and not LK.publish_on(rules_file('{битый')) and not LK.publish_on(rules_file('[]')) and not LK.publish_on(rules_file({}))
      and LK.publish_on(rules_file({'publish': True})))
real = json.load(open(LK.RULES, encoding='utf-8'))
check('publish: в репозитории rules/lk-thumbs.json — publish=false (включает директор отдельным словом)', real.get('publish') is False and not LK.publish_on())
# Z380: белый список стенда вместо прод-литерала (красный CI ops 30.12)
check('stend: в репозитории rules/lk-thumbs.json есть белый список (папки и хосты), по умолчанию — те же', real.get('stend') == LK.STEND_DEFAULT and LK.stend_cfg() == LK.STEND_DEFAULT, str(real.get('stend')))
check('stend: нет файла / битый / нет ключа / не тот вид — запасной список, не «всё можно»',
      all(LK.stend_cfg(p) == LK.STEND_DEFAULT for p in (rules_file({}), rules_file('{битый'), rules_file({'stend': 1}), rules_file({'stend': {'puti': [], 'hosty': []}}))))
mine = rules_file({'stend': {'puti': ['/srv/x/'], 'hosty': ['h1']}})
check('stend: свой список из файла правил действует вместо запасного',
      LK.stend_ok('u@h1:/srv/x/a/', mine) and LK.stend_ok('/srv/x/a', mine) and not LK.stend_ok(STEND, mine) and not LK.stend_ok('/mnt/test-sreda/a/', mine))
check('stend: разрешены папка стенда и «пользователь@хост:папка» стенда; пусто, чужой хост, чужая папка, «..» — нет',
      LK.stend_ok('/mnt/test-sreda/stend/test/lk-thumbs/') and LK.stend_ok(STEND) and LK.stend_ok('192.168.0.44:/mnt/test-sreda/x/')
      and not any(LK.stend_ok(x) for x in ('', ' ', None, 'host:/mnt/test-sreda/x/', 'root@203.0.113.9:/mnt/test-sreda/x/', '/opt/remlab/test/lk-thumbs/', '/mnt/test-sreda/../etc/',
                                           'remlab-test@192.168.0.44:/opt/x/', '192.168.0.44:', ':/mnt/test-sreda/x/')))
check('stend: адреса прода и порта прода в модуле и в тесте нет (ops-опись PUTI.md требует строки на каждый скрипт с адресом прода)',
      all(('89.167' + '.127.0') not in open(p, encoding='utf-8').read() and ('2222' + '2') not in open(p, encoding='utf-8').read() for p in (LK.__file__, __file__)))

d = mk_out()
rc, rs, text = run_publish(d, rules_file({'publish': False}))
check('publish: рубильник выключен — код 2, rsync не вызван', rc == 2 and rs.calls == [] and 'выключено' in text, text)
rc, rs, text = run_publish(d, rules_file({'publish': True}))
cmd = rs.calls[0] if rs.calls else []
check('publish: включено — rsync -a, без удаления и без -n, манифест/замок/part не едут, источник со слешем, адрес прод-папки',
      rc == 0 and cmd[:2] == ['rsync', '-a'] and not any('delete' in c for c in cmd) and '-n' not in cmd
      and all(x in cmd for x in (LK.MANIFEST, '.lock', '*.part')) and cmd[-2] == d + '/' and cmd[-1] == STEND
      and 'PUBLISH_DEST' not in src, str(cmd))
for name, dst, want in (('нет --dest', None, 'не указан --dest'), ('пустой --dest', '', 'не указан --dest'),
                        ('чужой хост (не из белого списка)', 'root@203.0.113.9:/mnt/test-sreda/stend/test/lk-thumbs/', 'отвергнут'),
                        ('чужая папка на стенде-хосте', 'remlab-test@192.168.0.44:/opt/remlab/test/lk-thumbs/', 'отвергнут'),
                        ('локальная папка вне стенда', '/tmp/lk-thumbs/', 'отвергнут'),
                        ('обход через ..', '/mnt/test-sreda/../etc/', 'отвергнут')):
    for suho_ in (False, True):
        rc2, rs2, text2 = run_publish(d, rules_file({'publish': True}), suho=suho_, dest=dst)
        check(f'publish: {name}{" (--suho)" if suho_ else ""} — код 4, rsync не вызван, рубильник не спасает', rc2 == 4 and rs2.calls == [] and want in text2, text2)
check('publish: итоговая строка — файлов 1,234 и 10,0 МБ', 'файлов 1,234' in text and '10.0 МБ' in text, text)
rc, rs, text = run_publish(d, rules_file({'publish': False}), suho=True)
check('publish --suho: рубильник не нужен, rsync -n (ничего не пишет), «ушло бы»', rc == 0 and '-n' in rs.calls[0] and 'ушло бы' in text, str(rs.calls))
rc, rs, text = run_publish(d, rules_file({'publish': True}), rs=Rs(rc=23, err='boom'))
check('publish: rsync упал — его код наружу и причина строкой', rc == 23 and 'boom' in text, text)

on = rules_file({'publish': True})
for name, bad, want in (('нет файла готового товара', mk_out(ok_files=False), 'нет файлов готовых товаров'),
                        ('нет заглушки', mk_out(zaglushka=False), 'нет заглушки'),
                        ('пустой манифест', mk_out(manifest=False), 'манифест пуст')):
    rc, rs, text = run_publish(bad, on)
    check(f'publish: {name} — стоп (код 4), rsync не вызван', rc == 4 and rs.calls == [] and want in text, text)
d = mk_out()
open(os.path.join(d, 's', 'bbb.webp.1.2.part'), 'w').close()
rc, rs, text = run_publish(d, on)
check('publish: недописанный *.part — стоп (идёт проход)', rc == 4 and rs.calls == [] and '.part' in text, text)
d = mk_out()
with LK.tick_lock(d) as held:
    rc, rs, text = run_publish(d, on)
check('publish: идёт --tick (замок) — стоп', held is True and rc == 4 and rs.calls == [] and 'замок' in text, text)
rc, rs, text = run_publish(os.path.join(d, 'нет'), on)
check('publish: нет папки — код 4', rc == 4 and rs.calls == [])

d = mk_out()
sys.argv = ['lk_thumbs.py', '--publish', '--dest', STEND, '--out', d]
with contextlib.redirect_stdout(io.StringIO()):
    rc_main = LK.main()
check('publish: через main() с боевым rules/lk-thumbs.json (publish=false) — код 2, ничего не выложено', rc_main == 2)
check('publish: в модуле нет флага удаления rsync', "'--delete" not in src and '"--delete' not in src)

# ---------- Z344: --limit и ночной шаг --nochnoj (рубильник ВЫКЛ) ----------
def spy_fetch(seen):
    def f(u):
        seen.append(u.rsplit('/', 1)[1])
        return good
    return f


def limit_dir():
    """Папка: одно ok (фото потом сменится) и одно не открывшееся; через 10 суток оба «к делу»."""
    d = tempfile.mkdtemp()
    tick([row('1:old', hd='https://x.ru/old', sha='s1'), row('1:bad', hd='https://x.ru/bad', sha='s1')], d,
         lambda u: good if u.endswith('old') else boom('http404')(u), 0)
    return d


new4 = [row(f'2:n{i}', hd=f'https://y.ru/n{i}', sha='s1') for i in range(1, 5)]
due = [row('1:old', hd='https://x.ru/old', sha='s2'), row('1:bad', hd='https://x.ru/bad', sha='s1')]
d, seen = limit_dir(), []
res = LK.run(due + new4, d, spy_fetch(seen), pause=0, tick=True, now=day(10), limit=3)
check('limit 3: берём только новые (3 из 4), сменившееся и повтор — не сегодня; остальное в propusk_limit',
      len(seen) == 3 and all(s.startswith('n') for s in seen) and res.get('propusk_limit') == 3, f'{seen} {res}')
d, seen = limit_dir(), []
res = LK.run(due + new4, d, spy_fetch(seen), pause=0, tick=True, now=day(10), limit=5)
check('limit 5: 4 новых + сменившееся, повтор неоткрывшегося — завтра', sorted(seen) == ['n1', 'n2', 'n3', 'n4', 'old'] and res.get('propusk_limit') == 1, f'{seen} {res}')
d, seen = limit_dir(), []
res = LK.run(due + new4, d, spy_fetch(seen), pause=0, tick=True, now=day(10))
check('без limit — все шесть, propusk_limit нет', len(seen) == 6 and 'propusk_limit' not in res, f'{seen} {res}')


def run_noch(d, rules, plan=None, fetch=None):
    pl = []
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = LK.nochnoj(d, rules=rules, plan_fn=(lambda: (pl.append(1), plan)[1]) if plan is not None else (lambda: pl.append(1) or []), fetch_fn=fetch, pause=0)
    return rc, buf.getvalue(), pl


mini = {'nochnoj_tick': True, 'min_ok_dlya_tika': 1, 'limit': 600, 'per_shop': 2}
d = mk_out()
rc, text, pl = run_noch(d, rules_file({**mini, 'nochnoj_tick': False}), plan=[['2:x', 'https://x.ru/x', '', '']])
check('nochnoj: рубильник выкл — «выключен», код 0, план не читали, ничего не скачали', rc == 0 and 'выключен' in text and pl == [] and sorted(os.listdir(d)) == sorted(['s', 'm', LK.ZAGLUSHKA, LK.MANIFEST]), text)
rc, text, pl = run_noch(d, rules_file('{битый'), plan=[['2:x', 'https://x.ru/x', '', '']])
check('nochnoj: файл правил битый/нет — выключено', rc == 0 and 'выключен' in text and pl == [])
rc, text, pl = run_noch(d, rules_file({**mini, 'min_ok_dlya_tika': 1000}), plan=[['2:x', 'https://x.ru/x', '', '']])
check('nochnoj: первый проход не сделан (ok < 1000) — WARN lk_thumbs_net_manifesta, код 0, план не читали',
      rc == 0 and text.startswith('WARN:lk_thumbs_net_manifesta:') and pl == [], text)
rc, text, pl = run_noch(d, rules_file(mini), plan=[])
check('nochnoj: пустой план — WARN, а не FAIL (код 0); манифест тот же', rc == 0 and text.startswith('WARN:lk_thumbs_plan_pust:') and sorted(LK.load_manifest(d)) == ['1:a', '1:b'], text)
with LK.tick_lock(d) as held:
    rc, text, pl = run_noch(d, rules_file(mini), plan=[['2:x', 'https://x.ru/x', '', '']])
check('nochnoj: замок занят — WARN, код 0, не скачивали', held is True and rc == 0 and text.startswith('WARN:lk_thumbs_zamok:') and '2:x' not in LK.load_manifest(d), text)

d = mk_out()
seen = []
rc, text, pl = run_noch(d, rules_file({**mini, 'limit': 1}), plan=[['1:a', '', '', ''], ['2:x', 'https://x.ru/x', '', ''], ['2:y', 'https://x.ru/y', '', '']], fetch=spy_fetch(seen))
man = LK.load_manifest(d)
check('nochnoj: работает — готовое пропущено, лимит 1 из конфига: скачан один, второй в propusk_limit; строка DIGEST:миниатюры',
      rc == 0 and len(seen) == 1 and '"propusk_limit": 1' in text and '"propusk_gotovo": 1' in text and 'DIGEST:миниатюры: ok +1' in text
      and sum(1 for k in ('2:x', '2:y') if k in man and man[k]['st'] == 'ok') == 1 and 'WARN:' not in text, text)
d = mk_out()
bad_plan = [[f'3:p{i}', f'https://z.ru/p{i}', '', ''] for i in range(60)]
rc, text, pl = run_noch(d, rules_file(mini), plan=bad_plan, fetch=boom('http404'))
check('nochnoj: не открылось 60 из 60 (> 6 %) — WARN lk_thumbs_ne_otkrylos, всё равно код 0', rc == 0 and 'WARN:lk_thumbs_ne_otkrylos:' in text and 'не открылось 60' in text, text)
d = mk_out()
rc, text, pl = run_noch(d, rules_file(mini), plan=bad_plan, fetch=lambda u: good)
check('nochnoj: все открылись — без WARN', rc == 0 and 'WARN:' not in text and 'ok +60' in text, text)

c = LK.nochnoj_cfg(rules_file({'nochnoj_tick': 'true', 'per_shop': 9, 'limit': True, 'min_ok_dlya_tika': -5}))
check('nochnoj_cfg: «true» строкой — выкл; per_shop > 4 → 4; не число/отрицательное → по умолчанию', c == {'on': False, 'per_shop': 4, 'limit': 600, 'min_ok_dlya_tika': 1000}, str(c))
real = json.load(open(LK.RULES, encoding='utf-8'))
check('nochnoj: в репозитории rules/lk-thumbs.json — nochnoj_tick=false и числа по плану Z341 (2 / 600 / 1000)',
      real.get('nochnoj_tick') is False and (real.get('per_shop'), real.get('limit'), real.get('min_ok_dlya_tika')) == (2, 600, 1000), str(real))
sys.argv = ['lk_thumbs.py', '--nochnoj', '--out', d]
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc_main = LK.main()
check('nochnoj: через main() с боевым файлом — «выключен», код 0', rc_main == 0 and 'выключен' in buf.getvalue(), buf.getvalue())
sh = open(os.path.join(SCOUT, 'refresh_daily.sh'), encoding='utf-8').read().splitlines()
st = [i for i, ln in enumerate(sh) if ln.startswith('step lk_thumbs ')]
i_rc = next(i for i, ln in enumerate(sh) if ln.startswith('step rooms_cutout '))
i_sb = next(i for i, ln in enumerate(sh) if ln.startswith('step shadow_backfill '))
check('refresh_daily.sh: одна строка `step lk_thumbs … --nochnoj` с timeout, между rooms_cutout и shadow_backfill; --publish в ночи нет',
      len(st) == 1 and i_rc < st[0] < i_sb and 'timeout' in sh[st[0]] and '--nochnoj' in sh[st[0]] and '--tick' not in sh[st[0]]
      and not any('lk_thumbs' in ln and '--publish' in ln and not ln.lstrip().startswith('#') for ln in sh), str(st))

print('FAIL: ' + ', '.join(fails) if fails else 'ВСЁ ЗЕЛЁНОЕ')
sys.exit(1 if fails else 0)
