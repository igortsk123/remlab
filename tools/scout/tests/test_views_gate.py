"""ВОРОТА «НЕСКОЛЬКО ФОТО» (T-20261211-vorota-mv; слово владельца TG 5377: «если есть несколько фото, обязан брать несколько фото» — жёстко кодом;
переделано по приёмке 79).

  1) ракурсы товара: пригодные и причина отказа по каждому остальному (прямоугольник-интерьер, нет чистой вырезки, касается рамки, вердикт глазом, повтор угла);
  2) ворота считают фото по ФАЙЛУ входа (вырезка + приклеенный zip), как его читает воркер; поле `photos` в inputs.json ничего не открывает;
     2 ракурса и одно фото → отказ; 2 и 2 → идёт; 1 → идёт; нет данных → отказ; нет вердикта глазом при ≥2 ракурсах → отказ;
  3) обход — только АРТИКУЛ=причина; опечатка в артикуле — ошибка;
  3б) «заготовка для mv» — только явным ключом и только товару с ≥2 ракурсами; итоговой не считается: `final_gate` пускает форму, когда шаг mv прошёл или отказал с причиной;
  3в) старые входы (Hunyuan: ssh_run, mesh_queue, mesh_pilot — одно фото из БД): `gate_jobs`;
  4) драйвер `trellis_trial.run` на настоящем формате входа (как пишет make_inputs): отказ ДО группы и денег;
  5) боевая настройка: вердикты, отключателя нет, данные не в папке, которую унесёт архиватор.

    python tools/scout/tests/test_views_gate.py     (без сети, БД и платного; папка foto75 — своя, во временной папке, в конце убирается)"""
import atexit
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import zipfile

os.environ['NO_3D_DB'] = '0'
HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.normpath(os.path.join(HERE, '..'))
REPO = os.path.normpath(os.path.join(SCOUT, '..', '..'))
for p in (SCOUT, os.path.join(SCOUT, 'salad'), os.path.join(SCOUT, 'salad', 'trellis'), os.path.join(REPO, 'tools', 'ops')):
    sys.path.insert(0, p)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_views_gate')
import views_gate as VG  # noqa: E402
import trellis_trial as T  # noqa: E402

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
atexit.register(shutil.rmtree, TMP, ignore_errors=True)         # квота /tmp на pakardev: за собой убираем
F75 = os.path.join(TMP, 'foto75')


