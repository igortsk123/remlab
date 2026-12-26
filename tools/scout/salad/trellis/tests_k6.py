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
for _rezhim in (W.K6_ENV, W.K6T_ENV):                               # проба промежуточного (Z116, план пятен v2, шаги 2–4): три новых узла + виды 370, остальное граф задания; без переменной ничего нового
    _g0 = W.k6_graph('k6_t1.png', 't1', _rezhim)
    os.environ['PIXTEX_K6_PROMEZH'] = '1'
    _gp = W.k6_graph('k6_t1.png', 't1', _rezhim)
    os.environ.pop('PIXTEX_K6_PROMEZH')
    _novye = sorted(set(_gp) - set(_g0))
    ok(f'промежуточное ({_rezhim}): новых узлов ровно четыре — 357, 356, 350 и виды 370; остальной граф без изменений', _novye == sorted([W.K6_PRO357, W.K6_PRO356, W.K6_PRO350, W.K6_VIDY]) and all(_gp[k] == _g0[k] for k in _g0))
    ok(f'промежуточное ({_rezhim}): узлы читают 357/356/350/370 и пишут в 3d/k6_<job>_*, не в итоговый файл',
       _gp[W.K6_PRO357]['inputs']['images'] == ['357', 0] and _gp[W.K6_PRO356]['inputs']['mesh'] == ['356', 0] and _gp[W.K6_PRO350]['inputs']['mesh'] == ['350', 0] and _gp[W.K6_VIDY]['inputs']['images'] == ['370', 0]
       and all(_gp[k]['inputs']['filename_prefix'].startswith('3d/k6_t1_') for k in (W.K6_PRO357, W.K6_PRO356, W.K6_PRO350)) and _gp[W.K6_SAVE] == _g0[W.K6_SAVE])
    ok(f'без PIXTEX_K6_PROMEZH промежуточных узлов нет ({_rezhim})', not ({W.K6_PRO357, W.K6_PRO356, W.K6_PRO350} & set(_g0)))
import tempfile as _tf                                              # zip: виды + промежуточное из истории ComfyUI; нет узла в истории — пропуск, без ошибки
with _tf.TemporaryDirectory() as _d:
    for _p, _b in (('output/v0.png', b'a'), ('output/n0.png', b'b'), ('output/3d/uv.glb', b'c'), ('output/3d/f.glb', b'd')):
        os.makedirs(os.path.dirname(os.path.join(_d, _p)), exist_ok=True)
        open(os.path.join(_d, _p), 'wb').write(_b)
    _h = {'outputs': {W.K6_VIDY: {'images': [{'filename': 'v0.png', 'subfolder': '', 'type': 'output'}]},
                      W.K6_PRO357: {'images': [{'filename': 'n0.png', 'subfolder': '', 'type': 'output'}]},
                      W.K6_PRO356: {'3d': [{'filename': 'uv.glb', 'subfolder': '3d', 'type': 'output'}]},
                      W.K6_PRO350: {'3d': [{'filename': 'f.glb', 'subfolder': '3d', 'type': 'output'}]}}}
    import io as _io
    import zipfile as _zf
    _z = _zf.ZipFile(_io.BytesIO(W.k6_vidy_zip(_d, 'j', _h)))
    ok('zip видов: vid0 + нормали n357_0 + сетка uv356 + форма forma350', sorted(_z.namelist()) == ['forma350.glb', 'n357_0.png', 'uv356.glb', 'vid0.png'] and _z.read('uv356.glb') == b'c' and _z.read('forma350.glb') == b'd')
    _h2 = {'outputs': {W.K6_VIDY: _h['outputs'][W.K6_VIDY]}}                  # нет промежуточных узлов в истории — только виды, без ошибки
    ok('zip видов без промежуточных узлов в истории: только vid0', sorted(_zf.ZipFile(_io.BytesIO(W.k6_vidy_zip(_d, 'j', _h2))).namelist()) == ['vid0.png'])
