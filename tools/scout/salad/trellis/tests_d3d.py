#!/usr/bin/env python3
"""Проба «Pixal3D + Direct3D-V3» (T-20261212-12) без видеокарты: режим comfy (прогон 52) не изменился; граф comfy-d3d; токены и сторож драйвера.
ComfyUI подменён: перехватываем отправленный граф, а «сохранённые» GLB кладём в output/3d по префиксам из самого графа."""
import copy
import io
import json
import os
import sys
import tempfile
import time
import types
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, SCOUT)
sys.path.insert(0, os.environ.get('D3D_WORKER_DIR') or HERE)      # D3D_WORKER_DIR — только для снятия отпечатка прежнего воркера
sys.path.append(HERE)
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_d3d')
import tempfile  # noqa: E402
from PIL import Image  # noqa: E402
import worker_trellis as W  # noqa: E402

bad = 0
# отпечаток графа задания режима comfy (PIXTEX_SHAPE_FROM=comfy, job_id t1), снятый с воркера ДО этой задачи — граф прогона 52 не меняется
BASE_JOB_SHA = 'f5ab2a5034b10b1db46cbabdec81729f026c7d60c8cd0a866c529e3ff46d94ba'
SHABLON_KANON = 'd4a0563668ba80bea6d8cf56cefef45f7f538029604b7f5c65c6c4597a473577'
NODES_REMOVED = {'40', '299', '314', '315', '316', '318'}


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def run_job(cls, params, skip_stage=(), oshibki=(), otpravki=None):
    """oshibki — ошибки графа (execution_error) для первых отправок по порядку; otpravki — сюда складываются все отправленные графы."""
    """generate() с подставным ComfyUI → (отправленный граф, ответ, содержимое итогового GLB, имена файлов рядом с ним)."""
    with tempfile.TemporaryDirectory() as d:
        be = cls()
        be.base = os.path.join(d, 'base')
        os.makedirs(os.path.join(be.base, 'input'))
        out3d = os.path.join(be.base, 'output', '3d')
        os.makedirs(out3d)
        be.proc = types.SimpleNamespace(poll=lambda: None)
        be._vram_watch = lambda stop, box: None
        sent = {}

        def fake_urlopen(req, timeout=None):
            if isinstance(req, urllib.request.Request):
                api = json.loads(req.data)['prompt']
                sent['api'] = api
                sent['n'] = sent.get('n', 0) + 1
                if otpravki is not None:
                    otpravki.append(api)
                saves = [n['inputs']['filename_prefix'] for n in api.values() if n['class_type'] == 'Save3DAdvanced']
                saves.sort(key=lambda p: '-d3d' in p)              # ветки и копии этапов «сохранены» ПОЗЖЕ итога — итог всё равно должен быть выбран верно
                now = time.time()
                for i, prefix in enumerate(saves):
                    if any(prefix.endswith('_' + s) for s in skip_stage):
                        continue
                    p = os.path.join(d, 'base', 'output', prefix + '_00001_.glb')
                    with open(p, 'w') as f:
                        f.write(prefix)
                    os.utime(p, (now + i, now + i))
                return io.BytesIO(b'{"prompt_id": "p1"}')
            st = {'completed': True, 'status_str': 'success'}
            if sent['n'] <= len(oshibki):
                st = {'completed': False, 'status_str': 'error', 'messages': [['execution_error', oshibki[sent['n'] - 1]]]}
            return io.BytesIO(json.dumps({'p1': {'status': st, 'outputs': {}}}).encode())

        img = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        img.paste((200, 30, 30, 255), (16, 16, 48, 48))
        old, urllib.request.urlopen = urllib.request.urlopen, fake_urlopen
        try:
            path = os.path.join(d, 't1.glb')
            res = be.generate(img, params, path)
        finally:
            urllib.request.urlopen = old
        return sent['api'], res, open(path).read(), sorted(x for x in os.listdir(d) if x.endswith('.glb'))


for k in ('PIXTEX_COMFY_QUANT', 'PIXTEX_COMFY_UP', 'PIXTEX_COMFY_DUMP'):
    os.environ.pop(k, None)

base_api, base_res, base_glb, base_files = run_job(W.ComfyBackend, {'job_id': 't1'})
if os.environ.get('D3D_WORKER_DIR'):
    print(base_res['graph_sha'])
    sys.exit(0)

import trellis_trial as T  # noqa: E402

print('[1] режим comfy (прогон 52) не изменился')
ok('граф задания — тот же, что до задачи (sha)', base_res['graph_sha'] == BASE_JOB_SHA, base_res['graph_sha'])
ok('граф-шаблон в воркере — прежний (канонический sha правила пути С)', T.graph_canon_sha(W.COMFY_PROMPT) == SHABLON_KANON, T.graph_canon_sha(W.COMFY_PROMPT))
ok('ответ: mode comfy_template, без доп. файлов', base_res['mode'] == 'comfy_template' and not base_res.get('variant_files') and 'd3d' not in base_res and base_files == ['t1.glb'], (base_res.get('mode'), base_files))
ok('веса режима comfy — прежний список, ревизии рецепта образа', W.ComfyBackend()._models('int8') == [(r, f, W.COMFY_REVS[r]) for r, f in W.COMFY_COMMON + W.COMFY_WEIGHTS['int8']])
calls = []
with tempfile.TemporaryDirectory() as d:
    be = W.ComfyBackend()
    be.src = os.path.join(d, 'src')
    be._sh = lambda cmd, what, **kw: calls.append(' '.join(cmd))
    be._install()
