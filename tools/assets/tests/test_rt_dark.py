#!/usr/bin/env python3
"""Правило «тёмная текстура» выпуска модели на сайт (Z60 хвост, директор 22.12, ❓11): `tools/assets/runtime_mesh.py:dark_rule/texture_luma/dark_problem/stub_source`,
порог и цвет заглушки — ТОЛЬКО в `tools/scout/rules/rt-dark.json` (min_y = 1 % яркости). Квелен-Hunyuan v2 и ещё шесть моделей: текстура с уровнями 0…7 из 255 —
модель уходила на сайт чёрной, рисунка в ней нет, усилением не вернуть.
ПУБЛИКАЦИЯ НЕ ОСТАНАВЛИВАЕТСЯ: тёмная выкладывается ЗАГЛУШКОЙ (та же геометрия, без текстур, ровный светло-серый), пометка «тёмная текстура, нужна перекраска» — `rt_dark`
в таблице копий и WARN:rt_dark со списком; ворота --check пускают. Не «брак» (бракует человек).
Проверяем на подложенных GLB (gltfpack не нужен — упаковка подменена): порог из данных; из ТРЁХ одна тёмная — две публикуются как есть, третья заглушкой с пометкой,
код 0, ворота пускают; перекрасили — пометка снята, обычная копия; правка порога в данных меняет исход; выключатель.
Запуск: python tools/assets/tests/test_rt_dark.py"""
import contextlib
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..', 'scout'))  # tools/scout — помощник временного
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_rt_dark')  # временное теста — на диске, не в /tmp; папка убирается при выходе (T-20261107-13)
import runtime_mesh as RM  # noqa: E402

FAILS = []


def ok(name, cond, extra=''):
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    if not cond:
        FAILS.append(name)


def img_bytes(rgb, px=16, fmt='PNG'):
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (px, px), rgb).save(buf, format=fmt)
    return buf.getvalue()


def glb_with(images):
    """GLB: по материалу на каждую картинку `(rgb, px)`, все под картой цвета."""
    payload, views, imgs, mats, texs = b'', [], [], [], []
    for k, (rgb, px) in enumerate(images):
        b = img_bytes(rgb, px)
        views.append({'buffer': 0, 'byteOffset': len(payload), 'byteLength': len(b)})
        payload += b
        imgs.append({'bufferView': k, 'mimeType': 'image/png'})
        texs.append({'source': k})
        mats.append({'pbrMetallicRoughness': {'baseColorTexture': {'index': k}}})
    js = {'asset': {'version': '2.0'}, 'materials': mats, 'textures': texs, 'images': imgs, 'buffers': [{'byteLength': len(payload)}], 'bufferViews': views,
          'accessors': [{'count': 300, 'componentType': 5125, 'type': 'SCALAR'}], 'meshes': [{'primitives': [{'indices': 0}]}]}
    return RM.write_glb(js, payload)


def write_dark_rule(d, name, min_y=0.01, enabled=1, reason='rt_texture_dark', stub=(0.7, 0.7, 0.7)):
    p = os.path.join(d, name)
    json.dump({'enabled': enabled, 'min_y': min_y, 'stub_rgb': list(stub), 'reason': reason}, open(p, 'w'))
    return p


def packed_ok():
    """Годная «упаковка»: JPEG в бинарном чанке — проходит `copy_problems`."""
    jp = img_bytes((120, 100, 90), 8, 'JPEG')
    js = {'asset': {'version': '2.0'}, 'materials': [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}}}], 'textures': [{'source': 0}],
          'images': [{'bufferView': 0, 'mimeType': 'image/jpeg'}], 'buffers': [{'byteLength': len(jp)}],
          'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(jp)}]}
    return RM.write_glb(js, jp)


def fake_pack(src, dst, simplify=0.0, ktx2=True):
    with open(dst, 'wb') as fh:
        fh.write(packed_ok())
    return True, ''


NORMAL = glb_with([((120, 100, 90), 32)])
OTHER = glb_with([((60, 90, 140), 32)])
DARK = glb_with([((2, 2, 2), 32)])            # 2/255 = 0,78 % < 1 %

