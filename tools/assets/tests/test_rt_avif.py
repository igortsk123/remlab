#!/usr/bin/env python3
"""Z167-n21 (рецепт Astra §4–5): копии для сайта (/rt/, `tools/assets/runtime_mesh.py`) и GLB с текстурой EXT_texture_avif / EXT_texture_webp.
  • `texture_luma` читает такую текстуру (раньше `source` у неё нет → «мерить нечего», правило тёмной текстуры молча не действовало);
  • `optimise` AVIF/WebP НЕ перекодирует (JPEG q82 съел бы выигрыш рецепта) и не теряет молча — громкий отказ;
  • `build_light` — исходник с AVIF/WebP кладётся как есть, если не тяжелее порога rt-weight.json; тяжелее — отказ по весу; gltfpack не зовётся (он AVIF выкидывает).
Запуск: python tools/assets/tests/test_rt_avif.py (нужны numpy, pillow с AVIF/WebP)."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..', 'scout'))
sys.path.append(os.path.join(HERE, '..', '..', 'scout', 'tests'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_rt_avif')  # временное теста — на диске, не в /tmp (T-20261107-13)
import runtime_mesh as RM  # noqa: E402
import glb_fixture as F  # noqa: E402
import glb_teksturi as GT  # noqa: E402

FAILS = []


def ok(name, cond, extra=''):
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    if not cond:
        FAILS.append(name)


png, avif, webp = F.glb_png(), F.glb_avif(), F.glb_webp()

# 1. яркость текстуры (правило «тёмная текстура» rt-dark.json)
y0 = RM.texture_luma(png)
ok('texture_luma: PNG читается (контроль)', y0 is not None and 0.2 < y0 < 0.8, y0)
for nm, g in (('AVIF', avif), ('WebP', webp)):
    y = RM.texture_luma(g)
    ok(f'texture_luma: {nm}-текстура читается, яркость как у PNG', y is not None and abs(y - y0) < 0.02, (y, y0))
ok('texture_source: расширение главнее запасной', RM.texture_source({'source': 1, 'extensions': {GT.AVIF: {'source': 4}}}) == 4)

# 2. optimise не перекодирует AVIF/WebP и не теряет их молча
for nm, g in (('AVIF', avif), ('WebP', webp)):
    try:
        RM.optimise(g, 1024, 82, material={'keep': False})
        ok(f'optimise({nm}): отказ, а не молча без текстуры', False)
    except ValueError as e:
        ok(f'optimise({nm}): громкий отказ с причиной', 'AVIF/WebP' in str(e), str(e))
out, st = RM.optimise(png, 1024, 82, material={'keep': False})
ok('optimise(PNG): как раньше — JPEG в чанке, текстура цела (контроль)', st['images_out'] == 1 and RM.texture_luma(out) is not None, st)

# 3. build_light: как есть / вес / gltfpack не зовётся
rule = dict(RM.weight_rule())
real_copy, real_pack = RM.build_copy, RM.pack


def _boom(*a, **k):
    raise AssertionError('для AVIF/WebP gltfpack/упаковку звать нельзя')


RM.build_copy = RM.pack = _boom
try:
    with tempfile.TemporaryDirectory(prefix='rt-avif-') as d:
        for nm, g in (('AVIF', avif), ('WebP', webp)):
            dst = os.path.join(d, f'{nm}.glb')
            res = RM.build_light(g, dst, 2048, 82, 0.0, True, rule)
            ok(f'build_light({nm}): ок, как есть', res['ok'] and res['kind'] == '' and open(dst, 'rb').read() == g, {k: res[k] for k in ('ok', 'kind', 'how')})
            ok(f'  шаг «как есть» записан, пометка avif_webp, пиксели и грани посчитаны', res['tried'][0]['bytes'] == len(g) and res['stats'].get('avif_webp') == 1
               and res['stats']['px'] == 192 and res['stats']['triangles'] == 2, res['stats'])
            ok(f'  рабочий .cand убран', not os.path.exists(dst[:-4] + '.cand.glb'))
        tyazh = dict(rule, max_bytes=len(avif) - 1)
        dst = os.path.join(d, 'heavy.glb')
        res = RM.build_light(avif, dst, 2048, 82, 0.0, True, tyazh)
        ok('build_light: тяжелее порога — отказ по весу, файла нет', (not res['ok']) and res['kind'] == 'weight' and not os.path.exists(dst), {k: res[k] for k in ('ok', 'kind', 'bytes')})
        e = RM.weight_entry(res, tyazh, 'sha', avif)
        ok('  запись rt_weight честная: refused, число байт', e['status'] == 'refused' and e['bytes'] == len(avif), e)
finally:
    RM.build_copy, RM.pack = real_copy, real_pack

if FAILS:
    print(f'\n{len(FAILS)} провал(ов)')
    sys.exit(1)
print('\nвсе проверки прошли')