ok('режим comfy ставит прежний ComfyUI (COMFY_REF v0.46.0) при старте', W.COMFY_REF == 'a277b5bf213e8a44fa34817b7770b54f86ef4cea' and W.ComfyBackend().ref == W.COMFY_REF and len(calls) == 3 and W.COMFY_REF in calls[0], calls)   # curl (с повтором, в файл, e148bce03) → распаковка → pip: ставится ComfyUI этого коммита
ok('исходники ComfyUI: curl в файл с 3 повторами, после целого файла — tar, потом pip', calls[0].startswith('curl ') and '--retry 3' in calls[0] and ' -o ' in calls[0] and '|' not in calls[0]
   and calls[1].startswith('tar xzf ') and calls[0].split(' -o ')[1].split()[0] in calls[1] and ' -m pip install ' in calls[2], calls)
os.environ['PIXTEX_COMFY_REF'] = W.COMFY_D3D_REF
ok('PIXTEX_COMFY_REF переносит режим comfy на другой коммит', W.ComfyBackend().ref == W.COMFY_D3D_REF)
baked, W.comfy_baked = W.comfy_baked, lambda src=None: True          # образ по рецепту: ComfyUI коммита COMFY_REF уже внутри
try:
    calls.clear()
    with tempfile.TemporaryDirectory() as d:
        be = W.ComfyBackend()
        be.src = os.path.join(d, 'src')
        be._sh = lambda cmd, what, **kw: calls.append(' '.join(cmd))
        be._install()
    ok('образ по рецепту + другой PIXTEX_COMFY_REF → код образа не берём, ставим заданный коммит', be.src != W.COMFY_SRC and len(calls) == 3 and W.COMFY_D3D_REF in calls[0] and W.COMFY_REF not in calls[0], (be.src, calls))
    del os.environ['PIXTEX_COMFY_REF']
    calls.clear()
    be._install()
    ok('образ по рецепту, коммит по умолчанию → код из образа, без докачки', be.src == W.COMFY_SRC and not calls, (be.src, calls))
finally:
    W.comfy_baked = baked
os.environ['PIXTEX_COMFY_REF'] = W.COMFY_D3D_REF
os.environ['PIXTEX_COMFY_REF'] = 'main; rm -rf /'
try:
    W.ComfyBackend().ref
    ok('PIXTEX_COMFY_REF не-хеш → отказ (значение идёт в оболочку)', False)
except RuntimeError:
    ok('PIXTEX_COMFY_REF не-хеш → отказ (значение идёт в оболочку)', True)
del os.environ['PIXTEX_COMFY_REF']
try:
    run_job(W.ComfyBackend, {'job_id': 't1', 'd3d': {'res': 1024}})
    ok('параметр d3d в режиме comfy → отказ', False)
except ValueError as e:
    ok('параметр d3d в режиме comfy → отказ', 'comfy-d3d' in str(e), str(e))


def backend_for(value):
    old = dict(os.environ)
    os.environ.update({'MODEL': 'pixal3d-tex', 'PIXTEX_SHAPE_FROM': value})
    try:
        return type(W.backend()).__name__
    finally:
        os.environ.clear()
        os.environ.update(old)


ok('backend(): comfy → ComfyBackend, comfy-d3d → ComfyD3DBackend', (backend_for('comfy'), backend_for('comfy-d3d')) == ('ComfyBackend', 'ComfyD3DBackend'), (backend_for('comfy'), backend_for('comfy-d3d')))

print('[2] граф comfy-d3d')
FULL = {'res': 1536, 'b': [0, 3]}
api, res, glb, files = run_job(W.ComfyD3DBackend, {'job_id': 't1', 'd3d': FULL})
links = [(nid, k, v) for nid, n in api.items() for k, v in n['inputs'].items() if isinstance(v, list)]
ok('все связи ведут в существующие узлы', all(v[0] in api for _, _, v in links), [x for x in links if x[2][0] not in api])
ok('ветки TRELLIS.2 и её весов нет', not NODES_REMOVED & set(api) and 'trellis_2_int8' not in json.dumps(api) and 'trellis_2_bf16.safetensors' not in [n['inputs'].get('unet_name') for n in api.values()])
remap = {('314', 0): ['298', 0], ('315', 0): ['298', 1], ('318', 0): ['319', 0]}
changed = []
for nid in sorted(set(base_api) & set(api)):
    want = copy.deepcopy(base_api[nid])
    want['inputs'] = {k: remap.get(tuple(v), v) if isinstance(v, list) else v for k, v in want['inputs'].items()}
    if want != api[nid]:
        changed.append(nid)
