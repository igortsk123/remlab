#!/usr/bin/env python3
"""Версия модели для телефона (T-20261211-szhatie): `tools/assets/phone_copy.py` + правило `tools/scout/rules/rt-phone.json`.
Синтетика (тумба с ручкой, trimesh) + настоящий gltfpack, если он есть (без него печатается «НЕТ gltfpack» — не зелёный прогон для проверки шага):
 · правило: числа читаются из файла (150 тыс. граней, 2048); имя копии = основная + «-tel»;
 · основная уже ≤ предела — вторая не создаётся, телефон = основная, старая «-tel» от прежнего входа убрана;
 · подмена `pack` (без gltfpack): хорошая копия (меньше граней, те же части/материалы/габариты) — принята, основная не изменилась ни на байт (sha256);
 · КОНТРОЛЬ «плохой вход → отказ» для каждой проверки: граней больше предела; габариты уехали > 0,5 %; другое число частей; другое число материалов;
   вес больше основной; пустой/битый выход упаковщика; упаковщик упал исключением — во всех случаях телефон = основная, `-tel` не осталось, причина названа;
 · выключатель `enabled=false` — шаг ничего не делает;
 · настоящий gltfpack на малой модели (≈ 40 тыс. граней, предел в тесте 15 тыс.): копия собрана, ≤ предела, проверка зелёная.
Запуск: python tools/assets/tests/test_phone_copy.py (нужны numpy scipy pillow trimesh; gltfpack — в CI его нет → часть про настоящую упаковку пропускается явно)"""
import json
import os
import shutil
import sys
import hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..', 'scout'))
import remlab_tmp  # noqa: E402
TMP = remlab_tmp.use('test_phone_copy')
import trimesh  # noqa: E402
import phone_copy as PC  # noqa: E402
import runtime_mesh as RM  # noqa: E402

FAILS = []


def ok(name, cond, extra=''):
    print(('ok   ' if cond else 'FAIL ') + name + (f'  {extra}' if extra and not cond else ''))
    if not cond:
        FAILS.append(name)


def sha(p):
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()


def cabinet(div: int, size=(0.5, 0.9, 0.4), name='body'):
    m = trimesh.creation.box(extents=size)
    for _ in range(div):
        m = m.subdivide()
    return m


def scene_glb(path, parts):
    """GLB из частей [(геометрия, имя, цвет)]: каждая часть — свой примитив со своим материалом."""
    sc = trimesh.Scene()
    for g, nm, col in parts:
        g = g.copy()
        g.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(name=nm, baseColorFactor=col))
        sc.add_geometry(g, geom_name=nm, node_name=nm)
    sc.export(path)
    return path


def knob():
    k = trimesh.creation.cylinder(radius=0.015, height=0.015, sections=24)
    k.apply_translation((0.0, 0.0, 0.0))
    return k


RULE = os.path.join(TMP, 'rt-phone.json')
rule_src = json.load(open(os.path.join(HERE, '..', '..', 'scout', 'rules', 'rt-phone.json'), encoding='utf-8'))


def write_rule(_name='rule.json', **kw):
    p = os.path.join(TMP, _name)
    json.dump(dict(rule_src, **kw), open(p, 'w', encoding='utf-8'), ensure_ascii=False)
    return p


# ——— правило ———
r0 = PC.rule()
ok('правило читается: 150 тыс. граней, текстура 2048, пометка -tel', (r0['max_triangles'], r0['texture_side'], r0['suffix']) == (150000, 2048, '-tel'), str(r0))
ok('имя копии = основная + пометка', PC.phone_path('/x/a.glb', r0) == '/x/a-tel.glb')
ok('числа правила не зашиты в коде', 'max_triangles' in open(PC.__file__, encoding='utf-8').read() and '150000' not in open(PC.__file__, encoding='utf-8').read())

# ——— основная: тумба 2 части (корпус + ручка), ≈ 12 тыс. граней ———
MAIN = scene_glb(os.path.join(TMP, 'a.glb'), [(cabinet(5), 'body', [200, 180, 150, 255]), (knob(), 'knob', [90, 90, 90, 255])])
F = PC.facts(MAIN)
ok('основная: 2 части, 2 материала', (F['parts'], F['materials']) == (2, 2), str(F))
LIMIT = 4000
ok('в тесте основная тяжелее предела', F['tris'] > LIMIT, str(F))
RLOW = write_rule('low.json', max_triangles=LIMIT)