for _rezhim in (W.K6_ENV, W.K6T_ENV):                               # проба внимания UltraTex (Z116, совет Astra №1): меняет только 368/367, без переменной — граф как есть
    _g0 = W.k6_graph('k6_t1.png', 't1', _rezhim)
    os.environ['PIXTEX_K6_UT_ATT'] = '50'
    _g50 = W.k6_graph('k6_t1.png', 't1', _rezhim)
    os.environ['PIXTEX_K6_UT_ATT'] = 'off'
    _goff = W.k6_graph('k6_t1.png', 't1', _rezhim)
    _plohie = []
    for _v in ('0', '101', 'полное', '5.5'):
        os.environ['PIXTEX_K6_UT_ATT'] = _v
        try:
            W.k6_graph('k6_t1.png', 't1', _rezhim)
            _plohie.append(_v)
        except ValueError:
            pass
    os.environ.pop('PIXTEX_K6_UT_ATT')
    ok(f'{_rezhim}: без PIXTEX_K6_UT_ATT внимание UltraTex как в графе (368 keep 20, 367 ← 368)', _g0['368']['inputs']['selection.keep_percent'] == P['368']['inputs']['selection.keep_percent'] == 20
       and _g0['367']['inputs']['model'] == ['368', 0])
    ok(f'{_rezhim}: PIXTEX_K6_UT_ATT=50 — меняется лишь keep_percent узла 368', sorted(k for k in _g0 if _g0[k] != _g50.get(k)) == ['368']
       and {a for a in _g0['368']['inputs'] if _g0['368']['inputs'][a] != _g50['368']['inputs'][a]} == {'selection.keep_percent'} and _g50['368']['inputs']['selection.keep_percent'] == 50)
    ok(f'{_rezhim}: PIXTEX_K6_UT_ATT=off — узла 368 нет, 367 берёт модель прямо из 363, остальное как есть', '368' not in _goff and _goff['367']['inputs']['model'] == ['363', 0]
       and sorted(k for k in set(_g0) | set(_goff) if _g0.get(k) != _goff.get(k)) == ['367', '368'])
    ok(f'{_rezhim}: кривое значение PIXTEX_K6_UT_ATT — ошибка, а не тихий граф', not _plohie, _plohie)
    os.environ['PIXTEX_K6_UT_PAD'] = '16'                           # проба запаса развёртки (Z116, круг 1 Astra п.1): меняет только padding узла 356
    _gp = W.k6_graph('k6_t1.png', 't1', _rezhim)
    os.environ['PIXTEX_K6_UT_ORBIT'] = '6'                          # проба камер (п.2): count узла 355 и batch_size узла 360 = count + 2
    os.environ.pop('PIXTEX_K6_UT_PAD')
    _go = W.k6_graph('k6_t1.png', 't1', _rezhim)
    _plohie = []
    for _env, _vv in (('PIXTEX_K6_UT_PAD', '0'), ('PIXTEX_K6_UT_PAD', '65'), ('PIXTEX_K6_UT_PAD', '1.5'), ('PIXTEX_K6_UT_PAD', 'много'),
                      ('PIXTEX_K6_UT_ORBIT', '3'), ('PIXTEX_K6_UT_ORBIT', '13'), ('PIXTEX_K6_UT_ORBIT', '4.5'), ('PIXTEX_K6_UT_ORBIT', 'все')):
        os.environ.pop('PIXTEX_K6_UT_PAD', None)
        os.environ['PIXTEX_K6_UT_ORBIT'] = '6' if _env == 'PIXTEX_K6_UT_PAD' else _vv
        if _env == 'PIXTEX_K6_UT_PAD':
            os.environ[_env] = _vv
        try:
            W.k6_graph('k6_t1.png', 't1', _rezhim)
            _plohie.append(f'{_env}={_vv}')
        except ValueError:
            pass
    os.environ.pop('PIXTEX_K6_UT_ORBIT')
    os.environ.pop('PIXTEX_K6_UT_PAD', None)
    ok(f'{_rezhim}: без PIXTEX_K6_UT_PAD/ORBIT запас 1, камеры 4+полюса, батч 6 (как в графе)', _g0['356']['inputs']['padding'] == P['356']['inputs']['padding'] == 1
       and _g0['355']['inputs']['count'] == 4 and _g0['360']['inputs']['batch_size'] == 6 and _g0['355']['inputs']['poles'] == 'top and bottom')
    ok(f'{_rezhim}: PIXTEX_K6_UT_PAD=16 — меняется лишь padding узла 356', sorted(k for k in _g0 if _g0[k] != _gp.get(k)) == ['356']
       and {a for a in _g0['356']['inputs'] if _g0['356']['inputs'][a] != _gp['356']['inputs'][a]} == {'padding'} and _gp['356']['inputs']['padding'] == 16)
    ok(f'{_rezhim}: PIXTEX_K6_UT_ORBIT=6 — меняются лишь count узла 355 и batch_size узла 360 (= 8)', sorted(k for k in _g0 if _g0[k] != _go.get(k)) == ['355', '360']
       and _go['355']['inputs']['count'] == 6 and _go['360']['inputs']['batch_size'] == 8
       and {a for a in _g0['355']['inputs'] if _g0['355']['inputs'][a] != _go['355']['inputs'][a]} == {'count'})
    ok(f'{_rezhim}: кривое значение PIXTEX_K6_UT_PAD/ORBIT — ошибка, а не тихий граф', not _plohie, _plohie)