# ——— 1. порог и цвет заглушки — только в данных ———
rule = RM.dark_rule()
ok('правило из rules/rt-dark.json: порог 1 % (0,01), включено, причина rt_texture_dark', rule['min_y'] == 0.01 and rule['enabled'] == 1 and rule['reason'] == 'rt_texture_dark', rule)
ok('  цвет заглушки — светло-серый, три числа 0…1', len(rule['stub_rgb']) == 3 and all(0.5 <= v <= 1 for v in rule['stub_rgb']), rule['stub_rgb'])
_src = open(os.path.join(HERE, '..', 'runtime_mesh.py'), encoding='utf-8').read()
ok('в коде нет числа порога (0.01) и цвета заглушки — только данные правила', '0.01' not in _src[_src.index('def texture_luma'):_src.index('def heavy_files')] and '0.7' not in _src[_src.index('def dark_problem'):_src.index('def heavy_files')], 'литерал в runtime_mesh.py')
with tempfile.TemporaryDirectory(dir=os.environ.get('REMLAB_TMP') or None) as d:
    for nm, kw in (('min_y 0', {'min_y': 0}), ('min_y 0,5', {'min_y': 0.5}), ('enabled 2', {'enabled': 2}), ('пустая причина', {'reason': ''}), ('цвет заглушки из двух чисел', {'stub': (0.7, 0.7)}),
                   ('цвет заглушки вне 0…1', {'stub': (0.7, 0.7, 1.5)})):
        try:
            RM.dark_rule(write_dark_rule(d, 'bad.json', **kw))
            ok(f'правило с {nm} отвергается', False)
        except ValueError:
            ok(f'правило с {nm} отвергается', True)

    # ——— 2. яркость текстуры ———
    y_dark, y_norm = RM.texture_luma(DARK), RM.texture_luma(NORMAL)
    ok('яркость тёмной (2/255) ≈ 0,8 %', y_dark is not None and abs(y_dark - 2 / 255) < 0.002, y_dark)
    ok('яркость обычной (120,100,90) заметно выше порога', y_norm is not None and y_norm > 0.3, y_norm)
    ok('карты цвета нет — измерять нечего (None), не «тёмная»', RM.texture_luma(RM.write_glb({'asset': {'version': '2.0'}, 'materials': [{}]}, b'')) is None)
    ok('картинка не читается (не PNG/JPEG) — None, не «тёмная»', RM.texture_luma(RM.write_glb(
        {'asset': {'version': '2.0'}, 'materials': [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}}}], 'textures': [{'source': 0}],
         'images': [{'bufferView': 0, 'mimeType': 'image/png'}], 'buffers': [{'byteLength': 8}], 'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': 8}]}, b'garbage!')) is None)
    mixed = glb_with([((2, 2, 2), 64), ((200, 200, 200), 8)])      # тёмная карта в 64 раза больше светлой — вес по пикселям
    ok('две карты: вес по числу пикселей (большая тёмная перевешивает малую светлую)', RM.texture_luma(mixed) < 0.05, RM.texture_luma(mixed))

    # ——— 3. решение «заглушка» ———
    pd = RM.dark_problem(DARK, rule)
    ok('тёмная: запись rt_dark — status stub, причина, яркость, порог, цвет заглушки', bool(pd) and pd['status'] == 'stub' and pd['reason'] == 'rt_texture_dark' and pd['y'] < 0.01 and pd['min_y'] == 0.01 and pd['stub_rgb'] == rule['stub_rgb'], pd)
    ok('  в записи «тёмная текстура, нужна перекраска» и «не брак» (бракует человек), есть glb_sha исходника', pd and 'нужна перекраска' in pd['note'] and 'брак' in pd['note'] and len(pd['glb_sha']) == 16, pd)
    ok('обычная: выпускается как есть (None)', RM.dark_problem(NORMAL, rule) is None)
    ok('граница: серый 3/255 = 1,18 % ≥ порога — как есть', RM.dark_problem(glb_with([((3, 3, 3), 32)]), rule) is None)
    ok('граница: серый 2/255 = 0,78 % < порога — заглушка', bool(RM.dark_problem(glb_with([((2, 2, 2), 32)]), rule)))
    r_hi = dict(rule, min_y=0.02)
    ok('правка порога в ДАННЫХ (1 % → 2 %): серый 3/255 теперь тёмный — без правки кода', bool(RM.dark_problem(glb_with([((3, 3, 3), 32)]), r_hi)))
    ok('выключатель enabled=0: тёмная выпускается как есть (None)', RM.dark_problem(DARK, dict(rule, enabled=0)) is None)
    ok('исходник — не GLB: не падаем и не «тёмная» (его ловят другие сторожа)', RM.dark_problem(b'garbage', rule) is None)

    # ——— 3б. заглушка: геометрия та же, текстур нет, цвет ровный ———
    stub = RM.stub_source(DARK, rule['stub_rgb'])
    sjs, sbin = RM.parse_glb(stub)
    djs, dbin = RM.parse_glb(DARK)
    ok('заглушка: ни картинок, ни текстур, ни ссылок на карту цвета', not sjs.get('images') and not sjs.get('textures') and 'baseColorTexture' not in sjs['materials'][0]['pbrMetallicRoughness'], sjs)
    ok('  цвет материала — ровный светло-серый из данных правила', sjs['materials'][0]['pbrMetallicRoughness']['baseColorFactor'] == [0.7, 0.7, 0.7, 1.0], sjs['materials'][0])
    ok('  геометрия та же: меши и данные те же, что у исходника', sjs['meshes'] == djs['meshes'] and sjs['accessors'] == djs['accessors'] and sbin == dbin)
    ok('  яркость заглушки не «тёмная»: измерять нечего (None) — повторно не помечается', RM.texture_luma(stub) is None and RM.dark_problem(stub, rule) is None)

    # ——— 4. main: сборка и ворота; из трёх одна тёмная ———
    out_d, man_p = os.path.join(d, 'rt'), os.path.join(d, 'runtime-meshes.json')
    srcs = {'111_222': NORMAL, '111_333': DARK, '111_444': OTHER}
    real_fetch, real_pack, real_build = RM.fetch_source, RM.pack, RM.build_light
    RM.fetch_source = lambda mid: srcs[mid]
    fed = {}                                                       # что реально ушло в сборку лёгкой копии: id → байты

    def spy_build(src, dst, *args, **kw):
        fed[os.path.basename(dst)[:-4]] = src
        return real_build(src, dst, *args, **kw)

    def run(args):
        RM.pack, RM.build_light = fake_pack, spy_build
        sys_argv = sys.argv
        sys.argv = ['runtime_mesh.py'] + args
        buf, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                rc = RM.main()
        finally:
            sys.argv = sys_argv
            RM.pack, RM.build_light = real_pack, real_build
        return rc, buf.getvalue(), err.getvalue()
    demo_p = os.path.join(d, 'demo-data.json')
    json.dump({'variants': [{'room_id': 'living', 'items': [{'role': 'комод', 'sku': {'msid': m}} for m in ('111_222', '111_333', '111_444')]}], 'feeds': {}}, open(demo_p, 'w'))
    common = ['--id', '111_222', '--id', '111_333', '--id', '111_444', '--out', out_d, '--manifest', man_p, '--size', '1024', '--no-ktx2']
    gate = ['--ids-from-demo', demo_p, '--out', out_d, '--manifest', man_p, '--size', '1024', '--no-ktx2', '--check']
    try:
        rc, out, err = run(common)
        man = json.load(open(man_p))['meshes']
        ok('из трёх одна тёмная: ДВЕ обычные опубликованы (копии на диске, size и src_sha в таблице), без rt_dark',
           all(os.path.exists(os.path.join(out_d, f'{m}.glb')) and man[m].get('size') and man[m].get('src_sha') and 'rt_dark' not in man[m] for m in ('111_222', '111_444')), man)
        ok('  в сборку обычных ушёл их собственный исходник, без изменений', fed.get('111_222') == NORMAL and fed.get('111_444') == OTHER)
        ok('  ТРЕТЬЯ — выложена ЗАГЛУШКОЙ (копия на диске, size в таблице), а не чёрной моделью и не пропущена', os.path.exists(os.path.join(out_d, '111_333.glb')) and bool(man['111_333'].get('size')), man.get('111_333'))
        sj, _ = RM.parse_glb(fed['111_333'])
        ok('  в сборку тёмной ушёл исходник без текстур с серым цветом', not sj.get('images') and sj['materials'][0]['pbrMetallicRoughness']['baseColorFactor'][:3] == [0.7, 0.7, 0.7], sj)
        ok('  у неё пометка rt_dark: status stub, причина, яркость, «нужна перекраска»', man['111_333'].get('rt_dark', {}).get('status') == 'stub' and man['111_333']['rt_dark']['reason'] == 'rt_texture_dark'
           and man['111_333']['rt_dark']['y'] < 0.01 and 'нужна перекраска' in man['111_333']['rt_dark']['note'], man['111_333'])
        ok('  отчёт выкладки: WARN:rt_dark со списком — только 111_333, «нужна перекраска», «публикация идёт дальше»',
           'WARN:rt_dark' in out and 'нужна перекраска' in out and '111_333' in out.split('WARN:rt_dark')[1] and '111_222' not in out.split('WARN:rt_dark')[1] and '111_444' not in out.split('WARN:rt_dark')[1], out[-400:])
        ok('  в stderr — строка про заглушку и «не «брак»»', 'заглушк' in err and 'брак' in err, err[-300:])
        ok('  код 0: прогон не падает, публикация идёт дальше', rc == 0, (rc, err[-200:]))
        rc, out, err = run(gate)
        ok('ворота --check: все три свежие → код 0 (демо публикуется), в отчёте ворот — WARN:rt_dark со списком', rc == 0 and 'вариант:' not in out and 'WARN:rt_dark' in out and '111_333' in out.split('WARN:rt_dark')[1], (rc, out))

        # повторный прогон: ничего не пересобирается, пометка остаётся
        fed.clear()
        rc, out, err = run(common)
        man = json.load(open(man_p))['meshes']
        ok('повторный прогон: копии свежие — не пересобираются, пометка rt_dark на месте, WARN не пропал не нужен (пропуск по sha)', rc == 0 and not fed and man['111_333'].get('rt_dark', {}).get('status') == 'stub', (rc, list(fed)))

        # старая копия собрана ДО правила (с тёмной текстурой), правило включили позже — копия пересобирается заглушкой
        os.environ['RT_DARK_RULES'] = write_dark_rule(d, 'off.json', enabled=0)
        out2, man2 = os.path.join(d, 'rt2'), os.path.join(d, 'man2.json')
        c2 = ['--id', '111_333', '--out', out2, '--manifest', man2, '--size', '1024', '--no-ktx2']
        fed.clear()
        rc, out, err = run(c2)
        m2 = json.load(open(man2))['meshes']
        ok('правило выключено: тёмная собирается как есть (старое поведение), пометки нет', rc == 0 and fed.get('111_333') == DARK and 'rt_dark' not in m2['111_333'], (rc, m2))
        os.environ['RT_DARK_RULES'] = write_dark_rule(d, 'on.json', enabled=1)
        fed.clear()
        rc, out, err = run(c2)
        m2 = json.load(open(man2))['meshes']
        ok('правило включили при цельной старой копии: копия пересобрана заглушкой, пометка поставлена', rc == 0 and '111_333' in fed and m2['111_333'].get('rt_dark', {}).get('status') == 'stub', (rc, list(fed), m2))
        os.environ['RT_DARK_RULES'] = write_dark_rule(d, 'off2.json', enabled=0)
        fed.clear()
        rc, out, err = run(c2)
        m2 = json.load(open(man2))['meshes']
        ok('правило снова выключили: копия возвращается к исходной текстуре, пометка снята', rc == 0 and fed.get('111_333') == DARK and 'rt_dark' not in m2['111_333'], (rc, m2))

        # перекрасили: текстура ярче порога — пометка снята, копия обычная
        os.environ.pop('RT_DARK_RULES', None)
        srcs['111_333'] = glb_with([((90, 70, 60), 32)])
        fed.clear()
        rc, out, err = run(common)
        man = json.load(open(man_p))['meshes']
        ok('перекрасили (текстура ярче порога): копия пересобрана обычной, rt_dark снят, WARN:rt_dark нет', rc == 0 and fed.get('111_333') == srcs['111_333'] and 'rt_dark' not in man['111_333'] and 'WARN:rt_dark' not in out, (rc, man.get('111_333'), out[-200:]))
        rc, out, err = run(gate)
        ok('  ворота --check после перекраски → код 0, без WARN:rt_dark', rc == 0 and 'WARN:rt_dark' not in out, out)
    finally:
        RM.fetch_source, RM.pack, RM.build_light = real_fetch, real_pack, real_build
        os.environ.pop('RT_DARK_RULES', None)

if FAILS:
    print(f'\n{len(FAILS)} провал(ов)')
    sys.exit(1)
print('\nвсе проверки прошли')