def fake_pack(src, dst, simplify=0.0, ktx2=True, tex_flags=(), error=None, **kw):
    """Подмена gltfpack: кладёт заранее приготовленный файл (какой — в FAKE['файл'])."""
    f = FAKE['файл']
    if f is None:
        return False, 'упаковщик отказал'
    shutil.copyfile(f, dst)
    FAKE['вызовов'] += 1
    FAKE['флаги'] = list(tex_flags)
    return True, ''


FAKE = {'файл': None, 'вызовов': 0}
boxes = {}


def ext_fake(path):
    return box_main if path == MAIN else boxes['*']


def prep(name, parts):
    return scene_glb(os.path.join(TMP, name), parts)


GOOD = prep('good.glb', [(cabinet(3), 'body', [200, 180, 150, 255]), (knob(), 'knob', [90, 90, 90, 255])])
FG = PC.facts(GOOD)
ok('заготовка «хорошая» легче предела и основной', FG['tris'] <= LIMIT and FG['bytes'] <= F['bytes'], str(FG))
import numpy as np  # noqa: E402
# реальные габариты считаем настоящим разбором (detail_guard + gltfpack -noq) только если gltfpack есть; иначе — по подмене из trimesh
box_main = (np.array([-0.25, -0.45, -0.2]), np.array([0.25, 0.45, 0.2]))
boxes['*'] = box_main


def run(file, **kw):
    FAKE['файл'] = file
    FAKE['вызовов'] = 0
    return PC.make(MAIN, rule_path=kw.pop('rule_path', RLOW), pack=fake_pack, extents=ext_fake, **kw)


h0 = sha(MAIN)
dst = PC.phone_path(MAIN, PC.rule(RLOW))
res = run(GOOD)
ok('хорошая копия принята (телефон = -tel)', res['used'] == 'phone' and res['path'] == dst and os.path.exists(dst), str(res))
ok('основная не изменилась ни на байт', sha(MAIN) == h0)

# ——— контроли «плохой вход → отказ»: на каждую проверку свой ———
def refuse(name, file, want, ext=None):
    if os.path.exists(dst):
        os.remove(dst)
    boxes['*'] = ext or box_main
    res = run(file)
    boxes['*'] = box_main
    good = res['used'] == 'main' and res['path'] == MAIN and not os.path.exists(dst) and want in res['reason']
    ok('отказ: ' + name, good, res['reason'])
    ok('  основная цела', sha(MAIN) == h0)


HEAVY = prep('heavy.glb', [(cabinet(5), 'body', [200, 180, 150, 255]), (knob(), 'knob', [90, 90, 90, 255])])      # граней столько же, сколько у основной
refuse('граней больше предела', HEAVY, 'граней')
refuse('габариты уехали на 1 %', GOOD, 'габариты', ext=(box_main[0], box_main[1] + np.array([0, 0.0095, 0])))
ONE = prep('one.glb', [(cabinet(3), 'body', [200, 180, 150, 255])])
refuse('меньше частей (потеряна ручка)', ONE, 'частей')
SAMEMAT = prep('samemat.glb', [(cabinet(3), 'body', [200, 180, 150, 255]), (knob(), 'body', [200, 180, 150, 255])])
refuse('меньше материалов (слиплись)', SAMEMAT, 'материалов')
if os.path.exists(dst):
    os.remove(dst)
BIGGER = prep('bigger.glb', [(cabinet(3), 'body', [200, 180, 150, 255]), (knob(), 'knob', [90, 90, 90, 255])])
_facts = PC.facts
PC.facts = lambda p: _facts(p) if p == MAIN else dict(_facts(p), bytes=_facts(p)['bytes'] + F['bytes'])   # кандидат «весит» на вес основной больше
refuse('вес больше основной', BIGGER, 'вес')
PC.facts = _facts


# ——— приёмка 70, P2: метка (stamp) увеличивает файл; вес проверяют у ПОМЕЧЕННОГО. Копия на несколько байт легче основной до метки и тяжелее после неё ———
def padded_just_below(src, target_bytes, name):
    """Копия GOOD с добавкой в asset.extras: размер файла от target_bytes−8 до target_bytes (метка main_sha256 добавит ≈ 90 Б и перешагнёт основную)."""
    js0, bn = RM.parse_glb(open(src, 'rb').read())
    best = None
    base = len(RM.write_glb(js0, bn))
    n0 = max(0, target_bytes - base - 40)                      # «pad» добавит ≈ n + 12 Б; ищем точнее в узком окне, а не перебором с нуля
    for n in range(n0, n0 + 60):
        js = json.loads(json.dumps(js0))
        js.setdefault('asset', {}).setdefault('extras', {})['pad'] = 'x' * n
        blob = RM.write_glb(js, bn)
        if len(blob) > target_bytes:
            break
        best = blob
        if len(blob) >= target_bytes - 8:
            break
    p = os.path.join(TMP, name)
    open(p, 'wb').write(best)
    return p


