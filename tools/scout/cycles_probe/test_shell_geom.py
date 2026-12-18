#!/usr/bin/env python3
"""Оболочка комнаты по контуру (T-20261217-z68-foto-kontur, владелец TG 7427): грани пола, потолка и стен для Blender берутся из описания
`rooms[0].shell` (его считает `lib/viewer3d/scene-export-shell.ts`; образец — `tests/fixtures/shell-l-room.json`, Г-образная комната 500×400 с вырезом
200×200 и дверью на внутреннем ребре). Без bpy. Запуск: `python tools/scout/cycles_probe/test_shell_geom.py`."""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shell_geom as SG  # noqa: E402

FX = json.load(open(os.path.join(HERE, '..', '..', '..', 'tests', 'fixtures', 'shell-l-room.json'), encoding='utf-8'))
SHELL, H = FX['shell'], FX['heightCm']
POLY = SHELL['poly']
BAD = []


def ok(name, cond):
    print(('ok   ' if cond else 'FAIL ') + name)
    if not cond:
        BAD.append(name)


slabs = SG.wall_slabs(SHELL, H)
ok('плит стен столько же, сколько кусков стен (дверь режет стену на три куска)', len(slabs) == sum(len(w['rects']) for w in SHELL['walls']) and len(slabs) == len(SHELL['walls']) + 2)
front_in = all(SG.inside(POLY, p[0], p[2]) for _n, pts, _f in slabs for p in pts[:4])
ok('лицо каждой плиты — внутри контура комнаты (не на углу охвата: у Г-образной нет «лишнего угла»)', front_in)
back_out = all(not SG.inside(POLY, p[0], p[2]) for _n, pts, _f in slabs for p in pts[4:])
ok('тыл каждой плиты — снаружи контура (плита уходит в стену, не в комнату)', back_out)
ok('плиты не выше потолка и не ниже пола', all(0 <= p[1] <= H for _n, pts, _f in slabs for p in pts))
ok('лицо стен ни разу не заходит в вырез (x>300, y>200): сторона выреза закрыта своими стенами',
   all(not (p[0] > 301 and p[2] > 201) for _n, pts, _f in slabs for p in pts[:4]))

for nm, y in (('floor', 0.0), ('ceiling', H)):
    v, f = SG.floor_slab(SHELL, y, y - SHELL['thicknessCm'] if nm == 'floor' else y + SHELL['thicknessCm'])
    n = len(SHELL['outer'])
    ok(f'{nm}: плита по {n} вершинам контура (не 4 угла охвата), верх, низ и {n} боков', len(v) == 2 * n and len(f) == n + 2 and len(f[0]) == n)
    ok(f'{nm}: вершина выреза (312, 212) в плите — охват не «закрашен» целиком', any(abs(p[0] - 312) < 1e-6 and abs(p[2] - 212) < 1e-6 for p in v))

c = SG.light_centre(POLY)
ok('свет — внутри комнаты и в стороне от стен, не в вырезе', SG.inside(POLY, *c) and SG._dist_edges(POLY, *c) > 90)

door = next(w for w in SHELL['walls'] if w['cuts'])
ok('вырез двери есть у ребра 3', door['edge'] == 3 and door['cuts'][0]['kind'] == 'door')
ok('у двери у вогнутого угла «коридор» не рисуется — карточка встала бы в другой рукав комнаты', SG.hall_card(SHELL, door, door['cuts'][0]) is None)
south = {**SHELL['walls'][0], 'cuts': []}
card = SG.hall_card(SHELL, south, {'kind': 'door', 'u0': 200.0, 'u1': 290.0, 'bottom': 0.0, 'top': 205.0})
ok('у двери на наружной стене «коридор» — за стеной, на 90 см', card is not None and all(abs(p[2] + 89) < 1e-6 for p in card))