ok('A: ни один узел шаблона не изменён (переключатели TRELLIS.2 лишь обойдены) — итог задания = прогон 52', changed == [] and set(base_api) - set(api) == NODES_REMOVED, (changed, sorted(set(base_api) - set(api))))
ok('Direct3D получает сетку Pixal3D (92), нормали MoGe того же прохода (56) и маску по кадру 302',
   api['D3Cond']['inputs']['mesh'] == ['92', 0] and api['D3Nrm']['inputs'] == {'moge_geometry': ['56', 0], 'output': 'normal_opengl'} and api['D3Cond']['inputs']['front_image'] == ['D3Nrm', 0]
   and api['D3Mask']['inputs']['image'] == ['302', 0] and sum(n['class_type'] == 'MoGeInference' for n in api.values()) == 1)
ok('каркас, форма и краска Pixal3D считаются один раз', all(sum(n['class_type'] == c for n in api.values()) == 1 for c in ('Trellis2ShapeStage', 'VaeDecodeShapeTrellis', 'VaeDecodeTextureTrellis', 'Pixal3DConditioning')))
k = api['D3K1024']['inputs']
ok('C: сразу стадия 1024 по сетке 92, seed 2026, 15 шагов, cfg 4 в интервале 0,1–0,9, int8',
   api['D3Cond']['inputs']['resolution'] == '1024' and 'D3K512' not in api and api['D3Dec1024']['inputs']['samples'] == ['D3K1024', 0]
   and (k['seed'], k['steps'], k['cfg'], k['sampler_name'], k['scheduler']) == (2026, 15, 1.0, 'lcm', 'simple') and k['positive'] == ['D3Cond', 0]
   and api['D3C1024']['inputs']['cfg'] == 4.0 and api['D3M1024']['inputs']['unet_name'] == 'direct3d_v3_1024_int8_convrot.safetensors', k)
ok('D: стадия 1536 от латента C, экономное внимание, декод с 1536', api['D3U1536']['inputs'] == {'positive': ['D3Cond', 0], 'samples': ['D3K1024', 0], 'resolution': '1536'}
   and api['D3Dec1536']['inputs']['samples'] == ['D3K1536', 0] and api['D3C1536']['inputs']['model'] == ['D3Att', 0], api['D3U1536']['inputs'])
for x, dec in (('c', 'D3Dec1024'), ('d', 'D3Dec1536')):
    rm, low, col = api[f'241_{x}']['inputs'], f'196_{x}', api[f'147_{x}']['inputs']
    ok(f'ветка {x}: Remesh по сетке Direct3D, сглаживание 0, остальное как в шаблоне', rm == dict(api['241']['inputs'], mesh=[dec, 0], smooth_iters=0), rm)
    ok(f'ветка {x}: запекание — те же воксели 93 и своя развёртка; опорная сетка 92, а у {x}-rn — сетка Direct3D',
       col['voxel_colors'] == ['93', 0] and col['mesh'] == [low, 0] and col['reference_mesh'] == ['92', 0]
       and api[f'147_{x}rn']['inputs'] == dict(col, reference_mesh=[dec, 0]), (col, api.get(f'147_{x}rn')))
    ok(f'ветка {x}: Normal/AO с сетки этой ветки и подключены в материал',
       api[f'224_{x}']['inputs']['high_poly'] == [f'241_{x}', 0] and api[f'233_{x}']['inputs']['high_poly'] == [f'241_{x}', 0]
       and api[f'210_{x}rn']['inputs']['normal_map'] == [f'226_{x}', 0] and api[f'210_{x}rn']['inputs']['occlusion'] == [f'235_{x}', 0], api[f'210_{x}rn']['inputs'])
ok('ветки B: шаблонная сетка 92, сглаживание 0 и 3', [(api[f'241_b{s}']['inputs']['mesh'], api[f'241_b{s}']['inputs']['smooth_iters'], api[f'147_b{s}']['inputs']['reference_mesh']) for s in (0, 3)]
   == [(['202', 0], 0, ['92', 0]), (['202', 0], 3, ['92', 0])])
saves = sorted(n['inputs']['filename_prefix'] for n in api.values() if n['class_type'] == 'Save3DAdvanced')
ok('имена сохранений не повторяются', len(saves) == len(set(saves)), saves)
colored, stages = ['b0', 'b3', 'c', 'c-rn', 'd', 'd-rn'], ['sraw', 'a-rm', 'b0-rm', 'b3-rm', 'c-d3d', 'c-rm', 'd-d3d', 'd-rm']
ok('итог — модель A; ветки и сетки этапов отданы отдельными файлами под своими именами', glb == '3d/t1' and res['variant_files'] == colored + stages
   and files == sorted(['t1.glb'] + [f't1.{n}.glb' for n in colored + stages]), (glb, res['variant_files']))
ok('ответ: mode comfy_d3d и параметры пробы', res['mode'] == 'comfy_d3d' and res['d3d'] == {'res': 1536, 'from512': False, 'cond': 'moge_normal', 'b': [0, 3], 'smooth': 0, 'remesh': 768, 'mesh_lost': []}, res.get('d3d'))

