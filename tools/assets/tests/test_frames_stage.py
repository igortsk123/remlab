#!/usr/bin/env python3
"""Шаг «08-frames» (T-20261123-26/1): кадры страницы для ворот цвета этапа 9. Без ID товаров, чисел камеры/света в коде нет (читаются из рецептов).
1) правила и реестр согласованы (имя этапа, порядок, зависимости); 2) азимут и орбита; 3) весь шаг на подменах (свет/рендер) — успех и все отказы → «нет кадров» → uncertain;
4) настоящая съёмка Chromium + model-viewer на синтетическом ящике (нужны node, Playwright с Chromium и сеть для CDN; включается REMLAB_FRAMES_E2E=1, в CI включена).
Запуск: python tools/assets/tests/test_frames_stage.py      (numpy + Pillow; для п.4 ещё node/Playwright)"""
import json
import os
import re
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, '..')
SCOUT = os.path.join(HERE, '..', '..', 'scout')
sys.path.insert(0, ASSETS)
sys.path.insert(0, SCOUT)
sys.path.insert(0, os.path.join(SCOUT, 'tests'))
os.environ.setdefault('PAINT_STAGE_DIR', SCOUT)
import numpy as np  # noqa: E402
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_frames_stage')
import frame_gate as FG  # noqa: E402
import frames_stage as FS  # noqa: E402
import material_stage as MS  # noqa: E402
import paint_check as PC  # noqa: E402
import paint_run_all as RA  # noqa: E402
import paint_stage as PS  # noqa: E402
from PIL import Image  # noqa: E402

REC = MS.load_recipes()
FR, FGR = REC['frame_render'], REC['frame_gate']
FAIL = 0


def ok(cond, name):
    global FAIL
    print(('  ✓ ' if cond else '  ✗ ') + name)
    FAIL += 0 if cond else 1


# 1. правила и реестр шагов согласованы
RAR = RA.load_rules()
CR = PC.load_rules()
ok(FR['stage'] == CR['frame_gate']['stage'] == '08-frames' and RAR['stages']['08-frames']['produces'] == [FR['stage']], 'имя этапа одно: правила съёмки, ворота этапа 9, обвязка прогона')
order = RAR['order']
ok(order.index('08') < order.index('08-frames') < order.index('09'), 'порядок: 08 → 08-frames → 09')
ok(RAR['stages']['08-frames']['needs'] == ['08-material'] and '08-frames' not in RAR['stages']['09'].get('needs', []), 'нужен 08-material; этап 9 от съёмки НЕ зависит (сбой съёмки его не блокирует)')
st = RAR['stages']['08-frames']['steps'][0]
ok(st['heavy']['cores'] == 2 and st['heavy']['min_gb'] <= 1 and 'frames_stage.py' in ' '.join(st['argv']), 'шаг под heavy-slot: 2 ядра, ≤1 ГБ')
ok(set(FR['sources']) == {'now', 'mat'} and FR['sources']['now'].startswith('07-fill/') and FR['sources']['mat'].startswith('08-material/'), 'кадры: now из 07, mat из 08')
ok(os.path.exists(os.path.join(ASSETS, 'render_frames.js')) and set(FS.STAGE_FILES) == {'now.png', 'mat.png', 'mask.png'}, 'скрипт съёмки в репозитории; файлы — те, что читают ворота')
ok(MS.check() == 0, 'рецепты проходят проверку material_stage.check (в т.ч. frame_render)')
broken = dict(REC, frame_render=dict(FR, camera=dict(FR['camera'], theta_snap_deg=0)))
MS.load_recipes_orig = MS.load_recipes
MS.load_recipes = lambda *a, **k: broken
ok(MS.check() == 1, 'сломанные правила камеры ловятся проверкой')
MS.load_recipes = MS.load_recipes_orig

