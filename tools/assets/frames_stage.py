#!/usr/bin/env python3
"""Шаг конвейера «08-frames» (T-20261123-26/1, П1.154): кадры страницы «как сейчас» / «с материалом» / маска — вход ворот цвета этапа 9 (`09.frame_gate`).

ЗАЧЕМ. Ворота кадра (`frame_gate.py`, решение реестра этапа 9) читают `<run>/<sku>/08-frames/{now,mat,mask}.png`; без этого шага кадров не было, и решение у всех товаров
оставалось «не измерено». Шаг делает кадры тем же просмотрщиком, что страница (model-viewer, нейтральный свет), в лёгких копиях, как их получит покупатель.

Что делает (всё — по `frame_render` в data/flat3d/material-recipes.json; чисел камеры/света в коде нет):
  1. 07-fill/filled.glb и 08-material/material.glb → лёгкие копии `runtime_mesh.build_light` (лестница веса ≤5 МБ) в `08-frames/work/`;
  2. азимут камеры = азимут фото этапа 4 (06-visible/check.json: extra.camera.az), округлён до 90°; нет азимута — запасной из правил, пометка в check.json;
  3. `render_frames.js` (Playwright + model-viewer; 3 вида: now, mat, mask — маска = 07 на прозрачном фоне) → now.png, mat.png, mask.png;
  4. `check.json` этапа: passed = кадры сняты и измеримы (ворота можно считать); цвета не сравнивает — это решение этапа 9 (один источник порогов).
Сбой съёмки (нет node/chromium/сети, лёгкая копия не влезла в вес, потеряла карты материала, таймаут) — `passed=False` с причиной, картинки не пишутся; этап 9 видит «нет кадров» → uncertain,
итог товара не ломается. Рабочая папка `work/` (лёгкие копии, spec) удаляется после шага — в папке товара остаются только кадры и check.json (`keep_work` в правилах оставляет её).
Запуск: python tools/assets/frames_stage.py stage --run RUN --sku SKU [--node node]      Каждый шаг тяжёлый (Chromium+swiftshader ≈ 2 ядра, ≤1 ГБ) — в конвейере идёт под heavy-slot.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import frame_gate as FG  # noqa: E402
import material_stage as MS  # noqa: E402

STAGE_FILES = FG.FILES                                   # now.png, mat.png, mask.png
JS = os.path.join(HERE, 'render_frames.js')
TAGS = ('now', 'mat', 'mask')


def _paint_stage():
    return MS._paint_stage()


def load_rules(recipes: dict | None = None) -> dict:
    r = (recipes or MS.load_recipes())
    return r['frame_render']


def theta_for(sku_dir: str, fr: dict) -> tuple[int, str]:
    """Азимут вида: камера фото (этап 4) из check.json этапа 6, округлённая до `theta_snap_deg`; нет — `theta_default_deg`. → (градусы 0..359, откуда)."""
    cam = fr['camera']
    rel, _, key = cam['theta_from'].partition('#')
    try:
        with open(os.path.join(sku_dir, rel), encoding='utf-8') as f:
            d = json.load(f)
        for k in key.split('.'):
            d = d[k]
        az = float(d)
        snap = float(cam['theta_snap_deg'])
        return int(round(az / snap) * snap) % 360, 'camera_az'
    except (OSError, ValueError, KeyError, TypeError):
        return int(cam['theta_default_deg']) % 360, 'default'


def orbit_of(fr: dict, theta: int) -> str:
    c = fr['camera']
    return f"{theta}deg {c['polar_deg']}deg {c['radius']}"


def build_spec(fr: dict, out: str, glbs: dict, theta: int) -> dict:
    """spec для render_frames.js: виды now/mat (белый фон) и mask (то же, что now, на прозрачном)."""
    views = [{'tag': 'now', 'glb': glbs['now'], 'transparent': False}, {'tag': 'mat', 'glb': glbs['mat'], 'transparent': False},
             {'tag': 'mask', 'glb': glbs['now'], 'transparent': True}]
    return {'out': out, 'orbit': orbit_of(fr, theta), 'light': fr['light'], 'viewer': fr['viewer'], 'libs': {k: v for k, v in fr['libs'].items() if not k.startswith('_')},
            'chromium_args': fr['chromium_args'], 'views': views}


def light_copy(src: str, dst: str, fr: dict) -> dict:
    """Лёгкая копия как у сайта (build_light, лестница веса). → {ok, bytes, maps}; maps — есть ли в копии карты материала (metallicRoughness/sheen/transmission/...)."""
    import runtime_mesh as RM
    data = open(src, 'rb').read()
    res = RM.build_light(data, dst, int(fr['light_copy']['size']), int(fr['light_copy']['quality']), 0.0, False, RM.weight_rule())
    return {'ok': bool(res['ok']), 'bytes': res.get('bytes', 0), 'kind': res.get('kind', ''), 'probs': res.get('probs', []), 'src_maps': glb_has_material_maps(data),
            'maps': glb_has_material_maps(open(dst, 'rb').read()) if res['ok'] and os.path.exists(dst) else False}


def glb_has_material_maps(data: bytes) -> bool:
    """В GLB есть карта материала (кроме цвета)? — metallicRoughness / normal / occlusion / emissive или текстуры в расширениях (sheen, transmission, ...)."""
    import runtime_mesh as RM
    js, _ = RM.parse_glb(data)
    base = set()
    other = set()

    def walk(node, top):
        if isinstance(node, dict):
            for k, v in node.items():
                if k.endswith('Texture') and isinstance(v, dict) and 'index' in v:
                    (base if (top and k == 'baseColorTexture') else other).add(v['index'])
                else:
                    walk(v, False)
        elif isinstance(node, list):
            for v in node:
                walk(v, False)
    for m in js.get('materials', []):
        walk(m.get('pbrMetallicRoughness') or {}, True)
        walk({k: v for k, v in m.items() if k != 'pbrMetallicRoughness'}, False)
    return bool(other)


def run_node(spec_path: str, timeout: int, node: str = 'node') -> dict:
    exe = shutil.which(node) or node
    t0 = time.time()
    try:
        p = subprocess.run([exe, JS, spec_path], capture_output=True, text=True, timeout=timeout)
        return {'rc': p.returncode, 'tail': (p.stdout + p.stderr)[-500:], 'seconds': round(time.time() - t0, 1)}
    except FileNotFoundError:
        return {'rc': 127, 'tail': f'нет {node} (Node.js) на машине', 'seconds': 0.0}
    except subprocess.TimeoutExpired:
        return {'rc': 124, 'tail': f'таймаут {timeout} с', 'seconds': round(time.time() - t0, 1)}


def stage(run: str, sku: str, recipes: dict | None = None, light_fn=None, render_fn=None, node: str = 'node') -> dict:
    """Весь шаг. `light_fn(src, dst, fr)` и `render_fn(spec_path, timeout)` подменяются тестами. Возвращает записанный check.json."""
    t0 = time.time()
    ps = _paint_stage()
    rec = recipes or MS.load_recipes()
    fr, fg = rec['frame_render'], rec['frame_gate']
    sdir = ps.stage_dir(run, sku, fr['stage'])
    sku_dir = os.path.dirname(sdir)
    work = os.path.join(sdir, 'work')
    outputs: list = []

    def done(passed: bool, reason: str = '', **extra):
        if not fr.get('keep_work') and os.path.isdir(work):
            shutil.rmtree(work, ignore_errors=True)                               # лёгкие копии и spec — рабочие файлы шага; в папке товара остаются кадры и check.json
        return ps.write_check(sdir, fr['stage'], sku, passed=passed, reason=reason, seconds=time.time() - t0, outputs=outputs,
                              metric=extra.pop('metric', None), **extra)

    for f in STAGE_FILES:                                                          # прежние кадры не оставляем: свежий прогон или никаких
        if os.path.exists(os.path.join(sdir, f)):
            os.remove(os.path.join(sdir, f))
    src = {k: os.path.join(sku_dir, v) for k, v in fr['sources'].items()}
    miss = [v for v in src.values() if not os.path.exists(v)]
    if miss:
        return done(False, 'нет входа: ' + ', '.join(os.path.relpath(m, sku_dir) for m in miss))
    os.makedirs(work, exist_ok=True)
    light = {}
    for k in ('now', 'mat'):
        dst = os.path.join(work, k + '.glb')
        try:
            light[k] = (light_fn or light_copy)(src[k], dst, fr)
        except Exception as e:
            return done(False, f'лёгкая копия {k} не собрана: {type(e).__name__}: {str(e)[:160]}')
        if not light[k]['ok']:
            return done(False, f"лёгкая копия {k} не собрана ({light[k].get('kind') or 'вес'}): {'; '.join(map(str, light[k].get('probs') or []))[:160]}", light=light)
    if light['mat']['src_maps'] and not light['mat']['maps']:                      # копия потеряла карты, которые положил этап 08 — кадр не показал бы материал
        return done(False, 'лёгкая копия «с материалом» потеряла карты материала (runtime_mesh не сохраняет их): кадр не показал бы то, что делает шаг 08', light=light)
    theta, theta_src = theta_for(sku_dir, fr)
    spec = build_spec(fr, sdir, {k: os.path.join(work, k + '.glb') for k in ('now', 'mat')}, theta)
    spec_path = os.path.join(work, 'spec.json')
    with open(spec_path, 'w', encoding='utf-8') as f:
        json.dump(spec, f, ensure_ascii=False, indent=1)
    r = (render_fn or (lambda sp, to: run_node(sp, to, node)))(spec_path, int(fr['render_timeout_s']))
    got = FG.gate_dir(sdir, fg)                                                    # кадры на месте и измеримы? (цвет не судим — решение этапа 9)
    notes = {}
    rj = os.path.join(sdir, 'render.json')
    if os.path.exists(rj):
        try:
            notes = json.load(open(rj, encoding='utf-8'))
        except ValueError:
            pass
        os.remove(rj)
    extra = {'theta': theta, 'theta_src': theta_src, 'orbit': spec['orbit'], 'light': light, 'render': {k: r.get(k) for k in ('rc', 'seconds')}, 'render_notes': (notes.get('notes') or [])[:5]}
    if r.get('rc') != 0 or got['status'] == 'missing':
        for f in STAGE_FILES:                                                      # частичные кадры не оставляем: ворота прочтут «нет кадров»
            if os.path.exists(os.path.join(sdir, f)):
                os.remove(os.path.join(sdir, f))
        why = r.get('tail') if r.get('rc') != 0 else got['reason']
        return done(False, f"кадры не сняты (rc {r.get('rc')}): {str(why).strip()[:200]}", **extra)
    outputs.extend(STAGE_FILES)
    return done(True, '', metric={'name': 'mask_px', 'value': got['mask_px']}, frame='mat.png', **extra)


def main(argv: list) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('stage')
    s.add_argument('--run', required=True)
    s.add_argument('--sku', required=True)
    s.add_argument('--node', default='node')
    a = ap.parse_args(argv)
    doc = stage(a.run, a.sku, node=a.node)
    print(json.dumps({'passed': doc['passed'], 'reason': doc['reason'], 'seconds': doc['seconds']}, ensure_ascii=False))
    return 0 if doc['passed'] else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
