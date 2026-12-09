#!/usr/bin/env python3
"""Правило «неметалл не блестит как металл» — конвейер С, этап «материал» (T-20261209-02, владелец TG 4447, ТЗ R&D Ш7).

Pixal3D кладёт в канал B (metallic) карты metallicRoughness шум 47–106 из 255: ткань и дерево в 3D выглядят «металлическими» и тёмными. Правило — ПО ТИПУ МАТЕРИАЛА (слова про металл в
карточке товара), не по товару; числа и слова — в `tools/scout/rules/mesh-c-metal.json`, выключатель `enabled` (false — GLB не трогаем).
  • в карточке нет слов про металл → `zero`: B = 0 и metallicFactor 0;
  • металл есть (ножки, ручки, фурнитура) → `keep`: B < порога → 0, настоящий металл (B ≥ порога) остаётся;
  • карточки/параметров нет → `keep` (осторожно: настоящий металл не затираем).
Работает на уровне байтов GLB (общий разбор — mesh_c_glb.py): подменяет PNG карты metallicRoughness, остальное не трогает.
CLI: mesh_c_metal.py <in.glb> <out.glb> [--card <cards.json> --sku <id>] [--mode zero|keep] | --selftest"""
import io
import json
import os
import re
import struct
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mesh_c_glb as G  # noqa: E402

RULES_PATH = os.path.join(HERE, 'rules', 'mesh-c-metal.json')


def rules(path: str | None = None) -> dict:
    with open(path or RULES_PATH, encoding='utf-8') as f:
        return json.load(f)


def mode_for_card(card: dict | None, r: dict | None = None) -> str:
    """'zero' — металла в карточке нет; 'keep' — есть слова про металл или карточки нет."""
    r = r or rules()
    if not card or not card.get('params'):
        return 'keep'
    text = ' '.join(str(v) for v in card['params'].values()) + ' ' + str(card.get('name') or '')
    return 'keep' if re.search(r['metal_words_regex'], text, re.I) else 'zero'


def _mr_images(j):
    out = []
    for m in j.get('materials', []):
        t = (m.get('pbrMetallicRoughness') or {}).get('metallicRoughnessTexture')
        if t is not None:
            out.append((m, j['textures'][t['index']]['source'], t['index']))
    return out


def fix_glb(src: str, dst: str, mode: str, thr: int | None = None) -> dict:
    """GLB → GLB с исправленной картой metallic. -> статистика B до/после. Нет карты metallicRoughness — копия как есть (`материалов_с_mr` = 0)."""
    assert mode in ('zero', 'keep'), mode
    thr = int(thr if thr is not None else rules()['threshold'])
    j, rest = G.read_glb(src)
    bin_ = bytearray(G.bin_chunk(rest))
    st = {'режим': mode, 'порог': thr, 'материалов_с_mr': 0}
    for m, img_i, tex_i in _mr_images(j):
        im = np.asarray(G.image(j, bytes(bin_), tex_i).convert('RGB')).copy()
        b = im[..., 2]
        st['B_до'] = {'медиана': int(np.median(b)), 'доля_≥порога': round(float((b >= thr).mean()), 4)}
        im[..., 2] = 0 if mode == 'zero' else np.where(b >= thr, b, 0)
        st['B_после'] = {'медиана': int(np.median(im[..., 2])), 'доля_≥порога': round(float((im[..., 2] >= thr).mean()), 4)}
        buf = io.BytesIO()
        Image.fromarray(im).save(buf, 'PNG')
        png = buf.getvalue()
        while len(bin_) % 4:
            bin_.append(0)
        j['bufferViews'].append({'buffer': 0, 'byteOffset': len(bin_), 'byteLength': len(png)})
        bin_.extend(png)
        j['images'][img_i]['bufferView'] = len(j['bufferViews']) - 1
        j['images'][img_i]['mimeType'] = 'image/png'
        if mode == 'zero':
            m['pbrMetallicRoughness']['metallicFactor'] = 0.0
        st['материалов_с_mr'] += 1
    while len(bin_) % 4:
        bin_.append(0)
    j['buffers'][0]['byteLength'] = len(bin_)
    G.write_glb(dst, j, struct.pack('<I', len(bin_)) + b'BIN\x00' + bytes(bin_))
    return st


def apply(src: str, dst: str, card: dict | None) -> dict:
    """Общий вход для конвейера: правило включено → режим по карточке, иначе копия без изменений."""
    r = rules()
    if not r.get('enabled'):
        import shutil
        shutil.copyfile(src, dst)
        return {'режим': 'выключено'}
    return fix_glb(src, dst, mode_for_card(card, r), r['threshold'])


