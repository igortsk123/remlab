#!/usr/bin/env python3
"""Конвейер 6 (Z99, T-20261221-k6-3dprint) без видеокарты: граф воркера = перевод графа владельца, настройки графа, граф задания (только вход и имена выдачи),
итог — ровно выход SaveGLB 380 истории, запасное внимание только по «must be contiguous», веса и узлы, сторож драйвера, Dockerfile.k6 = константы воркера.
ComfyUI подменён: перехватываем отправленный граф и отдаём историю с выходами узлов."""
import io
import json
import os
import re
import sys
import tempfile
import types
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, SCOUT)
sys.path.insert(0, HERE)
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_k6')
from PIL import Image  # noqa: E402
import graf_k6 as G  # noqa: E402
import trellis_trial as T  # noqa: E402
import worker_trellis as W  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def kartinka(alfa=True):
    img = Image.new('RGBA', (64, 48), (0, 0, 0, 0) if alfa else (10, 10, 10, 255))
    if alfa:
        img.paste((200, 30, 30, 255), (16, 10, 48, 40))
    return img


def run_job(params=None, img=None, vyhod=('3d', 'k6_t1_00001_.glb'), oshibki=(), otpravki=None, staryj=True, vram=32607):
    """generate() с подставным ComfyUI. vyhod — (subfolder, filename) выхода 380 или None (узел ничего не отдал); oshibki — execution_error первых отправок;
    staryj — в output/3d лежит посторонний более новый GLB (поиск по папке взял бы его). → (результат или исключение, содержимое итога, отправленные графы)."""
    params = {'job_id': 't1', **(params or {})}
    sent = otpravki if otpravki is not None else []
    with tempfile.TemporaryDirectory() as d:
        be = W.ComfyK6Backend()
        be.base = os.path.join(d, 'base')
        os.makedirs(os.path.join(be.base, 'input'))
        os.makedirs(os.path.join(be.base, 'output', '3d'))
        be.proc = types.SimpleNamespace(poll=lambda: None)
        be._vram_watch = lambda stop, box: None

        def fake_urlopen(req, timeout=None):
            if isinstance(req, urllib.request.Request):
                sent.append(json.loads(req.data)['prompt'])
                if vyhod:
                    with open(os.path.join(be.base, 'output', vyhod[0], vyhod[1]), 'w') as f:
                        f.write('итог 380 ' * 200)
                if staryj:
                    with open(os.path.join(be.base, 'output', '3d', 'zzz_chuzhoj_00009_.glb'), 'w') as f:
                        f.write('чужой ' * 400)
                return io.BytesIO(b'{"prompt_id": "p1"}')
            n = len(sent)
            if n <= len(oshibki):
                h = {'status': {'completed': False, 'status_str': 'error', 'messages': [['execution_error', oshibki[n - 1]]]}, 'outputs': {}}
            else:
                outs = {'376': {'images': [{'filename': 'x.png', 'subfolder': '3d', 'type': 'output'}]}}
                if vyhod:
                    outs['380'] = {'3d': [{'filename': vyhod[1], 'subfolder': vyhod[0], 'type': 'output'}]}
                h = {'status': {'completed': True, 'status_str': 'success'}, 'outputs': outs}
            return io.BytesIO(json.dumps({'p1': h}).encode())

        old_u, old_n = urllib.request.urlopen, W.nvidia_smi
        urllib.request.urlopen, W.nvidia_smi = fake_urlopen, lambda: {'memory_total_mib': vram}
        try:
            path = os.path.join(d, 't1.glb')
            try:
                res = be.generate(img or kartinka(), params, path)
            except Exception as e:  # noqa: BLE001 — отказ — часть проверок
                return e, None, sent
            return res, open(path).read(), sent
        finally:
            urllib.request.urlopen, W.nvidia_smi = old_u, old_n


P = W.K6_PROMPT
RULE = json.load(open(T.PUT_C_K6_RULES, encoding='utf-8'))