# 2. азимут и орбита
with tempfile.TemporaryDirectory() as t:
    def sku_dir(az):
        d = os.path.join(t, f'k{az}')
        os.makedirs(os.path.join(d, '06-visible'))
        if az is not None:
            json.dump({'extra': {'camera': {'az': az}}}, open(os.path.join(d, '06-visible', 'check.json'), 'w'))
        return d
    ok(FS.theta_for(sku_dir(344.19), FR) == (0, 'camera_az'), 'азимут 344° → вид 0° (ближайшие 90°)')
    ok(FS.theta_for(sku_dir(154.3), FR) == (180, 'camera_az'), 'азимут 154° → 180°')
    ok(FS.theta_for(sku_dir(None), FR) == (FR['camera']['theta_default_deg'], 'default'), 'азимута нет → запасной из правил, с пометкой')
    ok(FS.orbit_of(FR, 90) == f"90deg {FR['camera']['polar_deg']}deg {FR['camera']['radius']}", 'орбита — из правил')
    spec = FS.build_spec(FR, '/o', {'now': '/w/now.glb', 'mat': '/w/mat.glb'}, 0)
    v = {x['tag']: x for x in spec['views']}
    ok(set(v) == {'now', 'mat', 'mask'} and v['mask']['glb'] == v['now']['glb'] and v['mask']['transparent'] and not v['now']['transparent'] and not v['mat']['transparent'], 'виды: now и mat на белом, mask = 07 на прозрачном')
    ok(spec['light'] == FR['light'] and spec['viewer'] == FR['viewer'] and not any(k.startswith('_') for k in spec['libs']), 'свет, размер и библиотеки — те же, что в правилах')
for f in ('frames_stage.py', 'render_frames.js'):
    src = open(os.path.join(ASSETS, f), encoding='utf-8').read()
    code = re.sub(r'(?s)\"\"\".*?\"\"\"', '', src)
    code = re.sub(r'(?m)(#|//).*$', '', code)
    ok(not re.search(r'\b75\b|105%|\b4000\b|\b480\b|\b520\b|\b1024\b|exposure\s*[=:]\s*\d', code), f'{f}: чисел камеры/света/размера в коде нет')
    ok(not re.search(r'\b\d{5,6}_\d{6,}\b', src + open(__file__, encoding='utf-8').read()), f'{f}: ID товаров нет')


def png(path, rgb, mask_px=30, size=40, alpha_only=False):
    o = (size - mask_px) // 2
    a = np.zeros((size, size, 4), np.uint8)
    if alpha_only:
        a[o:o + mask_px, o:o + mask_px] = (0, 0, 0, 255)
    else:
        a[...] = (255, 255, 255, 255)
        a[o:o + mask_px, o:o + mask_px, :3] = rgb
    Image.fromarray(a).save(path)


def make_run(t, name, az=10.0):
    run = os.path.join(t, name)
    d = os.path.join(run, 'k')
    for s, f in (('07-fill', 'filled.glb'), ('08-material', 'material.glb')):
        os.makedirs(os.path.join(d, s))
        open(os.path.join(d, s, f), 'wb').write(b'glb')
    os.makedirs(os.path.join(d, '06-visible'))
    json.dump({'extra': {'camera': {'az': az}}}, open(os.path.join(d, '06-visible', 'check.json'), 'w'))
    return run


LIGHT_OK = lambda src, dst, fr: (open(dst, 'wb').write(b'x'), {'ok': True, 'bytes': 1, 'src_maps': True, 'maps': True})[1]  # noqa: E731


def renderer(mat_rgb=(190, 140, 60), mask_px=30, rc=0, draw=True, calls=None):
    def go(spec_path, timeout):
        if calls is not None:
            calls.append(json.load(open(spec_path)))
        if draw:
            out = json.load(open(spec_path))['out']
            png(os.path.join(out, 'now.png'), (190, 140, 60), mask_px)
            png(os.path.join(out, 'mat.png'), mat_rgb, mask_px)
            png(os.path.join(out, 'mask.png'), None, mask_px, alpha_only=True)
        return {'rc': rc, 'tail': 'ok' if rc == 0 else 'chromium упал', 'seconds': 0.1}
    return go