api1, res1, glb1, _ = run_job(W.ComfyD3DBackend, {'job_id': 't1'})
ok('без d3r1536 и d3b — только A и C', res1['variant_files'] == ['c', 'c-rn', 'sraw', 'a-rm', 'c-d3d', 'c-rm'] and not {'D3K1536', '241_d', '241_b0'} & set(api1) and glb1 == '3d/t1', res1['variant_files'])
api2, res2, _, _ = run_job(W.ComfyD3DBackend, {'job_id': 't1', 'd3d': {'res': 1024, 'smooth': 3, 'remesh': 1024, 'from512': True}}, skip_stage=('c-d3d',))
ok('сглаживание и разрешение Remesh — только у веток c/d, A не тронута', (api2['241_c']['inputs']['smooth_iters'], api2['241_c']['inputs']['resolution']) == (3, 1024) and api2['241'] == base_api['241'])
ok('d3from512: каскад автора 512 → 1024', api2['D3Cond']['inputs']['resolution'] == '512' and api2['D3U1024']['inputs']['samples'] == ['D3K512', 0] and api2['D3K1024']['inputs']['positive'] == ['D3U1024', 0])
ok('пропавший файл не роняет задание и назван в ответе', 'c-d3d' not in res2['variant_files'] and res2['d3d']['mesh_lost'] == ['c-d3d'], res2.get('d3d'))
api3, res3, _, _ = run_job(W.ComfyD3DBackend, {'job_id': 't1', 'd3d': {'rgb': True}})
ok('d3rgb (проба E): вместо нормалей — сама вырезка 302, узла MoGeRender нет', api3['D3Cond']['inputs']['front_image'] == ['302', 0] and 'D3Nrm' not in api3 and res3['d3d']['cond'] == 'rgb')
jobs_dir = W.JOBS_DIR
with tempfile.TemporaryDirectory() as jd:
    W.JOBS_DIR = jd
    with open(os.path.join(jd, 't1.ref.png'), 'wb') as f:
        f.write(b'ref-png')
    api4, res4, _, _ = run_job(W.ComfyD3DBackend, {'job_id': 't1', 'ref_image': True, 'd3d': {'ref': 'lotus'}})
W.JOBS_DIR = jobs_dir
ok('d3ref: образец Direct3D — своя картинка (LoadImage), не нормали и не вырезка; маска по кадру 302 прежняя',
   api4['D3Cond']['inputs']['front_image'] == ['D3Ref', 0] and api4['D3Ref']['class_type'] == 'LoadImage' and api4['D3Ref']['inputs']['image'].startswith('ref_')
   and 'D3Nrm' not in api4 and api4['D3Mask']['inputs']['image'] == ['302', 0] and res4['d3d']['cond'] == 'ref:lotus', res4.get('d3d'))
try:
    run_job(W.ComfyD3DBackend, {'job_id': 't1', 'd3d': {'ref': 'lotus'}})
    ok('d3ref без картинки задания — отказ', False)
except ValueError as e:
    ok('d3ref без картинки задания — отказ', 'd3ref' in str(e), str(e))
ref_variant = T.parse_tex_variant('fit+d3ext+d3from512+d3refgptn')
ok('токен d3ref<имя> разобран; пустое имя и чужие знаки — отказ', ref_variant['d3d'] == {'ext': True, 'from512': True, 'ref': 'gptn'}
   and T.parse_tex_variant('fit+d3ref') is None and T.parse_tex_variant('fit+d3ref../x') is None, ref_variant)
with tempfile.TemporaryDirectory() as rd:
    before = T.d3d_ref_missing(rd, ['1:2'], [ref_variant])
    with open(os.path.join(rd, '1_2.gptn.ref.png'), 'wb') as f:
        f.write(b'abc')
    ok('нет файла образца — названо до группы; есть — уходит в задание', len(before) == 1 and T.d3d_ref_missing(rd, ['1:2'], [ref_variant]) == []
       and T.d3d_ref_missing(None, ['1:2'], [ref_variant]) != [] and T.d3d_ref_payload(rd, {'sku': '1:2', 'd3d': ref_variant['d3d']}) == {'ref_image_b64': 'YWJj'}
       and T.d3d_ref_payload(rd, {'sku': '1:2'}) == {}, before)
for bad_params, text in (({'align': 'official'}, 'только вариант fit'), ({'d3d': {'res': 2048}}, '1024 или 1536')):
    try:
        run_job(W.ComfyD3DBackend, dict(job_id='t1', **bad_params))
        ok(f'отказ: {text}', False)
    except ValueError as e:
        ok(f'отказ: {text}', text in str(e), str(e))

print('[3] образ и веса')
with tempfile.TemporaryDirectory() as d:
    be = W.ComfyD3DBackend()
    be.src_image = d
    be._sh = lambda *a, **kw: calls.append('лишний вызов')
    before = len(calls)
    try:
        be._install()
        ok('не тот образ (нет ComfyUI v0.48.0) → отказ, без докачки', False)
    except RuntimeError as e:
        ok('не тот образ (нет ComfyUI v0.48.0) → отказ, без докачки', 'pixal3d-comfy-d3d' in str(e), str(e))
    open(os.path.join(d, 'REF'), 'w').write(W.COMFY_D3D_REF + '\n')
    open(os.path.join(d, 'main.py'), 'w').write('')
    be._install()
    ok('ComfyUI берётся из образа, ничего не скачивается', be.src == d and len(calls) == before)