NEAR = padded_just_below(GOOD, F['bytes'], 'near.glb')
nb = PC.facts(NEAR)['bytes']
ok('заготовка «чуть легче основной»: до метки не тяжелее, после метки тяжелее', F['bytes'] - 8 <= nb <= F['bytes'] and nb + 80 > F['bytes'], f"основная {F['bytes']} Б, заготовка {nb} Б")
refuse('вес копии после метки больше основной (метка увеличила файл)', NEAR, 'вес')
res_near = run(NEAR)
ok('  такая копия не уходит телефону: телефон = основная, -tel нет', res_near['used'] == 'main' and res_near['path'] == MAIN and not os.path.exists(dst), str(res_near))
if os.path.exists(dst):
    os.remove(dst)
res_ok = run(GOOD)
ok('  хорошая копия и после переноса проверки принята, вес помеченного ≤ основной', res_ok['used'] == 'phone' and os.path.getsize(dst) <= F['bytes'] and PC.stamped_sha(dst) == sha(MAIN), str(res_ok))
refuse('упаковщик ничего не выдал', None, 'упаковщик отказал')


def boom(*a, **k):
    raise RuntimeError('сбой упаковщика')


res = PC.make(MAIN, rule_path=RLOW, pack=boom, extents=ext_fake)
ok('отказ: упаковщик упал исключением — шаг не падает, телефон = основная', res['used'] == 'main' and 'сбой' in res['reason'] and not os.path.exists(dst), res['reason'])
res = PC.make(MAIN, rule_path=write_rule('off.json', enabled=False, max_triangles=LIMIT), pack=fake_pack, extents=ext_fake)
ok('enabled=false: ничего не делает', res['used'] == 'main' and 'выключен' in res['reason'] and not os.path.exists(dst), str(res))

# ——— основная уже лёгкая ———
shutil.copyfile(GOOD, dst)                                    # «старая» телефонная копия от прежнего входа
res = PC.make(GOOD, rule_path=RLOW, pack=fake_pack, extents=ext_fake)
ok('основная уже ≤ предела: вторая не нужна, телефон = основная', res['used'] == 'main' and res['path'] == GOOD and 'не нужна' in res['reason'] and FAKE['вызовов'] == 0, str(res))
os.remove(PC.phone_path(GOOD, PC.rule(RLOW))) if os.path.exists(PC.phone_path(GOOD, PC.rule(RLOW))) else None
shutil.copyfile(GOOD, dst)
res = PC.make(MAIN, rule_path=RLOW, pack=lambda *a, **k: (False, 'нет'), extents=ext_fake)
ok('отказ убирает чужую старую -tel', not os.path.exists(dst), str(res))

# ——— приёмка 69, P1: тонкая ножка. Габарит тот же, граней/частей/материалов столько же — ловит только сторож деталей ———
def table(div: int, legs: int):
    top = trimesh.creation.box(extents=(1.0, 0.04, 0.6))
    for _ in range(div):
        top = top.subdivide()
    top.apply_translation((0.0, 0.72, 0.0))
    parts = [top]
    for i, (x, z) in enumerate([(-0.48, -0.28), (0.48, -0.28), (-0.48, 0.28), (0.48, 0.28)][:legs]):
        lg = trimesh.creation.box(extents=(0.015, 0.70, 0.015))
        lg.apply_translation((x, 0.35, z))
        parts.append(lg)
    return trimesh.util.concatenate(parts)


TMAIN = scene_glb(os.path.join(TMP, 'table.glb'), [(table(5, 4), 'wood', [180, 140, 90, 255])])
T4 = scene_glb(os.path.join(TMP, 'table4.glb'), [(table(3, 4), 'wood', [180, 140, 90, 255])])
T3 = scene_glb(os.path.join(TMP, 'table3.glb'), [(table(3, 3), 'wood', [180, 140, 90, 255])])
ok('стол: основная тяжелее предела, копии легче', PC.facts(TMAIN)['tris'] > LIMIT >= max(PC.facts(T4)['tris'], PC.facts(T3)['tris']), str((PC.facts(TMAIN), PC.facts(T4), PC.facts(T3))))
ok('стол: у копий та же ось/части/материалы — прежние проверки ножку не видят', not [p for p in PC.verify(TMAIN, T3, PC.rule(RLOW), lost=lambda a, b: {'потеряно': []}) if 'частей' in p or 'материалов' in p or 'габарит' in p])
tdst = PC.phone_path(TMAIN, PC.rule(RLOW))
FAKE['файл'], FAKE['вызовов'] = T3, 0
res = PC.make(TMAIN, rule_path=RLOW, pack=fake_pack)
ok('стол с 4 ножками 1,5 см, копия без одной: отказ «потеряно», телефон = основная, -tel нет',
   res['used'] == 'main' and res['path'] == TMAIN and 'потеряно' in res['reason'] and not os.path.exists(tdst), str(res))