print('[1] граф воркера = граф владельца')
ok('K6_PROMPT == перевод файла графа владельца (graf_k6.api_k6)', P == G.api_k6())
ok('файл графа владельца — sha правила и воркера', G.K6_UI_SHA == W.K6_UI_SHA == RULE['ui_sha256'])
ok('канонический sha K6_PROMPT == правилу put-c-k6.json', T.graph_canon_sha(P) == RULE['sha256_kanon'], T.graph_canon_sha(P))
ok('коммит пакета узлов: graf_k6 == воркер', G.K6_UI_REF == W.K6_NODES_REF)
izm = json.loads(json.dumps(P))
izm['340']['inputs']['seed'] = 778
ok('смена зерна ломает сумму правила', T.graph_canon_sha(izm) != RULE['sha256_kanon'])

print('[2] настройки графа (таблица утверждений Astra 21.12)')
ok('Control Settings: 1024 (рендер, референс, латент) и 4096 (развёртка, запекание)', P['384:90']['inputs']['value'] == 1024 and P['384:93']['inputs']['value'] == 4096)
ok('рендер/латент/референс берут 1024 из 384:90', all(P[n]['inputs'][k] == ['384:90', 0] for n in ('357', '360', '395') for k in ('width', 'height')))
ok('развёртка и запекание берут 4096 из 384:93', P['356']['inputs']['resolution'] == ['384:93', 0] and P['374']['inputs']['resolution'] == ['384:93', 0])
ok('ветка 1536 (344–346, обход) не исполняется, 341.samples ← 340', not {'344', '345', '346'} & set(P) and P['341']['inputs']['samples'] == ['340', 0])
ok('зёрна и шаги 777/12, 777/20, 777/15, 1/4', [(P[n]['inputs']['seed'], P[n]['inputs']['steps']) for n in ('3', '18', '340', '365')] == [(777, 12), (777, 20), (777, 15), (1, 4)])
ok('Direct3D 1024: разрешение 1024, вход 392 normal_opengl и маска 391:1', P['333']['inputs']['resolution'] == '1024' and P['333']['inputs']['front_image'] == ['392', 0]
   and P['333']['inputs']['front_mask'] == ['391', 1] and P['338']['inputs']['unet_name'] == 'direct3d_v3_1024_int8_convrot.safetensors')
ok('ремеш 1024 и упрощение до 700k граней', P['389']['inputs']['resolution'] == 1024 and P['390']['inputs']['target_face_count'] == 700000)
ok('379.base_color ← 376 (данные идут через сохранение альбедо)', P['379']['inputs']['base_color'] == ['376', 0])
ok('нет записок и узлов вне исполнения', not any(n['class_type'] in ('Note', 'MarkdownNote') for n in P.values()))

print('[3] граф задания: меняются только вход и имена выдачи')
g = W.k6_graph('k6_t1.png', 't1')
diff = sorted(k for k in set(g) | set(P) if g.get(k) != P.get(k))
ok('отличия от K6_PROMPT — только 122, 248, 376, 380 и новый узел маски', diff == ['122', '248', '376', '380', W.K6_MASKA], diff)
ok('вход: наш файл, маска = InvertMask(122:1) (у LoadImage маска = 1 − альфа)', g['122']['inputs']['image'] == 'k6_t1.png' and g[W.K6_MASKA] == {**g[W.K6_MASKA], 'class_type': 'InvertMask', 'inputs': {'mask': ['122', 1]}})
sw = g['248']['inputs']
ok('выбранная графом ветка 248 получает нашу маску, выключатель не тронут', sw['switch'] == P['248']['inputs']['switch'] and sw['on_true' if sw['switch'] else 'on_false'] == [W.K6_MASKA, 0])
ok('в 122/248/376/380 изменены только эти поля', {k for k in g['122']['inputs'] if g['122']['inputs'][k] != P['122']['inputs'][k]} == {'image'}
   and {k for k in g['380']['inputs'] if g['380']['inputs'][k] != P['380']['inputs'][k]} == {'filename_prefix'}
   and {k for k in g['376']['inputs'] if g['376']['inputs'][k] != P['376']['inputs'][k]} == {'filename_prefix'})