print('[3б] проба запаса и камер (Z116): узел 356 не тот → ошибка; пометка в результате (замечания приёмки r5)')
_rezhim_p = _rezhim
os.environ['PIXTEX_K6_UT_PAD'] = '16'
_g_plohoj = W.k6_graph('k6_t1.png', 't1', _rezhim_p)
os.environ.pop('PIXTEX_K6_UT_PAD')
os.environ['PIXTEX_K6_UT_PAD'] = '16'
_g_plohoj['356']['class_type'] = 'DrugojUzel'
try:
    W.k6_ut_zapas(_g_plohoj)
    _oshibka356 = None
except RuntimeError as e:
    _oshibka356 = str(e)
ok('PIXTEX_K6_UT_PAD: узел 356 не UnwrapMesh → RuntimeError с номером узла, а не тихий граф', _oshibka356 is not None and '356' in _oshibka356, _oshibka356)
_g_bez_pad = W.k6_graph('k6_t1.png', 't1', _rezhim_p)
del _g_bez_pad['356']['inputs']['padding']
try:
    W.k6_ut_zapas(_g_bez_pad)
    _oshibka_pad = None
except RuntimeError as e:
    _oshibka_pad = str(e)
ok('PIXTEX_K6_UT_PAD: у узла 356 нет padding → RuntimeError', _oshibka_pad is not None, _oshibka_pad)
os.environ.pop('PIXTEX_K6_UT_PAD')
os.environ['PIXTEX_K6_UT_PAD'] = '16'
os.environ['PIXTEX_K6_UT_ORBIT'] = '6'
_res_p, _glb_p, _sent_p = run_job()
os.environ.pop('PIXTEX_K6_UT_PAD')
os.environ.pop('PIXTEX_K6_UT_ORBIT')
ok('проба: ut_zapas и ut_orbita идут в результат задания (проба не сходит за бой)', isinstance(_res_p, dict) and _res_p.get('ut_zapas') == '16' and _res_p.get('ut_orbita') == '6', _res_p)
_res_b, _glb_b, _sent_b = run_job()
ok('без проб в результате нет ut_zapas / ut_orbita', isinstance(_res_b, dict) and 'ut_zapas' not in _res_b and 'ut_orbita' not in _res_b, _res_b)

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

print('[8т] конвейер 6т (Z116, TG 5155/5158): форма TRELLIS.2 выключателем шаблона владельца, остальное — граф к6')
P6, P6T, CP = W.k6_prompt('k6'), W.k6_prompt('k6t'), W.COMFY_PROMPT
ok('k6_prompt("k6") == K6_PROMPT, к6 не тронут', P6 == W.K6_PROMPT and W.k6_graph('a.png', 'j') == W.k6_graph('a.png', 'j', 'k6'))
ok('к6т: узлы Pixal3D 298/319 убраны, 299/40 — из шаблона владельца как есть', set(P6) ^ set(P6T) == {'298', '319', '299', '40'} and P6T['299'] == CP['299'] and P6T['40'] == CP['40']
   and P6T['299']['class_type'] == 'Trellis2Conditioning' and P6T['40']['inputs']['unet_name'] == 'trellis_2_int8_convrot.safetensors')
ok('замена = выключатель 316 шаблона: 314/315 (условие) и 318 (модель) в положении TRELLIS дают 299/40', CP['314']['inputs']['on_true'] == ['299', 0] and CP['315']['inputs']['on_true'] == ['299', 1]
   and CP['318']['inputs']['on_true'] == ['40', 0] and CP['314']['inputs']['on_false'] == ['298', 0] and CP['318']['inputs']['on_false'] == ['319', 0])