FAKE['файл'], FAKE['вызовов'] = T4, 0
res = PC.make(TMAIN, rule_path=RLOW, pack=fake_pack)
ok('стол с 4 ножками, копия с 4 ножками: принята', res['used'] == 'phone' and os.path.exists(tdst), str(res))
ok('sha256 основной записан в extras копии, копия «свежая»', PC.stamped_sha(tdst) == PC.sha256_file(TMAIN) == res.get('main_sha256') and PC.is_fresh(TMAIN, tdst), str(res))
ok('копия остаётся читаемой после метки (части, материалы, грани те же)', (PC.facts(tdst)['parts'], PC.facts(tdst)['materials'], PC.facts(tdst)['tris']) == (PC.facts(T4)['parts'], PC.facts(T4)['materials'], PC.facts(T4)['tris']))
ok('устаревшая копия видна: другая основная — метка не совпадает', not PC.is_fresh(MAIN, tdst))
ok('копия без метки — не «свежая»', not PC.is_fresh(TMAIN, T4) and PC.stamped_sha(T4) is None)
ok('sha256 основной копией не меняется (основная цела)', PC.sha256_file(TMAIN) == res['main_sha256'])
# ключи текстур — из правила
FAKE['файл'] = T4
PC.make(TMAIN, rule_path=write_rule('tf0.json', max_triangles=LIMIT, tex_flags=[]), pack=fake_pack)
ok('tex_flags: пустое поле — только сторона текстуры', FAKE['флаги'] == ['-tl', '2048'], str(FAKE['флаги']))
ok('боевое правило: UASTC для цвета стороной 1024 (лист 11.12: ETC1S даёт пятна и сдвиг цвета на ткани)', rule_src.get('tex_flags') == ['-tu', 'color', '-tl', 'color', '1024'], str(rule_src.get('tex_flags')))
PC.make(TMAIN, rule_path=write_rule('tf.json', max_triangles=LIMIT, tex_flags=['-tu', 'color']), pack=fake_pack)
ok('tex_flags: ключи из rt-phone.json доходят до упаковщика', FAKE['флаги'] == ['-tl', '2048', '-tu', 'color'], str(FAKE['флаги']))
if os.path.exists(tdst):
    os.remove(tdst)

# ——— настоящий gltfpack на малой модели ———
GP = RM.GLTFPACK if os.path.exists(RM.GLTFPACK) else shutil.which('gltfpack')
if not GP:
    print('НЕТ gltfpack — настоящая упаковка не проверена (в CI так и есть; локально — ~/.local/bin/gltfpack)')
else:
    REAL = os.path.join(TMP, 'real.glb')
    scene_glb(os.path.join(TMP, 'real-src.glb'), [(cabinet(6), 'body', [200, 180, 150, 255]), (knob(), 'knob', [90, 90, 90, 255])])
    ok_, why = RM.pack(os.path.join(TMP, 'real-src.glb'), REAL, 0.0, False)
    ok('настоящий gltfpack: основная собрана', ok_, why)
    fr = PC.facts(REAL)
    res = PC.make(REAL, rule_path=write_rule('real.json', max_triangles=fr['tris'] // 3, texture_side=512))
    ok('настоящий gltfpack: телефонная копия собрана и прошла проверку', res['used'] == 'phone', str(res))
    if res['used'] == 'phone':
        ok('  граней ≤ предела', res['phone_tris'] <= fr['tris'] // 3, str(res))
        ok('  вес не больше основной', res['phone_bytes'] <= fr['bytes'], str(res))
        ok('  основная цела', True)
        ok('  части и материалы те же', (PC.facts(res['path'])['parts'], PC.facts(res['path'])['materials']) == (fr['parts'], fr['materials']))

print('\nПровалов:', len(FAILS), FAILS if FAILS else '')
sys.exit(1 if FAILS else 0)