# докачка на машину (обход «Salad не принимает новые образы», 12.12): только по явной переменной, curl с повторами в файл, потом tar и pip
with tempfile.TemporaryDirectory() as d:
    be = W.ComfyD3DBackend()
    be.src_image, be.src = os.path.join(d, 'net'), os.path.join(d, 'src')
    sdelano = []
    be._sh = lambda cmd, what, **kw: sdelano.append(cmd)
    os.environ['PIXTEX_D3D_FETCH'] = '1'
    try:
        be._install()
    finally:
        del os.environ['PIXTEX_D3D_FETCH']
    curl, tar, pip = (sdelano + [[], [], []])[:3]
    ok('докачка: curl с повторами при любом сбое, в файл; потом tar и pip', len(sdelano) == 3 and curl[0] == 'curl' and '--retry-all-errors' in curl and '-o' in curl and W.COMFY_D3D_REF in curl[-1]
       and tar[0] == 'tar' and 'pip' in pip and '--retries' in pip and be.src == os.path.join(d, 'src'), sdelano)
    be.pauza_s, shagi = 0, []

    def dva_sboya():
        shagi.append(1)
        if len(shagi) < 3:
            raise ConnectionError('curl 56')
        return 'ok'

    ok('веса: два сбоя сети подряд → третья попытка проходит', be._povtor('проба', dva_sboya) == 'ok' and len(shagi) == 3, shagi)
own =[m for m in W.ComfyD3DBackend()._models('int8') if m[0] == W.D3D_REPO]
every = W.ComfyD3DBackend()._models('int8')
ok('веса: 3 стадии Direct3D + DINOv3 ViT-H, без TRELLIS.2', len(own) == 4 and all(m[2] == W.D3D_REV for m in own) and not any(m[0] == 'Comfy-Org/TRELLIS.2' for m in every), own)
ok('у КАЖДОГО файла ревизия — хеш коммита (нода за весами в сеть не ходит)', len(every) == 10 and all(m[2] and len(m[2]) == 40 for m in every), every)
try:
    W.ComfyD3DBackend()._models('bf16')
    ok('bf16 → отказ (в образе только int8)', False)
except RuntimeError:
    ok('bf16 → отказ (в образе только int8)', True)
docker = os.path.join(HERE, 'Dockerfile.pixal3d-comfy-d3d')
text = open(docker, encoding='utf-8').read() if os.path.isfile(docker) else ''
runs = [ln for ln in text.replace('\\\n', ' ').split('\n') if ln.startswith('RUN ') and 'hf_hub_download' in ln]
lost = [f for r, f, rev in every if not any(f"'{r}'" in ln and f"'{f}'" in ln and rev in ln for ln in runs)]
ok('Dockerfile: тот же ComfyUI и каждый файл воркера с той же ревизией', W.COMFY_D3D_REF in text and W.COMFY_D3D_SRC in text and not lost, lost)
ok('Dockerfile: основа — образ прогона 52 по digest, huggingface_hub не сдвигается, размер по du без разыменования ссылок',
   '@sha256:3d554a2a9c63ab1482cae907b4f52c34347452ca67cb51efb83e5dd14950e204' in text and "huggingface_hub==0.35.3" in text and 'du -sh /data/hf' in text and 'du -shL' not in text)
before, _, after = text.partition('\nENV HF_HUB_OFFLINE=1\n')
fetched = [ln for ln in before.split('\n') if ln.startswith('RUN ') and 'hf_hub_download' in ln]
ok('Dockerfile: качаются только веса Direct3D (общие — слоями основы), после них HF_HUB_OFFLINE=1 и проверка всех файлов без сети',
   len(fetched) == 4 and all(W.D3D_REPO in ln and 'Comfy-Org/Pixal3D' not in ln for ln in fetched) and after.count('hf_hub_download') == 1, (len(fetched), after.count('hf_hub_download')))
ok('Dockerfile: сменился torch основы → сборка падает', "grep -iE '^torch'" in text and 'comm -23 /tmp/torch.before /tmp/torch.after' in text and 'exit 1' in text and 'test -s /tmp/torch.before' in text)