ok('K6_PROMPT не испорчен сборкой задания', W.K6_PROMPT == G.api_k6())
os.environ['PIXTEX_K6_VIDY'] = '1'                                  # проба видов (Z116): только новый SaveImage на выходе 370, остальное как без пробы
gv = W.k6_graph('k6_t1.png', 't1')
os.environ.pop('PIXTEX_K6_VIDY')
ok('проба видов: лишь один новый узел K6vidy (SaveImage ← 370), остальное = обычный граф задания', sorted(set(gv) - set(g)) == [W.K6_VIDY] and all(gv[k] == g[k] for k in g)
   and gv[W.K6_VIDY]['class_type'] == 'SaveImage' and gv[W.K6_VIDY]['inputs']['images'] == ['370', 0])
ok('без PIXTEX_K6_VIDY узла видов нет', W.K6_VIDY not in W.k6_graph('k6_t2.png', 't2'))

print('[4] итог — ровно выход 380 этого задания')
res, glb, sent = run_job()
ok('итог взят из истории outputs[380], не новее лежащий чужой GLB', isinstance(res, dict) and glb is not None and glb.startswith('итог 380'), res)
ok('ответ: mode k6, sha графа и файла, коммит узлов, без запасного пути', res.get('mode') == 'k6' and res.get('ui_sha') == W.K6_UI_SHA and res.get('nodes_ref') == W.K6_NODES_REF and 'vnimanie' not in res and len(sent) == 1)
res, _, _ = run_job(vyhod=None)
ok('узел 380 ничего не отдал (пустая сетка) → отказ задания', isinstance(res, RuntimeError) and '380' in str(res), res)
res, _, sent = run_job(img=kartinka(alfa=False))
ok('вход без альфы → отказ до ComfyUI', isinstance(res, RuntimeError) and 'альфа' in str(res) and not sent, res)
res, _, sent = run_job(img=Image.new('RGBA', (32, 32), (0, 0, 0, 0)))
ok('пустая вырезка → отказ до ComfyUI', isinstance(res, RuntimeError) and not sent, res)

print('[5] запасное внимание — только «must be contiguous» на 340')
cont = {'node_id': '340', 'exception_message': 'qkv must be contiguous'}
res, glb, sent = run_job(oshibki=[cont])
ok('340 «must be contiguous» → один повтор, 340.model ← ModelAttentionBackend(338), пометка vnimanie', isinstance(res, dict) and len(sent) == 2 and W.K6_ATT not in sent[0]
   and sent[1][W.K6_ATT]['inputs'] == {'model': [W.K6_D3D_UNET, 0], 'attention': 'pytorch attention'} and sent[1]['340']['inputs']['model'] == [W.K6_ATT, 0] and 'vnimanie' in res, res)
ok('повтор — тот же граф кроме узла внимания', {k for k in set(sent[1]) | set(sent[0]) if sent[1].get(k) != sent[0].get(k)} == {W.K6_ATT, '340'}
   and {k for k in sent[1]['340']['inputs'] if sent[1]['340']['inputs'][k] != sent[0]['340']['inputs'][k]} == {'model'})