# 3. весь шаг на подменах
with tempfile.TemporaryDirectory() as t:
    calls = []
    run = make_run(t, 'good')
    doc = FS.stage(run, 'k', REC, light_fn=LIGHT_OK, render_fn=renderer(calls=calls))
    sd = os.path.join(run, 'k', '08-frames')
    ok(doc['passed'] and sorted(doc['outputs']) == ['mask.png', 'mat.png', 'now.png'] and all(os.path.exists(os.path.join(sd, f)) for f in doc['outputs']), 'успех: check.json passed, три кадра в папке товара')
    ok(not os.path.exists(os.path.join(sd, 'work')) and not os.path.exists(os.path.join(sd, 'render.json')), 'после шага рабочих файлов нет (лёгкие копии, spec) — только кадры и check.json')
    ok(calls[0]['orbit'].startswith('0deg') and doc['extra']['theta_src'] == 'camera_az', 'вид взят из азимута камеры')
    ok(PS.read_check(sd)['passed'] and PC.classify_stage('08-frames', PS.read_check(sd), CR)['status'] == 'ok', 'check.json читается обвязкой: этап ok')
    g = PC.classify_frame_gate(run, 'k', CR)
    ok(g['status'] == 'ok', 'ворота 9 читают эти кадры и считают (цвет тот же → ok)')
    run = make_run(t, 'bad')
    FS.stage(run, 'k', REC, light_fn=LIGHT_OK, render_fn=renderer(mat_rgb=(230, 140, 60)))
    ok(PC.classify_frame_gate(run, 'k', CR)['status'] == 'refused', 'сместили цвет mat → ворота 9: refused (жёсткий отказ)')
    ok(PS.read_check(os.path.join(run, 'k', '08-frames'))['passed'], 'сам шаг цвет не судит: кадры сняты → passed')

    def failed(name, doc_, expect, gate_note=True):
        sdx = os.path.join(t, name, 'k', '08-frames')
        ok(not doc_['passed'] and expect in doc_['reason'], f'{name}: passed False, причина «{expect}»: {doc_["reason"][:80]}')
        ok(not any(os.path.exists(os.path.join(sdx, f)) for f in FS.STAGE_FILES), f'{name}: частичных кадров не осталось')
        g_ = PC.classify_frame_gate(os.path.join(t, name), 'k', CR)
        ok(g_['status'] == 'missing' and (not gate_note or 'съёмка кадров не удалась' in g_['reason']), f'{name}: ворота 9 — «не измерено» (uncertain), причина показана')
    run = make_run(t, 'nomat')
    os.remove(os.path.join(run, 'k', '08-material', 'material.glb'))
    d_ = FS.stage(run, 'k', REC, light_fn=LIGHT_OK, render_fn=renderer())
    ok(not d_['passed'] and 'нет входа' in d_['reason'] and 'material.glb' in d_['reason'], 'нет material.glb → «нет входа», рендер не звали')
    run = make_run(t, 'norender')
    failed('norender', FS.stage(run, 'k', REC, light_fn=LIGHT_OK, render_fn=renderer(rc=1)), 'кадры не сняты')
    run = make_run(t, 'noframes')
    failed('noframes', FS.stage(run, 'k', REC, light_fn=LIGHT_OK, render_fn=renderer(draw=False)), 'кадры не сняты')
    run = make_run(t, 'tiny')
    failed('tiny', FS.stage(run, 'k', REC, light_fn=LIGHT_OK, render_fn=renderer(mask_px=3)), 'пиксел')
    run = make_run(t, 'heavy')
    failed('heavy', FS.stage(run, 'k', REC, light_fn=lambda s, d, f: {'ok': False, 'kind': 'weight', 'probs': ['>5 МБ'], 'src_maps': False, 'maps': False}, render_fn=renderer()), 'лёгкая копия now не собрана')
    run = make_run(t, 'lostmaps')
    failed('lostmaps', FS.stage(run, 'k', REC, light_fn=lambda s, d, f: {'ok': True, 'bytes': 1, 'src_maps': True, 'maps': False}, render_fn=renderer()), 'потеряла карты материала')
    run = make_run(t, 'boom')
    failed('boom', FS.stage(run, 'k', REC, light_fn=lambda s, d, f: (_ for _ in ()).throw(RuntimeError('gltfpack нет')), render_fn=renderer()), 'gltfpack нет')
    run = make_run(t, 'nonode')
    failed('nonode', FS.stage(run, 'k', REC, light_fn=LIGHT_OK, node='no-such-node-binary'), 'Node.js')
    # 09 целиком: нет кадров не ломает итог, решение uncertain
    PC.run_palette = lambda glb, photo, guard: {'share': 0.0, 'photo_share': 0.0, 'rgb': None}
    PC.run_surface = lambda glb, run_, sku, out_dir, sr=None: {'stage': 'surface', 'status': 'ok', 'reason': '', 'hard_failed': [], 'soft_failed': [], 'metrics': {}, 'glb': glb}
    # 3б. обвязка прогона: этап 08-frames в плане блокируется отказом 08 и не блокирует 09
    a = {'native': 'n.glb', 'photo': 'p.png', 'root': t}
    items = {i['stage']: i for i in RA.plan(os.path.join(t, 'empty'), 'k', a, RAR, CR)}
    ok(items['08-frames']['action'] == 'blocked' and 'не нужна' not in items['08-frames']['why'] and '08-material' in items['08-frames']['why'], 'обвязка: без 08 этап 08-frames заблокирован')
    ok(items['09']['action'] != 'blocked', 'обвязка: этап 9 не заблокирован отсутствием кадров')