def _synthetic_glb(path: str, mr: np.ndarray) -> None:
    """Минимальный GLB: один треугольник, baseColor-текстура и карта metallicRoughness (PNG внутри бинарного куска)."""
    def png(a):
        b = io.BytesIO()
        Image.fromarray(a).save(b, 'PNG')
        return b.getvalue()
    pos = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32).tobytes()
    uv = np.array([[0, 0], [1, 0], [0, 1]], np.float32).tobytes()
    idx = np.array([0, 1, 2], np.uint16).tobytes() + b'\0\0'
    p1, p2 = png(np.full((8, 8, 3), 128, np.uint8)), png(mr)
    parts, off, views = [], 0, []
    for blob in (pos, uv, idx, p1, p2):
        views.append({'buffer': 0, 'byteOffset': off, 'byteLength': len(blob)})
        pad = (4 - len(blob) % 4) % 4
        parts.append(blob + b'\0' * pad)
        off += len(blob) + pad
    views[2]['byteLength'] = 6
    j = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': off}], 'bufferViews': views,
         'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3', 'min': [0, 0, 0], 'max': [1, 1, 0]},
                       {'bufferView': 1, 'componentType': 5126, 'count': 3, 'type': 'VEC2'},
                       {'bufferView': 2, 'componentType': 5123, 'count': 3, 'type': 'SCALAR'}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}, 'indices': 2, 'material': 0}]}],
         'nodes': [{'mesh': 0}], 'scenes': [{'nodes': [0]}], 'scene': 0,
         'images': [{'bufferView': 3, 'mimeType': 'image/png'}, {'bufferView': 4, 'mimeType': 'image/png'}],
         'textures': [{'source': 0}, {'source': 1}],
         'materials': [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}, 'metallicRoughnessTexture': {'index': 1}, 'metallicFactor': 1.0, 'roughnessFactor': 1.0}}]}
    bin_ = b''.join(parts)
    G.write_glb(path, j, struct.pack('<I', len(bin_)) + b'BIN\x00' + bin_)


def selftest() -> bool:
    import tempfile
    ok = []

    def check(n, c):
        ok.append(bool(c))
        print(('ok   ' if c else 'FAIL ') + n)

    r = rules()
    check('карточка без металла → zero', mode_for_card({'name': 'Комод', 'params': {'Материал': 'ЛДСП', 'Ручки': 'Кнопка массив древесный'}}, r) == 'zero')
    check('«ножки Металл» → keep', mode_for_card({'name': 'Стол', 'params': {'Материал ножек (опор)': 'Металл'}}, r) == 'keep')
    check('«Нержавеющая сталь» → keep', mode_for_card({'name': 'Кресло', 'params': {'Каркас': 'Нержавеющая сталь'}}, r) == 'keep')
    check('нет карточки → keep', mode_for_card(None, r) == 'keep')
    mr = np.zeros((64, 64, 3), np.uint8)
    mr[..., 1], mr[..., 2] = 150, 60
    mr[:8, :8, 2] = 250
    with tempfile.TemporaryDirectory() as td:
        src = td + '/s.glb'
        _synthetic_glb(src, mr)
        for mode, want_hi in (('zero', 0.0), ('keep', 64 / 4096)):
            dst = td + f'/{mode}.glb'
            st = fix_glb(src, dst, mode, 128)
            j, rest = G.read_glb(dst)
            b = np.asarray(G.image(j, G.bin_chunk(rest), _mr_images(j)[0][2]).convert('RGB'))[..., 2]
            check(f'{mode}: медиана B {st["B_до"]["медиана"]}→{int(np.median(b))}', st['B_до']['медиана'] == 60 and int(np.median(b)) == 0)
            check(f'{mode}: доля B≥128 = {float((b >= 128).mean()):.4f}', abs(float((b >= 128).mean()) - want_hi) < 1e-6)
            check(f'{mode}: геометрия на месте (3 вершины)', j['accessors'][0]['count'] == 3 and len(j['meshes']) == 1)
            if mode == 'zero':
                check('zero: metallicFactor 0', j['materials'][0]['pbrMetallicRoughness']['metallicFactor'] == 0.0)
            else:
                check('keep: metallicFactor 1 (не трогаем)', j['materials'][0]['pbrMetallicRoughness']['metallicFactor'] == 1.0)
        # выключатель: enabled=false → копия без изменений
        import shutil
        saved = dict(r)
        r_off = dict(saved, enabled=False)
        rp = td + '/off.json'
        json.dump(r_off, open(rp, 'w'))
        global RULES_PATH
        old = RULES_PATH
        RULES_PATH = rp
        try:
            apply(src, td + '/off.glb', {'name': 'x', 'params': {'a': 'дерево'}})
            check('enabled=false → GLB не изменён', open(src, 'rb').read() == open(td + '/off.glb', 'rb').read())
        finally:
            RULES_PATH = old
    print('ИТОГ', sum(ok), 'из', len(ok))
    return all(ok)


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(0 if selftest() else 1)
    a = sys.argv
    mode = a[a.index('--mode') + 1] if '--mode' in a else None
    card = None
    if '--card' in a:
        card = json.load(open(a[a.index('--card') + 1])).get(a[a.index('--sku') + 1])
    if mode:
        print(json.dumps(fix_glb(a[1], a[2], mode), ensure_ascii=False))
    else:
        print(json.dumps(apply(a[1], a[2], card), ensure_ascii=False))