# ---- камера по контуру (директор 17.12: кадры bylo-stalo-cpu2/3 — стена выреза вплотную на 50–60 % кадра) ----
# прихожая e089 (hall-1, Г-образная 500×454): контур от угла комнаты; камеры планировщика — по прямоугольнику, как demo_cams: углы с отступом 25 см
HALL = [(0, 0), (500, 0), (500, 454), (408, 454), (408, 375), (362, 375), (362, 207), (0, 207)]
RECT = [(0, 0), (500, 0), (500, 454), (0, 454)]


def planner_cams(W, D, aspect, hfov=72.0):
    return [{'name': 'C1', 'x': W - 25.0, 'y': D - 25.0, 'ang': math.atan2(25 - (D - 25), 25 - (W - 25)), 'hfov': hfov, 'aspect': aspect},
            {'name': 'C2', 'x': 25.0, 'y': 25.0, 'ang': math.atan2((D - 25) - 25, (W - 25) - 25), 'hfov': hfov, 'aspect': aspect}]


for asp in (1.5, 3.0):
    for poly, W, D, nm in ((HALL, 500, 454, 'e089 Г-образная'), (RECT, 500, 454, 'прямоугольная')):
        got = SG.fit_cams(poly, planner_cams(W, D, asp))
        for g in got:
            s = SG.view_stats(poly, g['x'], g['y'], g['ang'], g['hfov'], g['aspect'])
            ok(f'{nm}, кадр {asp}, {g["name"]}: камера внутри контура', SG.inside(poly, g['x'], g['y']))
            ok(f'{nm}, кадр {asp}, {g["name"]}: ни одна стена в кадре ближе 0,8 м ({s["min_d"]:.0f} см)', s['min_d'] >= SG.MIN_WALL_CM)
            ok(f'{nm}, кадр {asp}, {g["name"]}: под ближней стеной меньше 20 % кадра ({s["near_share"] * 100:.0f} %)', s['near_share'] < SG.NEAR_SHARE_MAX)
        if poly is RECT:
            ok(f'прямоугольная, кадр {asp}: камеры не тронуты (кадр как было)', all(not g['moved'] for g in got))
        else:
            ok(f'e089, кадр {asp}: камера планировщика (угол (475, 429), стена 67 см, 67 % кадра) заменена', all(g['moved'] for g in got))
            was = SG.view_stats(poly, 475, 429, planner_cams(500, 454, asp)[0]['ang'], 72.0, asp)
            ok(f'e089, кадр {asp}: сторож ловит прежнюю камеру (было {was["near_share"] * 100:.0f} % под стеной, {was["min_d"]:.0f} см)', not SG.cam_ok(poly, 475, 429, planner_cams(500, 454, asp)[0]['ang'], 72.0, asp))
        a1, a2 = got[0], got[1]
        ok(f'{nm}, кадр {asp}: два кадра — разные (точки не ближе 2 м или взгляд ≥ 60°)', math.hypot(a1['x'] - a2['x'], a1['y'] - a2['y']) >= 200 or abs((a1['ang'] - a2['ang'] + math.pi) % (2 * math.pi) - math.pi) >= math.radians(60))