print('[4] драйвер: токены и сторож')
plain = T.parse_tex_variant('fit')
ok('обычный fit — без ключа d3d, задание не меняется', 'd3d' not in plain and T.expand_align_jobs([{'job_id': 'a'}], [plain])[0]['job_id'] == 'a' and 'd3d' not in T.expand_align_jobs([{'job_id': 'a'}], [plain])[0])
v = [T.parse_tex_variant(x) for x in ('fit+d3r1024', 'fit+d3r1536+d3s3+d3m1024', 'fit+d3r1024+d3rgb', 'fit+d3r1536+d3b3+d3b0+d3from512')]
ok('токены d3…: стадии, сглаживание, Remesh, RGB, ветки B, старт с 512', [x['d3d'] for x in v] == [{'res': 1024}, {'res': 1536, 'smooth': 3, 'remesh': 1024}, {'res': 1024, 'rgb': True}, {'res': 1536, 'b': [0, 3], 'from512': True}], [x and x.get('d3d') for x in v])
jobs = T.expand_align_jobs([{'job_id': 'a'}], v)
ok('имена заданий различаются, d3d едет в задании', [j['job_id'] for j in jobs] == ['a-fit-d3r1024', 'a-fit-d3r1536-d3s3-d3m1024', 'a-fit-d3r1024-d3rgb', 'a-fit-d3r1536-d3b3-d3b0-d3from512'] and jobs[1]['d3d']['res'] == 1536, [j['job_id'] for j in jobs])
ok('плохие токены → None', all(T.parse_tex_variant('fit+' + x) is None for x in ('d3r512', 'd3s99', 'd3m900', 'd3x', 'd3sx', 'd3r', 'd3b99', 'd3bx', 'k1536', 'krgb', 'kfrom512')))
# совет 302: токены a1 (T-20261212-08) и c8 не пересекаются — a1-токен не включает Direct3D, d3… не трогает ничего, кроме d3d; d<число> остаётся зерном формы
A1_TOKENS = ('m5', 'r768', 'q1', 'w1.5', 'u1536', 'h20', 'e700000', 'v40', 'kroff', 'kpb50', 'k5', 'k0', 'c1', 'x1', 'x2')
ok('токены a1 не включают Direct3D (до влития a1 — неизвестны, после — без ключа d3d)', all('d3d' not in (T.parse_tex_variant('fit+' + x) or {}) for x in A1_TOKENS))
base = T.parse_tex_variant('fit')
d3 = [T.parse_tex_variant('fit+' + x) for x in ('d3r1024', 'd3r1536', 'd3from512', 'd3b0', 'd3rgb', 'd3s3', 'd3m1024')]
ok('d3… меняют только d3d', all(x and {k for k in x if x[k] != base.get(k)} == {'tok', 'd3d'} for x in d3), d3)
ok('d3 и d31 без букв — по-прежнему зерно формы', [(T.parse_tex_variant('fit+' + x)['shape_seed'], 'd3d' in T.parse_tex_variant('fit+' + x)) for x in ('d3', 'd31')] == [(3, False), (31, False)])
d3d_env, comfy_env = {'PIXTEX_SHAPE_FROM': 'comfy-d3d'}, {'PIXTEX_SHAPE_FROM': 'comfy'}
IMG = 'ghcr.io/x/y@sha256:' + 'a' * 64
ok('d3… без comfy-d3d → отказ; в comfy-d3d official и bf16 → отказ; правильные — проходят',
   bool(T.d3d_flags_error(v, comfy_env, IMG)) and T.d3d_flags_error(v, d3d_env, IMG) is None and T.d3d_flags_error([plain], comfy_env, 'ghcr.io/x/y:tag') is None
   and bool(T.d3d_flags_error([T.parse_tex_variant('official')], d3d_env, IMG)) and bool(T.d3d_flags_error(v, dict(d3d_env, PIXTEX_COMFY_QUANT='bf16'), IMG)))
ok('в пробе образ только по digest: тег, обрезанный digest и пусто → отказ', all(T.d3d_flags_error(v, d3d_env, i) for i in ('ghcr.io/x/y:pixal3d-comfy-d3d', 'ghcr.io/x/y@sha256:abc', None)))


def guard(model, envs):
    return T.put_c_guard(types.SimpleNamespace(model=model, shape_dir='/x', tex_align='fit', worker_env=envs), {})


D3D_ENV = ['PIXTEX_SHAPE_FROM=comfy-d3d']
ok('сторож пути С пускает пробу comfy-d3d для pixal3d-tex', guard('pixal3d-tex', D3D_ENV) is None, guard('pixal3d-tex', D3D_ENV))
ok('другая модель / другое значение / последнее значение не то → отказ', all(guard(m, e) for m, e in (('mvpainter', D3D_ENV), ('pixal3d-tex', ['PIXTEX_SHAPE_FROM=comfy-x']), ('pixal3d-tex', D3D_ENV + ['PIXTEX_SHAPE_FROM=trellis2']))))
with tempfile.TemporaryDirectory() as d:
    w = os.path.join(d, 'w.py')
    open(w, 'w').write("COMFY_PROMPT = json.loads(r'''{\"1\": {}}''')\n")
    a = types.SimpleNamespace(model='pixal3d-tex', shape_dir=None, tex_align=None, worker_env=D3D_ENV)
    ok('в пробе граф-шаблон тоже обязан совпадать', 'не совпадает' in (T.put_c_guard(a, {}, None, w) or ''), T.put_c_guard(a, {}, None, w))
ok('сверка итога считает пробу «не по шаблону»', len(T.put_c_summary_errors({'jobs': [{'sku': 'a', 'status': 'done', 'metrics': {'mode': 'comfy_d3d'}}]})) == 1)

os.environ['PIXTEX_D3D_TOLKO_ITOG'] = '1'
try:
    ok('конвейер 2: машина отдаёт только итог c / d, этапы и rn не считает и не отдаёт', W.comfy_d3d_outputs({}) == (['c'], {}) and W.comfy_d3d_outputs({'res': 1536}) == (['c', 'd'], {}),
       W.comfy_d3d_outputs({}))
finally:
    os.environ.pop('PIXTEX_D3D_TOLKO_ITOG', None)
ok('без ключа проба отдаёт прежнее', W.comfy_d3d_outputs({})[0] == ['c', 'c-rn'] and 'sraw' in W.comfy_d3d_outputs({})[1])

