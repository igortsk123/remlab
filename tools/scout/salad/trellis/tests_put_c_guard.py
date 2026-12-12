#!/usr/bin/env python3
"""Тесты сторожа пути С (T-20261209-02-g; владелец TG 4338/4340/4341/4349/4348): шаблон владельца как есть — `pixal3d-tex` только в режиме comfy и с графом шаблона,
«краска по нашей форме» запрещена; ковёр и картина — не в пакет мешей, зеркало идёт.

  python3 tools/scout/salad/trellis/tests_put_c_guard.py
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import types

os.environ['NO_3D_DB'] = '0'            # сторож «ковёр — не 3D» берёт роль из inputs/набора; БД в тесте не трогаем (CI без docker)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', '..')))
import remlab_tmp  # noqa: E402 — временное на диске, не в /tmp (T-20261107-13)
remlab_tmp.use('tests_put_c_guard')
import trellis_trial as T  # noqa: E402

bad = 0
DENY = 'путь С: только шаблон владельца как есть (TG 4338); старый режим запрещён'
COMFY = ['PIXTEX_SHAPE_FROM=comfy', 'PIXTEX_COMFY_QUANT=int8']


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def ns(**kw):
    d = dict(model='trellis2', shape_dir=None, tex_align=None, worker_env=[])
    d.update(kw)
    return types.SimpleNamespace(**d)


def run_main(argv, env=None):
    """main() с подменой argv/окружения; печать — в буфер. Возвращает (код, текст)."""
    old_argv, old_env = sys.argv, dict(os.environ)
    sys.argv = ['trellis_trial.py'] + argv
    os.environ.pop('PUT_C_STARY_REZHIM_TG', None)
    os.environ.update(env or {})
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = T.main()
    except SystemExit as e:
        rc = e.code
    finally:
        sys.argv = old_argv
        os.environ.clear()
        os.environ.update(old_env)
    return rc, buf.getvalue()


def fake_worker(d, graph, name='worker.py'):
    """Воркер-пустышка с графом в той же записи, что в боевом: `COMFY_PROMPT = json.loads(r'''…''')`."""
    p = os.path.join(d, name)
    open(p, 'w', encoding='utf-8').write("X = 1\nCOMFY_PROMPT = json.loads(r'''" + json.dumps(graph, ensure_ascii=False) + "''')\nY = 2\n")
    return p


R = T.put_c_rules()
print('[1] правило put-c-shablon.json')
ok('поля на месте', all(k in R for k in ('shablon_graf', 'sha256', 'sha256_kanon', 'comfy_env', 'zapret_rezhimy', 'tg', 'pochemu', 'obhod_env')), sorted(R))
ok('sha256 и sha256_kanon — 64 hex', all(len(R[k]) == 64 and all(c in '0123456789abcdef' for c in R[k]) for k in ('sha256', 'sha256_kanon')), (R['sha256'], R['sha256_kanon']))
ok('режим pixal3d-tex под сторожем', 'pixal3d-tex' in R['zapret_rezhimy'], R['zapret_rezhimy'])
_graf = os.path.expanduser(R['shablon_graf'])
if os.path.exists(_graf):
    raw = open(_graf, 'rb').read()
    ok('sha256 файла графа совпадает с правилом', hashlib.sha256(raw).hexdigest() == R['sha256'], _graf)
    ok('канонический sha графа из файла == sha256_kanon', T.graph_canon_sha(json.loads(raw)) == R['sha256_kanon'], _graf)
else:
    print(f'  – файл графа вне репо ({R["shablon_graf"]}), сверка sha по файлу пропущена')
import asset_strategy as AS  # noqa: E402
ok('ковёр и картина — плоскости канона asset-strategies', all(AS.strategy(x) == 'procedural_plane' for x in ('ковёр', 'ковер', 'картина')), None)
ok('список «не 3D» — один, в каноне: ковёр и картина (зеркало не отсекается, TG 4348); второго списка в правиле пути С нет', AS.no_3d_roles() == {'ковёр', 'ковер', 'картина'} and 'зеркало' not in AS.no_3d_roles() and 'ploskie_tipy' not in R, (AS.no_3d_roles(), sorted(R)))

print('[2] pixal3d-tex: только comfy и граф шаблона')
with tempfile.TemporaryDirectory() as d:
    G = {'1': {'class_type': 'A', 'inputs': {'x': 1, 'имя': 'я'}}, '2': {'class_type': 'B', 'inputs': {}}}
    RR = dict(R, sha256_kanon=T.graph_canon_sha(G), shablon_graf=os.path.join(d, 'net-takogo.json'))
    good = fake_worker(d, G)
    G2 = json.loads(json.dumps(G))
    G2['1']['inputs']['x'] = 2
    bad_w = fake_worker(d, G2, 'worker2.py')
    nograph = os.path.join(d, 'worker3.py')
    open(nograph, 'w').write('X = 1\n')

    def guard(a, env=None, w=good, rules=RR):
        return T.put_c_guard(a, env or {}, rules, w)

    ok('pixal3d-tex + comfy + граф совпал → пускает', guard(ns(model='pixal3d-tex', worker_env=COMFY)) is None, guard(ns(model='pixal3d-tex', worker_env=COMFY)))
    ok('то же со --shape-dir и --tex-align (как запускает a3) → пускает', guard(ns(model='pixal3d-tex', shape_dir='/x', tex_align='fit', worker_env=COMFY)) is None, None)
    ok('pixal3d-tex БЕЗ comfy → отказ «старый режим запрещён»', DENY in (guard(ns(model='pixal3d-tex', shape_dir='/x', tex_align='fit')) or ''), None)
    ok('pixal3d-tex с другим worker-env, не comfy → отказ', DENY in (guard(ns(model='pixal3d-tex', worker_env=['PIXTEX_SHAPE_FROM=trellis2'])) or ''), None)
    ok('--shape-dir без pixal3d-tex (хоть с comfy) → отказ', DENY in (guard(ns(model='mvpainter', shape_dir='/x', worker_env=COMFY)) or ''), None)
    ok('--tex-align без comfy → отказ', DENY in (guard(ns(tex_align='fit')) or ''), None)
    ok('comfy, граф воркера отличается → отказ «не совпадает»', 'не совпадает с шаблоном владельца' in (guard(ns(model='pixal3d-tex', worker_env=COMFY), w=bad_w) or ''), guard(ns(model='pixal3d-tex', worker_env=COMFY), w=bad_w))
    ok('comfy, в воркере нет графа → отказ', 'нет графа шаблона' in (guard(ns(model='pixal3d-tex', worker_env=COMFY), w=nograph) or ''), None)
    # файл графа на этой машине: sha файла и граф должны совпасть
    gf = os.path.join(d, 'api.json')
    open(gf, 'w', encoding='utf-8').write(json.dumps(G, ensure_ascii=False))
    R_file = dict(RR, shablon_graf=gf, sha256=hashlib.sha256(open(gf, 'rb').read()).hexdigest())
    ok('файл графа есть и совпал → пускает', guard(ns(model='pixal3d-tex', worker_env=COMFY), rules=R_file) is None, None)
    ok('файл графа есть, sha не тот → отказ', 'изменён' in (guard(ns(model='pixal3d-tex', worker_env=COMFY), rules=dict(R_file, sha256='0' * 64)) or ''), None)
    ok('trellis2 / pixal3d без флагов — не трогаем', T.put_c_guard(ns(), {}, RR, good) is None and T.put_c_guard(ns(model='pixal3d'), {}, RR, good) is None, None)
    ok('обход: PUT_C_STARY_REZHIM_TG=номер → пропуск и без comfy', guard(ns(model='pixal3d-tex'), {'PUT_C_STARY_REZHIM_TG': '4999'}) is None, None)
    ok('обход не-число / пусто → отказ остаётся', all(guard(ns(model='pixal3d-tex'), {'PUT_C_STARY_REZHIM_TG': v}) for v in ('да', '', 'abc1')), None)
    ok('граф воркера читается так же, как граф в файле', T.worker_graph(good) == G, None)

rc, out = run_main(['--model', 'pixal3d-tex', '--image', 'x:1'])
ok('main: pixal3d-tex без comfy → код ≠ 0 и текст отказа', rc not in (0, None) and DENY in out, (rc, out))
rc, out = run_main(['--shape-dir', '/x', '--image', 'x:1'])
ok('main: --shape-dir без comfy → код ≠ 0', rc not in (0, None) and DENY in out, (rc, out))
rc, out = run_main(['--tex-align', 'fit', '--image', 'x:1'])
ok('main: --tex-align без comfy → код ≠ 0', rc not in (0, None) and DENY in out, (rc, out))
with tempfile.TemporaryDirectory() as d:          # входы — свои пустые: умолчание --inputs смотрит в ~/remlab-logs, которого в CI нет
    json.dump({}, open(os.path.join(d, 'inputs.json'), 'w'))
    rc, out = run_main(['--model', 'pixal3d-tex', '--shape-dir', '/x', '--image', 'x:1', '--inputs', d], {'PUT_C_STARY_REZHIM_TG': '4999'})
ok('main: обход пишет в лог номер TG', 'PUT_C_STARY_REZHIM_TG=4999' in out and DENY not in out, (rc, out))

print('[3] итог прогона: metrics.mode')
S_ok = {'jobs': [{'sku': 'a:1', 'status': 'done', 'metrics': {'mode': 'comfy_template'}}, {'sku': 'a:2', 'status': 'failed', 'metrics': {}}]}
S_bad = {'jobs': [{'sku': 'a:1', 'status': 'done', 'metrics': {'mode': 'comfy_template'}}, {'sku': 'a:3', 'status': 'done', 'metrics': {'stage_s': {}}}]}
ok('все готовые — comfy_template (упавшие не в счёт) → нарушений нет', T.put_c_summary_errors(S_ok) == [], T.put_c_summary_errors(S_ok))
ok('готовое задание без режима шаблона → нарушение', len(T.put_c_summary_errors(S_bad)) == 1 and 'a:3' in T.put_c_summary_errors(S_bad)[0], T.put_c_summary_errors(S_bad))
with tempfile.TemporaryDirectory() as d:
    p_ok, p_bad = os.path.join(d, 'ok.json'), os.path.join(d, 'bad.json')
    json.dump(S_ok, open(p_ok, 'w'))
    json.dump(S_bad, open(p_bad, 'w'))
    ok('main --check-put-c-summary: чистый итог → 0', run_main(['--check-put-c-summary', p_ok])[0] == 0, None)
    ok('main --check-put-c-summary: не по шаблону → 1', run_main(['--check-put-c-summary', p_bad])[0] == 1, None)

print('[4] плоские типы вне пакета')
inp = {'a:1': {'role': 'ковёр'}, 'a:2': {'role': 'картина'}, 'a:3': {'role': 'зеркало'}, 'a:4': {'role': 'шкаф с зеркальными дверцами'}, 'a:5': {'role': 'диван'}, 'a:6': {}, 'a:7': {'role': 'ковер'}}
keep, skip = T.drop_ploskie(list(inp), inp, {'a:6': {'role': 'картина'}})
ok('ковёр, картина, ковер, картина из набора — отсеяны', keep == ['a:3', 'a:4', 'a:5'] and len(skip) == 4, (keep, skip))
ok('зеркало и шкаф с зеркалом — проходят', 'a:3' in keep and 'a:4' in keep, keep)
ok('строка «<роль> — не 3D (слово владельца), пропущен»', all('— не 3D (слово владельца), пропущен: ' in s for s in skip) and skip[0].startswith('ковёр — не 3D'), skip)
keep2, res2 = T.drop_no_3d_skus(list(inp), inp, {'a:6': {'role': 'картина'}}, lambda s: None)
ok('счётчик пропусков для итога прогона', res2['no_3d_skipped'] == 4 and res2['no_3d_by_role'] == {'ковёр': 1, 'ковер': 1, 'картина': 2} and keep2 == keep, res2)
ok('роли нет нигде — в 3D НЕ отправляется (Codex 10.12), строка и счётчик есть', T.drop_ploskie(['z'], {'z': {}}, {})[0] == [] and T.drop_no_3d_skus(['z'], {'z': {}}, {}, lambda s: None)[1]['no_3d_role_unknown'] == 1, None)
k3, r3 = T.drop_no_3d_skus(['1_9@r2', '1_8'], {'1:9': {'role': 'ковёр'}, '1_8': {'role': 'диван'}}, {}, lambda s: None)
ok('ключ «1:9» из inputs и «1_9@r2» из списка — один товар (ковёр отсеян), диван идёт', k3 == ['1_8'] and r3['no_3d_skipped'] == 1 and r3['no_3d_keys'] == ['1_9@r2'], (k3, r3))
k4, r4 = T.drop_no_3d_skus(['1_9'], {'1:9': {}}, {'1:9': {'role': 'картина'}}, lambda s: None)
ok('роль только в наборе под другим видом ключа — находится (картина отсеяна)', k4 == [] and r4['no_3d_skipped'] == 1, (k4, r4))

print('[5] конвейер 3: режим comfy-vbmv (TG 5491/5495)')
V = ['PIXTEX_SHAPE_FROM=comfy-vbmv']
ok('comfy-vbmv с --shape-dir и графом воркера по правилу → пускает', T.put_c_guard(ns(model='pixal3d-tex', shape_dir='/x', worker_env=V), {}, R) is None, T.put_c_guard(ns(model='pixal3d-tex', shape_dir='/x', worker_env=V), {}, R))
ok('без --shape-dir → отказ', 'shape-dir' in (T.put_c_guard(ns(model='pixal3d-tex', worker_env=V), {}, R) or ''), None)
ok('с --tex-align → отказ', T.put_c_guard(ns(model='pixal3d-tex', shape_dir='/x', tex_align='fit', worker_env=V), {}, R) is not None, None)
ok('граф не тот (другая сумма в правиле) → отказ', 'не совпадает' in (T.put_c_guard(ns(model='pixal3d-tex', shape_dir='/x', worker_env=V), {}, dict(R, vbmv_sha256_kanon='0' * 64)) or ''), None)
ok('версия узлов не та → отказ', 'версия' in (T.put_c_guard(ns(model='pixal3d-tex', shape_dir='/x', worker_env=V), {}, dict(R, vbmv_ext_ref='0' * 40)) or ''), None)
ok('после comfy-vbmv задан другой режим (действует последнее) → отказ', T.put_c_guard(ns(model='pixal3d-tex', shape_dir='/x', worker_env=V + ['PIXTEX_SHAPE_FROM=ours']), {}, R) is not None, None)

print('ИТОГО: ' + ('всё в норме' if not bad else f'провалов {bad}'))
sys.exit(1 if bad else 0)