# ---- мебель (директор 17.12: кадры «было|стало» e004 — у косой прихожей камера у торца шкафа-купе, у гостиной C1 в 9 см от торшера) ----
# контуры и следы мебели — из живых проб (scene.json / scene-export.json задания); кадр 2048×1489
ASP = 2048 / 1489
LIVING = [(0, 0), (406, 0), (406, 595), (79, 595), (79, 139), (0, 139)]
LIVING_OBS = [(296, 251, 386, 451, 83), (84, 271, 130, 431, 49), (194, 301, 244, 401, 46), (119, 481, 199, 561, 76), (339, 521, 379, 561, 162)]
SLANT = [(0, 0), (451, 0), (451, 139), (278, 139), (278, 289), (187, 289), (135, 121), (0, 121)]
SLANT_OBS = [(150, 15, 321, 75, 200)]
ok('гостиная: планировщик C1 (381, 570) стоит у торшера — сторож не пропускает', not SG.cam_ok(LIVING, 381, 570, planner_cams(406, 595, ASP)[0]['ang'], 72.0, ASP, LIVING_OBS))
was = SG.view_stats(LIVING, 381, 570, planner_cams(406, 595, ASP)[0]['ang'], 72.0, ASP, obs=LIVING_OBS)
ok(f'гостиная: у прежней камеры торшер закрывает почти весь кадр ({was["near_share"] * 100:.0f} %, {was["min_d"]:.0f} см)', was['near_share'] > 0.5 and was['min_d'] < 30)
for g in SG.fit_cams(LIVING, planner_cams(406, 595, ASP), LIVING_OBS):
    s = SG.view_stats(LIVING, g['x'], g['y'], g['ang'], g['hfov'], g['aspect'], obs=LIVING_OBS)
    ok(f'гостиная, {g["name"]}: камера в 0,6 м от мебели не стоит, ничего не ближе 0,8 м, под ближним меньше 20 % ({s["near_share"] * 100:.0f} %)',
       SG.clear_of(LIVING_OBS, g['x'], g['y']) and s['min_d'] >= SG.MIN_WALL_CM and s['near_share'] < SG.NEAR_SHARE_MAX)
sl = SG.fit_cams(SLANT, planner_cams(451, 289, ASP), SLANT_OBS)
ok('косая прихожая: камеры — не внутри шкафа и не ближе 0,6 м к нему', all(SG.clear_of(SLANT_OBS, g['x'], g['y']) and SG.inside(SLANT, g['x'], g['y']) for g in sl))
no_obs = SG.fit_cams(SLANT, planner_cams(451, 289, ASP))
ok('косая прихожая: без учёта мебели прежняя C2 (330, 30) стояла бы внутри шкафа', not SG.clear_of(SLANT_OBS, no_obs[1]['x'], no_obs[1]['y']))
ok('низкая мебель (диван 83 см) в кадре стеной не считается, к камере — считается', SG._ray_obs([(100, 0, 200, 100, 83)], 0, 50, 1, 0)[0] > 1e17 and not SG.clear_of([(100, 0, 200, 100, 83)], 70, 50))
ok('высокий шкаф по лучу — стена своей высоты', SG._ray_obs([(100, 0, 200, 100, 200)], 0, 50, 1, 0) == (100.0, 200))
ok('без мебели всё как было (прямоугольник: камеры не тронуты)', all(not g['moved'] for g in SG.fit_cams(RECT, planner_cams(500, 454, 1.5))))