print('[5] конвейер 3 (T-20261212-18): уточнение внешней сетки и совмещение с фото')
tok = T.parse_tex_variant('fit+d3ext+d3from512+d3rgb')
ok('токен d3ext — внешняя сетка', bool(tok) and tok['d3d'] == {'ext': True, 'from512': True, 'rgb': True}, tok)
with tempfile.TemporaryDirectory() as jd:
    old_jobs, W.JOBS_DIR = W.JOBS_DIR, jd
    try:
        with open(os.path.join(jd, 'e1.mesh.glb'), 'w') as fh:
            fh.write('mesh')
        d3x = {'ext': True, 'from512': True, 'rgb': True}
        api, res, _glb, _files = run_job(W.ComfyD3DBackend, {'job_id': 'e1', 'align': 'fit', 'texture_mesh': True, 'd3d': d3x})
        kinds = [n['class_type'] for n in api.values()]
        ok('сохраняется один файл — уточнённая сетка', kinds.count('Save3DAdvanced') == 1 and api['EXTs']['inputs']['filename_prefix'] == '3d/e1-ext', kinds.count('Save3DAdvanced'))
        ok('Direct3D читает чужую сетку из файла', api['D3Cond']['inputs']['mesh'] == ['EXT2', 0] and api['EXT1']['inputs']['model_file'] == '3d/e1.glb')
        ok('вход картинки — вырезка (RGB, рецепт §3)', api['D3Cond']['inputs']['front_image'] == ['302', 0] and 'D3Nrm' not in api)
        unets = sorted(n['inputs']['unet_name'] for n in api.values() if n['class_type'] == 'UNETLoader')
        ok('из моделей грузится только Direct3D 512 → 1024', unets == ['direct3d_v3_1024_int8_convrot.safetensors', 'direct3d_v3_512_int8_convrot.safetensors'], unets)
        ok('формы и краски шаблона в графе нет', not ({'92', '93', '322', '23', '18', '3', '12'} & set(api)), sorted({'92', '93', '322', '23', '18', '3', '12'} & set(api)))
        ok('все ссылки графа ведут на существующие узлы', all(v[0] in api for n in api.values() for v in n['inputs'].values() if isinstance(v, list)))
        ok('ответ: режим comfy_d3d_ext', res['mode'] == 'comfy_d3d_ext' and res['variant_files'] == [], res.get('mode'))
        try:
            run_job(W.ComfyD3DBackend, {'job_id': 'e2', 'align': 'fit', 'd3d': d3x})
            ok('d3ext без формы → отказ', False)
        except ValueError:
            ok('d3ext без формы → отказ', True)
    finally:
        W.JOBS_DIR = old_jobs

import numpy as np  # noqa: E402
import trimesh  # noqa: E402
import shape_align as SA  # noqa: E402
# несимметричная форма: брус и куб на одном его краю
shape = trimesh.util.concatenate([trimesh.creation.box((1.0, 0.4, 0.3)), trimesh.creation.box((0.3, 0.4, 0.3), trimesh.transformations.translation_matrix((0.35, 0.4, 0.0)))])
shape = shape.subdivide().subdivide()
dist = float(0.5 / np.tan(SA.FOV_RAD / 2))
cube, _c, _s, _R = W.to_cube(shape.vertices, 90.0, 0.0)
u, v, _d = W.project_cube(cube, SA.FOV_RAD, dist, 1.3)
mask = W.surface_mask(u, v, shape.faces, 512)
rgba = Image.fromarray(np.dstack([np.full(mask.shape + (3,), 120, np.uint8), (mask * 255).astype(np.uint8)]), 'RGBA')
turned, pose = SA.align(shape, rgba)
ok('поза найдена: поворот 90° и силуэт совпал', turned is not None and abs(((pose['yaw_deg'] - 90) + 180) % 360 - 180) <= 6 and pose['iou'] > 0.85, (pose['yaw_deg'], pose['iou']))
back = SA.restore(turned, pose)
ok('возврат в свои оси — вершины на месте', float(np.abs(np.asarray(back.vertices) - np.asarray(shape.vertices)).max()) < 1e-6)
thin = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
thin.paste((10, 10, 10, 255), (124, 8, 132, 248))
cube = W.to_cube(np.asarray(shape.vertices), 16.0, 8.0)[0]     # фото под углом: поворот и наклон вместе (тумба Дигарс: пошаговый поиск оставлял «в лоб»)
u, v, _d = W.project_cube(cube, SA.FOV_RAD, dist, 1.3)
mask = W.surface_mask(u, v, shape.faces, 512) > 0
slant = Image.fromarray(np.dstack([np.full(mask.shape + (3,), 120, np.uint8), (mask * 255).astype(np.uint8)]), 'RGBA')
_t, p16 = SA.align(shape, slant)
ok('фото под углом 16°/8° — поза найдена', abs(p16['yaw_deg'] - 16) <= 5 and abs(p16['pitch_deg'] - 8) <= 5, (p16['yaw_deg'], p16['pitch_deg'], p16['iou'], p16['iou_stepwise']))
none, bad_pose = SA.align(shape, thin)
ok('силуэт не совпал → сетка не отдаётся', none is None and bad_pose['iou'] < W.MIN_FIT_IOU, bad_pose['iou'])