res, _, sent = run_job(oshibki=[cont, cont])
ok('и с запасным упал → отказ, третьей отправки нет', isinstance(res, RuntimeError) and len(sent) == 2, res)
res, _, sent = run_job(oshibki=[{'node_id': '365', 'exception_message': 'must be contiguous'}])
ok('та же ошибка на другом узле → отказ без запасного', isinstance(res, RuntimeError) and len(sent) == 1, res)
res, _, sent = run_job(oshibki=[{'node_id': '340', 'exception_message': 'CUDA out of memory'}])
ok('другая ошибка 340 → отказ без запасного', isinstance(res, RuntimeError) and len(sent) == 1, res)
res, _, sent = run_job(oshibki=[cont], vram=24564)
ok('карта < 32 ГБ → отказ, запасной не запускается', isinstance(res, RuntimeError) and len(sent) == 1 and '32' in str(res), res)
os.environ['PIXTEX_K6_ZAPAS'] = '0'
res, _, sent = run_job(oshibki=[cont])
os.environ.pop('PIXTEX_K6_ZAPAS')
ok('PIXTEX_K6_ZAPAS=0 выключает запасной путь', isinstance(res, RuntimeError) and len(sent) == 1, res)

print('[6] веса, узлы, папки')
m = W.ComfyK6Backend()._models('int8')
ut = [(r, f, v) for r, f, v in m if r == W.K6_UT_REPO]
ok('пять файлов UltraTex закреплённой ревизии', sorted(f for _, f, _ in ut) == sorted(W.K6_UT_FILES) and all(v == W.K6_UT_REV for _, _, v in ut) and len(W.K6_UT_REV) == 40)
ok('остальные веса — из списка образа к2 (comfy-d3d) с теми же ревизиями', {x for x in m if x[0] != W.K6_UT_REPO} <= set(W.ComfyD3DBackend()._models('int8')))
imena = {os.path.basename(f) for _, f, _ in m}
nuzhny = {v for n in P.values() for v in n['inputs'].values() if isinstance(v, str) and v.endswith('.safetensors')}
ok('веса воркера = РОВНО файлы, которые грузит граф (12, без лишнего основы)', imena == nuzhny and len(m) == len(imena) == 12, sorted(imena ^ nuzhny))
ok('лишнего основы нет: TRELLIS.2, VAE текстуры, Direct3D 512/1536', not any(x in f for _, f, _ in m for x in ('trellis_2_int8', 'texture_vae', 'v3_512', 'v3_1536')))
try:
    W.ComfyK6Backend()._models('bf16')
    err = None
except RuntimeError as e:
    err = str(e)
ok('k6 не int8 → отказ (в образе только int8)', err is not None and 'int8' in err, err)
old = W.K6_PROMPT
W.K6_PROMPT = {**old, 'x': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'neizvestno.safetensors'}}}
try:
    W.k6_vesa()
    err = None
except RuntimeError as e:
    err = str(e)
finally:
    W.K6_PROMPT = old
ok('файл в графе без источника весов → отказ, а не тихий пропуск', err is not None and 'neizvestno' in err, err)
ok('папка весов файла — та, откуда его грузит узел', all(f.split('/')[0] in ('diffusion_models', 'vae', 'clip_vision', 'geometry_estimation', 'background_removal', 'loras', 'embeddings') for _, f, _ in m))
with tempfile.TemporaryDirectory() as d:
    be = W.ComfyK6Backend()
    be.src, be.base = os.path.join(d, 'src'), os.path.join(d, 'base')
    src_img = os.path.join(d, 'opt', 'ComfyUI-3DPrintNodes')
    os.makedirs(src_img)
    old = W.K6_NODES_SRC, W.ComfyD3DBackend._install
    W.K6_NODES_SRC, W.ComfyD3DBackend._install = src_img, lambda self: None
    calls = []
    be._sh = lambda cmd, what, **kw: calls.append(cmd)
    try:
        os.environ['PIXTEX_K6_FETCH'] = '1'                               # прежний выключатель докачки больше ничего не открывает
        try:
            be._install()
            err = None
        except RuntimeError as e:
            err = str(e)
        os.environ.pop('PIXTEX_K6_FETCH')
        ok('нет узлов в образе → отказ, в сеть не ходим (и с PIXTEX_K6_FETCH=1)', err is not None and 'нужен образ k6' in err and not calls, err)
        with open(os.path.join(d, 'opt', 'REF'), 'w') as f:
            f.write(W.K6_NODES_REF + '\n')
        be._install()
        link = os.path.join(be.base, 'custom_nodes', 'ComfyUI-3DPrintNodes')
        ok('узлы из образа (REF совпал) — ссылка в custom_nodes, без докачки', os.path.islink(link) and os.readlink(link) == src_img and not calls)
        ok('папки models/loras и models/embeddings созданы', all(os.path.isdir(os.path.join(be.base, 'models', s)) for s in ('loras', 'embeddings')))
    finally:
        W.K6_NODES_SRC, W.ComfyD3DBackend._install = old