# ---- фон в кадре (директор 18.12: кадр salad3 e089-hall C1 — справа за углом голубой фон) ----
# в прихожей e089 дверь на внутреннем ребре 6 (y=207, x 100..180) в сцене без створки: сквозной проём, за ним карточка «коридора» без пола
E89 = json.load(open(os.path.join(HERE, '..', '..', '..', 'tests', 'fixtures', 'shell-e089-hall.json'), encoding='utf-8'))
E_POLY = E89['shell']['poly']
VOIDS = SG.empty_cuts(E89['shell'], E89['doorBoxes'])
ok('e089: пустой проём один — ребро 6 (дверь без створки); остальные шесть дверей со створкой', [v['edge'] for v in VOIDS] == [6])
ok('e089: проём ребра 6 — на y=206, x 100..180, карточка за ним есть', VOIDS[0]['a'] == (180, 206) and VOIDS[0]['b'] == (100, 206) and VOIDS[0]['card'])
ok('без дверных объектов вообще пустыми были бы все семь вырезов', len(SG.empty_cuts(E89['shell'], [])) == 7)
c1, c2 = E89['cams']
KW = {'eye_h': c1['eye_h'], 'pitch': c1['pitch']}
bad = SG.view_stats(E_POLY, 30, 30, math.radians(25), 72.0, c1['aspect'], voids=VOIDS, **KW)
ok(f'e089: кадр salad3 C1 — точка (30, 30), взгляд 25° — видит фон через проём ({bad["bg"] * 100:.1f} % кадра, было видно глазом справа за углом)', bad['bg'] > 0.02)
ok('e089: тот же кадр без учёта проёмов фона не знает (старое правило пропускало: стена 1,7 м, 4 % под ближней)', 'bg' not in SG.view_stats(E_POLY, 30, 30, math.radians(25), 72.0, c1['aspect']) and SG.cam_ok(E_POLY, 30, 30, math.radians(25), 72.0, c1['aspect'], **{'eye_h': c1['eye_h'], 'pitch': c1['pitch']}))
ok('e089: с проёмами этот кадр сторож ракурса не пропускает', not SG.cam_ok(E_POLY, 30, 30, math.radians(25), 72.0, c1['aspect'], voids=VOIDS, **KW))
got = SG.fit_cams(E_POLY, [dict(c1), dict(c2)], None, VOIDS)
for g in got:
    s = SG.view_stats(E_POLY, g['x'], g['y'], g['ang'], g['hfov'], g['aspect'], voids=VOIDS, **KW)
    ok(f'e089, {g["name"]}: выбранная камера (%.0f, %.0f), взгляд %.0f° — фона в кадре нет ({s["bg"] * 100:.2f} %%), стена не ближе 0,8 м, под ближней меньше 20 %%' % (g['x'], g['y'], math.degrees(g['ang'])),
       g['moved'] and s['bg'] < SG.BG_MAX and s['min_d'] >= SG.MIN_WALL_CM and s['near_share'] < SG.NEAR_SHARE_MAX and SG.inside(E_POLY, g['x'], g['y']))
ok('e089: два кадра — разные', math.hypot(got[0]['x'] - got[1]['x'], got[0]['y'] - got[1]['y']) >= 200 or abs((got[0]['ang'] - got[1]['ang'] + math.pi) % (2 * math.pi) - math.pi) >= math.radians(60))
# проём, закрытый створкой, фоном не считается; прямоугольная комната без вырезов — как была
ok('e089: все вырезы со створками (фон не считается) — кадр salad3 стал бы годным', SG.empty_cuts(E89['shell'], E89['doorBoxes'] + [[100, 195, 180, 215]]) == [] and
   SG.cam_ok(E_POLY, 30, 30, math.radians(25), 72.0, c1['aspect'], voids=[], **KW))
ok('прямоугольная комната без вырезов: фона нет, камеры не тронуты', all(not g['moved'] for g in SG.fit_cams(RECT, planner_cams(500, 454, 1.5), None, [])))
ok('вырез без карточки (вогнутый угол) — виден мир во всю ширину проёма', SG.void_bg([(0, 0), (300, 0), (300, 300), (0, 300)], [{'edge': 0, 'a': (200, 0), 'b': (100, 0), 'dir': (-1, 0), 'n': (0, 1), 'top': 205, 'card': False, 'pad': 60.0, 'back': 90.0}], 150, 200, math.radians(270), 72.0, 1.5) > 0.05)
ok('пустой проём прямо по взгляду, карточка шире него: у стены напротив фона нет', SG.void_bg([(0, 0), (300, 0), (300, 300), (0, 300)], [{'edge': 0, 'a': (200, 0), 'b': (100, 0), 'dir': (-1, 0), 'n': (0, 1), 'top': 205, 'card': True, 'pad': 60.0, 'back': 90.0}], 150, 280, math.radians(270), 40.0, 1.5) == 0.0)

# сторож не пропускает камеру в вырезе и камеру вплотную к стене
ok('камера снаружи контура (в вырезе) не проходит', not SG.cam_ok(HALL, 200, 400, 0.0, 72.0, 1.5))
ok('камера в 40 см от стены, глядящая в неё, не проходит', not SG.cam_ok(RECT, 250, 40, math.radians(270), 72.0, 1.5))

print('FAIL: %d' % len(BAD) if BAD else 'PASS')
sys.exit(1 if BAD else 0)