# comfy-vbmv (TG 5495): граф файла владельца поверх готовой сетки
g = W.comfy_vbmv_graph('j1')
links = [v for n in g.values() for v in n['inputs'].values() if isinstance(v, list)]
ok('vbmv: все связи графа ведут к существующим узлам', links and all(x[0] in g for x in links), [x for x in links if x[0] not in g])
ok('vbmv: сетка задания и фото — входы графа', g['10']['inputs']['glb_path'] == 'j1.glb' and g['14']['inputs']['image'] == 'in_j1.png')
ok('vbmv: значения файла владельца', (g['27']['inputs']['seed'], g['27']['inputs']['texture_steps'], g['27']['inputs']['resolution'], g['27']['inputs']['texture_size']) == (12345, 12, 1024, 2048))
os.environ.update(MODEL='pixal3d-tex', PIXTEX_SHAPE_FROM='comfy-vbmv')
ok('vbmv: режим выбирается переменной', type(W.backend()).__name__ == 'ComfyVBBackend')
_ext = tempfile.mkdtemp()
open(os.path.join(_ext, 'nodes.py'), 'w', encoding='utf-8').write('    sparseconfig.set_attn_backend(sparse_backend)\n')
W.patch_vbmv_sdpa(_ext)
ok('vbmv: разреженное внимание — sdpa, не xformers', open(os.path.join(_ext, 'nodes.py'), encoding='utf-8').read() == "    sparseconfig.set_attn_backend('sdpa')\n")
for k in ('MODEL', 'PIXTEX_SHAPE_FROM'):
    os.environ.pop(k, None)

print('запасное внимание (T-20261213-noch-k2): только D3K1024 «must be contiguous»')
CONTIG = {'node_id': 'D3K1024', 'node_type': 'KSampler', 'exception_type': 'RuntimeError',
          'exception_message': 'sage_sdpa_prequantized: quantized tensors and output must be contiguous\n'}
P = {'job_id': 't1', 'd3d': {'res': 1024}}
smi, W.nvidia_smi = W.nvidia_smi, lambda: {'memory_total_mib': 32607}      # RTX 5090
graf, obychnyj, _g, _f = run_job(W.ComfyD3DBackend, P)
ok('обычный товар — по графу: узла внимания на 1024 нет, строки «внимание» нет', 'D3Att1024' not in graf and graf['D3C1024']['inputs']['model'] == ['D3M1024', 0] and 'vnimanie' not in obychnyj)
vse = []
api2, res2, _g, _f = run_job(W.ComfyD3DBackend, P, oshibki=[CONTIG], otpravki=vse)
ok('отказ «contiguous» → тот же товар ровно ещё раз, первый граф обычный', len(vse) == 2 and 'D3Att1024' not in vse[0], len(vse))
ok('повтор: D3K1024 берёт модель через pytorch attention', api2['D3Att1024'] == {'class_type': 'ModelAttentionBackend', 'inputs': {'model': ['D3M1024', 0], 'attention': 'pytorch attention'}}
   and api2['D3C1024']['inputs']['model'] == ['D3Att1024', 0], api2.get('D3Att1024'))
ok('повтор меняет только это: зерно и остальные узлы те же', {n for n in api2 if api2[n] != vse[0].get(n)} == {'D3Att1024', 'D3C1024'} and set(vse[0]) <= set(api2))
ok('в ответе причина и отпечаток графа, которым посчитано', 'contiguous' in res2.get('vnimanie', '') and res2['graph_sha'] != obychnyj['graph_sha'], res2.get('vnimanie'))
for nazv, oshibki, raz in (('другая ошибка того же узла — без повтора', [dict(CONTIG, exception_message='CUDA out of memory')], 1),
                           ('«contiguous» на другом узле — без повтора', [dict(CONTIG, node_id='D3K1536')], 1),
                           ('повтор тоже упал — отказ, третьего раза нет', [CONTIG, CONTIG], 2)):
    vse = []
    try:
        run_job(W.ComfyD3DBackend, P, oshibki=oshibki, otpravki=vse)
        ok(nazv, False, 'отказа нет')
    except RuntimeError as e:
        ok(nazv, len(vse) == raz and str(e).startswith('ComfyUI: '), (len(vse), str(e)[:120]))
vse = []
try:
    run_job(W.ComfyBackend, {'job_id': 't1'}, oshibki=[CONTIG], otpravki=vse)
    ok('режим comfy (без Direct3D) запасного пути не имеет', False)
except RuntimeError:
    ok('режим comfy (без Direct3D) запасного пути не имеет', len(vse) == 1, len(vse))
for nazv, karta in (('карта 24 ГБ — запасной не запускаем, отказ с причиной', {'memory_total_mib': 24564}), ('память карты неизвестна — тоже отказ', {})):
    W.nvidia_smi = lambda karta=karta: karta
    vse = []
    try:
        run_job(W.ComfyD3DBackend, P, oshibki=[CONTIG], otpravki=vse)
        ok(nazv, False, 'отказа нет')
    except RuntimeError as e:
        ok(nazv, len(vse) == 1 and 'запасной путь требует 32 ГБ' in str(e)[:300], (len(vse), str(e)[:200]))
W.nvidia_smi = smi
ok('причина в паспорте называет требование 32 ГБ', 'требует 32 ГБ' in res2.get('vnimanie', ''), res2.get('vnimanie'))

print('ИТОГО: ' + ('всё в норме' if not bad else f'провалов {bad}'))
sys.exit(1 if bad else 0)