def _bez_ssylok(g, zamena):
    return {k: {**v, 'inputs': {a: ([zamena.get(b[0], b[0]), b[1]] if isinstance(b, list) and len(b) == 2 else b) for a, b in v['inputs'].items()}} for k, v in g.items() if k not in zamena}


ok('прочие узлы к6т == к6 (настройки шагов, cfg, сдвиг, сиды, Direct3D, UltraTex — по графу владельца), ссылки переведены 298→299, 319→40',
   _bez_ssylok(P6, W.K6T_ZAMENA) == {k: v for k, v in P6T.items() if k not in ('299', '40')})
ok('в к6т ни одной ссылки на Pixal3D', not any(isinstance(b, list) and b and b[0] in ('298', '319') for n in P6T.values() for b in n['inputs'].values())
   and 'Pixal3DConditioning' not in {n['class_type'] for n in P6T.values()})
ok('классы узлов к6т = к6 − Pixal3DConditioning + Trellis2Conditioning (нового покраса и переноса фото нет)',
   {n['class_type'] for n in P6T.values()} == ({n['class_type'] for n in P6.values()} - {'Pixal3DConditioning'}) | {'Trellis2Conditioning'})
ok('шаги/cfg пробоотборников формы те же, что у к6', all(P6T[n]['inputs'][k] == P6[n]['inputs'][k] for n in ('3', '18') for k in ('steps', 'cfg', 'seed', 'sampler_name', 'scheduler')))
gt = W.k6_graph('a.png', 'j', 'k6t')
ok('граф задания к6т: вход и маска как у к6', gt[W.K6_VHOD]['inputs']['image'] == 'a.png' and W.K6_MASKA in gt and '299' in gt and '298' not in gt)
vt, v6 = W.k6_vesa('k6t'), W.k6_vesa('k6')
ok('веса к6т = веса к6, Pixal3D int8 → TRELLIS.2 int8 ревизии шаблона', set(v6) ^ set(vt) == {('Comfy-Org/Pixal3D', 'diffusion_models/pixal3d_int8_convrot.safetensors', W.K6_REVS['Comfy-Org/Pixal3D']),
   ('Comfy-Org/TRELLIS.2', 'diffusion_models/trellis_2_int8_convrot.safetensors', W.COMFY_REVS['Comfy-Org/TRELLIS.2'])} and len(vt) == 12)
imena_t = {v for n in P6T.values() for v in n['inputs'].values() if isinstance(v, str) and v.endswith('.safetensors')}
ok('веса к6т = РОВНО файлы графа к6т', {os.path.basename(f) for _, f, _ in vt} == imena_t)
st = W.k6_vesa_sha('k6t')
ok('sha256 для всех 12 весов к6т; K6_SHA256 к6 без лишних записей', len(st) == 12 and set(W.K6_SHA256) == {(r, f) for r, f, _ in v6} and all(len(x[3]) == 64 for x in st))
ok('ComfyK6TBackend: режим k6t, веса к6т, только int8', W.ComfyK6TBackend.REZHIM == 'k6t' and W.ComfyK6TBackend()._models('int8') == vt and W.ComfyK6Backend()._models('int8') == v6)
try:
    W.k6_prompt('k7')
    err = None
except ValueError as e:
    err = str(e)
ok('неизвестный режим → ошибка, не тихий к6', err is not None and 'k7' in err, err)
old = W.K6_PROMPT
W.K6_PROMPT = {k: v for k, v in old.items() if k != '298'}
try:
    W.k6t_prompt()
    err = None
except RuntimeError as e:
    err = str(e)
finally:
    W.K6_PROMPT = old
ok('граф к6 сменился (нет 298) → к6т отказывает, а не тихо собирает', err is not None and '298' in err, err)
os.environ.update(MODEL='pixal3d-tex', PIXTEX_SHAPE_FROM='k6t')
ok('backend(): pixal3d-tex + PIXTEX_SHAPE_FROM=k6t → ComfyK6TBackend', type(W.backend()) is W.ComfyK6TBackend)
for k in ('MODEL', 'PIXTEX_SHAPE_FROM'):
    os.environ.pop(k)
