"""Сторож камер (Z87, 23.12, директор ❓4): правило страницы «глаз не ближе 60 см к мебели выше 40 см» = правило рендера, число одно, подмена камеры рендером видна заранее.

1. Числа: `CAM_RENDER_CLEAR` / `CAM_RENDER_OBS_MIN` страницы (`flat215-demo/index.html`, блок CAMFIT) = `shell_geom.CLEAR_CM` / `OBS_MIN_CM` (страница — JS и Python не читает, поэтому сверка тестом);
   поза v3 сторожа (глаз, наклон) = `draft_render.PHOTO_POSE_V3`.
2. Сторож на малых примерах: шкаф в 26 см — подмена с причиной; 100 см — нет; ковёр и низкая кровать (34 см) не помеха; рендер и сторож одной функцией (`shell_geom.fit_cams` двигает ровно те камеры).
3. Живая страница: CAMFIT (node) по 11 фикстурам /demo, первый вариант каждой → пара камер → `cam_guard.replaced`. Правило страницы не ухудшает число подмен «мебель ближе 60 см» (с ним ≤ без него) и
   держит потолок `MAX_CLEAR`. Сегодня это 13 из 22 с правилом и без него: жёсткий фильтр сталкивается с правилами владельца (прихожая ≤100 см от двери, «стол целиком»), см. комментарий у константы.

    python tools/scout/tests/test_cam_guard.py"""
import json
import math
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'cycles_probe'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_cam_guard')   # временный .mjs — в REMLAB_TMP, не в /tmp (test_tmp_hygiene)
import cam_guard as CG  # noqa: E402
import shell_geom as SG  # noqa: E402

FIXTURES = ['demo-bedroom-1-1105', 'demo-bedroom-1-one-1107', 'demo-bedroom-2-one-1107', 'demo-bedroom-2-garderob-1220', 'demo-layouts-neo-0711', 'demo-layouts-1710',
            'demo-layouts-one-0211', 'demo-living-glavnoe-007-1221', 'demo-living-glavnoe-067-1221', 'demo-living-sofa-u-dveri-1221', 'demo-hall-1107']
MAX_CLEAR = 13      # ПОТОЛОК, не цель: «мебель ближе 60 см» на камерах первых вариантов 11 фикстур (23.12 Z87: 13 из 22, с правилом страницы и без него одинаково).
                    # Жёсткий фильтр 60 см (36→22 камер из 50 по трём вариантам) ломает правила владельца: вид 1 в прихожей ≤100 см от двери (demo-cams-hall, 3 теста),
                    # «стол целиком» в гостиной и кровать в спальне 1 (demo-cams-v2 — 11 тестов, demo-cams-pair — 1) → страница берёт 60 см, только пока не хуже по ступени. Цель 0 — после решения ❓6.
MAX_VIEW = 2        # ПОТОЛОК-храповик (директор 23.12 ❓7: вниз можно, вверх нельзя): «в кадре стена/предмет ближе 0,8 м или ≥20 % кадра» на камерах первых вариантов 11 фикстур.
                    # 23.12: 2 из 22 (и 2 из 50 по трём вариантам) — с правилом страницы и без него одинаково; страница камеру в упор не берёт, если есть не худшая по ступени, но
                    # такая нашлась не везде. Лишний фильтр по 60 см без этого правила загонял камеры В упор к стене (7 → 15 подмен) — поэтому оба фильтра идут вместе.
fails = []


def ok(name, cond, extra=''):
    print(('ok   ' if cond else 'FAIL ') + name + (f'  {extra}' if extra and not cond else ''))
    if not cond:
        fails.append(name)


def read(p):
    with open(os.path.join(REPO, p), encoding='utf-8') as f:
        return f.read()


# ---- 1. числа
html = read('tools/scout/flat215-demo/index.html')
m = re.search(r'const CAM_RENDER_CLEAR=(\d+(?:\.\d+)?), CAM_RENDER_OBS_MIN=(\d+(?:\.\d+)?);', html)
ok('страница: CAM_RENDER_CLEAR / CAM_RENDER_OBS_MIN найдены', bool(m))
if m:
    ok('страница = shell_geom: зазор CLEAR_CM', float(m.group(1)) == SG.CLEAR_CM, f'{m.group(1)} ≠ {SG.CLEAR_CM}')
mv = re.search(r'const CAM_RENDER_VIEW=\{minWall:(\d+), near:(\d+), share:([\d.]+), tall:(\d+), eyeH:(\d+), wallH:(\d+), asp:1536/1116, rays:48\};', html)
ok('страница: CAM_RENDER_VIEW найден', bool(mv))
if mv:
    got = tuple(float(x) for x in mv.groups())
    want = (SG.MIN_WALL_CM, SG.NEAR_CM, SG.NEAR_SHARE_MAX, SG.OBS_TALL_CM, SG.EYE_H, SG.WALL_H)
    ok('страница = shell_geom: MIN_WALL_CM, NEAR_CM, NEAR_SHARE_MAX, OBS_TALL_CM, EYE_H, WALL_H', got == want, f'{got} ≠ {want}')
    ok('страница = сторож: кадр 1536×1116', abs(1536 / 1116 - CG.ASPECT) < 1e-12)
    import inspect
    ok('страница = shell_geom: 48 лучей по кадру', inspect.signature(SG.view_stats).parameters['n'].default == 48)
    ok('страница = shell_geom: порог высоты OBS_MIN_CM', float(m.group(2)) == SG.OBS_MIN_CM, f'{m.group(2)} ≠ {SG.OBS_MIN_CM}')