src_w = open(os.path.join(HERE, 'worker_trellis.py'), encoding='utf-8').read()
k6_kod = src_w[src_w.index('class ComfyK6Backend'):]
k6_kod = k6_kod[:k6_kod.index('\nclass ') if '\nclass ' in k6_kod else len(k6_kod)]
ok('в коде к6 нет докачки: ни PIXTEX_K6_FETCH, ни curl/pip, ни HF_HUB_OFFLINE=0', not any(x in k6_kod for x in ("'PIXTEX_K6_FETCH'", "'curl'", "'pip'", "'HF_HUB_OFFLINE': '0'")))
os.environ.update(MODEL='pixal3d-tex', PIXTEX_SHAPE_FROM='k6')
ok('backend(): pixal3d-tex + PIXTEX_SHAPE_FROM=k6 → ComfyK6Backend', type(W.backend()) is W.ComfyK6Backend)
os.environ['PIXTEX_SHAPE_FROM'] = 'comfy-d3d'
ok('comfy-d3d по-прежнему ComfyD3DBackend', type(W.backend()) is W.ComfyD3DBackend)
for k in ('MODEL', 'PIXTEX_SHAPE_FROM'):
    os.environ.pop(k)

print('[7] сторож драйвера')
DIG = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:' + '0' * 64


def a_(env, **kw):
    return types.SimpleNamespace(model='pixal3d-tex', shape_dir='/x/forma-c', tex_align='fit', worker_env=env, **kw)


ok('k6 с графом воркера → пускаем (куб --shape-dir не мешает)', T.put_c_guard(a_(['PIXTEX_SHAPE_FROM=k6']), env={}) is None)
with tempfile.TemporaryDirectory() as d:
    wp = os.path.join(d, 'worker_trellis.py')
    src = open(os.path.join(HERE, 'worker_trellis.py'), encoding='utf-8').read()
    with open(wp, 'w', encoding='utf-8') as f:
        f.write(src.replace('"seed":777,"steps":15', '"seed":778,"steps":15', 1))
    err = T.put_c_guard(a_(['PIXTEX_SHAPE_FROM=k6']), env={}, worker_py=wp)
    ok('изменённый граф к6 в воркере → отказ', err is not None and 'ОТКАЗ' in err and 'к6' in err, err)
ok('последнее значение решает: k6 затем comfy-vbmv — не к6', not T.put_c_k6(a_(['PIXTEX_SHAPE_FROM=k6', 'PIXTEX_SHAPE_FROM=comfy-vbmv'])))
ok('k6: образ по тегу → отказ', 'digest' in (T.d3d_flags_error([{'align': 'fit'}], {'PIXTEX_SHAPE_FROM': 'k6'}, 'ghcr.io/x:k6') or ''))
ok('k6: образ по digest → пускаем', T.d3d_flags_error([{'align': 'fit'}], {'PIXTEX_SHAPE_FROM': 'k6'}, DIG) is None)
ok('k6: не fit или не int8 → отказ', T.d3d_flags_error([{'align': 'official'}], {'PIXTEX_SHAPE_FROM': 'k6'}, DIG) is not None
   and T.d3d_flags_error([{'align': 'fit'}], {'PIXTEX_SHAPE_FROM': 'k6', 'PIXTEX_COMFY_QUANT': 'bf16'}, DIG) is not None)

