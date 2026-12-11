"""ВОРОТА «НЕСКОЛЬКО ФОТО» (T-20261211-vorota-mv; слово владельца TG 5377: «если есть несколько фото, обязан брать несколько фото» — жёстко кодом).

  1) ракурсы товара: пригодные и причина отказа по каждому остальному (прямоугольник-интерьер, нет чистой вырезки, касается рамки, вердикт глазом, повтор угла);
  2) ворота: 2 ракурса и одно фото → отказ (артикул и список фото); 2 и 2 → идёт; 1 → идёт; нет данных → отказ «ракурсы не проверены»;
  3) обход — только АРТИКУЛ=причина: с причиной → идёт и записан; без причины → отказ;
  4) драйвер `trellis_trial.run`: отказ ДО группы и денег (в итоге ворота — отчёт «есть/взято/почему»);
  5) настройка боевая (`rules/views-gate.json`) читается, вердикты а3 лежат, отключателя нет.

    python tools/scout/tests/test_views_gate.py     (без сети, БД и платного; папка foto75 — своя, во временной папке)"""
import contextlib
import io
import json
import os
import sys
import tempfile
import types

os.environ['NO_3D_DB'] = '0'
HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.normpath(os.path.join(HERE, '..'))
for p in (SCOUT, os.path.join(SCOUT, 'salad'), os.path.join(SCOUT, 'salad', 'trellis')):
    sys.path.insert(0, p)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_views_gate')
import views_gate as VG  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


try:
    from PIL import Image, ImageDraw
except ImportError:                                              # без PIL повтор угла не проверяем (код его тоже пропускает)
    Image = None

TMP = tempfile.mkdtemp(prefix='vg-')
F75 = os.path.join(TMP, 'foto75')