dr = read('tools/scout/draft_render.py')
pitch = re.search(r'^PHOTO_POSE_V3_PITCH = ([\d.]+)', dr, re.M)
eye = re.search(r'^PHOTO_POSE_V3 = \(([\d.]+),', dr, re.M)
ok('поза v3 сторожа = draft_render.PHOTO_POSE_V3', bool(pitch and eye) and (float(eye.group(1)), float(pitch.group(1))) == CG.POSE_V3, f'{eye and eye.group(1)} {pitch and pitch.group(1)}')

# ---- 2. сторож на малых примерах
room = {'w': 450, 'd': 293}
wardrobe = {'role': 'шкаф', 'x': 75, 'y': 80, 'w': 100, 'd': 60, 'rot': 0, 'h': 205}
bed = {'role': 'кровать', 'x': 300, 'y': 200, 'w': 160, 'd': 200, 'rot': 0, 'h': 34}
rug = {'role': 'ковёр', 'x': 225, 'y': 150, 'w': 300, 'd': 200, 'rot': 0, 'h': 1}
cam_near = {'name': 'C2', 'x': 75, 'y': 80 + 30 + 26, 'rot': 180, 'fov': 78}      # 26 см от шкафа (как спальня 2, тур 23.12)
cam_far = {'name': 'C2', 'x': 225, 'y': 60, 'rot': 180, 'fov': 72}
r = CG.replaced(room, [wardrobe], [cam_near])
ok('шкаф в 26 см — подмена с причиной «ближе 60 см»', len(r) == 1 and 'ближе 60' in r[0]['why'], str(r))
ok('шкаф в 100 см и больше — камера цела', not [x for x in CG.replaced(room, [wardrobe], [cam_far]) if 'ближе' in x['why']])
ok('ковёр — не помеха: в след не попадает', CG.obs_of([rug]) == [])
# декор-«призрак» (предмет без модели в сцене: «мелочь», `decor`) — не помеха глазу: рендер его в `furniture_obs` не берёт (приёмка р2, мутация MR4)
ghost = {**wardrobe, 'decor': True}
ok('декор-призрак в 26 см от глаза: в след не попадает', CG.obs_of([ghost]) == [])
# у этой камеры есть и вторая причина подмены (взгляд в стену — `view_stats`), от призрака она не зависит; смотрим именно «ближе 60 см»
def blizhe(r):
    return [x for x in r if 'ближе 60' in x['why']]


ok('декор-призрак в 26 см от глаза — не подмена «ближе 60 см» (контроль: тот же предмет без decor — подмена)', blizhe(CG.replaced(room, [ghost], [cam_near])) == [] and len(blizhe(CG.replaced(room, [wardrobe], [cam_near]))) == 1)
ok('check_data: декор-призрак рядом с глазом — ни одной причины «ближе 60 см»', blizhe(CG.check_data({'room': room, 'variants': [{'id': 'v', 'items': [ghost], 'cams': [cam_near]}]})) == [] and len(blizhe(CG.check_data({'room': room, 'variants': [{'id': 'v', 'items': [wardrobe], 'cams': [cam_near]}]}))) == 1)
ok('низкая кровать (34 см) — не помеха: глаз над ней годится (`clear_of`)', SG.clear_of(CG.obs_of([bed]), 300, 200))
ok('повёрнутый предмет — след по осям (45°: 160×200 → 254,6 по обеим)', abs(CG.obs_of([{**bed, 'rot': 45, 'h': 80}])[0][2] - CG.obs_of([{**bed, 'rot': 45, 'h': 80}])[0][0] - 254.558) < 0.01)
ok('нет высоты — предмет пропущен, не угадывается', CG.obs_of([{**wardrobe, 'h': 0}]) == [])
# те же функции, что у рендера: камера, которую сторож назвал подменой, — та, которую `fit_cams` двигает
poly = [(0.0, 0.0), (450.0, 0.0), (450.0, 293.0), (0.0, 293.0)]
req = [{'name': 'C2', 'x': cam_near['x'], 'y': cam_near['y'], 'ang': math.atan2(-math.cos(math.radians(180)), math.sin(math.radians(180))), 'hfov': 78.0, 'aspect': CG.ASPECT,
        'eye_h': 150.0, 'pitch': -math.radians(8.0)}]