print('[8] Dockerfile.k6 = константы воркера')
df = open(os.path.join(HERE, 'Dockerfile.k6'), encoding='utf-8').read()
ok('коммит узлов и папка в образе == K6_NODES_REF / K6_NODES_SRC', df.count(W.K6_NODES_REF) >= 2 and W.K6_NODES_SRC in df and os.path.dirname(W.K6_NODES_SRC) + '/REF' in df)
ok('pymeshfix образа == воркера', W.K6_PYMESHFIX in df)
ok('основа по digest, ENV HF_HUB_OFFLINE=1', re.search(r'ARG BASE=\S+@sha256:[0-9a-f]{64}\n', df) is not None and 'ENV HF_HUB_OFFLINE=1' in df)
ok('основа — образ КОДА pixal3d-bw (весов в нём нет), не образ пробы Direct3D', re.search(r'ARG BASE=\S+@sha256:a87e59f44247ab83ced48d512ff97e989abf06ca8ed282178331e056f26692ec\n', df) is not None)
ok('ComfyUI образа == COMFY_D3D_REF / COMFY_D3D_SRC', df.count(W.COMFY_D3D_REF) >= 2 and W.COMFY_D3D_SRC + '/REF' in df)
kachaet = [x for x in df.split('\nRUN ') if 'hf_hub_download' in x and 'ENV HF_HUB_OFFLINE=1' not in df.split(x)[0]]
v_obraze = {(r, f, v) for x in kachaet for r, f, v in re.findall(r"\('([^']+)', '([^']+\.safetensors)', '([0-9a-f]{40})'\)", x)}
ok('Dockerfile кладёт РОВНО веса графа (k6_vesa) тех же ревизий, лишнего нет', v_obraze == set(W.k6_vesa()), sorted(v_obraze ^ set(W.k6_vesa())))
proverka = df[df.index('ENV HF_HUB_OFFLINE=1'):]
ok('после HF_HUB_OFFLINE=1 сверка всех 12 файлов офлайн', all(f in proverka for _, f, _ in W.k6_vesa()))
flux = [x for x in kachaet if 'flux-2-klein-base-9b_int8_convrot' in x]
ok('flux 8,79 ГиБ — своим слоем: ODIN_FAJL=<его имя>, в слое только он (рецепт 4.3)', len(flux) == 1 and flux[0].startswith('ODIN_FAJL=flux-2-klein-base-9b_int8_convrot.safetensors ')
   and flux[0].count('.safetensors') == 2, flux)
ok('ODIN_FAJL — только у flux', df.count('ODIN_FAJL=') == 1)
ok('код узлов после весов (Р4)', df.index('ComfyUI-3DPrintNodes/archive') > df.rindex('hf_hub_download'))
ok('в образе нет докачки на ноде (PIXTEX_K6_FETCH)', 'PIXTEX_K6_FETCH' not in df)

print('[9] шаг размера каждой сборки build-*-trial.yml читает предел из рецепта и получает число (сборка 50861918132: KeyError max_compressed_gib после публикации)')
import glob  # noqa: E402
import subprocess  # noqa: E402
KOREN = os.path.dirname(os.path.dirname(SCOUT))
predel = json.load(open(os.path.join(SCOUT, 'rules', 'salad-image-recipe.json'), encoding='utf-8'))['predely']['max_compressed_gib']
for wf in sorted(glob.glob(os.path.join(KOREN, '.github', 'workflows', 'build-*-trial.yml'))):
    for kod in re.findall(r'LIM=\$\(python3 -c "([^"]+)"\)', open(wf, encoding='utf-8').read()):
        r = subprocess.run([sys.executable, '-c', kod], cwd=KOREN, capture_output=True, text=True, timeout=30)
        ok(f'{os.path.basename(wf)}: LIM = предел рецепта {predel}', r.returncode == 0 and r.stdout.strip() == str(predel), (r.stdout.strip(), r.stderr.strip()[-200:]))

print('ИТОГ:', 'ошибок 0' if not bad else f'ОШИБОК {bad}')
sys.exit(1 if bad else 0)