def png(path, shape='rect', size=(400, 300)):
    """Вырезка-заглушка: предмет на прозрачном фоне (rect — прямоугольник, tall — высокий, wide — широкий)."""
    if Image is None:
        open(path, 'wb').write(b'x')
        return
    im = Image.new('RGBA', size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    box = {'cut': (60, 60, 340, 240), 'rect': (60, 60, 340, 240), 'tall': (150, 10, 250, 290), 'wide': (10, 110, 390, 190)}[shape]
    d.rectangle(box, fill=(200, 50, 50, 255))
    if shape == 'cut':                                   # товар-коробка со снятым фоном: прозрачный скос в углу рамки (≈2 % рамки)
        d.polygon([(60, 240), (60, 200), (110, 240)], fill=(0, 0, 0, 0))
    im.save(path)


def make_product(key, files, v1plus, shapes=None):
    """files: [(имя, rect_no_cutout)], v1plus: {имя: tier} — какие кадры прошли правило альфы."""
    os.makedirs(os.path.join(F75, key), exist_ok=True)
    for i, (n, _r) in enumerate(files):
        png(os.path.join(F75, key, n), (shapes or {}).get(n, 'rect' if i == 0 else 'tall'))
    return ({'id': key.replace('_', ':', 1), 'files': [{'file': n, 'size': [400, 300], 'fill_bbox': 0.8, 'rect_no_cutout': r} for n, r in files]},
            {'id': key.replace('_', ':', 1), 'v1plus_cutouts': [{'view': n, 'tier': t} for n, t in v1plus.items()]})


A, B, C, D, E, F, G, H, I = ('112923_100000000000000000' + str(i) for i in range(1, 10))
idx, v1 = [], []
for key, files, vp, sh in (
        (A, [('v0.png', False), ('v1.png', False)], {'v1.png': 'whole'}, None),                                   # 2 разных ракурса, вердикт глазом «seen»
        (B, [('v0.png', False)], {}, None),                                                                          # один кадр
        (C, [('v0.png', False), ('v1.png', True), ('v2.png', False), ('v3.png', False)], {'v2.png': 'touches_frame', 'v3.png': 'whole'}, None),   # интерьер, касается рамки, годный
        (D, [('v0.png', False), ('v1.png', False)], {'v1.png': 'whole'}, {'v1.png': 'rect'}),                        # второй кадр — тот же угол (силуэт совпал)
        (E, [('v0.png', False), ('v1.png', False)], {'v1.png': 'whole'}, None),                                    # вердикт глазом: открытые дверцы
        (F, [('v0.png', False), ('v1.png', False)], {'v1.png': 'whole'}, None),                                    # 2 ракурса, вердикта глазом НЕТ
        (G, [('v0.png', True), ('v1.png', True), ('v2.png', False)], {'v2.png': 'whole'}, None),                      # v0 «нет вырезки» ошибочно (студийное фото) + accept; v1 интерьер; v2 с reject
        (I, [('v0.png', True), ('v1.png', True)], {}, {'v0.png': 'cut', 'v1.png': 'cut'}),                              # снятый фон: прощается только v0
        (H, [('v0.png', True), ('v1.png', True)], {}, None)):                                                         # то же без вердикта accept — автомат отвергает
    i_, v_ = make_product(key, files, vp, sh)
    idx.append(i_)
    v1.append(v_)
json.dump(idx, open(os.path.join(F75, 'index.json'), 'w'))
json.dump({'rule': 'тест', 'products': v1}, open(os.path.join(F75, 'v1plus-vyrezki.json'), 'w'))
RULES = {'v0_fill_max': 0.995, 'foto75_dir': F75, 'min_usable': 2, 'paint_models': ['mvadapter-i2tex', 'mvpainter', 'supratex'], 'same_angle_iou': 0.97, 'mcp_shops': ['112923'],
         'verdicts': {E: {'extra_rejected': 'открытые дверцы (глазом)'}, A: {'seen': 'тест: годен'}, C: {'seen': 'тест: годен'},
                      G: {'seen': 'тест: годен v0', 'accept': {'v0.png': 'тест: студийное фото на однотонном фоне, годно глазом', 'v2.png': 'тест: годен'},
                          'reject': {'v2.png': 'тест: открыта дверца'}}}}
json.dump(RULES, open(os.path.join(TMP, 'rules.json'), 'w'))
os.environ['VIEWS_GATE_RULES'] = os.path.join(TMP, 'rules.json')


def sku(key):
    return key.replace('_', ':', 1)


# ── вход формы — в формате make_inputs.py: PNG `<товар>.rgba.png` с меткой происхождения + строка inputs.json (role, name, image_url, input_png_sha256, origin, …) ──
def put_input(d, s, n, same=False):
    """Файл входа так, как его кладёт конвейер: одна вырезка; для n≥2 — вырезка с приклеенным zip (transforms.json + виды), как у build_mv.
    same=True — все «виды» одинаковые (копии одного кадра)."""
    data = T.CORIGIN.placeholder_png(T.CORIGIN.example())
    if n >= 2:
        frames = [{'file_path': f'view{i}.png', 'name': f'view{i}', 'transform_matrix': [[1, 0, 0, 0]] * 4} for i in range(n)]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('transforms.json', json.dumps({'camera_angle_x': 0.5, 'frames': frames}))
            for f in frames:
                z.writestr(f['file_path'], b'x' if same else f'вид {f["name"]}'.encode())
        data += buf.getvalue()
    open(os.path.join(d, s.replace(':', '_') + '.rgba.png'), 'wb').write(data)
    return {'role': 'диван', 'name': 'тест', 'hard': False, 'image_url': 'https://x/1.jpg', 'input_png_sha256': hashlib.sha256(data).hexdigest(),
            'size': [10, 10], 'origin': T.CORIGIN.example(), 'mask': {'verdict': 'ok'}}


def mk_inputs(photos, decl=None):
    """photos: {артикул: сколько видов реально в файле входа}; decl — «декларация» `photos` в inputs.json (ничего не должна открывать)."""
    d = tempfile.mkdtemp(prefix='vgd-', dir=TMP)
    inp = {}
    for s, n in photos.items():
        inp[s] = put_input(d, s, n)
        if decl:
            inp[s]['photos'] = [f'p{i}.png' for i in range(decl)]
    json.dump(inp, open(os.path.join(d, 'inputs.json'), 'w'))
    return d, inp


def chk(photos, bypass=None, prep=None, decl=None):
    d, inp = mk_inputs(photos, decl)
    lines = []
    errs, rep = VG.check_launch(list(photos), inp, bypass, say=lines.append, inputs_dir=d, prep_items=prep)
    return errs, rep, lines


print('[1] ракурсы товара')
pv = VG.product_views(sku(A))
ok('два разных ракурса — оба пригодны, вердикт глазом есть', [u['view'] for u in pv['usable']] == ['v0.png', 'v1.png'] and not pv['rejected'] and pv['eye'], pv)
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
pv = VG.product_views(sku(H))
ok('TG 5604: v0 divan.ru пригоден всегда, даже «прямоугольный кадр» без вердикта; v1 с интерьером — нет', [u['view'] for u in pv['usable']] == ['v0.png'] and any('нет вырезки' in x['reason'] for x in pv['rejected'] if x['view'] == 'v1.png'), pv)
pv = VG.product_views(sku(G))
reasons = {x['view']: x['reason'] for x in pv['rejected']}
ok('TG 5604: v1+ глазом не добавляются — пригоден только v0', [u['view'] for u in pv['usable']] == ['v0.png'], pv)
ok('accept не снимает интерьер без вердикта: v1 отвергнут автоматом', 'нет вырезки' in reasons.get('v1.png', ''), reasons)
ok('accept не отменяет явный reject глазом: v2 отвергнут (открытая дверца)', 'открыта дверца' in reasons.get('v2.png', ''), reasons)
pv = VG.product_views('112923:999999')
ok('divan.ru вне foto75 — данных нет (known=False)', not pv['known'] and 'не проверены' in pv['note'], pv)
pv = VG.product_views('555:77', {'image_url': 'https://x/1.jpg'})
ok('чужой магазин — карточка единственное фото, данные известны', pv['known'] and len(pv['usable']) == 1, pv)

print('[2] ворота: фото считаются по файлу входа')
ok('файл с приклеенным zip на 3 вида → взято 3; одиночная вырезка → 1; нет файла → 0',
   VG.job_photos('s:1', mk_inputs({'s:1': 3})[0])[0] == 3 and VG.job_photos('s:1', mk_inputs({'s:1': 1})[0])[0] == 1 and VG.job_photos('s:2', mk_inputs({'s:1': 1})[0])[0] == 0)
_d = tempfile.mkdtemp(prefix='vgs-', dir=TMP)
put_input(_d, 's:9', 3, same=True)
ok('приёмка 83 (P3): zip из трёх копий одного кадра → один вид (по sha), не три', VG.job_photos('s:9', _d)[0] == 1, VG.job_photos('s:9', _d))
errs, rep, lines = chk({sku(A): 1})
ok('2 ракурса и одно фото в файле → ОТКАЗ, в тексте артикул, список фото и подсказка про заготовку', len(errs) == 1 and sku(A) in errs[0] and 'v0.png' in errs[0] and 'v1.png' in errs[0] and 'zagotovka-mv' in errs[0], errs)
ok('отчёт: есть 2, взято 1, вердикт refused', rep[0]['available'] == 2 and rep[0]['taken'] == 1 and rep[0]['verdict'] == 'refused', rep)
errs, rep, _ = chk({sku(A): 2})
ok('2 ракурса и 2 вида в файле → идёт', not errs and rep[0]['verdict'] == 'ok' and rep[0]['taken'] == 2, (errs, rep))
errs, rep, _ = chk({sku(A): 1}, decl=2)
ok('приёмка 79: «photos: [2 шт]» в inputs.json при одном фото в файле — НЕ открывает ворота', len(errs) == 1 and rep[0]['verdict'] == 'refused' and rep[0]['taken'] == 1, (errs, rep))
errs, rep, _ = chk({sku(B): 1})
ok('1 пригодный ракурс и 1 фото → идёт', not errs and rep[0]['available'] == 1, (errs, rep))
errs, rep, _ = chk({sku(E): 1})
ok('второй кадр забракован (дверцы) → пригодный один → одно фото идёт', not errs, errs)
errs, rep, _ = chk({'112923:999999': 1})
ok('нет данных о ракурсах → ОТКАЗ «ракурсы не проверены» (не молча)', len(errs) == 1 and 'ракурсы не проверены' in errs[0] and rep[0]['verdict'] == 'unchecked', errs)
errs, rep, lines = chk({sku(B): 1, sku(A): 1})
ok('журнал: по каждому товару «есть N, взято K»', any(f'ракурсы {sku(B)}: есть 1, взято 1' in x for x in lines) and any(f'ракурсы {sku(A)}: есть 2, взято 1' in x for x in lines), lines)
errs, rep, _ = chk({sku(F): 2})
ok('приёмка 79 (P2): ≥2 пригодных ракурса и записи глазом нет → ОТКАЗ «не проверены глазом», даже при 2 фото', len(errs) == 1 and 'не проверены глазом' in errs[0] and rep[0]['verdict'] == 'refused', errs)
d_, inp_ = mk_inputs({sku(A): 1})
os.remove(os.path.join(d_, sku(A).replace(':', '_') + '.rgba.png'))
errs, rep = VG.check_launch([sku(A)], inp_, None, say=lambda m: None, inputs_dir=d_)
ok('нет файла входа → ОТКАЗ «в задании нет фото»', len(errs) == 1 and 'нет фото' in errs[0], errs)

print('[3] обход — только явно, с причиной')
errs, rep, lines = chk({sku(A): 1}, [f'{sku(A)}=несколько фото вышло хуже, кадр v1 — с дверцей'])
ok('обход с причиной → идёт; причина в отчёте и в журнале', not errs and rep[0]['verdict'] == 'bypass' and 'вышло хуже' in rep[0]['reason'] and any('ОБХОД' in x and 'вышло хуже' in x for x in lines), (errs, rep, lines))
errs, rep, _ = chk({sku(A): 1}, [f'{sku(A)}='])
ok('обход без причины → отказ', len(errs) >= 1, errs)
errs, rep, _ = chk({sku(A): 1}, [sku(A)])
ok('обход без «=» и причины → отказ', len(errs) >= 1, errs)
errs, rep, _ = chk({sku(A): 1}, [f'{sku(B)}=причина про другой артикул'])
ok('обход другого артикула не пускает этот и сам ошибка (артикула нет в запуске)', any(sku(A) in e for e in errs) and any('нет в запуске' in e for e in errs), errs)
errs, rep, _ = chk({'112923:999999': 1}, ['112923:999999=ракурсы у магазина не отдаются, проверил руками'])
ok('«ракурсы не проверены» тоже снимается только обходом с причиной', not errs and rep[0]['verdict'] == 'bypass', (errs, rep))
errs, rep, _ = chk({sku(F): 2}, [f'{sku(F)}=глазом смотрел сам, кадры годны'])
ok('«не проверены глазом» снимается обходом с причиной', not errs and rep[0]['verdict'] == 'bypass', (errs, rep))

print('[3б] заготовка для mv и итоговая форма')
errs, rep, lines = chk({sku(A): 1}, prep=[sku(A)])
ok('ключ «заготовка для mv» → одно фото идёт, но не итоговая: verdict zagotovka_mv, final=False, строка в журнале', not errs and rep[0]['verdict'] == 'zagotovka_mv' and rep[0]['final'] is False and any('ЗАГОТОВКА' in x for x in lines), (errs, rep, lines))
errs, rep, _ = chk({sku(A): 1, sku(C): 1}, prep=[sku(A)])
ok('заготовка названа только для одного: второй многоракурсный всё равно отказан', len(errs) == 1 and sku(C) in errs[0], errs)
errs, rep, _ = chk({sku(B): 1}, prep=[sku(B)])
ok('заготовка товару с одним ракурсом (в очереди mv не стоит) → ошибка', len(errs) == 1 and 'не нужна' in errs[0], errs)
errs, rep, _ = chk({sku(A): 1}, prep=[sku(B)])
ok('заготовка артикула, которого нет в запуске → ошибка, и этот не пущен', any('нет в запуске' in e for e in errs) and any(sku(A) in e and 'одно фото' in e for e in errs), errs)
errs, rep, _ = chk({sku(F): 1}, prep=[sku(F)])
ok('заготовка не обходит «не проверены глазом»', len(errs) == 1 and 'глазом' in errs[0], errs)
R_ = VG.rules()
MV_OK, MV_NO = {'статус': 'ok', 'причина': ''}, {'статус': 'отказ', 'причина': 'ракурсов с надёжной позой 1 (нужно ≥2)'}
ok('final_gate: шаг mv не запускался (None) → форму по одному фото НЕ принимать', VG.final_gate(sku(A), None, r=R_)[0] is False)
ok('final_gate: шаг mv «ошибка» → не принимать', VG.final_gate(sku(A), {'статус': 'ошибка', 'причина': 'сбой сети'}, r=R_)[0] is False)
ok('final_gate: шаг mv прошёл (ok) → можно', VG.final_gate(sku(A), MV_OK, r=R_)[0] is True)
ok('final_gate: шаг mv отказал С причиной → можно, причина в тексте', VG.final_gate(sku(A), MV_NO, r=R_)[0] is True and 'надёжной позой' in VG.final_gate(sku(A), MV_NO, r=R_)[1])
ok('final_gate: отказ без причины → нельзя', VG.final_gate(sku(A), {'статус': 'отказ', 'причина': ''}, r=R_)[0] is False)
ok('final_gate: один пригодный ракурс → можно без mv', VG.final_gate(sku(B), None, {'image_url': 'x'}, r=R_)[0] is True)
ok('final_gate: данных нет / вердикта глазом нет → нельзя', VG.final_gate('112923:999999', MV_OK, r=R_)[0] is False and VG.final_gate(sku(F), MV_OK, r=R_)[0] is False)

print('[3в] старые входы (Hunyuan: ssh_run, mesh_queue, mesh_pilot) — одно фото из БД')
lines = []
items = [{'sku': sku(A)}, {'sku': sku(B)}, {'sku': '112923:999999'}, {'sku': '555:77'}]
kept = VG.gate_jobs(items, lambda j: j['sku'], say=lines.append, who=' (тест)')
ok('многоракурсный и «нет данных» не пущены, по строке на каждого; один ракурс и чужой магазин идут', [j['sku'] for j in kept] == [sku(B), '555:77'] and sum('НЕ ПУСКАЮ' in x for x in lines) == 2, (kept, lines))
os.environ['VIEWS_BYPASS'] = f'{sku(A)}=Hunyuan по одному фото, решение директора'
kept = VG.gate_jobs(items, lambda j: j['sku'], say=lines.append)
ok('обход VIEWS_BYPASS с причиной пускает ровно названный артикул', [j['sku'] for j in kept] == [sku(A), sku(B), '555:77'], kept)
lines2 = []
os.environ['VIEWS_BYPASS'] = f'{sku(A)}=Hunyuan по одному фото, решение директора'
VG.gate_jobs(items, lambda j: j['sku'], say=lines2.append, who=' (тест)')
ok('приёмка 83 (P2-б): каждый обход — строка «ОБХОД: артикул — причина»', any(x.startswith('ОБХОД') and sku(A) in x and 'решение директора' in x for x in lines2), lines2)
os.environ['VIEWS_BYPASS'] = sku(A)
kept = VG.gate_jobs(items, lambda j: j['sku'], say=lines.append)
ok('VIEWS_BYPASS без причины не пускает', sku(A) not in [j['sku'] for j in kept], kept)
os.environ.pop('VIEWS_BYPASS')
for fn in ('salad/ssh_run.py', 'mesh_queue.py', 'mesh_pilot.py'):
    ok(f'{fn} зовёт ворота', 'gate_jobs(' in open(os.path.join(SCOUT, fn), encoding='utf-8').read())

print('[4] драйвер trellis_trial.run — отказ до группы и денег (вход в формате make_inputs)')


class Boom(Exception):
    pass


class NoTouch:
    """Группы Salad / остановка: любое обращение = ворота не остановили (до денег дойти не должны)."""
    def __getattr__(self, n):
        raise Boom(n)


def drive(photos, bypass=None, prep=None, decl=None, model='trellis2'):
    d, inp = mk_inputs(photos, decl)
    a = types.SimpleNamespace(donor='x', set=None, model=model, image='ghcr.io/x/y:t', inputs=d, skus=list(photos), plan='1024:1', seed=42, decimation=500000, texture=2048,
                              tier='low', cap=3.0, max_min=90, suffix='vg', out=os.path.join(d, 'out'), apply=True, stop_only=False, views_bypass=bypass or [], zagotovka_mv=prep or [])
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


rc, out, res = drive({sku(A): 1})
ok('2 ракурса, одно фото → код 2, «ворота», артикул и фото в строке; группы нет', rc == 2 and 'ворота «несколько фото»' in out and sku(A) in out and 'v1.png' in out, (rc, out[-400:]))
ok('в итог прогона ложится отчёт ворот', res.get('views') and res['views'][0]['verdict'] == 'refused', res)
rc, out, res = drive({sku(A): 1}, decl=2)
ok('inputs.json с «photos» из двух, а в файле одно → код 2 (декларация не открывает)', rc == 2 and 'ворота «несколько фото»' in out, (rc, out[-300:]))
rc, out, res = drive({'112923:999999': 1})
ok('нет данных о ракурсах → код 2 «ракурсы не проверены»', rc == 2 and 'ракурсы не проверены' in out, (rc, out[-300:]))
rc, out, res = drive({sku(A): 1}, [f'{sku(A)}=кадр v1 хуже: дверца открыта, проверил глазом'])
ok('обход с причиной → ворота пройдены, причина в журнале', rc != 2 and 'ОБХОД' in out and 'дверца открыта' in out and res['views'][0]['verdict'] == 'bypass', (rc, out[-300:]))
rc, out, res = drive({sku(A): 1}, prep=[sku(A)])
ok('заготовка для mv → ворота пройдены, в журнале «ЗАГОТОВКА … итоговой НЕ считается»', rc != 2 and 'ЗАГОТОВКА для mv' in out and 'итоговой НЕ считается' in out, (rc, out[-400:]))
rc, out, res = drive({sku(A): 2})
ok('2 и 2 (вырезка + zip на два вида) → ворота пройдены', rc != 2 and 'ворота «несколько фото»' not in out, (rc, out[-300:]))
rc, out, res = drive({sku(B): 1})
ok('один ракурс → ворота пройдены', rc != 2 and 'ворота «несколько фото»' not in out, (rc, out[-300:]))
rc, out, res = drive({sku(A): 1}, [f'{sku(A)}='])
ok('обход без причины → код 2', rc == 2, (rc, out[-300:]))
for m in ('trellis2', 'pixal3d', 'pixal3d-tex', 'localmesh', 'hunyuan21'):
    rc, out, res = drive({sku(A): 1}, model=m)
    ok(f'приёмка 83 (P1-б): модель формы {m} — ворота отказывают (2 ракурса, одно фото)', rc == 2 and 'ворота «несколько фото»' in out, (rc, out[-200:]))
for m in ('mvpainter', 'supratex', 'mvadapter-i2tex'):
    rc, out, res = drive({sku(A): 1}, model=m)
    ok(f'приёмка 83 (P1-б): покраска {m} ворот не проходит — то же фото идёт дальше', 'ОТКАЗ: ворота' not in out and 'не для модели' in out and res.get('views') == [], (rc, out[-200:]))
_choices = __import__('re').search(r"'--model'.*?choices=\[([^\]]*)\]", tt_src := open(os.path.join(SCOUT, 'salad', 'trellis', 'trellis_trial.py'), encoding='utf-8').read())
_models = {x.strip().strip("'") for x in _choices.group(1).split(',')}
_R = VG.rules(os.path.join(SCOUT, 'rules', 'views-gate.json'))      # боевой файл, не тестовый
ok('каждая модель trellis_trial названа ровно в одном списке views-gate.json (form_models или paint_models) — новую модель придётся отнести явно',
   _models == set(_R['form_models']) | set(_R['paint_models']) and not (set(_R['form_models']) & set(_R['paint_models'])), (_models, _R['form_models'], _R['paint_models']))

print('[4б] заготовка на странице: метка и сборщик')
_f = tempfile.mkdtemp(prefix='vgm-', dir=TMP)
ok('папка без метки заготовки — можно ставить', VG.folder_blocked(_f, sku(A)) == '')
rc, out, res = drive({sku(A): 1}, prep=[sku(A)])
VG.write_marker(_f, [sku(A)], say=lambda m: None)
ok('метка заготовки есть, шага mv нет → страница ЗАПРЕЩЕНА', 'заготовка для mv' in VG.folder_blocked(_f, sku(A)), VG.folder_blocked(_f, sku(A)))
ok('метка есть для другого товара — этот не задет', VG.folder_blocked(_f, sku(B)) == '')
json.dump({'статус': 'ошибка', 'причина': 'сбой'}, open(os.path.join(_f, 'mv-step.json'), 'w'))
ok('шаг mv «ошибка» → всё ещё запрещено', VG.folder_blocked(_f, sku(A)) != '')
json.dump({sku(A): {'статус': 'отказ', 'причина': 'ракурсов с надёжной позой 1'}}, open(os.path.join(_f, 'mv-step.json'), 'w'))
ok('шаг mv отказал с причиной → можно', VG.folder_blocked(_f, sku(A)) == '')
json.dump({'статус': 'ok'}, open(os.path.join(_f, 'mv-step.json'), 'w'))
ok('шаг mv прошёл → можно', VG.folder_blocked(_f, sku(A)) == '')
ok('trellis_trial пишет метку заготовки рядом с результатом; сборщик страницы gallery_build её проверяет',
   'VG.write_marker(a.out' in tt_src and 'VG.folder_blocked(' in open(os.path.join(SCOUT, 'salad', 'gallery_build.py'), encoding='utf-8').read())

print('[5] боевая настройка и данные')
os.environ.pop('VIEWS_GATE_RULES')
R = VG.rules()
ok('порог «фон снят» у v0 — в боевых правилах', 0.99 < R.get('v0_fill_max', 0) < 1, R.get('v0_fill_max'))
if Image is not None:
    pv = VG.product_views(sku(I), None, RULES)
    ok('v0 со снятым фоном годен при rect_no_cutout; такой же v1 — нет', [u['view'] for u in pv['usable']] == ['v0.png'], str(pv['rejected']))
    pv = VG.product_views(sku(H), None, RULES)
    ok('TG 5604: сплошной прямоугольник v0 идёт на вход (фон срежет конвейер), такой же v1 — нет', [u['view'] for u in pv['usable']] == ['v0.png'], str(pv['rejected']))
    pv = VG.product_views(sku(H), None, dict(RULES, verdicts={VG.norm(sku(H)): {'reject': {'v0.png': 'тест: глазом против'}}}))
    ok('TG 5604: reject глазом главное фото divan.ru не убирает', [u['view'] for u in pv['usable']] == ['v0.png'], str(pv['rejected']))
    pv = VG.product_views(sku(H), None, dict(RULES, mcp_shops=[]))
    ok('не магазин MCP — прежний автомат: прямоугольный v0 отвергнут', not pv['usable'], str(pv['rejected']))
ok('rules/views-gate.json читается, порог 2', R['min_usable'] == 2 and 'verdicts' in R)
ok('вердикты глазом: 17 «двухфотных» без новых ракурсов (а3) + 29 с годными кадрами (seen: а3 3, директор 11.12 — 14 + 4 по листу 2, директор 12.12 — Неста 404411, кресло 567751 и по листу расхождений глаза: зеркало, 2 подушки, шкаф, директор 13.12 — 2 кровать/стул и шкаф с открытыми дверями) + 1 «не годен» (316319) = 47',
   len(R['verdicts']) == 47 and sum(1 for v in R['verdicts'].values() if 'seen' in v) == 29 and sum(1 for v in R['verdicts'].values() if 'extra_rejected' in v) == 17
   and sum(1 for v in R['verdicts'].values() if 'ne_goden' in v) == 1, len(R['verdicts']))
ok('директор router 12.12: accept записан для Несты 404411 (v0) и кресла 567751 (v0); открытые v2/v6/v7 Несты остались в reject',
   'v0.png' in R['verdicts']['112923_17216640032394404411'].get('accept', {}) and 'v0.png' in R['verdicts']['112923_5797944114757567751'].get('accept', {})
   and not set(R['verdicts']['112923_17216640032394404411'].get('accept', {})) & set(R['verdicts']['112923_17216640032394404411'].get('reject', {}))
   and {'v2.png', 'v6.png', 'v7.png'} <= set(R['verdicts']['112923_17216640032394404411'].get('reject', {})))
ok('общее правило (отражение ≠ нутро, однотонный фон ≠ интерьер) записано в паспорт ворот (P-034)', any('отражение' in x.get('правило', '') and 'однотонный фон' in x.get('правило', '') for x in R.get('defekty_pravila', [])))
ok('дефект правила «прямоугольный кадр — интерьер» записан в паспорт ворот (P-034)', any('rect_no_cutout' in x.get('defekt', '') for x in R.get('defekty_pravila', [])))
src = open(os.path.join(SCOUT, 'views_gate.py'), encoding='utf-8').read()
ok('отключателя нет (ни env, ни ключа настройки)', 'enabled' not in src and 'VIEWS_GATE_OFF' not in src and 'enabled' not in json.dumps(R))
ok('поле `photos` из inputs.json ворота не читают', "get('photos')" not in src and "['photos']" not in src)
tt = open(os.path.join(SCOUT, 'salad', 'trellis', 'trellis_trial.py'), encoding='utf-8').read()
ok('trellis_trial зовёт ворота ДО создания группы', tt.index('VG.check_launch(') < tt.index("name = f'trial-{a.model}-{a.suffix}'"))
# данные не в папке, которую унесёт архиватор: путь назван в отслеживаемом файле репозитория → logs_archive.repo_refs держит папку
fd = R['foto75_dir']
name = fd.split('remlab-logs/')[1].split('/')[0] if 'remlab-logs/' in fd else ''
ok('foto75_dir лежит под remlab-logs/<задача>/ — путь, который архиватор распознаёт', bool(name), fd)
try:
    import logs_archive as LA
    held = LA.repo_refs([name], REPO, [], ['tools'], broad=False) if name else set()
    ok(f'архиватор логов держит папку {name}: путь назван в репозитории (rules/views-gate.json) — её не унесут на HDD вместе с данными ворот', name in held, held)
except ImportError as e:
    ok('архиватор логов импортируется', False, e)
if os.path.isdir(os.path.expanduser(fd)):
    ok('данные ворот на месте: index.json и v1plus-vyrezki.json', all(os.path.isfile(os.path.join(os.path.expanduser(fd), f)) for f in ('index.json', 'v1plus-vyrezki.json')), fd)
else:
    print(f'  — данных ворот ({fd}) на этой машине нет (CI): проверка существования пропущена; ворота при этом отказывают «ракурсы не проверены», не молчат')

print('ИТОГО: ' + ('всё в норме' if not bad else f'провалов {bad}'))
sys.exit(1 if bad else 0)