def png(path, shape='rect', size=(400, 300)):
    """Вырезка-заглушка: предмет на прозрачном фоне (rect — прямоугольник, tall — высокий, wide — широкий)."""
    if Image is None:
        open(path, 'wb').write(b'x')
        return
    im = Image.new('RGBA', size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    box = {'rect': (60, 60, 340, 240), 'tall': (150, 10, 250, 290), 'wide': (10, 110, 390, 190)}[shape]
    d.rectangle(box, fill=(200, 50, 50, 255))
    im.save(path)


def make_product(key, files, v1plus, shapes=None):
    """files: [(имя, rect_no_cutout)], v1plus: {имя: tier} — какие кадры прошли правило альфы."""
    os.makedirs(os.path.join(F75, key), exist_ok=True)
    for i, (n, _r) in enumerate(files):
        png(os.path.join(F75, key, n), (shapes or {}).get(n, 'rect' if i == 0 else 'tall'))
    return ({'id': key.replace('_', ':', 1), 'files': [{'file': n, 'size': [400, 300], 'fill_bbox': 0.8, 'rect_no_cutout': r} for n, r in files]},
            {'id': key.replace('_', ':', 1), 'v1plus_cutouts': [{'view': n, 'tier': t} for n, t in v1plus.items()]})


A, B, C, D, E = '112923_1000000000000000001', '112923_1000000000000000002', '112923_1000000000000000003', '112923_1000000000000000004', '112923_1000000000000000005'
idx, v1 = [], []
for key, files, vp, sh in (
        (A, [('v0.png', False), ('v1.png', False)], {'v1.png': 'whole'}, None),                                   # 2 разных ракурса
        (B, [('v0.png', False)], {}, None),                                                                          # один кадр
        (C, [('v0.png', False), ('v1.png', True), ('v2.png', False), ('v3.png', False)], {'v2.png': 'touches_frame', 'v3.png': 'whole'}, None),   # интерьер, касается рамки, годный
        (D, [('v0.png', False), ('v1.png', False)], {'v1.png': 'whole'}, {'v1.png': 'rect'}),                        # второй кадр — тот же угол (силуэт совпал)
        (E, [('v0.png', False), ('v1.png', False)], {'v1.png': 'whole'}, None)):                                    # вердикт глазом: открытые дверцы
    i_, v_ = make_product(key, files, vp, sh)
    idx.append(i_)
    v1.append(v_)
json.dump(idx, open(os.path.join(F75, 'index.json'), 'w'))
json.dump({'rule': 'тест', 'products': v1}, open(os.path.join(F75, 'v1plus-vyrezki.json'), 'w'))
RULES = {'foto75_dir': F75, 'min_usable': 2, 'same_angle_iou': 0.97, 'mcp_shops': ['112923'],
         'verdicts': {E: {'extra_rejected': 'открытые дверцы (глазом)'}}}
json.dump(RULES, open(os.path.join(TMP, 'rules.json'), 'w'))
os.environ['VIEWS_GATE_RULES'] = os.path.join(TMP, 'rules.json')


def sku(key):
    return key.replace('_', ':', 1)


def row(n=1):
    d = {'input_png_sha256': 'x', 'role': 'диван', 'image_url': 'https://x/1.jpg'}
    if n > 1:
        d['photos'] = [f'p{i}.png' for i in range(n)]
    return d


def chk(skus_rows, bypass=None):
    lines = []
    errs, rep = VG.check_launch(list(skus_rows), skus_rows, bypass, say=lines.append)
    return errs, rep, lines


print('[1] ракурсы товара')
pv = VG.product_views(sku(A))
ok('два разных ракурса — оба пригодны', [u['view'] for u in pv['usable']] == ['v0.png', 'v1.png'] and not pv['rejected'], pv)
pv = VG.product_views(sku(C))
reasons = {x['view']: x['reason'] for x in pv['rejected']}
ok('интерьер (прямоугольник) — отвергнут с причиной', 'нет вырезки' in reasons.get('v1.png', ''), reasons)
ok('предмет обрезан рамкой (касается) — отвергнут с причиной', 'касается рамки' in reasons.get('v2.png', ''), reasons)
ok('чистая вырезка v3 — пригодна', [u['view'] for u in pv['usable']] == ['v0.png', 'v3.png'], pv)
pv = VG.product_views(sku(E))
ok('вердикт глазом (открытые дверцы) — второй кадр не ракурс, причина записана', pv['usable'] and len(pv['usable']) == 1 and 'открытые дверцы' in pv['rejected'][0]['reason'], pv)
if Image is not None:
    pv = VG.product_views(sku(D))
    ok('тот же угол (силуэт совпал) — не ракурс, причина «повтор»', len(pv['usable']) == 1 and 'повтор' in pv['rejected'][0]['reason'], pv)
pv = VG.product_views('112923:999999')
ok('divan.ru вне foto75 — данных нет (known=False)', not pv['known'] and 'не проверены' in pv['note'], pv)
pv = VG.product_views('555:77', row())
ok('чужой магазин — карточка единственное фото, данные известны', pv['known'] and len(pv['usable']) == 1, pv)

print('[2] ворота')
errs, rep, lines = chk({sku(A): row(1)})
ok('2 ракурса и в задании одно фото → ОТКАЗ, в тексте артикул и список фото', len(errs) == 1 and sku(A) in errs[0] and 'v0.png' in errs[0] and 'v1.png' in errs[0], errs)
ok('отчёт: есть 2, взято 1, вердикт refused', rep[0]['available'] == 2 and rep[0]['taken'] == 1 and rep[0]['verdict'] == 'refused', rep)
errs, rep, _ = chk({sku(A): row(2)})
ok('2 ракурса и 2 фото в задании → идёт', not errs and rep[0]['verdict'] == 'ok' and rep[0]['taken'] == 2, (errs, rep))
errs, rep, _ = chk({sku(B): row(1)})
ok('1 пригодный ракурс и 1 фото → идёт', not errs and rep[0]['available'] == 1, (errs, rep))
errs, rep, _ = chk({sku(E): row(1)})
ok('второй кадр забракован (дверцы) → пригодный один → одно фото идёт', not errs, errs)
errs, rep, _ = chk({'112923:999999': row(1)})
ok('нет данных о ракурсах → ОТКАЗ «ракурсы не проверены» (не молча)', len(errs) == 1 and 'ракурсы не проверены' in errs[0] and rep[0]['verdict'] == 'unchecked', errs)
errs, rep, lines = chk({sku(B): row(1), sku(A): row(1)})
ok('журнал: по каждому товару «есть N, взято K»', any(f'ракурсы {sku(B)}: есть 1, взято 1' in x for x in lines) and any(f'ракурсы {sku(A)}: есть 2, взято 1' in x for x in lines), lines)

print('[3] обход — только явно, с причиной')
errs, rep, lines = chk({sku(A): row(1)}, [f'{sku(A)}=несколько фото вышло хуже, кадр v1 — с дверцей'])
ok('обход с причиной → идёт; причина в отчёте и в журнале', not errs and rep[0]['verdict'] == 'bypass' and 'вышло хуже' in rep[0]['reason'] and any('ОБХОД' in x and 'вышло хуже' in x for x in lines), (errs, rep, lines))
errs, rep, _ = chk({sku(A): row(1)}, [f'{sku(A)}='])
ok('обход без причины → отказ', len(errs) >= 1, errs)
errs, rep, _ = chk({sku(A): row(1)}, [sku(A)])
ok('обход без «=» и причины → отказ', len(errs) >= 1, errs)
errs, rep, _ = chk({sku(A): row(1)}, [f'{sku(B)}=причина про другой артикул'])
ok('обход другого артикула не пускает этот', any(sku(A) in e for e in errs), errs)
errs, rep, _ = chk({'112923:999999': row(1)}, ['112923:999999=ракурсы у магазина не отдаются, проверил руками'])
ok('«ракурсы не проверены» тоже снимается только обходом с причиной', not errs and rep[0]['verdict'] == 'bypass', (errs, rep))

print('[4] драйвер trellis_trial.run — отказ до группы и денег')
import trellis_trial as T  # noqa: E402


class Boom(Exception):
    pass


class NoTouch:
    """Группы Salad / остановка: любое обращение = ворота не остановили (до денег дойти не должны)."""
    def __getattr__(self, n):
        raise Boom(n)


def drive(skus_rows, bypass=None):
    d = tempfile.mkdtemp(prefix='vgd-', dir=TMP)
    inp = {}
    for s, r in skus_rows.items():
        p = T.CORIGIN.placeholder_png(T.CORIGIN.example())
        open(os.path.join(d, s.replace(':', '_') + '.rgba.png'), 'wb').write(p)
        inp[s] = {**r, 'input_png_sha256': __import__('hashlib').sha256(p).hexdigest(), 'origin': T.CORIGIN.example()}
    json.dump(inp, open(os.path.join(d, 'inputs.json'), 'w'))
    a = types.SimpleNamespace(donor='x', set=None, model='trellis2', image='ghcr.io/x/y:t', inputs=d, skus=list(skus_rows), plan='1024:1', seed=42, decimation=500000, texture=2048,
                              tier='low', cap=3.0, max_min=90, suffix='vg', out=os.path.join(d, 'out'), apply=True, stop_only=False, views_bypass=bypass or [])
    buf = io.StringIO()
    res = {}
    with contextlib.redirect_stdout(buf):
        try:
            rc = T.run(a, NoTouch(), NoTouch(), result=res)
        except Boom:
            rc = 'дошло до Salad'
        except Exception as e:  # noqa: BLE001
            rc = f'после ворот: {type(e).__name__}'
    return rc, buf.getvalue(), res


rc, out, res = drive({sku(A): row(1)})
ok('2 ракурса, одно фото → код 2, «ворота», артикул и фото в строке; группы нет', rc == 2 and 'ворота «несколько фото»' in out and sku(A) in out and 'v1.png' in out, (rc, out[-400:]))
ok('в итог прогона ложится отчёт ворот', res.get('views') and res['views'][0]['verdict'] == 'refused', res)
rc, out, res = drive({sku('112923_999999'.replace('_', ':', 1).replace(':', '_')): row(1)} if False else {'112923:999999': row(1)})
ok('нет данных о ракурсах → код 2 «ракурсы не проверены»', rc == 2 and 'ракурсы не проверены' in out, (rc, out[-300:]))
rc, out, res = drive({sku(A): row(1)}, [f'{sku(A)}=кадр v1 хуже: дверца открыта, проверил глазом'])
ok('обход с причиной → ворота пройдены, причина в журнале', rc != 2 and 'ОБХОД' in out and 'дверца открыта' in out and res['views'][0]['verdict'] == 'bypass', (rc, out[-300:]))
rc, out, res = drive({sku(A): row(2)})
ok('2 и 2 → ворота пройдены', rc != 2 and 'ворота «несколько фото»' not in out, (rc, out[-300:]))
rc, out, res = drive({sku(B): row(1)})
ok('один ракурс → ворота пройдены', rc != 2 and 'ворота «несколько фото»' not in out, (rc, out[-300:]))
rc, out, res = drive({sku(A): row(1)}, [f'{sku(A)}='])
ok('обход без причины → код 2', rc == 2, (rc, out[-300:]))

print('[5] боевая настройка')
os.environ.pop('VIEWS_GATE_RULES')
R = VG.rules()
ok('rules/views-gate.json читается, порог 2', R['min_usable'] == 2 and 'verdicts' in R)
ok('вердикты а3 (19 «двухфотных» без новых ракурсов) лежат, три годных (011458, 922245, 559221) не перечислены', len(R['verdicts']) == 20 and not any(k.endswith(x) for k in R['verdicts'] for x in ('011458', '922245', '559221')), len(R['verdicts']))
src = open(os.path.join(SCOUT, 'views_gate.py'), encoding='utf-8').read()
ok('отключателя нет (ни env, ни ключа настройки)', 'enabled' not in src and 'VIEWS_GATE_OFF' not in src and 'enabled' not in json.dumps(R))
tt = open(os.path.join(SCOUT, 'salad', 'trellis', 'trellis_trial.py'), encoding='utf-8').read()
ok('trellis_trial зовёт ворота ДО создания группы', tt.index('VG.check_launch(') < tt.index("name = f'trial-{a.model}-{a.suffix}'"))

print('ИТОГО: ' + ('всё в норме' if not bad else f'провалов {bad}'))
sys.exit(1 if bad else 0)