ok('fit_cams двигает ту же камеру', SG.fit_cams(poly, req, CG.obs_of([wardrobe]), None)[0]['moved'] is True)
ok('check_data: вариант без пары камер не проверяется', CG.check_data({'room': room, 'variants': [{'id': 'v', 'items': [wardrobe]}]}) == [])
ok('check_data: вариант с подменой назван по id', [x['variant'] for x in CG.check_data({'room': room, 'variants': [{'id': 'v1', 'items': [wardrobe], 'cams': [cam_near]}]})] == ['v1'])

# ---- 3. CAMFIT страницы по фикстурам
JS = r'''
import { readFileSync } from "node:fs";
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
let block = html.slice(html.indexOf("// CAMFIT START"), html.indexOf("// CAMFIT END"));
if (process.env.CLR_OFF) block = block.replace("function camRenderClear(c,its){", "function camRenderClear(c,its){return true;").replace("function camRenderView(c,its,W,H){", "function camRenderView(c,its,W,H){return true;"); // без правил страницы (60 см и упор в стену) — для сравнения
const [out, ...files] = process.argv.slice(2);
const rows = [];
for (const f of files) {
  const fx = JSON.parse(readFileSync(f, "utf8"));
  const api = new Function("D", `${block};return {camPairAll,camItemH,camRole};`)({ room: fx.room });
  const W = fx.room.w, H = fx.room.d;
  const cs = [{ x: 3, y: 3 }, { x: W - 3, y: 3 }, { x: W - 3, y: H - 3 }, { x: 3, y: H - 3 }];
  for (const v of fx.variants.slice(0, 1)) {
    const its = v.items.map((it) => ({ ...it, x: +it.x, y: +it.y, w: +it.w, d: +it.d, rot: +it.rot || 0 }));
    let r;
    try { r = api.camPairAll([its], W, H, cs); } catch (e) { continue; }
    rows.push({ f, v: v.id, W, H,
      items: its.filter((it) => !it.decor && api.camItemH(it) > 2).map((it) => ({ role: api.camRole(it), x: it.x, y: it.y, w: it.w, d: it.d, rot: it.rot, h: api.camItemH(it) })),
      cams: (r.cams || []).map((c) => ({ name: c.name, x: c.x, y: c.y, rot: c.rot, fov: c.fov })) });
  }
}
process.stdout.write(JSON.stringify(rows));
'''
with tempfile.NamedTemporaryFile('w', suffix='.mjs', delete=False, encoding='utf-8') as t:
    t.write(JS)
def run_page(off):
    return subprocess.run(['node', t.name, 'x'] + [f'tests/fixtures/{n}.json' for n in FIXTURES], cwd=REPO, capture_output=True, text=True, timeout=900,
                          env={**os.environ, **({'CLR_OFF': '1'} if off else {})})
def count(p):
    rows = json.loads(p.stdout)
    n_clear = n_all = n_view = 0
    for r in rows:
        got = CG.replaced({'w': r['W'], 'd': r['H']}, r['items'], r['cams'])
        n_all += len(got)
        n_clear += sum(1 for g in got if 'ближе' in g['why'])
        n_view += sum(1 for g in got if 'в кадре' in g['why'])
    return rows, n_all, n_clear, n_view
try:
    p = run_page(False)
    p_off = run_page(True)
finally:
    os.unlink(t.name)
ok('CAMFIT по фикстурам отработал', p.returncode == 0 and p.stdout.strip().startswith('[') and p_off.returncode == 0, (p.stderr or '')[-300:])
if p.returncode == 0 and p_off.returncode == 0:
    rows, n_all, n_clear, n_view = count(p)
    _, n_all_off, n_clear_off, n_view_off = count(p_off)
    n_cam = sum(len(r['cams']) for r in rows)
    ok('ракурсы есть у каждого варианта', len(rows) == len(FIXTURES) and all(len(r['cams']) == 2 for r in rows), f'{len(rows)} вариантов')
    print(f'  камер {n_cam}: подмена рендером {n_all}, из них «мебель ближе 60 см» {n_clear}, «в кадре стена/предмет близко» {n_view} (без правил страницы: {n_all_off} / {n_clear_off} / {n_view_off})')
    ok('правило упора не ухудшает: «в кадре стена/предмет близко» не больше, чем без правил', n_view <= n_view_off, f'{n_view} против {n_view_off}')
    ok('потолок MAX_VIEW (храповик: вниз можно, вверх нельзя)', n_view <= MAX_VIEW, f'{n_view}')
    ok('правило страницы не ухудшает: «мебель ближе 60 см» не больше, чем без него', n_clear <= n_clear_off, f'{n_clear} против {n_clear_off}')
    ok('потолок MAX_CLEAR (не цель — см. комментарий у константы)', n_clear <= MAX_CLEAR, f'{n_clear}')

print('\nИТОГ:', 'ВСЁ ЗЕЛЁНОЕ' if not fails else f'ПРОВАЛ: {fails}')
sys.exit(1 if fails else 0)