ok('k6t: сторож пускает при графе к6 и шаблоне владельца', T.put_c_guard(a_(['PIXTEX_SHAPE_FROM=k6t']), env={}) is None and T.put_c_k6_rezhim(a_(['PIXTEX_SHAPE_FROM=k6t'])) == 'k6t')
with tempfile.TemporaryDirectory() as d:
    wp = os.path.join(d, 'worker_trellis.py')
    src = open(os.path.join(HERE, 'worker_trellis.py'), encoding='utf-8').read()
    i_cp = src.index("COMFY_PROMPT = json.loads(r" + "'" * 3)
    j_cp = src.index('"seed": 56', i_cp) if '"seed": 56' in src[i_cp:] else src.index('"seed":56', i_cp)
    with open(wp, 'w', encoding='utf-8') as f:
        f.write(src[:j_cp] + src[j_cp:].replace('56', '57', 1))
    err_t = T.put_c_guard(a_(['PIXTEX_SHAPE_FROM=k6t']), env={}, worker_py=wp)
    err_6 = T.put_c_guard(a_(['PIXTEX_SHAPE_FROM=k6']), env={}, worker_py=wp)
    ok('изменённый шаблон COMFY_PROMPT → к6т отказ (узлы TRELLIS.2 из него), к6 — пускаем', err_t is not None and 'ОТКАЗ' in err_t and err_6 is None, (err_t, err_6))
ok('k6t: образ по тегу → отказ; по digest → пускаем; не int8 → отказ', 'digest' in (T.d3d_flags_error([{'align': 'fit'}], {'PIXTEX_SHAPE_FROM': 'k6t'}, 'ghcr.io/x:k6t') or '')
   and T.d3d_flags_error([{'align': 'fit'}], {'PIXTEX_SHAPE_FROM': 'k6t'}, DIG) is None
   and T.d3d_flags_error([{'align': 'fit'}], {'PIXTEX_SHAPE_FROM': 'k6t', 'PIXTEX_COMFY_QUANT': 'bf16'}, DIG) is not None)

dft = open(os.path.join(HERE, 'Dockerfile.k6t'), encoding='utf-8').read()
kachaet_t = [x for x in dft.split('\nRUN ') if 'hf_hub_download' in x and 'ENV HF_HUB_OFFLINE=1' not in dft.split(x)[0]]
v_obraze_t = {(r, f, v) for x in kachaet_t for r, f, v in re.findall(r"\('([^']+)', '([^']+\.safetensors)', '([0-9a-f]{40})'\)", x)}
ok('Dockerfile.k6t кладёт РОВНО веса графа к6т (k6_vesa("k6t")), Pixal3D int8 нет', v_obraze_t == set(vt) and 'pixal3d_int8' not in dft, sorted(v_obraze_t ^ set(vt)))
prov_t = dft[dft.index('ENV HF_HUB_OFFLINE=1'):]
ok('Dockerfile.k6t: после HF_HUB_OFFLINE=1 сверка всех 12 файлов к6т офлайн', all(f in prov_t for _, f, _ in vt))
_kod_df = lambda t: [x for x in t.splitlines() if not x.startswith('#') and 'hf_hub_download' not in x and not x.startswith('RUN { echo')]
ok('Dockerfile.k6t = Dockerfile.k6 во всём, кроме весов и описания (основа, ComfyUI, узлы, pymeshfix, офлайн)', _kod_df(dft) == _kod_df(df), [x for x in set(_kod_df(dft)) ^ set(_kod_df(df))][:4])
ok('слой TRELLIS.2 int8 ≤ 5,2 ГиБ (рецепт) и без пометки ODIN_FAJL', W.K6T_SHA256[('Comfy-Org/TRELLIS.2', 'diffusion_models/trellis_2_int8_convrot.safetensors')][1] / 2 ** 30 <= 5.2 and dft.count('ODIN_FAJL=') == 1)
wft = open(os.path.join(HERE, '..', '..', '..', '..', '.github', 'workflows', 'build-k6t-trial.yml'), encoding='utf-8').read()
ok('сборка к6т: только пуш в trial/k6t, свой тег :k6t, проверка образа в режиме k6t', "branches: ['trial/k6t']" in wft and "refs/heads/trial/k6t'" in wft and 'mesh-pixal3d-trial:k6t\n' in wft
   and '-e PIXTEX_SHAPE_FROM=k6t' in wft and 'Dockerfile.k6t' in wft and "'tools/scout/salad/trellis/Dockerfile.k6'" not in wft)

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