# 4. настоящая съёмка (Chromium + model-viewer): синтетический ящик, цвет mat тот же / бледнее
def box_glb(path, rgba):
    p = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
    idx = [0, 2, 1, 0, 3, 2, 4, 5, 6, 4, 6, 7, 0, 1, 5, 0, 5, 4, 3, 7, 6, 3, 6, 2, 0, 4, 7, 0, 7, 3, 1, 2, 6, 1, 6, 5]
    pos = b''.join(struct.pack('<3f', *v) for v in p)
    ind = struct.pack(f'<{len(idx)}H', *idx) + b'\x00' * (-len(idx) * 2 % 4)
    binc = pos + ind
    js = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
          'meshes': [{'primitives': [{'attributes': {'POSITION': 0}, 'indices': 1, 'material': 0}]}],
          'materials': [{'pbrMetallicRoughness': {'baseColorFactor': list(rgba), 'metallicFactor': 0, 'roughnessFactor': 1}}],
          'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 8, 'type': 'VEC3', 'min': [-1, -1, -1], 'max': [1, 1, 1]},
                        {'bufferView': 1, 'componentType': 5123, 'count': len(idx), 'type': 'SCALAR'}],
          'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(pos)}, {'buffer': 0, 'byteOffset': len(pos), 'byteLength': len(idx) * 2}],
          'buffers': [{'byteLength': len(binc)}]}
    j = json.dumps(js).encode()
    j += b' ' * (-len(j) % 4)
    data = struct.pack('<4sII', b'glTF', 2, 12 + 8 + len(j) + 8 + len(binc)) + struct.pack('<I4s', len(j), b'JSON') + j + struct.pack('<I4s', len(binc), b'BIN\x00') + binc
    open(path, 'wb').write(data)


if os.environ.get('REMLAB_FRAMES_E2E') == '1':
    copy_light = lambda src, dst, fr: (shutil.copy(src, dst), {'ok': True, 'bytes': os.path.getsize(dst), 'src_maps': False, 'maps': False})[1]  # noqa: E731  (ящик без текстур: gltfpack не нужен)
    with tempfile.TemporaryDirectory() as t:
        res = {}
        for name, mat in (('same', (0.8, 0.5, 0.2, 1)), ('pale', (0.8, 0.75, 0.7, 1))):
            run = make_run(t, name)
            d = os.path.join(run, 'k')
            box_glb(os.path.join(d, '07-fill', 'filled.glb'), (0.8, 0.5, 0.2, 1))
            box_glb(os.path.join(d, '08-material', 'material.glb'), mat)
            doc = FS.stage(run, 'k', REC, light_fn=copy_light)
            res[name] = (doc, PC.classify_frame_gate(run, 'k', CR))
        ok(res['same'][0]['passed'] and res['same'][1]['status'] == 'ok', f"настоящая съёмка: тот же цвет → кадры сняты, ворота ok ({res['same'][0]['reason'][:120]} {res['same'][1]['reason']})")
        ok(res['pale'][0]['passed'] and res['pale'][1]['status'] == 'refused' and res['pale'][1]['metrics']['frame_dC']['ok'] is False, f"настоящая съёмка: бледнее → ворота refused ({res['pale'][1]['reason']})")
        sd = os.path.join(t, 'same', 'k', '08-frames')
        im = Image.open(os.path.join(sd, 'mask.png')).convert('RGBA')
        a = np.asarray(im)[..., 3]
        ok(im.size == (FR['viewer']['width'], FR['viewer']['height']) and a.max() == 255 and 500 < int((a >= FGR['mask_alpha_min']).sum()) < a.size * 0.8, f'mask.png: размер из правил, предмет — часть кадра ({int((a >= FGR["mask_alpha_min"]).sum())} px)')
else:
    print('  · настоящая съёмка пропущена: REMLAB_FRAMES_E2E=1 (нужны node, Playwright с Chromium, сеть) — в CI включена')
print('FAIL' if FAIL else 'ВСЁ ЗЕЛЁНОЕ', FAIL)
sys.exit(1 if FAIL else 0)
